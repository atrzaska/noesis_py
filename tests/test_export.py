"""Export (exporter.py, `noesis file -o out`): the writers get rpgeo meshes as Noesis builds
them (triangles, only the used vertices, NoeVec3/NoeVertWeight lists, model bone indices), the
textures are written next to the output, the loss report line, animation and image output."""
import struct

import numpy as np
import pytest

import inc_noesis as N
import noesis
import rapi
import exporter
from NoesisApplication import NoesisApplication
from openoesis import model, plugin

# 5 vertices; the strip uses 1..4 only
POSITIONS = struct.pack("<15f", 9, 9, 9, 0, 0, 0, 1, 0, 0, 0, 1, 0, 1, 1, 0)
UVS = struct.pack("<10f", 9, 9, 0, 0, 1, 0, 0, 1, 1, 1)
BONES = bytes([0, 0, 0, 1, 1, 0, 1, 1, 0, 1])  # 2 local indices per vertex
WEIGHTS = bytes([255, 0, 255, 0, 255, 0, 128, 128, 64, 192])
STRIP = struct.pack("<4H", 1, 2, 3, 4)


def stripModel():
    rapi.rpgCreateContext()
    rapi.rpgBindPositionBuffer(POSITIONS, noesis.RPGEODATA_FLOAT, 12)
    rapi.rpgBindUV1Buffer(UVS, noesis.RPGEODATA_FLOAT, 8)
    rapi.rpgBindBoneIndexBuffer(BONES, noesis.RPGEODATA_UBYTE, 2, 2)
    rapi.rpgBindBoneWeightBuffer(WEIGHTS, noesis.RPGEODATA_UBYTE, 2, 2)
    rapi.rpgSetName("strip")
    rapi.rpgSetMaterial("mat")
    rapi.rpgSetBoneMap([5, 7])
    rapi.rpgCommitTriangles(STRIP, noesis.RPGEODATA_USHORT, 4, noesis.RPGEO_TRIANGLE_STRIP, 1)
    mdl = rapi.rpgConstructModel()
    tex = N.NoeTexture("skin", 2, 1, bytearray([255, 0, 0, 255, 0, 255, 0, 255]), noesis.NOESISTEX_RGBA32)
    mat = N.NoeMaterial("mat", "skin")
    mat.setEnvTexture("env")
    mdl.setModelMaterials(N.NoeModelMaterials([tex], [mat]))
    return mdl


def test_mesh_arrays_of_rpgeo_meshes():
    a = model.meshArrays(stripModel().meshes[0])
    assert a["positions"].tolist() == [[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0]]
    assert a["triangles"].tolist() == [0, 1, 2, 3, 2, 1]  # the engine's strip triangles
    assert a["uvs"].tolist() == [[0, 0], [1, 0], [0, 1], [1, 1]]
    # local bone indices through the bone map, weights normalised
    assert a["boneIndices"].tolist() == [[5, 7], [7, 5], [7, 7], [5, 7]]
    assert np.allclose(a["boneWeights"][3], [0.25, 0.75])


def test_export_mesh_has_official_types():
    mesh = model.exportMesh(stripModel().meshes[0])
    assert type(mesh) is N.NoeMesh and (mesh.name, mesh.matName) == ("strip", "mat")
    assert list(mesh.indices) == [0, 1, 2, 3, 2, 1]
    assert all(type(p) is N.NoeVec3 for p in mesh.positions) and len(mesh.positions) == 4
    assert all(type(u) is N.NoeVec3 for u in mesh.uvs)
    assert type(mesh.weights[1]) is N.NoeVertWeight and list(mesh.weights[1].indices) == [7, 5]


@pytest.fixture
def writer(clean_state):
    got = {}

    def writeModel(mdl, bs):
        got["model"] = mdl
        got["output"] = rapi.getOutputName()
        got["exporting"] = rapi.noesisIsExporting()
        plugin.reportLosses(mdl, {"texture"})
        bs.writeUInt(len(mdl.meshes[0].positions))
        return 1

    h = noesis.register("Test Model", ".tmdl")
    noesis.setHandlerWriteModel(h, writeModel)
    return got


def test_export_models(writer, tmp_path, capsys):
    out = tmp_path / "out.tmdl"
    mdl = stripModel()
    assert exporter.exportModels([mdl], str(out)).name == "Test Model"
    assert out.read_bytes() == struct.pack("<I", 4)
    assert writer["output"] == str(out) and writer["exporting"] == 1
    assert rapi.noesisIsExporting() == 0
    log = capsys.readouterr().out
    # the texture (named without an extension) is written as PNG next to the output
    assert (tmp_path / "skin.png").exists() and "Writing '%s'." % (tmp_path / "skin.png") in log
    assert "out.tmdl: not representable: environment maps (1 material)" in log
    # the writer saw the written file's name; the model keeps its own
    assert mdl.modelMats.matList[0].texName == "skin"


def test_notex(writer, tmp_path):
    noesis.this.invokedOptions["-notex"] = None
    exporter.exportModels([stripModel()], str(tmp_path / "out.tmdl"))
    assert not (tmp_path / "skin.png").exists()


def test_command_line_conversion(writer, tmp_path, capsys):
    def load(data, mdlList):
        mdlList.append(stripModel())
        return 1

    h = noesis.register("Test Source", ".tsrc")
    noesis.setHandlerLoadModel(h, load)
    src = tmp_path / "in.tsrc"
    src.write_bytes(b"x")
    status = NoesisApplication().run([str(src), "-o", str(tmp_path / "out.tmdl"), "-imgoutex", ".tga"])
    assert status == 0
    assert (tmp_path / "out.tmdl").exists() and (tmp_path / "skin.tga").exists()
    assert "Wrote %s with 'Test Model'" % (tmp_path / "out.tmdl") in capsys.readouterr().out
    assert NoesisApplication().run([str(src), "-o", str(tmp_path / "out.nope")]) == 1


def test_anim_export(clean_state, tmp_path):
    got = []
    h = noesis.register("Test Motion", ".tmot")
    noesis.setHandlerWriteAnim(h, lambda anims, bs: got.append(anims) or bs.writeUByte(len(anims)) or 1)
    mdl = stripModel()
    mdl.setAnims([N.NoeKeyFramedAnim("a", [], [])])
    message, ok = exporter.exportFile([mdl], [], str(tmp_path / "m.tmot"))
    assert ok and len(got[0]) == 1 and (tmp_path / "m.tmot").read_bytes() == b"\x01"


def test_image_conversion(clean_state, tmp_path):
    tex = N.NoeTexture("t", 2, 1, bytearray([1, 2, 3, 4, 5, 6, 7, 8]), noesis.NOESISTEX_RGBA32)
    noesis.saveImageRGBA(str(tmp_path / "a.png"), tex)
    assert NoesisApplication().run([str(tmp_path / "a.png"), "-o", str(tmp_path / "b.tga")]) == 0
    back = noesis.loadImageRGBA(str(tmp_path / "b.tga"))
    assert bytes(rapi.imageGetTexRGBA(back)) == bytes([1, 2, 3, 4, 5, 6, 7, 8])


def test_writers_get_a_texture_list(writer, tmp_path):
    # rpgConstructModel's default materials have no texture list (texList None); Noesis gives
    # writers its own model translated back, whose materials have one
    rapi.rpgCreateContext()
    rapi.rpgBindPositionBuffer(POSITIONS, noesis.RPGEODATA_FLOAT, 12)
    rapi.rpgSetMaterial("mat")
    rapi.rpgCommitTriangles(STRIP, noesis.RPGEODATA_USHORT, 4, noesis.RPGEO_TRIANGLE_STRIP, 1)
    mdl = rapi.rpgConstructModel()
    assert mdl.modelMats.texList is None
    exporter.exportModels([mdl], str(tmp_path / "out.tmdl"))
    assert writer["model"].modelMats.texList == []
    assert [m.name for m in writer["model"].modelMats.matList] == ["mat"]
    assert mdl.modelMats.texList is None
