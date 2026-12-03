#!/usr/bin/env python3
"""Extract one Bink audio track as PCM16 at its original rate/channel layout."""
from __future__ import annotations

import argparse
import wave
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools/asr_temp/asr_site"))
import av


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("bink", type=Path)
    ap.add_argument("--track-id", type=int, required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    with av.open(str(args.bink)) as c:
        s = next((x for x in c.streams.audio if x.id == args.track_id), None)
        if s is None:
            raise SystemExit(f"track {args.track_id} not found in {args.bink}")
        rate = int(s.codec_context.sample_rate)
        channels = int(s.codec_context.channels)
        layout = "stereo" if channels == 2 else "mono" if channels == 1 else s.codec_context.layout.name
        resampler = av.AudioResampler(format="s16", layout=layout, rate=rate)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(args.out), "wb") as out:
            out.setnchannels(channels)
            out.setsampwidth(2)
            out.setframerate(rate)
            for packet in c.demux(s):
                for frame in packet.decode():
                    for pcm in resampler.resample(frame):
                        out.writeframes(pcm.to_ndarray().tobytes())
            for pcm in resampler.resample(None):
                out.writeframes(pcm.to_ndarray().tobytes())
    with wave.open(str(args.out), "rb") as f:
        duration = f.getnframes() / f.getframerate()
    print({"source": str(args.bink), "track_id": args.track_id,
           "sample_rate": rate, "channels": channels, "duration_seconds": duration,
           "output": str(args.out), "bytes": args.out.stat().st_size})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
