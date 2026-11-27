"""NoeKeyFramedBone channels kept as arrays (plugin.setKeyArrays): the key lists are built by a
hook the first time a plugin reads them, and plugin.keyArrays reads either form."""
import numpy as np

import noesis
from inc_noesis import NoeKeyFramedBone, NoeKeyFramedValue, NoeQuat, NoeVec3
from openoesis import plugin

TIMES = np.array([0.0, 0.5, 1.25], np.float32)
QUATS = np.array([[0, 0, 0, 1], [0.1, 0.2, 0.3, 0.9], [0.5, 0.5, 0.5, 0.5]], np.float32)
VECS = np.array([[1, 2, 3], [4, 5, 6], [7.5, 8, 9]], np.float32)


def eagerKeys(times, values, cls):
    return [NoeKeyFramedValue(t, cls(tuple(v))) for t, v in zip(times.tolist(), values.tolist())]


def lazyBone():
    kb = NoeKeyFramedBone(3)
    plugin.setKeyArrays(kb, rotation=(TIMES, QUATS), translation=(TIMES, VECS), scale=(TIMES[:2], VECS[:2]))
    return kb


def same(a, b):
    """Two key lists with the same times, value types and values."""
    assert len(a) == len(b)
    for x, y in zip(a, b):
        assert type(x) is type(y) and type(x.value) is type(y.value)
        assert (x.time, x.flags, x.componentIndex) == (y.time, y.flags, y.componentIndex)
        assert tuple(x.value) == tuple(y.value) if hasattr(y.value, "__getitem__") else x.value == y.value


def test_types_are_set_and_lists_are_built_on_first_read():
    kb = lazyBone()
    assert not any(name in vars(kb) for name in ("rotationKeys", "translationKeys", "scaleKeys"))
    assert (kb.rotationType, kb.rotationInterpolation) == (noesis.NOEKF_ROTATION_QUATERNION_4, noesis.NOEKF_INTERPOLATE_LINEAR)
    assert kb.translationType == noesis.NOEKF_TRANSLATION_VECTOR_3
    assert (kb.scaleType, kb.scaleInterpolation) == (noesis.NOEKF_SCALE_VECTOR_3, noesis.NOEKF_INTERPOLATE_LINEAR)
    assert type(kb.rotationKeys) is list and "rotationKeys" in vars(kb)
    assert kb.rotationKeys is kb.rotationKeys  # built once
    same(kb.rotationKeys, eagerKeys(TIMES, QUATS, NoeQuat))
    same(kb.translationKeys, eagerKeys(TIMES, VECS, NoeVec3))
    same(kb.scaleKeys, eagerKeys(TIMES[:2], VECS[:2], NoeVec3))
    assert kb.hasAnyKeys()


def test_hasattr_and_unset_channels():
    kb = NoeKeyFramedBone(0)
    plugin.setKeyArrays(kb, translation=(TIMES, VECS))
    assert kb.rotationKeys == [] and kb.scaleKeys == []
    assert hasattr(kb, "translationKeys") and len(kb.translationKeys) == 3
    assert not hasattr(kb, "nothing")
    assert plugin.keyArrays(kb, "rotation") is None


def test_scalar_scale():
    kb = NoeKeyFramedBone(0)
    plugin.setKeyArrays(kb, scale=(TIMES, np.array([1.0, 2.0, 0.5], np.float32)))
    assert kb.scaleType == noesis.NOEKF_SCALE_SCALAR_1
    assert [(k.time, k.value) for k in kb.scaleKeys] == [(0.0, 1.0), (0.5, 2.0), (1.25, 0.5)]
    t, v = plugin.keyArrays(kb, "scale")
    assert v.shape == (3, 1)


def test_set_calls_win_over_the_arrays():
    kb = lazyBone()
    keys = [NoeKeyFramedValue(2.0, NoeQuat((0, 1, 0, 0)))]
    kb.setRotation(keys, noesis.NOEKF_ROTATION_QUATERNION_4, noesis.NOEKF_INTERPOLATE_NEAREST)
    assert kb.rotationKeys is keys and kb.rotationInterpolation == noesis.NOEKF_INTERPOLATE_NEAREST
    t, v = plugin.keyArrays(kb, "rotation")
    assert t.tolist() == [2.0] and v.tolist() == [[0, 1, 0, 0]]
    kb.setScale([])
    assert kb.scaleKeys == [] and plugin.keyArrays(kb, "scale") is None
    # untouched channels still come from the arrays
    assert "translationKeys" not in vars(kb)
    assert plugin.keyArrays(kb, "translation")[1].tolist() == VECS.tolist()


def test_key_arrays_are_the_same_from_arrays_and_from_lists():
    lazy = lazyBone()
    eager = NoeKeyFramedBone(3)
    eager.setRotation(eagerKeys(TIMES, QUATS, NoeQuat))
    eager.setTranslation(eagerKeys(TIMES, VECS, NoeVec3))
    eager.setScale(eagerKeys(TIMES[:2], VECS[:2], NoeVec3), noesis.NOEKF_SCALE_VECTOR_3)
    for channel in ("rotation", "translation", "scale"):
        a, b = plugin.keyArrays(lazy, channel), plugin.keyArrays(eager, channel)
        assert a[0].dtype == b[0].dtype == np.float64 and a[1].dtype == b[1].dtype == np.float64
        assert np.array_equal(a[0], b[0]) and np.array_equal(a[1], b[1])
    # reading the arrays doesn't build the lists
    assert "rotationKeys" not in vars(lazy)
