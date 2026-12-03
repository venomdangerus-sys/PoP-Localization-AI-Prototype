#!/usr/bin/env python3
"""Extract selected files from a previously inventoried ISO-9660 image.

The source image is opened read-only; only paths recorded in the inventory are
written under the explicitly supplied output directory.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

SECTOR = 2048


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("iso", type=Path)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("paths", nargs="+", help="Exact paths from the manifest")
    args = parser.parse_args()

    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    by_path = {entry["path"].casefold(): entry for entry in manifest["entries"]}
    args.output.mkdir(parents=True, exist_ok=True)
    total = 0
    with args.iso.open("rb") as source:
        for requested in args.paths:
            entry = by_path.get(requested.replace("\\", "/").casefold())
            if entry is None:
                raise SystemExit(f"Path not present in manifest: {requested}")
            if entry["directory"]:
                raise SystemExit(f"Cannot extract directory: {requested}")
            source.seek(entry["extent_lba"] * SECTOR)
            data = source.read(entry["size"])
            if len(data) != entry["size"]:
                raise SystemExit(f"Short read for {requested}: {len(data)} of {entry['size']}")
            target = args.output.joinpath(*entry["path"].split("/"))
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            print(f"{entry['path']}\t{len(data)}\t{target}")
            total += len(data)
    print(f"EXTRACTED {len(args.paths)} files, {total} bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
