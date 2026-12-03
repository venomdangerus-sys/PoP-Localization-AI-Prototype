#!/usr/bin/env python3
"""Extract every payload from a validated PS2 BIG/FAT manifest, preserving paths."""
from __future__ import annotations

import argparse
import json
from pathlib import Path, PurePosixPath


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("manifest", type=Path, help="JSON from parse_ps2_fat_big.py")
    ap.add_argument("output", type=Path, help="new, non-existing output directory")
    ap.add_argument("--skip-out-of-bounds", action="store_true",
                    help="Extract only entries whose ranges exist in the BIG; report skipped rows")
    args = ap.parse_args()
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    big_path = Path(manifest["big"])
    entries = manifest["entries"]
    if len(entries) != manifest["record_count"]:
        raise SystemExit("manifest entry count does not match record_count")
    if manifest.get("errors") or manifest.get("overlap_count"):
        raise SystemExit("refusing extraction: manifest has errors or overlaps")
    out_of_bounds = [r for r in entries if r.get("out_of_bounds") or
                     r["data_offset"] + r["data_size"] > manifest["big_bytes"]]
    if out_of_bounds and not args.skip_out_of_bounds:
        raise SystemExit(f"refusing partial extraction: {len(out_of_bounds)} FAT rows exceed BIG size; "
                         "use --skip-out-of-bounds only when that exclusion is intended")
    if not big_path.is_file() or big_path.stat().st_size != manifest["big_bytes"]:
        raise SystemExit("BIG file missing or size differs from manifest")
    if args.output.exists():
        raise SystemExit(f"refusing to overwrite existing output: {args.output}")
    args.output.mkdir(parents=True)
    total = 0
    with big_path.open("rb") as src:
        for row in entries:
            if row in out_of_bounds:
                continue
            rel = PurePosixPath(row["name"])
            if rel.is_absolute() or ".." in rel.parts or not rel.parts:
                raise SystemExit(f"unsafe FAT path: {row['name']!r}")
            target = args.output.joinpath(*rel.parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            src.seek(row["data_offset"])
            payload = src.read(row["data_size"])
            if len(payload) != row["data_size"]:
                raise SystemExit(f"short read for {row['name']}: {len(payload)} / {row['data_size']}")
            target.write_bytes(payload)
            total += len(payload)
    print(f"PASS entries={len(entries)-len(out_of_bounds)} skipped_out_of_bounds={len(out_of_bounds)} "
          f"bytes={total} output={args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
