"""ETC1/ETC2/EAC decoding (rapi.imageDecodeETC) and the PICA200 ETC1(A4) variant
(rapi.imageDecodePICA200ETC1), ported from openoesis' image_codecs/etc.rs and vectorised over
blocks with numpy.

Noesis decodes ETC through NoesisMisc_ETC_DecodeRaw32 in plugins/noesis_misc.dll, which wraps
Ericsson's etcpack reference decoder (decompressBlockETC2c, decompressBlockAlphaC,
decompressBlockAlpha16bitC with PGM byte order, decompressBlockETC21BitAlphaC); openoesis
follows that code, including how the planes are combined into RGBA32, and this gives the same
bytes. Only the (width / 4) x (height / 4) whole blocks are decoded; missing data repeats the
previous block like the original."""
import numpy as np

from noesis import pyarg

# etcpack's format ids, as NoesisMisc maps the format strings
ETC1, RGB, RGBA, RGBA1, R, RG, SRGB, SRGBA, SRGBA1 = 0, 1, 3, 4, 5, 6, 9, 10, 11

# NoesisMisc's format string parser (case-insensitive): (format, signed)
_FORMATS = {
    "r": (R, False), "rg": (RG, False), "rs": (R, True), "rgs": (RG, True),
    "rgb": (RGB, False), "rgb1": (ETC1, False), "srgb": (SRGB, False),
    "rgba": (RGBA, False), "rgba8": (RGBA, False), "srgba": (SRGBA, False), "srgba8": (SRGBA, False),
    "rgba1": (RGBA1, False), "srgba1": (SRGBA1, False),
}


def parseFormat(s):
    """(format, signed) for a format string, or None."""
    return _FORMATS.get(s.lower()) if s.isascii() else None


# EAC modifier bases (alphaBase in etcpack, 180a7a510)
ALPHA_BASE = np.array([
    [-15, -9, -6, -3], [-13, -10, -7, -3], [-13, -8, -5, -2], [-13, -6, -4, -2],
    [-12, -8, -6, -3], [-11, -9, -7, -3], [-11, -8, -7, -4], [-11, -8, -5, -3],
    [-10, -8, -6, -2], [-10, -8, -5, -2], [-10, -8, -4, -2], [-10, -7, -5, -2],
    [-10, -7, -4, -3], [-10, -3, -2, -1], [-9, -8, -6, -4], [-9, -7, -5, -3],
], dtype=np.int64)

# ETC1 intensity modifiers (compressParams), as [a, b, -a, -b] per table
MODIFIERS = np.array([
    [2, 8, -2, -8], [5, 17, -5, -17], [9, 29, -9, -29], [13, 42, -13, -42],
    [18, 60, -18, -60], [24, 80, -24, -80], [33, 106, -33, -106], [47, 183, -47, -183],
], dtype=np.int64)

# T/H mode distances
DISTANCES = np.array([3, 6, 11, 16, 23, 32, 41, 64], dtype=np.int64)

# output texel p = y * 4 + x reads the block's texel x * 4 + y
_P = np.arange(16)
_X, _Y = _P % 4, _P // 4
_XMAJOR = _X * 4 + _Y


def _alphaTable():
    """alphaTable[table byte][index] of etcpack's setupAlphaTable, (256, 8)."""
    t = np.arange(256)
    mul = (t >> 4)[:, None]
    i = np.arange(8)
    base = ALPHA_BASE[(t & 15)[:, None], 3 - i % 4]
    return mul * np.where(i < 4, base, -base - 1)


_ALPHA_TABLE = _alphaTable()


def _bits(v, hi, count):
    return (v >> (hi + 1 - count)) & ((1 << count) - 1)


def _ext4(v):
    return v << 4 | v


def _ext5(v):
    return v << 3 | v >> 2


def _eacIndices(blocks):
    """3-bit EAC indices of (n, 8) blocks, per output texel (y * 4 + x): (n, 16)."""
    v = blocks.astype(np.uint64)
    word = np.zeros(len(blocks), dtype=np.uint64)
    for k in range(8):
        word = word << np.uint64(8) | v[:, k]
    shifts = (45 - 3 * _XMAJOR).astype(np.uint64)
    return ((word[:, None] >> shifts[None, :]) & np.uint64(7)).astype(np.int64)


def _decodeEac8(blocks):
    """decompressBlockAlphaC: 8-bit EAC alpha, (n, 16)."""
    idx = _eacIndices(blocks)
    base = blocks[:, 0].astype(np.int64)[:, None]
    return np.clip(base + _ALPHA_TABLE[blocks[:, 1][:, None], idx], 0, 255).astype(np.uint8)


def _decodeEac11Hi(blocks, signed):
    """decompressBlockAlpha16bitC as NoesisMisc builds it (PGM order): the high byte of each
    16-bit value (get16bits11bits / get16bits11signed), signed values offset by 0x8000."""
    b0 = blocks[:, 0].astype(np.int64)
    base = ((b0 ^ 0x80) if signed else b0)[:, None]  # i8 + 128 for signed
    table = (blocks[:, 1] & 15).astype(np.int64)[:, None]
    mul = (blocks[:, 1] >> 4).astype(np.int64)[:, None]
    index = _eacIndices(blocks)
    tab = -ALPHA_BASE[table, 3 - index % 4] - 1
    positive = index // 4 == 1
    tab = np.where(positive, tab, tab + 1)
    v = tab * 8
    v = np.where(mul != 0, v * mul, v // 8)  # tab * 8 / 8 is exact
    v = np.where(positive, v, -v)
    if signed:
        b = base - 128
        b = np.where(b == -128, -127, b)
        e = np.clip(v + b * 8, -1023, 1023)
        a = np.abs(e)
        s = (a >> 5) + a * 32
        out = np.where(e < 0, -s, s) & 0xffff
        out = (out + 0x8000) & 0xffff
    else:
        e = base * 8 + 4 + v
        clamped = np.maximum(e, 0)
        out = np.where(e > 0x7ff, 0xffff, ((clamped >> 6) + clamped * 32) & 0xffff)
    return (out >> 8).astype(np.uint8)


def _decodeColor(blocks, punch):
    """ETC1 / ETC2 colour blocks (decompressBlockETC2c / decompressBlockETC21BitAlphaC) of
    (n, 8) blocks: RGB (n, 16, 3) and alpha (n, 16). `punch` selects RGBA1 semantics: bit 33
    is the opaque flag and the mode is always differential."""
    b = blocks.astype(np.int64)
    hi = b[:, 0] << 24 | b[:, 1] << 16 | b[:, 2] << 8 | b[:, 3]
    lo = b[:, 4] << 24 | b[:, 5] << 16 | b[:, 6] << 8 | b[:, 7]
    hiC = hi[:, None]  # broadcast over texels
    diff = (hi & 2 != 0) | punch
    opaque = (hi & 2 != 0) | (not punch)
    flip = hi & 1 != 0
    # per-texel colour index: (msb << 1) | lsb of block texel x * 4 + y
    i = _XMAJOR[None, :]
    idx = ((lo[:, None] >> (i + 16)) & 1) << 1 | ((lo[:, None] >> i) & 1)

    def sext3(v):
        return np.where(v & 4 != 0, v - 8, v)

    base = [_bits(hi, 31, 5), _bits(hi, 23, 5), _bits(hi, 15, 5)]
    total = [base[0] + sext3(_bits(hi, 26, 3)), base[1] + sext3(_bits(hi, 18, 3)), base[2] + sext3(_bits(hi, 10, 3))]
    out0 = [(t < 0) | (t >= 32) for t in total]
    tMode = diff & out0[0]
    hMode = diff & ~out0[0] & out0[1]
    planar = diff & ~out0[0] & ~out0[1] & out0[2]

    # sub-block modes: differential (5-bit base + delta) or individual (two 4-bit colours)
    c1 = np.stack([np.where(diff, _ext5(base[k]), _ext4(_bits(hi, 31 - 8 * k, 4))) for k in range(3)], -1)
    c2 = np.stack([np.where(diff, _ext5(np.clip(total[k], 0, 31)), _ext4(_bits(hi, 27 - 8 * k, 4)))
                   for k in range(3)], -1)
    second = np.where(flip[:, None], (_Y >= 2)[None, :], (_X >= 2)[None, :])
    tables = np.where(second, _bits(hiC, 4, 3), _bits(hiC, 7, 3))
    subOpaque = opaque | ~diff
    m = MODIFIERS[tables, idx]
    # punch-through without the opaque bit: no 'a' modifiers
    m = np.where(~subOpaque[:, None] & (idx & 1 == 0), 0, m)
    c = np.where(second[..., None], c2[:, None, :], c1[:, None, :])
    rgb = c + m[..., None]

    # T mode
    tc1 = np.stack([_ext4(_bits(hi, 28, 2) << 2 | _bits(hi, 25, 2)), _ext4(_bits(hi, 23, 4)), _ext4(_bits(hi, 19, 4))], -1)
    tc2 = np.stack([_ext4(_bits(hi, 15, 4)), _ext4(_bits(hi, 11, 4)), _ext4(_bits(hi, 7, 4))], -1)
    d = DISTANCES[_bits(hi, 3, 2) << 1 | (hi & 1)][:, None]
    tPaint = np.stack([tc1, tc2 + d, tc2, tc2 - d], 1)  # (n, 4, 3)
    # H mode
    r1 = _bits(hi, 30, 4)
    g1 = _bits(hi, 26, 3) << 1 | _bits(hi, 20, 1)
    b1 = _bits(hi, 19, 1) << 3 | _bits(hi, 17, 3)
    r2, g2, b2 = _bits(hi, 14, 4), _bits(hi, 10, 4), _bits(hi, 6, 4)
    v1 = r1 << 8 | g1 << 4 | b1
    v2 = r2 << 8 | g2 << 4 | b2
    hd = DISTANCES[_bits(hi, 2, 1) << 2 | (hi & 1) << 1 | (v1 >= v2)][:, None]
    hc1 = np.stack([_ext4(r1), _ext4(g1), _ext4(b1)], -1)
    hc2 = np.stack([_ext4(r2), _ext4(g2), _ext4(b2)], -1)
    hPaint = np.stack([hc1 + hd, hc1 - hd, hc2 + hd, hc2 - hd], 1)
    rows = np.arange(len(blocks))[:, None]
    rgb = np.where(tMode[:, None, None], tPaint[rows, idx], rgb)
    rgb = np.where(hMode[:, None, None], hPaint[rows, idx], rgb)

    # planar (always opaque)
    def pb(h, n):
        # bit field of the 64-bit block: bits h..h-n+1
        return _bits(hi, h - 32, n) if h - n + 1 >= 32 else _bits(lo, h, n)

    def e6(x):
        return x << 2 | x >> 4

    def e7(x):
        return x << 1 | x >> 6

    o = np.stack([e6(pb(62, 6)), e7(pb(56, 1) << 6 | pb(54, 6)), e6(pb(48, 1) << 5 | pb(44, 2) << 3 | pb(41, 3))], -1)
    h = np.stack([e6(pb(38, 5) << 1 | pb(32, 1)), e7(pb(31, 7)), e6(pb(24, 6))], -1)
    vv = np.stack([e6(pb(18, 6)), e7(pb(12, 7)), e6(pb(5, 6))], -1)
    xs, ys = _X[None, :, None], _Y[None, :, None]
    o, h, vv = o[:, None, :], h[:, None, :], vv[:, None, :]
    planarRgb = (xs * (h - o) + ys * (vv - o) + 4 * o + 2) >> 2
    rgb = np.where(planar[:, None, None], planarRgb, rgb)

    transparent = ~(opaque | planar)[:, None] & (idx == 2)
    rgb = np.where(transparent[..., None], 0, np.clip(rgb, 0, 255)).astype(np.uint8)
    alpha = np.where(transparent, 0, 255).astype(np.uint8)
    return rgb, alpha


def _blockBytes(src, nb, fmt):
    """The bytes each block reads, as (alpha, r, g, colour) arrays of (nb, 8): whole blocks
    straight from the data; once it runs out, the original keeps the previous block's bytes
    (8-byte reads need all 8 bytes, colour bytes are read one at a time)."""
    hasAlpha = fmt in (RGBA, RGBA1, R, RG, SRGBA, SRGBA1)
    parts = []
    if fmt in (RGBA, SRGBA):
        parts = ["a", "c"]
    elif fmt == R:
        parts = ["r"]
    elif fmt == RG:
        parts = ["r", "g"]
    else:
        parts = ["c"]
    stride = 8 * len(parts)
    full = min(nb, len(src) // stride)
    whole = src[:full * stride].reshape(full, len(parts), 8)
    arrays = {p: np.zeros((nb, 8), dtype=np.uint8) for p in "argc"}
    for k, p in enumerate(parts):
        arrays[p][:full] = whole[:, k]
    if full < nb:
        # the first block past the data, then the same bytes for all the rest
        first = 2 if hasAlpha else 0
        state = {p: (arrays[p][full - 1].copy() if full else np.zeros(8, dtype=np.uint8)) for p in "argc"}
        if not full:
            state["c"][:] = [first, 0, 0, 0, first, 0, 0, 0]
        ofs = full * stride
        for p in parts:
            if p == "c":
                n = min(8, len(src) - ofs)
                state["c"][:n] = src[ofs:ofs + n]
                ofs += n
            elif ofs + 8 <= len(src):
                state[p][:] = src[ofs:ofs + 8]
                ofs += 8
        for p in "argc":
            arrays[p][full:] = state[p]
    return arrays["a"], arrays["r"], arrays["g"], arrays["c"]


def decode(src, width, height, fmt, signed):
    """NoesisMisc_ETC_DecodeRaw32: RGBA32 bytes of the (width / 4) x (height / 4) whole
    blocks; `src` is a uint8 array."""
    bw, bh = width // 4, height // 4
    nb = bw * bh
    hasAlpha = fmt in (RGBA, RGBA1, R, RG, SRGBA, SRGBA1)
    out = np.zeros((height, width, 4), dtype=np.uint8)
    if not hasAlpha or fmt in (R, RG):
        out[..., 3] = 255
    if nb == 0:
        return out.tobytes()
    alphaB, rB, gB, colorB = _blockBytes(src, nb, fmt)
    tex = np.zeros((nb, 16, 4), dtype=np.uint8)
    if fmt in (R, RG):
        r = _decodeEac11Hi(rB, signed)
        if fmt == R:
            tex[..., 0] = tex[..., 1] = tex[..., 2] = r
        else:
            tex[..., 0] = r
            tex[..., 1] = _decodeEac11Hi(gB, signed)
        tex[..., 3] = 255
    else:
        punch = fmt in (RGBA1, SRGBA1)
        rgb, alpha = _decodeColor(colorB, punch)
        tex[..., :3] = rgb
        if fmt in (RGBA, SRGBA):
            tex[..., 3] = _decodeEac8(alphaB)
        elif punch:
            tex[..., 3] = alpha
        else:
            tex[..., 3] = 255
    out[:bh * 4, :bw * 4] = tex.reshape(bh, bw, 4, 4, 4).transpose(0, 2, 1, 3, 4).reshape(bh * 4, bw * 4, 4)
    return out.tobytes()


def untilePICA200(src, width, height, blockSize, swap):
    """Image_UntilePICA200ETC (180027ad0): 2x2 groups of blocks to linear block order; with
    `swap` the last 8 bytes of every block are byte-reversed. Bytes past the data are 0."""
    bh = ((height + 7) >> 2) & ~1
    bw = ((width + 7) >> 2) & ~1
    total = bh * bw
    padded = np.zeros(total * blockSize, dtype=np.uint8)
    n = min(len(src), len(padded))
    padded[:n] = src[:n]
    # tiled group g = (r / 2) * (bw / 2) + c / 2 holds (r, c), (r, c+1), (r+1, c), (r+1, c+1)
    tiled = padded.reshape(bh // 2, bw // 2, 2, 2, blockSize)
    dst = tiled.transpose(0, 2, 1, 3, 4).reshape(total, blockSize).copy()
    if swap and blockSize >= 8:
        dst[:, blockSize - 8:] = dst[:, blockSize - 8:][:, ::-1]
    return dst


def decodePICA200(src, width, height, alpha):
    """Image_DecodePICA200ETC: PICA200 (3DS) ETC1, optionally with a 4-bit alpha block in
    front of each colour block. None when the dimensions are not multiples of 8."""
    if width & 7 or height & 7:
        return None
    w, h = max(width, 0), max(height, 0)
    if not w or not h:
        # (negative sizes would make the original allocate gigabytes)
        return b""
    blockSize = 16 if alpha else 8
    linear = untilePICA200(src, w, h, blockSize, True)
    blocks = (h >> 2) * (w >> 2)
    color = np.ascontiguousarray(linear[:blocks, blockSize - 8:])
    out = np.frombuffer(decode(color.reshape(-1), w, h, ETC1, False), dtype=np.uint8).reshape(h, w, 4).copy()
    if alpha:
        a = linear[:blocks, :8]
        # nibble k of the little-endian 64-bit word: (a >> 4k) & 15
        nib = np.stack([a & 15, a >> 4], -1).reshape(blocks, 16)
        n = nib[:, _XMAJOR].astype(np.uint8)  # per output texel y * 4 + x: nibble x * 4 + y
        bw = w // 4
        vals = (n << 4 | n).reshape(h // 4, bw, 4, 4).transpose(0, 2, 1, 3).reshape(h, w)
        out[..., 3] = vals
    return out.tobytes()


# --- the rapi wrappers (argument checks and messages of openoesis-python image_codecs.rs) ---

def _get(data):
    if data is None or isinstance(data, str):
        return None
    try:
        return np.frombuffer(memoryview(data).cast('B'), dtype=np.uint8)
    except (TypeError, ValueError):
        return None


def imageDecodeETC(data, width, height, format):
    """RGBA32 from ETC1/ETC2/EAC blocks; `format` is NoesisMisc's string (R, RG, Rs, RGs, RGB,
    RGB1, sRGB, RGBA, RGBA8, sRGBA, sRGBA8, RGBA1, sRGBA1; case-insensitive)."""
    width, height = pyarg.cint(width), pyarg.cint(height)
    if not isinstance(format, str):
        raise TypeError("argument 'format': '%s' object cannot be converted to 'PyString'" % type(format).__name__)
    if width < 1 or height < 1:
        raise RuntimeError("Bad image dimensions.")
    src = _get(data)
    if src is None or not len(src):
        raise RuntimeError("Bad arguments.")
    parsed = parseFormat(format)
    if parsed is None:
        raise RuntimeError("ETC decoding error.")
    return bytearray(decode(src, width, height, parsed[0], parsed[1]))


def imageDecodePICA200ETC1(data, width, height, alpha, flags=0):
    """3DS ETC1 (`alpha` 1: ETC1-A4). `flags` is passed on by the wrapper, unused by the
    engine. Dimensions that are not multiples of 8 only log an error in the original, whose
    buffer then stays uninitialized: zeros here."""
    width, height, alpha = pyarg.cint(width), pyarg.cint(height), pyarg.cint(alpha)
    pyarg.cint(flags)
    src = _get(data)
    if src is None or not len(src):
        raise RuntimeError("Bad data.")
    out = decodePICA200(src, width, height, alpha != 0)
    if out is None:
        out = bytes(max(width * height * 4, 0))
    return bytearray(out)
