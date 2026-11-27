import numpy as np
from inc_noesis import NoeBone, NoeKeyFramedAnim, NoeKeyFramedBone, NoeKeyFramedValue, NoeMat43, NoeQuat, NoeVec3

from NoesisAnimator import KeyFramedAnim, Skeleton, frameCount


def test_frame_count_from_first_key():
    # 30 fps keys from 1s to 2s: 30 frames, starting at the first key
    assert frameCount(30.0, 1.0, 2.0) == (1.0, 30)
    # +1 only with KFANIMFLAG_PLUSONE (8)
    assert frameCount(30.0, 1.0, 2.0, 8) == (1.0, 31)
    # +0.5 before truncating with KFANIMFLAG_ROUNDUP (16)
    assert frameCount(10.0, 0.0, 0.26) == (0.0, 2)
    assert frameCount(10.0, 0.0, 0.26, 16) == (0.0, 3)
    assert frameCount(10.0, 0.0, 0.26, 24) == (0.0, 4)
    # at least one frame; no keys
    assert frameCount(30.0, 0.5, 0.5) == (0.5, 1)
    assert frameCount(30.0, None, None) == (0.0, 1)


def _model():
    bone = NoeBone(0, "root", NoeMat43(), None, -1)
    keys = [NoeKeyFramedValue(t, NoeVec3((t * 10.0, 0.0, 0.0))) for t in (1.0, 1.5, 2.0)]
    kb = NoeKeyFramedBone(0)
    kb.setTranslation(keys)
    kb.setRotation([NoeKeyFramedValue(1.0, NoeQuat())])
    return bone, NoeKeyFramedAnim("a", [bone], [kb], 10.0)


def test_keyframed_anim_samples_from_start():
    bone, anim = _model()
    a = KeyFramedAnim(Skeleton([bone]), anim)
    assert (a.start, a.numFrames) == (1.0, 10)
    # frame 0 is the first key (t = 1s), frame 5 the middle one
    assert np.allclose(a.local(0)[0][3, :3], (10.0, 0.0, 0.0))
    assert np.allclose(a.local(5)[0][3, :3], (15.0, 0.0, 0.0))
