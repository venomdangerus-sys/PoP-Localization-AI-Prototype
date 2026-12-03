#!/usr/bin/env python3
"""Re-verify existing localized media after moving its staging directory."""
from __future__ import annotations
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools/asr_temp/asr_site"))
import av

REPORT = ROOT / "analysis/cinematic_language_stripping.csv"

def inspect(path: Path) -> tuple[list[int], float]:
    with av.open(str(path)) as c:
        ids = [int(s.id) for s in c.streams.audio]
        duration = float(c.duration / 1_000_000) if c.duration else 0.0
    return ids, duration

rows = list(csv.DictReader(REPORT.open(encoding="utf-8-sig", newline="")))
for row in rows:
    source = Path(row["source_path"])
    moved = Path(row["output_path"].replace("stage\\localized_media_bilingual\\", "stage\\localized_media_ru\\"))
    try:
        src_ids, src_duration = inspect(source)
        out_ids, out_duration = inspect(moved)
        expected = [int(x) for x in row["removed_foreign_ids"].split(",") if x]
        ru_id = int(row["replaced_russian_id"])
        good = (moved.is_file() and ru_id in out_ids and not any(i in out_ids for i in expected)
                and abs(src_duration - out_duration) <= 0.002)
        row["source_track_ids"] = ",".join(map(str, src_ids))
        row["output_track_ids"] = ",".join(map(str, out_ids))
        row["output_path"] = str(moved)
        row["duration_seconds"] = f"{out_duration:.6f}"
        row["status"] = "stripped_verified" if good else "verification_failed_after_move"
    except Exception as exc:
        row["status"] = f"verification_error:{type(exc).__name__}:{exc}"
    print(f"{row['status']} {row['game']} {row['scene']}", flush=True)
with REPORT.open("w", encoding="utf-8-sig", newline="") as f:
    writer = csv.DictWriter(f, fieldnames=list(rows[0]) if rows else [])
    writer.writeheader(); writer.writerows(rows)
raise SystemExit(int(any(not r["status"].startswith("stripped_verified") for r in rows)))
