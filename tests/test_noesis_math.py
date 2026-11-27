"""Scalar noesis math functions that tests/test_noetests.py does not call: half floats, MFFP,
arbitrary floats, bit utilities, lerps, beziers, planeFromPoints, lerpSamples, log2, nextPow2.

Expected values follow the engine functions (re/engine/math.*.c) and the PyArg formats of the
NoesisPython.dll wrappers ("H"/"I"/"K" arguments mask instead of range checking).
"""
import math
import struct

import pytest

import noesis
import rapi
from inc_noesis import NoeVec3, NoeVec4


def f32(x):
    return struct.unpack("f", struct.pack("f", x))[0]


# --- half floats ---

@pytest.mark.parametrize("h, value", [
    (0x3c00, 1.0), (0xc000, -2.0), (0x3800, 0.5), (0x7bff, 65504.0), (0x0400, 2.0**-14), (0x0001, 2.0**-24),
    (0x3555, 0.333251953125), (0x0000, 0.0), (0x7c00, math.inf), (0xfc00, -math.inf),
])
def test_get_float16(h, value):
    r = noesis.getFloat16(h)
    assert type(r) is float and r == value


def test_get_float16_special():
    assert math.copysign(1.0, noesis.getFloat16(0x8000)) == -1.0
    assert math.isnan(noesis.getFloat16(0x7e00))


@pytest.mark.parametrize("value, h", [
    (1.0, 0x3c00), (-2.0, 0xc000), (0.5, 0x3800), (65504.0, 0x7bff), (2.0**-14, 0x0400), (2.0**-24, 0x0001),
    (0.0, 0x0000), (-0.0, 0x8000), (1e6, 0x7c00), (math.inf, 0x7c00), (-math.inf, 0xfc00), (1e-10, 0x0000),
])
def test_encode_float16(value, h):
    r = noesis.encodeFloat16(value)
    assert type(r) is int and r == h


def test_float16_round_trip():
    for h in range(0, 0x7c00, 97):
        assert noesis.encodeFloat16(noesis.getFloat16(h)) == h
        assert noesis.encodeFloat16(noesis.getFloat16(h | 0x8000)) == h | 0x8000
    assert noesis.getFloat16(noesis.encodeFloat16(math.nan)) != noesis.getFloat16(noesis.encodeFloat16(math.nan))


# --- MFFP and arbitrary floats ---

@pytest.mark.parametrize("value, mffp", [
    (1.0, 0x80000041), (0.5, 0x80000040), (-2.5, 0xa00000c2), (3.0, 0xc0000042), (0.0, 0),
])
def test_mffp(value, mffp):
    assert noesis.encodeMFFP(value) == mffp
    r = noesis.getMFFP(mffp)
    assert type(r) is float and r == value


def test_mffp_special():
    # zero, denormals, infinities and NaN encode as 0
    for v in (1e-40, math.inf, -math.inf, math.nan):
        assert noesis.encodeMFFP(v) == 0


@pytest.mark.parametrize("bits, frac, exp, sign, value", [
    (0x3c00, 10, 5, 1, 1.0), (0xc000, 10, 5, 1, -2.0), (0x3f800000, 23, 8, 1, 1.0),
    (0xc0400000, 23, 8, 1, -3.0), (0x3c0, 6, 5, 0, 1.0), (0x400, 6, 5, 0, 2.0),
])
def test_arbitrary_floats(bits, frac, exp, sign, value):
    r = noesis.getArbitraryFloat(bits, frac, exp, sign)
    assert type(r) is float and r == value
    assert noesis.encodeArbitraryFloat(value, frac, exp, sign) == bits


def test_arbitrary_float_matches_half():
    for h in (0x3555, 0x0400, 0x7bff, 0x1234, 0xb800):
        assert noesis.getArbitraryFloat(h, 10, 5, 1) == noesis.getFloat16(h)
        assert noesis.encodeArbitraryFloat(noesis.getFloat16(h), 10, 5, 1) == h


# --- bit utilities ---

def test_signed_bits():
    assert noesis.signedBits(0xff, 8) == -1
    assert noesis.signedBits(0x7f, 8) == 127
    assert noesis.signedBits(0x1ff, 8) == 255  # bits above the sign bit are kept
    assert noesis.signedBits(0x8000, 16) == -32768
    assert noesis.signedBits(0x80000000, 32) == -2**31
    assert noesis.signedBits(2**64 - 2, 64) == -2  # "L": returned as a signed 64-bit value
    assert noesis.signedBits(2**63, 63) == 2**63 - 2**64  # sign mask 1 << 30 sign-extended


def test_signed_bits_32_bit_shift_quirk():
    # the sign mask is `1 << (bits - 1)` computed as a 32-bit int
    assert noesis.signedBits(1 << 39, 40) == 1 << 39
    assert noesis.signedBits(1 << 7, 40) == -(1 << 7)
    assert noesis.signedBits(1, 0) == 1


def test_signed_bits_limit():
    with pytest.raises(RuntimeError, match=r"^Only up to 64 bits is currently supported by signedBits\. \(65 > 64\)$"):
        noesis.signedBits(1, 65)


def test_count_bits():
    assert [noesis.countBits(v) for v in (0, 1, 0xff, 0x80000001, 0xffffffff)] == [0, 1, 8, 2, 32]


def test_morton2d():
    assert noesis.morton2D(0, 0) == 0
    assert noesis.morton2D(0, 1) == 1
    assert noesis.morton2D(1, 0) == 2
    assert noesis.morton2D(3, 5) == 0b11011
    assert noesis.morton2D(0xffff, 0xffff) == -1  # returned as a C int


def test_next_pow2():
    assert [noesis.nextPow2(v) for v in (1, 2, 3, 5, 8, 1000, 65537)] == [1, 2, 4, 8, 8, 1024, 131072]
    assert noesis.nextPow2(0) == 0
    assert noesis.nextPow2(-3) == 0


def test_transform_bits():
    perm = bytes([1, 2, 0])  # output bit i = input bit perm[i]
    assert noesis.transformBits(0b001, perm) == 0b100
    assert noesis.transformBits(0b010, perm) == 0b001
    assert noesis.transformBitsInverse(0b001, perm) == 0b010  # output bit perm[i] = input bit i
    assert noesis.transformBitsInverse(noesis.transformBits(0b110, perm), perm) == 0b110
    assert noesis.transformBits(0xff, bytearray([7, 7])) == 0b11
    assert noesis.transformBits(1 << 63, bytes([63])) == 1


def test_transform_bits_array():
    swap01 = bytes([1, 0, 2, 3, 4, 5, 6, 7])
    r = noesis.transformBitsArray(bytes([1, 2, 3]), 1, swap01)
    assert type(r) is bytes and r == bytes([2, 1, 3])
    assert noesis.transformBitsInverseArray(bytearray([1, 2, 3]), 1, swap01) == bytes([2, 1, 3])
    # elements are little-endian words of the given size
    reverse16 = bytes(range(15, -1, -1))
    assert noesis.transformBitsArray(b"\x01\x00", 2, reverse16) == b"\x00\x80"
    cycle = bytes([1, 2, 0, 3, 4, 5, 6, 7])
    data = bytes(range(16))
    assert noesis.transformBitsInverseArray(noesis.transformBitsArray(data, 1, cycle), 1, cycle) == data


@pytest.mark.parametrize("args", [
    (b"\x01\x02\x03", 2, bytes(16)),  # size not a multiple of the element size
    (b"\x01\x02", 9, bytes(16)),  # element size above 8
    (b"\x01\x02", 0, bytes(16)),
    (b"", 1, bytes(8)),
    (b"\x01", 1, b""),
])
def test_transform_bits_array_bad_data(args):
    for fn in (noesis.transformBitsArray, noesis.transformBitsInverseArray):
        with pytest.raises(RuntimeError, match=r"^Bad data\.$"):
            fn(*args)


# --- interpolation ---

def test_const_lerp():
    # step towards b by at most `frac`
    assert noesis.constLerp(0.0, 10.0, 3.0) == 3.0
    assert noesis.constLerp(10.0, 0.0, 3.0) == 7.0
    assert noesis.constLerp(0.0, 2.0, 3.0) == 2.0
    assert noesis.constLerp(2.0, 0.0, 3.0) == 0.0
    assert noesis.constLerp(5.0, 5.0, 1.0) == 5.0


def test_lin_lerp():
    r = noesis.linLerp(2.0, 6.0, 0.25)
    assert type(r) is float and r == 3.0
    assert noesis.linLerp(2.0, 6.0, 2.0) == 10.0


def test_bilin_lerp():
    assert noesis.bilinLerp(0.0, 1.0, 2.0, 3.0, 0.5, 0.5) == 1.5
    assert noesis.bilinLerp(0.0, 1.0, 2.0, 3.0, 0.0, 0.0) == 0.0
    assert noesis.bilinLerp(0.0, 1.0, 2.0, 3.0, 1.0, 0.0) == 1.0
    assert noesis.bilinLerp(0.0, 1.0, 2.0, 3.0, 0.0, 1.0) == 2.0
    assert noesis.bilinLerp(0.0, 1.0, 2.0, 3.0, 1.0, 1.0) == 3.0


def test_tri_lerp():
    # Math_TriLerp: ((1-f2)*y + z*f2)*(1-f3) + ((1-f1)*x + y*f1)*f3
    assert noesis.triLerp(1.0, 2.0, 3.0, 0.0, 0.0, 0.0) == 2.0
    assert noesis.triLerp(1.0, 2.0, 3.0, 0.0, 1.0, 0.0) == 3.0
    assert noesis.triLerp(1.0, 2.0, 3.0, 0.0, 0.0, 1.0) == 1.0
    assert noesis.triLerp(1.0, 2.0, 3.0, 1.0, 0.0, 1.0) == 2.0
    assert noesis.triLerp(1.0, 2.0, 3.0, 0.5, 0.5, 0.5) == 2.0


def test_cubic_lerp():
    assert noesis.cubicLerp(0.0, 1.0, 2.0, 3.0, 0.0) == 1.0
    assert noesis.cubicLerp(0.0, 1.0, 2.0, 3.0, 1.0) == 2.0
    assert noesis.cubicLerp(0.0, 1.0, 2.0, 3.0, 0.5) == 1.5
    assert noesis.cubicLerp(5.0, 5.0, 5.0, 5.0, 0.3) == f32(5.0)


def test_hermite_lerp():
    assert noesis.hermiteLerp(0.0, 1.0, 2.0, 3.0, 0.0, 0.0, 0.0) == 1.0
    assert noesis.hermiteLerp(0.0, 1.0, 2.0, 3.0, 1.0, 0.0, 0.0) == 2.0
    assert noesis.hermiteLerp(0.0, 1.0, 2.0, 3.0, 0.5, 0.0, 0.0) == 1.5
    # tension 1 zeroes the tangents: smoothstep between y1 and y2
    assert noesis.hermiteLerp(0.0, 0.0, 1.0, 9.0, 0.5, 1.0, 0.0) == 0.5
    assert noesis.hermiteLerp(0.0, 0.0, 1.0, 9.0, 0.25, 1.0, 0.0) == 0.15625


# --- beziers and planes ---

LINE = [NoeVec3((0.0, 0.0, 0.0)), NoeVec3((1.0, 0.0, 0.0)), NoeVec3((2.0, 0.0, 0.0)), NoeVec3((3.0, 0.0, 0.0))]


def test_bezier3d():
    r = noesis.bezier3D([NoeVec3((0.0, 0.0, 0.0)), NoeVec3((2.0, 0.0, 0.0)), NoeVec3((4.0, 4.0, 0.0))], 0.5)
    assert type(r) is NoeVec3 and r == NoeVec3((2.0, 1.0, 0.0))
    assert noesis.bezier3D([(0, 0, 0), (2, 0, 0), (4, 4, 0)], 0.0) == NoeVec3((0.0, 0.0, 0.0))
    assert noesis.bezier3D(LINE, 0.75) == NoeVec3((2.25, 0.0, 0.0))
    # Math_Bezier3D divides pow(1 - t, n) by (1 - t) per point: 0/0 at t == 1
    assert all(math.isnan(x) for x in noesis.bezier3D(LINE, 1.0))
    assert noesis.bezier3D([NoeVec3((1.0, 2.0, 3.0))], 0.5) == NoeVec3((1.0, 2.0, 3.0))
    for bad in ([], 5):
        with pytest.raises(RuntimeError, match=r"^Invalid list parameter$"):
            noesis.bezier3D(bad, 0.5)


def test_cubic_bezier3d():
    r = noesis.cubicBezier3D(LINE, 0.25)
    assert type(r) is NoeVec3 and r == NoeVec3((0.75, 0.0, 0.0))
    pts = [NoeVec3((0.0, 0.0, 0.0)), NoeVec3((0.0, 1.0, 0.0)), NoeVec3((1.0, 1.0, 0.0)), NoeVec3((1.0, 0.0, 0.0))]
    assert noesis.cubicBezier3D(pts, 0.5) == NoeVec3((0.5, 0.75, 0.0))
    assert noesis.cubicBezier3D(pts, 0.5) == noesis.bezier3D(pts, 0.5)
    with pytest.raises(RuntimeError, match=r"^Invalid list parameter\. \(4 points required\)$"):
        noesis.cubicBezier3D(LINE[:3], 0.5)


def test_bezier_tangent3d():
    # the derivative, normalized
    r = noesis.bezierTangent3D(LINE, 0.5)
    assert type(r) is NoeVec3 and r == NoeVec3((1.0, 0.0, 0.0))
    pts = [NoeVec3((0.0, 0.0, 0.0)), NoeVec3((0.0, 1.0, 0.0)), NoeVec3((1.0, 1.0, 0.0)), NoeVec3((1.0, 0.0, 0.0))]
    assert noesis.bezierTangent3D(pts, 0.5) == NoeVec3((1.0, 0.0, 0.0))
    assert noesis.bezierTangent3D(pts, 0.0) == NoeVec3((0.0, 1.0, 0.0))
    with pytest.raises(RuntimeError, match=r"^Invalid list parameter\. \(4 points required\)$"):
        noesis.bezierTangent3D(LINE[:3], 0.5)


def test_plane_from_points():
    r = noesis.planeFromPoints(NoeVec3((0.0, 0.0, 1.0)), NoeVec3((1.0, 0.0, 1.0)), NoeVec3((0.0, 1.0, 1.0)))
    assert type(r) is NoeVec4 and r == NoeVec4((0.0, 0.0, 1.0, -1.0))
    # reversed winding flips the plane
    assert noesis.planeFromPoints((0, 0, 1), (0, 1, 1), (1, 0, 1)) == NoeVec4((0.0, 0.0, -1.0, 1.0))
    r = noesis.planeFromPoints((2, 0, 0), (2, 5, 0), (2, 0, 5))
    assert r == NoeVec4((1.0, 0.0, 0.0, -2.0))
    with pytest.raises(RuntimeError, match=r"^Did not pass valid vector$"):
        noesis.planeFromPoints(1, 2, 3)


# --- lerpSamples ---

def test_lerp_samples():
    r = noesis.lerpSamples(((0, 0.0), (4, 8.0)), 5)
    assert type(r) is list and r == [0.0, 2.0, 4.0, 6.0, 8.0]
    # held before the first and after the last sample; pairs are sorted by time
    assert noesis.lerpSamples([[3, 6.0], [1, 2.0]], 5) == [2.0, 2.0, 4.0, 6.0, 6.0]
    assert noesis.lerpSamples([(0, 1.0)], 3) == [1.0, 1.0, 1.0]
    assert noesis.lerpSamples([(0, 1.0), (2, 3.0)], 0) == []
    assert noesis.lerpSamples([(0.5, 0.0), (1.5, 1.0)], 3) == [0.0, 0.5, 1.0]


def test_lerp_samples_errors():
    assert noesis.lerpSamples([], 3) is None
    with pytest.raises(RuntimeError, match=r"^Type is not a list$"):
        noesis.lerpSamples(None, 3)
    with pytest.raises(RuntimeError, match=r"^time-value pair is not a list object$"):
        noesis.lerpSamples([1], 3)
    with pytest.raises(RuntimeError, match=r"^time-value pair does not have 2 objects$"):
        noesis.lerpSamples([(1, 2, 3)], 3)


# --- nybbleSwap / log2 ---

def test_nybble_swap():
    r = noesis.nybbleSwap(b"\x12\xab\x00")
    assert type(r) is bytes and r == b"\x21\xba\x00"
    assert noesis.nybbleSwap(bytearray(b"\xf0")) == b"\x0f"
    assert noesis.nybbleSwap(b"") == b""
    for bad in ("ab", memoryview(b"ab"), 5):
        with pytest.raises(RuntimeError, match=r"^Bad argument\.$"):
            noesis.nybbleSwap(bad)


def test_log2():
    # Math_Log2D: log(x) * (1 / log(2)) in double precision
    for v in (1, 2, 8, 9, 0.5, 1000.0):
        r = noesis.log2(v)
        assert type(r) is float and r == math.log(v) * (1.0 / math.log(2.0))
    assert noesis.log2(0) == -math.inf
    assert math.isnan(noesis.log2(-1.0))


# --- PyArg "H"/"I"/"K" arguments mask instead of range checking ---

def test_get_float16_masks_its_argument():
    # "H" converts without overflow checking
    assert noesis.getFloat16(0x13c00) == 1.0
    assert math.isnan(noesis.getFloat16(-1))  # 0xffff
    with pytest.raises(TypeError):
        noesis.getFloat16(1.0)


def test_signed_bits_zero_count():
    # bits == 0 gives the shift count 31 too
    assert noesis.signedBits(0x80000000, 0) == -2**31


def test_signed_bits_masks_its_arguments():
    assert noesis.signedBits(-1, 8) == -257  # 0xffff...ff: (v ^ 0x80) - 0x80
    assert noesis.signedBits(0xff, 8 + 2**64) == -1


def test_count_bits_masks_its_argument():
    assert noesis.countBits(-1) == 32  # "I" masks
    assert noesis.countBits(0x1ffffffff) == 32


# --- Beckmann / Blinn-Phong roughness ---

def test_beckmann_to_blinn_phong():
    # 2 / m^2 - 2, through a float
    assert rapi.beckmannToBlinnPhong(1.0) == 0.0
    assert rapi.beckmannToBlinnPhong(0.5) == 6.0
    assert rapi.beckmannToBlinnPhong(0.1) == struct.unpack("f", struct.pack("f", 2 / 0.1 ** 2 - 2))[0]


def test_blinn_phong_to_beckmann():
    # sqrt(2 / (|n| + 2)), one minus that for negative exponents, through a float
    assert rapi.blinnPhongToBeckmann(0.0) == 1.0
    assert rapi.blinnPhongToBeckmann(6.0) == 0.5
    assert rapi.blinnPhongToBeckmann(-6.0) == 0.5
    assert rapi.blinnPhongToBeckmann(-2.0) == struct.unpack("f", struct.pack("f", 1 - 0.5 ** 0.5))[0]
    for m in (0.25, 0.5, 0.75):
        assert abs(rapi.blinnPhongToBeckmann(rapi.beckmannToBlinnPhong(m)) - m) < 1e-6
