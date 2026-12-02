"""PlayStation MDEC video: rapi.imagePSXDecodeVideoFrame (a version 2/3 STR frame's bitstream to
MDEC halfwords) and rapi.imagePSXMDEC (MDEC halfwords to an rgba32 image). Ported from
openoesis-core image_tiles/psx.rs (NoesisPython.dll 1800691a0 / 180068330 and helpers): the
bit reader and VLC lookups as the original (the code search over lengths 1-16 is a
precomputed 16-bit table giving the same first match), the IDCT and color conversion in f64
in the original's operation order, over all blocks at once."""
import math

import numpy as np

U8 = np.uint8
I64 = np.int64
M32 = 0xFFFFFFFF

AC_CODES = [
    0x1000203, 0x1010303, 0x2000404, 0x1020405, 0x3000505, 0x1030507, 0x1040506, 0x2010606,
    0x1050607, 0x1060605, 0x1070604, 0x4000706, 0x2020704, 0x1080707, 0x1090705, 0x5000826,
    0x6000821, 0x3010825, 0x2030824, 0x10a0827, 0x10b0823, 0x10c0822, 0x10d0820, 0x7000a0a,
    0x4010a0c, 0x3020a0b, 0x2040a0f, 0x2050a09, 0x10e0a0e, 0x10f0a0d, 0x1100a08, 0x8000c1d,
    0x9000c18, 0xa000c13, 0xb000c10, 0x5010c1b, 0x4020c14, 0x3030c1c, 0x3040c12, 0x2060c1e,
    0x2070c15, 0x2080c11, 0x1110c1f, 0x1120c1a, 0x1130c19, 0x1140c17, 0x1150c16, 0xc000d1a,
    0xd000d19, 0xe000d18, 0xf000d17, 0x6010d16, 0x7010d15, 0x5020d14, 0x4030d13, 0x3050d12,
    0x2090d11, 0x20a0d10, 0x1160d1f, 0x1170d1e, 0x1180d1d, 0x1190d1c, 0x11a0d1b, 0x10000e1f,
    0x11000e1e, 0x12000e1d, 0x13000e1c, 0x14000e1b, 0x15000e1a, 0x16000e19, 0x17000e18, 0x18000e17,
    0x19000e16, 0x1a000e15, 0x1b000e14, 0x1c000e13, 0x1d000e12, 0x1e000e11, 0x1f000e10, 0x20000f18,
    0x21000f17, 0x22000f16, 0x23000f15, 0x24000f14, 0x25000f13, 0x26000f12, 0x27000f11, 0x28000f10,
    0x8010f1f, 0x9010f1e, 0xa010f1d, 0xb010f1c, 0xc010f1b, 0xd010f1a, 0xe010f19, 0xf011013,
    0x10011012, 0x11011011, 0x12011010, 0x3061014, 0x20b101a, 0x20c1019, 0x20d1018, 0x20e1017,
    0x20f1016, 0x2101015, 0x11b101f, 0x11c101e, 0x11d101d, 0x11e101c, 0x11f101b, 0xff0601,
    0xfe0202,
]

ZIGZAG = np.array([
    0, 1, 5, 6, 14, 15, 27, 28, 2, 4, 7, 13, 16, 26, 29, 42,
    3, 8, 12, 17, 25, 30, 41, 43, 9, 11, 18, 24, 31, 40, 44, 53,
    10, 19, 23, 32, 39, 45, 52, 54, 20, 22, 33, 38, 46, 51, 55, 60,
    21, 34, 37, 47, 50, 56, 59, 61, 35, 36, 48, 49, 57, 58, 62, 63,
], dtype=np.int64)
AC_ESCAPE = 0x6F
AC_END = 0x70

# DC size VLCs (MPEG-1 chroma / luma): (code, length, offset if the first value bit is 0, if 1)
DC_CHROMA = [(0, 2, 0, 0), (1, 2, -1, 1), (2, 2, -3, 2), (6, 3, -7, 4), (14, 4, -15, 8), (30, 5, -31, 16),
             (62, 6, -63, 32), (126, 7, -127, 64), (254, 8, -255, 128)]
DC_LUMA = [(4, 3, 0, 0), (0, 2, -1, 1), (1, 2, -3, 2), (5, 3, -7, 4), (6, 3, -15, 8), (14, 4, -31, 16),
           (30, 5, -63, 32), (62, 6, -127, 64), (126, 7, -255, 128)]


def _lookup(codes, size):
    """The original's table: entry index at (1 << (length - 1)) + code, later entries
    overwriting earlier ones where those collide."""
    t = np.full(size, 0xFF, dtype=I64)
    for i, (code, length) in enumerate(codes):
        t[(1 << ((length - 1) & 31)) + code] = i
    return t


def _firstMatch(codes, size, maxLen):
    """For every 16-bit window top, the entry the original's search (lengths 1..maxLen, peek,
    look up, check the code) finds first, or -1."""
    lut = _lookup(codes, size)
    w = np.arange(0x10000, dtype=I64)
    found = np.full(0x10000, -1, dtype=I64)
    code = np.array([c for c, _ in codes] + [-1], dtype=I64)
    for length in range(maxLen, 0, -1):  # shorter lengths searched first: they win
        v = w >> (16 - length)
        e = lut[(1 << (length - 1)) + v]
        hit = (e != 0xFF) & (code[np.where(e == 0xFF, -1, e)] == v)
        found[hit] = e[hit]
    return found


_tables = None


def _getTables():
    global _tables
    if _tables is None:
        _tables = (_firstMatch([(c & 0xFF, (c >> 8) & 0xFF) for c in AC_CODES], 0x20000, 16),
                   _firstMatch([(c, l) for c, l, _, _ in DC_CHROMA], 0x200, 8),
                   _firstMatch([(c, l) for c, l, _, _ in DC_LUMA], 0x100, 7))
    return _tables


class _Bits:
    """Little-endian 16-bit words shifted into a 32-bit MSB-first window; counters are
    unsigned and wrap like the original's when the data runs out."""

    def __init__(self, data):
        self.data = data
        self.n = len(data)
        self.pos = 0
        self.window = 0
        self.count = 0

    def _byte(self, at):
        return self.data[at] if 0 <= at < self.n else 0

    def push(self):
        word = self._byte(self.pos) | self._byte(self.pos + 1) << 8
        self.window = (self.window | (word << ((16 - self.count) & 31))) & M32
        self.pos += 2
        self.count = (self.count + 16) & M32

    def refill(self):
        while self.count < 16 and self.pos <= self.n - 2:
            self.push()

    def refillForced(self):
        """After a code matched with fewer than 16 bits buffered, the original reads one more
        word unconditionally."""
        if self.count < 16:
            self.push()
            self.refill()

    def peek(self, n):
        return 0 if n == 0 else self.window >> ((32 - n) & 31)

    def skip(self, n):
        self.count = (self.count - n) & M32
        self.window = (self.window << (n & 31)) & M32


def _acCode(bits, table):
    bits.refill()
    e = int(table[bits.window >> 16])
    if e < 0:
        return None
    bits.refillForced()
    bits.skip((AC_CODES[e] >> 8) & 0xFF)
    return e


def _wrap32(v):
    v &= M32
    return v - (1 << 32) if v & 0x80000000 else v


def _cdiv(a, b):
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b >= 0) else -q


def _dcDiff(bits, table, entries):
    bits.refill()
    e = int(table[bits.window >> 16])
    if e < 0:
        return 0
    entry = entries[e]
    bits.refillForced()
    bits.skip(entry[1])
    if e == 0:
        return 0
    bits.refill()
    negative = bits.window & 0x80000000
    bits.skip(1)
    n = e - 1
    bits.refill()
    value = bits.peek(n)
    bits.skip(n)
    return _wrap32((value + (entry[3] if negative else entry[2])) * 4)


def decodeVideoFrame(data, version, width, height, qscale):
    """A version 2 or 3 STR frame's bitstream to MDEC halfwords (6 blocks per 16x16 macroblock,
    each ended by 0xfe00); once a block overflows, the rest are empty blocks. None for other
    versions."""
    if not 2 <= version <= 3:
        return None
    acTable, chromaTable, lumaTable = _getTables()
    bits = _Bits(bytes(data))
    out = []
    put = out.append
    pred = [0, 0, 0]
    failed = False
    mbs = _wrap32(_cdiv(_wrap32(width + 15), 16) * _cdiv(_wrap32(height + 15), 16))
    q = (qscale & 0xFFFF) << 10
    for _ in range(max(mbs, 0)):
        for block in range(6):
            if failed:
                put(0xFE00)
                continue
            comp = min(block, 2)
            if version == 2:
                bits.refill()
                w = bits.window
                bits.skip(10)
                v = w >> 22
                dc = (v ^ 0x200) - 0x200 if w & 0x80000000 else v
            elif comp < 2:
                dc = _wrap32(_dcDiff(bits, chromaTable, DC_CHROMA) + pred[comp])
            else:
                dc = _wrap32(_dcDiff(bits, lumaTable, DC_LUMA) + pred[comp])
            pred[comp] = dc
            put(((dc & 0x3FF) | q) & 0xFFFF)
            k = 0
            while True:
                e = _acCode(bits, acTable)
                if e is None or e == AC_END:
                    break
                if e == AC_ESCAPE:
                    bits.refill()
                    run = bits.window >> 26
                    bits.skip(6)
                    bits.refill()
                    w = bits.window
                    hi = (w >> 16) & 0xFFFF
                    bits.skip(10)
                    level = (((hi >> 6) ^ 0x200) - 0x200) & 0xFFFF if w & 0x80000000 else hi >> 6
                else:
                    run, level = (AC_CODES[e] >> 16) & 0xFF, (AC_CODES[e] >> 24) & 0xFFFF
                    bits.refill()
                    w = bits.window
                    bits.skip(1)
                    if w & 0x80000000:
                        level = -level & 0xFFFF
                k += 1 + run
                if k > 63:
                    failed = True
                    break
                put(((level & 0x3FF) | run << 10) & 0xFFFF)
            put(0xFE00)
    return np.array(out, dtype='<u2').view(U8)


def idctBasis():
    """The orthonormal DCT-II basis (row k = frequency k), as an 8x8 array."""
    m = np.zeros((8, 8))
    for k in range(8):
        for n in range(8):
            m[k, n] = math.sqrt(0.125) if k == 0 else math.cos((n + 0.5) * k * math.pi * 0.125) * math.sqrt(0.25)
    return m


def _matmul(a, b):
    """a @ b for (.., 8, 8) arrays, the terms summed in order (FUN_1800679d0)."""
    s = a[..., :, 0, None] * b[..., 0, None, :]
    for k in range(1, 8):
        s = s + a[..., :, k, None] * b[..., k, None, :]
    return s


def _sext10(v):
    v = v & 0x3FF
    return (v ^ 0x200) - 0x200 if v >> 9 else v


def mdec(data, idct, chroma, luma, width, height):
    """MDEC halfwords (as from decodeVideoFrame) to an rgba32 image; macroblocks column by
    column (Cr, Cb, Y0-Y3). idct optionally replaces the IDCT basis with 64 int16 values in
    1/65536 units; the quantization tables are in zigzag order."""
    if idct is not None:
        m = np.frombuffer(bytes(idct[:128]), dtype='<i2').astype(np.float64).reshape(8, 8) * (1.0 / 65536.0)
    else:
        m = idctBasis()
    mt = m.T.copy()
    size = max(_wrap32(_wrap32(width * height) * 4), 0)
    out = np.zeros(size, dtype=U8)
    n = len(data) // 2
    words = np.frombuffer(bytes(data[:n * 2]), dtype='<u2').tolist()
    mbRows = _cdiv(_wrap32(height + 15), 16)
    mbs = _wrap32(_cdiv(_wrap32(width + 15), 16) * mbRows)
    if mbs <= 0 or mbRows <= 0:  # (negative rows: no pixel inside the image)
        return out
    coef = np.zeros((mbs, 6, 64))
    qs = np.zeros((mbs, 6))
    pos = 0
    for mb in range(mbs):
        for b in range(6):
            if pos >= n:
                break
            first = words[pos]
            pos += 1
            if first == 0xFE00:
                break
            c = coef[mb, b]
            qs[mb, b] = first >> 10
            c[0] = _sext10(first)
            k = 0
            while pos < n:
                v = words[pos]
                pos += 1
                if v == 0xFE00:
                    break
                k += 1 + (v >> 10)
                if k > 63:
                    break
                c[k] = _sext10(v)
    zz = ZIGZAG
    quant = np.stack([np.frombuffer(bytes(chroma[:64]), dtype=U8)] * 2 + [np.frombuffer(bytes(luma[:64]), dtype=U8)] * 4)
    qv = quant[:, zz].astype(np.float64)[None, :, :] * np.ones((mbs, 1, 1))
    qv[:, :, 1:] = qv[:, :, 1:] * 2.0 * qs[:, :, None] * 0.0625
    deq = (qv * coef[:, :, zz]).reshape(mbs, 6, 8, 8)
    blocks = _matmul(_matmul(mt, deq), m).reshape(mbs, 6, 64)
    r, c = np.divmod(np.arange(256, dtype=I64), 16)
    chromaAt = (r // 2) * 8 + c // 2
    cr, cb = blocks[:, 0, chromaAt], blocks[:, 1, chromaAt]
    l = blocks[:, 2:, :].reshape(mbs, 4 * 64)[:, (r // 8 * 2 + c // 8) * 64 + (r % 8) * 8 + c % 8]
    l = l + 128.0
    bl = cb * 1.772 + l
    red = cr * 1.402 + l
    g = (l - cb * 0.3437) - cr * 0.7143

    def clampByte(v):
        v = np.where(v >= 0.0, v, 0.0)
        return np.where(v > 255.0, 255.0, v).astype(U8)
    mb = np.arange(mbs, dtype=I64)
    y = ((mb % mbRows) * 16)[:, None] + r
    x = ((mb // mbRows) * 16)[:, None] + c
    at = ((y * width + x) & M32).astype(I64)
    at = np.where(at & 0x80000000, at - (1 << 32), at) * 4
    ok = (y < height) & (x < width) & (at >= 0) & (at + 4 <= size)
    rgba = np.stack([clampByte(red), clampByte(g), clampByte(bl), np.full(red.shape, 0xFF, dtype=U8)], axis=-1)
    idx = at[ok][:, None] + np.arange(4)
    out[idx] = rgba[ok]
    return out
