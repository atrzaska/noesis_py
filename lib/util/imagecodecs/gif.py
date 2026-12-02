"""GIF reading as openoesis' "GIF Image" plugin does it (fmt_gif.py, gif_image.rs: gifimage.dll
180001000 / 1800011d0 -> 180003d10; openoesis parses and LZW-decodes with the `gif` crate).

Every frame is a full-screen texture. The index canvas is reset to the transparent index (0
without one) for each frame and the frame drawn into it, so the area outside the frame
rectangle is transparent or colour 0. Transparent pixels take the previous frame's pixel, or,
when the frame's disposal method is 2, the background colour (from the previous frame's
palette) with alpha 0; in the first frame they are their palette colour with alpha 0.
`noAlpha` (-gifnoalpha) makes every alpha 255. Frames that don't fit the logical screen are
skipped. The delay is in centiseconds (0 counts as 10). Interlaced frames are de-interlaced;
a frame whose data ends early is an error (the frames before it are kept)."""
import struct

import numpy as np


def checkType(data):
    return 1 if len(data) >= 7 and bytes(data[:6]) in (b"GIF89a", b"GIF87a") else 0


def subBlocks(d, pos):
    """(the data of the sub-blocks from `pos`, position after the terminator)."""
    parts = []
    n = len(d)
    while pos < n:
        size = d[pos]
        pos += 1
        if size == 0:
            return b"".join(parts), pos
        parts.append(d[pos:pos + size])
        pos += size
    raise ValueError("GIF data ends in a block")


def lzw(data, minSize, count):
    """`count` indices of LZW data (GIF variant: LSB first, codes grow up to 12 bits)."""
    if not 1 <= minSize <= 11:
        raise ValueError("bad LZW code size")
    b = np.frombuffer(data + bytes(4), np.uint8).astype(np.int64)
    win = (b[:-2] | (b[1:-1] << 8) | (b[2:] << 16)).tolist()
    limit = len(data) * 8
    clear = 1 << minSize
    end = clear + 1
    base = [bytes([i]) for i in range(clear)] + [b"", b""]
    table = list(base)
    size = minSize + 1
    mask = (1 << size) - 1
    out = []
    have = 0
    prev = None
    p = 0
    while have < count:
        if p + size > limit:
            break
        code = (win[p >> 3] >> (p & 7)) & mask
        p += size
        if code == clear:
            table = list(base)
            size = minSize + 1
            mask = (1 << size) - 1
            prev = None
            continue
        if code == end:
            break
        if code < len(table):
            entry = table[code]
            if prev is not None and len(table) < 4096:
                table.append(prev + entry[:1])
        elif code == len(table) and prev is not None:
            entry = prev + prev[:1]
            if len(table) < 4096:
                table.append(entry)
        else:
            raise ValueError("invalid LZW code")
        out.append(entry)
        have += len(entry)
        prev = entry
        if len(table) == (1 << size) and size < 12:
            size += 1
            mask = (1 << size) - 1
    pixels = b"".join(out)
    if len(pixels) < count:
        raise ValueError("image truncated")
    return pixels[:count]


def interlacedRows(height):
    return [y for start, step in ((0, 8), (4, 8), (2, 4), (1, 2)) for y in range(start, height, step)]


def decode(data, noAlpha=False):
    """(screen width, screen height, [(RGBA32 bytearray, delay in centiseconds), ...]);
    ValueError when no frame can be read."""
    d = bytes(data)
    if len(d) < 13 or d[:6] not in (b"GIF89a", b"GIF87a"):
        raise ValueError("not a GIF")
    sw, sh, flags, bg = struct.unpack_from("<HHBB", d, 6)
    pos = 13
    globalPal = None
    if flags & 0x80:
        size = 3 << ((flags & 7) + 1)
        globalPal = d[pos:pos + size]
        pos += size
        if bg >= len(globalPal) // 3:
            bg = 0
    frames = []
    bgRGB = (0, 0, 0)
    control = None
    n = len(d)
    try:
        while pos < n:
            block = d[pos]
            pos += 1
            if block == 0x3B:
                break
            if block == 0x21:
                if pos >= n:
                    break
                label = d[pos]
                body, pos = subBlocks(d, pos + 1)
                if label == 0xF9:
                    if len(body) != 4:
                        raise ValueError("control extension has wrong length")
                    control = (((body[0] >> 2) & 7), struct.unpack_from("<H", body, 1)[0],
                               body[3] if body[0] & 1 else None)
                continue
            if block != 0x2C:
                raise ValueError("unknown GIF block")
            fx, fy, fw, fh, fflags = struct.unpack_from("<HHHHB", d, pos)
            pos += 9
            pal = globalPal
            if fflags & 0x80:
                size = 3 << ((fflags & 7) + 1)
                pal = d[pos:pos + size]
                pos += size
            minSize = d[pos]
            body, pos = subBlocks(d, pos + 1)
            dispose, delay, trans = control if control is not None else (0, 0, None)
            control = None
            indices = lzw(body, minSize, fw * fh) if fw * fh else b""
            if fx + fw > sw or fy + fh > sh:
                continue
            frames.append(compose(sw, sh, fx, fy, fw, fh, fflags & 0x40, indices, pal, trans, dispose,
                                  frames[-1][0] if frames else None, bgRGB, noAlpha))
            palette = np.frombuffer((pal or b"").ljust(768, b"\0")[:768], np.uint8).reshape(256, 3)
            bgRGB = tuple(int(v) for v in palette[bg]) if bg < 256 else (0, 0, 0)
            frames[-1] = (frames[-1][0], delay if delay >= 1 else 10)
    except (ValueError, struct.error, IndexError):
        if not frames:
            raise ValueError("bad GIF")
    return sw, sh, [(bytearray(rgba.tobytes()), delay) for rgba, delay in frames]


def compose(sw, sh, fx, fy, fw, fh, interlaced, indices, pal, trans, dispose, prev, bgRGB, noAlpha):
    canvas = np.full((sh, sw), trans if trans is not None else 0, np.uint8)
    if fw and fh:
        rows = np.frombuffer(indices, np.uint8).reshape(fh, fw)
        if interlaced:
            order = interlacedRows(fh)
            deinterlaced = np.empty_like(rows)
            deinterlaced[order] = rows
            rows = deinterlaced
        canvas[fy:fy + fh, fx:fx + fw] = rows
    palette = np.frombuffer((pal or b"").ljust(768, b"\0")[:768], np.uint8).reshape(256, 3)
    rgba = np.empty((sh, sw, 4), np.uint8)
    rgba[..., :3] = palette[canvas]
    rgba[..., 3] = 255
    if trans is not None:
        transparent = canvas == trans
        if prev is None:
            rgba[transparent, 3] = 0
        elif dispose == 2:
            rgba[transparent] = (bgRGB[0], bgRGB[1], bgRGB[2], 0)
        else:
            rgba[transparent] = prev[transparent]
    if noAlpha:
        rgba[..., 3] = 255
    return rgba, 0
