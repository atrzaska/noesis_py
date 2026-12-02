"""LZJag, RNC, canonical Huffman and Sega Channel SA: openoesis' Rust unit tests (decomp.rs,
rnc.rs, huffman.rs, sega.rs) ported to the rapi functions and the noesis_py modules."""
import struct

import pytest

import rapi
from rapi import huffman, rnc as rncmod, sega
from rapi.decomp import lzjag


def bitstring_bytes(bits):
    bits += "0" * (-len(bits) % 8)
    return bytes(int(bits[i:i + 8], 2) for i in range(0, len(bits), 8))


# --- LZJag (decomp.rs) ---


def test_lzjag_streams():
    # MSB-first: flag 1 + 'A', flag 1 + 'B', flag 0 + index 1 (13 bits) + count 1 (4 bits)
    # -> copy 1 + 2 + 1 = 4 bytes from window position 0, then index 0 (end).
    bits = "1{:08b}1{:08b}".format(ord("A"), ord("B"))
    bits += "0{:013b}{:04b}".format(1, 1)
    bits += "0{:013b}".format(0)
    src = bitstring_bytes(bits)
    assert lzjag(None, src, 0, 0, 0) == 6
    out = bytearray(6)
    assert lzjag(out, src, 0, 0, 0) == 6
    assert out == b"ABABAB"
    short = bytearray(3)
    assert lzjag(short, src, 0, 0, 0) == 6
    assert short == b"ABA"
    assert rapi.decompLZJag(src, 6) == b"ABABAB"
    assert rapi.decompLZJag(src, 8) == b"ABABAB\0\0"
    assert rapi.getLZJagSize(src) == 6
    with pytest.raises(SystemError):
        rapi.decompLZJag(src, -1)


# --- RNC (rnc.rs) ---


def rnc_header(method, unpacked, packed):
    return (b"RNC" + bytes([method]) + struct.pack(">II", len(unpacked), len(packed))
            + struct.pack(">HH", rncmod.crc16(unpacked), rncmod.crc16(packed)) + bytes([0, 1]) + packed)


def test_rnc_crc():
    assert rncmod.crc16(b"123456789") == 0xbb3d


def test_rnc_method1():
    # flags 0,0; raw table: 3 entries with depths 0,0,1; empty pos/len tables; one subchunk;
    # raw symbol 2 (code 0) + extra bit 1 = 3 literals.
    fields = [(0, 1), (0, 1), (3, 5), (0, 4), (0, 4), (1, 4), (0, 5), (0, 5), (1, 16), (0, 1), (1, 1), (0, 1)]
    acc = n = 0
    for v, w in fields:
        acc |= v << n
        n += w
    assert n == 48
    packed = acc.to_bytes(8, "little")[:6] + b"abc"
    data = rnc_header(1, b"abc", packed)
    assert rapi.decompRNC(data, 16) == bytearray(b"abc")
    assert rapi.decompRNC(data, 2) == bytearray(b"ab")
    bad = bytearray(data)
    bad[0x12 + 6] ^= 1
    with pytest.raises(RuntimeError, match="Failed to decompress data."):
        rapi.decompRNC(bytes(bad), 16)


class W2:
    """Method 2 writer: bit bytes are allocated in the byte stream when the first of their
    bits is written, raw bytes are appended directly."""

    def __init__(self):
        self.out = bytearray()
        self.at = 0
        self.used = 8

    def bits(self, value, n):
        for i in reversed(range(n)):
            if self.used == 8:
                self.at = len(self.out)
                self.out.append(0)
                self.used = 0
            self.out[self.at] |= (value >> i & 1) << (7 - self.used)
            self.used += 1


def test_rnc_method2_writer():
    w = W2()
    w.bits(0, 2)  # flags
    w.bits(0, 1)
    w.out.append(ord("a"))
    w.bits(0, 1)
    w.out.append(ord("b"))
    w.bits(0b110, 3)  # copy 2 from distance byte + 1
    w.out.append(1)
    w.bits(0b100, 3)  # count 4, not extended, distance with no high bits
    w.bits(0, 1)
    w.bits(0, 1)
    w.out.append(3)
    w.bits(0b1111, 4)  # end of chunk
    w.out.append(0)
    w.bits(0, 1)
    data = rnc_header(2, b"abababab", bytes(w.out))
    assert rapi.decompRNC(data, 64) == bytearray(b"abababab")
    with pytest.raises(RuntimeError, match="Failed to decompress data."):
        rapi.decompRNC(data[:0x11], 64)
    with pytest.raises(RuntimeError, match="Bad params."):
        rapi.decompRNC(b"", 64)


# --- canonical Huffman (huffman.rs) ---


def test_huffman_decodes_hand_made_stream():
    # lengths: 1 -> 'a', 2 -> 'b','c' (codes 0, 10, 11); "abca" LSB-first 0,1,0,1,1,0
    src = bytes([1, 1, ord("a"), 2, ord("b"), ord("c"), 0b0001_1010])
    assert huffman.decomp(src, 4) == b"abca"
    assert huffman.decomp(src, 9) is None
    with pytest.raises(RuntimeError, match="Failed to decompress data."):
        rapi.decompHuffmanCanonical(src, 9)


def test_huffman_round_trips():
    data = b"canonical huffman coding, canonical huffman decoding" * 20
    data += bytes(i & 0xff for i in range(700))
    for sample in [data, b"zzzzy", b"qr"]:
        packed = huffman.compress(sample)
        assert huffman.decomp(packed, len(sample)) == sample
    # many symbols of one length use the 0xff escape
    flat = bytes(range(256))
    packed = huffman.compress(flat)
    assert packed[:10] == bytes([7, 0, 0, 0, 0, 0, 0, 0, 0xff, 0x80])
    assert huffman.decomp(packed, 256) == flat


def test_huffman_matches_the_original_encoder():
    # counts a:1 b:1 c:2 d:4 -> lengths d 1, c 2, a 3, b 3 -> codes d 0, c 10, a 110, b 111
    packed = huffman.compress(b"dcdadcbd")
    assert packed == bytes([2, 1, ord("d"), 1, ord("c"), 2, ord("a"), ord("b"), 0b0011_0010, 0b0001_1101])
    many = bytes(range(200))
    packed = huffman.compress(many)
    assert huffman.decomp(packed, len(many)) == many
    # 56 codes of 7 bits and 144 of 8
    assert packed[:8] == bytes([7, 0, 0, 0, 0, 0, 0, 56])
    assert packed[8 + 56:8 + 58] == bytes([0xff, 144 - 0x80])
    # a single distinct byte: one group of length 0 listing 0xff, and no code bits
    assert huffman.compress(b"\xff\xff\xff") == bytes([0, 1, 0xff])
    assert rapi.compressHuffmanCanonical(b"aaa") == bytearray([0, 1, 0xff])


# --- Sega Channel SA (sega.rs) ---


def test_sega_roundtrip():
    data = b"".join(struct.pack(">H", (i % 37) * 3) for i in range(2000))
    packed, size = sega.compress(data, len(data) * 2 + 0x4000)
    packed = bytes(packed[:size])
    assert len(packed) < len(data) // 4
    n = sega.decomp(None, packed, len(packed) * 2 + 0x4000)
    out = bytearray(n)
    assert sega.decomp(out, packed, n) == n
    # the terminating match word decodes to one more (zero) word
    assert n == len(data) + 2
    assert out[:len(data)] == data
    # an odd byte is compressed as a second chunk with its own flag word and terminator
    data += b"\x07"
    packed2, size2 = sega.compress(data, len(data) * 2 + 0x4000)
    assert size2 == len(packed) + 6
    assert packed2[len(packed):len(packed) + 6] == bytes([0x40, 0, 7, 0, 0, 0])
