"""The noesis math functions (vec3*, vec4*, mat43*, mat44*, quat*, quat3*, angles*, the lerps,
bit and float helpers) and validateListType(s), ported from openoesis (openoesis-core math.rs
and the NoesisPython.dll wrappers in openoesis-python math.rs).

Everything is computed in 32-bit float (numpy float32 scalars) with the engine's operation
order, so results match Noesis bit for bit except where a transcendental (sinf, cosf, atan2f,
asinf) rounds differently from the MSVC CRT.

A vector argument is read from its `.vec3`/`.vec4`/`.quat`/`.mat43`/`.mat44` attribute when
that is a list or tuple with at least N entries, else from the object itself when it is a list
or tuple of exactly N entries (angles and quat3 use `.vec3`). Results are built by calling the
inc_noesis class by name with a tuple, as Noesis does. Error messages follow PyMath.cpp.

Layouts are Noesis' own: a Mat43 is a flat list of 12 floats (x axis, y axis, z axis,
translation), a Mat44 16 floats row-major, quaternions x, y, z, w.
"""
import functools
import math
import struct
import sys

import numpy as np

from noesis import pyarg

F = np.float32
ZERO = F(0.0)
ONE = F(1.0)
IDENTITY43 = [F(v) for v in (1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0)]
IDENTITY44 = [F(v) for v in (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1)]
DEG2RAD = F(0.017453292)  # 0x3c8efa35
RAD2DEG = F(57.295776)  # 0x42652ee0
PI = F(math.pi)


def quiet(fn):
    """C float arithmetic: division by zero and overflow give inf/nan without warnings."""
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        with np.errstate(all='ignore'):
            return fn(*args, **kwargs)
    return wrapper


def err(message):
    raise RuntimeError(message)


# --- arguments ---

def _seq(obj, attr, n):
    """The attribute `attr` if it is a list/tuple with at least `n` entries, else `obj` itself
    if it is a list/tuple with exactly `n` entries."""
    try:
        a = getattr(obj, attr, None)
    except Exception:
        a = None
    if isinstance(a, (list, tuple)) and len(a) >= n:
        return a
    if isinstance(obj, (list, tuple)) and len(obj) == n:
        return obj
    return None


def _floats(s, n):
    return [F(pyarg.double(s[i])) for i in range(n)]


def readVec3(obj):
    s = _seq(obj, 'vec3', 3)
    return None if s is None else _floats(s, 3)


def readVec4(obj):
    s = _seq(obj, 'vec4', 4)
    return None if s is None else _floats(s, 4)


def readQuat(obj):
    s = _seq(obj, 'quat', 4)
    return None if s is None else _floats(s, 4)


def readMat43(obj):
    rows = _seq(obj, 'mat43', 4)
    if rows is None:
        return None
    out = []
    for r in range(4):
        v = readVec3(rows[r])
        if v is None:
            return None
        out += v
    return out


def readMat44(obj):
    rows = _seq(obj, 'mat44', 4)
    if rows is None:
        return None
    out = []
    for r in range(4):
        v = readVec4(rows[r])
        if v is None:
            return None
        out += v
    return out


def _arg(reader, obj, message):
    v = reader(obj)
    if v is None:
        err(message)
    return v


def _pair(reader, a, b, message):
    x = reader(a)
    if x is None:
        err(message)
    y = reader(b)
    if y is None:
        err(message)
    return x, y


def _f(value):
    """A PyArg "f" argument: a float32."""
    return F(pyarg.f32(pyarg.double(value)))


# --- results ---

def _cls(name):
    module = sys.modules.get('inc_noesis')
    if module is None:
        err("inc_noesis is not loaded")
    return getattr(module, name)


def _tuple(values):
    return tuple(float(v) for v in values)


def newVec3(v):
    return _cls('NoeVec3')(_tuple(v))


def newVec4(v):
    return _cls('NoeVec4')(_tuple(v))


def newQuat(q):
    return _cls('NoeQuat')(_tuple(q))


def newQuat3(q):
    return _cls('NoeQuat3')(_tuple(q))


def newAngles(a):
    return _cls('NoeAngles')(_tuple(a))


def newMat43(m):
    vec3 = _cls('NoeVec3')
    return _cls('NoeMat43')(tuple(vec3(_tuple(m[r * 3:r * 3 + 3])) for r in range(4)))


def newMat44(m):
    vec4 = _cls('NoeVec4')
    return _cls('NoeMat44')(tuple(vec4(_tuple(m[r * 4:r * 4 + 4])) for r in range(4)))


def toBytes(values):
    return bytearray(struct.pack('<%df' % len(values), *(float(v) for v in values)))


def fromBytes(data, bigEndian, n, short):
    if not isinstance(data, (bytes, bytearray)):
        err("Invalid bytes/array type specified.")
    if len(data) < n * 4:
        err(short)
    fmt = ('>' if pyarg.cint(bigEndian) != 0 else '<') + 'f' * n
    return [F(v) for v in struct.unpack(fmt, bytes(data[:n * 4]))]


# --- engine math (float32) ---

def dot(a, b):
    return a[1] * b[1] + a[0] * b[0] + a[2] * b[2]


def cross(a, b):
    return [b[2] * a[1] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - b[0] * a[1]]


def vecNorm(v, at=0):
    """Math_VecNorm on v[at:at+3] in place (unless zero length); returns the length."""
    x, y, z = v[at], v[at + 1], v[at + 2]
    length = np.sqrt(x * x + y * y + z * z)
    if length != 0.0:
        inv = ONE / length
        v[at], v[at + 1], v[at + 2] = x * inv, y * inv, z * inv
    return length


def vec3LenSq_(v):
    return v[1] * v[1] + v[0] * v[0] + v[2] * v[2]


def vec4LenSq_(v):
    return v[1] * v[1] + v[0] * v[0] + v[2] * v[2] + v[3] * v[3]


def vec4Dot_(a, b):
    return b[1] * a[1] + b[0] * a[0] + b[2] * a[2] + b[3] * a[3]


def vec4Norm_(v):
    length = np.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2] + v[3] * v[3])
    if length != 0.0:
        inv = ONE / length
        v = [c * inv for c in v]
    return v


def linearLerp(a, b, t):
    return (ONE - t) * a + b * t


def angleMod360(a):
    r = F(math.fmod(a, 360.0)) if np.isfinite(a) else F(np.nan)
    return r + F(360.0) if r < 0.0 else r


def transformPoint(m, v):
    return [m[1] * v[1] + m[0] * v[0] + m[2] * v[2] + m[9],
            m[4] * v[1] + m[3] * v[0] + m[5] * v[2] + m[10],
            m[7] * v[1] + m[6] * v[0] + m[8] * v[2] + m[11]]


def transformNormal(m, v):
    return [m[1] * v[1] + m[0] * v[0] + m[2] * v[2],
            m[4] * v[1] + m[3] * v[0] + m[5] * v[2],
            m[7] * v[1] + m[6] * v[0] + m[8] * v[2]]


def matMul(a, b):
    """Math_MatrixMultiply(a, b)"""
    o = [ZERO] * 12
    o[0] = a[0] * b[0] + b[3] * a[1] + a[2] * b[6]
    o[1] = b[4] * a[1] + b[1] * a[0] + b[7] * a[2]
    o[2] = b[5] * a[1] + b[2] * a[0] + b[8] * a[2]
    o[9] = b[10] * a[1] + b[9] * a[0] + b[11] * a[2] + a[9]
    o[3] = a[4] * b[3] + a[3] * b[0] + a[5] * b[6]
    o[4] = a[4] * b[4] + a[3] * b[1] + a[5] * b[7]
    o[5] = a[4] * b[5] + a[3] * b[2] + a[5] * b[8]
    o[10] = b[10] * a[4] + b[9] * a[3] + b[11] * a[5] + a[10]
    o[6] = a[7] * b[3] + a[6] * b[0] + b[6] * a[8]
    o[7] = a[7] * b[4] + a[6] * b[1] + b[7] * a[8]
    o[8] = a[7] * b[5] + a[6] * b[2] + b[8] * a[8]
    o[11] = a[7] * b[10] + a[6] * b[9] + b[11] * a[8] + a[11]
    return o


def matInverse(m):
    """Math_MatrixInverse: transposes the rotation (rescaling each axis by 1/len^2 unless it is
    within 0.001 of unit length) and inverts the translation."""
    o = [ZERO] * 12

    def rescale(i, length):
        if length != 0.0 and 0.001 < abs(ONE - length):
            s = (ONE / length) * (ONE / length)
            o[i], o[i + 1], o[i + 2] = o[i] * s, o[i + 1] * s, o[i + 2] * s

    o[0], o[1], o[2] = m[0], m[3], m[6]
    rescale(0, np.sqrt(o[0] * o[0] + o[1] * o[1] + o[2] * o[2]))
    o[3], o[4], o[5] = m[1], m[4], m[7]
    rescale(3, np.sqrt(o[4] * o[4] + o[3] * o[3] + o[5] * o[5]))
    o[6], o[7], o[8] = m[2], m[5], m[8]
    rescale(6, np.sqrt(o[7] * o[7] + o[6] * o[6] + o[8] * o[8]))
    o[9] = ZERO - m[9] * o[0] - o[1] * m[10] - o[2] * m[11]
    o[10] = ZERO - m[9] * o[3] - m[10] * o[4] - o[5] * m[11]
    o[11] = ZERO - o[6] * m[9] - m[10] * o[7] - o[8] * m[11]
    return o


def matTranspose(m):
    return [m[0], m[3], m[6], m[1], m[4], m[7], m[2], m[5], m[8], m[9], m[10], m[11]]


def matTranslate(m, v):
    t9 = m[0] * v[0] + m[9]
    t10 = m[3] * v[0] + m[10]
    t11 = m[6] * v[0] + m[11]
    t9 = m[1] * v[1] + t9
    t10 = m[4] * v[1] + t10
    t11 = m[7] * v[1] + t11
    m[9] = m[2] * v[2] + t9
    m[10] = m[5] * v[2] + t10
    m[11] = m[8] * v[2] + t11


def normRows(m):
    return [vecNorm(m, 0), vecNorm(m, 3), vecNorm(m, 6)]


def matIsSkewed(m):
    r = list(m)
    normRows(r)

    def d(i, j):
        return r[i] * r[j] + r[i + 1] * r[j + 1] + r[i + 2] * r[j + 2]

    return 0.02 < abs(d(3, 0)) or 0.02 < abs(d(6, 0)) or 0.02 < abs(d(6, 3))


def _closestOnLine(a, b, p):
    d = [b[0] - a[0], b[1] - a[1], b[2] - a[2]]
    length = np.sqrt(d[1] * d[1] + d[0] * d[0] + d[2] * d[2])
    if length != 0.0:
        inv = ONE / length
        d = [d[0] * inv, d[1] * inv, d[2] * inv]
    t = d[1] * (p[1] - a[1]) + d[0] * (p[0] - a[0]) + d[2] * (p[2] - a[2])
    return [d[0] * t + a[0], d[1] * t + a[1], d[2] * t + a[2]]


def _makePerpendicular(m, ai, vi):
    a = m[ai:ai + 3]
    v = m[vi:vi + 3]
    neg = [a[0] * F(-1.0), a[1] * F(-1.0), a[2] * F(-1.0)]
    c = _closestOnLine(a, neg, v)
    m[vi], m[vi + 1], m[vi + 2] = v[0] - c[0], v[1] - c[1], v[2] - c[2]
    vecNorm(m, vi)


def matOrthogonalize(m, keepScale, keepFlip, straightCross):
    """Math_OrthogonalizeMatrix (in place)"""
    scale = [ZERO] * 3
    if keepScale:
        for i in range(3):
            r = m[i * 3:i * 3 + 3]
            scale[i] = np.sqrt(r[0] * r[0] + r[1] * r[1] + r[2] * r[2])
    normRows(m)
    s = list(m)
    if not straightCross:
        _makePerpendicular(m, 0, 3)
        _makePerpendicular(m, 0, 6)
    else:
        m[0] = m[8] * m[4] - m[5] * m[7]
        m[1] = m[5] * m[6] - m[3] * m[8]
        m[2] = m[3] * m[7] - m[6] * m[4]
        m[3] = m[2] * m[7] - m[8] * m[1]
        m[4] = m[0] * m[8] - m[6] * m[2]
        m[5] = m[1] * m[6] - m[0] * m[7]
    if keepFlip:
        for i in (0, 3, 6):
            if s[i + 1] * m[i + 1] + m[i] * s[i] + s[i + 2] * m[i + 2] < 0.0:
                m[i], m[i + 1], m[i + 2] = m[i] * F(-1.0), m[i + 1] * F(-1.0), m[i + 2] * F(-1.0)
    if keepScale:
        for i in range(9):
            m[i] = m[i] * scale[i // 3]


def lerpMatrices(a, b, frac, nonUniform, orthogonalize):
    """Math_LerpMatrices: lerps axes (renormalized) and their lengths separately."""
    if orthogonalize and (matIsSkewed(a) or matIsSkewed(b)):
        orthogonalize = False
    o = list(b)

    def lerp(x, y):
        return (x - y) * frac + y

    def length(m, i):
        return np.sqrt(m[i] * m[i] + m[i + 1] * m[i + 1] + m[i + 2] * m[i + 2])

    sb0 = np.sqrt(b[1] * b[1] + b[0] * b[0] + b[2] * b[2])
    sa0 = np.sqrt(a[1] * a[1] + a[0] * a[0] + a[2] * a[2])
    s0 = lerp(sa0, sb0)
    if nonUniform:
        s1, s2 = lerp(length(a, 3), length(b, 3)), lerp(length(a, 6), length(b, 6))
    else:
        s1 = s2 = s0
    for row in range(3):
        i = row * 3
        for k in range(i, i + 3):
            o[k] = (a[k] - b[k]) * frac + o[k]
        if vecNorm(o, i) == 0.0:
            o[i:i + 3] = a[i:i + 3]
            vecNorm(o, i)
    if orthogonalize:
        matOrthogonalize(o, False, True, False)
    for row, s in enumerate((s0, s1, s2)):
        for k in range(row * 3, row * 3 + 3):
            o[k] = o[k] * s
    for k in range(9, 12):
        o[k] = (a[k] - b[k]) * frac + o[k]
    return o


def lerpMatricesQ(a, b, frac, nonUniform):
    """Math_LerpMatricesQ: slerps the rotation and lerps axis lengths and translation."""
    if matIsSkewed(a) or matIsSkewed(b):
        return lerpMatrices(a, b, frac, nonUniform, False)
    na = list(a)
    sa0, sa1, sa2 = normRows(na)
    nb = list(b)
    sb0, sb1, sb2 = normRows(nb)
    qa = matToQuat(na)
    qb = matToQuat(nb)
    t = ONE - frac
    q = quatSlerp(qa, qb, t)
    # flipped axes: compare against the rotation qa represents
    x, y, z, w = qa
    z2, y2 = z + z, y + y
    wx2 = w * (x + x)
    xx2 = x * (x + x)
    m3 = x * y2 - w * z2
    m6 = w * y2 + x * z2
    m4 = ONE - (z * z2 + xx2)
    m7 = y * z2 - wx2
    m5 = wx2 + y * z2
    if na[1] * (w * z2 + x * y2) + na[0] * (ONE - (z * z2 + y * y2)) + na[2] * (x * z2 - w * y2) < 0.0:
        sa0, sb0 = -sa0, -sb0
    if na[4] * m4 + na[3] * m3 + na[5] * m5 < 0.0:
        sa1, sb1 = -sa1, -sb1
    if na[7] * m7 + na[6] * m6 + na[8] * (ONE - (y * y2 + xx2)) < 0.0:
        sa2, sb2 = -sa2, -sb2
    o = quatToMat(q, False)
    for row, (sa, sb) in enumerate(((sa0, sb0), (sa1, sb1), (sa2, sb2))):
        if 0.02 < abs(ONE - sa):
            s = (sb - sa) * t + sa
            for k in range(row * 3, row * 3 + 3):
                o[k] = s * o[k]
    for k in range(9, 12):
        o[k] = (a[k] - b[k]) * frac + b[k]
    return o


def _axisRotation(axis, ang, tp):
    s, c = np.sin(ang), np.cos(ang)
    s, ns = (-s, s) if tp else (s, -s)
    r = list(IDENTITY43)
    if axis == 0:
        r[4], r[5], r[7], r[8] = c, s, ns, c
    elif axis == 1:
        r[0], r[2], r[6], r[8] = c, s, ns, c
    else:
        r[0], r[1], r[3], r[4] = c, s, ns, c
    return r


def _rotateMatrix(m, ang, x, y, z, tp):
    r = list(IDENTITY43)
    if x != 0.0:
        r = _axisRotation(0, ang * DEG2RAD * x, tp)
    if y != 0.0:
        ry = _axisRotation(1, ang * DEG2RAD * y, tp)
        r = ry if x == 0.0 and z == 0.0 else matMul(ry, r)
    if z != 0.0:
        rz = _axisRotation(2, ang * DEG2RAD * z, tp)
        r = rz if x == 0.0 and y == 0.0 else matMul(rz, r)
    return matMul(m, r)


def rotateMatrix(m, ang, x, y, z):
    """Math_RotateMatrix: rotates by `ang` degrees times each axis component, x then y then z."""
    return _rotateMatrix(m, ang, x, y, z, False)


def rotateMatrixTP(m, ang, x, y, z):
    """Math_RotateMatrixTP: Math_RotateMatrix with transposed rotations."""
    return _rotateMatrix(m, ang, x, y, z, True)


def matToAngles(m):
    """Math_MatToAngles"""
    out = [ZERO] * 3
    s = ONE if m[6] > 1.0 else (F(-1.0) if -1.0 > m[6] else m[6])
    p = -np.arcsin(s)
    out[2] = p * RAD2DEG
    if np.cos(p) > 0.0009765625:
        out[1] = np.arctan2(m[3], m[0]) * RAD2DEG
        out[0] = np.arctan2(m[7], m[8]) * -RAD2DEG
    else:
        out[0] = ZERO
        out[1] = np.arctan2(m[1], m[4]) * -RAD2DEG
    return out


def anglesToMat(a):
    """Math_AnglesToMat"""
    ang = list(a)
    for i, v in enumerate(ang):
        while v < 0.0:
            v = v + F(360.0)
        while 360.0 < v:
            v = v + F(-360.0)
        ang[i] = v
    r = ang[2] * DEG2RAD
    s2, c2 = np.sin(r), np.cos(r)
    r = ang[1] * DEG2RAD
    s1, c1 = np.sin(r), np.cos(r)
    r = -ang[0] * DEG2RAD
    s0, c0 = np.sin(r), np.cos(r)
    m = [ZERO] * 12
    m[3] = s1 * c2
    m[6] = -s2
    m[0] = c1 * c2
    m[7] = s0 * c2
    m[1] = s0 * s2 * c1 - c0 * s1
    m[4] = s0 * s2 * s1 + c0 * c1
    m[8] = c0 * c2
    m[2] = c0 * s2 * c1 + s0 * s1
    m[5] = c0 * s2 * s1 - s0 * c1
    return m


def angleVectors(a):
    """Math_AngleVectors: forward, right and up vectors of pitch/yaw/roll angles."""
    d2r = 0.017453292519943295
    yaw = F(float(a[1]) * d2r)
    sy, cy = np.sin(yaw), np.cos(yaw)
    pitch = F(float(a[0]) * d2r)
    sp, cp = np.sin(pitch), np.cos(pitch)
    roll = F(float(a[2]) * d2r)
    sr, cr = np.sin(roll), np.cos(roll)
    forward = [cp * cy, cp * sy, -sp]
    right = [cr * sy - sr * sp * cy, (cr * F(-1.0)) * cy - sr * sp * sy, (sr * F(-1.0)) * cp]
    up = [cr * sp * cy + sr * sy, cr * sp * sy - sr * cy, cr * cp]
    return forward, right, up


def vecToAngles(v):
    """Math_VecToAngles: pitch, yaw, roll (degrees) of a direction."""
    x, y = v[0], v[1]
    if x == 0.0 and y == 0.0:
        yaw = ZERO
        pitch = F(270.0) if v[2] <= 0.0 else F(90.0)
    else:
        if x != 0.0:
            a = (np.arctan2(y, x) * F(180.0)) / PI
            if a < 0.0:
                a = a + F(360.0)
            yaw = a
        else:
            yaw = F(270.0) if y <= 0.0 else F(90.0)
        forward = np.sqrt(x * x + y * y)
        a = (np.arctan2(v[2], forward) * F(180.0)) / PI
        if a < 0.0:
            a = a + F(360.0)
        pitch = a
    return [-pitch, yaw, ZERO]


def blendAngleLinear(cur, goal, amount):
    """Math_BlendAngleLinear: moves angle `cur` towards `goal` by at most `amount` degrees."""
    cur = angleMod360(cur)
    if cur == goal:
        return goal
    d = goal - cur
    if goal <= cur:
        if d <= -180.0:
            d = d + F(360.0)
    elif 180.0 <= d:
        d = d + F(-360.0)
    step = d
    if amount < abs(d):
        step = -amount if d < 0.0 else amount
    return angleMod360(cur + step)


def mat43ToMat44_(m):
    return [m[0], m[3], m[6], ZERO, m[1], m[4], m[7], ZERO, m[2], m[5], m[8], ZERO, m[9], m[10], m[11], ONE]


def mat44ToMat43_(g):
    return [g[0], g[4], g[8], g[1], g[5], g[9], g[2], g[6], g[10], g[12], g[13], g[14]]


def quatToMat(q, transposed):
    """Math_QuatToMat (uncompressed); the translation is zero."""
    x, y, z, w = q
    z2 = z + z
    y2 = y + y
    xx2 = x * (x + x)
    wx2 = w * (x + x)
    yz2 = y * z2
    a = x * y2 - w * z2
    b = w * z2 + x * y2
    c = w * y2 + x * z2
    d = x * z2 - w * y2
    m = [ZERO] * 12
    m[0] = ONE - (z * z2 + y * y2)
    if not transposed:
        m[3], m[6], m[1], m[2] = a, c, b, d
        m[7] = yz2 - wx2
        m[5] = wx2 + yz2
    else:
        m[1], m[2], m[3], m[6] = a, c, b, d
        m[5] = yz2 - wx2
        m[7] = wx2 + yz2
    m[8] = ONE - (y * y2 + xx2)
    m[4] = ONE - (z * z2 + xx2)
    return m


def matToQuat(mat):
    """Math_MatToQuat (uncompressed); axes are normalized first."""
    m = list(mat)
    normRows(m)
    tr = m[4] + m[0] + m[8]
    if not tr <= 0.0:
        s = F(0.5) / np.sqrt(tr + ONE)
        return [(m[5] - m[7]) * s, (m[6] - m[2]) * s, (m[1] - m[3]) * s, F(0.25) / s]
    if not (m[0] <= m[4] or m[0] <= m[8]):
        t = np.sqrt(((m[0] + ONE) - m[4]) - m[8]) * F(2.0)
        return [t * F(0.25), (m[3] + m[1]) / t, (m[6] + m[2]) / t, (m[5] - m[7]) / t]
    if not m[4] <= m[8]:
        t = np.sqrt(((m[4] + ONE) - m[0]) - m[8]) * F(2.0)
        return [(m[3] + m[1]) / t, t * F(0.25), (m[7] + m[5]) / t, (m[6] - m[2]) / t]
    t = np.sqrt(((m[8] + ONE) - m[0]) - m[4]) * F(2.0)
    return [(m[6] + m[2]) / t, (m[7] + m[5]) / t, t * F(0.25), (m[1] - m[3]) / t]


def quatSlerp(frm, to, t):
    """Math_QuatSlerp"""
    if t <= 0.0:
        return list(frm)
    if t >= 1.0 or list(frm) == list(to):
        return list(to)
    cosom = to[0] * frm[0] + to[1] * frm[1] + to[2] * frm[2] + to[3] * frm[3]
    if cosom < 0.0:
        cosom = -cosom
        to = [-c for c in to]
    if ONE - cosom <= 1.0e-6:
        k0, k1 = ONE - t, t
    else:
        s2 = ONE - cosom * cosom
        inv = ONE / np.sqrt(s2)
        omega = np.arctan2(inv * s2, cosom)
        k0 = np.sin((ONE - t) * omega) * inv
        k1 = np.sin(omega * t) * inv
    return [frm[0] * k0 + to[0] * k1, k0 * frm[1] + to[1] * k1, k0 * frm[2] + to[2] * k1,
            k0 * frm[3] + to[3] * k1]


def quatMul_(a, b):
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return [bw * ax + aw * bx + bz * ay - az * by,
            bw * ay + aw * by + az * bx - bz * ax,
            bz * aw + bw * az + ax * by - ay * bx,
            bw * aw - bx * ax - ay * by - bz * az]


def mat44Mul_(a, b):
    """Math_MatrixMultiply4x4(a, b)"""
    o = [ZERO] * 16
    for r in range(4):
        i = r * 4
        a0, a1, a2, a3 = a[i], a[i + 1], a[i + 2], a[i + 3]
        o[i] = a0 * b[0] + b[4] * a1 + a2 * b[8] + a3 * b[12]
        o[i + 1] = b[5] * a1 + b[1] * a0 + b[9] * a2 + a3 * b[13]
        o[i + 2] = b[6] * a1 + b[2] * a0 + a2 * b[10] + a3 * b[14]
        o[i + 3] = a0 * b[3] + b[7] * a1 + a2 * b[11] + b[15] * a3
    return o


def mat44Translate_(m, v):
    t12 = m[0] * v[0] + m[12]
    t13 = m[1] * v[0] + m[13]
    t14 = m[2] * v[0] + m[14]
    t12 = m[4] * v[1] + t12
    t13 = m[5] * v[1] + t13
    t14 = m[6] * v[1] + t14
    m[12] = m[8] * v[2] + t12
    m[13] = m[9] * v[2] + t13
    m[14] = m[10] * v[2] + t14


def _axisRotation44(axis, ang):
    r = _axisRotation(axis, ang, False)
    o = list(IDENTITY44)
    for row in range(3):
        o[row * 4:row * 4 + 3] = r[row * 3:row * 3 + 3]
    return o


def mat44Rotate_(m, ang, x, y, z):
    """Math_RotateMatrix4x4: like Math_RotateMatrix, but composed in the opposite order."""
    r = list(IDENTITY44)
    if x != 0.0:
        r = _axisRotation44(0, ang * DEG2RAD * x)
    if y != 0.0:
        ry = _axisRotation44(1, ang * DEG2RAD * y)
        r = ry if x == 0.0 and z == 0.0 else mat44Mul_(r, ry)
    if z != 0.0:
        rz = _axisRotation44(2, ang * DEG2RAD * z)
        r = rz if x == 0.0 and y == 0.0 else mat44Mul_(r, rz)
    return mat44Mul_(r, m)


def mat44TransformVec4_(m, v):
    x, y, z, w = v
    return [m[4 + i] * y + m[i] * x + m[8 + i] * z + m[12 + i] * w for i in range(4)]


def mat44Transpose_(m):
    return [m[c * 4 + r] for r in range(4) for c in range(4)]


def mat44Inverse_(p):
    """Math_MatrixInverse4x4 (cofactors over the determinant; a singular matrix gives the
    unscaled cofactor matrix)."""
    f19, f34, f3, f4, f32_, f5, f6, f7 = p[6], p[9], p[8], p[0], p[13], p[10], p[2], p[11]
    f8, f26, f9, f10, f11, f12, f13, f28 = p[12], p[1], p[3], p[15], p[7], p[14], p[4], p[5]
    f21 = f5 * f10
    f30 = f19 * f10
    f20 = f11 * f5
    f22 = f6 * f10
    f25 = f11 * f12
    f23 = f12 * f7
    f35 = f19 * f7
    f24 = f9 * f12
    f33 = f6 * f7
    f27 = f9 * f5
    f29 = f6 * f11
    f31 = f9 * f19
    o = [ZERO] * 16
    f15 = (f34 * f25 + f28 * f21 + f32_ * f35) - (f34 * f30 + f28 * f23 + f32_ * f20)
    o[0] = f15
    f16 = (f34 * f22 + f26 * f23 + f32_ * f27) - (f34 * f24 + f26 * f21 + f32_ * f33)
    o[1] = f16
    f17 = (f28 * f24 + f26 * f30 + f32_ * f29) - (f28 * f22 + f26 * f25 + f32_ * f31)
    o[2] = f17
    f18 = (f28 * f33 + f26 * f20 + f34 * f31) - (f28 * f27 + f26 * f35 + f34 * f29)
    o[3] = f18
    o[4] = (f3 * f30 + f13 * f23 + f8 * f20) - (f3 * f25 + f13 * f21 + f8 * f35)
    o[5] = (f3 * f24 + f4 * f21 + f8 * f33) - (f3 * f22 + f4 * f23 + f8 * f27)
    o[6] = (f13 * f22 + f4 * f25 + f8 * f31) - (f13 * f24 + f4 * f30 + f8 * f29)
    g21 = f3 * f32_
    g23 = f8 * f34
    o[7] = (f13 * f27 + f4 * f35 + f3 * f29) - (f13 * f33 + f4 * f20 + f3 * f31)
    g22 = f4 * f32_
    g20 = f3 * f28
    g32 = f13 * f32_
    g25 = f3 * f26
    g27 = f13 * f26
    g26 = f8 * f26
    g24 = f8 * f28
    g28 = f4 * f28
    g29 = f4 * f34
    g34 = f13 * f34
    o[8] = (g24 * f7 + f11 * g21 + g34 * f10) - (f11 * g23 + g32 * f7 + g20 * f10)
    o[9] = (f9 * g23 + g22 * f7 + g25 * f10) - (g26 * f7 + f9 * g21 + g29 * f10)
    o[10] = (g26 * f11 + f9 * g32 + g28 * f10) - (f9 * g24 + g22 * f11 + g27 * f10)
    o[11] = (f9 * g20 + g29 * f11 + g27 * f7) - (g25 * f11 + f9 * g34 + g28 * f7)
    o[12] = (g20 * f12 + g32 * f5 + f19 * g23) - (g34 * f12 + f19 * g21 + g24 * f5)
    o[13] = (g29 * f12 + f6 * g21 + g26 * f5) - (g25 * f12 + g22 * f5 + f6 * g23)
    o[14] = (g27 * f12 + g22 * f19 + f6 * g24) - (g28 * f12 + f6 * g32 + g26 * f19)
    o[15] = (f6 * g34 + g28 * f5 + g25 * f19) - (g29 * f19 + g27 * f5 + f6 * g20)
    det = f4 * f15 + f13 * f16 + f3 * f17 + f8 * f18
    if det != 0.0:
        det = ONE / det
    return [v * det for v in o]


def vec3ToMat43_(v):
    x, y = v[0], v[1]
    l2 = x * x + y * y
    if l2 == 0.0:
        right = [ONE, ZERO, ZERO]
    else:
        inv = ONE / np.sqrt(l2)
        right = [-(inv * y), x * inv, ZERO]
    up = cross(v, right)
    return [v[0], v[1], v[2], right[0], right[1], right[2], up[0], up[1], up[2], ZERO, ZERO, ZERO]


def swapHandedness(m, axis, width):
    for r in range(4):
        m[r * width + axis] = -m[r * width + axis]
    for k in range(axis * width, axis * width + width):
        m[k] = -m[k]


def anglesToMat43XYZ(a, flipY):
    m = list(IDENTITY43)
    m = rotateMatrixTP(m, a[2], ZERO, ZERO, ONE)
    m = rotateMatrixTP(m, -a[1] if flipY else a[1], ZERO, ONE, ZERO)
    m = rotateMatrixTP(m, a[0], ONE, ZERO, ZERO)
    m[9] = m[10] = m[11] = ZERO
    return m


# --- validation ---

def validateListType(lst, cls):
    """Type of each list entry must be exactly `cls` (no subclasses)."""
    if lst is None:
        return None
    if not isinstance(lst, (list, tuple)):
        err("Type is not a list")
    for i, item in enumerate(lst):
        if type(item) is not cls:
            err("Undesirable object type at index %i in list" % i)
    return None


def validateListTypes(lst, classes):
    """Type of each list entry must be exactly one of the classes in `classes`."""
    if lst is None:
        return None
    if not isinstance(lst, (list, tuple)):
        err("Type is not a list")
    if not isinstance(classes, (list, tuple)):
        err("Class list is not a list")
    for i, item in enumerate(lst):
        if not any(type(item) is c for c in classes):
            err("Undesirable object type at index %i in list" % i)
    return None


def _validates(obj, attr, n):
    try:
        a = getattr(obj, attr, None)
    except Exception:
        a = None
    if isinstance(a, (list, tuple)) and len(a) == n:
        return True
    return isinstance(obj, (list, tuple)) and len(obj) == n


def vec3Validate(obj):
    if not _validates(obj, 'vec3', 3):
        err("vec3 failed validation (expected list with 3 entries)")


# the same function in Noesis
quat3Validate = anglesValidate = vec3Validate


def vec4Validate(obj):
    if not _validates(obj, 'vec4', 4):
        err("vec4 failed validation (expected list with 4 entries)")


def quatValidate(obj):
    if not _validates(obj, 'quat', 4):
        err("quat failed validation (expected list with 4 entries)")


def _matrixValidates(obj, attr, rowAttr, n):
    try:
        a = getattr(obj, attr, None)
    except Exception:
        a = None
    if isinstance(a, (list, tuple)) and len(a) == 4:
        rows = a
    elif isinstance(obj, (list, tuple)) and len(obj) == 4:
        rows = obj
    else:
        return False
    return all(_validates(rows[i], rowAttr, n) for i in range(4))


def mat43Validate(obj):
    if not _matrixValidates(obj, 'mat43', 'vec3', 3):
        err("mat43 failed validation (expected list of 4 vec3's)")


def mat44Validate(obj):
    if not _matrixValidates(obj, 'mat44', 'vec4', 4):
        err("mat44 failed validation (expected list of 4 vec4's)")


# --- vec3 ---

BAD_VECTOR = "Did not pass valid vector"
BAD_VECTORS = "Did not pass valid vectors"


@quiet
def vec3Add(a, b):
    a, b = _pair(readVec3, a, b, BAD_VECTORS)
    return newVec3([b[i] + a[i] for i in range(3)])


@quiet
def vec3Sub(a, b):
    a, b = _pair(readVec3, a, b, BAD_VECTORS)
    return newVec3([a[i] - b[i] for i in range(3)])


@quiet
def vec3Mul(a, b):
    a, b = _pair(readVec3, a, b, BAD_VECTORS)
    return newVec3([b[i] * a[i] for i in range(3)])


@quiet
def vec3Div(a, b):
    a, b = _pair(readVec3, a, b, BAD_VECTORS)
    return newVec3([a[i] / b[i] for i in range(3)])


@quiet
def vec3Dot(a, b):
    a, b = _pair(readVec3, a, b, BAD_VECTORS)
    return float(dot(a, b))


@quiet
def vec3Cross(a, b):
    a, b = _pair(readVec3, a, b, BAD_VECTORS)
    return newVec3(cross(a, b))


@quiet
def vec3Len(a):
    return float(np.sqrt(vec3LenSq_(_arg(readVec3, a, BAD_VECTOR))))


@quiet
def vec3LenSq(a):
    return float(vec3LenSq_(_arg(readVec3, a, BAD_VECTOR)))


@quiet
def vec3Norm(a):
    v = _arg(readVec3, a, BAD_VECTOR)
    vecNorm(v)
    return newVec3(v)


@quiet
def vec3Lerp(a, b, t):
    t = _f(t)
    va, vb = readVec3(a), readVec3(b)
    if va is None or vb is None:
        err(BAD_VECTOR)
    return newVec3([linearLerp(va[i], vb[i], t) for i in range(3)])


def vec3FromBytes(data, bigEndian):
    return newVec3(fromBytes(data, bigEndian, 3, "Not enough bytes for vector"))


def vec3ToBytes(a):
    return toBytes(_arg(readVec3, a, BAD_VECTOR))


@quiet
def vec3ToAngles(a):
    return newAngles(vecToAngles(_arg(readVec3, a, BAD_VECTOR)))


def vec3ToVec4(a):
    v = _arg(readVec3, a, BAD_VECTOR)
    return newVec4(v + [ZERO])


@quiet
def vec3ToMat43(a):
    return newMat43(vec3ToMat43_(_arg(readVec3, a, BAD_VECTOR)))


# --- vec4 ---

@quiet
def vec4Add(a, b):
    a, b = _pair(readVec4, a, b, BAD_VECTORS)
    return newVec4([b[i] + a[i] for i in range(4)])


@quiet
def vec4Sub(a, b):
    a, b = _pair(readVec4, a, b, BAD_VECTORS)
    return newVec4([a[i] - b[i] for i in range(4)])


@quiet
def vec4Mul(a, b):
    a, b = _pair(readVec4, a, b, BAD_VECTORS)
    return newVec4([b[i] * a[i] for i in range(4)])


@quiet
def vec4Div(a, b):
    """Noesis divides w by the divisor's z, not its w."""
    a, b = _pair(readVec4, a, b, BAD_VECTORS)
    return newVec4([a[0] / b[0], a[1] / b[1], a[2] / b[2], a[3] / b[2]])


@quiet
def vec4Dot(a, b):
    a, b = _pair(readVec4, a, b, BAD_VECTORS)
    return float(vec4Dot_(a, b))


@quiet
def vec4Len(a):
    return float(np.sqrt(vec4LenSq_(_arg(readVec4, a, BAD_VECTOR))))


@quiet
def vec4LenSq(a):
    return float(vec4LenSq_(_arg(readVec4, a, BAD_VECTOR)))


@quiet
def vec4Norm(a):
    return newVec4(vec4Norm_(_arg(readVec4, a, BAD_VECTOR)))


@quiet
def vec4Lerp(a, b, t):
    t = _f(t)
    va, vb = readVec4(a), readVec4(b)
    if va is None or vb is None:
        err(BAD_VECTOR)
    return newVec4([linearLerp(va[i], vb[i], t) for i in range(4)])


def vec4FromBytes(data, bigEndian):
    return newVec4(fromBytes(data, bigEndian, 4, "Not enough bytes for vector"))


def vec4ToBytes(a):
    return toBytes(_arg(readVec4, a, BAD_VECTOR))


def vec4ToVec3(a):
    return newVec3(_arg(readVec4, a, BAD_VECTOR)[:3])


# --- angles ---

BAD_ANGLES = "Did not pass valid angles"


@quiet
def anglesMod(a, d):
    d = _f(d)
    v = _arg(readVec3, a, BAD_ANGLES)
    return newAngles([F(math.fmod(x, d)) if np.isfinite(x) and d != 0 else F(np.nan) for x in v])


@quiet
def anglesNormalize180(a):
    out = []
    for x in _arg(readVec3, a, BAD_ANGLES):
        x = angleMod360(x)
        out.append(x - F(360.0) if 180.0 < x else x)
    return newAngles(out)


@quiet
def anglesNormalize360(a):
    return newAngles([angleMod360(x) for x in _arg(readVec3, a, BAD_ANGLES)])


@quiet
def anglesAngleVectors(a):
    fwd, right, up = angleVectors(_arg(readVec3, a, BAD_ANGLES))
    return newMat43(fwd + right + up + [ZERO, ZERO, ZERO])


@quiet
def anglesALerp(a, b, t):
    t = _f(t)
    va, vb = readVec3(a), readVec3(b)
    if va is None or vb is None:
        err(BAD_ANGLES)
    return newAngles([blendAngleLinear(va[i], vb[i], t) for i in range(3)])


@quiet
def anglesToVec3(a):
    return newVec3(angleVectors(_arg(readVec3, a, BAD_ANGLES))[0])


@quiet
def anglesToMat43(a):
    return newMat43(anglesToMat(_arg(readVec3, a, BAD_ANGLES)))


@quiet
def anglesToMat43_XYZ(a, flipY):
    return newMat43(anglesToMat43XYZ(_arg(readVec3, a, BAD_ANGLES), pyarg.cint(flipY) != 0))


@quiet
def anglesToQuat(a):
    return newQuat(matToQuat(anglesToMat(_arg(readVec3, a, BAD_ANGLES))))


# --- mat43 ---

BAD_MATRIX = "Did not pass valid matrix"
BAD_MATRICES = "Did not pass valid matrices"
BAD_MATRIX_VECTOR = "Did not pass valid matrix/vector"
BAD_MATRIX_ANGLES = "Did not pass valid matrix/angles"


def _mat43Vec3(a, v):
    m = readMat43(a)
    if m is None:
        err(BAD_MATRIX_VECTOR)
    vv = readVec3(v)
    if vv is None:
        err(BAD_MATRIX_VECTOR)
    return m, vv


@quiet
def mat43Add(a, b):
    x, y = _pair(readMat43, a, b, BAD_MATRICES)
    return newMat43([x[i] + y[i] for i in range(12)])


@quiet
def mat43Sub(a, b):
    x, y = _pair(readMat43, a, b, BAD_MATRICES)
    return newMat43([x[i] - y[i] for i in range(12)])


@quiet
def mat43Mul(a, b):
    """Math_MatrixMultiply(b, a): `a` transformed by `b`."""
    x, y = _pair(readMat43, a, b, BAD_MATRICES)
    return newMat43(matMul(y, x))


@quiet
def mat43TransformPoint(a, v):
    m, v = _mat43Vec3(a, v)
    return newVec3(transformPoint(m, v))


@quiet
def mat43TransformNormal(a, v):
    m, v = _mat43Vec3(a, v)
    return newVec3(transformNormal(m, v))


@quiet
def mat43TransformVec4(a, v):
    m, vv = readMat43(a), readVec4(v)
    if m is None or vv is None:
        err(BAD_MATRIX_VECTOR)
    return newVec4(mat44TransformVec4_(mat43ToMat44_(m), vv))


def mat43Transpose(a):
    return newMat43(matTranspose(_arg(readMat43, a, BAD_MATRIX)))


@quiet
def mat43Inverse(a):
    return newMat43(matInverse(_arg(readMat43, a, BAD_MATRIX)))


@quiet
def mat43Orthogonalize(a):
    m = _arg(readMat43, a, BAD_MATRIX)
    matOrthogonalize(m, False, True, False)
    return newMat43(m)


@quiet
def mat43IsSkewed(a):
    return 1 if matIsSkewed(_arg(readMat43, a, BAD_MATRIX)) else 0


@quiet
def mat43Rotate(a, angle, axis, transposed):
    """Rotates by `angle` degrees times each component of `axis`; `transposed` 0 uses
    Math_RotateMatrixTP (Noesis' default), non-zero Math_RotateMatrix."""
    angle = _f(angle)
    m = readMat43(a)
    if m is None:
        err(BAD_MATRIX_ANGLES)
    v = readVec3(axis)
    if v is None:
        err(BAD_MATRIX_ANGLES)
    if pyarg.cint(transposed) == 0:
        m = rotateMatrixTP(m, angle, v[0], v[1], v[2])
    else:
        m = rotateMatrix(m, angle, v[0], v[1], v[2])
    return newMat43(m)


@quiet
def mat43Translate(a, v):
    m, v = _mat43Vec3(a, v)
    matTranslate(m, v)
    return newMat43(m)


@quiet
def mat43Lerp(a, b, t):
    t = _f(t)
    x, y = _pair(readMat43, a, b, BAD_MATRICES)
    return newMat43(lerpMatrices(x, y, ONE - t, True, False))


@quiet
def mat43SLerp(a, b, t):
    t = _f(t)
    x, y = _pair(readMat43, a, b, BAD_MATRICES)
    return newMat43(lerpMatricesQ(x, y, ONE - t, True))


@quiet
def mat43SwapHandedness(a, axis=0):
    m = _arg(readMat43, a, BAD_MATRIX)
    axis = pyarg.cint(axis)
    if axis & 0xffffffff > 2:
        err("Invalid axis")
    swapHandedness(m, axis, 3)
    return newMat43(m)


@quiet
def mat43ToQuat(a):
    return newQuat(matToQuat(_arg(readMat43, a, BAD_MATRIX)))


@quiet
def mat43ToAngles(a):
    return newAngles([angleMod360(x) for x in matToAngles(_arg(readMat43, a, BAD_MATRIX))])


def mat43ToMat44(a):
    return newMat44(mat43ToMat44_(_arg(readMat43, a, BAD_MATRIX)))


def mat43FromBytes(data, bigEndian):
    return newMat43(fromBytes(data, bigEndian, 12, "Not enough bytes for matrix"))


def mat43ToBytes(a):
    return toBytes(_arg(readMat43, a, BAD_MATRIX))


# --- mat44 ---

@quiet
def mat44Add(a, b):
    x, y = _pair(readMat44, a, b, BAD_MATRICES)
    return newMat44([x[i] + y[i] for i in range(16)])


@quiet
def mat44Sub(a, b):
    x, y = _pair(readMat44, a, b, BAD_MATRICES)
    return newMat44([x[i] - y[i] for i in range(16)])


@quiet
def mat44Mul(a, b):
    x, y = _pair(readMat44, a, b, BAD_MATRICES)
    return newMat44(mat44Mul_(x, y))


@quiet
def mat44TransformVec4(a, v):
    m, vv = readMat44(a), readVec4(v)
    if m is None or vv is None:
        err(BAD_MATRIX_VECTOR)
    return newVec4(mat44TransformVec4_(m, vv))


def mat44Transpose(a):
    return newMat44(mat44Transpose_(_arg(readMat44, a, BAD_MATRIX)))


@quiet
def mat44Inverse(a):
    return newMat44(mat44Inverse_(_arg(readMat44, a, BAD_MATRIX)))


@quiet
def mat44Rotate(a, angle, axis):
    angle = _f(angle)
    m = readMat44(a)
    if m is None:
        err(BAD_MATRIX_ANGLES)
    v = readVec3(axis)
    if v is None:
        err(BAD_MATRIX_ANGLES)
    return newMat44(mat44Rotate_(m, angle, v[0], v[1], v[2]))


@quiet
def mat44Translate(a, v):
    m = readMat44(a)
    if m is None:
        err(BAD_MATRIX_VECTOR)
    vv = readVec3(v)
    if vv is None:
        err(BAD_MATRIX_VECTOR)
    mat44Translate_(m, vv)
    return newMat44(m)


@quiet
def mat44SwapHandedness(a, axis=0):
    m = _arg(readMat44, a, BAD_MATRIX)
    axis = pyarg.cint(axis)
    if axis & 0xffffffff > 2:
        err("Invalid axis")
    swapHandedness(m, axis, 4)
    return newMat44(m)


def mat44ToMat43(a):
    return newMat43(mat44ToMat43_(_arg(readMat44, a, BAD_MATRIX)))


def mat44FromBytes(data, bigEndian):
    return newMat44(fromBytes(data, bigEndian, 16, "Not enough bytes for matrix"))


def mat44ToBytes(a):
    return toBytes(_arg(readMat44, a, BAD_MATRIX))


# --- quat3 ---

@quiet
def quat3ToQuat(a):
    q = _arg(readVec3, a, "Did not pass valid quat3")
    w = np.sqrt(abs(ONE - (q[0] * q[0] + q[1] * q[1] + q[2] * q[2])))
    return newQuat(q + [w])


def quat3FromBytes(data, bigEndian):
    return newQuat3(fromBytes(data, bigEndian, 3, "Not enough bytes for quat"))


def quat3ToBytes(a):
    return toBytes(_arg(readVec3, a, "Did not pass valid quat"))


# --- quat ---

BAD_QUAT = "Did not pass valid quat"
BAD_QUATERNION = "Did not pass valid quaternion"
BAD_QUATERNIONS = "Did not pass valid quaternions"
BAD_QUAT_VECTOR = "Did not pass valid quaternion/vector"


def _quatVec3(q, v):
    qq = readQuat(q)
    if qq is None:
        err(BAD_QUAT_VECTOR)
    vv = readVec3(v)
    if vv is None:
        err(BAD_QUAT_VECTOR)
    return qq, vv


@quiet
def quatAdd(a, b):
    x, y = _pair(readQuat, a, b, BAD_QUATERNIONS)
    return newQuat([y[i] + x[i] for i in range(4)])


@quiet
def quatSub(a, b):
    x, y = _pair(readQuat, a, b, BAD_QUATERNIONS)
    return newQuat([x[i] - y[i] for i in range(4)])


@quiet
def quatMul(a, b):
    x, y = _pair(readQuat, a, b, BAD_QUATERNIONS)
    return newQuat(quatMul_(x, y))


@quiet
def quatTransformPoint(q, v):
    q, v = _quatVec3(q, v)
    return newVec3(transformPoint(quatToMat(q, False), v))


@quiet
def quatTransformNormal(q, v):
    q, v = _quatVec3(q, v)
    return newVec3(transformNormal(quatToMat(q, False), v))


@quiet
def quatTranspose(a):
    """The quaternion of the transposed rotation matrix."""
    return newQuat(matToQuat(quatToMat(_arg(readQuat, a, BAD_QUATERNION), True)))


@quiet
def quatLen(a):
    return float(np.sqrt(vec4LenSq_(_arg(readQuat, a, BAD_QUATERNION))))


@quiet
def quatNormalize(a):
    return newQuat(vec4Norm_(_arg(readQuat, a, BAD_QUATERNION)))


@quiet
def quatLerp(a, b, t):
    t = _f(t)
    x, y = _pair(readQuat, a, b, BAD_QUATERNIONS)
    return newQuat([linearLerp(x[i], y[i], t) for i in range(4)])


@quiet
def quatSLerp(a, b, t):
    t = _f(t)
    x, y = _pair(readQuat, a, b, BAD_QUATERNIONS)
    return newQuat(quatSlerp(x, y, t))


def quatToQuat3(a):
    q = _arg(readQuat, a, BAD_QUAT)
    return newQuat3(q[:3] if 0.0 <= q[3] else [-q[0], -q[1], -q[2]])


@quiet
def quatToMat43(a, transposed=0):
    return newMat43(quatToMat(_arg(readQuat, a, BAD_QUAT), pyarg.cint(transposed) != 0))


@quiet
def quatToAngles(a):
    m = quatToMat(_arg(readQuat, a, BAD_QUAT), False)
    return newAngles([angleMod360(x) for x in matToAngles(m)])


def quatFromBytes(data, bigEndian):
    return newQuat(fromBytes(data, bigEndian, 4, "Not enough bytes for quat"))


def quatToBytes(a):
    return toBytes(_arg(readQuat, a, BAD_QUAT))


# --- scalar helpers ---

@quiet
def constLerp(a, b, step):
    """Math_ConstantLerp: moves `a` towards `b` by at most `step`."""
    a, b, step = _f(a), _f(b), _f(step)
    if a != b:
        if a < b:
            return float(a + step if a + step <= b else b)
        if b < a:
            s = a - step
            return float(s if b <= s else b)
    return float(a)


@quiet
def linLerp(a, b, t):
    return float(linearLerp(_f(a), _f(b), _f(t)))


@quiet
def bilinLerp(a, b, c, d, u, v):
    a, b, c, d, u, v = (_f(x) for x in (a, b, c, d, u, v))
    return float(((ONE - u) * a + b * u) * (ONE - v) + ((ONE - u) * c + d * u) * v)


@quiet
def triLerp(a, b, c, u, v, w):
    """Math_TriLerp (as the engine computes it)"""
    a, b, c, u, v, w = (_f(x) for x in (a, b, c, u, v, w))
    return float(((ONE - v) * b + c * v) * (ONE - w) + ((ONE - u) * a + b * u) * w)


@quiet
def cubicLerp(y0, y1, y2, y3, t):
    y0, y1, y2, y3, t = (_f(x) for x in (y0, y1, y2, y3, t))
    a = ((y3 - y2) - y0) + y1
    return float(((y0 - y1) - a) * t * t + a * t * t * t + (y2 - y0) * t + y1)


@quiet
def hermiteLerp(y0, y1, y2, y3, frac, tension, bias):
    """Math_HermiteLerp: cubic Hermite through y1..y2 with tension and bias."""
    y0, y1, y2, y3, frac, tension, bias = (_f(x) for x in (y0, y1, y2, y3, frac, tension, bias))
    half = F(0.5)
    t = ONE - tension
    f2 = frac * frac
    f3 = f2 * frac
    m0 = (y1 - y0) * (bias + ONE) * t * half + (ONE - bias) * (y2 - y1) * t * half
    m1 = (y3 - y2) * (ONE - bias) * t * half + (y2 - y1) * (bias + ONE) * t * half
    return float(m0 * ((f3 - (f2 + f2)) + frac) + (((f3 + f3) - f2 * F(3.0)) + ONE) * y1 + m1 * (f3 - f2)
                 + (f2 * F(3.0) - (f3 + f3)) * y2)


def nextPow2(v):
    """Math_NextPow2"""
    x = pyarg.toCInt(pyarg.cint(v) - 1)
    x |= x >> 1
    x |= x >> 2
    x |= x >> 4
    x |= x >> 8
    return pyarg.toCInt((x >> 16 | x) + 1)


def countBits(v):
    return bin(pyarg.masked(v, 32)).count('1')


def signedBits(value, bits):
    """"KK": both masked to 64 bits."""
    value = pyarg.masked(value, 64)
    bits = pyarg.masked(bits, 64)
    if bits > 64:
        err("Only up to 64 bits is currently supported by signedBits. (%d > 64)" % pyarg.toCInt(bits))
    v = value
    if bits != 64:
        # as the original: the sign bit mask is computed with a 32-bit shift
        sign = pyarg.toCInt(1 << (((bits - 1) & 0xffffffff) & 31)) & 0xffffffffffffffff
        if v & sign:
            v = ((v ^ sign) - sign) & 0xffffffffffffffff
    return v - (1 << 64) if v & (1 << 63) else v


def _bitMap(m):
    if m is None or isinstance(m, str):
        err("Invalid bytes/array type specified.")
    try:
        b = bytes(memoryview(m).cast('B'))
    except TypeError:
        err("Invalid bytes/array type specified.")
    if not b:
        err("Bad data.")
    return b


def _transformBits(value, m):
    out = 0
    for i, b in enumerate(m):
        out |= ((value >> (b & 63)) & 1) << i
    return out & 0xffffffffffffffff


def _transformBitsInverse(value, m):
    out = 0
    for i, b in enumerate(m):
        out |= ((value >> i) & 1) << (b & 63)
    return out & 0xffffffffffffffff


def transformBits(value, m):
    return _transformBits(pyarg.masked(value, 64), _bitMap(m))


def transformBitsInverse(value, m):
    return _transformBitsInverse(pyarg.masked(value, 64), _bitMap(m))


def _transformBitsArray(data, size, m, inverse):
    if data is None or isinstance(data, str):
        err("Invalid bytes/array type specified.")
    try:
        src = bytes(memoryview(data).cast('B'))
    except TypeError:
        err("Invalid bytes/array type specified.")
    m = _bitMap(m)
    size = pyarg.masked(size, 32)
    if not src or not 1 <= size <= 8 or len(src) % size:
        err("Bad data.")
    fn = _transformBitsInverse if inverse else _transformBits
    out = bytearray()
    for i in range(0, len(src), size):
        v = int.from_bytes(src[i:i + size], 'little')
        out += (fn(v, m) & ((1 << (8 * size)) - 1)).to_bytes(size, 'little')
    return bytes(out)


def transformBitsArray(data, size, m):
    return _transformBitsArray(data, size, m, False)


def transformBitsInverseArray(data, size, m):
    return _transformBitsArray(data, size, m, True)


@quiet
def planeFromPoints(a, b, c):
    """Math_PlaneFromPoints: (normal, d) with d = -dot(normal, a)."""
    a, b, c = (_arg(readVec3, v, BAD_VECTOR) for v in (a, b, c))
    x = (c[1] - b[1]) * (a[2] - b[2]) - (c[2] - b[2]) * (a[1] - b[1])
    y = (c[2] - b[2]) * (a[0] - b[0]) - (c[0] - b[0]) * (a[2] - b[2])
    z = (c[0] - b[0]) * (a[1] - b[1]) - (c[1] - b[1]) * (a[0] - b[0])
    length = np.sqrt(y * y + x * x + z * z)
    if length != 0.0:
        inv = ONE / length
        x, y, z = x * inv, y * inv, z * inv
    return newVec4([x, y, z, -(x * a[0] + y * a[1] + z * a[2])])


def _cubicBezier(p, t):
    out = []
    for k in range(3):
        c1 = (p[1][k] - p[0][k]) * F(3.0)
        c2 = (p[2][k] - p[1][k]) * F(3.0) - c1
        out.append((((p[3][k] - p[0][k]) - c1) - c2) * t * t * t + c2 * t * t + t * c1 + p[0][k])
    return out


@quiet
def cubicBezier3D(points, t):
    """Math_CubicBezier3D: point on the cubic Bezier p0..p3."""
    message = "Invalid list parameter. (4 points required)"
    try:
        n = len(points)
    except TypeError:
        n = -1
    if n != 4:
        err(message)
    pts = [_arg(readVec3, points[i], message) for i in range(4)]
    return newVec3(_cubicBezier(pts, _f(t)))


def _bezierPoints(lst):
    points = []
    for item in lst:
        v = readVec3(item)
        if v is None:
            sys.stdout.write("WARNING: Encountered bad item in vector list!\n")
            v = [ZERO] * 3
        points.append(v)
    return points


@quiet
def bezier3D(points, frac):
    """Math_Bezier3D: point on the Bezier curve with the given control points."""
    if not isinstance(points, (list, tuple)) or not len(points):
        err("Invalid list parameter")
    pts = _bezierPoints(points)
    frac = _f(frac)
    out = [ZERO] * 3
    n = len(pts) - 1
    omt = ONE - frac
    p = np.power(omt, F(n))
    tpow = ONE
    for i in range(n + 1):
        w = p * tpow
        tpow = tpow * frac
        p = p / omt
        a, b, c = n, i, n - i
        while a >= 1:
            w = w * F(a)
            a -= 1
            if b > 1:
                w = w / F(b)
                b -= 1
            if c > 1:
                w = w / F(c)
                c -= 1
        pt = pts[i]
        out[0] = w * pt[0] + out[0]
        out[1] = out[1] + w * pt[1]
        out[2] = out[2] + w * pt[2]
    return newVec3(out)


@quiet
def bezierTangent3D(points, t):
    """Math_BezierTangent3D: normalized tangent of the cubic Bezier p0..p3."""
    if not isinstance(points, (list, tuple)) or len(points) != 4:
        err("Invalid list parameter. (4 points required)")
    p = _bezierPoints(points)
    t = _f(t)
    out = []
    for k in range(3):
        a = p[1][k] * F(3.0)
        b = p[0][k] * F(3.0)
        c = (p[2][k] * F(3.0) - p[1][k] * F(6.0)) + b
        out.append((((p[3][k] - p[2][k] * F(3.0)) + a) - p[0][k]) * F(3.0) * t * t + (c + c) * t + (a - b))

    def nonzero(v):
        return v[0] != 0.0 or v[1] != 0.0 or v[2] != 0.0

    if vecNorm(out) == 0.0 and (nonzero(p[0]) or nonzero(p[3])):
        a = _cubicBezier(p, t)
        if t <= 0.5:
            b = _cubicBezier(p, t + F(0.01))
            out = [b[0] - a[0], b[1] - a[1], b[2] - a[2]]
        else:
            b = _cubicBezier(p, t - F(0.01))
            out = [a[0] - b[0], a[1] - b[1], a[2] - b[2]]
        vecNorm(out)
    return newVec3(out)


def morton2D(x, y):
    """Math_Morton2D: interleaves the low 16 bits of x (odd bits) and y (even bits)."""
    def spread(v):
        v &= 0xffffffff
        v = ((v << 8) ^ v) & 0x00ff00ff
        v = ((v << 4) ^ v) & 0x0f0f0f0f
        v = ((v << 2) ^ v) & 0x33333333
        return ((v << 1) ^ v) & 0x55555555

    return pyarg.toCInt(spread(pyarg.cint(y)) + spread(pyarg.cint(x)) * 2)


def log2(v):
    """Math_Log2D"""
    v = pyarg.double(v)
    if v == 0:
        return -math.inf
    if v < 0 or math.isnan(v):
        return math.nan
    return math.log(v) * (1.0 / math.log(2.0))


def getMFFP(v):
    """Motorola Fast Floating Point bits to an IEEE float."""
    v = pyarg.masked(v, 32)
    c = (v + v) & 0xffffffff
    if c:
        c ^= 0x80
        low = c & 0xff
        low = ((low - 256 if low & 0x80 else low) >> 1) & 0xff
        d = (c & 0xffffff00) | low
        low = (d + 0x7e) & 0xff
        c = (d & 0xffffff00) | low
        c = ((c << 23) | (c >> 9)) & 0xffffffff
    return float(pyarg.bitsf32(c))


def encodeMFFP(f):
    """IEEE float to Motorola FFP bits (0 for zero, denormals, inf and NaN)."""
    b = pyarg.f32bits(pyarg.double(f))
    if b == 0 or b & 0x7f800000 == 0 or b & 0x7f800000 == 0x7f800000:
        return 0

    def rotl(x, n):
        return ((x << n) | (x >> (32 - n))) & 0xffffffff

    d = rotl(rotl(b, 16), 32 - 7) ^ 0x80
    c = (d & 0xffffff00) | ((d + d) & 0xff)
    d = (c & 0xffffff00) | ((c + 5) & 0xff)
    return rotl(d ^ 0x80, 31)


def encodeFloatBits(bits, frac, exp, sign, dfrac, dexp, dsign):
    """Math_EncodeFloatBitsFromBits: converts a float with the given fraction/exponent/sign bit
    counts to another layout. A zero exponent gives 0; the exponent is clamped to the
    destination range; no other IEEE special cases are handled."""
    M = 0xffffffffffffffff

    def shl(v, n):
        return (v << (n & 63)) & M

    def shr(v, n):
        return (v & M) >> (n & 63)

    def s64(v):
        v &= M
        return v - (1 << 64) if v & (1 << 63) else v

    half = s64(shl(1, (dexp - 1) & M))
    mant = (shl(1, frac) - 1) & M & bits
    e = shr(bits, frac) & ((shl(1, exp) - 1) & M)
    if e == 0:
        return 0
    unbiased = s64(s64(e - shl(1, (exp - 1) & M)) + 1)
    v = max(-(half - 1), unbiased)
    if half < v:
        v = half
    if dfrac < frac:
        mant = shr(mant, (frac - dfrac) & M)
    else:
        mant = shl(mant, (dfrac - frac) & M)
    s = 0 if (shr(bits, (exp + frac) & M) & ((shl(1, sign) - 1) & M)) == 0 or sign == 0 or dsign == 0 else 1
    return shl((v + half - 1) & M, dfrac) | shl(s, (dfrac + dexp) & M) | mant


def getArbitraryFloat(bits, frac, exp, sign):
    bits, frac, exp, sign = (pyarg.masked(v, 32) for v in (bits, frac, exp, sign))
    return float(pyarg.bitsf32(encodeFloatBits(bits, frac, exp, sign, 23, 8, 1)))


def encodeArbitraryFloat(v, frac, exp, sign):
    """Encodes a float into a layout with the given fraction/exponent/sign bit counts."""
    bits = pyarg.f32bits(pyarg.double(v))
    frac, exp, sign = (pyarg.masked(x, 32) for x in (frac, exp, sign))
    return encodeFloatBits(bits, 23, 8, 1, frac, exp, sign) & 0xffffffff


def nybbleSwap(data):
    """Swaps the nybbles of every byte; returns bytes."""
    if not isinstance(data, (bytes, bytearray)):
        # Noesis sets "Invalid bytes/array type specified." and then overwrites it
        err("Bad argument.")
    return bytes(((b << 4) | (b >> 4)) & 0xff for b in data)


def lerpSamples(pairs, count):
    """Samples (time, value) pairs at the integer times 0..count-1, interpolating linearly and
    holding the first/last value outside the covered range. None for an empty list."""
    count = pyarg.masked(count, 32)
    if not isinstance(pairs, (list, tuple)):
        err("Type is not a list")
    if not pairs:
        return None
    samples = []
    for pair in pairs:
        if not isinstance(pair, (list, tuple)):
            err("time-value pair is not a list object")
        if len(pair) != 2:
            err("time-value pair does not have 2 objects")
        samples.append((pyarg.double(pair[0]), pyarg.double(pair[1])))
    n = len(samples)
    if n == 1:
        return [samples[0][1]] * count
    samples.sort(key=lambda s: s[0])
    out, j = [], 0
    for i in range(count):
        t = float(i)
        while j + 1 < n and not t <= samples[j + 1][0]:
            j += 1
        t0, v0 = samples[j]
        if (t0 <= t or j != 0) and j < n - 1:
            t1, v1 = samples[j + 1]
            frac = 0.0 if t1 - t0 <= 0.0 else (t - t0) / (t1 - t0)
            out.append((v1 - v0) * frac + v0)
        else:
            out.append(v0)
    return out


# --- byte arrays ---

def _buffer(data, message):
    if data is None or isinstance(data, str):
        err(message)
    try:
        return bytes(memoryview(data).cast('B'))
    except TypeError:
        err(message)


def swapEndianArray(data, count, offset=0, stride=0):
    """Reverses each `count`-byte element every `stride` bytes from `offset`; returns a copy."""
    # Noesis sets "Invalid bytes/array type specified." and then overwrites it
    src = _buffer(data, "Bad params.")
    count, offset, stride = pyarg.cint(count), pyarg.cint(offset), pyarg.cint(stride)
    if count < 0 or not src or offset < 0 or stride < 0:
        err("Bad params.")
    out = bytearray(src)
    stride = max(stride, count)
    if count == 0 or len(src) < count:
        return out
    at = offset
    while at + count <= len(src):
        out[at:at + count] = src[at:at + count][::-1]
        at += stride
    return out


def deinterleaveBytes(data, offset, size, stride):
    """`size` bytes every `stride` bytes from `offset`, packed."""
    src = _buffer(data, "Buffer object not a bytearray.")
    offset, size, stride = pyarg.cint(offset), pyarg.cint(size), pyarg.cint(stride)
    if len(src) < size or len(src) < stride:
        err("Buffer not large enough to house a single element.")
    if size > stride:
        err("Size of element cannot be larger than stride between elements.")
    offset, size = max(offset, 0), max(size, 0)
    out = bytearray()
    at = offset
    while at + size <= len(src):
        out += src[at:at + size]
        at += max(stride, 1)
    return out


def interleaveUniformBytes(data, size, count):
    """As the original implements it (despite its docstring): the input is rows of `count`
    elements of `size` bytes; the output is `count` planar arrays, the j-th holding element j
    of every row."""
    src = _buffer(data, "Buffer object not a bytearray.")
    size, count = max(pyarg.cint(size), 0), max(pyarg.cint(count), 0)
    row = size * count
    if row == 0 or len(src) // row == 0:
        err("Buffer not large enough for a single slice of data.")
    rows = len(src) // row
    out = bytearray(rows * row)
    for r in range(rows):
        for j in range(count):
            frm = (r * count + j) * size
            to = (j * rows + r) * size
            out[to:to + size] = src[frm:frm + size]
    return out
