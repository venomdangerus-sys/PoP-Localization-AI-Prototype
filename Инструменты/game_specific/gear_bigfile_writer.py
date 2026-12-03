#!/usr/bin/env python3
"""Read/write support for Ubisoft "[ GEAR BigFile ]" archives (PS3 SOT SOUND.BF / TEXTURES.BF).

Format summary (reverse engineered and verified against the real
SOUND.BF/TEXTURES.BF archives of all three PS3 Trilogy HD discs -- see
analysis/gear_bigfile_writer_findings.md for the full derivation and evidence):

Header (32 bytes, fixed):
    [0:16)  magic b"[ GEAR BigFile ]"
    [16:24) 8-byte format/version constant. Identical across every GEAR
            archive inspected (both SOT and the TT/WW trilogy discs):
            6f 00 00 00 04 00 08 aa. Not content-dependent -- copy verbatim.
    [24:28) uint32 LE entry count
    [28:32) uint32 LE build Unix timestamp (informational; e.g. 1286810532 =
            2010-10-11, matching the game's PS3 release window). Not a
            checksum -- safe to leave unchanged when editing.

Index tables starting at offset 32, one row per entry, 17 bytes/entry total,
stored as four *parallel* arrays (NOT 17-byte interleaved records):
    offsets table: count * 8 bytes  -> (uint32 offset_lo LE, uint32 offset_hi LE)
                   offset_hi observed always 0 in every real archive.
    sizes   table: count * 4 bytes  -> uint32 LE "declared size"
    crc     table: count * 4 bytes  -> uint32 LE CRC32 of the entry's logical
                   asset name (an identifier/key, NOT a content checksum --
                   independent of payload bytes, never needs updating on a
                   content edit).
    flags   table: count * 1 byte   -> observed 1 for the overwhelming
                   majority of entries (4 of 2437 entries in one TEXTURES.BF
                   were 0; purpose unconfirmed, preserved verbatim).

table_end = 32 + 17*count

IMPORTANT, non-obvious finding about the "declared size" field: it is *not*
a reliable on-disk byte count. For zlib-wrapped entries it equals the sum of
the *decoded* (decompressed) lengths of the entry's internal zlib blocks;
for entries stored raw/uncompressed it exactly equals the on-disk footprint.
The container format itself never uses this field to delimit an entry on
disk -- it is opaque, per-entry-type metadata consumed by the game's own
asset loader, not by the archive container layer.

The TRUE on-disk footprint ("tile") of an entry is determined purely from
the offsets table: sort entries by offset ascending; entry i's tile is
[offset_i, offset_{i+1}) for the next entry in that sorted order, and
[offset_last, EOF) for the very last one. Entries are packed back-to-back
with ZERO padding between consecutive tiles -- verified byte-exact (via
zlib end-of-stream boundaries) across 250+ sampled entries spanning all
three SOUND.BF variants with zero exceptions.

In 4 of the 6 real archives inspected, the first entry's tile starts exactly
at table_end (no gap). In the other 2 (two TEXTURES.BF variants) there is a
"leading orphan" region of unindexed, high-entropy bytes between table_end
and the first entry's offset (220 and 767 bytes respectively) -- almost
certainly leftover/dead data from incremental repacking by Ubisoft's own
build tool. A "trailing orphan" region (after the last entry's tile, before
EOF) was also observed, ranging from 61 bytes up to ~20 MB in one TEXTURES.BF.
Both must be preserved byte-for-byte for a faithful round-trip; they are
otherwise unused appendages, not part of any entry. No *mid-file* orphan can
exist by construction, since tiles are defined edge-to-edge between sorted
offsets.

This module provides:
    read_gear_archive(path, load_payloads=True) -> GearArchive
    write_gear_archive(archive, output_path)                  (full rebuild)
    replace_gear_entry(path, crc32_name_or_index, new_tile_bytes,
                        output_path, declared_size=None, alignment=16)
                                                                (surgical edit)

replace_gear_entry is the recommended way to actually modify an archive: it
copies the original file bytes verbatim, appends the new payload at EOF
(with alignment padding), and patches only the 12 index bytes (8-byte offset
+ 4-byte size) belonging to the target entry. It never touches, re-derives,
or depends on understanding of any other entry's bytes, which makes it safe
regardless of edge cases (orphan regions, raw-vs-zlib entries, etc.) that
the full reconstruction path in write_gear_archive has to reason about.
"""
from __future__ import annotations

import dataclasses
import os
import shutil
import struct
import zlib
from pathlib import Path
from typing import Optional, Union

MAGIC = b"[ GEAR BigFile ]"
HEADER_SIZE = 32
EXPECTED_VERSION_TAG = bytes.fromhex("6f000000040008aa")

ZLIB_SIGS = (b"\x78\x01", b"\x78\x5e", b"\x78\x9c", b"\x78\xda")


class GearFormatError(Exception):
    """Raised when a file does not match the expected GEAR BigFile layout."""


def _table_layout(count: int) -> tuple[int, int, int, int, int]:
    offsets_at = HEADER_SIZE
    sizes_at = offsets_at + 8 * count
    crcs_at = sizes_at + 4 * count
    flags_at = crcs_at + 4 * count
    table_end = flags_at + count
    return offsets_at, sizes_at, crcs_at, flags_at, table_end


@dataclasses.dataclass
class GearEntry:
    index: int
    offset: int
    offset_hi: int
    size: int
    crc32: int
    flag: int

    @property
    def crc32_hex(self) -> str:
        return f"{self.crc32:08x}"


@dataclasses.dataclass
class GearArchive:
    version_tag: bytes
    timestamp: int
    entries: list  # list[GearEntry], in index order (entries[i].index == i)
    table_end: int
    file_size: int
    tile_order: list  # entry indices, in physical (offset-ascending) order
    leading_orphan: bytes
    trailing_orphan: bytes
    tiles: Optional[dict] = None  # entry.index -> raw tile bytes, or None if not loaded

    @property
    def count(self) -> int:
        return len(self.entries)

    def find(self, crc32_name_or_index: Union[int, str]) -> GearEntry:
        if isinstance(crc32_name_or_index, int):
            if 0 <= crc32_name_or_index < len(self.entries):
                # Ambiguous between "index" and "crc value" for small ints; prefer index
                # lookup since that's the common case, but fall back to crc match.
                candidate = self.entries[crc32_name_or_index]
                return candidate
            for e in self.entries:
                if e.crc32 == crc32_name_or_index:
                    return e
            raise KeyError(f"no entry with index/crc32 {crc32_name_or_index}")
        key = str(crc32_name_or_index).lower().removeprefix("0x")
        for e in self.entries:
            if e.crc32_hex == key:
                return e
        raise KeyError(f"no entry with crc32_name {crc32_name_or_index!r}")


def _read_header_and_index(f) -> tuple[bytes, int, int, list, int]:
    f.seek(0)
    head = f.read(HEADER_SIZE)
    if len(head) < HEADER_SIZE or head[:16] != MAGIC:
        raise GearFormatError(f"not a GEAR BigFile (magic={head[:16]!r})")
    version_tag = head[16:24]
    count = struct.unpack_from("<I", head, 24)[0]
    timestamp = struct.unpack_from("<I", head, 28)[0]
    offsets_at, sizes_at, crcs_at, flags_at, table_end = _table_layout(count)
    f.seek(offsets_at)
    index_blob = f.read(table_end - offsets_at)
    if len(index_blob) != table_end - offsets_at:
        raise GearFormatError("index tables extend beyond archive / truncated read")
    entries = []
    for i in range(count):
        off, hi = struct.unpack_from("<II", index_blob, 8 * i)
        size = struct.unpack_from("<I", index_blob, 8 * count + 4 * i)[0]
        crc = struct.unpack_from("<I", index_blob, 8 * count + 4 * count + 4 * i)[0]
        flag = index_blob[8 * count + 4 * count + 4 * count + i]
        entries.append(GearEntry(index=i, offset=off, offset_hi=hi, size=size, crc32=crc, flag=flag))
    return version_tag, timestamp, count, entries, table_end


def read_index_only(path: Union[str, Path]) -> GearArchive:
    """Fast parse: header + index tables only, no payload bytes loaded."""
    path = Path(path)
    file_size = path.stat().st_size
    with path.open("rb") as f:
        version_tag, timestamp, count, entries, table_end = _read_header_and_index(f)
    tile_order = [e.index for e in sorted(entries, key=lambda e: e.offset)]
    return GearArchive(
        version_tag=version_tag,
        timestamp=timestamp,
        entries=entries,
        table_end=table_end,
        file_size=file_size,
        tile_order=tile_order,
        leading_orphan=b"",
        trailing_orphan=b"",
        tiles=None,
    )


def read_gear_archive(path: Union[str, Path], load_payloads: bool = True) -> GearArchive:
    """Full parse. With load_payloads=True, also slices every entry's exact
    on-disk tile (offset-to-next-offset span) plus the leading/trailing
    orphan regions, giving everything write_gear_archive needs to reproduce
    the file byte-for-byte.
    """
    path = Path(path)
    with path.open("rb") as f:
        version_tag, timestamp, count, entries, table_end = _read_header_and_index(f)
        f.seek(0, os.SEEK_END)
        file_size = f.tell()
        if count == 0:
            return GearArchive(version_tag, timestamp, [], table_end, file_size, [], b"", b"", {})
        by_off = sorted(entries, key=lambda e: e.offset)
        tile_order = [e.index for e in by_off]
        tiles = None
        leading_orphan = b""
        trailing_orphan = b""
        if load_payloads:
            tiles = {}
            f.seek(table_end)
            leading_orphan = f.read(by_off[0].offset - table_end)
            for a, b in zip(by_off, by_off[1:]):
                width = b.offset - a.offset
                f.seek(a.offset)
                data = f.read(width)
                if len(data) != width:
                    raise GearFormatError(f"short read for entry {a.index} tile")
                tiles[a.index] = data
            last = by_off[-1]
            f.seek(last.offset)
            width = file_size - last.offset
            data = f.read(width)
            if len(data) != width:
                raise GearFormatError(f"short read for entry {last.index} tile (last)")
            tiles[last.index] = data
            trailing_orphan = b""  # last tile already consumes to EOF by construction
    return GearArchive(
        version_tag=version_tag,
        timestamp=timestamp,
        entries=entries,
        table_end=table_end,
        file_size=file_size,
        tile_order=tile_order,
        leading_orphan=leading_orphan,
        trailing_orphan=trailing_orphan,
        tiles=tiles,
    )


def write_gear_archive(archive: GearArchive, output_path: Union[str, Path]) -> None:
    """Rebuild a complete GEAR BigFile from a parsed GearArchive structure.

    Requires archive.tiles to be populated (i.e. read_gear_archive was called
    with load_payloads=True, or tiles were filled in by the caller). Entry
    offsets are taken verbatim from archive.entries -- this function does not
    silently "fix up" offsets; instead it asserts that the layout it writes
    (table_end, then leading_orphan, then each tile in tile_order, then
    trailing_orphan) lands every tile at exactly the offset recorded for it,
    so any inconsistency between the structure and a valid packed layout
    raises instead of silently producing a corrupt file.
    """
    if archive.tiles is None:
        raise ValueError("archive.tiles must be populated to write a full archive")
    count = archive.count
    offsets_at, sizes_at, crcs_at, flags_at, table_end = _table_layout(count)
    if table_end != archive.table_end:
        raise GearFormatError(f"table_end mismatch: computed {table_end} vs recorded {archive.table_end}")

    out = bytearray()
    out += MAGIC
    out += archive.version_tag
    out += struct.pack("<I", count)
    out += struct.pack("<I", archive.timestamp)
    assert len(out) == HEADER_SIZE

    offsets_buf = bytearray(8 * count)
    sizes_buf = bytearray(4 * count)
    crcs_buf = bytearray(4 * count)
    flags_buf = bytearray(count)
    for e in archive.entries:
        struct.pack_into("<II", offsets_buf, 8 * e.index, e.offset, e.offset_hi)
        struct.pack_into("<I", sizes_buf, 4 * e.index, e.size)
        struct.pack_into("<I", crcs_buf, 4 * e.index, e.crc32)
        flags_buf[e.index] = e.flag
    out += offsets_buf
    out += sizes_buf
    out += crcs_buf
    out += flags_buf
    assert len(out) == table_end

    cursor = table_end
    out += archive.leading_orphan
    cursor += len(archive.leading_orphan)
    for idx in archive.tile_order:
        entry = archive.entries[idx]
        if entry.offset != cursor:
            raise GearFormatError(
                f"layout inconsistency: entry {idx} recorded offset {entry.offset} "
                f"but computed layout places it at {cursor}"
            )
        tile = archive.tiles[idx]
        out += tile
        cursor += len(tile)
    out += archive.trailing_orphan
    cursor += len(archive.trailing_orphan)
    if cursor != archive.file_size:
        raise GearFormatError(f"rebuilt size {cursor} != recorded file_size {archive.file_size}")

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(bytes(out))


def chunk_and_zlib_compress(payload: bytes, block_size: int = 8192, level: int = 9) -> bytes:
    """Optional helper: re-create the observed convention of real GEAR
    entries (a sequence of independently zlib-compressed <=8192-byte
    decoded blocks, concatenated with no inter-block padding). Not required
    by the container format itself -- only useful if the caller wants newly
    authored content to look like a "native" entry for a real game loader.
    """
    out = bytearray()
    for i in range(0, len(payload), block_size):
        out += zlib.compress(payload[i:i + block_size], level)
    return bytes(out)


def replace_gear_entry(
    path: Union[str, Path],
    crc32_name_or_index: Union[int, str],
    new_tile_bytes: bytes,
    output_path: Union[str, Path],
    declared_size: Optional[int] = None,
    alignment: int = 16,
) -> dict:
    """Surgically replace one entry's on-disk payload with new_tile_bytes of
    ARBITRARY length (same, larger, or smaller than the original).

    Strategy (matches the task's recommended, safest approach): copy the
    original file byte-for-byte, append new_tile_bytes (zero-padded up to
    `alignment`) at the end, and patch only that entry's 8-byte offset and
    4-byte size fields in the index. Every other byte in the file --
    including every other entry's payload, the crc/flag tables, the header,
    and any orphan regions -- is left completely untouched.

    new_tile_bytes is treated as an opaque raw blob stored exactly as given
    (no zlib wrapping is applied). declared_size controls what is written
    into the index's "size" field; it defaults to len(new_tile_bytes). Real
    "size" semantics are content-format-dependent (see module docstring) and
    not interpreted by the container itself, so any value is structurally
    valid; pass declared_size explicitly if the consumer of this archive
    expects specific semantics (e.g. a decoded-length convention).
    """
    path = Path(path)
    output_path = Path(output_path)
    if os.path.normcase(str(output_path.resolve())) == os.path.normcase(str(path.resolve())):
        raise ValueError("refusing to overwrite the source archive in place")

    archive = read_index_only(path)
    try:
        target = archive.find(crc32_name_or_index)
    except KeyError:
        raise

    output_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(path, output_path)

    new_size = len(new_tile_bytes) if declared_size is None else declared_size

    with output_path.open("r+b") as f:
        f.seek(0, os.SEEK_END)
        end = f.tell()
        padding = (-end) % max(1, alignment)
        new_offset = end + padding
        if padding:
            f.write(b"\0" * padding)
        f.write(new_tile_bytes)

        offsets_at, sizes_at, crcs_at, flags_at, table_end = _table_layout(archive.count)
        f.seek(offsets_at + 8 * target.index)
        f.write(struct.pack("<II", new_offset, 0))
        f.seek(sizes_at + 4 * target.index)
        f.write(struct.pack("<I", new_size))
        f.flush()
        os.fsync(f.fileno())

    with output_path.open("rb") as f:
        offsets_at, sizes_at, crcs_at, flags_at, table_end = _table_layout(archive.count)
        f.seek(offsets_at + 8 * target.index)
        verify_offset, verify_hi = struct.unpack("<II", f.read(8))
        f.seek(sizes_at + 4 * target.index)
        verify_size = struct.unpack("<I", f.read(4))[0]
        f.seek(verify_offset)
        written = f.read(verify_size if declared_size is not None else len(new_tile_bytes))
    if written != new_tile_bytes:
        raise GearFormatError("round-trip verification failed: written tile bytes do not match input")

    return {
        "crc32_name": target.crc32_hex,
        "index": target.index,
        "old_offset": target.offset,
        "old_declared_size": target.size,
        "new_offset": new_offset,
        "new_declared_size": new_size,
        "new_tile_bytes_len": len(new_tile_bytes),
        "output": str(output_path),
    }


def read_entry_tile(path: Union[str, Path], crc32_name_or_index: Union[int, str]) -> bytes:
    """Read back exactly one entry's raw tile bytes, using fresh index-only
    parsing (does not reuse any previously loaded archive state)."""
    archive = read_index_only(path)
    target = archive.find(crc32_name_or_index)
    by_off = sorted(archive.entries, key=lambda e: e.offset)
    pos = next(i for i, e in enumerate(by_off) if e.index == target.index)
    width = (by_off[pos + 1].offset - target.offset) if pos + 1 < len(by_off) else (archive.file_size - target.offset)
    with Path(path).open("rb") as f:
        f.seek(target.offset)
        return f.read(width)


def diff_outside_region(path_a: Union[str, Path], path_b: Union[str, Path], exempt_ranges: list) -> list:
    """Return a list of (start, end) byte ranges where path_a and path_b
    differ, EXCLUDING any range contained in exempt_ranges (list of
    (start, end) tuples, half-open). Compares in chunks to avoid pulling
    huge files fully into memory. Any difference outside the exempt ranges
    indicates an unintended mutation.
    """
    CHUNK = 4 * 1024 * 1024
    diffs = []
    with Path(path_a).open("rb") as fa, Path(path_b).open("rb") as fb:
        pos = 0
        while True:
            a = fa.read(CHUNK)
            b = fb.read(CHUNK)
            if not a and not b:
                break
            n = min(len(a), len(b))
            run_start = None
            for i in range(n):
                if a[i] != b[i]:
                    if run_start is None:
                        run_start = i
                else:
                    if run_start is not None:
                        diffs.append((pos + run_start, pos + i))
                        run_start = None
            if run_start is not None:
                diffs.append((pos + run_start, pos + n))
            if len(a) != len(b):
                diffs.append((pos + n, pos + max(len(a), len(b))))
            pos += n
            if len(a) < CHUNK and len(b) < CHUNK:
                break
    def exempt(r):
        s, e = r
        for es, ee in exempt_ranges:
            if s >= es and e <= ee:
                return True
        return False
    return [d for d in diffs if not exempt(d)]
