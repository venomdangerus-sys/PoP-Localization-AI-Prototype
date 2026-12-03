#!/usr/bin/env python3
"""Extract and ASR-check selected audio IDs from one PS3 Bink cinematic."""
import argparse
import csv
import os
import sys
import wave
from pathlib import Path

ap = argparse.ArgumentParser()
ap.add_argument("--site", type=Path, required=True)
ap.add_argument("--cache", type=Path, required=True)
ap.add_argument("--video", type=Path, required=True)
ap.add_argument("--ids", type=int, nargs="+", required=True)
ap.add_argument("--out-dir", type=Path, required=True)
ap.add_argument("--report", type=Path, required=True)
a = ap.parse_args()
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(a.site.resolve()))
os.environ["HF_HOME"] = str(a.cache.resolve())
os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
import av
from faster_whisper import WhisperModel

a.out_dir.mkdir(parents=True, exist_ok=True)
report_rows = []
model = WhisperModel("base", device="cpu", compute_type="int8", download_root=str(a.cache.resolve()))
for track_id in a.ids:
    wav_path = a.out_dir / f"{a.video.stem}_track{track_id}.wav"
    with av.open(str(a.video)) as container:
        stream = next((s for s in container.streams.audio if int(s.id) == track_id), None)
        if stream is None:
            print(f"track={track_id} missing")
            report_rows.append({"game":"POP_WW","scene":a.video.name,"track_id":track_id,
                                "language":"missing","language_probability":"","wav_path":"","transcript":""})
            continue
        resampler = av.AudioResampler(format="s16", layout="mono", rate=16000)
        with wave.open(str(wav_path), "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000)
            for packet in container.demux(stream):
                for frame in packet.decode():
                    for output in resampler.resample(frame):
                        w.writeframes(output.to_ndarray().tobytes())
            for output in resampler.resample(None):
                w.writeframes(output.to_ndarray().tobytes())
    segments, info = model.transcribe(str(wav_path), beam_size=3, vad_filter=True,
                                      condition_on_previous_text=False, temperature=0.0)
    transcript = " ".join(s.text.strip() for s in segments).strip()
    print(f"track={track_id} language={info.language} probability={info.language_probability:.4f}")
    print(f"transcript={transcript}")
    report_rows.append({"game":"POP_WW","scene":a.video.name,"track_id":track_id,
                        "language":info.language,"language_probability":f"{info.language_probability:.4f}",
                        "wav_path":str(wav_path),"transcript":transcript})
a.report.parent.mkdir(parents=True, exist_ok=True)
with a.report.open("w", encoding="utf-8-sig", newline="") as f:
    w=csv.DictWriter(f,fieldnames=["game","scene","track_id","language","language_probability","wav_path","transcript"])
    w.writeheader(); w.writerows(report_rows)
