"""rpgeo contexts, buffer binds and the engine's attribute conversion (rpgDataToFloat).

Expected values follow NoesisPython.dll's binder (1800741c0) and noesis.dll's commit
(18000c6d0) / rpgDataToFloat (180003060): 8/16-bit integers are divided by 127/255/32767/65535
in float, 32-bit integers are converted as they are, normals and tangents of unsigned types
are biased to -1..1 and every non-float normal/tangent is renormalized.
"""
import struct

import numpy as np
import pytest

import inc_noesis
import noesis
import rapi
from test_rpgeo_helpers import F32, QUAD, bindQuad, commit, committed, floats, pack, ushorts, vecs


def mesh0():
    """The first committed piece: these tests check per-vertex conversion at commit time."""
    return committed()[0]

NO_CONTEXT = "Called rpg function with no rpg context!"


# --- contexts ---

def test_create_context_makes_it_active():
    ctx = rapi.rpgCreateContext()
    assert type(ctx).__name__ == "rpgContext"
    bindQuad()
    commit([0, 1, 2])
    assert rapi.rpgGetVertexCount() == 3


@pytest.fixture
def no_context():
    saved = rapi.this.context
    rapi.this.context = None
    yield
    rapi.this.context = saved


@pytest.mark.parametrize("call", [
    lambda: rapi.rpgReset(),
    lambda: rapi.rpgBindPositionBuffer(QUAD, 0, 12),
    lambda: rapi.rpgBindPositionBuffer(None, 0, 12),
    lambda: rapi.rpgCommitTriangles(None, 0, 3, 2),
    lambda: rapi.rpgSetName("a"),
    lambda: rapi.rpgSetOption(noesis.RPGOPT_BIGENDIAN, 1),
    lambda: rapi.rpgGetOption(noesis.RPGOPT_BIGENDIAN),
    lambda: rapi.rpgGetVertexCount(),
    lambda: rapi.rpgSetBoneMap([0]),
    lambda: rapi.rpgSetTransform(None),
    lambda: rapi.rpgClearBufferBinds(),
    lambda: rapi.immBegin(noesis.RPGEO_TRIANGLE),
    lambda: rapi.immVertex3([0, 0, 0]),
    lambda: rapi.immNormal3f(floats(0, 0, 1)),
    lambda: rapi.immUserData("x", b"1"),
])
def test_rpg_functions_need_a_context(no_context, call):
    with pytest.raises(RuntimeError, match="^" + NO_CONTEXT + "$"):
        call()


def test_set_active_context_switches_state():
    a = rapi.rpgCreateContext()
    bindQuad()
    commit([0, 1, 2])
    b = rapi.rpgCreateContext()
    assert rapi.rpgGetVertexCount() == 0
    rapi.rpgSetActiveContext(a)
    assert rapi.rpgGetVertexCount() == 3
    rapi.rpgSetActiveContext(b)
    assert rapi.rpgGetVertexCount() == 0


def test_set_active_context_rejects_other_objects(rpg):
    with pytest.raises(RuntimeError, match="^Bad or no dangle type.$"):
        rapi.rpgSetActiveContext(5)


def test_reset_clears_geometry_binds_and_state(rpg):
    bindQuad()
    rapi.rpgSetName("n")
    rapi.rpgSetStripEnder(7)
    commit([0, 1, 2])
    rapi.rpgSetOption(noesis.RPGOPT_BIGENDIAN, 1)
    rapi.rpgReset()
    assert rapi.rpgGetVertexCount() == 0
    assert rapi.rpgGetOption(noesis.RPGOPT_BIGENDIAN) == 0
    assert rapi.rpgGetStripEnder() == -1
    # the position bind is gone too: committing adds nothing
    commit([0, 1, 2])
    assert rapi.rpgGetVertexCount() == 0


# --- binds: argument checks (NoesisPython's generic binder) ---

BINDS = [
    lambda d, t, s: rapi.rpgBindPositionBuffer(d, t, s),
    lambda d, t, s: rapi.rpgBindNormalBuffer(d, t, s),
    lambda d, t, s: rapi.rpgBindTangentBuffer(d, t, s),
    lambda d, t, s: rapi.rpgBindUV1Buffer(d, t, s),
    lambda d, t, s: rapi.rpgBindUV2Buffer(d, t, s),
    lambda d, t, s: rapi.rpgBindUVXBuffer(d, t, s, 0, 2),
    lambda d, t, s: rapi.rpgBindColorBuffer(d, t, s, 4),
    lambda d, t, s: rapi.rpgBindBoneIndexBuffer(d, t, s, 1),
    lambda d, t, s: rapi.rpgBindBoneWeightBuffer(d, t, s, 1),
    lambda d, t, s: rapi.rpgBindPositionBufferOfs(d, t, s, 0),
    lambda d, t, s: rapi.rpgBindNormalBufferOfs(d, t, s, 0),
    lambda d, t, s: rapi.rpgBindTangentBufferOfs(d, t, s, 0),
    lambda d, t, s: rapi.rpgBindUV1BufferOfs(d, t, s, 0),
    lambda d, t, s: rapi.rpgBindUV2BufferOfs(d, t, s, 0),
    lambda d, t, s: rapi.rpgBindUVXBufferOfs(d, t, s, 0, 2, 0),
    lambda d, t, s: rapi.rpgBindColorBufferOfs(d, t, s, 0, 4),
    lambda d, t, s: rapi.rpgBindBoneIndexBufferOfs(d, t, s, 0, 1),
    lambda d, t, s: rapi.rpgBindBoneWeightBufferOfs(d, t, s, 0, 1),
    lambda d, t, s: rapi.rpgFeedMorphTargetPositions(d, t, s),
    lambda d, t, s: rapi.rpgFeedMorphTargetNormals(d, t, s),
    lambda d, t, s: rapi.rpgFeedMorphTargetPositionsOfs(d, t, s, 0),
    lambda d, t, s: rapi.rpgFeedMorphTargetNormalsOfs(d, t, s, 0),
]


@pytest.mark.parametrize("bind", BINDS)
def test_bind_argument_checks(rpg, bind):
    bind(QUAD, noesis.RPGEODATA_FLOAT, 12)
    bind(None, noesis.RPGEODATA_FLOAT, 12)  # None unbinds
    bind(None, 99, -5)  # whatever the other arguments
    for ty, stride in [(9, 12), (-1, 12), (0, 0), (0, -4)]:
        with pytest.raises(RuntimeError, match="^Invalid parameter$"):
            bind(QUAD, ty, stride)
    with pytest.raises(RuntimeError, match="^Failed to acquire buffer bytes$"):
        bind(b"", noesis.RPGEODATA_FLOAT, 12)
    with pytest.raises(RuntimeError, match="^Failed to acquire buffer bytes$"):
        bind(5, noesis.RPGEODATA_FLOAT, 12)


@pytest.mark.parametrize("bind", [
    lambda d, o: rapi.rpgBindPositionBufferOfs(d, 0, 12, o),
    lambda d, o: rapi.rpgBindUVXBufferOfs(d, 0, 12, 1, 2, o),
    lambda d, o: rapi.rpgBindColorBufferOfs(d, 0, 12, o, 3),
    lambda d, o: rapi.rpgFeedMorphTargetNormalsOfs(d, 0, 12, o),
])
def test_bind_offset_checks(rpg, bind):
    bind(QUAD, len(QUAD))  # an offset at the end is allowed
    with pytest.raises(RuntimeError, match="^Buffer offset is > size of buffer$"):
        bind(QUAD, len(QUAD) + 1)
    with pytest.raises(RuntimeError, match="^Invalid parameter$"):
        bind(QUAD, -1)


@pytest.mark.parametrize("bind", [rapi.rpgBindColorBuffer, rapi.rpgBindBoneIndexBuffer, rapi.rpgBindBoneWeightBuffer])
def test_counted_binds_need_a_count(rpg, bind):
    # the count is optional in the argument format, but must be at least 1
    for args in [(), (0,), (-3,)]:
        with pytest.raises(RuntimeError, match="^Invalid parameter$"):
            bind(QUAD, noesis.RPGEODATA_FLOAT, 12, *args)


def test_binds_accept_the_optional_extra_argument(rpg):
    # "Oii|i" / "Oiii|i": the last int is parsed and ignored for uncounted buffers
    rapi.rpgBindPositionBuffer(QUAD, noesis.RPGEODATA_FLOAT, 12, 99)
    rapi.rpgBindPositionBufferOfs(QUAD, noesis.RPGEODATA_FLOAT, 12, 0, 99)
    commit([0, 1, 2])
    assert rapi.rpgGetVertexCount() == 3


def test_binds_hold_buffer_protocol_objects(rpg):
    for data in [bytearray(QUAD), memoryview(QUAD), np.frombuffer(QUAD, np.float32)]:
        rapi.rpgReset()
        rapi.rpgBindPositionBuffer(data, noesis.RPGEODATA_FLOAT, 12)
        commit([3, 1, 2])
        assert vecs(mesh0().positions) == [(1, 1, 0), (1, 0, 0), (0, 1, 0)]


def test_unbinding_drops_the_attribute(rpg):
    bindQuad()
    rapi.rpgBindNormalBuffer(floats(*[0, 0, 1] * 4), noesis.RPGEODATA_FLOAT, 12)
    rapi.rpgBindNormalBuffer(None, noesis.RPGEODATA_FLOAT, 12)
    commit([0, 1, 2])
    assert mesh0().normals == []


def test_clear_buffer_binds(rpg):
    bindQuad()
    rapi.rpgClearBufferBinds()
    commit([0, 1, 2])  # no position buffer: the engine only warns
    assert rapi.rpgGetVertexCount() == 0


# --- per-vertex layout: stride and offset ---

def test_stride_and_offset(rpg):
    # interleaved: 4 bytes of padding, position (3 floats), uv (2 floats) -> 24-byte stride
    verts = [(1, 2, 3, 0.25, 0.5), (4, 5, 6, 0.75, 1.0), (7, 8, 9, 0.0, 0.125)]
    data = b"".join(pack("I5f", 0xDEAD, *v) for v in verts)
    rapi.rpgBindPositionBufferOfs(data, noesis.RPGEODATA_FLOAT, 24, 4)
    rapi.rpgBindUV1BufferOfs(data, noesis.RPGEODATA_FLOAT, 24, 16)
    commit([0, 1, 2])
    m = mesh0()
    assert vecs(m.positions) == [(1, 2, 3), (4, 5, 6), (7, 8, 9)]
    assert vecs(m.uvs) == [(0.25, 0.5, 0), (0.75, 1.0, 0), (0.0, 0.125, 0)]


# --- rpgDataToFloat for every RPGEODATA type (positions: no bias, no renormalization) ---

def _expected(values, scale):
    return [float(F32(v) / F32(scale)) for v in values]


CONVERSIONS = [
    (noesis.RPGEODATA_FLOAT, "f", [1.5, -2.25, 1e30], 1),
    (noesis.RPGEODATA_DOUBLE, "d", [0.1, -3.0, 1e-3], 1),
    (noesis.RPGEODATA_INT, "i", [-5, 100000, 2147483647], 1),
    (noesis.RPGEODATA_UINT, "I", [0, 3000000000, 7], 1),
    (noesis.RPGEODATA_SHORT, "h", [-32768, 16384, 32767], 32767),
    (noesis.RPGEODATA_USHORT, "H", [65535, 32768, 1], 65535),
    (noesis.RPGEODATA_BYTE, "b", [-128, 127, 64], 127),
    (noesis.RPGEODATA_UBYTE, "B", [255, 128, 0], 255),
]


@pytest.mark.parametrize("ty,fmt,values,scale", CONVERSIONS)
def test_position_conversion(rpg, ty, fmt, values, scale):
    size = struct.calcsize(fmt)
    rapi.rpgBindPositionBuffer(pack("3" + fmt, *values), ty, 3 * size)
    rapi.rpgCommitTriangles(None, noesis.RPGEODATA_USHORT, 1, noesis.RPGEO_POINTS)
    assert vecs(mesh0().positions) == [tuple(_expected(values, scale))]


def test_half_float_positions(rpg):
    # 1.0, -2.0, 0.33325195 (0x3555), 65504 (max), 2^-24 (smallest subnormal), inf
    rapi.rpgBindPositionBuffer(pack("6H", 0x3C00, 0xC000, 0x3555, 0x7BFF, 0x0001, 0x7C00), noesis.RPGEODATA_HALFFLOAT, 6)
    rapi.rpgCommitTriangles(None, 0, 2, noesis.RPGEO_POINTS)
    assert vecs(mesh0().positions) == [(1.0, -2.0, 0.333251953125), (65504.0, 2.0 ** -24, float("inf"))]


@pytest.mark.parametrize("big", ["option", "endian"])
@pytest.mark.parametrize("ty,fmt,values,scale", CONVERSIONS)
def test_big_endian(rpg, big, ty, fmt, values, scale):
    if big == "option":
        rapi.rpgSetOption(noesis.RPGOPT_BIGENDIAN, 1)
    else:
        rapi.rpgSetEndian(1)
    size = struct.calcsize(fmt)
    rapi.rpgBindPositionBuffer(struct.pack(">3" + fmt, *values), ty, 3 * size)
    rapi.rpgCommitTriangles(struct.pack(">H", 0), noesis.RPGEODATA_USHORT, 1, noesis.RPGEO_POINTS)
    assert vecs(mesh0().positions) == [tuple(_expected(values, scale))]


def test_endianness_is_taken_at_commit_time(rpg):
    # the engine reads bound buffers with the endianness in effect when committing
    rapi.rpgBindPositionBuffer(struct.pack(">3f", 1, 2, 3), noesis.RPGEODATA_FLOAT, 12)
    rapi.rpgSetEndian(1)
    rapi.rpgCommitTriangles(struct.pack(">H", 0), noesis.RPGEODATA_USHORT, 1, noesis.RPGEO_POINTS)
    assert vecs(mesh0().positions) == [(1, 2, 3)]


def test_big_endian_index_types(rpg):
    rapi.rpgSetOption(noesis.RPGOPT_BIGENDIAN, 1)
    rapi.rpgBindPositionBuffer(struct.pack(">12f", 0, 0, 0, 1, 0, 0, 0, 1, 0, 1, 1, 0), noesis.RPGEODATA_FLOAT, 12)
    rapi.rpgCommitTriangles(struct.pack(">3I", 3, 1, 2), noesis.RPGEODATA_UINT, 3, noesis.RPGEO_TRIANGLE)
    assert vecs(mesh0().positions) == [(1, 1, 0), (1, 0, 0), (0, 1, 0)]


def _norm(v):
    v = np.array(v, np.float32)
    return v / np.sqrt(np.float32((v * v).sum()))


def _commit_one_vertex():
    rapi.rpgBindPositionBuffer(floats(0, 0, 0), noesis.RPGEODATA_FLOAT, 12)
    rapi.rpgCommitTriangles(None, 0, 1, noesis.RPGEO_POINTS)


@pytest.mark.parametrize("ty,fmt,raw,expected", [
    # 32-bit floats are taken as they are (not normalized)
    (noesis.RPGEODATA_FLOAT, "f", (2, 0, 0), (2, 0, 0)),
    (noesis.RPGEODATA_HALFFLOAT, "H", (0x4000, 0, 0), (1, 0, 0)),  # only RPGEODATA_FLOAT is kept as is
    (noesis.RPGEODATA_DOUBLE, "d", (0, 3, 4), (0, 0.6, 0.8)),
    # signed types: normalized range, renormalized
    (noesis.RPGEODATA_BYTE, "b", (127, 0, 0), (1, 0, 0)),
    (noesis.RPGEODATA_SHORT, "h", (0, -16384, 16384), tuple(_norm((0, -16384 / 32767, 16384 / 32767)))),
    # unsigned 8/16-bit types: biased from 0..1 to -1..1, then renormalized
    (noesis.RPGEODATA_UBYTE, "B", (255, 0, 128), tuple(_norm((1.0, -1.0, F32(128) / F32(255) * 2 - 1)))),
    (noesis.RPGEODATA_USHORT, "H", (65535, 32767, 32767), tuple(_norm((1.0, F32(32767) / F32(65535) * 2 - 1, F32(32767) / F32(65535) * 2 - 1)))),
    # 32-bit ints: as they are, then renormalized
    (noesis.RPGEODATA_INT, "i", (0, 0, -7), (0, 0, -1)),
    (noesis.RPGEODATA_UINT, "I", (5, 0, 0), (1, 0, 0)),
])
def test_normal_conversion(rpg, ty, fmt, raw, expected):
    size = struct.calcsize(fmt)
    rapi.rpgBindNormalBuffer(pack("3" + fmt, *raw), ty, 3 * size)
    _commit_one_vertex()
    assert mesh0().normals[0].vec3 == pytest.approx(list(expected), abs=1e-6)


def test_tangent_conversion(rpg):
    # ushort tangent: all four components biased, xyz renormalized
    rapi.rpgBindTangentBuffer(pack("4H", 65535, 32768, 32768, 0), noesis.RPGEODATA_USHORT, 8)
    rapi.rpgBindNormalBuffer(floats(0, 0, 1), noesis.RPGEODATA_FLOAT, 12)
    _commit_one_vertex()
    from openoesis import model
    t = mesh0().__dict__[model.DATA]["tangents"][0]
    bias = float(F32(32768) / F32(65535) * 2 - 1)
    assert list(t[:3]) == pytest.approx(list(_norm((1.0, bias, bias))), abs=1e-6)
    assert t[3] == -1.0


@pytest.mark.parametrize("channels,raw,expected", [
    (4, (255, 128, 0, 64), (1.0, 128 / 255, 0.0, 64 / 255)),
    (3, (255, 0, 51), (1.0, 0.0, 0.2, 1.0)),  # missing alpha is 1
])
def test_color_channels(rpg, channels, raw, expected):
    rapi.rpgBindColorBuffer(bytes(raw), noesis.RPGEODATA_UBYTE, channels, channels)
    _commit_one_vertex()
    c = mesh0().colors
    assert type(c[0]) is inc_noesis.NoeVec4
    assert c[0].vec4 == pytest.approx([float(F32(x)) for x in expected])


def test_color_float_values_are_not_clamped(rpg):
    rapi.rpgBindColorBuffer(floats(2, -1, 0.5, 4), noesis.RPGEODATA_FLOAT, 16, 4)
    _commit_one_vertex()
    assert tuple(mesh0().colors[0].vec4) == (2, -1, 0.5, 4)


def test_uv_sets(rpg):
    rapi.rpgBindUV1Buffer(floats(0.25, 0.75), noesis.RPGEODATA_FLOAT, 8)
    rapi.rpgBindUV2Buffer(pack("2H", 65535, 0), noesis.RPGEODATA_USHORT, 4)
    rapi.rpgBindUVXBuffer(floats(1, 2, 3), noesis.RPGEODATA_FLOAT, 12, 0, 3)
    rapi.rpgBindUVXBufferOfs(pack("4h", 0, 0, 32767, -32767), noesis.RPGEODATA_SHORT, 8, 1, 2, 4)
    _commit_one_vertex()
    m = mesh0()
    assert vecs(m.uvs) == [(0.25, 0.75, 0)]
    assert vecs(m.lmUVs) == [(1.0, 0.0, 0)]
    assert [vecs(u) for u in m.uvxList] == [[(1, 2, 3)], [(1.0, -1.0, 0)]]
    assert type(m.uvs[0]) is inc_noesis.NoeVec3


def test_bone_indices_and_weights(rpg):
    rapi.rpgBindBoneIndexBuffer(bytes([3, 1, 2, 0]), noesis.RPGEODATA_UBYTE, 2, 2)
    rapi.rpgBindBoneWeightBuffer(bytes([191, 64, 255, 0]), noesis.RPGEODATA_UBYTE, 2, 2)
    rapi.rpgBindPositionBuffer(floats(0, 0, 0, 1, 0, 0), noesis.RPGEODATA_FLOAT, 12)
    rapi.rpgCommitTriangles(None, 0, 2, noesis.RPGEO_POINTS)
    w = mesh0().weights
    assert type(w[0]) is inc_noesis.NoeVertWeight
    assert [list(x.indices) for x in w] == [[3, 1], [2, 0]]
    # 191/255 + 64/255 == 1 in float32: kept as they are
    assert [list(x.weights) for x in w] == [[float(F32(191) / F32(255)), float(F32(64) / F32(255))], [1.0, 0.0]]


# --- bone weights as the engine's commit makes them ---

def _weights(indices, idxType, idxCount, weights=None, wType=noesis.RPGEODATA_FLOAT, wCount=0, boneMap=None):
    """NoeVertWeights of one committed vertex."""
    rapi.rpgReset()
    if boneMap is not None:
        rapi.rpgSetBoneMap(boneMap)
    rapi.rpgBindBoneIndexBuffer(indices, idxType, len(indices), idxCount)
    if weights is not None:
        rapi.rpgBindBoneWeightBuffer(weights, wType, len(weights), wCount)
    _commit_one_vertex()
    w = mesh0().weights[0]
    return list(w.indices), list(w.weights)


def test_weights_are_normalized(rpg):
    assert _weights(bytes([0, 1]), noesis.RPGEODATA_UBYTE, 2, floats(1, 3), wCount=2) == ([0, 1], [0.25, 0.75])
    w = float(F32(1) / F32(3))
    assert _weights(bytes([0, 1, 2]), noesis.RPGEODATA_UBYTE, 3, floats(1, 1, 1), wCount=3)[1] == \
        [float(F32(1) / F32(3) * F32(1))] * 3 == [w] * 3


def test_zero_weights_become_a_single_full_weight(rpg):
    assert _weights(bytes([4, 5]), noesis.RPGEODATA_UBYTE, 2, floats(0, 0), wCount=2) == ([4, 5], [1.0, 0.0])
    assert _weights(bytes([4, 5]), noesis.RPGEODATA_UBYTE, 2, floats(-1, 0.5), wCount=2) == ([4, 5], [1.0, 0.0])


def test_missing_weight_buffer_gives_the_first_index_full_weight(rpg):
    assert _weights(bytes([7, 8, 9]), noesis.RPGEODATA_UBYTE, 3) == ([7, 8, 9], [1.0, 0.0, 0.0])


def test_one_weight_less_than_indices_fills_the_last(rpg):
    # 4 indices, 3 weights: the 4th is 1 - sum
    idx, w = _weights(bytes([0, 1, 2, 3]), noesis.RPGEODATA_UBYTE, 4, bytes([128, 64, 32]), noesis.RPGEODATA_UBYTE, 3)
    first = [F32(128) / F32(255), F32(64) / F32(255), F32(32) / F32(255)]
    last = F32(1) - (first[0] + first[1] + first[2])
    expected = first + [last]
    total = F32(0)
    for x in expected:
        total = F32(total + x)
    if total != 1:
        expected = [F32(1) / total * x for x in expected]
    assert w == [float(x) for x in expected]
    # the last weight is at least 0
    assert _weights(bytes([0, 1]), noesis.RPGEODATA_UBYTE, 2, floats(1.5), wCount=1)[1] == [1.0, 0.0]


def test_extra_weights_are_dropped(rpg):
    # the vertex has as many weights as bone indices
    assert _weights(bytes([0, 1]), noesis.RPGEODATA_UBYTE, 2, floats(0.5, 0.5, 9, 9), wCount=4) == ([0, 1], [0.5, 0.5])


def test_weights_without_bone_indices_are_ignored(rpg):
    rapi.rpgBindBoneWeightBuffer(floats(1), noesis.RPGEODATA_FLOAT, 4, 1)
    _commit_one_vertex()
    assert mesh0().weights == []


def test_bone_index_rules(rpg):
    # negative indices and 0xff (ubyte only) are bone 0
    assert _weights(bytes([0xFF, 2]), noesis.RPGEODATA_UBYTE, 2)[0] == [0, 2]
    assert _weights(bytes([0xFF, 2]), noesis.RPGEODATA_BYTE, 2)[0] == [0, 2]
    assert _weights(pack("2h", -5, 0xFF), noesis.RPGEODATA_SHORT, 2)[0] == [0, 0xFF]
    assert _weights(pack("2H", 0xFFFF, 3), noesis.RPGEODATA_USHORT, 2)[0] == [0xFFFF, 3]


def test_bone_map(rpg):
    assert _weights(bytes([0, 2, 1]), noesis.RPGEODATA_UBYTE, 3, boneMap=[10, 20, 30])[0] == [10, 30, 20]
    # past the end of the map: bone 0 (the engine warns)
    assert _weights(bytes([1, 3]), noesis.RPGEODATA_UBYTE, 2, boneMap=[10, 20])[0] == [20, 0]
    # the map is applied after the 0xff / negative rule
    assert _weights(bytes([0xFF, 1]), noesis.RPGEODATA_UBYTE, 2, boneMap=[10, 20])[0] == [0, 20]
    # None clears it
    rapi.rpgSetBoneMap(None)
    rapi.rpgBindBoneIndexBuffer(bytes([1]), noesis.RPGEODATA_UBYTE, 1, 1)
    _commit_one_vertex()
    assert list(committed()[-1].weights[0].indices) == [1]


def test_bone_map_arguments(rpg):
    rapi.rpgSetBoneMap((5, 6))
    rapi.rpgSetBoneMap([5, "x", 7.5])  # entries that are not ints are 0
    rapi.rpgBindBoneIndexBuffer(bytes([0, 1, 2]), noesis.RPGEODATA_UBYTE, 3, 3)
    _commit_one_vertex()
    assert list(mesh0().weights[0].indices) == [5, 0, 0]
    with pytest.raises(RuntimeError, match="^Did not pass valid list$"):
        rapi.rpgSetBoneMap(5)
    with pytest.raises(RuntimeError, match="^Did not pass valid list$"):
        rapi.rpgSetBoneMap(b"\x00\x01")
    with pytest.raises(RuntimeError, match="^List is not a valid size$"):
        rapi.rpgSetBoneMap([])
