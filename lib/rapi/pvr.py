"""PVRTC 1/2 decoder (rapi.imageDecodePVRTC, the engine's Image_DecodePVRTC/Ex), ported from
openoesis' image_codecs/pvrtc.rs and vectorised over pixels with numpy.

Noesis has its own float based decoder in Noesis64.exe (14004dff0): per-pixel modulation
records, averaging of the 2bpp pixels that are not stored, and bilinear (or, with
PVRTC_DECODE_BICUBIC, bicubic) upscaling of the block colours. This follows openoesis' port in
32-bit float with the same operation order, so the output is the same byte for byte. Words
the original reads past the end of the data (twiddled non-square images) read as 0."""
import numpy as np

from noesis import pyarg

PVRTC_DECODE_PVRTC2 = 1
PVRTC_DECODE_LINEARORDER = 2
PVRTC_DECODE_BICUBIC = 4
PVRTC_DECODE_PVRTC2_ROTATE_BLOCK_PAL = 8
PVRTC_DECODE_PVRTC2_NO_OR_WITH_0_ALPHA = 16

# PVRTC2 hard-transition sub-modes, [modulation][y quadrant][x quadrant] (140378b60)
HARD_MODES = np.array([
    1, 1, 1, 1, 1, 1, 1, 9, 1, 1, 1, 9, 1, 1, 9, 9, 2, 4, 4, 4, 4, 4, 4, 4, 4, 4, 10, 10, 4, 10, 10, 10, 3, 5, 5, 5, 7, 5,
    5, 5, 7, 7, 7, 5, 7, 7, 7, 7, 4, 6, 6, 6, 8, 8, 6, 6, 8, 8, 6, 6, 8, 8, 8, 6,
], dtype=np.int64)

F32 = np.float32
_CHUNK = 1 << 16  # pixels sampled at once (bounds the bicubic temporaries)


def _rem(a, b):
    """C/Rust integer remainder (sign of the dividend)."""
    return np.fmod(a, b)


def _div(a, b):
    """C/Rust integer division (truncates toward zero)."""
    return (a - np.fmod(a, b)) // b


def _spread(v):
    v = v.astype(np.int64) & 0xffffffff
    v = ((v << 8) ^ v) & 0x00ff00ff
    v = ((v << 4) ^ v) & 0x0f0f0f0f
    v = ((v << 2) ^ v) & 0x33333333
    return ((v << 1) ^ v) & 0x55555555


def _blockIndex(bx, by, blocksX, flags):
    """Block index: twiddled (y in the even bits, x in the odd ones) unless LINEARORDER."""
    bx = np.asarray(bx, dtype=np.int64)
    by = np.asarray(by, dtype=np.int64)
    if flags & PVRTC_DECODE_LINEARORDER == 0:
        v = (_spread(by) + _spread(bx) * 2) & 0xffffffff
        return v - ((v & 0x80000000) << 1)  # as i32
    return blocksX * by + bx


class _Words:
    """The little-endian 32-bit words of the data; reads out of range are 0."""

    def __init__(self, src):
        n = len(src) // 4
        self.words = np.frombuffer(src[:n * 4].tobytes(), dtype='<u4').astype(np.int64)

    def __call__(self, ofs):
        ofs = np.asarray(ofs, dtype=np.int64)
        i = ofs // 4  # every offset read is a multiple of 4
        ok = (ofs >= 0) & (i < len(self.words))
        out = np.zeros(ofs.shape, dtype=np.int64)
        out[ok] = self.words[i[ok]]
        return out


def _blockColors(word, bx, by, flags):
    """Colour A and B of every block as (by * bx, 4) float32 RGBA."""
    y, x = np.divmod(np.arange(by * bx, dtype=np.int64), bx)
    wd = word(_blockIndex(x, y, bx, flags) * 8 + 4)
    a = (wd >> 1) & 0x7fff
    bw = wd >> 16
    if flags & PVRTC_DECODE_PVRTC2 == 0:
        aOpaque = (a & 0x4000) != 0
        bOpaque = (bw & 0x8000) != 0
    else:
        aOpaque = bOpaque = (wd & 0x80000000) != 0
    n = len(wd)

    # colour A: 5/5/4 opaque or 4/4/3 + 3-bit alpha
    ca = np.empty((n, 4), dtype=F32)
    cs = np.where(aOpaque, 5, 4)
    s = np.where(aOpaque, 4, 3)
    mb = np.where(aOpaque, 15, 7)
    mrg = np.where(aOpaque, 31, 15)
    ca[:, 2] = (mb & a).astype(F32) / mb.astype(F32)
    ca[:, 1] = ((a >> s) & mrg).astype(F32) / mrg.astype(F32)
    ca[:, 0] = ((a >> (cs + s)) & mrg).astype(F32) / mrg.astype(F32)
    alpha = (((a >> 11) * 2) & 14).astype(F32) / F32(15)
    ca[:, 3] = np.where(aOpaque, F32(1), alpha)

    # colour B: 5/5/5 opaque or 4/4/4 + 3-bit alpha
    cb = np.empty((n, 4), dtype=F32)
    s = np.where(bOpaque, 5, 4)
    m = np.where(bOpaque, 31, 15)
    mf = m.astype(F32)
    cb[:, 2] = (m & bw).astype(F32) / mf
    cb[:, 1] = ((bw >> s) & m).astype(F32) / mf
    cb[:, 0] = ((bw >> (s * 2)) & m).astype(F32) / mf
    v = ((bw >> 12) * 2) & 14
    if flags & PVRTC_DECODE_PVRTC2:
        if flags & PVRTC_DECODE_PVRTC2_NO_OR_WITH_0_ALPHA == 0:
            v = v | 1
        else:
            v = np.where(v > 0, v | 1, v)
    cb[:, 3] = np.where(bOpaque, F32(1), v.astype(F32) / F32(15))
    return ca, cb


def _modulation(word, w, h, blockW, bpp, flags):
    """Per-pixel modulation records (14004db10), each an (h, w) array: weights of colour A
    and B, neighbour-averaging mode, punch-through, PVRTC2 hard flag and its sub-mode."""
    y, x = np.divmod(np.arange(h * w, dtype=np.int64), w)
    ra = np.zeros(h * w, dtype=F32)
    rb = np.zeros(h * w, dtype=F32)
    interp = np.zeros(h * w, dtype=np.int64)
    punch = np.zeros(h * w, dtype=bool)
    sub = np.zeros(h * w, dtype=np.int64)
    hard = np.zeros(h * w, dtype=bool)

    iy = y % 4
    idx = _blockIndex(x // blockW, y >> 2, w // blockW, flags)
    modw = word(idx * 8)
    mode = (word(idx * 8 + 4) & 1) != 0
    ix = x % blockW
    normal = np.ones(h * w, dtype=bool)

    if flags & PVRTC_DECODE_PVRTC2:
        off = 4 if bpp == 2 else 2
        nx = (w + _rem(x - off, w)) % w
        ny = (_rem(y - 2, h) + h) % h
        idx2 = _blockIndex(nx // blockW, ny // 4, w // blockW, flags)
        hard = ((word(idx2 * 8 + 4) >> 15) & 1) != 0
        if bpp != 2:
            sel = hard & mode
            normal = ~sel
            if flags & PVRTC_DECODE_PVRTC2_ROTATE_BLOCK_PAL == 0:
                qx, qy = (ix - (blockW >> 1)) % 4, (iy - 2) % 4
            else:
                qx, qy = (iy - 2) % 4, (ix - (blockW >> 1)) % 4
            m = (modw >> (((ix + iy * 4) * 2) & 31)) & 3
            sub = np.where(sel, HARD_MODES[qx + (qy + m * 4) * 4], 0)
            ra = np.where(sel, np.where(sub == 2, F32(0.625), np.where(sub == 3, F32(0.375), F32(1))), ra)
            rb = np.where(sel & (sub == 2), F32(0.375), np.where(sel & (sub == 3), F32(0.625), rb))

    def weights(sel, m, punchMode):
        # 14004d9f0: modulation value m adds these weights
        wa = np.select([m == 0, m == 1, m == 2], [F32(1), np.where(punchMode, F32(0.5), F32(0.625)),
                       np.where(punchMode, F32(0.5), F32(0.375))], F32(0)).astype(F32)
        wb = np.select([m == 0, m == 1, m == 2], [F32(0), np.where(punchMode, F32(0.5), F32(0.375)),
                       np.where(punchMode, F32(0.5), F32(0.625))], F32(1)).astype(F32)
        ra[sel] = wa[sel]
        rb[sel] = wb[sel]
        if flags & 1 == 0:
            punch[sel] = (punchMode & (m == 2))[sel]

    if bpp == 2:
        two = normal & mode
        avg = two & (((ix ^ iy) & 1) == 1)
        interp = np.where(avg, np.where((modw & 1) == 0, 1, ((modw & 0x100000) | 0x200000) >> 20), 0)
        stored = two & ~avg
        odd = (modw & 1) != 0
        v = np.where(odd, (0x100001 & (modw >> 1)) | (0xffeffffe & modw), (1 & (modw >> 1)) | (0xfffffffe & modw))
        m = (v >> ((((ix >> 1) + iy * 4) * 2) & 31)) & 3
        weights(stored, m, np.zeros_like(stored))
        rest = normal & ~mode
    elif bpp == 4:
        m = (modw >> (((ix + iy * 4) * 2) & 31)) & 3
        weights(normal, m, mode)
        rest = np.zeros_like(normal)
    else:
        rest = normal
    if rest.any():
        bit = ix + iy * 8 + mode
        on = ((modw >> (bit & 31)) & 1) != 0
        rb[rest & on] = 1
        ra[rest & ~on] = 1
    shape = (h, w)
    return (ra.reshape(shape), rb.reshape(shape), interp.reshape(shape), punch.reshape(shape),
            hard.reshape(shape), sub.reshape(shape))


def _average(ra, rb, interp):
    """Pixels the 2bpp data doesn't store: the mean of their in-range, stored neighbours
    (left + right + up + down, left + right, or up + down by `interp`)."""
    h, w = interp.shape
    stored = interp == 0
    pad = lambda arr, fill: np.pad(arr, 1, constant_values=fill)
    pa, pb, ps = pad(ra, 0), pad(rb, 0), pad(stored, False)

    def nb(dy, dx):
        s = ps[1 + dy:1 + dy + h, 1 + dx:1 + dx + w]
        return (np.where(s, pa[1 + dy:1 + dy + h, 1 + dx:1 + dx + w], F32(0)),
                np.where(s, pb[1 + dy:1 + dy + h, 1 + dx:1 + dx + w], F32(0)), s.astype(F32))

    la, lb, lc = nb(0, -1)
    ra_, rb_, rc = nb(0, 1)
    ua, ub, uc = nb(-1, 0)
    da, db, dc = nb(1, 0)
    z = np.zeros((h, w), dtype=F32)
    horiz = interp != 3
    vert = interp != 2
    # the record starts at 0; additions in the original's order
    sa = np.where(horiz, (z + la) + ra_, z)
    sb = np.where(horiz, (z + lb) + rb_, z)
    sa = np.where(vert, (sa + ua) + da, sa)
    sb = np.where(vert, (sb + ub) + db, sb)
    total = np.where(interp == 1, lc + rc + uc + dc, np.where(interp == 2, lc + rc, uc + dc)).astype(F32)
    sel = (~stored) & (total > 0)
    out_a = np.where(stored, ra, np.where(sel, sa / np.where(sel, total, F32(1)), sa))
    out_b = np.where(stored, rb, np.where(sel, sb / np.where(sel, total, F32(1)), sb))
    return out_a.astype(F32), out_b.astype(F32)


def _sampleBilinear(colors, bx, by, u, v):
    """14004d620: bilinear sample of the block colour grid at (u, v) in 0..1 image space."""
    py = F32(by) * v
    px = F32(bx) * u
    fx, fy = np.floor(px), np.floor(py)
    ix, iy = fx.astype(np.int64), fy.astype(np.int64)
    tx, ty = px - fx, py - fy

    def at(x, y):
        return colors[by_wrap(y) * bx + bx_wrap(x)]

    bx_wrap = lambda i: (bx + _rem(i, bx)) % bx
    by_wrap = lambda i: (by + _rem(i, by)) % by
    c00 = at(ix, iy)
    c10 = at(ix + 1, iy)
    c01 = at(ix, iy + 1)
    c11 = at(ix + 1, iy + 1)
    sx, sy = (F32(1) - tx)[:, None], (F32(1) - ty)[:, None]
    tx, ty = tx[:, None], ty[:, None]
    r = (c01 * sx + c11 * tx) * ty + (c00 * sx + c10 * tx) * sy
    r = np.where(F32(1) <= r, F32(1), r)
    exact = ((px == fx) & (py == fy))[:, None]
    return np.where(exact, c00, r).astype(F32)


def _sampleBicubic(colors, bx, by, u, v):
    """14004cbb0: bicubic sample (expanded 2D Catmull-Rom with clamped edges), operation
    order as in the original."""
    fy = F32(by) * v
    iy = fy.astype(np.int32).astype(np.int64)
    ty = (fy - iy.astype(F32))[:, None]
    fx = F32(bx) * u
    ix = fx.astype(np.int32).astype(np.int64)
    tx = (fx - ix.astype(F32))[:, None]
    rows = [np.clip(iy + d, 0, by - 1) * bx for d in (-1, 0, 1, 2)]
    cols = [np.clip(ix + d, 0, bx - 1) for d in (-1, 0, 1, 2)]

    def p(r, k):
        return colors[rows[r] + cols[k]]

    p00, p01, p02, p03 = p(0, 0), p(0, 1), p(0, 2), p(0, 3)
    p10, p11, p12, p13 = p(1, 0), p(1, 1), p(1, 2), p(1, 3)
    p20, p21, p22, p23 = p(2, 0), p(2, 1), p(2, 2), p(2, 3)
    p30, p31, p32, p33 = p(3, 0), p(3, 1), p(3, 2), p(3, 3)
    ty2 = ty * ty
    ty3 = ty2 * ty
    tx2 = tx * tx
    tx3 = tx2 * tx
    f47 = p00 - p20
    f46 = p02 + p20
    f43 = p33 * 0.25
    r = ((((p01 - p11 * 2.5) + p21 + p21) - p31 * 0.5) * ty2
         + (p21 - p01) * 0.5 * ty
         + p11
         + ((p31 - p01) * 0.5 + (p11 - p21) * 1.5) * ty3
         + (p12 - p10) * 0.5 * tx
         + ((f47 - p02) + p22) * 0.25 * tx * ty
         + (((p02 - p00) * 0.5 + (p10 - p12) * 1.25 + (p30 - p32) * 0.25 + p22) - p20) * tx * ty2
         + ((((p20 - p10) + p12) - p22) * 0.75 + (((p00 - p30) - p02) + p32) * 0.25) * tx * ty3
         + (((p10 - p11 * 2.5) + p12 + p12) - p13 * 0.5) * tx2
         + ((((p01 - p21) * 1.25 + (p20 - p00) * 0.5 + (p03 - p23) * 0.25) - p02) + p22) * tx2 * ty
         + (((((((((p00 - p32) - (p10 + p01) * 2.5) + f46 + f46) - (p30 + p03) * 0.5) + p11 * 6.25)
               - (p12 + p21) * 5.0)
              + (p31 + p13) * 1.25
              + p22 * 4.0)
             - p23)
            + f43)
         * tx2
         * ty2
         + ((((p30 - p00) * 0.5 + (p10 - p20) * 1.5 + (p01 - p31) * 1.25 + (p21 - p11) * 3.75 + p32) - p02)
            + (p12 - p22) * 3.0
            + (p03 - p33) * 0.25
            + (p23 - p13) * 0.75)
         * tx2
         * ty3
         + ((p11 - p12) * 1.5 + (p13 - p10) * 0.5) * tx3
         + ((p23 - p03) * 0.25 + f47 * 0.25 + ((p02 + (p21 - p01)) - p22) * 0.75) * tx3 * ty
         + (((((((((((((p10 * 1.25 - p00 * 0.5) - p20) + p30 * 0.25 + p01 * 1.5) - p11 * 3.75) + p21 * 3.0)
                    - p31 * 0.75)
                   - p02 * 1.5)
                  + p12 * 3.75)
                 - p22 * 3.0)
                + p32 * 0.75
                + p03 * 0.5)
               - p13 * 1.25)
              + p23)
             - f43)
         * tx3
         * ty2
         + ((((((((((((((p00 * 0.25 - p10 * 0.75) + p20 * 0.75) - p30 * 0.25) - p01 * 0.75) + p11 * 2.25)
                     - p21 * 2.25)
                    + p31 * 0.75
                    + p02 * 0.75)
                   - p12 * 2.25)
                  + p22 * 2.25)
                 - p32 * 0.75)
                - p03 * 0.25)
               + p13 * 0.75)
              - p23 * 0.75)
             + f43)
         * tx3
         * ty3)
    r = np.where(F32(0) <= r, r, F32(0))
    return np.where(r <= F32(1), r, F32(1)).astype(F32)


def _f32div(a, n):
    return np.asarray(a, dtype=np.int64).astype(F32) / F32(n)


def decode(src, width, height, bpp, flags=0):
    """Image_DecodePVRTCEx: RGBA32 bytes, or None for bad dimensions or too little data (the
    original returns false). `bpp` is 2 or 4 (sign ignored)."""
    src = np.frombuffer(memoryview(src).cast('B'), dtype=np.uint8)
    size = min(len(src), 0x7fffffff)
    size8 = pyarg.toCInt(size * 8)
    bpp = pyarg.toCInt(abs(bpp))
    flags &= 0xffffffff
    w, h = width, height
    if w < 1 or h < 1 or size8 < bpp * h * w:
        return None
    bilinear = flags & PVRTC_DECODE_BICUBIC == 0
    blockW = 4 if bpp == 4 else 8
    bx, by = w // blockW, h // 4
    if bx < 1 or by < 1:
        return None  # the original divides by zero here
    word = _Words(src)
    colorsA, colorsB = _blockColors(word, bx, by, flags)
    ra, rb, interp, punch, hard, sub = _modulation(word, w, h, blockW, bpp, flags)
    if (interp != 0).any():
        ra, rb = _average(ra, rb, interp)
    ra, rb, punch, hard, sub = ra.ravel(), rb.ravel(), punch.ravel(), hard.ravel(), sub.ravel()
    rotate = flags & PVRTC_DECODE_PVRTC2_ROTATE_BLOCK_PAL != 0
    off = 4 if bpp == 2 else 2

    out = np.empty((h * w, 4), dtype=np.uint8)
    for start in range(0, h * w, _CHUNK):
        sl = slice(start, min(start + _CHUNK, h * w))
        y, x = np.divmod(np.arange(sl.start, sl.stop, dtype=np.int64), w)
        n = len(x)
        s, hd = sub[sl], hard[sl]
        ca = np.zeros((n, 4), dtype=F32)
        cb = np.zeros((n, 4), dtype=F32)

        def lin(sel, px, py, colors, dst):
            if sel.any():
                dst[sel] = _sampleBilinear(colors, bx, by, _f32div(px[sel], w), _f32div(py[sel], h))

        # sub 0, hard: the block corner, always bilinear
        sel = (s == 0) & hd
        px, py = x - x % blockW, y & ~3
        lin(sel, px, py, colorsA, ca)
        lin(sel, px, py, colorsB, cb)
        # sub 0: the usual upscaled colours
        sel = (s == 0) & ~hd
        if sel.any():
            u, v = _f32div(x[sel] - off, w), _f32div(y[sel] - 2, h)
            sample = _sampleBilinear if bilinear else _sampleBicubic
            ca[sel] = sample(colorsA, bx, by, u, v)
            cb[sel] = sample(colorsB, bx, by, u, v)
        # PVRTC2 hard transitions
        if (s != 0).any():
            bx0 = x - (blockW >> 1)
            bx0 = bx0 - _rem(bx0, blockW)
            by0 = _div(y - 2, 4) * 4
            rowA, rowB, colA, colB = (0, 4, 0, blockW) if rotate else (4, 0, blockW, 0)
            sel = (s >= 1) & (s <= 3)
            lin(sel, bx0, by0, colorsA, ca)
            sel = (s == 2) | (s == 3)
            lin(sel, bx0, by0, colorsB, cb)
            lin(s == 4, bx0, by0, colorsB, ca)
            lin(s == 5, bx0 + colA, by0 + rowB, colorsA, ca)
            lin(s == 6, bx0 + colA, by0 + rowB, colorsB, ca)
            lin(s == 7, bx0 + colB, by0 + rowA, colorsA, ca)
            lin(s == 8, bx0 + colB, by0 + rowA, colorsB, ca)
            lin(s == 9, bx0 + blockW, by0 + 4, colorsA, ca)
            lin(s == 10, bx0 + blockW, by0 + 4, colorsB, ca)

        wa, wb = ra[sl][:, None], rb[sl][:, None]
        val = ca * wa * F32(255) + cb * wb * F32(255)
        val = np.where(F32(255) <= val, F32(255), val)
        o = val.astype(np.int64).astype(np.uint8)
        o[punch[sl], 3] = 0
        out[sl] = o
    return out.tobytes()


def _get(data):
    if data is None or isinstance(data, str):
        return None
    try:
        return memoryview(data).cast('B')
    except (TypeError, ValueError):
        return None


def imageDecodePVRTC(data, width, height, bitsPerPixel, decodeFlags=0):
    """RGBA32 from PVRTC (or with PVRTC_DECODE_PVRTC2, PVRTC2) 2bpp/4bpp data, blocks in
    Morton order unless PVRTC_DECODE_LINEARORDER."""
    width, height = pyarg.cint(width), pyarg.cint(height)
    bpp, flags = pyarg.cint(bitsPerPixel), pyarg.cint(decodeFlags)
    src = _get(data)
    if src is None:
        raise RuntimeError("Could not retrieve pixel data from Python object.")
    if width < 1 or height < 1 or pyarg.toCInt(abs(bpp)) * width * height > len(src) * 8:
        raise RuntimeError("Invalid image dimensions.")
    out = decode(src, width, height, bpp, flags)
    if out is None:
        raise RuntimeError("Decoding error.")
    return bytearray(out)
