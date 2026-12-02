"""JPEG reading as openoesis' "JPEG Image" handler does it (fmt_jpeg.py, jpeg_image.rs), which
decodes with zune-jpeg 0.4 to RGBA32 with alpha 255. This is a port of zune-jpeg's pixel path,
so the pixels are the same:

- baseline (SOF0/1) and progressive (SOF2) Huffman scans, restart intervals; other SOF types
  (lossless, arithmetic, hierarchical) are rejected;
- the integer IDCT is stb_image's (zune-jpeg idct/scalar.rs: 12-bit constants, the column
  pass rounding by 512 >> 10, the row pass adding 128 << 17 and rounding >> 17, clamped to
  0..255), run on all blocks at once;
- chroma is upsampled on the MCU-padded planes with libjpeg's "fancy" triangle filter
  ((3 * near + far + 2) >> 2): vertically with the edge rows repeated, horizontally with the
  first output being the first sample and, as zune-jpeg does, the second-to-last output
  being (3 * in[n-2] + in[n-1] + 2) >> 2 and the last in[n-1]; 2x2 runs the vertical pass
  first. Other ratios repeat each sample (zune's generic sampler, not checked against it);
- YCbCr to RGB in 14-bit fixed point: Y * 16384 + 8191, R += 22970 Cr', G += -11700 Cr'
  - 5638 Cb', B += 29032 Cb' (Cb' = Cb - 128), >> 14, clamped;
- one component: grey (any sampling factors are ignored), replicated to R, G and B;
- four components: CMYK (or YCCK with Adobe transform 2) as zune-jpeg writes them into an
  RGBA buffer: CMYK lands as packed RGB (C * K, M * K, Y * K with Blinn's 8-bit multiply,
  over the MCU-padded width) in the first 3/4 of each row, the rest 0; YCCK is converted as YCbCr and then inverted and
  multiplied by K in the first width * 3 bytes of each row only (zune-jpeg's chunking),
  alpha left as is.
  Three components with Adobe transform 0 (RGB) are rejected, as zune-jpeg has no RGB to
  RGBA path.

One difference: zune-jpeg 0.4 fails on progressive files with restart intervals ("Marker DHT
found in bitstream"), so openoesis reads none; they are decoded here (libjpeg, Noesis' own
decoder, reads them too).

The entropy decoding is Python (lookup tables on 16-bit peeks, one Python step per coded
coefficient); everything after it is numpy."""
import re
import struct

import numpy as np

#: natural (row-major) index of the k-th coefficient in zigzag order
ZIGZAG = np.array([
    0, 1, 8, 16, 9, 2, 3, 10, 17, 24, 32, 25, 18, 11, 4, 5, 12, 19, 26, 33, 40, 48, 41, 34, 27, 20,
    13, 6, 7, 14, 21, 28, 35, 42, 49, 56, 57, 50, 43, 36, 29, 22, 15, 23, 30, 37, 44, 51, 58, 59,
    52, 45, 38, 31, 39, 46, 53, 60, 61, 54, 47, 55, 62, 63], np.int64)
#: zigzag position of each natural index
UNZIGZAG = np.argsort(ZIGZAG)

YCBCR, LUMA, CMYK, YCCK, RGB = "YCbCr", "Luma", "CMYK", "YCCK", "RGB"


def checkType(data):
    """The handler's type check (18001dc40): FF D8 FF and at least 4 bytes."""
    return 1 if len(data) >= 4 and bytes(data[:3]) == b"\xff\xd8\xff" else 0


# --- Huffman tables --------------------------------------------------------------------------

class Huffman:
    """`lut[peek16]`: (code length << 8) | symbol, 0 for no code; `fast[peek16]`: (value << 16)
    | (run << 8) | bits used, for a code and its extra bits within the 16 bits (value 0 for
    the symbols without extra bits), else 0."""

    def __init__(self, counts, symbols, dc):
        lut = np.zeros(65536, np.int64)
        code, k = 0, 0
        for length in range(1, 17):
            for _ in range(counts[length - 1]):
                if k >= len(symbols):
                    break
                start = code << (16 - length)
                if start < 65536:
                    lut[start:start + (1 << (16 - length))] = (length << 8) | symbols[k]
                k += 1
                code += 1
            code <<= 1
        v = np.arange(65536, dtype=np.int64)
        length = lut >> 8
        sym = lut & 255
        if dc:
            run, size = np.zeros_like(sym), sym
        else:
            run, size = sym >> 4, sym & 15
        total = length + size
        bits = (v >> np.clip(16 - total, 0, 16)) & ((1 << size) - 1)
        value = np.where(bits >= (1 << np.maximum(size - 1, 0)), bits, bits - (1 << size) + 1)
        value = np.where(size == 0, 0, value)
        fast = (value << 16) | (run << 8) | total
        fast = np.where((length > 0) & (total <= 16), fast, 0)
        self.lut = lut.tolist()
        self.fast = fast.tolist()


def extend(bits, size):
    return bits if bits >= (1 << (size - 1)) else bits - (1 << size) + 1


def windows(segment):
    """40-bit big-endian windows starting at every byte of `segment` (zero padded): the 16
    bits at bit position p are (w[p >> 3] >> (24 - (p & 7))) & 0xFFFF."""
    b = np.frombuffer(segment + bytes(72), np.uint8).astype(np.int64)
    return ((b[:-4] << 32) | (b[1:-3] << 24) | (b[2:-2] << 16) | (b[3:-1] << 8) | b[4:]).tolist()


def decodeSlow(w, p, table, isDC):
    """A symbol whose code and extra bits don't fit the fast table: (value, run, new p)."""
    entry = table.lut[(w[p >> 3] >> (24 - (p & 7))) & 0xFFFF]
    if not entry:
        raise ValueError("bad Huffman code")
    p += entry >> 8
    sym = entry & 255
    run, size = (0, sym) if isDC else (sym >> 4, sym & 15)
    if size:
        if size > 16:
            raise ValueError("bad Huffman symbol")
        bits = (w[p >> 3] >> (40 - size - (p & 7))) & ((1 << size) - 1)
        p += size
        return extend(bits, size), run, p
    return 0, run, p


# --- the file --------------------------------------------------------------------------------

class Component:
    def __init__(self, ident, h, v, tq):
        self.id, self.h, self.v, self.tq = ident, h, v, tq


class Frame:
    pass


_MARKER = re.compile(rb"\xff[\x01-\xfe]")


def scanSegments(data, pos):
    """The entropy-coded data from `pos`: (restart intervals, unstuffed; position of the
    marker that ends it)."""
    segments = []
    start = pos
    while True:
        m = _MARKER.search(data, pos)
        if m is None:
            segments.append(data[start:].replace(b"\xff\x00", b"\xff"))
            return segments, len(data)
        code = data[m.start() + 1]
        if 0xD0 <= code <= 0xD7:
            segments.append(data[start:m.start()].replace(b"\xff\x00", b"\xff"))
            start = pos = m.end()
            continue
        segments.append(data[start:m.start()].replace(b"\xff\x00", b"\xff"))
        return segments, m.start()


def decode(data):
    """(width, height, RGBA32 bytearray); ValueError for files zune-jpeg doesn't decode."""
    data = bytes(data)
    if data[:2] != b"\xff\xd8":
        raise ValueError("not a JPEG")
    qt = [None] * 4
    dcTables, acTables = [None] * 4, [None] * 4
    frame = None
    restart = 0
    colorspace = YCBCR
    adobe = None
    coefs = None
    qtUsed = None
    eobrun = [0]
    pos = 2
    n = len(data)
    while pos < n:
        if data[pos] != 0xFF:
            pos += 1
            continue
        marker = data[pos + 1] if pos + 1 < n else 0xD9
        pos += 2
        if marker == 0xFF:
            pos -= 1  # fill byte
            continue
        if marker in (0x00, 0x01, 0xD8) or 0xD0 <= marker <= 0xD7:
            continue
        if marker == 0xD9:
            break
        if pos + 2 > n:
            break
        length = struct.unpack_from(">H", data, pos)[0]
        seg = data[pos + 2:pos + length]
        if length < 2:
            raise ValueError("bad marker length")
        if marker == 0xDB:
            i = 0
            while i < len(seg):
                pq, tq = seg[i] >> 4, seg[i] & 15
                i += 1
                if pq:
                    vals = struct.unpack_from(">64H", seg, i)
                    i += 128
                else:
                    vals = seg[i:i + 64]
                    i += 64
                table = np.zeros(64, np.int32)
                table[ZIGZAG] = np.array(list(vals), np.int32)
                if tq < 4:
                    qt[tq] = table
        elif marker == 0xC4:
            i = 0
            while i + 17 <= len(seg):
                tc, th = seg[i] >> 4, seg[i] & 15
                counts = seg[i + 1:i + 17]
                total = sum(counts)
                symbols = seg[i + 17:i + 17 + total]
                i += 17 + total
                (dcTables if tc == 0 else acTables)[th & 3] = Huffman(counts, symbols, tc == 0)
        elif marker in (0xC0, 0xC1, 0xC2):
            frame = Frame()
            frame.progressive = marker == 0xC2
            frame.precision, frame.height, frame.width, nc = struct.unpack_from(">BHHB", seg, 0)
            if frame.precision != 8:
                raise ValueError("only 8-bit samples")
            if frame.width == 0 or frame.height == 0:
                raise ValueError("bad size")
            frame.comps = [Component(seg[6 + 3 * i], seg[7 + 3 * i] >> 4, seg[7 + 3 * i] & 15, seg[8 + 3 * i])
                           for i in range(nc)]
            for c in frame.comps:
                if c.h not in (1, 2, 4) or c.v not in (1, 2, 4) or c.tq > 3:
                    raise ValueError("unsupported sampling factors")
            if nc == 1:
                colorspace = LUMA
                frame.comps[0].h = frame.comps[0].v = 1
            elif nc == 4 and colorspace == YCBCR:
                colorspace = CMYK
            elif nc not in (3, 4):
                raise ValueError("unsupported component count")
            layout(frame)
        elif 0xC3 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            raise ValueError("unsupported JPEG type")
        elif marker == 0xDD:
            restart = struct.unpack_from(">H", seg, 0)[0]
        elif marker == 0xEE and length >= 14 and seg[:5] == b"Adobe":
            adobe = seg[11]
            if adobe not in (0, 1, 2):
                raise ValueError("unknown Adobe colour transform")
            colorspace = {0: CMYK, 1: YCBCR, 2: YCCK}[adobe]
        elif marker == 0xDA:
            if frame is None:
                raise ValueError("scan before frame")
            ns = seg[0]
            scomps = []
            for i in range(ns):
                cid, tables = seg[1 + 2 * i], seg[2 + 2 * i]
                idx = [j for j, c in enumerate(frame.comps) if c.id == cid]
                if not idx:
                    raise ValueError("unknown component in scan")
                scomps.append((idx[0], tables >> 4, tables & 15))
            ss, se, a = seg[1 + 2 * ns], seg[2 + 2 * ns], seg[3 + 2 * ns]
            ah, al = a >> 4, a & 15
            if coefs is None:
                coefs = [[0] * (c.blocksW * c.blocksH * 64) for c in frame.comps]
                for c in frame.comps:
                    if qt[c.tq] is None:
                        raise ValueError("no quantization table")
                qtUsed = [qt[c.tq] for c in frame.comps]
            segments, pos = scanSegments(data, pos + length)
            try:
                decodeScan(frame, coefs, segments, scomps, dcTables, acTables, restart, ss, se, ah, al, eobrun)
            except IndexError:
                pass  # ran out of data: the rest stays as it is
            continue
        pos += length
    if frame is None or coefs is None:
        raise ValueError("no image")
    if len(frame.comps) == 1:
        colorspace = LUMA
    if len(frame.comps) == 3 and colorspace == CMYK:
        colorspace = RGB
    if len(frame.comps) == 3 and colorspace == YCCK:
        colorspace = YCBCR
    return frame.width, frame.height, toRGBA(frame, coefs, qtUsed, colorspace)


def layout(frame):
    hmax = max(c.h for c in frame.comps)
    vmax = max(c.v for c in frame.comps)
    frame.hmax, frame.vmax = hmax, vmax
    frame.mcux = -(-frame.width // (8 * hmax))
    frame.mcuy = -(-frame.height // (8 * vmax))
    for c in frame.comps:
        c.blocksW, c.blocksH = frame.mcux * c.h, frame.mcuy * c.v
        # the blocks a non-interleaved scan of the component codes
        c.scanW = -(-(-(-frame.width * c.h // hmax)) // 8)
        c.scanH = -(-(-(-frame.height * c.v // vmax)) // 8)


def blockOrder(frame, scomps):
    """[(component slot, block base), ...] per MCU of a scan."""
    if len(scomps) == 1:
        ci = scomps[0][0]
        c = frame.comps[ci]
        by, bx = np.mgrid[0:c.scanH, 0:c.scanW]
        bases = ((by * c.blocksW + bx) * 64).reshape(-1, 1)
        slots = [0]
    else:
        per = []
        slots = []
        my, mx = np.mgrid[0:frame.mcuy, 0:frame.mcux]
        my, mx = my.reshape(-1), mx.reshape(-1)
        for s, (ci, _, _) in enumerate(scomps):
            c = frame.comps[ci]
            for v in range(c.v):
                for h in range(c.h):
                    per.append(((my * c.v + v) * c.blocksW + mx * c.h + h) * 64)
                    slots.append(s)
        bases = np.stack(per, axis=1)
    return slots, bases.tolist()


def decodeScan(frame, coefs, segments, scomps, dcTables, acTables, restart, ss, se, ah, al, eobrun):
    slots, mcus = blockOrder(frame, scomps)
    stores = [coefs[ci] for ci, _, _ in scomps]
    dcs = [dcTables[td] for _, td, _ in scomps]
    acs = [acTables[ta] for _, _, ta in scomps]
    perMCU = list(zip(slots, range(len(slots))))
    total = len(mcus)
    interval = restart if restart else total
    if not frame.progressive:
        kind = "baseline"
    elif ss == 0:
        kind = "dcfirst" if ah == 0 else "dcrefine"
    else:
        kind = "acfirst" if ah == 0 else "acrefine"
        if len(scomps) != 1:
            raise ValueError("interleaved AC scan")
    for t in (dcs if kind in ("baseline", "dcfirst") else []) + (acs if kind in ("baseline", "acfirst", "acrefine") else []):
        if t is None:
            raise ValueError("missing Huffman table")
    start = 0
    for segment in segments:
        if start >= total:
            break
        w = windows(segment)
        stop = min(start + interval, total)
        eobrun[0] = 0
        if kind == "baseline":
            decodeBaseline(w, mcus[start:stop], perMCU, stores, dcs, acs)
        elif kind == "dcfirst":
            decodeDCFirst(w, mcus[start:stop], perMCU, stores, dcs, al)
        elif kind == "dcrefine":
            decodeDCRefine(w, mcus[start:stop], perMCU, stores, al)
        elif kind == "acfirst":
            decodeACFirst(w, mcus[start:stop], stores[0], acs[0], ss, se, al, eobrun)
        else:
            decodeACRefine(w, mcus[start:stop], stores[0], acs[0], ss, se, al, eobrun)
        start = stop


def decodeBaseline(w, mcus, perMCU, stores, dcs, acs):
    p = 0
    preds = [0] * len(stores)
    for bases in mcus:
        for s, j in perMCU:
            store = stores[s]
            base = bases[j]
            dct = dcs[s]
            f = dct.fast[(w[p >> 3] >> (24 - (p & 7))) & 0xFFFF]
            if f:
                p += f & 255
                preds[s] += f >> 16
            else:
                value, _, p = decodeSlow(w, p, dct, True)
                preds[s] += value
            store[base] = preds[s]
            fast = acs[s].fast
            k = 1
            while k < 64:
                f = fast[(w[p >> 3] >> (24 - (p & 7))) & 0xFFFF]
                if f:
                    p += f & 255
                    value = f >> 16
                    run = (f >> 8) & 255
                else:
                    value, run, p = decodeSlow(w, p, acs[s], False)
                if value:
                    k += run
                    store[base + (k & 63)] = value
                    k += 1
                elif run == 15:
                    k += 16
                else:
                    break


def decodeDCFirst(w, mcus, perMCU, stores, dcs, al):
    p = 0
    preds = [0] * len(stores)
    for bases in mcus:
        for s, j in perMCU:
            dct = dcs[s]
            f = dct.fast[(w[p >> 3] >> (24 - (p & 7))) & 0xFFFF]
            if f:
                p += f & 255
                preds[s] += f >> 16
            else:
                value, _, p = decodeSlow(w, p, dct, True)
                preds[s] += value
            stores[s][bases[j]] = preds[s] << al


def decodeDCRefine(w, mcus, perMCU, stores, al):
    p = 0
    bit = 1 << al
    for bases in mcus:
        for s, j in perMCU:
            if (w[p >> 3] >> (39 - (p & 7))) & 1:
                stores[s][bases[j]] |= bit
            p += 1


def decodeACFirst(w, mcus, store, act, ss, se, al, eobrun):
    p = 0
    fast = act.fast
    run_ = eobrun[0]
    for (base,) in mcus:
        if run_:
            run_ -= 1
            continue
        k = ss
        while k <= se:
            f = fast[(w[p >> 3] >> (24 - (p & 7))) & 0xFFFF]
            if f:
                p += f & 255
                value = f >> 16
                run = (f >> 8) & 255
            else:
                value, run, p = decodeSlow(w, p, act, False)
            if value:
                k += run
                store[base + (k & 63)] = value << al
                k += 1
            elif run == 15:
                k += 16
            else:
                run_ = 1 << run
                if run:
                    run_ += (w[p >> 3] >> (40 - run - (p & 7))) & ((1 << run) - 1)
                    p += run
                run_ -= 1
                break
    eobrun[0] = run_


def decodeACRefine(w, mcus, store, act, ss, se, al, eobrun):
    p = 0
    p1 = 1 << al
    m1 = -1 << al
    lut = act.lut
    run_ = eobrun[0]
    for (base,) in mcus:
        k = ss
        if run_ == 0:
            while k <= se:
                entry = lut[(w[p >> 3] >> (24 - (p & 7))) & 0xFFFF]
                if not entry:
                    raise ValueError("bad Huffman code")
                p += entry >> 8
                r, s = (entry >> 4) & 15, entry & 15
                value = 0
                if s:
                    value = p1 if (w[p >> 3] >> (39 - (p & 7))) & 1 else m1
                    p += 1
                elif r != 15:
                    run_ = 1 << r
                    if r:
                        run_ += (w[p >> 3] >> (40 - r - (p & 7))) & ((1 << r) - 1)
                        p += r
                    break
                while k <= se:
                    i = base + k
                    c = store[i]
                    if c:
                        if (w[p >> 3] >> (39 - (p & 7))) & 1 and not c & p1:
                            store[i] = c + (p1 if c >= 0 else m1)
                        p += 1
                    else:
                        r -= 1
                        if r < 0:
                            break
                    k += 1
                if value and k <= 63:
                    store[base + k] = value
                k += 1
        if run_ > 0:
            while k <= se:
                i = base + k
                c = store[i]
                if c:
                    if (w[p >> 3] >> (39 - (p & 7))) & 1 and not c & p1:
                        store[i] = c + (p1 if c >= 0 else m1)
                    p += 1
                k += 1
            run_ -= 1
    eobrun[0] = run_


# --- pixels ----------------------------------------------------------------------------------

def idct(blocks):
    """zune-jpeg's integer IDCT (idct/scalar.rs) of dequantized blocks (n, 8, 8) int32 in
    natural order: (n, 8, 8) samples 0..255."""
    def onePass(s, bias, shift):
        s0, s1, s2, s3, s4, s5, s6, s7 = s
        p1 = (s2 + s6) * np.int32(2217)
        t2 = p1 + s6 * np.int32(-7567)
        t3 = p1 + s2 * np.int32(3135)
        t0 = (s0 + s4) << 12
        t1 = (s0 - s4) << 12
        x0 = t0 + t3 + bias
        x3 = t0 - t3 + bias
        x1 = t1 + t2 + bias
        x2 = t1 - t2 + bias
        p3 = s7 + s3
        p4 = s5 + s1
        q1 = s7 + s1
        q2 = s5 + s3
        p5 = (p3 + p4) * np.int32(4816)
        o0 = s7 * np.int32(1223)
        o1 = s5 * np.int32(8410)
        o2 = s3 * np.int32(12586)
        o3 = s1 * np.int32(6149)
        q1 = p5 + q1 * np.int32(-3685)
        q2 = p5 + q2 * np.int32(-10497)
        p3 = p3 * np.int32(-8034)
        p4 = p4 * np.int32(-1597)
        o3 = o3 + q1 + p4
        o2 = o2 + q2 + p3
        o1 = o1 + q2 + p4
        o0 = o0 + q1 + p3
        return [(x0 + o3) >> shift, (x1 + o2) >> shift, (x2 + o1) >> shift, (x3 + o0) >> shift,
                (x3 - o0) >> shift, (x2 - o1) >> shift, (x1 - o2) >> shift, (x0 - o3) >> shift]

    with np.errstate(over="ignore"):
        cols = onePass([blocks[:, r, :] for r in range(8)], np.int32(512), 10)  # columns: rows of results
        mid = np.stack(cols, axis=1)  # (n, 8 rows, 8 cols)
        rows = onePass([mid[:, :, c] for c in range(8)], np.int32(512 + 65536 + (128 << 17)), 17)
        out = np.stack(rows, axis=2)
    return np.clip(out, 0, 255).astype(np.int16)


def plane(frame, c, coef, qtable):
    """The component's samples over its MCU-padded plane (blocksH * 8, blocksW * 8)."""
    nb = c.blocksW * c.blocksH
    out = np.empty((nb, 8, 8), np.int16)
    coef = np.array(coef, np.int32).reshape(nb, 64)
    step = 8192
    for at in range(0, nb, step):
        natural = coef[at:at + step][:, UNZIGZAG] * qtable
        out[at:at + step] = idct(natural.reshape(-1, 8, 8))
    return out.reshape(c.blocksH, c.blocksW, 8, 8).transpose(0, 2, 1, 3).reshape(c.blocksH * 8, c.blocksW * 8)


def upsampleH(a):
    """zune-jpeg's upsample_horizontal on every row of `a` (int32)."""
    n = a.shape[1]
    out = np.empty((a.shape[0], n * 2), np.int32)
    out[:, 0] = a[:, 0]
    out[:, 1] = (a[:, 0] * 3 + a[:, 1] + 2) >> 2
    mid = 3 * a[:, 1:-1] + 2
    out[:, 2:2 * n - 2:2] = (mid + a[:, :-2]) >> 2
    out[:, 3:2 * n - 2:2] = (mid + a[:, 2:]) >> 2
    out[:, 2 * n - 2] = (3 * a[:, n - 2] + a[:, n - 1] + 2) >> 2
    out[:, 2 * n - 1] = a[:, n - 1]
    return out


def upsampleV(a):
    """Rows (3 * near + far + 2) >> 2 above and below each row, the edge rows repeated."""
    up = np.concatenate([a[:1], a[:-1]])
    down = np.concatenate([a[1:], a[-1:]])
    out = np.empty((a.shape[0] * 2, a.shape[1]), np.int32)
    out[0::2] = (3 * a + 2 + up) >> 2
    out[1::2] = (3 * a + 2 + down) >> 2
    return out


def upsample(frame, c, p):
    hs, vs = frame.hmax // c.h, frame.vmax // c.v
    p = p.astype(np.int32)
    if (hs, vs) == (1, 1):
        return p
    if (hs, vs) == (2, 1):
        return upsampleH(p)
    if (hs, vs) == (1, 2):
        return upsampleV(p)
    if (hs, vs) == (2, 2):
        return upsampleH(upsampleV(p))
    # zune's generic sampler: each sample repeated hs * vs times along the row
    rows = np.repeat(p, hs * vs, axis=1)
    return rows.reshape(p.shape[0] * vs, -1)


def blinn(a, b):
    t = a.astype(np.int32) * b.astype(np.int32) + 128
    return ((t + (t >> 8)) >> 8).astype(np.uint8)


def toRGBA(frame, coefs, qtables, colorspace):
    w, h = frame.width, frame.height
    if colorspace == LUMA:
        y = plane(frame, frame.comps[0], coefs[0], qtables[0])[:h, :w].astype(np.uint8)
        out = np.empty((h, w, 4), np.uint8)
        out[..., 0] = out[..., 1] = out[..., 2] = y
        out[..., 3] = 255
        return bytearray(out.tobytes())
    if colorspace == RGB:
        raise ValueError("RGB JPEGs aren't decoded (zune-jpeg: no RGB to RGBA conversion)")
    padded = [upsample(frame, c, plane(frame, c, coefs[i], qtables[i]))[:h]
              for i, c in enumerate(frame.comps)]
    if colorspace == CMYK:
        # packed RGB from the start of each RGBA row: one pixel per 3 bytes, as many as fit
        # the row or the padded plane width, the rest of the row 0
        n = min(w * 4 // 3, padded[0].shape[1])
        out = np.zeros((h, w * 4), np.uint8)
        k = padded[3][:, :n].astype(np.uint8)
        rgb = np.stack([blinn(padded[i][:, :n].astype(np.uint8), k) for i in range(3)], axis=2)
        out[:, :n * 3] = rgb.reshape(h, n * 3)
        return bytearray(out.tobytes())
    planes = [p[:, :w] for p in padded]
    out = np.empty((h, w, 4), np.uint8)
    yy, cb, cr = planes[0], planes[1] - 128, planes[2] - 128
    y0 = yy * 16384 + 8191
    out[..., 0] = np.clip((y0 + cr * 22970) >> 14, 0, 255)
    out[..., 1] = np.clip((y0 + cr * -11700 + cb * -5638) >> 14, 0, 255)
    out[..., 2] = np.clip((y0 + cb * 29032) >> 14, 0, 255)
    out[..., 3] = 255
    if colorspace == YCCK:
        # zune-jpeg walks each RGBA row in chunks of width * 3 bytes, so only the first
        # (3 * width) // 4 pixels of a row are inverted and multiplied by K
        flat = out.reshape(-1)
        k = planes[3].astype(np.uint8)
        per = (w * 3) // 4
        if per:
            starts = (np.arange(h) * w * 4)[:, None] + np.arange(per)[None, :] * 4
            for ch in range(3):
                idx = starts + ch
                flat[idx] = blinn(255 - flat[idx], k[:, :per])
    return bytearray(out.tobytes())
