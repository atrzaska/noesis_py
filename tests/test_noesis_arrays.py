"""noesis.deinterleaveBytes, interleaveUniformBytes and swapEndianArray (noesis.*.c decompiles)."""
import pytest

import noesis
import rapi


def test_deinterleave_bytes():
    r = noesis.deinterleaveBytes(b"abcdefgh", 1, 2, 4)
    assert type(r) is bytearray and r == b"bcfg"
    assert noesis.deinterleaveBytes(bytearray(b"abcdefghi"), 0, 1, 3) == b"adg"
    assert noesis.deinterleaveBytes(b"abcdefgh", 6, 2, 2) == b"gh"
    # elements that do not fit completely are left out
    assert noesis.deinterleaveBytes(b"abcdefg", 0, 2, 3) == b"abde"
    assert noesis.deinterleaveBytes(b"abc", 3, 1, 1) == b""


def test_deinterleave_bytes_errors():
    with pytest.raises(RuntimeError, match=r"^Buffer not large enough to house a single element\.$"):
        noesis.deinterleaveBytes(b"abc", 0, 4, 4)
    with pytest.raises(RuntimeError, match=r"^Buffer not large enough to house a single element\.$"):
        noesis.deinterleaveBytes(b"abc", 0, 1, 4)
    with pytest.raises(RuntimeError, match=r"^Size of element cannot be larger than stride between elements\.$"):
        noesis.deinterleaveBytes(b"abcd", 0, 2, 1)


@pytest.mark.parametrize("bad", ["abc", [1, 2, 3], None])
def test_deinterleave_bytes_needs_bytes(bad):
    # "Invalid bytes/array type specified." is set first, then overwritten
    with pytest.raises(RuntimeError, match=r"^Buffer object not a bytearray\.$"):
        noesis.deinterleaveBytes(bad, 0, 1, 1)


def test_interleave_uniform_bytes():
    # flat arrays of `count` elements each are interleaved element by element
    r = noesis.interleaveUniformBytes(b"abcdef", 1, 2)
    assert type(r) is bytearray and r == b"acebdf"
    assert noesis.interleaveUniformBytes(bytearray(b"aabbccdd"), 2, 2) == b"aaccbbdd"
    assert noesis.interleaveUniformBytes(b"aabbcc", 2, 3) == b"aabbcc"
    # a trailing partial slice is dropped
    assert noesis.interleaveUniformBytes(b"abcdefg", 1, 2) == b"acebdf"


def test_interleave_round_trip():
    data = bytes(range(24))
    inter = noesis.interleaveUniformBytes(data, 2, 3)  # 4 arrays of 3 shorts
    for i in range(4):
        assert noesis.deinterleaveBytes(inter, i * 2, 2, 8) == data[i * 6:(i + 1) * 6]


def test_interleave_uniform_bytes_errors():
    with pytest.raises(RuntimeError, match=r"^Buffer not large enough for a single slice of data\.$"):
        noesis.interleaveUniformBytes(b"abc", 2, 2)
    with pytest.raises(RuntimeError, match=r"^Buffer object not a bytearray\.$"):
        noesis.interleaveUniformBytes("abc", 1, 1)


def test_swap_endian_array():
    r = noesis.swapEndianArray(b"\x01\x02\x03\x04", 2)
    assert type(r) is bytearray and r == b"\x02\x01\x04\x03"
    assert noesis.swapEndianArray(bytearray(b"\x01\x02\x03\x04\x05\x06\x07\x08"), 4) == b"\x04\x03\x02\x01\x08\x07\x06\x05"
    # offset, then a stride (at least the swap count) between elements
    assert noesis.swapEndianArray(b"\x01\x02\x03\x04\x05\x06", 2, 2) == b"\x01\x02\x04\x03\x06\x05"
    assert noesis.swapEndianArray(b"\x01\x02\x03\x04\x05\x06\x07\x08", 2, 0, 4) == b"\x02\x01\x03\x04\x06\x05\x07\x08"
    assert noesis.swapEndianArray(b"\x01\x02\x03\x04", 2, 0, 1) == b"\x02\x01\x04\x03"
    # bytes past the last whole element are copied unchanged
    assert noesis.swapEndianArray(b"abcde", 2) == b"badce"
    assert noesis.swapEndianArray(b"abcde", 0) == b"abcde"


def test_swap_endian_array_returns_a_copy():
    src = bytearray(b"\x01\x02")
    r = noesis.swapEndianArray(src, 2)
    assert r == b"\x02\x01" and src == b"\x01\x02"


def test_rapi_swap_endian_array_is_the_same_function():
    assert rapi.swapEndianArray(b"\x01\x02\x03\x04", 2) == b"\x02\x01\x04\x03"
    assert rapi.swapEndianArray(b"\x01\x02\x03\x04\x05\x06", 2, 2) == b"\x01\x02\x04\x03\x06\x05"
    with pytest.raises(RuntimeError, match=r"^Bad params\.$"):
        rapi.swapEndianArray(b"", 2)


@pytest.mark.parametrize("args", [
    (b"", 2), (b"ab", -1), (b"ab", 2, -1), (b"ab", 2, 0, -1),
    ("abc", 2), ([1, 2], 2), (None, 2),  # non-buffers: "Invalid bytes/array type specified." is overwritten
])
def test_swap_endian_array_bad_params(args):
    with pytest.raises(RuntimeError, match=r"^Bad params\.$"):
        noesis.swapEndianArray(*args)
