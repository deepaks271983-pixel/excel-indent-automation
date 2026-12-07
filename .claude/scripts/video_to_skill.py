#!/usr/bin/env python3
"""Download a video, grab key frames, and transcribe its audio.

Used by the /video-to-skill command. Produces a work folder holding:

    video.<ext>        the downloaded (or copied) video
    audio.wav          16 kHz mono audio track
    frames/            key frames as JPEGs, named by timestamp
    transcript.txt     timestamped transcript, one segment per line
    transcript.json    the same segments as JSON
    manifest.json      title, source, duration, language, frame list

Usage:
    python3 -I video_to_skill.py <url-or-file> [--out DIR] [--max-frames 24]
        [--min-frames 8] [--scene 0.30] [--model small] [--language en]

Needs ffmpeg/ffprobe on PATH, plus `pip install yt-dlp faster-whisper`.
"""

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def die(msg: str) -> None:
    print(f"error: {msg}", file=sys.stderr)
    sys.exit(1)


def run(cmd: list, **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, check=True, text=True, **kw)


def check_tools(is_url: bool) -> None:
    missing = [t for t in ("ffmpeg", "ffprobe") if not shutil.which(t)]
    if missing:
        die(f"missing {', '.join(missing)}; install ffmpeg (e.g. apt-get install -y ffmpeg)")
    if is_url and not shutil.which("yt-dlp"):
        die("yt-dlp not found; run: pip install yt-dlp")
    try:
        import faster_whisper  # noqa: F401
    except ImportError:
        die("faster-whisper not installed; run: pip install faster-whisper")


def fmt_ts(seconds: float) -> str:
    seconds = max(0.0, seconds)
    h, rem = divmod(int(seconds), 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


# ---------------------------------------------------------------- download
def download(source: str, out: Path) -> tuple[Path, dict]:
    if Path(source).is_file():
        src = Path(source)
        dest = out / f"video{src.suffix or '.mp4'}"
        shutil.copy2(src, dest)
        return dest, {"title": src.stem, "source": str(src.resolve())}

    print(f"[1/4] downloading {source}", file=sys.stderr)
    dl = subprocess.run([
        "yt-dlp", "--no-playlist", "--no-progress",
        "-f", "bv*[height<=720]+ba/b[height<=720]/bv*+ba/b",
        "--merge-output-format", "mp4",
        "--write-info-json",
        "-o", str(out / "video.%(ext)s"),
        source,
    ])
    if dl.returncode != 0:
        die("yt-dlp could not download the video (see its message above). "
            "Check the link, try `pip install -U yt-dlp`, or download it yourself and pass the file path.")
    videos = [p for p in out.glob("video.*") if p.suffix not in (".json", ".part")]
    if not videos:
        die("yt-dlp finished but no video file was written")
    meta = {"title": None, "source": source}
    info_file = out / "video.info.json"
    if info_file.exists():
        info = json.loads(info_file.read_text())
        meta.update(
            title=info.get("title"),
            uploader=info.get("uploader") or info.get("channel"),
            description=(info.get("description") or "")[:2000],
            webpage_url=info.get("webpage_url") or source,
            upload_date=info.get("upload_date"),
        )
        info_file.unlink()  # large and not needed further
    return videos[0], meta


def duration_of(video: Path) -> float:
    out = run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=nw=1:nk=1", str(video)],
        capture_output=True,
    ).stdout.strip()
    try:
        return float(out)
    except ValueError:
        die(f"could not read duration of {video}")
        return 0.0


# ------------------------------------------------------------------ frames
def scene_times(video: Path, threshold: float) -> list[float]:
    """Timestamps where the picture changes by more than `threshold`."""
    proc = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostats", "-i", str(video),
         "-vf", f"select='gt(scene,{threshold})',showinfo", "-an", "-f", "null", "-"],
        capture_output=True, text=True,
    )
    return [float(m) for m in re.findall(r"pts_time:([\d.]+)", proc.stderr)]


def pick_times(duration: float, scenes: list[float], lo: int, hi: int) -> list[float]:
    times = sorted({0.5} | {t for t in scenes if t < duration - 0.25})
    # drop changes closer than 2 s to the previous kept one
    kept: list[float] = []
    for t in times:
        if not kept or t - kept[-1] >= 2.0:
            kept.append(t)
    if len(kept) > hi:  # downsample evenly
        step = len(kept) / hi
        kept = [kept[int(i * step)] for i in range(hi)]
    if len(kept) < lo:  # pad with evenly spaced frames, never displacing a scene change
        gap = min(1.0, duration / (lo * 2))
        for t in (duration * (i + 0.5) / lo for i in range(lo)):
            if len(kept) >= hi:
                break
            if all(abs(t - k) >= gap for k in kept):
                kept.append(t)
        kept.sort()
    return kept


def grab_frames(video: Path, times: list[float], frames_dir: Path) -> list[dict]:
    frames_dir.mkdir(exist_ok=True)
    frames = []
    for i, t in enumerate(times, 1):
        name = f"frame_{i:03d}_{fmt_ts(t).replace(':', '-')}.jpg"
        dest = frames_dir / name
        subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
             "-ss", f"{t:.3f}", "-i", str(video), "-frames:v", "1",
             "-vf", "scale='min(1280,iw)':-2", "-q:v", "3", str(dest)],
            check=False,
        )
        if dest.exists():
            frames.append({"file": f"frames/{name}", "time": round(t, 2), "timestamp": fmt_ts(t)})
    return frames


# -------------------------------------------------------------- transcript
def extract_audio(video: Path, out: Path) -> Path | None:
    wav = out / "audio.wav"
    proc = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(video),
         "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav)],
        capture_output=True, text=True,
    )
    return wav if proc.returncode == 0 and wav.exists() and wav.stat().st_size > 1000 else None


def transcribe(wav: Path, model_name: str, language: str | None) -> tuple[list[dict], str | None]:
    from faster_whisper import WhisperModel

    try:
        model = WhisperModel(model_name, device="auto", compute_type="int8")
    except Exception as exc:  # usually the first-time model download failing
        die(f"could not load whisper model '{model_name}': {exc}\n"
            "The first run downloads it from huggingface.co; check your network, "
            "or rerun with --no-transcript to keep just the frames.")
    # Pass samples, not a path: faster-whisper's own decoder (PyAV) breaks across versions,
    # and ffmpeg has already written 16 kHz mono 16-bit PCM.
    import wave

    import numpy as np

    with wave.open(str(wav), "rb") as w:
        audio = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
    segments, info = model.transcribe(audio, language=language, vad_filter=True)
    out = [
        {"start": round(s.start, 2), "end": round(s.end, 2), "text": s.text.strip()}
        for s in segments if s.text.strip()
    ]
    return out, getattr(info, "language", language)


# -------------------------------------------------------------------- main
def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source", help="video URL (anything yt-dlp supports) or a local video file")
    ap.add_argument("--out", help="work folder (default: a new temp folder)")
    ap.add_argument("--max-frames", type=int, default=24)
    ap.add_argument("--min-frames", type=int, default=8)
    ap.add_argument("--scene", type=float, default=0.30, help="scene-change threshold 0-1 (lower = more frames)")
    ap.add_argument("--model", default="small", help="whisper model: tiny, base, small, medium, large-v3")
    ap.add_argument("--language", default=None, help="force a language code, e.g. en, ml, hi")
    ap.add_argument("--no-transcript", action="store_true")
    args = ap.parse_args()

    is_url = not Path(args.source).is_file()
    check_tools(is_url)

    out = Path(args.out) if args.out else Path(tempfile.mkdtemp(prefix="video-to-skill-"))
    out.mkdir(parents=True, exist_ok=True)

    video, meta = download(args.source, out)
    duration = duration_of(video)

    print(f"[2/4] finding key frames in {fmt_ts(duration)} of video", file=sys.stderr)
    times = pick_times(duration, scene_times(video, args.scene), args.min_frames, args.max_frames)
    frames = grab_frames(video, times, out / "frames")

    segments, language = [], args.language
    if not args.no_transcript:
        print("[3/4] extracting audio", file=sys.stderr)
        wav = extract_audio(video, out)
        if wav is None:
            print("      no audio track found; skipping transcript", file=sys.stderr)
        else:
            print(f"[4/4] transcribing with whisper '{args.model}'", file=sys.stderr)
            segments, language = transcribe(wav, args.model, args.language)

    (out / "transcript.json").write_text(json.dumps(segments, indent=2, ensure_ascii=False))
    (out / "transcript.txt").write_text(
        "\n".join(f"[{fmt_ts(s['start'])}] {s['text']}" for s in segments) + "\n",
        encoding="utf-8",
    )

    manifest = {
        **meta,
        "video_file": video.name,
        "duration_seconds": round(duration, 2),
        "duration": fmt_ts(duration),
        "language": language,
        "frames": frames,
        "transcript_segments": len(segments),
        "transcript_words": sum(len(s["text"].split()) for s in segments),
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False))

    print(json.dumps({"work_dir": str(out.resolve()), "title": meta.get("title"),
                      "duration": fmt_ts(duration), "frames": len(frames),
                      "transcript_segments": len(segments), "language": language}, indent=2))


if __name__ == "__main__":
    main()
