"""rapi.multiplyBones, createBoneMap and getFlatWeights (NoesisPython.dll / noesis.dll ports in
rapi_impl.py)."""
import struct

import pytest

from inc_noesis import NoeAngles, NoeBone, NoeMat43, NoeVec3, NoeVertWeight
import rapi


def trans(x, y, z):
    return NoeMat43((NoeVec3((1, 0, 0)), NoeVec3((0, 1, 0)), NoeVec3((0, 0, 1)), NoeVec3((x, y, z))))


def mats(bones):
    return [[tuple(r) for r in b.getMatrix().mat43] for b in bones]


# --- multiplyBones ---

def test_multiply_bones_translations():
    bones = [NoeBone(0, "root", trans(1, 0, 0)), NoeBone(1, "child", trans(0, 2, 0), "root"),
             NoeBone(2, "leaf", trans(0, 0, 3), "child")]
    out = rapi.multiplyBones(bones)
    assert type(out) is tuple and all(type(b) is NoeBone for b in out)
    assert [tuple(b.getMatrix()[3]) for b in out] == [(1, 0, 0), (1, 2, 0), (1, 2, 3)]
    assert [(b.index, b.name, b.parentName, b.parentIndex) for b in out] == [
        (0, "root", "", -1), (1, "child", "root", 0), (2, "leaf", "child", 1)]
    # the input bones are untouched
    assert tuple(bones[2].getMatrix()[3]) == (0, 0, 3)


def test_multiply_bones_is_local_times_parent():
    root = NoeAngles((0, 90, 0)).toMat43()
    root[3] = NoeVec3((5, 0, 0))
    local = NoeAngles((30, 0, 0)).toMat43()
    local[3] = NoeVec3((1, 2, 3))
    out = rapi.multiplyBones([NoeBone(0, "a", root), NoeBone(1, "b", local, "a")])
    flatten = lambda rows: [c for r in rows for c in r]
    assert flatten(mats(out)[1]) == pytest.approx(flatten((local * root).mat43), abs=1e-5)
    assert flatten(mats(out)[0]) == flatten(root.mat43)


def test_multiply_bones_parents():
    # parent names match case-insensitively; parentIndex stands in for a missing name and
    # refers to NoeBone.index; children may come before their parents
    bones = [NoeBone(1, "child", trans(0, 1, 0), None, 0), NoeBone(0, "ROOT", trans(2, 0, 0)),
             NoeBone(2, "other", trans(0, 0, 1), "root")]
    out = rapi.multiplyBones(bones)
    assert [b.name for b in out] == ["ROOT", "child", "other"]  # by index
    assert [tuple(b.getMatrix()[3]) for b in out] == [(2, 0, 0), (2, 1, 0), (2, 0, 1)]
    assert [b.parentIndex for b in out] == [-1, 0, 0]


def test_multiply_bones_fills_index_gaps():
    out = rapi.multiplyBones([NoeBone(2, "b", trans(1, 1, 1))])
    assert [b.name for b in out] == ["bone000", "bone001", "b"]
    assert mats(out)[0] == [(1, 0, 0), (0, 1, 0), (0, 0, 1), (0, 0, 0)]


def test_multiply_bones_errors():
    with pytest.raises(RuntimeError, match="^Could not parse bones.$"):
        rapi.multiplyBones(5)
    with pytest.raises(RuntimeError, match="^Could not parse bones.$"):
        rapi.multiplyBones([])


# --- createBoneMap ---

def test_create_bone_map():
    w = [NoeVertWeight([7, 3], [0.5, 0.5]), NoeVertWeight([3], [1.0]), NoeVertWeight([12, 7, 3], [0.2, 0.3, 0.5])]
    assert rapi.createBoneMap(w) == (3, 7, 12)
    # the weights' indices now point into the map
    assert [tuple(x.indices) for x in w] == [(1, 0), (0,), (2, 1, 0)]
    assert [list(x.weights) for x in w] == [[0.5, 0.5], [1.0], [0.2, 0.3, 0.5]]


def test_create_bone_map_keeps_negative_indices():
    w = [NoeVertWeight([5, -1], [0.5, 0.5])]
    assert rapi.createBoneMap(w) == (5,)
    assert tuple(w[0].indices) == (0, -1)


def test_create_bone_map_skips_mismatched_weights():
    w = [NoeVertWeight([4], [1.0]), NoeVertWeight([9, 8], [1.0])]
    assert rapi.createBoneMap(w) == (4,)
    assert list(w[1].indices) == [9, 8]


def test_create_bone_map_errors():
    with pytest.raises(RuntimeError, match="^Weights must be in list form.$"):
        rapi.createBoneMap(5)
    with pytest.raises(RuntimeError, match="^Invalid weight in list.$"):
        rapi.createBoneMap([NoeVertWeight([0], [1.0]), None])
    with pytest.raises(RuntimeError, match="^Failed to generate bone map.$"):
        rapi.createBoneMap([NoeVertWeight([-1], [1.0])])
    with pytest.raises(RuntimeError, match="^Failed to generate bone map.$"):
        rapi.createBoneMap([])


# --- getFlatWeights ---

def flat(data, count, per):
    n = count * per
    v = struct.unpack("<%di%df" % (n, n), bytes(data))
    return [list(v[i * per:i * per + per]) for i in range(count)], [list(v[n + i * per:n + i * per + per]) for i in range(count)]


def test_flat_weights_layout():
    w = [NoeVertWeight([0, 1], [0.25, 0.75]), NoeVertWeight([2], [1.0])]
    data = rapi.getFlatWeights(w, 0)  # 0: the most weights any vertex has
    assert type(data) is bytearray and len(data) == 2 * 2 * 8
    assert flat(data, 2, 2) == ([[0, 1], [2, 0]], [[0.25, 0.75], [1.0, 0.0]])
    assert flat(rapi.getFlatWeights(w, 3), 2, 3) == ([[0, 1, 0], [2, 0, 0]], [[0.25, 0.75, 0], [1, 0, 0]])


def test_flat_weights_keep_the_heaviest():
    # more weights than slots: the heaviest are kept and shifted evenly to sum to 1, but
    # NoesisPython writes its output over the input pairs past maxWeights before reading
    # them, so those are compared as copies of the first pairs: (1, 0.75) has become
    # (0, 0.25) here, and (2, 0.3) (0, 0.5) below
    idx, val = flat(rapi.getFlatWeights([NoeVertWeight([0, 1], [0.25, 0.75])], 1), 1, 1)
    assert (idx, val) == ([[0]], [[1.0]])
    w = [NoeVertWeight([0, 1, 2], [0.5, 0.2, 0.3])]
    assert flat(rapi.getFlatWeights(w, 2), 1, 2) == ([[0, 0]], [[0.5, 0.5]])


def test_flat_weights_errors():
    with pytest.raises(RuntimeError, match="^Did not pass list.$"):
        rapi.getFlatWeights(5, 1)
    with pytest.raises(RuntimeError, match="^No valid weights in list.$"):
        rapi.getFlatWeights([NoeVertWeight([], [])], 0)
