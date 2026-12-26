"""Strict verification of Surface Pro X 2880x1920 HiDPI GRUB theme, PFF2 (.pf2) fonts, and grub.cfg integration."""
from pathlib import Path
import re
import struct
import sys
import unittest
import zlib

ROOT = Path(__file__).resolve().parents[1]
THEME_DIR = ROOT / 'assets' / 'grub-theme'
MODULES_TXT = ROOT / 'configs' / 'grub-sq2-modules.txt'
sys.path.insert(0, str(ROOT / 'scripts'))


def parse_pf2_per_grub_font_c(raw: bytes) -> dict:
    """Independent PFF2 parser matching upstream GRUB grub-core/font/font.c."""
    if len(raw) < 12:
        raise ValueError('Truncated PFF2 header')
    pos = 0

    def next_section():
        nonlocal pos
        if pos == len(raw):
            return None
        if pos + 8 > len(raw):
            raise ValueError(f'Truncated section header at {pos}')
        name = raw[pos : pos + 4]
        length = struct.unpack_from('>I', raw, pos + 4)[0]
        pos += 8
        return name, length

    sec = next_section()
    if sec != (b'FILE', 4) or raw[pos : pos + 4] != b'PFF2':
        raise ValueError('First section must be FILE(4) == PFF2')
    pos += 4

    info = {
        'name': None,
        'point_size': 0,
        'weight': None,
        'max_w': 0,
        'max_h': 0,
        'ascent': 0,
        'descent': 0,
        'chix': [],
    }
    data_start = None

    while True:
        sec = next_section()
        if sec is None:
            break
        tag, length = sec
        if tag == b'DATA':
            if length != 0xFFFFFFFF:
                raise ValueError(f'DATA length must be 0xFFFFFFFF, got {length:#x}')
            data_start = pos
            break
        if pos + length > len(raw):
            raise ValueError(f'Section {tag!r} overflows file')
        body = raw[pos : pos + length]
        pos += length

        if tag == b'NAME':
            if info['name'] is not None:
                raise ValueError('Duplicate NAME section')
            info['name'] = body.split(b'\x00', 1)[0].decode('utf-8')
        elif tag == b'WEIG':
            info['weight'] = body.split(b'\x00', 1)[0].decode('utf-8')
        elif tag in (b'PTSZ', b'MAXW', b'MAXH', b'ASCE', b'DESC'):
            if length != 2:
                raise ValueError(f'{tag!r} length {length} != 2')
            val = struct.unpack('>h', body)[0]
            key = {
                b'PTSZ': 'point_size',
                b'MAXW': 'max_w',
                b'MAXH': 'max_h',
                b'ASCE': 'ascent',
                b'DESC': 'descent',
            }[tag]
            info[key] = val
        elif tag == b'CHIX':
            if length == 0 or length % 9 != 0:
                raise ValueError(f'Invalid CHIX length {length}')
            prev_code = None
            for off in range(0, length, 9):
                code, flags, g_off = struct.unpack_from('>IBI', body, off)
                if prev_code is not None and code <= prev_code:
                    raise ValueError(f'CHIX not strictly ascending: {code} <= {prev_code}')
                prev_code = code
                info['chix'].append((code, flags, g_off))

    if data_start is None:
        raise ValueError('Missing DATA section')
    if (
        not info['name']
        or info['max_w'] <= 0
        or info['max_h'] <= 0
        or info['ascent'] <= 0
        or info['descent'] <= 0
        or not info['chix']
    ):
        raise ValueError(f'Missing required positive font metrics: {info}')

    glyphs = {}
    cursor = data_start
    for code, flags, g_off in info['chix']:
        if flags != 0:
            raise ValueError(f'Unexpected storage_flags={flags}')
        # Critical font.c line 788 check: offset is absolute from file start (byte 0), NOT relative to DATA!
        if g_off != cursor:
            raise ValueError(f'CHIX offset {g_off} != absolute file offset {cursor} for U+{code:04X}')
        if g_off + 10 > len(raw):
            raise ValueError(f'Glyph header overflows file at {g_off}')
        w, h, xoff, yoff, dwidth = struct.unpack_from('>HHhhh', raw, g_off)
        if w > info['max_w'] or h > info['max_h']:
            raise ValueError(f'Glyph U+{code:04X} ({w}x{h}) exceeds MAXW/MAXH')
        bmp_bytes = (w * h + 7) // 8
        bmp = raw[g_off + 10 : g_off + 10 + bmp_bytes]
        if len(bmp) != bmp_bytes:
            raise ValueError(f'Truncated bitmap for U+{code:04X}')
        glyphs[code] = {
            'width': w,
            'height': h,
            'x_offset': xoff,
            'y_offset': yoff,
            'device_width': dwidth,
            'bitmap': bmp,
        }
        cursor = g_off + 10 + bmp_bytes

    if cursor != len(raw):
        raise ValueError(f'Unconsumed trailing bytes in DATA: {len(raw) - cursor}')
    info['glyphs'] = glyphs
    return info


def inspect_png_header(raw: bytes) -> tuple[int, int, int]:
    """Validate PNG signature, chunk CRCs, IHDR dimensions/color-type, and IEND in pure Python."""
    if raw[:8] != b'\x89PNG\r\n\x1a\n':
        raise ValueError('Invalid PNG signature')
    pos = 8
    width = height = color_type = -1
    saw_iend = False
    while pos < len(raw):
        if pos + 8 > len(raw):
            raise ValueError('Truncated PNG chunk header')
        length = struct.unpack_from('>I', raw, pos)[0]
        ctype = raw[pos + 4 : pos + 8]
        pos += 8
        if pos + length + 4 > len(raw):
            raise ValueError(f'Truncated PNG chunk {ctype!r}')
        cdata = raw[pos : pos + length]
        expected_crc = struct.unpack_from('>I', raw, pos + length)[0]
        actual_crc = zlib.crc32(ctype + cdata) & 0xFFFFFFFF
        if actual_crc != expected_crc:
            raise ValueError(f'PNG CRC32 mismatch in {ctype!r}')
        pos += length + 4
        if ctype == b'IHDR':
            width, height, bit_depth, color_type = struct.unpack_from('>IIBB', cdata, 0)
            if bit_depth != 8 or width <= 0 or height <= 0:
                raise ValueError(f'Unexpected PNG IHDR {width}x{height} depth={bit_depth}')
        elif ctype == b'IEND':
            saw_iend = True
            break
    if not saw_iend or pos != len(raw) or width <= 0:
        raise ValueError('Malformed PNG stream')
    return width, height, color_type


class GrubThemeTests(unittest.TestCase):
    def test_theme_directory_budget_and_theme_txt_syntax(self):
        self.assertTrue(THEME_DIR.is_dir(), 'assets/grub-theme directory missing')
        all_files = [p for p in THEME_DIR.rglob('*') if p.is_file()]
        total_bytes = sum(p.stat().st_size for p in all_files)
        self.assertGreater(total_bytes, 4096)
        self.assertLess(total_bytes, 1024 * 1024, f'Theme exceeds 1 MiB budget: {total_bytes}')

        theme_txt_path = THEME_DIR / 'theme.txt'
        raw = theme_txt_path.read_bytes()
        self.assertFalse(raw.startswith(b'\xef\xbb\xbf'), 'theme.txt must NOT have UTF-8 BOM')
        self.assertNotIn(b'\r', raw, 'theme.txt must use LF line endings')
        text = raw.decode('utf-8')

        for expected in (
            'desktop-color: "#0B0F19"',
            'desktop-image: "background.png"',
            'Surface Pro X Boot Manager',
            '+ boot_menu {',
            'left = 22%',
            'top = 26%',
            'width = 56%',
            'height = 48%',
            'item_height = 72',
            'icon_width = 44',
            'icon_height = 44',
            'item_spacing = 14',
            '+ progress_bar {',
            'id = "__timeout__"',
            'Volume Up / Down: Select   |   Power / Enter: Boot',
        ):
            self.assertIn(expected, text)

        # Validate top-level properties against theme_loader.c theme_set_string whitelist
        allowed_top_props = {
            'title-font', 'message-font', 'terminal-font', 'title-color',
            'message-color', 'message-bg-color', 'desktop-image',
            'desktop-image-scale-method', 'desktop-image-h-align',
            'desktop-image-v-align', 'desktop-color', 'terminal-box',
            'terminal-border', 'terminal-left', 'terminal-top',
            'terminal-width', 'terminal-height', 'title-text',
        }
        depth = 0
        for lineno, line in enumerate(text.splitlines(), 1):
            stripped = line.strip()
            if not stripped or stripped.startswith('#'):
                continue
            if depth == 0 and not stripped.startswith('+'):
                m = re.match(r'^([A-Za-z0-9_-]+)\s*:\s*"(.*)"$', stripped)
                self.assertIsNotNone(m, f'Invalid top-level property syntax on line {lineno}: {line!r}')
                self.assertIn(m.group(1), allowed_top_props, f'Unknown GRUB top-level property {m.group(1)!r}')
            depth += stripped.count('{') - stripped.count('}')
        self.assertEqual(depth, 0, 'Unbalanced braces in theme.txt')

    def test_pf2_fonts_conform_to_grub_font_c_and_cover_theme_fonts(self):
        pf2_files = sorted(THEME_DIR.glob('*.pf2'))
        self.assertEqual(
            [p.name for p in pf2_files],
            ['spx-sans-bold-36.pf2', 'spx-sans-regular-22.pf2', 'spx-sans-regular-32.pf2'],
        )
        loaded_names = set()
        for pf2_path in pf2_files:
            parsed = parse_pf2_per_grub_font_c(pf2_path.read_bytes())
            loaded_names.add(parsed['name'])
            glyphs = parsed['glyphs']
            # Must cover full printable ASCII 0x20..0x7E
            for code in range(0x20, 0x7F):
                self.assertIn(code, glyphs, f'{pf2_path.name} missing ASCII U+{code:04X}')
                g = glyphs[code]
                self.assertGreater(g['device_width'], 0, f'{pf2_path.name} non-positive advance for U+{code:04X}')
                if code == 0x20:
                    self.assertEqual((g['width'], g['height'], g['bitmap']), (0, 0, b''))
                else:
                    self.assertGreater(g['width'], 0)
                    self.assertGreater(g['height'], 0)
                    self.assertTrue(any(g['bitmap']), f'{pf2_path.name} blank bitmap for {chr(code)!r}')
            # Descenders like 'g' and 'p' must extend below baseline (negative y_offset)
            for desc_ch in ('g', 'p', 'y'):
                self.assertLess(glyphs[ord(desc_ch)]['y_offset'], 0, f'{pf2_path.name} {desc_ch!r} y_offset should be < 0')

        # Every font referenced in theme.txt must exist among loaded .pf2 NAME sections
        theme_text = (THEME_DIR / 'theme.txt').read_text(encoding='utf-8')
        referenced_fonts = set(re.findall(r'(?:font|terminal-font)\s*[:=]\s*"([^"]+)"', theme_text))
        self.assertTrue(referenced_fonts)
        self.assertTrue(referenced_fonts.issubset(loaded_names), f'Missing fonts: {referenced_fonts - loaded_names}')

    def test_png_slices_and_icons_are_valid(self):
        w_bg, h_bg, _ = inspect_png_header((THEME_DIR / 'background.png').read_bytes())
        self.assertEqual((w_bg, h_bg), (720, 480))

        for part in ('nw', 'n', 'ne', 'w', 'c', 'e', 'sw', 's', 'se'):
            p = THEME_DIR / f'menu_{part}.png'
            self.assertTrue(p.is_file(), f'Missing {p.name}')
            inspect_png_header(p.read_bytes())

        for prefix, expected_h in (('select', 72), ('progress_bar', 38), ('progress_hl', 38)):
            for part in ('w', 'c', 'e'):
                p = THEME_DIR / f'{prefix}_{part}.png'
                self.assertTrue(p.is_file(), f'Missing {p.name}')
                _, h, _ = inspect_png_header(p.read_bytes())
                self.assertEqual(h, expected_h, f'{p.name} height mismatch')

        for icon_name in ('googlebook', 'windows', 'rescue', 'reboot', 'shutdown'):
            p = THEME_DIR / 'icons' / f'{icon_name}.png'
            self.assertTrue(p.is_file(), f'Missing icon {p.name}')
            w, h, ctype = inspect_png_header(p.read_bytes())
            self.assertEqual((w, h, ctype), (44, 44, 6), f'{p.name} must be 44x44 RGBA PNG')

    def test_grub_modules_compatibility_and_standard_grub_cfg(self):
        modules = set(MODULES_TXT.read_text(encoding='utf-8').split())
        for required_mod in ('all_video', 'efi_gop', 'font', 'gfxterm', 'gfxmenu', 'png', 'bitmap_scale', 'test'):
            self.assertIn(required_mod, modules)
        self.assertNotIn('gfxterm_background', modules)

        import disk_image

        cfg_themed = disk_image.standard_grub_cfg(enable_theme=True)
        self.assertNotIn('\r', cfg_themed)
        self.assertNotIn('background_image', cfg_themed)
        self.assertIn('if [ -f "$prefix/theme/theme.txt" ]; then', cfg_themed)
        self.assertIn('set gfxmode=2880x1920,auto', cfg_themed)
        # Because 'regexp' is not in grub-sq2-modules.txt, explicit .pf2 paths must be loaded without relying on *.pf2 globbing
        if 'regexp' not in modules:
            for pf2_name in ('spx-sans-bold-36.pf2', 'spx-sans-regular-32.pf2', 'spx-sans-regular-22.pf2'):
                self.assertIn(pf2_name, cfg_themed)
        for token in (
            '--class googlebook --id spx-single-user',
            '--class rescue --id spx-rescue',
            '--class reboot --id reboot',
            '--class shutdown --id halt',
        ):
            self.assertIn(token, cfg_themed)

        cfg_plain = disk_image.standard_grub_cfg(enable_theme=False)
        self.assertNotIn('theme/theme.txt', cfg_plain)
        self.assertIn('--id spx-single-user', cfg_plain)


if __name__ == '__main__':
    unittest.main()
