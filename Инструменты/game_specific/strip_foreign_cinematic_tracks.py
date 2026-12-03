#!/usr/bin/env python3
"""Copy localized Bink cinematics while stripping only confirmed foreign voice IDs."""
from __future__ import annotations

import csv
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools/asr_temp/asr_site"))
import av

RAD = ROOT / "tools/RADTools/installed/radvideo64.exe"
REPLACEMENTS = ROOT / "analysis/trilogy_cinematic_bink_replacements.csv"
SOT_ALIGNMENT = ROOT / "analysis/ps2_russian_ps3_cinematic_alignment.csv"
OUTROOT = ROOT / "stage/localized_media_ru"
REPORT = ROOT / "analysis/cinematic_language_stripping.csv"
FIELDS = ["game", "scene", "source_path", "source_track_ids", "replaced_russian_id",
          "removed_foreign_ids", "output_path", "output_track_ids", "duration_seconds",
          "status", "notes"]


def inspect(path: Path) -> tuple[list[int], float]:
    with av.open(str(path)) as c:
        ids = [int(s.id) for s in c.streams.audio]
        duration = float(c.duration / 1_000_000) if c.duration else 0.0
    return ids, duration


def strip_one(src: Path, dst: Path, track_id: int) -> None:
    proc = subprocess.run([str(RAD), "binkmix", str(src), "-", str(dst),
                           f"/t{track_id}", "/o", "/AutoClose"],
                          capture_output=True, text=True, errors="replace", timeout=900,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if proc.returncode != 0 or not dst.is_file():
        raise RuntimeError(f"BinkMix remove track {track_id} failed: {proc.returncode} "
                           f"{(proc.stdout + proc.stderr)[-500:]}")


def process(game: str, scene: str, source: Path, ru_id: int,
            foreign_ids: tuple[int, ...], notes: str) -> dict[str, str]:
    ids, duration = inspect(source)
    current = source
    removed: list[int] = []
    rel = Path(scene) if game == "POP_SOT" else Path("CINE") / scene
    target = OUTROOT / game / "VIDEO" / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    present_foreign = [tid for tid in foreign_ids if tid in ids]
    try:
        for i, tid in enumerate(present_foreign):
            dest = target if i == len(present_foreign) - 1 else target.with_suffix(f".tmp{i}.BIK")
            strip_one(current, dest, tid)
            if current != source and current.exists():
                current.unlink()
            current = dest
            removed.append(tid)
        if not present_foreign:
            target.write_bytes(source.read_bytes())
        out_ids, out_duration = inspect(target)
        if ru_id not in out_ids:
            raise RuntimeError(f"Russian replacement track {ru_id} missing from output")
        if abs(out_duration - duration) > 0.002:
            raise RuntimeError(f"video duration changed: {duration} -> {out_duration}")
        if any(tid in out_ids for tid in present_foreign):
            raise RuntimeError("one or more confirmed foreign language tracks remain")
        status = "stripped_verified"
        detail = notes
    except Exception as exc:
        status = f"error:{type(exc).__name__}:{exc}"
        detail = notes
        out_ids = []
        out_duration = 0.0
    return {"game": game, "scene": scene, "source_path": str(source),
            "source_track_ids": ",".join(map(str, ids)), "replaced_russian_id": str(ru_id),
            "removed_foreign_ids": ",".join(map(str, removed)), "output_path": str(target),
            "output_track_ids": ",".join(map(str, out_ids)),
            "duration_seconds": f"{out_duration:.6f}", "status": status, "notes": detail}


def main() -> int:
    rows: list[dict[str, str]] = []
    rep = list(csv.DictReader(REPLACEMENTS.open(encoding="utf-8-sig", newline="")))
    for row in rep:
        if row.get("status") != "mixed_verified_container":
            continue
        game, scene = row["game"], row["scene"]
        src = Path(row["output_path"])
        if game == "POP_WW":
            rows.append(process(game, scene, src, 1, (5, 9, 13, 17),
                                "Removed foreign locale IDs: 5=French (ASR probe), 9=Spanish and 13=Italian (slot-order inference), 17=German (ASR probe); ID1 now Russian."))
        elif game == "POP_TT":
            rows.append(process(game, scene, src, 1, (4, 8, 12, 16),
                                "Removed confirmed French/Spanish/Italian/German locale IDs 4/8/12/16; ID1 now Russian."))
    for row in csv.DictReader(SOT_ALIGNMENT.open(encoding="utf-8-sig", newline="")):
        if row.get("status") != "wav_prepared_timing_matched":
            continue
        scene = Path(row["ps3_bink"]).name
        src = ROOT / "stage/localized_media/POP_SOT/VIDEO" / scene
        if not src.is_file():
            continue
        rows.append(process("POP_SOT", scene, src, 0, (1, 2, 3, 4, 5),
                            "Removed confirmed EN/FR/ES/IT/DE/Korean locale streams 1-5 from this localized copy; ID0 now Russian."))
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    with REPORT.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader(); w.writerows(rows)
    for r in rows:
        print(f"{r['status']} {r['game']} {r['scene']} removed={r['removed_foreign_ids']} "
              f"kept={r['output_track_ids']}", flush=True)
    return int(any(not r["status"].startswith("stripped_verified") for r in rows))


if __name__ == "__main__":
    raise SystemExit(main())
