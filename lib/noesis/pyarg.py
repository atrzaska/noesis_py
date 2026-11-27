"""Argument conversion as NoesisPython.dll's PyArg_ParseTuple formats do it, so the noesis/rapi
functions accept and reject the same values as the native module (TypeError for a float where
an int is expected, OverflowError for out-of-range signed ints, masking for unsigned ones), and
helpers for the C types the engine computes with (32-bit float, C int)."""
import math
import operator
import struct

_F32 = struct.Struct('<f')
_U32 = struct.Struct('<I')

INT_MIN, INT_MAX = -2 ** 31, 2 ** 31 - 1


def index(value):
    """An integer argument: floats and other non-integers raise TypeError."""
    if isinstance(value, float):
        raise TypeError("'float' object cannot be interpreted as an integer")
    return operator.index(value)


def signed(value, bits=32):
    """PyArg "b"/"h"/"i"/"L": a signed C integer, OverflowError when out of range."""
    v = index(value)
    low, high = -(1 << (bits - 1)), (1 << (bits - 1)) - 1
    if v < low:
        raise OverflowError("signed integer is less than minimum")
    if v > high:
        raise OverflowError("signed integer is greater than maximum")
    return v


def cint(value):
    return signed(value, 32)


def masked(value, bits):
    """PyArg "B"/"H"/"I"/"K": any int, masked to the width without overflow checking."""
    return index(value) & ((1 << bits) - 1)


def double(value):
    """PyArg "d"/"f": a number (ints accepted, strings rejected)."""
    if isinstance(value, (str, bytes, bytearray)):
        raise TypeError("must be real number, not %s" % type(value).__name__)
    return float(value)


def f32(value):
    """A value rounded to a 32-bit float (C's (float)double: out of range becomes inf)."""
    value = float(value)
    try:
        return _F32.unpack(_F32.pack(value))[0]
    except OverflowError:
        return math.copysign(math.inf, value)


def f32bits(value):
    """The IEEE bits of a value as a 32-bit float."""
    return _U32.unpack(_F32.pack(f32(value)))[0]


def bitsf32(bits):
    return _F32.unpack(_U32.pack(bits & 0xffffffff))[0]


def toCInt(value):
    """A Python int wrapped to a C int, as returned by functions that return a C int."""
    value &= 0xffffffff
    return value - (1 << 32) if value & 0x80000000 else value
