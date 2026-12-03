#!/usr/bin/env python3
"""Extract exact named payloads indexed by the PS2 SOT FAT sidecar."""
from __future__ import annotations

import argparse
import json
from pathlib import Path, PurePosixPath


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("manifest", type=Path, help="JSON from parse_ps2_fat_big.py")
    ap.add_argument("output", type=Path)
    ap.add_argument("names", nargs="+", help="Exact FAT names to extract")
    args = ap.parse_args()
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    big_path = Path(manifest["big"])
    entries = {row["name"].casefold(): row for row in manifest["entries"]}
    with big_path.open("rb") as src:
        for name in args.names:
            row = entries.get(name.casefold())
            if row is None:
                raise SystemExit(f"FAT entry not found: {name}")
            src.seek(row["data_offset"])
            payload = src.read(row["data_size"])
            if len(payload) != row["data_size"]:
                raise SystemExit(f"short read for {name}: {len(payload)} / {row['data_size']}")
            target = args.output.joinpath(*PurePosixPath(row["name"]).parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(payload)
            print(f"{row['name']}\t{len(payload)}\t{target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
