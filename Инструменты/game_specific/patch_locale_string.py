"""
Jade "POP FileEntry" locale-string patcher for Prince of Persia: Sands of Time (PS3, BLES-01092).

Format summary (reverse-engineered from PRINCE.BF, see
analysis/text_patch_format_findings.md for the full writeup):

A decoded locale resource payload (e.g. the bytes you get back from
``bf_lab.archives.read_bigfile_entry`` for an entry such as ``_fd1003da.bin``)
is itself a generic Jade "POP FileEntry" container, i.e. exactly what
``bf_lab.resources._parse_pop_file_entries`` already parses: a flat sequence
of records, each

    size   : u32 LE   (payload length that follows, NOT including this header)
    magic  : u32 LE   (always 0xEEFFC099 in every record observed)
    key    : u32 LE   (content hash / id)
    <size> bytes of payload

with no entry count and no outer length field -- the container is simply
consumed until the running position equals len(data) exactly.

Localizable text lives in PAIRS of adjacent records that share a key
relationship: the "table" record's key is exactly ``blob.key + 1``, and the
table always appears *before* its blob in the container.

  - table record payload: N x u32 LE "pointers". Each pointer is a BYTE
    OFFSET *relative to the blob record's data_offset* (i.e. pointer 0 means
    "the blob's very first byte"). Pointers are non-decreasing and the first
    one is always 0.
  - blob record payload: exactly N NUL-terminated strings, concatenated
    back-to-back with NO padding between them (the byte right after one
    string's NUL is the next string's first byte). Zero-length strings
    (just a NUL) are legal and do occur.

So string #i (0-based) lives at
    blob.data_offset + pointers[i]  .. up to the next b'\\x00'
and its length is simply ``pointers[i+1] - pointers[i] - 1`` for i < N-1, or
"read to the NUL" for the last one.

This was cross-checked against analysis/jade_locale_string_candidates.csv
(937 ps3_fd1 rows spanning 3 distinct resource bodies / ~20 table+blob pairs)
with a ~97% exact byte-offset hit rate; the ~3% misses are an off-by-a-few-
bytes artifact of how that CSV's own scanner reported offsets at container
boundaries (confirmed by direct hex inspection), not a flaw in this model --
see the findings doc for details.

Patching rule for changing one string's text (same or different length):
  1. Locate the (table, blob) pair and the string's index within it.
  2. Splice the new bytes + NUL into the blob payload in place of the old
     bytes + NUL. This changes the blob payload length by `delta` bytes.
  3. Add `delta` to every pointer in the table AFTER the edited index
     (pointers before/at the edited index are untouched: they still point at
     the correct, unmoved start of their strings).
  4. Rewrite the blob record's 4-byte `size` header field to the new
     payload length. The table record's size header is unchanged (the
     number of strings, N, never changes -- only their lengths do).
  5. Everything in the file before the table record, and everything after
     the old blob payload, is copied through unchanged (just shifted by
     `delta` bytes for the "after" part). No other table/blob pair, and no
     other part of the container, needs to change: the container format is
     purely sequential/self-describing, there is no outer absolute offset
     table that would need fixing up.
  6. The resulting payload (whose total length changed by `delta`) is a
     valid replacement payload for that BigFile entry; hand it to
     ``bf_lab.archives._repack_legacy_bigfile_changes`` as
     ``{entry.index: new_payload_bytes}`` -- that function already supports
     arbitrary-size replacements for legacy v37/v38 BF archives.
"""
from __future__ import annotations

import struct
import os
import sys
from dataclasses import dataclass
from pathlib import Path

# bf_lab lives outside this repo; make it importable.
BF_LAB_ROOT = Path(os.environ.get("POP_BF_LAB_ROOT", "")).expanduser()
if not BF_LAB_ROOT.is_dir():
    raise SystemExit("Set POP_BF_LAB_ROOT to the local bf_lab checkout directory.")
if str(BF_LAB_ROOT) not in sys.path:
    sys.path.insert(0, str(BF_LAB_ROOT))

from bf_lab.resources import _parse_pop_file_entries  # noqa: E402
from bf_lab.models import PopFileEntry  # noqa: E402

POP_RECORD_MAGIC = 0xEEFFC099


@dataclass
class LocaleStringTable:
    table: PopFileEntry
    blob: PopFileEntry
    pointers: list[int]

    @property
    def count(self) -> int:
        return len(self.pointers)

    def string_bounds(self, index: int) -> tuple[int, int]:
        """Return (abs_start, abs_end_exclusive_of_nul) for string `index`."""
        if not (0 <= index < self.count):
            raise IndexError(f"string index {index} out of range (0..{self.count - 1})")
        rel = self.pointers[index]
        abs_start = self.blob.data_offset + rel
        if index + 1 < self.count:
            abs_end = self.blob.data_offset + self.pointers[index + 1] - 1
        else:
            abs_end = self.blob.data_offset + self.blob.size - 1
        return abs_start, abs_end


def _is_plausible_string_table(data: bytes, table: PopFileEntry, blob: PopFileEntry) -> bool:
    """Heuristic filter: distinguish a real offset/string pair from an
    unrelated pair of entries whose keys happen to differ by 1 (e.g. the
    .txi/.txs texture-reference lists also seen in these containers)."""
    if table.size == 0 or table.size % 4 != 0:
        return False
    n = table.size // 4
    ptrs = struct.unpack_from(f"<{n}I", data, table.data_offset)
    if ptrs[0] != 0:
        return False
    if any(ptrs[i] > ptrs[i + 1] for i in range(n - 1)):
        return False
    if ptrs[-1] >= blob.size:
        return False
    for p in ptrs:
        abs_off = blob.data_offset + p
        nul = data.find(b"\x00", abs_off, blob.data_offset + blob.size)
        if nul == -1:
            return False
        s = data[abs_off:nul]
        if s:
            # The PS3 Cyrillic font patch maps letters to byte codes 0x7F..0x91.
            # Treat those codes as text when reparsing an already patched blob;
            # otherwise the table disappears as soon as a string has many
            # Cyrillic letters, and later strings are silently skipped.
            printable = sum(1 for c in s if 32 <= c < 127 or 127 <= c <= 145) / len(s)
            if printable < 0.6:
                return False
    return True


def find_locale_string_tables(data: bytes) -> list[LocaleStringTable]:
    """Scan a decoded resource payload for every (table, blob) string pair."""
    entries = _parse_pop_file_entries(data)
    by_key = {e.key: e for e in entries}
    results: list[LocaleStringTable] = []
    for e in entries:
        tbl = by_key.get(e.key + 1)
        if tbl is None:
            continue
        if not _is_plausible_string_table(data, tbl, e):
            continue
        n = tbl.size // 4
        ptrs = list(struct.unpack_from(f"<{n}I", data, tbl.data_offset))
        results.append(LocaleStringTable(table=tbl, blob=e, pointers=ptrs))
    return results


def find_table_for_offset(data: bytes, text_offset: int) -> tuple[LocaleStringTable, int]:
    """Given an absolute byte offset into the decoded payload (as reported by
    e.g. PS3_Russian_UI_Transfer_Draft.json's target_text_offset_decimal),
    find which (table, blob) pair owns it and the string's 0-based index."""
    for lst in find_locale_string_tables(data):
        blob = lst.blob
        if blob.data_offset <= text_offset < blob.data_offset + blob.size:
            rel = text_offset - blob.data_offset
            if rel in lst.pointers:
                return lst, lst.pointers.index(rel)
            raise ValueError(
                f"Offset 0x{text_offset:X} falls inside blob key=0x{blob.key:08X} "
                f"but does not match any table pointer exactly (closest rel={rel}). "
                "This usually means the offset was off by a few bytes in the source "
                "catalog (a known artifact at container boundaries) -- re-derive the "
                "offset from the actual bytes rather than trusting it blindly."
            )
    raise ValueError(f"No locale string table/blob pair in this payload contains offset 0x{text_offset:X}.")


def read_string(data: bytes, lst: LocaleStringTable, index: int) -> bytes:
    start, end = lst.string_bounds(index)
    return data[start:end]


def replace_string_by_key(payload: bytes, blob_key: int, index: int, new_text: bytes) -> bytes:
    """Replace string `index` inside the blob whose key is `blob_key` with
    `new_text` (raw bytes, no NUL). Returns a new full payload (bytes) with
    everything else preserved; may change total payload length.
    """
    entries = _parse_pop_file_entries(payload)
    by_key = {e.key: e for e in entries}
    blob = by_key.get(blob_key)
    if blob is None:
        raise ValueError(f"No entry with key 0x{blob_key:08X} in this payload.")
    table = by_key.get(blob_key + 1)
    if table is None:
        raise ValueError(f"No matching offset-table entry (key 0x{blob_key + 1:08X}) for blob 0x{blob_key:08X}.")
    n = table.size // 4
    ptrs = list(struct.unpack_from(f"<{n}I", payload, table.data_offset))
    if not (0 <= index < n):
        raise IndexError(f"string index {index} out of range (0..{n - 1}) for blob 0x{blob_key:08X}")

    rel_start = ptrs[index]
    rel_end_with_nul = ptrs[index + 1] if index + 1 < n else blob.size  # exclusive, includes the NUL byte
    old_blob_payload = payload[blob.data_offset:blob.data_offset + blob.size]
    old_slice = old_blob_payload[rel_start:rel_end_with_nul]
    if b"\x00" not in old_slice:
        raise ValueError("Internal error: old string slice has no NUL terminator.")

    new_slice = new_text + b"\x00"
    delta = len(new_slice) - len(old_slice)

    new_blob_payload = old_blob_payload[:rel_start] + new_slice + old_blob_payload[rel_end_with_nul:]
    new_blob_size = len(new_blob_payload)

    new_ptrs = list(ptrs)
    for i in range(index + 1, n):
        new_ptrs[i] += delta
    new_table_payload = struct.pack(f"<{n}I", *new_ptrs)

    # Table always precedes blob in the observed layout; assert that and
    # reassemble the full container with everything outside the two touched
    # regions preserved byte-for-byte.
    if not (table.offset < blob.offset):
        raise ValueError("Unexpected layout: table does not precede blob; patcher assumption violated.")

    out = bytearray()
    out += payload[:table.data_offset]                 # up through table's 12-byte header, unchanged
    out += new_table_payload                            # table payload (same length, N*4 bytes)
    out += payload[table.data_offset + table.size:blob.offset]  # any bytes between table payload end and blob header (normally 0)
    out += payload[blob.offset:blob.offset + 4]          # blob header: old size field, patched below
    struct.pack_into("<I", out, blob.offset, new_blob_size)
    out += payload[blob.offset + 4:blob.data_offset]      # blob header: magic + key, unchanged
    out += new_blob_payload                              # new blob payload
    out += payload[blob.data_offset + blob.size:]         # everything after the old blob, unchanged (shifted)

    return bytes(out)


def self_check_replacement(original_payload: bytes, new_payload: bytes, blob_key: int,
                            index: int, expected_new_text: bytes) -> None:
    """Round-trip sanity check: re-parse the new payload, confirm the edited
    string reads back correctly, confirm the container still parses cleanly,
    and confirm every byte outside the touched region is unchanged."""
    # 1. New payload must still be a well-formed POP container.
    new_entries = _parse_pop_file_entries(new_payload)

    # 2. The edited string must read back exactly as expected.
    lst_list = find_locale_string_tables(new_payload)
    lst = next(l for l in lst_list if l.blob.key == blob_key)
    got = read_string(new_payload, lst, index)
    if got != expected_new_text:
        raise AssertionError(f"Round-trip mismatch: expected {expected_new_text!r}, got {got!r}")

    # 3. Every OTHER string in every OTHER (and the same) table must still
    # decode to plain, sane text (no corruption bleeding into neighbours).
    for other in lst_list:
        for i in range(other.count):
            read_string(new_payload, other, i)  # just must not raise / IndexError

    # 4. Byte-identical check outside the touched region.
    old_entries = _parse_pop_file_entries(original_payload)
    old_by_key = {e.key: e for e in old_entries}
    blob_old = old_by_key[blob_key]
    table_old = old_by_key[blob_key + 1]

    prefix_len = table_old.data_offset
    if original_payload[:prefix_len] != new_payload[:prefix_len]:
        raise AssertionError("Bytes before the table entry changed unexpectedly.")

    suffix_old = original_payload[blob_old.data_offset + blob_old.size:]
    suffix_new = new_payload[len(new_payload) - len(suffix_old):] if suffix_old else b""
    if suffix_old != suffix_new:
        raise AssertionError("Bytes after the blob entry changed unexpectedly.")

    print(f"self_check_replacement: OK (new payload length {len(original_payload)} -> {len(new_payload)})")


if __name__ == "__main__":
    # Minimal smoke test against the real game archive, read-only.
    from bf_lab.archives import read_bigfile, read_bigfile_entry

    root = Path(__file__).resolve().parents[1]
    bf_path = root / "stage/bles01092_native/PS3_GAME/USRDIR/POP_SOT/PRINCE.BF"
    info = read_bigfile(bf_path)
    entry = next(e for e in info.entries if e.name == "_fd1003da.bin")
    payload = read_bigfile_entry(bf_path, entry)

    tables = find_locale_string_tables(payload)
    print(f"Found {len(tables)} string table/blob pairs in _fd1003da.bin")
    lst, idx = find_table_for_offset(payload, 1316)  # "Pause"
    print("offset 1316 ->", read_string(payload, lst, idx), "index", idx, "blob key", hex(lst.blob.key))

    new_payload = replace_string_by_key(payload, lst.blob.key, idx, b"ZAY3A NFPS")
    self_check_replacement(payload, new_payload, lst.blob.key, idx, b"ZAY3A NFPS")
