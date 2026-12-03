#!/usr/bin/env python3
"""Extract Russian PCM from PS2 cinematics and match PS3 Bink durations.

This only creates aligned WAV source assets. It does not claim a PS3 Bink remux.
"""
import csv
import json
import subprocess
import os
import sys
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "analysis/ps2_sot_iso9660.json"
ISO = Path(os.environ.get("POP_PS2_ISO", ""))
EXTRACTOR = ROOT / "tools/Ubisoft-Int/Ubisoft INT/ubisoft_int.exe"
TMP = ROOT / "extracted/ps2_sot/cinematic_work"
OUTDIR = ROOT / "extracted/ps2_sot/russian_cinematics_wav"
OUT = ROOT / "analysis/ps2_russian_ps3_cinematic_alignment.csv"
PS3 = ROOT / "analysis/ps3_sot_video_audio_streams.csv"

def main():
    if not ISO.is_file():
        raise SystemExit("Set POP_PS2_ISO to the local PS2 ISO path.")
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    TMP.mkdir(parents=True, exist_ok=True)
    OUTDIR.mkdir(parents=True, exist_ok=True)
    entries = json.loads(MANIFEST.read_text(encoding="utf-8"))["entries"]
    movies = [x for x in entries if x["path"].startswith("CINE_") and x["path"].endswith(".INT")]
    with PS3.open(encoding="utf-8-sig", newline="") as f:
        ps3_rows = list(csv.DictReader(f))
    result = []
    for x in movies:
        name = x["path"]
        target = next((r for r in ps3_rows if Path(r["source_path"]).name == name), None)
        ps3_seconds = float(target["video_seconds"]) if target and target["video_seconds"] else None
        dst = OUTDIR / (Path(name).stem + "_RU.wav")
        if not dst.exists() or dst.stat().st_size <= 44:
            video = TMP / name
            folder = TMP / Path(name).stem
            if not folder.exists():
                with ISO.open("rb") as source, video.open("wb") as out:
                    source.seek(int(x["extent_lba"]) * 2048)
                    remaining = int(x["size"])
                    while remaining:
                        chunk = source.read(min(8 * 1024 * 1024, remaining))
                        if not chunk:
                            raise EOFError(name)
                        out.write(chunk)
                        remaining -= len(chunk)
                proc = subprocess.run([str(EXTRACTOR), "-e", str(video)], capture_output=True,
                                      text=True, errors="replace", timeout=300)
                if proc.returncode:
                    raise RuntimeError(f"{name}: {proc.stdout} {proc.stderr}")
            pcm = next(folder.glob("[[]000[]] *.pcm"))
            with pcm.open("rb") as source, wave.open(str(dst), "wb") as out:
                out.setnchannels(2)
                out.setsampwidth(2)
                out.setframerate(48000)
                while chunk := source.read(8 * 1024 * 1024):
                    out.writeframesraw(chunk)
            # Temp files are all immediate children of our fixed workspace folder.
            for p in folder.iterdir():
                if p.is_file():
                    p.unlink()
            folder.rmdir()
            video.unlink()
        with wave.open(str(dst)) as wav:
            seconds = wav.getnframes() / wav.getframerate()
        row = {"scene": name, "ps2_iso": str(ISO), "ps2_lba": x["extent_lba"],
               "ps2_bytes": x["size"], "russian_pcm_slot": 0,
               "russian_wav": str(dst), "russian_wav_seconds": round(seconds, 6),
               "ps3_bink": target["source_path"] if target else "",
               "ps3_english_stream_index": 1 if target else "",
               "ps3_bink_audio_track_id": 0 if target else "",
               "ps3_video_seconds": round(ps3_seconds, 6) if ps3_seconds else "",
               "difference_seconds": round(seconds - ps3_seconds, 6) if ps3_seconds else "",
               "status": ("wav_prepared_timing_matched" if ps3_seconds and abs(seconds-ps3_seconds) <= 0.1
                          else "wav_prepared_needs_timing_review")}
        result.append(row)
        print(f"{name}: RU={seconds:.3f}s PS3={ps3_seconds:.3f}s diff={seconds-ps3_seconds:.3f}s", flush=True)
    with OUT.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=result[0].keys())
        writer.writeheader()
        writer.writerows(result)
    print(OUT)

if __name__ == "__main__":
    main()
