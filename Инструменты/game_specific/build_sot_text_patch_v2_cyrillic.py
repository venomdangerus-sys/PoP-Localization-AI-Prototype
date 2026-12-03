#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Final combined SOT russification patch: text (using the NEW Cyrillic
font-code scheme, not PS2's raw Latin bytes) + the font resource itself
(new Cyrillic glyphs on free codes), applied to PRINCE.BF in one repack.
"""
import os
import sys
from pathlib import Path

bf_lab_root = Path(os.environ.get("POP_BF_LAB_ROOT", "")).expanduser()
if not bf_lab_root.is_dir():
    raise SystemExit("Set POP_BF_LAB_ROOT to the local bf_lab checkout directory.")
sys.path.insert(0, str(bf_lab_root))
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from bf_lab.archives import read_bigfile, read_bigfile_entry, _repack_legacy_bigfile_changes
from patch_locale_string import find_locale_string_tables, read_string, replace_string_by_key, self_check_replacement
from decode_ps2_transliteration import decode_ps2_transliteration
from encode_cyrillic_text import encode_cyrillic

PS3_BF = ROOT / "stage/bles01092_native/PS3_GAME/USRDIR/POP_SOT/PRINCE.BF"
PS2_BF = ROOT / "extracted/ps2_sot/DATA/PRINCE.BF"
FONT_PATCHED = ROOT / "analysis/font_patch_test/MenuBoot_wow_ff0b5cba_CYRILLIC.bin"
OUT_BF = ROOT / "analysis/text_patch_test/PRINCE_SOT_RUSSIFIED_V2_CYRILLIC.BF"
REPORT = ROOT / "analysis/sot_text_patch_report_v2.csv"


def ps2_bytes_to_new_font_bytes(raw_bytes: bytes) -> bytes:
    """PS2 raw transliteration bytes -> real Cyrillic Unicode -> new PS3
    font-code bytes. Falls back to None (caller skips) if decode fails
    (e.g. the 7 known non-text .txg/.txi reference strings)."""
    try:
        raw_text = raw_bytes.decode("latin-1")
    except Exception:
        return None
    try:
        cyrillic = decode_ps2_transliteration(raw_text, strict=True)
    except ValueError:
        return None
    try:
        return encode_cyrillic(cyrillic, uppercase=False)
    except ValueError:
        return None


def main():
    ps3_info = read_bigfile(PS3_BF)
    ps2_info = read_bigfile(PS2_BF)
    ps2_by_name = {e.name: e for e in ps2_info.entries}

    fd1_entries = [e for e in ps3_info.entries if e.name.startswith("_fd1")]
    print(f"PS3 fd1 (English locale) resources: {len(fd1_entries)}")

    body_cache = {}
    for e in fd1_entries:
        payload = read_bigfile_entry(PS3_BF, e)
        body_cache.setdefault(payload, []).append(e)
    print(f"Unique PS3 fd1 payload bodies: {len(body_cache)}")

    replacements = {}
    report_rows = []
    patched_bodies = 0
    skipped_bodies = 0
    total_patched_strings = 0
    total_decode_failures = 0

    for body_payload, entries in body_cache.items():
        rep_entry = entries[0]
        ps2_entry = ps2_by_name.get(rep_entry.name)
        if ps2_entry is None:
            skipped_bodies += 1
            report_rows.append((rep_entry.name, len(entries), "NO_PS2_COUNTERPART", 0, 0, 0))
            continue
        ps2_payload = read_bigfile_entry(PS2_BF, ps2_entry)

        ps3_tables = find_locale_string_tables(body_payload)
        ps2_tables = find_locale_string_tables(ps2_payload)

        working = body_payload
        strings_patched = 0
        strings_skipped = 0
        decode_failures = 0
        for pair_idx, (t3, t2) in enumerate(zip(ps3_tables, ps2_tables)):
            n = min(t3.count, t2.count)
            if t3.count != t2.count:
                sample = min(3, n)
                safe = True
                for i in range(sample):
                    a = len(read_string(body_payload, t3, i))
                    b = len(read_string(ps2_payload, t2, i))
                    if a == 0 or b == 0:
                        continue
                    ratio = max(a, b) / max(1, min(a, b))
                    if ratio > 8:
                        safe = False
                        break
                if not safe:
                    strings_skipped += t3.count
                    continue
                strings_skipped += t3.count - n
            blob_key = t3.blob.key
            for i in range(n):
                cur_tables = find_locale_string_tables(working)
                cur = next((lt for lt in cur_tables if lt.blob.key == blob_key), None)
                if cur is None or i >= cur.count:
                    strings_skipped += 1
                    continue
                ps2_raw = read_string(ps2_payload, t2, i)
                old_bytes = read_string(working, cur, i)
                if not ps2_raw:
                    continue
                new_bytes = ps2_bytes_to_new_font_bytes(ps2_raw)
                if new_bytes is None:
                    decode_failures += 1
                    strings_skipped += 1
                    continue
                if new_bytes == old_bytes:
                    continue
                try:
                    candidate = replace_string_by_key(working, blob_key, i, new_bytes)
                    self_check_replacement(working, candidate, blob_key, i, new_bytes)
                except Exception as exc:
                    strings_skipped += 1
                    report_rows.append((rep_entry.name, len(entries), f"STRING_ERROR pair{pair_idx} idx{i}: {exc}", 0, 0, 0))
                    continue
                working = candidate
                strings_patched += 1

        total_patched_strings += strings_patched
        total_decode_failures += decode_failures
        if strings_patched:
            for e in entries:
                replacements[e.index] = working
            patched_bodies += 1
        else:
            skipped_bodies += 1
        report_rows.append((rep_entry.name, len(entries), "patched" if strings_patched else "no_changes",
                             strings_patched, strings_skipped, decode_failures))
        print(f"{rep_entry.name} (aliases={len(entries)}): patched={strings_patched} "
              f"skipped={strings_skipped} decode_fail={decode_failures}")

    # Add the font resource patch to the same repack pass.
    font_entry = next(e for e in ps3_info.entries if e.name == "MenuBoot_wow_ff0b5cba.bin")
    font_new_payload = FONT_PATCHED.read_bytes()
    replacements[font_entry.index] = font_new_payload
    print(f"\nFont resource MenuBoot_wow_ff0b5cba.bin (index {font_entry.index}): "
          f"{len(font_new_payload)} bytes (was {len(read_bigfile_entry(PS3_BF, font_entry))})")

    print(f"\nBodies patched: {patched_bodies}  skipped: {skipped_bodies}")
    print(f"Total strings patched (new Cyrillic codes): {total_patched_strings}")
    print(f"Total decode failures (left as English, e.g. non-text refs): {total_decode_failures}")
    print(f"Total BF entries to replace: {len(replacements)}")

    import csv
    with open(REPORT, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["representative_resource", "alias_count", "status", "strings_patched", "strings_skipped", "decode_failures"])
        w.writerows(report_rows)
    print("Report:", REPORT)

    OUT_BF.parent.mkdir(parents=True, exist_ok=True)
    if OUT_BF.exists():
        OUT_BF.unlink()
    _repack_legacy_bigfile_changes(PS3_BF, replacements, OUT_BF)
    print("Wrote:", OUT_BF, OUT_BF.stat().st_size, "bytes")

    verify_info = read_bigfile(OUT_BF)
    print("Re-opened patched BF: entries =", len(verify_info.entries), "(original:", len(ps3_info.entries), ")")
    sample = next(e for e in verify_info.entries if e.name == "_fd1003da.bin")
    sample_payload = read_bigfile_entry(OUT_BF, sample)
    tables = find_locale_string_tables(sample_payload)
    print("Sample _fd1003da.bin string (pair2, idx0) after patch:", read_string(sample_payload, tables[2], 0))
    font_check = next(e for e in verify_info.entries if e.name == "MenuBoot_wow_ff0b5cba.bin")
    print("Font resource size after patch:", len(read_bigfile_entry(OUT_BF, font_check)))


if __name__ == "__main__":
    main()
