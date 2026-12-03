#!/usr/bin/env python3
"""Verify a one-entry GEAR audio trial without modifying either archive."""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import struct
from pathlib import Path

SPEC = importlib.util.spec_from_file_location("gear_repacker", Path(__file__).with_name("repack_gear_payload.py"))
if SPEC is None or SPEC.loader is None:
    raise RuntimeError("could not load GEAR block reader")
gear = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(gear)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest().upper()


def read_index(path: Path):
    with path.open("rb") as f:
        if f.read(16) != gear.MAGIC:
            raise ValueError(f"bad GEAR signature: {path}")
        f.seek(24)
        count = struct.unpack("<I", f.read(4))[0]
        offsets_at = 32
        sizes_at = offsets_at + 8 * count
        crcs_at = sizes_at + 4 * count
        f.seek(offsets_at)
        offsets = list(struct.unpack("<" + "Q" * count, f.read(8 * count)))
        f.seek(sizes_at)
        sizes = list(struct.unpack("<" + "I" * count, f.read(4 * count)))
        f.seek(crcs_at)
        crcs = list(struct.unpack("<" + "I" * count, f.read(4 * count)))
    return count, offsets, sizes, crcs


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--source", type=Path, required=True)
    ap.add_argument("--trial", type=Path, required=True)
    ap.add_argument("--payload", type=Path, required=True)
    ap.add_argument("--crc", required=True)
    ap.add_argument("--output", type=Path, required=True)
    args = ap.parse_args()
    original = read_index(args.source)
    modified = read_index(args.trial)
    count, old_offsets, old_sizes, old_crcs = original
    new_count, new_offsets, new_sizes, new_crcs = modified
    if count != new_count or old_crcs != new_crcs:
        raise SystemExit("GEAR count or CRC table changed")
    key = int(args.crc.removeprefix("0x"), 16)
    indices = [i for i, crc in enumerate(old_crcs) if crc == key]
    if len(indices) != 1:
        raise SystemExit(f"expected one CRC {key:08x}, found {len(indices)}")
    index = indices[0]
    changed_offsets = [i for i, (a, b) in enumerate(zip(old_offsets, new_offsets)) if a != b]
    changed_sizes = [i for i, (a, b) in enumerate(zip(old_sizes, new_sizes)) if a != b]
    if changed_offsets != [index] or changed_sizes != [index]:
        raise SystemExit(f"unexpected index changes offsets={changed_offsets}, sizes={changed_sizes}")
    with args.trial.open("rb") as f:
        f.seek(new_offsets[index])
        compressed = f.read(new_sizes[index])
    blocks, tail = gear.split_blocks(compressed)
    payload = b"".join(data for _, data, _ in blocks)
    expected = args.payload.read_bytes()
    if payload != expected:
        raise SystemExit("decompressed trial entry differs from expected SB6 payload")
    if tail:
        raise SystemExit(f"unexpected {len(tail)} trailing bytes in updated entry")
    result = {
        "crc32": f"{key:08x}",
        "entry_index": index,
        "archive_entries": count,
        "changed_offset_indices": changed_offsets,
        "changed_size_indices": changed_sizes,
        "crc_table_unchanged": True,
        "updated_payload_exact": True,
        "updated_entry_blocks": len(blocks),
        "updated_payload_bytes": len(payload),
        "source_archive_bytes": args.source.stat().st_size,
        "trial_archive_bytes": args.trial.stat().st_size,
        "source_archive_sha256": sha256(args.source),
        "trial_archive_sha256": sha256(args.trial),
        "expected_payload_sha256": sha256(args.payload),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
