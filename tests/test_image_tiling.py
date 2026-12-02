"""rapi.image* (un)tiling and swizzling: Morton, Xbox 360, PS2, PSP, block-linear GOBs, 1D thin,
PICA200, N64 TMEM. Checked against independent implementations of the published layouts and by
round trips."""
import struct

import pytest

import rapi


def ramp(n):
    return bytes(i * 7 % 256 for i in range(n))


# --- Morton --------------------------------------------------------------------------------


def morton_index(x, y, w, h, y_first=False):
    bx, by = w.bit_length() - 1, h.bit_length() - 1
    m = bit = 0
    while bx or by:
        for axis in ("y", "x") if y_first else ("x", "y"):
            if axis == "x" and bx:
                m |= (x & 1) << bit
                x >>= 1
                bx -= 1
                bit += 1
            elif axis == "y" and by:
                m |= (y & 1) << bit
                y >>= 1
                by -= 1
                bit += 1
    return m


@pytest.mark.parametrize("w,h,bpp", [(4, 4, 1), (8, 4, 2), (4, 8, 4), (16, 16, 1)])
def test_morton_order(w, h, bpp):
    src = ramp(w * h * bpp)
    out = rapi.imageToMortonOrder(src, w, h, bpp)
    assert type(out) is bytearray and len(out) == len(src)
    for y in range(h):
        for x in range(w):
            m = morton_index(x, y, w, h)
            i = y * w + x
            assert out[m * bpp:m * bpp + bpp] == src[i * bpp:i * bpp + bpp]
    assert rapi.imageFromMortonOrder(out, w, h, bpp) == bytearray(src)
    # bpp 0 derives it from the size
    assert rapi.imageToMortonOrder(src, w, h) == out


def test_morton_y_first_flag_and_errors():
    src = ramp(16)
    out = rapi.imageToMortonOrder(src, 4, 4, 1, 2)
    for y in range(4):
        for x in range(4):
            assert out[morton_index(x, y, 4, 4, True)] == src[y * 4 + x]
    with pytest.raises(RuntimeError, match="Bad params."):
        rapi.imageToMortonOrder(src, 0, 4, 1)
    with pytest.raises(RuntimeError, match=r"Array not large enough for specified image. \(32 > 16\)"):
        rapi.imageToMortonOrder(src, 4, 4, 2)


# --- Xbox 360 ------------------------------------------------------------------------------


def xg_tiled_offset(x, y, w, texel_pitch):
    """XGAddress2DTiledOffset, in elements."""
    aligned = (w + 31) & ~31
    log_bpp = (texel_pitch >> 2) + ((texel_pitch >> 1) >> (texel_pitch >> 2))
    macro = ((x >> 5) + (y >> 5) * (aligned >> 5)) << (log_bpp + 7)
    micro = ((x & 7) + ((y & 6) << 2)) << log_bpp
    offset = macro + ((micro & ~15) << 1) + (micro & 15) + ((y & 8) << (3 + log_bpp)) + ((y & 1) << 4)
    return ((((offset & ~511) << 3) + ((offset & 448) << 2) + (offset & 63) + ((y & 16) << 7)
             + (((((y & 8) >> 2) + (x >> 3)) & 3) << 6)) >> log_bpp)


@pytest.mark.parametrize("bpp", [1, 2, 4])
def test_untile_360_raw(bpp):
    # 1- and 2-byte texels tile in 64x64 / 64x32 macro tiles
    w = h = 64
    src = ramp(w * h * bpp)
    out = rapi.imageUntile360Raw(src, w, h, bpp)
    assert type(out) is bytearray and len(out) == len(src)
    for y in range(h):
        for x in range(w):
            t = xg_tiled_offset(x, y, w, bpp)
            assert out[(y * w + x) * bpp:(y * w + x + 1) * bpp] == src[t * bpp:(t + 1) * bpp]


@pytest.mark.parametrize("block", [8, 16])
def test_untile_360_dxt(block):
    w = h = 128  # 32x32 blocks
    bw = w // 4
    src = bytes(i % 251 for i in range(bw * bw * block))
    out = rapi.imageUntile360DXT(src, w, h, block)
    assert len(out) == len(src)
    for by in range(bw):
        for bx in range(bw):
            t = xg_tiled_offset(bx, by, bw, block)
            assert out[(by * bw + bx) * block:(by * bw + bx + 1) * block] == src[t * block:(t + 1) * block]
    with pytest.raises(RuntimeError, match="Bad array size."):
        rapi.imageUntile360DXT(src[:-1], w, h, block)
    with pytest.raises(RuntimeError, match="Bad params."):
        rapi.imageUntile360DXT(src, w, h, 4)


# --- PS2 -----------------------------------------------------------------------------------


def ps2_unswizzle8(data, w, h):
    """The well-known PSMT8 unswizzle (as in GS texture tools)."""
    out = bytearray(w * h)
    for y in range(h):
        for x in range(w):
            block = (y & ~0xF) * w + (x & ~0xF) * 2
            swap = (((y + 2) >> 2) & 1) * 4
            pos_y = (((y & ~3) >> 1) + (y & 1)) & 7
            column = pos_y * w * 2 + ((x + swap) & 7) * 4
            byte = ((y >> 1) & 1) + ((x >> 2) & 2)
            out[y * w + x] = data[block + column + byte]
    return out


def test_ps2_untwiddle8_matches_reference():
    w, h = 32, 32
    src = ramp(w * h)
    out = rapi.imageUntwiddlePS2(src, w, h, 8)
    assert type(out) is bytearray
    assert out == ps2_unswizzle8(src, w, h)


@pytest.mark.parametrize("bpp,w,h", [
    (4, 128, 128), (4, 256, 256), (8, 64, 64), (8, 128, 64), (-8, 64, 64), (-8, 128, 64), (32, 64, 64), (32, 128, 64),
])
def test_ps2_twiddle_round_trip(bpp, w, h):
    size = w * h * abs(bpp) // 8
    src = ramp(size)
    tw = rapi.imageTwiddlePS2(src, w, h, bpp)
    assert len(tw) == size
    assert rapi.imageUntwiddlePS2(tw, w, h, bpp) == bytearray(src)
    if bpp != 8:
        assert tw != bytearray(src)


def halfwords(data):
    return sorted(struct.unpack("<%dH" % (len(data) // 2), bytes(data)))


@pytest.mark.parametrize("bpp,w,h", [(16, 256, 128), (-16, 128, 128), (-16, 256, 256)])
def test_ps2_twiddle16_is_not_the_inverse_of_untwiddle16(bpp, w, h):
    # noesis.dll 180026130 / 1800261d0 twiddle by writing PSMCT16(S) w x h and reading CT32 as
    # (w/2, h) with buffer width (w/2)/64; 180025b30 / 180025bc0 untwiddle by writing CT32 as
    # (w, h/2) with buffer width w/64. Both move halfwords around, but they are not inverses.
    src = struct.pack("<%dH" % (w * h), *(i % 65536 for i in range(w * h)))
    tw = rapi.imageTwiddlePS2(src, w, h, bpp)
    un = rapi.imageUntwiddlePS2(src, w, h, bpp)
    assert halfwords(tw) == halfwords(src)
    assert halfwords(un) == halfwords(src)
    assert rapi.imageUntwiddlePS2(tw, w, h, bpp) != bytearray(src)
    if bpp == 16:
        assert un == rapi.imagePS2WriteAndReadback32(src, w, h // 2, w, h, 16)


def test_ps2_twiddle16_at_width_64_overlaps_pages():
    # (w/2)/64 is a buffer width of 0 for w = 64, so the engine reads CT32 pages over each other
    w = h = 64
    src = struct.pack("<%dH" % (w * h), *range(w * h))
    assert halfwords(rapi.imageTwiddlePS2(src, w, h, 16)) != halfwords(src)


def test_ps2_unsupported_depth_returns_data_unchanged():
    src = ramp(64)
    assert rapi.imageUntwiddlePS2(src, 4, 4, 24) == bytearray(src)
    with pytest.raises(RuntimeError, match="Bad params."):
        rapi.imageUntwiddlePS2(src, 4, 4, 0)
    with pytest.raises(RuntimeError, match="Bad data."):
        rapi.imageUntwiddlePS2(b"", 4, 4, 8)


@pytest.mark.parametrize("w,h", [(64, 64), (128, 128)])
def test_ps2_write_and_readback32(w, h):
    # untwiddling is a PSMCT32 write followed by a read in the texture's format
    src = ramp(w * h * 4)
    out = rapi.imagePS2WriteAndReadback32(src, w, h, w, h, 32)
    assert type(out) is bytearray
    assert out == rapi.imageUntwiddlePS2(src, w, h, 32)
    src = ramp(w * h)
    assert rapi.imagePS2WriteAndReadback32(src, w // 2, h // 2, w, h, 8) == rapi.imageUntwiddlePS2(src, w, h, -8)


# --- PSP -----------------------------------------------------------------------------------


def psp_unswizzle(data, row_bytes, h):
    out = bytearray(row_bytes * h)
    blocks_per_row = row_bytes // 16
    for y in range(h):
        for x in range(row_bytes):
            block = (y // 8) * blocks_per_row + x // 16
            out[y * row_bytes + x] = data[block * 128 + (y % 8) * 16 + x % 16]
    return out


@pytest.mark.parametrize("bpp,w,h", [(4, 64, 16), (8, 32, 16), (16, 16, 16), (32, 16, 8)])
def test_psp_untwiddle_matches_reference_and_round_trips(bpp, w, h):
    row = w * bpp // 8
    src = ramp(row * h)
    out = rapi.imageUntwiddlePSP(src, w, h, bpp)
    assert type(out) is bytearray
    assert out == psp_unswizzle(src, row, h)
    assert rapi.imageTwiddlePSP(out, w, h, bpp) == bytearray(src)


def test_psp_small_buffer_is_unchanged():
    assert rapi.imageUntwiddlePSP(ramp(10), 16, 16, 32) == bytearray(ramp(10))


# --- block-linear GOBs ---------------------------------------------------------------------


def gob_offset(xb, y, width_bytes, block_height):
    """Byte offset of byte xb of row y in a block-linear surface (64x8-byte GOBs)."""
    gobs_x = (width_bytes + 63) // 64
    block_rows = 8 * block_height
    offset = (y // block_rows) * gobs_x * 512 * block_height
    offset += (xb // 64) * 512 * block_height + ((y % block_rows) // 8) * 512
    offset += ((xb % 64) // 32) * 256 + ((y % 8) // 2) * 64 + ((xb % 32) // 16) * 32 + (y % 2) * 16 + xb % 16
    return offset


@pytest.mark.skip(reason="not implemented in noesis_py")
@pytest.mark.parametrize("w,h,bpe,bh", [(16, 16, 4, 2), (32, 32, 4, 4), (64, 8, 1, 1)])
def test_block_linear_gob(w, h, bpe, bh):
    tiled = ramp(w * bpe * h)
    out = rapi.imageUntileBlockLinearGOB(tiled, w, h, bpe, bh)
    assert type(out) is bytearray
    for y in range(h):
        for xb in range(w * bpe):
            assert out[y * w * bpe + xb] == tiled[gob_offset(xb, y, w * bpe, bh)]
    retiled = rapi.imageTileBlockLinearGOB(out, w, h, bpe, bh)
    assert retiled[:len(tiled)] == bytearray(tiled)


@pytest.mark.skip(reason="not implemented in noesis_py")
def test_block_linear_gob_block_heights():
    # start at 1 << log2 and halve while more than needed (8 rows per GOB)
    assert rapi.imageBlockLinearGOBBlockHeight(8, 4) == 1
    assert rapi.imageBlockLinearGOBBlockHeight(32, 4) == 4
    assert rapi.imageBlockLinearGOBBlockHeight(1024, 4) == 16
    assert rapi.imageBlockLinearGOBMaxBlockHeight(1024) == 4
    assert rapi.imageBlockLinearGOBMaxBlockHeight(8) == 0
    assert rapi.imageBlockLinearGOBMaxBlockHeight(16) == 1


# --- AMD 1D thin ---------------------------------------------------------------------------


@pytest.mark.skip(reason="not implemented in noesis_py")
@pytest.mark.parametrize("w,h,bits", [(16, 8, 8), (16, 16, 32), (8, 8, 16)])
def test_1d_thin(w, h, bits):
    bpe = bits // 8
    linear = ramp(w * h * bpe)
    tiled = rapi.imageTile1dThin(linear, w, h, bits, 0)
    assert type(tiled) is bytearray
    # 8x8 micro tiles row by row, Z-ordered inside (x in the even bits of the index)
    tiles_x = w // 8
    for y in range(h):
        for x in range(w):
            t = ((y // 8) * tiles_x + x // 8) * 64 + pica_z(x % 8, y % 8)
            assert tiled[t * bpe:(t + 1) * bpe] == linear[(y * w + x) * bpe:(y * w + x + 1) * bpe]
    assert rapi.imageUntile1dThin(tiled, w, h, bits, 0)[:len(linear)] == bytearray(linear)


@pytest.mark.skip(reason="not implemented in noesis_py")
def test_1d_thin_block_compressed_round_trip():
    # 64x64 DXT1: 16x16 blocks of 8 bytes (4 bits per texel)
    data = ramp(16 * 16 * 8)
    tiled = rapi.imageTile1dThin(data, 64, 64, 4, 1)
    assert tiled != bytearray(data)
    assert rapi.imageUntile1dThin(tiled, 64, 64, 4, 1)[:len(data)] == bytearray(data)


# --- PICA200 -------------------------------------------------------------------------------


def pica_z(x, y):
    z = 0
    for b in range(3):
        z |= ((x >> b) & 1) << (2 * b) | ((y >> b) & 1) << (2 * b + 1)
    return z


@pytest.mark.skip(reason="not implemented in noesis_py")
@pytest.mark.parametrize("bpp", [1, 2, 4])
def test_pica200_raw(bpp):
    w, h = 16, 8
    linear = ramp(w * h * bpp)
    tiled = rapi.imageTilePICA200Raw(linear, w, h, bpp)
    assert type(tiled) is bytearray
    for y in range(h):
        for x in range(w):
            t = (x // 8) * 64 + pica_z(x % 8, y % 8)
            assert tiled[t * bpp:(t + 1) * bpp] == linear[(y * w + x) * bpp:(y * w + x + 1) * bpp]
    assert rapi.imageUntilePICA200Raw(tiled, w, h, bpp) == bytearray(linear)


@pytest.mark.skip(reason="not implemented in noesis_py")
def test_pica200_etc_round_trip():
    data = ramp(16 * 8)  # 16x16 ETC1: 4x4 blocks of 8 bytes
    tiled = rapi.imageTilePICA200ETC(data, 16, 16, 8)
    assert tiled != bytearray(data)
    assert rapi.imageUntilePICA200ETC(tiled, 16, 16, 8) == bytearray(data)
    # the first 2x2 group of blocks: (0,0) (1,0) (0,1) (1,1)
    assert tiled[8:16] == data[8:16] and tiled[16:24] == data[4 * 8:5 * 8]


# --- N64 -----------------------------------------------------------------------------------


@pytest.mark.skip(reason="not implemented in noesis_py")
def test_n64_tmem():
    # 8x4 8-bit texels: odd rows have the 32-bit words of every 64-bit word swapped
    data = ramp(32)
    out = rapi.imageN64WriteTMEM(data, 8, 4, 8)
    assert type(out) is bytes
    assert out[:8] == data[:8] and out[16:24] == data[16:24]
    assert out[8:12] == data[12:16] and out[12:16] == data[8:12]
    assert out[24:28] == data[28:32]
    assert rapi.imageN64ReadTMEM(out, 8, 4, 8) == data
    # 16-bit: the row stride is counted in texels, as in the original
    data = ramp(64)
    assert rapi.imageN64ReadTMEM(rapi.imageN64WriteTMEM(data, 8, 2, 16), 8, 2, 16) == data
    with pytest.raises(RuntimeError, match="aligned to 64 bits"):
        rapi.imageN64ReadTMEM(data, 3, 2, 16)
    with pytest.raises(RuntimeError, match="Not enough bytes"):
        rapi.imageN64ReadTMEM(data[:20], 8, 2, 16)


@pytest.mark.skip(reason="not implemented in noesis_py")
def test_n64_decode_rgba32():
    # RGBA16 (5551), big-endian: 0xF801 = red, alpha bit set
    out = rapi.imageN64DecodeRGBA32(bytes([0xF8, 0x01, 0x07, 0xC0] * 2), b"", 4, 1, 0, 2, 0)
    assert type(out) is bytearray
    assert tuple(out[0:4]) == (255, 0, 0, 255)
    assert tuple(out[4:8]) == (0, 255, 0, 0)
    # flag 1: ignore alpha
    out = rapi.imageN64DecodeRGBA32(bytes([0x07, 0xC0] * 4), b"", 4, 1, 0, 2, 1)
    assert out[3] == 255
    # CI4 with a big-endian 5551 palette
    pal = bytes([0x00, 0x01, 0xFF, 0xFF] + [0] * 28)
    out = rapi.imageN64DecodeRGBA32(bytes([0x01, 0x10] * 4), pal, 16, 1, 2, 0, 0)
    assert tuple(out[0:4]) == (0, 0, 0, 255) and tuple(out[4:8]) == (255, 255, 255, 255)
    # IA8: 4-bit intensity, 4-bit alpha
    out = rapi.imageN64DecodeRGBA32(bytes([0xF0] * 8), b"", 8, 1, 3, 1, 0)
    assert tuple(out[0:4]) == (255, 255, 255, 0)
    with pytest.raises(RuntimeError, match="aligned to 64 bits"):
        rapi.imageN64DecodeRGBA32(bytes(8), b"", 3, 1, 0, 2, 0)
    with pytest.raises(RuntimeError, match="Not enough palette data"):
        rapi.imageN64DecodeRGBA32(bytes(8), bytes(4), 16, 1, 2, 0, 0)
