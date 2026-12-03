#!/usr/bin/env python3
"""Compare named Jade BF resources from the PS2 and PS3 SOT releases."""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import defaultdict
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("ps2_bf", type=Path)
    parser.add_argument("ps3_bf", type=Path)
    parser.add_argument("--tool-root", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    sys.path.insert(0, str(args.tool_root))
    from bf_lab.archives import read_bigfile, read_bigfile_entry

    a_info = read_bigfile(args.ps2_bf)
    b_info = read_bigfile(args.ps3_bf)
    a_by_name: dict[str, list] = defaultdict(list)
    b_by_name: dict[str, list] = defaultdict(list)
    for item in a_info.entries:
        a_by_name[item.name.casefold()].append(item)
    for item in b_info.entries:
        b_by_name[item.name.casefold()].append(item)

    common = sorted(a_by_name.keys() & b_by_name.keys())
    exact = 0
    errors = []
    changed = []
    for name in common:
        # Duplicate logical names are rare; compare each occurrence in archive order.
        for index, (a, b) in enumerate(zip(a_by_name[name], b_by_name[name])):
            try:
                a_data = read_bigfile_entry(args.ps2_bf, a)
                b_data = read_bigfile_entry(args.ps3_bf, b)
            except Exception as exc:
                errors.append({"name": name, "occurrence": index, "error": repr(exc)})
                continue
            same = a_data == b_data
            if same:
                exact += 1
            elif len(changed) < 250:
                changed.append({
                    "name": name,
                    "occurrence": index,
                    "ps2_decoded_size": len(a_data),
                    "ps3_decoded_size": len(b_data),
                    "ps2_sha256": hashlib.sha256(a_data).hexdigest(),
                    "ps3_sha256": hashlib.sha256(b_data).hexdigest(),
                    "ps2_compressed": a.compressed,
                    "ps3_compressed": b.compressed,
                })

    report = {
        "ps2": {"path": str(args.ps2_bf), "bytes": args.ps2_bf.stat().st_size, "version": a_info.version, "entries": len(a_info.entries)},
        "ps3": {"path": str(args.ps3_bf), "bytes": args.ps3_bf.stat().st_size, "version": b_info.version, "entries": len(b_info.entries)},
        "unique_names": {"ps2": len(a_by_name), "ps3": len(b_by_name), "common": len(common)},
        "paired_common_entries": sum(min(len(a_by_name[n]), len(b_by_name[n])) for n in common),
        "identical_decoded_payloads": exact,
        "different_or_error": sum(min(len(a_by_name[n]), len(b_by_name[n])) for n in common) - exact,
        "first_250_differences": changed,
        "decode_errors": errors,
    }
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("ps2", "ps3", "unique_names", "paired_common_entries", "identical_decoded_payloads", "different_or_error")}, indent=2))
    print(f"report: {args.report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
