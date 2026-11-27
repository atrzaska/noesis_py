"""rpgeo processing passes: rpgFlatNormals (rapi/rpgeo.py), and commits without index data. The
first cases are ported from openoesis' tests/test_rpgeo_state.py and test_rpgeo_commit.py; the
rest check the engine behaviour openoesis ports (rpgeo_ops.rs: noesis.dll 180004d20 with
SMNRMPARM flag 1) on noesis_py's per-commit meshes."""
import struct

import numpy as np
import pytest

import inc_noesis
import noesis
import rapi
from openoesis import model

F32 = np.float32


def floats(*values):
    return struct.pack("<%df" % len(values), *values)


def ushorts(*values):
    return struct.pack("<%dH" % len(values), *values)


# a unit quad in the xy plane: 0 (0,0), 1 (1,0), 2 (0,1), 3 (1,1)
QUAD = floats(0, 0, 0, 1, 0, 0, 0, 1, 0, 1, 1, 0)


def bindQuad():
    rapi.rpgBindPositionBuffer(QUAD, noesis.RPGEODATA_FLOAT, 12)


def commit(indices, prim=noesis.RPGEO_TRIANGLE, plotMap=1):
    rapi.rpgCommitTriangles(ushorts(*indices), noesis.RPGEODATA_USHORT, len(indices), prim, plotMap)


def meshes():
    return rapi.rpgConstructModel().meshes


def mesh0():
    return meshes()[0]


def vecs(lst):
    return [tuple(v) for v in lst]


def tris(mesh):
    i = mesh.indices
    return [tuple(i[k:k + 3]) for k in range(0, len(i), 3)]


def positionsOfTris(mesh):
    p = vecs(mesh.positions)
    return [tuple(p[v] for v in t) for t in tris(mesh)]


# --- commits without index data ---

def test_none_index_data_draws_vertices_in_order(rpg):
    rapi.rpgBindPositionBuffer(floats(0, 0, 0, 1, 1, 0, 2, 4, 0, 3, 9, 0), noesis.RPGEODATA_FLOAT, 12)
    rapi.rpgCommitTriangles(None, noesis.RPGEODATA_USHORT, 4, noesis.RPGEO_TRIANGLE_STRIP)
    m = mesh0()
    assert len(m.positions) == 4
    assert model.meshArrays(m)["triangles"].tolist() == [0, 1, 2, 2, 1, 3]


def test_none_index_data_ignores_the_index_type(rpg):
    bindQuad()
    rapi.rpgCommitTriangles(None, 99, 3, noesis.RPGEO_TRIANGLE)
    assert tris(mesh0()) == [(0, 1, 2)]


# --- rpgFlatNormals ---

def test_flat_normals(rpg):
    bindQuad()
    commit([0, 1, 2, 1, 3, 2])
    rapi.rpgFlatNormals()
    assert vecs(mesh0().normals) == [(0, 0, 1)] * 4


def test_flat_normals_are_the_engine_plane_normal():
    """(p2 - p1) x (p0 - p1), normalized twice in float32: as noesis.planeFromPoints + normalize."""
    rng = np.random.default_rng(7)
    corners = (rng.random((50, 3, 3), dtype=np.float32) - 0.5) * 100
    rapi.rpgCreateContext()
    rapi.rpgBindPositionBuffer(corners.tobytes(), noesis.RPGEODATA_FLOAT, 12)
    rapi.rpgCommitTriangles(None, noesis.RPGEODATA_INT, 150, noesis.RPGEO_TRIANGLE)
    rapi.rpgFlatNormals()
    got = model.meshArrays(mesh0())["normals"].reshape(50, 3, 3)
    for c, n in zip(corners, got):
        p = noesis.planeFromPoints(*(inc_noesis.NoeVec3(v.tolist()) for v in c))
        want = np.array(p.vec4[:3]) / np.linalg.norm(p.vec4[:3])
        np.testing.assert_allclose(n, [want] * 3, rtol=0, atol=2e-7)


def test_flat_normals_shared_corners_keep_the_last_triangle(rpg):
    # two triangles sharing vertices 1 and 2: one faces +z, the other (folded up) +y-ish
    rapi.rpgBindPositionBuffer(floats(0, 0, 0, 1, 0, 0, 0, 1, 0, 1, 1, 1), noesis.RPGEODATA_FLOAT, 12)
    commit([0, 1, 2, 2, 1, 3])
    rapi.rpgFlatNormals()
    n = model.meshArrays(mesh0())["normals"]
    assert n[0].tolist() == [0, 0, 1]
    s = float(F32(1) / np.sqrt(F32(3)))
    for v in (1, 2, 3):
        assert n[v].tolist() == pytest.approx([-s, -s, s], abs=1e-6)


def test_flat_normals_per_commit(rpg):
    # each commit has its own vertices, even from the same bound buffer
    rapi.rpgBindPositionBuffer(floats(0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1), noesis.RPGEODATA_FLOAT, 12)
    commit([0, 1, 2])
    commit([0, 2, 3])
    rapi.rpgFlatNormals()
    a, b = meshes()
    assert vecs(a.normals)[0] == (0, 0, 1)
    assert vecs(b.normals)[0] == (1, 0, 0)
    # vertices the commit does not use keep 0 (or their bound normal)
    assert vecs(a.normals)[3] == (0, 0, 0)


def test_flat_normals_replace_bound_normals_of_used_vertices(rpg):
    bindQuad()
    rapi.rpgBindNormalBuffer(floats(*[1, 0, 0] * 4), noesis.RPGEODATA_FLOAT, 12)
    commit([0, 1, 2])
    m = mesh0()
    assert vecs(m.normals)[0] == (1, 0, 0)  # read (and cached) before the pass
    rapi.rpgFlatNormals()
    assert vecs(m.normals) == [(0, 0, 1)] * 3 + [(1, 0, 0)]


def test_flat_normals_of_strips(rpg):
    bindQuad()
    commit([0, 1, 2, 3], noesis.RPGEO_TRIANGLE_STRIP)
    rapi.rpgFlatNormals()
    assert vecs(mesh0().normals) == [(0, 0, 1)] * 4
