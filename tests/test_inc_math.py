"""inc_noesis math types: NoeVec3, NoeVec4, NoeAngles, NoeMat43, NoeMat44, NoeQuat3, NoeQuat.

Every operator and method, plus the noesis math wrappers they call that tests/test_noetests.py
does not cover (lerps, slerps, rotate, translate, swapHandedness, transform*, fromBytes, ...).
Exact values where the result is exact in 32-bit float; a small tolerance otherwise.
"""
import math
import struct

import pytest

import noesis
from inc_noesis import (NOE_BIGENDIAN, NoeAngles, NoeMat43, NoeMat44, NoeQuat, NoeQuat3, NoeVec3, NoeVec4,
                        identityMat43Tuple, identityMat44Tuple)


def flat(v):
    if hasattr(v, "getStorage"):
        v = v.getStorage()
    if isinstance(v, (list, tuple)):
        return [x for item in v for x in flat(item)]
    return [v]


def close(a, b, tol=1e-6):
    fa, fb = flat(a), flat(b)
    return len(fa) == len(fb) and all(abs(x - y) <= tol for x, y in zip(fa, fb))


def mat43(*rows):
    return NoeMat43([NoeVec3(r) for r in rows])


def mat44(*rows):
    return NoeMat44([NoeVec4(r) for r in rows])


S = math.sqrt(0.5)
ROT_Z90 = NoeQuat((0.0, 0.0, S, S))
TRS = mat43((1, 0, 0), (0, 1, 0), (0, 0, 1), (5, 6, 7))


# --- NoeVec3 ---

def test_vec3_container():
    v = NoeVec3()
    assert v.getStorage() == (0.0, 0.0, 0.0) and len(v) == 3
    v = NoeVec3((1.0, 2.0, 3.0))
    assert v[1] == 2.0 and repr(v) == "(1.0, 2.0, 3.0)"
    v[0] = 9.0  # a tuple is converted to a list on assignment
    assert v.getStorage() == [9.0, 2.0, 3.0]
    lst = [1.0, 2.0, 3.0]
    assert NoeVec3(lst).getStorage() is lst


def test_vec3_compare():
    a = NoeVec3((1.0, 2.0, 3.0))
    assert a == NoeVec3([1, 2, 3]) and a.binaryCompare(NoeVec3([1, 2, 3]))
    assert a != NoeVec3((1.0, 2.0, 4.0))
    assert not (a != NoeVec3((1.0, 2.0, 3.0)))


def test_vec3_arithmetic():
    a, b = NoeVec3((1.0, 2.0, 3.0)), NoeVec3((4.0, 6.0, 8.0))
    for r, e in ((a + b, (5, 8, 11)), (b - a, (3, 4, 5)), (a * b, (4, 12, 24)), (b / a, (4, 3, 8 / 3)),
                 (a + [1, 1, 1], (2, 3, 4)), (a - (1, 1, 1), (0, 1, 2)), (a * [2, 2, 2], (2, 4, 6)),
                 (b.__div__(a), (4, 3, 8 / 3))):
        assert type(r) is NoeVec3 and type(r.getStorage()) is tuple
        assert close(r, e)
    assert (b / a)[2] == struct.unpack("f", struct.pack("f", 8 / 3))[0]  # 32-bit float division


def test_vec3_scalar_arithmetic_is_python():
    a = NoeVec3((1.0, 2.0, 3.0))
    for r, e in ((a + 1, [2.0, 3.0, 4.0]), (a - 1, [0.0, 1.0, 2.0]), (a * 2, [2.0, 4.0, 6.0]),
                 (a / 2, [0.5, 1.0, 1.5]), (a.__div__(4), [0.25, 0.5, 0.75]), (-a, [-1.0, -2.0, -3.0])):
        assert type(r) is NoeVec3 and r.getStorage() == e
    assert (a / 3).getStorage()[0] == 1.0 / 3.0  # double precision, not float


def test_vec3_div_by_zero_component():
    r = NoeVec3((1.0, -1.0, 0.0)) / NoeVec3((0.0, 0.0, 1.0))
    assert r[0] == math.inf and r[1] == -math.inf and r[2] == 0.0


def test_vec3_mul_by_matrix_and_quat():
    v = NoeVec3((1.0, 2.0, 3.0))
    assert close(v * TRS, (6, 8, 10))
    r = NoeVec3((1.0, 0.0, 0.0)) * ROT_Z90
    assert type(r) is NoeVec3 and close(r, ROT_Z90.transformPoint(NoeVec3((1.0, 0.0, 0.0))))


def test_vec3_methods():
    a, b = NoeVec3((1.0, 2.0, 3.0)), NoeVec3((4.0, 5.0, 6.0))
    d = a.dot(b)
    assert type(d) is float and d == 32.0
    assert a.cross(b) == NoeVec3((-3.0, 6.0, -3.0))
    assert NoeVec3((3.0, 4.0, 0.0)).length() == 5.0
    assert a.lengthSq() == 14.0
    n = NoeVec3((0.0, 0.0, 2.0)).normalize()
    assert type(n) is NoeVec3 and n == NoeVec3((0.0, 0.0, 1.0))
    assert NoeVec3().normalize() == NoeVec3()  # zero stays zero
    assert a.lerp(b, 0.5) == NoeVec3((2.5, 3.5, 4.5))
    assert a.lerp(b, 0.0) == a and a.lerp(b, 1.0) == b
    assert a.lerp(b, 2.0) == NoeVec3((7.0, 8.0, 9.0))


def test_vec3_conversions():
    a = NoeVec3((1.0, 2.0, 3.0))
    v4 = a.toVec4()
    assert type(v4) is NoeVec4 and v4 == NoeVec4((1.0, 2.0, 3.0, 0.0))
    ad = a.toAnglesDirect()
    assert type(ad) is NoeAngles and ad.getStorage() == [1.0, 2.0, 3.0]
    ang = NoeVec3((0.0, 1.0, 0.0)).toAngles()
    assert type(ang) is NoeAngles and close(ang, (0.0, 90.0, 0.0), 1e-4)
    assert close(NoeVec3((0.0, 0.0, 1.0)).toAngles(), (-90.0, 0.0, 0.0), 1e-4)
    m = NoeVec3((1.0, 0.0, 0.0)).toMat43()
    assert type(m) is NoeMat43 and close(m, identityMat43Tuple)
    # the first row is the vector itself (not normalized), the others are perpendicular to it
    m = NoeVec3((0.0, 2.0, 0.0)).toMat43()
    assert close(m[0], (0.0, 2.0, 0.0)) and close(m[3], (0.0, 0.0, 0.0))
    assert abs(m[0].dot(m[1])) < 1e-6 and abs(m[0].dot(m[2])) < 1e-6


def test_vec3_bytes():
    a = NoeVec3((1.0, 2.0, 3.0))
    b = a.toBytes()
    assert type(b) is bytearray and b == struct.pack("<3f", 1.0, 2.0, 3.0)
    r = NoeVec3.fromBytes(b)
    assert type(r) is NoeVec3 and r == a
    assert NoeVec3.fromBytes(struct.pack(">3f", 1.0, 2.0, 3.0), NOE_BIGENDIAN) == a
    assert NoeVec3.fromBytes(bytes(b) + b"extra") == a  # extra bytes are ignored
    assert noesis.vec3FromBytes(bytearray(b), 0) == a


# --- NoeVec4 ---

def test_vec4_container():
    v = NoeVec4()
    assert v.getStorage() == (0.0, 0.0, 0.0, 0.0) and len(v) == 4
    v = NoeVec4((1.0, 2.0, 3.0, 4.0))
    assert v[3] == 4.0 and repr(v) == "(1.0, 2.0, 3.0, 4.0)"
    v[3] = 5.0
    assert v.getStorage() == [1.0, 2.0, 3.0, 5.0]
    assert v == NoeVec4([1, 2, 3, 5]) and v != NoeVec4([1, 2, 3, 4])
    assert v.binaryCompare(NoeVec4([1, 2, 3, 5]))


def test_vec4_arithmetic():
    a, b = NoeVec4((1.0, 2.0, 4.0, 8.0)), NoeVec4((2.0, 2.0, 2.0, 2.0))
    for r, e in ((a + b, (3, 4, 6, 10)), (a - b, (-1, 0, 2, 6)), (a * b, (2, 4, 8, 16)), (a / b, (0.5, 1, 2, 4)),
                 (a.__div__(b), (0.5, 1, 2, 4)), (a + [1, 1, 1, 1], (2, 3, 5, 9))):
        assert type(r) is NoeVec4 and close(r, e)
    for r, e in ((a + 1, [2.0, 3.0, 5.0, 9.0]), (a - 1, [0.0, 1.0, 3.0, 7.0]), (a * 2, [2.0, 4.0, 8.0, 16.0]),
                 (a / 2, [0.5, 1.0, 2.0, 4.0]), (a.__div__(2), [0.5, 1.0, 2.0, 4.0]), (-a, [-1.0, -2.0, -4.0, -8.0])):
        assert type(r) is NoeVec4 and r.getStorage() == e


def test_vec4_mul_by_matrices():
    v = NoeVec4((1.0, 2.0, 3.0, 1.0))
    r = v * TRS
    assert type(r) is NoeVec4 and close(r, (6, 8, 10, 1))
    r = v * NoeMat44().translate(NoeVec3((5.0, 6.0, 7.0)))
    assert type(r) is NoeVec4 and close(r, (6, 8, 10, 1))


def test_vec4_methods():
    a, b = NoeVec4((1.0, 2.0, 3.0, 4.0)), NoeVec4((5.0, 6.0, 7.0, 8.0))
    assert a.dot(b) == 70.0
    assert NoeVec4((1.0, 1.0, 1.0, 1.0)).length() == 2.0
    assert a.lengthSq() == 30.0
    n = NoeVec4((0.0, 0.0, 0.0, 3.0)).normalize()
    assert type(n) is NoeVec4 and n == NoeVec4((0.0, 0.0, 0.0, 1.0))
    assert a.lerp(b, 0.25) == NoeVec4((2.0, 3.0, 4.0, 5.0))
    v3 = a.toVec3()
    assert type(v3) is NoeVec3 and v3 == NoeVec3((1.0, 2.0, 3.0))


def test_vec4_bytes():
    a = NoeVec4((1.0, 2.0, 3.0, 4.0))
    b = a.toBytes()
    assert type(b) is bytearray and b == struct.pack("<4f", 1.0, 2.0, 3.0, 4.0)
    r = NoeVec4.fromBytes(b)
    assert type(r) is NoeVec4 and r == a
    assert NoeVec4.fromBytes(struct.pack(">4f", 1.0, 2.0, 3.0, 4.0), NOE_BIGENDIAN) == a


# --- NoeAngles ---

def test_angles_container():
    a = NoeAngles()
    assert a.getStorage() == (0.0, 0.0, 0.0) and len(a) == 3
    a = NoeAngles((10.0, 20.0, 30.0))
    assert a[2] == 30.0 and repr(a) == "(10.0, 20.0, 30.0)"
    a[0] = 1.0
    assert a.getStorage() == [1.0, 20.0, 30.0]
    assert a == NoeAngles([1, 20, 30]) and a != NoeAngles([1, 20, 31])
    assert a.binaryCompare(NoeAngles([1, 20, 30]))


def test_angles_arithmetic_returns_angles():
    a, b = NoeAngles((10.0, 20.0, 30.0)), NoeAngles((1.0, 2.0, 3.0))
    for r, e in ((a + b, (11, 22, 33)), (a - b, (9, 18, 27)), (a * b, (10, 40, 90)), (a / b, (10, 10, 10)),
                 (a.__div__(b), (10, 10, 10)), (a + NoeVec3((1.0, 1.0, 1.0)), (11, 21, 31)), (a - [1, 1, 1], (9, 19, 29))):
        assert type(r) is NoeAngles and close(r, e)
    for r, e in ((a + 1, [11.0, 21.0, 31.0]), (a - 1, [9.0, 19.0, 29.0]), (a * 2, [20.0, 40.0, 60.0]),
                 (a / 2, [5.0, 10.0, 15.0]), (a.__div__(2), [5.0, 10.0, 15.0]), (-a, [-10.0, -20.0, -30.0])):
        assert type(r) is NoeAngles and r.getStorage() == e


def test_angles_mod_and_normalize():
    r = NoeAngles((370.0, -10.0, 725.0)).angleMod(360.0)
    assert type(r) is NoeAngles and r == NoeAngles((10.0, -10.0, 5.0))  # C fmod keeps the sign
    assert NoeAngles((90.0, 200.0, -200.0)).angleMod(180.0) == NoeAngles((90.0, 20.0, -20.0))
    assert NoeAngles((370.0, -10.0, 180.0)).normalize360() == NoeAngles((10.0, 350.0, 180.0))
    assert NoeAngles((190.0, -190.0, 90.0)).normalize180() == NoeAngles((-170.0, 170.0, 90.0))


def test_angles_alerp():
    # Math_BlendAngleLinear: step `degrees` towards the target along the shorter way, mod 360
    a = NoeAngles((10.0, 350.0, -30.0))
    r = a.alerp(NoeAngles((20.0, 10.0, 0.0)), 5.0)
    assert type(r) is NoeAngles and r == NoeAngles((15.0, 355.0, 335.0))
    assert a.alerp(NoeAngles((12.0, 340.0, 0.0)), 100.0) == NoeAngles((12.0, 340.0, 0.0))
    assert NoeAngles((10.0, 0.0, 0.0)).alerp(NoeAngles((10.0, 0.0, 0.0)), 5.0) == NoeAngles((10.0, 0.0, 0.0))


def test_angles_lerp_and_vectors():
    a, b = NoeAngles((0.0, 0.0, 0.0)), NoeAngles((10.0, 20.0, 30.0))
    r = a.lerp(b, 0.5)
    assert type(r) is NoeAngles and r == NoeAngles((5.0, 10.0, 15.0))
    m = NoeAngles().angleVectors()
    assert type(m) is NoeMat43
    fwd = NoeAngles((0.0, 90.0, 0.0)).toVec3()
    assert type(fwd) is NoeVec3 and close(fwd, (0.0, 1.0, 0.0))
    assert close(NoeAngles((0.0, 90.0, 0.0)).angleVectors()[0], fwd)


def test_angles_to_matrices_and_quat():
    for m in (NoeAngles().toMat43(), NoeAngles().toMat43_XYZ(), NoeAngles().toMat43_XYZ(0),
              NoeAngles().toMat43_ArbConv()):
        assert type(m) is NoeMat43 and close(m, identityMat43Tuple)
    q = NoeAngles().toQuat()
    assert type(q) is NoeQuat and close(q, (0, 0, 0, 1))
    # a single yaw
    a = NoeAngles((0.0, 90.0, 0.0))
    assert close(a.toQuat().toMat43(), a.toMat43(), 1e-5)


def test_angles_to_mat43_arbconv():
    # rotates about (2, 1, 0) with orientations (1, -1, 1) by default
    a = NoeAngles((10.0, 20.0, 30.0))
    expected = NoeMat43().rotate(30.0, NoeVec3((0.0, 0.0, 1.0))).rotate(-20.0, NoeVec3((0.0, 1.0, 0.0))) \
        .rotate(10.0, NoeVec3((1.0, 0.0, 0.0)))
    assert close(a.toMat43_ArbConv(), NoeMat43().rotate(a[2], (0, 0, 1)).rotate(a[1], (0, -1, 0))
                 .rotate(a[0], (1, 0, 0)), 1e-6)
    assert close(a.toMat43_ArbConv((0, 1, 2), (1.0, 1.0, 1.0)), NoeMat43().rotate(10.0, (1, 0, 0))
                 .rotate(20.0, (0, 1, 0)).rotate(30.0, (0, 0, 1)), 1e-6)
    assert type(expected) is NoeMat43


def test_angles_unit_conversions():
    a = NoeAngles((180.0, 90.0, 0.0))
    r = a.toRadians()
    assert type(r) is NoeAngles and r.getStorage() == [180.0 * noesis.g_flDegToRad, 90.0 * noesis.g_flDegToRad, 0.0]
    d = r.toDegrees()
    assert type(d) is NoeAngles and close(d, a, 1e-4)
    v = a.toVec3Direct()
    assert type(v) is NoeVec3 and v.getStorage() == [180.0, 90.0, 0.0]


def test_angles_bytes():
    a = NoeAngles((1.0, 2.0, 3.0))
    b = a.toBytes()
    assert type(b) is bytearray and b == struct.pack("<3f", 1.0, 2.0, 3.0)
    r = NoeAngles.fromBytes(b)
    assert type(r) is NoeAngles and r == a
    assert NoeAngles.fromBytes(struct.pack(">3f", 1.0, 2.0, 3.0), NOE_BIGENDIAN) == a


# --- NoeMat43 ---

def test_mat43_container():
    m = NoeMat43()
    assert m == NoeMat43(identityMat43Tuple) and len(m) == 4
    assert m.getStorage() is not identityMat43Tuple  # the default is deep-copied
    m[3][0] = 5.0
    assert identityMat43Tuple[3] == NoeVec3((0.0, 0.0, 0.0))
    m[3] = NoeVec3((1.0, 2.0, 3.0))
    assert type(m.getStorage()) is list and m[3] == NoeVec3((1.0, 2.0, 3.0))
    assert repr(NoeMat43()) == repr(identityMat43Tuple)
    assert m != NoeMat43() and m.binaryCompare(m)


def test_mat43_arithmetic():
    a = TRS
    r = a + a
    assert type(r) is NoeMat43 and close(r, ((2, 0, 0), (0, 2, 0), (0, 0, 2), (10, 12, 14)))
    r = a - NoeMat43()
    assert type(r) is NoeMat43 and close(r, ((0, 0, 0), (0, 0, 0), (0, 0, 0), (5, 6, 7)))
    r = a * 2
    assert type(r) is NoeMat43 and close(r, ((2, 0, 0), (0, 2, 0), (0, 0, 2), (10, 12, 14)))
    assert type(r[0]) is NoeVec3
    r = -a
    assert type(r) is NoeMat43 and close(r, ((-1, 0, 0), (0, -1, 0), (0, 0, -1), (-5, -6, -7)))


def test_mat43_multiply():
    # row vectors: (p * a) * b == p * (a * b)
    a = NoeMat43().rotate(30.0, (0, 0, 1)).translate((1, 2, 3))
    b = NoeMat43().rotate(45.0, (1, 0, 0)).translate((-4, 5, 6))
    p = NoeVec3((0.5, -1.0, 2.0))
    ab = a * b
    assert type(ab) is NoeMat43
    assert close((p * a) * b, p * ab, 1e-5)
    assert close(a * NoeMat43(), a)
    assert close(a * [[1, 0, 0], [0, 1, 0], [0, 0, 1], [0, 0, 0]], a)


def test_mat43_transforms():
    m = mat43((0, 1, 0), (-1, 0, 0), (0, 0, 1), (5, 6, 7))
    p = NoeVec3((1.0, 2.0, 3.0))
    # Math_TransformPointByMatrix: out[i] = dot(m[i], p) + m[3][i]
    r = m.transformPoint(p)
    assert type(r) is NoeVec3 and r == NoeVec3((7.0, 5.0, 10.0))
    assert m * p == r
    assert m.transformPoint([1.0, 2.0, 3.0]) == r
    r = m.transformNormal(p)
    assert type(r) is NoeVec3 and r == NoeVec3((2.0, -1.0, 3.0))
    r = m.transformVec4(NoeVec4((1.0, 2.0, 3.0, 1.0)))
    assert type(r) is NoeVec4 and r == NoeVec4((7.0, 5.0, 10.0, 1.0))
    assert m.transformVec4(NoeVec4((1.0, 2.0, 3.0, 0.0))) == NoeVec4((2.0, -1.0, 3.0, 0.0))
    assert m * NoeVec4((1.0, 2.0, 3.0, 0.0)) == NoeVec4((2.0, -1.0, 3.0, 0.0))


def test_mat43_transpose_inverse():
    m = NoeMat43().rotate(30.0, (0, 0, 1)).translate((1, 2, 3))
    inv = m.inverse()
    assert type(inv) is NoeMat43
    assert close(m * inv, identityMat43Tuple, 1e-6)
    p = NoeVec3((3.0, -2.0, 1.0))
    assert close(inv.transformPoint(m.transformPoint(p)), p, 1e-5)
    t = mat43((1, 2, 3), (4, 5, 6), (7, 8, 9), (10, 11, 12)).transpose()
    assert type(t) is NoeMat43 and t == mat43((1, 4, 7), (2, 5, 8), (3, 6, 9), (10, 11, 12))  # keeps the translation


def test_mat43_orthogonalize_and_skew():
    m = mat43((1, 0, 0), (0.1, 1, 0), (0, 0, 1), (1, 2, 3))
    assert m.isSkewed() != 0
    assert NoeMat43().isSkewed() == 0
    o = m.orthogonalize()
    assert type(o) is NoeMat43 and o.isSkewed() == 0
    assert close(o[3], (1, 2, 3))
    for i in range(3):
        assert abs(o[i].length() - 1.0) < 1e-6


def test_mat43_rotate():
    r = NoeMat43().rotate(90.0, NoeVec3((0.0, 0.0, 1.0)))
    assert type(r) is NoeMat43
    assert close(r, ((0, -1, 0), (1, 0, 0), (0, 0, 1), (0, 0, 0)), 1e-6)
    t = NoeMat43().rotate(90.0, (0, 0, 1), 1)  # transposed rotation
    assert close(t, r.transpose(), 1e-6)
    assert close(NoeMat43().rotate(90.0, (0, 0, -1)), t, 1e-6)
    back = r.rotate(-90.0, (0, 0, 1))
    assert close(back, identityMat43Tuple, 1e-6)
    # the translation row is left alone
    m = NoeMat43().translate((1, 0, 0)).rotate(90.0, (0, 0, 1))
    assert m[3] == NoeVec3((1.0, 0.0, 0.0))


def test_mat43_translate():
    m = NoeMat43().translate(NoeVec3((1.0, 2.0, 3.0)))
    assert type(m) is NoeMat43 and m == mat43((1, 0, 0), (0, 1, 0), (0, 0, 1), (1, 2, 3))
    m2 = m.translate([1.0, 1.0, 1.0])
    assert m2[3] == NoeVec3((2.0, 3.0, 4.0))
    # the translation is transformed by the matrix's rotation
    r = NoeMat43().rotate(90.0, (0, 0, 1))
    assert close(r.translate((1, 2, 3))[3], r.transformNormal(NoeVec3((1.0, 2.0, 3.0))), 1e-6)


def test_mat43_lerp_slerp():
    a, b = NoeMat43(), NoeMat43() * 3
    r = a.lerp(b, 0.5)
    assert type(r) is NoeMat43 and close(r, NoeMat43() * 2)
    rot = NoeMat43().rotate(90.0, (0, 0, 1)).translate((2, 4, 6))
    s = NoeMat43().slerp(rot, 0.5)
    assert type(s) is NoeMat43
    assert close(s[:3], NoeMat43().rotate(45.0, (0, 0, 1))[:3], 1e-6)
    assert close(s[3], rot[3] * 0.5, 1e-6)  # the translation is lerped
    assert close(NoeMat43().slerp(rot, 0.0), identityMat43Tuple, 1e-6)
    assert close(NoeMat43().slerp(rot, 1.0), rot, 1e-6)


def test_mat43_swap_handedness():
    m = mat43((1, 2, 3), (4, 5, 6), (7, 8, 9), (10, 11, 12))
    r = m.swapHandedness()
    assert type(r) is NoeMat43
    assert r == mat43((1, -2, -3), (-4, 5, 6), (-7, 8, 9), (-10, 11, 12))
    assert m.swapHandedness(1) == mat43((1, -2, 3), (-4, 5, -6), (7, -8, 9), (10, -11, 12))
    assert m.swapHandedness(2) == mat43((1, 2, -3), (4, 5, -6), (-7, -8, 9), (10, 11, -12))
    with pytest.raises(RuntimeError, match="^Invalid axis$"):
        m.swapHandedness(3)


def test_mat43_conversions():
    m = NoeMat43().rotate(90.0, (0, 0, 1))
    q = m.toQuat()
    assert type(q) is NoeQuat and close(q.toMat43(), m, 1e-6)
    a = m.toAngles()
    assert type(a) is NoeAngles and close(a.toMat43(), m, 1e-5)
    m44 = TRS.toMat44()
    assert type(m44) is NoeMat44
    assert m44 == mat44((1, 0, 0, 0), (0, 1, 0, 0), (0, 0, 1, 0), (5, 6, 7, 1))
    assert m44.toMat43() == TRS
    # the 3x3 part is transposed (rows and columns swapped)
    r = NoeMat43().rotate(90.0, (0, 0, 1))
    assert r.toMat44().toMat43() == r
    assert close(r.toMat44()[0][:3], r.transpose()[0], 0)


def test_mat43_bytes():
    m = mat43((1, 2, 3), (4, 5, 6), (7, 8, 9), (10, 11, 12))
    b = m.toBytes()
    assert type(b) is bytearray and b == struct.pack("<12f", *range(1, 13))
    r = NoeMat43.fromBytes(b)
    assert type(r) is NoeMat43 and r == m and type(r[0]) is NoeVec3
    assert NoeMat43.fromBytes(struct.pack(">12f", *range(1, 13)), NOE_BIGENDIAN) == m


# --- NoeMat44 ---

def test_mat44_container():
    m = NoeMat44()
    assert m == NoeMat44(identityMat44Tuple) and len(m) == 4
    m[0][1] = 5.0
    assert identityMat44Tuple[0] == NoeVec4((1.0, 0.0, 0.0, 0.0))
    m[1] = NoeVec4((1.0, 2.0, 3.0, 4.0))
    assert type(m.getStorage()) is list and m[1] == NoeVec4((1.0, 2.0, 3.0, 4.0))
    assert repr(NoeMat44()) == repr(identityMat44Tuple)
    assert m != NoeMat44() and m.binaryCompare(m)


def test_mat44_arithmetic():
    a = mat44((1, 2, 3, 4), (5, 6, 7, 8), (9, 10, 11, 12), (13, 14, 15, 16))
    r = a + NoeMat44()
    assert type(r) is NoeMat44 and close(r, ((2, 2, 3, 4), (5, 7, 7, 8), (9, 10, 12, 12), (13, 14, 15, 17)))
    r = a - a
    assert type(r) is NoeMat44 and close(r, [0] * 16)
    r = a * 2
    assert type(r) is NoeMat44 and type(r[0]) is NoeVec4 and close(r, [2 * x for x in range(1, 17)])
    r = -a
    assert type(r) is NoeMat44 and close(r, [-x for x in range(1, 17)])
    p = a * NoeMat44()
    assert type(p) is NoeMat44 and close(p, a)
    assert close(a * [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]], a)


def test_mat44_multiply():
    a = NoeMat44().rotate(30.0, (0, 0, 1)).translate((1, 2, 3))
    b = NoeMat44().rotate(45.0, (1, 0, 0))
    assert close(NoeMat44() * a, a, 1e-6)
    assert close(a * a.inverse(), identityMat44Tuple, 1e-6)
    v = NoeVec4((0.5, -1.0, 2.0, 1.0))
    ab = a * b
    assert close((v * a) * b, v * ab, 1e-5)


def test_mat44_methods():
    m = NoeMat44().translate(NoeVec3((1.0, 2.0, 3.0)))
    assert type(m) is NoeMat44 and m == mat44((1, 0, 0, 0), (0, 1, 0, 0), (0, 0, 1, 0), (1, 2, 3, 1))
    v = m.transformVec4(NoeVec4((1.0, 1.0, 1.0, 1.0)))
    assert type(v) is NoeVec4 and v == NoeVec4((2.0, 3.0, 4.0, 1.0))
    assert m * NoeVec4((1.0, 1.0, 1.0, 0.0)) == NoeVec4((1.0, 1.0, 1.0, 0.0))
    t = mat44((1, 2, 3, 4), (5, 6, 7, 8), (9, 10, 11, 12), (13, 14, 15, 16)).transpose()
    assert type(t) is NoeMat44 and t == mat44((1, 5, 9, 13), (2, 6, 10, 14), (3, 7, 11, 15), (4, 8, 12, 16))
    g = mat44((2, 0, 0, 0), (0, 4, 0, 0), (0, 0, 8, 0), (1, 2, 3, 1))
    inv = g.inverse()
    assert type(inv) is NoeMat44 and close(g * inv, identityMat44Tuple, 1e-6)
    r = NoeMat44().rotate(90.0, NoeVec3((0.0, 0.0, 1.0)))
    assert type(r) is NoeMat44 and close(r, ((0, 1, 0, 0), (-1, 0, 0, 0), (0, 0, 1, 0), (0, 0, 0, 1)), 1e-6)
    assert close(r.toMat43(), NoeMat43().rotate(90.0, (0, 0, 1)), 1e-6)


def test_mat44_swap_handedness():
    m = mat44((1, 2, 3, 4), (5, 6, 7, 8), (9, 10, 11, 12), (13, 14, 15, 16))
    r = m.swapHandedness()
    assert type(r) is NoeMat44
    assert r == mat44((1, -2, -3, -4), (-5, 6, 7, 8), (-9, 10, 11, 12), (-13, 14, 15, 16))
    assert m.swapHandedness(2) == mat44((1, 2, -3, 4), (5, 6, -7, 8), (-9, -10, 11, -12), (13, 14, -15, 16))
    with pytest.raises(RuntimeError, match="^Invalid axis$"):
        m.swapHandedness(3)


def test_mat44_bytes():
    m = mat44(*[[4 * r + c for c in range(4)] for r in range(4)])
    b = m.toBytes()
    assert type(b) is bytearray and b == struct.pack("<16f", *range(16))
    r = NoeMat44.fromBytes(b)
    assert type(r) is NoeMat44 and r == m and type(r[0]) is NoeVec4
    assert NoeMat44.fromBytes(struct.pack(">16f", *range(16)), NOE_BIGENDIAN) == m


# --- NoeQuat3 / NoeQuat ---

def test_quat3():
    q3 = NoeQuat3()
    assert q3.getStorage() == (0.0, 0.0, 0.0) and len(q3) == 3
    q3 = NoeQuat3((0.0, 0.0, S))
    assert q3[2] == S and repr(q3) == repr((0.0, 0.0, S))
    q = q3.toQuat()
    assert type(q) is NoeQuat and close(q, ROT_Z90)
    back = ROT_Z90.toQuat3()
    assert type(back) is NoeQuat3 and close(back, (0.0, 0.0, S))
    q3[0] = 0.5
    assert q3.getStorage() == [0.5, 0.0, S]
    assert q3 == NoeQuat3([0.5, 0.0, S]) and q3 != NoeQuat3() and q3.binaryCompare(NoeQuat3([0.5, 0.0, S]))
    b = NoeQuat3((1.0, 2.0, 3.0)).toBytes()
    assert type(b) is bytearray and b == struct.pack("<3f", 1.0, 2.0, 3.0)
    r = NoeQuat3.fromBytes(b)
    assert type(r) is NoeQuat3 and r == NoeQuat3((1.0, 2.0, 3.0))
    assert NoeQuat3.fromBytes(struct.pack(">3f", 1.0, 2.0, 3.0), NOE_BIGENDIAN) == NoeQuat3((1.0, 2.0, 3.0))


def test_quat_container():
    q = NoeQuat()
    assert q.getStorage() == (0.0, 0.0, 0.0, 1.0) and len(q) == 4
    assert q[3] == 1.0 and repr(q) == "(0.0, 0.0, 0.0, 1.0)"
    q[0] = 1.0
    assert q.getStorage() == [1.0, 0.0, 0.0, 1.0]
    assert q == NoeQuat([1, 0, 0, 1]) and q != NoeQuat() and q.binaryCompare(NoeQuat([1, 0, 0, 1]))


def test_quat_arithmetic():
    a, b = NoeQuat((1.0, 2.0, 3.0, 4.0)), NoeQuat((0.5, 0.5, 0.5, 0.5))
    for r, e in ((a + b, (1.5, 2.5, 3.5, 4.5)), (a - b, (0.5, 1.5, 2.5, 3.5)),
                 (a + [1, 1, 1, 1], (2, 3, 4, 5)), (a - (1, 1, 1, 1), (0, 1, 2, 3))):
        assert type(r) is NoeQuat and close(r, e)
    # inc_noesis lets a NoeVec4 through, but quatAdd only reads .quat or a bare sequence
    with pytest.raises(RuntimeError, match="^Did not pass valid quaternions$"):
        a + NoeVec4((1.0, 1.0, 1.0, 1.0))
    for r, e in ((a + 1, [2.0, 3.0, 4.0, 5.0]), (a - 1, [0.0, 1.0, 2.0, 3.0]), (a * 2, [2.0, 4.0, 6.0, 8.0]),
                 (-a, [-1.0, -2.0, -3.0, -4.0])):
        assert type(r) is NoeQuat and r.getStorage() == e


def test_quat_multiply_composes_rotations():
    q = ROT_Z90 * ROT_Z90
    assert type(q) is NoeQuat
    assert close(q.toMat43(), NoeMat43().rotate(180.0, (0, 0, 1)), 1e-6)
    assert close(ROT_Z90 * NoeQuat(), ROT_Z90)
    assert close(ROT_Z90 * [0.0, 0.0, 0.0, 1.0], ROT_Z90)
    p = NoeVec3((1.0, 2.0, 3.0))
    a = NoeQuat((S, 0.0, 0.0, S))
    assert close((a * ROT_Z90).transformPoint(p), (a.toMat43() * ROT_Z90.toMat43()).transformNormal(p), 1e-5)


def test_quat_transforms():
    p = NoeVec3((1.0, 2.0, 3.0))
    r = ROT_Z90.transformPoint(p)
    assert type(r) is NoeVec3 and close(r, ROT_Z90.toMat43().transformPoint(p), 1e-6)
    assert close(r, (2.0, -1.0, 3.0), 1e-6)
    n = ROT_Z90.transformNormal(p)
    assert type(n) is NoeVec3 and close(n, r, 1e-6)
    m = ROT_Z90 * p
    assert type(m) is NoeVec3 and close(m, r)


def test_quat_methods():
    q = NoeQuat((1.0, 2.0, 3.0, 4.0))
    t = ROT_Z90.transpose()  # the inverse rotation for a unit quat
    assert type(t) is NoeQuat
    assert close(t.toMat43(), ROT_Z90.toMat43().transpose(), 1e-6)
    assert close(t * ROT_Z90, NoeQuat(), 1e-6)
    ln = NoeQuat((0.0, 0.0, 3.0, 4.0)).length()
    assert type(ln) is float and ln == 5.0
    n = NoeQuat((0.0, 0.0, 3.0, 4.0)).normalize()
    assert type(n) is NoeQuat and close(n, (0.0, 0.0, 0.6, 0.8))
    r = NoeQuat((0.0, 0.0, 0.0, 1.0)).lerp(NoeQuat((0.0, 0.0, 1.0, 0.0)), 0.5)
    assert type(r) is NoeQuat and r == NoeQuat((0.0, 0.0, 0.5, 0.5))  # plain lerp, not normalized
    s = NoeQuat().slerp(NoeQuat((0.0, 0.0, 1.0, 0.0)), 0.5)
    assert type(s) is NoeQuat and close(s, ROT_Z90, 1e-6)
    assert close(NoeQuat().slerp(ROT_Z90, 0.0), NoeQuat())
    assert close(NoeQuat().slerp(ROT_Z90, 1.0), ROT_Z90, 1e-6)


def test_quat_conversions():
    m = ROT_Z90.toMat43()
    assert type(m) is NoeMat43 and close(m, NoeMat43().rotate(90.0, (0, 0, 1)).transpose(), 1e-6)
    assert close(ROT_Z90.toMat43(1), m.transpose(), 1e-6)
    assert close(m.toQuat(), ROT_Z90, 1e-6)
    a = ROT_Z90.toMatAngles()
    assert type(a) is NoeAngles and close(a.toMat43(), m, 1e-5)


def test_quat_bytes():
    q = NoeQuat((1.0, 2.0, 3.0, 4.0))
    b = q.toBytes()
    assert type(b) is bytearray and b == struct.pack("<4f", 1.0, 2.0, 3.0, 4.0)
    r = NoeQuat.fromBytes(b)
    assert type(r) is NoeQuat and r == q
    assert NoeQuat.fromBytes(struct.pack(">4f", 1.0, 2.0, 3.0, 4.0), NOE_BIGENDIAN) == q


# --- wrapper argument errors ---

@pytest.mark.parametrize("fn, nbytes, message", [
    (noesis.vec3FromBytes, 11, "Not enough bytes for vector"),
    (noesis.vec4FromBytes, 15, "Not enough bytes for vector"),
    (noesis.quat3FromBytes, 11, "Not enough bytes for quat"),
    (noesis.quatFromBytes, 15, "Not enough bytes for quat"),
    (noesis.mat43FromBytes, 47, "Not enough bytes for matrix"),
    (noesis.mat44FromBytes, 63, "Not enough bytes for matrix"),
])
def test_from_bytes_errors(fn, nbytes, message):
    with pytest.raises(RuntimeError, match="^%s$" % message):
        fn(bytes(nbytes), 0)
    # only bytes and bytearray are accepted
    for bad in (memoryview(bytes(64)), [0] * 64, "x" * 64):
        with pytest.raises(RuntimeError, match=r"^Invalid bytes/array type specified\.$"):
            fn(bad, 0)


@pytest.mark.parametrize("call, message", [
    (lambda: noesis.vec3Dot(1, NoeVec3()), "Did not pass valid vectors"),
    (lambda: noesis.vec3Len(None), "Did not pass valid vector"),
    (lambda: noesis.vec3Lerp(NoeVec3(), 1, 0.5), "Did not pass valid vector"),
    (lambda: noesis.vec4Lerp(NoeVec4(), 1, 0.5), "Did not pass valid vector"),
    (lambda: noesis.vec4Dot(NoeVec4(), 1), "Did not pass valid vectors"),
    (lambda: noesis.anglesMod(1, 360.0), "Did not pass valid angles"),
    (lambda: noesis.anglesALerp(NoeAngles(), 1, 1.0), "Did not pass valid angles"),
    (lambda: noesis.anglesToMat43_XYZ(1, 1), "Did not pass valid angles"),
    (lambda: noesis.mat43TransformPoint(NoeMat43(), 1), "Did not pass valid matrix/vector"),
    (lambda: noesis.mat43TransformNormal(1, NoeVec3()), "Did not pass valid matrix/vector"),
    (lambda: noesis.mat43TransformVec4(NoeMat43(), NoeVec3()), "Did not pass valid matrix/vector"),
    (lambda: noesis.mat43Rotate(NoeMat43(), 1.0, 1, 0), "Did not pass valid matrix/angles"),
    (lambda: noesis.mat43Translate(NoeMat43(), 1), "Did not pass valid matrix/vector"),
    (lambda: noesis.mat43Lerp(NoeMat43(), 1, 0.5), "Did not pass valid matrices"),
    (lambda: noesis.mat43SLerp(1, NoeMat43(), 0.5), "Did not pass valid matrices"),
    (lambda: noesis.mat43SwapHandedness(1, 0), "Did not pass valid matrix"),
    (lambda: noesis.mat44TransformVec4(NoeMat44(), 1), "Did not pass valid matrix/vector"),
    (lambda: noesis.mat44Rotate(NoeMat44(), 1.0, 1), "Did not pass valid matrix/angles"),
    (lambda: noesis.mat44Translate(1, NoeVec3()), "Did not pass valid matrix/vector"),
    (lambda: noesis.mat44SwapHandedness(1, 0), "Did not pass valid matrix"),
    (lambda: noesis.mat44Mul(NoeMat44(), 1), "Did not pass valid matrices"),
    (lambda: noesis.quatTransformPoint(NoeQuat(), 1), "Did not pass valid quaternion/vector"),
    (lambda: noesis.quatTransformNormal(1, NoeVec3()), "Did not pass valid quaternion/vector"),
    (lambda: noesis.quatLerp(NoeQuat(), 1, 0.5), "Did not pass valid quaternions"),
    (lambda: noesis.quatSLerp(1, NoeQuat(), 0.5), "Did not pass valid quaternions"),
    (lambda: noesis.quatMul(NoeQuat(), 1), "Did not pass valid quaternions"),
    (lambda: noesis.quatLen(1), "Did not pass valid quaternion"),
    (lambda: noesis.quatToMat43(1, 0), "Did not pass valid quat"),
])
def test_wrapper_errors(call, message):
    with pytest.raises(RuntimeError, match="^%s$" % message.replace("/", "/")):
        call()


def test_wrappers_accept_plain_sequences():
    assert noesis.vec3Lerp([0, 0, 0], (2, 4, 6), 0.5) == NoeVec3((1.0, 2.0, 3.0))
    assert noesis.vec4Lerp([0, 0, 0, 0], (2, 4, 6, 8), 0.5) == NoeVec4((1.0, 2.0, 3.0, 4.0))
    assert noesis.quatLerp([0, 0, 0, 0], (2, 4, 6, 8), 0.5) == NoeQuat((1.0, 2.0, 3.0, 4.0))
    assert noesis.mat43Translate([[1, 0, 0], [0, 1, 0], [0, 0, 1], [0, 0, 0]], (1, 2, 3))[3] == NoeVec3((1.0, 2.0, 3.0))
