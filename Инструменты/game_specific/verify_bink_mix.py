#!/usr/bin/env python3
"""Inspect a mixed Bink file and export one chosen stream for speech QA."""
from __future__ import annotations

import argparse
import sys
import wave
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools/asr_temp/asr_site"))
import av


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("bink", type=Path)
    ap.add_argument("--track-id", type=int, required=True)
    ap.add_argument("--wav", type=Path, required=True)
    args = ap.parse_args()

    with av.open(str(args.bink)) as container:
        videos = [{"codec": s.codec_context.name, "frames": s.frames,
                   "rate": str(s.average_rate)} for s in container.streams.video]
        tracks = [{"index": s.index, "track_id": s.id,
                   "codec": s.codec_context.name,
                   "sample_rate": s.codec_context.sample_rate,
                   "channels": s.codec_context.channels}
                  for s in container.streams.audio]
        selected = next((s for s in container.streams.audio
                         if s.id == args.track_id), None)
        if selected is None:
            raise SystemExit(f"track ID {args.track_id} not found")
        resampler = av.AudioResampler(format="s16", layout="mono", rate=16000)
        args.wav.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(args.wav), "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(16000)
            for packet in container.demux(selected):
                for frame in packet.decode():
                    for reduced in resampler.resample(frame):
                        out.writeframes(reduced.to_ndarray().tobytes())
            for reduced in resampler.resample(None):
                out.writeframes(reduced.to_ndarray().tobytes())
        print({"container_duration_seconds": container.duration / 1e6
               if container.duration else None,
               "video": videos, "audio": tracks,
               "selected_track_id": args.track_id,
               "selected_seconds": wave.open(str(args.wav)).getnframes() / 16000,
               "wav": str(args.wav)})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
