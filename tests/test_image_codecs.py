"""ETC/EAC, PICA200 and ASTC decoders: openoesis' Rust unit tests (image_codecs/etc.rs,
astc.rs) ported to the noesis_py modules and the rapi functions."""
import numpy as np
import pytest

import rapi
from rapi import etc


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
