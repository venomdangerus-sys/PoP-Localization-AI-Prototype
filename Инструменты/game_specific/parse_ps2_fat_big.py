#!/usr/bin/env python3
"""Inventory the variable-length FAT index used beside PS2 SOT BIG files."""
from __future__ import annotations

import argparse
import json
import struct
from collections import Counter
from pathlib import Path


def parse_fat(fat_path: Path, big_path: Path) -> dict:
    raw = fat_path.read_bytes()
    big_size = big_path.stat().st_size
    entries = []
    pos = 0
    errors = []
    while pos < len(raw):
        if len(raw) - pos < 20:
            tail = raw[pos:]
            if tail.strip(b"\0"):
                errors.append({"offset": pos, "error": "nonzero short tail", "hex": tail.hex()})
            break
        self_pos, data_offset, data_size, flags, name_len = struct.unpack_from("<IIIII", raw, pos)
        if not name_len or name_len > len(raw) - pos - 20:
            if raw[pos:].strip(b"\0"):
                errors.append({"offset": pos, "error": f"invalid name length {name_len}"})
            break
        name_raw = raw[pos + 20:pos + 20 + name_len]
        name = name_raw.rstrip(b"\0").decode("ascii", "replace")
        row = {
            "fat_record_offset": pos,
            "self_offset_field": self_pos,
            "data_offset": data_offset,
            "data_size": data_size,
            "flags_or_unknown": flags,
            "name_length": name_len,
            "name": name,
        }
        if self_pos != pos:
            row["self_offset_mismatch"] = True
        if data_offset + data_size > big_size:
            row["out_of_bounds"] = True
        entries.append(row)
        pos += 20 + name_len

    suffixes = Counter(Path(e["name"]).suffix.lower() for e in entries)
    starts = sorted((e["data_offset"], e["data_offset"] + e["data_size"], e["name"]) for e in entries)
    overlaps = []
    for prev, curr in zip(starts, starts[1:]):
        if curr[0] < prev[1]:
            overlaps.append({"previous": prev, "next": curr})
    return {
        "fat": str(fat_path),
        "fat_bytes": len(raw),
        "big": str(big_path),
        "big_bytes": big_size,
        "record_count": len(entries),
        "parsed_bytes": pos,
        "unparsed_bytes": len(raw) - pos,
        "suffix_counts": dict(suffixes),
        "errors": errors,
        "overlap_count": len(overlaps),
        "overlaps_sample": overlaps[:20],
        "entries": entries,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("fat", type=Path)
    ap.add_argument("big", type=Path)
    ap.add_argument("--json", type=Path, required=True)
    args = ap.parse_args()
    result = parse_fat(args.fat, args.big)
    args.json.parent.mkdir(parents=True, exist_ok=True)
    args.json.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({k: result[k] for k in ("fat_bytes", "big_bytes", "record_count", "parsed_bytes", "unparsed_bytes", "suffix_counts", "errors", "overlap_count")}, indent=2, default=dict))
    print(f"report={args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
