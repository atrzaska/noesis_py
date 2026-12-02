"""-renamebone, -brem, -brot, -bmoda (openoesis/exportpass/bones.py), checked against the engine's steps written out with
NoeMat43 (native math) and float32 loops."""
import numpy as np
import pytest

import inc_noesis as N
import noesis
from openoesis import exportpass, model
from openoesis.exportpass import _skel as S

f32 = np.float32


def mat(rows=None, t=(0.0, 0.0, 0.0)):
    m = N.NoeMat43()
    if rows is not None:
        for r in range(3):
            m[r] = N.NoeVec3(rows[r])
    m[3] = N.NoeVec3(t)
    return m


def chain():
    """root -> mid -> tip (mid by parentName, tip by parentIndex), one weighted mesh, one
    two-frame animation sharing the model's bones."""
    rot = noesis.mat43Rotate(mat(t=(0.0, 1.0, 0.0)), 30.0, N.NoeVec3((1.0, 0.0, 0.0)), 0)
    bones = [N.NoeBone(0, "root", mat(t=(0.5, 0.0, 0.0))),
             N.NoeBone(1, "mid", rot, "root"),
             N.NoeBone(2, "tip", mat(t=(0.25, 2.0, 0.5)), None, 1)]
    pos = [(0.0, 0.0, 0.0), (0.1, 1.0, 0.2), (1.0, 2.0, 0.3), (0.5, 1.5, -0.25)]
    mesh = N.NoeMesh([0, 1, 2, 0, 2, 3], [N.NoeVec3(p) for p in pos], "m", "mat")
    mesh.setNormals([N.NoeVec3((0.0, 0.0, 1.0))] * 4)
    mesh.setWeights([N.NoeVertWeight([0], [1.0]), N.NoeVertWeight([1], [1.0]),
                     N.NoeVertWeight([1, 2], [0.25, 0.75]), N.NoeVertWeight([2, 0, 1], [0.5, 0.3, 0.2])])
    mdl = N.NoeModel([mesh])
    mdl.setBones(bones)
    frames = []
    for f in range(2):
        frames += [mat(t=(0.0, 0.1 * f, 0.0)),
                   noesis.mat43Rotate(mat(t=(0.0, 1.0, 0.0)), 10.0 * f, N.NoeVec3((0.0, 0.0, 1.0)), 0),
                   mat(t=(0.0, 1.0, 0.25 * f))]
    mdl.setAnims([N.NoeAnim("walk", mdl.bones, 2, frames, 30.0)])
    return mdl


def run(clean_state, models, **opts):
    clean_state.invokedOptions.update(opts)
    lines = []
    out = exportpass.run(models, lines.append)
    return out, "".join(lines)


def flat(m):
    return [m[r][c] for r in range(4) for c in range(3)]


# ------------------------------------------------------------------ -renamebone

def test_renamebone_in_order_parents_follow(clean_state):
    mdl = chain()
    out, log = run(clean_state, [mdl], **{"-renamebone": [("TIP", "end"), ("MID", "spine"), ("end", "last")]})
    assert [b.name for b in mdl.bones] == ["root", "spine", "last"]
    # parents are kept: by name for mid, by index for tip
    assert mdl.bones[1].parentName == "root" and S.parents(mdl.bones) == [-1, 0, 1]
    assert log == ""


def test_renamebone_duplicates_are_renamed(clean_state):
    mdl = chain()
    out, log = run(clean_state, [mdl], **{"-renamebone": [("tip", "Mid")]})
    assert log == "WARNING: Duplicate bone names, overriding.\n"
    assert [b.name for b in mdl.bones] == ["bone0000_root", "bone0001_mid", "bone0002_Mid"]
    assert [b.parentName for b in mdl.bones] == [None, "bone0000_root", "bone0001_mid"]


# ------------------------------------------------------------------ -brem

def test_brem_reparents_and_composes_the_animation(clean_state):
    mdl = chain()
    old = [b.getMatrix() for b in mdl.bones]
    frames = list(mdl.anims[0].frameMats)
    out, log = run(clean_state, [mdl], **{"-brem": ["MID"]})
    # the lookup after the removal (per animation, per model) misses the bone, as in the engine
    assert log == "Added remove-bone modifier for 'MID'.\n" + "WARNING: Could not find bone 'MID'.\n" * 2
    assert [(b.index, b.name, b.parentName, b.parentIndex) for b in mdl.bones] == \
        [(0, "root", None, -1), (1, "tip", "root", 0)]
    assert flat(mdl.bones[1].getMatrix()) == flat(old[2])
    # weights: on mid -> 0, on tip -> 1
    assert [w.indices for w in mdl.meshes[0].weights] == [[0], [0], [0, 1], [1, 0, 0]]
    anim = mdl.anims[0]
    assert list(map(id, anim.bones)) == list(map(id, mdl.bones)) and anim.numFrames == 2
    for f in range(2):
        mid, tip = frames[f * 3 + 1], frames[f * 3 + 2]
        assert np.array_equal(np.array(flat(anim.frameMats[f * 2]), f32), np.array(flat(frames[f * 3]), f32))
        assert np.array_equal(np.array(flat(anim.frameMats[f * 2 + 1]), f32), np.array(flat(tip * mid), f32))


def test_brem_unknown_bone_changes_nothing(clean_state):
    mdl = chain()
    out, log = run(clean_state, [mdl], **{"-brem": ["nope"]})
    assert [b.name for b in mdl.bones] == ["root", "mid", "tip"]
    assert log.count("WARNING: Could not find bone 'nope'.\n") == 2


# ------------------------------------------------------------------ -brot

def rotated(local, x, y, z):
    local = noesis.mat43Rotate(local, z, N.NoeVec3((0.0, 0.0, 1.0)), 0)
    local = noesis.mat43Rotate(local, -y, N.NoeVec3((0.0, 1.0, 0.0)), 0)
    return noesis.mat43Rotate(local, x, N.NoeVec3((1.0, 0.0, 0.0)), 0)


def reference_brot(mdl, name, angles):
    """18011c910 written out with NoeMat43: (new world matrices, new positions, normals)."""
    bones = mdl.bones
    par = [-1, 0, 1]
    world = [b.getMatrix() for b in bones]
    local = [world[i] if par[i] < 0 else world[i] * world[par[i]].inverse() for i in range(3)]
    i = [b.name.lower() for b in bones].index(name.lower())
    local[i] = rotated(local[i], *[float(f32(a)) for a in angles])
    new = []
    for j in range(3):
        new.append(local[j] if par[j] < 0 else local[j] * new[par[j]])
    skin = [np.array(flat(world[j].inverse() * new[j]), f32) for j in range(3)]
    positions, normals = [], []
    for v, w in zip(mdl.meshes[0].positions, mdl.meshes[0].weights):
        m = skin[w.indices[0]] * f32(w.weights[0])
        for k in range(1, len(w.indices)):
            m = (m + skin[w.indices[k]] * f32(w.weights[k])).astype(f32)
        blend = S.toMat43(m)
        positions.append(blend.transformPoint(v).vec3)
        normals.append(blend.transformNormal(N.NoeVec3((0.0, 0.0, 1.0))).vec3)
    return [flat(m) for m in new], np.array(positions, f32), np.array(normals, f32)


@pytest.mark.parametrize("angles", [("0", "0", "90"), ("12.5", "-40", "7"), ("33", "0", "0")])
def test_brot_rotates_bone_children_and_vertices(clean_state, angles):
    mdl = chain()
    frames = [flat(m) for m in mdl.anims[0].frameMats]
    worlds, positions, normals = reference_brot(chain(), "Mid", angles)
    out, log = run(clean_state, [mdl], **{"-brot": [("Mid",) + angles]})
    assert log.startswith("Added rotation modifier for 'Mid': (%f %f %f)\n" % tuple(float(a) for a in angles))
    assert "Transforming base bones and vertices.\n" in log
    assert "Applying bone transforms" not in log
    assert [flat(b.getMatrix()) for b in mdl.bones] == worlds
    a = model.meshArrays(mdl.meshes[0])
    assert np.array_equal(a["positions"], positions)
    assert np.array_equal(a["normals"], normals)
    # the animation is left alone without -bmoda
    assert [flat(m) for m in mdl.anims[0].frameMats] == frames


def test_bmoda_rotates_the_animation_frames(clean_state):
    mdl = chain()
    frames = list(mdl.anims[0].frameMats)
    out, log = run(clean_state, [mdl], **{"-brot": [("tip", "5", "6", "7")], "-bmoda": None})
    assert "Applying bone transforms to animation data...\n" in log
    got = mdl.anims[0].frameMats
    for f in range(2):
        for b in range(3):
            want = frames[f * 3 + b]
            if b == 2:
                want = rotated(want, 5.0, 6.0, 7.0)
            assert np.array_equal(np.array(flat(got[f * 3 + b]), f32), np.array(flat(want), f32))


def test_brot_key_framed_animation_is_sampled(clean_state):
    mdl = chain()
    kb = N.NoeKeyFramedBone(1)
    kb.setRotation([N.NoeKeyFramedValue(0.0, N.NoeQuat()), N.NoeKeyFramedValue(0.1, N.NoeQuat())])
    mdl.setAnims([N.NoeKeyFramedAnim("kf", mdl.bones, [kb], 10.0, noesis.KFANIMFLAG_PLUSONE)])
    run(clean_state, [mdl], **{"-brot": [("mid", "0", "90", "0")], "-bmoda": None})
    anim = mdl.anims[0]
    assert isinstance(anim, N.NoeAnim) and anim.name == "kf" and anim.numFrames == 2
    assert len(anim.frameMats) == 6
