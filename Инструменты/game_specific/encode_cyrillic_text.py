#!/usr/bin/env python3
"""
Encode a Python Unicode string (containing uppercase Cyrillic letters, plus
ordinary ASCII punctuation/digits/control-sequences such as "\\p5\\A" already
used by the locale string format) into raw bytes for PRINCE.BF, using the
NEW PS3 FONTDESC byte-code scheme from analysis/cyrillic_glyph_code_map.csv
-- instead of tools/build_sot_text_patch.py's old approach of copying PS2's
raw transliteration bytes (which relies on the Latin A-Z/0-9/punctuation
codes PS3 cannot spare, per analysis/cyrillic_font_injection_report.md).

Scope / what this is NOT
-------------------------
This is the one missing building block for a corrected version of
build_sot_text_patch.py -- it is deliberately *not* a full replacement for
that script. It does not touch PRINCE.BF, does not decide which of the 342
locale strings to patch, and does not resolve the lowercase-vs-uppercase
question for the machine-translated draft text (sot_ui_text_translation_draft
.csv's `machine_translation_ru` column is sentence-case; this encoder
uppercases it automatically on the reasonable assumption that the shipped
game text is all-caps throughout, matching every proven PS2 string -- see
the report for the evidence). If a future pass wants real lowercase
rendering it must first extend the glyph atlas with a lowercase set using
the same method as build_cyrillic_font_atlas.py (there is room: 79 of the
112 free FONTDESC codes are still unused after this session's uppercase set).

Usage
-----
    from encode_cyrillic_text import encode_cyrillic
    raw_bytes = encode_cyrillic("Настройки")   # -> b"\\x7f\\x23\\x80..." (new codes)

Any character that is not plain ASCII and not an uppercase Cyrillic letter
(after .upper()) raises ValueError loudly rather than silently mangling text
-- e.g. Ukrainian/Serbian extra letters, lowercase lookalikes if the atlas
lowercase set doesn't exist yet, smart quotes, em-dashes, etc. Replace those
in the source text (or extend the glyph map) before calling this.
"""
from __future__ import annotations

import csv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CODE_MAP_CSV = ROOT / "analysis/cyrillic_glyph_code_map.csv"


def _load_code_map() -> dict[str, int]:
    with CODE_MAP_CSV.open(encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    return {r["cyrillic_char"]: int(r["new_byte_code_decimal"]) for r in rows}


_CODE_MAP = _load_code_map()


def encode_cyrillic(text: str, *, uppercase: bool = True) -> bytes:
    """Encode `text` to PRINCE.BF locale-string bytes using the new Cyrillic
    code map for Cyrillic letters and plain ASCII passthrough for everything
    else (space, digits, punctuation, \\p5\\A-style control sequences, \\n,
    \\r, etc. -- all of which already exist, unchanged, at their normal Latin
    FONTDESC codes and are shared between English and Russian text)."""
    if uppercase:
        text = text.upper()
    out = bytearray()
    for ch in text:
        if ch in _CODE_MAP:
            out.append(_CODE_MAP[ch])
        elif ord(ch) < 128:
            out.append(ord(ch))
        else:
            raise ValueError(
                f"No byte code for {ch!r} (U+{ord(ch):04X}) in {text!r}. "
                "Not an uppercase Cyrillic letter from analysis/cyrillic_glyph_code_map.csv "
                "and not plain ASCII. Extend the glyph atlas (see "
                "build_cyrillic_font_atlas.py) or fix the source text first."
            )
    return bytes(out)


def decode_cyrillic(raw: bytes) -> str:
    """Inverse of encode_cyrillic, for round-trip testing/debugging."""
    rev = {v: k for k, v in _CODE_MAP.items()}
    out = []
    for b in raw:
        out.append(rev.get(b, chr(b) if b < 128 else f"\\x{b:02x}"))
    return "".join(out)


if __name__ == "__main__":
    # Minimal self-test / demo (no file writes, no archive access).
    samples = ["Настройки", "Пауза", "Выход", "3D стереоскопия"]
    for s in samples:
        try:
            enc = encode_cyrillic(s)
            back = decode_cyrillic(enc)
            print(f"{s!r:30} -> {enc!r}")
            print(f"{'':30}    round-trip: {back!r}")
        except ValueError as exc:
            print(f"{s!r:30} -> ERROR: {exc}")
