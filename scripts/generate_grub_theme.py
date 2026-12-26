#!/usr/bin/env python3
"""Deterministically generate the 2880x1920 (3:2 HiDPI) GRUB gfxmenu theme for Surface Pro X.

Generates into assets/grub-theme/:
  - PFF2 (.pf2) bitmap fonts matching upstream GRUB grub-core/font/font.c & util/grub-mkfont.c
  - 9-slice / 3-slice dark UI pixmaps (menu_*.png, select_*.png, progress_bar_*.png, progress_hl_*.png)
  - Lightweight 3:2 dark slate background (background.png)
  - Clean geometric & project-logo OS/action icons (icons/{googlebook,windows,rescue,reboot,shutdown}.png)
  - Responsive percentage-layout theme.txt (UTF-8 without BOM, LF line endings)

Run:
  uv run --with pillow python scripts/generate_grub_theme.py
"""
from __future__ import annotations

import argparse
import math
from pathlib import Path
import struct
from typing import Dict, List, Sequence, Tuple

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT_DIR = ROOT / 'assets' / 'grub-theme'
DEFAULT_LOGO_PATH = ROOT / 'assets' / 'logo.png'

# Printable ASCII 0x20..0x7E plus common punctuation/arrows in strictly ascending Unicode order.
EXTRA_CODEPOINTS: Tuple[int, ...] = (
    0x00A0,  # NO-BREAK SPACE
    0x00B7,  # MIDDLE DOT
    0x00D7,  # MULTIPLICATION SIGN
    0x2013,  # EN DASH
    0x2014,  # EM DASH
    0x2022,  # BULLET
    0x2026,  # HORIZONTAL ELLIPSIS
    0x2190,  # LEFTWARDS ARROW
    0x2191,  # UPWARDS ARROW
    0x2192,  # RIGHTWARDS ARROW
    0x2193,  # DOWNWARDS ARROW
)
DEFAULT_CODEPOINTS: Tuple[int, ...] = tuple(sorted(set(range(0x20, 0x7F)) | set(EXTRA_CODEPOINTS)))


class Pf2Glyph:
    """Single PFF2 glyph record matching struct grub_font_glyph in grub-core/font/font.c."""

    __slots__ = ('code', 'width', 'height', 'x_offset', 'y_offset', 'device_width', 'bitmap')

    def __init__(
        self,
        code: int,
        width: int,
        height: int,
        x_offset: int,
        y_offset: int,
        device_width: int,
        bitmap: bytes,
    ) -> None:
        expected_bytes = (width * height + 7) // 8
        if len(bitmap) != expected_bytes:
            raise ValueError(
                f'Glyph U+{code:04X} bitmap length {len(bitmap)} != expected {expected_bytes} '
                f'for {width}x{height}'
            )
        self.code = int(code)
        self.width = int(width)
        self.height = int(height)
        self.x_offset = int(x_offset)
        self.y_offset = int(y_offset)
        self.device_width = int(device_width)
        self.bitmap = bytes(bitmap)


def pack_1bpp_msb_tight(rows: Sequence[Sequence[int]], width: int, height: int) -> bytes:
    """Pack a 2D boolean/0-1 bitmap into GRUB PFF2 tight 1-bit MSB-first stream (no row padding)."""
    if width == 0 or height == 0:
        return b''
    total_bits = width * height
    out = bytearray((total_bits + 7) // 8)
    bit_index = 0
    for y in range(height):
        row = rows[y]
        for x in range(width):
            if row[x]:
                out[bit_index >> 3] |= 0x80 >> (bit_index & 7)
            bit_index += 1
    return bytes(out)


def unpack_1bpp_msb_tight(bitmap: bytes, width: int, height: int) -> List[List[int]]:
    """Unpack a GRUB PFF2 tight 1-bit MSB-first stream back into a height x width 0/1 matrix."""
    expected = (width * height + 7) // 8
    if len(bitmap) != expected:
        raise ValueError(f'Invalid 1bpp buffer size {len(bitmap)} for {width}x{height} (expected {expected})')
    rows: List[List[int]] = []
    bit_index = 0
    for _y in range(height):
        row: List[int] = []
        for _x in range(width):
            byte_val = bitmap[bit_index >> 3]
            bit_val = 1 if (byte_val & (0x80 >> (bit_index & 7))) else 0
            row.append(bit_val)
            bit_index += 1
        rows.append(row)
    return rows


def _draw_custom_arrow_glyph(code: int, size: int, bold: bool) -> Pf2Glyph:
    """Render clean geometric arrow glyphs independent of font arrow coverage."""
    ascent = max(1, int(round(size * 0.78)))
    glyph_w = max(8, int(round(size * 0.56)))
    glyph_h = max(8, int(round(size * 0.62)))
    if glyph_w % 2 == 0:
        glyph_w += 1
    if glyph_h % 2 == 0:
        glyph_h += 1
    scale = 4
    W, H = glyph_w * scale, glyph_h * scale
    img = Image.new('L', (W, H), 0)
    draw = ImageDraw.Draw(img)
    stroke = max(scale, int(round((size * (0.11 if bold else 0.085)) * scale)))
    cx, cy = W // 2, H // 2
    pad = scale * 2
    head = max(scale * 3, int(min(W, H) * 0.34))

    if code == 0x2191:  # UP
        draw.line([(cx, pad + stroke // 2), (cx, H - pad)], fill=255, width=stroke)
        draw.line([(cx - head, pad + head), (cx, pad), (cx + head, pad + head)], fill=255, width=stroke, joint='curve')
    elif code == 0x2193:  # DOWN
        draw.line([(cx, pad), (cx, H - pad - stroke // 2)], fill=255, width=stroke)
        draw.line([(cx - head, H - pad - head), (cx, H - pad), (cx + head, H - pad - head)], fill=255, width=stroke, joint='curve')
    elif code == 0x2190:  # LEFT
        draw.line([(pad + stroke // 2, cy), (W - pad, cy)], fill=255, width=stroke)
        draw.line([(pad + head, cy - head), (pad, cy), (pad + head, cy + head)], fill=255, width=stroke, joint='curve')
    elif code == 0x2192:  # RIGHT
        draw.line([(pad, cy), (W - pad - stroke // 2, cy)], fill=255, width=stroke)
        draw.line([(W - pad - head, cy - head), (W - pad, cy), (W - pad - head, cy + head)], fill=255, width=stroke, joint='curve')

    small = img.resize((glyph_w, glyph_h), Image.Resampling.BOX)
    bbox = small.point(lambda p: 255 if p >= 105 else 0).getbbox()
    if bbox is None:
        return Pf2Glyph(code, 0, 0, 0, 0, glyph_w + 2, b'')
    x0, y0, x1, y1 = bbox
    w, h = x1 - x0, y1 - y0
    rows = [
        [1 if small.getpixel((x0 + x, y0 + y)) >= 105 else 0 for x in range(w)]
        for y in range(h)
    ]
    x_ofs = max(1, (glyph_w - w) // 2)
    y_ofs = max(0, (ascent - h) // 2)
    adv = glyph_w + max(2, size // 12)
    return Pf2Glyph(code, w, h, x_ofs, y_ofs, adv, pack_1bpp_msb_tight(rows, w, h))


def render_pf2_glyphs(
    size: int,
    bold: bool = False,
    ttf_path: Path | None = None,
    codepoints: Sequence[int] = DEFAULT_CODEPOINTS,
) -> Tuple[int, int, List[Pf2Glyph]]:
    """Render glyphs into 1-bit PFF2 bitmaps using Pillow's bundled CC0 Aileron font (or explicit TTF)."""
    if ttf_path is not None:
        font = ImageFont.truetype(str(ttf_path), size=size)
    else:
        # Pillow 10.1+ bundles Aileron-Regular under CC0 1.0 Public Domain.
        font = ImageFont.load_default(size=size)

    raw_ascent, raw_descent = font.getmetrics()
    ascent = max(1, int(raw_ascent))
    descent = max(1, int(raw_descent))

    canvas_w = max(128, size * 4)
    canvas_h = max(128, (ascent + descent) * 3)
    pen_x = size
    baseline_y = size + ascent

    glyphs: List[Pf2Glyph] = []
    for code in sorted(set(codepoints)):
        if code in (0x2190, 0x2191, 0x2192, 0x2193):
            glyphs.append(_draw_custom_arrow_glyph(code, size=size, bold=bold))
            continue

        ch = ' ' if code == 0x00A0 else chr(code)
        adv_float = font.getlength(ch)
        extra_bold_px = 1 if (bold and size >= 24) else 0
        device_width = max(1, int(round(adv_float)) + extra_bold_px)

        if ch == ' ':
            glyphs.append(Pf2Glyph(code, 0, 0, 0, 0, device_width, b''))
            continue

        img = Image.new('L', (canvas_w, canvas_h), 0)
        draw = ImageDraw.Draw(img)
        # anchor='ls' draws with left bearing at pen_x and baseline at baseline_y.
        draw.text((pen_x, baseline_y), ch, fill=255, font=font, anchor='ls')

        # Threshold grayscale anti-aliased alpha into clean 1-bit glyph mask;
        # for synthetic bold, horizontally dilate by 1px before thresholding.
        threshold = 112
        binary = img.point(lambda p: 255 if p >= threshold else 0)
        if extra_bold_px:
            shifted = Image.new('L', (canvas_w, canvas_h), 0)
            shifted.paste(binary, (1, 0))
            binary = Image.eval(Image.blend(binary, shifted, 0.5), lambda p: 255 if p >= 64 else 0)

        bbox = binary.getbbox()
        if bbox is None:
            glyphs.append(Pf2Glyph(code, 0, 0, 0, 0, device_width, b''))
            continue

        x0, y0, x1, y1 = bbox
        w = x1 - x0
        h = y1 - y0
        # Verified against grub_font_draw_glyph() in grub-core/font/font.c:
        #   bitmap_left   = left_x + offset_x            => offset_x = x0 - pen_x
        #   bitmap_bottom = baseline_y - offset_y        => offset_y = baseline_y - y1
        #   bitmap_top    = bitmap_bottom - height       => baseline_y - (baseline_y - y1) - (y1 - y0) = y0
        x_ofs = x0 - pen_x
        y_ofs = baseline_y - y1

        rows = [
            [1 if binary.getpixel((x0 + x, y0 + y)) > 0 else 0 for x in range(w)]
            for y in range(h)
        ]
        packed = pack_1bpp_msb_tight(rows, w, h)
        glyphs.append(Pf2Glyph(code, w, h, x_ofs, y_ofs, device_width, packed))

    return ascent, descent, glyphs


def encode_pf2(
    family: str,
    size: int,
    bold: bool,
    ascent: int,
    descent: int,
    glyphs: Sequence[Pf2Glyph],
) -> bytes:
    """Serialize glyphs into a GRUB PFF2 (.pf2) binary matching util/grub-mkfont.c."""
    if not glyphs:
        raise ValueError('PFF2 font must contain at least one glyph')
    sorted_glyphs = sorted(glyphs, key=lambda g: g.code)
    for idx in range(1, len(sorted_glyphs)):
        if sorted_glyphs[idx].code <= sorted_glyphs[idx - 1].code:
            raise ValueError('Duplicate or unsorted codepoint in PFF2 glyph list')

    max_w = max(1, max(g.width for g in sorted_glyphs))
    max_h = max(1, max(g.height for g in sorted_glyphs))
    asce = max(1, int(ascent))
    desc = max(1, int(descent))
    style_label = 'Bold' if bold else 'Regular'
    full_name = f'{family} {style_label} {size}'
    weight_str = 'bold' if bold else 'normal'
    slant_str = 'normal'

    chunks = bytearray()

    def add_section(tag: bytes, payload: bytes) -> None:
        if len(tag) != 4:
            raise ValueError(f'Invalid FOURCC tag: {tag!r}')
        chunks.extend(tag)
        chunks.extend(struct.pack('>I', len(payload)))
        chunks.extend(payload)

    def add_str_section(tag: bytes, text: str) -> None:
        # util/grub-mkfont.c write_string_section writes strlen(str) + 1 including trailing NUL.
        add_section(tag, text.encode('utf-8') + b'\x00')

    def add_u16_section(tag: bytes, val: int) -> None:
        add_section(tag, struct.pack('>H', int(val)))

    def add_i16_section(tag: bytes, val: int) -> None:
        add_section(tag, struct.pack('>h', int(val)))

    # 1. FILE magic header ("PFF2")
    add_section(b'FILE', b'PFF2')
    # 2. Metadata sections
    add_str_section(b'NAME', full_name)
    add_str_section(b'FAMI', family)
    add_str_section(b'WEIG', weight_str)
    add_str_section(b'SLAN', slant_str)
    add_u16_section(b'PTSZ', size)
    add_u16_section(b'MAXW', max_w)
    add_u16_section(b'MAXH', max_h)
    add_i16_section(b'ASCE', asce)
    add_i16_section(b'DESC', desc)

    # 3. CHIX character index: each entry is 9 bytes (>IBI), where offset is absolute from file byte 0!
    chix_len = len(sorted_glyphs) * 9
    # Current position + 8 (CHIX header) + chix_len + 8 (DATA\xff\xff\xff\xff header)
    first_glyph_file_offset = len(chunks) + 8 + chix_len + 8

    chix_payload = bytearray()
    glyph_data = bytearray()
    running_offset = first_glyph_file_offset
    for g in sorted_glyphs:
        chix_payload.extend(struct.pack('>IBI', g.code, 0, running_offset))
        record = struct.pack('>HHhhh', g.width, g.height, g.x_offset, g.y_offset, g.device_width) + g.bitmap
        glyph_data.extend(record)
        running_offset += len(record)

    add_section(b'CHIX', bytes(chix_payload))

    # 4. DATA section uses sentinel length 0xFFFFFFFF; grub_font_load stops section iteration here.
    chunks.extend(b'DATA')
    chunks.extend(struct.pack('>I', 0xFFFFFFFF))
    if len(chunks) != first_glyph_file_offset:
        raise AssertionError(f'CHIX base offset mismatch: {len(chunks)} != {first_glyph_file_offset}')
    chunks.extend(glyph_data)

    result = bytes(chunks)
    # Always self-verify with our strict grub_font_load parser before returning.
    parse_pf2(result)
    return result


def parse_pf2(data: bytes) -> Dict[str, object]:
    """Parse and strictly validate a PFF2 (.pf2) binary following GRUB grub-core/font/font.c."""
    if len(data) < 12:
        raise ValueError('PFF2 file truncated before FILE header')
    pos = 0

    def read_section_header() -> Tuple[bytes, int] | None:
        nonlocal pos
        if pos == len(data):
            return None
        if pos + 8 > len(data):
            raise ValueError(f'Truncated section header at offset {pos}')
        tag = data[pos : pos + 4]
        length = struct.unpack_from('>I', data, pos + 4)[0]
        pos += 8
        return tag, length

    first = read_section_header()
    if first is None or first[0] != b'FILE' or first[1] != 4:
        raise ValueError(f'First section must be FILE of length 4, got {first!r}')
    magic = data[pos : pos + 4]
    pos += 4
    if magic != b'PFF2':
        raise ValueError(f'Invalid PFF2 magic: {magic!r}')

    meta: Dict[str, object] = {
        'name': None,
        'family': None,
        'weight': None,
        'slant': None,
        'point_size': 0,
        'max_char_width': 0,
        'max_char_height': 0,
        'ascent': 0,
        'descent': 0,
    }
    chix_entries: List[Tuple[int, int, int]] = []
    saw_data = False
    data_payload_start = 0

    while True:
        hdr = read_section_header()
        if hdr is None:
            break
        tag, length = hdr
        if tag == b'DATA':
            if length != 0xFFFFFFFF:
                raise ValueError(f'DATA section length must be 0xFFFFFFFF, got 0x{length:08X}')
            saw_data = True
            data_payload_start = pos
            break

        if pos + length > len(data):
            raise ValueError(f'Section {tag!r} length {length} exceeds file size {len(data)} at {pos}')
        payload = data[pos : pos + length]
        pos += length

        if tag == b'NAME':
            if meta['name'] is not None:
                raise ValueError('Duplicate NAME section in PFF2')
            meta['name'] = payload.split(b'\x00', 1)[0].decode('utf-8')
        elif tag == b'FAMI':
            meta['family'] = payload.split(b'\x00', 1)[0].decode('utf-8')
        elif tag == b'WEIG':
            meta['weight'] = payload.split(b'\x00', 1)[0].decode('utf-8')
        elif tag == b'SLAN':
            meta['slant'] = payload.split(b'\x00', 1)[0].decode('utf-8')
        elif tag in (b'PTSZ', b'MAXW', b'MAXH', b'ASCE', b'DESC'):
            if length != 2:
                raise ValueError(f'Section {tag!r} length must be 2, got {length}')
            val = struct.unpack('>h', payload)[0]
            key = {
                b'PTSZ': 'point_size',
                b'MAXW': 'max_char_width',
                b'MAXH': 'max_char_height',
                b'ASCE': 'ascent',
                b'DESC': 'descent',
            }[tag]
            meta[key] = val
        elif tag == b'CHIX':
            if length == 0 or (length % 9) != 0:
                raise ValueError(f'Invalid CHIX section length {length}')
            last_code = -1
            for off in range(0, length, 9):
                code, flags, g_off = struct.unpack_from('>IBI', payload, off)
                if last_code >= 0 and code <= last_code:
                    raise ValueError(f'CHIX codepoints not strictly ascending: {code} <= {last_code}')
                last_code = code
                chix_entries.append((code, flags, g_off))

    if not saw_data:
        raise ValueError('Missing DATA section in PFF2')
    if (
        not meta['name']
        or int(meta['max_char_width']) <= 0
        or int(meta['max_char_height']) <= 0
        or int(meta['ascent']) <= 0
        or int(meta['descent']) <= 0
        or not chix_entries
    ):
        raise ValueError(f'PFF2 missing required non-zero metrics (font.c validation): {meta}')

    glyphs: Dict[int, Pf2Glyph] = {}
    expected_cursor = data_payload_start
    max_w = int(meta['max_char_width'])
    max_h = int(meta['max_char_height'])

    for code, flags, g_off in chix_entries:
        if flags != 0:
            raise ValueError(f'Unsupported CHIX storage_flags={flags} for U+{code:04X}')
        if g_off < data_payload_start or g_off + 10 > len(data):
            raise ValueError(
                f'Glyph U+{code:04X} absolute offset {g_off} out of DATA range '
                f'[{data_payload_start}, {len(data)})'
            )
        if g_off != expected_cursor:
            raise ValueError(f'Non-contiguous glyph offset for U+{code:04X}: {g_off} != {expected_cursor}')
        w, h, xoff, yoff, dwidth = struct.unpack_from('>HHhhh', data, g_off)
        if w > max_w or h > max_h:
            raise ValueError(f'Glyph U+{code:04X} ({w}x{h}) exceeds MAXW/MAXH ({max_w}x{max_h})')
        bmp_len = (w * h + 7) // 8
        bmp_start = g_off + 10
        bmp_end = bmp_start + bmp_len
        if bmp_end > len(data):
            raise ValueError(f'Truncated glyph bitmap for U+{code:04X}')
        glyphs[code] = Pf2Glyph(code, w, h, xoff, yoff, dwidth, data[bmp_start:bmp_end])
        expected_cursor = bmp_end

    if expected_cursor != len(data):
        raise ValueError(f'Trailing unreferenced bytes in DATA section: {len(data) - expected_cursor}')

    meta['num_chars'] = len(chix_entries)
    meta['data_offset'] = data_payload_start
    meta['glyphs'] = glyphs
    return meta


def generate_background_png(out_path: Path, width: int = 720, height: int = 480) -> None:
    """Create a sleek, low-footprint 3:2 dark slate gradient background with ordered dithering."""
    img = Image.new('RGB', (width, height))
    pixels = img.load()
    # 4x4 Bayer matrix in [-0.5, 0.5] to eliminate 8-bit gradient banding on 3K eDP panels.
    bayer4 = (
        (0, 8, 2, 10),
        (12, 4, 14, 6),
        (3, 11, 1, 9),
        (15, 7, 13, 5),
    )
    cx = width * 0.50
    cy = height * 0.24
    inv_rx = 1.0 / (width * 0.72)
    inv_ry = 1.0 / (height * 0.78)

    for y in range(height):
        vy = y / max(1, height - 1)
        dy = (y - cy) * inv_ry
        for x in range(width):
            dx = (x - cx) * inv_rx
            dist = math.sqrt(dx * dx + dy * dy)
            glow = max(0.0, 1.0 - min(1.0, dist))
            glow = glow * glow * (3.0 - 2.0 * glow)  # smoothstep

            # Base deep obsidian (#070B14) -> subtle midnight blue aura (#111E36)
            r = 7.0 + 10.0 * glow + 2.0 * (1.0 - vy)
            g = 11.0 + 18.0 * glow + 3.0 * (1.0 - vy)
            b = 20.0 + 34.0 * glow + 6.0 * (1.0 - vy)

            dither = (bayer4[y & 3][x & 3] / 16.0 - 0.5) * 1.4
            ri = max(0, min(255, int(round(r + dither))))
            gi = max(0, min(255, int(round(g + dither))))
            bi = max(0, min(255, int(round(b + dither))))
            pixels[x, y] = (ri, gi, bi)

    img.save(out_path, format='PNG', optimize=True)


def _supersampled_rounded_box(
    total_w: int,
    total_h: int,
    radius: int,
    fill_top: Tuple[int, int, int, int],
    fill_bottom: Tuple[int, int, int, int],
    border_color: Tuple[int, int, int, int],
    border_px: float = 1.5,
    left_accent: Tuple[int, int, int, int] | None = None,
) -> Image.Image:
    """Render a supersampled anti-aliased rounded rectangle card/pill for 9-slice / 3-slice cutting."""
    ss = 4
    W, H = total_w * ss, total_h * ss
    R = radius * ss

    # Outer mask for rounded rectangle
    outer_mask = Image.new('L', (W, H), 0)
    ImageDraw.Draw(outer_mask).rounded_rectangle([0, 0, W - 1, H - 1], radius=R, fill=255)

    # Inner mask inset by border_px
    inset = max(1, int(round(border_px * ss)))
    inner_mask = Image.new('L', (W, H), 0)
    ImageDraw.Draw(inner_mask).rounded_rectangle(
        [inset, inset, W - 1 - inset, H - 1 - inset],
        radius=max(1, R - inset),
        fill=255,
    )

    # Vertical gradient fill
    grad = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    gpix = grad.load()
    for y in range(H):
        t = y / max(1, H - 1)
        col = tuple(int(round(fill_top[c] * (1.0 - t) + fill_bottom[c] * t)) for c in range(4))
        for x in range(W):
            gpix[x, y] = col

    card = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    border_layer = Image.new('RGBA', (W, H), border_color)
    card.paste(border_layer, (0, 0), outer_mask)
    card.paste(grad, (0, 0), inner_mask)

    if left_accent is not None:
        acc_layer = Image.new('RGBA', (W, H), (0, 0, 0, 0))
        adraw = ImageDraw.Draw(acc_layer)
        bar_w = 4 * ss
        bar_m = 14 * ss
        adraw.rounded_rectangle(
            [6 * ss, bar_m, 6 * ss + bar_w, H - bar_m],
            radius=2 * ss,
            fill=left_accent,
        )
        card = Image.alpha_composite(card, acc_layer)

    return card.resize((total_w, total_h), Image.Resampling.LANCZOS)


def generate_menu_9slice(out_dir: Path) -> None:
    """Generate 9-slice menu panel pixmaps: menu_{nw,n,ne,w,c,e,sw,s,se}.png."""
    pad = 20
    mid = 16
    total = pad * 2 + mid
    master = _supersampled_rounded_box(
        total_w=total,
        total_h=total,
        radius=16,
        fill_top=(18, 26, 44, 232),
        fill_bottom=(13, 19, 34, 238),
        border_color=(48, 68, 104, 220),
        border_px=1.5,
    )
    x_cuts = [(0, pad), (pad, pad + mid), (pad + mid, total)]
    y_cuts = [(0, pad), (pad, pad + mid), (pad + mid, total)]
    names = (
        ('nw', 'n', 'ne'),
        ('w', 'c', 'e'),
        ('sw', 's', 'se'),
    )
    for yi, (y0, y1) in enumerate(y_cuts):
        for xi, (x0, x1) in enumerate(x_cuts):
            piece = master.crop((x0, y0, x1, y1))
            piece.save(out_dir / f'menu_{names[yi][xi]}.png', format='PNG', optimize=True)


def generate_select_3slice(out_dir: Path) -> None:
    """Generate horizontal 3-slice selected-item highlight pixmaps: select_{w,c,e}.png."""
    cap_w = 22
    mid_w = 16
    h = 72
    total_w = cap_w * 2 + mid_w
    master = _supersampled_rounded_box(
        total_w=total_w,
        total_h=h,
        radius=14,
        fill_top=(32, 64, 122, 235),
        fill_bottom=(24, 49, 96, 235),
        border_color=(96, 165, 250, 235),
        border_px=1.5,
        left_accent=(56, 189, 248, 255),
    )
    master.crop((0, 0, cap_w, h)).save(out_dir / 'select_w.png', format='PNG', optimize=True)
    master.crop((cap_w, 0, cap_w + mid_w, h)).save(out_dir / 'select_c.png', format='PNG', optimize=True)
    master.crop((cap_w + mid_w, 0, total_w, h)).save(out_dir / 'select_e.png', format='PNG', optimize=True)


def generate_progress_slices(out_dir: Path) -> None:
    """Generate 3-slice progress bar track (progress_bar_*.png) and fill (progress_hl_*.png)."""
    cap_w = 14
    mid_w = 16
    h = 38
    total_w = cap_w * 2 + mid_w

    track = _supersampled_rounded_box(
        total_w=total_w,
        total_h=h,
        radius=12,
        fill_top=(15, 23, 42, 224),
        fill_bottom=(15, 23, 42, 224),
        border_color=(45, 63, 96, 210),
        border_px=1.25,
    )
    for suffix, box in (('w', (0, 0, cap_w, h)), ('c', (cap_w, 0, cap_w + mid_w, h)), ('e', (cap_w + mid_w, 0, total_w, h))):
        track.crop(box).save(out_dir / f'progress_bar_{suffix}.png', format='PNG', optimize=True)

    hl = _supersampled_rounded_box(
        total_w=total_w,
        total_h=h,
        radius=12,
        fill_top=(37, 99, 235, 235),
        fill_bottom=(29, 78, 216, 235),
        border_color=(96, 165, 250, 240),
        border_px=1.0,
    )
    for suffix, box in (('w', (0, 0, cap_w, h)), ('c', (cap_w, 0, cap_w + mid_w, h)), ('e', (cap_w + mid_w, 0, total_w, h))):
        hl.crop(box).save(out_dir / f'progress_hl_{suffix}.png', format='PNG', optimize=True)


def generate_icons(icons_dir: Path, logo_path: Path = DEFAULT_LOGO_PATH, icon_px: int = 44) -> None:
    """Generate clean, trademark-safe 44x44 RGBA icons for all boot menu classes."""
    icons_dir.mkdir(parents=True, exist_ok=True)
    ss = 4
    S = icon_px * ss  # 176x176 supersampled canvas

    # 1. googlebook.png — scaled from repository assets/logo.png with clean rounded alpha mask
    if logo_path.is_file():
        src_logo = Image.open(logo_path).convert('RGBA').resize((S, S), Image.Resampling.LANCZOS)
        mask = Image.new('L', (S, S), 0)
        ImageDraw.Draw(mask).rounded_rectangle([4, 4, S - 5, S - 5], radius=36, fill=255)
        gb_canvas = Image.new('RGBA', (S, S), (0, 0, 0, 0))
        gb_canvas.paste(src_logo, (0, 0), mask)
    else:
        gb_canvas = Image.new('RGBA', (S, S), (0, 0, 0, 0))
        d = ImageDraw.Draw(gb_canvas)
        d.ellipse([16, 16, S - 16, S - 16], outline=(56, 189, 248, 255), width=14)
        d.rounded_rectangle([52, 52, S - 52, S - 52], radius=12, outline=(226, 232, 240, 255), width=10)
    gb_canvas.resize((icon_px, icon_px), Image.Resampling.LANCZOS).save(
        icons_dir / 'googlebook.png', format='PNG', optimize=True
    )

    # 2. windows.png — clean modern 2x2 geometric window panes (rounded squares)
    win = Image.new('RGBA', (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(win)
    margin = 22
    gap = 14
    pane = (S - 2 * margin - gap) // 2
    pane_colors = (
        (56, 189, 248, 255),
        (14, 165, 233, 255),
        (14, 165, 233, 255),
        (2, 132, 199, 255),
    )
    coords = (
        (margin, margin),
        (margin + pane + gap, margin),
        (margin, margin + pane + gap),
        (margin + pane + gap, margin + pane + gap),
    )
    for (px, py), col in zip(coords, pane_colors):
        d.rounded_rectangle([px, py, px + pane, py + pane], radius=12, fill=col)
    win.resize((icon_px, icon_px), Image.Resampling.LANCZOS).save(
        icons_dir / 'windows.png', format='PNG', optimize=True
    )

    # 3. rescue.png — diagnostic terminal console badge (rounded slate frame + amber >_ prompt)
    res = Image.new('RGBA', (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(res)
    d.rounded_rectangle([16, 24, S - 16, S - 24], radius=24, fill=(30, 41, 59, 245), outline=(245, 158, 11, 245), width=10)
    # '>' chevron
    d.line([(46, 64), (74, 88), (46, 112)], fill=(251, 191, 36, 255), width=12, joint='curve')
    # '_' cursor
    d.line([(88, 112), (126, 112)], fill=(251, 191, 36, 255), width=12)
    res.resize((icon_px, icon_px), Image.Resampling.LANCZOS).save(
        icons_dir / 'rescue.png', format='PNG', optimize=True
    )

    # 4. reboot.png — circular refresh arrow
    reb = Image.new('RGBA', (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(reb)
    arc_box = [28, 28, S - 28, S - 28]
    col_reb = (52, 211, 153, 255)
    d.arc(arc_box, start=35, end=315, fill=col_reb, width=14)
    # Arrowhead at ~315 deg (upper-right)
    ax, ay = S - 36, 52
    d.polygon([(ax + 14, ay - 22), (ax + 18, ay + 16), (ax - 18, ay + 4)], fill=col_reb)
    reb.resize((icon_px, icon_px), Image.Resampling.LANCZOS).save(
        icons_dir / 'reboot.png', format='PNG', optimize=True
    )

    # 5. shutdown.png — IEC 5009 standby/power symbol (open top ring + top vertical bar)
    shut = Image.new('RGBA', (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(shut)
    col_shut = (248, 113, 113, 255)
    d.arc([28, 32, S - 28, S - 24], start=300, end=240, fill=col_shut, width=14)
    d.rounded_rectangle([S // 2 - 7, 18, S // 2 + 7, 88], radius=7, fill=col_shut)
    shut.resize((icon_px, icon_px), Image.Resampling.LANCZOS).save(
        icons_dir / 'shutdown.png', format='PNG', optimize=True
    )


def build_theme_txt() -> str:
    """Return GRUB gfxmenu theme.txt with LF line endings and percentage-based HiDPI layout."""
    lines = [
        '# Surface Pro X 3K HiDPI (2880x1920 3:2) & multi-resolution responsive GRUB theme',
        'title-text: ""',
        'desktop-color: "#0B0F19"',
        'desktop-image: "background.png"',
        'desktop-image-scale-method: "stretch"',
        'terminal-font: "Surface Sans Regular 22"',
        'terminal-left: "10%"',
        'terminal-top: "10%"',
        'terminal-width: "80%"',
        'terminal-height: "80%"',
        '',
        '+ label {',
        '    left = 22%',
        '    top = 15%',
        '    width = 56%',
        '    height = 48',
        '    text = "Surface Pro X Boot Manager"',
        '    font = "Surface Sans Bold 36"',
        '    color = "#F8FAFC"',
        '    align = "center"',
        '}',
        '',
        '+ label {',
        '    left = 22%',
        '    top = 20%',
        '    width = 56%',
        '    height = 32',
        '    text = "Microsoft SQ1 / SQ2   |   ARM64 UEFI"',
        '    font = "Surface Sans Regular 22"',
        '    color = "#94A3B8"',
        '    align = "center"',
        '}',
        '',
        '+ boot_menu {',
        '    left = 22%',
        '    top = 26%',
        '    width = 56%',
        '    height = 48%',
        '    item_font = "Surface Sans Regular 32"',
        '    selected_item_font = "Surface Sans Regular 32"',
        '    item_color = "#CBD5E1"',
        '    selected_item_color = "#FFFFFF"',
        '    icon_width = 44',
        '    icon_height = 44',
        '    item_height = 72',
        '    item_padding = 14',
        '    item_icon_space = 20',
        '    item_spacing = 14',
        '    menu_pixmap_style = "menu_*.png"',
        '    selected_item_pixmap_style = "select_*.png"',
        '    scrollbar = false',
        '}',
        '',
        '+ progress_bar {',
        '    id = "__timeout__"',
        '    left = 22%',
        '    top = 77%',
        '    width = 56%',
        '    height = 38',
        '    font = "Surface Sans Regular 22"',
        '    text_color = "#F1F5F9"',
        '    fg_color = "#2563EB"',
        '    bg_color = "#0F172A"',
        '    border_color = "#2D3F60"',
        '    bar_style = "progress_bar_*.png"',
        '    highlight_style = "progress_hl_*.png"',
        '    highlight_overlay = "true"',
        '    text = "Automatic boot in %ds"',
        '}',
        '',
        '+ label {',
        '    left = 15%',
        '    top = 84%',
        '    width = 70%',
        '    height = 36',
        '    text = "Volume Up / Down: Select   |   Power / Enter: Boot"',
        '    font = "Surface Sans Regular 22"',
        '    color = "#94A3B8"',
        '    align = "center"',
        '}',
        '',
        '+ label {',
        '    left = 15%',
        '    top = 88%',
        '    width = 70%',
        '    height = 32',
        '    text = "Keyboard: Up / Down to Navigate   |   \'e\' Edit Entry   |   \'c\' GRUB Console"',
        '    font = "Surface Sans Regular 22"',
        '    color = "#64748B"',
        '    align = "center"',
        '}',
        '',
    ]
    return '\n'.join(lines)


def generate_theme(out_dir: Path = DEFAULT_OUT_DIR, logo_path: Path = DEFAULT_LOGO_PATH) -> Dict[str, int]:
    """Generate the complete GRUB theme asset directory and return {relative_path: byte_size}."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    # 1. Fonts (.pf2)
    font_specs = (
        ('spx-sans-bold-36.pf2', 36, True),
        ('spx-sans-regular-32.pf2', 32, False),
        ('spx-sans-regular-22.pf2', 22, False),
    )
    for filename, pt_size, is_bold in font_specs:
        asce, desc, glyphs = render_pf2_glyphs(size=pt_size, bold=is_bold)
        pf2_bytes = encode_pf2(
            family='Surface Sans',
            size=pt_size,
            bold=is_bold,
            ascent=asce,
            descent=desc,
            glyphs=glyphs,
        )
        (out_dir / filename).write_bytes(pf2_bytes)

    # 2. Background & 9-slice / 3-slice UI pixmaps
    generate_background_png(out_dir / 'background.png')
    generate_menu_9slice(out_dir)
    generate_select_3slice(out_dir)
    generate_progress_slices(out_dir)

    # 3. Icons
    generate_icons(out_dir / 'icons', logo_path=logo_path, icon_px=44)

    # 4. theme.txt (UTF-8 without BOM, LF line endings)
    theme_bytes = build_theme_txt().encode('utf-8')
    if b'\r' in theme_bytes or theme_bytes.startswith(b'\xef\xbb\xbf'):
        raise AssertionError('theme.txt must be UTF-8 without BOM and use LF line endings')
    (out_dir / 'theme.txt').write_bytes(theme_bytes)

    inventory = {
        p.relative_to(out_dir).as_posix(): p.stat().st_size
        for p in sorted(out_dir.rglob('*'))
        if p.is_file()
    }
    total_bytes = sum(inventory.values())
    if total_bytes >= 1024 * 1024:
        raise ValueError(f'GRUB theme exceeds 1 MiB budget: {total_bytes} bytes')
    return inventory


def render_preview_png(theme_dir: Path, preview_path: Path, width: int = 2880, height: int = 1920) -> None:
    """Simulate GRUB gfxmenu rendering at 2880x1920 using the actual generated .pf2 bitmaps & PNGs."""
    bg = Image.open(theme_dir / 'background.png').convert('RGBA').resize((width, height), Image.Resampling.BILINEAR)
    canvas = bg.copy()

    fonts = {
        'bold36': parse_pf2((theme_dir / 'spx-sans-bold-36.pf2').read_bytes()),
        'reg32': parse_pf2((theme_dir / 'spx-sans-regular-32.pf2').read_bytes()),
        'reg22': parse_pf2((theme_dir / 'spx-sans-regular-22.pf2').read_bytes()),
    }

    def measure_pf2_text(font_meta: Dict[str, object], text: str) -> int:
        glyphs: Dict[int, Pf2Glyph] = font_meta['glyphs']  # type: ignore[assignment]
        return sum(glyphs[ord(c)].device_width for c in text if ord(c) in glyphs)

    def draw_pf2_text(
        target: Image.Image,
        font_meta: Dict[str, object],
        text: str,
        left_x: int,
        baseline_y: int,
        rgba: Tuple[int, int, int, int],
    ) -> None:
        glyphs: Dict[int, Pf2Glyph] = font_meta['glyphs']  # type: ignore[assignment]
        x = left_x
        pix = target.load()
        for ch in text:
            g = glyphs.get(ord(ch))
            if g is None:
                continue
            if g.width > 0 and g.height > 0:
                rows = unpack_1bpp_msb_tight(g.bitmap, g.width, g.height)
                bmp_left = x + g.x_offset
                bmp_bottom = baseline_y - g.y_offset
                bmp_top = bmp_bottom - g.height
                for ry in range(g.height):
                    py = bmp_top + ry
                    if 0 <= py < target.height:
                        row = rows[ry]
                        for rx in range(g.width):
                            if row[rx]:
                                px = bmp_left + rx
                                if 0 <= px < target.width:
                                    pix[px, py] = rgba
            x += g.device_width

    def draw_9slice(prefix: str, x: int, y: int, w: int, h: int) -> None:
        nw = Image.open(theme_dir / f'{prefix}_nw.png').convert('RGBA')
        n = Image.open(theme_dir / f'{prefix}_n.png').convert('RGBA')
        ne = Image.open(theme_dir / f'{prefix}_ne.png').convert('RGBA')
        w_img = Image.open(theme_dir / f'{prefix}_w.png').convert('RGBA')
        c_img = Image.open(theme_dir / f'{prefix}_c.png').convert('RGBA')
        e_img = Image.open(theme_dir / f'{prefix}_e.png').convert('RGBA')
        sw = Image.open(theme_dir / f'{prefix}_sw.png').convert('RGBA')
        s = Image.open(theme_dir / f'{prefix}_s.png').convert('RGBA')
        se = Image.open(theme_dir / f'{prefix}_se.png').convert('RGBA')
        pad_l, pad_t = nw.width, nw.height
        pad_r, pad_b = ne.width, sw.height
        cw, ch = w - pad_l - pad_r, h - pad_t - pad_b
        canvas.alpha_composite(nw, (x, y))
        canvas.alpha_composite(n.resize((cw, pad_t)), (x + pad_l, y))
        canvas.alpha_composite(ne, (x + pad_l + cw, y))
        canvas.alpha_composite(w_img.resize((pad_l, ch)), (x, y + pad_t))
        canvas.alpha_composite(c_img.resize((cw, ch)), (x + pad_l, y + pad_t))
        canvas.alpha_composite(e_img.resize((pad_r, ch)), (x + pad_l + cw, y + pad_t))
        canvas.alpha_composite(sw, (x, y + pad_t + ch))
        canvas.alpha_composite(s.resize((cw, pad_b)), (x + pad_l, y + pad_t + ch))
        canvas.alpha_composite(se, (x + pad_l + cw, y + pad_t + ch))

    def draw_3slice(prefix: str, x: int, y: int, w: int, h: int) -> None:
        w_img = Image.open(theme_dir / f'{prefix}_w.png').convert('RGBA')
        c_img = Image.open(theme_dir / f'{prefix}_c.png').convert('RGBA')
        e_img = Image.open(theme_dir / f'{prefix}_e.png').convert('RGBA')
        cw = max(1, w - w_img.width - e_img.width)
        canvas.alpha_composite(w_img.resize((w_img.width, h)), (x, y))
        canvas.alpha_composite(c_img.resize((cw, h)), (x + w_img.width, y))
        canvas.alpha_composite(e_img.resize((e_img.width, h)), (x + w_img.width + cw, y))

    # Title & subtitle
    title = 'Surface Pro X Boot Manager'
    tw = measure_pf2_text(fonts['bold36'], title)
    draw_pf2_text(
        canvas,
        fonts['bold36'],
        title,
        (width - tw) // 2,
        int(height * 0.15) + int(fonts['bold36']['ascent']),
        (248, 250, 252, 255),
    )
    sub = 'Microsoft SQ1 / SQ2   |   ARM64 UEFI'
    sw = measure_pf2_text(fonts['reg22'], sub)
    draw_pf2_text(
        canvas,
        fonts['reg22'],
        sub,
        (width - sw) // 2,
        int(height * 0.20) + int(fonts['reg22']['ascent']),
        (148, 163, 184, 255),
    )

    # Menu box (left=22%, top=26%, width=56%, height=48%)
    mx, my = int(width * 0.22), int(height * 0.26)
    mw, mh = int(width * 0.56), int(height * 0.48)
    draw_9slice('menu', mx, my, mw, mh)

    entries = [
        ('Googlebook OS (Surface Pro X 6.18 Hybrid)', 'googlebook', True),
        ('Windows', 'windows', False),
        ('Googlebook OS - rescue (SSH / Wi-Fi / USB)', 'rescue', False),
        ('Reboot', 'reboot', False),
        ('Power off', 'shutdown', False),
    ]
    content_x = mx + 20 + 14
    content_y = my + 20 + 14
    content_w = mw - 40 - 28
    item_h = 72
    item_sp = 14
    asce32 = int(fonts['reg32']['ascent'])
    desc32 = int(fonts['reg32']['descent'])
    for idx, (label, cls, selected) in enumerate(entries):
        iy = content_y + idx * (item_h + item_sp)
        if selected:
            draw_3slice('select', content_x, iy, content_w, item_h)
        icon = Image.open(theme_dir / 'icons' / f'{cls}.png').convert('RGBA')
        canvas.alpha_composite(icon, (content_x + 22, iy + (item_h - 44) // 2))
        text_base = iy + (item_h - (asce32 + desc32)) // 2 + asce32
        col = (255, 255, 255, 255) if selected else (203, 213, 225, 255)
        draw_pf2_text(canvas, fonts['reg32'], label, content_x + 22 + 44 + 20, text_base, col)

    # Progress bar (top=77%, height=38)
    px, py = mx, int(height * 0.77)
    draw_3slice('progress_bar', px, py, mw, 38)
    draw_3slice('progress_hl', px, py, int(mw * 0.65), 38)
    ptext = 'Automatic boot in 4s'
    pw = measure_pf2_text(fonts['reg22'], ptext)
    pbase = py + (38 - int(fonts['reg22']['descent'])) // 2 + int(fonts['reg22']['ascent']) // 2
    draw_pf2_text(canvas, fonts['reg22'], ptext, px + (mw - pw) // 2, pbase, (241, 245, 249, 255))

    # Footer labels
    h1 = 'Volume Up / Down: Select   |   Power / Enter: Boot'
    draw_pf2_text(
        canvas,
        fonts['reg22'],
        h1,
        (width - measure_pf2_text(fonts['reg22'], h1)) // 2,
        int(height * 0.84) + int(fonts['reg22']['ascent']),
        (148, 163, 184, 255),
    )
    h2 = "Keyboard: Up / Down to Navigate   |   'e' Edit Entry   |   'c' GRUB Console"
    draw_pf2_text(
        canvas,
        fonts['reg22'],
        h2,
        (width - measure_pf2_text(fonts['reg22'], h2)) // 2,
        int(height * 0.88) + int(fonts['reg22']['ascent']),
        (100, 116, 139, 255),
    )

    preview_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.convert('RGB').save(preview_path, format='PNG')


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=DEFAULT_OUT_DIR, help='Output theme directory')
    parser.add_argument('--logo', type=Path, default=DEFAULT_LOGO_PATH, help='Path to project logo.png')
    parser.add_argument('--preview', type=Path, default=None, help='Optional 2880x1920 preview PNG path')
    args = parser.parse_args(argv)

    inv = generate_theme(out_dir=args.output, logo_path=args.logo)
    total = sum(inv.values())
    print(f'Generated {len(inv)} GRUB theme files in {args.output} ({total:,} bytes / {total / 1024:.1f} KiB)')
    if args.preview is not None:
        render_preview_png(args.output, args.preview)
        print(f'Rendered 2880x1920 preview to {args.preview}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
