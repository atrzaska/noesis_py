"""Image codecs behind rapi.imageDecodeDXT / imageDecodeRaw / imageDecodeRawPal /
imageApplyPalette / imageEncodeRaw / imageGetTGAFromRGBA32 (ported from openoesis-core's
image.rs, after noesis.dll). Pure numpy, vectorised over blocks/pixels; the engine computes in
32-bit float and truncates into bytes, which is kept (float32 arrays, same operation order).
Output is RGBA32 bytes, row 0 first."""
import sys

import numpy as np

import noesis

F32 = np.float32
TWO_THIRDS = F32(0.66666)  # the engine's DXT weights are not exact thirds
ONE_THIRD = F32(0.33333)

FOURCC_DXT1 = 0x31545844
FOURCC_DXT2 = 0x32545844
FOURCC_DXT3 = 0x33545844
FOURCC_DXT4 = 0x34545844
FOURCC_DXT5 = 0x35545844
FOURCC_DXT1NORMAL = 0x4e315444
FOURCC_ATI1 = 0x31495441
FOURCC_ATI2 = 0x32495441
FOURCC_DX10 = 0x30315844
FOURCC_BC6H = 0x48364342
FOURCC_BC6S = 0x53364342
FOURCC_BC7 = 0x58374342
NOESISTEX_DXT1, NOESISTEX_DXT3, NOESISTEX_DXT5 = 3, 4, 5
DECODEFLAG_PS2SHIFT = 1


def _bytes(data):
    return np.frombuffer(memoryview(data).cast('B'), dtype=np.uint8)


def truncByte(x):
    """(char)(long long)x: truncation towards zero into a byte (float32 array)."""
    return (x.astype(np.int64) & 0xff).astype(np.uint8)


def byteOf(x):
    """(unsigned char)(long long)f as MSVC compiles it: out-of-range and NaN give 0."""
    x = np.asarray(x, dtype=F32)
    ok = np.isfinite(x) & (np.abs(x) < F32(9.2e18))
    return np.where(ok, (np.where(ok, x, 0).astype(np.int64) & 0xff), 0).astype(np.uint8)


def _normalize3(v0, v1, v2):
    """FUN_180071cb0: normalize unless the length is 0."""
    length = np.sqrt(v0 * v0 + v1 * v1 + v2 * v2)
    nz = length != 0
    inv = np.where(nz, F32(1) / np.where(nz, length, F32(1)), F32(1))
    return np.where(nz, v0 * inv, v0), np.where(nz, v1 * inv, v1), np.where(nz, v2 * inv, v2)


def _reconstructNormal(x, y):
    """FUN_1800168e0: [0, 1] x/y as a unit normal with reconstructed z, back in [0, 1], in
    (z, y, x) order like the engine's BGR palette entries."""
    v0 = (x - F32(0.5)) * F32(2)
    v1 = (y - F32(0.5)) * F32(2)
    v2 = np.zeros_like(v0)
    d = v1 * v1 + v0 * v0 + v2 * v2
    d = np.where(F32(0) <= d, np.minimum(d, F32(1)), F32(0))
    v2 = np.sqrt(F32(1) - d)
    v0, v1, v2 = _normalize3(v0, v1, v2)
    return [(v2 + F32(1)) * F32(0.5), (v1 + F32(1)) * F32(0.5), (v0 + F32(1)) * F32(0.5)]


def _colorPalette(color, dxt1, normal):
    """FUN_1800169c0 on (N, 8) colour blocks: (N, 4 entries, 4) floats in (b, g, r, a) order."""
    c0 = color[:, 0].astype(np.uint16) | (color[:, 1].astype(np.uint16) << 8)
    c1 = color[:, 2].astype(np.uint16) | (color[:, 3].astype(np.uint16) << 8)
    n = len(c0)
    p = np.zeros((n, 4, 4), dtype=F32)
    if normal:
        a = _reconstructNormal((c0 >> 8).astype(F32) / F32(255), (c0 & 0xff).astype(F32) / F32(255))
        b = _reconstructNormal((c1 >> 8).astype(F32) / F32(255), (c1 & 0xff).astype(F32) / F32(255))
        for c in range(3):
            p[:, 0, c] = a[c]
            p[:, 1, c] = b[c]
            p[:, 2, c] = a[c] * TWO_THIRDS + b[c] * ONE_THIRD
            p[:, 3, c] = a[c] * ONE_THIRD + b[c] * TWO_THIRDS
        p[:, :, 3] = 1
        return p

    def split(c):
        return [(c & 0x1f).astype(F32) / F32(31), ((c >> 5) & 0x3f).astype(F32) / F32(63),
                (c >> 11).astype(F32) / F32(31)]

    a, b = split(c0), split(c1)
    three = (c0 <= c1) if dxt1 else np.zeros(n, dtype=bool)
    for c in range(3):
        p[:, 0, c] = a[c]
        p[:, 1, c] = b[c]
        p[:, 2, c] = np.where(three, b[c] * F32(0.5) + a[c] * F32(0.5), b[c] * ONE_THIRD + a[c] * TWO_THIRDS)
        p[:, 3, c] = np.where(three, F32(0), b[c] * TWO_THIRDS + a[c] * ONE_THIRD)
    p[:, 0:3, 3] = 1
    p[:, 3, 3] = np.where(three, F32(0), F32(1))
    return p


def _bc4Values(b, signed):
    """FUN_180016d70 / FUN_180017050 on (N, 8) BC4 blocks: (N, 16) floats in [0, 1]."""
    if signed:
        e0, e1 = b[:, 0].view(np.int8), b[:, 1].view(np.int8)
        x0, x1 = e0.astype(F32) / F32(127), e1.astype(F32) / F32(127)
        less = e1 < e0
    else:
        x0, x1 = b[:, 0].astype(F32) / F32(255), b[:, 1].astype(F32) / F32(255)
        less = b[:, 1] < b[:, 0]
    seven, five = F32(7), F32(5)
    pal8 = [x0, x1, (x0 * F32(6) + x1) / seven, (x1 * F32(2) + x0 * F32(5)) / seven,
            (x1 * F32(3) + x0 * F32(4)) / seven, (x1 * F32(4) + x0 * F32(3)) / seven,
            (x1 * F32(5) + x0 * F32(2)) / seven, (x1 * F32(6) + x0) / seven]
    zero, one = np.zeros_like(x0), np.ones_like(x0)
    pal6 = [x0, x1, (x0 * F32(4) + x1) / five, (x1 * F32(2) + x0 * F32(3)) / five,
            (x1 * F32(3) + x0 * F32(2)) / five, (x1 * F32(4) + x0) / five, zero, one]
    pal = np.stack([np.where(less, p8, p6) for p8, p6 in zip(pal8, pal6)], axis=1)  # (N, 8)
    raw = b[:, 2:8].astype(np.uint64)
    bits = np.zeros(len(b), dtype=np.uint64)
    for k in range(6):
        bits |= raw[:, k] << np.uint64(8 * k)
    idx = ((bits[:, None] >> (np.uint64(3) * np.arange(16, dtype=np.uint64))) & np.uint64(7)).astype(np.intp)
    out = np.take_along_axis(pal, idx, axis=1)
    return (out + F32(1)) * F32(0.5) if signed else out


def _blocks(data, width, height, blockBytes):
    bw, bh = (width + 3) // 4, (height + 3) // 4
    raw = _bytes(data)[:bw * bh * blockBytes]
    return raw.reshape(bw * bh, blockBytes), bw, bh


def _toImage(texels, bw, bh, width, height):
    """(bh * bw, 16, 4) uint8 texels -> RGBA32 bytes of width x height."""
    img = texels.reshape(bh, bw, 4, 4, 4).transpose(0, 2, 1, 3, 4).reshape(bh * 4, bw * 4, 4)
    return bytearray(np.ascontiguousarray(img[:height, :width]).tobytes())


def _defaultImage(width, height, messages):
    """FUN_180017610: the all-0xFF image the engine returns when it can't decode."""
    messages.append("WARNING: Constructing default image because data could not be decoded.\n")
    return bytearray(b"\xff" * (width * height * 4))


def decodeDXT(data, width, height, fmt, normalZ=0.0, ati2Raw=False, signed=False, messages=None):
    """Noesis_ConvertDXTEx (FUN_180019a30): a BCn image to RGBA32. `fmt` is a FOURCC (DXT1-5,
    DT1N, ATI1/ATI2, BC6H/BC6S/BC7: rapi/bc67.py) or a NOESISTEX_DXT* value. Unsupported formats
    and short data give an all-0xFF image and a warning, like the engine. `messages` collects
    the engine's warnings."""
    if messages is None:
        messages = []
    if width % 4 or height % 4:
        messages.append("WARNING: Invalid dimensions on DDS! (%dx%d)\nDXT-compressed files must be divisible by 4."
                        % (width, height))
    bw, bh = (width + 3) // 4, (height + 3) // 4
    w4h4 = bw * bh * 16
    size = len(memoryview(data).cast('B'))
    if fmt in (FOURCC_ATI1, FOURCC_ATI2):
        two = fmt == FOURCC_ATI2
        if size < (w4h4 if two else w4h4 // 2):
            messages.append("WARNING: Not enough data for image in Image_DDS_ConvertDXTN!\n" if two
                            else "WARNING: Not enough data for image in Image_DDS_ConvertATI1!\n")
            return _defaultImage(width, height, messages)
        blocks, bw, bh = _blocks(data, width, height, 16 if two else 8)
        r = _bc4Values(blocks[:, :8], signed)
        texels = np.empty(r.shape + (4,), dtype=np.uint8)
        texels[..., 3] = 255
        if not two:
            v = truncByte(np.minimum(r * F32(255), F32(255)))
            texels[..., 0] = texels[..., 1] = texels[..., 2] = v
        else:
            g = _bc4Values(blocks[:, 8:], signed)
            if ati2Raw:
                texels[..., 0] = truncByte(np.minimum(r * F32(255), F32(255)))
                texels[..., 1] = truncByte(np.minimum(g * F32(255), F32(255)))
                texels[..., 2] = 0
            else:
                v0 = (r - F32(0.5)) * F32(2)
                v1 = (g - F32(0.5)) * F32(2)
                v2 = np.zeros_like(v0)
                if F32(normalZ) == 0:
                    d = v1 * v1 + v0 * v0 + v2 * v2
                    v2 = np.sqrt(F32(1) - np.minimum(np.maximum(d, F32(0)), F32(1)))
                else:
                    v2 = np.full_like(v0, F32(normalZ))
                v0, v1, v2 = _normalize3(v0, v1, v2)
                for c, v in enumerate((v0, v1, v2)):
                    texels[..., c] = truncByte(np.minimum((v + F32(1)) * F32(0.5) * F32(255), F32(255)))
        return _toImage(texels, bw, bh, width, height)
    if fmt in (FOURCC_BC6H, FOURCC_BC6S, FOURCC_BC7):
        if size < w4h4:
            messages.append("WARNING: Insufficient data provided to decode DX10.\n")
            return _defaultImage(width, height, messages)
        from rapi import bc67

        blocks, bw, bh = _blocks(data, width, height, 16)
        if fmt == FOURCC_BC7:
            # DirectXTex returns c / 255 per channel; * 255 truncates back to c exactly
            texels = bc67.decodeBC7(blocks)
        else:
            # FUN_180018c70: each float channel as (char)clamp(v * 255, 0, 255)
            x = bc67.decodeBC6H(blocks, fmt == FOURCC_BC6S) * F32(255)
            texels = truncByte(np.where(~(x <= F32(255)), F32(255), np.where(x < F32(0), F32(0), x)))
        return _toImage(texels, bw, bh, width, height)
    fmt = {NOESISTEX_DXT1: FOURCC_DXT1, NOESISTEX_DXT3: FOURCC_DXT3, NOESISTEX_DXT5: FOURCC_DXT5}.get(fmt, fmt)
    small = fmt in (FOURCC_DXT1, FOURCC_DXT1NORMAL)
    if size < (w4h4 // 2 if small else w4h4):
        messages.append("WARNING: Not enough data for image in Image_DDS_ConvertDXT!\n")
        return _defaultImage(width, height, messages)
    if fmt not in (FOURCC_DXT1, FOURCC_DXT2, FOURCC_DXT3, FOURCC_DXT4, FOURCC_DXT5, FOURCC_DXT1NORMAL):
        messages.append("Unsupported DDS format: %d.\n" % (fmt - (1 << 32) if fmt & 0x80000000 else fmt))
        return _defaultImage(width, height, messages)
    normal = fmt == FOURCC_DXT1NORMAL
    if normal:
        fmt = FOURCC_DXT1
    dxt1 = fmt == FOURCC_DXT1
    blocks, bw, bh = _blocks(data, width, height, 8 if dxt1 else 16)
    color = blocks if dxt1 else blocks[:, 8:]
    pal = _colorPalette(color, dxt1, normal)
    bits = (color[:, 4].astype(np.uint32) | color[:, 5].astype(np.uint32) << 8 | color[:, 6].astype(np.uint32) << 16
            | color[:, 7].astype(np.uint32) << 24)
    idx = ((bits[:, None] >> (np.uint32(2) * np.arange(16, dtype=np.uint32))) & np.uint32(3)).astype(np.intp)
    p = np.take_along_axis(pal, idx[..., None].repeat(4, axis=2), axis=1)  # (N, 16, 4) b g r a
    texels = np.empty(p.shape, dtype=np.uint8)
    scale = None
    if fmt in (FOURCC_DXT2, FOURCC_DXT3):
        nib = blocks[:, :8]
        a = np.empty((len(blocks), 16), dtype=np.uint8)
        a[:, 0::2] = nib & 0xf
        a[:, 1::2] = nib >> 4
        alpha = a.astype(F32) / F32(15)
        premultiplied = fmt == FOURCC_DXT2
    elif fmt in (FOURCC_DXT4, FOURCC_DXT5):
        alpha = _bc4Values(blocks[:, :8], False)
        premultiplied = fmt == FOURCC_DXT4
    else:
        alpha = None
    if alpha is not None:
        if premultiplied:
            pos = F32(0) < alpha
            scale = np.where(pos, F32(1) / np.where(pos, alpha, F32(1)), F32(1))
        texels[..., 3] = truncByte(np.minimum(alpha, F32(1)) * F32(255))
    elif normal:
        texels[..., 3] = 255
    else:
        texels[..., 3] = truncByte(np.minimum(p[..., 3], F32(1)) * F32(255))
    for out, c in ((2, 0), (1, 1), (0, 2)):
        v = p[..., c] if scale is None else scale * p[..., c]
        texels[..., out] = truncByte(np.minimum(v, F32(1)) * F32(255))
    return _toImage(texels, bw, bh, width, height)


# --- format strings ---

FORMAT_CHANNELS = "rgbapm#"
INT, HALF, FLOAT, ZERO, ONE = range(5)


def _atoi(s):
    i, n = 0, len(s)
    while i < n and s[i] in " \t\n\v\f\r":
        i += 1
    neg = False
    if i < n and s[i] in "+-":
        neg = s[i] == "-"
        i += 1
    v = 0
    while i < n and s[i].isdigit() and s[i].isascii():
        v = min(v * 10 + ord(s[i]) - 48, 2 ** 31)
        i += 1
    return -v if neg else v


def parseChannels(fmt, typed=True):
    """The engine's raw format string: [(channel index into "rgbapm#", bits, kind)]. Every
    channel letter is followed by its bit count, or (typed) by #f16 / #f32 / #c00 / #c11."""
    s = fmt.lower()
    letters = FORMAT_CHANNELS if typed else FORMAT_CHANNELS[:6]
    out = []
    i = 0
    while i < len(s):
        channel = letters.find(s[i]) if s[i] else -1
        if channel >= 0:
            if typed and s[i + 1:i + 2] == "#":
                entry = {"f16": (16, HALF), "f32": (32, FLOAT), "c00": (0, ZERO), "c11": (0, ONE)}.get(s[i + 2:i + 5])
                if entry is not None:
                    out.append((channel, entry[0], entry[1]))
                i += 5
                continue
            out.append((channel, _atoi(s[i + 1:]), INT))
        i += 1
    return out


def _readBitsAt(data, starts, bits):
    """LSB-first `bits`-bit values (bits <= 32) at bit offsets `starts` of a padded byte
    array."""
    byte = starts >> 3
    shift = (starts & 7).astype(np.uint64)
    v = np.zeros(len(starts), dtype=np.uint64)
    for k in range(5):
        v |= data[byte + k].astype(np.uint64) << np.uint64(8 * k)
    return (v >> shift) & np.uint64((1 << bits) - 1)


def _channelValue(kind, bits, v):
    """A read channel value as the engine's float (v: uint64 array)."""
    if kind == HALF:
        f = v.astype(np.uint16).view(np.float16).astype(F32)
    elif kind == FLOAT:
        f = v.astype(np.uint32).view(F32)
    else:
        return v.astype(np.uint32).view(np.int32).astype(F32) / F32(np.int32((1 << (bits & 31)) - 1))
    return np.where(f <= F32(1), np.where(f < F32(0), F32(0), f), F32(1))


def decodeRaw(data, width, height, fmt):
    """Noesis_ImageDecodeRaw (engine 18002c0a0): raw pixels described by a channel format
    string -> RGBA32. The pixels are one LSB-first bit stream: the first channel takes the
    lowest bits and pixels are not padded to byte boundaries. Integer channels become
    v / (2^bits - 1), #f16/#f32 are clamped to 0..1 (NaN gives 1), #c00/#c11 set 0/1 without
    reading; p, m and # read and discard. Missing colour channels are 0, missing alpha 1. A read
    past the end gives 0 and leaves the position. None if a channel size is outside 0..32."""
    channels = parseChannels(fmt, True)
    if any(b < 0 or b > 32 for _, b, _ in channels):
        return None
    src = _bytes(data)
    n = width * height
    totalBits = len(src) * 8
    pixelBits = sum(b for _, b, _ in channels if b >= 1)
    full = n if pixelBits == 0 else min(n, totalBits // pixelBits)
    rgba = np.zeros((n, 4), dtype=F32)
    rgba[:, 3] = 1
    if full:
        padded = np.concatenate([src, np.zeros(8, dtype=np.uint8)])
        base = np.arange(full, dtype=np.int64) * pixelBits
        offset = 0
        for channel, bits, kind in channels:
            if bits < 1:
                if channel < 4 and kind in (ZERO, ONE):
                    rgba[:full, channel] = 0 if kind == ZERO else 1
                continue
            if channel < 4:
                rgba[:full, channel] = _channelValue(kind, bits, _readBitsAt(padded, base + offset, bits))
            offset += bits
    if full < n:
        # the stream runs out: reads fail (0) without advancing, so simulate the rest until a
        # pixel no longer moves the position, then repeat that pixel
        pos = full * pixelBits
        i = full
        while i < n:
            start = pos
            px = np.array([0, 0, 0, 1], dtype=F32)
            for channel, bits, kind in channels:
                if bits < 1:
                    if channel < 4 and kind in (ZERO, ONE):
                        px[channel] = 0 if kind == ZERO else 1
                    continue
                if pos + bits <= totalBits:
                    v = 0
                    for k in range(bits):
                        p = pos + k
                        v |= ((int(src[p >> 3]) >> (p & 7)) & 1) << k
                    pos += bits
                else:
                    v = 0
                if channel < 4:
                    px[channel] = _channelValue(kind, bits, np.array([v], dtype=np.uint64))[0]
            rgba[i] = px
            i += 1
            if pos == start:
                rgba[i:] = px
                break
    return bytearray(byteOf(rgba * F32(255)).tobytes())


def _bitReader(src, pos, bits):
    if pos + bits > len(src) * 8:
        return None
    v = 0
    for k in range(bits):
        p = pos + k
        v |= ((src[p >> 3] >> (p & 7)) & 1) << k
    return v


def decodeRawPal(pixels, palette, width, height, bpp, fmt, flags):
    """rapi.imageDecodeRawPal: `bpp`-bit palette indices -> RGBA32 through a palette whose
    entries `fmt` describes. Indices outside the palette become transparent black.
    DECODEFLAG_PS2SHIFT swaps palette entries 8-15 and 16-23 of every 32 (PS2 CLUT order)."""
    channels = parseChannels(fmt, False)
    if any(b < 0 or b > 32 for _, b, _ in channels):
        raise RuntimeError("Format string must indicate a value between 0 and 32.")
    pal = bytes(palette)
    colors = []
    pos = 0
    hasBits = any(b > 0 for _, b, _ in channels)
    while True:
        rgba = [0.0, 0.0, 0.0, 1.0]
        done = not hasBits
        for channel, bits, _ in channels:
            if bits <= 0:
                continue
            if pos >> 3 >= len(pal):
                done = True
                break
            v = _bitReader(pal, pos, bits)
            if v is None:
                done = True
                break
            pos += bits
            if channel < 4:
                mx = np.int32(np.int64(1 << (bits & 31)).astype(np.int32) - 1)
                rgba[channel] = F32(np.uint32(v).view(np.int32)) / F32(mx) if mx else F32(np.inf)
        colors.append(byteOf(np.array(rgba, dtype=F32) * F32(255)))
        if done:
            break
    table = np.array(colors, dtype=np.uint8).reshape(-1, 4)
    n = width * height
    src = _bytes(pixels)
    count = min(n, len(src) * 8 // bpp)
    out = np.zeros((n, 4), dtype=np.uint8)
    if count:
        padded = np.concatenate([src, np.zeros(8, dtype=np.uint8)])
        index = _readBitsAt(padded, np.arange(count, dtype=np.int64) * bpp, bpp).astype(np.int64)
        if flags & DECODEFLAG_PS2SHIFT:
            low = index & 0x1f
            index = np.where((low >= 8) & (low <= 15), index + 8, np.where((low >= 16) & (low <= 23), index - 8, index))
            index &= 0xffffffff
        index = np.where(index >= 0x80000000, -1, index)
        ok = (index >= 0) & (index < len(table))
        out[:count][ok] = table[index[ok]]
    return bytearray(out.tobytes())


def applyPalette(rgba, pixels, palette, count, nibbles):
    """rapi.imageApplyPalette: each pixel's closest palette entry (squared RGBA distance,
    first match wins; Noesis_ApplyPaletteRGBA with a 256-entry palette). `nibbles` 0: a byte
    per pixel; 1: two per byte, first in the low nibble; 2: the other way round."""
    pal = np.frombuffer(bytes(palette[:count * 4]), dtype=np.uint8).reshape(count, 4).astype(np.int32)
    src = _bytes(rgba)[:pixels * 4].reshape(pixels, 4).astype(np.int32)
    indices = np.empty(pixels, dtype=np.uint8)
    for at in range(0, pixels, 4096):
        d = ((src[at:at + 4096, None, :] - pal[None, :, :]) ** 2).sum(axis=2)
        indices[at:at + 4096] = d.argmin(axis=1)
    if nibbles == 0:
        return bytearray(indices.tobytes())
    size = max(pixels >> 1, 1)
    out = np.zeros(size, dtype=np.uint8)
    i = np.arange(pixels)
    high = (i & 1) == 0 if nibbles == 2 else (i & 1) != 0
    v = np.where(high, indices << 4, indices & 15).astype(np.uint8)
    keep = (i >> 1) < size
    np.bitwise_or.at(out, (i >> 1)[keep], v[keep])
    return bytearray(out.tobytes())


def _halfTrunc(f):
    """The engine's float -> half conversion (180074790): truncates, flushes small values."""
    bits = int(np.array(f, dtype=F32).view(np.uint32))
    exp = bits & 0x7f800000
    mant = bits & 0x7fffff
    sign = (bits >> 31) << 15
    if exp > 0x477fffff:
        return (0 if mant == 0 or exp != 0x7f800000 else 0x3ff) | sign | 0x7c00
    if exp < 0x38000001:
        shift = ((((0x38000000 - exp) & 0xffffffff) >> 23) + 14) & 31
        return (mant >> shift) & 0xffff | sign
    return (((exp + 0xc8000000) & 0xffffffff) >> 13) & 0xffff | (mant >> 13) | sign


_HALF_OF_BYTE = np.array([_halfTrunc(F32(b) / F32(255)) for b in range(256)], dtype=np.uint64)
_FLOAT_OF_BYTE = (np.arange(256, dtype=F32) / F32(255)).view(np.uint32).astype(np.uint64)


def encodeRaw(rgba, pixels, fmt):
    """Noesis_ImageEncodeRaw: RGBA32 -> packed pixels described by `fmt` (the inverse of
    imageDecodeRaw). Integer channels are bit-shifted from 8 bits, "m" writes the maximum,
    "p" zero; #f16/#f32 write channel/255 as floats, #c00/#c11 a 0x00/0xff byte. None if a
    channel size is outside 0..32."""
    channels = parseChannels(fmt, True)
    if any(b < 0 or b > 32 for _, b, _ in channels):
        return None
    src = _bytes(rgba)[:pixels * 4].reshape(pixels, 4)
    fields = []  # (bits, uint64 values)
    for channel, bits, kind in channels:
        if bits < 1:
            if kind in (ZERO, ONE):
                fields.append((8, np.full(pixels, 0 if kind == ZERO else 0xff, dtype=np.uint64)))
            continue
        byte = src[:, channel] if channel < 4 else None
        if kind in (HALF, FLOAT):
            table = _HALF_OF_BYTE if kind == HALF else _FLOAT_OF_BYTE
            if byte is not None:
                v = table[byte]
            else:
                one = _halfTrunc(1.0) if kind == HALF else 0x3f800000
                v = np.full(pixels, one if channel == 5 else 0, dtype=np.uint64)
        elif channel == 5:
            v = np.full(pixels, (1 << bits) - 1, dtype=np.uint64)
        else:
            b = byte.astype(np.uint64) if byte is not None else np.zeros(pixels, dtype=np.uint64)
            v = b << np.uint64(bits - 8) if bits > 8 else b >> np.uint64(8 - bits)
        fields.append((bits, v & np.uint64((1 << bits) - 1)))
    pixelBits = sum(b for b, _ in fields)
    if pixelBits == 0 or not pixels:
        return bytearray()
    if all(b % 8 == 0 for b, _ in fields):
        cols = []
        for b, v in fields:
            for k in range(b // 8):
                cols.append(((v >> np.uint64(8 * k)) & np.uint64(0xff)).astype(np.uint8))
        return bytearray(np.stack(cols, axis=1).tobytes())
    bitsArray = np.empty((pixels, pixelBits), dtype=np.uint8)
    at = 0
    for b, v in fields:
        bitsArray[:, at:at + b] = ((v[:, None] >> np.arange(b, dtype=np.uint64)) & np.uint64(1)).astype(np.uint8)
        at += b
    return bytearray(np.packbits(bitsArray.reshape(-1), bitorder='little').tobytes())


def flipRGBA32(data, width, height, horizontal, vertical):
    src = _bytes(data)
    if len(src) < width * height * 4:
        return None
    img = src[:width * height * 4].reshape(height, width, 4)
    if horizontal:
        img = img[:, ::-1]
    if vertical:
        img = img[::-1]
    return bytearray(np.ascontiguousarray(img).tobytes())


def ddsFromDXT(data, width, height, mips, fmt, cube=False, dxgi=0):
    """Image_CreateDDSFromDXT: a DDS header for FOURCC (or NOESISTEX_DXT*) block data."""
    import struct
    fourcc = {NOESISTEX_DXT1: FOURCC_DXT1, NOESISTEX_DXT3: FOURCC_DXT3, NOESISTEX_DXT5: FOURCC_DXT5}.get(fmt)
    if fourcc is None:
        if fmt not in (FOURCC_DXT1, FOURCC_DXT2, FOURCC_DXT3, FOURCC_DXT4, FOURCC_DXT5, FOURCC_DX10):
            return None
        fourcc = fmt
    h = [0] * 32
    h[0] = 0x20534444
    h[1] = 0x7c
    h[2] = 0x21007 if mips > 1 else 0x1007
    h[3] = height
    h[4] = width
    h[7] = mips & 0xffffffff
    h[19] = 0x20
    h[20] = 4
    h[21] = fourcc
    h[27] = 0x401008 if mips > 1 else 0x1000
    if cube:
        h[28] |= 0xfe00
    out = bytearray(struct.pack("<32I", *h))
    if fourcc == FOURCC_DX10:
        out += struct.pack("<5I", dxgi, 3, int(cube) << 2, 1, 0)
    out += bytes(memoryview(data).cast('B'))
    return out


def _buffer(data, message="Invalid bytes/array type specified."):
    """The bytes of a buffer-interface argument (RuntimeError `message` otherwise)."""
    if data is None or isinstance(data, str):
        raise RuntimeError(message)
    try:
        return memoryview(data).cast('B')
    except TypeError:
        raise RuntimeError(message)


def tgaFromRGBA32(data, width, height):
    """rapi.imageGetTGAFromRGBA32: an uncompressed 32-bit bottom-up TGA (BGRA)."""
    if width < 1 or height < 1:
        raise RuntimeError("Bad params.")
    src = _buffer(data)
    row = width * 4
    if len(src) < row * height or width > 0xffff or height > 0xffff:
        raise RuntimeError("Error creating TGA from RGBA32.")
    header = bytearray(18)
    header[2] = 2
    header[12:14] = width.to_bytes(2, 'little')
    header[14:16] = height.to_bytes(2, 'little')
    header[16] = 32
    img = np.frombuffer(src[:row * height], dtype=np.uint8).reshape(height, width, 4)
    return header + bytearray(img[::-1, :, [2, 1, 0, 3]].tobytes())
