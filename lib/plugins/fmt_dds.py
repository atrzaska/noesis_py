"""DDS Image (.dds), as noesis.dll reads and writes it (openoesis' bundled
python/openoesis/plugins/fmt_dds.py, unchanged but for this docstring: the decoding is
rapi.imageDecodeDXT / imageDecodeRaw, numpy in noesis_py, BC6H/BC7 in rapi/bc67.py).

Type check (1800168b0): more than 0x80 bytes, "DDS " and width and height up to 0x100000.

Reading: block compressed (DXT1-5, ATI1/ATI2/BC4U/BC5U FourCCs, and DX10 BC1-BC7, BC4/BC5
SNORM read as signed and TYPELESS as UNORM), DX10
uncompressed and float formats, D3DFORMAT FourCCs of DX9 float/16-bit files, and masked
8/16/24/32-bit RGB(A), luminance and alpha pixel formats, decoded to RGBA32 through
rapi.imageDecodeDXT / imageDecodeRaw. pixelData holds every face's mip chain in DDS order
(face 0 mips 0..n, face 1 ...), each level RGBA32; setMipCount is called for more than one
level and cube maps (DDSCAPS2_CUBEMAP or the DX10 TEXTURECUBE flag) get NTEXFLAG_CUBEMAP.
Unlike the engine (which keeps DXT data compressed in the texture) everything is decoded.
The texture is named "ddsout". ATI2/BC5 is a normal map (Z derived, renormalized) unless
setPreviewOption("ddsati2nonorm") or -ddsati2nonorm asked for plain red/green.

Writing (180017c90): with the texture being written (noesis.saveImageRGBA and the like), its
own data: HDR data as a DX10 header (kNHDRTF_RGB_F96 -> R32G32B32_FLOAT, RGBA_F128 ->
R32G32B32A32_FLOAT, Lum_F32 -> R32_FLOAT, RGBA_F64 -> R16G16B16A16_FLOAT), else DXT1/3/5 as
FourCC, RGB24 as 24-bit and RGBA32 as 32-bit masked BGR(A), all mips (mip count and the
complex/mipmap caps when it has more than one) and cube map caps. Anything else, or raw RGBA
without a texture: an uncompressed A8R8G8B8 file. -ddsnohdr leaves the HDR data out (the
texture's pixel data is written).
"""
import struct

import noesis
import rapi
import inc_noesis

from openoesis import plugin


def registerNoesisTypes():
    handle = noesis.register("DDS Image", ".dds")
    noesis.setHandlerTypeCheck(handle, ddsCheckType)
    noesis.setHandlerLoadRGBA(handle, ddsLoadRGBA)
    noesis.setHandlerWriteRGBA(handle, ddsWriteRGBA)
    return 1


def ddsCheckType(data):
    if len(data) <= 0x80 or bytes(data[:4]) != b"DDS ":
        return 0
    height, width = struct.unpack_from("<II", data, 12)
    return 1 if height <= 0x100000 and width <= 0x100000 else 0


# DX10 header DXGI formats: block compressed ones as rapi.imageDecodeDXT formats, the rest as
# rapi.imageDecodeRaw formats (channels from the lowest bits up; float channels are clamped to
# 0..1, missing colour channels are 0 and a missing alpha is 1, as imageDecodeRaw does) with
# their bytes per pixel. sRGB variants decode like the linear ones.
_DXGI_BLOCK = {
    71: "FOURCC_BC1", 72: "FOURCC_BC1", 74: "FOURCC_BC2", 75: "FOURCC_BC2",
    77: "FOURCC_BC3", 78: "FOURCC_BC3", 79: "FOURCC_BC4", 80: "FOURCC_BC4", 81: "FOURCC_BC4",
    82: "FOURCC_BC5", 83: "FOURCC_BC5", 84: "FOURCC_BC5",
    95: "FOURCC_BC6H", 96: "FOURCC_BC6S", 98: "FOURCC_BC7", 99: "FOURCC_BC7",
}
# BC4_SNORM and BC5_SNORM: read as signed (imageDecodeDXT flag 2), as the engine does (18001a2f0)
_DXGI_SIGNED = (81, 84)
_DXGI_RAW = {
    2: ("r#f32g#f32b#f32a#f32", 16),   # R32G32B32A32_FLOAT
    6: ("r#f32g#f32b#f32", 12),        # R32G32B32_FLOAT
    10: ("r#f16g#f16b#f16a#f16", 8),   # R16G16B16A16_FLOAT
    11: ("r16g16b16a16", 8),           # R16G16B16A16_UNORM
    16: ("r#f32g#f32", 8),             # R32G32_FLOAT
    24: ("r10g10b10a2", 4),            # R10G10B10A2_UNORM
    28: ("r8g8b8a8", 4), 29: ("r8g8b8a8", 4),
    34: ("r#f16g#f16", 4),             # R16G16_FLOAT
    35: ("r16g16", 4),                 # R16G16_UNORM
    41: ("r#f32", 4),                  # R32_FLOAT
    49: ("r8g8", 2),                   # R8G8_UNORM
    54: ("r#f16", 2),                  # R16_FLOAT
    56: ("r16", 2),                    # R16_UNORM
    61: ("r8", 1),                     # R8_UNORM
    65: ("a8", 1),                     # A8_UNORM
    85: ("b5g6r5", 2),                 # B5G6R5_UNORM
    86: ("b5g5r5a1", 2),               # B5G5R5A1_UNORM
    87: ("b8g8r8a8", 4), 91: ("b8g8r8a8", 4), 88: ("b8g8r8p8", 4), 93: ("b8g8r8p8", 4),
    115: ("b4g4r4a4", 2),              # B4G4R4A4_UNORM
}
# packed float formats imageDecodeRaw has no channel type for, unpacked here to 32-bit floats
_DXGI_PACKED = {26: "r11g11b10", 67: "rgb9e5"}
# D3DFORMAT values written as the FourCC of DX9-era float/16-bit DDS files
_D3DFMT_RAW = {
    36: ("r16g16b16a16", 8),           # A16B16G16R16
    111: ("r#f16", 2),                 # R16F
    112: ("r#f16g#f16", 4),            # G16R16F
    113: ("r#f16g#f16b#f16a#f16", 8),  # A16B16G16R16F
    114: ("r#f32", 4),                 # R32F
    115: ("r#f32g#f32", 8),            # G32R32F
    116: ("r#f32g#f32b#f32a#f32", 16), # A32B32G32R32F
}
# FourCCs some tools write for BC4/BC5 instead of ATI1/ATI2
_FOURCC_ALIASES = {b"BC4U": b"ATI1", b"BC5U": b"ATI2"}
_BLOCK_FOURCCS = (b"DXT1", b"DXT2", b"DXT3", b"DXT4", b"DXT5", b"ATI1", b"ATI2")

_DDSD_MIPMAPCOUNT = 0x20000
_DDSCAPS2_CUBEMAP = 0x200
_DDS_RESOURCE_MISC_TEXTURECUBE = 0x4
_DDPF_ALPHAPIXELS, _DDPF_ALPHA, _DDPF_FOURCC, _DDPF_LUMINANCE = 0x1, 0x2, 0x4, 0x20000


def _unpackFloats(pixels, count, kind):
    """R11G11B10_FLOAT / R9G9B9E5_SHAREDEXP pixels as packed 32-bit float RGB."""
    import numpy as np

    v = np.frombuffer(pixels[:count * 4], "<u4").astype(np.int64)
    if kind == "rgb9e5":
        scale = np.ldexp(1.0, (v >> 27) - 15 - 9)
        rgb = [((v >> s) & 0x1FF) * scale for s in (0, 9, 18)]
    else:
        def small(bits, mbits):
            e, m = bits >> mbits, bits & ((1 << mbits) - 1)
            normal = np.ldexp(1.0 + m / float(1 << mbits), e - 15)
            denormal = np.ldexp(m / float(1 << mbits), -14)
            return np.where(e == 0, denormal, np.where(e == 31, np.inf, normal))
        rgb = [small(v & 0x7FF, 6), small((v >> 11) & 0x7FF, 6), small((v >> 22) & 0x3FF, 5)]
    return np.stack(rgb, axis=1).astype("<f4").tobytes()


def levelDecoder(data):
    """(width, height, pixel data offset, decode(bytes, w, h) -> rgba32, size(w, h) -> bytes,
    faces, mip count) for a DDS file, or None for files/formats the reader doesn't handle."""
    import rapi

    if data[:4] != b"DDS " or len(data) < 128:
        return None
    flags, height, width = struct.unpack_from("<III", data, 8)
    mips = struct.unpack_from("<I", data, 28)[0] if flags & _DDSD_MIPMAPCOUNT else 1
    pfFlags, fourcc, bits, rMask, gMask, bMask, aMask = struct.unpack_from("<II5I", data, 80)
    caps2 = struct.unpack_from("<I", data, 112)[0]
    # all six faces when DDSCAPS2_CUBEMAP is set (partial cube maps list their faces in bits 10-15)
    faces = max(1, bin(caps2 & 0xFC00).count("1")) if caps2 & _DDSCAPS2_CUBEMAP else 1
    offset = 128

    def raw(fmt, bpp):
        return lambda px, w, h: bytes(rapi.imageDecodeRaw(px, w, h, fmt)), lambda w, h: w * h * bpp

    # the engine's decode parameters: ati2NoNormalize from setPreviewOption("ddsati2nonorm") or
    # -ddsati2nonorm, signed for the SNORM DXGI formats
    rawAti2 = 1 if plugin.ddsAti2NoNormalize() else 0

    def block(fc, signed=False):
        bb = 8 if struct.pack("<I", fc) in (b"DXT1", b"ATI1") or fc == noesis.FOURCC_BC4 else 16
        flags = rawAti2 | (2 if signed else 0)

        def decode(px, w, h):
            # whole blocks (no imageDecodeDXT size warnings for 2x2/1x1 mips), then cropped
            w4, h4 = (w + 3) // 4 * 4, (h + 3) // 4 * 4
            full = bytes(rapi.imageDecodeDXT(px, w4, h4, fc, 0.0, flags))
            return b"".join(full[y * w4 * 4:y * w4 * 4 + w * 4] for y in range(h))
        return decode, lambda w, h: ((w + 3) // 4) * ((h + 3) // 4) * bb

    if pfFlags & _DDPF_FOURCC:
        if fourcc == noesis.FOURCC_DX10:
            if len(data) < 148:
                return None
            dxgi, _dimension, misc, arraySize = struct.unpack_from("<4I", data, 128)
            offset = 148
            if misc & _DDS_RESOURCE_MISC_TEXTURECUBE:
                faces = 6
            if dxgi in _DXGI_BLOCK:
                decode, size = block(getattr(noesis, _DXGI_BLOCK[dxgi]), dxgi in _DXGI_SIGNED)
            elif dxgi in _DXGI_RAW:
                decode, size = raw(*_DXGI_RAW[dxgi])
            elif dxgi in _DXGI_PACKED:
                kind = _DXGI_PACKED[dxgi]

                def decode(px, w, h):
                    floats = _unpackFloats(px, w * h, kind)
                    return bytes(rapi.imageDecodeRaw(floats, w, h, "r#f32g#f32b#f32"))
                size = lambda w, h: w * h * 4  # noqa: E731
            else:
                return None
        elif fourcc in _D3DFMT_RAW:
            decode, size = raw(*_D3DFMT_RAW[fourcc])
        else:
            fourcc = struct.unpack("<I", _FOURCC_ALIASES.get(struct.pack("<I", fourcc), struct.pack("<I", fourcc)))[0]
            if struct.pack("<I", fourcc) not in _BLOCK_FOURCCS:
                return None
            decode, size = block(fourcc)
    elif bits in (8, 16, 24, 32):
        luminance = pfFlags & _DDPF_LUMINANCE
        alphaOnly = pfFlags & _DDPF_ALPHA and not luminance

        def channel(mask):
            if not mask:
                return None
            shift = (mask & -mask).bit_length() - 1
            return shift, bin(mask).count("1")

        hasAlpha = pfFlags & (_DDPF_ALPHAPIXELS | _DDPF_ALPHA)
        masks = (("a", aMask),) if alphaOnly else (("r", rMask), ("g", 0 if luminance else gMask),
                                                   ("b", 0 if luminance else bMask), ("a", aMask if hasAlpha else 0))
        fields = sorted((c, ch) for ch, c in ((ch, channel(m)) for ch, m in masks) if c is not None)
        if not fields:
            return None
        fmt, at = "", 0
        for (shift, nbits), ch in fields:
            if shift > at:
                fmt += "p%d" % (shift - at)
            fmt += "%s%d" % (ch, nbits)
            at = shift + nbits
        if at < bits:
            fmt += "p%d" % (bits - at)
        rawDecode, size = raw(fmt, bits // 8)
        decode = rawDecode
        if luminance:
            def decode(px, w, h):
                rgba = bytearray(rawDecode(px, w, h))
                rgba[1::4] = rgba[2::4] = rgba[0::4]
                return bytes(rgba)
    else:
        return None
    return width, height, offset, decode, size, faces, max(1, mips)


def readDDS(data):
    """(width, height, rgba32, mip count, cube map) from a DDS file: BCn (FourCC or DX10),
    float and other uncompressed formats. pixelData holds every face's mip chain in DDS order
    (face 0 mips 0..n, face 1 ...), each level RGBA32."""
    info = levelDecoder(data)
    if info is None:
        return None
    width, height, offset, decode, size, faces, mips = info
    out, at = [], offset
    for _face in range(faces):
        for level in range(mips):
            w, h = max(1, width >> level), max(1, height >> level)
            n = size(w, h)
            if at + n > len(data):
                if _face == 0 and level == 0:
                    return None
                # truncated mip chain: keep the complete levels of a single image
                if faces == 1:
                    return width, height, b"".join(out), level, False
                return None
            out.append(decode(data[at:at + n], w, h))
            at += n
    return width, height, b"".join(out), mips, faces == 6


def ddsLoadRGBA(data, texList):
    dds = readDDS(bytes(data))
    if dds is None:
        return 0
    w, h, rgba, mips, cube = dds
    texture = inc_noesis.NoeTexture("ddsout", w, h, bytearray(rgba), noesis.NOESISTEX_RGBA32)
    if mips > 1:
        texture.setMipCount(mips)
    if cube:
        texture.setFlags(noesis.NTEXFLAG_CUBEMAP)
    texList.append(texture)
    return 1


# kNHDRTF_* -> DXGI format of the DX10 header
_HDR_DXGI = {3: 10, 0: 6, 1: 2, 2: 41}
_MASKS_RGB = (0xFF0000, 0xFF00, 0xFF)


def _header(width, height, pfFlags=0, fourcc=0, bits=0, masks=(0, 0, 0, 0), mips=0, caps2=0):
    flags, caps = (0x21007, 0x40100A) if mips > 1 else (0x1007, 0x1002)
    out = struct.pack("<4s7I", b"DDS ", 0x7C, flags, height, width, 0, 0, mips if mips > 1 else 0)
    out += bytes(44)
    out += struct.pack("<8I", 0x20, pfFlags, fourcc, bits, *masks)
    return out + struct.pack("<5I", caps, caps2, 0, 0, 0)


def _swapRB(data, bpp):
    """RGB(A) bytes as BGR(A)."""
    data = bytes(data[:len(data) // bpp * bpp])
    out = bytearray(data)
    out[0::bpp], out[2::bpp] = data[2::bpp], data[0::bpp]
    return bytes(out)


def ddsWriteRGBA(data, width, height, bs):
    tex = plugin.getTextureBeingWritten()
    if tex is None or not tex.pixelData or (tex.width, tex.height) != (width, height):
        rgba = bytes(data[:width * height * 4])
        bs.writeBytes(_header(width, height, 0x41, 0, 32, _MASKS_RGB + (0xFF000000,)))
        bs.writeBytes(_swapRB(rgba, 4))
        return 1
    mips = getattr(tex, "mipCount", 0) or 0
    caps2 = 0xFE00 if tex.flags & noesis.NTEXFLAG_CUBEMAP else 0
    hdrType = getattr(tex, "hdrType", None)
    if getattr(tex, "hdrData", None) and hdrType in _HDR_DXGI and not plugin.builtinOption("-ddsnohdr"):
        bs.writeBytes(_header(width, height, 4, noesis.FOURCC_DX10, mips=mips, caps2=caps2))
        bs.writeBytes(struct.pack("<5I", _HDR_DXGI[hdrType], 3, (tex.flags >> 6) & 4, 1, 0))
        bs.writeBytes(bytes(tex.hdrData))
        return 1
    kind = tex.pixelType
    if kind == noesis.NOESISTEX_RGB24:
        bs.writeBytes(_header(width, height, 0x40, 0, 24, _MASKS_RGB + (0,), mips, caps2))
        bs.writeBytes(_swapRB(tex.pixelData, 3))
    elif kind == noesis.NOESISTEX_RGBA32:
        bs.writeBytes(_header(width, height, 0x41, 0, 32, _MASKS_RGB + (0xFF000000,), mips, caps2))
        bs.writeBytes(_swapRB(tex.pixelData, 4))
    else:
        fourcc = {noesis.NOESISTEX_DXT1: b"DXT1", noesis.NOESISTEX_DXT3: b"DXT3", noesis.NOESISTEX_DXT5: b"DXT5"}.get(kind)
        if fourcc is None:
            bs.writeBytes(_header(width, height, mips=mips, caps2=caps2))
        else:
            bs.writeBytes(_header(width, height, 4, struct.unpack("<I", fourcc)[0], mips=mips, caps2=caps2))
        bs.writeBytes(bytes(tex.pixelData))
    return 1
