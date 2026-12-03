#!/usr/bin/env python3
"""Replace one fixed-size V5 stream inside an extracted SB6 payload."""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("v5enc", ROOT / "tools" / "encode_ubi_v5_ima.py")
if SPEC is None or SPEC.loader is None:
    raise RuntimeError("could not load V5 encoder")
mod = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(mod)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--payload", type=Path, required=True)
    parser.add_argument("--wav", type=Path, required=True)
    parser.add_argument("--offset", type=int, required=True)
    parser.add_argument("--bytes", type=int, required=True)
    parser.add_argument("--channels", type=int, choices=(1, 2), required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    output_norm = os.path.normcase(str(args.output.resolve()))
    inputs = {os.path.normcase(str(p.resolve())) for p in (args.payload, args.wav)}
    if output_norm in inputs:
        raise SystemExit("refusing to overwrite input SB6 payload or donor WAV")

    original = args.payload.read_bytes()
    start = args.offset
    end = start + args.bytes
    if start < 0 or end > len(original) or original[start] != 5:
        raise SystemExit("segment bounds/signature check failed; expected V5 at selected offset")
    target_frames = (args.bytes - (48 if args.channels == 1 else 68)) * (2 if args.channels == 1 else 1) + 10
    if target_frames < 11:
        raise SystemExit("target V5 segment is too small for its header/priming frames")
    source_channels = mod.read_pcm(args.wav, 48000, args.channels)
    source_frames = len(source_channels[0])
    channels = [mod.fit_frames(plane, target_frames) for plane in source_channels]
    fresh = mod.encode(channels)
    if len(fresh) != args.bytes:
        raise SystemExit(f"encoder made {len(fresh)} bytes; target slot is {args.bytes}")

    patched = bytearray(original)
    patched[start:end] = fresh
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(patched)
    report = {
        "source_payload": str(args.payload),
        "replacement_wav": str(args.wav),
        "output_payload": str(args.output),
        "audio_offset": start,
        "audio_bytes": args.bytes,
        "channels": args.channels,
        "sample_rate": 48000,
        "decoded_target_frames": target_frames,
        "payload_size_unchanged": len(patched) == len(original),
        "length_preserved": len(fresh) == args.bytes,
        "time_stretch_ratio": round(target_frames / source_frames, 8),
    }
    sidecar = args.output.with_suffix(args.output.suffix + ".patch_report.json")
    sidecar.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
