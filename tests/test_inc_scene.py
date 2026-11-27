"""inc_noesis scene/data classes: textures, materials, bones, animations, meshes, models, splines,
PS2/PSP helpers, NoePreserveRapiContext and NoeFlatWeights."""
import struct

import pytest

import noesis
import rapi
from inc_noesis import (NoeAnim, NoeBone, NoeFlatWeights, NoeGlobalVert, NoeKeyFramedAnim, NoeKeyFramedBone,
                        NoeKeyFramedValue, NoeMat43, NoeMaterial, NoeMesh, NoeModel, NoeModelMaterials,
                        NoeMorphFrame, NoePreserveRapiContext, NoeProceduralAnim, NoePS2VIFUnpack, NoePSPVert,
                        NoeQuat, NoeSpline, NoeSplineKnot, NoeSplineSet, NoeTexture, NoeUserStream, NoeVec3,
                        NoeVec4, NoeVertWeight)

UNDESIRABLE = r"^Undesirable object type at index 0 in list$"


# --- NoeTexture ---

def test_texture():
    t = NoeTexture("tex", 4, 2, bytearray(32))
    assert (t.name, t.width, t.height, t.pixelType, t.flags, t.mipCount) == ("tex", 4, 2, noesis.NOESISTEX_RGBA32, 0, 0)
    assert len(t.pixelData) == 32
    assert repr(t) == "(NoeTexture: w:4 h:2 p:%d f:0 n:'tex')" % noesis.NOESISTEX_RGBA32
    t = NoeTexture("dxt", 4, 4, bytes(8), noesis.NOESISTEX_DXT1)
    assert t.pixelType == noesis.NOESISTEX_DXT1
    t.setFlags(noesis.NTEXFLAG_WRAP_REPEAT)
    t.setMipCount(3)
    assert (t.flags, t.mipCount) == (noesis.NTEXFLAG_WRAP_REPEAT, 3)
    t.setPaletteData(b"pal", 4, b"idx", 1, 2)
    assert (t.palColorData, t.palColorSize, t.palIndexData, t.palIndexSize, t.palFlags) == (b"pal", 4, b"idx", 1, 2)
    t.setHDRData(b"hdr", 5, 6)
    assert (t.hdrData, t.hdrType, t.hdrFlags) == (b"hdr", 5, 6)
    t.setFrameInfo(2, 100)
    assert (t.frameIndex, t.frameDelay) == (2, 100)


# --- NoeMaterial ---

def test_material_defaults():
    m = NoeMaterial("mat", "tex.png")
    assert (m.name, m.texName, m.flags, m.flags2, m.disableLighting) == ("mat", "tex.png", 0, 0, 0)
    for attr in ("nrmTexName", "diffuseColor", "blendSrc", "alphaTest", "nextPass", "userTag", "expr_texidx"):
        assert not hasattr(m, attr)


def test_material_texture_setters():
    m = NoeMaterial("mat", "")
    for setter, attr in (("setTexture", "texName"), ("setNormalTexture", "nrmTexName"),
                         ("setSpecularTexture", "specTexName"), ("setOpacityTexture", "opacTexName"),
                         ("setBumpTexture", "bumpTexName"), ("setEnvTexture", "envTexName"),
                         ("setOcclTexture", "occlTexName")):
        getattr(m, setter)(setter + ".dds")
        assert getattr(m, attr) == setter + ".dds"


def test_material_flags_and_blending():
    m = NoeMaterial("mat", "")
    m.setFlags(noesis.NMATFLAG_TWOSIDED, 1)
    assert (m.flags, m.disableLighting) == (noesis.NMATFLAG_TWOSIDED, 1)
    m.setFlags(3)
    assert (m.flags, m.disableLighting) == (3, 0)
    m.setFlags2(noesis.NMATFLAG2_PREFERPPL)
    assert m.flags2 == noesis.NMATFLAG2_PREFERPPL
    m.setSkipRender(True)
    m.setBlendMode("GL_ONE", "GL_ONE_MINUS_SRC_ALPHA")
    m.setDefaultBlend(0)
    m.setAlphaTest(0.5)
    assert (m.skipRender, m.blendSrc, m.blendDst, m.defaultBlend, m.alphaTest) == (
        True, "GL_ONE", "GL_ONE_MINUS_SRC_ALPHA", 0, 0.5)


def test_material_colors():
    m = NoeMaterial("mat", "")
    m.setDiffuseColor()
    m.setSpecularColor()
    m.setAmbientColor()
    m.setEnvColor()
    assert m.diffuseColor == NoeVec4([1.0, 1.0, 1.0, 1.0])
    assert m.specularColor == NoeVec4([1.0, 1.0, 1.0, 8.0])
    assert m.ambientColor == NoeVec4([0.0, 0.0, 0.0, 0.0])
    assert m.envColor == NoeVec4([1.0, 1.0, 1.0, 0.8])
    c = NoeVec4((0.5, 0.25, 0.125, 1.0))
    for setter in ("setDiffuseColor", "setSpecularColor", "setAmbientColor", "setEnvColor"):
        getattr(m, setter)(c)
    assert m.diffuseColor is c and m.specularColor is c and m.ambientColor is c and m.envColor is c


def test_material_lighting_parameters():
    m = NoeMaterial("mat", "")
    m.setRimLighting()
    assert (m.rimColor, m.rimSize, m.rimPow, m.rimBias, m.rimOfs) == (
        NoeVec3([1.0, 1.0, 1.0]), 1.0, 3.0, 0.0, NoeVec3([0.0, 0.0, 0.0]))
    m.setRimLighting(NoeVec3((1.0, 0.0, 0.0)), 2.0, 4.0, 0.5, NoeVec3((0.0, 1.0, 0.0)))
    assert (m.rimColor, m.rimSize, m.rimPow, m.rimBias, m.rimOfs) == (
        NoeVec3((1.0, 0.0, 0.0)), 2.0, 4.0, 0.5, NoeVec3((0.0, 1.0, 0.0)))
    m.setRoughness(0.5, 0.1)
    m.setMetal(0.75, 0.2)
    m.setAnisotropy(0.3, 45.0)
    m.setOcclusionScale(0.9)
    m.setSpecularSwizzle(NoeMat43())
    nxt = NoeMaterial("pass2", "")
    m.setNextPass(nxt)
    assert (m.roughnessScale, m.roughnessBias, m.metalScale, m.metalBias, m.anisoScale, m.anisoAngle,
            m.occlScale, m.nextPass) == (0.5, 0.1, 0.75, 0.2, 0.3, 45.0, 0.9, nxt)
    assert m.specularSwizzle == NoeMat43()


def test_material_user_data(capsys):
    m = NoeMaterial("mat", "")
    m.setUserData(b"12345678", b"payload")
    assert (m.userTag, m.userData) == (b"12345678", b"payload")
    m.setUserData(b"short", b"other")
    assert "userTag should be an 8-byte unique id" in capsys.readouterr().out
    assert (m.userTag, m.userData) == (b"12345678", b"payload")


EXPRESSIONS = ["vpos_x", "vpos_y", "vpos_z", "vnrm_x", "vnrm_y", "vnrm_z", "vuv_u", "vuv_v", "vclr_r",
               "vclr_g", "vclr_b", "vclr_a", "diffuse_r", "diffuse_g", "diffuse_b", "diffuse_a", "specular_r",
               "specular_g", "specular_b", "specular_exp", "uvtrans_x", "uvtrans_y", "uvtrans_z", "uvrot_x",
               "uvrot_y", "uvrot_z", "texidx", "normaltexidx", "speculartexidx"]


@pytest.mark.parametrize("name", EXPRESSIONS)
def test_material_expressions(name):
    m = NoeMaterial("mat", "")
    getattr(m, "setExpr_" + name)("sin(time)")
    assert getattr(m, "expr_" + name) == "sin(time)"


def test_material_expressions_complete():
    assert sorted(n[len("setExpr_"):] for n in dir(NoeMaterial) if n.startswith("setExpr_")) == sorted(EXPRESSIONS)


# --- NoeModelMaterials ---

def test_model_materials():
    tex, mat = [NoeTexture("t", 1, 1, bytes(4))], [NoeMaterial("m", "t")]
    mm = NoeModelMaterials(tex, mat)
    assert mm.texList is tex and mm.matList is mat
    assert NoeModelMaterials([], []).texList == []
    with pytest.raises(RuntimeError, match=UNDESIRABLE):
        NoeModelMaterials(mat, mat)
    with pytest.raises(RuntimeError, match=UNDESIRABLE):
        NoeModelMaterials(tex, tex)


# --- NoeBone ---

def test_bone():
    m = NoeMat43().translate((1, 2, 3))
    b = NoeBone(0, "root", m)
    assert (b.index, b.name, b.parentName, b.parentIndex) == (0, "root", None, -1)
    assert b.getMatrix() is m and b._matrix is m
    assert repr(b) == "(NoeBone:0,root,None,-1)"
    c = NoeBone(1, "child", NoeMat43(), "root", 0)
    assert repr(c) == "(NoeBone:1,child,'root',0)"
    n = NoeMat43()
    c.setMatrix(n)
    assert c.getMatrix() is n


@pytest.mark.parametrize("bad", [None, [[1, 0, 0], [0, 1, 0], [0, 0, 1], [0, 0, 0]], NoeQuat()])
def test_bone_matrix_type(bad):
    with pytest.raises(RuntimeError, match="^Invalid type provided for bone matrix$"):
        NoeBone(0, "b", bad)


# --- keyframed animation ---

def test_keyframed_value():
    v = NoeKeyFramedValue(0.5, NoeQuat())
    assert (v.time, v.value, v.componentIndex, v.flags) == (0.5, NoeQuat(), 0, 0)
    assert repr(v) == "NoeKFVal(time:0.5 value:(0.0, 0.0, 0.0, 1.0))"
    v.setExtraData([1.0, 2.0])
    v.setFlags(3)
    v.setComponentIndex(2)
    v.setEulerSingleAxisIndex(1)
    assert (v.extraData, v.flags, v.componentIndex, v.axisIndex) == ([1.0, 2.0], 3, 2, 1)


def test_keyframed_bone():
    kb = NoeKeyFramedBone(3)
    assert (kb.boneIndex, kb.flags) == (3, 0)
    assert (kb.rotationKeys, kb.rotationType, kb.rotationInterpolation) == (
        [], noesis.NOEKF_ROTATION_QUATERNION_4, noesis.NOEKF_INTERPOLATE_LINEAR)
    assert (kb.translationKeys, kb.translationType, kb.translationInterpolation) == (
        [], noesis.NOEKF_TRANSLATION_VECTOR_3, noesis.NOEKF_INTERPOLATE_LINEAR)
    assert (kb.scaleKeys, kb.scaleType, kb.scaleInterpolation) == (
        [], noesis.NOEKF_SCALE_SCALAR_1, noesis.NOEKF_INTERPOLATE_LINEAR)
    assert not kb.hasAnyKeys()
    keys = [NoeKeyFramedValue(0.0, NoeVec3())]
    kb.setTranslation(keys)
    assert kb.hasAnyKeys() and kb.translationKeys is keys
    kb.setRotation([NoeKeyFramedValue(0.0, NoeQuat())], noesis.NOEKF_ROTATION_EULER_XYZ_3, noesis.NOEKF_INTERPOLATE_NEAREST)
    assert (kb.rotationType, kb.rotationInterpolation) == (noesis.NOEKF_ROTATION_EULER_XYZ_3, noesis.NOEKF_INTERPOLATE_NEAREST)
    kb.setScale([NoeKeyFramedValue(0.0, 1.0)], noesis.NOEKF_SCALE_VECTOR_3, noesis.NOEKF_INTERPOLATE_NEAREST)
    assert (len(kb.scaleKeys), kb.scaleType, kb.scaleInterpolation) == (
        1, noesis.NOEKF_SCALE_VECTOR_3, noesis.NOEKF_INTERPOLATE_NEAREST)
    only_scale = NoeKeyFramedBone(0)
    only_scale.setScale([NoeKeyFramedValue(0.0, 1.0)])
    assert only_scale.hasAnyKeys()


def test_keyframed_anim():
    bones = [NoeBone(0, "root", NoeMat43())]
    kfb = [NoeKeyFramedBone(0)]
    a = NoeKeyFramedAnim("walk", bones, kfb)
    assert (a.name, a.bones, a.kfBones, a.frameRate, a.flags) == ("walk", bones, kfb, 20.0, 0)
    assert repr(a) == "(NoeKFAnim:walk)"
    assert NoeKeyFramedAnim("x", bones, kfb, 30.0, 1).frameRate == 30.0
    with pytest.raises(RuntimeError, match=UNDESIRABLE):
        NoeKeyFramedAnim("x", kfb, kfb)
    with pytest.raises(RuntimeError, match=UNDESIRABLE):
        NoeKeyFramedAnim("x", bones, bones)


def test_anim():
    bones = [NoeBone(0, "root", NoeMat43())]
    mats = [NoeMat43(), NoeMat43()]
    a = NoeAnim("idle", bones, 2, mats)
    assert (a.name, a.bones, a.numFrames, a.frameMats, a.frameRate, a.flags) == ("idle", bones, 2, mats, 20.0, 0)
    assert repr(a) == "(NoeAnim:idle,2,20.0)"
    a.setFrameRate(60.0)
    assert a.frameRate == 60.0
    assert NoeAnim("x", bones, 1, mats[:1], 15.0, 4).flags == 4
    with pytest.raises(RuntimeError, match=UNDESIRABLE):
        NoeAnim("x", bones, 1, [NoeQuat()])


def test_procedural_anim():
    p = NoeProceduralAnim("hair", 15.0, 2, 0.5)
    assert (p.boneName, p.angleAmount, p.axis, p.timeScale) == ("hair", 15.0, 2, 0.5)
    p.setBoneName("tail")
    p.setAngleAmount(30.0)
    p.setAxis(1)
    p.setTimeScale(2.0)
    assert (p.boneName, p.angleAmount, p.axis, p.timeScale) == ("tail", 30.0, 1, 2.0)


# --- meshes ---

def test_user_stream():
    s = NoeUserStream("extra", b"\0" * 12, 4, 1)
    assert (s.name, s.data, s.elemSize, s.flags) == ("extra", b"\0" * 12, 4, 1)
    assert repr(s) == "(NoeUserStream:extra,12,4,1)"


def test_mesh_defaults():
    pos = [NoeVec3((0.0, 0.0, 0.0)), NoeVec3((1.0, 0.0, 0.0)), NoeVec3((0.0, 1.0, 0.0))]
    m = NoeMesh([0, 1, 2], pos)
    assert m.indices == [0, 1, 2] and m.positions is pos
    assert (m.name, m.matName, m.glbVertIdx, m.glbTriIdx, m.lmMatName) == ("default", "default", -1, -1, "")
    assert (m.transVerts, m.transNormals) == (None, None)
    for attr in ("normals", "uvs", "lmUVs", "uvxList", "tangents", "lmTangents", "colors", "weights",
                 "morphList", "boneMap", "userStreams"):
        assert getattr(m, attr) == [], attr
    assert (m.flatWeightIdx, m.flatWeightVal, m.flatWeightsPerVert, m.texRefIndex) == (None, None, 0, -1)
    assert not hasattr(m, "sourceName")
    assert repr(m) == "(NoeMesh:default,default,3,3)"
    m = NoeMesh([], [], "mesh", "mat", 5, 6)
    assert (m.name, m.matName, m.glbVertIdx, m.glbTriIdx) == ("mesh", "mat", 5, 6)
    assert repr(m) == "(NoeMesh:mesh,mat,0,0)"


def test_mesh_setters():
    m = NoeMesh([], [])
    v3, v4, mat = [NoeVec3()], [NoeVec4()], [NoeMat43()]
    m.setName("n")
    m.setMaterial("mt")
    m.setIndices((0, 0, 0))
    m.setPositions(v3)
    m.setNormals(v3)
    m.setUVs(v3)
    m.setUVs(v3, 1)
    m.setTangents(mat)
    m.setTangents(mat, 1)
    m.setColors(v4)
    w = [NoeVertWeight([0], [1.0])]
    m.setWeights(w)
    mf = [NoeMorphFrame(v3, v3)]
    m.setMorphList(mf)
    m.setBoneMap([3, 1])
    us = [NoeUserStream("u", b"", 4, 0)]
    m.setUserStreams(us)
    m.setPrimGlobals(1, 2)
    m.setLightmap("lm")
    m.setSourceName("src")
    m.setFlatWeights([0], [1.0], 1)
    m.setTransformedVerts(v3, v3)
    assert (m.name, m.matName, m.indices) == ("n", "mt", (0, 0, 0))
    assert m.positions is v3 and m.normals is v3 and m.uvs is v3 and m.lmUVs is v3
    assert m.tangents is mat and m.lmTangents is mat and m.colors is v4 and m.weights is w
    assert m.morphList is mf and m.boneMap == [3, 1] and m.userStreams is us
    assert (m.glbVertIdx, m.glbTriIdx, m.lmMatName, m.sourceName) == (1, 2, "lm", "src")
    assert (m.flatWeightIdx, m.flatWeightVal, m.flatWeightsPerVert) == ([0], [1.0], 1)
    assert m.transVerts is v3 and m.transNormals is v3


def test_mesh_extra_uv_slots():
    m = NoeMesh([], [])
    a, b = [NoeVec3((1.0, 0.0, 0.0))], [NoeVec3((2.0, 0.0, 0.0))]
    m.setUVs(b, 4)  # slot 4 -> uvxList[2], padding with None
    assert m.uvxList == [None, None, b]
    m.setUVs(a, 2)
    assert m.uvxList == [a, None, b]
    m.setUVs(b, 2)
    assert m.uvxList == [b, None, b]


def test_mesh_type_checks():
    m = NoeMesh([], [])
    for setter in ("setPositions", "setNormals", "setUVs", "setColors", "setTangents", "setWeights",
                   "setMorphList", "setUserStreams"):
        with pytest.raises(RuntimeError, match=UNDESIRABLE):
            getattr(m, setter)([NoeQuat()])
    with pytest.raises(RuntimeError, match=UNDESIRABLE):
        m.setPositions([[0.0, 0.0, 0.0]])  # lists are not NoeVec3
    with pytest.raises(RuntimeError, match=UNDESIRABLE):
        NoeMesh([], [NoeVec4()])
    with pytest.raises(RuntimeError, match="^Unsupported tangent slot$"):
        m.setTangents([], 2)
    m.setNormals(None)  # None passes validateListType
    assert m.normals is None


def test_mesh_component_empty():
    # declared without self, so it is called through the class
    assert NoeMesh.componentEmpty(None) == 1
    assert NoeMesh.componentEmpty([]) == 1
    assert NoeMesh.componentEmpty([NoeVec3()]) == 0


def test_vert_weight():
    w = NoeVertWeight([0, 3], [0.25, 0.75])
    assert (w.indices, w.weights) == ([0, 3], [0.25, 0.75])
    assert w.numWeights() == 2
    with pytest.raises(RuntimeError, match="^Weight without matching index/value length$"):
        NoeVertWeight([0], [0.5, 0.5]).numWeights()


def test_morph_frame():
    pos = [NoeVec3()]
    f = NoeMorphFrame(pos, None)
    assert f.positions is pos and f.normals is None
    with pytest.raises(RuntimeError, match=UNDESIRABLE):
        NoeMorphFrame([NoeVec4()], None)
    with pytest.raises(RuntimeError, match=UNDESIRABLE):
        NoeMorphFrame(pos, [NoeVec4()])


def test_global_vert():
    g = NoeGlobalVert(2, 7)
    assert (g.meshIndex, g.vertIndex) == (2, 7)


# --- NoeModel ---

def test_model():
    mdl = NoeModel()
    assert (mdl.meshes, mdl.bones, mdl.anims, mdl.modelMats, mdl.globalVtx, mdl.globalIdx) == ([], [], [], None, None, None)
    meshes = [NoeMesh([], [])]
    bones = [NoeBone(0, "root", NoeMat43())]
    anims = [NoeAnim("a", bones, 1, [NoeMat43()]), NoeKeyFramedAnim("k", bones, [NoeKeyFramedBone(0)])]
    mm = NoeModelMaterials([], [NoeMaterial("m", "")])
    mdl = NoeModel(meshes, bones, anims, mm)
    assert mdl.meshes is meshes and mdl.bones is bones and mdl.anims is anims and mdl.modelMats is mm
    gv = [NoeGlobalVert(0, 0)]
    mdl.setPrimGlobals(gv, [0, 0, 0])
    assert mdl.globalVtx is gv and mdl.globalIdx == [0, 0, 0]
    mdl.setModelMaterials(None)
    assert mdl.modelMats is None


def test_model_type_checks():
    mdl = NoeModel()
    with pytest.raises(RuntimeError, match="^Invalid type provided for model materials$"):
        mdl.setModelMaterials([])
    with pytest.raises(RuntimeError, match=UNDESIRABLE):
        mdl.setMeshes([NoeBone(0, "b", NoeMat43())])
    with pytest.raises(RuntimeError, match=UNDESIRABLE):
        mdl.setBones([NoeMesh([], [])])
    with pytest.raises(RuntimeError, match=UNDESIRABLE):
        mdl.setAnims([NoeBone(0, "b", NoeMat43())])


# --- splines ---

def test_spline_knot_repr():
    k = NoeSplineKnot([1.0, 2.0, 3.0], [0.5, 0.0, 0.0], [1.5, 0.0, 0.0])
    assert (k.pos, k.inVec, k.outVec) == ([1.0, 2.0, 3.0], [0.5, 0.0, 0.0], [1.5, 0.0, 0.0])
    assert repr(k) == "{ 1.0f, 2.0f, 3.0f }, { 0.5f, 0.0f, 0.0f }, { 1.5f, 0.0f, 0.0f }"


def make_knots():
    return [NoeSplineKnot([0.0, 0.0, 0.0], [0.0, 0.0, 0.0], [1.0, 0.0, 0.0]),
            NoeSplineKnot([3.0, -1.0, 5.0], [2.0, 0.0, 0.0], [4.0, 0.0, 0.0])]


def test_spline_bounds():
    knots = make_knots()
    s = NoeSpline(knots, None, None, 0)
    assert s.knots is knots and s.flags == 0
    assert (s.mins, s.maxs) == ([0.0, -1.0, 0.0], [3.0, 0.0, 5.0])
    s = NoeSpline([], None, [1, 1, 1], 0)
    assert (s.mins, s.maxs) == ([0.0, 0.0, 0.0], [0.0, 0.0, 0.0])
    s = NoeSpline(knots, (1, 2, 3), (4, 5, 6), noesis.NOESPLINEFLAG_CLOSED)
    assert (s.mins, s.maxs, s.flags) == ((1, 2, 3), (4, 5, 6), noesis.NOESPLINEFLAG_CLOSED)


def test_spline_last_out_and_pos():
    knots = make_knots()
    open_spline = NoeSpline(knots, None, None, 0)
    assert open_spline.getLastOut(1) is knots[0].outVec
    assert open_spline.getLastPos(1) is knots[0].pos
    assert open_spline.getLastOut(0) is knots[0].inVec
    assert open_spline.getLastPos(0) is knots[0].inVec  # inVec, as in the original
    closed = NoeSpline(knots, None, None, noesis.NOESPLINEFLAG_CLOSED)
    assert closed.getLastOut(0) is knots[1].outVec
    assert closed.getLastPos(0) is knots[1].pos


def test_spline_plot_points():
    knots = make_knots()
    s = NoeSpline(knots, None, None, 0)
    plotted = []
    s.plotPoints(0.5, lambda spline, point, frac: plotted.append((spline, point, frac)))
    assert [p[2] for p in plotted] == [0.0, 0.5, 0.0, 0.5]
    assert all(p[0] is s for p in plotted)
    assert all(type(p[1]) is NoeVec3 for p in plotted)
    # segment 1 runs from knot 0's pos via its out vector and knot 1's in vector to knot 1's pos
    points = (knots[0].pos, knots[0].outVec, knots[1].inVec, knots[1].pos)
    assert plotted[2][1] == noesis.cubicBezier3D(points, 0.0)
    assert plotted[3][1] == noesis.cubicBezier3D(points, 0.5)


def test_spline_set():
    s = NoeSplineSet([1], (0, 0, 0), (1, 1, 1))
    assert (s.splines, s.mins, s.maxs) == ([1], (0, 0, 0), (1, 1, 1))


def test_char_spline_set_types():
    ss = noesis.getCharSplineSet(ord("A"))
    assert type(ss) is NoeSplineSet and len(ss.splines) > 0
    sp = ss.splines[0]
    assert type(sp) is NoeSpline and type(sp.knots[0]) is NoeSplineKnot
    assert all(sp.mins[i] <= sp.maxs[i] for i in range(3))


# --- PS2 / PSP helpers ---

def test_ps2_vif_unpack():
    u = NoePS2VIFUnpack(b"\0" * 16, 4, 32)
    assert (u.data, u.numElems, u.elemBits) == (b"\0" * 16, 4, 32)
    assert repr(u) == "NoePS2VIFUnpack(numElems:4,elemBits:32,datasize:16)"


def psp_dict(**kw):
    d = dict(posType=0, posOfs=0, normalType=0, normalOfs=0, uvType=0, uvOfs=0, colorType=0, colorOfs=0,
             indexType=0, weightType=0, numWeights=0, numMorphs=1, vertexSize=0)
    d.update(kw)
    return d


def test_psp_vert_fields():
    v = NoePSPVert(psp_dict(posType=3, posOfs=12, vertexSize=24, numWeights=2, weightType=1))
    assert (v.posType, v.posOfs, v.vertexSize, v.weightOfs, v.weightType, v.numWeights, v.numMorphs) == (
        3, 12, 24, 0, 1, 2, 1)
    with pytest.raises(KeyError):
        NoePSPVert({"posType": 3})


@pytest.mark.skip(reason="needs rpgeo semantics noesis_py does not have yet (decodePSPVert, rpgCommitTriangles without an index buffer)")
def test_psp_vert_bind_buffers(rpg):
    # weights (2 ubytes) at 0, uv (2 ushorts) at 2, color rgba8888 at 6, normal (3 shorts) at 10,
    # position (3 floats) at 16; 28 bytes per vertex
    v = NoePSPVert(psp_dict(weightType=1, numWeights=2, uvType=2, uvOfs=2, colorType=7, colorOfs=6,
                            normalType=2, normalOfs=10, posType=3, posOfs=16, vertexSize=28))
    verts = bytearray()
    positions = [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)]
    for u, p in zip((0, 0x8000, 0xffff), positions):
        verts += struct.pack("<BBHHBBBBhhh3f", 255, 0, u, 0, 255, 0, 0, 255, 0, 0, 0x7fff, *p)
    v.bindBuffers(bytes(verts))
    rapi.rpgBindBoneIndexBuffer(bytes([0, 1] * 3), noesis.RPGEODATA_UBYTE, 2, 2)
    rapi.rpgCommitTriangles(None, noesis.RPGEODATA_USHORT, 3, noesis.RPGEO_TRIANGLE, 1)
    mdl = rapi.rpgConstructModel()
    mesh = mdl.meshes[0]
    assert [tuple(p) for p in mesh.positions] == positions
    assert all(abs(n[2] - 1.0) < 1e-4 for n in mesh.normals)
    assert [round(uv[0], 4) for uv in mesh.uvs] == [0.0, 0.5, 1.0]
    assert all(tuple(c) == (1.0, 0.0, 0.0, 1.0) for c in mesh.colors)
    assert [w.weights[0] for w in mesh.weights] == [1.0, 1.0, 1.0]


@pytest.mark.skip(reason="needs rpgeo semantics noesis_py does not have yet (decodePSPVert, rpgCommitTriangles without an index buffer)")
def test_psp_vert_bind_without_weights(rpg):
    v = NoePSPVert(psp_dict(weightType=1, numWeights=1, posType=1, posOfs=1, colorType=4, vertexSize=4))
    data = bytes([255, 1, 2, 3]) * 3
    v.bindBuffers(data, False)
    rapi.rpgCommitTriangles(None, noesis.RPGEODATA_USHORT, 3, noesis.RPGEO_TRIANGLE, 1)
    mesh = rapi.rpgConstructModel().meshes[0]
    assert len(mesh.positions) == 3
    assert mesh.weights == [] and mesh.colors == []  # rgb565 is not bound


# --- rapi context helpers ---

@pytest.mark.skip(reason="needs rpgeo semantics noesis_py does not have yet (decodePSPVert, rpgCommitTriangles without an index buffer)")
def test_preserve_rapi_context(rpg):
    rapi.rpgBindPositionBuffer(struct.pack("<9f", 0, 0, 0, 1, 0, 0, 0, 1, 0), noesis.RPGEODATA_FLOAT, 12)
    with NoePreserveRapiContext() as ctx:
        assert type(ctx) is NoePreserveRapiContext
        rapi.rpgCreateContext()
        # a fresh context has no position buffer: the commit adds nothing, as in the engine
        rapi.rpgCommitTriangles(None, noesis.RPGEODATA_USHORT, 3, noesis.RPGEO_TRIANGLE, 1)
        assert rapi.rpgGetVertexCount() == 0
    # the outer rpgeo context, with its bound buffer, is active again
    rapi.rpgCommitTriangles(None, noesis.RPGEODATA_USHORT, 3, noesis.RPGEO_TRIANGLE, 1)
    assert len(rapi.rpgConstructModel().meshes[0].positions) == 3


def test_flat_weights(rpg):
    vw = [NoeVertWeight([0, 1], [0.25, 0.75]), NoeVertWeight([2], [1.0])]
    fw = NoeFlatWeights(vw)
    assert fw.numWeights == 2
    assert fw.flatW == rapi.getFlatWeights(vw, 0)
    assert fw.weightValOfs == 16 and fw.weightsPerVert == 2
    idx = struct.unpack_from("<4i", fw.flatW, 0)
    val = struct.unpack_from("<4f", fw.flatW, fw.weightValOfs)
    assert idx == (0, 1, 2, 0) and val == (0.25, 0.75, 1.0, 0.0)
