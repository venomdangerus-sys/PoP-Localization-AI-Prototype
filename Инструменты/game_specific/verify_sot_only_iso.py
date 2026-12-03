#!/usr/bin/env python3
"""Verify SOT-only visibility and media payloads in a PS3 ISO."""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

from inspect_iso9660 import descriptors, inventory

SECTOR = 2048
VIDEO_NAMES = ["CINE_010.INT", "CINE_110.INT", "CINE_730.INT", "CINE_750.INT", "CINE_820.INT"]


def sha256_range(f, lba: int, size: int) -> str:
    h = hashlib.sha256()
    f.seek(lba * SECTOR)
    left = size
    while left:
        chunk = f.read(min(left, 8 * 1024 * 1024))
        if not chunk:
            raise ValueError("unexpected EOF in ISO extent")
        h.update(chunk)
        left -= len(chunk)
    return h.hexdigest().upper()


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(8 * 1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest().upper()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("iso", type=Path)
    ap.add_argument("original_disc_tree", type=Path)
    ap.add_argument("localized_sot_video_dir", type=Path)
    ap.add_argument("--sound", type=Path, help="optional expected replacement SOT SOUND.BF; default verifies native source SOUND.BF")
    args = ap.parse_args()

    if args.iso.stat().st_size % SECTOR:
        raise SystemExit("FAIL: ISO size is not sector-aligned")
    with args.iso.open("rb") as f:
        ds = descriptors(f)
        trees = []
        for typ in (1, 2):
            d = next((x for x in ds if x["type"] == typ), None)
            if not d:
                raise SystemExit(f"FAIL: ISO descriptor type {typ} missing")
            entries = inventory(f, d, 32)
            paths = [e["path"] for e in entries]
            bad = [p for p in paths if any(seg.upper() in ("POP_WW", "POP_TT") for seg in p.split("/"))]
            if bad:
                raise SystemExit(f"FAIL: WW/TT entries remain in tree {typ}: {bad[:5]}")
            if not any(p.upper() == "PS3_GAME/USRDIR/POP_SOT" for p in paths):
                raise SystemExit(f"FAIL: POP_SOT missing from tree {typ}")
            trees.append((typ, entries))

        primary = trees[0][1]
        by_path = {e["path"].upper(): e for e in primary}
        for name in VIDEO_NAMES:
            p = f"PS3_GAME/USRDIR/POP_SOT/VIDEO/{name}".upper()
            e = by_path.get(p)
            src = args.localized_sot_video_dir / name
            if not e or not src.is_file():
                raise SystemExit(f"FAIL: missing ISO or staged video {name}")
            if e["size"] != src.stat().st_size:
                raise SystemExit(f"FAIL: size mismatch {name}: ISO {e['size']} / staged {src.stat().st_size}")
            actual = sha256_range(f, e["extent_lba"], e["size"])
            expected = sha256_file(src)
            if actual != expected:
                raise SystemExit(f"FAIL: hash mismatch {name}")
            print(f"VIDEO PASS {name} bytes={e['size']} sha256={actual}")

        p830 = by_path["PS3_GAME/USRDIR/POP_SOT/VIDEO/CINE_830.INT"]
        original830 = args.original_disc_tree / "PS3_GAME/USRDIR/POP_SOT/VIDEO/CINE_830.INT"
        if p830["size"] != original830.stat().st_size or sha256_range(f, p830["extent_lba"], p830["size"]) != sha256_file(original830):
            raise SystemExit("FAIL: CINE_830 is not restored to the original PS3 file")
        print("VIDEO PASS CINE_830.INT original PS3 file restored")

        sound = by_path["PS3_GAME/USRDIR/POP_SOT/SOUND.BF"]
        expected_sound = args.sound or (args.original_disc_tree / "PS3_GAME/USRDIR/POP_SOT/SOUND.BF")
        if sound["size"] != expected_sound.stat().st_size or sha256_range(f, sound["extent_lba"], sound["size"]) != sha256_file(expected_sound):
            raise SystemExit("FAIL: SOT SOUND.BF differs from selected expected source")
        print(f"AUDIO PASS SOT SOUND.BF matches {expected_sound}")

    print(f"PASS ISO={args.iso} bytes={args.iso.stat().st_size}; primary+Joliet contain SOT and no WW/TT paths")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
