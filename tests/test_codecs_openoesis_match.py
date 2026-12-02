"""ETC/EAC, PICA200, ASTC decoding and the LZJag/Huffman/Sega Channel SA coders give the same
bytes as openoesis (Rust, after the engine and noesis_misc): MD5s of openoesis' output on these
inputs (captured from openoesis main)."""
import hashlib
import struct

import pytest

import rapi
from rapi import astc


def lcg(n, seed):
    out = bytearray(n)
    x = seed
    for i in range(n):
        x = (x * 1103515245 + 12345) & 0x7fffffff
        out[i] = x >> 16 & 0xff
    return bytes(out)


def astc_blocks(nb, bw, bh, bd, seed):
    """Random blocks, most with a block mode that fits the block size (so they decode), some
    void-extent."""
    f = astc._blockMode3d if bd > 1 else astc._blockMode2d
    modes = []
    for bm in range(2048):
        m = f(bm)
        if m:
            xw, yw, zw, d, lev = m
            wc = xw * yw * zw * (2 if d else 1)
            if wc <= 64 and 24 <= astc.iseBits(wc, lev) <= 96 and xw <= bw and yw <= bh and zw <= bd:
                modes.append(bm)
    raw = lcg(nb * 16, seed)
    out = bytearray()
    for i in range(nb):
        v = int.from_bytes(raw[i * 16:i * 16 + 16], "little")
        k = v >> 120
        if k < 160:
            v = v & ~0x7ff | modes[(v >> 100) % len(modes)]
            if k < 60:  # one partition
                v &= ~(3 << 11)
        elif k < 200:
            v = v & ~0x3ff | 0x1fc
            if k < 190:
                v |= ((1 << 52) - 1) << 12
        out += v.to_bytes(16, "little")
    return bytes(out)


def etc_data(n, seed):
    out = bytearray(lcg(n, seed))
    for i in range(0, n - 8, 8):
        if out[i + 4] % 3 == 0:
            out[i + 3] |= 2
    return bytes(out)


def crc16(data):
    crc = 0
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


class W2:
    """RNC method 2 writer (see test_decomp_codecs)."""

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


def rnc_method2():
    # literals, a short copy, a long copy and the end of a chunk
    w = W2()
    w.bits(0, 2)
    for c in b"abcdef":
        w.bits(0, 1)
        w.out.append(c)
    w.bits(0b110, 3)
    w.out.append(1)
    w.bits(0b100, 3)
    w.bits(0, 1)
    w.bits(0, 1)
    w.out.append(5)
    w.bits(0b1111, 4)
    w.out.append(0)
    w.bits(0, 1)
    data = b"abcdefefcdef"
    packed = bytes(w.out)
    return (b"RNC\x02" + struct.pack(">IIHH", len(data), len(packed), crc16(data), crc16(packed)) + b"\0\1"
            + packed)


TEXT = (b"the quick brown fox jumps over the lazy dog; " * 40) + lcg(300, 9)

CASES = [
    ("etc_rgb", lambda: rapi.imageDecodeETC(etc_data(16 * 12 // 2, 1), 16, 12, "RGB")),
    ("etc_rgba", lambda: rapi.imageDecodeETC(etc_data(16 * 12, 2), 16, 12, "RGBA")),
    ("etc_rgba1", lambda: rapi.imageDecodeETC(etc_data(16 * 12 // 2, 3), 18, 13, "sRGBA1")),
    ("etc_rg", lambda: rapi.imageDecodeETC(etc_data(16 * 12, 4), 16, 12, "RG")),
    ("etc_rgs", lambda: rapi.imageDecodeETC(etc_data(16 * 12, 5), 16, 12, "RGs")),
    ("etc_short", lambda: rapi.imageDecodeETC(etc_data(77, 6), 16, 12, "RGBA")),
    ("pica", lambda: rapi.imageDecodePICA200ETC1(etc_data(16 * 16 // 2, 7), 16, 16, 0)),
    ("pica_a4", lambda: rapi.imageDecodePICA200ETC1(etc_data(16 * 8, 8), 16, 8, 1)),
    ("astc4", lambda: rapi.imageDecodeASTC(astc_blocks(48, 4, 4, 1, 10), 4, 4, 1, 32, 24, 1)),
    ("astc6", lambda: rapi.imageDecodeASTC(astc_blocks(36, 6, 6, 1, 11), 6, 6, 1, 33, 31, 1)),
    ("astc8x5", lambda: rapi.imageDecodeASTC(astc_blocks(40, 8, 5, 1, 12), 8, 5, 1, 64, 25, 1)),
    ("astc12", lambda: rapi.imageDecodeASTC(astc_blocks(16, 12, 12, 1, 13), 12, 12, 1, 48, 48, 1)),
    ("astc3d", lambda: rapi.imageDecodeASTC(astc_blocks(16, 4, 4, 4, 14), 4, 4, 4, 8, 8, 13)),
    ("lzjag", lambda: rapi.decompLZJag(lcg(400, 15), 1000)),
    ("lzjag10", lambda: rapi.decompLZJag(lcg(400, 16), 1000, 10, 3, 1)),
    ("huffman", lambda: rapi.compressHuffmanCanonical(TEXT)),
    ("sega", lambda: rapi.compressSegaChanSA(TEXT)),
    ("rnc", lambda: rapi.decompRNC(rnc_method2(), 100)),
]


EXPECTED = {
    "etc_rgb": "0ddce22daa2fd24275835fa5b04f5003",
    "etc_rgba": "f3fc7619d328a2f5f09d858dcfff3e6a",
    "etc_rgba1": "da92511f6d2ec62c68d4edc1b27c7992",
    "etc_rg": "990a62ca7cd1a102bc7dc0ce4a828dcd",
    "etc_rgs": "b7cc304c4c727bfa8243116886713d2d",
    "etc_short": "7e5e755906f22b9168d5d7696dbae80f",
    "pica": "828c1fd7fdf5eec58771b09511ede9ad",
    "pica_a4": "e7c1a504ed7c46c486c7f5dc2816ce29",
    "astc4": "a7714c41fe56ecda231ed81ec8935c09",
    "astc6": "d5d12bdb30388a06aecee39fe80f05f7",
    "astc8x5": "805053b2cc32d2506cfca3f9e92ab2a8",
    "astc12": "982a2c09e9bcc40149784a5675804741",
    "astc3d": "eb09636a59f9038f0db1c3d7d2d2cb29",
    "lzjag": "332fec40f7b3354c1e527e2c3b3a6eae",
    "lzjag10": "759bcb99942459122efe929c5c0a2c6f",
    "huffman": "1507423fa040865a67908a5559f8dec5",
    "sega": "2db8fdd6eb31bce2c3d4bba1c3221379",
    "rnc": "2ec4ca434b491252a640e67c29b62aca",
}


@pytest.mark.parametrize("name,run", CASES, ids=[c[0] for c in CASES])
def test_matches_openoesis(name, run):
    assert hashlib.md5(bytes(run())).hexdigest() == EXPECTED[name]
