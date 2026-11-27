"""noesis.getCharSplineSet and rapi.splineToMeshBuffers."""
import math
import struct

import pytest

import noesis
import rapi
from inc_noesis import NoeMat43, NoeSpline, NoeSplineKnot, NoeSplineSet, NoeVec3


def test_char_spline_set():
    s = noesis.getCharSplineSet(ord("A"))
    assert type(s) is NoeSplineSet
    assert len(s.splines) == 2
    spline = s.splines[0]
    assert type(spline) is NoeSpline and type(spline.knots[0]) is NoeSplineKnot
    assert len(spline.knots) == 8
    # the set's bounds enclose every knot
    for sp in s.splines:
        for k in sp.knots:
            assert all(s.mins[i] - 1e-4 <= k.pos[i] <= s.maxs[i] + 1e-4 for i in range(3))
    assert s.mins[0] == pytest.approx(-29.9727, abs=1e-3) and s.maxs[0] == pytest.approx(29.9727, abs=1e-3)
    # glyphs differ per character; the character is truncated to a byte
    assert len(noesis.getCharSplineSet(ord("O")).splines) != 0
    assert noesis.getCharSplineSet(ord("A") + 256).mins == s.mins


def test_char_spline_set_placeholder():
    # characters without a glyph: one spline with no knots spanning -20..20 on x
    s = noesis.getCharSplineSet(1)
    assert len(s.splines) == 1 and len(s.splines[0].knots) == 0
    assert tuple(s.mins) == (-20.0, 0.0, 0.0) and tuple(s.maxs) == (20.0, 0.0, 0.0)


def line_spline():
    knots = [NoeSplineKnot(NoeVec3((0, 0, 0)), NoeVec3((0, 0, 0)), NoeVec3((5, 0, 0))),
             NoeSplineKnot(NoeVec3((10, 0, 0)), NoeVec3((5, 0, 0)), NoeVec3((10, 0, 0)))]
    return NoeSpline(knots, None, None, 0)


def vertices(vbuf):
    floats = struct.unpack("<%df" % (len(vbuf) // 4), vbuf)
    return [floats[i:i + 8] for i in range(0, len(floats), 8)]  # position, normal, uv


def test_spline_to_mesh_buffers_tube():
    v, i = rapi.splineToMeshBuffers(line_spline(), NoeMat43(), 0, 1.0, 2.0, 1)
    assert type(v) is bytearray and type(i) is bytearray
    verts = vertices(v)
    # step 1.0: a ring at each end, subdivs * 4 vertices per ring
    assert len(verts) == 8
    for vx in verts:
        pos, nrm = vx[0:3], vx[3:6]
        assert pos[0] == pytest.approx(0.0, abs=1e-5) or pos[0] == pytest.approx(10.0, abs=1e-5)
        assert math.hypot(pos[1], pos[2]) == pytest.approx(2.0, abs=1e-5)
        assert math.sqrt(sum(c * c for c in nrm)) == pytest.approx(1.0, abs=1e-5)
        assert nrm[0] == pytest.approx(0.0, abs=1e-5)
    indices = struct.unpack("<%di" % (len(i) // 4), i)
    assert len(indices) == 4 * 2 * 3 and max(indices) == 7
    # reversed winding
    _, i2 = rapi.splineToMeshBuffers(line_spline(), NoeMat43(), 1, 1.0, 2.0, 1)
    flipped = struct.unpack("<%di" % (len(i2) // 4), i2)
    assert [flipped[t:t + 3] for t in range(0, 24, 3)] == [indices[t:t + 3][::-1] for t in range(0, 24, 3)]


def test_spline_to_mesh_buffers_subdivisions_steps_and_transform():
    v, _ = rapi.splineToMeshBuffers(line_spline(), NoeMat43(), 0, 0.25, 1.0, 2)
    verts = vertices(v)
    # 5 rings of 8
    assert len(verts) == 40
    # rings at the cubic bezier 0, 5, 5, 10 (positions and the knots' out/in vectors as
    # control points) every 0.25
    bez = [3 * (1 - t) ** 2 * t * 5 + 3 * (1 - t) * t * t * 5 + t ** 3 * 10 for t in (0, 0.25, 0.5, 0.75, 1)]
    assert sorted({round(vx[0], 3) for vx in verts}) == pytest.approx(bez, abs=1e-3)
    mat = NoeMat43()
    mat[3] = NoeVec3((0.0, 100.0, 0.0))
    v, _ = rapi.splineToMeshBuffers(line_spline(), mat, 0, 1.0, 1.0, 1)
    assert all(math.hypot(vx[1] - 100.0, vx[2]) == pytest.approx(1.0, abs=1e-4) for vx in vertices(v))


def test_spline_to_mesh_buffers_without_knots():
    assert rapi.splineToMeshBuffers(NoeSpline([], [0, 0, 0], [0, 0, 0], 0), NoeMat43(), 0, 1.0, 1.0, 1) is None
    assert rapi.splineToMeshBuffers(object(), NoeMat43(), 0, 1.0, 1.0, 1) is None
