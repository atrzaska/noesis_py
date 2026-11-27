"""Immediate-mode geometry: all 59 imm* functions.

Argument formats and messages follow NoesisPython.dll (list reader 18006f580, typed reader
180070330); the attribute state and triangle generation follow noesis.dll (rpgBegin/rpgEnd,
rpgVertex*, GenerateTriList 18000b370 without strip counts).
"""
import struct

import numpy as np
import pytest

import inc_noesis
import noesis
import rapi
from test_rpgeo_helpers import F32, floats, pack, tris, vecs

ALL_IMM = [
    "immBegin", "immEnd", "immVertex3", "immNormal3", "immTangent4", "immUV2", "immLMUV2", "immColor3", "immColor4",
    "immBoneIndex", "immBoneWeight", "immVertMorphIndex", "immUserData",
    "immVertexX", "immVertex3f", "immVertex3us", "immVertex3s", "immVertex3hf",
    "immNormalX", "immNormal3f", "immNormal3us", "immNormal3s", "immNormal3hf",
    "immTangentX", "immTangent4f", "immTangent4us", "immTangent4s", "immTangent4hf",
    "immUVX", "immUV2f", "immUV2us", "immUV2s", "immUV2hf",
    "immLMUVX", "immLMUV2f", "immLMUV2us", "immLMUV2s", "immLMUV2hf",
    "immColorX", "immColor3f", "immColor3us", "immColor3s", "immColor3hf",
    "immColor4f", "immColor4us", "immColor4s", "immColor4hf",
    "immBoneIndexX", "immBoneIndexub", "immBoneIndexb", "immBoneIndexus", "immBoneIndexs", "immBoneIndexui",
    "immBoneIndexi", "immBoneWeightX", "immBoneWeightf", "immBoneWeightus", "immBoneWeightub", "immBoneWeighthf",
]


def test_all_imm_functions_exist():
    assert len(ALL_IMM) == 59
    assert sorted(n for n in dir(rapi) if n.startswith("imm")) == sorted(ALL_IMM)


def model():
    return rapi.rpgConstructModel()


def mesh():
    """The first committed piece: immediate-mode feeds are checked as committed (a points-only
    context loses normals and uvs at construction, as in the engine)."""
    from test_rpgeo_helpers import committed

    return committed()[0]


def draw(prim, verts):
    rapi.immBegin(prim)
    for v in verts:
        rapi.immVertex3(list(v))
    rapi.immEnd()


# --- begin/end and primitives (no strip counts: the whole block is one strip) ---

LINE = [(i, i * i, 0) for i in range(6)]


@pytest.mark.parametrize("prim,count,expected", [
    (noesis.RPGEO_TRIANGLE, 6, [(0, 1, 2), (3, 4, 5)]),
    (noesis.RPGEO_TRIANGLE_STRIP, 5, [(0, 1, 2), (3, 2, 1), (2, 3, 4)]),
    # in immediate mode the flipped strip starts on the other parity throughout
    (noesis.RPGEO_TRIANGLE_STRIP_FLIPPED, 5, [(2, 1, 0), (1, 2, 3), (4, 3, 2)]),
    (noesis.RPGEO_TRIANGLE_FAN, 5, [(0, 1, 2), (0, 2, 3), (0, 3, 4)]),
    (noesis.RPGEO_POLYGON, 5, [(0, 1, 2), (3, 0, 2), (4, 0, 3)]),
    (noesis.RPGEO_QUAD, 4, [(0, 1, 2), (3, 2, 1)]),
    (noesis.RPGEO_QUAD_ABC_BCD, 4, [(0, 1, 2), (1, 2, 3)]),
    (noesis.RPGEO_QUAD_ABC_ACD, 4, [(0, 1, 2), (0, 2, 3)]),
    (noesis.RPGEO_QUAD_ABC_DCA, 4, [(0, 1, 2), (3, 2, 0)]),
    (noesis.RPGEO_QUAD_STRIP, 6, [(0, 1, 2), (4, 3, 2), (3, 4, 5)]),
])
def test_primitives(rpg, prim, count, expected):
    draw(prim, LINE[:count])
    m = mesh()
    assert vecs(m.positions) == LINE[:count]
    assert tris(m) == expected


def test_triangle_block_with_a_partial_triangle_has_no_triangles(rpg):
    draw(noesis.RPGEO_TRIANGLE, LINE[:4])
    assert (rapi.rpgGetVertexCount(), rapi.rpgGetTriangleCount()) == (4, 0)


def test_blocks_add_to_the_context(rpg):
    draw(noesis.RPGEO_TRIANGLE, LINE[:3])
    draw(noesis.RPGEO_TRIANGLE, LINE[3:6])
    assert (rapi.rpgGetVertexCount(), rapi.rpgGetTriangleCount()) == (6, 2)
    m = model().meshes[0]  # same name/material: construction merges them into one mesh
    assert tris(m) == [(0, 1, 2), (3, 4, 5)]


def test_vertices_outside_begin_end_are_dropped(rpg):
    rapi.immVertex3([1, 2, 3])
    rapi.immEnd()  # End before Begin: only a warning
    draw(noesis.RPGEO_TRIANGLE, LINE[:3])
    assert vecs(mesh().positions) == LINE[:3]


def test_begin_inside_begin_is_ignored(rpg):
    rapi.immBegin(noesis.RPGEO_TRIANGLE)
    rapi.immVertex3([0, 0, 0])
    rapi.immBegin(noesis.RPGEO_POINTS)  # the engine warns and keeps the first block
    rapi.immVertex3([1, 0, 0])
    rapi.immVertex3([0, 1, 0])
    rapi.immEnd()
    assert rapi.rpgGetTriangleCount() == 1


def test_names_and_materials_apply(rpg):
    rapi.rpgSetName("a")
    rapi.rpgSetMaterial("m")
    draw(noesis.RPGEO_TRIANGLE, LINE[:3])
    m = mesh()
    assert (m.name, m.matName) == ("a", "m")


# --- list feeds ---

@pytest.mark.parametrize("feed,n", [
    (rapi.immVertex3, 3), (rapi.immNormal3, 3), (rapi.immTangent4, 4), (rapi.immUV2, 2),
    (rapi.immLMUV2, 2), (rapi.immColor3, 3), (rapi.immColor4, 4),
])
def test_list_feed_arguments(rpg, feed, n):
    rapi.immBegin(noesis.RPGEO_POINTS)
    feed([0.5] * n)
    feed(tuple([1] * (n + 2)))  # extra items are ignored
    with pytest.raises(RuntimeError, match="^Not enough items in list$"):
        feed([0] * (n - 1))
    with pytest.raises(RuntimeError, match="^Not enough items in tuple$"):
        feed((0,) * (n - 1))
    with pytest.raises(RuntimeError, match="^Unparsable entry in list$"):
        feed(["x"] * n)
    with pytest.raises(RuntimeError, match="^Unparsable entry in tuple$"):
        feed((None,) * n)
    # only lists and tuples: not NoeVec3 or other sequences
    for bad in [inc_noesis.NoeVec4([1, 2, 3, 4]), np.zeros(n), b"\0" * n, 5]:
        with pytest.raises(RuntimeError, match="^Invalid list type$"):
            feed(bad)


def test_attributes(rpg):
    rapi.immBegin(noesis.RPGEO_TRIANGLE)
    rapi.immNormal3([0, 0, 1])
    rapi.immTangent4([1, 0, 0, -1])
    rapi.immUV2([0.25, 0.5])
    rapi.immLMUV2([0.75, 1])
    rapi.immColor4([1, 0.5, 0, 0.25])
    rapi.immVertex3([0, 0, 0])
    rapi.immColor3([0, 1, 0])  # alpha: 1
    rapi.immUV2([1, 1], 2)  # uv slot 2: the first UVX set
    rapi.immVertex3([1, 0, 0])
    rapi.immVertex3([0, 1, 0])
    rapi.immEnd()
    m = mesh()
    assert vecs(m.normals) == [(0, 0, 1)] * 3
    assert vecs(m.uvs) == [(0.25, 0.5, 0)] * 3
    assert vecs(m.lmUVs) == [(0.75, 1, 0)] * 3
    assert vecs(m.colors) == [(1, 0.5, 0, 0.25), (0, 1, 0, 1), (0, 1, 0, 1)]
    assert [vecs(u) for u in m.uvxList] == [[(0, 0, 0), (1, 1, 0), (1, 1, 0)]]
    t = m.tangents[0]
    assert type(t) is inc_noesis.NoeMat43
    assert vecs(t.mat43) == [(0, 0, 1), (0, -1, 0), (1, 0, 0), (0, 0, 0)]


def test_attribute_state_persists_across_blocks(rpg):
    # the state belongs to the context, so values set before immBegin or in an earlier
    # block apply until changed
    rapi.immColor3([1, 0, 0])
    draw(noesis.RPGEO_TRIANGLE, LINE[:3])
    draw(noesis.RPGEO_TRIANGLE, LINE[3:6])
    assert vecs(model().meshes[0].colors) == [(1, 0, 0, 1)] * 6


def test_none_unsets_an_attribute(rpg):
    rapi.immNormal3([0, 0, 1])
    rapi.immUV2([0.5, 0.5])
    rapi.immNormal3(None)
    rapi.immUV2(None)
    rapi.immColor4f(None)
    draw(noesis.RPGEO_TRIANGLE, LINE[:3])
    m = mesh()
    assert (m.normals, m.uvs, m.colors) == ([], [], [])


def test_none_position_emits_nothing(rpg):
    rapi.immBegin(noesis.RPGEO_POINTS)
    rapi.immVertex3(None)
    rapi.immVertex3f(None)
    rapi.immVertex3([1, 2, 3])
    rapi.immEnd()
    assert rapi.rpgGetVertexCount() == 1


# --- buffer feeds ---

def _one(feed_attr):
    rapi.immBegin(noesis.RPGEO_POINTS)
    feed_attr()
    rapi.immVertex3([0, 0, 0])
    rapi.immEnd()
    return mesh()


@pytest.mark.parametrize("feed,data,expected", [
    (rapi.immVertex3f, floats(1, 2, 3), (1, 2, 3)),
    (rapi.immVertex3hf, pack("3H", 0x3C00, 0xC000, 0x3800), (1, -2, 0.5)),
    (rapi.immVertex3s, pack("3h", 32767, -32767, 0), (1, -1, 0)),
    (rapi.immVertex3us, pack("3H", 65535, 0, 65535), (1, 0, 1)),
])
def test_typed_vertex_feeds(rpg, feed, data, expected):
    rapi.immBegin(noesis.RPGEO_POINTS)
    feed(b"\xAA" * 4 + data, 4)  # at an offset
    feed(data)
    rapi.immEnd()
    assert vecs(mesh().positions) == [expected, expected]


def test_typed_vertex_feed_values(rpg):
    rapi.immBegin(noesis.RPGEO_POINTS)
    rapi.immVertex3us(pack("3H", 1, 2, 3))
    rapi.immVertex3s(pack("3h", -32768, 100, 0))
    rapi.immEnd()
    assert vecs(mesh().positions) == [
        tuple(float(F32(x) / F32(65535)) for x in (1, 2, 3)),
        tuple(float(F32(x) / F32(32767)) for x in (-32768, 100, 0)),
    ]


def _norm(v):
    v = np.array(v, np.float32)
    return list(v / np.sqrt(np.float32((v * v).sum())))


@pytest.mark.parametrize("feed,data,expected", [
    # immediate-mode normals are always renormalized, unsigned types biased
    (rapi.immNormal3f, floats(0, 0, 2), [0, 0, 1]),
    (rapi.immNormal3hf, pack("3H", 0, 0x4000, 0), [0, 1, 0]),
    (rapi.immNormal3s, pack("3h", 0, 0, -32767), [0, 0, -1]),
    (rapi.immNormal3us, pack("3H", 65535, 32768, 32768), _norm([1, F32(32768) / F32(65535) * 2 - 1] + [F32(32768) / F32(65535) * 2 - 1])),
    (lambda d: rapi.immNormalX(d, noesis.RPGEODATA_UBYTE, 3), bytes([128, 255, 128]), _norm([F32(128) / F32(255) * 2 - 1, 1, F32(128) / F32(255) * 2 - 1])),
])
def test_typed_normal_feeds(rpg, feed, data, expected):
    n = _one(lambda: feed(data)).normals[0]
    assert list(n.vec3) == pytest.approx([float(x) for x in expected], abs=1e-6)


@pytest.mark.parametrize("feed,data", [
    (rapi.immTangent4f, floats(0, 2, 0, -1)),
    (rapi.immTangent4hf, pack("4H", 0, 0x4000, 0, 0xBC00)),
    (rapi.immTangent4s, pack("4h", 0, 32767, 0, -32767)),
    (rapi.immTangent4us, pack("4H", 32768, 65535, 32768, 0)),
    (lambda d: rapi.immTangentX(d, noesis.RPGEODATA_FLOAT, 4), floats(0, 3, 0, -1)),
])
def test_typed_tangent_feeds(rpg, feed, data):
    from openoesis import model
    m = _one(lambda: feed(data))
    t = m.__dict__[model.DATA]["tangents"][0]
    assert list(t[:3]) == pytest.approx([0, 1, 0], abs=1e-4)
    assert t[3] == pytest.approx(-1)


@pytest.mark.parametrize("feed,data,expected", [
    (rapi.immUV2f, floats(0.25, 0.5), (0.25, 0.5, 0)),
    (rapi.immUV2hf, pack("2H", 0x3400, 0x3C00), (0.25, 1, 0)),
    (rapi.immUV2s, pack("2h", 32767, -32767), (1, -1, 0)),
    (rapi.immUV2us, pack("2H", 65535, 0), (1, 0, 0)),
])
def test_typed_uv_feeds_and_slots(rpg, feed, data, expected):
    rapi.immBegin(noesis.RPGEO_POINTS)
    feed(data)
    feed(b"\0\0" + data, 2, 1)  # offset, uv slot 1 (lightmap)
    feed(data, 0, 3)  # slot 3: the second UVX set
    rapi.immVertex3([0, 0, 0])
    rapi.immEnd()
    m = mesh()
    assert vecs(m.uvs) == [expected]
    assert vecs(m.lmUVs) == [expected]
    assert vecs(m.uvxList[1]) == [expected]


@pytest.mark.parametrize("feed,data,expected", [
    (rapi.immLMUV2f, floats(0.25, 0.5), (0.25, 0.5, 0)),
    (rapi.immLMUV2hf, pack("2H", 0x3400, 0x3C00), (0.25, 1, 0)),
    (rapi.immLMUV2s, pack("2h", 32767, -32767), (1, -1, 0)),
    (rapi.immLMUV2us, pack("2H", 65535, 0), (1, 0, 0)),
    (lambda d: rapi.immLMUVX(d, noesis.RPGEODATA_FLOAT, 2), floats(0.25, 0.5), (0.25, 0.5, 0)),
])
def test_typed_lightmap_uv_feeds(rpg, feed, data, expected):
    m = _one(lambda: feed(data))
    assert vecs(m.lmUVs) == [expected]
    assert m.uvs == []


def test_uvx_feed_is_uv_set_0(rpg):
    m = _one(lambda: rapi.immUVX(b"\0\0\0\0" + floats(0.5, 0.25), noesis.RPGEODATA_FLOAT, 2, 4))
    assert vecs(m.uvs) == [(0.5, 0.25, 0)]


@pytest.mark.parametrize("feed,data,expected", [
    (rapi.immColor3f, floats(1, 0.5, 0), (1, 0.5, 0, 1)),
    (rapi.immColor3hf, pack("3H", 0x3C00, 0x3800, 0), (1, 0.5, 0, 1)),
    (rapi.immColor3s, pack("3h", 32767, 0, -32767), (1, 0, -1, 1)),
    (rapi.immColor3us, pack("3H", 65535, 0, 65535), (1, 0, 1, 1)),
    (rapi.immColor4f, floats(1, 0.5, 0, 0.25), (1, 0.5, 0, 0.25)),
    (rapi.immColor4hf, pack("4H", 0x3C00, 0x3800, 0, 0x3400), (1, 0.5, 0, 0.25)),
    (rapi.immColor4s, pack("4h", 32767, 0, -32767, 32767), (1, 0, -1, 1)),
    (rapi.immColor4us, pack("4H", 65535, 0, 65535, 0), (1, 0, 1, 0)),
    (lambda d: rapi.immColorX(d, noesis.RPGEODATA_UBYTE, 4), bytes([255, 0, 255, 0]), (1, 0, 1, 0)),
    (lambda d: rapi.immColorX(d, noesis.RPGEODATA_UBYTE, 3), bytes([255, 0, 255]), (1, 0, 1, 1)),
])
def test_typed_color_feeds(rpg, feed, data, expected):
    assert vecs(_one(lambda: feed(data)).colors) == [expected]


def test_vertex_x_feed(rpg):
    rapi.immBegin(noesis.RPGEO_POINTS)
    rapi.immVertexX(floats(9, 1, 2, 3), noesis.RPGEODATA_FLOAT, 3, 4)
    rapi.immVertexX(pack("2h", 32767, 0), noesis.RPGEODATA_SHORT, 2)  # missing z is 0
    rapi.immEnd()
    assert vecs(mesh().positions) == [(1, 2, 3), (1, 0, 0)]


@pytest.mark.parametrize("feed,data", [
    (lambda d, n: rapi.immBoneIndexub(d, n), bytes([3, 1])),
    (lambda d, n: rapi.immBoneIndexb(d, n), struct.pack("<2b", 3, 1)),
    (lambda d, n: rapi.immBoneIndexus(d, n), pack("2H", 3, 1)),
    (lambda d, n: rapi.immBoneIndexs(d, n), pack("2h", 3, 1)),
    (lambda d, n: rapi.immBoneIndexui(d, n), pack("2I", 3, 1)),
    (lambda d, n: rapi.immBoneIndexi(d, n), pack("2i", 3, 1)),
    (lambda d, n: rapi.immBoneIndexX(d, noesis.RPGEODATA_USHORT, n), pack("2H", 3, 1)),
    (lambda d, n: rapi.immBoneIndex([3, 1]), b""),
])
def test_bone_index_feeds(rpg, feed, data):
    m = _one(lambda: (feed(data, 2), rapi.immBoneWeight([0.75, 0.25])))
    w = m.weights[0]
    assert type(w) is inc_noesis.NoeVertWeight
    assert (list(w.indices), list(w.weights)) == ([3, 1], [0.75, 0.25])


@pytest.mark.parametrize("feed,data", [
    (lambda d: rapi.immBoneWeightf(d, 2), floats(0.75, 0.25)),
    (lambda d: rapi.immBoneWeighthf(d, 2), pack("2H", 0x3A00, 0x3400)),
    (lambda d: rapi.immBoneWeightX(d, noesis.RPGEODATA_FLOAT, 2), floats(0.75, 0.25)),
    (lambda d: rapi.immBoneWeightf(b"\0" * 8 + d, 2, 8), floats(0.75, 0.25)),
])
def test_bone_weight_feeds(rpg, feed, data):
    m = _one(lambda: (rapi.immBoneIndex([3, 1]), feed(data)))
    assert list(m.weights[0].weights) == [0.75, 0.25]


def test_normalized_bone_weight_feeds(rpg):
    m = _one(lambda: (rapi.immBoneIndex([0, 1]), rapi.immBoneWeightub(bytes([255, 0]), 2)))
    assert list(m.weights[0].weights) == [1, 0]
    rapi.rpgReset()
    m = _one(lambda: (rapi.immBoneIndex([0, 1]), rapi.immBoneWeightus(pack("2H", 0, 65535), 2)))
    assert list(m.weights[0].weights) == [0, 1]


# --- buffer feed argument checks ---

BAD_DATA = "The data provided cannot be interpreted as a bytearray or is too small for the requested data."


@pytest.mark.parametrize("call", [
    lambda: rapi.immVertex3f(floats(1, 2)),
    lambda: rapi.immVertex3f(floats(1, 2, 3), 4),
    lambda: rapi.immNormal3us(b"\0" * 5),
    lambda: rapi.immTangent4hf(b"\0" * 7),
    lambda: rapi.immUV2s(b"\0" * 3),
    lambda: rapi.immLMUV2f(b""),
    lambda: rapi.immColor4f(5),
    lambda: rapi.immBoneIndexub(b"\0", 2),
    lambda: rapi.immBoneWeightf(floats(1), 2),
    lambda: rapi.immVertexX(b"\0\0", noesis.RPGEODATA_FLOAT, 1),
])
def test_bad_buffers(rpg, call):
    with pytest.raises(RuntimeError, match="^" + BAD_DATA + "$"):
        call()


@pytest.mark.parametrize("feed", [
    rapi.immVertexX, rapi.immNormalX, rapi.immTangentX, rapi.immUVX, rapi.immLMUVX, rapi.immColorX,
    rapi.immBoneIndexX, rapi.immBoneWeightX,
])
def test_x_feed_checks(rpg, feed):
    with pytest.raises(RuntimeError, match="^Invalid data type.$"):
        feed(floats(1, 2, 3, 4), 9, 3)
    with pytest.raises(RuntimeError, match="^Invalid data type.$"):
        feed(floats(1, 2, 3, 4), -1, 3)
    with pytest.raises(RuntimeError, match="^Invalid element count.$"):
        feed(floats(1, 2, 3, 4), noesis.RPGEODATA_FLOAT, 0)


@pytest.mark.parametrize("feed", [
    rapi.immBoneIndexub, rapi.immBoneIndexb, rapi.immBoneIndexus, rapi.immBoneIndexs, rapi.immBoneIndexui,
    rapi.immBoneIndexi, rapi.immBoneWeightf, rapi.immBoneWeightus, rapi.immBoneWeightub, rapi.immBoneWeighthf,
])
def test_counted_feed_checks(rpg, feed):
    with pytest.raises(RuntimeError, match="^Invalid element count.$"):
        feed(floats(1, 2), 0)


# --- user data and morph index ---

def test_user_data(rpg):
    rapi.immBegin(noesis.RPGEO_TRIANGLE)
    for i in range(3):
        rapi.immUserData("id", struct.pack("<I", 100 + i))
        rapi.immVertex3([i, 0, 0])
    rapi.immEnd()
    s = mesh().userStreams
    assert len(s) == 1
    assert type(s[0]) is inc_noesis.NoeUserStream
    assert s[0].name == "id"
    assert bytes(s[0].data) == struct.pack("<3I", 100, 101, 102)


def test_user_data_arguments(rpg):
    rapi.immUserData("id", b"\1", 0)
    rapi.immUserData("id", None)  # unsets
    with pytest.raises(RuntimeError, match="^Failed to acquire buffer bytes$"):
        rapi.immUserData("id", b"")
    draw(noesis.RPGEO_TRIANGLE, LINE[:3])
    assert mesh().userStreams == []


def test_vert_morph_index(rpg):
    # without a committed frame set the index is ignored
    rapi.immVertMorphIndex(0)
    draw(noesis.RPGEO_TRIANGLE, LINE[:3])
    assert mesh().morphList == []
    rapi.rpgReset()
    # vertices take the set's values at their morph index; -1 clears it (zeros)
    rapi.rpgFeedMorphTargetPositions(floats(0, 9, 0, 1, 9, 0), noesis.RPGEODATA_FLOAT, 12)
    rapi.rpgCommitMorphFrame(2)
    rapi.rpgCommitMorphFrameSet()
    rapi.immBegin(noesis.RPGEO_TRIANGLE)
    for index, v in zip((1, 0, -1), LINE[:3]):
        rapi.immVertMorphIndex(index)
        rapi.immVertex3(list(v))
    rapi.immEnd()
    (frame,) = mesh().morphList
    assert [tuple(p) for p in frame.positions] == [(1, 9, 0), (0, 9, 0), (0, 0, 0)]