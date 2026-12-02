"""Geometry helpers: decodePSPVert and decodeNormals32/decodeTangents32 (ported from
openoesis' tests/test_model_helpers.py; createTriStrip is in test_tristrip.py)."""
import struct

import numpy as np
import pytest

import inc_noesis
import rapi


# --- decodePSPVert ---

def test_psp_vert_floats():
    # uv float (3), color 8888 (7), normal float (3), position float (3)
    v = rapi.decodePSPVert(3 | 7 << 2 | 3 << 5 | 3 << 7)
    assert type(v) is inc_noesis.NoePSPVert
    assert (v.uvType, v.uvOfs, v.colorType, v.colorOfs) == (3, 0, 7, 8)
    assert (v.normalType, v.normalOfs, v.posType, v.posOfs) == (3, 12, 3, 24)
    assert (v.weightType, v.numWeights, v.numMorphs, v.vertexSize) == (0, 0, 1, 36)


def test_psp_vert_alignment_and_morphs():
    # 3 ubyte weights, ubyte uv, short position, 16-bit index, 2 morph targets
    v = rapi.decodePSPVert(1 | 2 << 7 | 1 << 9 | 2 << 11 | 2 << 14 | 1 << 18)
    assert (v.weightType, v.numWeights, v.indexType) == (1, 3, 2)
    assert (v.uvType, v.uvOfs) == (1, 3)
    assert (v.posType, v.posOfs) == (2, 6)  # aligned to 2
    assert v.numMorphs == 2
    assert v.vertexSize == 24  # 12 per morph target
    # 565 color, a byte normal, and the float position aligned to 4
    v = rapi.decodePSPVert(4 << 2 | 1 << 5 | 3 << 7)
    assert (v.colorOfs, v.normalOfs, v.posOfs, v.vertexSize) == (0, 2, 8, 20)


# --- decodeNormals32 / decodeTangents32 ---

def floats(data):
    return list(struct.unpack("<%df" % (len(data) // 4), bytes(data)))


def test_decode_normals_signed():
    data = struct.pack("<2I", 511, 513 | 511 << 10)  # 10-bit signed: 511 = 1, 513 = -511 = -1
    out = rapi.decodeNormals32(data, 4, -10, -10, -10, inc_noesis.NOE_LITTLEENDIAN)
    assert type(out) is bytearray
    s = float(np.float32(1) / np.sqrt(np.float32(2)))
    assert floats(out) == pytest.approx([1, 0, 0, -s, s, 0], abs=1e-7)


def test_decode_normals_unsigned_and_stride():
    # unsigned components map to -1..1; 8-byte stride, big endian
    data = struct.pack(">II", 1023 << 20, 0xDEADBEEF)
    out = rapi.decodeNormals32(data, 8, 10, 10, 10, inc_noesis.NOE_BIGENDIAN)
    v = np.array([-1, -1, 1], np.float32)
    assert floats(out) == pytest.approx(list(v / np.sqrt(np.float32(3))), abs=1e-7)


def test_decode_tangents():
    data = struct.pack("<I", 1023 | 1023 << 10 | 0 << 20 | 3 << 30)
    out = floats(rapi.decodeTangents32(data, 4, 10, 10, 10, 2, inc_noesis.NOE_LITTLEENDIAN))
    s = float(np.float32(1) / np.sqrt(np.float32(3)))
    # xyz normalized, w mapped on its own
    assert out == pytest.approx([s, s, -s, 1], abs=1e-7)
    data = struct.pack("<I", 2 << 30)  # signed 2-bit w: -2 / 1
    assert floats(rapi.decodeTangents32(data, 4, -10, -10, -10, -2, 0))[3] == -2


def test_decode_packed_errors():
    with pytest.raises(RuntimeError, match="^xbits\\+ybits\\+zbits should not be > 32$"):
        rapi.decodeNormals32(b"\0" * 4, 4, 11, 11, 11, 0)
    with pytest.raises(RuntimeError, match="^xbits\\+ybits\\+zbits\\+wbits should not be > 32$"):
        rapi.decodeTangents32(b"\0" * 4, 4, 10, 10, 10, -3, 0)


