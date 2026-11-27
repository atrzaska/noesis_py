"""rpgeo processing passes: rpgFlatNormals and rpgOptimize (rapi/rpgeo.py), and commits without
index data: the engine behaviour openoesis ports (rpgeo_ops.rs: noesis.dll 180004d20 with
SMNRMPARM flag 1, 18000d6d0) beyond openoesis' own cases (test_rpgeo_state.py)."""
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
    assert model.meshArrays(m)["triangles"].tolist() == [0, 1, 2, 3, 2, 1]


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
    # each commit adds its own vertices to the pool, even from the same bound buffer
    rapi.rpgBindPositionBuffer(floats(0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1), noesis.RPGEODATA_FLOAT, 12)
    commit([0, 1, 2])
    commit([0, 2, 3])
    rapi.rpgFlatNormals()
    (m,) = meshes()  # same name and material: one mesh
    assert vecs(m.normals) == [(0, 0, 1)] * 3 + [(1, 0, 0)] * 3


def test_flat_normals_replace_bound_normals(rpg):
    bindQuad()
    rapi.rpgBindNormalBuffer(floats(*[1, 0, 0] * 4), noesis.RPGEODATA_FLOAT, 12)
    commit([0, 1, 2])
    m = mesh0()
    rapi.rpgFlatNormals()
    # a constructed model keeps what it was built with
    assert vecs(m.normals) == [(1, 0, 0)] * 3
    assert vecs(mesh0().normals) == [(0, 0, 1)] * 3


def test_flat_normals_of_strips(rpg):
    bindQuad()
    commit([0, 1, 2, 3], noesis.RPGEO_TRIANGLE_STRIP)
    rapi.rpgFlatNormals()
    assert vecs(mesh0().normals) == [(0, 0, 1)] * 4


# --- rpgOptimize ---

def test_optimize_welds_duplicates(rpg):
    # without the plot map, as unwelded corners
    rapi.rpgBindPositionBuffer(floats(0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 1, 0, 1, 0, 0, 1, 1, 0), noesis.RPGEODATA_FLOAT, 12)
    rapi.rpgCommitTriangles(None, noesis.RPGEODATA_USHORT, 6, noesis.RPGEO_TRIANGLE)
    rapi.rpgOptimize()
    m = mesh0()
    assert len(m.positions) == 4
    assert positionsOfTris(m) == [((0, 0, 0), (1, 0, 0), (0, 1, 0)), ((0, 1, 0), (1, 0, 0), (1, 1, 0))]


def test_optimize_sorts_by_material(rpg):
    bindQuad()
    for mat, tri in [("b", [0, 1, 2]), ("a", [1, 3, 2]), ("b", [2, 1, 3])]:
        rapi.rpgSetMaterial(mat)
        commit(tri)
    assert [m.matName for m in meshes()] == ["b", "a", "b"]
    rapi.rpgOptimize()
    # grouped in material table order (b was registered first)
    assert [m.matName for m in meshes()] == ["b", "a"]
    b = meshes()[0]
    assert positionsOfTris(b) == [((0, 0, 0), (1, 0, 0), (0, 1, 0)), ((0, 1, 0), (1, 0, 0), (1, 1, 0))]


def test_optimize_material_table_is_case_insensitive(rpg):
    bindQuad()
    for mat in ("B", "a", "b"):
        rapi.rpgSetMaterial(mat)
        commit([0, 1, 2])
    rapi.rpgOptimize()
    # "b" is the table's "B": one class (the mesh takes the first commit's spelling)
    assert [(m.matName, len(tris(m))) for m in meshes()] == [("B", 2), ("a", 1)]


def test_optimize_keeps_names_apart(rpg):
    bindQuad()
    for name in ("x", "y", "x"):
        rapi.rpgSetName(name)
        commit([0, 1, 2])
    rapi.rpgOptimize()
    # equal vertices merge within a class only: a repeated triangle collapses to the same
    # vertices but stays (Noesis keeps duplicate triangles)
    assert [(m.name, len(m.positions), len(tris(m))) for m in meshes()] == [("x", 3, 2), ("y", 3, 1)]


def test_optimize_welds_only_vertices_equal_in_every_attribute(rpg):
    bindQuad()
    rapi.rpgBindUV1Buffer(floats(0, 0, 1, 0, 0, 1, 1, 1), noesis.RPGEODATA_FLOAT, 8)
    commit([0, 1, 2])
    rapi.rpgBindUV1Buffer(floats(0, 0, 1, 0, 0, 0.5, 1, 1), noesis.RPGEODATA_FLOAT, 8)
    commit([2, 1, 3])
    rapi.rpgOptimize()
    m = mesh0()
    # vertex 1 merges (same uv); vertex 2 has another uv in the second commit
    assert len(m.positions) == 5
    assert vecs(m.uvs) == [(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0.5, 0), (1, 1, 0)]
    assert tris(m) == [(0, 1, 2), (3, 1, 4)]


def test_optimize_negative_zero_and_nan(rpg):
    rapi.rpgBindPositionBuffer(floats(0, 0, 0, 1, 0, 0, 0, 1, 0, -0.0, 0, 0, float("nan"), 5, 5, float("nan"), 5, 5),
                               noesis.RPGEODATA_FLOAT, 12)
    commit([0, 1, 2, 3, 1, 2, 4, 1, 2, 5, 1, 2])
    rapi.rpgOptimize()
    m = mesh0()
    # -0 matches 0; a NaN vertex matches nothing, not even an identical one
    assert len(m.positions) == 5
    assert tris(m) == [(0, 1, 2), (0, 1, 2), (3, 1, 2), (4, 1, 2)]


def test_optimize_drops_degenerate_triangles(rpg):
    rapi.rpgBindPositionBuffer(floats(0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 0, 5, 5, 5), noesis.RPGEODATA_FLOAT, 12)
    # (0, 0, 1): a repeated corner; (0, 3, 4): corners 0 and 3 weld; (0, 1, 2) stays
    commit([0, 0, 1, 0, 3, 4, 0, 1, 2])
    rapi.rpgOptimize()
    m = mesh0()
    assert positionsOfTris(m) == [((0, 0, 0), (1, 0, 0), (0, 1, 0))]
    # vertex 4 was added by the dropped triangle and stays in the pool, as in the engine
    assert vecs(m.positions) == [(0, 0, 0), (5, 5, 5), (1, 0, 0), (0, 1, 0)]


def test_optimize_sorts_triangles_by_highest_corner(rpg):
    rapi.rpgBindPositionBuffer(floats(*range(18)), noesis.RPGEODATA_FLOAT, 12)
    commit([3, 4, 5, 0, 1, 2])
    rapi.rpgOptimize()
    # the pool takes the first triangle's corners first; then sorted by highest corner
    assert tris(mesh0()) == [(0, 1, 2), (3, 4, 5)]
    assert vecs(mesh0().positions)[0] == (9, 10, 11)


def test_optimize_keeps_attributes_and_bone_maps(rpg):
    bindQuad()
    rapi.rpgBindColorBuffer(bytes([255, 0, 0, 255] * 4), noesis.RPGEODATA_UBYTE, 4, 4)
    rapi.rpgBindBoneIndexBuffer(bytes([0, 1, 1, 0]), noesis.RPGEODATA_UBYTE, 1, 1)
    rapi.rpgBindBoneWeightBuffer(bytes([255] * 4), noesis.RPGEODATA_UBYTE, 1, 1)
    rapi.rpgSetBoneMap([5, 6])
    commit([0, 1, 2])
    rapi.rpgSetBoneMap([7, 8])
    commit([0, 1, 2])
    rapi.rpgOptimize()
    (m,) = meshes()
    # the bone maps were applied at commit: vertices with other bones are not merged
    assert m.boneMap == []
    assert model.meshArrays(m)["boneIndices"].tolist() == [[5], [6], [6], [7], [8], [8]]
    assert vecs(m.colors) == [(1, 0, 0, 1)] * 6


def test_optimize_index_limit():
    # 20000 separate triangles, then one joining vertex 0 to two new ones: its corners would
    # span 60000 pool positions, so it gets three fresh copies
    rapi.rpgCreateContext()
    n = 60002
    pos = np.arange(n * 3, dtype=np.float32)
    rapi.rpgBindPositionBuffer(pos.tobytes(), noesis.RPGEODATA_FLOAT, 12)
    idx = np.concatenate([np.arange(60000), [0, 60000, 60001]]).astype("<u4")
    rapi.rpgCommitTriangles(idx.tobytes(), noesis.RPGEODATA_UINT, len(idx), noesis.RPGEO_TRIANGLE, 1)
    rapi.rpgOptimize()
    (piece,) = rapi.this.context.pieces
    p, t = piece.positions, piece.triangles
    assert rapi.rpgGetVertexCount() == len(p) == 60005  # 60000 and 60001 stay in the pool, unused
    assert t[-1].tolist() == [60002, 60003, 60004]
    np.testing.assert_array_equal(p[[60002, 60003, 60004]], pos.reshape(-1, 3)[[0, 60000, 60001]])


def test_optimize_after_flat_normals_welds_per_face(rpg):
    # what STL/3MF readers do: unwelded corners, flat normals, then rpgOptimize
    corners = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 1, 0], [1, 0, 0], [1, 1, 0],
                        [0, 0, 0], [0, 1, 0], [0, 0, 1]], np.float32)
    rapi.rpgBindPositionBuffer(corners.tobytes(), noesis.RPGEODATA_FLOAT, 12)
    rapi.rpgCommitTriangles(None, noesis.RPGEODATA_INT, 9, noesis.RPGEO_TRIANGLE)
    rapi.rpgFlatNormals()
    rapi.rpgOptimize()
    m = mesh0()
    # the quad's two triangles share an edge; the third face has another normal
    assert len(m.positions) == 7


def test_optimize_pool_keeps_vertices_of_dropped_triangles(rpg):
    # material a's only triangle collapses (two corners merge) after its vertices joined the
    # pool: b's vertices sit after them, and the model takes b's own vertices from there
    rapi.rpgBindPositionBuffer(floats(0, 0, 0, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 1, 1, 1), noesis.RPGEODATA_FLOAT, 12)
    rapi.rpgSetMaterial("a")
    commit([0, 1, 2])
    rapi.rpgSetMaterial("b")
    commit([3, 4, 5])
    rapi.rpgOptimize()
    # a's merged corners stay in the pool (the engine rebuilds it from every merged corner):
    # a piece without triangles after b's
    piece, rest = rapi.this.context.pieces
    assert piece.poolIndex.tolist() == [2, 3, 4]
    assert rest.material == "a" and rest.poolIndex.tolist() == [0, 1] and len(rest.triangles) == 0
    assert rapi.rpgGetVertexCount() == 5
    (m,) = meshes()
    assert m.matName == "b"
    assert positionsOfTris(m) == [((0, 1, 0), (0, 0, 1), (1, 1, 1))]
    assert [m.matName for m in rapi.rpgConstructModelAndSort().meshes] == ["b"]
