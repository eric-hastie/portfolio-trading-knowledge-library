#!/usr/bin/env python3
"""
Batch-transcribe audio/video files in the current directory using the
OpenAI Whisper API.

For each .mp4 / .mp3 / .m4a / .wav / .webm file:
  - If under 25 MB: send as-is.
  - Otherwise: downsample to 16 kHz mono 32 kbps with ffmpeg, then send.
  - Write the transcript to <basename>.txt.
  - Skip if the .txt already exists (so you can resume).

Setup:
    source venv/bin/activate
    pip install openai
    brew install ffmpeg
    export OPENAI_API_KEY=sk-...
    python transcribe.py
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

from openai import OpenAI

WHISPER_LIMIT_BYTES = 25 * 1024 * 1024  # 25 MB
EXTENSIONS = {".mp4", ".mp3", ".m4a", ".wav", ".webm", ".mkv", ".mov"}


def ensure_ffmpeg() -> None:
    if shutil.which("ffmpeg") is None:
        print("ERROR: ffmpeg not found. Run: brew install ffmpeg")
        sys.exit(1)


def downsample(src: Path, dst: Path) -> None:
    """16 kHz mono 32 kbps — plenty for Whisper, way under 25 MB."""
    subprocess.run(
        [
            "ffmpeg", "-y", "-i", str(src),
            "-ar", "16000", "-ac", "1", "-b:a", "32k",
            str(dst),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def transcribe_file(client: OpenAI, src: Path, out: Path) -> None:
    upload_path = src
    tmp_path: Path | None = None

    if src.stat().st_size > WHISPER_LIMIT_BYTES:
        tmp_path = src.with_suffix(".whisper-tmp.mp3")
        print(f"  downsampling -> {tmp_path.name}")
        downsample(src, tmp_path)
        upload_path = tmp_path

    print(f"  transcribing {upload_path.name} ({upload_path.stat().st_size // 1024} KB)")
    with open(upload_path, "rb") as f:
        result = client.audio.transcriptions.create(
            model="whisper-1",
            file=f,
            response_format="text",
        )
    out.write_text(result)
    print(f"  -> {out.name} ({len(result)} chars)")

    if tmp_path and tmp_path.exists():
        tmp_path.unlink()


def main() -> int:
    if not os.environ.get("OPENAI_API_KEY"):
        print("ERROR: set OPENAI_API_KEY first.")
        print("  export OPENAI_API_KEY=sk-...")
        return 1

    ensure_ffmpeg()

    media_files = sorted(
        p for p in Path(".").iterdir()
        if p.is_file() and p.suffix.lower() in EXTENSIONS
    )
    if not media_files:
        print("No media files found in the current directory.")
        return 1

    client = OpenAI()
    total = len(media_files)
    skipped = transcribed = failed = 0

    for i, media in enumerate(media_files, 1):
        out = media.with_suffix(".txt")
        print(f"[{i}/{total}] {media.name}")
        if out.exists() and out.stat().st_size > 0:
            print(f"  skip (already have {out.name})")
            skipped += 1
            continue
        try:
            transcribe_file(client, media, out)
            transcribed += 1
        except Exception as e:
            print(f"  FAILED: {e}")
            failed += 1

    print(f"\nDone. Transcribed {transcribed}, skipped {skipped}, failed {failed}.")
    return 0 if failed == 0 else 2


if __name__ == "__main__":
    sys.exit(main())
