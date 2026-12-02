"""BMP reading as openoesis' "BMP Image" handler does it (fmt_bmp.py, bmp.rs: noesis.dll
13780 / 1800142d0), quirks included:

- type check: more than 0x38 bytes, "BM", 1 plane, a non-zero pixel offset, and 1/16/24/32
  bits uncompressed, 8 bits uncompressed or RLE8, or 4 bits uncompressed or RLE4;
- the colour table is always read from offset 0x36 (a 40-byte BITMAPINFOHEADER is assumed),
  rows are bottom-up (a negative height is rejected), alpha is always 255;
- 32/24-bit are B G R (X); 16-bit is X1R5G5B5 scaled by 255/31 in 32-bit floats; 1-bit rows
  are max(1, width / 8) bytes rounded up to 4; 4-bit rows advance by the bytes of the whole
  pixel pairs read, then to the next multiple of 8 from the start of the pixel data; 8-bit
  rows are width rounded up to 4. RLE8 and RLE4 fill the image with colour 0 first, then
  decode with end-of-line, end-of-bitmap and delta escapes;
- bytes past the end of the file read as 0."""
import struct

import numpy as np


def checkType(data):
    if len(data) <= 0x38 or bytes(data[:2]) != b"BM":
        return 0
    offset, = struct.unpack_from("<I", data, 10)
    planes, bits, compression = struct.unpack_from("<HHI", data, 0x1A)
    if planes != 1 or offset == 0:
        return 0
    if bits in (32, 24, 16, 1):
        return 1 if compression == 0 else 0
    if bits == 8:
        return 1 if compression in (0, 1) else 0
    if bits == 4:
        return 1 if compression in (0, 2) else 0
    return 0


def align(x, n):
    return -(-x // n) * n


def decode(data):
    """(width, height, RGBA32 bytearray) of a BMP the type check accepted, or None for sizes
    the engine can't hold."""
    d = bytes(data)
    if len(d) < 0x36:
        d = d.ljust(0x36, b"\0")
    w, h = struct.unpack_from("<ii", d, 0x12)
    if w < 0 or h < 0 or w * h > (1 << 28):
        return None
    base = struct.unpack_from("<I", d, 10)[0]
    bits = struct.unpack_from("<H", d, 0x1C)[0]
    compression = struct.unpack_from("<I", d, 0x1E)[0]
    table = np.frombuffer(d[0x36:0x36 + 1024].ljust(1024, b"\0"), np.uint8).reshape(256, 4)
    palette = np.empty((256, 4), np.uint8)
    palette[:, 0], palette[:, 1], palette[:, 2], palette[:, 3] = table[:, 2], table[:, 1], table[:, 0], 255

    def pixels(size):
        """The `size` bytes from the pixel offset on, zero padded."""
        return np.frombuffer(d[base:base + size].ljust(size, b"\0"), np.uint8)

    out = None
    if bits in (24, 32):
        b = bits >> 3
        stride = align(w * b, 4)
        px = pixels(stride * h).reshape(h, stride)[:, :w * b].reshape(h, w, b)
        out = np.empty((h, w, 4), np.uint8)
        out[..., 0], out[..., 1], out[..., 2], out[..., 3] = px[..., 2], px[..., 1], px[..., 0], 255
    elif bits == 16:
        stride = align(w * 2, 4)
        v = pixels(stride * h).reshape(h, stride)[:, :w * 2].copy().view("<u2").astype(np.int64)
        scale = np.float32(8.225807)

        def c(x):
            return np.minimum(x.astype(np.float32) * scale, np.float32(255.0)).astype(np.int64).astype(np.uint8)

        out = np.empty((h, w, 4), np.uint8)
        out[..., 0], out[..., 1], out[..., 2] = c((v >> 10) & 31), c((v >> 5) & 31), c(v & 31)
        out[..., 3] = 255
    elif bits == 1:
        stride = align(max(1, w // 8), 4)
        need = stride * (h - 1) + (w - 1) // 8 + 1 if w and h else 0
        px = pixels(max(need, stride * h))
        x = np.arange(w)
        idx = np.arange(h)[:, None] * stride + x[None, :] // 8
        out = palette[(px[idx] >> (7 - (x & 7))) & 1]
    elif bits == 4 and compression == 2:
        out = palette[rle(d, base, w, h, True)]
    elif bits == 4:
        stride = align(w // 2, 8)
        x = np.arange(w)
        idx = np.arange(h)[:, None] * stride + x[None, :] // 2
        px = pixels(int(idx.max()) + 1 if w and h else 0)
        v = np.where((x & 1) == 0, px[idx] >> 4, px[idx] & 15)
        out = palette[v]
    elif bits == 8 and compression == 1:
        out = palette[rle(d, base, w, h, False)]
    elif bits == 8:
        stride = align(w, 4)
        out = palette[pixels(stride * h).reshape(h, stride)[:, :w]]
    else:
        return None
    return w, h, bytearray(np.ascontiguousarray(out[::-1]).tobytes())


def rle(d, base, w, h, four):
    """Palette indices (bottom row first) of BI_RLE8 / BI_RLE4 data, prefilled with 0."""
    idx = np.zeros((h, w), np.uint8)
    n = len(d)
    s = base
    x = y = 0

    def put(values):
        """Write as many of `values` as fit the row from x on (put() stops at the row end)."""
        nonlocal x
        if y < h and x < w:
            count = min(len(values), w - x)
            idx[y, x:x + count] = values[:count]
            x += count

    while y < h:
        if s + 1 >= n:
            break
        count, value = d[s], d[s + 1]
        s += 2
        if count:
            if four:
                put(np.array([value >> 4, value & 15] * ((count + 1) // 2), np.uint8)[:count])
            else:
                put(np.full(count, value, np.uint8))
            continue
        if value == 0:
            x = 0
            y += 1
        elif value == 1:
            break
        elif value == 2:
            x += d[s] if s < n else 0
            y += d[s + 1] if s + 1 < n else 0
            s += 2
        else:
            if four:
                raw = np.frombuffer(d[s:s + (value + 1) // 2].ljust((value + 1) // 2, b"\0"), np.uint8)
                nib = np.empty(raw.size * 2, np.uint8)
                nib[0::2], nib[1::2] = raw >> 4, raw & 15
                put(nib[:value])
                s = align(s - base + value // 2, 2) + base
            else:
                put(np.frombuffer(d[s:s + value].ljust(value, b"\0"), np.uint8))
                s = align(s - base + value, 2) + base
    return idx
