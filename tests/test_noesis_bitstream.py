"""noesis.allocType / allocBytes and the noesis.bs* functions, called directly.

Argument formats and error messages follow NoesisPython.dll (noesis.bs*.c decompiles): every
bs* function first checks for a "dangle" handle, then parses its PyArg format.
"""
import struct

import pytest

import noesis


def reader(data):
    return noesis.allocType("readStream", data)


def writer():
    return noesis.allocType("writeStream")


# --- allocType / allocBytes ---

def test_alloc_type_names_are_case_insensitive():
    for name in ("readStream", "READSTREAM", "readstream"):
        assert type(noesis.allocType(name, b"x")).__name__ == "dangle"
    for name in ("writeStream", "WriteStream"):
        assert type(noesis.allocType(name)).__name__ == "dangle"


@pytest.mark.parametrize("args, message", [
    (("foo",), "noesis.allocType called with unknown type name."),
    (("readStream", None), "Tried to create readStream with no readable buffer interface object."),
    (("readStream", 5), "Tried to create readStream with no readable buffer interface object."),
    (("readStream", "text"), "Tried to create readStream with no readable buffer interface object."),
])
def test_alloc_type_errors(args, message):
    with pytest.raises(RuntimeError, match="^" + message.replace(".", r"\.") + "$"):
        noesis.allocType(*args)


@pytest.mark.parametrize("source", [b"\x01\x02", bytearray(b"\x01\x02"), memoryview(b"\x01\x02")])
def test_read_stream_accepts_buffer_objects(source):
    h = reader(source)
    assert noesis.bsGetSize(h) == 2
    assert noesis.bsReadUShort(h) == 0x0201


def test_alloc_bytes():
    b = noesis.allocBytes(5)
    assert type(b) is bytearray and b == bytearray(5)
    assert noesis.allocBytes(0) == bytearray()


# --- handle checks ---

BS_FUNCTIONS = {
    "bsReadBytes": (1,), "bsReadBits": (1,), "bsReadRevBits": (1,), "bsReadBool": (),
    "bsReadByte": (), "bsReadUByte": (), "bsReadShort": (), "bsReadUShort": (), "bsReadInt": (),
    "bsReadUInt": (), "bsReadFloat": (), "bsReadDouble": (), "bsReadInt64": (), "bsReadUInt64": (),
    "bsReadUInt24": (), "bsReadString": (), "bsReadLine": (), "bsWriteBytes": (b"x",),
    "bsWriteBits": (1, 1), "bsWriteBool": (1,), "bsWriteByte": (1,), "bsWriteUByte": (1,),
    "bsWriteShort": (1,), "bsWriteUShort": (1,), "bsWriteInt": (1,), "bsWriteUInt": (1,),
    "bsWriteFloat": (1.0,), "bsWriteDouble": (1.0,), "bsWriteInt64": (1,), "bsWriteUInt64": (1,),
    "bsWriteString": ("x", 1), "bsGetBufferSlice": (0, 1), "bsGetBuffer": (), "bsGetSize": (),
    "bsGetOfs": (), "bsSetOfs": (0,), "bsSetEndian": (0,), "bsGetFlags": (), "bsSetFlags": (0,),
    "bsGetBitOfs": (), "bsSetBitOfs": (0,),
}


@pytest.mark.parametrize("name", sorted(BS_FUNCTIONS))
@pytest.mark.parametrize("handle", [None, 5, b"abc", object()])
def test_bad_handle(name, handle):
    with pytest.raises(RuntimeError, match=r"^Bad or no dangle type\.$"):
        getattr(noesis, name)(handle, *BS_FUNCTIONS[name])


# --- typed reads ---

def test_typed_reads_little_endian():
    data = struct.pack("<bBhHiIqQfd", -2, 250, -3, 65000, -4, 4000000000, -5, 2**63 + 1, 1.5, -2.25)
    h = reader(data)
    assert noesis.bsReadByte(h) == -2
    assert noesis.bsReadUByte(h) == 250
    assert noesis.bsReadShort(h) == -3
    assert noesis.bsReadUShort(h) == 65000
    assert noesis.bsReadInt(h) == -4
    assert noesis.bsReadUInt(h) == 4000000000
    assert noesis.bsReadInt64(h) == -5
    assert noesis.bsReadUInt64(h) == 2**63 + 1
    f = noesis.bsReadFloat(h)
    assert type(f) is float and f == 1.5
    d = noesis.bsReadDouble(h)
    assert type(d) is float and d == -2.25
    assert noesis.bsGetOfs(h) == len(data)


def test_typed_reads_big_endian():
    data = struct.pack(">hHiIqQfd", -3, 65000, -4, 4000000000, -5, 2**63 + 1, 1.5, -2.25) + b"\x01\x02\x03"
    h = reader(data)
    noesis.bsSetEndian(h, 1)
    assert noesis.bsReadShort(h) == -3
    assert noesis.bsReadUShort(h) == 65000
    assert noesis.bsReadInt(h) == -4
    assert noesis.bsReadUInt(h) == 4000000000
    assert noesis.bsReadInt64(h) == -5
    assert noesis.bsReadUInt64(h) == 2**63 + 1
    assert noesis.bsReadFloat(h) == 1.5
    assert noesis.bsReadDouble(h) == -2.25
    assert noesis.bsReadUInt24(h) == 0x010203


def test_read_uint24():
    assert noesis.bsReadUInt24(reader(b"\x01\x02\x03")) == 0x030201


def test_read_bool():
    h = reader(b"\x00\x05")
    assert noesis.bsReadBool(h) is False
    assert noesis.bsReadBool(h) is True


def test_read_bytes_returns_bytes():
    h = reader(b"abcdef")
    r = noesis.bsReadBytes(h, 4)
    assert type(r) is bytes and r == b"abcd"
    assert noesis.bsReadBytes(h, 0) == b""
    assert noesis.bsGetOfs(h) == 4


def test_read_bytes_negative_size():
    with pytest.raises(RuntimeError, match=r"^Bad read size\.$"):
        noesis.bsReadBytes(reader(b"ab"), -1)


def test_reads_past_the_end_give_zero():
    h = reader(b"\x01")
    noesis.bsSetOfs(h, 1)
    assert noesis.bsReadByte(h) == 0
    assert noesis.bsReadUInt(h) == 0
    assert noesis.bsReadFloat(h) == 0.0
    assert noesis.bsReadBytes(h, 3) == b"\0\0\0"
    assert noesis.bsReadBits(h, 5) == 0
    assert noesis.bsReadString(h) == ""
    assert noesis.bsReadLine(h) == ""


def test_read_string_and_line():
    h = reader(b"abc\0line one\nrest")
    s = noesis.bsReadString(h)
    assert type(s) is str and s == "abc"
    assert noesis.bsReadLine(h) == "line one\n"
    assert noesis.bsReadLine(h) == "rest"
    assert noesis.bsReadLine(h) == ""


def test_read_string_utf8():
    assert noesis.bsReadString(reader("hé".encode("utf-8") + b"\0")) == "hé"


# --- bits ---

def test_read_bits_lsb_first():
    h = reader(bytes([0b10100101, 0xff]))
    assert noesis.bsReadBits(h, 4) == 0b0101
    assert noesis.bsGetOfs(h) == 0 and noesis.bsGetBitOfs(h) == 4
    assert noesis.bsReadBits(h, 4) == 0b1010
    assert noesis.bsGetOfs(h) == 1 and noesis.bsGetBitOfs(h) == 0


def test_read_bits_descending():
    h = reader(bytes([0b10100101]))
    noesis.bsSetFlags(h, noesis.BITSTREAMFL_DESCENDINGBITS)
    assert noesis.bsReadBits(h, 3) == 0b101
    assert noesis.bsReadBits(h, 5) == 0b00101


def test_read_bits_32_is_a_c_int():
    assert noesis.bsReadBits(reader(b"\xff" * 4), 32) == -1


def test_read_bits_zero():
    h = reader(b"\xff")
    assert noesis.bsReadBits(h, 0) == 0
    assert noesis.bsGetBitOfs(h) == 0


def test_read_rev_bits():
    h = reader(b"\xab\xcd\xef")
    assert noesis.bsReadRevBits(h, 12) == 0xbcd
    assert (noesis.bsGetOfs(h), noesis.bsGetBitOfs(h)) == (1, 4)


def test_write_bits_round_trip():
    for flags in (0, noesis.BITSTREAMFL_DESCENDINGBITS):
        w = writer()
        noesis.bsSetFlags(w, flags)
        noesis.bsWriteBits(w, 5, 3)
        noesis.bsWriteBits(w, 0x1234, 13)
        noesis.bsWriteBits(w, 0x7fffffff, 32)
        assert noesis.bsGetSize(w) == 6
        r = reader(noesis.bsGetBuffer(w))
        noesis.bsSetFlags(r, flags)
        assert noesis.bsReadBits(r, 3) == 5
        assert noesis.bsReadBits(r, 13) == 0x1234
        assert noesis.bsReadBits(r, 32) == 0x7fffffff


def test_write_bits_lsb_first_layout():
    w = writer()
    noesis.bsWriteBits(w, 0b101, 3)
    noesis.bsWriteBits(w, 0b11111, 5)
    assert noesis.bsGetBuffer(w) == bytes([0b11111101])


def test_set_bit_offset_carries_into_bytes():
    h = reader(bytes(8))
    noesis.bsSetBitOfs(h, 3)
    assert (noesis.bsGetOfs(h), noesis.bsGetBitOfs(h)) == (0, 3)
    noesis.bsSetBitOfs(h, 9)
    assert (noesis.bsGetOfs(h), noesis.bsGetBitOfs(h)) == (1, 1)
    noesis.bsSetBitOfs(h, 17)
    assert (noesis.bsGetOfs(h), noesis.bsGetBitOfs(h)) == (3, 1)


def test_set_offset_resets_bit_offset():
    h = reader(bytes(4))
    noesis.bsReadBits(h, 3)
    noesis.bsSetOfs(h, 2)
    assert (noesis.bsGetOfs(h), noesis.bsGetBitOfs(h)) == (2, 0)


def test_set_offset_beyond_size():
    h = reader(bytes(4))
    noesis.bsSetOfs(h, 4)  # == size is allowed
    with pytest.raises(RuntimeError, match=r"^Tried to set offset beyond buffer size\. \(5 > 4\)$"):
        noesis.bsSetOfs(h, 5)
    w = writer()
    with pytest.raises(RuntimeError, match=r"\(1 > 0\)"):
        noesis.bsSetOfs(w, 1)


# --- typed writes ---

def test_typed_writes_little_endian():
    w = writer()
    noesis.bsWriteByte(w, -2)
    noesis.bsWriteUByte(w, 250)
    noesis.bsWriteShort(w, -3)
    noesis.bsWriteUShort(w, 65000)
    noesis.bsWriteInt(w, -4)
    noesis.bsWriteUInt(w, 4000000000)
    noesis.bsWriteInt64(w, -5)
    noesis.bsWriteUInt64(w, 2**63 + 1)
    noesis.bsWriteFloat(w, 1.5)
    noesis.bsWriteDouble(w, -2.25)
    noesis.bsWriteBool(w, 7)
    assert noesis.bsGetBuffer(w) == struct.pack(
        "<bBhHiIqQfd?", -2, 250, -3, 65000, -4, 4000000000, -5, 2**63 + 1, 1.5, -2.25, True)


def test_typed_writes_big_endian():
    w = writer()
    noesis.bsSetEndian(w, 1)
    noesis.bsWriteShort(w, -3)
    noesis.bsWriteUShort(w, 65000)
    noesis.bsWriteInt(w, -4)
    noesis.bsWriteUInt(w, 4000000000)
    noesis.bsWriteInt64(w, -5)
    noesis.bsWriteUInt64(w, 2**63 + 1)
    noesis.bsWriteFloat(w, 1.5)
    noesis.bsWriteDouble(w, -2.25)
    assert noesis.bsGetBuffer(w) == struct.pack(">hHiIqQfd", -3, 65000, -4, 4000000000, -5, 2**63 + 1, 1.5, -2.25)


@pytest.mark.parametrize("fn, value", [
    ("bsWriteShort", 40000), ("bsWriteShort", -40000), ("bsWriteInt", 2**31), ("bsWriteInt64", 2**63),
])
def test_signed_writes_overflow(fn, value):
    with pytest.raises(OverflowError):
        getattr(noesis, fn)(writer(), value)


@pytest.mark.parametrize("fn", ["bsWriteByte", "bsWriteUByte", "bsWriteShort", "bsWriteUShort",
                                "bsWriteInt", "bsWriteUInt", "bsWriteInt64", "bsWriteUInt64"])
def test_integer_writes_reject_floats(fn):
    with pytest.raises(TypeError):
        getattr(noesis, fn)(writer(), 1.5)


def test_write_float_accepts_ints_and_rounds_to_single():
    w = writer()
    noesis.bsWriteFloat(w, 3)
    noesis.bsWriteFloat(w, 0.1)
    assert noesis.bsGetBuffer(w) == struct.pack("<ff", 3.0, 0.1)


def test_write_string():
    w = writer()
    assert noesis.bsWriteString(w, "hi", 1) is None
    noesis.bsWriteString(w, "yo", 0)
    noesis.bsWriteString(w, "é", 1)
    assert noesis.bsGetBuffer(w) == b"hi\0yo\xc3\xa9\0"


def test_write_bytes():
    w = writer()
    assert noesis.bsWriteBytes(w, b"ab") is None
    noesis.bsWriteBytes(w, bytearray(b"cd"))
    noesis.bsWriteBytes(w, memoryview(b"ef"))
    noesis.bsWriteBytes(w, b"")
    assert noesis.bsGetBuffer(w) == b"abcdef"


@pytest.mark.parametrize("data", ["ab", [1, 2], 5])
def test_write_bytes_needs_a_buffer(data):
    with pytest.raises(RuntimeError, match=r"^Expected an object with a buffer interface\.$"):
        noesis.bsWriteBytes(writer(), data)


def test_unaligned_byte_writes():
    w = writer()
    noesis.bsWriteBits(w, 1, 4)
    noesis.bsWriteUByte(w, 0xab)
    noesis.bsWriteBits(w, 0, 4)
    assert noesis.bsGetBuffer(w) == b"\xb1\x0a"
    r = reader(b"\xb1\x0a")
    noesis.bsReadBits(r, 4)
    assert noesis.bsReadUByte(r) == 0xab


def test_overwrite_keeps_size():
    w = writer()
    noesis.bsWriteUInt(w, 0)
    noesis.bsSetOfs(w, 1)
    noesis.bsWriteUByte(w, 7)
    assert noesis.bsGetSize(w) == 4
    assert noesis.bsGetOfs(w) == 2
    assert noesis.bsGetBuffer(w) == b"\0\x07\0\0"
    noesis.bsSetOfs(w, 0)
    assert noesis.bsReadUInt(w) == 0x0700  # write streams can be read back


def test_write_to_read_stream_fails():
    with pytest.raises(RuntimeError):
        noesis.bsWriteUByte(reader(b"\0"), 1)


# --- buffers, flags, endian ---

def test_get_buffer_and_slice():
    h = reader(b"abcdef")
    buf = noesis.bsGetBuffer(h)
    assert type(buf) is bytes and buf == b"abcdef"
    s = noesis.bsGetBufferSlice(h, 1, 3)
    assert type(s) is bytes and s == b"bc"
    assert noesis.bsGetBufferSlice(h, 0, 6) == b"abcdef"


@pytest.mark.parametrize("start, end", [(3, 3), (4, 3), (-1, 2), (0, 7), (7, 8)])
def test_get_buffer_slice_out_of_range(start, end):
    with pytest.raises(RuntimeError, match=r"^Slice is out of buffer range\.$"):
        noesis.bsGetBufferSlice(reader(b"abcdef"), start, end)


def test_endian_and_flags():
    h = reader(b"\0")
    assert noesis.bsGetFlags(h) == 0
    noesis.bsSetEndian(h, 1)
    assert noesis.bsGetFlags(h) == noesis.BITSTREAMFL_USERFLAG1 == 0x1000000
    noesis.bsSetEndian(h, 5)  # any non-0 value
    assert noesis.bsGetFlags(h) == 0x1000000
    noesis.bsSetFlags(h, 0x1000000 | noesis.BITSTREAMFL_DESCENDINGBITS)
    noesis.bsSetEndian(h, 0)
    assert noesis.bsGetFlags(h) == noesis.BITSTREAMFL_DESCENDINGBITS


def test_engine_big_endian_flag_swaps_int_and_float():
    # Stream_ReadInt/ReadFloat honour BITSTREAMFL_BIGENDIAN themselves; other reads do not
    h = reader(struct.pack(">ifH", 7, 2.0, 0x0102))
    noesis.bsSetFlags(h, noesis.BITSTREAMFL_BIGENDIAN)
    assert noesis.bsReadInt(h) == 7
    assert noesis.bsReadFloat(h) == 2.0
    assert noesis.bsReadUShort(h) == 0x0201
    # with both flags the two swaps cancel out
    h = reader(struct.pack("<i", 7))
    noesis.bsSetFlags(h, noesis.BITSTREAMFL_BIGENDIAN | noesis.BITSTREAMFL_USERFLAG1)
    assert noesis.bsReadInt(h) == 7


def test_size_of_write_stream_counts_partial_bytes():
    w = writer()
    assert noesis.bsGetSize(w) == 0
    noesis.bsWriteBits(w, 1, 1)
    assert noesis.bsGetSize(w) == 1
    assert noesis.bsGetOfs(w) == 0 and noesis.bsGetBitOfs(w) == 1


# --- PyArg formats of the bit counts and integer writes ---

@pytest.mark.parametrize("bits", [33, -1])
@pytest.mark.parametrize("fn", ["bsReadBits", "bsReadRevBits"])
def test_read_bits_bad_count(fn, bits):
    # the count is compared unsigned (uint local in the decompile), so negatives fail too
    with pytest.raises(RuntimeError, match=r"^Bad read size\. \(max 32 bits\)$"):
        getattr(noesis, fn)(reader(b"\0" * 8), bits)


@pytest.mark.parametrize("bits", [0, 33, -1])
def test_write_bits_bad_count(bits):
    with pytest.raises(RuntimeError, match=r"^Bad bit count\. \(max 32\)$"):
        noesis.bsWriteBits(writer(), 1, bits)


def test_write_bits_value_is_a_c_int():
    # "Oii": the value must fit a signed 32-bit int
    with pytest.raises(OverflowError):
        noesis.bsWriteBits(writer(), 0xffffffff, 32)


def test_write_byte_parses_an_int():
    # bsWriteByte parses "Oi" (DAT_180378158), not "Ob": any C int, low byte written
    w = writer()
    for v in (-1, 200, 0x1234):
        noesis.bsWriteByte(w, v)
    assert noesis.bsGetBuffer(w) == b"\xff\xc8\x34"


def test_unsigned_writes_mask_without_overflow_check():
    # "B", "H", "I" and "K" convert without overflow checking
    w = writer()
    noesis.bsWriteUByte(w, -1)
    noesis.bsWriteUByte(w, 0x12C)
    noesis.bsWriteUShort(w, -1)
    noesis.bsWriteUShort(w, 0x12345)
    noesis.bsWriteUInt(w, -1)
    noesis.bsWriteUInt(w, 0x123456789)
    noesis.bsWriteUInt64(w, -1)
    assert noesis.bsGetBuffer(w) == (b"\xff\x2c" + b"\xff\xff\x45\x23" + b"\xff\xff\xff\xff\x89\x67\x45\x23"
                                     + b"\xff" * 8)
