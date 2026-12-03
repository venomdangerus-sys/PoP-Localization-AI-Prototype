#!/usr/bin/env python3
"""Run local faster-whisper over decoded PS3 SOT audio segments, resumably."""
from __future__ import annotations

import argparse
import csv
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).parents[1]
DECODE_MAP = ROOT / "analysis" / "ps3_sound_decode_map.csv"
OUT = ROOT / "analysis" / "ps3_sound_transcripts.csv"
ASR_SITE = ROOT / "tools" / "asr_temp" / "asr_site"
MODEL_CACHE = ROOT / "tools" / "asr_temp" / "model_cache"
FIELDS = ["crc32_name", "segment_index", "audio_bytes", "wav_path", "duration_seconds",
          "language", "language_probability", "text", "status"]


def save_rows(rows: list[dict[str, str]]) -> None:
    temp = OUT.with_suffix(".csv.tmp")
    for attempt in range(8):
        try:
            with temp.open("w", encoding="utf-8-sig", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=FIELDS)
                writer.writeheader()
                writer.writerows(rows)
            os.replace(temp, OUT)
            return
        except PermissionError:
            time.sleep(0.25 * (attempt + 1))
    raise PermissionError(f"Could not atomically update transcript CSV: {OUT}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-duration", type=float, default=1.5)
    ap.add_argument("--model", default="base")
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--decode-map", type=Path, default=DECODE_MAP)
    ap.add_argument("--out", type=Path, default=OUT)
    args = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.path.insert(0, str(ASR_SITE.resolve()))
    os.environ["HF_HOME"] = str(MODEL_CACHE.resolve())
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    from faster_whisper import WhisperModel

    with args.decode_map.open(encoding="utf-8-sig", newline="") as f:
        rows = [r for r in csv.DictReader(f) if r["status"] in {"decoded", "decoded_existing"}
                and float(r["duration_seconds"]) >= args.min_duration]
    previous: dict[tuple[str, str], dict[str, str]] = {}
    if args.resume and args.out.exists():
        with args.out.open(encoding="utf-8-sig", newline="") as f:
            previous = {(r["crc32_name"], r["segment_index"]): r for r in csv.DictReader(f)}
    todo = [r for r in rows if (r["crc32_name"], r["segment_index"]) not in previous]
    print(f"candidates={len(rows)} already_done={len(previous)} remaining={len(todo)} model={args.model}", flush=True)
    model = WhisperModel(args.model, device="cpu", compute_type="int8", download_root=str(MODEL_CACHE.resolve()))
    outrows = list(previous.values())
    for i, row in enumerate(todo, 1):
        result = {k: row[k] for k in ("crc32_name", "segment_index", "audio_bytes", "wav_path", "duration_seconds")}
        try:
            segments, info = model.transcribe(row["wav_path"], beam_size=3, vad_filter=True,
                                               condition_on_previous_text=False, temperature=0.0)
            text = " ".join(seg.text.strip() for seg in segments).strip()
            result.update(language=info.language,
                          language_probability=f"{info.language_probability:.4f}", text=text, status="transcribed")
        except Exception as exc:
            result.update(language="", language_probability="", text="",
                          status=f"asr_error_{type(exc).__name__}")
        outrows.append(result)
        if i % 10 == 0 or i == len(todo):
            outrows.sort(key=lambda r: (r["crc32_name"], int(r["segment_index"])))
            # Keep each run bound to its own output manifest.
            temp = args.out.with_suffix(".csv.tmp")
            with temp.open("w", encoding="utf-8-sig", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=FIELDS)
                writer.writeheader(); writer.writerows(outrows)
            temp.replace(args.out)
            print(f"transcribed {i}/{len(todo)} {row['crc32_name']}_{row['segment_index']} lang={result.get('language')} text={result.get('text','')[:55]}", flush=True)
    if not todo:
        temp = args.out.with_suffix(".csv.tmp")
        with temp.open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=FIELDS)
            writer.writeheader(); writer.writerows(outrows)
        temp.replace(args.out)
    print(f"output={args.out} rows={len(outrows)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
