"""-noanims, -modelindex, -nogeo, -noskel (openoesis/exportpass/select.py)."""
import numpy as np

import inc_noesis as N
import noesis
import rapi
import NoesisApplication as app
from openoesis import exportpass, model
from openoesis.exportpass import select

f32 = np.float32


def flat(m):
    return [m[r][c] for r in range(4) for c in range(3)]


def skinned(name="m", anims=("walk",)):
    bones = [N.NoeBone(0, "root", N.NoeMat43()), N.NoeBone(1, "b", N.NoeMat43(), "root")]
    mesh = N.NoeMesh([0, 1, 2], [N.NoeVec3((0.0, 0.0, 0.0)), N.NoeVec3((1.0, 0.0, 0.0)), N.NoeVec3((0.0, 1.0, 0.0))], name, "mat")
    mesh.setWeights([N.NoeVertWeight([0], [1.0]), N.NoeVertWeight([1], [1.0]), N.NoeVertWeight([0, 1], [0.5, 0.5])])
    mdl = N.NoeModel([mesh])
    mdl.setBones(bones)
    mdl.setAnims([N.NoeAnim(a, bones, 1, [N.NoeMat43(), N.NoeMat43()], 30.0) for a in anims])
    return mdl


def run(models, **opts):
    noesis.this.invokedOptions.update(opts)
    lines = []
    out = exportpass.run(models, lines.append)
    return out, "".join(lines)


def test_options_parse(clean_state):
    files, tokens = app.splitArgs(["x.fbx", "-modelindex", "1", "-noskel", "-nogeo", "-noanims"])
    assert files == ["x.fbx"]
    assert app.parseOptions(tokens) == ({"-modelindex": "1", "-noskel": None, "-nogeo": None, "-noanims": None}, [])


def test_atoi():
    assert [select.atoi(t) for t in ("2", " -3x", "x", "+7", "4294967297")] == [2, -3, 0, 7, 1]


def test_noanims(clean_state):
    mdl = skinned()
    out, log = run([mdl], **{"-noanims": None})
    assert out == [mdl] and not mdl.anims and len(mdl.bones) == 2 and log == ""


def test_modelindex(clean_state):
    models = [skinned("a"), skinned("b")]
    out, log = run(models, **{"-modelindex": "1"})
    assert out == [models[1]] and log == "-modelindex parameter accepted.\n"
    noesis.this.invokedOptions.clear()
    out, log = run(models, **{"-modelindex": "2"})
    assert out == [] and log == ("-modelindex parameter accepted.\n"
                                 "WARNING: modelindex 2 is out of range. Range is 0-2.\n")


def test_nogeo(clean_state):
    out, log = run([skinned()], **{"-nogeo": None})
    assert out == []


def test_noskel_native_and_lists(clean_state, rpg):
    import struct

    rapi.rpgBindPositionBuffer(struct.pack("<9f", 0, 0, 0, 1, 0, 0, 0, 1, 0), noesis.RPGEODATA_FLOAT, 12)
    rapi.rpgBindBoneIndexBuffer(bytes([0, 1, 1]), noesis.RPGEODATA_UBYTE, 1, 1)
    rapi.rpgCommitTriangles(None, noesis.RPGEODATA_USHORT, 3, noesis.RPGEO_TRIANGLE, 1)
    native = rapi.rpgConstructModel()
    native.setBones(skinned().bones)
    lists = skinned()
    out, log = run([native, lists], **{"-noskel": None})
    for mdl in out:
        a = model.meshArrays(mdl.meshes[0])
        assert not mdl.bones and not mdl.anims
        assert a["boneIndices"] is None and a["boneWeights"] is None and not mdl.meshes[0].weights
