#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Decode PS2 SOT locale-string bytes (Akella's Latin-letter transliteration
scheme) into real Cyrillic Unicode text.

Derived and verified this session from PS3_Russian_UI_Transfer_Draft.json's
13 manually cross-checked SOT rows (zero conflicts across all aligned
letters) plus targeted cross-checks against ~900 ps2_fd1 strings in
jade_locale_string_candidates.csv to fill in the remaining letters (R, 4, 6,
W, V, U) using strings where English meaning + already-known letters left
only one unresolved letter (e.g. "POCCNR"->"РОССИЯ" fixes R='Я';
"NHTEPVENC"->"ИНТЕРФЕЙС" fixes V='Ф"; "MEHU"->"МЕНЮ" fixes U='Ю').

Only the specific uppercase Latin letters below (+ digit '3') carry a
Cyrillic meaning. Lowercase letters, other digits, punctuation, and control
bytes/escapes (\\n \\r \\t, \\p5\\A-style tokens) are passthrough -- verified
this session that every lowercase-letter occurrence in the real corpus is
part of a \\n/\\r escape, never a standalone glyph.

Coverage: 908/915 ps2_fd1 strings decode with zero unmapped characters;
the remaining 7 each use one of 7 distinct accented-Latin bytes (Í Ë Î Ñ Ì Ï
Ò) appearing exactly once each across the whole corpus -- edge cases, not
resolved, left as a documented gap (decode() raises on them rather than
silently guessing).
"""
from __future__ import annotations

import re

# Control tokens like \p5\A, \d0\, \w1.0\ are button-icon/formatting codes,
# not text -- their letters must NOT be transliterated even though they use
# the same A-Z byte range as real Cyrillic-coded text.
# Two shapes seen in practice: symmetric "\d0\" / "\w1.0\", and asymmetric
# "\p5\A" (button-prompt token + one trailing icon-select letter that is
# NOT real text either -- it picks which button glyph to show).
_TOKEN_RE = re.compile(r"\\[A-Za-z0-9.]+\\[A-Za-z0-9]?")

CYRILLIC_MAP = {
    '3': 'З', 'A': 'А', 'B': 'В', 'C': 'С', 'D': 'Д', 'E': 'Е', 'F': 'Г', 'G': 'Ж',
    'H': 'Н', 'J': 'Ь', 'K': 'К', 'L': 'Л', 'M': 'М', 'N': 'И', 'O': 'О', 'P': 'Р',
    'Q': 'Ц', 'R': 'Я', 'S': 'Ы', 'T': 'Т', 'U': 'Ю', 'V': 'Ф', 'W': 'Щ', 'X': 'Х',
    'Y': 'У', 'Z': 'П', '4': 'Ч', '6': 'Б',
}


def decode_ps2_transliteration(raw: str, *, strict: bool = True) -> str:
    """Decode a PS2 locale-string's raw Latin-byte text into real Cyrillic.
    Lowercase letters, digits other than '3', punctuation, and control
    bytes pass through unchanged. If `strict`, raises ValueError on any
    uppercase Latin letter or accented byte not in CYRILLIC_MAP (a genuine
    gap) rather than silently leaving it as Latin."""
    def decode_span(text: str) -> str:
        out = []
        for ch in text:
            if ch in CYRILLIC_MAP:
                out.append(CYRILLIC_MAP[ch])
            elif strict and ch.isalpha() and (ch.isupper() or ord(ch) > 127) and ch not in CYRILLIC_MAP:
                raise ValueError(f"No Cyrillic mapping for {ch!r} (U+{ord(ch):04X}) in {raw!r}")
            else:
                out.append(ch)
        return ''.join(out)

    # Split out control tokens so their letters are never transliterated;
    # decode only the plain-text spans between them.
    parts = _TOKEN_RE.split(raw)
    tokens = _TOKEN_RE.findall(raw)
    out = []
    for i, part in enumerate(parts):
        out.append(decode_span(part))
        if i < len(tokens):
            out.append(tokens[i])
    return ''.join(out)


if __name__ == "__main__":
    samples = ["ZAY3A NFPS", "HACTPONKN", "GMNTE \\p5\\C\\r\\nNLN NFPA BEPHETCR"]
    for s in samples:
        print(f"{s!r} -> {decode_ps2_transliteration(s)!r}")
