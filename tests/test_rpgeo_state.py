"""rpgeo state: names, materials, transforms, scale/bias, options, morphs, user data, counts and
the processing passes (rpgSmoothNormals, rpgFlatNormals, rpgSmoothTangents,
rpgUnifyBinormals, rpgOptimize, rpgCreatePlaneSpaceUVs, rpgSkinPreconstructedVertsToBones).

Transforms follow noesis.dll's commit: position scale/bias and per-uv-set scale/bias
(180002470), then Math_TransformPointByMatrix / TransformNormalByMatrix (row i . v, as
NoeMat43.transformPoint does) with the normal renormalized; morph frames take them when
committed (180008940).
"""
import struct

import numpy as np
import pytest

import inc_noesis
from inc_noesis import NoeBone, NoeMat43, NoeVec3
import noesis
import rapi
from openoesis import model as rsmodel
from test_rpgeo_helpers import F32, QUAD, bindQuad, commit, floats, mesh0, tris, ushorts, vecs


def meshes():
    return rapi.rpgConstructModel().meshes


# --- names, materials, lightmaps ---

def test_defaults(rpg):
    bindQuad()
    commit([0, 1, 2])
    m = mesh0()
    assert (m.name, m.matName, m.lmMatName) == ("default", "default", "")


def test_names_and_materials(rpg):
    bindQuad()
    rapi.rpgSetName("body")
    rapi.rpgSetMaterial("skin")
    rapi.rpgSetLightmap("lm")
    commit([0, 1, 2])
    m = mesh0()
    assert (m.name, m.matName, m.lmMatName) == ("body", "skin", "lm")


def test_tables_are_case_insensitive_and_keep_the_first_spelling(rpg):
    bindQuad()
    rapi.rpgSetName("Body")
    rapi.rpgSetMaterial("Skin")
    commit([0, 1, 2])
    rapi.rpgSetName("BODY")
    rapi.rpgSetMaterial("SKIN")
    commit([1, 3, 2])
    ms = meshes()
    assert len(ms) == 1  # same name and material: one mesh
    assert (ms[0].name, ms[0].matName) == ("Body", "Skin")
    # lightmaps share the material table
    rapi.rpgSetLightmap("skin")
    commit([0, 1, 2])
    assert meshes()[-1].lmMatName == "Skin"


def test_clear_materials_and_names(rpg):
    bindQuad()
    rapi.rpgSetName("a")
    rapi.rpgSetMaterial("m")
    rapi.rpgSetLightmap("l")
    rapi.rpgClearMaterials()
    rapi.rpgClearNames()
    commit([0, 1, 2])
    m = mesh0()
    assert (m.name, m.matName, m.lmMatName) == ("default", "default", "")


# --- transform and scale/bias ---

ROT = NoeMat43((NoeVec3((0, 1, 0)), NoeVec3((-2, 0, 0)), NoeVec3((0, 0, 1)), NoeVec3((10, 20, 30))))


def test_transform_is_transform_point(rpg):
    rapi.rpgBindPositionBuffer(floats(1, 0, 0, 0, 1, 0, 0, 0, 1), noesis.RPGEODATA_FLOAT, 12)
    rapi.rpgBindNormalBuffer(floats(1, 0, 0, 0, 1, 0, 0, 0, 1), noesis.RPGEODATA_FLOAT, 12)
    rapi.rpgBindTangentBuffer(floats(*[1, 0, 0, 1] * 3), noesis.RPGEODATA_FLOAT, 16)
    rapi.rpgSetTransform(ROT)
    commit([0, 1, 2])
    m = mesh0()
    pts = [NoeVec3((1, 0, 0)), NoeVec3((0, 1, 0)), NoeVec3((0, 0, 1))]
    assert vecs(m.positions) == [tuple(ROT.transformPoint(p)) for p in pts] == [(10, 18, 30), (11, 20, 30), (10, 20, 31)]
    # normals: rotated by the 3x3 part and renormalized
    assert vecs(m.normals) == [(0, -1, 0), (1, 0, 0), (0, 0, 1)]
    # tangents are not transformed
    assert list(m.__dict__[rsmodel.DATA]["tangents"][0]) == [1, 0, 0, 1]


def test_transformed_normals_have_no_negative_zero(rpg):
    """A normal's transformed component that sums to -0 comes out +0 (openoesis' rpgeo.rs adds
    0 where a point gets the origin)."""
    rapi.rpgBindPositionBuffer(floats(1, 0, 0, 0, 1, 0, 0, 0, 1), noesis.RPGEODATA_FLOAT, 12)
    rapi.rpgBindNormalBuffer(floats(1, 0, 0, 1, 0, 0, 1, 0, 0), noesis.RPGEODATA_FLOAT, 12)
    rapi.rpgSetTransform(NoeMat43((NoeVec3((-1, -0.0, -0.0)), NoeVec3((-0.0, -1, -0.0)), NoeVec3((-0.0, -0.0, 1)),
                                   NoeVec3((0, 0, 0)))))
    commit([0, 1, 2])
    n = np.asarray(mesh0().__dict__[rsmodel.DATA]["normals"])
    assert n[0].tolist() == [-1, 0, 0] and not np.signbit(n[:, 1:]).any()


def test_transform_none_and_bad_matrix(rpg):
    rapi.rpgSetTransform(ROT)
    rapi.rpgSetTransform(None)
    bindQuad()
    commit([0, 1, 2])
    assert vecs(mesh0().positions) == [(0, 0, 0), (1, 0, 0), (0, 1, 0)]
    with pytest.raises(RuntimeError, match="^Invalid matrix$"):
        rapi.rpgSetTransform(5)


def test_transform_applies_at_commit(rpg):
    bindQuad()
    rapi.rpgSetTransform(NoeMat43((NoeVec3((1, 0, 0)), NoeVec3((0, 1, 0)), NoeVec3((0, 0, 1)), NoeVec3((5, 0, 0)))))
    commit([0, 1, 2])
    rapi.rpgSetTransform(None)
    commit([1, 3, 2])
    assert [p[0] for p in mesh0().positions] == [5, 6, 5, 1, 1, 0]


def test_pos_scale_bias(rpg):
    bindQuad()
    rapi.rpgSetPosScaleBias(NoeVec3((2, 3, 4)), NoeVec3((1, 1, 1)))
    commit([1, 3, 2])
    assert vecs(mesh0().positions) == [(3, 1, 1), (3, 4, 1), (1, 4, 1)]
    rapi.rpgReset()
    bindQuad()
    rapi.rpgSetPosScaleBias(None, NoeVec3((0, 0, 7)))  # missing scale: 1
    commit([3, 1, 2])
    assert vecs(mesh0().positions)[0] == (1, 1, 7)
    rapi.rpgReset()
    bindQuad()
    rapi.rpgSetPosScaleBias(NoeVec3((2, 2, 2)), NoeVec3((0, 0, 7)))
    rapi.rpgSetPosScaleBias(None, None)  # off
    commit([3, 1, 2])
    assert vecs(mesh0().positions)[0] == (1, 1, 0)


def test_scale_bias_before_transform(rpg):
    bindQuad()
    rapi.rpgSetPosScaleBias(NoeVec3((2, 2, 2)), NoeVec3((0, 0, 0)))
    rapi.rpgSetTransform(ROT)
    commit([1, 3, 2])
    assert vecs(mesh0().positions)[0] == tuple(ROT.transformPoint(NoeVec3((2, 0, 0))))


def test_uv_scale_bias_per_uv_set(rpg):
    bindQuad()
    uv = floats(0.5, 0.25, 1, 1, 0, 0, 1, 0)
    rapi.rpgBindUV1Buffer(uv, noesis.RPGEODATA_FLOAT, 8)
    rapi.rpgBindUV2Buffer(uv, noesis.RPGEODATA_FLOAT, 8)
    rapi.rpgBindUVXBuffer(uv, noesis.RPGEODATA_FLOAT, 8, 0, 2)
    rapi.rpgSetUVScaleBias(NoeVec3((2, -1, 5)), NoeVec3((1, 1, 9)))  # slot 0: UV1, x and y only
    rapi.rpgSetUVScaleBias(NoeVec3((10, 10, 10)), None, 1)  # UV2
    rapi.rpgSetUVScaleBias(None, NoeVec3((0, 3, 0)), 2)  # the first UVX set
    commit([0, 1, 2])
    m = mesh0()
    assert vecs(m.uvs)[0] == (2, 0.75, 0)
    assert vecs(m.lmUVs)[0] == (5, 2.5, 0)
    assert vecs(m.uvxList[0])[0] == (0.5, 3.25, 0)
    rapi.rpgSetUVScaleBias(None, None)  # off for UV1 only
    commit([3, 1, 2])
    m = mesh0()
    assert vecs(m.uvs)[3] == (1, 0, 0)
    assert vecs(m.lmUVs)[3] == (10, 0, 0)


# --- options ---

OPTIONS = ["RPGOPT_BIGENDIAN", "RPGOPT_TRIWINDBACKWARD", "RPGOPT_TANMATROTATE", "RPGOPT_DERIVEBONEORIS",
           "RPGOPT_FILLINWEIGHTS", "RPGOPT_SWAPHANDEDNESS", "RPGOPT_UNSAFE", "RPGOPT_MORPH_RELATIVEPOSITIONS",
           "RPGOPT_MORPH_RELATIVENORMALS", "RPGOPT_SNAPTANGENTW", "RPGOPT_GEOTWOSIDEDPRV",
           "RPGOPT_SANITIZEWEIGHTS", "RPGOPT_FIXTRIWINDINGS", "RPGOPT_NOINDEXLIMIT"]


@pytest.mark.parametrize("name", OPTIONS)
def test_set_and_get_option(rpg, name):
    opt = getattr(noesis, name)
    assert rapi.rpgGetOption(opt) == 0
    rapi.rpgSetOption(opt, 1)
    assert rapi.rpgGetOption(opt) == 1
    assert all(rapi.rpgGetOption(getattr(noesis, o)) == 0 for o in OPTIONS if o != name)
    rapi.rpgSetOption(opt, 5)  # any non-zero value enables
    assert rapi.rpgGetOption(opt) == 1
    rapi.rpgSetOption(opt, 0)
    assert rapi.rpgGetOption(opt) == 0


def test_set_endian_and_tri_winding_set_the_options(rpg):
    rapi.rpgSetEndian(1)
    rapi.rpgSetTriWinding(1)
    assert rapi.rpgGetOption(noesis.RPGOPT_BIGENDIAN) == rapi.rpgGetOption(noesis.RPGOPT_TRIWINDBACKWARD) == 1
    rapi.rpgSetEndian(0)
    rapi.rpgSetTriWinding(0)
    assert rapi.rpgGetOption(noesis.RPGOPT_BIGENDIAN) == rapi.rpgGetOption(noesis.RPGOPT_TRIWINDBACKWARD) == 0


def _tangent_quad():
    bindQuad()
    rapi.rpgBindNormalBuffer(floats(*[0, 0, 1] * 4), noesis.RPGEODATA_FLOAT, 12)
    rapi.rpgBindTangentBuffer(floats(1, 0, 0, 0.5, 1, 0, 0, -0.25, 1, 0, 0, 0, 1, 0, 0, 1), noesis.RPGEODATA_FLOAT, 16)
    commit([0, 1, 2, 2, 1, 3])


def test_swap_handedness(rpg):
    _tangent_quad()
    rapi.rpgSetOption(noesis.RPGOPT_SWAPHANDEDNESS, 1)
    m = mesh0()
    assert vecs(m.positions) == [(0, 0, 0), (-1, 0, 0), (0, 1, 0), (-1, 1, 0)]
    assert vecs(m.normals)[0] == (0, 0, 1)
    t = m.__dict__[rsmodel.DATA]["tangents"]
    assert [list(v) for v in t[:2]] == [[-1, 0, 0, -0.5], [-1, 0, 0, 0.25]]
    # mirroring reverses the winding
    assert tris(m) == [(2, 1, 0), (3, 1, 2)]
    # and with RPGOPT_TRIWINDBACKWARD the two cancel
    rapi.rpgSetOption(noesis.RPGOPT_TRIWINDBACKWARD, 1)
    assert tris(mesh0()) == [(0, 1, 2), (2, 1, 3)]


def test_swap_handedness_mirrors_normals(rpg):
    bindQuad()
    rapi.rpgBindNormalBuffer(floats(*[1, 0, 0] * 4), noesis.RPGEODATA_FLOAT, 12)
    commit([0, 1, 2])
    rapi.rpgSetOption(noesis.RPGOPT_SWAPHANDEDNESS, 1)
    assert vecs(mesh0().normals) == [(-1, 0, 0)] * 3


def test_swap_handedness_mirrors_morphs(rpg):
    _morph_mesh([0, 1, 2], [[2, 3, 4] * 4], normals=[0, 0, 1] * 4)
    rapi.rpgSetOption(noesis.RPGOPT_SWAPHANDEDNESS, 1)
    f = mesh0().morphList[0]
    assert vecs(f.positions) == [(-2, 3, 4)] * 3
    assert vecs(f.normals) == [(0, 1, 0)] * 3  # x of (0, 1, 0) is 0 either way
    rapi.rpgReset()
    bindQuad()
    rapi.rpgFeedMorphTargetNormals(floats(*[1, 0, 0] * 4), noesis.RPGEODATA_FLOAT, 12)
    rapi.rpgCommitMorphFrame(4)
    rapi.rpgCommitMorphFrameSet()
    commit([0, 1, 2])
    rapi.rpgSetOption(noesis.RPGOPT_SWAPHANDEDNESS, 1)
    assert vecs(mesh0().morphList[0].normals) == [(-1, 0, 0)] * 3


def test_fix_tri_windings(rpg):
    bindQuad()
    # normals point down -z, against the +z face normal of (0, 1, 2)
    rapi.rpgBindNormalBuffer(floats(*[0, 0, -1] * 4), noesis.RPGEODATA_FLOAT, 12)
    commit([0, 1, 2, 2, 3, 1])
    rapi.rpgSetOption(noesis.RPGOPT_FIXTRIWINDINGS, 1)
    # the first triangle is flipped; the second ((0,1)->(1,1)->(1,0)) already faces -z
    assert tris(mesh0()) == [(2, 1, 0), (2, 3, 1)]


def test_snap_tangent_w(rpg):
    _tangent_quad()
    rapi.rpgSetOption(noesis.RPGOPT_SNAPTANGENTW, 1)
    t = mesh0().__dict__[rsmodel.DATA]["tangents"]
    assert list(t[:, 3]) == [1, -1, 1, 1]


def test_tangent_matrices(rpg):
    _tangent_quad()
    t = mesh0().tangents
    assert len(t) == 4 and all(type(x) is NoeMat43 for x in t)
    # rows: normal, cross(normal, tangent) * w, tangent, zero
    assert vecs(t[0].mat43) == [(0, 0, 1), (0, 0.5, 0), (1, 0, 0), (0, 0, 0)]
    assert vecs(t[1].mat43) == [(0, 0, 1), (0, -0.25, 0), (1, 0, 0), (0, 0, 0)]
    rapi.rpgSetOption(noesis.RPGOPT_TANMATROTATE, 1)
    assert vecs(mesh0().tangents[0].mat43) == [(0, 0, 1), (1, 0, 0), (0, 0.5, 0), (0, 0, 0)]
    # the undocumented RPGOPT_TANGENT0HACK (0x400): w == 0 gives rows of the normal
    rapi.rpgSetOption(noesis.RPGOPT_TANMATROTATE, 0)
    rapi.rpgSetOption(0x400, 1)
    t = mesh0().tangents
    assert vecs(t[2].mat43) == [(0, 0, 1), (0, 0, 1), (0, 0, 1), (0, 0, 0)]
    assert vecs(t[3].mat43) == [(0, 0, 1), (0, 1, 0), (1, 0, 0), (0, 0, 0)]


def test_no_index_limit(rpg):
    n = 70000
    pos = np.zeros((n, 3), np.float32)
    pos[:, 0] = np.arange(n)
    rapi.rpgBindPositionBuffer(pos.tobytes(), noesis.RPGEODATA_FLOAT, 12)
    rapi.rpgCommitTriangles(struct.pack("<6I", 0, 1, 2, 65000, 65001, 65002), noesis.RPGEODATA_UINT, 6,
                            noesis.RPGEO_TRIANGLE, 0)
    # without the plot map the commit adds 6 vertices: one mesh
    assert len(meshes()) == 1
    rapi.rpgReset()
    rapi.rpgBindPositionBuffer(pos.tobytes(), noesis.RPGEODATA_FLOAT, 12)
    rapi.rpgCommitTriangles(None, noesis.RPGEODATA_UINT, 65004, noesis.RPGEO_TRIANGLE_STRIP)
    # a 65004 vertex span: split at 60000 unless RPGOPT_NOINDEXLIMIT (0x10002)
    assert len(meshes()) == 2
    rapi.rpgSetOption(noesis.RPGOPT_NOINDEXLIMIT, 1)
    assert len(meshes()) == 1


# --- morphs ---

def _morph_mesh(indices, frames, relative=0, normals=None):
    bindQuad()
    if normals:
        rapi.rpgBindNormalBuffer(floats(*normals), noesis.RPGEODATA_FLOAT, 12)
    for f in frames:
        rapi.rpgFeedMorphTargetPositions(floats(*f), noesis.RPGEODATA_FLOAT, 12)
        if normals:
            rapi.rpgFeedMorphTargetNormals(floats(*[0, 1, 0] * 4), noesis.RPGEODATA_FLOAT, 12)
        rapi.rpgCommitMorphFrame(4)
    rapi.rpgCommitMorphFrameSet()
    commit(indices)


def test_morph_frames_follow_the_plot_map(rpg):
    _morph_mesh([3, 1, 2], [[i, 10, 0] * 4 for i in range(2)])
    f = mesh0().morphList
    assert len(f) == 2 and type(f[0]) is inc_noesis.NoeMorphFrame
    assert vecs(f[1].positions) == [(1, 10, 0)] * 3
    assert f[0].normals == []
    rapi.rpgReset()
    _morph_mesh([3, 1, 2], [[0, 0, 0, 1, 0, 0, 2, 0, 0, 3, 0, 0]], normals=[0, 0, 1] * 4)
    f = mesh0().morphList[0]
    assert vecs(f.positions) == [(3, 0, 0), (1, 0, 0), (2, 0, 0)]
    assert vecs(f.normals) == [(0, 1, 0)] * 3


def test_relative_morphs(rpg):
    rapi.rpgSetOption(noesis.RPGOPT_MORPH_RELATIVEPOSITIONS, 1)
    rapi.rpgSetOption(noesis.RPGOPT_MORPH_RELATIVENORMALS, 1)
    _morph_mesh([3, 1, 2], [[0, 0, 5] * 4], normals=[0, 0, 1] * 4)
    f = mesh0().morphList[0]
    assert vecs(f.positions) == [(1, 1, 5), (1, 0, 5), (0, 1, 5)]
    assert vecs(f.normals) == [(0, 1, 1)] * 3


def test_morph_set_stays_until_invalidated(rpg):
    _morph_mesh([0, 1, 2], [[0, 0, 1] * 4])
    rapi.rpgSetMaterial("other")
    commit([1, 3, 2])  # the set still applies
    ms = meshes()
    assert [len(m.morphList) for m in ms] == [1, 1]
    rapi.rpgSetMorphBase(-1)
    assert rapi.rpgGetMorphBase() == -1
    rapi.rpgSetMaterial("third")
    commit([1, 3, 2])
    assert len(meshes()[-1].morphList) == 0


def test_morph_base(rpg):
    bindQuad()
    for z in (1, 2, 3):
        rapi.rpgFeedMorphTargetPositions(floats(*[0, 0, z] * 4), noesis.RPGEODATA_FLOAT, 12)
        rapi.rpgCommitMorphFrame(4)
        if z != 2:
            rapi.rpgCommitMorphFrameSet()
    # sets: [frame 0], [frames 1, 2]
    assert rapi.rpgGetMorphBase() == 1
    commit([0, 1, 2])
    assert [f.positions[0][2] for f in mesh0().morphList] == [2, 3]
    rapi.rpgReset()
    bindQuad()
    for z in (1, 2):
        rapi.rpgFeedMorphTargetPositions(floats(*[0, 0, z] * 4), noesis.RPGEODATA_FLOAT, 12)
        rapi.rpgCommitMorphFrame(4)
    rapi.rpgCommitMorphFrameSet()
    rapi.rpgSetMorphBase(1)
    rapi.rpgSetMorphBase(7)  # outside the frames: ignored
    commit([0, 1, 2])
    assert [f.positions[0][2] for f in mesh0().morphList] == [2]


def test_clear_morphs(rpg):
    bindQuad()
    rapi.rpgFeedMorphTargetPositions(floats(*[0, 0, 1] * 4), noesis.RPGEODATA_FLOAT, 12)
    rapi.rpgCommitMorphFrame(4)
    rapi.rpgCommitMorphFrameSet()
    rapi.rpgClearMorphs()
    assert rapi.rpgGetMorphBase() == -1
    commit([0, 1, 2])
    assert mesh0().morphList == []


def test_morph_frames_take_the_transform_when_committed(rpg):
    bindQuad()
    rapi.rpgSetPosScaleBias(NoeVec3((2, 2, 2)), NoeVec3((0, 0, 0)))
    rapi.rpgFeedMorphTargetPositions(floats(*[1, 0, 0] * 4), noesis.RPGEODATA_FLOAT, 12)
    rapi.rpgCommitMorphFrame(4)
    rapi.rpgCommitMorphFrameSet()
    rapi.rpgSetPosScaleBias(None, None)
    commit([0, 1, 2])
    assert vecs(mesh0().morphList[0].positions) == [(2, 0, 0)] * 3


def test_morph_frame_out_of_range_is_dropped(rpg):
    bindQuad()
    rapi.rpgFeedMorphTargetPositions(floats(1, 2, 3), noesis.RPGEODATA_FLOAT, 12)
    rapi.rpgCommitMorphFrame(2)  # the engine warns and commits nothing
    rapi.rpgCommitMorphFrameSet()
    commit([0, 1, 2])
    assert mesh0().morphList == []


# --- user data ---

def test_per_vertex_user_data(rpg):
    bindQuad()
    data = b"".join(struct.pack("<HH", i, 0xBEEF) for i in range(4))
    rapi.rpgBindUserDataBuffer("ids", data, 2, 4)
    rapi.rpgBindUserDataBuffer("tags", data, 2, 4, 2)
    commit([3, 1, 2])
    s = mesh0().userStreams
    assert [(x.name, x.elemSize, x.flags) for x in s] == [("ids", 2, 0), ("tags", 2, 0)]
    assert bytes(s[0].data) == struct.pack("<3H", 3, 1, 2)
    assert bytes(s[1].data) == struct.pack("<3H", 0xBEEF, 0xBEEF, 0xBEEF)
    assert type(s[0]) is inc_noesis.NoeUserStream and type(s[0].data) is bytearray


def test_per_instance_user_data(rpg):
    bindQuad()
    rapi.rpgBindUserDataBuffer("inst", b"\x01\x02\x03\x04\x05", 4, 0, 1)
    commit([0, 1, 2])
    s = mesh0().userStreams[0]
    assert (bytes(s.data), s.elemSize, s.flags) == (b"\x02\x03\x04\x05", 4, noesis.RPGVUFLAG_PERINSTANCE)


def test_user_data_unbind_and_checks(rpg):
    bindQuad()
    rapi.rpgBindUserDataBuffer("ids", b"\0" * 16, 4, 4)
    rapi.rpgBindUserDataBuffer("ids", None, 0, 0)
    commit([0, 1, 2])
    assert mesh0().userStreams == []
    for data, ofs in [(b"", 0), (b"\0" * 4, 4), (b"\0" * 4, -1)]:
        with pytest.raises(RuntimeError, match="^Bad data/offset.$"):
            rapi.rpgBindUserDataBuffer("ids", data, 1, 1, ofs)
    for size, stride in [(0, 4), (4, -1)]:
        with pytest.raises(RuntimeError, match="^Bad elem size/stride.$"):
            rapi.rpgBindUserDataBuffer("ids", b"\0" * 16, size, stride)


def test_clear_buffer_binds_clears_user_data(rpg):
    rapi.rpgBindUserDataBuffer("ids", b"\0" * 16, 4, 4)
    rapi.rpgClearBufferBinds()
    bindQuad()
    commit([0, 1, 2])
    assert mesh0().userStreams == []


# --- counts ---

def test_vertex_and_triangle_counts(rpg):
    assert (rapi.rpgGetVertexCount(), rapi.rpgGetTriangleCount()) == (0, 0)
    bindQuad()
    commit([0, 1, 2, 2, 1, 3])
    rapi.rpgSetMaterial("b")
    commit([0, 1, 2])
    assert (rapi.rpgGetVertexCount(), rapi.rpgGetTriangleCount()) == (7, 3)


# --- processing passes ---

def test_flat_normals(rpg):
    bindQuad()
    commit([0, 1, 2, 1, 3, 2])
    rapi.rpgFlatNormals()
    assert vecs(mesh0().normals) == [(0, 0, 1)] * 4


def test_smooth_normals(rpg):
    # two right triangles folded along the y axis: faces +z and +x
    rapi.rpgBindPositionBuffer(floats(0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 0, 0, 1, 0, 0, 0, 1), noesis.RPGEODATA_FLOAT, 12)
    rapi.rpgCommitTriangles(None, noesis.RPGEODATA_USHORT, 6, noesis.RPGEO_TRIANGLE)
    rapi.rpgSmoothNormals()
    n = mesh0().normals
    s = float(F32(1) / np.sqrt(F32(2)))
    # vertices at the same position are welded (across triangles that do not share them)
    assert n[0].vec3 == pytest.approx([s, 0, s], abs=1e-6)
    assert n[3].vec3 == n[0].vec3 and n[4].vec3 == n[2].vec3
    assert vecs(n)[1] == (0, 0, 1) and vecs(n)[5] == (1, 0, 0)


def test_smooth_tangents(rpg):
    bindQuad()
    rapi.rpgBindNormalBuffer(floats(*[0, 0, 1] * 4), noesis.RPGEODATA_FLOAT, 12)
    rapi.rpgBindUV1Buffer(floats(0, 0, 1, 0, 0, 1, 1, 1), noesis.RPGEODATA_FLOAT, 8)
    commit([0, 1, 2, 2, 1, 3])
    rapi.rpgSmoothTangents()
    t = mesh0().__dict__[rsmodel.DATA]["tangents"]
    assert t[:, :3].flatten().tolist() == pytest.approx([1, 0, 0] * 4, abs=1e-6)
    w = t[0, 3]
    assert abs(w) == 1 and (t[:, 3] == w).all()
    # mirrored V flips the binormal sign
    rapi.rpgReset()
    bindQuad()
    rapi.rpgBindNormalBuffer(floats(*[0, 0, 1] * 4), noesis.RPGEODATA_FLOAT, 12)
    rapi.rpgBindUV1Buffer(floats(0, 0, 1, 0, 0, -1, 1, -1), noesis.RPGEODATA_FLOAT, 8)
    commit([0, 1, 2, 2, 1, 3])
    rapi.rpgSmoothTangents()
    assert mesh0().__dict__[rsmodel.DATA]["tangents"][0, 3] == -w


def test_unify_binormals(rpg):
    bindQuad()
    rapi.rpgBindNormalBuffer(floats(*[0, 0, 1] * 4), noesis.RPGEODATA_FLOAT, 12)
    rapi.rpgBindTangentBuffer(floats(1, 0, 0, 0.5, 1, 0, 0, -0.25, 1, 0, 0, 0, 1, 0, 0, 1), noesis.RPGEODATA_FLOAT, 16)
    rapi.rpgBindUV1Buffer(floats(0, 0, 1, 0, 0, 1, 1, 1), noesis.RPGEODATA_FLOAT, 8)
    commit([0, 1, 2, 2, 1, 3])
    rapi.rpgUnifyBinormals(0)
    # counter-clockwise UVs: w = 1
    assert list(mesh0().__dict__[rsmodel.DATA]["tangents"][:, 3]) == [1, 1, 1, 1]
    rapi.rpgUnifyBinormals(1)
    assert list(mesh0().__dict__[rsmodel.DATA]["tangents"][:, 3]) == [-1, -1, -1, -1]


def test_optimize_welds_duplicates(rpg):
    bindQuad()
    commit([0, 1, 2, 2, 1, 3], plotMap=0)
    assert rapi.rpgGetVertexCount() == 6
    rapi.rpgOptimize()
    assert rapi.rpgGetVertexCount() == 4
    m = mesh0()
    p = vecs(m.positions)
    assert [tuple(p[v] for v in t) for t in tris(m)] == [((0, 0, 0), (1, 0, 0), (0, 1, 0)), ((0, 1, 0), (1, 0, 0), (1, 1, 0))]


def test_optimize_sorts_by_material(rpg):
    bindQuad()
    for mat, tri in [("b", [0, 1, 2]), ("a", [1, 3, 2]), ("b", [2, 1, 3])]:
        rapi.rpgSetMaterial(mat)
        commit(tri)
    assert [m.matName for m in meshes()] == ["b", "a", "b"]
    rapi.rpgOptimize()
    # grouped in material table order (b was registered first)
    assert [m.matName for m in meshes()] == ["b", "a"]


def test_create_plane_space_uvs(rpg):
    bindQuad()
    commit([0, 1, 2])
    rapi.rpgCreatePlaneSpaceUVs()
    # a triangle in the xy plane facing +z: uv = (x, y) relative to its first corner
    assert vecs(mesh0().uvs) == [(0, 0, 0), (1, 0, 0), (0, 1, 0)]
    rapi.rpgReset()
    bindQuad()
    commit([0, 1, 2, 2, 1, 3])
    rapi.rpgCreatePlaneSpaceUVs()
    # each triangle maps its own corners (origin at its first corner); shared corners keep the
    # later triangle's values: (2, 1, 3) has its origin at (0, 1, 0)
    assert vecs(mesh0().uvs) == [(0, 0, 0), (1, -1, 0), (0, 0, 0), (1, 0, 0)]


def test_skin_preconstructed_verts_to_bones(rpg):
    bindQuad()
    rapi.rpgBindBoneIndexBuffer(bytes([0, 1, 1, 0]), noesis.RPGEODATA_UBYTE, 1, 1)
    commit([0, 1, 2, 3], noesis.RPGEO_QUAD_ABC_BCD)
    move = NoeMat43((NoeVec3((1, 0, 0)), NoeVec3((0, 1, 0)), NoeVec3((0, 0, 1)), NoeVec3((0, 0, 5))))
    bones = [NoeBone(0, "a", NoeMat43()), NoeBone(1, "b", move)]
    rapi.rpgSkinPreconstructedVertsToBones(bones)
    assert [p[2] for p in mesh0().positions] == [0, 5, 5, 0]


def test_skin_needs_a_bone_list(rpg):
    with pytest.raises(RuntimeError, match="^Invalid bone list$"):
        rapi.rpgSkinPreconstructedVertsToBones(5)
