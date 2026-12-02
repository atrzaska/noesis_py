"""rapi.dataToIntList / dataToFloatList, ported from openoesis' tests/test_data.py."""
import struct

import pytest

import noesis
import rapi
from inc_noesis import NOE_BIGENDIAN, NOE_LITTLEENDIAN


def test_data_to_int_list_types():
    raw = bytes([255, 1, 128])
    out = rapi.dataToIntList(raw, 3, noesis.RPGEODATA_BYTE, NOE_LITTLEENDIAN)
    assert type(out) is list and out == [-1, 1, -128]
    assert rapi.dataToIntList(raw, 3, noesis.RPGEODATA_UBYTE, 0) == [255, 1, 128]
    assert rapi.dataToIntList(struct.pack("<hH", -2, 65535), 1, noesis.RPGEODATA_SHORT, 0) == [-2]
    assert rapi.dataToIntList(struct.pack("<H", 65535), 1, noesis.RPGEODATA_USHORT, 0) == [65535]
    assert rapi.dataToIntList(struct.pack(">i", -5), 1, noesis.RPGEODATA_INT, NOE_BIGENDIAN) == [-5]
    assert rapi.dataToIntList(struct.pack(">H", 0x1234), 1, noesis.RPGEODATA_USHORT, 1) == [0x1234]
    # a uint above 2^31 comes back as a C int
    assert rapi.dataToIntList(struct.pack("<I", 0xFFFFFFFF), 1, noesis.RPGEODATA_UINT, 0) == [-1]
    # floats are truncated to ints
    assert rapi.dataToIntList(struct.pack("<ff", 2.7, -2.7), 2, noesis.RPGEODATA_FLOAT, 0) == [2, -2]


def test_data_to_float_list():
    out = rapi.dataToFloatList(struct.pack("<2f", 1.5, -0.25), 2, noesis.RPGEODATA_FLOAT, 0)
    assert type(out) is list and out == [1.5, -0.25]
    assert rapi.dataToFloatList(struct.pack(">f", 1.5), 1, noesis.RPGEODATA_FLOAT, 1) == [1.5]
    assert rapi.dataToFloatList(struct.pack("<e", 0.5), 1, noesis.RPGEODATA_HALFFLOAT, 0) == [0.5]
    assert rapi.dataToFloatList(struct.pack("<d", 0.1), 1, noesis.RPGEODATA_DOUBLE, 0) == [pytest.approx(0.1)]
    # integer types are converted as is
    assert rapi.dataToFloatList(bytes([255, 0, 128]), 3, noesis.RPGEODATA_UBYTE, 0) == [255.0, 0.0, 128.0]
    assert rapi.dataToFloatList(struct.pack("<2h", 32767, -32768), 2, noesis.RPGEODATA_SHORT, 0) == [32767.0, -32768.0]


def test_data_to_float_list_scale_and_bias():
    # unsigned values are normalized and mapped to -1..1, signed ones normalized
    out = rapi.dataToFloatList(bytes([255, 0]), 2, noesis.RPGEODATA_UBYTE, 0, 1)
    assert out == [1.0, -1.0]
    out = rapi.dataToFloatList(struct.pack("<H", 65535), 1, noesis.RPGEODATA_USHORT, 0, 1)
    assert out == [1.0]
    out = rapi.dataToFloatList(struct.pack("<h", 32767), 1, noesis.RPGEODATA_SHORT, 0, 1)
    assert out == [1.0]
    # floats are untouched
    assert rapi.dataToFloatList(struct.pack("<f", 3.0), 1, noesis.RPGEODATA_FLOAT, 0, 1) == [3.0]


def test_data_to_list_errors():
    with pytest.raises(RuntimeError, match="Bad data type."):
        rapi.dataToIntList(bytes(4), 1, 99, 0)
    with pytest.raises(RuntimeError, match="Provided data is not large enough"):
        rapi.dataToIntList(bytes(4), 3, noesis.RPGEODATA_SHORT, 0)
    with pytest.raises(RuntimeError, match="Provided data is not large enough"):
        rapi.dataToFloatList(bytes(4), 2, noesis.RPGEODATA_FLOAT, 0)
    assert rapi.dataToIntList(bytes(4), 0, noesis.RPGEODATA_INT, 0) == []
def test_scale_and_bias_packed_floats():
    src = struct.pack("<3f", 1.0, -2.0, 0.5)
    out = rapi.scaleAndBiasPackedFloats(src, 2.0, 1.0)
    assert type(out) is bytearray
    assert struct.unpack("<3f", out) == (3.0, -3.0, 2.0)
    # optional clamping
    out = rapi.scaleAndBiasPackedFloats(src, 2.0, 1.0, -1.0, 2.5)
    assert struct.unpack("<3f", out) == (2.5, -1.0, 2.0)
    # NaN goes to the minimum
    out = rapi.scaleAndBiasPackedFloats(struct.pack("<f", float("nan")), 1.0, 0.0, -4.0, 4.0)
    assert struct.unpack("<f", out) == (-4.0,)
    with pytest.raises(RuntimeError, match="Bad buffer or buffer size."):
        rapi.scaleAndBiasPackedFloats(bytes(6), 1.0, 0.0)
    with pytest.raises(RuntimeError, match="Bad buffer or buffer size."):
        rapi.scaleAndBiasPackedFloats(b"", 1.0, 0.0)
