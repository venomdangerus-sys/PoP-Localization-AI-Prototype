#!/usr/bin/env python3
"""Byte-compare an extracted ISO tree with every manifest extent."""
from __future__ import annotations

import argparse
import json
from pathlib import Path, PurePosixPath

SECTOR = 2048
BLOCK = 8 * 1024 * 1024


def safe_parts(raw: str) -> tuple[str, ...]:
    rel = PurePosixPath(raw.replace("\\", "/"))
    if rel.is_absolute() or not rel.parts or any(p in ("", ".", "..") for p in rel.parts):
        raise ValueError(f"unsafe ISO path: {raw!r}")
    return rel.parts


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("iso", type=Path)
    ap.add_argument("manifest", type=Path)
    ap.add_argument("tree", type=Path)
    args = ap.parse_args()
    root = args.tree.resolve()
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    files = [e for e in manifest["entries"] if not e["directory"]]
    checked = checked_bytes = 0
    with args.iso.open("rb") as source:
        for entry in files:
            target = root.joinpath(*safe_parts(entry["path"]))
            if not target.resolve().is_relative_to(root) or not target.is_file():
                raise SystemExit(f"missing or unsafe extracted file: {entry['path']}")
            expected_size = int(entry["size"])
            if target.stat().st_size != expected_size:
                raise SystemExit(f"size mismatch: {entry['path']}")
            source.seek(int(entry["extent_lba"]) * SECTOR)
            remaining = expected_size
            with target.open("rb") as actual:
                while remaining:
                    amount = min(BLOCK, remaining)
                    expected = source.read(amount)
                    got = actual.read(amount)
                    if len(expected) != amount or got != expected:
                        raise SystemExit(f"content mismatch: {entry['path']}")
                    remaining -= amount
                    checked_bytes += amount
            checked += 1
            if checked % 100 == 0 or checked == len(files):
                print(f"VERIFY {checked}/{len(files)} files {checked_bytes} bytes", flush=True)
    print(f"PASS files={checked} bytes={checked_bytes}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
