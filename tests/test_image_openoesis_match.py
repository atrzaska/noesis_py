"""rapi.imageEncodeDXT / imageDXTRemoveFlatFractionBlocks, the (un)tiling functions,
imageGaussianBlur and imageNormalMapFromHeightMap give the same bytes as openoesis (Rust,
engine-matched): MD5s of openoesis' output on these inputs (captured from openoesis main)."""
import hashlib

import pytest

import rapi


def pattern(w, h, ch=4):
    # deterministic, noisy enough to exercise PCA, refinement and partial blocks
    return bytes((x * 37 + y * 11 + c * 53 + (x * y * (c + 3)) % 29) % 256
                 for y in range(h) for x in range(w) for c in range(ch))

def fraction_blocks(size):
    # colour blocks with endpoints in both orders, most using only indices 2 and 3
    out = bytearray()
    for i in range(24):
        c = pattern(4, 1, 1)[:2] if i % 3 else bytes([i * 9 % 256, i * 31 % 256])
        ends = bytes([i * 13 % 256, i * 7 % 256]) + c if i % 2 else c + bytes([i * 13 % 256, i * 7 % 256])
        masks = (0xaa, 0xff, 0xbb, 0xfa, 0xaf, 0xea)
        out += bytes(size - 8) + ends + bytes(masks[(i + k) % 6] if i % 5 else 0xa8 for k in range(4))
    return bytes(out)


CASES = [
    ("dxt1", lambda: rapi.imageEncodeDXT(pattern(30, 22), 4, 30, 22, 0)),
    ("dxt3", lambda: rapi.imageEncodeDXT(pattern(30, 22), 4, 30, 22, 0x33545844)),
    ("dxt5", lambda: rapi.imageEncodeDXT(pattern(30, 22), 4, 30, 22, 1)),
    ("ati1", lambda: rapi.imageEncodeDXT(pattern(30, 22, 3), 3, 30, 22, 2)),
    ("ati2", lambda: rapi.imageEncodeDXT(pattern(30, 22, 2), 2, 30, 22, 0x32495441)),
    ("flat1", lambda: rapi.imageDXTRemoveFlatFractionBlocks(fraction_blocks(8), 3)),
    ("flat5", lambda: rapi.imageDXTRemoveFlatFractionBlocks(fraction_blocks(16), 5)),
    ("morton", lambda: rapi.imageToMortonOrder(pattern(12, 5, 3), 12, 5, 3, 2)),
    ("u360", lambda: rapi.imageUntile360Raw(pattern(40, 24, 3), 40, 24, 3)),
    ("ps2_4", lambda: rapi.imageTwiddlePS2(pattern(128, 128, 1)[:8192], 128, 128, 4)),
    ("ps2_16", lambda: rapi.imageUntwiddlePS2(pattern(64, 64, 2), 64, 64, -16)),
    ("ps2_32", lambda: rapi.imageTwiddlePS2(pattern(64, 32), 64, 32, 32)),
    ("psp", lambda: rapi.imageTwiddlePSP(pattern(20, 10, 2), 20, 10, 16)),
    ("blur", lambda: rapi.imageGaussianBlur(pattern(13, 9), 13, 9, 1.5)),
    ("sharpen", lambda: rapi.imageGaussianBlur(pattern(13, 9), 13, 9, -0.8)),
    ("normals", lambda: rapi.imageNormalMapFromHeightMap(pattern(11, 7), 11, 7, -2.0, 1.5, 3)),
]


EXPECTED = {
    "dxt1": "e03145a700bea9398cfaca4d3ea51596",
    "dxt3": "786cb6d56c69ba99471b7a20c3f74fe9",
    "dxt5": "9462d99dbad628aa79a860dcf883bb94",
    "ati1": "197d9bf5f72aeb13f7c1f320afcee97b",
    "ati2": "d5df0dcb99ebf31f8143760b4554c51a",
    "flat1": "58169c3a2e590f72c9b8c6d3121e8cf2",
    "flat5": "099f182ae5c4bd322e9f51cd98088fe7",
    "morton": "aa8eed1b95530296fd4942c6096233b3",
    "u360": "1fd34f4fccfbe8dc5f1d599e9723874a",
    "ps2_4": "5a34d90910d3533e8814339d0d15f732",
    "ps2_16": "df8f0bc076b461708736a30140178b92",
    "ps2_32": "bbba3d819a6763bf94d3543935c70b0f",
    "psp": "3f98ac3e9712a0cc67587f93c1bf7fc1",
    "blur": "99749baaa379dcf333b9ea889f190832",
    "sharpen": "87ab20015aaed658a60ecbcc7a73e55f",
    "normals": "9772aaf5124bc2ae496d578aca03f658",
}


@pytest.mark.parametrize("name,fn", CASES, ids=[c[0] for c in CASES])
def test_matches_openoesis(name, fn):
    out = fn()
    assert type(out) is bytearray
    assert hashlib.md5(bytes(out)).hexdigest() == EXPECTED[name]
