"""rapi.splineToMeshBuffers, read as NoesisPython does (ported from openoesis' splines.rs)."""
import struct

from noesis import pyarg
from noesis.mathops import F, readMat43, readVec3
from noesis.splines import Spline, splineToMesh


def _knotVec(knot, name):
    """A knot vector; missing or unreadable ones stay zero."""
    try:
        v = readVec3(getattr(knot, name))
    except Exception:
        v = None
    return v if v is not None else [F(0.0)] * 3


def splineToMeshBuffers(spline, transform, flip, step, size, subdivs):
    """(vertex bytearray: position, normal, uv as floats; index bytearray: int triangles), or
    None for a spline without knots."""
    try:
        mat = readMat43(transform)
    except Exception:
        mat = None
    knots = getattr(spline, "knots", None)
    if not isinstance(knots, (list, tuple)) or not knots:
        return None
    try:
        flags = int(getattr(spline, "flags", 0))
    except (TypeError, ValueError):
        flags = 0
    knots = [(_knotVec(k, "pos"), _knotVec(k, "inVec"), _knotVec(k, "outVec")) for k in knots]
    # the wrapper leaves the spline bounds zero
    verts, idx = splineToMesh([Spline(knots, flags, [0.0] * 3, [0.0] * 3)], mat, pyarg.f32(pyarg.double(step)),
                              pyarg.f32(pyarg.double(size)), pyarg.cint(subdivs))
    if not verts:
        return None
    vbytes = struct.pack("<%df" % (len(verts) * 8), *(float(c) for v in verts for c in v))
    if not idx:
        ibytes = bytes(4)
    elif pyarg.cint(flip) == 0:
        ibytes = struct.pack("<%di" % len(idx), *idx)
    else:
        tris = [i for t in range(0, len(idx), 3) for i in reversed(idx[t:t + 3])]
        ibytes = struct.pack("<%di" % len(tris), *tris)
    return bytearray(vbytes), bytearray(ibytes)
