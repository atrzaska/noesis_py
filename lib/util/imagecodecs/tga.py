"""TGA reading as openoesis' "TGA Image" handler does it (fmt_tga.py, tga.rs: noesis.dll
180021530 / 180021930).

Types 1 (colour mapped), 2 (true colour), 3 (grey) and 10 (RLE true colour) with 8, 16, 24
or 32 bits per pixel. Quirks kept from the engine:
- colour maps are only used when the map length is exactly 256, and are read from offset 18
  (ignoring the image ID length); the indices do skip it;
- 16-bit pixels are X1R5G5B5 with the top bit as alpha, but when no pixel has it set the
  whole image is opaque;
- RLE packets always read pixels as B, G, R (and A at 32 bits), whatever the depth;
- bit 5 of the descriptor picks top-down rows, right-to-left is ignored;
- pixels past the end of the data stay 0."""
import struct

import numpy as np


def checkType(data):
    if len(data) < 18:
        return 0
    kind, bits = data[2], data[16]
    if not ((kind in (2, 10) and bits in (16, 24, 32)) or bits == 8 or kind == 3):
        return 0
    width, height = struct.unpack_from("<HH", bytes(data[12:16]))
    return 1 if (bits >> 3) * width * height + 18 <= len(data) or kind > 7 else 0


def decode(data):
    """(width, height, RGBA32 bytearray), or None for headers the engine rejects."""
    d = bytes(data)
    if len(d) < 18:
        return None
    kind, bits = d[2], d[16]
    if kind not in (1, 2, 3, 10) or bits not in (8, 16, 24, 32):
        return None
    width, height = struct.unpack_from("<HH", d, 12)
    topDown = d[17] & 0x20
    bpp = bits >> 3
    total = width * height
    start = 18 + d[0]
    flat = np.zeros((total, 4), np.uint8)
    opaque16 = True
    if start < len(d) and total:
        if kind < 8:
            count = min(total, -(-(len(d) - start) // bpp))
            if struct.unpack_from("<H", d, 5)[0] == 0x100:
                entry = d[7] >> 3
                pad = d + bytes(start + count * bpp + entry * 256 + 8)
                index = np.frombuffer(pad, np.uint8, count, start + (entry << 8)) if bpp == 1 else \
                    np.frombuffer(pad, np.uint8, count * bpp, start + (entry << 8))[::bpp]
                at = 18 + entry * index.astype(np.int64)
                buf = np.frombuffer(pad, np.uint8)
                flat[:count, 0] = buf[at + 2]
                flat[:count, 1] = buf[at + 1]
                flat[:count, 2] = buf[at]
                flat[:count, 3] = 255 if d[7] < 32 else buf[at + 3]
            else:
                px = np.frombuffer(d[start:start + count * bpp].ljust(count * bpp, b"\0"), np.uint8).reshape(count, bpp)
                if bpp == 2:
                    v = px[:, 0].astype(np.uint16) | (px[:, 1].astype(np.uint16) << 8)

                    def expand(c):
                        return ((c << 3) | (c >> 2)).astype(np.uint8)

                    flat[:count, 0] = expand((v >> 10) & 31)
                    flat[:count, 1] = expand((v >> 5) & 31)
                    flat[:count, 2] = expand(v & 31)
                    flat[:count, 3] = np.where(v & 0x8000, 255, 0)
                    opaque16 = not np.any(v & 0x8000)
                else:
                    flat[:count, 2] = px[:, 0]
                    flat[:count, 1] = px[:, 0] if bpp < 2 else px[:, 1]
                    flat[:count, 0] = px[:, 0] if bpp < 3 else px[:, 2]
                    flat[:count, 3] = 255 if bpp < 4 else px[:, 3]
        else:
            # (source offset of each pixel), packet by packet
            sources = []
            n = 0
            pos = start
            end = len(d)
            while pos < end and n < total:
                head = d[pos]
                pos += 1
                if head > 0x7F:
                    count = min(head - 0x7F, total - n)
                    sources.append(np.full(count, pos, np.int64))
                    pos += bpp
                else:
                    count = min(head + 1, total - n)
                    sources.append(pos + bpp * np.arange(count, dtype=np.int64))
                    pos += bpp * count
                n += count
            if sources:
                at = np.concatenate(sources)
                buf = np.frombuffer(d + bytes(8), np.uint8)
                at = np.minimum(at, len(d) + 4)
                flat[:n, 0] = buf[at + 2]
                flat[:n, 1] = buf[at + 1]
                flat[:n, 2] = buf[at]
                flat[:n, 3] = 255 if bpp < 4 else buf[at + 3]
    if bpp == 2 and opaque16:
        flat[:, 3] = 255
    image = flat.reshape(height, width, 4)
    if not topDown:
        image = image[::-1]
    return width, height, bytearray(np.ascontiguousarray(image).tobytes())
