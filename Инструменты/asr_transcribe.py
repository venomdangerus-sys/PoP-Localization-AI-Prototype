#!/usr/bin/env python3
"""Offline speech recognition with the bundled faster-whisper models.

Example from the project root:
  Инструменты\run_asr.cmd --input Исходники\Донор_локализации\line.wav --model small --language ru

The script never downloads a model. Outputs JSON in Анализ/Аудио/файлы by default.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path


TOOLS = Path(__file__).resolve().parent
RUNTIME = TOOLS / "external" / "asr_runtime"
SITE = RUNTIME / "asr_site312"
PYTHON = RUNTIME / "python312_embed"
MODELS = TOOLS / "asr_models"

if not SITE.is_dir():
    raise SystemExit(f"ASR runtime is missing: {SITE}")
if not MODELS.is_dir():
    raise SystemExit(f"ASR models are missing: {MODELS}")

sys.path.insert(0, str(SITE))
_dll_handles = []
if hasattr(os, "add_dll_directory"):
    for candidate in (SITE / "ctranslate2", SITE / "av.libs", SITE / "numpy.libs"):
        if candidate.is_dir():
            _dll_handles.append(os.add_dll_directory(str(candidate)))

try:
    from faster_whisper import WhisperModel
except Exception as exc:  # keep missing native dependencies understandable
    raise SystemExit(f"Could not load faster-whisper runtime: {exc}") from exc


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True, help="Input audio file")
    parser.add_argument("--model", choices=("base", "small", "medium"), default="small")
    parser.add_argument("--language", choices=("auto", "ru", "en"), default="auto")
    parser.add_argument("--compute-type", choices=("int8", "float16", "float32"), default="int8")
    parser.add_argument("--beam-size", type=int, default=5)
    parser.add_argument("--output", type=Path, help="Output JSON; default: Анализ/Аудио/файлы/<stem>.asr.json")
    args = parser.parse_args()

    source = args.input.resolve()
    if not source.is_file():
        parser.error(f"Audio input does not exist: {source}")
    model_path = MODELS / f"faster-whisper-{args.model}"
    if not (model_path / "model.bin").is_file() or (model_path / "model.bin").stat().st_size == 0:
        parser.error(f"Model weights are missing or empty: {model_path}")

    output = args.output
    if output is None:
        project_root = TOOLS.parent
        output = project_root / "Анализ" / "Аудио" / "файлы" / f"{source.stem}.{args.model}.asr.json"
    output = output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)

    print(f"Loading local model: {model_path}")
    model = WhisperModel(
        str(model_path), device="cpu", compute_type=args.compute_type,
        cpu_threads=max(1, os.cpu_count() or 1), local_files_only=True,
    )
    language = None if args.language == "auto" else args.language
    segments, info = model.transcribe(
        str(source), language=language, beam_size=args.beam_size,
        vad_filter=True,
    )
    records = [
        {"start": round(segment.start, 3), "end": round(segment.end, 3),
         "text": segment.text, "avg_logprob": segment.avg_logprob,
         "no_speech_prob": segment.no_speech_prob}
        for segment in segments
    ]
    payload = {
        "source_path": str(source),
        "model": f"Systran/faster-whisper-{args.model}",
        "model_path": str(model_path),
        "requested_language": args.language,
        "detected_language": info.language,
        "language_probability": info.language_probability,
        "compute_type": args.compute_type,
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "status": "candidate_review_required",
        "segments": records,
    }
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Transcript candidate saved: {output}")
    print("Review by listening before marking it confirmed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
