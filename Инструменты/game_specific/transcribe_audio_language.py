#!/usr/bin/env python3
"""Locally transcribe a small set of audio probes with faster-whisper."""
from __future__ import annotations

import argparse
import csv
import os
import sys
from pathlib import Path


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--site", type=Path, required=True, help="temporary faster-whisper package directory")
    ap.add_argument("--cache", type=Path, required=True, help="local model-cache directory")
    ap.add_argument("--out", type=Path, required=True, help="CSV result file")
    ap.add_argument("files", nargs="+", type=Path)
    args = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.path.insert(0, str(args.site.resolve()))
    args.cache.mkdir(parents=True, exist_ok=True)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    os.environ["HF_HOME"] = str(args.cache.resolve())
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    from faster_whisper import WhisperModel

    model = WhisperModel("base", device="cpu", compute_type="int8", download_root=str(args.cache.resolve()))
    with args.out.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["file", "language", "language_probability", "text"])
        w.writeheader()
        for i, audio in enumerate(args.files, 1):
            segments, info = model.transcribe(
                str(audio), beam_size=3, vad_filter=True,
                condition_on_previous_text=False, temperature=0.0,
            )
            text = " ".join(s.text.strip() for s in segments).strip()
            w.writerow({"file": str(audio), "language": info.language,
                        "language_probability": f"{info.language_probability:.4f}", "text": text})
            f.flush()
            print(f"{i}/{len(args.files)} {audio.name}: {info.language} ({info.language_probability:.3f})", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
