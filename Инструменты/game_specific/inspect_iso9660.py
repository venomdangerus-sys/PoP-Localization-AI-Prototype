#!/usr/bin/env python3
"""Read-only ISO-9660 inventory for the Sands of Time PS3 donor disc.

This deliberately inventories only ISO-9660 descriptors/directories; it does
not alter or extract the supplied ISO. It supports primary and Joliet trees.
"""
from __future__ import annotations

import argparse
import json
import struct
from pathlib import Path

SECTOR = 2048


def both_u32(buf: bytes, offset: int) -> tuple[int, int]:
    return struct.unpack_from("<I", buf, offset)[0], struct.unpack_from(">I", buf, offset + 4)[0]


def text_name(raw: bytes, joliet: bool) -> str:
    if raw in (b"\0", b"\1"):
        return "." if raw == b"\0" else ".."
    if joliet:
        name = raw.decode("utf-16-be", errors="replace")
    else:
        name = raw.decode("ascii", errors="replace")
    if ";" in name:
        name = name.rsplit(";", 1)[0]
    return name.rstrip(".")


def record_info(record: bytes, joliet: bool) -> dict | None:
    if len(record) < 34 or not record[0]:
        return None
    name_len = record[32]
    if 33 + name_len > len(record):
        return None
    name_raw = record[33:33 + name_len]
    extent_le, extent_be = both_u32(record, 2)
    size_le, size_be = both_u32(record, 10)
    return {
        "name": text_name(name_raw, joliet),
        "extent_lba": extent_le,
        "extent_lba_be": extent_be,
        "size": size_le,
        "size_be": size_be,
        "directory": bool(record[25] & 0x02),
        "flags": record[25],
    }


def descriptors(f) -> list[dict]:
    found = []
    for lba in range(16, 64):
        f.seek(lba * SECTOR)
        block = f.read(SECTOR)
        if len(block) != SECTOR or block[1:6] != b"CD001":
            break
        kind = block[0]
        if kind in (1, 2, 3):
            rec_len = block[156]
            root = record_info(block[156:156 + rec_len], kind == 2)
            found.append({
                "type": kind,
                "volume_id": block[40:72].decode("ascii", errors="replace").strip(),
                "logical_block_size": struct.unpack_from("<H", block, 128)[0],
                "root": root,
                "joliet_escape": block[88:91].hex() if kind == 2 else None,
            })
        if kind == 255:
            break
    return found


def read_directory(f, entry: dict) -> list[dict]:
    f.seek(entry["extent_lba"] * SECTOR)
    data = f.read(entry["size"])
    results = []
    pos = 0
    while pos < len(data):
        rec_len = data[pos]
        if rec_len == 0:
            pos = ((pos // SECTOR) + 1) * SECTOR
            continue
        info = record_info(data[pos:pos + rec_len], entry.get("joliet", False))
        if info and info["name"] not in (".", ".."):
            results.append(info)
        pos += rec_len
    return results


def inventory(f, descriptor: dict, max_depth: int) -> list[dict]:
    joliet = descriptor["type"] == 2
    root = dict(descriptor["root"] or {})
    root["name"] = ""
    root["joliet"] = joliet
    out = []
    seen = set()

    def visit(directory: dict, prefix: str, depth: int) -> None:
        key = (directory["extent_lba"], directory["size"])
        if key in seen:
            return
        seen.add(key)
        for item in read_directory(f, directory):
            path = f"{prefix}/{item['name']}" if prefix else item["name"]
            out.append({"path": path, **{k: item[k] for k in ("size", "extent_lba", "directory", "flags")}})
            if item["directory"] and depth < max_depth:
                item["joliet"] = joliet
                visit(item, path, depth + 1)

    visit(root, "", 0)
    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("iso", type=Path)
    parser.add_argument("--max-depth", type=int, default=12)
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    with args.iso.open("rb") as f:
        desc = descriptors(f)
        primary = next((d for d in desc if d["type"] == 1), None)
        joliet = next((d for d in desc if d["type"] == 2 and d["joliet_escape"] in ("2f4021", "2f433f", "2f2545")), None)
        selected = joliet or primary
        if not selected:
            raise SystemExit("No primary/Joliet ISO-9660 descriptor found")
        entries = inventory(f, selected, args.max_depth)
    report = {
        "iso": str(args.iso.resolve()),
        "bytes": args.iso.stat().st_size,
        "descriptors": desc,
        "selected_tree": "joliet" if selected["type"] == 2 else "primary",
        "entries": entries,
    }
    rendered = json.dumps(report, ensure_ascii=False, indent=2)
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(rendered + "\n", encoding="utf-8")
    else:
        print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
