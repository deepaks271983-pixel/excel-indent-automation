"""Runway developer API client (async tasks: create -> poll -> download).

Endpoints used (Runway API, ``X-Runway-Version`` header):
  POST /v1/text_to_image   -> task   (keyframe for a scene)
  POST /v1/image_to_video  -> task   (animate the keyframe / uploaded image)
  POST /v1/text_to_video   -> task   (direct text-to-video, model-dependent)
  GET  /v1/tasks/{id}      -> status PENDING | THROTTLED | RUNNING | SUCCEEDED | FAILED | CANCELLED

Model names, allowed ratios and durations change over time; they live in
``config.Settings`` and can be overridden with environment variables.
"""

from __future__ import annotations

import base64
import logging
import mimetypes
import time
from pathlib import Path
from typing import Callable

import requests

from config import Settings
from utils.ffmpeg_utils import run_ffmpeg

log = logging.getLogger(__name__)

TERMINAL_FAIL = {"FAILED", "CANCELLED"}
ProgressFn = Callable[[str, float | None], None]


class RunwayError(RuntimeError):
    pass


def image_to_data_uri(path: str | Path) -> str:
    mime = mimetypes.guess_type(str(path))[0] or "image/png"
    data = base64.b64encode(Path(path).read_bytes()).decode("ascii")
    return f"data:{mime};base64,{data}"


def _runway_duration(seconds: float) -> int:
    """gen4_turbo accepts 5 or 10 seconds; the editor trims/loops afterwards."""
    return 5 if seconds <= 5.5 else 10


class RunwayClient:
    def __init__(self, api_key: str, settings: Settings, session: requests.Session | None = None):
        if not api_key:
            raise RunwayError("RUNWAYML_API_SECRET is not set.")
        self.settings = settings
        self.base_url = settings.runway_base_url.rstrip("/")
        self.session = session or requests.Session()
        self.session.headers.update({
            "Authorization": f"Bearer {api_key}",
            "X-Runway-Version": settings.runway_api_version,
            "Content-Type": "application/json",
        })

    # ---------------- low level ----------------
    def _request(self, method: str, path: str, **kwargs) -> dict:
        url = f"{self.base_url}{path}"
        try:
            resp = self.session.request(method, url, timeout=60, **kwargs)
        except requests.RequestException as exc:
            raise RunwayError(f"Network error calling Runway: {exc.__class__.__name__}") from exc
        if resp.status_code == 401:
            raise RunwayError("Runway rejected the API key (401).")
        if resp.status_code == 429:
            raise RunwayError("Runway rate limit / concurrency limit reached (429). Try again later.")
        if resp.status_code >= 400:
            try:
                detail = resp.json().get("error") or resp.json()
            except ValueError:
                detail = resp.text[:300]
            raise RunwayError(f"Runway API error {resp.status_code}: {detail}")
        return resp.json() if resp.content else {}

    def _create_task(self, path: str, payload: dict) -> str:
        data = self._request("POST", path, json=payload)
        task_id = data.get("id")
        if not task_id:
            raise RunwayError(f"Runway did not return a task id: {data}")
        log.info("Runway task %s created via %s", task_id, path)
        return task_id

    def get_task(self, task_id: str) -> dict:
        return self._request("GET", f"/v1/tasks/{task_id}")

    def wait_for_task(self, task_id: str, on_progress: ProgressFn | None = None) -> list[str]:
        """Poll until the task succeeds; return its output URLs."""
        deadline = time.monotonic() + self.settings.runway_timeout
        while True:
            task = self.get_task(task_id)
            status = task.get("status", "UNKNOWN")
            if on_progress:
                on_progress(status, task.get("progress"))
            if status == "SUCCEEDED":
                outputs = task.get("output") or []
                if not outputs:
                    raise RunwayError(f"Task {task_id} succeeded without output.")
                return outputs
            if status in TERMINAL_FAIL:
                reason = task.get("failure") or task.get("failureCode") or "unknown reason"
                raise RunwayError(f"Runway task {task_id} {status.lower()}: {reason}")
            if time.monotonic() > deadline:
                raise RunwayError(f"Runway task {task_id} timed out (last status {status}).")
            time.sleep(self.settings.runway_poll_interval)

    def download(self, url: str, out_path: Path) -> Path:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        # Output URLs are pre-signed; do not send the Authorization header there.
        with requests.get(url, stream=True, timeout=120) as resp:
            resp.raise_for_status()
            with open(out_path, "wb") as fh:
                for chunk in resp.iter_content(chunk_size=1 << 16):
                    fh.write(chunk)
        return out_path

    # ---------------- high level ----------------
    def text_to_image(self, prompt: str, ratio: str) -> str:
        return self._create_task("/v1/text_to_image", {
            "model": self.settings.runway_image_model,
            "promptText": prompt[:1000],
            "ratio": ratio,
        })

    def image_to_video(self, prompt: str, image: str, ratio: str, duration: float) -> str:
        """``image`` is an HTTPS URL or a data URI."""
        return self._create_task("/v1/image_to_video", {
            "model": self.settings.runway_video_model,
            "promptImage": image,
            "promptText": prompt[:1000],
            "ratio": ratio,
            "duration": _runway_duration(duration),
        })

    def text_to_video(self, prompt: str, ratio: str, duration: float) -> str:
        return self._create_task("/v1/text_to_video", {
            "model": self.settings.runway_text_to_video_model,
            "promptText": prompt[:1000],
            "ratio": ratio,
            "duration": _runway_duration(duration),
        })

    def generate_clip(self, prompt: str, out_path: Path, duration: float,
                      reference_image: str | None = None, mode: str = "image_to_video",
                      keyframe_path: Path | None = None,
                      on_progress: ProgressFn | None = None) -> tuple[Path, str]:
        """Generate one scene clip. Returns (clip_path, video_task_id).

        mode="image_to_video": uses ``reference_image`` if given, otherwise first
        creates a keyframe with text_to_image. mode="text_to_video": one call.
        """
        preset = self.settings.aspect_preset
        if mode == "text_to_video":
            task_id = self.text_to_video(prompt, preset["runway_video_ratio"], duration)
        else:
            if reference_image:
                image = image_to_data_uri(reference_image)
            else:
                if on_progress:
                    on_progress("KEYFRAME", None)
                img_task = self.text_to_image(prompt, preset["runway_image_ratio"])
                image = self.wait_for_task(img_task, on_progress)[0]
                if keyframe_path is not None:
                    self.download(image, keyframe_path)
            task_id = self.image_to_video(prompt, image, preset["runway_video_ratio"], duration)
        url = self.wait_for_task(task_id, on_progress)[0]
        return self.download(url, out_path), task_id


_MOCK_COLOURS = ["0x1b5e20", "0x0d47a1", "0x4a148c", "0xbf360c", "0x006064", "0x880e4f", "0x33691e"]


class MockRunwayClient:
    """Offline stand-in: renders a coloured placeholder clip with FFmpeg."""

    def __init__(self, settings: Settings):
        self.settings = settings

    def generate_clip(self, prompt: str, out_path: Path, duration: float,
                      reference_image: str | None = None, mode: str = "image_to_video",
                      keyframe_path: Path | None = None,
                      on_progress: ProgressFn | None = None, index: int = 0) -> tuple[Path, str]:
        if on_progress:
            on_progress("MOCK", 1.0)
        w, h = self.settings.width // 2, self.settings.height // 2
        colour = _MOCK_COLOURS[index % len(_MOCK_COLOURS)]
        out_path.parent.mkdir(parents=True, exist_ok=True)
        if reference_image:
            # Slow zoom over the uploaded image (Ken Burns style).
            frames = int(_runway_duration(duration) * 24)
            vf = (f"scale={w * 2}:{h * 2}:force_original_aspect_ratio=increase,crop={w * 2}:{h * 2},"
                  f"zoompan=z='min(zoom+0.0015,1.2)':d={frames}:s={w}x{h}:fps=24")
            run_ffmpeg(["-loop", "1", "-i", reference_image, "-vf", vf, "-frames:v", frames,
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(out_path)])
        else:
            src = (f"color=c={colour}:s={w}x{h}:d={_runway_duration(duration)}:r=24,"
                   f"noise=alls=12:allf=t,vignette")
            run_ffmpeg(["-f", "lavfi", "-i", src, "-c:v", "libx264", "-pix_fmt", "yuv420p", str(out_path)])
        return out_path, f"mock-{index}"
