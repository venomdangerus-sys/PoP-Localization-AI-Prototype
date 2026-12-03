#!/usr/bin/env python3
"""Resumably transcribe decoded WAV files with the bundled faster-whisper models.

Run from the project root:
  Инструменты\\run_asr_batch.cmd --input-dir Анализ\\Аудио\\файлы\\wav --model base --language auto --resume

This handles ASR only. Decode proprietary game banks to ordinary WAV first.
The batch/resume pattern follows the source project's PS2-bank and PS3-segment
transcribers, with their absolute paths removed for portability.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import sys
import wave
from datetime import datetime, timezone
from pathlib import Path


TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
RUNTIME = TOOLS / "external" / "asr_runtime"
SITE = RUNTIME / "asr_site312"
MODELS = TOOLS / "asr_models"
FIELDS = [
    "source_path", "source_sha256", "duration_seconds", "sample_rate_hz", "channels",
    "requested_language", "detected_language", "language_probability", "model",
    "compute_type", "beam_size",
    "transcript", "segments_json", "status", "generated_utc",
]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def wav_info(path: Path) -> tuple[int, int, int, float]:
    with wave.open(str(path), "rb") as stream:
        channels = stream.getnchannels()
        sample_rate = stream.getframerate()
        frames = stream.getnframes()
    if sample_rate <= 0:
        raise ValueError("invalid or missing sample rate")
    return channels, sample_rate, frames, frames / sample_rate


def source_label(path: Path) -> str:
    try:
        return path.relative_to(ROOT).as_posix()
    except ValueError:
        return str(path)


def write_atomic(path: Path, rows: list[dict[str, str]]) -> None:
    temp = path.with_suffix(path.suffix + ".tmp")
    with temp.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
        stream.flush()
        os.fsync(stream.fileno())
    temp.replace(path)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", type=Path, required=True, help="Directory of decoded WAV files")
    parser.add_argument("--output", type=Path, help="CSV output; default: Анализ/Аудио/файлы/<dir>.asr.csv")
    parser.add_argument("--model", choices=("base", "small", "medium"), default="small")
    parser.add_argument("--language", choices=("auto", "ru", "en"), default="auto")
    parser.add_argument("--compute-type", choices=("int8", "float16", "float32"), default="int8")
    parser.add_argument("--beam-size", type=int, default=3)
    parser.add_argument("--cpu-threads", type=int, default=4)
    parser.add_argument("--min-duration", type=float, default=0.0)
    parser.add_argument("--recursive", action="store_true", help="Search subdirectories")
    parser.add_argument("--resume", action="store_true", help="Skip unchanged audio already transcribed")
    args = parser.parse_args()

    input_dir = args.input_dir.resolve()
    if not input_dir.is_dir():
        parser.error(f"Input directory does not exist: {input_dir}")
    model_dir = MODELS / f"faster-whisper-{args.model}"
    if not (model_dir / "model.bin").is_file():
        parser.error(f"Bundled model weights are missing: {model_dir}")
    if not SITE.is_dir():
        parser.error(f"Bundled faster-whisper runtime is missing: {SITE}")

    output = args.output
    if output is None:
        safe_name = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in input_dir.name)
        output = ROOT / "Анализ" / "Аудио" / "файлы" / f"{safe_name}.{args.model}.asr.csv"
    output = output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)

    wav_paths = input_dir.rglob("*") if args.recursive else input_dir.glob("*")
    files = sorted(path for path in wav_paths if path.is_file() and path.suffix.lower() == ".wav")
    if not files:
        parser.error(f"No WAV files found in {input_dir}; decode the bank/audio files first")

    previous: list[dict[str, str]] = []
    run_config = (f"faster-whisper-{args.model}", args.language, args.compute_type, str(args.beam_size))
    completed: set[tuple[str, str]] = set()
    rows_by_key: dict[tuple[str, str, str, str, str, str], dict[str, str]] = {}
    if args.resume and output.exists():
        with output.open("r", encoding="utf-8-sig", newline="") as stream:
            previous = list(csv.DictReader(stream))
        for row in previous:
            status = row.get("status")
            below_min = status == "below_min_duration" and float(row.get("duration_seconds") or 0) < args.min_duration
            cfg = (row.get("model", ""), row.get("requested_language", ""),
                   row.get("compute_type", ""), row.get("beam_size", ""))
            key = (row.get("source_path", ""), row.get("source_sha256", ""), *cfg)
            rows_by_key[key] = row
            if cfg == run_config and (status in {"candidate_review_required", "no_speech"} or below_min):
                completed.add((row.get("source_path", ""), row.get("source_sha256", "")))

    if not SITE.is_dir():
        raise SystemExit(f"ASR runtime is missing: {SITE}")
    sys.path.insert(0, str(SITE))
    dll_handles = []
    if hasattr(os, "add_dll_directory"):
        for candidate in (SITE / "ctranslate2", SITE / "av.libs", SITE / "numpy.libs"):
            if candidate.is_dir():
                dll_handles.append(os.add_dll_directory(str(candidate)))
    try:
        from faster_whisper import WhisperModel
    except Exception as exc:
        raise SystemExit(f"Could not load bundled faster-whisper runtime: {exc}") from exc

    model = WhisperModel(
        str(model_dir), device="cpu", compute_type=args.compute_type,
        cpu_threads=max(1, args.cpu_threads), local_files_only=True,
    )
    requested = None if args.language == "auto" else args.language
    print(f"files={len(files)} model={args.model} language={args.language} resume={args.resume}", flush=True)

    for index, path in enumerate(files, 1):
        label = source_label(path)
        file_hash = sha256(path)
        key = (label, file_hash)
        if key in completed:
            print(f"[{index}/{len(files)}] already transcribed: {path.name}", flush=True)
            continue
        now = datetime.now(timezone.utc).isoformat()
        row: dict[str, str] = {
            "source_path": label, "source_sha256": file_hash, "duration_seconds": "",
            "sample_rate_hz": "", "channels": "", "requested_language": args.language,
            "detected_language": "", "language_probability": "", "model": f"faster-whisper-{args.model}",
            "transcript": "", "segments_json": "[]", "status": "", "generated_utc": now,
        }
        try:
            channels, sample_rate, frames, duration = wav_info(path)
            row.update(channels=str(channels), sample_rate_hz=str(sample_rate),
                       duration_seconds=f"{duration:.3f}")
            if duration < args.min_duration:
                row["status"] = "below_min_duration"
            else:
                segments, info = model.transcribe(
                    str(path), language=requested, beam_size=args.beam_size, vad_filter=True,
                    condition_on_previous_text=False, temperature=0.0,
                )
                segment_rows = [
                    {"start": round(s.start, 3), "end": round(s.end, 3), "text": s.text.strip(),
                     "avg_logprob": s.avg_logprob, "no_speech_prob": s.no_speech_prob}
                    for s in segments
                ]
                row.update(
                    detected_language=info.language,
                    language_probability=f"{info.language_probability:.4f}",
                    transcript=" ".join(s["text"] for s in segment_rows).strip(),
                    segments_json=json.dumps(segment_rows, ensure_ascii=False, separators=(",", ":")),
                    status="candidate_review_required" if segment_rows else "no_speech",
                )
        except Exception as exc:
            row["status"] = f"error_{type(exc).__name__}: {exc}"

        full_key = (label, file_hash, *run_config)
        rows_by_key[full_key] = row
        rows = sorted(rows_by_key.values(), key=lambda r: r.get("source_path", ""))
        write_atomic(output, rows)
        text_preview = row["transcript"].replace("\n", " ")[:80]
        print(f"[{index}/{len(files)}] {row['status']} {row['detected_language']} {path.name}: {text_preview}", flush=True)

    print(f"saved={output} rows={len(rows_by_key)}")
    print("ASR output is a draft; listen to the WAV before accepting the transcript.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
