"""rapi.createProceduralAnim and rapi.mergeKeyFramedFloats."""
import math

import numpy as np
import pytest

from inc_noesis import NoeAnim, NoeBone, NoeKeyFramedValue, NoeMat43, NoeProceduralAnim, NoeVec3
import rapi


def trans(x, y, z):
    return NoeMat43((NoeVec3((1, 0, 0)), NoeVec3((0, 1, 0)), NoeVec3((0, 0, 1)), NoeVec3((x, y, z))))


def flatten(m):
    return [c for r in m.mat43 for c in r]


# --- createProceduralAnim ---

@pytest.fixture
def named(monkeypatch):
    monkeypatch.setattr(rapi.this, "lastCheckedName", "C:/models/hero.pmx")


def test_procedural_anim(named):
    bones = [NoeBone(0, "root", trans(0, 0, 0)), NoeBone(1, "tail", trans(1, 0, 0), "root")]
    # a sway of 90 degrees about z, sin(frame * pi/2): 0, 1, 0 (approximately), -1
    out = rapi.createProceduralAnim(bones, [NoeProceduralAnim("TAIL", 90.0, 2, math.pi / 2)], 4)
    assert type(out) is tuple and len(out) == 1
    anim = out[0]
    assert type(anim) is NoeAnim
    assert (anim.name, anim.numFrames, anim.frameRate, anim.flags) == ("C:/models/hero.rda", 4, 30.0, 0)
    assert [(b.name, b.parentName) for b in anim.bones] == [("root", ""), ("tail", "root")]
    assert len(anim.frameMats) == 8 and all(type(m) is NoeMat43 for m in anim.frameMats)
    # frame-major: frame f, bone b at f * numBones + b; matrices are parent-relative
    root0, tail0, root1, tail1 = anim.frameMats[:4]
    assert flatten(root0) == flatten(trans(0, 0, 0)) == flatten(root1)
    assert flatten(tail0) == flatten(trans(1, 0, 0))
    expected = trans(1, 0, 0).rotate(float(np.float32(np.float32(math.sin(np.float32(np.float32(1) * np.float32(math.pi / 2)))) * np.float32(90))), NoeVec3((0, 0, 1)), 1)
    assert flatten(tail1) == pytest.approx(flatten(expected), abs=1e-6)
    # a 90 degree turn about z
    assert [abs(round(v, 5)) for v in flatten(tail1)[:9]] == [0, 1, 0, 1, 0, 0, 0, 0, 1]


def test_procedural_anim_local_matrices(named):
    # bone matrices are model space; frames hold them relative to the parent
    bones = [NoeBone(0, "a", trans(5, 0, 0)), NoeBone(1, "b", trans(5, 2, 0), "a")]
    anim = rapi.createProceduralAnim(bones, [NoeProceduralAnim("a", 0.0, 0, 1.0)], 1)[0]
    assert [tuple(m[3]) for m in anim.frameMats] == [(5, 0, 0), (0, 2, 0)]


def test_procedural_anim_unknown_bone_sways_bone_0(named):
    bones = [NoeBone(0, "a", trans(0, 0, 0)), NoeBone(1, "b", trans(0, 1, 0), "a")]
    anim = rapi.createProceduralAnim(bones, [NoeProceduralAnim("nope", 90.0, 0, math.pi / 2)], 2)[0]
    assert flatten(anim.frameMats[3]) == flatten(trans(0, 1, 0))
    assert flatten(anim.frameMats[2]) != flatten(trans(0, 0, 0))


def test_procedural_anim_duplicate_bone_names(named):
    # two names equal ignoring case: every bone is renamed boneNNNN_name
    bones = [NoeBone(0, "x", trans(0, 0, 0)), NoeBone(1, "y", trans(0, 1, 0), "x"), NoeBone(2, "X", trans(0, 2, 0), None, 1)]
    anim = rapi.createProceduralAnim(bones, [NoeProceduralAnim("x", 0.0, 0, 1.0)], 1)[0]
    assert [(b.name, b.parentName) for b in anim.bones] == [
        ("bone0000_x", ""), ("bone0001_y", "bone0000_x"), ("bone0002_X", "bone0001_y")]


def test_procedural_anim_errors():
    bones = [NoeBone(0, "a", trans(0, 0, 0))]
    panims = [NoeProceduralAnim("a", 1.0, 0, 1.0)]
    with pytest.raises(RuntimeError, match="^Invalid frame count.$"):
        rapi.createProceduralAnim(bones, panims, 0)
    with pytest.raises(RuntimeError, match="^Did not pass list for bones and/or panims.$"):
        rapi.createProceduralAnim(5, panims, 1)
    with pytest.raises(RuntimeError, match="^Did not pass list for bones and/or panims.$"):
        rapi.createProceduralAnim(bones, None, 1)
    with pytest.raises(RuntimeError, match="^There was an error decoding the bones list.$"):
        rapi.createProceduralAnim([], panims, 1)
    with pytest.raises(RuntimeError, match="^There was an error decoding the procedural anims list.$"):
        rapi.createProceduralAnim(bones, [], 1)


# --- mergeKeyFramedFloats ---

def keys(*pairs):
    return [NoeKeyFramedValue(t, v) for t, v in pairs]


def merged(tracks):
    out = rapi.mergeKeyFramedFloats(tracks)
    assert type(out) is tuple and all(type(k) is NoeKeyFramedValue for k in out)
    return [(k.time, tuple(k.value)) for k in out]


def test_merge_interpolates_other_tracks():
    a = keys((0, 0.0), (2, 2.0), (4, 4.0))
    b = keys((1, 5.0))
    assert merged([a, b]) == [(0, (0, 5)), (1, (1, 5)), (2, (2, 5)), (4, (4, 5))]


def test_merge_sorts_keys_and_shares_times():
    a = keys((2, 20.0), (0, 0.0))
    b = keys((0, 1.0), (2, 3.0))
    # equal times are emitted once, by the first track
    assert merged([a, b]) == [(0, (0, 1)), (2, (20, 3))]


def test_merge_uses_the_last_value_from_the_second_to_last_key_on():
    # at t=1 the first track's cursor is at its last key: its last value is used, not the
    # interpolated 2.0
    a = keys((0, 1.0), (2, 3.0))
    b = keys((1, 10.0))
    assert merged([a, b]) == [(0, (1, 10)), (1, (3, 10)), (2, (3, 10))]


def test_merge_values_are_float32():
    out = merged([keys((0.1, 0.1))])
    assert out == [(float(np.float32(0.1)), (float(np.float32(0.1)),))]


def test_merge_edge_cases():
    assert rapi.mergeKeyFramedFloats([]) == ()
    assert rapi.mergeKeyFramedFloats([[], []]) == ()
    # a track that is not a list counts as empty (and contributes 0)
    assert merged([keys((0, 1.0)), 5]) == [(0, (1, 0))]
    with pytest.raises(RuntimeError, match="^Invalid list object$"):
        rapi.mergeKeyFramedFloats(5)
