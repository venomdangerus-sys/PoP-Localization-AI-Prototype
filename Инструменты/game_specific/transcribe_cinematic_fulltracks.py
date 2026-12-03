#!/usr/bin/env python3
"""Full-track ASR for extracted PS2 Russian and PS3 English WW/TT cinematics."""
from __future__ import annotations
import argparse, csv, hashlib, os, sys, wave
from pathlib import Path

FIELDS = ["source_wav", "game", "scene", "source_platform", "expected_language",
          "sample_rate_hz", "channels", "frames", "duration_seconds", "wav_sha256",
          "language", "language_probability", "transcript"]

def digest(path: Path) -> str:
    h=hashlib.sha256()
    with path.open("rb") as f:
        for b in iter(lambda:f.read(1024*1024),b""): h.update(b)
    return h.hexdigest()

def main() -> int:
    ap=argparse.ArgumentParser()
    ap.add_argument("--site",type=Path,required=True)
    ap.add_argument("--cache",type=Path,required=True)
    ap.add_argument("--ps2-ru",type=Path,required=True)
    ap.add_argument("--ps3-en",type=Path,required=True)
    ap.add_argument("--out",type=Path,required=True)
    ap.add_argument("--resume",action="store_true")
    a=ap.parse_args()
    sys.path.insert(0,str(a.site.resolve()))
    a.cache.mkdir(parents=True,exist_ok=True);a.out.parent.mkdir(parents=True,exist_ok=True)
    os.environ["HF_HOME"]=str(a.cache.resolve());os.environ["HF_HUB_DISABLE_TELEMETRY"]="1"
    from faster_whisper import WhisperModel
    model=WhisperModel("base",device="cpu",compute_type="int8",download_root=str(a.cache.resolve()))
    specs=[]
    for root,platform,expected in [(a.ps2_ru,"PS2","ru"),(a.ps3_en,"PS3","en")]:
        for p in sorted(root.rglob("*.wav")):
            game="POP_TT" if "\\tt\\" in str(p).lower() else "POP_WW"
            specs.append((p,game,platform,expected))
    done=set()
    if a.resume and a.out.exists():
        with a.out.open(encoding="utf-8-sig",newline="") as f: done={r["source_wav"] for r in csv.DictReader(f)}
    mode="a" if done else "w"
    with a.out.open(mode,encoding="utf-8-sig",newline="") as f:
        w=csv.DictWriter(f,fieldnames=FIELDS)
        if not done:w.writeheader()
        todo=[x for x in specs if str(x[0]) not in done]
        for i,(p,game,platform,expected) in enumerate(todo,1):
            with wave.open(str(p),"rb") as wav:
                frames,rate,ch=wav.getnframes(),wav.getframerate(),wav.getnchannels()
            segments,info=model.transcribe(str(p),beam_size=3,vad_filter=True,
                condition_on_previous_text=False,temperature=0.0)
            transcript=" ".join(s.text.strip() for s in segments).strip()
            row={"source_wav":str(p),"game":game,"scene":p.stem.removesuffix("_RU").removesuffix("_EN"),
                 "source_platform":platform,"expected_language":expected,"sample_rate_hz":rate,
                 "channels":ch,"frames":frames,"duration_seconds":f"{frames/rate:.3f}",
                 "wav_sha256":digest(p),"language":info.language,
                 "language_probability":f"{info.language_probability:.4f}","transcript":transcript}
            w.writerow(row);f.flush()
            print(f"{i}/{len(todo)} {game} {row['scene']} expected={expected} detected={info.language} "
                  f"p={info.language_probability:.3f} chars={len(transcript)}",flush=True)
    print(f"input={len(specs)} existing={len(done)} output={a.out}")
    return 0

if __name__=="__main__": raise SystemExit(main())
