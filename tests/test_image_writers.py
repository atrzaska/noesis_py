"""rapi.imageGetDDSFromDXT / imageGetTGAFromRGBA32 / imageWritePNGBuffer (parsed back) and
imageGetTexRGBA / imageGetTexRGBAFloat."""
import struct
import zlib

import pytest

import noesis
import rapi
from inc_noesis import NoeTexture

QUAD = bytes([255, 0, 0, 255, 0, 255, 0, 128, 0, 0, 255, 255, 255, 255, 255, 0])


def test_dds_from_dxt():
    blocks = bytes(range(16))
    dds = rapi.imageGetDDSFromDXT(blocks, 8, 4, 1, noesis.FOURCC_DXT1)
    assert type(dds) is bytearray
    assert dds[:4] == b"DDS " and len(dds) == 128 + 16
    size, flags, height, width = struct.unpack_from("<4I", dds, 4)
    assert (size, height, width) == (124, 4, 8)
    assert flags & 0x1007 == 0x1007  # caps, height, width, pixelformat
    pf_size, pf_flags, fourcc = struct.unpack_from("<3I", dds, 76)
    assert (pf_size, pf_flags, fourcc) == (32, 4, noesis.FOURCC_DXT1)
    assert dds[128:] == blocks
    # NOESISTEX values map to their FOURCCs; mips set the mipmap flags and count
    dds = rapi.imageGetDDSFromDXT(blocks, 4, 4, 3, noesis.NOESISTEX_DXT5)
    assert struct.unpack_from("<I", dds, 84)[0] == noesis.FOURCC_DXT5
    assert struct.unpack_from("<I", dds, 28)[0] == 3
    assert struct.unpack_from("<I", dds, 8)[0] & 0x20000
    # BC4/BC5/BC7 go through a DX10 header with the DXGI format
    dds = rapi.imageGetDDSFromDXT(blocks, 4, 4, 1, noesis.FOURCC_ATI2)
    assert struct.unpack_from("<I", dds, 84)[0] == noesis.FOURCC_DX10
    assert struct.unpack_from("<5I", dds, 128) == (0x53, 3, 0, 1, 0)
    assert dds[148:] == blocks
    assert struct.unpack_from("<I", rapi.imageGetDDSFromDXT(blocks, 4, 4, 1, noesis.FOURCC_BC7), 128)[0] == 0x62
    with pytest.raises(RuntimeError, match="Error creating DDS from DXT."):
        rapi.imageGetDDSFromDXT(blocks, 4, 4, 1, 0x12345678)
    with pytest.raises(RuntimeError, match="Bad params."):
        rapi.imageGetDDSFromDXT(blocks, 0, 4, 1, noesis.FOURCC_DXT1)


def test_tga_from_rgba32():
    tga = rapi.imageGetTGAFromRGBA32(QUAD, 2, 2)
    assert type(tga) is bytearray
    id_len, cmap, kind = tga[0], tga[1], tga[2]
    width, height, bpp, desc = struct.unpack_from("<HHBB", tga, 12)
    assert (id_len, cmap, kind, width, height, bpp) == (0, 0, 2, 2, 2, 32)
    assert len(tga) == 18 + 16
    # bottom-up BGRA
    rows = [tga[18 + 8:18 + 16], tga[18:18 + 8]] if not desc & 0x20 else [tga[18:26], tga[26:34]]
    pixels = bytes(b for row in rows for i in range(0, 8, 4) for b in (row[i + 2], row[i + 1], row[i], row[i + 3]))
    assert pixels == QUAD
    with pytest.raises(RuntimeError, match="Error creating TGA"):
        rapi.imageGetTGAFromRGBA32(QUAD[:12], 2, 2)


def read_png(data):
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    pos, chunks = 8, {}
    idat = b""
    while pos < len(data):
        length, kind = struct.unpack_from(">I4s", data, pos)
        body = data[pos + 8:pos + 8 + length]
        crc = struct.unpack_from(">I", data, pos + 8 + length)[0]
        assert zlib.crc32(kind + body) & 0xFFFFFFFF == crc
        if kind == b"IDAT":
            idat += body
        else:
            chunks[kind] = body
        pos += 12 + length
    assert b"IEND" in chunks
    width, height, depth, colour = struct.unpack_from(">IIBB", chunks[b"IHDR"])
    assert (depth, colour) == (8, 6)
    raw = zlib.decompress(idat)
    stride = width * 4
    out, prev = bytearray(), bytearray(stride)
    for y in range(height):
        f = raw[y * (stride + 1)]
        line = bytearray(raw[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
        for i in range(stride):
            a = line[i - 4] if i >= 4 else 0
            b = prev[i]
            c = prev[i - 4] if i >= 4 else 0
            if f == 1:
                line[i] = (line[i] + a) & 255
            elif f == 2:
                line[i] = (line[i] + b) & 255
            elif f == 3:
                line[i] = (line[i] + (a + b) // 2) & 255
            elif f == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                line[i] = (line[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        out += line
        prev = line
    return width, height, bytes(out)


def test_write_png_buffer():
    png = rapi.imageWritePNGBuffer(QUAD, 2, 2)
    assert type(png) is bytearray
    assert read_png(bytes(png)) == (2, 2, QUAD)
    img = bytes((x * 13 + y * 7 + c * 50) % 256 for y in range(9) for x in range(11) for c in range(4))
    assert read_png(bytes(rapi.imageWritePNGBuffer(img, 11, 9))) == (11, 9, img)
    with pytest.raises(RuntimeError, match="Bad params."):
        rapi.imageWritePNGBuffer(QUAD, 0, 2)


def test_write_png_buffer_matches_libpng_125():
    """Sizes and CRCs of the files libpng 1.2.5 + zlib 1.2.1 write for the same pixels, driven
    like Noesis_PNG_WriteToMemory (openoesis' filters.rs png_matches_libpng_125)."""
    import zlib

    for w, h, size, crc in ((64, 64, 3852, 0x6f7eb251), (300, 90, 20694, 0xbf8ff44b)):
        rgba = bytes((((x ^ y) & 255) // (c + 1)) if (x * y) % 7 else ((x * 31 + y * 17 + c * 5) & 255)
                     for y in range(h) for x in range(w) for c in range(4))
        png = bytes(rapi.imageWritePNGBuffer(rgba, w, h))
        assert (len(png), zlib.crc32(png)) == (size, crc), (w, h)
        assert read_png(png) == (w, h, rgba)


# --- imageGetTexRGBA / imageGetTexRGBAFloat -----------------------------------------------


def test_get_tex_rgba():
    tex = NoeTexture("t", 2, 2, QUAD, noesis.NOESISTEX_RGBA32)
    out = rapi.imageGetTexRGBA(tex)
    assert type(out) is bytearray and out == bytearray(QUAD)
    rgb = bytes(b for i in range(4) for b in QUAD[i * 4:i * 4 + 3])
    out = rapi.imageGetTexRGBA(NoeTexture("t", 2, 2, rgb, noesis.NOESISTEX_RGB24))
    assert out == bytearray(b for i in range(4) for b in QUAD[i * 4:i * 4 + 3] + b"\xff")
    dxt = struct.pack("<HHI", 0xF800, 0, 0)
    out = rapi.imageGetTexRGBA(NoeTexture("t", 4, 4, dxt, noesis.NOESISTEX_DXT1))
    assert out == bytearray([255, 0, 0, 255] * 16)
    with pytest.raises(RuntimeError, match="Invalid texture object."):
        rapi.imageGetTexRGBA("nope")


def test_get_tex_rgba_float():
    tex = NoeTexture("t", 2, 2, QUAD, noesis.NOESISTEX_RGBA32)
    data, hdr = rapi.imageGetTexRGBAFloat(tex)
    assert type(data) is bytearray and hdr is False
    assert struct.unpack("<16f", data) == pytest.approx([b / 255.0 for b in QUAD])
    # scale and bias, rgb only
    data, _ = rapi.imageGetTexRGBAFloat(tex, 2 | 4)
    assert len(data) == 4 * 3 * 4
    assert struct.unpack("<3f", data[:12]) == pytest.approx([1.0, -1.0, -1.0])
    # normalize
    tex2 = NoeTexture("t", 1, 1, bytes([255, 255, 0, 255]), noesis.NOESISTEX_RGBA32)
    data, _ = rapi.imageGetTexRGBAFloat(tex2, noesis.TEXRGBAFLOAT_FLAG_NORMALIZE)
    v = struct.unpack("<4f", data)
    assert v[0] == pytest.approx(math_sqrt_half()) and v[1] == pytest.approx(math_sqrt_half()) and v[2] == 0.0
    # offset into the pixel data
    data, _ = rapi.imageGetTexRGBAFloat(NoeTexture("t", 1, 1, bytes(4) + QUAD[:4], noesis.NOESISTEX_RGBA32), 0, 4)
    assert struct.unpack("<4f", data) == pytest.approx([1.0, 0.0, 0.0, 1.0])
    with pytest.raises(RuntimeError, match="Invalid texture object."):
        rapi.imageGetTexRGBAFloat(None)


def test_get_tex_rgba_float_hdr():
    tex = NoeTexture("t", 1, 1, bytes(4), noesis.NOESISTEX_RGBA32)
    tex.setHDRData(struct.pack("<4f", 2.0, 0.5, -1.0, 1.0), noesis.kNHDRTF_RGBA_F128, 0)
    data, hdr = rapi.imageGetTexRGBAFloat(tex)
    assert hdr is True
    assert struct.unpack("<4f", data) == pytest.approx([2.0, 0.5, -1.0, 1.0])
    # NOHDR uses the 8-bit pixels instead
    data, hdr = rapi.imageGetTexRGBAFloat(tex, 1)
    assert hdr is False and struct.unpack("<4f", data) == (0.0, 0.0, 0.0, 0.0)


def math_sqrt_half():
    return 0.5 ** 0.5
