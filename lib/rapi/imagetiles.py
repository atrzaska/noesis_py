"""rapi.image* tiling, console character and related functions: argument checks, error messages
and return types (bytes vs bytearray) of the NoesisPython.dll wrappers, as openoesis-python
image_tiles.rs has them; the work is in rapi/tiling.py (block-linear GOBs, 1D thin, PICA200),
rapi/consoles.py (characters, N64, Jaguar, tile helpers, text, Midway DMA) and rapi/psx.py
(MDEC). Where a wrapper reports two errors in a row, the last one (the one Python sees) is
used."""
import numpy as np

from noesis import pyarg
from rapi import tiling, consoles, psx
from rapi.imageops import _get

M32 = 0xFFFFFFFF
wrap32 = consoles.wrap32
cdiv = consoles.cdiv


def _fail(message):
    raise RuntimeError(message)


def _source(data, message):
    src = _get(data)
    if src is None:
        _fail(message)
    return src


def _nonempty(data, message):
    src = _source(data, message)
    if not len(src):
        _fail(message)
    return src


def _writable(data):
    """A writable uint8 view of a buffer, or None for read-only ones (bytes)."""
    try:
        mv = memoryview(data).cast('B')
    except (TypeError, ValueError):
        return None
    if mv.readonly:
        return None
    return np.frombuffer(mv, dtype=np.uint8)


def _sequence(obj):
    return list(obj) if isinstance(obj, (list, tuple)) else None


def _asInt(obj):
    """PyLong_AsLong-like: the int the wrappers store (-1 for non-ints)."""
    if isinstance(obj, float):
        return -1
    try:
        v = pyarg.signed(obj, 64)
    except (TypeError, OverflowError):
        return -1
    return wrap32(v)


def _bytearray(a):
    return bytearray(np.ascontiguousarray(a, dtype=np.uint8).tobytes())


def _bytes(a):
    return np.ascontiguousarray(a, dtype=np.uint8).tobytes()


# --- block-linear GOBs / 1D thin ----------------------------------------------------------

def _blockLinear(data, width, height, bpe, blockHeight, untile):
    width, height, bpe, blockHeight = (pyarg.cint(v) for v in (width, height, bpe, blockHeight))
    src = _nonempty(data, "Bad arguments.")
    size = wrap32(wrap32(bpe * height) * width) & M32
    size = max(size, 1 if untile else 0x200)
    if size > 0x7FFFFFFF:
        _fail("Bad arguments.")
    if blockHeight == 0:
        bh = tiling.gobBlockHeight(height, 4)
    elif blockHeight < 0:
        bh = tiling.gobBlockHeight(height, wrap32(-blockHeight))
    else:
        bh = blockHeight
    return _bytearray(tiling.blockLinearGobs(size, src, width, height, bh, bpe, not untile))


def imageUntileBlockLinearGOB(data, width, height, bpe, blockHeight=0):
    """Tegra / Switch block-linear (GOB) data to linear; blockHeight in GOBs, 0 for the default
    for the height (at most 16), negative for the default with at most 1 << -blockHeight."""
    return _blockLinear(data, width, height, bpe, blockHeight, True)


def imageTileBlockLinearGOB(data, width, height, bpe, blockHeight=0):
    return _blockLinear(data, width, height, bpe, blockHeight, False)


def imageBlockLinearGOBBlockHeight(height, log2Max):
    height, log2Max = pyarg.cint(height), pyarg.cint(log2Max)
    return wrap32(tiling.gobBlockHeight(height, log2Max))


def imageBlockLinearGOBMaxBlockHeight(height, flags=0):
    height, flags = pyarg.cint(height), pyarg.cint(flags)
    return wrap32(tiling.gobMaxBlockHeight(height, flags))


def _thin(data, width, height, bits, blockCompressed, untile):
    width, height, bits, blockCompressed = (pyarg.cint(v) for v in (width, height, bits, blockCompressed))
    src = _nonempty(data, "Bad arguments.")
    mask = 31 if blockCompressed else 7

    def align(v):
        return ((v & M32) + mask) & M32 & ~mask
    size = ((align(height) * align(width)) & M32) * (bits & M32) & M32
    size >>= 3
    if size > 0x7FFFFFFF:
        _fail("Bad arguments.")
    return _bytearray(tiling.thin1d(size, src, width, height, bits, blockCompressed != 0, untile))


def imageUntile1dThin(data, width, height, bits, blockCompressed):
    """AMD 1D thin micro-tiled data (8x8-element tiles) to linear; bits per texel, or per
    texel of 4x4 blocks with blockCompressed."""
    return _thin(data, width, height, bits, blockCompressed, True)


def imageTile1dThin(data, width, height, bits, blockCompressed):
    return _thin(data, width, height, bits, blockCompressed, False)


# --- PICA200 ------------------------------------------------------------------------------

def _pica(data, width, height, size, flags, f):
    width, height, size, flags = (pyarg.cint(v) for v in (width, height, size, flags))
    src = _nonempty(data, "Bad data.")
    return _bytearray(f(src, width, height, size, flags & M32))


def imageUntilePICA200Raw(data, width, height, bpp, flags=0):
    """3DS (PICA200) tiled pixels of bpp (1-8) bytes to linear; flags are not used."""
    return _pica(data, width, height, bpp, flags, lambda s, w, h, b, f: tiling.pica200Raw(s, w, h, b, False))


def imageTilePICA200Raw(data, width, height, bpp, flags=0):
    return _pica(data, width, height, bpp, flags, lambda s, w, h, b, f: tiling.pica200Raw(s, w, h, b, True))


def imageUntilePICA200ETC(data, width, height, blockSize, flags=0):
    """3DS ETC1 blocks (blockSize bytes) from 2x2-block groups to linear block order; flag 1
    byte-swaps the last 8 bytes of every block."""
    return _pica(data, width, height, blockSize, flags, lambda s, w, h, b, f: tiling.pica200ETC(s, w, h, b, f, False))


def imageTilePICA200ETC(data, width, height, blockSize, flags=0):
    return _pica(data, width, height, blockSize, flags, lambda s, w, h, b, f: tiling.pica200ETC(s, w, h, b, f, True))


# --- tile arranging -----------------------------------------------------------------------

def imageArrangeTiles(data, bpp, tileW, tileH, pageWidth, lut):
    bpp, tileW, tileH, pageWidth = (pyarg.cint(v) for v in (bpp, tileW, tileH, pageWidth))
    src = _source(data, "Bad parameters.")
    row = wrap32(bpp * pageWidth)
    if len(src) < row * tileH or tileW < 1 or tileH < 1 or pageWidth < 1 or row == 0:
        _fail("Bad parameters.")
    items = _sequence(lut)
    if not items:
        _fail("LUT is not a list/tuple or is empty.")
    return _bytearray(consoles.arrangeTiles(src, bpp, tileW, tileH, pageWidth, [_asInt(v) for v in items]))


def imageChopTiles8x8(data, width, height, flags):
    width, height, flags = (pyarg.cint(v) for v in (width, height, flags))
    src = _source(data, "Bad image buffer.")
    if len(src) < width * height:
        _fail("Bad image buffer.")
    return consoles.chopTiles8x8(src, width, height, flags)


def imageTileInto32(dest, dw, dh, src, sw, sh, hflags, vflags):
    dw, dh, sw, sh, hflags, vflags = (pyarg.cint(v) for v in (dw, dh, sw, sh, hflags, vflags))
    dst = _source(dest, "Bad params.")
    source = _source(src, "Bad params.").copy()  # the source may be the destination buffer
    if len(dst) < 1 or not len(source):
        _fail("Bad params.")
    if len(source) < sw * sh * 4 or len(dst) < dw * dh * 4:
        _fail("Buffer too small.")
    if sw < 1 or sh < 1:
        _fail("Bad params.")
    out = _writable(dest)
    if out is None:
        _fail("Invalid bytes/array type specified.")
    consoles.tileInto32(out, dw, dh, source, sw, sh, hflags, vflags)
    return None


# --- N64 ----------------------------------------------------------------------------------

def _tmem(data, width, height, bpp, write):
    width, height, bpp = (pyarg.cint(v) for v in (width, height, bpp))
    src = _nonempty(data, "Bad arguments.")
    rowBytes = cdiv(wrap32(wrap32(width * bpp) + 7), 8)
    if rowBytes & 7:
        _fail("Rows must be aligned to 64 bits.")
    if rowBytes * height > len(src):
        _fail("Not enough bytes in buffer.")
    elem = cdiv(wrap32(bpp + 7), 8)
    if elem in (1, 2, 4):
        return _bytes(consoles.n64TMEM(src, rowBytes, height, elem, write))
    return bytes(len(src))


def imageN64ReadTMEM(data, width, height, bpp):
    """N64 texture memory to linear: odd rows have the 32-bit words of each 64-bit word
    swapped."""
    return _tmem(data, width, height, bpp, False)


def imageN64WriteTMEM(data, width, height, bpp):
    return _tmem(data, width, height, bpp, True)


def imageN64DecodeRGBA32(data, pal, width, height, fmt, size, flags):
    """N64 texels to rgba32: fmt 0 RGBA, 2 CI, 3 IA, 4 I; size 0-3 for 4/8/16/32 bits. Flags:
    1 ignores alpha, 2 little-endian 16/32-bit data, 4 alpha for I texels."""
    width, height, fmt, size, flags = (pyarg.cint(v) for v in (width, height, fmt, size, flags))
    tex = _nonempty(data, "Bad arguments.")
    out, error = consoles.n64DecodeRGBA32(tex, _get(pal), width, height, fmt, size, flags)
    if error:
        _fail(error)
    return _bytearray(out)


# --- character formats --------------------------------------------------------------------

def _drawBuffers(dest, chars, pal):
    """The canvas (writable) and copies of the character and palette buffers (they may be the
    destination)."""
    d, c, p = _get(dest), _get(chars), _get(pal)
    if d is None or c is None or p is None:
        _fail("Bad buffer parameter.")
    canvas = _writable(dest)
    if canvas is None:
        _fail("Invalid bytes/array type specified.")
    return canvas, c.copy(), p.copy()


def _check(error):
    if error:
        _fail(error)


def imageNESDrawTile(dest, width, height, x, y, index, chars, pal, flags):
    width, height, x, y, index, flags = (pyarg.cint(v) for v in (width, height, x, y, index, flags))
    canvas, c, p = _drawBuffers(dest, chars, pal)
    _check(consoles.nesDrawTile(canvas, width, x, y, flags & M32, index, c, p))


def imageNESEncodeChar32(data, pal, flags):
    pyarg.cint(flags)
    src, p = _get(data), _get(pal)
    if src is None or p is None:
        _fail("Bad buffer parameter.")
    if len(src) < 0x100:
        _fail("Bad buffer parameter.")
    if len(p) < 12:
        _fail("Not enough palette data.")
    return _bytes(consoles.nesEncodeChar32(src, p))


def _convert(data, minimum, f):
    src = _source(data, "Bad buffer parameter.")
    if len(src) < minimum:
        _fail("Bad buffer parameter.")
    return _bytes(f(src))


def imageSNESDecodeCharMode1B0(data):
    return _convert(data, 32, consoles.snesDecodeMode1)


def imageSNESDecodeCharMode4B0(data):
    return _convert(data, 64, consoles.snesDecodeMode4)


def imageSNESEncodeCharMode1B0(data):
    return _convert(data, 64, lambda s: consoles.snesEncode(s, 4))


def imageSNESEncodeCharMode4B0(data):
    return _convert(data, 64, lambda s: consoles.snesEncode(s, 8))


def imageSNESExpandPalette(data, ramp):
    pyarg.cint(ramp)  # unused by the original
    return _convert(data, 0, consoles.snesExpandPalette)


def imageSNESMode1B0DrawTile(dest, width, height, x, y, tile, chars, pal, flags):
    width, height, x, y = (pyarg.cint(v) for v in (width, height, x, y))
    tile, flags = pyarg.signed(tile, 64), pyarg.cint(flags)
    canvas, c, p = _drawBuffers(dest, chars, pal)
    _check(consoles.snesDrawMode1(canvas, width, x, y, flags & M32, tile, c, p))


def imageSNESMode4B0DrawTile(dest, width, height, x, y, tile, chars, pal, flags):
    width, height, x, y = (pyarg.cint(v) for v in (width, height, x, y))
    tile, flags = pyarg.signed(tile, 64), pyarg.cint(flags)
    canvas, c, p = _drawBuffers(dest, chars, pal)
    _check(consoles.snesDrawMode4(canvas, width, x, y, flags & M32, tile, c, p))


def imageGenVDPDecodeChar(data):
    return _convert(data, 32, consoles.vdpDecodeChar)


def imageGenVDPEncodeChar(data):
    return _convert(data, 64, consoles.vdpEncodeChar)


def imageGenVDPExpandPalette(data, ramp):
    ramp = pyarg.cint(ramp)
    return _convert(data, 0, lambda s: consoles.vdpExpandPalette(s, ramp))


def imageGenVDPDrawTile(dest, width, height, x, y, tile, chars, pal, flags, tilesW=0, tilesH=0):
    width, height, x, y = (pyarg.cint(v) for v in (width, height, x, y))
    tile = pyarg.signed(tile, 64)
    flags, tilesW, tilesH = (pyarg.cint(v) for v in (flags, tilesW, tilesH))
    tw, th = (tilesW if tilesW > 0 else 1), (tilesH if tilesH > 0 else 1)
    canvas, c, p = _drawBuffers(dest, chars, pal)
    _check(consoles.vdpDrawTile(canvas, width, x, y, flags & M32, tile, c, p, tw, th))


def imageGameBoyDrawTile(dest, width, height, x, y, index, attr, chars, pal, flags):
    width, height, x, y, index, attr = (pyarg.cint(v) for v in (width, height, x, y, index, attr))
    flags = pyarg.cint(flags)
    canvas, c, p = _drawBuffers(dest, chars, pal)
    _check(consoles.gameBoyDrawTile(canvas, width, x, y, flags & M32, index, attr, c, p))


def imageK052109DrawTile(dest, width, height, x, y, tile, chars, pal, bank0, bank1, flags):
    width, height, x, y = (pyarg.cint(v) for v in (width, height, x, y))
    tile = pyarg.signed(tile, 64)
    bank0, bank1, flags = (pyarg.cint(v) for v in (bank0, bank1, flags))
    canvas, c, p = _drawBuffers(dest, chars, pal)
    _check(consoles.k052109DrawTile(canvas, width, height, x, y, flags & M32, tile, c, p, bank0, bank1))


# --- Jaguar -------------------------------------------------------------------------------

def imageJaguarCRYToRGBA(data, flags):
    pyarg.cint(flags)
    src = _source(data, "Bad image buffer.")
    if len(src) % 2:
        _fail("Bad image buffer.")
    return _bytes(consoles.jaguarCRYToRGBA(src))


def imageJaguarRGBAToCRY(data, flags):
    pyarg.cint(flags)
    src = _source(data, "Bad image buffer.")
    if len(src) % 4:
        _fail("Bad image buffer.")
    return _bytes(consoles.jaguarRGBAToCRY(src))


def imageJaguarDecodeWidth(code):
    return consoles.jaguarDecodeWidth(pyarg.cint(code))


def imageJaguarClosestWidth(width):
    return wrap32(consoles.jaguarClosestWidth(pyarg.cint(width)))


# --- text ---------------------------------------------------------------------------------

def imageDrawText8x8(dest, width, height, x, y, flags, color, text):
    width, height, x, y, flags = (pyarg.cint(v) for v in (width, height, x, y, flags))
    if not isinstance(text, str):
        raise TypeError("'%s' object is not an instance of 'str'" % type(text).__name__)
    img = _source(dest, "Bad image buffer.")
    if len(img) < width * height * 4:
        _fail("Bad image buffer.")
    c = _sequence(color)
    if c is None or len(c) <= 2:
        _fail("Expect list for text color object.")
    rgba = [0xFF] * 4
    for i, v in enumerate(c[:4]):
        rgba[i] = pyarg.cint(v) & 0xFF
    out = _writable(dest)
    if out is None:
        _fail("Invalid bytes/array type specified.")
    consoles.drawText8x8(out, width, height, x, y, flags, rgba, text.encode("utf-8"))


# --- PlayStation MDEC ---------------------------------------------------------------------

def imagePSXDecodeVideoFrame(data, version, width, height, qscale):
    """A version 2 or 3 PlayStation STR video frame to MDEC halfwords (for imagePSXMDEC)."""
    version, width, height, qscale = (pyarg.cint(v) for v in (version, width, height, qscale))
    src = _nonempty(data, "Failed to acquire buffer bytes")
    out = psx.decodeVideoFrame(src, version, width, height, qscale)
    if out is None:
        _fail("Unsupported frame version")
    return _bytearray(out)


def imagePSXMDEC(data, idct, chroma, luma, width, height):
    """MDEC halfwords to an rgba32 image; idct None for the standard IDCT basis, else 64 int16
    values in 1/65536 units; chroma / luma quantization tables of 64 bytes (zigzag order)."""
    width, height = pyarg.cint(width), pyarg.cint(height)
    src = _get(data)
    if src is None or not len(src) or len(src) % 2:
        _fail("Invalid MDEC data buffer")
    c = _get(chroma)
    if c is None or len(c) < 64:
        _fail("Invalid chroma quantization scale data buffer")
    lu = _get(luma)
    if lu is None or len(lu) < 64:
        _fail("Invalid luma quantization scale data buffer")
    table = None
    if idct is not None:
        table = _get(idct)
        if table is None or len(table) < 128:
            _fail("Invalid IDCT data buffer")
    return _bytearray(psx.mdec(src, table, c, lu, width, height))


# --- Midway DMA ---------------------------------------------------------------------------

def mw_tw_dmagfxcopy(dest, x, y, dw, dh, pal, src, control, bitOffset, width, height):
    """The Midway T-unit / Wolf-unit DMA blitter: a width x height image from packed src at
    bitOffset into the dw x dh rgba32 canvas dest at (x, y), colors from the rgba32 pal."""
    x, y, dw, dh = (pyarg.cint(v) for v in (x, y, dw, dh))
    control, bitOffset, width, height = (pyarg.cint(v) for v in (control, bitOffset, width, height))
    d, p, s = _get(dest), _get(pal), _get(src)
    if d is None or p is None or s is None:
        _fail("Bad params.")
    if not len(d) or not len(p) or not len(s):
        _fail("Bad params.")
    p, s = p.copy(), s.copy()
    out = _writable(dest)
    if out is None:
        _fail("Invalid bytes/array type specified.")
    consoles.mwDmaGfxCopy(out, x, y, dw, dh, p, s, control, bitOffset, width, height)
