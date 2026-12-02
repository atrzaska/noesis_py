"""PNG reading as openoesis' "PNG Image" handler does it (fmt_png.py, png_image.rs: noesis.dll
18001efb0 with libpng 1.2.5 underneath; openoesis parses with the `png` crate, checksums
ignored, then converts the samples the way the engine does):

- images with a PLTE chunk go through the palette: 8-bit and 4-bit indices take their alpha
  from tRNS (255 past its end), 1-bit ones are opaque, 2-bit ones come out all zero; with
  setPreviewOption("pngtransindex") (`transIndex` >= 0), 8-bit and 4-bit indices past the end
  of tRNS (or without one) get alpha 0 when they equal it. An RGB image with a (suggested)
  PLTE goes this way too, its red sample as the index (16-bit ones come out zero);
- other images: 16-bit samples keep their high byte, 2/4-bit grey is shifted up without
  scaling (3 of 3 is 0xC0), 1-bit grey is 0 or 255; grey is replicated to R, G and B and alpha
  is the last channel for grey+alpha and RGBA, else 255 (tRNS is ignored).

Interlaced (Adam7) images come out whole. Unfiltering is numpy: rows with only None/Sub/Up
filters one row at a time, images with Average or Paeth rows along anti-diagonals (every
pixel of a diagonal depends only on earlier diagonals), so there is no per-pixel Python."""
import struct
import zlib

import numpy as np

SIGNATURE = b"\x89PNG\r\n\x1a\n"
CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}
DEPTHS = {0: (1, 2, 4, 8, 16), 2: (8, 16), 3: (1, 2, 4, 8), 4: (8, 16), 6: (8, 16)}
ADAM7 = ((0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4), (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2))


def checkType(data):
    """The handler's type check: the 8-byte signature and at least 9 bytes."""
    return 1 if len(data) >= 9 and bytes(data[:8]) == SIGNATURE else 0


def unfilter(raw, height, rowBytes, bpp):
    """(height, rowBytes) uint8 of filtered rows (each led by its filter type byte)."""
    need = height * (rowBytes + 1)
    if len(raw) < need:
        raise ValueError("PNG image data too short")
    data = np.frombuffer(raw, np.uint8, need).reshape(height, rowBytes + 1)
    kinds = data[:, 0]
    rows = data[:, 1:]
    if kinds.max(initial=0) > 4:
        raise ValueError("unknown PNG filter")
    if not np.any(kinds >= 3):
        out = np.empty((height, rowBytes), np.uint8)
        prev = np.zeros(rowBytes, np.uint8)
        for y in range(height):
            kind = kinds[y]
            if kind == 0:
                cur = rows[y]
            elif kind == 1:
                cur = np.cumsum(rows[y].reshape(-1, bpp), axis=0, dtype=np.uint8).reshape(-1)
            else:
                cur = rows[y] + prev
            out[y] = cur
            prev = out[y]
        return out
    return unfilterDiagonals(kinds, rows, height, rowBytes // bpp, bpp)


def predict(kind, a, b, c):
    """The filter predictions for rows of `kind` (a scalar or a column of kinds) from the left,
    upper and upper-left neighbours (int16)."""
    bc, ac = b - c, a - c
    pa, pb, pc = np.abs(bc), np.abs(ac), np.abs(bc + ac)
    paeth = np.where((pa <= pb) & (pa <= pc), a, np.where(pb <= pc, b, c))
    if np.isscalar(kind):
        return (0, a, b, (a + b) >> 1, paeth)[kind]
    return np.where(kind == 1, a, np.where(kind == 2, b, np.where(kind == 3, (a + b) >> 1, np.where(kind == 4, paeth, 0))))


def unfilterDiagonals(kinds, rows, h, n, bpp):
    """Unfilter along anti-diagonals t = y + x (x in pixels of `bpp` bytes): a pixel needs its
    left, upper and upper-left neighbours, which are on diagonals t - 1 and t - 2. Row 0 of
    the skewed arrays is a zero row above the image; cells off the image stay zero. The
    filter most rows use is predicted for the whole diagonal, the rows with other filters
    (when they are few) patched."""
    total = h + n - 1
    ys, xs = np.mgrid[0:h, 0:n]
    diag = ys + xs
    raw = np.zeros((total, h + 1, bpp), np.int16)
    raw[diag, ys + 1] = rows.reshape(h, n, bpp)
    dec = np.zeros((total + 2, h + 1, bpp), np.int16)
    kinds = kinds.astype(np.int16)
    main = int(np.bincount(kinds, minlength=5).argmax())
    others = np.nonzero(kinds != main)[0]
    patch = len(others) <= max(8, h // 8)
    column = kinds[:, None]
    for t in range(total):
        lo, hi = max(0, t - n + 1), min(h - 1, t)
        a = dec[t + 1, lo + 1:hi + 2]
        b = dec[t + 1, lo:hi + 1]
        c = dec[t, lo:hi + 1]
        if patch:
            pred = predict(main, a, b, c)
            if np.isscalar(pred) or pred is a or pred is b:
                pred = np.broadcast_to(pred, a.shape).copy()
            i0, i1 = np.searchsorted(others, lo), np.searchsorted(others, hi + 1)
            if i1 > i0:
                r = others[i0:i1] - lo
                pred[r] = predict(column[others[i0:i1]], a[r], b[r], c[r])
        else:
            pred = predict(column[lo:hi + 1], a, b, c)
        dec[t + 2, lo + 1:hi + 2] = (raw[t, lo + 1:hi + 2] + pred) & 255
    return dec[diag + 2, ys + 1].astype(np.uint8).reshape(h, n * bpp)


def samples(rows, width, channels, depth):
    """(height, width, channels) samples of unfiltered rows: 16-bit ones as their high byte,
    sub-byte ones unpacked (not scaled)."""
    h = rows.shape[0]
    if depth == 16:
        return rows[:, 0::2][:, :width * channels].reshape(h, width, channels)
    if depth == 8:
        return rows[:, :width * channels].reshape(h, width, channels)
    per = 8 // depth
    shifts = np.arange(8 - depth, -1, -depth, dtype=np.uint8)
    vals = (rows[:, :, None] >> shifts) & ((1 << depth) - 1)
    return vals.reshape(h, -1)[:, :width * channels].reshape(h, width, channels)


def decode(data, transIndex=-1):
    """(width, height, RGBA32 bytearray); ValueError for files the reader rejects.
    `transIndex` is the engine's pngtransindex (negative: off)."""
    data = bytes(data)
    if data[:8] != SIGNATURE:
        raise ValueError("not a PNG")
    pos = 8
    header = None
    palette = None
    trns = None
    idat = []
    while pos + 8 <= len(data):
        length, kind = struct.unpack_from(">I4s", data, pos)
        body = data[pos + 8:pos + 8 + length]
        pos += 12 + length
        if kind == b"IHDR":
            header = struct.unpack(">IIBBBBB", body[:13])
        elif kind == b"PLTE":
            palette = body
        elif kind == b"tRNS":
            trns = body
        elif kind == b"IDAT":
            idat.append(body)
        elif kind == b"IEND":
            break
    if header is None or not idat:
        raise ValueError("no PNG image")
    width, height, depth, colorType, compression, filterMethod, interlace = header
    if colorType not in CHANNELS or depth not in DEPTHS[colorType]:
        raise ValueError("invalid PNG colour type / bit depth")
    if width == 0 or height == 0 or compression or filterMethod or interlace > 1:
        raise ValueError("invalid PNG header")
    if colorType == 3 and not palette:
        raise ValueError("PNG palette missing")
    channels = CHANNELS[colorType]
    bits = channels * depth
    bpp = max(1, bits // 8)
    raw = zlib.decompressobj().decompress(b"".join(idat))
    if interlace:
        s = np.zeros((height, width, channels), np.uint8)
        at = 0
        for x0, y0, dx, dy in ADAM7:
            pw, ph = -(-(width - x0) // dx), -(-(height - y0) // dy)
            if pw <= 0 or ph <= 0:
                continue
            rowBytes = (pw * bits + 7) // 8
            size = ph * (rowBytes + 1)
            rows = unfilter(raw[at:at + size], ph, rowBytes, bpp)
            at += size
            s[y0::dy, x0::dx] = samples(rows, pw, channels, depth)
    else:
        rowBytes = (width * bits + 7) // 8
        s = samples(unfilter(raw, height, rowBytes, bpp), width, channels, depth)
    return width, height, bytearray(toRGBA(s, colorType, depth, palette, trns, transIndex).tobytes())


def toRGBA(s, colorType, depth, palette, trns, transIndex):
    h, w, channels = s.shape
    out = np.zeros((h, w, 4), np.uint8)
    if palette:
        if depth not in (8, 4, 1):
            return out  # other depths stay zero
        index = s[..., 0].astype(np.int64)
        pal = np.zeros((256, 3), np.uint8)
        entries = np.frombuffer(palette[:len(palette) // 3 * 3], np.uint8).reshape(-1, 3)[:256]
        pal[:len(entries)] = entries
        out[..., :3] = pal[index]
        alpha = np.full(256, 255, np.uint8)
        if depth != 1:
            if 0 <= transIndex < 256:
                alpha[transIndex] = 0
            if trns:
                t = np.frombuffer(trns[:256], np.uint8)
                alpha[:len(t)] = t
        out[..., 3] = alpha[index]
        return out
    if depth == 1 and channels == 1:
        v = np.where(s[..., 0] != 0, 255, 0).astype(np.uint8)
        out[..., 0] = out[..., 1] = out[..., 2] = v
        out[..., 3] = 255
        return out
    v = s if depth >= 8 else (s << (8 - depth)).astype(np.uint8)
    hasAlpha = colorType in (4, 6)
    if channels - hasAlpha == 1:
        out[..., 0] = out[..., 1] = out[..., 2] = v[..., 0]
    else:
        out[..., :3] = v[..., :3]
    out[..., 3] = v[..., channels - 1] if hasAlpha else 255
    return out
