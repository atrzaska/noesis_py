"""Noesis' bit stream (RichBitStream): the handles noesis.allocType returns and the noesis.bs*
functions behind NoeBitStream.

A byte buffer read and written at bit granularity. Byte-sized reads and writes at a
byte-aligned position copy bytes directly; otherwise they go through the bit reader. Bits are
taken LSB-first within each byte and accumulated in ascending order by default;
BITSTREAMFL_DESCENDINGBITS takes them MSB-first and accumulates in descending order.

Typed reads/writes use BITSTREAMFL_USERFLAG1 as the endian flag (noesis.bsSetEndian);
bsReadInt/bsReadFloat (and the writes) additionally honour BITSTREAMFL_BIGENDIAN, like the
engine's Stream_ReadInt/ReadFloat. Reads past the end return zeros and leave the position.
Argument formats and error messages follow NoesisPython.dll.
"""
import struct

from noesis import pyarg

FL_BIGENDIAN = 1 << 16
FL_DESCENDINGBITS = 1 << 17
FL_PY_BIGENDIAN = 1 << 24  # BITSTREAMFL_USERFLAG1

NOE_BIGENDIAN = 1
NOE_LITTLEENDIAN = 0


def _structs(code):
    return struct.Struct('<' + code), struct.Struct('>' + code)


_BYTE = _structs('b')
_UBYTE = _structs('B')
_BOOL = _structs('?')
_SHORT = _structs('h')
_USHORT = _structs('H')
_INT = _structs('i')
_UINT = _structs('I')
_INT64 = _structs('q')
_UINT64 = _structs('Q')
_FLOAT = _structs('f')
_DOUBLE = _structs('d')


class dangle:
    """A bit stream handle (Noesis calls these "dangle" objects)."""
    __slots__ = ('data', 'writable', 'pos', 'size', 'flags', 'name')

    def __init__(self, name, data, writable):
        self.name = name
        self.data = data  # memoryview (read streams) or bytearray (write streams)
        self.writable = writable
        self.pos = 0  # in bits
        self.size = 0 if writable else len(data)
        self.flags = 0

    def __repr__(self):
        return '<noesis.dangle %s>' % self.name

    # --- bits ---

    def bitAt(self, pos):
        byte = self.data[pos >> 3]
        if self.flags & FL_DESCENDINGBITS:
            return (byte >> (7 - (pos & 7))) & 1
        return (byte >> (pos & 7)) & 1

    def available(self, bits):
        return self.pos + bits <= min(self.size, len(self.data)) * 8

    def readBits(self, bits):
        """Up to 32 bits, or None (position unchanged) when the stream runs out."""
        if not self.available(bits):
            return None
        pos = self.pos
        value = 0
        if self.flags & FL_DESCENDINGBITS:
            for i in range(bits):
                value = (value << 1) | self.bitAt(pos + i)
        else:
            for i in range(bits):
                value |= self.bitAt(pos + i) << i
        self.pos = pos + bits
        return value

    def readRevBits(self, bits):
        """Stream_ReadRevBits: ceil(bits/8) bytes assembled big-endian, the low `bits` bits
        kept, then the position steps back so that only `bits` bits are consumed. Bytes past
        the end read as 0."""
        count = (bits + 7) // 8
        value = 0
        for i in range(count):
            byte = self.readBits(8) or 0
            value |= byte << ((count - 1 - i) * 8)
        self.pos = max(0, self.pos - (count * 8 - bits))
        return value & ((1 << bits) - 1)

    def readBytes(self, n):
        """n bytes; zeros (and the position unchanged) when not enough data is left."""
        pos = self.pos
        if pos + n * 8 > min(self.size, len(self.data)) * 8:
            return bytes(n)
        if pos & 7 == 0:
            at = pos >> 3
            self.pos = pos + n * 8
            return bytes(self.data[at:at + n])
        return bytes(self.readBits(8) for _ in range(n))

    def unpack(self, structs, n):
        pos = self.pos
        s = structs[1] if self.flags & FL_PY_BIGENDIAN else structs[0]
        if pos & 7 == 0:
            at = pos >> 3
            if at + n <= self.size and at + n <= len(self.data):
                self.pos = pos + n * 8
                return s.unpack_from(self.data, at)[0]
            return s.unpack(bytes(n))[0]
        return s.unpack(self.readBytes(n))[0]

    def readString(self, maxLen, line):
        out = bytearray()
        limit = maxLen if line else maxLen - 1
        while len(out) < limit:
            if not self.available(8):
                break
            b = self.readBytes(1)[0]
            if line:
                out.append(b)
                if b == 10:
                    break
            elif b == 0:
                break
            else:
                out.append(b)
        return bytes(out).decode('utf-8')

    # --- writes ---

    def ensure(self, endBit):
        end = (endBit + 7) >> 3
        if len(self.data) < end:
            self.data.extend(bytes(end - len(self.data)))
        if end > self.size:
            self.size = end

    def writeBits(self, value, bits):
        if not self.writable:
            raise RuntimeError("Tried to write to a read stream.")
        self.ensure(self.pos + bits)
        descending = self.flags & FL_DESCENDINGBITS
        data = self.data
        for i in range(bits):
            bit = (value >> (bits - 1 - i)) & 1 if descending else (value >> i) & 1
            p = self.pos + i
            shift = 7 - (p & 7) if descending else p & 7
            at = p >> 3
            data[at] = (data[at] & ~(1 << shift) & 0xff) | (bit << shift)
        self.pos += bits

    def writeBytes(self, b):
        if not self.writable:
            raise RuntimeError("Tried to write to a read stream.")
        if self.pos & 7 == 0:
            self.ensure(self.pos + len(b) * 8)
            at = self.pos >> 3
            self.data[at:at + len(b)] = b
            self.pos += len(b) * 8
        else:
            for byte in bytes(b):
                self.writeBits(byte, 8)

    def pack(self, structs, value):
        s = structs[1] if self.flags & FL_PY_BIGENDIAN else structs[0]
        self.writeBytes(s.pack(value))


# old name of the class
AllocType = dangle


def _h(h):
    if type(h) is not dangle:
        raise RuntimeError("Bad or no dangle type.")
    return h


def _buffer(obj):
    """The bytes of a buffer-interface object, or None."""
    if obj is None or isinstance(obj, str):
        return None
    try:
        view = memoryview(obj)
    except TypeError:
        return None
    if view.format != 'B' or view.ndim != 1:
        view = view.cast('B')
    return view


def allocType(name, *args):
    kind = str(name).lower()
    if kind == "readstream":
        source = _buffer(args[0]) if args else None
        if source is None:
            raise RuntimeError("Tried to create readStream with no readable buffer interface object.")
        return dangle(name, source, False)
    if kind == "writestream":
        return dangle(name, bytearray(), True)
    raise RuntimeError("noesis.allocType called with unknown type name.")


def allocBytes(size):
    return bytearray(pyarg.index(size))


# --- reads ---

def bsReadBytes(h, size):
    h = _h(h)
    size = pyarg.cint(size)
    if size < 0:
        raise RuntimeError("Bad read size.")
    return h.readBytes(size)


def _readBits(h, bits, reverse):
    h = _h(h)
    bits = pyarg.cint(bits)
    # the original compares the count unsigned, so negative counts fail too
    if bits & 0xffffffff > 32:
        raise RuntimeError("Bad read size. (max 32 bits)")
    if bits <= 0:
        return 0
    value = h.readRevBits(bits) if reverse else (h.readBits(bits) or 0)
    return pyarg.toCInt(value)  # the engine returns a C int


def bsReadBits(h, bits):
    return _readBits(h, bits, False)


def bsReadRevBits(h, bits):
    return _readBits(h, bits, True)


def bsReadBool(h):
    return _h(h).readBytes(1)[0] != 0


def bsReadByte(h):
    return _h(h).unpack(_BYTE, 1)


def bsReadUByte(h):
    return _h(h).unpack(_UBYTE, 1)


def bsReadShort(h):
    return _h(h).unpack(_SHORT, 2)


def bsReadUShort(h):
    return _h(h).unpack(_USHORT, 2)


def bsReadUInt(h):
    return _h(h).unpack(_UINT, 4)


def bsReadInt64(h):
    return _h(h).unpack(_INT64, 8)


def bsReadUInt64(h):
    return _h(h).unpack(_UINT64, 8)


def bsReadDouble(h):
    return _h(h).unpack(_DOUBLE, 8)


# bsReadInt/bsReadFloat go through the engine's Stream_ReadInt/ReadFloat, which also honour
# BITSTREAMFL_BIGENDIAN before the Python-side swap (both flags cancel out)
def bsReadInt(h):
    h = _h(h)
    return h.unpack(_INT if not h.flags & FL_BIGENDIAN else (_INT[1], _INT[0]), 4)


def bsReadFloat(h):
    h = _h(h)
    return h.unpack(_FLOAT if not h.flags & FL_BIGENDIAN else (_FLOAT[1], _FLOAT[0]), 4)


def bsReadUInt24(h):
    b = _h(h).readBytes(3)
    if h.flags & FL_PY_BIGENDIAN:
        return b[0] << 16 | b[1] << 8 | b[2]
    return b[0] | b[1] << 8 | b[2] << 16


def bsReadString(h):
    # PyUnicode_FromString: strict UTF-8
    return _h(h).readString(0x1000, False)


def bsReadLine(h):
    return _h(h).readString(0x3fff, True)


# --- writes ---

def bsWriteBytes(h, data):
    h = _h(h)
    b = _buffer(data)
    if b is None:
        raise RuntimeError("Expected an object with a buffer interface.")
    h.writeBytes(b)


def bsWriteBits(h, value, bits):
    h = _h(h)
    value = pyarg.cint(value)
    bits = pyarg.cint(bits)
    # "Oii", and the count must be 1..32
    if ((bits & 0xffffffff) - 1) & 0xffffffff >= 32:
        raise RuntimeError("Bad bit count. (max 32)")
    h.writeBits(value & 0xffffffff, bits)


def bsWriteBool(h, value):
    _h(h).writeBytes(b'\x01' if pyarg.cint(value) != 0 else b'\x00')


def bsWriteByte(h, value):
    # parses "Oi" (not "Ob") and writes the low byte
    h = _h(h)
    h.pack(_UBYTE, pyarg.cint(value) & 0xff)


def bsWriteUByte(h, value):
    h = _h(h)
    h.pack(_UBYTE, pyarg.masked(value, 8))


def bsWriteShort(h, value):
    h = _h(h)
    h.pack(_SHORT, pyarg.signed(value, 16))


def bsWriteUShort(h, value):
    h = _h(h)
    h.pack(_USHORT, pyarg.masked(value, 16))


def bsWriteInt(h, value):
    h = _h(h)
    h.pack(_INT if not h.flags & FL_BIGENDIAN else (_INT[1], _INT[0]), pyarg.cint(value))


def bsWriteUInt(h, value):
    h = _h(h)
    h.pack(_UINT, pyarg.masked(value, 32))


def bsWriteInt64(h, value):
    h = _h(h)
    h.pack(_INT64, pyarg.signed(value, 64))


def bsWriteUInt64(h, value):
    h = _h(h)
    h.pack(_UINT64, pyarg.masked(value, 64))


def bsWriteFloat(h, value):
    h = _h(h)
    h.pack(_FLOAT if not h.flags & FL_BIGENDIAN else (_FLOAT[1], _FLOAT[0]), pyarg.f32(pyarg.double(value)))


def bsWriteDouble(h, value):
    h = _h(h)
    h.pack(_DOUBLE, pyarg.double(value))


def bsWriteString(h, text, writeTerminator):
    h = _h(h)
    if not isinstance(text, str):
        raise TypeError("argument 2 must be str, not %s" % type(text).__name__)
    h.writeBytes(text.encode('utf-8'))
    if pyarg.cint(writeTerminator) != 0:
        h.writeBytes(b'\0')


# --- position, size, flags ---

def bsGetBuffer(h):
    h = _h(h)
    return bytes(h.data[:min(h.size, len(h.data))])


def bsGetBufferSlice(h, start, end):
    h = _h(h)
    start, end = pyarg.cint(start), pyarg.cint(end)
    size = h.size
    if start < 0 or start > size or end < 0 or end > size or start >= end:
        raise RuntimeError("Slice is out of buffer range.")
    return bytes(h.data[start:end])


def bsGetSize(h):
    return _h(h).size


def bsGetOfs(h):
    return _h(h).pos >> 3


def bsSetOfs(h, offset):
    h = _h(h)
    offset = pyarg.cint(offset)
    if offset > h.size:
        raise RuntimeError("Tried to set offset beyond buffer size. (%d > %d)" % (offset, h.size))
    h.pos = max(offset, 0) << 3


def bsGetBitOfs(h):
    return _h(h).pos & 7


def bsSetBitOfs(h, bits):
    h = _h(h)
    bit = pyarg.cint(bits)
    # as the original: bit offsets past 8 carry into the byte offset
    byte = h.pos >> 3
    if bit > 8:
        carry = ((bit - 9) >> 3) + 1
        bit -= carry * 8
        byte += carry
    h.pos = (max(byte, 0) << 3) + max(bit, 0)


def bsSetEndian(h, bigEndian):
    h = _h(h)
    if pyarg.cint(bigEndian) != 0:
        h.flags |= FL_PY_BIGENDIAN
    else:
        h.flags &= ~FL_PY_BIGENDIAN


def bsGetFlags(h):
    return pyarg.toCInt(_h(h).flags)


def bsSetFlags(h, flags):
    _h(h).flags = pyarg.index(flags) & 0xffffffff


# --- half floats (the engine's conversion: round to nearest even, NaN keeps the sign) ---

def halfToFloat(h):
    sign = (h & 0x8000) << 16
    exp = (h >> 10) & 0x1f
    mant = h & 0x3ff
    if exp == 0:
        if mant == 0:
            bits = sign
        else:  # subnormal: renormalize
            e = 127 - 15 + 1
            while not mant & 0x400:
                mant <<= 1
                e -= 1
            bits = sign | (e << 23) | ((mant & 0x3ff) << 13)
    elif exp == 31:
        bits = sign | 0x7f800000 | (mant << 13)
    else:
        bits = sign | ((exp + 127 - 15) << 23) | (mant << 13)
    return pyarg.bitsf32(bits)


def floatToHalf(f):
    x = pyarg.f32bits(f)
    sign = (x >> 16) & 0x8000
    exp = (x >> 23) & 0xff
    mant = x & 0x7fffff
    if exp == 255:
        return sign | 0x7c00 | (0x200 if mant else 0)
    e = exp - 127 + 15
    if e >= 31:
        return sign | 0x7c00
    if e <= 0:
        if e < -10:
            return sign
        # subnormal half; round to nearest even
        m = mant | 0x800000
        shift = 14 - e
        h = m >> shift
        rest = m & ((1 << shift) - 1)
        half = 1 << (shift - 1)
        if rest > half or (rest == half and h & 1):
            h += 1
        return sign | h
    h = (e << 10) | (mant >> 13)
    rest = mant & 0x1fff
    if rest > 0x1000 or (rest == 0x1000 and h & 1):
        h += 1  # may carry into the exponent, which is the correct rounding
    return sign | h


def getFloat16(value):
    """"H": any int, masked to 16 bits."""
    return halfToFloat(pyarg.masked(value, 16))


def encodeFloat16(value):
    return floatToHalf(pyarg.double(value))
