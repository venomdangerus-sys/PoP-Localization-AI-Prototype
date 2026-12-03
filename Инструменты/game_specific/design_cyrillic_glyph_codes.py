#!/usr/bin/env python3
"""
Design a byte-code scheme mapping the 33 uppercase Cyrillic letters onto free
(unused) ASCII codes in the PS3 FONTDESC table (MenuBoot_wow_ff0b5cba.bin,
texture key 0x0B0041BB, FONTDESC key 0xE0048B3).

Why uppercase-only
-------------------
The actual in-game Russian text that is already proven to be live (every
string in analysis/jade_locale_string_candidates.csv with source=='ps2_fd1' --
915 rows, the PS2 raw-byte transliterations that tools/build_sot_text_patch.py
previously copied verbatim into PRINCE.BF) is 100% upper-case. Spot-checked
exhaustively for this session: not one lower-case Cyrillic-rendering Latin
byte appears in that column. The only lower-case Cyrillic text anywhere in
the analysis/ directory is analysis/sot_ui_text_translation_draft.csv's
`machine_translation_ru` column, which is an unapplied *draft* retranslation
(sentence case), not live game text -- see the file's `status` column, which
is 'needs_listening_or_visual_review' for all 318 rows, and `source` which is
either 'Argos EN->RU machine draft' or a PS2 candidate crosswalk, never
"applied". Building the full lower-case alphabet now would roughly double
the glyph-packing problem for a draft that may still change; the live text
only needs uppercase. (The same packing method in build_cyrillic_font_atlas.py
can be re-run later to add lower-case letters into more of the 112-33=79
remaining free codes if the full retranslation is pursued -- see the report.)

Code assignment rule (deterministic, reproducible)
---------------------------------------------------
1. Read analysis/menu_font_probe/ps3_fontdesc_table.csv (already-decoded PS3
   FONTDESC) and collect the 112 `ascii_code` values it defines.
2. free_codes = sorted(c for c in range(32, 256) if c not in used) -- this is
   the exact 112-entry free list already confirmed in this project's prior
   session (re-derived here from the CSV directly rather than hard-coded, so
   it stays correct if the CSV is ever regenerated).
3. Assign the first 33 free codes, in ascending numeric order, to the 33
   Cyrillic letters in standard Russian alphabetical order (А..Я, with Ё
   placed right after Е per the standard collation position). This is the
   simplest possible deterministic rule -- no attempt is made to cluster them
   into a single contiguous run, because no 33-long contiguous run exists in
   the free list (the longest contiguous run is 16, at codes 175-190); any
   rule that insists on contiguity would have to span a used code anyway, so
   "first N free, ascending" is both simplest and fully general.

Output
------
analysis/cyrillic_glyph_code_map.csv and .json, columns/keys:
    cyrillic_char, new_byte_code_decimal, new_byte_code_hex
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PS3_TABLE_CSV = ROOT / "analysis/menu_font_probe/ps3_fontdesc_table.csv"
OUT_CSV = ROOT / "analysis/cyrillic_glyph_code_map.csv"
OUT_JSON = ROOT / "analysis/cyrillic_glyph_code_map.json"

# Standard Russian alphabet, uppercase, Ё in its normal collation slot.
CYRILLIC_UPPER = "АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ"
assert len(CYRILLIC_UPPER) == 33, len(CYRILLIC_UPPER)


def load_used_codes(csv_path: Path) -> set[int]:
    with csv_path.open(encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    return {int(r["ascii_code"]) for r in rows}


def compute_free_codes(used: set[int]) -> list[int]:
    return [c for c in range(32, 256) if c not in used]


def build_map() -> list[dict]:
    used = load_used_codes(PS3_TABLE_CSV)
    free = compute_free_codes(used)
    if len(free) < len(CYRILLIC_UPPER):
        raise ValueError(f"Not enough free codes: need {len(CYRILLIC_UPPER)}, have {len(free)}")
    chosen = free[: len(CYRILLIC_UPPER)]
    rows = []
    for ch, code in zip(CYRILLIC_UPPER, chosen):
        rows.append({
            "cyrillic_char": ch,
            "new_byte_code_decimal": code,
            "new_byte_code_hex": f"0x{code:02X}",
        })
    return rows


def main() -> None:
    rows = build_map()
    with OUT_CSV.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=["cyrillic_char", "new_byte_code_decimal", "new_byte_code_hex"])
        writer.writeheader()
        writer.writerows(rows)
    OUT_JSON.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Wrote {len(rows)} entries to {OUT_CSV} and {OUT_JSON}")
    for r in rows:
        print(f"  {r['cyrillic_char']}  -> {r['new_byte_code_decimal']:3d}  ({r['new_byte_code_hex']})")


if __name__ == "__main__":
    main()
