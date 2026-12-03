#!/usr/bin/env python3
"""Classify all audio track IDs in selected Bink movies using a short ASR sample."""
from __future__ import annotations

import argparse
import csv
import io
import os
import sys
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools/asr_temp/asr_site"))
os.environ["HF_HOME"] = str(ROOT / "tools/asr_temp/model_cache")
import av
import numpy as np
from faster_whisper import WhisperModel


def sample(path: Path, track_id: int, seconds: float) -> tuple[bytes, float, dict]:
    with av.open(str(path)) as c:
        video = [(s.codec_context.name, str(s.average_rate), s.width, s.height)
                 for s in c.streams.video]
        s = next((x for x in c.streams.audio if x.id == track_id), None)
        if s is None:
            raise ValueError(f"missing track ID {track_id}")
        meta = {"stream_index": s.index, "track_id": s.id,
                "codec": s.codec_context.name,
                "sample_rate": s.codec_context.sample_rate,
                "channels": s.codec_context.channels,
                "video": str(video), "container_seconds": c.duration/1e6 if c.duration else ""}
        rs = av.AudioResampler(format="s16", layout="mono", rate=16000)
        chunks, n = [], 0
        for packet in c.demux(s):
            for frame in packet.decode():
                for f in rs.resample(frame):
                    data = f.to_ndarray().tobytes()
                    chunks.append(data); n += len(data)//2
                if n >= int(seconds*16000):
                    break
            if n >= int(seconds*16000):
                break
        pcm = b"".join(chunks)[:int(seconds*16000)*2]
    return pcm, len(pcm)/32000, meta


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("bink", nargs="+", type=Path)
    ap.add_argument("--seconds", type=float, default=20)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    fields = ["source_path", "sample_seconds", "track_id", "stream_index", "codec",
              "source_rate", "channels", "container_seconds", "language",
              "language_probability", "transcript_sample", "video_info", "status"]
    old = {}
    if args.out.exists():
        with args.out.open(encoding="utf-8-sig", newline="") as f:
            old = {(r["source_path"], r["track_id"]): r for r in csv.DictReader(f)}
    model = WhisperModel("base", device="cpu", compute_type="int8",
                         download_root=str(ROOT / "tools/asr_temp/model_cache"))
    rows = list(old.values())
    for path in args.bink:
        with av.open(str(path)) as c:
            ids = [s.id for s in c.streams.audio]
        for track_id in ids:
            key = (str(path), str(track_id))
            if key in old:
                continue
            row = {k: "" for k in fields}
            row.update(source_path=str(path), track_id=track_id,
                       sample_seconds=args.seconds, status="error")
            try:
                pcm, actual_seconds, meta = sample(path, track_id, args.seconds)
                row.update(sample_seconds=round(actual_seconds, 3),
                           stream_index=meta["stream_index"], codec=meta["codec"],
                           source_rate=meta["sample_rate"], channels=meta["channels"],
                           container_seconds=meta["container_seconds"], video_info=meta["video"])
                with io.BytesIO() as buf:
                    with wave.open(buf, "wb") as w:
                        w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes(pcm)
                    buf.seek(0)
                    temp = ROOT / "analysis" / "bink_track_probe.wav"
                    temp.write_bytes(buf.read())
                segments, info = model.transcribe(str(temp), beam_size=3, vad_filter=True,
                                                   condition_on_previous_text=False, temperature=0.0)
                row.update(language=info.language,
                           language_probability=round(info.language_probability, 4),
                           transcript_sample=" ".join(x.text.strip() for x in segments),
                           status="sampled")
            except Exception as exc:
                row["status"] = f"error_{type(exc).__name__}"
                row["transcript_sample"] = str(exc)
            rows.append(row)
            with args.out.open("w", encoding="utf-8-sig", newline="") as f:
                w = csv.DictWriter(f, fieldnames=fields); w.writeheader(); w.writerows(rows)
            print(f"{path.name} track={track_id} lang={row['language']} p={row['language_probability']} {row['transcript_sample'][:60]}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
