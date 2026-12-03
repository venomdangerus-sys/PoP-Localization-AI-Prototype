#!/usr/bin/env python3
"""
Build and verify a PS3-ready, Cyrillic-augmented copy of the menu font
resource MenuBoot_wow_ff0b5cba.bin (texture key 0x0B0041BB / FONTDESC key
0xE0048B3), without touching any existing Latin/digit/punctuation glyph.

What this does
---------------
1. Loads the real PS3 resource bytes (read-only source:
   analysis/menu_resources_raw/ps3_sot/MenuBoot_wow_ff0b5cba.bin).
2. Confirms the font atlas texture is 512x128, POP texture_type 0 ("Raw
   BGR(A)", 32-bit per pixel, B,G,R,A byte order, no mip chain -- payload is
   exactly width*height*4 bytes) and that its RGB channel is flat white
   (255,255,255) everywhere, both in existing glyph ink and in the
   background -- confirmed empirically this session by sampling pixels; only
   the alpha channel carries glyph shape. This means augmenting the atlas
   never needs to touch R/G/B at all, only alpha bytes in genuinely free
   pixel regions.
3. Computes the single contiguous free pixel rectangle inside the existing
   glyph grid that is large enough to hold a full 33-letter uppercase
   Cyrillic set at a legible, consistent size: row 1 of the atlas (pixel y
   16..43, the same 27px-tall band the original layout uses) is almost
   empty -- only 5 of PS3's 112 existing glyphs live there -- leaving one
   contiguous free run of 435 px (x=77..512). This is verified by directly
   re-deriving it from ps3_fontdesc_table.csv at runtime (not hard-coded),
   so the script fails loudly if that assumption is ever violated by a
   change to the table.
4. Renders all 33 uppercase Cyrillic letters with Pillow using Arial Narrow
   Bold (ARIALNB.TTF, 19pt -- the largest size at which the whole alphabet's
   total advance width fits inside the 435px free run with 1px inter-glyph
   gaps; see analysis/font_patch_test_glyphmetrics.txt for the exact
   per-letter bbox measurements that drove this choice), anti-aliased, white
   ink, using each glyph's own font-metrics bounding box so letters with
   ascenders (Ё, Й) and descenders (Д, Ц, Щ) sit on a shared baseline exactly
   like a normal font would, consistent with the rest of this atlas.
5. Packs the 33 glyphs left-to-right into the free run (1px gaps, well
   inside the row's free bounds with margin to spare), and writes their
   alpha values into a copy of the resource bytes -- R/G/B bytes in that
   region are left completely untouched (already 255,255,255).
6. Appends 33 new 20-byte FONTDESC records (one per new code, from
   analysis/cyrillic_glyph_code_map.csv) immediately before the existing
   0xFFFFFFFF terminator, re-encodes the FONTDESC FileEntry's own 4-byte
   size header, and splices the result back into the full resource byte
   stream. The existing 112 records' bytes are not read, decoded, or
   rewritten in any way -- only new bytes are inserted after them.
7. Verifies the result: re-parses the new resource as a POP FileEntry
   stream (must consume every byte with no misalignment), re-decodes the
   FONTDESC table (must yield 112 + 33 = 145 glyphs, with the original 112
   byte-identical to the original file), confirms no new box overlaps any
   existing box, and re-decodes the texture's alpha channel to draw a fresh
   overlay PNG (reusing tools/decode_fontdesc_table.py's draw_overlay) so
   the new boxes can be visually confirmed landing on real glyph ink.

Outputs (all under analysis/font_patch_test/, nothing under stage/ touched):
    MenuBoot_wow_ff0b5cba_CYRILLIC.bin   -- patched resource, verified
    ps3_cyrillic_fontdesc_table.csv      -- full 145-glyph table (for review)
    ps3_cyrillic_atlas_alpha.png         -- decoded alpha channel, post-patch
    ps3_cyrillic_fontdesc_overlay.png    -- box overlay, post-patch
    verify_report.txt                    -- pass/fail log of every check
"""
from __future__ import annotations

import csv
import struct
import os
import sys
from pathlib import Path

BF_LAB_ROOT = Path(os.environ.get("POP_BF_LAB_ROOT", "")).expanduser()
if not BF_LAB_ROOT.is_dir():
    raise SystemExit("Set POP_BF_LAB_ROOT to the local bf_lab checkout directory.")
if str(BF_LAB_ROOT) not in sys.path:
    sys.path.insert(0, str(BF_LAB_ROOT))

from PIL import Image, ImageDraw, ImageFont  # noqa: E402

from bf_lab.resources import _parse_pop_file_entries  # noqa: E402
from bf_lab.textures import _scan_pop_textures, _decode_pop_texture_image  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from decode_fontdesc_table import parse_fontdesc, to_pixel_rect, dump_table, draw_overlay  # noqa: E402

SRC_BIN = ROOT / "analysis/menu_resources_raw/ps3_sot/MenuBoot_wow_ff0b5cba.bin"
PS3_TABLE_CSV = ROOT / "analysis/menu_font_probe/ps3_fontdesc_table.csv"
CODE_MAP_CSV = ROOT / "analysis/cyrillic_glyph_code_map.csv"
OUT_DIR = ROOT / "analysis/font_patch_test"
OUT_DIR.mkdir(parents=True, exist_ok=True)

FONTDESC_MAGIC = b"FONTDESC"
TEXTURE_KEY = 0x0B0041BB

FONT_PATH = "C:/Windows/Fonts/ARIALNB.TTF"  # Arial Narrow Bold
FONT_SIZE = 19
ROW_Y0, ROW_Y1 = 16, 43  # pixel band used for the new glyphs (same band as original row 1)
ROW_PAD_TOP = 3
X_GAP = 1

CYRILLIC_ORDER = "АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ"


def log(report: list[str], msg: str) -> None:
    print(msg)
    report.append(msg)


# ---------------------------------------------------------------------------
# Step 1-2: load source, confirm texture contract
# ---------------------------------------------------------------------------

def load_source() -> bytes:
    return SRC_BIN.read_bytes()


def get_texture_info(data: bytes):
    texs = [t for t in _scan_pop_textures(data) if t.key == TEXTURE_KEY]
    if len(texs) != 1:
        raise ValueError(f"Expected exactly 1 texture with key 0x{TEXTURE_KEY:08X}, found {len(texs)}")
    tex = texs[0]
    if tex.texture_type != 0:
        raise ValueError(f"Expected texture_type 0, got {tex.texture_type}")
    expected = tex.storage_width * tex.storage_height * 4
    actual = tex.data_end - tex.data_offset
    if actual != expected:
        raise ValueError(f"Unexpected payload size: {actual} != {expected} (w*h*4)")
    return tex


def confirm_flat_white_rgb(data: bytes, tex) -> None:
    """Sanity check: RGB must be (255,255,255) everywhere; only alpha varies."""
    W, H = tex.storage_width, tex.storage_height
    bad = 0
    for y in range(0, H, 3):
        for x in range(0, W, 3):
            off = tex.data_offset + (y * W + x) * 4
            b, g, r, _a = data[off:off + 4]
            if (r, g, b) != (255, 255, 255):
                bad += 1
    if bad:
        raise ValueError(f"{bad} sampled pixels are not flat white RGB -- assumption violated")


# ---------------------------------------------------------------------------
# Step 3: compute the free packing region
# ---------------------------------------------------------------------------

def compute_free_run_row1() -> tuple[int, int]:
    """Return (x_start, x_end) of the one contiguous free x-run in row 1
    (pixel y 16..43), derived from the existing glyph table, with a 1px
    margin kept against the nearest existing box."""
    with PS3_TABLE_CSV.open(encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    row1_boxes = [(int(r["px_x0"]), int(r["px_x1"])) for r in rows if int(r["px_y0"]) == ROW_Y0]
    W = 512
    occ = [False] * W
    for x0, x1 in row1_boxes:
        for x in range(max(0, x0 - 1), min(W, x1 + 1)):
            occ[x] = True
    runs = []
    x = 0
    while x < W:
        if not occ[x]:
            xs = x
            while x < W and not occ[x]:
                x += 1
            runs.append((xs, x))
        else:
            x += 1
    runs = [r for r in runs if r[1] - r[0] >= 8]
    if len(runs) != 1:
        raise ValueError(f"Expected exactly one usable free run in row 1, found {runs}")
    return runs[0]


# ---------------------------------------------------------------------------
# Step 4-5: render + pack glyphs, write alpha bytes
# ---------------------------------------------------------------------------

def render_glyph_alpha(ch: str, font) -> tuple[Image.Image, int, int]:
    """Render one character; return (alpha_image_L_mode, bbox_top, bbox_bottom)
    where bbox_top/bottom are in the font's own (0,0)-anchored coordinate
    system, so they are directly comparable across letters rendered with the
    same font/size (shared baseline)."""
    canvas = Image.new("RGBA", (80, 60), (255, 255, 255, 0))
    draw = ImageDraw.Draw(canvas)
    draw.text((0, 0), ch, font=font, fill=(255, 255, 255, 255))
    bbox = draw.textbbox((0, 0), ch, font=font)
    if bbox is None or bbox[2] <= bbox[0] or bbox[3] <= bbox[1]:
        raise ValueError(f"Could not render glyph for {ch!r} (U+{ord(ch):04X})")
    crop = canvas.crop(bbox)
    alpha = crop.split()[-1]
    return alpha, bbox[1], bbox[3]


def pack_glyphs(report: list[str]) -> list[dict]:
    """Return a list of dicts: char, code, x0, y0, x1, y1, alpha_image."""
    with CODE_MAP_CSV.open(encoding="utf-8-sig", newline="") as fh:
        code_rows = list(csv.DictReader(fh))
    code_by_char = {r["cyrillic_char"]: int(r["new_byte_code_decimal"]) for r in code_rows}
    missing = [ch for ch in CYRILLIC_ORDER if ch not in code_by_char]
    if missing:
        raise ValueError(f"Code map missing letters: {missing}")

    font = ImageFont.truetype(FONT_PATH, FONT_SIZE)
    x_start, x_end = compute_free_run_row1()
    log(report, f"Free run in row 1: x={x_start}..{x_end} (width {x_end - x_start}) at y={ROW_Y0}..{ROW_Y1}")

    rendered = []
    min_top = None
    for ch in CYRILLIC_ORDER:
        alpha, top, bottom = render_glyph_alpha(ch, font)
        rendered.append((ch, alpha, top, bottom))
        min_top = top if min_top is None else min(min_top, top)

    placements = []
    x_cursor = x_start + 1  # 1px margin from the nearest existing box
    for ch, alpha, top, bottom in rendered:
        w, h = alpha.size
        y0 = ROW_Y0 + ROW_PAD_TOP + (top - min_top)
        y1 = y0 + h
        x0 = x_cursor
        x1 = x0 + w
        if x1 > x_end:
            raise ValueError(f"Glyph {ch!r} (U+{ord(ch):04X}) overflows the free run: x1={x1} > {x_end}")
        if y1 > ROW_Y1:
            raise ValueError(f"Glyph {ch!r} overflows row band vertically: y1={y1} > {ROW_Y1}")
        placements.append({
            "char": ch, "code": code_by_char[ch],
            "x0": x0, "y0": y0, "x1": x1, "y1": y1,
            "alpha_image": alpha,
        })
        x_cursor = x1 + X_GAP

    log(report, f"Packed {len(placements)} glyphs, x_cursor ended at {x_cursor} (free run ends at {x_end})")
    return placements


def apply_alpha_writes(data: bytearray, tex, placements: list[dict]) -> None:
    W = tex.storage_width
    for p in placements:
        alpha_img = p["alpha_image"]
        w, h = alpha_img.size
        pixels = alpha_img.load()
        for dy in range(h):
            for dx in range(w):
                a = pixels[dx, dy]
                x = p["x0"] + dx
                y = p["y0"] + dy
                off = tex.data_offset + (y * W + x) * 4 + 3  # byte 3 of BGRA = alpha
                data[off] = a


# ---------------------------------------------------------------------------
# Step 6: splice new FONTDESC records
# ---------------------------------------------------------------------------

def find_fontdesc_entry(data: bytes):
    entries = _parse_pop_file_entries(data)
    magic_off = data.find(FONTDESC_MAGIC)
    if magic_off < 0:
        raise ValueError("FONTDESC magic not found")
    entry = next((e for e in entries if e.data_offset == magic_off), None)
    if entry is None:
        raise ValueError("No FileEntry boundary matches the FONTDESC magic offset")
    return entry


def find_fontdesc_terminator_offset(payload: bytes) -> int:
    """Scan records from the header to find the REAL terminator's payload-
    relative byte offset. This is NOT simply len(payload)-4: the PS3
    FileEntry's declared size (3604 B) is larger than the meaningful FONTDESC
    content (112 records end, and the terminator sits, at relative offset
    2252) -- there are 1348 trailing padding/garbage bytes after the
    terminator that the engine's reader never reaches (it stops at the first
    0xFFFFFFFF). Confirmed empirically this session by walking the real
    records. Those trailing bytes are preserved untouched by this script;
    only the terminator's position is what matters for insertion."""
    if payload[:8] != FONTDESC_MAGIC:
        raise ValueError("Payload does not start with FONTDESC magic")
    pos = 12
    while True:
        (code,) = struct.unpack_from("<I", payload, pos)
        if code == 0xFFFFFFFF:
            return pos
        pos += 20
        if pos > len(payload):
            raise ValueError("Ran off the end of the FONTDESC payload without finding the terminator")


def build_new_fontdesc_payload(old_payload: bytes, placements: list[dict], W: int, H: int) -> bytes:
    term_off = find_fontdesc_terminator_offset(old_payload)
    (term_val,) = struct.unpack_from("<I", old_payload, term_off)
    if term_val != 0xFFFFFFFF:
        raise ValueError(f"Expected terminator 0xFFFFFFFF at offset {term_off}, got 0x{term_val:08X}")

    new_records = bytearray()
    for p in placements:
        u0 = p["x0"] / W
        v0 = p["y0"] / H
        u1 = p["x1"] / W
        v1 = p["y1"] / H
        new_records += struct.pack("<Iffff", p["code"], u0, v0, u1, v1)

    new_payload = old_payload[:term_off] + bytes(new_records) + old_payload[term_off:]
    return new_payload


def splice_entry_payload(data: bytes, entry, new_payload: bytes) -> bytes:
    """Replace one flat POP FileEntry's payload (12-byte header: size, magic,
    key immediately followed by `size` bytes), updating only its own size
    field. Magic and key are preserved unchanged. Everything before the
    entry's header is untouched; everything after the old payload is kept,
    shifted naturally by concatenation (the container is purely sequential --
    no outer absolute offsets reference these bytes)."""
    header_start = entry.offset
    out = bytearray()
    out += data[:header_start]
    out += struct.pack("<I", len(new_payload))          # new size
    out += data[header_start + 4:header_start + 8]      # magic, unchanged
    out += data[header_start + 8:header_start + 12]     # key, unchanged
    out += new_payload
    out += data[entry.data_offset + entry.size:]        # rest of file, unchanged content, shifted position
    return bytes(out)


# ---------------------------------------------------------------------------
# Step 7: verification
# ---------------------------------------------------------------------------

def boxes_overlap(a, b) -> bool:
    ax0, ay0, ax1, ay1 = a
    bx0, by0, bx1, by1 = b
    return not (ax1 <= bx0 or bx1 <= ax0 or ay1 <= by0 or by1 <= ay0)


def verify(original_data: bytes, new_data: bytes, placements: list[dict], report: list[str]) -> None:
    # 1. New payload must still be a well-formed POP container (consumes every byte).
    entries = _parse_pop_file_entries(new_data)
    log(report, f"PASS: re-parsed {len(entries)} POP FileEntry records, no misalignment")

    # 2. FONTDESC must now have 112 + 33 glyphs.
    glyphs_new = parse_fontdesc(new_data)
    glyphs_old = parse_fontdesc(original_data)
    if len(glyphs_new) != len(glyphs_old) + len(placements):
        raise AssertionError(f"Expected {len(glyphs_old)}+{len(placements)} glyphs, got {len(glyphs_new)}")
    log(report, f"PASS: FONTDESC now defines {len(glyphs_new)} glyphs ({len(glyphs_old)} original + {len(placements)} new)")

    # 3. Original 112 records must be byte-identical (same UV values).
    for code, uv in glyphs_old.items():
        if glyphs_new.get(code) != uv:
            raise AssertionError(f"Existing code {code} changed: {uv} -> {glyphs_new.get(code)}")
    log(report, "PASS: all 112 original glyph UV records are byte-identical to the source file")

    # 4. No overlap between new boxes and existing boxes (or each other).
    tex = get_texture_info(new_data)
    W, H = tex.storage_width, tex.storage_height
    old_boxes = {code: to_pixel_rect(uv, W, H) for code, uv in glyphs_old.items()}
    new_boxes = {p["code"]: (p["x0"], p["y0"], p["x1"], p["y1"]) for p in placements}
    for ncode, nbox in new_boxes.items():
        for ocode, obox in old_boxes.items():
            if boxes_overlap(nbox, obox):
                raise AssertionError(f"New code {ncode} box {nbox} overlaps existing code {ocode} box {obox}")
        for ncode2, nbox2 in new_boxes.items():
            if ncode2 != ncode and boxes_overlap(nbox, nbox2):
                raise AssertionError(f"New code {ncode} box {nbox} overlaps new code {ncode2} box {nbox2}")
    log(report, "PASS: no new glyph box overlaps any existing or other new glyph box")

    # 5. Confirm every original texture pixel outside the edited region is unchanged.
    tex_old = get_texture_info(original_data)
    changed_px = 0
    edited_offsets = set()
    for p in placements:
        for dy in range(p["y1"] - p["y0"]):
            for dx in range(p["x1"] - p["x0"]):
                x, y = p["x0"] + dx, p["y0"] + dy
                edited_offsets.add(tex.data_offset + (y * W + x) * 4 + 3)
    old_payload = original_data[tex_old.data_offset:tex_old.data_end]
    new_payload = new_data[tex.data_offset:tex.data_end]
    if len(old_payload) != len(new_payload):
        raise AssertionError("Texture payload length changed unexpectedly")
    for i in range(len(old_payload)):
        if old_payload[i] != new_payload[i] and (tex.data_offset + i) not in edited_offsets:
            changed_px += 1
    if changed_px:
        raise AssertionError(f"{changed_px} texture bytes changed outside the intended edit region")
    log(report, "PASS: texture payload unchanged outside the new glyphs' own alpha bytes")

    # 6. Decode alpha channel + draw overlay for visual confirmation.
    img = _decode_pop_texture_image(new_data, tex)
    alpha_img = img.split()[-1]
    alpha_path = OUT_DIR / "ps3_cyrillic_atlas_alpha.png"
    alpha_img.save(alpha_path)
    log(report, f"Wrote decoded alpha channel: {alpha_path}")

    overlay_path = OUT_DIR / "ps3_cyrillic_fontdesc_overlay.png"
    draw_overlay(alpha_path, glyphs_new, W, H, overlay_path, scale=3)
    log(report, f"Wrote overlay with all {len(glyphs_new)} boxes: {overlay_path}")

    table_csv = OUT_DIR / "ps3_cyrillic_fontdesc_table.csv"
    dump_table(glyphs_new, W, H, table_csv)
    log(report, f"Wrote full post-patch glyph table: {table_csv}")

    # 7. Spot-check: crop each new glyph box from the decoded alpha image and
    # confirm it is not blank (i.e. real ink landed inside the box).
    blank = []
    for p in placements:
        crop = alpha_img.crop((p["x0"], p["y0"], p["x1"], p["y1"]))
        if crop.getextrema()[1] == 0:
            blank.append(p["char"])
    if blank:
        raise AssertionError(f"These new glyphs have NO ink in their box: {blank}")
    log(report, "PASS: every new glyph box contains non-zero ink in the decoded atlas")


def main() -> None:
    report: list[str] = []
    data = load_source()
    tex = get_texture_info(data)
    log(report, f"Loaded {SRC_BIN.name}: {len(data)} bytes, atlas {tex.storage_width}x{tex.storage_height}, type {tex.texture_type}")
    confirm_flat_white_rgb(data, tex)
    log(report, "PASS: RGB channel is flat white (255,255,255) across sampled pixels")

    placements = pack_glyphs(report)

    mutable = bytearray(data)
    apply_alpha_writes(mutable, tex, placements)

    fontdesc_entry = find_fontdesc_entry(bytes(mutable))
    old_fontdesc_payload = bytes(mutable[fontdesc_entry.data_offset:fontdesc_entry.data_offset + fontdesc_entry.size])
    new_fontdesc_payload = build_new_fontdesc_payload(old_fontdesc_payload, placements, tex.storage_width, tex.storage_height)
    log(report, f"FONTDESC payload: {len(old_fontdesc_payload)} -> {len(new_fontdesc_payload)} bytes (+{len(new_fontdesc_payload) - len(old_fontdesc_payload)})")

    final_data = splice_entry_payload(bytes(mutable), fontdesc_entry, new_fontdesc_payload)

    verify(data, final_data, placements, report)

    out_bin = OUT_DIR / "MenuBoot_wow_ff0b5cba_CYRILLIC.bin"
    out_bin.write_bytes(final_data)
    log(report, f"Wrote patched resource: {out_bin} ({len(final_data)} bytes, was {len(data)})")

    (OUT_DIR / "verify_report.txt").write_text("\n".join(report), encoding="utf-8")
    print("\nAll checks passed.")


if __name__ == "__main__":
    main()
