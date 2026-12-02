"""rapi.image* pixel operations: flips, resampling, blits, channel ops, gamma, normals, filters."""
import math
import struct

import pytest

import noesis
import rapi
from inc_noesis import NoeVec4


def px(data, i):
    return tuple(data[i * 4:i * 4 + 4])


def image(w, h, f):
    return bytes(b for y in range(h) for x in range(w) for b in f(x, y))


# 2x2: red green / blue white
QUAD = bytes([255, 0, 0, 255, 0, 255, 0, 255, 0, 0, 255, 255, 255, 255, 255, 255])


def test_flip():
    out = rapi.imageFlipRGBA32(QUAD, 2, 2, 1, 0)
    assert type(out) is bytearray
    assert out == bytearray(QUAD[4:8] + QUAD[0:4] + QUAD[12:16] + QUAD[8:12])
    out = rapi.imageFlipRGBA32(QUAD, 2, 2, 0, 1)
    assert out == bytearray(QUAD[8:16] + QUAD[0:8])
    out = rapi.imageFlipRGBA32(QUAD, 2, 2, 1, 1)
    assert out == bytearray(QUAD[12:16] + QUAD[8:12] + QUAD[4:8] + QUAD[0:4])
    assert rapi.imageFlipRGBA32(QUAD, 2, 2, 0, 0) == bytearray(QUAD)
    with pytest.raises(RuntimeError, match="Bad params."):
        rapi.imageFlipRGBA32(QUAD, 0, 2, 1, 0)


# --- resampling ---------------------------------------------------------------------------


@pytest.mark.parametrize("fn", ["imageResample", "imageResampleBox", "imageResampleNearest", "imageResampleBicubic"])
def test_resample_solid_colour_and_size(fn):
    src = bytes([10, 20, 30, 40]) * 16
    out = getattr(rapi, fn)(src, 4, 4, 2, 3)
    assert type(out) is bytearray
    assert len(out) == 2 * 3 * 4
    assert all(px(out, i) == (10, 20, 30, 40) for i in range(6))
    out = getattr(rapi, fn)(src, 4, 4, 8, 8)
    assert len(out) == 256 and all(px(out, i) == (10, 20, 30, 40) for i in range(64))


@pytest.mark.parametrize("fn", ["imageResample", "imageResampleBox", "imageResampleNearest", "imageResampleBicubic"])
def test_resample_errors(fn):
    with pytest.raises(RuntimeError, match="Bad dimensions."):
        getattr(rapi, fn)(bytes(16), 2, 2, 0, 1)
    with pytest.raises(RuntimeError, match="not large enough to encompass rgba image"):
        getattr(rapi, fn)(bytes(15), 2, 2, 1, 1)


def test_resample_box_averages_2x2():
    out = rapi.imageResampleBox(QUAD + QUAD, 4, 2, 2, 1)
    # halving 4x2 with an even result width only in x... (dh=1 is odd): falls back to bilinear
    assert len(out) == 8
    src = image(4, 4, lambda x, y: (x * 40, y * 40, 0, 255))
    out = rapi.imageResampleBox(src, 4, 4, 2, 2)
    # top-left 2x2 block: r = (0+40+0+40)/4, g = (0+0+40+40)/4
    assert px(out, 0) == (20, 20, 0, 255)
    assert px(out, 3) == (100, 100, 0, 255)


def test_resample_nearest_picks_pixels():
    src = image(4, 1, lambda x, y: (x * 10, 0, 0, 255))
    out = rapi.imageResampleNearest(src, 4, 1, 2, 1)
    assert (out[0], out[4]) == (0, 20)
    # flag 1 samples pixel centres
    out = rapi.imageResampleNearest(src, 4, 1, 2, 1, 1)
    assert (out[0], out[4]) == (0, 20)
    out = rapi.imageResampleNearest(src, 4, 1, 8, 1)
    assert [out[i * 4] for i in range(8)] == [0, 0, 10, 10, 20, 20, 30, 30]


def test_resample_bilinear_is_monotonic():
    src = image(2, 1, lambda x, y: (x * 255, 0, 0, 255))
    out = rapi.imageResample(src, 2, 1, 6, 1)
    reds = [out[i * 4] for i in range(6)]
    assert reds == sorted(reds) and reds[0] < 64 and reds[-1] > 191


# --- blit / tile into / scale -------------------------------------------------------------


def test_blit32_copy_and_bounds():
    dest = bytearray(4 * 4 * 4)
    src = bytes([1, 2, 3, 4]) * 4
    assert rapi.imageBlit32(dest, 4, 4, 1, 2, src, 2, 2, 0, 0) is None
    assert px(dest, 2 * 4 + 1) == (1, 2, 3, 4)
    assert px(dest, 3 * 4 + 2) == (1, 2, 3, 4)
    assert px(dest, 0) == (0, 0, 0, 0)
    assert sum(1 for i in range(16) if px(dest, i) != (0, 0, 0, 0)) == 4
    with pytest.raises(RuntimeError, match="write outside bounds of destination"):
        rapi.imageBlit32(bytearray(64), 4, 4, 3, 3, src, 2, 2, 0, 0)
    with pytest.raises(RuntimeError, match="Coordinate out of bounds."):
        rapi.imageBlit32(bytearray(64), 4, 4, -1, 0, src, 2, 2, 0, 0)
    with pytest.raises(RuntimeError, match="Invalid region."):
        rapi.imageBlit32(bytearray(64), 4, 4, 0, 0, src, 0, 2, 0, 0)


def test_blit32_clip_and_alpha():
    dest = bytearray(4 * 4 * 4)
    src = bytes([9, 9, 9, 255]) * 4
    # clipped: only the in-bounds texel is written
    rapi.imageBlit32(dest, 4, 4, 3, 3, src, 2, 2, 0, 0, 0, 0, noesis.BLITFLAG_ALLOWCLIP)
    assert px(dest, 15) == (9, 9, 9, 255)
    assert sum(1 for i in range(16) if px(dest, i) != (0, 0, 0, 0)) == 1
    # alpha blend: 50% white over black
    dest = bytearray([0, 0, 0, 255])
    rapi.imageBlit32(dest, 1, 1, 0, 0, bytes([255, 255, 255, 128]), 1, 1, 0, 0, 0, 0, noesis.BLITFLAG_ALPHABLEND)
    assert all(abs(c - 128) <= 1 for c in dest[:3])
    # alpha test: only source texels with alpha >= the destination's are copied
    dest = bytearray([0, 0, 0, 200, 0, 0, 0, 100])
    rapi.imageBlit32(dest, 2, 1, 0, 0, bytes([7, 7, 7, 150]) * 2, 2, 1, 0, 0, 0, 0, noesis.BLITFLAG_ALPHATEST)
    assert dest == bytearray([0, 0, 0, 200, 7, 7, 7, 150])


@pytest.mark.skip(reason="not implemented in noesis_py")
def test_tile_into32():
    dest = bytearray(4 * 4 * 4)
    assert rapi.imageTileInto32(dest, 4, 4, QUAD, 2, 2, 0, 0) is None
    # the 2x2 source repeats over the 4x4 destination
    for y in range(4):
        for x in range(4):
            assert px(dest, y * 4 + x) == px(QUAD, (y % 2) * 2 + x % 2)


def test_scale_rgba32():
    src = bytes([100, 200, 50, 255])
    out = rapi.imageScaleRGBA32(src, (2.0, 0.5, 1.0, 1.0), 1, 1)
    assert type(out) is bytearray
    assert out == bytearray([200, 100, 50, 255])
    # optype 0 clips each channel
    assert rapi.imageScaleRGBA32(src, [2.0, 2.0, 2.0, 1.0], 1, 1)[:3] == bytearray([200, 255, 100])
    assert rapi.imageScaleRGBA32(src, NoeVec4((2.0, 2.0, 2.0, 1.0)), 1, 1)[:3] == bytearray([200, 255, 100])
    # optype 1 keeps the hue: rescales by the largest component
    out = rapi.imageScaleRGBA32(src, (2.0, 2.0, 2.0, 1.0), 1, 1, 1)
    assert out[1] == 255 and abs(out[0] - 127) <= 1 and abs(out[2] - 63) <= 1
    # optype 2 raises to a power
    out = rapi.imageScaleRGBA32(bytes([255, 0, 128, 255]), (2.0, 2.0, 1.0, 1.0), 1, 1, 2)
    assert out[0] == 255 and out[1] == 0 and out[2] == 128
    with pytest.raises(RuntimeError, match="not big enough"):
        rapi.imageScaleRGBA32(src, (1.0, 1.0, 1.0, 1.0), 2, 1)
    with pytest.raises(RuntimeError, match="Invalid formatting for color multiplier"):
        rapi.imageScaleRGBA32(src, (1.0, 1.0), 1, 1)


# --- channel ops --------------------------------------------------------------------------


def test_channel_ops():
    src = bytes([1, 2, 3, 4, 5, 6, 7, 8])
    out = rapi.imageSwapChannelRGBA32(src, 0, 2)
    assert type(out) is bytearray and out == bytearray([3, 2, 1, 4, 7, 6, 5, 8])
    out = rapi.imageCopyChannelRGBA32(src, 1, 3)
    assert out == bytearray([1, 2, 3, 2, 5, 6, 7, 6])
    with pytest.raises(RuntimeError, match="evenly aligned"):
        rapi.imageSwapChannelRGBA32(bytes(5), 0, 1)
    assert rapi.imageOpaqueAlphaRGBA32(bytes([0, 0, 0, 255]) * 3) is True
    assert rapi.imageOpaqueAlphaRGBA32(bytes([0, 0, 0, 255, 0, 0, 0, 254])) is False
    with pytest.raises(RuntimeError, match="Bad buffer parameter."):
        rapi.imageOpaqueAlphaRGBA32(bytes(3))


def test_shift_up_to_8():
    # shift 3: 5-bit values to 8 bits by bit replication
    out = rapi.imageShiftUpTo8(bytes([31, 0, 16]), 3, 1, 1, 3)
    assert type(out) is bytearray and out == bytearray([255, 0, 132])
    assert rapi.imageShiftUpTo8(bytes([15, 1]), 2, 1, 1, 4) == bytearray([255, 17])
    assert rapi.imageShiftUpTo8(bytes([0, 1, 2, 3]), 4, 1, 1, 6) == bytearray([0, 0x55, 0xAA, 0xFF])
    assert rapi.imageShiftUpTo8(bytes([0, 1]), 2, 1, 1, 7) == bytearray([0, 255])
    with pytest.raises(RuntimeError, match="Bad shift parameter."):
        rapi.imageShiftUpTo8(bytes(4), 1, 1, 4, 8)
    with pytest.raises(RuntimeError, match="Bad buffer parameter."):
        rapi.imageShiftUpTo8(bytes(2), 2, 2, 1, 3)


def test_gamma():
    src = bytes([0, 128, 255, 77])
    lin = rapi.imageToLinear(src, 1, 1)
    assert type(lin) is bytearray
    # sRGB 128/255 -> 0.2158 linear
    assert lin == bytearray([0, 55, 255, 77])
    # Math_LinearToGammaD(1.0) is 1.055 - 0.055 in double, just under 1: 254
    assert rapi.imageToGamma(lin, 1, 1)[:3] == bytearray([0, 127, 254])
    assert rapi.imageToGamma(bytes([0, 55, 255, 0]), 1, 1)[3] == 0


# --- normals ------------------------------------------------------------------------------


def test_normal_swizzle():
    # unsigned (128, 128, 255) is +z
    out = rapi.imageNormalSwizzle(bytes([128, 128, 255, 0]), 1, 1, 0, 0, 0)
    assert type(out) is bytearray
    assert out[2] >= 254 and abs(out[0] - 127) <= 1 and out[3] == 255
    # derive z from x/y (z input ignored)
    out = rapi.imageNormalSwizzle(bytes([128, 128, 0, 0]), 1, 1, 0, 1, 0)
    assert out[2] >= 254
    # derive_z 2 sets z to 1 before normalizing
    out = rapi.imageNormalSwizzle(bytes([255, 128, 0, 0]), 1, 1, 0, 2, 0)
    assert abs(out[0] - out[2]) <= 1 and out[0] > 200
    # x from alpha
    out = rapi.imageNormalSwizzle(bytes([0, 128, 128, 255]), 1, 1, 1, 0, 0)
    assert out[0] >= 254
    # signed: 127 = +1
    out = rapi.imageNormalSwizzle(bytes([0, 0, 127, 0]), 1, 1, 0, 0, 1)
    assert out[2] >= 254 and out[0] == 127
    with pytest.raises(RuntimeError, match="Bad array size."):
        rapi.imageNormalSwizzle(bytes(4), 2, 1, 0, 0, 0)


def test_expand_and_pack_u8_normals():
    src = bytes([255, 128, 128, 9, 128, 255, 128, 9])
    floats = rapi.imageExpandU8Normals(src, 2, 1, 4)
    assert type(floats) is bytearray and len(floats) == 24
    v = struct.unpack("<6f", floats)
    assert v[0] > 0.99 and abs(v[1]) < 0.01 and abs(v[2]) < 0.01
    assert v[4] > 0.99
    packed = rapi.imagePackU8Normals(floats, 2, 1, 4)
    assert len(packed) == 8
    assert all(abs(a - b) <= 1 for i, (a, b) in enumerate(zip(packed, src)) if i % 4 != 3)
    assert len(rapi.imagePackU8Normals(floats, 2, 1, 3)) == 6
    with pytest.raises(RuntimeError, match="Bad params."):
        rapi.imagePackU8Normals(floats, 2, 1, 5)


def test_normal_map_from_height_map():
    flat = bytes([100, 100, 100, 255]) * 16
    out = rapi.imageNormalMapFromHeightMap(flat, 4, 4, 1.0, 1.0)
    assert type(out) is bytearray and len(out) == 64
    # a flat height map gives +z everywhere
    assert all(abs(out[i * 4] - 127) <= 1 and abs(out[i * 4 + 1] - 127) <= 1 and out[i * 4 + 2] >= 254 for i in range(16))
    ramp = image(4, 4, lambda x, y: (x * 60,) * 3 + (255,))
    out = rapi.imageNormalMapFromHeightMap(ramp, 4, 4, 1.0, 1.0)
    # the slope tilts the normals along x only
    assert out[1 * 4 + 1 + 4] in (127, 128) and out[(1 * 4 + 1) * 4] != 127
    with pytest.raises(RuntimeError, match="Unacceptable array size."):
        rapi.imageNormalMapFromHeightMap(bytes(4), 4, 4, 1.0, 1.0)


def test_interpolated_sample():
    src = image(2, 1, lambda x, y: (x * 255, 0, 0, 255))
    s = rapi.imageInterpolatedSample(src, 2, 1, 0.0, 0.0)
    assert type(s) is tuple and len(s) == 4
    assert s[0] == pytest.approx(0.0) and s[3] == pytest.approx(1.0)
    # halfway between the two texel centres
    assert rapi.imageInterpolatedSample(src, 2, 1, 0.25, 0.0)[0] == pytest.approx(0.5, abs=0.01)
    with pytest.raises(RuntimeError, match="Unacceptable array size."):
        rapi.imageInterpolatedSample(bytes(4), 2, 1, 0.0, 0.0)


def test_gaussian_blur():
    solid = bytes([50, 60, 70, 255]) * 25
    out = rapi.imageGaussianBlur(solid, 5, 5, 1.0)
    assert type(out) is bytearray and len(out) == 100
    assert all(abs(a - b) <= 1 for a, b in zip(out, solid))
    # 9x9 (wider than the 7-tap kernel of sigma 1): a centred dot spreads symmetrically
    dot = bytearray(81 * 4)
    dot[40 * 4:40 * 4 + 4] = bytes([255, 255, 255, 255])
    out = rapi.imageGaussianBlur(dot, 9, 9, 1.0)
    assert out[40 * 4] < 255
    # the horizontal pass truncates and the vertical one rounds, so allow 1 of asymmetry
    for d in (1, 2, 3):
        ring = [out[i * 4] for i in (40 - d, 40 + d, 40 - 9 * d, 40 + 9 * d)]
        assert max(ring) - min(ring) <= 1 and min(ring) < out[40 * 4]
    assert out[0] == 0


def test_kernel_process():
    calls = []

    def kernel(img, offset, pix, user):
        calls.append((offset, user))
        pix[0] = 255 - pix[0]

    src = bytes([0, 1, 2, 3, 10, 11, 12, 13])
    out = rapi.imageKernelProcess(src, 2, 1, 4, kernel, "u")
    assert type(out) is bytearray
    assert out == bytearray([255, 1, 2, 3, 245, 11, 12, 13])
    assert calls == [(0, "u"), (4, "u")]
    with pytest.raises(RuntimeError, match="not callable"):
        rapi.imageKernelProcess(src, 2, 1, 4, 5)
    with pytest.raises(RuntimeError, match="Not enough data"):
        rapi.imageKernelProcess(src, 3, 1, 4, kernel)


@pytest.mark.skip(reason="not implemented in noesis_py")
def test_prefilter_roughness_constant_normals_keeps_roughness():
    rough = bytes([128, 0, 0, 255]) * 4
    normals = struct.pack("<3f", 0.0, 0.0, 1.0) * 4
    out = rapi.imagePrefilterRoughness(rough, 2, 2, 0, 1.0, normals, 2, 2, 0, 0)
    assert type(out) is bytearray and len(out) == 16
    assert all(abs(out[i * 4] - 128) <= 2 for i in range(4))
    with pytest.raises(RuntimeError, match="Bad parms."):
        rapi.imagePrefilterRoughness(rough, 2, 2, 4, 1.0, normals, 2, 2, 0, 0)


@pytest.mark.skip(reason="not implemented in noesis_py")
def test_draw_text_8x8():
    canvas = bytearray(16 * 8 * 4)
    assert rapi.imageDrawText8x8(canvas, 16, 8, 0, 0, 0, (255, 0, 0, 255), "A") is None
    lit = [i for i in range(16 * 8) if canvas[i * 4 + 3]]
    assert lit and all(i % 16 < 8 for i in lit)
    assert all(px(canvas, i) == (255, 0, 0, 255) for i in lit)
    blank = bytearray(16 * 8 * 4)
    rapi.imageDrawText8x8(blank, 16, 8, 0, 0, 0, (255, 255, 255, 255), " ")
    assert not any(blank)


def test_prefilter_roughness_constant_normals_keeps_roughness():
    rough = bytes([128, 0, 0, 255]) * 4
    normals = struct.pack("<3f", 0.0, 0.0, 1.0) * 4
    out = rapi.imagePrefilterRoughness(rough, 2, 2, 0, 1.0, normals, 2, 2, 0, 0)
    assert type(out) is bytearray and len(out) == 16
    assert all(abs(out[i * 4] - 128) <= 2 for i in range(4))
    with pytest.raises(RuntimeError, match="Bad parms."):
        rapi.imagePrefilterRoughness(rough, 2, 2, 4, 1.0, normals, 2, 2, 0, 0)

