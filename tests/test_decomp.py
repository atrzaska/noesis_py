"""rapi decompressors, compressors and get*Size functions, with hand-assembled streams of each
format and Python's zlib / lzma as references."""
import gzip
import lzma
import struct
import zlib

import pytest

import rapi

TEXT = b"The quick brown fox jumps over the lazy dog. " * 40 + bytes(range(256)) * 3


class MSBBits:
    """MSB-first bit writer."""

    def __init__(self):
        self.bits = []

    def put(self, value, n):
        self.bits += [(value >> (n - 1 - i)) & 1 for i in range(n)]
        return self

    def bytes(self):
        bits = self.bits + [0] * (-len(self.bits) % 8)
        return bytes(int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8))


# --- inflate / deflate ---------------------------------------------------------------------


def test_inflate_zlib_default():
    out = rapi.decompInflate(zlib.compress(TEXT), len(TEXT))
    assert type(out) is bytearray and out == bytearray(TEXT)
    # window bits 0 means a zlib stream: raw deflate fails
    raw = zlib.compressobj(9, zlib.DEFLATED, -15)
    raw = raw.compress(TEXT) + raw.flush()
    with pytest.raises(RuntimeError, match="Decompression failure."):
        rapi.decompInflate(raw, len(TEXT))


def test_inflate_window_bits():
    raw = zlib.compressobj(9, zlib.DEFLATED, -15)
    raw = raw.compress(TEXT) + raw.flush()
    assert rapi.decompInflate(raw, len(TEXT), -15) == bytearray(TEXT)
    gz = gzip.compress(TEXT)
    assert rapi.decompInflate(gz, len(TEXT), 16 + 15) == bytearray(TEXT)
    # +32: zlib or gzip
    assert rapi.decompInflate(gz, len(TEXT), 32 + 15) == bytearray(TEXT)
    assert rapi.decompInflate(zlib.compress(TEXT), len(TEXT), 32 + 15) == bytearray(TEXT)
    # gzip-only rejects zlib; invalid window bits fail
    with pytest.raises(RuntimeError, match="Decompression failure."):
        rapi.decompInflate(zlib.compress(TEXT), len(TEXT), 16 + 15)
    with pytest.raises(RuntimeError, match="Decompression failure."):
        rapi.decompInflate(zlib.compress(TEXT), len(TEXT), 7)
    # a stream with a 2^15 window does not fit a smaller window
    with pytest.raises(RuntimeError, match="Decompression failure."):
        rapi.decompInflate(zlib.compress(TEXT), len(TEXT), 9)


def test_inflate_sizes():
    data = zlib.compress(TEXT)
    # a larger destination is zero-filled, a smaller one truncated
    out = rapi.decompInflate(data, len(TEXT) + 10)
    assert out == bytearray(TEXT + bytes(10))
    assert rapi.decompInflate(data, 100) == bytearray(TEXT[:100])
    with pytest.raises(RuntimeError, match="Decompression failure."):
        rapi.decompInflate(data[:-20], len(TEXT))
    with pytest.raises(RuntimeError, match="Bad params."):
        rapi.decompInflate(data, 0)
    with pytest.raises(RuntimeError, match="Bad params."):
        rapi.decompInflate(b"", 10)


def test_get_inflated_size():
    assert rapi.getInflatedSize(zlib.compress(TEXT)) == len(TEXT)
    raw = zlib.compressobj(9, zlib.DEFLATED, -15)
    raw = raw.compress(TEXT) + raw.flush()
    assert rapi.getInflatedSize(raw, -15) == len(TEXT)
    assert rapi.getInflatedSize(gzip.compress(TEXT), 31) == len(TEXT)
    assert rapi.getInflatedSize(zlib.compress(TEXT), 3) == -1
    with pytest.raises(RuntimeError, match="Bad source buffer parameter."):
        rapi.getInflatedSize(b"")


@pytest.mark.parametrize("data", [b"a", b"hello hello hello", TEXT, bytes(70000), bytes(range(256)) * 300])
def test_compress_deflate_matches_zlib_level9(data):
    out = rapi.compressDeflate(data)
    assert type(out) is bytearray
    assert bytes(out) == zlib.compress(data, 9)
    co = zlib.compressobj(9, zlib.DEFLATED, -15)
    assert bytes(rapi.compressDeflate(data, -15)) == co.compress(data) + co.flush()
    co = zlib.compressobj(9, zlib.DEFLATED, 12)
    assert bytes(rapi.compressDeflate(data, 12)) == co.compress(data) + co.flush()
    assert rapi.decompInflate(rapi.compressDeflate(data, -15), len(data), -15) == bytearray(data)


def test_compress_deflate_errors():
    with pytest.raises(RuntimeError, match="Bad params."):
        rapi.compressDeflate(b"")
    with pytest.raises(RuntimeError, match="Failed to compress data."):
        rapi.compressDeflate(b"abc", 3)


def test_puff_and_blast_are_empty_by_design():
    raw = zlib.compressobj(9, zlib.DEFLATED, -15)
    raw = raw.compress(b"hello") + raw.flush()
    for fn in (rapi.decompPuff, rapi.decompBlast):
        out = fn(raw, 5)
        assert type(out) is bytearray and out == bytearray()
    # bad data before any output fails (block type 3 is invalid)
    with pytest.raises(RuntimeError, match="Decompression failure."):
        rapi.decompPuff(bytes([0x07]), 5)


# --- LZ4 / LZO / LZMA ----------------------------------------------------------------------


def test_lz4():
    # "abc" + match(offset 3, length 9), then the final literals "hello"
    block = bytes([0x35]) + b"abc" + struct.pack("<H", 3) + bytes([0x50]) + b"hello"
    out = rapi.decompLZ4(block, 17)
    assert type(out) is bytearray and out == bytearray(b"abcabcabcabchello")
    assert rapi.decompLZ4(block, 20) == bytearray(b"abcabcabcabchello" + bytes(3))
    # an offset before the start is corrupt
    with pytest.raises(RuntimeError, match="Decompression failure."):
        rapi.decompLZ4(bytes([0x35]) + b"abc" + struct.pack("<H", 9) + bytes([0x50]) + b"hello", 17)


LZO_HELLO = bytes([17 + 5]) + b"hello" + bytes([0x11, 0, 0])


def test_lzo1x():
    out = rapi.decompLZO(LZO_HELLO, 5)
    assert type(out) is bytearray and out == bytearray(b"hello")
    assert rapi.decompLZO(LZO_HELLO, 8) == bytearray(b"hello\0\0\0")
    assert rapi.decompLZO(LZO_HELLO, 3) == bytearray(b"hel")
    # the stream must end exactly at the end of the input
    with pytest.raises(RuntimeError, match="Decompression failure."):
        rapi.decompLZO(LZO_HELLO + b"x", 5)


def test_lzo1x_match():
    # 4 literals "abcd", then M2-style short match: 0b01LLLDDD DDDDDDDD (len 3+1, dist 4)
    # use a M3 match instead: 0x20 | (len - 2), distance (d - 1) << 2 as LE16
    stream = bytes([17 + 4]) + b"abcd" + bytes([0x20 | (8 - 2)]) + struct.pack("<H", (4 - 1) << 2) + bytes([0x11, 0, 0])
    assert rapi.decompLZO(stream, 12) == bytearray(b"abcdabcdabcd")


def test_lzo2_segments():
    seg = struct.pack(">H", len(LZO_HELLO)) + LZO_HELLO
    out = rapi.decompLZO2(seg + seg, 10)
    assert type(out) is bytearray and out == bytearray(b"hellohello")


def test_lzma():
    packed = lzma.compress(TEXT, format=lzma.FORMAT_ALONE)
    props, stream = packed[:5], packed[13:]
    out = rapi.decompLZMA(stream, len(TEXT), props)
    assert type(out) is bytearray and out == bytearray(TEXT)
    assert rapi.decompLZMA(stream, 50, props) == bytearray(TEXT[:50])
    with pytest.raises(RuntimeError):
        rapi.decompLZMA(stream, len(TEXT), b"\xff\0\0\0\0")
    with pytest.raises(RuntimeError):
        rapi.decompLZMA(stream[:len(stream) // 2], len(TEXT), props)


# --- Sega PRS / LZNT1 / LZS01 / FPK / LZJag ------------------------------------------------

# control bits (LSB first): 5 literals, then 0 1 = long copy; offset word 0 ends the stream
PRS_HELLO = bytes([0b01011111]) + b"hello" + bytes([0, 0])


def test_prs():
    out = rapi.decompPRS(PRS_HELLO, 5)
    assert type(out) is bytearray and out == bytearray(b"hello")
    assert rapi.getPRSSize(PRS_HELLO) == 5
    assert rapi.decompPRS(PRS_HELLO, 7) == bytearray(b"hello\0\0")
    # short copy: control 0 0, two size bits (size - 2), offset byte (-dist)
    # "ab" + copy 4 from distance 2 -> "ababab"
    bits = [1, 1, 0, 0, 1, 0, 0, 1]  # 2 literals, short copy with size bits 1 0 (=2 -> 4), then 0 1 (long)
    ctrl = sum(b << i for i, b in enumerate(bits))
    stream = bytes([ctrl]) + b"ab" + bytes([0xFE]) + bytes([0, 0])
    assert rapi.decompPRS(stream, 6) == bytearray(b"ababab")
    assert rapi.getPRSSize(stream) == 6


def test_lznt1():
    # one compressed chunk: flag byte 0 (8 literals max), "hello"; header = 0xB000 | (size - 1)
    chunk = bytes([0]) + b"hello"
    data = struct.pack("<H", 0xB000 | (len(chunk) - 1)) + chunk + b"\0\0"
    out = rapi.decompLZNT1(data, 5)
    assert type(out) is bytearray and out == bytearray(b"hello")
    assert rapi.getLZNT1Size(data) == 5
    # a back reference: flags 0b00001000 -> 3 literals then a copy token
    # token for position 3 (12 bits of length): (offset - 1) << 12 | (length - 3)
    chunk = bytes([0b1000]) + b"abc" + struct.pack("<H", (3 - 1) << 12 | (6 - 3))
    data = struct.pack("<H", 0xB000 | (len(chunk) - 1)) + chunk
    assert rapi.decompLZNT1(data, 9) == bytearray(b"abcabcabc")


def test_lzs01():
    # flags LSB first: 3 literals, a match (offset relative to the 0xfee ring start), then
    # literal bits with no data left
    stream = bytes([0b11110111]) + b"abc" + bytes([0xEE, 0xF0 | (6 - 3)])
    out = rapi.decompLZS01(stream, 9)
    assert type(out) is bytearray and out == bytearray(b"abcabcabc")
    assert rapi.decompLZS01(stream, 12) == bytearray(b"abcabcabc\0\0\0")


def test_fpk():
    # MSB-first flags: 3 literals (1), short match (0 0, count bits 01 -> 3), offset byte -3
    stream = bytes([0b11100010]) + b"abc" + bytes([0xFD])
    out = rapi.decompFPK(stream, 6)
    assert type(out) is bytearray and out == bytearray(b"abcabc")


@pytest.mark.skip(reason="not implemented in noesis_py")
def test_lzjag():
    # MSB-first: literal flag 1 + byte, then flag 0 and a 13-bit window index of 0 (end)
    stream = MSBBits().put(1, 1).put(ord("h"), 8).put(1, 1).put(ord("i"), 8).put(0, 1).put(0, 13).bytes()
    out = rapi.decompLZJag(stream, 2)
    # decompLZJag returns bytes, not a bytearray
    assert type(out) is bytes and out == b"hi"
    assert rapi.getLZJagSize(stream) == 2
    # explicit 8/4/2 parameters
    stream = MSBBits().put(1, 1).put(ord("x"), 8).put(0, 1).put(0, 8).bytes()
    assert rapi.decompLZJag(stream, 1, 8, 4, 2) == b"x"
    with pytest.raises(RuntimeError, match="Bad buffer."):
        rapi.decompLZJag(b"", 1)


# --- LZH melt (LHA -lh5-) ------------------------------------------------------------------


def lh5_run(byte, count):
    """One -lh5- block whose code tables all have a single symbol: `count` copies of `byte`."""
    w = MSBBits()
    w.put(count, 16)  # block size
    w.put(0, 5).put(0, 5)  # pt_len: one symbol
    w.put(0, 9).put(byte, 9)  # c_len: one symbol (the literal)
    w.put(0, 4).put(0, 4)  # position table: one symbol
    return w.bytes()


def test_lzh_melt():
    stream = lh5_run(0x41, 10)
    out = rapi.decompLZHMelt(stream, 10)
    assert type(out) is bytearray and out == bytearray(b"A" * 10)
    # decoding past the end gives zero bits: 0-bit codes keep repeating the last literal
    assert rapi.decompLZHMelt(stream, 12)[:10] == bytearray(b"A" * 10)
    # measuring stops when the bit reader's 16-bit lookahead runs out of input
    assert rapi.getLZHMeltSize(stream + bytes(2)) == 10
    assert rapi.getLZHMeltSize(stream) == 0


# --- RNC / Huffman / Sega Channel SA / XMemLZX ---------------------------------------------


def crc16_arc(data):
    crc = 0
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


def rnc_file(method, unpacked, packed):
    return (b"RNC" + bytes([method]) + struct.pack(">IIHH", len(unpacked), len(packed), crc16_arc(unpacked),
                                                   crc16_arc(packed)) + bytes([0, 1]) + packed)


@pytest.mark.skip(reason="not implemented in noesis_py")
def test_rnc_method2():
    # MSB-first bit bytes interleaved with raw bytes (a bit byte is fetched when its first bit
    # is needed): flags 0 0, bit 0 + a raw byte per literal, then the end-of-chunk code
    # 1 1 1 1 + byte 0 and one more bit
    packed = bytes([0b00000001]) + b"hello" + bytes([0b11100000, 0])
    data = rnc_file(2, b"hello", packed)
    out = rapi.decompRNC(data, 5)
    assert type(out) is bytearray and out == bytearray(b"hello")
    assert rapi.decompRNC(data, 3) == bytearray(b"hel")
    bad = bytearray(data)
    bad[-1] ^= 1
    with pytest.raises(RuntimeError):
        rapi.decompRNC(bytes(bad), 5)
    with pytest.raises(RuntimeError):
        rapi.decompRNC(b"XYZ" + data[3:], 5)


@pytest.mark.skip(reason="not implemented in noesis_py")
@pytest.mark.parametrize("data", [b"abracadabra", TEXT, bytes(range(256)), b"ab" * 100])
def test_huffman_canonical_round_trip(data):
    enc = rapi.compressHuffmanCanonical(data)
    assert type(enc) is bytearray
    out = rapi.decompHuffmanCanonical(enc, len(data))
    assert type(out) is bytearray and out == bytearray(data)
    if len(set(data)) < 16 and len(data) > 64:
        assert len(enc) < len(data)


@pytest.mark.skip(reason="not implemented in noesis_py")
def test_huffman_canonical_stream_layout():
    # longest length - 1, then per length a symbol count and the symbols; codes MSB first
    # packed LSB-first: 'a' = 0, 'b' = 1 (both length 1)
    enc = bytes([0, 2]) + b"ab" + bytes([0b0110])
    assert rapi.decompHuffmanCanonical(enc, 4) == bytearray(b"abba")


@pytest.mark.skip(reason="not implemented in noesis_py")
def test_sega_channel_sa_round_trip():
    data = (b"\x12\x34" * 50 + bytes(range(64)) + b"\xab\xcd" * 30)
    enc = rapi.compressSegaChanSA(data)
    assert type(enc) is bytearray and len(enc) < len(data)
    # the compressor ends the data with a match word 0, which the decoder counts as one more word
    assert rapi.getSegaChanSASize(enc) == len(data) + 2
    out = rapi.decompSegaChanSA(enc, len(data))
    assert type(out) is bytearray and out == bytearray(data)


@pytest.mark.skip(reason="not implemented in noesis_py")
def test_sega_channel_sa_literals():
    # BE16 flag word (MSB first; 0 = literal word), then the words
    data = struct.pack(">HHH", 0x0000, 0x1234, 0x5678)
    assert rapi.decompSegaChanSA(data, 4) == bytearray(b"\x12\x34\x56\x78")


def lzx_words(bits):
    """LZX bit stream: 16-bit little-endian words filled MSB first."""
    bits = bits + [0] * (-len(bits) % 16)
    out = b""
    for i in range(0, len(bits), 16):
        out += struct.pack("<H", int("".join(map(str, bits[i:i + 16])), 2))
    return out


def test_xmem_lzx_uncompressed_block():
    w = MSBBits().put(0, 1).put(3, 3).put(0, 16).put(5, 8)  # no e8, uncompressed block of 5
    src = lzx_words(w.bits) + struct.pack("<3I", 1, 1, 1) + b"hello"
    out = rapi.decompXMemLZX(src, 5, 15, 0)
    assert type(out) is bytearray and out == bytearray(b"hello")
    # Xbox framing (the default reset interval): a nonzero u16 chunk header first
    xsrc = struct.pack(">H", 5) + src
    assert rapi.decompXMemLZX(xsrc, 5, 15) == bytearray(b"hello")


# --- PS2 VIF / Edge -------------------------------------------------------------------------


def test_unpack_ps2_vif():
    # UNPACK V4-32 (cmd 0x6c) of 2 qwords, then V3-16 (0x69) of 2 elements, padded to a word
    data = struct.pack("<HBB", 0, 2, 0x6C) + struct.pack("<8f", *range(8))
    data += struct.pack("<HBB", 0, 2, 0x69) + struct.pack("<6h", 1, 2, 3, 4, 5, 6) + bytes(0)
    unpacks = rapi.unpackPS2VIF(data)
    assert type(unpacks) is tuple and len(unpacks) == 2
    a, b = unpacks
    assert type(a).__name__ == "NoePS2VIFUnpack"
    assert (a.numElems, a.elemBits) == (4, 32)
    assert struct.unpack("<8f", a.data) == tuple(float(i) for i in range(8))
    assert (b.numElems, b.elemBits) == (3, 16)
    assert struct.unpack("<6h", b.data[:12]) == (1, 2, 3, 4, 5, 6)


def test_decompress_edge_indices():
    # header: unique count, base, reuse-flag bytes, bits per unique value; then reuse flags,
    # 2-bit triangle types (3 = three new vertices, 1 = shares an edge with the previous one)
    src = struct.pack(">HHHB", 0, 0, 1, 8) + bytes([0, 0, 0b11010000])
    out = rapi.decompressEdgeIndices(src, 6)
    assert type(out) is bytearray
    assert struct.unpack("<6H", out) == (0, 1, 2, 2, 1, 3)
    # little-endian header fields
    src = struct.pack("<HHHB", 0, 0, 1, 8) + bytes([0, 0, 0b11010000])
    assert struct.unpack("<6H", rapi.decompressEdgeIndices(src, 6, 0)) == (0, 1, 2, 2, 1, 3)
    # a reused index: the second index of the first triangle comes from the packed values
    src = struct.pack("<HHHB", 1, 0, 1, 8) + bytes([0, 0b01000000, 0b11000000, 5])
    assert struct.unpack("<3H", rapi.decompressEdgeIndices(src, 3, 0)) == (0, 5, 1)


# --- engine decoder cases (openoesis' Rust unit tests: puff.rs, lzo.rs, fpk.rs, lzh.rs,
# lzx.rs, ps2.rs) ----------------------------------------------------------------------------


def test_puff_decoder_codes():
    from rapi.decomp import _Puff

    data = b"puff puff puff, the magic dragon " * 50 + bytes((i * 7 % 251) for i in range(2000))
    c = zlib.compressobj(9, zlib.DEFLATED, -15)
    packed = c.compress(data) + c.flush()

    def decode(src, size):
        p = _Puff(src, size)
        code, n = p.run()
        return code, bytes(p.out[:n])

    assert decode(packed, len(data) + 10) == (0, data)
    # fixed-Huffman and stored blocks
    assert decode(bytes([0x4b, 0x4c, 0x4a, 0x06, 0x00]), 16) == (0, b"abc")
    assert decode(bytes([0x01, 0x03, 0x00, 0xfc, 0xff]) + b"xyz", 3) == (0, b"xyz")
    assert decode(packed, 10)[0] == 1
    assert decode(packed[:20], len(data))[0] == 2
    assert decode(bytes([0x07]), 4)[0] == -1


def test_puff_always_empty():
    raw = zlib.compressobj(9, zlib.DEFLATED, -15)
    raw = raw.compress(b"hello hello hello") + raw.flush()
    assert rapi.decompPuff(raw, 1) == bytearray()
    # an empty stored block decodes; truncated input is not an error
    assert rapi.decompPuff(bytes([0x01, 0x00, 0x00, 0xff, 0xff]), 1) == bytearray()
    assert rapi.decompPuff(raw[:1], 1) == bytearray()
    # bad data before any output fails: a copy as the first symbol
    with pytest.raises(RuntimeError, match="Decompression failure."):
        rapi.decompBlast(bytes([0x03, 0x02, 0x00]), 1)


def lzo2_segment(packed):
    return struct.pack(">H", len(packed)) + packed


def test_lzo2_engine_cases():
    seg = lzo2_segment(LZO_HELLO)
    # a short destination just stops; a longer one stays zero past the data
    assert rapi.decompLZO2(seg + seg, 7) == bytearray(b"hellohe")
    assert rapi.decompLZO2(seg, 8) == bytearray(b"hello\0\0\0")
    # corrupt: a literal run followed by a code below 16
    with pytest.raises(RuntimeError, match="Decompression failure."):
        rapi.decompLZO2(lzo2_segment(bytes([0x13, 1, 2, 0x05])), 16)
    # a match reaching before the segment's own output stops the segment
    stream = lzo2_segment(bytes([0x13]) + b"ab" + bytes([0x11, 0, 0]))
    stream += lzo2_segment(bytes([0x12]) + b"x" + bytes([0x21, 0x10, 0x00]))
    assert rapi.decompLZO2(stream, 8) == bytearray(b"abx\0\0\0\0\0")


def test_fpk_engine_cases():
    # flags 1,1,0,0,xx: literals 'a' 'b', then a short match: count 2 + 2, offset -2
    assert rapi.decompFPK(bytes([0b11001000]) + b"ab" + bytes([0xfe]), 6) == bytearray(b"ababab")
    # long form: offset -2 (0xfff0 >> 3), count 3 + 2
    src = bytes([0b11010000]) + b"xy" + bytes([0xff, 0xf3])
    assert rapi.decompFPK(src, 8) == bytearray(b"xyxyxyx\0")


def lh5_stream(symbols):
    """One block: literals and match lengths 3..=255 have 9-bit codes 4 + symbol, symbols
    508/509 8-bit codes 0/1; a single position code 0 (distance 1)."""
    w = MSBBits()
    w.put(len(symbols), 16)
    # pt lengths for c_len: symbols 10 (c_len 8) and 11 (c_len 9) get 1 bit
    w.put(12, 5)
    for _ in range(3):
        w.put(0, 3)
    w.put(3, 2)  # three more zeros
    for _ in range(6, 10):
        w.put(0, 3)
    w.put(1, 3).put(1, 3)
    # c_len: 510 entries, code 0 = pt symbol 10 (len 8), code 1 = symbol 11 (len 9)
    w.put(510, 9)
    for s in range(510):
        w.put(0 if s >= 508 else 1, 1)
    # positions: a single symbol 0
    w.put(0, 4).put(0, 4)
    for s in symbols:
        if s >= 508:
            w.put(s - 508, 8)
        else:
            w.put(4 + s, 9)
    return w.bytes()


def test_lzh_melt_literals_and_matches():
    src = lh5_stream([ord("A"), ord("B"), ord("C"), 257, ord("D")])
    assert rapi.decompLZHMelt(src, 8) == bytearray(b"ABCCCCCD")
    # a longer destination keeps decoding the zero bits past the end
    assert len(rapi.decompLZHMelt(src, 9)) == 9
    # the bit reader looks ahead, so measuring needs the input padded
    assert rapi.getLZHMeltSize(src + bytes(3)) == 8


class LZXBits:
    """LZX bit writer: MSB-first bits packed into little-endian 16-bit words."""

    def __init__(self, prefix=b""):
        self.out = bytearray(prefix)
        self.acc = self.n = 0

    def put(self, v, bits):
        for b in range(bits - 1, -1, -1):
            self.acc = self.acc << 1 | (v >> b & 1)
            self.n += 1
            if self.n == 16:
                self.out += struct.pack("<H", self.acc)
                self.acc = self.n = 0

    def finish(self):
        if self.n:
            self.put(0, 16 - self.n)
        return bytes(self.out)


def lzx_lens(w, lens):
    """Pretree: symbols 0..15 with 4-bit codes (code = symbol); lens as deltas from zero."""
    for s in range(20):
        w.put(4 if s < 16 else 0, 4)
    for l in lens:
        w.put((17 - l) % 17, 4)


def lzx_verbatim(w, length, symbols):
    """A verbatim block where main symbols 0..511 have 9-bit codes (code = symbol)."""
    w.put(1, 3)
    w.put(length >> 8, 16)
    w.put(length & 0xff, 8)
    lzx_lens(w, [9] * 256)
    lzx_lens(w, [9] * 256 + [0] * 16)
    lzx_lens(w, [0] * 249)
    for sym, extra, extraBits in symbols:
        w.put(sym, 9)
        w.put(extra, extraBits)


def test_xmem_lzx_xbox_verbatim_frame():
    # chunk header (a nonzero u16), no intel header, then "abc", a match of 6 at offset 3
    # (slot 4 + one verbatim bit) and 'Z'
    w = LZXBits(b"\x00\x22")
    w.put(0, 1)
    lzx_verbatim(w, 10, [(ord("a"), 0, 0), (ord("b"), 0, 0), (ord("c"), 0, 0),
                         (256 + 4 * 8 + 4, 1, 1), (ord("Z"), 0, 0)])
    src = w.finish()
    assert rapi.decompXMemLZX(src, 10, 17, -1, -1) == bytearray(b"abcabcabcZ")
    # the same with an 0xFF header
    assert rapi.decompXMemLZX(bytes([0xff, 0, 0x10, 0x22, 0x00]) + src[2:], 10) == bytearray(b"abcabcabcZ")
    # a shorter destination keeps what fits
    assert rapi.decompXMemLZX(src, 4, 17, -1, -1) == bytearray(b"abca")
    # a bad window size fails
    with pytest.raises(RuntimeError, match="Decompression failure."):
        rapi.decompXMemLZX(src, 10, 14)


def test_xmem_lzx_frames_and_bad_block():
    w = MSBBits().put(0, 1).put(3, 3).put(0, 16).put(5, 8)
    src = lzx_words(w.bits) + struct.pack("<3I", 1, 1, 1) + b"hello"
    # with a frame size of 2, three frames come out of the one block
    assert rapi.decompXMemLZX(src, 5, 15, 0, 2) == bytearray(b"hello")
    # nothing decodable: a bad block type fails
    with pytest.raises(RuntimeError, match="Decompression failure."):
        rapi.decompXMemLZX(bytes(4), 4, 15, 0)


def vif_code(imm, num, cmd):
    return struct.pack("<I", imm | num << 16 | cmd << 24)


def test_unpack_ps2_vif_engine_cases(capsys):
    d = vif_code(0, 0, 0x01)  # STCYCL
    d += vif_code(0, 2, 0x6c) + bytes(range(32))  # V4-32, 2 qwords
    d += vif_code(4, 3, 0x6a) + bytes([1, 2, 3, 4, 5, 6, 7, 8, 9, 0, 0, 0])  # V3-8, padded
    d += vif_code(0, 0, 0x6f)  # V4-5 with num 0
    a, b = rapi.unpackPS2VIF(d)
    assert (bytes(a.data), a.numElems, a.elemBits) == (bytes(range(32)), 4, 32)
    assert (bytes(b.data), b.numElems, b.elemBits) == (bytes(range(1, 10)), 3, 8)
    assert capsys.readouterr().out == "WARNING: Unpack with 0 data size.\n"
    assert rapi.unpackPS2VIF(vif_code(0, 0, 0x12)) == ()
    assert capsys.readouterr().out == "WARNING: Unknown VIF: 12\n"
    # data past the end of the buffer reads as zero
    assert bytes(rapi.unpackPS2VIF(vif_code(0, 1, 0x6c))[0].data) == bytes(16)
    with pytest.raises(RuntimeError, match="Failed to acquire buffer bytes"):
        rapi.unpackPS2VIF(b"")
