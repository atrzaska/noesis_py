"""End to end: the official example plugin (__NPExample.txt from Noesis 4.474, bundled in
lib/plugins) writes a model built with rapi and reads it back. Ported from openoesis'
tests/test_model_npexample.py."""
import importlib.util
import os
import struct

import numpy as np
import pytest

from inc_noesis import NoeAnim, NoeBitStream, NoeBone, NoeMat43, NoeVec3
import noesis
import rapi
import exporter
from NoesisApplication import NoesisApplication

EXAMPLE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib", "plugins", "__NPExample.txt")


@pytest.fixture
def noepy(clean_state):
    loader = importlib.machinery.SourceFileLoader("fmt_npexample", EXAMPLE)
    spec = importlib.util.spec_from_loader("fmt_npexample", loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    module.registerNoesisTypes()
    (handler,) = clean_state.plugins
    assert handler.name == "Noesis Python Test Model"
    return handler


def loadFile(path):
    app = NoesisApplication()
    handler = app.loadFile(path)
    return handler, app.models


def floats(*v):
    return struct.pack("<%df" % len(v), *v)


def build():
    """A two-mesh model: a quad with normals, uvs, colors and two morph frames, and a
    triangle with positions only; two bones and a two-frame animation."""
    rapi.rpgCreateContext()
    rapi.rpgSetName("quad")
    rapi.rpgSetMaterial("mat0")
    rapi.rpgBindPositionBuffer(floats(0, 0, 0, 1, 0, 0, 0, 1, 0, 1, 1, 0), noesis.RPGEODATA_FLOAT, 12)
    rapi.rpgBindNormalBuffer(floats(*[0, 0, 1] * 4), noesis.RPGEODATA_FLOAT, 12)
    rapi.rpgBindUV1Buffer(floats(0, 0, 1, 0, 0, 1, 1, 1), noesis.RPGEODATA_FLOAT, 8)
    rapi.rpgBindColorBuffer(bytes([255, 0, 0, 255] * 2 + [0, 255, 0, 128] * 2), noesis.RPGEODATA_UBYTE, 4, 4)
    for z in (1, 2):
        rapi.rpgFeedMorphTargetPositions(floats(*[0, 0, z] * 4), noesis.RPGEODATA_FLOAT, 12)
        rapi.rpgFeedMorphTargetNormals(floats(*[0, 1, 0] * 4), noesis.RPGEODATA_FLOAT, 12)
        rapi.rpgCommitMorphFrame(4)
    rapi.rpgCommitMorphFrameSet()
    rapi.rpgCommitTriangles(struct.pack("<6H", 0, 1, 2, 2, 1, 3), noesis.RPGEODATA_USHORT, 6, noesis.RPGEO_TRIANGLE)
    rapi.rpgClearBufferBinds()
    rapi.rpgSetMorphBase(-1)
    rapi.rpgSetName("tri")
    rapi.rpgSetMaterial("mat1")
    rapi.rpgBindPositionBuffer(floats(5, 0, 0, 6, 0, 0, 5, 1, 0), noesis.RPGEODATA_FLOAT, 12)
    rapi.rpgCommitTriangles(None, noesis.RPGEODATA_USHORT, 3, noesis.RPGEO_TRIANGLE)
    mdl = rapi.rpgConstructModel()
    bones = [NoeBone(0, "root", NoeMat43(), ""), NoeBone(1, "arm", NoeMat43().translate(NoeVec3((0, 2, 0))), "root", 0)]
    mdl.setBones(bones)
    anim = NoeAnim("wave", bones, 2, [NoeMat43()] * 4, 24.0)
    return mdl, anim


def vecs(lst):
    return [tuple(v) for v in lst]


def test_round_trip(noepy):
    mdl, anim = build()
    rapi.setDeferredAnims([anim])
    bs = NoeBitStream()
    assert noepy.writeModel(mdl, bs) == 1
    data = bs.getBuffer()
    assert noepy.typeCheck(data) == 1
    assert noepy.typeCheck(b"\0" * 8) == 0

    models = []
    assert noepy.loadModel(data, models) == 1
    (back,) = models
    assert [(m.name, m.matName) for m in back.meshes] == [("quad", "mat0"), ("tri", "mat1")]
    for a, b in zip(mdl.meshes, back.meshes):
        assert b.indices == a.indices
        assert vecs(b.positions) == vecs(a.positions)
        assert vecs(b.normals) == vecs(a.normals)
        assert vecs(b.uvs) == vecs(a.uvs)
        assert vecs(b.colors) == vecs(a.colors)
        assert len(b.morphList) == len(a.morphList)
        for fa, fb in zip(a.morphList, b.morphList):
            assert vecs(fb.positions) == vecs(fa.positions)
            assert vecs(fb.normals) == vecs(fa.normals)
    quad = back.meshes[0]
    assert vecs(quad.colors)[2] == (0, 1, 0, float(np.float32(128) / np.float32(255)))
    assert [f.positions[0][2] for f in quad.morphList] == [1, 2]
    assert back.meshes[1].morphList == []

    assert [(b.index, b.name, b.parentName, b.parentIndex) for b in back.bones] == [
        (0, "root", "", -1), (1, "arm", "root", 0)]
    assert tuple(back.bones[1].getMatrix()[3]) == (0, 2, 0)
    (a,) = back.anims
    assert (a.name, a.numFrames, a.frameRate, len(a.frameMats), len(a.bones)) == ("wave", 2, 24.0, 4, 2)


def test_round_trip_through_files(noepy, tmp_path):
    mdl, anim = build()
    rapi.setDeferredAnims([])
    out = tmp_path / "out.noepy"
    assert exporter.exportModels([mdl], str(out)) is noepy
    handler, models = loadFile(str(out))
    assert handler is noepy
    assert [len(m.positions) for m in models[0].meshes] == [4, 3]


def test_round_trip_keeps_weights(noepy, tmp_path):
    rapi.rpgCreateContext()
    rapi.rpgBindPositionBuffer(floats(0, 0, 0, 1, 0, 0, 0, 1, 0), noesis.RPGEODATA_FLOAT, 12)
    rapi.rpgBindBoneIndexBuffer(bytes([0, 1] * 3), noesis.RPGEODATA_UBYTE, 2, 2)
    rapi.rpgBindBoneWeightBuffer(floats(*[0.25, 0.75] * 3), noesis.RPGEODATA_FLOAT, 8, 2)
    rapi.rpgCommitTriangles(None, noesis.RPGEODATA_USHORT, 3, noesis.RPGEO_TRIANGLE)
    mdl = rapi.rpgConstructModel()
    out = tmp_path / "w.noepy"
    exporter.exportModels([mdl], str(out))
    _, models = loadFile(str(out))
    w = models[0].meshes[0].weights
    assert [(list(x.indices), list(x.weights)) for x in w] == [([0, 1], [0.25, 0.75])] * 3


def test_flat_weights_only_with_the_shared_model_flag(rpg):
    rapi.rpgBindPositionBuffer(floats(0, 0, 0, 1, 0, 0, 0, 1, 0), noesis.RPGEODATA_FLOAT, 12)
    rapi.rpgBindBoneIndexBuffer(bytes([2, 0, 1] * 3), noesis.RPGEODATA_UBYTE, 3, 3)
    rapi.rpgBindBoneWeightBuffer(floats(*[0.5, 0.25, 0.25] * 3), noesis.RPGEODATA_FLOAT, 12, 3)
    rapi.rpgCommitTriangles(None, noesis.RPGEODATA_USHORT, 3, noesis.RPGEO_TRIANGLE)
    mdl = rapi.rpgConstructModel()
    exporter.applySharedModelFlags(mdl, 0)
    mesh = mdl.meshes[0]
    assert (mesh.flatWeightIdx, mesh.flatWeightVal, mesh.flatWeightsPerVert) == (None, None, 0)
    exporter.applySharedModelFlags(mdl, noesis.NMSHAREDFL_FLATWEIGHTS)
    assert mesh.flatWeightsPerVert == 3
    assert type(mesh.flatWeightIdx) is tuple and type(mesh.flatWeightVal) is tuple
    assert mesh.flatWeightIdx == (2, 0, 1) * 3
    assert mesh.flatWeightVal == (0.5, 0.25, 0.25) * 3
