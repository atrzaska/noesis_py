"""rapi.image* decoders and encoders: raw format strings, palettes, BCn, PVRTC, ETC, PICA200, ASTC."""
import hashlib
import struct

import pytest

import noesis
import rapi


def px(data, i):
    return tuple(data[i * 4:i * 4 + 4])


# --- imageDecodeRaw ----------------------------------------------------------------------


def test_decode_raw_byte_formats():
    out = rapi.imageDecodeRaw(bytes([1, 2, 3, 4]), 1, 1, "r8g8b8a8")
    assert type(out) is bytearray
    assert out == bytearray([1, 2, 3, 4])
    assert rapi.imageDecodeRaw(bytes([1, 2, 3, 4]), 1, 1, "b8g8r8a8") == bytearray([3, 2, 1, 4])
    assert rapi.imageDecodeRaw(bytes([1, 2, 3, 4]), 1, 1, "a8r8g8b8") == bytearray([2, 3, 4, 1])
    # missing colour channels are 0, missing alpha opaque; p skips bits
    assert rapi.imageDecodeRaw(bytes([9, 8, 7]), 1, 1, "r8g8b8") == bytearray([9, 8, 7, 255])
    assert rapi.imageDecodeRaw(bytes([9, 8]), 1, 1, "p8g8") == bytearray([0, 8, 0, 255])
    assert rapi.imageDecodeRaw(bytes([5, 6]), 2, 1, "r8") == bytearray([5, 0, 0, 255, 6, 0, 0, 255])
    # format letters are case-insensitive
    assert rapi.imageDecodeRaw(bytes([1, 2, 3, 4]), 1, 1, "R8G8B8A8") == bytearray([1, 2, 3, 4])


def test_decode_raw_packed_bits():
    # first channel in the lowest bits: 0xf800 is all blue in "r5g6b5"
    assert rapi.imageDecodeRaw(struct.pack("<H", 0xF800), 1, 1, "r5g6b5") == bytearray([0, 0, 255, 255])
    assert rapi.imageDecodeRaw(struct.pack("<H", 0xF800), 1, 1, "b5g6r5") == bytearray([255, 0, 0, 255])
    assert rapi.imageDecodeRaw(struct.pack("<H", 0x07E0), 1, 1, "b5g6r5") == bytearray([0, 255, 0, 255])
    # a1 at the top
    assert rapi.imageDecodeRaw(struct.pack("<H", 0x8000), 1, 1, "r5g5b5a1") == bytearray([0, 0, 0, 255])
    assert rapi.imageDecodeRaw(struct.pack("<H", 0x7FFF), 1, 1, "r5g5b5a1") == bytearray([255, 255, 255, 0])
    # v / (2^bits - 1) * 255, truncated: 16/31 -> 131
    assert rapi.imageDecodeRaw(struct.pack("<H", 16), 1, 1, "r5g6b5")[0] == 131
    # r4g4b4a4 nibbles: 0x1 -> 17
    assert rapi.imageDecodeRaw(bytes([0x21, 0x43]), 1, 1, "r4g4b4a4") == bytearray([17, 34, 51, 68])


def test_decode_raw_is_not_padded_between_pixels():
    # __NPReadMe: "does not automatically pad to byte boundaries between pixels"
    out = rapi.imageDecodeRaw(bytes([0x21, 0x43, 0x65]), 2, 1, "r4g4b4")
    assert out == bytearray([17, 34, 51, 255, 68, 85, 102, 255])
    # 1-bit luminance-like channel, 8 pixels in a byte
    out = rapi.imageDecodeRaw(bytes([0b10100101]), 8, 1, "r1")
    assert [out[i * 4] for i in range(8)] == [255, 0, 255, 0, 0, 255, 0, 255]


def test_decode_raw_typed_channels():
    one = struct.pack("<e", 1.0)
    half = struct.pack("<e", 0.5)
    out = rapi.imageDecodeRaw(one + half + struct.pack("<e", -2.0) + struct.pack("<e", 4.0), 1, 1, "r#f16g#f16b#f16a#f16")
    assert out == bytearray([255, 127, 0, 255])
    out = rapi.imageDecodeRaw(struct.pack("<ff", 0.25, 2.0), 1, 1, "r#f32g#f32")
    assert out == bytearray([63, 255, 0, 255])
    # #c00 / #c11 set a channel without reading data
    out = rapi.imageDecodeRaw(bytes([200]), 1, 1, "r8a#c00g#c11")
    assert out == bytearray([200, 255, 0, 0])


def test_decode_raw_short_data_reads_zeros():
    out = rapi.imageDecodeRaw(bytes([0xFF]), 2, 1, "r8g8b8a8")
    assert out == bytearray([255, 0, 0, 0, 0, 0, 0, 0])


def test_decode_raw_ps2_flag_is_ignored():
    # the wrapper parses the flags argument but does not pass it to the engine
    out = rapi.imageDecodeRaw(bytes([0, 0, 0, 0x80]), 1, 1, "r8g8b8a8", noesis.DECODEFLAG_PS2SHIFT)
    assert out == bytearray([0, 0, 0, 0x80])


def test_decode_raw_errors():
    with pytest.raises(RuntimeError, match="Bad params."):
        rapi.imageDecodeRaw(bytes(4), 0, 1, "r8g8b8a8")
    with pytest.raises(RuntimeError, match="Bad params."):
        rapi.imageDecodeRaw(bytes(4), 1, 1, "")
    with pytest.raises(RuntimeError, match="Failed to acquire buffer bytes"):
        rapi.imageDecodeRaw(b"", 1, 1, "r8")
    with pytest.raises(RuntimeError, match="Noesis_ImageDecodeRaw failed."):
        rapi.imageDecodeRaw(bytes(8), 1, 1, "r33")


# --- imageEncodeRaw -----------------------------------------------------------------------


def test_encode_raw_round_trip():
    src = bytes(range(64))
    for fmt in ("r8g8b8a8", "b8g8r8a8", "a8b8g8r8"):
        enc = rapi.imageEncodeRaw(src, 4, 4, fmt)
        assert type(enc) is bytearray and len(enc) == 64
        assert rapi.imageDecodeRaw(enc, 4, 4, fmt) == bytearray(src)
    enc = rapi.imageEncodeRaw(src, 4, 4, "r8g8b8")
    assert len(enc) == 48
    dec = rapi.imageDecodeRaw(enc, 4, 4, "r8g8b8")
    assert all(dec[i * 4:i * 4 + 3] == src[i * 4:i * 4 + 3] and dec[i * 4 + 3] == 255 for i in range(16))


def test_encode_raw_packed():
    # 8-bit values shifted down to the channel size
    assert rapi.imageEncodeRaw(bytes([255, 0, 255, 255]), 1, 1, "r5g6b5") == bytearray([0x1F, 0xF8])
    assert rapi.imageEncodeRaw(bytes([0x10, 0x20, 0x30, 0x40]), 1, 1, "r4g4b4a4") == bytearray([0x21, 0x43])
    # m writes the channel maximum, p zero
    assert rapi.imageEncodeRaw(bytes([1, 2, 3, 4]), 1, 1, "r8m8p8") == bytearray([1, 255, 0])
    # #f32 writes channel / 255
    enc = rapi.imageEncodeRaw(bytes([255, 0, 0, 0]), 1, 1, "r#f32")
    assert struct.unpack("<f", enc) == (1.0,)
    # #c11 writes a 0xff byte
    assert rapi.imageEncodeRaw(bytes([7, 0, 0, 0]), 1, 1, "r8a#c11") == bytearray([7, 255])


def test_encode_raw_errors():
    with pytest.raises(RuntimeError, match="Bad params."):
        rapi.imageEncodeRaw(bytes(4), 1, 0, "r8")
    with pytest.raises(RuntimeError, match="not big enough"):
        rapi.imageEncodeRaw(bytes(4), 2, 1, "r8")
    with pytest.raises(RuntimeError, match="Noesis_ImageEncodeRaw failed."):
        rapi.imageEncodeRaw(bytes(4), 1, 1, "r40")


# --- palettes -----------------------------------------------------------------------------


PAL = bytes([10, 20, 30, 40, 50, 60, 70, 80, 90, 100, 110, 120, 0, 0, 0, 0])


def test_decode_raw_pal_8bpp_and_4bpp():
    out = rapi.imageDecodeRawPal(bytes([0, 1, 2, 3]), PAL, 4, 1, 8, "r8g8b8a8")
    assert type(out) is bytearray
    assert out == bytearray(PAL)
    # 4bpp: low nibble first
    out = rapi.imageDecodeRawPal(bytes([0x10, 0x32]), PAL, 4, 1, 4, "r8g8b8a8")
    assert out == bytearray(PAL)
    # indices past the palette are transparent black
    out = rapi.imageDecodeRawPal(bytes([200]), PAL, 1, 1, 8, "r8g8b8a8")
    assert out == bytearray(4)


def test_decode_raw_pal_formats_and_ps2_clut():
    pal = struct.pack("<HH", 0xFFFF, 0x001F)
    out = rapi.imageDecodeRawPal(bytes([0, 1]), pal, 2, 1, 8, "r5g6b5")
    assert out == bytearray([255, 255, 255, 255, 255, 0, 0, 255])
    # PS2 CLUT: index 8 reads entry 16 and 16 reads entry 8
    big = bytearray(32 * 4)
    big[16 * 4] = 99
    big[8 * 4] = 42
    out = rapi.imageDecodeRawPal(bytes([8, 16]), big, 2, 1, 8, "r8g8b8a8", noesis.DECODEFLAG_PS2SHIFT)
    assert (out[0], out[4]) == (99, 42)
    out = rapi.imageDecodeRawPal(bytes([8, 16]), big, 2, 1, 8, "r8g8b8a8")
    assert (out[0], out[4]) == (42, 99)


def test_decode_raw_pal_errors():
    with pytest.raises(RuntimeError, match="Bad params."):
        rapi.imageDecodeRawPal(bytes(1), PAL, 1, 1, 0, "r8g8b8a8")
    with pytest.raises(RuntimeError, match="empty pixels or palette"):
        rapi.imageDecodeRawPal(b"", PAL, 1, 1, 8, "r8g8b8a8")
    with pytest.raises(RuntimeError, match="between 0 and 32"):
        rapi.imageDecodeRawPal(bytes(1), PAL, 1, 1, 8, "r40")


def test_apply_palette():
    pal = bytes([0, 0, 0, 255, 255, 255, 255, 255])
    img = bytes([10, 10, 10, 255, 250, 240, 250, 255, 200, 200, 200, 255, 0, 0, 0, 255])
    out = rapi.imageApplyPalette(img, 4, 1, pal, 2)
    assert type(out) is bytearray
    assert out == bytearray([0, 1, 1, 0])
    # nibbles: 1 puts the first pixel in the low nibble, 2 in the high one
    assert rapi.imageApplyPalette(img, 4, 1, pal, 2, 1) == bytearray([0x10, 0x01])
    assert rapi.imageApplyPalette(img, 4, 1, pal, 2, 2) == bytearray([0x01, 0x10])
    with pytest.raises(RuntimeError, match="<= 16"):
        rapi.imageApplyPalette(img, 4, 1, bytes(17 * 4), 17, 1)
    with pytest.raises(RuntimeError, match="not big enough"):
        rapi.imageApplyPalette(img, 4, 1, pal, 3)


def _two_colour_image():
    red, blue = bytes([255, 0, 0, 255]), bytes([0, 0, 255, 255])
    return red * 8 + blue * 8


def test_get_palette_and_median_cut():
    img = _two_colour_image()
    pal = rapi.imageGetPalette(img, 4, 4, 16, 0, 0)
    assert type(pal) is bytearray and len(pal) == 16 * 4
    entries = {bytes(pal[i * 4:i * 4 + 4]) for i in range(16)}
    assert bytes([255, 0, 0, 255]) in entries and bytes([0, 0, 255, 255]) in entries
    # the image's colours map back exactly
    idx = rapi.imageApplyPalette(img, 4, 4, pal, 16)
    assert all(pal[i * 4:i * 4 + 4] == img[n * 4:n * 4 + 4] for n, i in enumerate(idx))
    mc = rapi.imageMedianCut(img, 4, 4, 4, 2, 0)
    assert type(mc) is bytearray and len(mc) == 64
    assert mc == bytearray(img)


# --- BCn ----------------------------------------------------------------------------------

# colour0 red, colour1 blue (4-colour mode), indices given per texel
RED, BLUE = 0xF800, 0x001F


def bc1(c0, c1, indices):
    bits = 0
    for i, v in enumerate(indices):
        bits |= v << (2 * i)
    return struct.pack("<HHI", c0, c1, bits)


def bc4(a0, a1, indices):
    bits = 0
    for i, v in enumerate(indices):
        bits |= v << (3 * i)
    return bytes([a0, a1]) + bits.to_bytes(6, "little")


def test_decode_dxt1_by_fourcc_and_noesistex():
    blk = bc1(RED, BLUE, [0] * 8 + [1] * 8)
    out = rapi.imageDecodeDXT(blk, 4, 4, noesis.FOURCC_DXT1)
    assert type(out) is bytearray and len(out) == 64
    assert px(out, 0) == (255, 0, 0, 255)
    assert px(out, 15) == (0, 0, 255, 255)
    assert rapi.imageDecodeDXT(blk, 4, 4, noesis.NOESISTEX_DXT1) == out
    assert rapi.imageDecodeDXT(blk, 4, 4, noesis.FOURCC_BC1) == out
    # colour0 <= colour1: 3 colours + transparent black
    out = rapi.imageDecodeDXT(bc1(BLUE, RED, [3] * 16), 4, 4, noesis.FOURCC_DXT1)
    assert px(out, 0) == (0, 0, 0, 0)
    # the midpoint of the 3-colour mode
    out = rapi.imageDecodeDXT(bc1(0x0000, 0xFFFF, [2] * 16), 4, 4, noesis.FOURCC_DXT1)
    assert px(out, 0)[:3] == (127, 127, 127)


def test_decode_dxt1normal_fourcc():
    # the 'DT1N' FOURCC of pluginshare.h, used by stock plugins (fmt_bulletwitch_cpr.py): 8:8
    # x/y endpoints with z reconstructed. (0xf8, 0x00) -> x 0.945, y -1; x^2 + y^2 clamps to 1,
    # so z is 0, and (x, y, 0) normalized is (0.687, -0.727, 0)
    blk = bc1(RED, BLUE, [0] * 16)
    out = rapi.imageDecodeDXT(blk, 4, 4, noesis.FOURCC_DXT1NORMAL)
    assert px(out, 0) == (215, 34, 127, 255)


def test_decode_dxt_rounds_like_the_engine():
    # the engine interpolates in float with weights 0.66666/0.33333 and truncates: red 0 and
    # 13/31 give 71 for the 2/3 entry where exact integer interpolation gives 70
    blk = bytes([255, 255]) + bytes(6) + bc1(0, 13 << 11, [3] * 16)
    assert px(rapi.imageDecodeDXT(blk, 4, 4, noesis.FOURCC_DXT5), 0)[0] == 71


def test_decode_dxt2_dxt4_unpremultiply():
    # DXT2/DXT4 are DXT3/DXT5 with premultiplied colour: the colour is divided by alpha
    grey = (16 << 11) | (32 << 5) | 16  # ~0.5 grey
    half = bytes([0x77] * 8)  # DXT2/3 alpha nibbles 7: 7/15
    for fmt, scaled in ((noesis.FOURCC_DXT3, False), (struct.unpack("<I", b"DXT2")[0], True)):
        out = rapi.imageDecodeDXT(half + bc1(grey, grey, [0] * 16), 4, 4, fmt)
        r, g, b, a = px(out, 0)
        assert a == int(7 / 15 * 255)
        assert (r > 200) == scaled and abs(r - (255 if scaled else 132)) <= 1
    alpha = bc4(128, 128, [0] * 16)
    for fmt, scaled in ((noesis.FOURCC_DXT5, False), (struct.unpack("<I", b"DXT4")[0], True)):
        out = rapi.imageDecodeDXT(alpha + bc1(grey, 0, [0] * 16), 4, 4, fmt)
        assert px(out, 0)[3] == 128 and (px(out, 0)[0] > 200) == scaled


def test_decode_dxt3_dxt5():
    alpha = bytes([0x10, 0x32, 0x54, 0x76, 0x98, 0xBA, 0xDC, 0xFE])
    blk = alpha + bc1(RED, BLUE, [0] * 16)
    for fmt in (noesis.FOURCC_DXT3, noesis.NOESISTEX_DXT3, noesis.FOURCC_BC2):
        out = rapi.imageDecodeDXT(blk, 4, 4, fmt)
        assert [out[i * 4 + 3] for i in range(16)] == [i * 17 for i in range(16)]
        assert px(out, 0)[:3] == (255, 0, 0)
    # DXT5: alpha 200/100 with explicit indices 0 and 1, 8-alpha mode interpolation
    blk = bc4(200, 100, [0, 1, 2, 7] + [0] * 12) + bc1(RED, BLUE, [1] * 16)
    for fmt in (noesis.FOURCC_DXT5, noesis.NOESISTEX_DXT5, noesis.FOURCC_BC3):
        out = rapi.imageDecodeDXT(blk, 4, 4, fmt)
        assert [out[i * 4 + 3] for i in range(4)] == [200, 100, (6 * 200 + 100) // 7, (200 + 6 * 100) // 7]
        assert px(out, 0)[:3] == (0, 0, 255)
    # 6-alpha mode: indices 6 and 7 are 0 and 255
    blk = bc4(10, 20, [6, 7] + [0] * 14) + bc1(RED, BLUE, [0] * 16)
    out = rapi.imageDecodeDXT(blk, 4, 4, noesis.FOURCC_DXT5)
    assert (out[3], out[7]) == (0, 255)


def test_decode_ati1_ati2():
    out = rapi.imageDecodeDXT(bc4(255, 0, [0, 1] * 8), 4, 4, noesis.FOURCC_ATI1)
    assert px(out, 0) == (255, 255, 255, 255) and px(out, 1) == (0, 0, 0, 255)
    assert rapi.imageDecodeDXT(bc4(255, 0, [0, 1] * 8), 4, 4, noesis.FOURCC_BC4) == out
    # ATI2 is a normal map by default: x 1, y -1 -> z 0, normalized to (0.707, -0.707, 0)
    blk = bc4(255, 0, [0] * 16) + bc4(255, 0, [1] * 16)
    out = rapi.imageDecodeDXT(blk, 4, 4, noesis.FOURCC_ATI2)
    assert px(out, 0) == (217, 37, 127, 255)
    assert rapi.imageDecodeDXT(blk, 4, 4, noesis.FOURCC_BC5) == out
    # x = y = 128/255 (0.004 after mapping) -> z ~1; the float argument replaces the
    # reconstructed z, then (1, -1, 1) is normalized
    mid = bc4(128, 128, [0] * 16) + bc4(128, 128, [0] * 16)
    assert px(rapi.imageDecodeDXT(mid, 4, 4, noesis.FOURCC_ATI2), 0) == (128, 128, 254, 255)
    assert px(rapi.imageDecodeDXT(blk, 4, 4, noesis.FOURCC_ATI2, 1.0), 0) == (201, 53, 201, 255)
    # flag 1: raw red/green
    assert px(rapi.imageDecodeDXT(blk, 4, 4, noesis.FOURCC_ATI2, 0.0, 1), 0) == (255, 0, 0, 255)
    # flag 2: signed BC4/BC5, endpoints /127 then mapped from [-1, 1]
    signed = bc4(127, 0x81, [0, 1] * 8)  # 127 and -127
    out = rapi.imageDecodeDXT(signed, 4, 4, noesis.FOURCC_ATI1, 0.0, 2)
    assert px(out, 0) == (255, 255, 255, 255) and px(out, 1) == (0, 0, 0, 255)


# a BC7 mode 6 block and a BC6H mode 11 block (one region, 10-bit endpoints (462, 300, 100)
# and (200, 462, 400), index i at texel i); expected values from the bcdec decoder, with BC6H's
# half floats as the engine converts them: (char)clamp(v * 255, 0, 255)
BC7_BLOCK = bytes.fromhex("40c0ff0f00f0ff3f00fcff1f2a4e8bd2")
BC6H_BLOCK = bytes.fromhex("c33996c840c639c81032547698badcfe")


def test_decode_bc7():
    out = rapi.imageDecodeDXT(BC7_BLOCK, 4, 4, noesis.FOURCC_BC7)
    assert (px(out, 0), px(out, 5), px(out, 15)) == ((0, 254, 0, 254), (254, 0, 248, 126), (218, 36, 213, 144))
    # no mode bit in the first byte: all zero
    assert rapi.imageDecodeDXT(bytes(16), 4, 4, noesis.FOURCC_BC7) == bytearray(64)


def test_decode_bc6h_bc6s():
    out = rapi.imageDecodeDXT(BC6H_BLOCK, 4, 4, noesis.FOURCC_BC6H)
    assert (px(out, 0), px(out, 7), px(out, 15)) == ((127, 4, 0, 255), (10, 22, 1, 255), (0, 127, 35, 255))
    out = rapi.imageDecodeDXT(BC6H_BLOCK, 4, 4, noesis.FOURCC_BC6S)
    assert (px(out, 0), px(out, 7), px(out, 15)) == ((255, 255, 0, 255), (255, 255, 203, 255), (36, 255, 255, 255))
    # reserved mode 10011: opaque black
    assert px(rapi.imageDecodeDXT(bytes([0x13]) + bytes(15), 4, 4, noesis.FOURCC_BC6H), 0) == (0, 0, 0, 255)


def _pseudoBlocks(seed, n):
    """n deterministic pseudo-random 16-byte blocks; for BC7 each block's mode is chosen (8: no
    mode bit)."""
    out = bytearray()
    i = 0
    while len(out) < n * 16:
        out += hashlib.sha256(b"%s-%d" % (seed, i)).digest()
        i += 1
    out = out[:n * 16]
    if seed == b"bc7":
        for b in range(n):
            mode = out[b * 16 + 1] % 9
            out[b * 16] = 0 if mode == 8 else ((out[b * 16] | 1) << mode) & 0xFF
    return bytes(out)


@pytest.mark.parametrize("seed,fmt,digest", [
    (b"bc7", noesis.FOURCC_BC7, "83f98c1b5d520c5f3e6d554b61a7db99458707b9b9f8b889e21a9c370ac22cbe"),
    (b"bc6", noesis.FOURCC_BC6H, "911f7a2a01241134298023e01c2fc6a650d6a582264f300b40e60a42bada8e33"),
    (b"bc6", noesis.FOURCC_BC6S, "90c403636b4a5a1341e0e12a7534c429ae736a21973af0720999420c8d4b1a0f"),
])
def test_decode_bc6_bc7_random_blocks_match_openoesis(seed, fmt, digest):
    """4096 random blocks (every BC7 mode, valid and reserved BC6H modes) decode to the bytes
    openoesis' Rust decoders give (SHA-256 of its 256x256 output)."""
    out = rapi.imageDecodeDXT(_pseudoBlocks(seed, 64 * 64), 256, 256, fmt)
    assert hashlib.sha256(bytes(out)).hexdigest() == digest


def test_decode_dxt_partial_blocks_and_errors():
    # 2x2 still takes a whole block
    out = rapi.imageDecodeDXT(bc1(RED, BLUE, [0] * 16), 2, 2, noesis.FOURCC_DXT1)
    assert len(out) == 16
    with pytest.raises(RuntimeError, match="Bad params."):
        rapi.imageDecodeDXT(bytes(8), 0, 4, noesis.FOURCC_DXT1)



def test_decode_dxt_failures_give_a_white_image(capsys):
    # like the engine: a warning and an all-0xFF image, not an error
    cases = [
        # the size check (16 bytes for an unknown format) comes before the format check
        (bytes(16), 4, 4, 0x12345678, "Unsupported DDS format: 305419896.\n"),
        (bytes(4), 4, 4, noesis.FOURCC_DXT1, "WARNING: Not enough data for image in Image_DDS_ConvertDXT!\n"),
        (bytes(4), 4, 4, noesis.FOURCC_ATI1, "WARNING: Not enough data for image in Image_DDS_ConvertATI1!\n"),
        (bytes(8), 4, 4, noesis.FOURCC_ATI2, "WARNING: Not enough data for image in Image_DDS_ConvertDXTN!\n"),
        (bytes(8), 4, 4, noesis.FOURCC_BC7, "WARNING: Insufficient data provided to decode DX10.\n"),
    ]
    for data, w, h, fmt, message in cases:
        assert rapi.imageDecodeDXT(data, w, h, fmt) == bytearray(b"\xff" * w * h * 4)
        assert capsys.readouterr().out == message + "WARNING: Constructing default image because data could not be decoded.\n"
    # dimensions that aren't multiples of 4 decode, with a warning
    rapi.imageDecodeDXT(bc1(RED, BLUE, [0] * 16), 2, 2, noesis.FOURCC_DXT1)
    assert "must be divisible by 4." in capsys.readouterr().out


def _gradient(w, h):
    # one colour line per block (so BC1 can represent it), alpha varying separately
    out = bytearray()
    for y in range(h):
        for x in range(w):
            v = x * 255 // (w - 1)
            out += bytes([v, 255 - v, 128, y * 255 // (h - 1)])
    return bytes(out)


# imageEncodeDXT takes NOE_ENCODEDXT_* values or the usual FOURCCs (pluginshare.h)
@pytest.mark.parametrize("enc_fmt,dec_fmt,size,channels", [
    (noesis.NOE_ENCODEDXT_BC1, noesis.FOURCC_DXT1, 8, 3), (noesis.FOURCC_DXT1, noesis.FOURCC_DXT1, 8, 3),
    (noesis.NOE_ENCODEDXT_BC2, noesis.FOURCC_DXT3, 16, 4), (noesis.FOURCC_DXT3, noesis.FOURCC_DXT3, 16, 4),
    (noesis.NOE_ENCODEDXT_BC3, noesis.FOURCC_DXT5, 16, 4), (noesis.FOURCC_DXT5, noesis.FOURCC_DXT5, 16, 4),
    (noesis.FOURCC_ATI1, noesis.FOURCC_ATI1, 8, 1),
    (noesis.NOE_ENCODEDXT_BC5, noesis.FOURCC_ATI2, 16, 2), (noesis.FOURCC_ATI2, noesis.FOURCC_ATI2, 16, 2),
])
@pytest.mark.skip(reason="imageEncodeDXT/imageDXTRemoveFlatFractionBlocks are not implemented in noesis_py")
def test_encode_dxt_round_trip(enc_fmt, dec_fmt, size, channels):
    img = _gradient(8, 8)
    enc = rapi.imageEncodeDXT(img, 4, 8, 8, enc_fmt)
    assert type(enc) is bytearray
    assert len(enc) == 4 * size
    dec = rapi.imageDecodeDXT(enc, 8, 8, dec_fmt, 0.0, 1)  # flag 1: ATI2 as raw red/green
    worst = max(abs(dec[i * 4 + c] - img[i * 4 + c]) for i in range(64) for c in range(channels))
    assert worst <= 20


@pytest.mark.skip(reason="imageEncodeDXT/imageDXTRemoveFlatFractionBlocks are not implemented in noesis_py")
def test_encode_dxt_pads_to_blocks_and_takes_a_pixel_stride():
    # 5x5 RGB24 source: padded to 8x8 -> 4 blocks
    img = bytes([255, 0, 0]) * 25
    enc = rapi.imageEncodeDXT(img, 3, 5, 5, noesis.NOE_ENCODEDXT_BC1)
    assert len(enc) == 32
    dec = rapi.imageDecodeDXT(enc, 5, 5, noesis.FOURCC_DXT1)
    assert set(px(dec, i) for i in range(25)) == {(255, 0, 0, 255)}


@pytest.mark.skip(reason="imageEncodeDXT/imageDXTRemoveFlatFractionBlocks are not implemented in noesis_py")
def test_encode_dxt_solid_colour_is_exact():
    img = bytes([255, 0, 0, 255]) * 16
    dec = rapi.imageDecodeDXT(rapi.imageEncodeDXT(img, 4, 4, 4, noesis.NOE_ENCODEDXT_BC1), 4, 4, noesis.FOURCC_DXT1)
    assert dec == bytearray(img)


@pytest.mark.skip(reason="imageEncodeDXT/imageDXTRemoveFlatFractionBlocks are not implemented in noesis_py")
def test_encode_dxt_errors():
    with pytest.raises(RuntimeError, match="Bad params."):
        rapi.imageEncodeDXT(bytes(64), 4, 0, 4, noesis.FOURCC_DXT1)
    with pytest.raises(RuntimeError, match="Source buffer is not large enough"):
        rapi.imageEncodeDXT(bytes(60), 4, 4, 4, noesis.FOURCC_DXT1)
    for fmt in (noesis.FOURCC_BC6H, noesis.FOURCC_BC7, noesis.NOE_ENCODEDXT_BC6H, noesis.NOE_ENCODEDXT_BC7):
        with pytest.raises(RuntimeError, match="DXT encoding error."):
            rapi.imageEncodeDXT(bytes(64), 4, 4, 4, fmt)


@pytest.mark.skip(reason="imageEncodeDXT/imageDXTRemoveFlatFractionBlocks are not implemented in noesis_py")
def test_dxt_remove_flat_fraction_blocks():
    # a 3-colour block whose texels all use the midpoint becomes a direct-colour block
    blk = bc1(0x0000, 0xFFFF, [2] * 16)
    out = rapi.imageDXTRemoveFlatFractionBlocks(blk, noesis.NOESISTEX_DXT1)
    assert type(out) is bytearray and len(out) == 8
    before = rapi.imageDecodeDXT(blk, 4, 4, noesis.FOURCC_DXT1)
    after = rapi.imageDecodeDXT(out, 4, 4, noesis.FOURCC_DXT1)
    assert all(abs(a - b) <= 8 for a, b in zip(before, after))
    with pytest.raises(RuntimeError, match="Bad texture format."):
        rapi.imageDXTRemoveFlatFractionBlocks(blk, noesis.FOURCC_DXT1)


# --- PVRTC / ETC / PICA200 / ASTC ---------------------------------------------------------


@pytest.mark.skip(reason="PVRTC/ETC/PICA200/ASTC decoders are not ported to noesis_py")
def test_decode_pvrtc_solid():
    # every word: modulation 0, colour A and B opaque white (RGB555 with the opaque bit)
    word = struct.pack("<II", 0, 0xFFFFFFFF)
    out = rapi.imageDecodePVRTC(word * 16, 16, 16, 4)
    assert type(out) is bytearray and len(out) == 16 * 16 * 4
    assert set(out) == {255}
    out2 = rapi.imageDecodePVRTC(word * 32, 32, 16, 2)
    assert len(out2) == 32 * 16 * 4 and set(out2) == {255}


@pytest.mark.skip(reason="PVRTC/ETC/PICA200/ASTC decoders are not ported to noesis_py")
def test_decode_etc1_solid():
    # differential mode, base colour (31,0,0)<<3|>>2 = 255, table 0, all pixel indices 0
    blk = bytes([0xF8, 0x00, 0x00, 0x02, 0, 0, 0, 0])
    out = rapi.imageDecodeETC(blk, 4, 4, "RGB")
    assert type(out) is bytearray and len(out) == 64
    # table 0 modifier for index 0 is +2
    assert px(out, 0) == (255, 2, 2, 255)
    assert all(px(out, i) == px(out, 0) for i in range(16))


@pytest.mark.skip(reason="PVRTC/ETC/PICA200/ASTC decoders are not ported to noesis_py")
def test_decode_pica200_etc1_matches_tiled_etc1():
    # one 8x8 PICA200 tile holds 4 ETC1 blocks, each byte-reversed
    blocks = [bytes([0xF8, 0, 0, 0x02, 0, 0, 0, 0]), bytes([0, 0xF8, 0, 0x02, 0, 0, 0, 0]),
              bytes([0, 0, 0xF8, 0x02, 0, 0, 0, 0]), bytes([0xF8, 0xF8, 0, 0x02, 0, 0, 0, 0])]
    data = b"".join(b[::-1] for b in blocks)
    out = rapi.imageDecodePICA200ETC1(data, 8, 8, 0)
    assert type(out) is bytearray and len(out) == 8 * 8 * 4
    # block order inside a tile: top-left, top-right, bottom-left, bottom-right
    assert px(out, 0)[:3] == (255, 2, 2)
    assert px(out, 4)[:3] == (2, 255, 2)
    assert px(out, 4 * 8)[:3] == (2, 2, 255)
    assert px(out, 4 * 8 + 4)[:3] == (255, 255, 2)
    # ETC1-A4: 8 bytes of 4-bit alpha before every block
    alpha = bytes([0xFF] * 8)
    out = rapi.imageDecodePICA200ETC1(b"".join(alpha + b[::-1] for b in blocks), 8, 8, 1)
    assert out[3] == 255


@pytest.mark.skip(reason="PVRTC/ETC/PICA200/ASTC decoders are not ported to noesis_py")
def test_decode_astc_void_extent():
    # void-extent block: 0xDFC header, then RGBA as UNORM16
    blk = bytes([0xFC, 0xFD, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF]) + struct.pack("<4H", 0xFFFF, 0, 0x8000, 0xFFFF)
    out = rapi.imageDecodeASTC(blk, 4, 4, 1, 4, 4, 1)
    assert type(out) is bytearray and len(out) == 64
    assert px(out, 0) == (255, 0, 128, 255)
    assert all(px(out, i) == px(out, 0) for i in range(16))


@pytest.mark.parametrize("name", ["imageEncodeETC", "imageEncodeASTC", "imageJaguarDecodeBPEG",
                                  "imageJaguarGetBPEGSize", "imageTileAMDR600", "imageUntileAMDR600",
                                  "imageTileAMDRDNA", "imageUntileAMDRDNA", "imageCalculateAMDRDNAMipInfo",
                                  "imageTransformTangentSpaceNormals"])
@pytest.mark.skip(reason="checks openoesis-specific stub messages")
def test_unimplemented_image_functions_raise(name):
    with pytest.raises(RuntimeError, match="not implemented in openoesis"):
        getattr(rapi, name)()
