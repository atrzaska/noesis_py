"""Splines: the glyphs behind noesis.getCharSplineSet (Noesis64.exe Noesis_GetCharSplineSet;
char_splines.bin is the engine's static glyph table, extracted by openoesis'
tools/extract_char_splines.py) and Noesis_SplineToMeshBuffers behind
rapi.splineToMeshBuffers (noesis.dll 18006a120), ported from openoesis' splines.rs in 32-bit
float."""
import os
import struct
import sys

import numpy as np

from noesis.mathops import F, ONE, ZERO, quiet

_DATA = None


def _data():
    global _DATA
    if _DATA is None:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "char_splines.bin"), "rb") as f:
            _DATA = f.read()
    return _DATA


class Spline:
    def __init__(self, knots, flags, mins, maxs):
        self.knots = knots  # [(pos, inVec, outVec)] of float32 triples
        self.flags = flags
        self.mins = mins
        self.maxs = maxs


def charSplines(c):
    """The glyph for `c` (truncated to a byte as the engine's char parameter); characters
    without one get the engine's placeholder, a single spline with no knots spanning -20..20
    on x."""
    c &= 0xff
    data = _data()
    at = 0

    def u32():
        nonlocal at
        v = struct.unpack_from("<I", data, at)[0]
        at += 4
        return v

    def vec3():
        nonlocal at
        v = list(struct.unpack_from("<3f", data, at))
        at += 12
        return v

    for ch in range(128):
        count = u32()
        splines = []
        for _ in range(count):
            nknots = u32()
            flags = struct.unpack("<i", struct.pack("<I", u32()))[0]
            mins, maxs = vec3(), vec3()
            knots = [(vec3(), vec3(), vec3()) for _ in range(nknots)]
            splines.append(Spline(knots, flags, mins, maxs))
        if ch == c and count > 0:
            return splines
    return [Spline([], 0, [-20.0, 0.0, 0.0], [20.0, 0.0, 0.0])]


def getCharSplineSet(c):
    """A NoeSplineSet of the character's glyph; its bounds are the first spline's expanded by
    the others (Math_ExpandBounds)."""
    from noesis import pyarg

    inc = sys.modules["inc_noesis"]
    splines = charSplines(pyarg.cint(c))
    out = []
    for s in splines:
        knots = tuple(inc.NoeSplineKnot(tuple(p), tuple(i), tuple(o)) for p, i, o in s.knots)
        out.append(inc.NoeSpline(knots, tuple(s.mins), tuple(s.maxs), s.flags))
    mins, maxs = list(splines[0].mins), list(splines[0].maxs)
    for s in splines[1:]:
        for k in range(3):
            if s.mins[k] < mins[k]:
                mins[k] = s.mins[k]
            if maxs[k] < s.maxs[k]:
                maxs[k] = s.maxs[k]
    return inc.NoeSplineSet(tuple(out), tuple(mins), tuple(maxs))


# --- Noesis_SplineToMeshBuffers ---

def _normalize(v):
    length = np.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
    if length != 0.0:
        s = ONE / length
        v[:] = [v[0] * s, v[1] * s, v[2] * s]
    return length


def _cross(a, b):
    return [b[2] * a[1] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - b[0] * a[1]]


def _dot(a, b):
    return a[1] * b[1] + a[0] * b[0] + a[2] * b[2]


THREE, SIX, TWO = F(3.0), F(6.0), F(2.0)


def _bezier(p0, p1, p2, p3, t):
    out = []
    for k in range(3):
        c = (p1[k] - p0[k]) * THREE
        b = (p2[k] - p1[k]) * THREE - c
        a = ((p3[k] - p0[k]) - c) - b
        out.append(a * t * t * t + b * t * t + c * t + p0[k])
    return out


def _bezierTangent(p0, p1, p2, p3, t):
    out = []
    for k in range(3):
        a, b, c, d = p0[k], p1[k], p2[k], p3[k]
        out.append(((c * THREE - b * SIX) + a * THREE) * TWO * t + (((d - c * THREE) + b * THREE) - a) * THREE * t * t
                   + (b * THREE - a * THREE))
    if _normalize(out) == 0.0 and (any(v != 0.0 for v in p0) or any(v != 0.0 for v in p3)):
        at = _bezier(p0, p1, p2, p3, t)
        if t > 0.5:
            frm, to = _bezier(p0, p1, p2, p3, t - F(0.01)), at
        else:
            frm, to = at, _bezier(p0, p1, p2, p3, t + F(0.01))
        out = [to[0] - frm[0], to[1] - frm[1], to[2] - frm[2]]
        _normalize(out)
    return out


def _matMul(a, b):
    """180073980"""
    o = [ZERO] * 12
    o[0] = a[0] * b[0] + b[3] * a[1] + a[2] * b[6]
    o[1] = b[4] * a[1] + b[1] * a[0] + a[2] * b[7]
    o[2] = a[0] * b[2] + a[1] * b[5] + b[8] * a[2]
    o[9] = b[10] * a[1] + a[0] * b[9] + a[2] * b[11] + a[9]
    o[3] = a[3] * b[0] + a[4] * b[3] + a[5] * b[6]
    o[4] = a[3] * b[1] + a[4] * b[4] + a[5] * b[7]
    o[5] = a[4] * b[5] + a[3] * b[2] + b[8] * a[5]
    o[10] = b[10] * a[4] + a[3] * b[9] + b[11] * a[5] + a[10]
    o[6] = a[7] * b[3] + b[0] * a[6] + a[8] * b[6]
    o[7] = b[1] * a[6] + a[7] * b[4] + a[8] * b[7]
    o[8] = a[7] * b[5] + b[2] * a[6] + b[8] * a[8]
    o[11] = a[7] * b[10] + a[6] * b[9] + a[8] * b[11] + a[11]
    return o


IDENTITY = [F(v) for v in (1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0)]


def _axisRotation(angle, axis):
    """180073710: sin/cos evaluated in double, then rounded."""
    s, c = F(np.sin(float(angle))), F(np.cos(float(angle)))
    z, o = ZERO, ONE
    if axis == 0:
        return [o, z, z, z, c, -s, z, s, c, z, z, z]
    if axis == 1:
        return [c, z, -s, z, o, z, s, z, c, z, z, z]
    return [c, -s, z, s, c, z, z, z, o, z, z, z]


def _rotate(mat, angle, x, y, z):
    k = F(angle) * F(0.017453292)
    rot = list(IDENTITY)
    if x != 0.0:
        rot = _axisRotation(k * F(x), 0)
    if y != 0.0:
        r = _axisRotation(k * F(y), 1)
        rot = r if x == 0.0 and z == 0.0 else _matMul(r, rot)
    if z != 0.0:
        r = _axisRotation(k * F(z), 2)
        rot = r if x == 0.0 and y == 0.0 else _matMul(r, rot)
    return _matMul(mat, rot)


def _transformPoint(m, p):
    return [m[1] * p[1] + m[0] * p[0] + m[2] * p[2] + m[9], m[4] * p[1] + m[3] * p[0] + m[5] * p[2] + m[10],
            m[7] * p[1] + m[6] * p[0] + m[8] * p[2] + m[11]]


def _transformNormal(m, p):
    return [m[1] * p[1] + m[0] * p[0] + m[2] * p[2], m[4] * p[1] + m[3] * p[0] + m[5] * p[2],
            m[7] * p[1] + m[6] * p[0] + m[8] * p[2]]


def _last(spline, i):
    """Noesis_SplineLastPos / SplineLastOut: the start of the segment ending at knot `i`."""
    if i > 0:
        return spline.knots[i - 1][0], spline.knots[i - 1][2]
    if spline.flags & 1 == 0:
        return spline.knots[0][1], spline.knots[0][1]
    k = spline.knots[-1]
    return k[0], k[2]


@quiet
def splineToMesh(splines, transform, step, size, subdivs, withUvs=True):
    """A tube of `subdivs * 4` vertices per ring (subdivs clamped to 1..90) around each spline,
    sampled every `step` (clamped to 0.0001..1) of each segment and skipping samples that moved
    less than 0.01 on every axis. Returns (vertices [pos, normal, uv] as 8 float32s, indices)."""
    verts, idx = [], []
    step = F(step)
    size = F(size)
    step = F(0.0001) if step <= 0.0001 else step
    step = ONE if 1.0 <= step else step
    subdivs = max(1, min(90, subdivs))
    ring = subdivs * 4
    ringAngle = F(90.0) / F(subdivs)
    fixup = _rotate(_rotate(IDENTITY, 90.0, 1.0, 0.0, 0.0), 90.0, 0.0, 1.0, 0.0)
    ringStep = _rotate(IDENTITY, ringAngle, 0.0, 1.0, 0.0)
    uScale = ringAngle / F(360.0)
    havePrev, prev, prevRing = False, [ZERO] * 3, -1
    for spline in splines:
        n = len(spline.knots)
        if n < 2:
            continue
        dist = ZERO
        lp, lo = _last(spline, 0)
        t0 = _bezierTangent(lp, lo, spline.knots[1][1], spline.knots[1][0], ONE)
        up = [ZERO, ZERO, ONE]
        if _dot(t0, up) > 0.9:
            up = [ZERO, ONE, ZERO]
        side = _cross(t0, up)
        binorm = _cross(t0, side)
        _normalize(side)
        _normalize(binorm)
        for i in range(n):
            pp, po = _last(spline, i)
            pos, inVec, _ = spline.knots[i]
            if all(pp[k].tobytes() == pos[k].tobytes() for k in range(3)):
                continue
            t = ZERO
            while True:
                p = _bezier(pp, po, inVec, pos, t)
                if not havePrev or any(not (0.01 > abs(prev[k] - p[k])) for k in range(3)):
                    if havePrev:
                        d = [prev[0] - p[0], prev[1] - p[1], prev[2] - p[2]]
                        dist = dist + np.sqrt(d[0] * d[0] + d[1] * d[1] + d[2] * d[2])
                    havePrev, prev = True, p
                    tan = _bezierTangent(pp, po, inVec, pos, t)
                    n1 = _cross(binorm, tan)
                    n2 = _cross(tan, n1)
                    _normalize(n1)
                    _normalize(n2)
                    binorm = n2
                    frame = [tan[0], tan[1], tan[2], -n2[0], -n2[1], -n2[2], -n1[0], -n1[1], -n1[2], ZERO, ZERO, ZERO]
                    mat = _matMul(fixup, frame)
                    cur = len(verts)
                    for j in range(ring):
                        row0 = mat[0:3]
                        vp = [row0[0] * size + p[0], row0[1] * size + p[1], row0[2] * size + p[2]]
                        nrm = row0
                        if transform is not None:
                            vp, nrm = _transformPoint(transform, vp), _transformNormal(transform, row0)
                        u = F(j) * uScale * TWO
                        if u > 1.0:
                            u = TWO - u
                        v = dist / (size * F(4.0))
                        verts.append([vp[0], vp[1], vp[2], nrm[0], nrm[1], nrm[2], u, v])
                        mat = _matMul(ringStep, mat)
                    if prevRing >= 0:
                        for k in range(1, ring + 1):
                            a = k % ring + prevRing
                            b = cur - 1 + k
                            idx += [a, b, b + (prevRing - cur), k % ring + cur, b, a]
                    prevRing = cur
                t = t + step
                if not 1.0 >= t:
                    break
        if spline.flags & 1 and prevRing >= 0:
            last = prevRing
            if withUvs:
                start = len(verts)
                for k in range(1, ring + 1):
                    a = last + k % ring
                    b = start - 1 + k
                    c = last - 1 + k
                    idx += [a, b, c, k % ring + start, b, a]
                    src = verts[c]
                    v = list(verts[k - 1])
                    frac = F(np.fmod(src[7], ONE))
                    v[6], v[7] = src[6], src[7]
                    if frac > 0.0:
                        v[7] = src[7] - frac if 0.5 > frac else src[7] + (ONE - frac)
                    verts.append(v)
            else:
                for k in range(1, ring + 1):
                    a = last + k % ring
                    idx += [a, k - 1, last + k - 1, k % ring, k - 1, a]
    return verts, idx
