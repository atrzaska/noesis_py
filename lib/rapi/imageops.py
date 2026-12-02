"""rapi.image* functions: argument checks and error messages as the NoesisPython.dll wrappers
(openoesis-python image.rs), pixel work in numpy after the engine (openoesis-core image.rs):
32-bit float arithmetic in the engine's operation order, truncation into bytes."""
import struct
import sys
import zlib

import numpy as np

from noesis import pyarg
from rapi import image, palette, tiling, dxtencode, filters

F32 = np.float32


def _fail(message):
    raise RuntimeError(message)


def _get(data):
    """The bytes of a buffer-interface object as a uint8 array, or None."""
    if data is None or isinstance(data, str):
        return None
    try:
        return np.frombuffer(memoryview(data).cast('B'), dtype=np.uint8)
    except (TypeError, ValueError):
        return None


def _require(data, message):
    src = _get(data)
    if src is None:
        _fail(message)
    return src


def _source(data):
    return _require(data, "Failed to acquire buffer bytes")


def _buffer(data):
    return _require(data, "Invalid bytes/array type specified.")


def _out(array):
    return bytearray(np.ascontiguousarray(array, dtype=np.uint8).tobytes())


def _log(messages):
    for m in messages:
        sys.stdout.write(m)


# --- decoding ---

def imageDecodeRaw(data, width, height, fmt, flags=0):
    width, height = pyarg.cint(width), pyarg.cint(height)
    pyarg.masked(flags, 32)  # parsed, but not passed to the engine
    if width <= 0 or height <= 0 or not fmt:
        _fail("Bad params.")
    src = _source(data)
    if not len(src):
        _fail("Failed to acquire buffer bytes")
    out = image.decodeRaw(src, width, height, fmt)
    if out is None:
        _fail("Noesis_ImageDecodeRaw failed.")
    return out


def imageDecodeDXT(data, width, height, fmt, normalZ=0.0, flags=0):
    """NoesisPython 180061640: `normalZ` and `flags` fill the engine's decode options (flag 1:
    ATI2 as raw red/green, flag 2: signed ATI1/ATI2). Engine warnings go to stdout."""
    width, height = pyarg.cint(width), pyarg.cint(height)
    fmt = pyarg.masked(fmt, 32)
    normalZ = pyarg.f32(pyarg.double(normalZ))
    flags = pyarg.cint(flags)
    if width <= 0 or height <= 0:
        _fail("Bad params.")
    src = _source(data)
    messages = []
    out = image.decodeDXT(src, width, height, fmt, normalZ, bool(flags & 1), bool(flags & 2), messages)
    _log(messages)
    return out


def imageDecodeRawPal(data, palette, width, height, bpp, fmt, flags=0):
    width, height, bpp = pyarg.cint(width), pyarg.cint(height), pyarg.cint(bpp)
    flags = pyarg.masked(flags, 32)
    # bpp > 32 would overflow the original's 32-bit read
    if width < 1 or height < 1 or bpp < 1 or bpp > 32 or not fmt:
        _fail("Bad params.")
    message = "Failed to acquire buffer bytes (empty pixels or palette bytes)"
    pix, pal = _get(data), _get(palette)
    if pix is None or pal is None or not len(pix) or not len(pal):
        _fail(message)
    return image.decodeRawPal(pix, pal, width, height, bpp, fmt, flags)


def imageApplyPalette(data, width, height, palette, count, nibbles=0):
    width, height, count, nibbles = (pyarg.cint(v) for v in (width, height, count, nibbles))
    if width < 1 or height < 1 or count < 1:
        _fail("Bad params.")
    if nibbles != 0 and count > 16:
        _fail("Number of colors must be <= 16 when using 4-bit mode.")
    src, pal = _buffer(data), _buffer(palette)
    pixels = width * height
    if len(src) < pixels * 4 or len(pal) < count * 4:
        _fail("bytearray not big enough.")
    # the original's palette buffer holds 256 entries
    return image.applyPalette(src, pixels, pal, min(count, 256), nibbles)


def imageMedianCut(data, stride, width, height, colors, alpha):
    """Image_GetMedianCut (rapi/palette.py): the image reduced to at most `colors` colours as
    RGBA32; a stride below 3 gives zeros (the engine returns nothing, the wrapper still
    returns width * height * 4 bytes)."""
    stride, width, height, colors, alpha = (pyarg.cint(v) for v in (stride, width, height, colors, alpha))
    if width < 1 or height < 1 or colors < 1:
        _fail("Bad params.")
    src = _buffer(data)
    pixels = width * height
    if len(src) < pixels * 4:
        _fail("Provided bytes not large enough to encompass rgba image.")
    out = palette.getMedianCut(src, max(stride, 0), pixels, colors, alpha != 0)
    return bytearray(out) if out is not None else bytearray(pixels * 4)


def imageGetPalette(data, width, height, colors, clear, alpha):
    """A palette of the image: Image_GetMedianCut to `colors`, then Noesis_PalettizeRGBA
    (entry 0 transparent black with `clear`), `colors` entries as RGBA32."""
    width, height, colors, clear, alpha = (pyarg.cint(v) for v in (width, height, colors, clear, alpha))
    if width < 1 or height < 1 or colors < 1:
        _fail("Bad params.")
    src = _buffer(data)
    pixels = width * height
    if len(src) < pixels * 4:
        _fail("Provided bytes not large enough to encompass rgba image.")
    cut = palette.getMedianCut(src, 4, pixels, colors, alpha != 0)
    if cut is None:
        _fail("Cut failure!")
    cut = np.frombuffer(cut, np.uint8).reshape(pixels, 4).copy()
    if alpha == 0:
        cut[:, 3] = 255
    pal, _ = palette.palettizeRGBA(cut.tobytes(), pixels, clear != 0)
    # the original's palette buffer holds 256 entries
    out = pal.tobytes()[:colors * 4]
    return bytearray(out.ljust(colors * 4, b"\0"))


def imageEncodeRaw(data, width, height, fmt):
    width, height = pyarg.cint(width), pyarg.cint(height)
    if width < 1 or height < 1 or not fmt:
        _fail("Bad params.")
    src = _source(data)
    if not len(src):
        _fail("Failed to acquire buffer bytes")
    pixels = width * height
    if len(src) < pixels * 4:
        _fail("Provided buffer not big enough to house rgba32 image.")
    out = image.encodeRaw(src, pixels, fmt)
    if out is None:
        _fail("Noesis_ImageEncodeRaw failed.")
    return out


def imageFlipRGBA32(data, width, height, horizontal, vertical):
    width, height = pyarg.cint(width), pyarg.cint(height)
    if width <= 0 or height <= 0:
        _fail("Bad params.")
    src = _source(data)
    out = image.flipRGBA32(src, width, height, pyarg.cint(horizontal) != 0, pyarg.cint(vertical) != 0)
    if out is None:
        _fail("Bad params.")
    return out


# --- DXT encoding (rapi/dxtencode.py) ---

def imageEncodeDXT(data, sourcePixelStrideInBytes, width, height, encodeFormat):
    """Noesis_EncodeDXT: BC1-BC5 blocks (NOE_ENCODEDXT_* or the DXT1/3/5, ATI1/2 FOURCCs) of
    an image with `sourcePixelStrideInBytes` bytes per pixel. BC6H/BC7 are not implemented."""
    stride, width, height = (pyarg.cint(v) for v in (sourcePixelStrideInBytes, width, height))
    fmt = pyarg.cint(encodeFormat)
    if width < 1 or height < 1:
        _fail("Bad params.")
    src = _buffer(data)
    if stride * width * height > len(src):
        _fail("Source buffer is not large enough for the supplied parameters.")
    out = dxtencode.encodeDXT(src, width, height, stride, fmt)
    if out is None:
        _fail("DXT encoding error.")
    return out


def imageDXTRemoveFlatFractionBlocks(data, fmt):
    """Colour blocks using only the interpolated colours rewritten to use them as endpoints;
    fmt is NOESISTEX_DXT1/3/5."""
    fmt = pyarg.cint(fmt)
    src = _get(data)
    if src is None or not len(src):
        _fail("Bad params.")
    if not 3 <= fmt <= 5:
        _fail("Bad texture format.")
    return _out(dxtencode.removeFlatFractionBlocks(src, fmt))


# --- tiling and swizzling (rapi/tiling.py) ---

def imageUntile360DXT(data, width, height, blockSize):
    width, height, blockSize = pyarg.cint(width), pyarg.cint(height), pyarg.cint(blockSize)
    if width < 1 or height < 1 or blockSize < 8:
        _fail("Bad params.")
    aw, ah = (width + 3) & ~3, (height + 3) & ~3
    size = aw * ah // 2 if blockSize == 8 else aw * ah
    src = _buffer(data)
    if len(src) < size:
        _fail("Bad array size.")
    rowPitch = width * (2 if blockSize == 8 else 4)
    return _out(tiling.untile360(src, width // 4, height // 4, blockSize, rowPitch, size))


def imageUntile360Raw(data, width, height, bpp):
    width, height, bpp = pyarg.cint(width), pyarg.cint(height), pyarg.cint(bpp)
    if width < 1 or height < 1 or bpp < 1:
        _fail("Bad params.")
    src = _buffer(data)
    size = width * height * bpp
    if len(src) < size:
        _fail("Bad array size.")
    return _out(tiling.untile360(src, width, height, bpp, width * bpp, size))


def _morton(data, width, height, bpp, flags, fromMorton):
    width, height, bpp = pyarg.cint(width), pyarg.cint(height), pyarg.cint(bpp)
    flags = pyarg.cint(flags) & 0xFFFFFFFF
    if width < 1 or height < 1:
        _fail("Bad params.")
    src = _get(data)
    if src is None or not len(src):
        _fail("Bad data.")
    pixels = width * height
    if bpp < 1:
        bpp = len(src) // pixels
        if bpp < 1:
            _fail("Bytes per pixel is less than 1 based on array size.")
    else:
        need = pixels * bpp
        if len(src) < need:
            _fail("Array not large enough for specified image. (%d > %d)" % (need, len(src)))
    if fromMorton:
        flags |= tiling.MORTONFLAG_FROM_MORTON
    return _out(tiling.mortonOrder(src, width, height, bpp, flags))


def imageFromMortonOrder(data, width, height, bpp=0, flags=0):
    """Linear image data from Morton order (Image_MortonOrderEx); bpp 0 derives the bytes
    per pixel from the size, flag 2 interleaves y first."""
    return _morton(data, width, height, bpp, flags, True)


def imageToMortonOrder(data, width, height, bpp=0, flags=0):
    """Morton ordered image data from linear (Image_MortonOrderEx)."""
    return _morton(data, width, height, bpp, flags, False)


def _console(data, width, height, bpp):
    width, height, bpp = pyarg.cint(width), pyarg.cint(height), pyarg.cint(bpp)
    if width < 1 or height < 1 or bpp == 0:
        _fail("Bad params.")
    src = _get(data)
    if src is None or not len(src):
        _fail("Bad data.")
    return src, width, height, bpp


def imageUntwiddlePSP(data, width, height, bpp):
    """PSP texture data (16-byte x 8-row blocks) to linear; data too small for the image
    comes back unchanged."""
    src, width, height, bpp = _console(data, width, height, bpp)
    return _out(tiling.swizzlePSP(src, width, height, bpp, False))


def imageTwiddlePSP(data, width, height, bpp):
    src, width, height, bpp = _console(data, width, height, bpp)
    return _out(tiling.swizzlePSP(src, width, height, bpp, True))


def imageUntwiddlePS2(data, width, height, bpp):
    """PS2 GS swizzled texture data to linear: bpp 4, 8, 16, 32, or -8 / -16 (PSMT8 through GS
    memory, PSMCT16S); other depths come back unchanged (the engine only warns)."""
    src, width, height, bpp = _console(data, width, height, bpp)
    return _out(tiling.swizzlePS2(src, width, height, bpp, False))


def imageTwiddlePS2(data, width, height, bpp):
    src, width, height, bpp = _console(data, width, height, bpp)
    return _out(tiling.swizzlePS2(src, width, height, bpp, True))


def imagePS2WriteAndReadback32(data, writeWidth, writeHeight, width, height, bpp):
    """Data written into GS memory as a PSMCT32 rectangle, read back as a width x height
    image of bpp bits (Noesis_WriteAndReadbackPS2Explicit32)."""
    writeWidth, writeHeight = pyarg.cint(writeWidth), pyarg.cint(writeHeight)
    src, width, height, bpp = _console(data, width, height, bpp)
    return _out(tiling.ps2WriteAndReadback32(src, writeWidth, writeHeight, width, height, bpp))


# --- filters (rapi/filters.py) ---

def imageGaussianBlur(data, width, height, sigma):
    """Separable Gaussian blur of an RGBA32 image (negative sigma sharpens)."""
    width, height = pyarg.cint(width), pyarg.cint(height)
    sigma = pyarg.f32(pyarg.double(sigma))
    src = _get(data)
    if src is None or width < 0 or height < 0 or len(src) < width * height * 4:
        _fail("Unacceptable array size.")
    return filters.gaussianBlur(src, width, height, sigma)


def imageNormalMapFromHeightMap(data, width, height, heightScale, texelScale, flags=0):
    """RGBA32 normal map of an RGBA32 height map (the average of RGB); heightScale < 0
    inverts, flags & 0xf is the number of sample rings."""
    width, height, flags = pyarg.cint(width), pyarg.cint(height), pyarg.cint(flags)
    heightScale = pyarg.f32(pyarg.double(heightScale))
    texelScale = pyarg.f32(pyarg.double(texelScale))
    src = _get(data)
    if src is None or len(src) < width * height * 4:
        _fail("Unacceptable array size.")
    out = filters.normalMapFromHeightMap(src, width, height, heightScale, texelScale, flags & 0xFFFFFFFF)
    if out is None:
        _fail("Error making normal map image.")
    return out


def imagePrefilterRoughness(data, width, height, channel, scale, normals, normalsWidth,
                            normalsHeight, kind, flags):
    """Roughness channel `channel` of an RGBA32 image widened by the variance of a larger
    float32 xyz normal map (kind 1: Toksvig through Blinn-Phong, else vMF; flags & 1:
    smoothness)."""
    width, height, channel = pyarg.cint(width), pyarg.cint(height), pyarg.cint(channel)
    scale = pyarg.f32(pyarg.double(scale))
    normalsWidth, normalsHeight = pyarg.cint(normalsWidth), pyarg.cint(normalsHeight)
    kind, flags = pyarg.cint(kind), pyarg.cint(flags)
    src, nrm = _get(data), _get(normals)
    if (src is None or nrm is None or len(src) < width * height * 4 or channel > 3
            or len(nrm) < normalsWidth * normalsHeight * 12):
        _fail("Bad parms.")
    return filters.prefilterRoughness(src, width, height, channel, scale, nrm, normalsWidth,
                                      normalsHeight, kind, flags)


# --- resampling (the engine's shared bilinear/bicubic resampler 14004c5f0; Box and Nearest
# from noesis.dll) ---

def _resampleSource(data, sw, sh, dw, dh):
    sw, sh, dw, dh = (pyarg.cint(v) for v in (sw, sh, dw, dh))
    if sw < 1 or sh < 1 or dw < 1 or dh < 1:
        _fail("Bad dimensions.")
    src = _buffer(data)
    if len(src) < sw * sh * 4:
        _fail("Provided bytes not large enough to encompass rgba image.")
    return src[:sw * sh * 4].reshape(sh, sw, 4), sw, sh, dw, dh


def _clampCoord(v, size):
    """The engine's clamp: upper bound first."""
    return np.where(v < size, np.maximum(v, 0), size - 1)


def _bilinear(img, sw, sh, dw, dh):
    if sw == dw and sh == dh:
        return _out(img)
    fx = np.arange(dw, dtype=F32) / F32(dw)
    fy = np.arange(dh, dtype=F32) / F32(dh)
    px = F32(sw) * fx
    py = F32(sh) * fy
    flx, fly = np.floor(px), np.floor(py)
    x0, y0 = flx.astype(np.int64), fly.astype(np.int64)
    tx, ty = (px - flx)[None, :, None], (py - fly)[:, None, None]
    cx0, cy0 = _clampCoord(x0, sw), _clampCoord(y0, sh)
    cx1, cy1 = _clampCoord(x0 + 1, sw), _clampCoord(y0 + 1, sh)
    f = img.astype(F32)
    p00 = f[cy0][:, cx0]
    p10 = f[cy0][:, cx1]
    p01 = f[cy1][:, cx0]
    p11 = f[cy1][:, cx1]
    ix, iy = F32(1) - tx, F32(1) - ty
    v = (p00 * ix + p10 * tx) * iy + (p01 * ix + p11 * tx) * ty
    return _out(v.astype(np.int64) & 0xff)


def imageResample(data, sw, sh, dw, dh):
    img, sw, sh, dw, dh = _resampleSource(data, sw, sh, dw, dh)
    return _bilinear(img, sw, sh, dw, dh)


def imageResampleBox(data, sw, sh, dw, dh):
    """A 2x2 box filter when halving even dimensions exactly, bilinear otherwise."""
    img, sw, sh, dw, dh = _resampleSource(data, sw, sh, dw, dh)
    if dw != sw // 2 or dh != sh // 2 or dw & 1 or dh & 1:
        return _bilinear(img, sw, sh, dw, dh)
    f = img.astype(F32)
    a, b = f[0::2, 0::2], f[0::2, 1::2]
    c, d = f[1::2, 0::2], f[1::2, 1::2]
    s = b + a + c + d
    return _out(np.minimum(s * F32(0.25), F32(255)).astype(np.int64) & 0xff)


def imageResampleNearest(data, sw, sh, dw, dh, flags=0):
    """flags & 1 samples pixel centres (adds 0.5 before truncating)."""
    img, sw, sh, dw, dh = _resampleSource(data, sw, sh, dw, dh)
    bias = F32(0.5) if pyarg.cint(flags) & 1 else F32(0)

    def pick(d, ssize):
        v = ((np.arange(d, dtype=F32) / F32(d)) * F32(ssize) + bias).astype(np.int32)
        return np.maximum(np.minimum(v, ssize - 1), 0)

    return _out(img[pick(dh, sh)][:, pick(dw, sw)])


def _toLinear(p):
    c = p.astype(F32) / F32(255)
    return np.where(c > F32(0.03928), np.power((c + F32(0.055)) / F32(1.055), F32(2.4)), c / F32(12.92))


def _cubic4(p0, p1, p2, p3, t, sharpness):
    """Cubic through 4 control points at t (14004b100); sharpness != 0: Kochanek-Bartels with
    tension -1 and the sharpness as continuity."""
    if sharpness == 0:
        t2 = t * t
        a = ((p3 - p2) - p0) + p1
        ta, tb, tc = a * t * t2, ((p0 - p1) - a) * t2, (p2 - p0) * t
        # the engine sums components 0/1 and 2/3 in different orders
        out = ta + tb + tc + p1
        out[..., 2:] = (p1 + ta + tb + tc)[..., 2:]
        return out
    tension, cont, bias = F32(-1), F32(sharpness), F32(0)
    oneT, onePc, oneMc, onePb, oneMb = F32(1) - tension, F32(1) + cont, F32(1) - cont, F32(1) + bias, F32(1) - bias
    t2 = t * t
    t3 = t2 * t
    h00 = ((t3 + t3) - t2 * F32(3)) + F32(1)
    h01 = t2 * F32(3) - (t3 + t3)
    h11 = t3 - t2
    h10 = (t3 - (t2 + t2)) + t
    half = F32(0.5)
    d1 = (p2 - p1) * oneMb * oneT * oneMc * half + (p1 - p0) * onePb * oneT * onePc * half
    d2 = (p3 - p2) * oneMb * oneT * onePc * half + (p2 - p1) * onePb * oneT * oneMc * half
    return d1 * h10 + h00 * p1 + d2 * h11 + h01 * p2


def imageResampleBicubic(data, sw, sh, dw, dh, sharpness=0.0):
    """Filters in linear space (sRGB in and out); sharpness 0 is a plain cubic."""
    img, sw, sh, dw, dh = _resampleSource(data, sw, sh, dw, dh)
    sharpness = pyarg.f32(pyarg.double(sharpness))
    if sw == dw and sh == dh:
        return _out(img)
    swf, shf = F32(sw), F32(sh)
    ox = (F32(1) - F32(dw) / swf) * F32(0.5) if dw < sw else F32(0)
    oy = (F32(1) - F32(dh) / shf) * F32(0.5) if dh < sh else F32(0)
    x = swf * (np.arange(dw, dtype=F32) / F32(dw)) + ox
    y = shf * (np.arange(dh, dtype=F32) / F32(dh)) + oy
    tx = (x - np.floor(x))[None, :, None]
    ty = (y - np.floor(y))[:, None, None]
    x0, y0 = x.astype(np.int32) - 1, y.astype(np.int32) - 1
    lin = np.empty(img.shape, dtype=F32)
    lin[..., :3] = _toLinear(img[..., :3])
    lin[..., 3] = img[..., 3].astype(F32) / F32(255)
    rows = []
    for r in range(4):
        yy = np.minimum(np.maximum(y0 + r, 0), sh - 1)
        cols = [lin[yy][:, np.minimum(np.maximum(x0 + c, 0), sw - 1)] for c in range(4)]
        rows.append(_cubic4(*cols, tx, sharpness))
    v = _cubic4(*rows, ty, sharpness)
    with np.errstate(invalid="ignore"):  # the branch not taken (negative v) may be NaN
        g = np.where(v > F32(0.0030402477), np.power(v, F32(0.41666666)) * F32(1.055) - F32(0.055), v * F32(12.92))
    g[..., 3] = v[..., 3]
    x255 = g * F32(255)
    x255 = np.where(x255 >= F32(0), x255, F32(0))
    x255 = np.where(x255 > F32(255), F32(255), x255)
    return _out(np.nan_to_num(x255).astype(np.int64) & 0xff)


# --- per-pixel operations ---

def _vec4(value):
    """A NoeVec4 or a sequence of 4 numbers, else None."""
    v = getattr(value, "vec4", value)
    try:
        if len(v) != 4:
            return None
        return [pyarg.f32(float(c)) for c in v]
    except (TypeError, ValueError):
        return None


def imageScaleRGBA32(data, scale, width, height, optype=0):
    """optype 0: multiply and clip each channel to 0..1; 1: multiply, then rescale rgb by the
    largest component if it exceeds 1; 2: pow(channel, scale)."""
    src = _source(data)
    if not len(src):
        _fail("Failed to acquire buffer bytes")
    pixels = pyarg.cint(width) * pyarg.cint(height)
    optype = pyarg.cint(optype)
    if len(src) < pixels * 4:
        _fail("Buffer is not big enough for provided image dimensions")
    s = _vec4(scale)
    if s is None:
        _fail("Invalid formatting for color multiplier")
    pixels = max(pixels, 0)
    s = np.array(s, dtype=F32)
    b = src[:pixels * 4].reshape(pixels, 4).astype(F32) / F32(255)
    v = np.power(b, s) if optype == 2 else b * s
    v = np.where(v < F32(0), F32(0), v)
    if optype != 1:
        v = np.where(v > F32(1), F32(1), v)
    v[:, 3] = np.minimum(v[:, 3], F32(1))
    if optype == 1:
        m = np.maximum(np.maximum(v[:, 0], v[:, 1]), v[:, 2])[:, None]
        big = m > F32(1)
        scaled = v[:, :3] * (F32(1) / np.where(big, m, F32(1)))
        scaled = np.clip(scaled, F32(0), F32(1))
        v[:, :3] = np.where(big, scaled, v[:, :3])
    return _out((v * F32(255)).astype(np.int64) & 0xff)


def _blend(dst, src):
    """src over dst by src alpha; alpha becomes a*a + (1-a)*dstA (uint8 (n, 4) arrays)."""
    a = src[:, 3:4].astype(F32) / F32(255)
    ia = F32(1) - a
    out = np.empty_like(dst)
    v = (a * (src[:, :3].astype(F32) / F32(255)) + ia * (dst[:, :3].astype(F32) / F32(255))) * F32(255)
    out[:, :3] = np.minimum(v, F32(255)).astype(np.int64) & 0xff
    va = (a[:, 0] * a[:, 0] + ia[:, 0] * (dst[:, 3].astype(F32) / F32(255))) * F32(255)
    out[:, 3] = np.minimum(va, F32(255)).astype(np.int64) & 0xff
    return out


def imageBlit32(dest, dw, dh, dx, dy, src, sw, sh, sx, sy, destStride=0, srcStride=0, flags=0):
    dw, dh, dx, dy, sw, sh, sx, sy, destStride, srcStride, flags = (
        pyarg.cint(v) for v in (dw, dh, dx, dy, sw, sh, sx, sy, destStride, srcStride, flags))
    destStride = dw * 4 if destStride < 1 else destStride
    srcStride = sw * 4 if srcStride < 1 else srcStride
    if destStride < dw * 4:
        _fail("Destination pitch not large enough to encompass 32bpp image at given width.")
    if srcStride < sw * 4:
        _fail("Source pitch not large enough to encompass 32bpp image at given width.")
    dst = _buffer(dest)
    source = _buffer(src).copy()  # the source may be the destination buffer
    if not len(source) or not len(dst):
        _fail("Bad params.")
    if dw < 1 or dh < 1 or sw < 1 or sh < 1:
        _fail("Invalid region.")
    try:
        out = np.frombuffer(memoryview(dest).cast('B'), dtype=np.uint8)
        if out.flags.writeable is False:
            raise TypeError
    except TypeError:
        _fail("Invalid bytes/array type specified.")
    row = sw * 4
    if not flags & (2 | 4):  # BLITFLAG_ALLOWCLIP / BLITFLAG_ALPHATEST
        if dx < 0 or dy < 0 or sx < 0 or sy < 0:
            _fail("Coordinate out of bounds.")
        dstOff = destStride * dy + dx * 4
        if not 0 <= (sh - 1) * destStride + row + dstOff <= len(out):
            _fail("Operation would write outside bounds of destination image.")
        srcOff = srcStride * sy + sx * 4
        if not 0 <= (sh - 1) * srcStride + row + srcOff <= len(source):
            _fail("Operation would read outside bounds of source image.")
        for r in range(sh):
            dp, sp = dstOff + r * destStride, srcOff + r * srcStride
            if flags & 1:
                out[dp:dp + row] = _blend(out[dp:dp + row].reshape(-1, 4), source[sp:sp + row].reshape(-1, 4)).reshape(-1)
            else:
                out[dp:dp + row] = source[sp:sp + row]
        return None
    for r in range(sh):
        syy, dyy = sy + r, dy + r
        if syy < 0 or syy >= sh or dyy < 0 or dyy >= dh:
            continue
        c = np.arange(sw)
        sxx, dxx = sx + c, dx + c
        ok = (sxx >= 0) & (sxx < sw) & (dxx >= 0) & (dxx < dw)
        sp = syy * srcStride + sxx * 4
        dp = dyy * destStride + dxx * 4
        # the engine does not check the buffer sizes here
        ok &= (sp + 4 <= len(source)) & (dp + 4 <= len(out))
        sp, dp = sp[ok], dp[ok]
        if not len(sp):
            continue
        spx = source[sp[:, None] + np.arange(4)]
        dpx = out[dp[:, None] + np.arange(4)]
        if flags & 1:
            new = _blend(dpx, spx)
        elif flags & 4:
            new = np.where((spx[:, 3] >= dpx[:, 3])[:, None], spx, dpx)
        else:
            new = spx
        out[dp[:, None] + np.arange(4)] = new
    return None


def imageOpaqueAlphaRGBA32(data):
    src = _get(data)
    if src is None or not len(src) or len(src) % 4:
        _fail("Bad buffer parameter.")
    return bool((src[3::4] == 255).all())


def _rgba32(data):
    src = _buffer(data)
    if len(src) % 4:
        _fail("Input is not evenly aligned RBGA32.")
    return src


def imageSwapChannelRGBA32(data, a, b):
    src = _rgba32(data)
    a, b = pyarg.cint(a), pyarg.cint(b)
    out = src.copy().reshape(-1, 4)
    if 0 <= a < 4 and 0 <= b < 4:  # out-of-range channels (memory corruption) are ignored
        out[:, [a, b]] = out[:, [b, a]]
    return _out(out)


def imageCopyChannelRGBA32(data, srcChannel, dstChannel):
    src = _rgba32(data)
    s, d = pyarg.cint(srcChannel), pyarg.cint(dstChannel)
    out = src.copy().reshape(-1, 4)
    if 0 <= s < 4 and 0 <= d < 4:
        out[:, d] = out[:, s]
    return _out(out)


def imageShiftUpTo8(data, width, height, channels, shift):
    """Expand `9 - shift`-bit values (one per byte) to 8 bits by bit replication; shift 6 and
    7 map 2- and 1-bit values."""
    count = pyarg.cint(width) * pyarg.cint(height) * pyarg.cint(channels)
    shift = pyarg.cint(shift)
    src = _get(data)
    if src is None or count < 0 or len(src) < count:
        _fail("Bad buffer parameter.")
    if not 1 <= shift <= 7:
        _fail("Bad shift parameter.")
    v = src[:count].astype(np.uint32)
    r = {1: lambda: v << 1 | v >> 6, 2: lambda: v << 2 | v >> 4, 3: lambda: v << 3 | v >> 2,
         4: lambda: v << 4 | v, 5: lambda: v << 2 | v << 5 | v >> 1,
         6: lambda: np.array([0, 0x55, 0xaa, 0xff], dtype=np.uint32)[v & 3],
         7: lambda: np.where(v != 0, 0xff, 0)}[shift]()
    return _out(np.minimum(r, 255))


def _gamma(data, width, height, toLinear):
    pixels = pyarg.cint(width) * pyarg.cint(height)
    src = _get(data)
    if src is None or pixels < 0 or len(src) < pixels * 4:
        _fail("Bad arguments.")
    p = src[:pixels * 4].reshape(pixels, 4)
    v = p[:, :3].astype(np.float64) / 255.0
    if toLinear:
        v = np.where(v <= 0.03928, v / 12.92, ((v + 0.055) / 1.055) ** 2.4)
    else:
        v = np.where(v <= 0.003040247678018576, v * 12.92, v ** 0.4166666666666667 * 1.055 - 0.055)
    v = np.clip(v * 255.0, 0.0, 255.0)
    out = p.copy()
    out[:, :3] = v.astype(np.int64)
    return _out(out)


def imageToLinear(data, width, height):
    return _gamma(data, width, height, True)


def imageToGamma(data, width, height):
    return _gamma(data, width, height, False)


def imageNormalSwizzle(data, width, height, swapAlphaRed, deriveZ, signed):
    """One pixel of the engine's 180025200: x from r (or alpha), y, z; optionally derive z;
    normalize; written back unsigned with alpha 255."""
    width, height = pyarg.cint(width), pyarg.cint(height)
    swapAlphaRed, deriveZ, signed = pyarg.cint(swapAlphaRed), pyarg.cint(deriveZ), pyarg.cint(signed)
    if width < 1 or height < 1:
        _fail("Bad params.")
    src = _buffer(data)
    size = width * height * 4
    if len(src) < size:
        _fail("Bad array size.")
    p = src[:size].reshape(-1, 4)
    xb = p[:, 3] if swapAlphaRed else p[:, 0]
    if signed:
        v = [c.view(np.int8).astype(F32) / F32(127) for c in (np.ascontiguousarray(xb), np.ascontiguousarray(p[:, 1]),
                                                               np.ascontiguousarray(p[:, 2]))]
    else:
        v = [(c.astype(F32) / F32(255) - F32(0.5)) * F32(2) for c in (xb, p[:, 1], p[:, 2])]
    if deriveZ == 2:
        v[2] = np.ones_like(v[0])
    elif deriveZ:
        z = np.zeros_like(v[0])
        d = v[1] * v[1] + v[0] * v[0] + z * z
        d = np.where(d >= F32(0), np.minimum(d, F32(1)), F32(0))
        v[2] = np.sqrt(F32(1) - d)
    v = image._normalize3(*v)
    out = np.empty_like(p)
    for c in range(3):
        out[:, c] = np.minimum((v[c] + F32(1)) * F32(0.5) * F32(255), F32(255)).astype(np.int64) & 0xff
    out[:, 3] = 255
    return _out(out)


def imageExpandU8Normals(data, width, height, stride):
    width, height, stride = pyarg.cint(width), pyarg.cint(height), pyarg.cint(stride)
    if width < 1 or height < 1 or stride < 3:
        _fail("Bad params.")
    src = _get(data)
    if src is None:
        _fail("Bad buffer.")
    count = width * height
    if len(src) < count * stride:
        _fail("Bad array size.")
    b = src[:count * stride].reshape(count, stride)[:, :3].astype(F32)
    n = (b / F32(255)) * F32(2) - F32(1)
    v = image._normalize3(n[:, 0], n[:, 1], n[:, 2])
    return bytearray(np.stack(v, axis=1).astype('<f4').tobytes())


def imagePackU8Normals(data, width, height, stride):
    width, height, stride = pyarg.cint(width), pyarg.cint(height), pyarg.cint(stride)
    if width < 1 or height < 1 or not 3 <= stride <= 4:
        _fail("Bad params.")
    src = _get(data)
    if src is None:
        _fail("Bad buffer.")
    count = width * height
    if len(src) < count * 12:
        _fail("Bad array size.")
    n = src[:count * 12].view('<f4').reshape(count, 3)
    v = n * F32(0.5) + F32(0.5)
    v = np.where(v >= F32(0), v, F32(0))
    v = np.where(v > F32(1), F32(1), v)
    out = np.zeros((count, stride), dtype=np.uint8)
    out[:, :3] = (v * F32(255)).astype(np.int64) & 0xff
    if stride > 3:
        out[:, 3] = 255
    return _out(out)


# --- containers ---

def imageGetDDSFromDXT(data, width, height, mips, fmt):
    width, height, mips = pyarg.cint(width), pyarg.cint(height), pyarg.cint(mips)
    fmt = pyarg.masked(fmt, 32)
    if width < 1 or height < 1:
        _fail("Bad params.")
    src = _buffer(data)
    # BCn formats without a FOURCC of their own go through a DX10 header
    dxgi = {image.FOURCC_ATI1: 0x50, image.FOURCC_ATI2: 0x53, image.FOURCC_BC6H: 0x5f,
            image.FOURCC_BC6S: 0x60, image.FOURCC_BC7: 0x62}.get(fmt, 0)
    out = image.ddsFromDXT(src, width, height, mips, image.FOURCC_DX10 if dxgi else fmt, False, dxgi)
    if out is None:
        _fail("Error creating DDS from DXT.")
    return out


def imageGetTGAFromRGBA32(data, width, height):
    return image.tgaFromRGBA32(data, pyarg.cint(width), pyarg.cint(height))


def imageWritePNGBuffer(data, width, height):
    """Noesis_PNG_WriteToMemory for RGBA32 as the engine's libpng 1.2.5 writes it (missing data
    reads as 0): 8-bit RGBA, the adaptive per-row filter choice (minimum sum of absolute
    differences, first filter wins ties), zlib level 1 with Z_FILTERED fed row by row, 8 KiB
    IDAT chunks. Byte-identical to the engine (and openoesis' filters.rs write_png_rgba) with
    a zlib whose level-1 deflate matches 1.2.1's (1.2.x does)."""
    width, height = pyarg.cint(width), pyarg.cint(height)
    if width < 1 or height < 1:
        _fail("Bad params.")
    src = _require(data, "Invalid bytes/array type specified.")
    stride = width * 4
    size = stride * height
    pixels = np.zeros(size, dtype=np.uint8)
    pixels[:min(size, len(src))] = np.frombuffer(bytes(src[:size]), np.uint8)
    x = pixels.reshape(height, stride).astype(np.int32)
    b = np.zeros_like(x)
    b[1:] = x[:-1]
    a = np.zeros_like(x)
    a[:, 4:] = x[:, :-4]
    c = np.zeros_like(x)
    c[:, 4:] = b[:, :-4]
    p = a + b - c
    pa, pb, pc = np.abs(p - a), np.abs(p - b), np.abs(p - c)
    paeth = np.where((pa <= pb) & (pa <= pc), a, np.where(pb <= pc, b, c))
    cands = np.stack([x, x - a, x - b, x - (a + b) // 2, x - paeth]).astype(np.uint8)  # (5, h, stride)
    v = cands.astype(np.int64)
    cost = np.where(v < 128, v, 256 - v).sum(axis=2)  # (5, h)
    best = np.argmin(cost, axis=0)  # the first filter wins ties
    raw = np.empty((height, stride + 1), dtype=np.uint8)
    raw[:, 0] = best
    raw[:, 1:] = cands[best, np.arange(height)]
    z = zlib.compressobj(1, zlib.DEFLATED, 15, 8, zlib.Z_FILTERED)
    idat = b"".join(z.compress(row.tobytes()) for row in raw) + z.flush()

    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xffffffff)

    return bytearray(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
                     + b"".join(chunk(b"IDAT", idat[i:i + 8192]) for i in range(0, len(idat), 8192))
                     + chunk(b"IEND", b""))


# --- sampling, kernels, float textures ---

def imageInterpolatedSample(data, width, height, fx, fy):
    """Bilinear RGBA sample (0..1 floats) at (fx, fy) in 0..1, texture coordinates clamped,
    texels wrapping (filters.rs interpolated_sample, SampleWrap::Repeat)."""
    width, height = pyarg.cint(width), pyarg.cint(height)
    fx, fy = pyarg.f32(pyarg.double(fx)), pyarg.f32(pyarg.double(fy))
    img = _get(data)
    if img is None or width <= 0 or height <= 0 or len(img) < width * height * 4:
        _fail("Unacceptable array size.")
    fx, fy = F32(min(max(fx, 0.0), 1.0)), F32(min(max(fy, 0.0), 1.0))
    px, py = F32(width) * fx, F32(height) * fy
    flx, fly = np.floor(px), np.floor(py)
    tx, ty = px - flx, py - fly
    ix, iy = int(flx), int(fly)

    def index(x, y):
        wx = (width + x % width) % width
        wy = (height + y % height) % height
        return (width * wy + wx) * 4

    def texel(i, c):
        return F32(img[i + c]) / F32(255) if i + c < len(img) else F32(0)

    i00 = index(ix, iy)
    if px == flx and py == fly:
        return tuple(float(texel(i00, c)) for c in range(4))
    i10, i01, i11 = index(ix + 1, iy), index(ix, iy + 1), index(ix + 1, iy + 1)
    sx, sy = F32(1) - tx, F32(1) - ty
    out = []
    for c in range(4):
        v = (sx * texel(i00, c) + texel(i10, c) * tx) * sy + (sx * texel(i01, c) + texel(i11, c) * tx) * ty
        out.append(float(min(v, F32(1))))
    return tuple(out)


def imageKernelProcess(data, width, height, bpp, kernel, userData=None):
    """Calls kernel(image, offset, pixelBytes, userData) for every pixel; what the kernel
    leaves in pixelBytes (one bytearray reused for all calls) becomes the output pixel."""
    src = _get(data)
    if src is None or not len(src):
        _fail("Cannot get image data from object.")
    width, height, bpp = pyarg.cint(width), pyarg.cint(height), pyarg.cint(bpp)
    if bpp < 1:
        _fail("Bytes per pixel should be > 0.")
    total = pyarg.toCInt(width * height * bpp)
    if len(src) < total:
        _fail("Not enough data for specified dimensions/bytes per pixel.")
    if not callable(kernel):
        _fail("Kernel method object is not callable.")
    src = bytes(src)
    pixel = bytearray(bpp)
    out = bytearray(max(total, 0))
    ofs = 0
    while total - bpp >= ofs:
        pixel[:] = src[ofs:ofs + bpp]
        kernel(data, ofs, pixel, userData)
        result = bytes(pixel[:bpp]).ljust(bpp, b"\0")
        out[ofs:ofs + bpp] = result
        ofs += bpp
    return out


TEXRGBAFLOAT_FLAG_NOHDR, TEXRGBAFLOAT_FLAG_SCALEANDBIAS, TEXRGBAFLOAT_FLAG_RGB = 1, 2, 4
TEXRGBAFLOAT_FLAG_TOLINEAR, TEXRGBAFLOAT_FLAG_TOGAMMA, TEXRGBAFLOAT_FLAG_NORMALIZE = 8, 16, 32


def _f32bits(bits):
    return np.array([bits], dtype=np.uint32).view(F32)[0]


def _texFloatPost(v, flags):
    """18005cc60: TEXRGBAFLOAT_FLAG_* processing of (n, 4) float32 RGBA."""
    rgb = v[:, :3]
    if flags & TEXRGBAFLOAT_FLAG_TOLINEAR:
        rgb[:] = np.where(rgb <= _f32bits(0x3d20e411), rgb / _f32bits(0x414eb852),
                          np.power((rgb + _f32bits(0x3d6147ae)) / _f32bits(0x3f870a3d), _f32bits(0x4019999a)))
    if flags & TEXRGBAFLOAT_FLAG_TOGAMMA:
        rgb[:] = np.where(rgb <= _f32bits(0x3b473ee5), rgb * _f32bits(0x414eb852),
                          np.power(rgb, _f32bits(0x3ed55555)) * _f32bits(0x3f870a3d) - _f32bits(0x3d6147ae))
    if flags & TEXRGBAFLOAT_FLAG_SCALEANDBIAS:
        v[:] = v * F32(2) - F32(1)
    if flags & TEXRGBAFLOAT_FLAG_NORMALIZE:
        v[:, 0], v[:, 1], v[:, 2] = image._normalize3(v[:, 0], v[:, 1], v[:, 2])
    if flags & TEXRGBAFLOAT_FLAG_RGB:
        return v[:, :3]
    return v


def _hdrToFloat(data, pixels, hdrType):
    def floats(count):
        a = np.zeros(count, dtype=F32)
        n = min(count, len(data) // 4)
        a[:n] = data[:n * 4].view('<f4')
        return a
    if hdrType == 0:
        f = floats(pixels * 3).reshape(pixels, 3)
        return np.concatenate([f, np.ones((pixels, 1), dtype=F32)], axis=1)
    if hdrType == 1:
        return floats(pixels * 4).reshape(pixels, 4)
    if hdrType == 2:
        f = floats(pixels)
        return np.stack([f, f, f, np.ones(pixels, dtype=F32)], axis=1)
    if hdrType == 3:
        a = np.zeros(pixels * 4, dtype=np.uint16)
        n = min(pixels * 4, len(data) // 2)
        a[:n] = data[:n * 2].view('<u2')
        return a.view(np.float16).astype(F32).reshape(pixels, 4)
    return None


def imageGetTexRGBAFloat(texture, flags=0, offset=0):
    """(bytearray of float32 RGBA or RGB, whether HDR data was used)."""
    import copy

    import inc_noesis
    from util import textures

    if not isinstance(texture, inc_noesis.NoeTexture):
        _fail("Invalid texture object.")
    flags, offset = pyarg.masked(flags, 32), pyarg.cint(offset)
    pixels = max(int(texture.width) * int(texture.height), 0)
    channels = 3 if flags & TEXRGBAFLOAT_FLAG_RGB else 4

    def result(v, hdr):
        if v is None:  # a failed conversion hands back an uninitialized buffer of the full size
            return bytearray(pixels * channels * 4), False
        return bytearray(np.ascontiguousarray(v, dtype='<f4').tobytes()), hdr

    hdrData = getattr(texture, "hdrData", None)
    if hdrData is not None and not flags & TEXRGBAFLOAT_FLAG_NOHDR:
        buf = _get(hdrData)
        if buf is None:
            return result(None, False)
        hdrType = int(texture.hdrType)
        need = {0: pixels * 12, 1: pixels * 16, 2: pixels * 4, 3: pixels * 8}.get(hdrType, pixels)
        if len(buf) < need:
            sys.stdout.write("WARNING: Image_GetTexRGBAFloat failed because HDR data buffer is too small.\n")
            return result(None, False)
        v = _hdrToFloat(buf[max(offset, 0):], pixels, hdrType)
        return result(None if v is None else _texFloatPost(v, flags), True)
    source = texture
    if offset:
        source = copy.copy(texture)
        source.pixelData = texture.pixelData[offset:]
    rgba = textures.toRGBA32(source)
    if rgba is None:
        return result(None, False)
    b = np.zeros(pixels * 4, dtype=np.uint8)
    raw = np.frombuffer(bytes(rgba), dtype=np.uint8)[:pixels * 4]
    b[:len(raw)] = raw
    return result(_texFloatPost(b.astype(F32).reshape(pixels, 4) / F32(255), flags), False)
