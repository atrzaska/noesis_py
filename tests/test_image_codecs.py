"""ETC/EAC, PICA200 and ASTC decoders: openoesis' Rust unit tests (image_codecs/etc.rs,
astc.rs) ported to the noesis_py modules and the rapi functions."""
import numpy as np
import pytest

import rapi
from rapi import astc, etc


def u8(b):
    return np.frombuffer(bytes(b), dtype=np.uint8)


def pixels(out):
    return [tuple(out[i:i + 4]) for i in range(0, len(out), 4)]


# --- ETC (etc.rs) ---


def test_etc1_individual_block():
    # individual mode, both sub-blocks colour 0x8 (0x88), table 0, all indices 0 (+2)
    out = etc.decode(u8([0x88, 0x88, 0x88, 0x00, 0, 0, 0, 0]), 4, 4, etc.ETC1, False)
    assert all(p == (0x8a, 0x8a, 0x8a, 255) for p in pixels(out))


def test_etc1_differential_block():
    # differential, base 16 -> 0x84, delta +1 -> 17 -> 0x8c, no flip; table 1, index 3 (-17)
    out = etc.decode(u8([0x81, 0x81, 0x81, 0x26, 0xff, 0xff, 0xff, 0xff]), 4, 4, etc.RGB, False)
    for y in range(4):
        for x in range(4):
            v = 0x84 - 17 if x < 2 else 0x8c - 17
            assert pixels(out)[y * 4 + x] == (v, v, v, 255)


def test_eac_alpha_and_r11():
    # base 128, table 0 mul 1, all indices 7 (+14)
    block = u8([128, 0x10, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff])
    assert (etc._decodeEac8(block[None, :]) == 142).all()
    # 11-bit: 128 * 8 + 4 + 14 * 8 = 1140 -> (1140 << 5) + (1140 >> 6), high byte
    v = ((1140 << 5) + (1140 >> 6)) >> 8
    assert (etc._decodeEac11Hi(block[None, :], False) == v).all()
    out = etc.decode(block, 4, 4, etc.R, False)
    assert tuple(out[:4]) == (v, v, v, 255)


def test_pica_untile_roundtrip_layout():
    src = u8(b"".join(bytes([i]) * 8 for i in range(4)))
    d = etc.untilePICA200(src, 8, 8, 8, False).reshape(-1)
    for i in range(4):
        assert bytes(d[i * 8:i * 8 + 8]) == bytes([i]) * 8


def test_etc_wrapper_errors():
    with pytest.raises(RuntimeError, match="Bad image dimensions."):
        rapi.imageDecodeETC(bytes(8), 0, 4, "RGB")
    with pytest.raises(RuntimeError, match="Bad arguments."):
        rapi.imageDecodeETC(b"", 4, 4, "RGB")
    with pytest.raises(RuntimeError, match="ETC decoding error."):
        rapi.imageDecodeETC(bytes(8), 4, 4, "DXT1")
    with pytest.raises(RuntimeError, match="Bad data."):
        rapi.imageDecodePICA200ETC1(b"", 8, 8, 0)
    # unaligned PICA200 sizes: an all-zero image
    assert rapi.imageDecodePICA200ETC1(bytes(8), 4, 4, 0) == bytearray(64)


# --- ASTC (astc.rs) ---


def test_astc_void_extent_and_errors():
    # LDR void extent with all-ones coordinates: R 1.0, G 0.5, B 0, A 1.0
    b = (0xffff_ffff_ffff_fdfc).to_bytes(8, "little") + bytes([0xff, 0xff, 0x00, 0x80, 0x00, 0x00, 0xff, 0xff])
    out = astc.decode(u8(b), 4, 4, 1, 4, 4, 1)
    assert all(p == (255, 128, 0, 255) for p in pixels(out))
    # reserved block mode 0 -> error colour
    out = astc.decode(u8(bytes(16)), 4, 4, 1, 4, 4, 1)
    assert all(p == astc.MAGENTA for p in pixels(out))
    assert astc.decode(u8(bytes(16)), 13, 4, 1, 4, 4, 1) is None
    assert astc.decode(u8(bytes(16)), 4, 4, 1, 8, 4, 1) is None
    with pytest.raises(RuntimeError, match="ASTC decoding error."):
        rapi.imageDecodeASTC(bytes(16), 4, 4, 1, 8, 4, 1)
    with pytest.raises(RuntimeError, match="Bad image dimensions."):
        rapi.imageDecodeASTC(bytes(16), 4, 4, 1, 0, 4, 1)
    with pytest.raises(RuntimeError, match="Bad block dimensions."):
        rapi.imageDecodeASTC(bytes(16), 4, 0, 1, 4, 4, 1)
    with pytest.raises(RuntimeError, match="Bad arguments."):
        rapi.imageDecodeASTC(b"", 4, 4, 1, 4, 4, 1)


def test_astc_two_partition_block():
    # reference: texture2ddecoder (spec decoder, unorm8 by truncation) -> within 1
    expect = [
        55, 89, 97, 0, 68, 110, 120, 50, 83, 135, 147, 108, 93, 151, 165, 145, 101, 162, 177, 173, 107, 173, 189, 198, 72,
        117, 127, 65, 79, 127, 139, 90, 87, 140, 153, 121, 87, 140, 153, 121, 79, 127, 139, 90, 72, 117, 127, 65, 90,
        145, 159, 133, 77, 124, 136, 84, 62, 100, 109, 25, 89, 123, 29, 82, 89, 123, 29, 82, 89, 123, 29, 82, 55, 89, 97,
        0, 100, 137, 33, 94, 69, 111, 121, 53, 72, 117, 127, 65, 72, 117, 127, 65, 72, 117, 127, 65, 107, 173, 189, 198,
        107, 173, 189, 198, 107, 173, 189, 198, 107, 173, 189, 198, 107, 173, 189, 198, 107, 173, 189, 198, 72, 117, 127,
        65, 72, 117, 127, 65, 72, 117, 127, 65, 69, 111, 121, 53, 62, 100, 109, 25, 55, 89, 97, 0,
    ]
    out = astc.decode(u8(bytes.fromhex("2e4815b4d50b01aefd40658ffe0a641e")), 6, 6, 1, 6, 6, 1)
    assert all(abs(a - b) <= 1 for a, b in zip(out, expect))


def test_astc_unorm16_conversion():
    assert astc.UNORM16_TO_U8[0xffff] == 255
    assert astc.UNORM16_TO_U8[0] == 0
    assert astc.UNORM16_TO_U8[0x8080] == 128
    assert astc.UNORM16_TO_U8[257 * 3] == 3
