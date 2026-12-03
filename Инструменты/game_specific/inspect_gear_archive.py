#!/usr/bin/env python3
"""Inventory the indexed chunks in a Yeti/GEAR-style BigFile."""
from __future__ import annotations

import argparse
import json
import struct
import zlib
from pathlib import Path

MAGIC = b"[ GEAR BigFile ]"
ZLIB_HEADERS = (b"\x78\x01", b"\x78\x5e", b"\x78\x9c", b"\x78\xda")


def embedded_streams(chunk: bytes) -> list[dict]:
    """Return independently zlib-decoded blocks in their physical order."""
    streams = []
    pos = 0
    while pos < len(chunk) - 2:
        starts = [chunk.find(sig, pos) for sig in ZLIB_HEADERS]
        starts = [x for x in starts if x >= 0]
        if not starts:
            break
        start = min(starts)
        dec = zlib.decompressobj()
        try:
            data = dec.decompress(chunk[start:])
        except zlib.error:
            pos = start + 1
            continue
        consumed = len(chunk[start:]) - len(dec.unused_data)
        if consumed <= 0:
            break
        streams.append({"offset": start, "data": data, "eof": dec.eof})
        pos = start + consumed
    return streams


def dds_expected_size(header: bytes) -> int | None:
    if len(header) < 128 or header[:4] != b"DDS ":
        return None
    height, width = struct.unpack_from("<II", header, 12)
    mip_count = struct.unpack_from("<I", header, 28)[0] or 1
    fourcc = header[84:88]
    block_bytes = {b"DXT1": 8, b"DXT3": 16, b"DXT5": 16}.get(fourcc)
    if width <= 0 or height <= 0 or block_bytes is None or mip_count > 16:
        return None
    size = 128
    for mip in range(mip_count):
        w, h = max(1, width >> mip), max(1, height >> mip)
        size += max(1, (w + 3) // 4) * max(1, (h + 3) // 4) * block_bytes
    return size


def complete_dds_images(streams: list[dict]) -> tuple[list[bytes], list[dict]]:
    images = []
    incomplete = []
    current = bytearray()
    expected = None
    for stream in streams:
        data = stream["data"]
        if data.startswith(b"DDS "):
            if current:
                incomplete.append({"size": len(current), "expected": expected})
            current = bytearray()
            expected = dds_expected_size(data)
        elif not current:
            continue
        current.extend(data)
        while expected and len(current) >= expected:
            images.append(bytes(current[:expected]))
            remainder = current[expected:]
            current = bytearray()
            expected = None
            if remainder.startswith(b"DDS "):
                current = bytearray(remainder)
                expected = dds_expected_size(remainder)
            elif remainder:
                incomplete.append({"size": len(remainder), "expected": None, "trailing": True})
    if current:
        incomplete.append({"size": len(current), "expected": expected})
    return images, incomplete


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("archive", type=Path)
    ap.add_argument("--report", type=Path, required=True)
    ap.add_argument("--extract-dds", type=Path)
    ap.add_argument("--extract-decoded", type=Path, help="Write selected concatenated zlib-decoded GEAR payloads")
    ap.add_argument("--entry-crc", action="append", default=[], help="CRC ID to extract; may be repeated")
    args = ap.parse_args()
    blob = args.archive.read_bytes()
    if blob[:16] != MAGIC:
        raise SystemExit(f"Unsupported magic: {blob[:16]!r}")
    count = struct.unpack_from("<I", blob, 24)[0]
    offsets_at = 32
    sizes_at = offsets_at + 8 * count
    crcs_at = sizes_at + 4 * count
    table_end = crcs_at + 4 * count
    if table_end > len(blob):
        raise SystemExit("Index tables extend beyond archive")

    rows = []
    dds_count = 0
    invalid = []
    if args.extract_dds:
        args.extract_dds.mkdir(parents=True, exist_ok=True)
    selected_crcs = {x.lower().removeprefix("0x") for x in args.entry_crc}
    if args.extract_decoded:
        args.extract_decoded.mkdir(parents=True, exist_ok=True)
    for i in range(count):
        offset, high = struct.unpack_from("<II", blob, offsets_at + 8 * i)
        size = struct.unpack_from("<I", blob, sizes_at + 4 * i)[0]
        crc = struct.unpack_from("<I", blob, crcs_at + 4 * i)[0]
        row = {"index": i, "crc32_name": f"{crc:08x}", "offset": offset, "offset_hi": high, "size": size}
        end = offset + size
        if high != 0 or offset < table_end or offset >= len(blob):
            row["status"] = "invalid_range"
            invalid.append(row)
            rows.append(row)
            continue
        truncated_tail = end > len(blob)
        chunk = blob[offset:min(end, len(blob))]
        streams = embedded_streams(chunk)
        decoded_payload = b"".join(stream["data"] for stream in streams)
        images, incomplete = complete_dds_images(streams)
        dds_count += len(images)
        row.update({
            "status": "dds" if images else ("incomplete" if incomplete else "no_dds"),
            "zlib_blocks": len(streams),
            "decoded_size": len(decoded_payload),
            "dds_images": len(images),
            "incomplete_payloads": incomplete,
        })
        if truncated_tail:
            row["declared_range_truncated_at_eof"] = True
        if args.extract_dds:
            for image_index, image in enumerate(images, 1):
                suffix = f"_{image_index:02d}" if len(images) > 1 else ""
                (args.extract_dds / f"{crc:08x}{suffix}.dds").write_bytes(image)
        if args.extract_decoded and (not selected_crcs or f"{crc:08x}" in selected_crcs):
            (args.extract_decoded / f"{crc:08x}.sb6").write_bytes(decoded_payload)
        if incomplete and not images:
            invalid.append(row)
        rows.append(row)

    report = {
        "archive": str(args.archive),
        "bytes": len(blob),
        "magic": MAGIC.decode("ascii"),
        "count": count,
        "table_end": table_end,
        "dds_payloads": dds_count,
        "invalid_ranges": invalid,
        "entries": rows,
    }
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"entries={count} DDS_payloads={dds_count} invalid_ranges={len(invalid)} table_end={table_end}")
    print(f"report={args.report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
