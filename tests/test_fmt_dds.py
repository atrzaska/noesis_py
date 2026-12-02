"""DDS Image (lib/plugins/fmt_dds.py, openoesis' bundled plugin): the reader's pixel formats,
mips and cube maps, and the writer (A8R8G8B8, or the texture being written in its own format).
Ported from openoesis' tests/test_fmt_dds.py."""
import struct

import pytest

import noesis
import rapi
from inc_noesis import NoeTexture
import exporter
from util import textures

import fmt_dds


@pytest.fixture(autouse=True)
def plugins(image_plugins):
    return image_plugins


def builtin(data, ext=".dds"):
    t = textures.loadByHandler(data, ext)
    return None if t is None else (t.width, t.height, bytes(t.pixelData))


def dds(width, height, fourcc=0, bits=0, masks=(0, 0, 0, 0), alpha=False, dxgi=None, mips=1, caps2=0, misc=0,
        pfFlags=None):
    """A DDS header (plus a DX10 header with `dxgi`)."""
    if dxgi is not None:
        fourcc = noesis.FOURCC_DX10
    if pfFlags is None:
        pfFlags = (4 if fourcc else 0x40) | (1 if alpha else 0)
    flags = 0x1007 | (0x20000 if mips > 1 else 0)
    header = b"DDS " + struct.pack("<7I", 124, flags, height, width, 0, 0, mips) + bytes(44)
    header += struct.pack("<8I", 32, pfFlags, fourcc, bits, *masks) + struct.pack("<5I", 0x1000, caps2, 0, 0, 0)
    if dxgi is not None:
        header += struct.pack("<5I", dxgi, 3, misc, 1, 0)
    return header


def test_dds_uncompressed():
    bgra = bytes([30, 20, 10, 40, 0, 0, 255, 255])  # 2x1: (10, 20, 30, 40), red
    argb = (0xFF0000, 0xFF00, 0xFF, 0xFF000000)
    assert builtin(dds(2, 1, bits=32, masks=argb, alpha=True) + bgra, ".dds") == \
        (2, 1, bytes([10, 20, 30, 40, 255, 0, 0, 255]))
    # without the alpha flag the fourth byte is padding: opaque
    assert builtin(dds(2, 1, bits=32, masks=argb) + bgra, ".dds") == (2, 1, bytes([10, 20, 30, 255, 255, 0, 0, 255]))
    assert builtin(dds(2, 1, bits=24, masks=argb[:3] + (0,)) + bgra[:3] + bgra[4:7], ".dds") == \
        (2, 1, bytes([10, 20, 30, 255, 255, 0, 0, 255]))


# one 4x4 block of arbitrary data per format: the DDS reader must hand it to imageDecodeDXT
# with the right format
BLOCK8 = bytes(range(8))
BLOCK16 = bytes([0x40]) + bytes(range(1, 16))  # BC7 mode 6


@pytest.mark.parametrize("fourcc,block,expect", [
    (noesis.FOURCC_DXT1, BLOCK8, noesis.FOURCC_DXT1),
    (noesis.FOURCC_DXT3, BLOCK16, noesis.FOURCC_DXT3),
    (noesis.FOURCC_DXT5, BLOCK16, noesis.FOURCC_DXT5),
    (noesis.FOURCC_ATI1, BLOCK8, noesis.FOURCC_ATI1),
    (noesis.FOURCC_ATI2, BLOCK16, noesis.FOURCC_ATI2),
    (struct.unpack("<I", b"BC4U")[0], BLOCK8, noesis.FOURCC_ATI1),
    (struct.unpack("<I", b"BC5U")[0], BLOCK16, noesis.FOURCC_ATI2),
])
def test_dds_fourcc(fourcc, block, expect):
    assert builtin(dds(4, 4, fourcc) + block, ".dds") == (4, 4, bytes(rapi.imageDecodeDXT(block, 4, 4, expect)))


@pytest.mark.parametrize("dxgi,block,expect", [
    (71, BLOCK8, noesis.FOURCC_BC1), (72, BLOCK8, noesis.FOURCC_BC1),
    (74, BLOCK16, noesis.FOURCC_BC2), (77, BLOCK16, noesis.FOURCC_BC3),
    (80, BLOCK8, noesis.FOURCC_BC4), (83, BLOCK16, noesis.FOURCC_BC5),
    (95, BLOCK16, noesis.FOURCC_BC6H), (96, BLOCK16, noesis.FOURCC_BC6S),
    (98, BLOCK16, noesis.FOURCC_BC7), (99, BLOCK16, noesis.FOURCC_BC7),
])
def test_dds_dx10_block_formats(dxgi, block, expect):
    assert builtin(dds(4, 4, dxgi=dxgi) + block, ".dds") == (4, 4, bytes(rapi.imageDecodeDXT(block, 4, 4, expect)))


@pytest.mark.parametrize("dxgi,block,expect,flags", [
    (79, BLOCK8, noesis.FOURCC_BC4, 0), (81, BLOCK8, noesis.FOURCC_BC4, 2),  # BC4 TYPELESS, SNORM
    (82, BLOCK16, noesis.FOURCC_BC5, 0), (84, BLOCK16, noesis.FOURCC_BC5, 2),  # BC5 TYPELESS, SNORM
])
def test_dds_dx10_typeless_and_signed_bc4_bc5(dxgi, block, expect, flags):
    got = builtin(dds(4, 4, dxgi=dxgi) + block, ".dds")
    assert got == (4, 4, bytes(rapi.imageDecodeDXT(block, 4, 4, expect, 0.0, flags)))
    if flags:
        assert got != (4, 4, bytes(rapi.imageDecodeDXT(block, 4, 4, expect)))


@pytest.mark.parametrize("header", [dict(fourcc=noesis.FOURCC_ATI2), dict(dxgi=83), dict(dxgi=84)])
def test_dds_ati2_no_normalize(header):
    """setPreviewOption("ddsati2nonorm") / -ddsati2nonorm: ATI2/BC5 as plain red/green."""
    data = dds(4, 4, **header) + BLOCK16
    signed = 2 if header.get("dxgi") == 84 else 0
    normal = bytes(rapi.imageDecodeDXT(BLOCK16, 4, 4, noesis.FOURCC_ATI2, 0.0, signed))
    plain = bytes(rapi.imageDecodeDXT(BLOCK16, 4, 4, noesis.FOURCC_ATI2, 0.0, 1 | signed))
    assert normal != plain
    try:
        assert builtin(data, ".dds")[2] == normal
        rapi.setPreviewOption("ddsAti2NoNorm", "1")
        assert builtin(data, ".dds")[2] == plain
        rapi.setPreviewOption("ddsati2nonorm", "0")
        noesis.this.invokedOptions["-ddsati2nonorm"] = None
        assert builtin(data, ".dds")[2] == plain
    finally:
        for key in [k for k in rapi.this.previewOptions if k.lower() == "ddsati2nonorm"]:
            del rapi.this.previewOptions[key]
        noesis.this.invokedOptions.pop("-ddsati2nonorm", None)


@pytest.mark.parametrize("dxgi,pixels,expect", [
    (28, bytes([10, 20, 30, 40]), bytes([10, 20, 30, 40])),    # R8G8B8A8_UNORM
    (29, bytes([10, 20, 30, 40]), bytes([10, 20, 30, 40])),    # R8G8B8A8_UNORM_SRGB
    (87, bytes([30, 20, 10, 40]), bytes([10, 20, 30, 40])),    # B8G8R8A8_UNORM
    (88, bytes([30, 20, 10, 40]), bytes([10, 20, 30, 255])),   # B8G8R8X8_UNORM
])
def test_dds_dx10_uncompressed(dxgi, pixels, expect):
    assert builtin(dds(1, 1, dxgi=dxgi) + pixels, ".dds") == (1, 1, expect)


def test_dds_unsupported_and_bad():
    assert builtin(dds(1, 1, dxgi=20) + bytes(16), ".dds") is None  # D32_FLOAT_S8X24_UINT
    assert builtin(dds(4, 4)[:140], ".dds") is None                 # DX10 flag, truncated header
    assert builtin(dds(4, 4, struct.unpack("<I", b"ZZZZ")[0]) + BLOCK8, ".dds") is None
    assert builtin(b"DDS " + bytes(20), ".dds") is None



# 1.0, 0.5, 0.25 packed by hand: R11G11B10 (5-bit exponents, bias 15) and RGB9E5 (shared exponent)
R11G11B10 = 960 | 896 << 11 | 416 << 22
RGB9E5 = 256 | 128 << 9 | 64 << 18 | 16 << 27


@pytest.mark.parametrize("dxgi,pixel,expect", [
    (2, struct.pack("<4f", 1.0, 0.5, 0.25, 0.5), (255, 127, 63, 127)),    # R32G32B32A32_FLOAT
    (6, struct.pack("<3f", 0.5, 1.0, 0.0), (127, 255, 0, 255)),           # R32G32B32_FLOAT
    (10, struct.pack("<4e", 1.0, 0.5, 0.0, 1.0), (255, 127, 0, 255)),     # R16G16B16A16_FLOAT
    (11, struct.pack("<4H", 65535, 0, 65535, 0), (255, 0, 255, 0)),       # R16G16B16A16_UNORM
    (16, struct.pack("<2f", 0.25, 2.0), (63, 255, 0, 255)),               # R32G32_FLOAT (clamped)
    (24, struct.pack("<I", 1023 | 1023 << 20 | 3 << 30), (255, 0, 255, 255)),  # R10G10B10A2_UNORM
    (26, struct.pack("<I", R11G11B10), (255, 127, 63, 255)),              # R11G11B10_FLOAT
    (34, struct.pack("<2e", 0.5, 1.0), (127, 255, 0, 255)),               # R16G16_FLOAT
    (35, struct.pack("<2H", 0, 65535), (0, 255, 0, 255)),                 # R16G16_UNORM
    (41, struct.pack("<f", 0.25), (63, 0, 0, 255)),                       # R32_FLOAT
    (49, bytes([255, 0]), (255, 0, 0, 255)),                              # R8G8_UNORM
    (54, struct.pack("<e", 1.0), (255, 0, 0, 255)),                       # R16_FLOAT
    (56, struct.pack("<H", 65535), (255, 0, 0, 255)),                     # R16_UNORM
    (61, bytes([200]), (200, 0, 0, 255)),                                 # R8_UNORM
    (65, bytes([128]), (0, 0, 0, 128)),                                   # A8_UNORM
    (67, struct.pack("<I", RGB9E5), (255, 127, 63, 255)),                 # R9G9B9E5_SHAREDEXP
    (85, struct.pack("<H", 31), (0, 0, 255, 255)),                        # B5G6R5_UNORM
    (86, struct.pack("<H", 0x8000 | 31 << 10), (255, 0, 0, 255)),         # B5G5R5A1_UNORM
    (115, struct.pack("<H", 0xF00F), (0, 0, 255, 255)),                   # B4G4R4A4_UNORM
])
def test_dds_dx10_float_and_other_uncompressed_formats(dxgi, pixel, expect):
    assert builtin(dds(1, 1, dxgi=dxgi) + pixel, ".dds") == (1, 1, bytes(expect))


@pytest.mark.parametrize("d3dfmt,pixel,expect", [
    (113, struct.pack("<4e", 1.0, 0.5, 0.0, 1.0), (255, 127, 0, 255)),    # A16B16G16R16F
    (116, struct.pack("<4f", 0.25, 0.5, 1.0, 1.0), (63, 127, 255, 255)),  # A32B32G32R32F
    (111, struct.pack("<e", 0.5), (127, 0, 0, 255)),                      # R16F
    (36, struct.pack("<4H", 0, 65535, 0, 65535), (0, 255, 0, 255)),       # A16B16G16R16
])
def test_dds_d3dformat_fourccs(d3dfmt, pixel, expect):
    assert builtin(dds(1, 1, d3dfmt) + pixel, ".dds") == (1, 1, bytes(expect))


def test_dds_luminance_and_alpha():
    l8 = dds(1, 1, bits=8, masks=(0xFF, 0, 0, 0), pfFlags=0x20000)
    assert builtin(l8 + bytes([90]), ".dds") == (1, 1, bytes([90, 90, 90, 255]))
    a8 = dds(1, 1, bits=8, masks=(0, 0, 0, 0xFF), pfFlags=0x2)
    assert builtin(a8 + bytes([90]), ".dds") == (1, 1, bytes([0, 0, 0, 90]))
    r5g6b5 = dds(1, 1, bits=16, masks=(0xF800, 0x07E0, 0x001F, 0))
    assert builtin(r5g6b5 + struct.pack("<H", 0xF800), ".dds") == (1, 1, bytes([255, 0, 0, 255]))


def texture(data):
    return textures.loadByHandler(data, ".dds")


def test_dds_mips():
    # R8G8B8A8 4x4, 2x2, 1x1: one colour per level
    levels = [bytes([10, 20, 30, 40]) * 16, bytes([50, 60, 70, 80]) * 4, bytes([90, 100, 110, 120])]
    t = texture(dds(4, 4, dxgi=28, mips=3) + b"".join(levels))
    assert (t.width, t.height, t.mipCount, t.flags) == (4, 4, 3, 0)
    assert bytes(t.pixelData) == b"".join(levels)
    # BC1 8x8 -> 1x1: mips below 4x4 still take a whole block and are cropped
    blocks = [BLOCK8 * 4, BLOCK8, BLOCK8, BLOCK8]
    t = texture(dds(8, 8, noesis.FOURCC_DXT1, mips=4) + b"".join(blocks))
    one = bytes(rapi.imageDecodeDXT(BLOCK8, 4, 4, noesis.FOURCC_DXT1))
    assert t.mipCount == 4 and len(t.pixelData) == (64 + 16 + 4 + 1) * 4
    assert bytes(t.pixelData[-4:]) == one[:4]           # 1x1: the block's first texel
    assert bytes(t.pixelData[-20:-4]) == one[:8] + one[16:24]  # 2x2: its top left corner
    # a truncated chain keeps the complete levels
    t = texture(dds(4, 4, dxgi=28, mips=3) + levels[0] + levels[1])
    assert t.mipCount == 2 and bytes(t.pixelData) == levels[0] + levels[1]
    # a mip count of 0 still means one level
    assert texture(dds(1, 1, dxgi=28, mips=0) + levels[2]).mipCount == 0


def test_dds_cube_maps():
    faces = [bytes([i * 40, 0, 0, 255]) for i in range(6)]
    # DDSCAPS2_CUBEMAP and all six face bits
    argb = (0xFF0000, 0xFF00, 0xFF, 0xFF000000)
    bgra = b"".join(bytes([f[2], f[1], f[0], f[3]]) for f in faces)
    t = texture(dds(1, 1, bits=32, masks=argb, alpha=True, caps2=0xFE00) + bgra)
    assert t.flags == noesis.NTEXFLAG_CUBEMAP and bytes(t.pixelData) == b"".join(faces)
    # DX10: the TEXTURECUBE misc flag, faces each with their mips
    mips = [bytes([i, 1, 2, 3]) * 4 + bytes([i, 4, 5, 6]) for i in range(6)]
    t = texture(dds(2, 2, dxgi=28, mips=2, misc=4) + b"".join(mips))
    assert (t.flags, t.mipCount) == (noesis.NTEXFLAG_CUBEMAP, 2) and bytes(t.pixelData) == b"".join(mips)
    # missing faces: not loaded
    assert texture(dds(1, 1, dxgi=28, misc=4) + faces[0]) is None


def test_registration_and_type_check():
    (h,) = [h for h in noesis.this.plugins if h.name == "DDS Image"]
    assert h.extensions == [".dds"] and h.loadRGBA and h.writeRGBA
    head = dds(4, 4, noesis.FOURCC_DXT1)
    assert fmt_dds.ddsCheckType(head + BLOCK8) == 1
    assert fmt_dds.ddsCheckType(head) == 0                                  # 0x80 bytes: too short
    assert fmt_dds.ddsCheckType(dds(0x100001, 4) + BLOCK8) == 0             # too wide
    assert fmt_dds.ddsCheckType(b"XDS " + head[4:] + BLOCK8) == 0
    assert texture(head + BLOCK8).name == "ddsout"


def header(data):
    return dict(zip(("magic", "size", "flags", "height", "width", "pitch", "depth", "mips"),
                    struct.unpack_from("<4s7I", data))) | dict(
        zip(("pfSize", "pfFlags", "fourcc", "bits", "r", "g", "b", "a", "caps", "caps2"), struct.unpack_from("<10I", data, 76)))


def test_write_rgba(tmp_path):
    rgba = bytes([10, 20, 30, 40, 50, 60, 70, 80])
    out = tmp_path / "a.dds"
    assert textures.writeRGBA(str(out), rgba, 2, 1)
    data = out.read_bytes()
    h = header(data)
    assert (h["magic"], h["size"], h["flags"], h["height"], h["width"], h["mips"]) == (b"DDS ", 124, 0x1007, 1, 2, 0)
    assert (h["pfSize"], h["pfFlags"], h["fourcc"], h["bits"]) == (32, 0x41, 0, 32)
    assert (h["r"], h["g"], h["b"], h["a"], h["caps"], h["caps2"]) == (0xFF0000, 0xFF00, 0xFF, 0xFF000000, 0x1002, 0)
    assert len(data) == 128 + 8 and data[128:] == bytes([30, 20, 10, 40, 70, 60, 50, 80])
    assert builtin(data) == (2, 1, rgba)


def test_write_texture_formats(tmp_path):
    out = str(tmp_path / "t.dds")
    # DXT1 stays compressed, with its mips
    blocks = BLOCK8 * 4 + BLOCK8
    tex = NoeTexture("t", 8, 8, blocks, noesis.NOESISTEX_DXT1)
    tex.setMipCount(2)
    assert noesis.saveImageRGBA(out, tex)
    data = open(out, "rb").read()
    h = header(data)
    assert (h["flags"], h["mips"], h["pfFlags"], h["fourcc"], h["caps"]) == (0x21007, 2, 4, noesis.FOURCC_DXT1, 0x40100A)
    assert data[128:] == blocks
    assert texture(data).mipCount == 2
    # RGB24 as 24-bit BGR; a cube map flag sets the cube map caps
    tex = NoeTexture("t", 1, 1, bytes([1, 2, 3]), noesis.NOESISTEX_RGB24)
    tex.setFlags(noesis.NTEXFLAG_CUBEMAP)
    assert noesis.saveImageRGBA(out, tex)
    data = open(out, "rb").read()
    h = header(data)
    assert (h["pfFlags"], h["bits"], h["a"], h["caps2"]) == (0x40, 24, 0, 0xFE00) and data[128:] == bytes([3, 2, 1])
    # HDR data goes out as DX10 float
    tex = NoeTexture("t", 1, 1, bytes(4), noesis.NOESISTEX_RGBA32)
    floats = struct.pack("<3f", 0.25, 0.5, 1.0)
    tex.setHDRData(bytearray(floats), noesis.kNHDRTF_RGB_F96, 0)
    assert noesis.saveImageRGBA(out, tex)
    data = open(out, "rb").read()
    assert header(data)["fourcc"] == noesis.FOURCC_DX10
    assert struct.unpack_from("<5I", data, 128) == (6, 3, 0, 1, 0) and data[148:] == floats
    assert builtin(data) == (1, 1, bytes([63, 127, 255, 255]))
    # through the app export path too
    assert exporter.exportTextures([NoeTexture("t", 1, 1, bytes([1, 2, 3, 4]), noesis.NOESISTEX_RGBA32)], out)
    assert builtin(open(out, "rb").read()) == (1, 1, bytes([1, 2, 3, 4]))
