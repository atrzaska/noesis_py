"""rapi.image* console graphics helpers: SNES / Mega Drive VDP / NES / Game Boy / K052109 characters,
Jaguar CRY, tile chopping/arranging, PSX MDEC, Midway DMA blits. The character formats are checked
against independent encoders of the documented hardware layouts."""
import struct

import pytest

import rapi


def px(data, i):
    return tuple(data[i * 4:i * 4 + 4])


def char_pixels(seed=0):
    """An 8x8 character of 4-bit indices."""
    return [((x * 3 + y * 5 + seed) % 16) for y in range(8) for x in range(8)]


def planar(pixels, planes, row_layout):
    """Standard planar encoding: one byte per plane per row, MSB = leftmost pixel."""
    size = planes * 8
    out = bytearray(size)
    for r in range(8):
        for p in range(planes):
            b = 0
            for x in range(8):
                b = b << 1 | (pixels[r * 8 + x] >> p) & 1
            out[row_layout(r, p)] = b
    return bytes(out)


def snes_layout(r, p):
    # planes 0/1 interleaved per row, then planes 2/3, (then 4/5, 6/7)
    return (p // 2) * 16 + r * 2 + (p & 1)


# --- SNES ----------------------------------------------------------------------------------


def test_snes_mode1_chars():
    pix = char_pixels()
    enc = planar(pix, 4, snes_layout)
    dec = rapi.imageSNESDecodeCharMode1B0(enc)
    assert type(dec) is bytes
    assert list(dec) == pix
    assert rapi.imageSNESEncodeCharMode1B0(bytes(pix)) == enc
    # two characters at once
    assert rapi.imageSNESDecodeCharMode1B0(enc * 2) == bytes(pix) * 2


def test_snes_mode4_chars():
    pix = [(x * 37 + y * 11) % 256 for y in range(8) for x in range(8)]
    enc = planar(pix, 8, snes_layout)
    assert list(rapi.imageSNESDecodeCharMode4B0(enc)) == pix
    assert rapi.imageSNESEncodeCharMode4B0(bytes(pix)) == enc


def test_snes_palette_and_draw_tile():
    # BGR555: 0x001f red, 0x7c00 blue
    pal = struct.pack("<16H", 0, 0x001F, 0x7C00, 0x7FFF, *range(12))
    rgba = rapi.imageSNESExpandPalette(pal[:8], 0)
    assert type(rgba) is bytes
    assert rgba == bytes([0, 0, 0, 255, 255, 0, 0, 255, 0, 0, 255, 255, 255, 255, 255, 255])
    pix = [(x + y) % 4 for y in range(8) for x in range(8)]
    chars = planar(pix, 4, snes_layout)
    canvas = bytearray(8 * 8 * 4)
    assert rapi.imageSNESMode1B0DrawTile(canvas, 8, 8, 0, 0, 0, chars, pal, 0) is None
    for i, v in enumerate(pix):
        assert px(canvas, i) == tuple(rgba[v * 4:v * 4 + 4])
    # h flip (bit 14)
    canvas = bytearray(8 * 8 * 4)
    rapi.imageSNESMode1B0DrawTile(canvas, 8, 8, 0, 0, 0x4000, chars, pal, 0)
    assert px(canvas, 0) == tuple(rgba[pix[7] * 4:pix[7] * 4 + 4])
    # flag 8 writes the indices
    canvas = bytearray(8 * 8 * 4)
    rapi.imageSNESMode1B0DrawTile(canvas, 8, 8, 0, 0, 0, chars, pal, 8)
    assert [canvas[i * 4] for i in range(64)] == pix
    with pytest.raises(RuntimeError, match="Character index out of range."):
        rapi.imageSNESMode1B0DrawTile(canvas, 8, 8, 0, 0, 1, chars, pal, 0)


def test_snes_mode4_draw_tile():
    pal = bytearray(0x200)
    pal[2:4] = struct.pack("<H", 0x03E0)  # index 1 green
    pix = [1 if x == y else 0 for y in range(8) for x in range(8)]
    chars = planar(pix, 8, snes_layout)
    canvas = bytearray(8 * 8 * 4)
    rapi.imageSNESMode4B0DrawTile(canvas, 8, 8, 0, 0, 0, chars, bytes(pal), 4)
    assert px(canvas, 9) == (0, 255, 0, 255)
    assert px(canvas, 1) == (0, 0, 0, 0)  # colour 0 skipped
    with pytest.raises(RuntimeError, match="Not enough palette data."):
        rapi.imageSNESMode4B0DrawTile(canvas, 8, 8, 0, 0, 0, chars, bytes(16), 0)


# --- Mega Drive VDP ------------------------------------------------------------------------


def test_vdp_chars():
    pix = char_pixels(3)
    enc = bytes((pix[i] << 4) | pix[i + 1] for i in range(0, 64, 2))
    dec = rapi.imageGenVDPDecodeChar(enc)
    assert type(dec) is bytes and list(dec) == pix
    assert rapi.imageGenVDPEncodeChar(bytes(pix)) == enc


def test_vdp_palette_and_draw_tile():
    # 0000BBB0GGG0RRR0 big-endian: 0x000E full red, 0x0E00 full blue
    pal = bytes([0x00, 0x0E, 0x0E, 0x00]) + bytes(0x80 - 4)  # 4 palettes of 16
    rgba = rapi.imageGenVDPExpandPalette(pal[:4], 0)
    assert type(rgba) is bytes and rgba == bytes([255, 0, 0, 255, 0, 0, 255, 255])
    pix = [1 if x < 4 else 0 for y in range(8) for x in range(8)]
    chars = bytes((pix[i] << 4) | pix[i + 1] for i in range(0, 64, 2))
    canvas = bytearray(8 * 8 * 4)
    rapi.imageGenVDPDrawTile(canvas, 8, 8, 0, 0, 0, chars, pal, 0)
    assert px(canvas, 0) == (0, 0, 255, 255) and px(canvas, 4) == (255, 0, 0, 255)
    # flag 2 makes colour 0 transparent
    canvas = bytearray(8 * 8 * 4)
    rapi.imageGenVDPDrawTile(canvas, 8, 8, 0, 0, 0, chars, pal, 2)
    assert px(canvas, 4)[3] == 0
    with pytest.raises(RuntimeError, match="Not enough palette data."):
        rapi.imageGenVDPDrawTile(canvas, 8, 8, 0, 0, 0, chars, pal[:32], 0)


# --- NES / Game Boy ------------------------------------------------------------------------


def nes_char(pix):
    planes = [bytearray(8), bytearray(8)]
    for r in range(8):
        for p in range(2):
            planes[p][r] = sum(((pix[r * 8 + x] >> p) & 1) << (7 - x) for x in range(8))
    return bytes(planes[0] + planes[1])


def test_nes_draw_and_encode():
    pix = [(x + 2 * y) % 4 for y in range(8) for x in range(8)]
    chars = nes_char(pix)
    pal = bytes([0, 0, 0, 255, 0, 0, 0, 255, 0, 0, 0, 255])  # rgb24 x 4
    canvas = bytearray(8 * 8 * 4)
    assert rapi.imageNESDrawTile(canvas, 8, 8, 0, 0, 0, chars, pal, 0) is None
    colours = [pal[i * 3:i * 3 + 3] for i in range(4)]
    for i, v in enumerate(pix):
        assert bytes(canvas[i * 4:i * 4 + 3]) == colours[v]
    enc = rapi.imageNESEncodeChar32(bytes(canvas), pal, 0)
    assert type(enc) is bytes and enc == chars
    with pytest.raises(RuntimeError, match="Character index out of range"):
        rapi.imageNESDrawTile(canvas, 8, 8, 0, 0, 1, chars, pal, 0)


def test_gameboy_draw_tile():
    pix = [(x * y) % 4 for y in range(8) for x in range(8)]
    chars = bytearray(16)
    for r in range(8):
        for p in range(2):
            chars[r * 2 + p] = sum(((pix[r * 8 + x] >> p) & 1) << (7 - x) for x in range(8))
    pal = bytes([255, 255, 255, 170, 170, 170, 85, 85, 85, 0, 0, 0])
    canvas = bytearray(8 * 8 * 4)
    rapi.imageGameBoyDrawTile(canvas, 8, 8, 0, 0, 0, 0, bytes(chars), pal, 0)
    for i, v in enumerate(pix):
        assert px(canvas, i) == (pal[v * 3], pal[v * 3 + 1], pal[v * 3 + 2], 255)
    # attribute bit 5: h flip
    canvas = bytearray(8 * 8 * 4)
    rapi.imageGameBoyDrawTile(canvas, 8, 8, 0, 0, 0, 0x20, bytes(chars), pal, 0)
    assert px(canvas, 8 * 7)[0] == pal[pix[8 * 7 + 7] * 3]


def test_k052109_draw_tile():
    # 4bpp, low nibble first; tile word = code byte, attribute byte
    pix = char_pixels(1)
    chars = bytes(pix[i] | (pix[i + 1] << 4) for i in range(0, 64, 2))
    pal = bytes(c for i in range(16) for c in (i * 16, 0, 0, 255))
    canvas = bytearray(8 * 8 * 4)
    rapi.imageK052109DrawTile(canvas, 8, 8, 0, 0, 0, chars, pal, 0, 0, 2)
    assert [canvas[i * 4] for i in range(64)] == [v * 16 for v in pix]


# --- Jaguar --------------------------------------------------------------------------------


def test_jaguar_cry():
    rgba = bytes([255, 255, 255, 255, 128, 128, 128, 255, 255, 0, 0, 255, 0, 0, 0, 255])
    cry = rapi.imageJaguarRGBAToCRY(rgba, 0)
    assert type(cry) is bytes and len(cry) == 8
    # intensity is the largest component
    assert [cry[1], cry[3], cry[5], cry[7]] == [255, 128, 255, 0]
    back = rapi.imageJaguarCRYToRGBA(cry, 0)
    assert type(back) is bytes and len(back) == 16
    # the CRY colour table has no exact white or grey; the nearest entries are within 32
    for i in range(4):
        assert all(abs(a - b) <= 32 for a, b in zip(px(back, i), px(rgba, i)))
        assert max(px(back, i)[:3]) == max(px(rgba, i)[:3])
    assert rapi.imageJaguarRGBAToCRY(back, 0) == cry
    # zero intensity is black whatever the colour
    assert rapi.imageJaguarCRYToRGBA(bytes([0x12, 0]), 0) == bytes([0, 0, 0, 255])


def test_jaguar_widths():
    # exponent in bits 11-14, two mantissa bits at 9-10
    assert rapi.imageJaguarDecodeWidth(0x1000) == 4
    assert rapi.imageJaguarDecodeWidth(0x1200) == 5
    assert rapi.imageJaguarDecodeWidth(0x1400) == 6
    assert rapi.imageJaguarDecodeWidth(0x4200) == 320
    assert rapi.imageJaguarClosestWidth(320) == 0x4200
    assert rapi.imageJaguarDecodeWidth(rapi.imageJaguarClosestWidth(300)) == 320
    assert rapi.imageJaguarClosestWidth(1) == 0x800


# --- tile chopping / arranging -------------------------------------------------------------


def test_chop_tiles_8x8():
    tile_a = bytes(range(64))
    tile_a_x = bytes(tile_a[r * 8 + 7 - x] for r in range(8) for x in range(8))
    # a 24x8 8-bit image: A, A mirrored in x, A
    rows = b"".join(tile_a[r * 8:r * 8 + 8] + tile_a_x[r * 8:r * 8 + 8] + tile_a[r * 8:r * 8 + 8] for r in range(8))
    refs, unique = rapi.imageChopTiles8x8(rows, 24, 8, 0)
    assert type(refs) is bytes and type(unique) is bytes
    assert struct.unpack("<3i", refs) == (0, 0x1000000, 0)
    assert unique == tile_a
    # flag 1: no mirroring
    refs, unique = rapi.imageChopTiles8x8(rows, 24, 8, 1)
    assert struct.unpack("<3i", refs) == (0, 1, 0) and len(unique) == 128


def test_arrange_tiles():
    # two 2x1 tiles of 1 byte per pixel, page 4 wide, swapped by the LUT
    out = rapi.imageArrangeTiles(bytes([1, 2, 3, 4]), 1, 2, 1, 4, [1, 0])
    assert type(out) is bytearray and out == bytearray([3, 4, 1, 2])
    with pytest.raises(RuntimeError, match="LUT is not a list/tuple or is empty."):
        rapi.imageArrangeTiles(bytes(4), 1, 2, 1, 4, [])


# --- PSX MDEC ------------------------------------------------------------------------------


def test_psx_mdec_empty_blocks_give_grey():
    # 16x16: one macroblock, 6 blocks with a zero DC coefficient and the end code
    blocks = struct.pack("<2H", 0, 0xFE00) * 6
    q = bytes([1] * 64)
    out = rapi.imagePSXMDEC(blocks, None, q, q, 16, 16)
    assert type(out) is bytearray and len(out) == 16 * 16 * 4
    first = px(out, 0)
    assert all(px(out, i) == first for i in range(256))
    assert abs(first[0] - 128) <= 1 and first[0] == first[1] == first[2] and first[3] == 255


def test_psx_decode_video_frame_bad_version():
    with pytest.raises(RuntimeError):
        rapi.imagePSXDecodeVideoFrame(bytes(64), 1, 16, 16, 1)


# --- Midway T/W unit DMA -------------------------------------------------------------------


def test_mw_tw_dmagfxcopy():
    pal = bytes(c for i in range(256) for c in (i, i, i, 255))
    src = bytes([0x21, 0x43])  # 4-bit pixels 1 2 3 4, LSB first
    canvas = bytearray(4 * 4 * 4)
    # control: draw zero and non-zero pixels (bits 0/1), 4 bits per pixel (bits 12-14)
    rapi.mw_tw_dmagfxcopy(canvas, 1, 1, 4, 4, pal, src, 0x4003, 0, 2, 2)
    drawn = [canvas[(y * 4 + x) * 4] for y in range(4) for x in range(4)]
    assert drawn[5:7] == [1, 2] and drawn[9:11] == [3, 4]
    assert drawn[0] == 0

