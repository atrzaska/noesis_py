"""openoesis-core's image_tiles unit tests (gob.rs, pica.rs, n64.rs, retro.rs, tiles.rs, text.rs,
psx.rs, midway.rs), run against noesis_py's ports in rapi/tiling.py, rapi/consoles.py and
rapi/psx.py."""
import numpy as np
import pytest

from rapi import consoles, psx, tiling


def arr(values):
    return np.array(bytearray(values), dtype=np.uint8)


# --- gob.rs ---------------------------------------------------------------------------------

def test_block_heights():
    assert tiling.nextPow2(100) == 128
    assert tiling.nextPow2(64) == 64
    assert tiling.gobBlockHeight(1024, 4) == 16
    assert tiling.gobBlockHeight(64, 4) == 8
    assert tiling.gobBlockHeight(8, 4) == 1
    assert tiling.gobBlockHeight(1024, 2) == 4
    assert tiling.gobMaxBlockHeight(1024, 0) == 4
    assert tiling.gobMaxBlockHeight(64, 0) == 3
    assert tiling.gobMaxBlockHeight(16, 0) == 1
    assert tiling.gobMaxBlockHeight(16, 2) == 2
    assert tiling.gobMaxBlockHeight(1, 0) == 0


def test_gob_layout():
    def off(x, y, rowGobs, bh):
        return int(tiling.gobOffset(np.array([x]), np.array([y]), rowGobs, bh)[0])
    assert off(0, 0, 1, 1) == 0
    assert off(16, 0, 1, 1) == 32
    assert off(0, 1, 1, 1) == 16
    assert off(32, 0, 1, 1) == 256
    assert off(0, 2, 1, 1) == 64
    assert off(64, 0, 2, 1) == 512
    assert off(0, 8, 2, 2) == 512


@pytest.mark.parametrize("w, h, bpe, bh", [(64, 64, 4, 8), (64, 16, 1, 2), (128, 8, 16, 1)])
def test_gob_round_trip(w, h, bpe, bh):
    i = np.arange(w * h * bpe)
    lin = ((i * 7 + i // 251) & 0xFF).astype(np.uint8)
    tiled = tiling.blockLinearGobs(len(lin), lin, w, h, bh, bpe, True)
    assert not np.array_equal(tiled, lin)
    back = tiling.blockLinearGobs(len(lin), tiled, w, h, bh, bpe, False)
    assert np.array_equal(back, lin)


@pytest.mark.parametrize("w, h, bits, bc", [(16, 16, 32, False), (32, 8, 8, False), (32, 32, 4, True)])
def test_thin_round_trip(w, h, bits, bc):
    size = w * h * bits // 8
    i = np.arange(size)
    lin = ((i * 13 + i // 256) & 0xFF).astype(np.uint8)
    tiled = tiling.thin1d(size, lin, w, h, bits, bc, False)
    back = tiling.thin1d(size, tiled, w, h, bits, bc, True)
    assert np.array_equal(back, lin)


def test_thin_first_micro_tile():
    out = tiling.thin1d(64, np.arange(64, dtype=np.uint8), 8, 8, 8, False, False)
    assert list(out[:4]) == [0, 1, 8, 9]


# --- pica.rs --------------------------------------------------------------------------------

def test_pica_raw_layout_and_round_trip():
    tiled = tiling.pica200Raw(np.arange(64, dtype=np.uint8), 8, 8, 1, True)
    assert list(tiled[:6]) == [0, 1, 8, 9, 2, 3]
    for bpp in range(1, 9):
        w, h = 16, 24
        i = np.arange(w * h * bpp)
        lin = ((i * 31 + i // 256) & 0xFF).astype(np.uint8)
        tiled = tiling.pica200Raw(lin, w, h, bpp, True)
        assert np.array_equal(tiling.pica200Raw(tiled, w, h, bpp, False), lin), bpp


def test_pica_etc_round_trip():
    w, h, bs = 16, 8, 8
    n = (w // 4) * (h // 4) * bs
    lin = (np.arange(n) & 0xFF).astype(np.uint8)
    tiled = tiling.pica200ETC(lin, w, h, bs, 0, True)
    assert np.array_equal(tiled[8:16], lin[8:16])
    assert np.array_equal(tiled[16:24], lin[32:40])
    assert np.array_equal(tiling.pica200ETC(tiled, w, h, bs, 0, False), lin)
    back = tiling.pica200ETC(tiled, w, h, bs, 1, False)
    assert list(back[:8]) == [7, 6, 5, 4, 3, 2, 1, 0]


# --- n64.rs ---------------------------------------------------------------------------------

def test_tmem_round_trip():
    src = np.arange(32, dtype=np.uint8)
    read = consoles.n64TMEM(src, 8, 4, 1, False)
    assert np.array_equal(read[:8], src[:8])
    assert list(read[8:16]) == [12, 13, 14, 15, 8, 9, 10, 11]
    assert np.array_equal(consoles.n64TMEM(read, 8, 4, 1, True), src)


def test_n64_decode():
    def dec(tex, pal, w, h, fmt, size, flags):
        return consoles.n64DecodeRGBA32(arr(tex), None if pal is None else arr(pal), w, h, fmt, size, flags)
    out, _ = dec([0xF8, 0x01, 0x00, 0x3E, 0, 0, 0, 0], None, 4, 1, 0, 2, 0)
    assert list(out[:8]) == [255, 0, 0, 255, 0, 0, 255, 0]
    out, _ = dec([0x11, 0x22, 0x33, 0x44, 0, 0, 0, 0], None, 2, 1, 0, 3, 0)
    assert list(out[:4]) == [0x11, 0x22, 0x33, 0x44]
    out, _ = dec([0x44, 0x33, 0x22, 0x11, 0, 0, 0, 0], None, 2, 1, 0, 3, 2)
    assert list(out[:4]) == [0x11, 0x22, 0x33, 0x44]
    pal = [0] * 32
    pal[2:4] = [0x07, 0xC1]
    out, _ = dec([0x10, 0, 0, 0, 0, 0, 0, 0], pal, 16, 1, 2, 0, 0)
    assert list(out[:8]) == [0, 255, 0, 255, 0, 0, 0, 0]
    assert dec([0], pal[:4], 16, 1, 2, 1, 0) == (None, "Not enough palette data provided for color format.")
    assert dec([0], None, 4, 1, 4, 1, 0) == (None, "Rows must be aligned to 64 bits.")
    out, _ = dec([0xF3, 0, 0, 0, 0, 0, 0, 0], None, 16, 1, 4, 0, 0)
    assert list(out[:8]) == [0xFF, 0xFF, 0xFF, 0xFF, 0x33, 0x33, 0x33, 0xFF]
    out, _ = dec([0xF1, 0, 0, 0, 0, 0, 0, 0], None, 16, 1, 3, 0, 0)
    assert list(out[:8]) == [0xFF, 0xFF, 0xFF, 0xFF, 0, 0, 0, 0xFF]


# --- retro.rs -------------------------------------------------------------------------------

def test_snes_round_trips():
    lin = arr([(i * 7) % 16 for i in range(128)])
    enc = consoles.snesEncode(lin, 4)
    assert len(enc) == 64
    assert np.array_equal(consoles.snesDecodeMode1(enc), lin)
    lin8 = arr([(i * 37) % 256 for i in range(128)])
    enc = consoles.snesEncode(lin8, 8)
    assert len(enc) == 128
    assert np.array_equal(consoles.snesDecodeMode4(enc), lin8)
    one = np.zeros(64, dtype=np.uint8)
    one[0] = 1
    assert consoles.snesEncode(one, 4)[0] == 0x80
    assert list(consoles.snesExpandPalette(arr([0x1F, 0x7C]))) == [0xFF, 0x00, 0xFF, 0xFF]
    assert list(consoles.snesExpandPalette(arr([0xE0, 0x03]))) == [0x00, 0xFF, 0x00, 0xFF]


def test_vdp_round_trip_and_colors():
    lin = arr([i % 16 for i in range(64)])
    enc = consoles.vdpEncodeChar(lin)
    assert enc[0] == 0x01
    assert np.array_equal(consoles.vdpDecodeChar(enc), lin)
    assert list(consoles.vdpExpandPalette(arr([0x0E, 0xEE]), 0)) == [255, 255, 255, 255]
    assert list(consoles.vdpExpandPalette(arr([0x00, 0x02]), 0)) == [52, 0, 0, 255]


def test_draws():
    buf = np.zeros(8 * 8 * 4, dtype=np.uint8)
    chars = np.zeros(16, dtype=np.uint8)
    chars[0] = chars[8] = 0x80
    pal = arr([0, 0, 0, 10, 20, 30, 40, 50, 60, 70, 80, 90])
    assert consoles.nesDrawTile(buf, 8, 0, 0, 0, 0, chars, pal) is None
    assert list(buf[:8]) == [70, 80, 90, 255, 0, 0, 0, 255]
    assert "would end at 32" in consoles.nesDrawTile(buf, 8, 0, 0, 0, 1, chars, pal)
    gb = np.zeros(16, dtype=np.uint8)
    gb[0] = 0x80
    consoles.gameBoyDrawTile(buf, 8, 0, 0, 0, 0, 0x20, gb, pal)
    assert list(buf[28:32]) == [10, 20, 30, 255]
    img = np.zeros(256, dtype=np.uint8)
    img[0:4] = [70, 80, 90, 255]
    enc = consoles.nesEncodeChar32(img, pal)
    assert (enc[0], enc[8]) == (0x80, 0x80)


def test_jaguar():
    assert consoles.jaguarDecodeWidth(0x800) == 2
    assert consoles.jaguarDecodeWidth(0x3200) == 80
    assert consoles.jaguarClosestWidth(80) == 0x3200
    assert consoles.jaguarClosestWidth(81) == 0x3400
    assert consoles.jaguarClosestWidth(100000) == 0x5E00
    rgba = consoles.jaguarCRYToRGBA(arr([0xF0, 0xFF]))
    back = consoles.jaguarRGBAToCRY(rgba)
    assert back[1] == max(rgba[:3])
    assert consoles.jaguarRGBAToCRY(arr([0, 0, 0, 255]))[1] == 0


# --- tiles.rs -------------------------------------------------------------------------------

def test_arrange():
    assert list(consoles.arrangeTiles(arr([1, 2, 3, 4]), 1, 2, 1, 4, [1, 0])) == [3, 4, 1, 2]
    assert list(consoles.arrangeTiles(arr([1, 2, 3, 4, 5, 6, 7, 8]), 1, 2, 1, 4, [1, 0])) == [3, 4, 1, 2, 7, 8, 5, 6]


def test_chop():
    img = np.zeros(16 * 8, dtype=np.uint8)
    img[0] = img[15] = 5
    refs, tiles = consoles.chopTiles8x8(img, 16, 8, 0)
    assert refs == bytes([0, 0, 0, 0, 0, 0, 0, 1]) and len(tiles) == 64
    refs, tiles = consoles.chopTiles8x8(img, 16, 8, 1)
    assert refs == bytes([0, 0, 0, 0, 1, 0, 0, 0]) and len(tiles) == 128


@pytest.mark.parametrize("flags, expect", [(0, [1, 2, 1, 2, 1, 2]), (1, [1, 2, 2, 1, 1, 2]),
                                           (2, [1, 2, 2, 2, 2, 2]), (3, [1, 2, 2, 1, 2, 2])])
def test_tile_into(flags, expect):
    src = arr([1, 1, 1, 1, 2, 2, 2, 2])
    dst = np.zeros(6 * 4, dtype=np.uint8)
    consoles.tileInto32(dst, 6, 1, src, 2, 1, flags, 0)
    assert list(dst[0::4]) == expect


# --- text.rs --------------------------------------------------------------------------------

def test_draw_text():
    img = np.zeros(16 * 8 * 4, dtype=np.uint8)
    consoles.drawText8x8(img, 16, 8, 0, 0, 0, [255, 0, 0, 255], b"A")
    assert list(img[0:32:4]) == [0, 0, 255, 255, 0, 0, 0, 0]
    assert img[2 * 4 + 3] == 255
    c = np.zeros(16 * 8 * 4, dtype=np.uint8)
    consoles.drawText8x8(c, 16, 8, 8, 0, 1, [255, 0, 0, 255], b"AB")
    a = np.zeros(16 * 8 * 4, dtype=np.uint8)
    consoles.drawText8x8(a, 16, 8, 0, 0, 0, [255, 0, 0, 255], b"AB")
    assert np.array_equal(c[:64], a[:64])
    b = np.full(4 * 8 * 4, 100, dtype=np.uint8)
    consoles.drawText8x8(b, 4, 8, 0, 0, 0, [200, 0, 0, 51], b"A")
    assert list(b[8:12]) == [120, 80, 80, 255]


# --- midway.rs ------------------------------------------------------------------------------

def test_midway_blit():
    pal = np.arange(16, dtype=np.uint8)
    dest = np.full(16, 0xFF, dtype=np.uint8)
    consoles.mwDmaGfxCopy(dest, 0, 0, 4, 1, pal, arr([0b11001001]), 0x2002, 0, 4, 1)
    assert list(dest) == [4, 5, 6, 7, 8, 9, 10, 11, 255, 255, 255, 255, 12, 13, 14, 15]
    consoles.mwDmaGfxCopy(dest, 0, 0, 4, 1, pal, arr([0b11001001]), 0x2013, 0, 4, 1)
    assert list(dest) == [12, 13, 14, 15, 0, 1, 2, 3, 8, 9, 10, 11, 4, 5, 6, 7]


# --- psx.rs ---------------------------------------------------------------------------------

def words_of(bitstr):
    bitstr += "0" * (-len(bitstr) % 16)
    return np.array([int(bitstr[i:i + 16], 2) for i in range(0, len(bitstr), 16)], dtype="<u2").view(np.uint8)


def test_idct_dc_only():
    data = []
    for b in range(6):
        data += [16 if b >= 2 else 0, 0xFE00]
    quant = np.full(64, 2, dtype=np.uint8)
    img = psx.mdec(np.array(data, dtype="<u2").view(np.uint8), None, quant, quant, 16, 16)
    assert list(img[:4]) == [132, 132, 132, 255]
    assert list(img[-4:]) == [132, 132, 132, 255]


def test_frame_v2():
    data = words_of(("0000000101" + "10") * 6)
    out = psx.decodeVideoFrame(data, 2, 16, 16, 1)
    assert list(out.view("<u2")) == [0x405, 0xFE00] * 6
    assert psx.decodeVideoFrame(data, 1, 16, 16, 1) is None


def test_frame_v3_dc_and_ac():
    s = "00" + "110" + "10" + "0010" + ("101101" + "10") * 4
    out = list(psx.decodeVideoFrame(words_of(s), 3, 16, 16, 0).view("<u2"))
    assert out[:5] == [0, 1, 0xFE00, 0, 0xFE00]
    assert out[5:] == [20, 0xFE00, 40, 0xFE00, 60, 0xFE00, 80, 0xFE00]


# --- pinned openoesis output (f64 IDCT / color paths, VLC decoding, text blending) ---------

def lcg(n, seed):
    out, x = bytearray(), seed
    for _ in range(n):
        x = (x * 1103515245 + 12345) & 0x7FFFFFFF
        out.append(x >> 16 & 0xFF)
    return bytes(out)


def test_matches_openoesis_output():
    import hashlib
    import struct

    import rapi

    def h(b):
        return hashlib.sha1(bytes(b)).hexdigest()[:16]
    words = [w if w % 7 else 0xFE00 for w in struct.unpack("<600H", lcg(1200, 1))]
    mdecData = struct.pack("<600H", *words)
    q = bytes(range(1, 65))
    grid = bytes(v for r in range(0, 256, 17) for g in range(0, 256, 17) for b in range(0, 256, 17) for v in (r, g, b, 255))
    canvas = bytearray(lcg(64 * 16 * 4, 3))
    rapi.imageDrawText8x8(canvas, 64, 16, 1, 2, 2, (200, 100, 50, 77), "Hi! 3D")
    # digests of openoesis' results for the same calls
    assert h(rapi.imagePSXMDEC(mdecData, None, q, q[::-1], 48, 32)) == "04b1f56256b82434"
    assert h(rapi.imagePSXMDEC(mdecData, lcg(128, 2), q, q, 48, 32)) == "4612233ffc081ab3"
    assert h(rapi.imagePSXDecodeVideoFrame(lcg(4000, 4), 3, 64, 48, 9)) == "c54373408d9822c3"
    assert h(rapi.imagePSXDecodeVideoFrame(lcg(4000, 5), 2, 64, 48, 9)) == "fe1e3c11da0f4be0"
    assert h(rapi.imageJaguarRGBAToCRY(grid, 0)) == "a4315c5211518656"
    assert h(rapi.imageJaguarCRYToRGBA(lcg(2048, 6), 0)) == "2a2d150bdaf3982a"
    assert h(canvas) == "59a3687e421269e7"
