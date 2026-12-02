"""-removeskelscale, -bakeposescale, -bakeanimscale (openoesis/exportpass/skelscale.py),
checked against the engine's loops (18010fdf0, 18011ebf0) written out with NoeMat43 (native
math) and float32 sums, on rpgConstructModel meshes (native arrays)."""
import struct

import numpy as np

import inc_noesis as N
import noesis
import rapi
from openoesis import exportpass, model
from openoesis.exportpass import _skel as S

f32 = np.float32
POS = [(0.0, 0.0, 0.0), (0.5, 1.0, 0.25), (1.0, 2.5, -0.5), (0.25, 3.0, 1.0)]
IDX = [(0, 1), (1, 0), (1, 2), (2, 1)]
WTS = [(1.0, 0.0), (0.75, 0.25), (0.5, 0.5), (0.9, 0.1)]


def flat(m):
    return [m[r][c] for r in range(4) for c in range(3)]


def mat(scale=1.0, t=(0.0, 0.0, 0.0), angle=0.0):
    m = N.NoeMat43()
    for r in range(3):
        m[r] = N.NoeVec3(tuple(scale if c == r else 0.0 for c in range(3)))
    m[3] = N.NoeVec3(t)
    if angle:
        m = noesis.mat43Rotate(m, angle, N.NoeVec3((0.0, 0.0, 1.0)), 0)
    return m


def scaled(rpg, anim=True):
    rapi.rpgCreateContext()
    rapi.rpgBindPositionBuffer(b"".join(struct.pack("<3f", *p) for p in POS), noesis.RPGEODATA_FLOAT, 12)
    rapi.rpgBindNormalBuffer(struct.pack("<3f", 0.0, 0.0, 1.0) * 4, noesis.RPGEODATA_FLOAT, 12)
    rapi.rpgBindBoneIndexBuffer(bytes(i for p in IDX for i in p), noesis.RPGEODATA_UBYTE, 2, 2)
    rapi.rpgBindBoneWeightBuffer(b"".join(struct.pack("<2f", *w) for w in WTS), noesis.RPGEODATA_FLOAT, 8, 2)
    rapi.rpgCommitTriangles(None, noesis.RPGEODATA_USHORT, 4, noesis.RPGEO_TRIANGLE_STRIP, 1)
    mdl = rapi.rpgConstructModel()
    mdl.setBones([N.NoeBone(0, "root", mat()),
                  N.NoeBone(1, "a", mat(2.0, (0.0, 1.0, 0.0), 20.0), "root"),
                  N.NoeBone(2, "b", mat(0.5, (0.0, 2.5, 0.0)), "a")])
    if anim:
        frames = []
        for f in range(2):
            frames += [mat(1.0, (0.0, 0.0, 0.1 * f)), mat(1.5 + f, (0.0, 1.0, 0.0), 5.0 * f), mat(0.75, (0.0, 1.0, 0.0))]
        mdl.setAnims([N.NoeAnim("walk", mdl.bones, 2, frames, 30.0), N.NoeAnim("idle", mdl.bones, 1, frames[:3], 30.0)])
    return mdl


def run(state, models, **opts):
    state.invokedOptions.update(opts)
    lines = []
    out = exportpass.run(models, lines.append)
    return out, "".join(lines)


def normRows(m):
    return S.normalizeRows(np.array(flat(m), f32))


def skinned(skin, normalize):
    """The weighted sums of 18010a010 / 18011ebf0 (from 0.0, in weight order)."""
    pos, nrm = [], []
    for p, idx, wts in zip(POS, IDX, WTS):
        acc, nacc = np.zeros(3, f32), np.zeros(3, f32)
        for i, w in zip(idx, wts):
            m = S.toMat43(skin[i])
            acc = (acc + np.array(m.transformPoint(N.NoeVec3(p)).vec3, f32) * f32(w)).astype(f32)
            nacc = (nacc + np.array(m.transformNormal(N.NoeVec3((0.0, 0.0, 1.0))).vec3, f32) * f32(w)).astype(f32)
        pos.append(acc)
        nrm.append(S.normalize3(nacc) if normalize else nacc)
    return np.array(pos, f32), np.array(nrm, f32)


def test_removeskelscale(clean_state, rpg):
    mdl = scaled(rpg)
    world = [b.getMatrix() for b in mdl.bones]
    walk = list(mdl.anims[0].frameMats)
    out, log = run(clean_state, [mdl])
    assert out == [mdl] and log == ""
    out, log = run(clean_state, [mdl], **{"-removeskelscale": None})
    assert log == ""
    # reference: unscaled locals, worlds rebuilt, vertices skinned old -> new
    local = [normRows(world[0])] + [normRows(world[i] * world[i - 1].inverse()) for i in (1, 2)]
    new = [S.toMat43(local[0])]
    for i in (1, 2):
        new.append(S.toMat43(local[i]) * new[i - 1])
    assert [flat(b.getMatrix()) for b in mdl.bones] == [flat(m) for m in new]
    skin = [np.array(flat(world[i].inverse() * new[i]), f32) for i in range(3)]
    pos, nrm = skinned(skin, True)
    a = model.meshArrays(mdl.meshes[0])
    assert np.array_equal(a["positions"], pos)
    assert np.array_equal(a["normals"], nrm)
    # every frame of every animation loses its scale
    got = mdl.anims[0].frameMats
    for k, m in enumerate(walk):
        assert np.array_equal(np.array(flat(got[k]), f32), normRows(m))
    assert np.allclose(np.linalg.norm(np.array(flat(mdl.anims[1].frameMats[1]))[:9].reshape(3, 3), axis=1), 1.0)


def bake_reference(mdl, pose):
    world = [b.getMatrix() for b in mdl.bones]
    frames = mdl.anims[0].frameMats
    if pose:
        target = world
    else:
        target = [frames[0]]
        for i in (1, 2):
            target.append(frames[i] * target[i - 1])
    skin = [np.array(flat(world[i].inverse() * target[i]), f32) for i in range(3)]
    anim = []
    for f in range(2):
        w = [frames[f * 3]]
        for i in (1, 2):
            w.append(frames[f * 3 + i] * w[i - 1])
        w = [S.toMat43(normRows(m)) for m in w]
        anim += [w[0]] + [w[i] * w[i - 1].inverse() for i in (1, 2)]
    return [list(normRows(m)) for m in target], skin, anim


def test_bakeposescale_and_bakeanimscale(clean_state, rpg):
    for option, pose in (("-bakeposescale", True), ("-bakeanimscale", False)):
        clean_state.invokedOptions.clear()
        mdl = scaled(rpg)
        idle = list(mdl.anims[1].frameMats)
        bones, skin, anim = bake_reference(mdl, pose)
        out, log = run(clean_state, [mdl], **{option: None})
        assert log == ""
        assert [flat(b.getMatrix()) for b in mdl.bones] == bones
        pos, nrm = skinned(skin, False)
        a = model.meshArrays(mdl.meshes[0])
        assert np.array_equal(a["positions"], pos)
        assert np.array_equal(a["normals"], nrm)
        assert a["tangents"] is None
        got = mdl.anims[0].frameMats
        for k, m in enumerate(anim):
            assert np.array_equal(np.array(flat(got[k]), f32), np.array(flat(m), f32))
        # only the first animation is rebuilt
        assert mdl.anims[1].frameMats == idle


def test_bake_warnings(clean_state, rpg):
    mdl = N.NoeModel([])
    out, log = run(clean_state, [mdl], **{"-bakeposescale": None})
    assert log == "WARNING: Scale baking options are useless on non-skeletal meshes.\n"
    clean_state.invokedOptions.clear()
    mdl = scaled(rpg, anim=False)
    world = [b.getMatrix() for b in mdl.bones]
    out, log = run(clean_state, [mdl], **{"-bakeanimscale": None})
    # without an animation the bind pose stands in for frame 0
    assert log == "" and not mdl.anims
    assert np.allclose([flat(b.getMatrix()) for b in mdl.bones], [list(normRows(m)) for m in world], atol=1e-6)


def test_brot_native_arrays_match_noemesh_lists(clean_state, rpg):
    """-brot skins rpgConstructModel meshes (native arrays) as it does NoeMesh lists."""
    native = scaled(rpg, anim=False)
    lists = scaled(rpg, anim=False)
    src = lists.meshes[0]
    mesh = N.NoeMesh(list(src.indices), list(src.positions), "m", "mat")
    mesh.setNormals(list(src.normals))
    mesh.setWeights(list(src.weights))
    lists.setMeshes([mesh])
    for mdl in (native, lists):
        clean_state.invokedOptions.clear()
        run(clean_state, [mdl], **{"-brot": [("a", "10", "20", "30")]})
    a, b = model.meshArrays(native.meshes[0]), model.meshArrays(lists.meshes[0])
    assert np.array_equal(a["positions"], b["positions"]) and np.array_equal(a["normals"], b["normals"])
    assert not np.array_equal(a["positions"], np.array(POS, f32))
    assert [flat(x.getMatrix()) for x in native.bones] == [flat(x.getMatrix()) for x in lists.bones]
