"""Ported from openoesis' tests: openoesis.sidecar: the Noesis material sidecar (one schema for glTF's OPENOESIS_material, the
MQO plugin's .mqx and any other format)."""
import json

import numpy as np

import inc_noesis as N
import noesis
from openoesis import exportreport, plugin


def materials():
    tex = N.NoeTexture("skin.png", 2, 2, bytes(range(16)), noesis.NOESISTEX_RGBA32)
    env = N.NoeTexture("env", 1, 1, bytes(24), noesis.NOESISTEX_RGBA32)
    env.flags = noesis.NTEXFLAG_CUBEMAP
    glow = N.NoeMaterial("glow", "glow.png")
    glow.setBlendMode("GL_ONE", "GL_ONE")
    skin = N.NoeMaterial("skin", "skin.png")
    skin.setNormalTexture("skin_n")
    skin.setEnvTexture("env")
    skin.setRimLighting(N.NoeVec3((1.0, 0.5, 0.25)), 0.5, 2.0, N.NoeVec3((0.0, 0.0, 0.0)))
    skin.setNextPass(glow)
    skin.userData = {"weights": (1.0, float("inf")), "raw": b"\x00\x01", "arr": np.arange(3, dtype="<f4")}
    skin.callback = lambda: None
    return [skin], [tex, env]


def test_round_trip_through_json():
    mats, texs = materials()
    side = plugin.materialSidecar(mats, texs)
    side = json.loads(json.dumps(side))  # plain JSON
    assert side["version"] == 1
    # the pass reached through nextPass comes after the model's materials
    assert [m.get("passOnly", False) for m in side["materials"]] == [False, True]
    assert side["materials"][0]["notStored"] == {"callback": "function"}
    # texture pixels are left to the texture files
    assert side["textures"][0]["external"] == ["pixelData"]

    # a loader rebuilt the material from the format's own data: the sidecar restores the rest
    loaded = N.NoeMaterial("skin", "skin.png")
    loaded.setDiffuseColor(N.NoeVec4((0.5, 0.5, 0.5, 1.0)))
    loadedTex = N.NoeTexture("skin.png", 2, 2, bytes(16), noesis.NOESISTEX_RGBA32)
    assert plugin.applyMaterialSidecar(side, [loaded], [loadedTex])
    src = mats[0]
    assert loaded.nrmTexName == "skin_n" and loaded.envTexName == "env"
    # the sidecar wins: attributes the source didn't have (the loader's diffuse colour) go
    assert not hasattr(src, "diffuseColor") and not hasattr(loaded, "diffuseColor")
    assert sorted(vars(loaded)) == sorted(k for k in vars(src) if k != "callback")
    assert loaded.rimColor.vec3 == src.rimColor.vec3
    assert loaded.nextPass is not None and loaded.nextPass.name == "glow"
    assert (loaded.nextPass.blendSrc, loaded.nextPass.blendDst) == ("GL_ONE", "GL_ONE")
    assert loaded.userData["weights"] == (1.0, float("inf"))
    assert loaded.userData["raw"] == b"\x00\x01"
    assert loaded.userData["arr"].tolist() == [0.0, 1.0, 2.0]
    assert not hasattr(loaded, "callback")


def test_texture_pixels_inline():
    mats, texs = materials()
    side = json.loads(json.dumps(plugin.materialSidecar(mats, texs, texturePixels=True)))
    dec = plugin.MaterialDecoder(side["textures"], side["materials"])
    assert bytes(dec.textures[0].pixelData) == bytes(range(16))
    assert dec.textures[1].flags == noesis.NTEXFLAG_CUBEMAP


def test_unusable_sidecar():
    assert not plugin.applyMaterialSidecar(None, [], [])
    assert not plugin.applyMaterialSidecar({"version": 1}, [], [])


def test_report_unrepresented():
    exportreport.unrepresented = {}
    try:
        plugin.reportUnrepresented("environment maps", 2)
        plugin.reportUnrepresented("environment maps", 1)
        plugin.reportUnrepresented("vertex colours", 3, "meshes")
        assert exportreport.unrepresented == {("environment maps", "materials"): 3, ("vertex colours", "meshes"): 3}
    finally:
        exportreport.unrepresented = None
    plugin.reportUnrepresented("ignored")  # no export in progress


def test_loss_report_line():
    from openoesis import exportreport

    mat = N.NoeMaterial("m", "m.png")
    mat.setEnvTexture("env")
    mat.setBlendMode("GL_ONE", "GL_ONE")
    mat.setFlags(noesis.NMATFLAG_TWOSIDED)
    plain = N.NoeMaterial("p", "")
    mdl = N.NoeModel([], [], [], N.NoeModelMaterials([], [mat, plain]))
    exportreport.begin()
    exportreport.reportLosses(mdl, {"texture"})
    plugin.reportUnrepresented("animations after the first", 2, "animations")
    line = exportreport.end("/x/out.obj")
    assert line == ("out.obj: not representable: environment maps (1 material), additive/multiply blending "
                    "(1 material), two-sided (1 material), animations after the first (2 animations)")
    assert exportreport.end("/x/out.obj") is None  # one line per export
