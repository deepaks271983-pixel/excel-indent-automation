"""Download the free Piper Malayalam voices used by the "piper" voice-over engine.

    python download_voices.py

Saves "Meera" (female) and "Arjun" (male) to assets/voices/ (about 290 MB in
total, once). They come from the sherpa-onnx project's public "tts-models"
release on GitHub and run fully offline afterwards.
"""

from __future__ import annotations

import sys
import tarfile
import tempfile
from pathlib import Path

import requests

from config import Settings

BASE = "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/"
VOICES = {"female (Meera)": "vits-piper-ml_IN-meera-medium", "male (Arjun)": "vits-piper-ml_IN-arjun-medium"}


def download(name: str, target: Path) -> None:
    url = f"{BASE}{name}.tar.bz2"
    with tempfile.TemporaryDirectory() as tmp:
        archive = Path(tmp) / f"{name}.tar.bz2"
        with requests.get(url, stream=True, timeout=60) as resp:
            resp.raise_for_status()
            total = int(resp.headers.get("content-length", 0))
            done = 0
            with open(archive, "wb") as fh:
                for chunk in resp.iter_content(1 << 20):
                    fh.write(chunk)
                    done += len(chunk)
                    if total:
                        print(f"\r  {done * 100 // total:3d}%  ({done >> 20} MB)", end="", flush=True)
        print()
        with tarfile.open(archive) as tar:
            if hasattr(tarfile, "data_filter"):
                tar.extractall(target, filter="data")   # refuses unsafe paths and links
            else:                                        # older Python: check paths ourselves
                root = target.resolve()
                for m in tar.getmembers():
                    dest = (target / m.name).resolve()
                    if not (m.isfile() or m.isdir()) or (root not in dest.parents and dest != root):
                        raise SystemExit(f"Unsafe file in archive: {m.name}")
                tar.extractall(target)


def main() -> None:
    from services.tts_engine import PiperTTSProvider

    target = Settings().piper_models_dir
    target.mkdir(parents=True, exist_ok=True)
    for label, name in VOICES.items():
        if PiperTTSProvider.find_voice(target, name):
            print(f"✓ {label} already downloaded")
            continue
        print(f"Downloading {label}…")
        try:
            download(name, target)
        except requests.RequestException as exc:
            sys.exit(f"Download failed: {exc}")
        print(f"✓ {label} saved to {target}")
    print('Done. Choose "Piper — Meera / Arjun" as the voice-over engine in the app.')


if __name__ == "__main__":
    main()
