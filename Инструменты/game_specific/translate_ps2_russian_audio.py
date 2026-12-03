#!/usr/bin/env python3
"""Translate machine-confirmed Russian PS2 SOT voice clips to English for alignment."""
from __future__ import annotations

import argparse
import csv
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).parents[1]
WORKSPACE = Path(__file__).parents[3]
ASR = ROOT / "analysis" / "ps2_sb1_asr.csv"
STREAMS = ROOT / "analysis" / "voingstm_stream_map.csv"
STREAM_ASR = ROOT / "analysis" / "audio_language_probe.csv"
OUT = ROOT / "analysis" / "ps2_russian_audio_english_translation.csv"
ASR_SITE = ROOT / "tools" / "asr_temp" / "asr_site"
MODEL_CACHE = ROOT / "tools" / "asr_temp" / "model_cache"
FIELDS = ["source_kind", "resource_code", "source_wav", "duration_seconds", "ru_language_probability",
          "russian_asr_text", "english_translation", "status"]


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
    raise PermissionError(f"Could not atomically update translation CSV: {OUT}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-probability", type=float, default=0.80)
    ap.add_argument("--resume", action="store_true")
    args = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.path.insert(0, str(ASR_SITE.resolve()))
    os.environ["HF_HOME"] = str(MODEL_CACHE.resolve())
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    from faster_whisper import WhisperModel

    candidates: list[dict[str, str]] = []
    with ASR.open(encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            if r.get("language") == "ru" and float(r.get("language_probability") or 0) >= args.min_probability and r.get("transcript", "").strip():
                candidates.append({"source_kind": "ps2_sb1", "resource_code": r["resource_code"],
                                   "source_wav": r["source_wav"], "duration_seconds": r["duration_seconds"],
                                   "ru_language_probability": r["language_probability"], "russian_asr_text": r["transcript"].strip()})
    with STREAMS.open(encoding="utf-8-sig", newline="") as f:
        streams = {r["stream_index"]: r for r in csv.DictReader(f)}
    with STREAM_ASR.open(encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            wav = Path(r["file"])
            if r.get("language") == "ru" and float(r.get("language_probability") or 0) >= args.min_probability and r.get("text", "").strip():
                stream_num = wav.stem.removeprefix("voingstm_")
                meta = streams.get(stream_num, {})
                candidates.append({"source_kind": "ps2_voingstm", "resource_code": meta.get("stream_code", stream_num),
                                   "source_wav": r["file"], "duration_seconds": meta.get("duration_seconds", ""),
                                   "ru_language_probability": r["language_probability"], "russian_asr_text": r["text"].strip()})

    previous: dict[str, dict[str, str]] = {}
    if args.resume and OUT.exists():
        with OUT.open(encoding="utf-8-sig", newline="") as f:
            previous = {r["source_wav"]: r for r in csv.DictReader(f)}
    todo = [r for r in candidates if r["source_wav"] not in previous]
    print(f"russian_candidates={len(candidates)} already_done={len(previous)} remaining={len(todo)}", flush=True)
    model = WhisperModel("base", device="cpu", compute_type="int8", download_root=str(MODEL_CACHE.resolve()))
    result_rows = list(previous.values())
    for i, row in enumerate(todo, 1):
        audio_path = Path(row["source_wav"])
        if not audio_path.is_absolute():
            audio_path = WORKSPACE / audio_path
        try:
            segments, _info = model.transcribe(str(audio_path), task="translate", language="ru", beam_size=3,
                                                vad_filter=True, condition_on_previous_text=False, temperature=0.0)
            row.update(english_translation=" ".join(s.text.strip() for s in segments).strip(), status="translated")
        except Exception as exc:
            row.update(english_translation="", status=f"translation_error_{type(exc).__name__}")
        result_rows.append(row)
        if i % 10 == 0 or i == len(todo):
            save_rows(result_rows)
            print(f"translated {i}/{len(todo)} {row['resource_code']} text={row['english_translation'][:70]}", flush=True)
    if not todo:
        save_rows(result_rows)
    print(f"output={OUT} rows={len(result_rows)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
