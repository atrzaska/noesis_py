"""DXT/BCn encoding (Noesis_EncodeDXT, engine 180019670) and Image_DXT_RemoveFlatFractionBlocks
(1800179a0). Ported from openoesis-core image_codecs/dxt_encode.rs: BC1-BC5 are the stb_dxt
build in noex64/noesis.dll (runtime-built tables, high quality mode, no dithering), run on all
blocks at once in numpy (the per-block refinement loop with its early exits becomes masks);
32-bit float where the engine uses it, same operation order, so the output is byte for byte
openoesis'. BC6H/BC7 encoding is not implemented (as in openoesis)."""
import numpy as np

F32 = np.float32
I64 = np.int64
U8 = np.uint8

MIDPOINTS5 = np.array([
    0x3c807fed, 0x3d40c0f0, 0x3da0a06f, 0x3de4e50c, 0x3e149492, 0x3e34b4d0, 0x3e54d4cc, 0x3e76f6d7,
    0x3e8c8c93, 0x3e9c9c91, 0x3eacacb0, 0x3ebdbdb6, 0x3ececedd, 0x3edededb, 0x3eeeeefa, 0x3f000000,
    0x3f088883, 0x3f109093, 0x3f189891, 0x3f212125, 0x3f29a9a8, 0x3f31b1b8, 0x3f39b9b6, 0x3f42424a,
    0x3f4acacd, 0x3f52d2cc, 0x3f5adadc, 0x3f63635e, 0x3f6bebf2, 0x3f73f3f1, 0x3f7bfc01, 0x3f800000,
], dtype=np.uint32).view(F32)
MIDPOINTS6 = np.array([
    0x3c007fed, 0x3cc0bfe4, 0x3d20a0f5, 0x3d60e0eb, 0x3d909071, 0x3db0b0f2, 0x3dd0d0ee, 0x3df0f0e9,
    0x3e088872, 0x3e1898b3, 0x3e28a8b1, 0x3e38b8ae, 0x3e48c8ac, 0x3e58d8ed, 0x3e68e8ea, 0x3e7afaf8,
    0x3e868683, 0x3e8e8e82, 0x3e9696a2, 0x3e9e9ea1, 0x3ea6a6a0, 0x3eaeae9f, 0x3eb6b6bf, 0x3ebebebe,
    0x3ec6c6bd, 0x3ececedd, 0x3ed6d6dc, 0x3edededb, 0x3ee6e6da, 0x3eeeeefa, 0x3ef6f6f9, 0x3f000000,
    0x3f048484, 0x3f088883, 0x3f0c8c93, 0x3f109093, 0x3f149492, 0x3f189891, 0x3f1c9ca2, 0x3f20a0a1,
    0x3f24a4a0, 0x3f28a8b1, 0x3f2cacb0, 0x3f30b0af, 0x3f34b4af, 0x3f38b8bf, 0x3f3cbcbe, 0x3f414142,
    0x3f45c5c5, 0x3f49c9c5, 0x3f4dcdd5, 0x3f51d1d4, 0x3f55d5d4, 0x3f59d9d3, 0x3f5ddde3, 0x3f61e1e3,
    0x3f65e5e2, 0x3f69e9e2, 0x3f6dedf2, 0x3f71f1f1, 0x3f75f5f1, 0x3f79fa01, 0x3f7dfe00, 0x3f800000,
], dtype=np.uint32).view(F32)

# noesis.NOE_ENCODEDXT_* and the FOURCCs imageEncodeDXT also takes
NOE_ENCODEDXT_BC1, NOE_ENCODEDXT_BC3, NOE_ENCODEDXT_BC4, NOE_ENCODEDXT_BC2 = 0, 1, 2, 3
NOE_ENCODEDXT_BC5, NOE_ENCODEDXT_BC6H, NOE_ENCODEDXT_BC6S, NOE_ENCODEDXT_BC7 = 4, 5, 6, 7
FOURCC_DXT1, FOURCC_DXT3, FOURCC_DXT5 = 0x31545844, 0x33545844, 0x35545844
FOURCC_ATI1, FOURCC_ATI2 = 0x31495441, 0x32495441
FOURCC_BC6H, FOURCC_BC6S, FOURCC_BC7X = 0x48364342, 0x53364342, 0x58374342

UNSUPPORTED = (NOE_ENCODEDXT_BC6H, NOE_ENCODEDXT_BC6S, FOURCC_BC6H, FOURCC_BC6S, NOE_ENCODEDXT_BC7, FOURCC_BC7X)


def _prepareOptTable(expand):
    """stb__PrepareOptTable: best (max, min) endpoint pair for each 8-bit value (the first
    pair, mn outer and mx inner, with the lowest error)."""
    e = expand.astype(I64)
    mine, maxe = e[:, None], e[None, :]  # [mn, mx]
    lerp = (2 * maxe + mine) // 3
    err = np.abs(lerp[None, :, :] - np.arange(256)[:, None, None]) + np.abs(maxe - mine)[None] * 3 // 100
    flat = err.reshape(256, -1)
    best = np.argmin(flat, axis=1)  # first minimum in (mn, mx) order
    mn, mx = np.divmod(best, len(expand))
    table = np.empty((256, 2), dtype=I64)
    table[:, 0], table[:, 1] = mx, mn
    return table


EXPAND5 = np.array([(i << 3) | (i >> 2) for i in range(32)], dtype=I64)
EXPAND6 = np.array([(i << 2) | (i >> 4) for i in range(64)], dtype=I64)
_tables = None


def _omatch():
    global _tables
    if _tables is None:
        _tables = (_prepareOptTable(EXPAND5), _prepareOptTable(EXPAND6))
    return _tables


def _mul8bit(a, b):
    t = a * b + 128
    return (t + (t >> 8)) >> 8


def _as16bit(p):
    """565 colour of (..., 3+) int pixels."""
    return (_mul8bit(p[..., 0], 31) << 11) + (_mul8bit(p[..., 1], 63) << 5) + _mul8bit(p[..., 2], 31)


def _from16bit(v):
    return np.stack([EXPAND5[v >> 11], EXPAND6[(v >> 5) & 0x3f], EXPAND5[v & 0x1f]], axis=-1)


def _evalColors(c0, c1):
    """(n, 4, 3) palettes of the blocks' endpoint pairs."""
    a, b = _from16bit(c0), _from16bit(c1)
    return np.stack([a, b, (2 * a + b) // 3, (2 * b + a) // 3], axis=1)


def _matchColors(block, color):
    """stb__MatchColorsBlock: 2-bit indices of (n, 16, 3) pixels against (n, 4, 3) palettes."""
    d = color[:, 0] - color[:, 1]  # (n, 3)
    stops = np.einsum('nkc,nc->nk', color, d)
    c0Point = stops[:, 1] + stops[:, 3]
    halfPoint = stops[:, 3] + stops[:, 2]
    c3Point = stops[:, 2] + stops[:, 0]
    dot = np.einsum('npc,nc->np', block, d) * 2
    idx = np.where(dot < halfPoint[:, None], np.where(dot < c0Point[:, None], 1, 3),
                   np.where(dot < c3Point[:, None], 2, 0))
    return (idx << (2 * np.arange(16, dtype=I64))).sum(axis=1)


def _optimizeColors(block):
    """stb__OptimizeColorsBlock: PCA endpoints (max16, min16) of (n, 16, 3) int pixels."""
    mu = (block.sum(axis=1) + 8) >> 4
    mn, mx = block.min(axis=1), block.max(axis=1)
    c = block - mu[:, None, :]
    r, g, b = c[..., 0], c[..., 1], c[..., 2]
    cov = np.stack([(r * r).sum(1), (r * g).sum(1), (r * b).sum(1), (g * g).sum(1), (g * b).sum(1), (b * b).sum(1)], axis=1)
    cv = cov.astype(F32) / F32(255.0)
    v = (mx - mn).astype(F32)
    vr, vg, vb = v[:, 0], v[:, 1], v[:, 2]
    for _ in range(4):
        r = vr * cv[:, 0] + vg * cv[:, 1] + vb * cv[:, 2]
        g = vr * cv[:, 1] + vg * cv[:, 3] + vb * cv[:, 4]
        b = vr * cv[:, 2] + vg * cv[:, 4] + vb * cv[:, 5]
        vr, vg, vb = r, g, b
    vr, vg, vb = vr.astype(np.float64), vg.astype(np.float64), vb.astype(np.float64)
    magn = np.maximum(np.maximum(np.abs(vr), np.abs(vg)), np.abs(vb))
    small = magn < 4.0
    with np.errstate(divide='ignore', invalid='ignore'):
        m = 512.0 / np.where(small, 1.0, magn)
    axis = np.stack([np.where(small, 299, np.trunc(vr * m)), np.where(small, 587, np.trunc(vg * m)),
                     np.where(small, 114, np.trunc(vb * m))], axis=1).astype(I64)
    d = np.einsum('npc,nc->np', block, axis)
    n = np.arange(len(block))
    maxp, minp = block[n, np.argmax(d, axis=1)], block[n, np.argmin(d, axis=1)]
    return _as16bit(maxp), _as16bit(minp)


def _quantize(x, scale, midpoints):
    x = np.where(x >= F32(0), np.where(x > F32(1), F32(1), x), F32(0)).astype(F32)
    q = np.trunc(x * F32(scale)).astype(I64)
    return np.where(x > midpoints[q], q + 1, q)


_W1 = np.array([3, 0, 2, 1], dtype=I64)
_PRODS = np.array([0x090000, 0x000900, 0x040102, 0x010402], dtype=I64)


def _refine(block, mask):
    """stb__RefineBlock: least-squares endpoints (max16, min16) for each block's indices."""
    o5, o6 = _omatch()
    uniform = ((mask ^ ((mask << 2) & 0xFFFFFFFF)) < 4)
    s = (block.sum(axis=1) + 8) >> 4
    umax = (o5[s[:, 0], 0] << 11) | (o6[s[:, 1], 0] << 5) | o5[s[:, 2], 0]
    umin = (o5[s[:, 0], 1] << 11) | (o6[s[:, 1], 1] << 5) | o5[s[:, 2], 1]
    step = (mask[:, None] >> (2 * np.arange(16, dtype=I64))) & 3
    akku = _PRODS[step].sum(axis=1)
    at1 = (_W1[step][..., None] * block).sum(axis=1)
    at2 = 3 * block.sum(axis=1) - at1
    xx, yy, xy = akku >> 16, (akku >> 8) & 0xff, akku & 0xff
    with np.errstate(divide='ignore', invalid='ignore', over='ignore'):
        f = F32(F32(3.0) / F32(255.0)) / (xx * yy - xy * xy).astype(F32)
        hi = at1 * yy[:, None] - at2 * xy[:, None]
        lo = at2 * xx[:, None] - at1 * xy[:, None]
        hq = [_quantize(hi[:, c].astype(F32) * f, s_, m) for c, s_, m in ((0, 31.0, MIDPOINTS5), (1, 63.0, MIDPOINTS6), (2, 31.0, MIDPOINTS5))]
        lq = [_quantize(lo[:, c].astype(F32) * f, s_, m) for c, s_, m in ((0, 31.0, MIDPOINTS5), (1, 63.0, MIDPOINTS6), (2, 31.0, MIDPOINTS5))]
    nmax = (hq[0] << 11) | (hq[1] << 5) | hq[2]
    nmin = (lq[0] << 11) | (lq[1] << 5) | lq[2]
    return np.where(uniform, umax, nmax), np.where(uniform, umin, nmin)


def compressColorBlocks(block):
    """stb__CompressColorBlock (high quality, no dither) of (n, 16, 4) int RGBA blocks: (n, 8)
    bytes. A block is solid when all four channels of its texels are equal."""
    o5, o6 = _omatch()
    n = len(block)
    rgb = block[..., :3]
    solid = (block == block[:, :1, :]).all(axis=(1, 2))
    max16, min16 = _optimizeColors(rgb)
    mask = np.zeros(n, dtype=I64)
    differ = max16 != min16
    if differ.any():
        mask[differ] = _matchColors(rgb[differ], _evalColors(max16[differ], min16[differ]))
    active = ~solid
    for _ in range(2):
        if not active.any():
            break
        idx = np.nonzero(active)[0]
        last = mask[idx]
        oldMax, oldMin = max16[idx], min16[idx]
        nmax, nmin = _refine(rgb[idx], mask[idx])
        max16[idx], min16[idx] = nmax, nmin
        changed = (oldMin != nmin) | (oldMax != nmax)
        same = nmax == nmin
        mask[idx[changed & same]] = 0
        go = changed & ~same
        newMask = last.copy()
        if go.any():
            newMask[go] = _matchColors(rgb[idx[go]], _evalColors(nmax[go], nmin[go]))
            mask[idx[go]] = newMask[go]
        active[:] = False
        active[idx[go & (newMask != last)]] = True
    p = block[:, 0]
    smax = (o5[p[:, 0], 0] << 11) | (o6[p[:, 1], 0] << 5) | o5[p[:, 2], 0]
    smin = (o5[p[:, 0], 1] << 11) | (o6[p[:, 1], 1] << 5) | o5[p[:, 2], 1]
    max16 = np.where(solid, smax, max16)
    min16 = np.where(solid, smin, min16)
    mask = np.where(solid, 0xaaaaaaaa, mask)
    swap = max16 < min16
    max16, min16 = np.where(swap, min16, max16), np.where(swap, max16, min16)
    mask = np.where(swap, mask ^ 0x55555555, mask)
    out = np.empty((n, 8), dtype=U8)
    out[:, 0:2] = max16.astype('<u2').view(U8).reshape(n, 2)
    out[:, 2:4] = min16.astype('<u2').view(U8).reshape(n, 2)
    out[:, 4:8] = mask.astype('<u4').view(U8).reshape(n, 4)
    return out


def compressAlphaBlocks(values):
    """stb__CompressAlphaBlock of (n, 16) int values: (n, 8) bytes."""
    n = len(values)
    mn, mx = values.min(axis=1), values.max(axis=1)
    dist = mx - mn
    dist4, dist2 = (dist * 4)[:, None], (dist * 2)[:, None]
    bias = np.where(dist < 8, dist - 1, dist // 2 + 2) - mn * 7
    a = values * 7 + bias[:, None]
    t = a >= dist4
    ind = np.where(t, 4, 0)
    a = a - np.where(t, dist4, 0)
    t = a >= dist2
    ind = ind + np.where(t, 2, 0)
    a = a - np.where(t, dist2, 0)
    ind = ind + (a >= dist[:, None])
    ind = -ind & 7
    ind = ind ^ (ind < 2)
    bits = (ind << (3 * np.arange(16, dtype=I64))).sum(axis=1)
    out = np.empty((n, 8), dtype=U8)
    out[:, 0], out[:, 1] = mx, mn
    out[:, 2:8] = (bits[:, None] >> (8 * np.arange(6, dtype=I64))) & 0xff
    return out


def _blocks(src, width, height, stride):
    """(n, 16, 4) int RGBA texels of the 4x4 blocks (row-major), edge texels repeated;
    channels past the stride read as 0 (alpha 255), bytes past the buffer as 0."""
    aw, ah = (width + 3) & ~3, (height + 3) & ~3
    sy = np.minimum(np.arange(ah, dtype=I64), height - 1)
    sx = np.minimum(np.arange(aw, dtype=I64), width - 1)
    o = (sx[None, :] + sy[:, None] * width) * stride  # (ah, aw)
    px = np.empty((ah, aw, 4), dtype=I64)
    src = np.asarray(src, dtype=U8)
    for c in range(4):
        if stride < c + 1:
            px[..., c] = 255 if c == 3 else 0
        else:
            i = o + c
            ok = (i >= 0) & (i < len(src))
            px[..., c] = np.where(ok, src[np.where(ok, i, 0)] if len(src) else 0, 0)
    return px.reshape(ah // 4, 4, aw // 4, 4, 4).transpose(0, 2, 1, 3, 4).reshape(-1, 16, 4)


def encodeDXT(src, width, height, stride, fmt):
    """Noesis_EncodeDXT: `stride` bytes per source pixel. None for BC6H/BC7."""
    if fmt in UNSUPPORTED:
        return None
    aw, ah = (width + 3) & ~3, (height + 3) & ~3
    if fmt in (NOE_ENCODEDXT_BC1, NOE_ENCODEDXT_BC4, FOURCC_DXT1, FOURCC_ATI1):
        blockSize, size = 8, aw * ah // 2
    else:
        blockSize, size = 16, aw * ah
    block = _blocks(src, width, height, stride)
    if fmt in (NOE_ENCODEDXT_BC1, FOURCC_DXT1):
        out = compressColorBlocks(block)
    elif fmt in (NOE_ENCODEDXT_BC3, FOURCC_DXT5, NOE_ENCODEDXT_BC2, FOURCC_DXT3):
        if fmt in (NOE_ENCODEDXT_BC3, FOURCC_DXT5):
            alpha = compressAlphaBlocks(block[..., 3])
        else:
            a = block[..., 3]
            alpha = ((a[:, 1::2] & 0xf0) | (a[:, 0::2] >> 4)).astype(U8)
        opaque = block.copy()
        opaque[..., 3] = 255
        out = np.concatenate([alpha, compressColorBlocks(opaque)], axis=1)
    elif fmt in (NOE_ENCODEDXT_BC4, FOURCC_ATI1):
        out = compressAlphaBlocks(block[..., 0])
    elif fmt in (NOE_ENCODEDXT_BC5, FOURCC_ATI2):
        out = np.concatenate([compressAlphaBlocks(block[..., 0]), compressAlphaBlocks(block[..., 1])], axis=1)
    else:
        return bytearray(size)
    return bytearray(out.astype(U8).tobytes()[:size].ljust(size, b"\0"))


_TWO = np.array([0x3f2aaa3b], dtype=np.uint32).view(F32)[0]  # 0.66666
_ONE = np.array([0x3eaaaa3b], dtype=np.uint32).view(F32)[0]  # 0.33333


def _encode565(c):
    """180017940: float BGR (n, 3) to 565, scaled by 32/64 and clamped."""
    def q(v, s, mx):
        return np.minimum(np.trunc(v * F32(s)).astype(I64) & 0xFFFFFFFF, mx)
    return ((q(c[:, 2], 32.0, 31) << 6 | q(c[:, 1], 64.0, 63)) << 5 | q(c[:, 0], 32.0, 31)) & 0xffff


def removeFlatFractionBlocks(data, fmt):
    """Image_DXT_RemoveFlatFractionBlocks on a copy of data: colour blocks that only use the
    two interpolated colours (indices 2/3) are rewritten to use them as endpoints. fmt is
    NOESISTEX_DXT1/3/5 (3/4/5), which sets the block size."""
    out = np.array(data, dtype=U8)
    blockSize = 8 if fmt == 3 else 16
    dxt1 = fmt == 3
    count = min(len(out), 2 ** 31 - 1) // blockSize
    if not count:
        return out
    blocks = out[:count * blockSize].reshape(count, blockSize)
    b = blocks[:, blockSize - 8:].astype(I64)
    c0 = b[:, 0] | (b[:, 1] << 8)
    c1 = b[:, 2] | (b[:, 3] << 8)
    mask = b[:, 4] | (b[:, 5] << 8) | (b[:, 6] << 16) | (b[:, 7] << 24)
    idx = (mask[:, None] >> (2 * np.arange(16, dtype=I64))) & 3
    threeColor = dxt1 & (c0 <= c1)
    flat = (((idx == 2) | (idx == 3)) & ~(threeColor[:, None] & (idx == 3))).all(axis=1)
    if not flat.any():
        return out
    c0, c1, idx, threeColor = c0[flat], c1[flat], idx[flat], threeColor[flat]

    def unpack(c):
        return np.stack([(c & 0x1f).astype(F32) / F32(31.0), ((c >> 5) & 0x3f).astype(F32) / F32(63.0),
                         (c >> 11).astype(F32) / F32(31.0)], axis=1)
    a, bb = unpack(c0), unpack(c1)
    half = bb * F32(0.5) + a * F32(0.5)
    p0 = np.where(threeColor[:, None], half, bb * _ONE + a * _TWO)
    p1 = np.where(threeColor[:, None], F32(0), bb * _TWO + a * _ONE)
    n0, n1 = _encode565(p0), _encode565(p1)
    m = ((idx == 3).astype(I64) << (2 * np.arange(16, dtype=I64))).sum(axis=1)
    rows = np.nonzero(flat)[0]
    tail = blocks[rows, blockSize - 8:]
    tail[:, 0], tail[:, 1] = n0 & 0xff, n0 >> 8
    tail[:, 2], tail[:, 3] = n1 & 0xff, n1 >> 8
    for i in range(4):
        tail[:, 4 + i] = (m >> (8 * i)) & 0xff
    blocks[rows, blockSize - 8:] = tail
    return out
