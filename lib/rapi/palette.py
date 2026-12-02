"""Median cut quantization (Image_GetMedianCut 18002b940 in noex64/noesis.dll), behind
rapi.imageMedianCut and the export pass' -imgmcut. Ported from openoesis-core's
image_codecs/palette.rs. The boxes are split after sorting with the C runtime's qsort, which is
not stable, so the MSVC (VS2010) qsort is ported too: the order of equal keys decides which
colours land in which box. The channel values and palette averages are computed in 32-bit
float as the engine does (float32 numpy, sequential sums)."""
import numpy as np

F32 = np.float32


def msvcQsort(v, lo, hi, key):
    """MSVC CRT qsort (VS2010, 180178c80) of v[lo..hi] (inclusive) in place, comparing
    key[item] (ints): quicksort with median-of-three, insertion of equal runs and a selection
    sort for 8 elements or fewer."""
    if hi - lo + 1 < 2:
        return
    lostk, histk = [], []
    while True:
        size = hi - lo + 1
        pop = False
        if size <= 8:
            # shortsort: repeatedly move the maximum to the end
            h = hi
            while h > lo:
                mx = lo
                kmax = key[v[lo]]
                for p in range(lo + 1, h + 1):
                    kp = key[v[p]]
                    if kp > kmax:
                        mx, kmax = p, kp
                v[mx], v[h] = v[h], v[mx]
                h -= 1
            pop = True
        else:
            mid = lo + size // 2
            if key[v[lo]] > key[v[mid]]:
                v[lo], v[mid] = v[mid], v[lo]
            if key[v[lo]] > key[v[hi]]:
                v[lo], v[hi] = v[hi], v[lo]
            if key[v[mid]] > key[v[hi]]:
                v[mid], v[hi] = v[hi], v[mid]
            # indices may step one below lo / above hi like the pointers in the original
            loguy, higuy = lo, hi
            while True:
                if mid > loguy:
                    while True:
                        loguy += 1
                        if loguy >= mid or key[v[loguy]] > key[v[mid]]:
                            break
                if mid <= loguy:
                    while True:
                        loguy += 1
                        if loguy > hi or key[v[loguy]] > key[v[mid]]:
                            break
                while True:
                    higuy -= 1
                    if higuy <= mid or key[v[higuy]] <= key[v[mid]]:
                        break
                if higuy < loguy:
                    break
                v[loguy], v[higuy] = v[higuy], v[loguy]
                if mid == higuy:
                    mid = loguy
            higuy += 1
            if mid < higuy:
                while True:
                    higuy -= 1
                    if higuy <= mid or key[v[higuy]] != key[v[mid]]:
                        break
            if mid >= higuy:
                while True:
                    higuy -= 1
                    if higuy <= lo or key[v[higuy]] != key[v[mid]]:
                        break
            if higuy - lo >= hi - loguy:
                if lo < higuy:
                    lostk.append(lo)
                    histk.append(higuy)
                if loguy < hi:
                    lo = loguy
                else:
                    pop = True
            else:
                if loguy < hi:
                    lostk.append(loguy)
                    histk.append(hi)
                if lo < higuy:
                    hi = higuy
                else:
                    pop = True
        if pop:
            if not lostk:
                return
            lo, hi = lostk.pop(), histk.pop()


def keyChannels(alphaMode):
    """(65536, 4) uint8: each channel of every 16-bit histogram key (180026550..180026660):
    5/6/5 RGB, or 4/4/4/4 RGBA in alpha mode, scaled to 0..255 in float and truncated."""
    k = np.arange(0x10000, dtype=np.uint32)
    out = np.zeros((0x10000, 4), np.uint8)
    if alphaMode:
        for c in range(4):
            v = ((k >> (4 * c)) & 15).astype(F32) * F32(17.0)
            out[:, c] = np.minimum(v, F32(255)).astype(np.int64)
    else:
        s5 = np.array(0x41039ce8, np.uint32).view(F32)
        s6 = np.array(0x4081861a, np.uint32).view(F32)
        for c, (shift, mask, scale) in enumerate(((0, 0x1f, s5), (5, 0x3f, s6), (11, 0x1f, s5))):
            v = ((k >> shift) & mask).astype(F32) * scale
            out[:, c] = np.minimum(v, F32(255)).astype(np.int64)
    return out


class _Box:
    __slots__ = ("lo", "hi", "count", "level", "min", "max")

    def __init__(self, lo, hi, count, level, colors, chan):
        self.lo, self.hi, self.count, self.level = lo, hi, count, level
        if hi >= lo:
            v = chan[colors[lo:hi + 1]]
            self.min, self.max = [int(x) for x in v.min(axis=0)], [int(x) for x in v.max(axis=0)]
        else:
            self.min, self.max = [255] * 4, [0] * 4


def _medianCut(hist, desired, alphaMode):
    """FUN_18002a6f0: splits the histogram into at most `desired` boxes. Returns (palette
    (n, 4) uint8 of the weighted box averages, key -> palette index map)."""
    chan = keyChannels(alphaMode)
    colors = np.flatnonzero(hist).astype(np.int64)
    total = int(hist.sum()) & 0xffffffff
    colorList = colors.tolist()
    boxes = [_Box(0, len(colors) - 1, total, 0, colors, chan)]
    chanLists = [chan[:, c].astype(np.int32).tolist() for c in range(4)]
    histList = hist.tolist()
    axis = 0
    while len(boxes) < desired:
        bi, bestLevel = None, 0xff
        for i, b in enumerate(boxes):
            if b.lo != b.hi and b.level < bestLevel:
                bi, bestLevel = i, b.level
        if bi is None:
            break
        b = boxes[bi]
        r = [(b.max[c] - b.min[c]) & 0xff for c in range(4)]
        if r[1] <= r[0] and r[2] <= r[0] and r[3] <= r[0]:
            axis = 0
        if r[0] <= r[1] and r[2] <= r[1] and r[3] <= r[1]:
            axis = 1
        if r[0] <= r[2] and r[1] <= r[2] and r[3] <= r[2]:
            axis = 2
        if r[0] <= r[3] and r[1] <= r[3] and r[2] <= r[3]:
            axis = 3
        if b.hi >= b.lo:
            msvcQsort(colorList, b.lo, b.hi, chanLists[axis])
            colors[b.lo:b.hi + 1] = colorList[b.lo:b.hi + 1]
        acc, split = 0, b.lo
        half = b.count >> 1
        while split < b.hi:
            if half <= acc:
                break
            acc = (acc + histList[colorList[split]]) & 0xffffffff
            split += 1
        boxes[bi] = _Box(b.lo, split - 1, acc, b.level + 1, colors, chan)
        boxes.append(_Box(split, b.hi, (b.count - acc) & 0xffffffff, b.level + 1, colors, chan))
    # palette: count-weighted averages, summed in float in order as the original
    n = len(boxes)
    palette = np.zeros((n, 4), np.uint8)
    for j, b in enumerate(boxes):
        keys = colors[b.lo:b.hi + 1]
        w = hist[keys].astype(np.int32).astype(F32)
        cnt = F32(np.uint32(b.count))
        for c in range(4):
            terms = chan[keys, c].astype(F32) * w
            s = np.cumsum(terms, dtype=F32)[-1] if len(terms) else F32(0)
            with np.errstate(invalid="ignore", divide="ignore"):
                v = F32(s / cnt)
            palette[j, c] = int(v) & 0xff if np.isfinite(v) else 0
    # every key to its nearest palette entry (squared distance in float, first minimum)
    keyMap = np.zeros(0x10000, np.int64)
    if len(colors):
        k = chan[colors].astype(F32)
        p = palette.astype(F32)
        for at in range(0, len(colors), 4096):
            kk = k[at:at + 4096, None, :]
            d = (p[None, :, 1] - kk[..., 1]) ** 2 + (p[None, :, 0] - kk[..., 0]) ** 2
            d = d + (p[None, :, 2] - kk[..., 2]) ** 2
            d = d + (p[None, :, 3] - kk[..., 3]) ** 2
            keyMap[colors[at:at + 4096]] = d.argmin(axis=1)
    return palette, keyMap


def histogramKeys(px, alphaMode):
    """The 16-bit histogram key of each (n, 4) pixel."""
    p = px.astype(np.uint32)
    if alphaMode:
        return ((p[:, 2] & 0xf0) << 4) | (p[:, 1] & 0xf0) | ((p[:, 3] & 0xf0) << 8) | (p[:, 0] >> 4)
    return ((((p[:, 2] & 0xf8) << 5) | (p[:, 1] & 0xfc)) << 3) | (p[:, 0] >> 3)


def getMedianCut(src, stride, pixels, colors, alpha):
    """Image_GetMedianCut: `pixels` texels of `stride` bytes (3 or 4) reduced to at most
    `colors` colours, returned as RGBA32 bytes. None for stride < 3 or colors < 1."""
    if stride < 3 or colors < 1:
        return None
    alphaMode = stride == 4 and alpha
    data = np.frombuffer(bytes(src), np.uint8)
    need = pixels * stride + 4
    if len(data) < need:
        data = np.concatenate([data, np.zeros(need - len(data), np.uint8)])
    starts = np.arange(pixels, dtype=np.int64) * stride
    px = np.stack([data[starts + c] for c in range(4)], axis=1)
    keys = histogramKeys(px, alphaMode)
    hist = np.bincount(keys, minlength=0x10000).astype(np.uint32)
    palette, keyMap = _medianCut(hist, colors, alphaMode)
    out = palette[keyMap[keys]].copy()
    if not alpha:
        out[:, 3] = px[:, 3] if stride == 4 else 255
    return out.tobytes()


def _nearest(px, palette, n, counts):
    """180024cc0: nearest palette entry; with `counts` a non-exact match is blended into it."""
    best, bestD = 0, 0x3f805
    for j in range(n):
        p = palette[j]
        d = (px[3] - p[3]) ** 2 + (px[2] - p[2]) ** 2 + (px[1] - p[1]) ** 2 + (px[0] - p[0]) ** 2
        if d < bestD:
            bestD, best = d, j
    if counts is not None and px != palette[best]:
        counts[best] += 1
        p = palette[best]
        for c in range(4):
            v = (F32(0.5) * (F32(p[c]) / F32(255.0)) + (F32(px[c]) / F32(255.0)) * F32(0.5)) * F32(255.0)
            p[c] = int(F32(255.0) if F32(255.0) <= v else v) & 0xff
    return best


def _paletteEntry(px, palette, count, counts):
    """180024fc0: (index of `px`, new count), appended while there are at most 256 entries."""
    n = count
    if n > 0xff:
        return _nearest(px, palette, n, counts), count
    for i in range(n):
        if palette[i] == px:
            return i, count
    palette[n] = list(px)
    if counts is not None:
        counts[n] += 1
    return n, n + 1


def palettizeRGBA(rgba, pixels, clear):
    """Noesis_PalettizeRGBA (180025100): a 256-entry palette ((256, 4) uint8, in order of
    appearance, entry 0 transparent black with `clear`) and the per-pixel indices (bytes)."""
    px = np.frombuffer(bytes(rgba), np.uint8)[:pixels * 4].reshape(pixels, 4)
    start = 1 if clear else 0
    # the common case, at most 256 entries: no nearest-entry search or blending happens
    flat = px.view(np.uint32).ravel()
    uniq, first, inverse = np.unique(flat, return_index=True, return_inverse=True)
    order = np.argsort(first, kind="stable")
    seq = uniq[order]
    if clear:
        zero = np.flatnonzero(seq == 0)
        seq = np.concatenate([[np.uint32(0)], np.delete(seq, zero)]).astype(np.uint32)
    if len(seq) <= 256:
        palette = np.zeros(256, np.uint32)
        palette[:len(seq)] = seq
        rank = {int(v): i for i, v in enumerate(seq)}
        lut = np.array([rank[int(v)] for v in uniq], np.uint8)
        return palette.view(np.uint8).reshape(256, 4).copy(), lut[inverse.ravel()].tobytes()
    palette = [[0, 0, 0, 0] for _ in range(256)]
    counts = [0] * 256
    count = start
    if clear:
        counts[0] = 1
    rows = px.tolist()
    indices = bytearray(pixels)
    for i, p in enumerate(rows):
        indices[i], count = _paletteEntry(p, palette, count, counts)
    if count > 0xff:
        for i, p in enumerate(rows):
            indices[i], _ = _paletteEntry(p, palette, 0x100, None)
    return np.array(palette, np.uint8), bytes(indices)
