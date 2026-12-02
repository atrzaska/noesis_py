"""-loadanim, -loadanimscale, -loadanimsingle, -animfilter (openoesis/exportpass/anims.py)."""
import numpy as np
import pytest

import inc_noesis as N
import noesis
import rapi
import NoesisApplication as app
from openoesis import exportpass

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
    files, tokens = app.splitArgs(["x.fbx", "-animfilter", "a", "-animfilter", "B", "-loadanim", "c.smd",
                                   "-loadanimsingle", "d.smd"])
    assert files == ["x.fbx"]
    assert app.parseOptions(tokens) == ({"-animfilter": ["a", "B"], "-loadanim": ["c.smd"],
                                         "-loadanimsingle": ["d.smd"]}, [])


def test_animfilter(clean_state):
    mdl = skinned(anims=("Walk", "run", "idle"))
    out, log = run([mdl], **{"-animfilter": ["walk", "IDLE", "jump"]})
    assert [a.name for a in mdl.anims] == ["Walk", "idle"]
    assert log == "Added anim filter: walk\nAdded anim filter: IDLE\nAdded anim filter: jump\n"


@pytest.fixture
def anim_files(clean_state, tmp_path):
    """A test format whose files hold one animation each: <bones> <frames> <name> per file."""
    def load(data, mdlList):
        nb, nf, name = data.decode().split()
        nb, nf = int(nb), int(nf)
        bones = [N.NoeBone(i, "bone%d" % i, N.NoeMat43(), None, i - 1) for i in range(nb)]
        mats = []
        for f in range(nf):
            for b in range(nb):
                m = N.NoeMat43()
                m[3] = N.NoeVec3((float(f), float(b), 0.0))
                mats.append(m)
        mdl = N.NoeModel([])
        mdl.setBones(bones)
        mdl.setAnims([N.NoeAnim(name, bones, nf, mats, 15.0)])
        mdlList.append(mdl)
        return 1

    h = noesis.register("Test anim", ".tanim")
    noesis.setHandlerTypeCheck(h, lambda data: 1)
    noesis.setHandlerLoadModel(h, load)
    for name, text in (("a", "2 3 first"), ("b", "2 1 second"), ("c", "3 1 third")):
        (tmp_path / (name + ".tanim")).write_text(text)
    saved = list(rapi.this.deferredAnims)
    rapi.this.inputName = str(tmp_path / "main.fbx")
    yield tmp_path
    rapi.this.deferredAnims = saved


def test_loadanim_appends_files(anim_files):
    mdl = skinned()
    out, log = run([mdl], **{"-loadanim": [str(anim_files / "a.tanim"), "b.tanim", "c.tanim", "nope.tanim"]})
    assert log == ("Loaded '%s'.\n" % (anim_files / "a.tanim") + "Loaded 'b.tanim'.\n" + "Loaded 'c.tanim'.\n"
                   "WARNING: Anim bone count mismatch on 'c.tanim'!\n"
                   "Animation file 'nope.tanim' is not found or in a suitable format.\n")
    anims = rapi.getDeferredAnims()
    assert len(anims) == 1
    anim = anims[0]
    assert anim.name == "animdata" and anim.numFrames == 4 and len(anim.bones) == 2 and anim.frameRate == 15.0
    assert [m[3][0] for m in anim.frameMats[::2]] == [0.0, 1.0, 2.0, 0.0]
    # the export's input name is kept
    assert rapi.this.inputName == str(anim_files / "main.fbx")
    # the main model is untouched
    assert [a.name for a in mdl.anims] == ["walk"]


def test_loadanimsingle_keeps_the_animation(anim_files):
    out, log = run([skinned()], **{"-loadanim": ["a.tanim"], "-loadanimsingle": ["b.tanim", "c.tanim"]})
    assert log == ("Loaded 'a.tanim'.\n"
                   "Successfully loaded animations from 'b.tanim'.\n"
                   "Successfully loaded animations from 'c.tanim'.\n"
                   "WARNING: Deferred anim already exists, freeing.\n")
    anims = rapi.getDeferredAnims()
    assert [(a.name, a.numFrames, len(a.bones)) for a in anims] == [("third", 1, 3)]


def test_loadanimscale_looks_up_the_bone_modifiers(anim_files):
    # 180066950 without -transleg only looks the modifiers up in the loaded animation's bones
    out, log = run([skinned()], **{"-loadanimscale": ["a.tanim"], "-brot": [("nothere", "0", "0", "0"), ("BONE1", "0", "0", "0")]})
    assert log.endswith("Loaded 'a.tanim'.\nWARNING: Could not find bone 'nothere'.\n")
    assert rapi.getDeferredAnims()[0].numFrames == 3
