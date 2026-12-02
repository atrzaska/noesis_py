"""rapi's math helpers (ported from openoesis' data.rs): rapi.swapEndianArray is the same
function as noesis.swapEndianArray; the Beckmann/Blinn-Phong conversions compute in double
and return through a C float, like Noesis_BeckmannToBlinnPhong/BlinnPhongToBeckmann;
scaleAndBiasPackedFloats and tangentMatricesToTan4 (rpgConvertTangentsEx) in 32-bit float
with the engine's operation order."""
import math
import sys

import numpy as np

from noesis import pyarg
from noesis.mathops import swapEndianArray  # noqa: F401 (re-exported by rapi)


def beckmannToBlinnPhong(alpha):
    """2 / m^2 - 2"""
    m = pyarg.f32(pyarg.double(alpha))
    try:
        return pyarg.f32(2.0 / (m * m) - 2.0)
    except ZeroDivisionError:
        return math.inf


def blinnPhongToBeckmann(exponent):
    """sqrt(2 / (|n| + 2)), one minus that for negative (or NaN) exponents."""
    n = pyarg.f32(pyarg.double(exponent))
    m = math.sqrt(2.0 / (abs(n) + 2.0)) if abs(n) + 2.0 > 0 else math.nan
    return pyarg.f32(m if n >= 0.0 else 1.0 - m)


F32 = np.float32
_F32MAX = float(np.finfo(np.float32).max)


def _buffer(data):
    """The bytes of a buffer-interface object as a uint8 array, or None."""
    if data is None or isinstance(data, str):
        return None
    try:
        return np.frombuffer(memoryview(data).cast("B"), dtype=np.uint8)
    except (TypeError, ValueError):
        return None


def scaleAndBiasPackedFloats(data, scale, bias, min=-_F32MAX, max=_F32MAX):
    """scale * v + bias for each little-endian float, clamped to [min, max] (NaN to min)."""
    scale, bias, lo, hi = (F32(pyarg.f32(pyarg.double(v))) for v in (scale, bias, min, max))
    src = _buffer(data)
    # the wrapper sets "Invalid bytes/array type specified." for a non-buffer, then
    # overwrites it with the size error
    if src is None or not len(src) or len(src) % 4:
        raise RuntimeError("Bad buffer or buffer size.")
    with np.errstate(over="ignore", invalid="ignore"):
        v = scale * src.view("<f4") + bias
    v = np.where(lo <= v, v, lo)
    v = np.where(hi < v, hi, v)
    return bytearray(v.astype("<f4").tobytes())


def _tangentVectors(raw, count, type, stride, flags):
    """rpgDataToFloat of 3 elements of `type` at vertex i * stride for each vertex (bytes
    outside the buffer read as zero, a bad type gives zeros), big-endian with flags & 1, mapped
    from [0, 1] to [-1, 1] with flags & 4."""
    ctx = sys.modules["rapi.Context"]  # (rapi.Context is the class)
    if isinstance(type, bool) or type not in ctx.DATA_TYPES:
        return np.zeros((count, 3), dtype=F32)
    dtype = ctx.dtypeOf(type, flags & 1 != 0)
    size = dtype.itemsize * 3
    at = (np.arange(count, dtype=np.int64) * stride + 2 ** 31) % 2 ** 32 - 2 ** 31  # i32 wrapping
    idx = at[:, None] + np.arange(size, dtype=np.int64)
    inside = (idx >= 0) & (idx < len(raw))
    bytes_ = np.where(inside, raw[np.clip(idx, 0, max(len(raw) - 1, 0))], 0).astype(np.uint8)
    values = np.ascontiguousarray(bytes_).view(dtype).reshape(count, 3)
    with np.errstate(over="ignore", invalid="ignore"):
        v = ctx.toFloat(values, type)
        if flags & 4:
            v = v * F32(2.0) - F32(1.0)
    return v


def tangentMatricesToTan4(count, nrm, nrmType, nrmStride, tan, tanType, tanStride, bitan,
                          bitanType, bitanStride, flags=0):
    """rpgConvertTangentsEx: per vertex the tangent with w = 1 when dot(cross(normal, tangent),
    bitangent) >= 0, else -1 (cross(tangent, normal) with flag 8; flag 2 byte-swaps the
    output floats)."""
    count, nrmType, nrmStride, tanType, tanStride, bitanType, bitanStride, flags = (
        pyarg.cint(v) for v in (count, nrmType, nrmStride, tanType, tanStride, bitanType,
                                bitanStride, flags))
    if count < 1:
        raise RuntimeError("Bad vertex count")
    n, t, b = (_buffer(x) for x in (nrm, tan, bitan))
    if any(x is None or not len(x) for x in (n, t, b)):
        raise RuntimeError("Failed to acquire buffer bytes")

    def fits(stride, length):
        # the wrapper only checks where the last vertex starts (int arithmetic)
        last = ((count - 1) * stride + 2 ** 31) % 2 ** 32 - 2 ** 31
        return last < length

    if not (fits(nrmStride, len(n)) and fits(tanStride, len(t)) and fits(bitanStride, len(b))):
        raise RuntimeError("Not enough bytes in one or more of the provided buffers")
    nv = _tangentVectors(n, count, nrmType, nrmStride, flags)
    tv = _tangentVectors(t, count, tanType, tanStride, flags)
    bv = _tangentVectors(b, count, bitanType, bitanStride, flags)
    a, c = (nv, tv) if flags & 8 == 0 else (tv, nv)
    with np.errstate(over="ignore", invalid="ignore"):
        cross0 = c[:, 2] * a[:, 1] - a[:, 2] * c[:, 1]
        cross1 = a[:, 2] * c[:, 0] - a[:, 0] * c[:, 2]
        cross2 = a[:, 0] * c[:, 1] - c[:, 0] * a[:, 1]
        dot = cross1 * bv[:, 1] + cross0 * bv[:, 0] + cross2 * bv[:, 2]
    out = np.empty((count, 4), dtype=F32)
    out[:, :3] = tv
    out[:, 3] = np.where(F32(0.0) <= dot, F32(1.0), F32(-1.0))
    return bytearray(out.astype(">f4" if flags & 2 else "<f4").tobytes())
