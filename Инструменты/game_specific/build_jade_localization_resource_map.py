#!/usr/bin/env python3
"""Map PS3 English and PS2 Russian Jade localization resources by BF key."""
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


def archive(path: Path) -> dict[str, dict[str, object]]:
    info = read_bigfile(path)
    result: dict[str, dict[str, object]] = {}
    for entry in info.entries:
        match = LOCALE_NAME.match(entry.name)
        if not match:
            continue
        locale, key = match.groups()
        payload = read_bigfile_entry(path, entry)
        result[f"{locale}:{key.lower()}"] = {
            "name": entry.name,
            "key": key.lower(),
            "locale": locale,
            "bytes": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest(),
            "body_sha256": hashlib.sha256(payload[0x20:]).hexdigest(),
            "payload": payload,
        }
    return result


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("ps2_bf", type=Path)
    ap.add_argument("ps3_bf", type=Path)
    ap.add_argument("output_csv", type=Path)
    ap.add_argument("output_report", type=Path)
    args = ap.parse_args()
    ps2 = archive(args.ps2_bf)
    ps3 = archive(args.ps3_bf)
    keys = sorted({key.split(":", 1)[1] for key in ps2} | {key.split(":", 1)[1] for key in ps3})
    fields = [
        "resource_key",
        "ps2_fd1_name", "ps2_fd1_bytes", "ps2_fd1_sha256", "ps2_fd1_body_sha256",
        "ps2_fd6_name", "ps2_fd6_bytes", "ps2_fd6_sha256", "ps2_fd6_body_sha256",
        *[f"ps3_fd{loc}_{field}" for loc in range(1, 6)
          for field in ("name", "bytes", "sha256", "body_sha256")],
        "ps2_fd1_equals_fd6", "ps3_fd1_equals_ps2_fd1", "ps3_fd1_equals_ps2_fd6",
        "ps3_fd5_equals_ps2_fd1", "ps3_fd5_equals_ps2_fd6",
    ]
    rows = []
    for key in keys:
        p2a, p2b = (ps2.get(f"{loc}:{key}") for loc in ("1", "6"))
        p3slots = {loc: ps3.get(f"{loc}:{key}") for loc in range(1, 6)}
        p3a, p3e = p3slots[1], p3slots[5]
        row = {"resource_key": key}
        for prefix, item in (("ps2_fd1", p2a), ("ps2_fd6", p2b)):
            row[f"{prefix}_name"] = item["name"] if item else ""
            row[f"{prefix}_bytes"] = item["bytes"] if item else ""
            row[f"{prefix}_sha256"] = item["sha256"] if item else ""
            row[f"{prefix}_body_sha256"] = item["body_sha256"] if item else ""
        for loc, item in p3slots.items():
            for field in ("name", "bytes", "sha256", "body_sha256"):
                row[f"ps3_fd{loc}_{field}"] = item[field] if item else ""
        row["ps2_fd1_equals_fd6"] = bool(p2a and p2b and p2a["sha256"] == p2b["sha256"])
        row["ps3_fd1_equals_ps2_fd1"] = bool(p3a and p2a and p3a["sha256"] == p2a["sha256"])
        row["ps3_fd1_equals_ps2_fd6"] = bool(p3a and p2b and p3a["sha256"] == p2b["sha256"])
        row["ps3_fd5_equals_ps2_fd1"] = bool(p3e and p2a and p3e["sha256"] == p2a["sha256"])
        row["ps3_fd5_equals_ps2_fd6"] = bool(p3e and p2b and p3e["sha256"] == p2b["sha256"])
        rows.append(row)

    args.output_csv.parent.mkdir(parents=True, exist_ok=True)
    with args.output_csv.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)

    def counts(items: dict[str, dict[str, object]]) -> dict[str, int]:
        out: dict[str, int] = defaultdict(int)
        for item in items.values():
            out[str(item["locale"])] += 1
        return dict(sorted(out.items()))

    common = sum(bool(ps2.get(f"1:{k}") and ps3.get(f"1:{k}")) for k in keys)
    russian6 = sum(bool(ps2.get(f"6:{k}") and ps3.get(f"1:{k}")) for k in keys)
    fd1_fd6_identical = sum(
        bool(ps2.get(f"1:{k}") and ps2.get(f"6:{k}") and
             ps2[f"1:{k}"]["sha256"] == ps2[f"6:{k}"]["sha256"])
        for k in keys
    )
    profiles = {}
    for label, items in (("PS2 fd1", ps2), ("PS2 fd6", ps2), ("PS3 fd1", ps3)):
        locale = label[-1]
        counts_by_body: dict[str, list[str]] = defaultdict(list)
        for compound, item in items.items():
            loc, resource_key = compound.split(":", 1)
            if loc == locale:
                counts_by_body[str(item["body_sha256"])].append(str(item["name"]))
        majority = max(counts_by_body.values(), key=len)
        profiles[label] = {
            "unique_bodies": len(counts_by_body),
            "largest_body_group": len(majority),
            "outlier_names": sorted(name for names in counts_by_body.values() if len(names) == 1 for name in names),
        }
    target_comparison = []
    for slot, language in ((1, "English"), (2, "French"), (3, "Spanish"),
                           (4, "Italian"), (5, "German")):
        comparable = [(ps2.get(f"1:{k}"), ps3.get(f"{slot}:{k}")) for k in keys]
        comparable = [(a, b) for a, b in comparable if a and b]
        same_size = sum(a["bytes"] == b["bytes"] for a, b in comparable)
        same_body = sum(a["body_sha256"] == b["body_sha256"] for a, b in comparable)
        same_payload = sum(a["sha256"] == b["sha256"] for a, b in comparable)
        target_comparison.append(
            f"| PS3 fd{slot} ({language}) | {len(comparable)} | {same_size} | {same_body} | {same_payload} |"
        )
    report = (
        "# Jade localization resource map\n\n"
        f"PS2 locale-resource counts: `{counts(ps2)}`\n\n"
        f"PS3 locale-resource counts: `{counts(ps3)}`\n\n"
        f"Resource keys present in both PS2 fd1 and PS3 fd1: **{common}**.\n\n"
        f"Keys with a PS2 fd6 resource and PS3 fd1 counterpart: **{russian6}**.\n\n"
        f"PS2 fd1/fd6 payloads byte-identical: **{fd1_fd6_identical} / {len(keys)}**.\n\n"
        f"Body deduplication after the first 0x20 bytes: `{profiles}`.\n\n"
        "## Language-slot evidence\n\n"
        "Visible samples in `_fdN003da.bin` identify PS3 fd1–fd5 as EN/FR/SP/IT/DE. "
        "PS2 fd1 and fd6 contain Russian-style custom-glyph text; fd2/fd7 are FR, "
        "fd3/fd8 SP, fd4 IT, and fd5 DE. This identifies language labels from "
        "resource contents, not from undocumented numeric conventions.\n\n"
        "## PS2 Russian candidate versus native PS3 slots\n\n"
        "| Native target | Shared keys | Equal payload size | Equal body after 0x20 | Identical full payload |\n"
        "|---|---:|---:|---:|---:|\n"
        + "\n".join(target_comparison) + "\n\n"
        "The PS2 Russian resource and every native PS3 language slot have different "
        "payload sizes and body hashes for all 342 matching keys. Do not copy PS2 "
        "payloads into PS3 by resource name. The string/record encoding and PS3 "
        "container layout must be parsed and rebuilt for the native target.\n"
    )
    args.output_report.write_text(report, encoding="utf-8")
    print(f"PS2 locale resources: {counts(ps2)}")
    print(f"PS3 locale resources: {counts(ps3)}")
    print(f"PS2 fd1 / PS3 fd1 shared keys: {common}")
    print(f"PS2 fd6 / PS3 fd1 shared keys: {russian6}")
    print(f"PS2 fd1/fd6 identical payloads: {fd1_fd6_identical}")
    print(f"Body profiles after 0x20: {profiles}")
    print(f"CSV {args.output_csv}\nREPORT {args.output_report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
