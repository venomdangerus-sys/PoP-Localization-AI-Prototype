#!/usr/bin/env python3
"""Offline Russian ASR using the bundled quantized GigaAM v2 CTC model.

Example from the project root:
  Инструменты\\run_gigaam_asr.cmd --input Исходники\\Донор_локализации\\line.wav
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
SITES = (RUNTIME / "gigaam_site312", RUNTIME / "asr_site312")
MODEL_DIR = TOOLS / "asr_models" / "gigaam-v2-onnx"
WEIGHTS = MODEL_DIR / "v2_ctc.int8.onnx"

for site in SITES:
    if not site.is_dir():
        raise SystemExit(f"GigaAM runtime directory is missing: {site}")
    sys.path.insert(0, str(site))

_dll_handles = []
if hasattr(os, "add_dll_directory"):
    for candidate in (
        SITES[1] / "numpy.libs",
        SITES[1] / "onnxruntime" / "capi",
    ):
        if candidate.is_dir():
            _dll_handles.append(os.add_dll_directory(str(candidate)))

try:
    import onnx_asr
except Exception as exc:
    raise SystemExit(f"Could not load bundled onnx-asr runtime: {exc}") from exc


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True, help="Input audio file")
    parser.add_argument("--output", type=Path, help="Output JSON; default: Анализ/Аудио/файлы/<stem>.gigaam.json")
    args = parser.parse_args()

    source = args.input.resolve()
    if not source.is_file():
        parser.error(f"Audio input does not exist: {source}")
    if not WEIGHTS.is_file() or WEIGHTS.stat().st_size != 236_457_697:
        parser.error(f"GigaAM v2 CTC model is missing or has an unexpected size: {WEIGHTS}")

    output = args.output
    if output is None:
        output = TOOLS.parent / "Анализ" / "Аудио" / "файлы" / f"{source.stem}.gigaam.json"
    output = output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)

    model = onnx_asr.load_model(
        "gigaam-v2-ctc",
        path=MODEL_DIR,
        quantization="int8",
        providers=["CPUExecutionProvider"],
    )
    recognized = model.recognize(str(source))
    result = {
        "source": str(source),
        "model": "GigaAM v2 CTC INT8",
        "language": "ru",
        "status": "candidate_review_required",
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "text": recognized,
    }
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
