"""rpgConstructModel and its variants, and the NoeModel/NoeMesh objects they return.

Grouping follows noesis.dll's model construction (18000ddf0); the NoeModel translation and
default materials NoesisPython.dll (180018e00) and noesis.dll (180038e40/180038ec0).
"""
import numpy as np
import pytest

import inc_noesis
from inc_noesis import NoeMaterial, NoeMesh, NoeModel, NoeModelMaterials, NoeVec3, NoeVec4
import noesis
import rapi
from openoesis import model as rsmodel
from test_rpgeo_helpers import QUAD, bindQuad, commit, floats, tris, vecs

CONSTRUCTORS = [rapi.rpgConstructModel, rapi.rpgConstructModelSlim, rapi.rpgConstructModelAndSort,
                rapi.rpgConstructModelAndSortSlim]


@pytest.mark.parametrize("construct", CONSTRUCTORS)
def test_empty_context_fails(rpg, construct):
    with pytest.raises(RuntimeError, match="^Failed to construct model from rpgeo context.$"):
        construct()


@pytest.mark.parametrize("construct", CONSTRUCTORS)
def test_model_types(rpg, construct):
    bindQuad()
    commit([0, 1, 2])
    mdl = construct()
    assert type(mdl) is NoeModel
    assert type(mdl.meshes) is tuple
    assert type(mdl.meshes[0]) is NoeMesh
    assert (mdl.bones, mdl.anims, mdl.modelMats) == ((), (), None)
    assert mdl.internalModel is not None
    assert (mdl.globalVtx, mdl.globalIdx) == (None, None)


def test_construct_does_not_consume_the_context(rpg):
    bindQuad()
    commit([0, 1, 2])
    a = rapi.rpgConstructModel()
    b = rapi.rpgConstructModel()
    assert a is not b and a.meshes[0] is not b.meshes[0]
    assert vecs(a.meshes[0].positions) == vecs(b.meshes[0].positions)
    assert rapi.rpgGetVertexCount() == 3


# --- grouping ---

def test_consecutive_commits_with_the_same_name_and_material_merge(rpg):
    bindQuad()
    for name, mat in [("a", "m"), ("a", "m"), ("a", "n"), ("b", "n"), ("a", "m")]:
        rapi.rpgSetName(name)
        rapi.rpgSetMaterial(mat)
        commit([0, 1, 2])
    ms = rapi.rpgConstructModel().meshes
    # (a duplicate name renames every named mesh)
    assert [(m.name, m.matName, len(m.positions)) for m in ms] == [
        ("0000_a", "m", 6), ("0001_a", "n", 3), ("0002_b", "n", 3), ("0003_a", "m", 3)]


def test_vertex_layout_changes_split_meshes(rpg):
    bindQuad()
    commit([0, 1, 2])
    rapi.rpgBindNormalBuffer(floats(*[0, 0, 1] * 4), noesis.RPGEODATA_FLOAT, 12)
    commit([0, 1, 2])
    commit([1, 3, 2])
    ms = rapi.rpgConstructModel().meshes
    assert [len(m.positions) for m in ms] == [3, 6]
    assert ms[0].normals == [] and len(ms[1].normals) == 6


def test_lightmap_splits_meshes(rpg):
    bindQuad()
    commit([0, 1, 2])
    rapi.rpgSetLightmap("lm")
    commit([0, 1, 2])
    assert [m.lmMatName for m in rapi.rpgConstructModel().meshes] == ["", "lm"]


def test_large_vertex_spans_split(rpg):
    n = 61000
    pos = np.zeros((n, 3), np.float32)
    pos[:, 0] = np.arange(n)
    rapi.rpgBindPositionBuffer(pos.tobytes(), noesis.RPGEODATA_FLOAT, 12)
    rapi.rpgCommitTriangles(None, noesis.RPGEODATA_UINT, n, noesis.RPGEO_TRIANGLE_STRIP)
    ms = rapi.rpgConstructModel().meshes
    assert len(ms) == 2
    assert sum(len(m.indices) for m in ms) // 3 == n - 2
    # each mesh holds the contiguous vertex range its triangles use
    assert ms[0].positions[0][0] == 0
    assert all(i < 60001 for i in ms[0].indices)


# --- materials ---

def test_no_materials_without_rpgSetMaterial(rpg):
    bindQuad()
    commit([0, 1, 2])
    assert rapi.rpgConstructModel().modelMats is None


def test_model_materials(rpg):
    bindQuad()
    rapi.rpgSetMaterial("skin")
    rapi.rpgSetLightmap("shadow")
    commit([0, 1, 2])
    rapi.rpgSetMaterial("SKIN")  # same table entry
    rapi.rpgSetMaterial("cloth")
    commit([1, 3, 2])
    mm = rapi.rpgConstructModel().modelMats
    assert type(mm) is NoeModelMaterials
    assert mm.texList is None
    assert [m.name for m in mm.matList] == ["skin", "shadow", "cloth"]
    assert all(type(m) is NoeMaterial for m in mm.matList)


def test_default_material_values(rpg):
    bindQuad()
    rapi.rpgSetMaterial("skin")
    commit([0, 1, 2])
    m = rapi.rpgConstructModel().modelMats.matList[0]
    assert (m.name, m.texName) == ("skin", "skin")
    assert (m.flags, m.alphaTest) == (0, 0.0)
    assert tuple(m.diffuseColor) == (1, 1, 1, 1)
    assert tuple(m.specularColor) == (1, 1, 1, 32)
    assert tuple(m.ambientColor) == (0, 0, 0, 0)
    assert tuple(m.envColor) == (1, 1, 1, float(np.float32(0.8)))


# --- duplicate mesh names ---

def test_duplicate_names_are_numbered(rpg):
    bindQuad()
    for name, mat in [("hair", "a"), ("Hair", "b"), ("face", "a")]:
        rapi.rpgSetName(name)
        rapi.rpgSetMaterial(mat)
        commit([0, 1, 2])
    ms = rapi.rpgConstructModel().meshes
    # any two named meshes sharing a name (ignoring case) number every named mesh by position
    assert [m.name for m in ms] == ["0000_hair", "0001_hair", "0002_face"]
    assert [m.sourceName for m in ms] == ["hair", "hair", "face"]


def test_unique_names_are_kept(rpg):
    bindQuad()
    for name in ["a", "b"]:
        rapi.rpgSetName(name)
        commit([0, 1, 2])
    ms = rapi.rpgConstructModel().meshes
    assert [m.name for m in ms] == ["a", "b"]
    assert not hasattr(ms[0], "sourceName")


def test_unnamed_meshes_are_not_renamed(rpg):
    bindQuad()
    commit([0, 1, 2])
    rapi.rpgSetMaterial("x")
    commit([0, 1, 2])
    assert [m.name for m in rapi.rpgConstructModel().meshes] == ["default", "default"]


# --- AndSort ---

def test_and_sort_groups_by_material(rpg):
    bindQuad()
    for mat in ["b", "a", "b"]:
        rapi.rpgSetMaterial(mat)
        commit([0, 1, 2])
    assert [m.matName for m in rapi.rpgConstructModel().meshes] == ["b", "a", "b"]
    assert [m.matName for m in rapi.rpgConstructModelAndSort().meshes] == ["b", "a"]
    # the context stays sorted
    assert [m.matName for m in rapi.rpgConstructModel().meshes] == ["b", "a"]


# --- the NoeMesh objects ---

LAZY = ["indices", "positions", "normals", "uvs", "lmUVs", "uvxList", "tangents", "lmTangents", "colors",
        "weights", "morphList", "userStreams"]


def _full_mesh():
    bindQuad()
    rapi.rpgBindNormalBuffer(floats(*[0, 0, 1] * 4), noesis.RPGEODATA_FLOAT, 12)
    rapi.rpgBindTangentBuffer(floats(*[1, 0, 0, 1] * 4), noesis.RPGEODATA_FLOAT, 16)
    rapi.rpgBindUV1Buffer(floats(*range(8)), noesis.RPGEODATA_FLOAT, 8)
    rapi.rpgBindUV2Buffer(floats(*range(8)), noesis.RPGEODATA_FLOAT, 8)
    rapi.rpgBindUVXBuffer(floats(*range(8)), noesis.RPGEODATA_FLOAT, 8, 0, 2)
    rapi.rpgBindColorBuffer(bytes(range(16)), noesis.RPGEODATA_UBYTE, 4, 4)
    rapi.rpgBindBoneIndexBuffer(bytes([0, 1, 2, 3]), noesis.RPGEODATA_UBYTE, 1, 1)
    rapi.rpgBindUserDataBuffer("u", bytes(range(16)), 4, 4)
    rapi.rpgFeedMorphTargetPositions(QUAD, noesis.RPGEODATA_FLOAT, 12)
    rapi.rpgCommitMorphFrame(4)
    rapi.rpgCommitMorphFrameSet()
    commit([0, 1, 2, 2, 1, 3])
    return rapi.rpgConstructModel().meshes[0]


def test_lazy_attributes_are_built_on_first_read(rpg):
    m = _full_mesh()
    assert not any(name in vars(m) for name in LAZY)
    assert type(m.positions) is list
    assert "positions" in vars(m)
    assert m.positions is m.positions  # built once


def test_lazy_attribute_types(rpg):
    m = _full_mesh()
    assert m.indices == [0, 1, 2, 2, 1, 3]
    for name, cls in [("positions", NoeVec3), ("normals", NoeVec3), ("uvs", NoeVec3), ("lmUVs", NoeVec3),
                      ("colors", NoeVec4), ("tangents", inc_noesis.NoeMat43), ("weights", inc_noesis.NoeVertWeight),
                      ("morphList", inc_noesis.NoeMorphFrame), ("userStreams", inc_noesis.NoeUserStream)]:
        values = getattr(m, name)
        assert type(values) is list and values and all(type(v) is cls for v in values), name
    assert type(m.uvxList) is list and all(type(v) is NoeVec3 for v in m.uvxList[0])
    assert m.lmTangents == []
    for f in m.morphList:
        assert all(type(p) is NoeVec3 for p in f.positions)


def test_plugin_assignments_win(rpg):
    m = _full_mesh()
    m.positions = [NoeVec3((9, 9, 9))]
    m.setNormals([])
    m.setUVs([NoeVec3((5, 5, 0))])
    assert vecs(m.positions) == [(9, 9, 9)]
    assert m.normals == []
    arrays = rsmodel.meshArrays(m)
    assert arrays["positions"].tolist() == [[9, 9, 9]]
    assert arrays["normals"] is None
    assert arrays["uvs"].tolist() == [[5, 5]]


def test_mesh_arrays(rpg):
    m = _full_mesh()
    a = rsmodel.meshArrays(m)
    assert a["positions"].shape == (4, 3) and a["positions"].dtype == np.float32
    assert a["triangles"].tolist() == [0, 1, 2, 2, 1, 3]
    assert a["uvs"].tolist() == [[0, 1], [2, 3], [4, 5], [6, 7]]
    assert a["boneIndices"].tolist() == [[0], [1], [2], [3]]
    assert a["boneWeights"].tolist() == [[1], [1], [1], [1]]
    # reading doesn't build the lists
    assert "positions" not in vars(m)


def test_mesh_arrays_extra_uvs_and_tangents(rpg):
    m = _full_mesh()
    a = rsmodel.meshArrays(m)
    assert a["uvs1"].tolist() == [[0, 1], [2, 3], [4, 5], [6, 7]]
    assert a["tangents"].tolist() == [[1, 0, 0, 1]] * 4
    assert len(a["uvx"]) == len(m.uvxList)
    # the same from the built lists (tangents from the tangent matrices)
    m.setUVs(list(m.uvs))
    m.tangents = list(m.tangents)
    m.lmUVs = list(m.lmUVs)
    b = rsmodel.meshArrays(m)
    assert b["uvs1"].tolist() == a["uvs1"].tolist()
    assert b["tangents"].tolist() == a["tangents"].tolist()


def test_mesh_arrays_of_a_plugin_built_mesh():
    m = NoeMesh([0, 1, 2], [NoeVec3((0, 0, 0)), NoeVec3((1, 0, 0)), NoeVec3((0, 1, 0))])
    m.setWeights([inc_noesis.NoeVertWeight([0, 1], [0.5, 0.5])] * 3)
    a = rsmodel.meshArrays(m)
    assert a["positions"].tolist() == [[0, 0, 0], [1, 0, 0], [0, 1, 0]]
    assert a["normals"] is None and a["uvs"] is None
    assert a["boneIndices"].tolist() == [[0, 1]] * 3


def test_meshes_can_be_replaced_by_plugins(rpg):
    bindQuad()
    commit([0, 1, 2])
    mdl = rapi.rpgConstructModel()
    extra = NoeMesh([0, 1, 2], [NoeVec3((0, 0, 0))] * 3, "extra")
    mdl.setMeshes(list(mdl.meshes) + [extra])
    assert [m.name for m in mdl.meshes] == ["default", "extra"]
    with pytest.raises(RuntimeError):
        mdl.setMeshes([5])
