#!/usr/bin/env python3
"""Decode scanned PS3 SOT SB6 audio chunks to WAV for language/transcript mapping."""
from __future__ import annotations

import argparse
import csv
import subprocess
import wave
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).parents[1]
SCAN = ROOT / "analysis" / "ps3_sound_scan_map.csv"
OUTDIR = ROOT / "analysis" / "ps3_sound_segments_wav"
MANIFEST = ROOT / "analysis" / "ps3_sound_decode_map.csv"
DECODER = ROOT / "tools" / "DecUbiSnd_cli" / "DecUbiSnd.exe"
FIELDS = ["crc32_name", "segment_index", "audio_offset", "audio_bytes", "source_path",
          "wav_path", "sample_rate", "channels", "frames", "duration_seconds", "status", "detail"]


def decode(row: dict[str, str], min_bytes: int, outdir: Path) -> dict[str, str]:
    nbytes = int(row["audio_bytes"])
    name = f"{row['crc32_name']}_{int(row['segment_index']):02d}.wav"
    wav_path = outdir / name
    base = {k: row[k] for k in ("crc32_name", "segment_index", "audio_offset", "audio_bytes")}
    base.update(source_path=row["payload_path"], wav_path=str(wav_path), sample_rate="", channels="",
                frames="", duration_seconds="", status="", detail="")
    if nbytes < min_bytes:
        base.update(status="skipped_small", detail=f"segment below {min_bytes} bytes")
        return base
    if wav_path.exists() and wav_path.stat().st_size > 44:
        try:
            with wave.open(str(wav_path), "rb") as wav:
                frames, rate, channels = wav.getnframes(), wav.getframerate(), wav.getnchannels()
            base.update(sample_rate=str(rate), channels=str(channels), frames=str(frames),
                        duration_seconds=f"{frames/rate:.3f}", status="decoded_existing")
            return base
        except (wave.Error, OSError):
            wav_path.unlink(missing_ok=True)
    cmd = [str(DECODER), row["payload_path"], "--output", str(wav_path), "--wave", "--offset",
           row["audio_offset"], "--size", row["audio_bytes"], "--auto"]
    try:
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                              errors="replace", timeout=180, check=False)
        if proc.returncode != 0 or not wav_path.exists():
            base.update(status=f"decode_failed_{proc.returncode}", detail=proc.stdout.strip()[-500:])
            return base
        with wave.open(str(wav_path), "rb") as wav:
            frames, rate, channels = wav.getnframes(), wav.getframerate(), wav.getnchannels()
        base.update(sample_rate=str(rate), channels=str(channels), frames=str(frames),
                    duration_seconds=f"{frames/rate:.3f}", status="decoded")
    except Exception as exc:
        base.update(status=f"decode_error_{type(exc).__name__}", detail=str(exc))
    return base


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--min-bytes", type=int, default=8192)
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--scan-csv", type=Path, default=SCAN)
    ap.add_argument("--outdir", type=Path, default=OUTDIR)
    ap.add_argument("--manifest", type=Path, default=MANIFEST)
    args = ap.parse_args()
    args.outdir.mkdir(parents=True, exist_ok=True)
    with args.scan_csv.open(encoding="utf-8-sig", newline="") as f:
        scan_rows = [r for r in csv.DictReader(f) if r["scan_status"] == "audio_segment_detected"]
    old: dict[tuple[str, str], dict[str, str]] = {}
    if args.resume and args.manifest.exists():
        with args.manifest.open(encoding="utf-8-sig", newline="") as f:
            old = {(r["crc32_name"], r["segment_index"]): r for r in csv.DictReader(f)}
    todo = [r for r in scan_rows
            if (r["crc32_name"], r["segment_index"]) not in old
            or (old[(r["crc32_name"], r["segment_index"])]["status"] == "skipped_small"
                and int(r["audio_bytes"]) >= args.min_bytes)]
    redo_keys = {(r["crc32_name"], r["segment_index"]) for r in todo}
    results = [v for k, v in old.items() if k not in redo_keys]
    print(f"segments={len(scan_rows)} already_done={len(old)} remaining={len(todo)} min_bytes={args.min_bytes}", flush=True)
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futures = [pool.submit(decode, row, args.min_bytes, args.outdir) for row in todo]
        for i, fut in enumerate(as_completed(futures), 1):
            results.append(fut.result())
            if i % 50 == 0 or i == len(futures):
                print(f"processed {i}/{len(futures)}", flush=True)
    results.sort(key=lambda r: (r["crc32_name"], int(r["segment_index"])))
    with args.manifest.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(results)
    counts: dict[str, int] = {}
    for row in results:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    print(f"results={counts} output={args.manifest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
