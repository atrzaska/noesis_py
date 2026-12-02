"""ASTC decoding (rapi.imageDecodeASTC), ported from openoesis' image_codecs/astc.rs and
vectorised over blocks with numpy.

Noesis decodes through NoesisMisc_ASTC_DecodeRaw32 in plugins/noesis_misc.dll, which embeds
ARM's astcenc 1.x: blocks are decoded in DECODE_LDR mode into an 8-bit image, with the 16-bit
interpolated colours going through unorm16 -> fp16 -> float -> floor(v * 255 + 0.5)
(imageblock_initialize_orig_from_work and write_imageblock). HDR endpoints, HDR void-extent and
malformed blocks come out magenta. The block decoding follows the ASTC specification as
astcenc implements it; the unquantization tables are copied from the binary.

Here the per-block header fields are decoded for all blocks at once from a (blocks, 128) bit
matrix; the integer sequences (colour endpoints, weights) are decoded per group of blocks
sharing a layout, and the weight infill per group sharing a weight grid."""
import numpy as np

from noesis import pyarg

# Weight unquantization per quant level (astcenc's quant_and_xfer_tables, 180a74530)
WEIGHT_UNQUANT = [
    [0, 64],
    [0, 32, 64],
    [0, 21, 43, 64],
    [0, 16, 32, 48, 64],
    [0, 64, 12, 52, 25, 39],
    [0, 9, 18, 27, 37, 46, 55, 64],
    [0, 64, 7, 57, 14, 50, 21, 43, 28, 36],
    [0, 64, 17, 47, 5, 59, 23, 41, 11, 53, 28, 36],
    [0, 4, 8, 12, 17, 21, 25, 29, 35, 39, 43, 47, 52, 56, 60, 64],
    [0, 64, 16, 48, 3, 61, 19, 45, 6, 58, 23, 41, 9, 55, 26, 38, 13, 51, 29, 35],
    [0, 64, 8, 56, 16, 48, 24, 40, 2, 62, 11, 53, 19, 45, 27, 37, 5, 59, 13, 51, 22, 42, 30, 34],
    [0, 2, 4, 6, 8, 10, 12, 14, 16, 18, 20, 22, 24, 26, 28, 30, 34, 36, 38, 40, 42, 44, 46, 48, 50,
    52, 54, 56, 58, 60, 62, 64],
]

# Colour endpoint unquantization per quant level (color_unquantization_tables, 180a72ed0);
# the last level (256 values) is the identity
COLOR_UNQUANT = [
    [0, 255],
    [0, 128, 255],
    [0, 85, 170, 255],
    [0, 64, 128, 192, 255],
    [0, 255, 51, 204, 102, 153],
    [0, 36, 73, 109, 146, 182, 219, 255],
    [0, 255, 28, 227, 56, 199, 84, 171, 113, 142],
    [0, 255, 69, 186, 23, 232, 92, 163, 46, 209, 116, 139],
    [0, 17, 34, 51, 68, 85, 102, 119, 136, 153, 170, 187, 204, 221, 238, 255],
    [0, 255, 67, 188, 13, 242, 80, 175, 27, 228, 94, 161, 40, 215, 107, 148, 54, 201, 121, 134],
    [0, 255, 33, 222, 66, 189, 99, 156, 11, 244, 44, 211, 77, 178, 110, 145, 22, 233, 55, 200, 88,
    167, 121, 134],
    [0, 8, 16, 24, 33, 41, 49, 57, 66, 74, 82, 90, 99, 107, 115, 123, 132, 140, 148, 156, 165, 173,
    181, 189, 198, 206, 214, 222, 231, 239, 247, 255],
    [0, 255, 32, 223, 65, 190, 97, 158, 6, 249, 39, 216, 71, 184, 104, 151, 13, 242, 45, 210, 78,
    177, 110, 145, 19, 236, 52, 203, 84, 171, 117, 138, 26, 229, 58, 197, 91, 164, 123, 132],
    [0, 255, 16, 239, 32, 223, 48, 207, 65, 190, 81, 174, 97, 158, 113, 142, 5, 250, 21, 234, 38,
    217, 54, 201, 70, 185, 86, 169, 103, 152, 119, 136, 11, 244, 27, 228, 43, 212, 59, 196, 76, 179,
    92, 163, 108, 147, 124, 131],
    [0, 4, 8, 12, 16, 20, 24, 28, 32, 36, 40, 44, 48, 52, 56, 60, 65, 69, 73, 77, 81, 85, 89, 93,
    97, 101, 105, 109, 113, 117, 121, 125, 130, 134, 138, 142, 146, 150, 154, 158, 162, 166, 170,
    174, 178, 182, 186, 190, 195, 199, 203, 207, 211, 215, 219, 223, 227, 231, 235, 239, 243, 247,
    251, 255],
    [0, 255, 16, 239, 32, 223, 48, 207, 64, 191, 80, 175, 96, 159, 112, 143, 3, 252, 19, 236, 35,
    220, 51, 204, 67, 188, 83, 172, 100, 155, 116, 139, 6, 249, 22, 233, 38, 217, 54, 201, 71, 184,
    87, 168, 103, 152, 119, 136, 9, 246, 25, 230, 42, 213, 58, 197, 74, 181, 90, 165, 106, 149, 122,
    133, 13, 242, 29, 226, 45, 210, 61, 194, 77, 178, 93, 162, 109, 146, 125, 130],
    [0, 255, 8, 247, 16, 239, 24, 231, 32, 223, 40, 215, 48, 207, 56, 199, 64, 191, 72, 183, 80,
    175, 88, 167, 96, 159, 104, 151, 112, 143, 120, 135, 2, 253, 10, 245, 18, 237, 26, 229, 35, 220,
    43, 212, 51, 204, 59, 196, 67, 188, 75, 180, 83, 172, 91, 164, 99, 156, 107, 148, 115, 140, 123,
    132, 5, 250, 13, 242, 21, 234, 29, 226, 37, 218, 45, 210, 53, 202, 61, 194, 70, 185, 78, 177,
    86, 169, 94, 161, 102, 153, 110, 145, 118, 137, 126, 129],
    [0, 2, 4, 6, 8, 10, 12, 14, 16, 18, 20, 22, 24, 26, 28, 30, 32, 34, 36, 38, 40, 42, 44, 46, 48,
    50, 52, 54, 56, 58, 60, 62, 64, 66, 68, 70, 72, 74, 76, 78, 80, 82, 84, 86, 88, 90, 92, 94, 96,
    98, 100, 102, 104, 106, 108, 110, 112, 114, 116, 118, 120, 122, 124, 126, 129, 131, 133, 135,
    137, 139, 141, 143, 145, 147, 149, 151, 153, 155, 157, 159, 161, 163, 165, 167, 169, 171, 173,
    175, 177, 179, 181, 183, 185, 187, 189, 191, 193, 195, 197, 199, 201, 203, 205, 207, 209, 211,
    213, 215, 217, 219, 221, 223, 225, 227, 229, 231, 233, 235, 237, 239, 241, 243, 245, 247, 249,
    251, 253, 255],
    [0, 255, 8, 247, 16, 239, 24, 231, 32, 223, 40, 215, 48, 207, 56, 199, 64, 191, 72, 183, 80,
    175, 88, 167, 96, 159, 104, 151, 112, 143, 120, 135, 1, 254, 9, 246, 17, 238, 25, 230, 33, 222,
    41, 214, 49, 206, 57, 198, 65, 190, 73, 182, 81, 174, 89, 166, 97, 158, 105, 150, 113, 142, 121,
    134, 3, 252, 11, 244, 19, 236, 27, 228, 35, 220, 43, 212, 51, 204, 59, 196, 67, 188, 75, 180,
    83, 172, 91, 164, 99, 156, 107, 148, 115, 140, 123, 132, 4, 251, 12, 243, 20, 235, 28, 227, 36,
    219, 44, 211, 52, 203, 60, 195, 68, 187, 76, 179, 84, 171, 92, 163, 100, 155, 108, 147, 116,
    139, 124, 131, 6, 249, 14, 241, 22, 233, 30, 225, 38, 217, 46, 209, 54, 201, 62, 193, 70, 185,
    78, 177, 86, 169, 94, 161, 102, 153, 110, 145, 118, 137, 126, 129],
    [0, 255, 4, 251, 8, 247, 12, 243, 16, 239, 20, 235, 24, 231, 28, 227, 32, 223, 36, 219, 40, 215,
    44, 211, 48, 207, 52, 203, 56, 199, 60, 195, 64, 191, 68, 187, 72, 183, 76, 179, 80, 175, 84,
    171, 88, 167, 92, 163, 96, 159, 100, 155, 104, 151, 108, 147, 112, 143, 116, 139, 120, 135, 124,
    131, 1, 254, 5, 250, 9, 246, 13, 242, 17, 238, 21, 234, 25, 230, 29, 226, 33, 222, 37, 218, 41,
    214, 45, 210, 49, 206, 53, 202, 57, 198, 61, 194, 65, 190, 69, 186, 73, 182, 77, 178, 81, 174,
    85, 170, 89, 166, 93, 162, 97, 158, 101, 154, 105, 150, 109, 146, 113, 142, 117, 138, 121, 134,
    125, 130, 2, 253, 6, 249, 10, 245, 14, 241, 18, 237, 22, 233, 26, 229, 30, 225, 34, 221, 38,
    217, 42, 213, 46, 209, 50, 205, 54, 201, 58, 197, 62, 193, 66, 189, 70, 185, 74, 181, 78, 177,
    82, 173, 86, 169, 90, 165, 94, 161, 98, 157, 102, 153, 106, 149, 110, 145, 114, 141, 118, 137,
    122, 133, 126, 129],
]
COLOR_UNQUANT.append(list(range(256)))

# value counts of the quant levels
LEVEL_RANGE = [2, 3, 4, 5, 6, 8, 10, 12, 16, 20, 24, 32, 40, 48, 64, 80, 96, 128, 160, 192, 256]

MAGENTA = (255, 0, 255, 255)


def iseParams(level):
    """(trits, quints, bits) of a quant level's integer sequence encoding."""
    r = LEVEL_RANGE[level]
    if r % 3 == 0:
        return True, False, (r // 3).bit_length() - 1
    if r % 5 == 0:
        return False, True, (r // 5).bit_length() - 1
    return False, False, r.bit_length() - 1


def iseBits(count, level):
    t, q, b = iseParams(level)
    return count * b + ((8 * count + 4) // 5 if t else (7 * count + 2) // 3 if q else 0)


def _trits(t):
    def b(i):
        return (t >> i) & 1

    if (t >> 2) & 7 == 7:
        c = ((t >> 5) & 7) << 2 | (t & 3)
        t4 = t3 = 2
    else:
        c = t & 31
        if (t >> 5) & 3 == 3:
            t4, t3 = 2, b(7)
        else:
            t4, t3 = b(7), (t >> 5) & 3

    def cb(i):
        return (c >> i) & 1

    if c & 3 == 3:
        t2, t1, t0 = 2, cb(4), cb(3) << 1 | (cb(2) & ~cb(3) & 1)
    elif (c >> 2) & 3 == 3:
        t2, t1, t0 = 2, 2, c & 3
    else:
        t2, t1, t0 = cb(4), (c >> 2) & 3, cb(1) << 1 | (cb(0) & ~cb(1) & 1)
    return [t0, t1, t2, t3, t4]


def _quints(q):
    def b(i):
        return (q >> i) & 1

    if (q >> 1) & 3 == 3 and (q >> 5) & 3 == 0:
        return [4, 4, b(0) << 2 | (b(4) & ~b(0) & 1) << 1 | (b(3) & ~b(0) & 1)]
    if (q >> 1) & 3 == 3:
        q2 = 4
        c = ((q >> 3) & 3) << 3 | ((~(q >> 5)) & 3) << 1 | b(0)
    else:
        q2 = (q >> 5) & 3
        c = q & 31
    if c & 7 == 5:
        return [(c >> 3) & 3, 4, q2]
    return [c & 7, (c >> 3) & 3, q2]


TRITS = np.array([_trits(t) for t in range(256)], dtype=np.int64)
QUINTS = np.array([_quints(q) for q in range(128)], dtype=np.int64)


def _blockMode2d(bm):
    base = (bm >> 4) & 1
    h = (bm >> 9) & 1
    d = (bm >> 10) & 1
    a = (bm >> 5) & 3
    if bm & 3:
        base |= (bm & 3) << 1
        b = (bm >> 7) & 3
        k = (bm >> 2) & 3
        if k == 0:
            xw, yw = b + 4, a + 2
        elif k == 1:
            xw, yw = b + 8, a + 2
        elif k == 2:
            xw, yw = a + 2, b + 8
        else:
            b &= 1
            xw, yw = (b + 2, a + 2) if bm & 0x100 else (a + 2, b + 6)
    else:
        base |= ((bm >> 2) & 3) << 1
        if (bm >> 2) & 3 == 0:
            return None
        b = (bm >> 9) & 3
        k = (bm >> 7) & 3
        if k == 0:
            xw, yw = 12, a + 2
        elif k == 1:
            xw, yw = a + 2, 12
        elif k == 2:
            xw, yw = a + 6, b + 6
            d = h = 0
        else:
            k = (bm >> 5) & 3
            if k == 0:
                xw, yw = 6, 10
            elif k == 1:
                xw, yw = 10, 6
            else:
                return None
    return xw, yw, 1, d, base - 2 + 6 * h


def _blockMode3d(bm):
    base = (bm >> 4) & 1
    h = (bm >> 9) & 1
    d = (bm >> 10) & 1
    a = (bm >> 5) & 3
    if bm & 3:
        base |= (bm & 3) << 1
        xw, yw, zw = a + 2, ((bm >> 7) & 3) + 2, ((bm >> 2) & 3) + 2
    else:
        base |= ((bm >> 2) & 3) << 1
        if (bm >> 2) & 3 == 0:
            return None
        b = (bm >> 9) & 3
        k = (bm >> 7) & 3
        if k != 3:
            d = h = 0
        if k == 0:
            xw, yw, zw = 6, b + 2, a + 2
        elif k == 1:
            xw, yw, zw = a + 2, 6, b + 2
        elif k == 2:
            xw, yw, zw = a + 2, b + 2, 6
        else:
            k = (bm >> 5) & 3
            if k == 3:
                return None
            xw, yw, zw = [(6, 2, 2), (2, 6, 2), (2, 2, 6)][k]
    return xw, yw, zw, d, base - 2 + 6 * h


def _modeTable(f):
    """(valid, xw, yw, zw, dual, level) arrays over the 2048 block modes."""
    rows = [f(bm) or (0, 0, 0, 0, 0) for bm in range(2048)]
    valid = np.array([f(bm) is not None for bm in range(2048)])
    arr = np.array(rows, dtype=np.int64)
    return valid, arr[:, 0], arr[:, 1], arr[:, 2], arr[:, 3].astype(bool), arr[:, 4]


_MODES = {}


def _modes(threeD):
    if threeD not in _MODES:
        _MODES[threeD] = _modeTable(_blockMode3d if threeD else _blockMode2d)
    return _MODES[threeD]


def _iseBitsArray(count, level):
    t = np.array([iseParams(l)[0] for l in range(21)])[level]
    q = np.array([iseParams(l)[1] for l in range(21)])[level]
    b = np.array([iseParams(l)[2] for l in range(21)])[level]
    return count * b + np.where(t, (8 * count + 4) // 5, np.where(q, (7 * count + 2) // 3, 0))


# the highest colour quant level whose encoding of `ints` values fits in `bits`, or -1
_COLOR_LEVEL = np.full((19, 129), -1, dtype=np.int64)
for _ints in range(19):
    for _bits in range(129):
        for _l in range(20, -1, -1):
            if iseBits(_ints, _l) <= _bits:
                _COLOR_LEVEL[_ints, _bits] = _l
                break


def _unorm16ToU8():
    """astcenc's unorm16_to_sf16 followed by sf16_to_float and the 8-bit write, for all 65536
    values."""
    p = np.arange(65536, dtype=np.int64)
    lz = 15 - np.floor(np.log2(np.maximum(p, 1))).astype(np.int64)  # leading zeros of a u16
    h = ((((p << (lz + 1)) & 0xffff) >> 6) | ((14 - lz) << 10))
    h = np.where(p < 4, p << 8, h)
    h = np.where(p == 0xffff, 0x3c00, h)
    f = np.minimum(h.astype(np.uint16).view(np.float16).astype(np.float32), np.float32(1.0))
    return np.floor(f * np.float32(255.0) + np.float32(0.5)).astype(np.int64).astype(np.uint8)


UNORM16_TO_U8 = _unorm16ToU8()


def _field(B, start, count):
    """Bits start .. start + count - 1 (LSB first) of each row of the (n, 128) bit matrix;
    bits outside the block read as 0. `start`/`count` are arrays or scalars."""
    n = len(B)
    start = np.broadcast_to(np.asarray(start, dtype=np.int64), (n,))
    count = np.broadcast_to(np.asarray(count, dtype=np.int64), (n,))
    width = int(count.max()) if n else 0
    if width <= 0:
        return np.zeros(n, dtype=np.int64)
    k = np.arange(width)
    pos = start[:, None] + k
    ok = (k < count[:, None]) & (pos >= 0) & (pos < 128)
    bits = np.where(ok, B[np.arange(n)[:, None], np.clip(pos, 0, 127)], 0).astype(np.int64)
    return (bits << k).sum(1)


def _ise(B, start, count, level):
    """Integer sequence decoding of `count` values at bit `start` of every row of B (n, 128);
    bits past the sequence (or the block) read as 0. Returns (n, count)."""
    t, q, nb = iseParams(level)
    total = iseBits(count, level)
    n = len(B)
    Bz = np.concatenate([B, np.zeros((n, 1), dtype=B.dtype)], axis=1).astype(np.int64)

    def cols(pos, width):
        # column indices of `width` bits at relative position pos (128: a zero bit)
        return [start + r if r < 128 and r < total and start + r < 128 else 128 for r in range(pos, pos + width)]

    def value(colList):
        # (n, len(colList)) values from lists of bit columns, LSB first
        if not colList or not colList[0]:
            return np.zeros((n, len(colList)), dtype=np.int64)
        idx = np.array(colList)
        return (Bz[:, idx] << np.arange(idx.shape[1])).sum(-1)

    pos = 0
    if t or q:
        layout = [(0, 2), (2, 2), (4, 1), (5, 2), (7, 1)] if t else [(0, 3), (3, 2), (5, 2)]
        per = len(layout)
        groups = -(-count // per)
        mCols = []
        tCols = []
        for _ in range(groups):
            bitsHere = [128] * 8
            for shift, w in layout:
                mCols.append(cols(pos, nb))
                pos += nb
                for k, c in enumerate(cols(pos, w)):
                    bitsHere[shift + k] = c
                pos += w
            tCols.append(bitsHere)
        m = value(mCols) if nb else np.zeros((n, groups * per), dtype=np.int64)
        tb = value(tCols)
        high = (TRITS if t else QUINTS)[tb].reshape(n, groups * per)
        out = high << nb | m
    else:
        out = value([cols(i * nb, nb) for i in range(count)]) if nb else np.zeros((n, count), dtype=np.int64)
    return out[:, :count]


def _hash52(p):
    p = p.astype(np.uint32)
    p ^= p >> np.uint32(15)
    p -= p << np.uint32(17)
    p += p << np.uint32(7)
    p += p << np.uint32(4)
    p ^= p >> np.uint32(5)
    p += p << np.uint32(16)
    p ^= p >> np.uint32(7)
    p ^= p >> np.uint32(3)
    p ^= p << np.uint32(6)
    p ^= p >> np.uint32(17)
    return p


_PARTITIONS = {}


def _partitionTable(count, bw, bh, bd):
    """select_partition for every 10-bit seed and texel: (1024, texels)."""
    key = (count, bw, bh, bd)
    if key in _PARTITIONS:
        return _PARTITIONS[key]
    texels = bw * bh * bd
    small = texels < 31
    t = np.arange(texels)
    x, y, z = t % bw, (t // bw) % bh, t // (bw * bh)
    if small:
        x, y, z = x << 1, y << 1, z << 1
    seed = (np.arange(1024, dtype=np.int64) + (count - 1) * 1024)
    rnum = _hash52(seed).astype(np.int64)
    shifts = [0, 4, 8, 12, 16, 20, 24, 28, 18, 22, 26]
    s = [(rnum >> sh) & 0xf for sh in shifts]
    s.append(((rnum << 2) | (rnum >> 30)) & 0xf)
    s = [v * v for v in s]
    c3 = 6 if count == 3 else 5
    sh1 = np.where(seed & 1, np.where(seed & 2, 4, 5), c3)
    sh2 = np.where(seed & 1, c3, np.where(seed & 2, 4, 5))
    sh3 = np.where(seed & 0x10, sh1, sh2)
    s = [v >> (sh1 if i < 8 and i % 2 == 0 else sh2 if i < 8 else sh3) for i, v in enumerate(s)]
    S = [v[:, None] for v in s]
    R = rnum[:, None]
    a = (S[0] * x + S[1] * y + S[10] * z + (R >> 14)) & 0x3f
    b = (S[2] * x + S[3] * y + S[11] * z + (R >> 10)) & 0x3f
    c = (S[4] * x + S[5] * y + S[8] * z + (R >> 6)) & 0x3f
    d = (S[6] * x + S[7] * y + S[9] * z + (R >> 2)) & 0x3f
    if count < 4:
        d = np.zeros_like(d)
    if count < 3:
        c = np.zeros_like(c)
    part = np.where((a >= b) & (a >= c) & (a >= d), 0,
                    np.where((b >= c) & (b >= d), 1, np.where(c >= d, 2, 3)))
    _PARTITIONS[key] = part
    return part


def _infill(n, m, zw, bw, bh, bd):
    """The weight infill of a grid of n x m x zw weights over the block's texels: per texel 4
    (grid index, weight) pairs, as (texels, 4) arrays; the texel's weight is
    (8 + sum(grid[index] * weight)) >> 4."""
    texels = bw * bh * bd
    idx = np.zeros((texels, 4), dtype=np.int64)
    wts = np.zeros((texels, 4), dtype=np.int64)
    for z in range(bd):
        for y in range(bh):
            for x in range(bw):
                t = (z * bh + y) * bw + x
                gs = ((1024 + bw // 2) // max(bw - 1, 1) * x * (n - 1) + 32) >> 6
                gt = ((1024 + bh // 2) // max(bh - 1, 1) * y * (m - 1) + 32) >> 6
                js, fs, jt, ft = gs >> 4, gs & 15, gt >> 4, gt & 15
                if bd == 1:
                    v0 = js + jt * n
                    w11 = (fs * ft + 8) >> 4
                    w10 = ft - w11
                    w01 = fs - w11
                    w00 = 16 - fs - ft + w11
                    idx[t] = [v0, v0 + 1, v0 + n, v0 + n + 1]
                    wts[t] = [w00, w01, w10, w11]
                else:
                    gr = ((1024 + bd // 2) // max(bd - 1, 1) * z * (zw - 1) + 32) >> 6
                    jr, fr = gr >> 4, gr & 15
                    nm = n * m
                    v0 = js + jt * n + jr * nm
                    case = (fs > ft) << 2 | (ft > fr) << 1 | (fs > fr)
                    if case == 7:
                        s1, s2, w = 1, n, (16 - fs, fs - ft, ft - fr, fr)
                    elif case == 3:
                        s1, s2, w = n, 1, (16 - ft, ft - fs, fs - fr, fr)
                    elif case == 5:
                        s1, s2, w = 1, nm, (16 - fs, fs - fr, fr - ft, ft)
                    elif case == 4:
                        s1, s2, w = nm, 1, (16 - fr, fr - fs, fs - ft, ft)
                    elif case == 2:
                        s1, s2, w = n, nm, (16 - ft, ft - fr, fr - fs, fs)
                    else:
                        s1, s2, w = nm, n, (16 - fr, fr - ft, ft - fs, fs)
                    idx[t] = [v0, v0 + s1, v0 + s1 + s2, v0 + nm + n + 1]
                    wts[t] = w
    return idx, wts


def _bitTransferSigned(a, b):
    """bit_transfer_signed(a, b): returns the new (a, b)."""
    b = (b >> 1) | (a & 0x80)
    a = (a >> 1) & 0x3f
    a = np.where(a & 0x20 != 0, a - 0x40, a)
    return a, b


def _blueContract(r, g, b, a):
    return [(r + b) >> 1, (g + b) >> 1, b, a]


def _unpackEndpoints(cem, v):
    """LDR endpoint decoding to 8-bit values of (n,) modes and (n, 8) values: e0, e1 (n, 4)
    and an HDR flag (n,)."""
    v = [v[:, i] for i in range(8)]
    full = np.full(len(cem), 255, dtype=np.int64)

    def clamp(c):
        return [np.clip(x, 0, 255) for x in c]

    cands = {}
    cands[0] = ([v[0], v[0], v[0], full], [v[1], v[1], v[1], full])
    l0 = (v[0] >> 2) | (v[1] & 0xc0)
    l1 = np.minimum(l0 + (v[1] & 0x3f), 255)
    cands[1] = ([l0, l0, l0, full], [l1, l1, l1, full])
    cands[4] = ([v[0], v[0], v[0], v[2]], [v[1], v[1], v[1], v[3]])
    a1, a0 = _bitTransferSigned(v[1], v[0])
    a3, a2 = _bitTransferSigned(v[3], v[2])
    cands[5] = (clamp([a0, a0, a0, a2]), clamp([a0 + a1, a0 + a1, a0 + a1, a2 + a3]))
    cands[6] = ([(v[0] * v[3]) >> 8, (v[1] * v[3]) >> 8, (v[2] * v[3]) >> 8, full], [v[0], v[1], v[2], full])
    for mode in (8, 12):
        al0, al1 = (v[6], v[7]) if mode == 12 else (full, full)
        keep = v[1] + v[3] + v[5] >= v[0] + v[2] + v[4]
        e0 = [np.where(keep, x, y) for x, y in zip([v[0], v[2], v[4], al0], _blueContract(v[1], v[3], v[5], al1))]
        e1 = [np.where(keep, x, y) for x, y in zip([v[1], v[3], v[5], al1], _blueContract(v[0], v[2], v[4], al0))]
        cands[mode] = (e0, e1)
    for mode in (9, 13):
        w = list(v)
        for i in range(0, 8 if mode == 13 else 6, 2):
            w[i + 1], w[i] = _bitTransferSigned(w[i + 1], w[i])
        al0, al1 = (w[6], w[6] + w[7]) if mode == 13 else (full, full)
        r0, g0, b0 = w[0], w[2], w[4]
        r1, g1, b1 = w[0] + w[1], w[2] + w[3], w[4] + w[5]
        keep = w[1] + w[3] + w[5] >= 0
        e0 = [np.where(keep, x, y) for x, y in zip(clamp([r0, g0, b0, al0]), clamp(_blueContract(r1, g1, b1, al1)))]
        e1 = [np.where(keep, x, y) for x, y in zip(clamp([r1, g1, b1, al1]), clamp(_blueContract(r0, g0, b0, al0)))]
        cands[mode] = (e0, e1)
    cands[10] = ([(v[0] * v[3]) >> 8, (v[1] * v[3]) >> 8, (v[2] * v[3]) >> 8, v[4]], [v[0], v[1], v[2], v[5]])
    e0 = np.zeros((len(cem), 4), dtype=np.int64)
    e1 = np.zeros((len(cem), 4), dtype=np.int64)
    for mode, (c0, c1) in cands.items():
        sel = cem == mode
        if sel.any():
            e0[sel] = np.stack(c0, -1)[sel]
            e1[sel] = np.stack(c1, -1)[sel]
    hdr = ~np.isin(cem, list(cands))
    return e0, e1, hdr


def _groups(keys):
    """Yield (key tuple, row indices) for the distinct rows of the (n, k) key array."""
    if not len(keys):
        return
    uniq, inverse = np.unique(keys, axis=0, return_inverse=True)
    inverse = inverse.reshape(-1)
    order = np.argsort(inverse, kind="stable")
    bounds = np.searchsorted(inverse[order], np.arange(len(uniq) + 1))
    for g, key in enumerate(uniq):
        yield tuple(int(k) for k in key), order[bounds[g]:bounds[g + 1]]


def decodeBlocks(blocks, bw, bh, bd):
    """Decodes (n, 16) blocks into (n, bw * bh * bd, 4) RGBA texels (x fastest)."""
    n = len(blocks)
    texels = bw * bh * bd
    out = np.empty((n, texels, 4), dtype=np.uint8)
    out[:] = MAGENTA
    if not n:
        return out
    B = np.unpackbits(blocks, axis=1, bitorder="little")
    bm = _field(B, 0, 11)

    # void extent
    void = bm & 0x1ff == 0x1fc
    if bd == 1:
        c = [_field(B, 12 + 13 * i, 13) for i in range(4)]
        allOnes = np.all([x == 0x1fff for x in c], axis=0)
        invalid = ((c[0] >= c[1]) | (c[2] >= c[3])) & ~allOnes
    else:
        c = [_field(B, 10 + 9 * i, 9) for i in range(6)]
        allOnes = np.all([x == 0x1ff for x in c], axis=0)
        invalid = ((c[0] >= c[1]) | (c[2] >= c[3]) | (c[4] >= c[5])) & ~allOnes
    ok = void & (bm & 0x200 == 0) & ~invalid
    if ok.any():
        color = np.stack([UNORM16_TO_U8[_field(B[ok], 64 + 16 * i, 16)] for i in range(4)], -1)
        out[ok] = color[:, None, :]

    # block mode, partitions, colour endpoint modes
    valid, xw, yw, zw, dual, level = [a[bm] for a in _modes(bd != 1)]
    weightCount = xw * yw * zw * np.where(dual, 2, 1)
    weightBits = _iseBitsArray(weightCount, level)
    err = void | ~valid | (weightCount > 64) | (weightBits < 24) | (weightBits > 96) | \
        (xw > bw) | (yw > bh) | (zw > bd)
    partitions = _field(B, 11, 2) + 1
    err |= (partitions == 4) & dual
    below = 128 - weightBits
    cems = np.zeros((n, 4), dtype=np.int64)
    cems[:, 0] = _field(B, 13, 4)
    multi = partitions > 1
    low = _field(B, 23, 6)
    shared = multi & (low & 3 == 0)
    cems[shared] = (low[shared] >> 2)[:, None]
    split = multi & (low & 3 != 0)
    highSize = 3 * partitions - 4
    below = np.where(split, below - highSize, below)
    encoded = low | _field(B, np.where(split, below, 0), np.where(split, highSize, 0)) << 6
    base = (encoded & 3) - 1
    for i in range(4):
        ci = ((((encoded >> (i + 2)) & 1) + base) << 2) | ((encoded >> (2 + partitions + 2 * i)) & 3)
        cems[:, i] = np.where(split & (i < partitions), ci, cems[:, i])
    ccs = np.where(dual, _field(B, below - 2, 2), -1)
    used = np.arange(4)[None, :] < partitions[:, None]
    colorInts = np.where(used, (cems >> 2) * 2 + 2, 0).sum(1)
    err |= colorInts > 18
    colorStart = np.where(partitions == 1, 17, 29)
    colorBits = np.clip(below - colorStart - np.where(dual, 2, 0), 0, 128)
    colorLevel = _COLOR_LEVEL[np.minimum(colorInts, 18), colorBits]
    err |= colorLevel < 4
    good = np.nonzero(~err)[0]
    if not len(good):
        return out

    # colour endpoints
    g = len(good)
    Bg = B[good]
    colors = np.zeros((g, 18 + 8), dtype=np.int64)
    keys = np.stack([colorStart[good], colorInts[good], colorLevel[good]], -1)
    for (start, ints, lev), rows in _groups(keys):
        vals = _ise(Bg[rows], start, ints, lev)
        colors[rows, :ints] = np.array(COLOR_UNQUANT[lev], dtype=np.int64)[vals]
    cg = cems[good]
    pg = partitions[good]
    e0 = np.zeros((g, 4, 4), dtype=np.int64)
    e1 = np.zeros((g, 4, 4), dtype=np.int64)
    hdr = np.zeros((g, 4), dtype=bool)
    offset = np.zeros(g, dtype=np.int64)
    rowsG = np.arange(g)[:, None]
    for p in range(4):
        vals = colors[rowsG, offset[:, None] + np.arange(8)]
        a, b, h = _unpackEndpoints(cg[:, p], vals)
        e0[:, p], e1[:, p], hdr[:, p] = a * 257, b * 257, h
        offset = np.minimum(offset + np.where(p < pg, (cg[:, p] >> 2) * 2 + 2, 0), 18)

    # weights, stored bit-reversed from the top of the block
    Brev = Bg[:, ::-1]
    wc = weightCount[good]
    wl = level[good]
    grid = np.zeros((g, 64), dtype=np.int64)
    for (count, lev), rows in _groups(np.stack([wc, wl], -1)):
        vals = _ise(Brev[rows], 0, count, lev)
        grid[rows, :count] = np.array(WEIGHT_UNQUANT[lev], dtype=np.int64)[vals]

    # infill per weight grid shape; texel weights for the two planes
    w1 = np.zeros((g, texels), dtype=np.int64)
    w2 = np.zeros((g, texels), dtype=np.int64)
    dg = dual[good]
    shape = np.stack([xw[good], yw[good], zw[good], dg], -1)
    for (sx, sy, sz, d), rows in _groups(shape):
        idx, wts = _infill(sx, sy, sz, bw, bh, bd)
        planes = 2 if d else 1
        for plane, target in ((0, w1), (1, w2)):
            if plane >= planes:
                continue
            gi = np.clip(idx * planes + plane, 0, 63)
            target[rows] = (8 + (grid[rows][:, gi] * wts).sum(-1)) >> 4
    w2 = np.where(dg[:, None], w2, w1)

    # partitions and interpolation
    part = np.zeros((g, texels), dtype=np.int64)
    seed = _field(Bg, 13, 10)
    for count in (2, 3, 4):
        sel = pg == count
        if sel.any():
            part[sel] = _partitionTable(count, bw, bh, bd)[seed[sel]]
    E0 = e0[rowsG, part]  # (g, texels, 4)
    E1 = e1[rowsG, part]
    ch = np.arange(4)[None, None, :]
    W = np.where(ch == ccs[good][:, None, None], w2[..., None], w1[..., None])
    v = (E0 * (64 - W) + E1 * W + 32) >> 6
    texel = UNORM16_TO_U8[v]
    texel[hdr[rowsG, part]] = MAGENTA
    out[good] = texel
    return out


def decode(src, bw, bh, bd, width, height, depth):
    """NoesisMisc_ASTC_DecodeRaw32: `width` x `height` x `depth` RGBA32 bytes from blocks of
    `bw` x `bh` x `bd` (`src` a uint8 array). None for block sizes astcenc rejects or too
    little data."""
    def valid(d):
        return 3 <= d <= 12

    if not valid(bw) or not valid(bh) or not (bd == 1 or valid(bd)):
        return None
    # the sizes travel through a 24-bit .astc header
    width, height, depth = width & 0xffffff, height & 0xffffff, depth & 0xffffff
    xb, yb, zb = -(-width // bw), -(-height // bh), -(-depth // bd)
    blocks = xb * yb * zb
    if len(src) < blocks * 16:
        return None
    tex = decodeBlocks(src[:blocks * 16].reshape(blocks, 16), bw, bh, bd)
    img = tex.reshape(zb, yb, xb, bd, bh, bw, 4).transpose(0, 3, 1, 4, 2, 5, 6)
    img = img.reshape(zb * bd, yb * bh, xb * bw, 4)[:depth, :height, :width]
    return np.ascontiguousarray(img).tobytes()


def _get(data):
    if data is None or isinstance(data, str):
        return None
    try:
        return np.frombuffer(memoryview(data).cast('B'), dtype=np.uint8)
    except (TypeError, ValueError):
        return None


def imageDecodeASTC(data, blockWidth, blockHeight, blockDepth, width, height, depth):
    """RGBA32 from ASTC blocks (LDR; HDR and malformed blocks come out magenta)."""
    dims = [pyarg.cint(d) for d in (blockWidth, blockHeight, blockDepth, width, height, depth)]
    bw, bh, bd, width, height, depth = dims
    if width < 1 or height < 1 or depth < 1:
        raise RuntimeError("Bad image dimensions.")
    if bw < 1 or bh < 1 or bd < 1:
        raise RuntimeError("Bad block dimensions.")
    src = _get(data)
    if src is None or not len(src):
        raise RuntimeError("Bad arguments.")
    out = decode(src, bw, bh, bd, width, height, depth)
    if out is None:
        raise RuntimeError("ASTC decoding error.")
    return bytearray(out)
