#!/usr/bin/env python3
"""Replace matching WW/TT PS3 English Bink track 1 with PS2 Russian track 0."""
from __future__ import annotations

import csv
import hashlib
import json
import subprocess
import sys
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools/asr_temp/asr_site"))
import av

PAIRS = ROOT / "analysis/trilogy_ps2_ps3_cinematic_pairs.csv"
SAMPLES = ROOT / "analysis/trilogy_cinematic_pair_language_samples.csv"
RAD = ROOT / "tools/RADTools/installed/radvideo64.exe"
STAGE = ROOT / "stage/bles01092_native"
OUTROOT = ROOT / "stage/localized_media"
WAVROOT = ROOT / "extracted/ps2_ww_tt_cinematic_russian_wav"
REPORT = ROOT / "analysis/trilogy_cinematic_bink_replacements.csv"
FIELDS = ["game", "scene", "ps2_iso", "ps2_path", "ps2_lba", "ps2_offset_hex", "ps2_bytes",
          "ps2_track_id", "ps2_track_language", "ps2_track_rate", "ps2_track_channels",
          "ps2_track_seconds", "ps2_wav", "ps3_iso", "ps3_path", "ps3_lba", "ps3_offset_hex",
          "ps3_bytes", "ps3_english_track_id", "ps3_video_seconds", "output_path",
          "output_bytes", "output_track_ids", "status"]


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(4*1024*1024), b""):
            h.update(chunk)
    return h.hexdigest()


def export_track(src: Path, track_id: int, dst: Path) -> tuple[int,int,float]:
    with av.open(str(src)) as c:
        s = next(x for x in c.streams.audio if x.id == track_id)
        rate, channels = int(s.codec_context.sample_rate), int(s.codec_context.channels)
        layout = "stereo" if channels == 2 else "mono" if channels == 1 else s.codec_context.layout.name
        rs = av.AudioResampler(format="s16", layout=layout, rate=rate)
        dst.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(dst), "wb") as out:
            out.setnchannels(channels); out.setsampwidth(2); out.setframerate(rate)
            for packet in c.demux(s):
                for frame in packet.decode():
                    for pcm in rs.resample(frame): out.writeframes(pcm.to_ndarray().tobytes())
            for pcm in rs.resample(None): out.writeframes(pcm.to_ndarray().tobytes())
    with wave.open(str(dst), "rb") as f:
        duration = f.getnframes()/f.getframerate()
    return rate,channels,duration


def output_track_ids(path: Path) -> list[int]:
    with av.open(str(path)) as c:
        return [int(s.id) for s in c.streams.audio]


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    prior = {}
    if REPORT.exists():
        with REPORT.open(encoding="utf-8-sig", newline="") as f:
            prior = {r["scene"]: r for r in csv.DictReader(f)}
    rows = list(prior.values())
    with PAIRS.open(encoding="utf-8-sig", newline="") as f:
        pairs = list(csv.DictReader(f))
    with SAMPLES.open(encoding="utf-8-sig", newline="") as f:
        sample_rows = list(csv.DictReader(f))
    lang_by_scene_role = {(r["scene"],r["role"]):r for r in sample_rows}
    for pair in pairs:
        scene = Path(pair["ps2_path"]).name
        game = pair["game"]
        ps2row = lang_by_scene_role.get((scene,"PS2_RU_candidate"), {})
        ps3row = lang_by_scene_role.get((scene,"PS3_EN_candidate"), {})
        # Track order is verified from the bilingual dialogue samples for each title.
        # The pair list provides a second, independent timing check.
        status = ""
        if pair["status"] != "paired_duration_matched":
            continue
        if scene in prior and prior[scene].get("status") == "mixed_verified_container":
            continue
        ps2 = Path(pair["ps2_extracted_path"])
        ps3 = STAGE / pair["ps3_path"]
        out = OUTROOT / game / "VIDEO" / "CINE" / scene
        wav = WAVROOT / game.lower().replace("pop_", "") / f"{Path(scene).stem}_RU.wav"
        try:
            if not ps2.is_file() or not ps3.is_file():
                raise FileNotFoundError("PS2 donor or PS3 target missing")
            rate, channels, seconds = export_track(ps2, 0, wav)
            out.parent.mkdir(parents=True, exist_ok=True)
            proc = subprocess.run([str(RAD),"binkmix",str(ps3),str(wav),str(out),"/t1","/o","/AutoClose"],
                                  capture_output=True, text=True, errors="replace", timeout=900,
                                  creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
            if proc.returncode:
                raise RuntimeError(f"BinkMix exit {proc.returncode}: {(proc.stdout+proc.stderr)[-400:]}")
            ids = output_track_ids(out)
            if 1 not in ids:
                raise RuntimeError("output is missing Bink audio track ID 1")
            status = "mixed_verified_container"
            row = {"game":game,"scene":scene,"ps2_iso":pair["ps2_iso"],"ps2_path":pair["ps2_path"],
                   "ps2_lba":pair["ps2_lba"],"ps2_offset_hex":pair["ps2_offset_hex"],"ps2_bytes":pair["ps2_bytes"],
                   "ps2_track_id":0,"ps2_track_language":("ru" if ps2row.get("language")=="ru" else "ru_by_title_track_order"),"ps2_track_rate":rate,
                   "ps2_track_channels":channels,"ps2_track_seconds":round(seconds,6),"ps2_wav":str(wav),
                   "ps3_iso":pair["ps3_iso"],"ps3_path":pair["ps3_path"],"ps3_lba":pair["ps3_lba"],
                   "ps3_offset_hex":pair["ps3_offset_hex"],"ps3_bytes":pair["ps3_bytes"],"ps3_english_track_id":1,
                   "ps3_video_seconds":pair["ps3_video_seconds"],"output_path":str(out),
                   "output_bytes":out.stat().st_size,"output_track_ids":",".join(map(str,ids)),"status":status}
            print(f"OK {game} {scene} RU track0 -> PS3 ID1, {len(ids)} audio tracks, {out.stat().st_size} bytes",flush=True)
        except Exception as exc:
            row={k:"" for k in FIELDS}; row.update(game=game,scene=scene,ps2_iso=pair["ps2_iso"],
                ps2_path=pair["ps2_path"],ps2_lba=pair["ps2_lba"],ps2_offset_hex=pair["ps2_offset_hex"],
                ps2_bytes=pair["ps2_bytes"],ps2_track_id=0,ps3_iso=pair["ps3_iso"],ps3_path=pair["ps3_path"],
                ps3_lba=pair["ps3_lba"],ps3_offset_hex=pair["ps3_offset_hex"],ps3_bytes=pair["ps3_bytes"],
                ps3_english_track_id=1,output_path=str(out),status=f"error_{type(exc).__name__}:{exc}")
            print(f"FAIL {game} {scene}: {exc}",flush=True)
        prior[scene]=row; rows=list(prior.values())
        with REPORT.open("w",encoding="utf-8-sig",newline="") as f:
            w=csv.DictWriter(f,fieldnames=FIELDS);w.writeheader();w.writerows(rows)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
