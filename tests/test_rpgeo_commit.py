"""rpgCommitTriangles: argument checks, primitive types, plot map, strip enders, winding.

Triangle lists follow noesis.dll's GenerateTriList (18000b370), strip enders and the plot map
its commit (18000c6d0), the checks NoesisPython's wrapper (180076f10) and the engine's
checked commit (18000f4a0).
"""
import struct

import pytest

import noesis
import rapi
from test_rpgeo_helpers import QUAD, bindQuad, commit, floats, ints, mesh0, positionsOfTris, tris, ushorts, vecs

# 6 vertices on the x axis: vertex i at (i, 0, 0)
LINE = floats(*[c for i in range(8) for c in (i, i * i, 0)])


def bindLine():
    rapi.rpgBindPositionBuffer(LINE, noesis.RPGEODATA_FLOAT, 12)


def triangles(indices, prim, plotMap=1):
    """Triangles of one commit, as source vertex indices (vertex i is at x = i)."""
    rapi.rpgReset()
    bindLine()
    commit(indices, prim, plotMap)
    m = mesh0()
    xs = [int(p[0]) for p in m.positions]
    return [tuple(xs[v] for v in t) for t in tris(m)]


# --- primitive types ---

@pytest.mark.parametrize("prim,indices,expected", [
    (noesis.RPGEO_TRIANGLE, [0, 1, 2, 2, 1, 3], [(0, 1, 2), (2, 1, 3)]),
    # degenerate triangles are kept in lists
    (noesis.RPGEO_TRIANGLE, [0, 0, 1, 1, 2, 3], [(0, 0, 1), (1, 2, 3)]),
    # strips: (a, b, c), then alternately (i, i-1, i-2) and (i-2, i-1, i)
    (noesis.RPGEO_TRIANGLE_STRIP, [0, 1, 2, 3, 4], [(0, 1, 2), (3, 2, 1), (2, 3, 4)]),
    # degenerate strip triangles are skipped, but still flip the parity
    (noesis.RPGEO_TRIANGLE_STRIP, [0, 1, 2, 2, 3, 4], [(0, 1, 2), (4, 3, 2)]),
    # the flipped strip only reverses the first triangle of each strip in a commit (the
    # engine restarts the alternation at every strip start)
    (noesis.RPGEO_TRIANGLE_STRIP_FLIPPED, [0, 1, 2, 3, 4], [(2, 1, 0), (3, 2, 1), (2, 3, 4)]),
    (noesis.RPGEO_TRIANGLE_FAN, [0, 1, 2, 3, 4], [(0, 1, 2), (0, 2, 3), (0, 3, 4)]),
    (noesis.RPGEO_TRIANGLE_FAN, [0, 1, 2, 2, 3], [(0, 1, 2), (0, 2, 3)]),
    (noesis.RPGEO_POLYGON, [0, 1, 2, 3, 4], [(0, 1, 2), (3, 0, 2), (4, 0, 3)]),
    # RPGEO_QUAD is ABC_DCB
    (noesis.RPGEO_QUAD, [0, 1, 2, 3, 4, 5, 6, 7], [(0, 1, 2), (3, 2, 1), (4, 5, 6), (7, 6, 5)]),
    (noesis.RPGEO_QUAD_ABC_BCD, [0, 1, 2, 3], [(0, 1, 2), (1, 2, 3)]),
    (noesis.RPGEO_QUAD_ABC_ACD, [0, 1, 2, 3], [(0, 1, 2), (0, 2, 3)]),
    (noesis.RPGEO_QUAD_ABC_DCA, [0, 1, 2, 3], [(0, 1, 2), (3, 2, 0)]),
    # quad strips: the start takes 4 indices for one triangle, then strip triangles follow
    (noesis.RPGEO_QUAD_STRIP, [0, 1, 2, 3, 4, 5], [(0, 1, 2), (4, 3, 2), (3, 4, 5)]),
    (noesis.RPGEO_QUAD_STRIP, [0, 1, 2, 3], [(0, 1, 2)]),
])
def test_primitive_types(rpg, prim, indices, expected):
    assert triangles(indices, prim) == expected
    assert rapi.rpgGetTriangleCount() == len(expected)


def test_points_add_vertices_without_triangles(rpg):
    bindLine()
    commit([4, 2, 4], noesis.RPGEO_POINTS)
    assert rapi.rpgGetVertexCount() == 2
    assert rapi.rpgGetTriangleCount() == 0
    m = mesh0()
    assert vecs(m.positions) == [(4, 16, 0), (2, 4, 0)]
    assert m.indices == []


def test_point_commits_make_one_mesh(rpg):
    """A context with only points becomes one mesh of every pool vertex (noesis.dll 180008ec0)."""
    bindLine()
    rapi.rpgSetMaterial("a")
    commit([0, 1], noesis.RPGEO_POINTS)
    rapi.rpgSetMaterial("b")
    commit([2, 3], noesis.RPGEO_POINTS)
    mesh, = rapi.rpgConstructModel().meshes
    assert len(mesh.positions) == 4
    assert (mesh.name, mesh.matName) == ("default", "default")
    assert mesh.indices == []


def test_points_beside_triangles_add_no_mesh(rpg):
    bindLine()
    commit([0, 1], noesis.RPGEO_POINTS)
    commit([0, 1, 2], noesis.RPGEO_TRIANGLE)
    assert len(rapi.rpgConstructModel().meshes) == 1


def test_none_primitive_adds_vertices_only(rpg):
    bindLine()
    commit([0, 1, 2], noesis.RPGEO_NONE)
    assert (rapi.rpgGetVertexCount(), rapi.rpgGetTriangleCount()) == (3, 0)


def test_unknown_primitive_type_adds_vertices_only(rpg):
    # neither the wrapper nor the checked commit reject it; GenerateTriList only warns
    bindLine()
    commit([0, 1, 2], 42)
    assert (rapi.rpgGetVertexCount(), rapi.rpgGetTriangleCount()) == (3, 0)


# --- index data ---

@pytest.mark.parametrize("ty,fmt", [
    (noesis.RPGEODATA_UBYTE, "B"), (noesis.RPGEODATA_BYTE, "b"), (noesis.RPGEODATA_USHORT, "H"),
    (noesis.RPGEODATA_SHORT, "h"), (noesis.RPGEODATA_UINT, "I"), (noesis.RPGEODATA_INT, "i"),
])
def test_index_types(rpg, ty, fmt):
    bindLine()
    rapi.rpgCommitTriangles(struct.pack("<3" + fmt, 5, 3, 1), ty, 3, noesis.RPGEO_TRIANGLE)
    assert vecs(mesh0().positions) == [(5, 25, 0), (3, 9, 0), (1, 1, 0)]


def test_float_indices_are_converted(rpg):
    bindLine()
    rapi.rpgCommitTriangles(floats(2, 1, 0), noesis.RPGEODATA_FLOAT, 3, noesis.RPGEO_TRIANGLE)
    assert vecs(mesh0().positions) == [(2, 4, 0), (1, 1, 0), (0, 0, 0)]


def test_none_index_data_draws_vertices_in_order(rpg):
    bindLine()
    rapi.rpgCommitTriangles(None, noesis.RPGEODATA_USHORT, 4, noesis.RPGEO_TRIANGLE_STRIP)
    m = mesh0()
    assert len(m.positions) == 4
    assert tris(m) == [(0, 1, 2), (3, 2, 1)]


def test_none_index_data_ignores_the_index_type(rpg):
    bindLine()
    rapi.rpgCommitTriangles(None, 99, 3, noesis.RPGEO_TRIANGLE)
    assert rapi.rpgGetTriangleCount() == 1


def test_count_reads_only_part_of_the_buffer(rpg):
    bindLine()
    rapi.rpgCommitTriangles(ushorts(0, 1, 2, 7, 7, 7), noesis.RPGEODATA_USHORT, 3, noesis.RPGEO_TRIANGLE)
    assert rapi.rpgGetVertexCount() == 3


@pytest.mark.parametrize("count", [0, -3])
def test_no_indices_commit_nothing(rpg, count):
    bindLine()
    rapi.rpgCommitTriangles(None, noesis.RPGEODATA_USHORT, count, noesis.RPGEO_TRIANGLE)
    rapi.rpgCommitTriangles(ushorts(0, 1, 2), noesis.RPGEODATA_USHORT, 0, noesis.RPGEO_TRIANGLE)
    assert rapi.rpgGetVertexCount() == 0


# --- argument checks ---

def test_index_buffer_checks(rpg):
    bindLine()
    with pytest.raises(RuntimeError, match="^Failed to acquire buffer bytes$"):
        rapi.rpgCommitTriangles(b"", noesis.RPGEODATA_USHORT, 3, noesis.RPGEO_TRIANGLE)
    with pytest.raises(RuntimeError, match="^Failed to acquire buffer bytes$"):
        rapi.rpgCommitTriangles(3, noesis.RPGEODATA_USHORT, 3, noesis.RPGEO_TRIANGLE)
    for ty, count in [(9, 3), (-1, 3), (noesis.RPGEODATA_USHORT, -3)]:
        with pytest.raises(RuntimeError, match="^Invalid parameter$"):
            rapi.rpgCommitTriangles(ushorts(0, 1, 2), ty, count, noesis.RPGEO_TRIANGLE)
    with pytest.raises(RuntimeError, match="^The buffer you provided is not larger enough to provide an index "
                       "list in the given data type$"):
        rapi.rpgCommitTriangles(ushorts(0, 1, 2), noesis.RPGEODATA_UINT, 3, noesis.RPGEO_TRIANGLE)


@pytest.mark.parametrize("prim,count,message", [
    (noesis.RPGEO_TRIANGLE, 4, "Number of indices must be evenly divisible by 3 with RPGEO_TRIANGLE"),
    (noesis.RPGEO_QUAD, 6, "Number of indices must be evenly divisible by 4 with RPGEO_QUAD"),
    (noesis.RPGEO_QUAD_ABC_BCD, 3, "Number of indices must be evenly divisible by 4 with RPGEO_QUAD"),
    (noesis.RPGEO_QUAD_ABC_ACD, 5, "Number of indices must be evenly divisible by 4 with RPGEO_QUAD"),
    (noesis.RPGEO_QUAD_ABC_DCA, 2, "Number of indices must be evenly divisible by 4 with RPGEO_QUAD"),
    (noesis.RPGEO_TRIANGLE_STRIP, 2, "At least 3 indices must be provided for triangle primitive types"),
    (noesis.RPGEO_TRIANGLE_FAN, 2, "At least 3 indices must be provided for triangle primitive types"),
    (noesis.RPGEO_TRIANGLE_STRIP_FLIPPED, 1, "At least 3 indices must be provided for triangle primitive types"),
    # checked by the engine after dropping strip enders
    (noesis.RPGEO_POLYGON, 2, "Index buffer was not valid for drawing."),
    (noesis.RPGEO_QUAD_STRIP, 3, "Index buffer was not valid for drawing."),
])
def test_index_count_checks(rpg, prim, count, message):
    bindLine()
    with pytest.raises(RuntimeError, match="^" + message + "$"):
        rapi.rpgCommitTriangles(None, noesis.RPGEODATA_USHORT, count, prim)
    assert rapi.rpgGetVertexCount() == 0


@pytest.mark.parametrize("prim,indices", [
    (noesis.RPGEO_TRIANGLE, [0, 1, 0xFFFF]),
    (noesis.RPGEO_TRIANGLE_STRIP, [0, 0xFFFF, 1]),
    (noesis.RPGEO_QUAD, [0, 1, 2, 0xFFFF]),
])
def test_count_checks_after_strip_enders(rpg, prim, indices):
    bindLine()
    with pytest.raises(RuntimeError, match="^Index buffer was not valid for drawing.$"):
        commit(indices, prim)


@pytest.mark.parametrize("bind,name", [
    (lambda: rapi.rpgBindPositionBuffer(QUAD, noesis.RPGEODATA_FLOAT, 12), "Position"),
    (lambda: rapi.rpgBindNormalBuffer(QUAD, noesis.RPGEODATA_FLOAT, 12), "Normal"),
    (lambda: rapi.rpgBindTangentBuffer(bytes(64), noesis.RPGEODATA_FLOAT, 16), "Tangent"),
    (lambda: rapi.rpgBindUV1Buffer(QUAD, noesis.RPGEODATA_FLOAT, 12), "UV1"),
    (lambda: rapi.rpgBindUV2Buffer(QUAD, noesis.RPGEODATA_FLOAT, 12), "UV2"),
    (lambda: rapi.rpgBindUVXBuffer(QUAD, noesis.RPGEODATA_FLOAT, 12, 3, 2), "UV2"),
    (lambda: rapi.rpgBindColorBuffer(QUAD, noesis.RPGEODATA_FLOAT, 12, 3), "Color"),
    (lambda: rapi.rpgBindBoneIndexBuffer(QUAD, noesis.RPGEODATA_FLOAT, 12, 3), "Bone index"),
    (lambda: rapi.rpgBindBoneWeightBuffer(QUAD, noesis.RPGEODATA_FLOAT, 12, 3), "Bone weight"),
    (lambda: rapi.rpgBindUserDataBuffer("u", QUAD, 12, 12), "User stream"),
])
def test_out_of_bounds_indices(rpg, bind, name):
    bindLine()
    bind()  # 4 vertices
    commit([0, 1, 3])
    with pytest.raises(RuntimeError, match="^" + name + " buffer would have been read out of bounds by provided indices.$"):
        commit([0, 1, 4])
    assert rapi.rpgGetVertexCount() == 3


def test_bounds_check_uses_the_element_size_not_the_stride(rpg):
    # last vertex: 3 floats at 3 * 16 = 48..60, the stride would reach 64
    rapi.rpgBindPositionBuffer(floats(*range(15)), noesis.RPGEODATA_FLOAT, 16)
    commit([0, 1, 3])
    assert vecs(mesh0().positions)[2] == (12, 13, 14)


def test_too_many_color_channels(rpg):
    bindLine()
    rapi.rpgBindColorBuffer(LINE, noesis.RPGEODATA_UBYTE, 5, 5)
    with pytest.raises(RuntimeError, match="^Color buffer would have been read out of bounds"):
        commit([0, 1, 2])


def test_commit_without_positions_does_nothing(rpg):
    rapi.rpgBindNormalBuffer(LINE, noesis.RPGEODATA_FLOAT, 12)
    commit([0, 1, 2])
    assert rapi.rpgGetVertexCount() == 0


# --- plot map ---

def test_plot_map_adds_each_index_value_once_in_first_use_order(rpg):
    bindLine()
    commit([5, 3, 5, 3, 1, 5])
    m = mesh0()
    assert vecs(m.positions) == [(5, 25, 0), (3, 9, 0), (1, 1, 0)]
    assert m.indices == [0, 1, 0, 1, 2, 0]
    assert rapi.rpgGetVertexCount() == 3


def test_without_plot_map_every_index_adds_a_vertex(rpg):
    bindLine()
    commit([5, 3, 5, 3, 1, 5], plotMap=0)
    m = mesh0()
    assert [p[0] for p in m.positions] == [5, 3, 5, 3, 1, 5]
    assert m.indices == [0, 1, 2, 3, 4, 5]
    assert rapi.rpgGetVertexCount() == 6


def test_plot_map_is_per_commit(rpg):
    bindLine()
    commit([0, 1, 2])
    commit([2, 1, 3])
    assert rapi.rpgGetVertexCount() == 6
    m = mesh0()  # one mesh: same name and material
    assert tris(m) == [(0, 1, 2), (3, 4, 5)]
    assert [p[0] for p in m.positions] == [0, 1, 2, 2, 1, 3]


# --- strip enders ---

def test_default_strip_ender(rpg):
    assert rapi.rpgGetStripEnder() == -1
    # ushort 0xffff restarts the strip
    assert triangles([0, 1, 2, 0xFFFF, 3, 4, 5], noesis.RPGEO_TRIANGLE_STRIP) == [(0, 1, 2), (3, 4, 5)]
    # a restart resets the alternation: the second strip starts with (a, b, c) again
    assert triangles([0, 1, 2, 3, 0xFFFF, 4, 5, 6, 7], noesis.RPGEO_TRIANGLE_STRIP) == \
        [(0, 1, 2), (3, 2, 1), (4, 5, 6), (7, 6, 5)]
    assert triangles([0, 1, 2, 0xFFFF, 3, 4, 5], noesis.RPGEO_TRIANGLE_STRIP_FLIPPED) == [(2, 1, 0), (5, 4, 3)]


@pytest.mark.parametrize("ty,fmt,ender", [
    (noesis.RPGEODATA_INT, "i", -1), (noesis.RPGEODATA_UINT, "I", 0xFFFFFFFF),
    (noesis.RPGEODATA_SHORT, "h", -1), (noesis.RPGEODATA_INT, "i", -100),
])
def test_negative_indices_always_end_strips(rpg, ty, fmt, ender):
    bindLine()
    rapi.rpgCommitTriangles(struct.pack("<7" + fmt, 0, 1, 2, ender, 3, 4, 5), ty, 7, noesis.RPGEO_TRIANGLE_STRIP)
    assert rapi.rpgGetTriangleCount() == 2
    assert rapi.rpgGetVertexCount() == 6


def test_default_ender_only_applies_to_ushort_indices(rpg):
    bindLine()
    # 0xffff as a 32-bit index is an ordinary (out of range) index
    with pytest.raises(RuntimeError, match="^Position buffer would have been read out of bounds"):
        rapi.rpgCommitTriangles(ints(0, 1, 2, 0xFFFF, 3, 4, 5), noesis.RPGEODATA_INT, 7, noesis.RPGEO_TRIANGLE_STRIP)
    # 0xff as a byte index too
    rapi.rpgCommitTriangles(bytes([0, 1, 2, 3]), noesis.RPGEODATA_UBYTE, 4, noesis.RPGEO_TRIANGLE_STRIP)
    assert rapi.rpgGetTriangleCount() == 2


def test_set_strip_ender(rpg):
    rapi.rpgSetStripEnder(0xFF)
    assert rapi.rpgGetStripEnder() == 0xFF
    bindLine()
    rapi.rpgCommitTriangles(bytes([0, 1, 2, 0xFF, 3, 4, 5]), noesis.RPGEODATA_UBYTE, 7, noesis.RPGEO_TRIANGLE_STRIP)
    assert rapi.rpgGetTriangleCount() == 2
    # a set ender replaces the ushort 0xffff rule (negative indices still end strips)
    with pytest.raises(RuntimeError, match="^Position buffer would have been read out of bounds"):
        commit([0, 1, 2, 0xFFFF, 3, 4, 5], noesis.RPGEO_TRIANGLE_STRIP)


def test_strip_enders_are_dropped_from_every_primitive_type(rpg):
    assert triangles([0, 0xFFFF, 1, 0xFFFF, 2, 0xFFFF], noesis.RPGEO_TRIANGLE) == [(0, 1, 2)]
    assert triangles([0, 1, 2, 0xFFFF, 3, 0xFFFF, 0xFFFF, 0xFFFF], noesis.RPGEO_QUAD) == [(0, 1, 2), (3, 2, 1)]
    rapi.rpgReset()
    rapi.rpgSetStripEnder(1)
    # even generated indices (None index data) are compared with the ender
    bindLine()
    rapi.rpgCommitTriangles(None, noesis.RPGEODATA_USHORT, 4, noesis.RPGEO_POLYGON)
    assert [p[0] for p in mesh0().positions] == [0, 2, 3]


# --- winding ---

def _winding(setup):
    rapi.rpgReset()
    setup()
    bindQuad()
    commit([0, 1, 2])
    m = mesh0()
    return tris(m)


@pytest.mark.parametrize("setup,expected", [
    (lambda: None, [(0, 1, 2)]),
    (lambda: rapi.rpgSetOption(noesis.RPGOPT_TRIWINDBACKWARD, 1), [(2, 1, 0)]),
    (lambda: rapi.rpgSetTriWinding(1), [(2, 1, 0)]),
    (lambda: (rapi.rpgSetTriWinding(1), rapi.rpgSetTriWinding(0)), [(0, 1, 2)]),
])
def test_winding(rpg, setup, expected):
    assert _winding(setup) == expected


def test_winding_is_applied_when_constructing(rpg):
    # the pool keeps the source order; the option in effect at rpgConstructModel counts
    bindQuad()
    commit([0, 1, 2])
    rapi.rpgSetTriWinding(1)
    assert tris(mesh0()) == [(2, 1, 0)]
    assert rapi.rpgGetOption(noesis.RPGOPT_TRIWINDBACKWARD) == 1
