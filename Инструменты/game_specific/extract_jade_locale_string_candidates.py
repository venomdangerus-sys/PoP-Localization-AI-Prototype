#!/usr/bin/env python3
"""Export ordered, byte-preserving strings from PS3 EN and PS2 RU Jade tables."""
from __future__ import annotations

import argparse
import csv
import hashlib
import re
import os
import sys
from collections import defaultdict
from pathlib import Path

bf_lab_root = Path(os.environ.get("POP_BF_LAB_ROOT", "")).expanduser()
if not bf_lab_root.is_dir():
    raise SystemExit("Set POP_BF_LAB_ROOT to the local bf_lab checkout directory.")
sys.path.insert(0, str(bf_lab_root))
from bf_lab.archives import read_bigfile, read_bigfile_entry  # noqa: E402

LOCALE_NAME = re.compile(r"^_fd([1-8])([0-9a-f]+\.bin)$", re.IGNORECASE)
ANCHOR = {("ps3", "1"): b"Pause", ("ps2", "1"): b"ZAY3A", ("ps2", "6"): b"ZAY3A"}


def is_string_segment(raw: bytes) -> bool:
    if len(raw) < 2:
        return False
    visible = sum(32 <= b < 127 or b in (9, 10, 13) for b in raw)
    has_ascii_alpha = any(65 <= b <= 90 or 97 <= b <= 122 for b in raw)
    return visible / len(raw) >= 0.68 and has_ascii_alpha


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("ps2_bf", type=Path)
    ap.add_argument("ps3_bf", type=Path)
    ap.add_argument("output_csv", type=Path)
    args = ap.parse_args()

    sources = (("ps2", "1", args.ps2_bf), ("ps2", "6", args.ps2_bf), ("ps3", "1", args.ps3_bf))
    rows: list[dict[str, object]] = []
    for platform, locale, path in sources:
        info = read_bigfile(path)
        grouped: dict[str, list[tuple[object, bytes]]] = defaultdict(list)
        for entry in info.entries:
            match = LOCALE_NAME.match(entry.name)
            if not match or match.group(1) != locale:
                continue
            payload = read_bigfile_entry(path, entry)
            body_hash = hashlib.sha256(payload[0x20:]).hexdigest()
            grouped[body_hash].append((entry, payload))

        anchor = ANCHOR[(platform, locale)]
        source_label = f"{platform}_fd{locale}"
        for body_hash, aliases in sorted(grouped.items(), key=lambda kv: (-len(kv[1]), kv[0])):
            entry, payload = sorted(aliases, key=lambda pair: pair[0].name)[0]
            start = payload.find(anchor, 0x20)
            if start < 0:
                print(f"NO_ANCHOR {entry.name} ({source_label})")
                continue
            pos = start
            ordinal = 0
            for raw in payload[start:].split(b"\0"):
                offset = pos
                pos += len(raw) + 1
                if not is_string_segment(raw):
                    continue
                ordinal += 1
                display = raw.decode("latin-1", "replace").replace("\r", r"\r").replace("\n", r"\n")
                rows.append({
                    "source": source_label,
                    "inferred_language": "Russian-style glyph/transliteration (sample-verified)" if platform == "ps2" else "English",
                    "resource_key": entry.name,
                    "alias_count_same_body": len(aliases),
                    "alias_resource_names": "|".join(sorted(a.name for a, _ in aliases)),
                    "payload_bytes": len(payload),
                    "body_sha256_after_0x20": body_hash,
                    "text_offset": offset,
                    "sequence_ordinal": ordinal,
                    "text_hex": raw.hex(),
                    "text_latin1_display": display,
                })
            print(f"{source_label} {entry.name}: aliases={len(aliases)} text_candidates={ordinal} anchor_offset=0x{start:x}")

    fields = ["source", "inferred_language", "resource_key", "alias_count_same_body", "alias_resource_names",
              "payload_bytes", "body_sha256_after_0x20", "text_offset", "sequence_ordinal", "text_hex", "text_latin1_display"]
    args.output_csv.parent.mkdir(parents=True, exist_ok=True)
    with args.output_csv.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    print(f"rows={len(rows)} CSV={args.output_csv}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
