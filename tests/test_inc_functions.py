"""inc_noesis module-level helpers (noeCalculateLocalBoneTransforms, noePadByteString, ...)."""
import functools
import struct

import pytest

import inc_noesis
import noesis
from inc_noesis import (NoeBitStream, NoeBone, NoeMat43, NoeQuat, NoeUnpacker, NoeVec3, noeAsciiFromBytes,
                        noeCalculateLocalBoneTransforms, noeCFloatRepr, noeCheckGeneric, noeCmpToKey,
                        noeDefaultCertPath, noeListBytes, noePadByteString, noePaddedByteArray, noeParseToZero,
                        noeProcessImage, noeSafeGet, noeStrFromBytes, noeStringizeObjects, noeSuper,
                        noeTupleToList)


def test_struct_aliases():
    assert inc_noesis.noeUnpack is struct.unpack
    assert inc_noesis.noeUnpackFrom is struct.unpack_from
    assert inc_noesis.noePack is struct.pack


def close(a, b, tol=1e-5):
    return all(abs(x - y) <= tol for ra, rb in zip(a, b) for x, y in zip(ra, rb))


def test_local_bone_transforms():
    root = NoeMat43().rotate(90.0, (0, 0, 1)).translate((1, 2, 3))
    child = NoeMat43().translate((4, 5, 6))
    bones = [NoeBone(0, "root", root), NoeBone(1, "child", child, None, 0)]
    local = noeCalculateLocalBoneTransforms(bones)
    assert type(local) is list and len(local) == 2
    assert local[0] is root  # no parent: the matrix itself
    assert close(local[1], root.inverse() * child)
    assert close(root * local[1], child)


def test_local_bone_transforms_parent_index_is_list_position():
    a, b = NoeMat43().translate((1, 0, 0)), NoeMat43().translate((3, 0, 0))
    bones = [NoeBone(5, "a", a), NoeBone(9, "b", b, "a", 0)]
    local = noeCalculateLocalBoneTransforms(bones)
    assert close(local[1], NoeMat43().translate((2, 0, 0)))
    assert noeCalculateLocalBoneTransforms([]) == []


def test_pad_byte_string():
    r = noePadByteString("abc", 6)
    assert type(r) is bytearray and r == b"abc\0\0\0"
    assert noePadByteString("", 1) == b"\0"
    with pytest.raises(RuntimeError, match="^Provided string exceeds max length$"):
        noePadByteString("abc", 3)  # no room for the terminator
    with pytest.raises(UnicodeEncodeError):
        noePadByteString("é", 4)


def test_super():
    bs = NoeBitStream(b"\x01\x00")
    sup = noeSuper(bs)
    assert sup.read.__func__ is NoeUnpacker.read


def test_list_bytes():
    r = noeListBytes([NoeVec3((1.0, 2.0, 3.0)), NoeQuat()])
    assert type(r) is bytes and r == struct.pack("<7f", 1.0, 2.0, 3.0, 0.0, 0.0, 0.0, 1.0)
    assert noeListBytes([]) == b""


def test_tuple_to_list():
    assert noeTupleToList((1, (2, 3))) == [1, (2, 3)]
    assert noeTupleToList(()) == []


def test_str_from_bytes():
    assert noeStrFromBytes(b"name\0\0\0") == "name"
    assert noeStrFromBytes(bytearray(b"ab\0c\0")) == "ab\0c"  # only trailing NULs are stripped
    assert noeStrFromBytes("hé\0".encode("utf-8"), "utf-8") == "hé"
    with pytest.raises(UnicodeDecodeError):
        noeStrFromBytes(b"\xff")


def test_ascii_from_bytes():
    assert noeAsciiFromBytes(b"a\xffb\x80\0\0") == "a-b-"
    assert noeAsciiFromBytes(b"plain") == "plain"


def test_parse_to_zero():
    r = noeParseToZero(b"abc\0def")
    assert type(r) is bytearray and r == b"abc"
    assert noeParseToZero(b"abc") == b"abc"
    assert noeParseToZero(b"\0abc") == b""


def test_padded_byte_array():
    assert noePaddedByteArray(bytearray(b"abc"), 4) == b"abc\0"
    data = bytearray(b"abcd")
    assert noePaddedByteArray(data, 4) is data
    r = noePaddedByteArray(b"abcde", 8)
    assert type(r) is bytes and r == b"abcde\0\0\0"
    assert noePaddedByteArray(b"", 16) == b""


def test_safe_get():
    class Obj:
        a = 1
    assert noeSafeGet(Obj(), "a") == 1
    assert noeSafeGet(Obj(), "b") is None
    assert noeSafeGet(Obj(), "b", 5) == 5


def test_c_float_repr():
    assert noeCFloatRepr([1.0, 2.5]) == "{ 1.0f, 2.5f }"
    assert noeCFloatRepr(NoeVec3((0.0, -1.0, 3.0))) == "{ 0.0f, -1.0f, 3.0f }"
    assert noeCFloatRepr([]) == "{  }"


def test_stringize_objects():
    assert noeStringizeObjects("a", 1, 2.5, None) == "a 1 2.5 None"
    assert noeStringizeObjects() == ""


def test_cmp_to_key():
    key = noeCmpToKey(lambda a, b: (a > b) - (a < b))
    assert sorted([3, 1, 2], key=key) == [1, 2, 3]
    rev = noeCmpToKey(lambda a, b: b - a)
    assert sorted([3, 1, 2], key=rev) == [3, 2, 1]
    a, b = key(1), key(2)
    assert a < b and b > a and a <= b and b >= a and a != b and not (a == b)
    assert key(1) == key(1) and key(1) <= key(1) and key(1) >= key(1)
    assert sorted([3, 1, 2], key=functools.cmp_to_key(lambda a, b: a - b)) == sorted([3, 1, 2], key=key)


def test_default_cert_path():
    path = noeDefaultCertPath()
    assert path == noesis.getScenesPath() + "defaultcert.pem"


def test_check_generic():
    assert noeCheckGeneric(b"") == 1
    assert noeCheckGeneric(None) == 1


# --- noeProcessImage ---

def double_bytes(data, w, h, extra=b""):
    return bytes(b for b in data for _ in (0, 1)) + extra


def test_process_image_sorts_mips_and_rebuilds_info():
    # 2 faces, 2 mips: a 2x1 mip (2 bytes) stored after a 1x1 mip (1 byte)
    data = b"cAB" + b"dEF"
    info = [2, 2, 3, [(1, 1, 0, 1), (2, 1, 1, 2)]]
    calls = []

    def fn(mip, w, h, tag):
        calls.append((bytes(mip), w, h, tag))
        return double_bytes(mip, w, h)

    out = noeProcessImage(data, info, fn, "x")
    # mips are processed largest first, per face
    assert calls == [(b"AB", 2, 1, "x"), (b"c", 1, 1, "x"), (b"EF", 2, 1, "x"), (b"d", 1, 1, "x")]
    assert type(out) is bytearray and out == b"AABBcc" + b"EEFFdd"
    assert info == [2, 2, 6, [(2, 1, 0, 4), (1, 1, 4, 2)]]


def test_process_image_defaults(capsys):
    info = [0, 0, 1, [(1, 1, 0, 1)]]
    out = noeProcessImage(b"a", info, double_bytes)
    assert out == b"aa"
    assert info == [1, 1, 2, [(1, 1, 0, 2)]]
    printed = capsys.readouterr().out
    assert "assuming at least 1 face" in printed and "assuming at least 1 mip" in printed


def test_process_image_not_enough_mip_info(capsys):
    info = [1, 2, 1, [(1, 1, 0, 1)]]
    data = b"a"
    assert noeProcessImage(data, info, double_bytes) is data
    assert info == [1, 2, 1, [(1, 1, 0, 1)]]
    assert "Not enough mipInfo" in capsys.readouterr().out
