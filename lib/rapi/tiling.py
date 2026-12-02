"""Image (un)tiling and swizzling for rapi.image*: Xbox 360 (XGUntileSurface), Morton order
(Image_MortonOrderEx), PSP (Noesis_(Un)TwiddlePSP) and PS2 (Noesis_(Un)TwiddlePS2, the
simulated GS local memory, Noesis_WriteAndReadbackPS2Explicit32). Ported from openoesis-core
image.rs / image_tiles/tiles.rs: the same byte layout, with every per-texel loop turned into
index arrays (gathers and scatters in numpy). Where the original's sequential loop writes the
same destination twice, the later write wins (scatterLast)."""
import numpy as np

U8 = np.uint8
I64 = np.int64


def scatterLast(dst, idx, vals):
    """dst[idx] = vals with the original's loop order: of repeated indices, the last one wins."""
    if not len(idx):
        return
    rev = idx[::-1]
    u, first = np.unique(rev, return_index=True)
    dst[u] = vals[::-1][first]


def _padded(data, size):
    """The first `size` bytes of data, zero-padded (reads past the buffer give 0)."""
    out = np.zeros(max(size, 0), dtype=U8)
    n = min(len(out), len(data))
    out[:n] = data[:n]
    return out


# --- Xbox 360 ---------------------------------------------------------------------------

def _logBpp(texelPitch):
    return (texelPitch >> 2) + ((texelPitch >> 1) >> (texelPitch >> 2))


def xgTiledOffset(x, y, width, texelPitch):
    """XGAddress2DTiledOffset scaled to bytes (u32 arithmetic), for arrays x, y."""
    x, y = np.asarray(x, dtype=I64), np.asarray(y, dtype=I64)
    alignedWidth = (width + 31) & ~31
    logBpp = _logBpp(texelPitch)
    macro = ((x >> 5) + (y >> 5) * (alignedWidth >> 5)) << (logBpp + 7)
    micro = ((x & 7) + ((y & 6) << 2)) << logBpp
    offset = (macro + ((micro & ~15) << 1) + (micro & 15) + ((y & 8) << (3 + logBpp)) + ((y & 1) << 4)) & 0xFFFFFFFF
    out = ((offset & ~511) << 3) + ((offset & 448) << 2) + (offset & 63) + ((y & 16) << 7) \
        + (((((y & 8) >> 2) + (x >> 3)) & 3) << 6)
    return out & 0xFFFFFFFF


def untile360(src, width, height, texelPitch, rowPitch, dstSize):
    """XGUntileSurface over `width` x `height` elements of `texelPitch` bytes into a linear
    buffer of dstSize bytes, rowPitch bytes a row; copies clipped to both buffers."""
    dst = np.zeros(dstSize, dtype=U8)
    logBpp = _logBpp(texelPitch)
    elem = 1 << logBpp
    if width <= 0 or height <= 0:
        return dst
    y, x = np.divmod(np.arange(width * height, dtype=I64), width)
    so = xgTiledOffset(x, y, width, texelPitch)
    d = y * rowPitch + (x << logBpp)
    b = np.arange(elem, dtype=I64)
    so, d = (so[:, None] + b).ravel(), (d[:, None] + b).ravel()
    ok = (d < dstSize) & (so < len(src))
    so, d = so[ok], d[ok]
    if elem * width <= rowPitch:
        dst[d] = src[so]  # rows and elements do not overlap
    else:
        scatterLast(dst, d, src[so])
    return dst


# --- Morton order -----------------------------------------------------------------------

MORTONFLAG_FROM_MORTON = 1
MORTONFLAG_Y_FIRST = 2


def _log2(v):
    n = 0
    while v > 1:
        v >>= 1
        n += 1
    return n


def mortonIndex(width, height, flags):
    """Morton index of every texel in raster order: the bits of x and y interleaved (x first
    unless MORTONFLAG_Y_FIRST), leftover bits of the longer axis after them."""
    bx, by = _log2(width), _log2(height)
    posX, posY = [], []
    bit = 0
    while bx + by:
        for axis in ((posY, posX) if flags & MORTONFLAG_Y_FIRST else (posX, posY)):
            n = bx if axis is posX else by
            if n:
                axis.append(bit)
                bit += 1
                if axis is posX:
                    bx -= 1
                else:
                    by -= 1
    xs, ys = np.arange(width, dtype=I64), np.arange(height, dtype=I64)
    mx = np.zeros(width, dtype=I64)
    for i, p in enumerate(posX):
        mx |= ((xs >> i) & 1) << p
    my = np.zeros(height, dtype=I64)
    for i, p in enumerate(posY):
        my |= ((ys >> i) & 1) << p
    return ((my[:, None] | mx[None, :]) & 0xFFFFFFFF).ravel()


def mortonOrder(src, width, height, bpp, flags):
    """Image_MortonOrderEx (engine 1800278a0): linear -> Morton, or Morton -> linear with
    MORTONFLAG_FROM_MORTON, into a buffer the size of src."""
    dst = np.zeros(len(src), dtype=U8)
    total = width * height * bpp
    morton = mortonIndex(width, height, flags) * bpp
    # Morton indices stay below 2^(log2 w + log2 h) <= w * h: every texel is copied
    linear = np.arange(width * height, dtype=I64) * bpp
    ok = morton + bpp <= total
    morton, linear = morton[ok], linear[ok]
    b = np.arange(bpp, dtype=I64)
    morton, linear = (morton[:, None] + b).ravel(), (linear[:, None] + b).ravel()
    if flags & MORTONFLAG_FROM_MORTON:
        dst[linear] = src[morton]
    else:
        scatterLast(dst, morton, src[linear])
    return dst


# --- PSP --------------------------------------------------------------------------------

def _cdiv(a, b):
    """C integer division (truncating toward zero)."""
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b >= 0) else -q


def _pspRowBytes(width, bpp):
    if bpp < 5:
        return _cdiv(width, 2)
    return ((bpp + (7 if bpp < 0 else 0)) >> 3) * width


def swizzlePSP(data, width, height, bpp, twiddle):
    """Noesis_UntwiddlePSP / Noesis_TwiddlePSP on a copy of data: 16-byte x 8-row blocks.
    Only the first rowBytes * height bytes are rewritten; data smaller than that comes back
    unchanged."""
    out = np.array(data, dtype=U8)
    row = _pspRowBytes(width, bpp)
    size = len(out)
    if row < 0 or height < 0 or size < row * height:
        return out
    n = row * height
    tmp = np.zeros(n, dtype=U8)
    if size > 0 and row > 0:
        blocksX = -(-row // 16)
        blocks = np.arange(-(-size // 128), dtype=I64)
        bx, by = (blocks % blocksX) * 16, (blocks // blocksX) * 8
        k = np.arange(128, dtype=I64)
        col = (bx[:, None] + k % 16).ravel()
        r = (by[:, None] + k // 16).ravel()
        tiled = (blocks[:, None] * 128 + k).ravel()
        ok = (col < row) & (r < height)
        linear, tiled = (r * row + col)[ok], tiled[ok]
        if twiddle:
            ok = (tiled < size) & (tiled < n)
            tmp[tiled[ok]] = out[linear[ok]]
        else:
            inside = tiled < size
            tmp[linear[inside]] = out[tiled[inside]]
    out[:n] = tmp
    return out


# --- PS2 GS memory ----------------------------------------------------------------------

BLOCK32 = np.array([0, 1, 4, 5, 16, 17, 20, 21, 2, 3, 6, 7, 18, 19, 22, 23,
                    8, 9, 12, 13, 24, 25, 28, 29, 10, 11, 14, 15, 26, 27, 30, 31], dtype=I64)
COLUMN_WORD32 = np.array([0, 1, 4, 5, 8, 9, 12, 13, 2, 3, 6, 7, 10, 11, 14, 15], dtype=I64)
COLUMN_WORD32_ALT = np.array([0, 1, 4, 5, 2, 3, 6, 7, 8, 9, 12, 13, 10, 11, 14, 15], dtype=I64)
BLOCK16 = np.array([0, 2, 8, 10, 1, 3, 9, 11, 4, 6, 12, 14, 5, 7, 13, 15,
                    16, 18, 24, 26, 17, 19, 25, 27, 20, 22, 28, 30, 21, 23, 29, 31], dtype=I64)
COLUMN_WORD16S = np.array([0, 1, 4, 5, 8, 9, 12, 13, 0, 1, 4, 5, 8, 9, 12, 13,
                           2, 3, 6, 7, 10, 11, 14, 15, 2, 3, 6, 7, 10, 11, 14, 15], dtype=I64)
COLUMN_WORD16 = np.array([0, 1, 4, 5, 8, 9, 12, 13, 2, 3, 6, 7, 10, 11, 14, 15,
                          0, 1, 4, 5, 8, 9, 12, 13, 2, 3, 6, 7, 10, 11, 14, 15], dtype=I64)
COLUMN_HALF16S = np.array([0] * 8 + [1] * 8 + [0] * 8 + [1] * 8, dtype=I64)
COLUMN_HALF16 = np.array([0] * 16 + [1] * 16, dtype=I64)
BLOCK8 = BLOCK32
_W8A = [0, 1, 4, 5, 8, 9, 12, 13, 0, 1, 4, 5, 8, 9, 12, 13, 2, 3, 6, 7, 10, 11, 14, 15, 2, 3, 6, 7, 10, 11, 14, 15]
_W8B = [8, 9, 12, 13, 0, 1, 4, 5, 8, 9, 12, 13, 0, 1, 4, 5, 10, 11, 14, 15, 2, 3, 6, 7, 10, 11, 14, 15, 2, 3, 6, 7]
COLUMN_WORD8 = np.array(_W8A + _W8B + _W8B + _W8A, dtype=I64)
COLUMN_BYTE8 = np.array(([0] * 8 + [2] * 8) * 2 + ([1] * 8 + [3] * 8) * 2, dtype=I64)
BLOCK4 = BLOCK16
_W4A = [0, 1, 4, 5, 8, 9, 12, 13] * 4 + [2, 3, 6, 7, 10, 11, 14, 15] * 4
_W4B = [8, 9, 12, 13, 0, 1, 4, 5] * 4 + [10, 11, 14, 15, 2, 3, 6, 7] * 4
COLUMN_WORD4 = np.array(_W4A + _W4B + _W4B + _W4A, dtype=I64)
_N4A = [0] * 8 + [2] * 8 + [4] * 8 + [6] * 8
_N4B = [1] * 8 + [3] * 8 + [5] * 8 + [7] * 8
COLUMN_NIBBLE4 = np.array(_N4A * 2 + _N4B * 2, dtype=I64)

CT32, CT32ALT, CT16, CT16S, T8, T4 = range(6)


def gsMem(width, height):
    """Simulated GS local memory: a power-of-two square of at least 1024 x 1024 words."""
    def side(v):
        v = max(v, 1)
        return max(1 << (v - 1).bit_length(), 1024)
    return np.zeros(side(width) * side(height) * 4, dtype=U8)


def _addr32(x, y, dbw, column):
    page = (y // 32) * dbw + x // 64
    by, yy, bx = (y % 32) // 8, y % 8, (x % 64) // 8
    return column[(x % 8) + (yy % 2) * 8] + (yy // 2 + (BLOCK32[bx + by * 8] + page * 32) * 4) * 16


def _addr16(x, y, dbw, word, half):
    page = (y // 64) * dbw + x // 64
    by, yy, bx = (y % 64) // 8, y % 8, (x % 64) // 16
    i = (x % 16) + (yy % 2) * 16
    return half[i] + (word[i] + (yy // 2 + (BLOCK16[bx + by * 4] + page * 32) * 4) * 16) * 2


def _addr8(x, y, dbw):
    page = (y // 64) * (dbw >> 1) + x // 128
    by, yy, bx, rx = (y % 64) // 16, y % 16, (x % 128) // 16, x % 16
    cy, ry = yy // 4, yy % 4
    word = COLUMN_WORD8[rx + (ry + (cy & 1) * 4) * 16] + (cy + (BLOCK8[bx + by * 8] + page * 32) * 4) * 16
    return COLUMN_BYTE8[rx + ry * 16] + word * 4


def _addr4(x, y, dbw):
    """Nibble address (byte * 2 + high nibble)."""
    page = (y // 128) * (dbw >> 1) + x // 128
    by, yy, bx, rx = (y % 128) // 16, y % 16, (x % 128) // 32, x % 32
    cy, ry = yy // 4, yy % 4
    word = (cy + (BLOCK4[bx + by * 4] + page * 32) * 4) * 16 + COLUMN_WORD4[rx + (ry + (cy & 1) * 4) * 32]
    nibble = COLUMN_NIBBLE4[rx + ry * 32]
    return (word * 4 + (nibble >> 1)) * 2 + (nibble & 1)


def _nibbles(b):
    out = np.empty(len(b) * 2, dtype=U8)
    out[0::2], out[1::2] = b & 15, b >> 4
    return out


def _packNibbles(n):
    return (n[0::2] | (n[1::2] << 4)).astype(U8)


def gsTransfer(mem, fmt, dbw, rw, rh, data, write):
    """Transfer an rw x rh rectangle at the origin between data (sequential pixels; a uint8
    array changed in place when reading back) and GS memory in format fmt with buffer width
    dbw. Reads past data give 0, writes past it are dropped, as are GS addresses outside
    the memory."""
    rw, rh = max(rw, 0), max(rh, 0)
    count = rw * rh
    if not count:
        return
    y, x = np.divmod(np.arange(count, dtype=I64), rw)
    if fmt == T4:
        at = _addr4(x, y, dbw)
        nib = _nibbles(mem)
        ok = (at >= 0) & ((at >> 1) < len(mem))
        if write:
            src = _nibbles(_padded(data, (count + 1) // 2))[:count]
            scatterLast(nib, at[ok], src[ok])
            mem[:] = _packNibbles(nib)
        else:
            dn = _nibbles(data)
            i = np.arange(count, dtype=I64)
            ok &= i < len(dn)
            dn[i[ok]] = nib[at[ok]]
            data[:] = _packNibbles(dn)
        return
    if fmt in (CT32, CT32ALT):
        at, n = _addr32(x, y, dbw, COLUMN_WORD32 if fmt == CT32 else COLUMN_WORD32_ALT) * 4, 4
    elif fmt in (CT16, CT16S):
        word, half = (COLUMN_WORD16, COLUMN_HALF16) if fmt == CT16 else (COLUMN_WORD16S, COLUMN_HALF16S)
        at, n = _addr16(x, y, dbw, word, half) * 2, 2
    else:
        at, n = _addr8(x, y, dbw), 1
    ok = (at >= 0) & (at + n <= len(mem))
    b = np.arange(n, dtype=I64)
    if write:
        src = _padded(data, count * n).reshape(count, n)
        scatterLast(mem, (at[ok, None] + b).ravel(), src[ok].ravel())
    else:
        vals = np.zeros((count, n), dtype=U8)
        vals[ok] = mem[at[ok, None] + b]
        m = min(len(data), count * n)
        data[:m] = vals.ravel()[:m]


def _ps2Swizzle8Index(x, y, width):
    sel = ((y + 2) >> 2) & 1
    block = (y & ~15) * width + (x & ~15) * 2
    column = ((((y >> 1) & 6) ^ (y & 1)) * 2) * width + (((x - sel * 4) & 7) * 4)
    return block + column + (((x >> 2) & 2) + ((y >> 1) & 1))


def _ps2Swizzle8(data, width, height, twiddle):
    n = max(width * height, 0)
    tmp = _padded(data, n)
    y, x = np.divmod(np.arange(n, dtype=I64), max(width, 1))
    linear = y * width + x
    swizzled = _ps2Swizzle8Index(x, y, width)
    dst, src = (swizzled, linear) if twiddle else (linear, swizzled)
    ok = (dst >= 0) & (dst < n) & (dst < len(data))
    dst, src = dst[ok], src[ok]
    inside = (src >= 0) & (src < n)
    vals = np.zeros(len(src), dtype=U8)
    vals[inside] = tmp[src[inside]]
    scatterLast(data, dst, vals)


def swizzlePS2(data, width, height, bpp, twiddle):
    """Noesis_UntwiddlePS2 / Noesis_TwiddlePS2 (engine 180057430 / 180057490) on a copy of
    data. bpp 4, 8, 16 or 32; -8 and -16 select the PSMT8 GS path and PSMCT16S. Other depths
    leave the data unchanged."""
    data = np.array(data, dtype=U8)
    if bpp == 8:
        _ps2Swizzle8(data, width, height, twiddle)
        return data
    w, h = width, height
    if bpp == 4:
        fmt, ctW, ctH = T4, _cdiv(w, 2), _cdiv(h, 4)
    elif bpp == -8:
        fmt, ctW, ctH = T8, _cdiv(w, 2), _cdiv(h, 2)
    elif bpp in (16, -16):
        fmt = CT16 if bpp == 16 else CT16S
        ctW, ctH = (_cdiv(w, 2), h) if twiddle else (w, _cdiv(h, 2))
    elif bpp == 32:
        fmt, ctW, ctH = CT32, w, h
    else:
        return data
    mem = gsMem(w, h)
    if bpp == 32:
        # both directions go through CT32, with the two column tables swapped
        first, second = (CT32ALT, CT32) if twiddle else (CT32, CT32ALT)
        gsTransfer(mem, first, _cdiv(w, 64), w, h, data, True)
        gsTransfer(mem, second, _cdiv(w, 64), w, h, data, False)
    elif twiddle:
        gsTransfer(mem, fmt, _cdiv(w, 64), w, h, data, True)
        gsTransfer(mem, CT32, _cdiv(ctW, 64), ctW, ctH, data, False)
    else:
        gsTransfer(mem, CT32, _cdiv(ctW, 64), ctW, ctH, data, True)
        gsTransfer(mem, fmt, _cdiv(w, 64), w, h, data, False)
    return data


def _wrap32(v):
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v & 0x80000000 else v


def ps2WriteAndReadback32(data, writeW, writeH, width, height, bpp):
    """Noesis_WriteAndReadbackPS2Explicit32 (engine 180025cf0): data written into GS memory
    as a writeW x writeH PSMCT32 rectangle, read back as a width x height image of bpp bits
    (4, 8, 16 or 32; other depths leave it unchanged). A buffer the size of data."""
    size = max(_cdiv(_wrap32(_wrap32(_wrap32(width * height) * bpp) + 7), 8), 0)
    tmp = _padded(data, size)
    n = min(size, len(data))
    mem = gsMem(width, height)
    gsTransfer(mem, CT32, _cdiv(_wrap32(writeW + 63), 64), writeW, writeH, tmp, True)
    fmt = {4: T4, 8: T8, 16: CT16, 32: CT32ALT}.get(bpp)
    if fmt is not None:
        gsTransfer(mem, fmt, _cdiv(_wrap32(width + 63), 64), width, height, tmp, False)
    out = np.array(data, dtype=U8)
    out[:n] = tmp[:n]
    return out
