"""inc_noesis readers/writers: NoeUnpacker, NoeBitStream and NoeFileStream."""
import io
import struct

import pytest

import noesis
from inc_noesis import (NOE_BIGENDIAN, NOE_LITTLEENDIAN, NOESEEK_ABS, NOESEEK_REL, NoeBitStream,
                        NoeFileStream, NoeUnpacker)


def test_constants():
    assert (NOESEEK_ABS, NOESEEK_REL, NOE_BIGENDIAN, NOE_LITTLEENDIAN) == (0, 1, 1, 0)


# --- NoeUnpacker ---

def test_unpacker_read_seek_tell():
    u = NoeUnpacker(struct.pack("<HIf", 7, 9, 1.5))
    assert u.dataSize == 10 and u.tell() == 0
    assert u.read("<H") == (7,)
    assert u.read("<If") == (9, 1.5)
    assert u.tell() == 10
    assert u.seek(2) == 2
    assert u.seek(-2, NOESEEK_REL) == 0
    assert u.seek(6, NOESEEK_REL) == 6


def test_unpacker_read_off_end():
    u = NoeUnpacker(b"\0\0\0")
    with pytest.raises(RuntimeError, match="^Tried to read off end of data array.$"):
        u.read("<I")
    assert u.tell() == 0


def test_unpacker_check_overrun():
    u = NoeUnpacker(b"\0" * 4)
    assert u.checkOverrun(4) == 0
    assert u.checkOverrun(5) == 1
    u.seek(3)
    assert u.checkOverrun(1) == 0 and u.checkOverrun(2) == 1


# --- NoeBitStream reading ---

def test_bitstream_typed_reads():
    data = struct.pack("<?bBhHiIqQfdH", True, -1, 255, -2, 65535, -3, 2**32 - 1, -4, 2**64 - 1, 0.5, 0.25,
                       0x3c00) + b"\x01\x02\x03" + b"str\0line\nrest"
    bs = NoeBitStream(data)
    assert bs.dataSize == len(data) and bs.getSize() == len(data)
    assert bs.readBool() is True
    assert bs.readByte() == -1
    assert bs.readUByte() == 255
    assert bs.readShort() == -2
    assert bs.readUShort() == 65535
    assert bs.readInt() == -3
    assert bs.readUInt() == 2**32 - 1
    assert bs.readInt64() == -4
    assert bs.readUInt64() == 2**64 - 1
    assert bs.readFloat() == 0.5
    assert bs.readDouble() == 0.25
    assert bs.readHalfFloat() == 1.0
    assert bs.readUInt24() == 0x030201
    assert bs.readString() == "str"
    assert bs.readline() == "line\n"
    assert bs.readBytes(4) == b"rest"
    assert bs.checkEOF()


def test_bitstream_big_endian_constructor():
    bs = NoeBitStream(struct.pack(">HIf", 1, 2, 3.0), NOE_BIGENDIAN)
    assert (bs.readUShort(), bs.readUInt(), bs.readFloat()) == (1, 2, 3.0)
    bs.setOffset(0)
    bs.setEndian(NOE_LITTLEENDIAN)
    assert bs.readUShort() == 0x0100
    bs.setEndian()  # default is little endian
    assert noesis.bsGetFlags(bs.h) == 0


def test_bitstream_offsets_and_bits():
    bs = NoeBitStream(bytes([0b10110001, 0x0f, 0xf0]))
    assert bs.readBits(1) == 1
    assert bs.readBits(3) == 0
    assert bs.getOffset() == 0 and bs.getBitOffset() == 4
    bs.setBitOffset(0)
    assert bs.readBits(8) == 0b10110001
    bs.setOffset(1)
    assert bs.readBits(12) == 0x00f
    bs.setOffset(1)
    assert bs.readRevBits(12) == 0xff0  # bytes assembled big-endian, low 12 bits kept
    assert (bs.getOffset(), bs.getBitOffset()) == (2, 4)


def test_bitstream_byte_endian_for_bits():
    bs = NoeBitStream(bytes([0b10100000]))
    bs.setByteEndianForBits(NOE_BIGENDIAN)
    assert noesis.bsGetFlags(bs.h) & noesis.BITSTREAMFL_DESCENDINGBITS
    assert bs.readBits(3) == 0b101
    bs.setByteEndianForBits()  # back to little endian
    assert noesis.bsGetFlags(bs.h) == 0
    bs.setEndian(NOE_BIGENDIAN)
    bs.setByteEndianForBits(NOE_BIGENDIAN)
    bs.setByteEndianForBits(NOE_LITTLEENDIAN)
    assert noesis.bsGetFlags(bs.h) == noesis.BITSTREAMFL_USERFLAG1  # keeps the endian flag


def test_bitstream_push_pop_offset():
    bs = NoeBitStream(bytes(8))
    bs.setOffset(2)
    bs.readBits(3)
    bs.pushOffset()
    bs.setOffset(6)
    bs.pushOffset()
    bs.readBytes(2)
    bs.popOffset()
    assert (bs.getOffset(), bs.getBitOffset()) == (6, 0)
    bs.popOffset()
    assert (bs.getOffset(), bs.getBitOffset()) == (2, 3)
    assert bs.offsetStack == []
    with pytest.raises(IndexError):
        bs.popOffset()


def test_bitstream_check_eof():
    bs = NoeBitStream(b"ab")
    assert not bs.checkEOF()
    bs.readUShort()
    assert bs.checkEOF()


def test_bitstream_get_buffer_slice():
    bs = NoeBitStream(b"abcdef")
    assert bs.getBuffer() == b"abcdef"
    assert bs.getBuffer(2, 4) == b"cd"
    assert bs.getBuffer(2) == b"abcdef"  # both bounds needed for a slice
    with pytest.raises(RuntimeError, match="out of buffer range"):
        bs.getBuffer(4, 2)


def test_bitstream_unpacker_interop():
    bs = NoeBitStream(struct.pack("<HHI", 1, 2, 3) + b"xyz")
    assert bs.read("<HH") == (1, 2)
    assert bs.getOffset() == 4 and bs.tell() == 4
    assert bs.readUInt() == 3
    assert bs.byteOfs == 4  # only synced by the unpacker methods
    assert bs.read(2) == b"xy"  # an int means a byte count
    assert bs.tell() == 10
    assert bs.seek(0) == 0 and bs.getOffset() == 0
    assert bs.seek(4, NOESEEK_REL) == 4 and bs.readUInt() == 3
    assert bs.checkOverrun(3) == 0 and bs.checkOverrun(4) == 1
    with pytest.raises(RuntimeError, match="off end"):
        bs.read("<I")
    bs.setOffset(4)
    bs.fromUnpacker()  # byteOfs is still 8 from the failed read
    assert bs.getOffset() == 8
    bs.setOffset(10)
    bs.toUnpacker()
    assert bs.byteOfs == 10


# --- NoeBitStream writing ---

def test_bitstream_writes():
    bs = NoeBitStream()
    assert bs.data is None and bs.getSize() == 0
    bs.writeBool(True)
    bs.writeByte(-1)
    bs.writeUByte(255)
    bs.writeShort(-2)
    bs.writeUShort(65535)
    bs.writeInt(-3)
    bs.writeUInt(2**32 - 1)
    bs.writeInt64(-4)
    bs.writeUInt64(2**64 - 1)
    bs.writeFloat(0.5)
    bs.writeDouble(0.25)
    bs.writeHalfFloat(1.0)
    bs.writeString("ab")
    bs.writeString("cd", 0)
    bs.writeBytes(b"\x09")
    expected = struct.pack("<?bBhHiIqQfdH", True, -1, 255, -2, 65535, -3, 2**32 - 1, -4, 2**64 - 1, 0.5, 0.25,
                           0x3c00) + b"ab\0cd\x09"
    assert bs.getBuffer() == expected
    assert bs.getSize() == len(expected) == bs.getOffset()


def test_bitstream_write_big_endian():
    bs = NoeBitStream(None, NOE_BIGENDIAN)
    bs.writeUShort(0x0102)
    bs.writeFloat(1.0)
    bs.writeHalfFloat(-2.0)
    assert bs.getBuffer() == b"\x01\x02\x3f\x80\x00\x00\xc0\x00"


def test_bitstream_write_bits():
    bs = NoeBitStream()
    bs.writeBits(0b101, 3)
    bs.writeBits(0b11, 2)
    assert bs.getOffset() == 0 and bs.getBitOffset() == 5
    assert bs.getBuffer() == bytes([0b11101])


def test_bitstream_pad_to_size():
    bs = NoeBitStream()
    bs.writeUByte(1)
    bs.padToSizeFromCurrentOffset(4)
    assert bs.getBuffer() == b"\x01\0\0\0"
    bs.padToSizeFromCurrentOffset(2)  # already past: nothing
    assert bs.getSize() == 4


def test_bitstream_read_stream_is_read_only():
    with pytest.raises(RuntimeError):
        NoeBitStream(b"\0").writeUByte(1)


# --- NoeFileStream ---

def test_file_stream_reads():
    data = struct.pack("<?bBhHiIqQfd", True, -1, 255, -2, 65535, -3, 2**32 - 1, -4, 2**64 - 1, 0.5, 0.25) \
        + b"\x01\x02\x03rest"
    f = io.BytesIO(data)
    f.seek(3)
    fs = NoeFileStream(f)
    assert fs.fileSize == len(data) and fs.tell() == 3  # the position is kept
    fs.seek(0)
    assert fs.readBool() is True
    assert fs.readByte() == -1
    assert fs.readUByte() == 255
    assert fs.readShort() == -2
    assert fs.readUShort() == 65535
    assert fs.readInt() == -3
    assert fs.readUInt() == 2**32 - 1
    assert fs.readInt64() == -4
    assert fs.readUInt64() == 2**64 - 1
    assert fs.readFloat() == 0.5
    assert fs.readDouble() == 0.25
    assert fs.readUInt24() == 0x030201
    assert not fs.checkEOF()
    assert fs.readBytes(4) == b"rest"
    assert fs.checkEOF()


def test_file_stream_big_endian_and_seek():
    f = io.BytesIO(struct.pack(">HI", 1, 2) + b"\x01\x02\x03")
    fs = NoeFileStream(f, NOE_BIGENDIAN)
    assert fs.endian == ">"
    assert fs.readUShort() == 1
    fs.seek(-2, NOESEEK_REL)
    assert fs.tell() == 0
    fs.seek(2)
    assert fs.readUInt() == 2
    assert fs.readUInt24() == 0x010203
    fs.setEndian()
    assert fs.endian == "<"
