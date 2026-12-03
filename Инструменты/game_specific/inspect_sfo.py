#!/usr/bin/env python3
"""Print the string/integer keys from a PS3 PARAM.SFO file."""
import argparse
import json
import struct
from pathlib import Path


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("sfo", type=Path)
    ap.add_argument("--json", type=Path)
    args = ap.parse_args()
    blob = args.sfo.read_bytes()
    if blob[:4] != b"\x00PSF":
        raise SystemExit("Not a PARAM.SFO (missing 00 50 53 46 magic)")
    key_off, data_off = struct.unpack_from("<II", blob, 8)
    count = struct.unpack_from("<I", blob, 16)[0]
    result = {}
    for i in range(count):
        entry_off = 20 + 16 * i
        key_rel, fmt, length, _max_length, value_rel = struct.unpack_from("<HHIII", blob, entry_off)
        key = blob[key_off + key_rel:].split(b"\0", 1)[0].decode("ascii", "replace")
        raw = blob[data_off + value_rel:data_off + value_rel + length]
        if fmt == 0x0404 and len(raw) >= 4:
            value = struct.unpack_from("<I", raw)[0]
        elif fmt in (0x0204, 0x0004):
            value = raw.rstrip(b"\0").decode("utf-8", "replace")
        else:
            value = raw.hex()
        result[key] = value
    rendered = json.dumps(result, indent=2, ensure_ascii=False)
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
