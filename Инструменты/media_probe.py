#!/usr/bin/env python3
"""Probe media with ffprobe and keep machine-readable JSON output.

Usage: python Инструменты/media_probe.py path/to/media --output Анализ/Видео/файлы/probe.json
Uses the bundled ffprobe when present, otherwise searches PATH. Read-only probe.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("media", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    bundled = Path(__file__).resolve().parent / "external" / "ffmpeg" / "bin" / "ffprobe.exe"
    ffprobe = str(bundled) if bundled.is_file() else shutil.which("ffprobe")
    if not ffprobe:
        parser.error("ffprobe was not found on PATH")
    media = args.media.resolve()
    if not media.is_file():
        parser.error(f"Input file does not exist: {media}")
    result = subprocess.run(
        [ffprobe, "-v", "error", "-show_format", "-show_streams", "-of", "json", str(media)],
        capture_output=True, text=True, check=False,
    )
    if result.returncode:
        parser.error(f"ffprobe failed: {result.stderr.strip()}")
    payload = json.loads(result.stdout)
    payload["source_path"] = str(media)
    payload["source_bytes"] = media.stat().st_size
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Probe written to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
