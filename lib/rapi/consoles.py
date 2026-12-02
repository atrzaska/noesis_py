"""Console character (tile) formats and small image helpers behind rapi.image*: SNES, Mega Drive
VDP, NES, Game Boy and Konami K052109 characters, Atari Jaguar CRY, N64 texture memory and
texel formats, tile arranging/chopping/repeating, the 8x8 text renderer and the Midway T-unit
DMA blitter. Ported from openoesis-core image_tiles/{retro,n64,tiles,text,midway}.rs (which
follow NoesisPython.dll and noesis_misc.dll): the same bytes, with the per-pixel loops turned
into numpy index arrays. Where the original reads past a buffer the read gives 0, writes past
it are dropped, and of two writes to the same pixel the later one wins."""
import numpy as np

from rapi.tiling import scatterLast, copyBytes

U8 = np.uint8
I64 = np.int64
M32 = 0xFFFFFFFF


def wrap32(v):
    """A value (int or int64 array) wrapped to a C int."""
    if isinstance(v, np.ndarray):
        return ((v & M32) ^ 0x80000000) - 0x80000000
    v &= M32
    return v - (1 << 32) if v & 0x80000000 else v


def cdiv(a, b):
    """C integer division (truncating toward zero)."""
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b >= 0) else -q


def byteAt(data, idx):
    """data[idx] for an index array, 0 outside data."""
    idx = np.asarray(idx, dtype=I64)
    ok = (idx >= 0) & (idx < len(data))
    out = np.zeros(idx.shape, dtype=U8)
    out[ok] = data[idx[ok]]
    return out


def u16le(data, idx):
    return byteAt(data, idx).astype(I64) | byteAt(data, np.asarray(idx) + 1).astype(I64) << 8


CRY_RED = np.array([
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
    34, 34, 34, 34, 34, 34, 34, 34, 34, 34, 34, 34, 34, 34, 19, 0,
    68, 68, 68, 68, 68, 68, 68, 68, 68, 68, 68, 68, 64, 43, 21, 0,
    102, 102, 102, 102, 102, 102, 102, 102, 102, 102, 102, 95, 71, 47, 23, 0,
    135, 135, 135, 135, 135, 135, 135, 135, 135, 135, 130, 104, 78, 52, 26, 0,
    169, 169, 169, 169, 169, 169, 169, 169, 169, 170, 141, 113, 85, 56, 28, 0,
    203, 203, 203, 203, 203, 203, 203, 203, 203, 183, 153, 122, 91, 61, 30, 0,
    237, 237, 237, 237, 237, 237, 237, 237, 230, 197, 164, 131, 98, 65, 32, 0,
    255, 255, 255, 255, 255, 255, 255, 255, 247, 214, 181, 148, 115, 82, 49, 17,
    255, 255, 255, 255, 255, 255, 255, 255, 255, 235, 204, 173, 143, 112, 81, 51,
    255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 227, 198, 170, 141, 113, 85,
    255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 249, 223, 197, 171, 145, 119,
    255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 248, 224, 200, 177, 153,
    255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 252, 230, 208, 187,
    255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 240, 221,
    255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255,
], dtype=np.uint8)

CRY_GREEN = np.array([
    0, 17, 34, 51, 68, 85, 102, 119, 136, 153, 170, 187, 204, 221, 238, 255,
    0, 19, 38, 57, 77, 96, 115, 134, 154, 173, 192, 211, 231, 250, 255, 255,
    0, 21, 43, 64, 86, 107, 129, 150, 172, 193, 215, 236, 255, 255, 255, 255,
    0, 23, 47, 71, 95, 119, 142, 166, 190, 214, 238, 255, 255, 255, 255, 255,
    0, 26, 52, 78, 104, 130, 156, 182, 208, 234, 255, 255, 255, 255, 255, 255,
    0, 28, 56, 85, 113, 141, 170, 198, 226, 255, 255, 255, 255, 255, 255, 255,
    0, 30, 61, 91, 122, 153, 183, 214, 244, 255, 255, 255, 255, 255, 255, 255,
    0, 32, 65, 98, 131, 164, 197, 230, 255, 255, 255, 255, 255, 255, 255, 255,
    0, 32, 65, 98, 131, 164, 197, 230, 255, 255, 255, 255, 255, 255, 255, 255,
    0, 30, 61, 91, 122, 153, 183, 214, 244, 255, 255, 255, 255, 255, 255, 255,
    0, 28, 56, 85, 113, 141, 170, 198, 226, 255, 255, 255, 255, 255, 255, 255,
    0, 26, 52, 78, 104, 130, 156, 182, 208, 234, 255, 255, 255, 255, 255, 255,
    0, 23, 47, 71, 95, 119, 142, 166, 190, 214, 238, 255, 255, 255, 255, 255,
    0, 21, 43, 64, 86, 107, 129, 150, 172, 193, 215, 236, 255, 255, 255, 255,
    0, 19, 38, 57, 77, 96, 115, 134, 154, 173, 192, 211, 231, 250, 255, 255,
    0, 17, 34, 51, 68, 85, 102, 119, 136, 153, 170, 187, 204, 221, 238, 255,
], dtype=np.uint8)

CRY_BLUE = np.array([
    255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255,
    255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 240, 221,
    255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 252, 230, 208, 187,
    255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 248, 224, 200, 177, 153,
    255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 249, 223, 197, 171, 145, 119,
    255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 227, 198, 170, 141, 113, 85,
    255, 255, 255, 255, 255, 255, 255, 255, 255, 235, 204, 173, 143, 112, 81, 51,
    255, 255, 255, 255, 255, 255, 255, 255, 247, 214, 181, 148, 115, 82, 49, 17,
    237, 237, 237, 237, 237, 237, 237, 237, 230, 197, 164, 131, 98, 65, 32, 0,
    203, 203, 203, 203, 203, 203, 203, 203, 203, 183, 153, 122, 91, 61, 30, 0,
    169, 169, 169, 169, 169, 169, 169, 169, 169, 170, 141, 113, 85, 56, 28, 0,
    135, 135, 135, 135, 135, 135, 135, 135, 135, 135, 130, 104, 78, 52, 26, 0,
    102, 102, 102, 102, 102, 102, 102, 102, 102, 102, 102, 95, 71, 47, 23, 0,
    68, 68, 68, 68, 68, 68, 68, 68, 68, 68, 68, 68, 64, 43, 21, 0,
    34, 34, 34, 34, 34, 34, 34, 34, 34, 34, 34, 34, 34, 34, 19, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
], dtype=np.uint8)

VDP_RAMPS = np.array([
    0, 52, 87, 116, 144, 172, 206, 255, 0, 36, 73, 109, 146, 182, 219, 255,
    0, 32, 64, 96, 128, 160, 192, 255, 0, 36, 72, 108, 144, 180, 216, 255,
    0, 34, 68, 102, 136, 170, 204, 238, 0, 49, 87, 119, 146, 174, 206, 255,
    0, 48, 86, 119, 146, 173, 206, 255, 0, 32, 64, 96, 128, 160, 192, 255,
], dtype=np.uint8)

JAGUAR_WIDTHS = [
    0x800, 0x1000, 0x1400, 0x1800, 0x1a00, 0x1c00, 0x1e00, 0x2000, 0x2200, 0x2400, 0x2600, 0x2800,
    0x2a00, 0x2c00, 0x2e00, 0x3000, 0x3200, 0x3400, 0x3600, 0x3800, 0x3a00, 0x3c00, 0x3e00, 0x4000,
    0x4200, 0x4400, 0x4600, 0x4800, 0x4a00, 0x4c00, 0x4e00, 0x5000, 0x5200, 0x5400, 0x5600, 0x5800,
    0x5a00, 0x5c00, 0x5e00,
]

FONT8X8 = np.array([
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x18, 0x3c, 0x3c, 0x18, 0x18, 0x00, 0x18, 0x00,
    0x36, 0x36, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x36, 0x36, 0x7f, 0x36, 0x7f, 0x36, 0x36, 0x00,
    0x0c, 0x3e, 0x03, 0x1e, 0x30, 0x1f, 0x0c, 0x00, 0x00, 0x63, 0x33, 0x18, 0x0c, 0x66, 0x63, 0x00,
    0x1c, 0x36, 0x1c, 0x6e, 0x3b, 0x33, 0x6e, 0x00, 0x06, 0x06, 0x03, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x18, 0x0c, 0x06, 0x06, 0x06, 0x0c, 0x18, 0x00, 0x06, 0x0c, 0x18, 0x18, 0x18, 0x0c, 0x06, 0x00,
    0x00, 0x66, 0x3c, 0xff, 0x3c, 0x66, 0x00, 0x00, 0x00, 0x0c, 0x0c, 0x3f, 0x0c, 0x0c, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x0c, 0x0c, 0x06, 0x00, 0x00, 0x00, 0x3f, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x0c, 0x0c, 0x00, 0x60, 0x30, 0x18, 0x0c, 0x06, 0x03, 0x01, 0x00,
    0x3e, 0x63, 0x73, 0x7b, 0x6f, 0x67, 0x3e, 0x00, 0x0c, 0x0e, 0x0c, 0x0c, 0x0c, 0x0c, 0x3f, 0x00,
    0x1e, 0x33, 0x30, 0x1c, 0x06, 0x33, 0x3f, 0x00, 0x1e, 0x33, 0x30, 0x1c, 0x30, 0x33, 0x1e, 0x00,
    0x38, 0x3c, 0x36, 0x33, 0x7f, 0x30, 0x78, 0x00, 0x3f, 0x03, 0x1f, 0x30, 0x30, 0x33, 0x1e, 0x00,
    0x1c, 0x06, 0x03, 0x1f, 0x33, 0x33, 0x1e, 0x00, 0x3f, 0x33, 0x30, 0x18, 0x0c, 0x0c, 0x0c, 0x00,
    0x1e, 0x33, 0x33, 0x1e, 0x33, 0x33, 0x1e, 0x00, 0x1e, 0x33, 0x33, 0x3e, 0x30, 0x18, 0x0e, 0x00,
    0x00, 0x0c, 0x0c, 0x00, 0x00, 0x0c, 0x0c, 0x00, 0x00, 0x0c, 0x0c, 0x00, 0x00, 0x0c, 0x0c, 0x06,
    0x18, 0x0c, 0x06, 0x03, 0x06, 0x0c, 0x18, 0x00, 0x00, 0x00, 0x3f, 0x00, 0x00, 0x3f, 0x00, 0x00,
    0x06, 0x0c, 0x18, 0x30, 0x18, 0x0c, 0x06, 0x00, 0x1e, 0x33, 0x30, 0x18, 0x0c, 0x00, 0x0c, 0x00,
    0x3e, 0x63, 0x7b, 0x7b, 0x7b, 0x03, 0x1e, 0x00, 0x0c, 0x1e, 0x33, 0x33, 0x3f, 0x33, 0x33, 0x00,
    0x3f, 0x66, 0x66, 0x3e, 0x66, 0x66, 0x3f, 0x00, 0x3c, 0x66, 0x03, 0x03, 0x03, 0x66, 0x3c, 0x00,
    0x1f, 0x36, 0x66, 0x66, 0x66, 0x36, 0x1f, 0x00, 0x7f, 0x46, 0x16, 0x1e, 0x16, 0x46, 0x7f, 0x00,
    0x7f, 0x46, 0x16, 0x1e, 0x16, 0x06, 0x0f, 0x00, 0x3c, 0x66, 0x03, 0x03, 0x73, 0x66, 0x7c, 0x00,
    0x33, 0x33, 0x33, 0x3f, 0x33, 0x33, 0x33, 0x00, 0x1e, 0x0c, 0x0c, 0x0c, 0x0c, 0x0c, 0x1e, 0x00,
    0x78, 0x30, 0x30, 0x30, 0x33, 0x33, 0x1e, 0x00, 0x67, 0x66, 0x36, 0x1e, 0x36, 0x66, 0x67, 0x00,
    0x0f, 0x06, 0x06, 0x06, 0x46, 0x66, 0x7f, 0x00, 0x63, 0x77, 0x7f, 0x7f, 0x6b, 0x63, 0x63, 0x00,
    0x63, 0x67, 0x6f, 0x7b, 0x73, 0x63, 0x63, 0x00, 0x1c, 0x36, 0x63, 0x63, 0x63, 0x36, 0x1c, 0x00,
    0x3f, 0x66, 0x66, 0x3e, 0x06, 0x06, 0x0f, 0x00, 0x1e, 0x33, 0x33, 0x33, 0x3b, 0x1e, 0x38, 0x00,
    0x3f, 0x66, 0x66, 0x3e, 0x36, 0x66, 0x67, 0x00, 0x1e, 0x33, 0x07, 0x0e, 0x38, 0x33, 0x1e, 0x00,
    0x3f, 0x2d, 0x0c, 0x0c, 0x0c, 0x0c, 0x1e, 0x00, 0x33, 0x33, 0x33, 0x33, 0x33, 0x33, 0x3f, 0x00,
    0x33, 0x33, 0x33, 0x33, 0x33, 0x1e, 0x0c, 0x00, 0x63, 0x63, 0x63, 0x6b, 0x7f, 0x77, 0x63, 0x00,
    0x63, 0x63, 0x36, 0x1c, 0x1c, 0x36, 0x63, 0x00, 0x33, 0x33, 0x33, 0x1e, 0x0c, 0x0c, 0x1e, 0x00,
    0x7f, 0x63, 0x31, 0x18, 0x4c, 0x66, 0x7f, 0x00, 0x1e, 0x06, 0x06, 0x06, 0x06, 0x06, 0x1e, 0x00,
    0x03, 0x06, 0x0c, 0x18, 0x30, 0x60, 0x40, 0x00, 0x1e, 0x18, 0x18, 0x18, 0x18, 0x18, 0x1e, 0x00,
    0x08, 0x1c, 0x36, 0x63, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0xff,
    0x0c, 0x0c, 0x18, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x1e, 0x30, 0x3e, 0x33, 0x6e, 0x00,
    0x07, 0x06, 0x06, 0x3e, 0x66, 0x66, 0x3b, 0x00, 0x00, 0x00, 0x1e, 0x33, 0x03, 0x33, 0x1e, 0x00,
    0x38, 0x30, 0x30, 0x3e, 0x33, 0x33, 0x6e, 0x00, 0x00, 0x00, 0x1e, 0x33, 0x3f, 0x03, 0x1e, 0x00,
    0x1c, 0x36, 0x06, 0x0f, 0x06, 0x06, 0x0f, 0x00, 0x00, 0x00, 0x6e, 0x33, 0x33, 0x3e, 0x30, 0x1f,
    0x07, 0x06, 0x36, 0x6e, 0x66, 0x66, 0x67, 0x00, 0x0c, 0x00, 0x0e, 0x0c, 0x0c, 0x0c, 0x1e, 0x00,
    0x30, 0x00, 0x30, 0x30, 0x30, 0x33, 0x33, 0x1e, 0x07, 0x06, 0x66, 0x36, 0x1e, 0x36, 0x67, 0x00,
    0x0e, 0x0c, 0x0c, 0x0c, 0x0c, 0x0c, 0x1e, 0x00, 0x00, 0x00, 0x33, 0x7f, 0x7f, 0x6b, 0x63, 0x00,
    0x00, 0x00, 0x1f, 0x33, 0x33, 0x33, 0x33, 0x00, 0x00, 0x00, 0x1e, 0x33, 0x33, 0x33, 0x1e, 0x00,
    0x00, 0x00, 0x3b, 0x66, 0x66, 0x3e, 0x06, 0x0f, 0x00, 0x00, 0x6e, 0x33, 0x33, 0x3e, 0x30, 0x78,
    0x00, 0x00, 0x3b, 0x6e, 0x66, 0x06, 0x0f, 0x00, 0x00, 0x00, 0x3e, 0x03, 0x1e, 0x30, 0x1f, 0x00,
    0x08, 0x0c, 0x3e, 0x0c, 0x0c, 0x2c, 0x18, 0x00, 0x00, 0x00, 0x33, 0x33, 0x33, 0x33, 0x6e, 0x00,
    0x00, 0x00, 0x33, 0x33, 0x33, 0x1e, 0x0c, 0x00, 0x00, 0x00, 0x63, 0x6b, 0x7f, 0x7f, 0x36, 0x00,
    0x00, 0x00, 0x63, 0x36, 0x1c, 0x36, 0x63, 0x00, 0x00, 0x00, 0x33, 0x33, 0x33, 0x3e, 0x30, 0x1f,
    0x00, 0x00, 0x3f, 0x19, 0x0c, 0x26, 0x3f, 0x00, 0x38, 0x0c, 0x0c, 0x07, 0x0c, 0x0c, 0x38, 0x00,
    0x18, 0x18, 0x18, 0x00, 0x18, 0x18, 0x18, 0x00, 0x07, 0x0c, 0x0c, 0x38, 0x0c, 0x0c, 0x07, 0x00,
    0x6e, 0x3b, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
], dtype=np.uint8)


# --- tile draws -------------------------------------------------------------------------

def plot(canvas, offsets, rgba):
    """Write rgba (n x 4) pixels at byte offsets (C ints, in the original's loop order) where the
    whole pixel fits the canvas (Canvas::pixel)."""
    offsets = np.asarray(offsets, dtype=I64)
    rgba = np.asarray(rgba, dtype=U8).reshape(-1, 4)
    ok = (offsets >= 0) & (offsets + 4 <= len(canvas))
    if not ok.any():
        return
    view = canvas[:len(canvas) // 4 * 4].reshape(-1, 4)
    scatterLast(view, offsets[ok] >> 2, rgba[ok])


def pixelOffset(x, y, width):
    """(y * width + x) * 4 in C int arithmetic."""
    return wrap32(wrap32(wrap32(y * width) + x) * 4)


_R8, _X8 = np.divmod(np.arange(64, dtype=I64), 8)  # row, column of the 64 pixels of a tile


def _planarIndex(planes, bit):
    """Color index from bit planes (list of byte arrays, plane 0 first) at bit positions."""
    index = np.zeros(bit.shape, dtype=I64)
    for p, plane in enumerate(planes):
        index |= ((plane.astype(I64) >> bit) & 1) << p
    return index


def expand5(v):
    return ((v >> 2) | (v << 3)) & 0xFF


def _snesColors(color, index, flags):
    a = np.where((flags & 2 == 0) | (index != 0), 0xFF, 0)
    return np.stack([expand5(color & 0x1F), expand5((color >> 5) & 0x1F), expand5((color >> 10) & 0x1F), a], axis=-1)


def _gray(index):
    return np.stack([index, index, index, np.full_like(index, 0xFF)], axis=-1)


def _snesDraw(canvas, width, x, y, flags, tile, chars, pal, planes, base):
    t = tile & 0xFFFF
    vflip, hflip = t >> 15 != 0, (t >> 14) & 1 != 0
    row = 7 - _R8 if vflip else _R8
    bit = _X8 if hflip else 7 - _X8
    o = base + row * 2
    index = _planarIndex([chars[o + (p // 2) * 16 + (p & 1)] for p in range(planes)], bit)
    keep = ~((flags & 4 != 0) & (index == 0))
    offsets = pixelOffset(_X8 + x, _R8 + y, width)
    if flags & 8 == 0:
        colorBase = ((t >> 10) & 7) << 5 if planes == 4 else 0
        rgba = _snesColors(u16le(pal, colorBase + index * 2), index, flags)
    else:
        rgba = _gray(index)
    plot(canvas, offsets[keep], rgba[keep])


def snesDrawMode1(canvas, width, x, y, flags, tile, chars, pal):
    """imageSNESMode1B0DrawTile: a 4bpp character, tile the BG map entry (vhopppcc cccccccc).
    Flag 1: 16x16 character storage, 2: color 0 transparent, 4: skip color 0, 8: write
    indices. Returns an error message or None."""
    t = tile & 0xFFFF
    dim = 16 if flags & 1 else 8
    charSize = (dim * dim) >> 1
    group = (t >> 10) & 7
    if len(pal) < group * 2 + 2:
        return "Not enough palette data."
    base = (t & 0x3FF) * charSize
    if base + charSize > len(chars):
        return "Character index out of range."
    _snesDraw(canvas, width, x, y, flags, tile, chars, pal, 4, base)


def snesDrawMode4(canvas, width, x, y, flags, tile, chars, pal):
    """imageSNESMode4B0DrawTile: an 8bpp character with a 256-color palette."""
    t = tile & 0xFFFF
    dim = 16 if flags & 1 else 8
    if len(pal) < 0x200:
        return "Not enough palette data."
    base = (t & 0x3FF) * dim * dim
    if base + dim * dim > len(chars):
        return "Character index out of range."
    _snesDraw(canvas, width, x, y, flags, tile, chars, pal, 8, base)


def _vdpRamp(ramp, v):
    i = ramp * 8 + v
    ok = (i >= 0) & (i < 64)
    return np.where(ok, VDP_RAMPS[np.clip(i, 0, 63)], 0)


def vdpRGB(lo, hi, ramp):
    """VDP color words (bytes as stored, big-endian) to rgb through color ramp `ramp`."""
    lo, hi = np.asarray(lo, dtype=I64), np.asarray(hi, dtype=I64)
    v = lo << 8 | hi
    return np.stack([_vdpRamp(ramp, (v >> 1) & 7), _vdpRamp(ramp, (v >> 5) & 7), _vdpRamp(ramp, (lo >> 1) & 7)], axis=-1)


def vdpDrawTile(canvas, width, x, y, flags, tile, chars, pal, tilesW, tilesH):
    """imageGenVDPDrawTile: a tilesW x tilesH sprite (characters column by column) or one plane
    cell; tile is the name table word as read little-endian. Flags: 1 skips color 0, 2 makes it
    transparent, 8 writes indices, bits 24-26 pick the color ramp."""
    if len(pal) < 0x80:
        return "Not enough palette data."
    t = tile & 0xFFFF
    t = (t >> 8) | (t & 0xFF) << 8
    base = (t & 0x7FF) * 0x20
    hflip, vflip = (t >> 11) & 1 != 0, (t >> 12) & 1 != 0
    palette = ((t >> 13) & 3) * 32
    if wrap32(wrap32(wrap32(tilesH * tilesW) * 0x20) + base) > len(chars):
        return "Character index out of range."
    ramp = (wrap32(flags) >> 24) & 7
    tx, ty, k = np.meshgrid(np.arange(tilesW, dtype=I64), np.arange(tilesH, dtype=I64), np.arange(64, dtype=I64), indexing="ij")
    tx, ty, k = tx.ravel(), ty.ravel(), k.ravel()
    r, c = k // 8, k % 8
    cx = tilesW - tx - 1 if hflip else tx
    cy = tilesH - ty - 1 if vflip else ty
    ch = base + (tx * tilesH + ty) * 0x20
    row = 7 - r if vflip else r
    px = 7 - c if hflip else c
    b = byteAt(chars, ch + row * 4 + (px >> 1)).astype(I64)
    index = np.where(px & 1 == 0, b >> 4, b) & 0xF
    keep = ~((index == 0) & (flags & 1 != 0))
    offsets = pixelOffset(c + x + cx * 8, r + y + cy * 8, width)
    if flags & 8 == 0:
        at = palette + index * 2
        rgb = vdpRGB(byteAt(pal, at), byteAt(pal, at + 1), ramp)
        a = np.where((flags & 2 == 0) | (index != 0), 0xFF, 0)
        rgba = np.concatenate([rgb, a[:, None]], axis=1)
    else:
        rgba = _gray(index)
    plot(canvas, offsets[keep], rgba[keep])


def nesDrawTile(canvas, width, x, y, flags, index, chars, pal):
    """imageNESDrawTile: 16-byte 2bpp character `index` (plane 0, then plane 1), colors from
    an rgb24 palette of 4 entries."""
    if len(pal) < 12:
        return "Not enough palette data."
    end = wrap32(index * 16 + 16)
    if end > len(chars):
        return "Character index out of range, would end at %d (buffer size is %d)" % (end, wrap32(len(chars)))
    lo = byteAt(chars, index * 16 + _R8)
    hi = byteAt(chars, index * 16 + _R8 + 8)
    c = _planarIndex([lo, hi], 7 - _X8) * 3
    rgba = np.stack([pal[c], pal[c + 1], pal[c + 2], np.full(64, 0xFF, dtype=U8)], axis=-1)
    plot(canvas, pixelOffset(_X8 + x, _R8 + y, width), rgba)


def nesEncodeChar32(src, pal):
    """imageNESEncodeChar32: rgba32 8x8 images (256 bytes each) to NES characters, each pixel
    the closest palette color (rgb24; only the low 2 bits of its index are stored)."""
    chars = len(src) // 256
    colors = len(pal) // 3
    out = np.zeros((chars, 16), dtype=U8)
    if not chars:
        return out.ravel()
    p = src[:chars * 256].reshape(chars, 64, 4)[:, :, :3].astype(I64)
    best = np.zeros((chars, 64), dtype=I64)
    if colors:
        q = pal[:colors * 3].reshape(colors, 3).astype(I64)
        d = ((q[None, None, :, :] - p[:, :, None, :]) ** 2).sum(axis=-1)
        first = d.argmin(axis=-1)
        best = np.where(d.min(axis=-1) < 0x2FA03, first, 0)
    best = best.reshape(chars, 8, 8)
    weights = (1 << (7 - np.arange(8, dtype=I64)))
    out[:, :8] = ((best & 1) * weights).sum(axis=-1)
    out[:, 8:] = (((best >> 1) & 1) * weights).sum(axis=-1)
    return out.ravel()


def gameBoyDrawTile(canvas, width, x, y, flags, index, attr, chars, pal):
    """imageGameBoyDrawTile: 16-byte 2bpp character (row = plane 0 byte, plane 1 byte) with CGB
    attributes (palette in bits 0-1, h/v flip in bits 5/6), rgb24 palettes of 4 entries. Flag
    1: signed (0x8800) character addressing."""
    if len(pal) < 12:
        return "Not enough palette data."
    vflip, hflip = (attr >> 6) & 1 != 0, (attr >> 5) & 1 != 0
    if flags & 1:
        index = ((index & 0xFF) ^ 0x80) - 0x80 + 0x100
    if wrap32(index * 16 + 16) > len(chars):
        return "Character index out of range."
    p = (attr & 3) * 12
    if p + 12 > len(pal):
        p = 0
    row = 7 - _R8 if vflip else _R8
    bits = u16le(chars, index * 16 + row * 2)
    bit = _X8 if hflip else 7 - _X8
    c = p + ((((bits >> 8) >> bit) & 1) << 1 | (bits >> bit) & 1) * 3
    rgba = np.stack([pal[c], pal[c + 1], pal[c + 2], np.full(64, 0xFF, dtype=U8)], axis=-1)
    plot(canvas, pixelOffset(_X8 + x, _R8 + y, width), rgba)


def k052109DrawTile(canvas, width, height, x, y, flags, tile, chars, pal, bank0, bank1):
    """imageK052109DrawTile: a 4bpp (low nibble first) character from video RAM word `tile`
    (code byte, attribute byte as read little-endian), rgba32 palettes of 16 colors; bank0 /
    bank1 the $x6B00 / $x6E00 bank registers. Clipped to width x height. Flags: 1 color 0
    transparent, 2 opaque, 4 vertical flip enabled."""
    if not len(canvas) or not len(chars) or not len(pal):
        return "Bad buffer parameter."
    t = tile & 0xFFFF
    t = (t >> 8) | (t & 0xFF) << 8
    attr, code = t >> 8, t & 0xFF
    banks = [bank0 & 0xF, (bank0 >> 4) & 0xFF, bank1 & 0xF, (bank1 >> 4) & 0xFF]
    vflip = attr & 2 != 0 and flags & 4 != 0
    palette = (attr >> 5) * 0x40
    ch = wrap32(((((banks[(attr >> 2) & 3] << 3 | attr & 3) << 2 | attr & 0x10) << 6 | code) & M32) * 0x20)
    if len(pal) < palette + 0x40:
        return "Palette index out of range."
    if wrap32(ch + 0x20) > len(chars):
        return "Tile index out of range."
    keep = (_R8 + y < height) & (_X8 + x < width)
    row = 7 - _R8 if vflip else _R8
    b = byteAt(chars, ch + row * 4 + (_X8 >> 1)).astype(I64)
    index = np.where(_X8 & 1 == 0, b & 0xF, b >> 4)
    c = pal[palette + index[:, None] * 4 + np.arange(4)]
    if flags & 1:
        a = np.where(index == 0, 0, 0xFF if flags & 2 else c[:, 3])
    else:
        a = np.full(64, 0xFF) if flags & 2 else c[:, 3]
    rgba = np.concatenate([c[:, :3], np.asarray(a, dtype=U8)[:, None]], axis=1)
    plot(canvas, pixelOffset(_X8 + x, _R8 + y, width)[keep], rgba[keep])


# --- character conversions ----------------------------------------------------------------

def _bitsMSB(planeBytes):
    """Bits of bytes (.., n) -> (.., n, 8), the most significant (leftmost pixel) first."""
    return (planeBytes[..., None] >> (7 - np.arange(8))) & 1


def snesDecodeMode1(src):
    """imageSNESDecodeCharMode1B0: 32-byte 4bpp planar characters to 8bpp (64 bytes each)."""
    n = len(src) // 32
    ch = src[:n * 32].reshape(n, 32)
    r = np.arange(8)
    planes = [ch[:, r * 2], ch[:, r * 2 + 1], ch[:, 16 + r * 2], ch[:, 17 + r * 2]]
    out = sum(_bitsMSB(p) << i for i, p in enumerate(planes))
    return out.astype(U8).ravel()


def snesDecodeMode4(src):
    """imageSNESDecodeCharMode4B0: 64-byte 8bpp planar characters to 8bpp."""
    n = len(src) // 64
    ch = src[:n * 64].reshape(n, 64)
    r = np.arange(8)
    out = sum(_bitsMSB(ch[:, (p // 2) * 16 + r * 2 + (p & 1)]).astype(I64) << p for p in range(8))
    return out.astype(U8).ravel()


def snesEncode(src, planes):
    """imageSNESEncodeCharMode1B0 / 4B0: 8bpp characters (64 bytes) to `planes` (4 or 8) bit
    planes, interleaved in pairs per row."""
    n = len(src) // 64
    ch = src[:n * 64].reshape(n, 8, 8)
    weights = 1 << (7 - np.arange(8))
    planeBytes = [((ch >> p) & 1).astype(I64) @ weights for p in range(planes)]  # (n, 8 rows)
    out = np.zeros((n, planes * 8), dtype=U8)
    for pair in range(0, planes, 2):
        block = np.stack([planeBytes[pair], planeBytes[pair + 1]], axis=-1).reshape(n, 16)
        out[:, pair * 8:pair * 8 + 16] = block
    return out.ravel()


def snesExpandPalette(pal):
    """imageSNESExpandPalette: BGR555 colors to rgba32."""
    n = len(pal) // 2
    c = u16le(pal, np.arange(n, dtype=I64) * 2)
    return _snesColors(c, np.ones(n, dtype=I64), 0).astype(U8).ravel()


def vdpDecodeChar(src):
    """imageGenVDPDecodeChar: 32-byte 4bpp characters (high nibble first) to 8bpp."""
    b = src[:len(src) // 32 * 32]
    return np.stack([b >> 4, b & 0xF], axis=-1).astype(U8).ravel()


def vdpEncodeChar(src):
    """imageGenVDPEncodeChar: 8bpp characters (64 bytes each) to 4bpp."""
    b = src[:len(src) // 64 * 64]
    return ((b[0::2] << 4) | (b[1::2] & 0xF)).astype(U8)


def vdpExpandPalette(pal, ramp):
    """imageGenVDPExpandPalette: color words to rgba32 through color ramp `ramp`."""
    n = len(pal) // 2
    rgb = vdpRGB(pal[0:n * 2:2], pal[1:n * 2:2], ramp)
    return np.concatenate([rgb, np.full((n, 1), 0xFF)], axis=1).astype(U8).ravel()


# --- Atari Jaguar -------------------------------------------------------------------------

def jaguarCRYToRGBA(src):
    """imageJaguarCRYToRGBA: 16-bit CRY pixels (color index byte, then intensity) to rgba32."""
    n = len(src) // 2
    c, y = src[0:n * 2:2], src[1:n * 2:2].astype(np.float64)

    def level(table):
        return np.clip(table[c].astype(np.float64) * y * (1.0 / 255.0), 0.0, 255.0).astype(U8)
    out = np.zeros((len(src) * 2) // 4 * 4, dtype=U8).reshape(-1, 4)
    out[:n] = np.stack([level(CRY_RED), level(CRY_GREEN), level(CRY_BLUE), np.full(n, 0xFF, dtype=U8)], axis=-1)
    return out.ravel()


def jaguarRGBAToCRY(src):
    """imageJaguarRGBAToCRY: rgba32 to CRY: intensity the largest component, the color index
    of the closest table color to the brightness-normalized pixel."""
    n = len(src) // 4
    p = src[:n * 4].reshape(n, 4).astype(np.float64)
    r, g, b = p[:, 0], p[:, 1], p[:, 2]
    mx = np.where(g > r, g, r)
    mx = np.where(b > mx, b, mx)
    scale = np.where(mx > 0.0, 255.0 / np.where(mx > 0.0, mx, 1.0), 1.0)
    r, g, b = r * scale, g * scale, b * scale
    out = np.zeros((n, 2), dtype=U8)
    if n:
        dg = CRY_GREEN.astype(np.float64)[None, :] - g[:, None]
        dr = CRY_RED.astype(np.float64)[None, :] - r[:, None]
        db = CRY_BLUE.astype(np.float64)[None, :] - b[:, None]
        d = dg * dg + dr * dr + db * db
        out[:, 0] = d.argmin(axis=1)
        out[:, 1] = np.clip(mx, 0.0, 255.0).astype(U8)
    return out.ravel()


def jaguarDecodeWidth(code):
    """imageJaguarDecodeWidth: pixel width of an object processor width code."""
    e = 1 << ((code >> 11) & 0xF)
    return wrap32(((e >> 2) * (((code >> 9) & M32) & 3) + e) & M32)


def jaguarClosestWidth(width):
    """imageJaguarClosestWidth: the first width code whose width is at least `width` (the
    largest one if none is)."""
    for code in JAGUAR_WIDTHS:
        if width <= jaguarDecodeWidth(code):
            return code
    return JAGUAR_WIDTHS[-1]


# --- tile arranging -----------------------------------------------------------------------

def arrangeTiles(src, bpp, tileW, tileH, pageWidth, lut):
    """imageArrangeTiles: a pageWidth-pixel-wide image from tileW x tileH tiles stored one after
    another, page tile i coming from stored tile lut[i % len] + (i / len) * len; as many whole
    rows as src has."""
    rowSize = wrap32(bpp * pageWidth)
    if rowSize <= 0:
        return np.zeros(0, dtype=U8)
    rows = len(src) // rowSize
    n = len(lut)
    lut = np.asarray(lut, dtype=I64)
    tilesPerRow = cdiv(pageWidth, tileW)
    tileSize = bpp * tileW * tileH
    y, x = np.divmod(np.arange(rows * pageWidth, dtype=I64), pageWidth)
    tile = wrap32((y // tileH) * tilesPerRow + x // tileW)
    stored = lut[tile % n] + (tile // n) * n
    s = ((y % tileH) * tileW + x % tileW) * bpp + stored * tileSize
    b = np.arange(bpp, dtype=I64)
    return byteAt(src, (s[:, None] + b).ravel())


FLIP_X, FLIP_Y = 0x1000000, 0x2000000


def chopTiles8x8(src, width, height, flags):
    """imageChopTiles8x8: an 8-bit image split into unique 8x8 tiles: (int32 per tile position:
    the tile index, or'd with 0x1000000 / 0x2000000 / 0x3000000 for an x / y / xy mirrored
    match; the unique tiles, 64 bytes each). Flag 1: no mirroring."""
    tw, th = max(cdiv(wrap32(width + 7), 8), 0), max(cdiv(wrap32(height + 7), 8), 0)
    refs = np.zeros(tw * th, dtype='<u4')
    if width <= 0 or height <= 0:
        return refs.tobytes(), b""
    img = np.zeros((th * 8, tw * 8), dtype=U8)
    img[:height, :width] = src[:width * height].reshape(height, width)
    tiles = img.reshape(th, 8, tw, 8).transpose(0, 2, 1, 3).reshape(-1, 8, 8)
    unique, known = [], {}
    for k, t in enumerate(tiles):
        plain = t.tobytes()
        value = known.get(plain)
        if value is None and not flags & 1:
            for flip, view in ((FLIP_X, t[:, ::-1]), (FLIP_Y, t[::-1]), (FLIP_X | FLIP_Y, t[::-1, ::-1])):
                i = known.get(view.tobytes())
                if i is not None:
                    value = i | flip
                    break
        if value is None:
            value = len(unique)
            unique.append(plain)
            known[plain] = value
        refs[k] = value
    return refs.tobytes(), b"".join(unique)


def tileInto32(dst, dw, dh, src, sw, sh, hflags, vflags):
    """imageTileInto32: fill a dw x dh rgba32 image with copies of a sw x sh one. Per axis,
    flag 1 mirrors every other copy, flag 2 clamps (repeats the edge) past the first copy
    (with 1: past the second)."""
    def wrap(v, size, flags):
        m, copy = v % size, v // size
        if not flags & 1:
            if flags & 2:
                m = np.where(size <= v, size - 1, m)
        elif not flags & 2:
            m = np.where(copy & 1 != 0, size - m - 1, m)
        else:
            m = np.where(copy < 2, np.where(copy & 1 != 0, size - m - 1, m), size - 1)
        return m
    if dw <= 0 or dh <= 0:
        return
    sy = wrap(np.arange(dh, dtype=I64), sh, vflags)
    sx = wrap(np.arange(dw, dtype=I64), sw, hflags)
    s = ((sy[:, None] * sw + sx[None, :]) * 4).ravel()
    d = np.arange(dw * dh, dtype=I64) * 4
    copyBytes(dst, d, src, s, 4)


# --- Nintendo 64 --------------------------------------------------------------------------

def n64TMEM(src, rowBytes, height, elem, write):
    """Read (write False) or write N64 texture memory: odd rows have the 32-bit words of each
    64-bit word swapped. Rows are rowBytes elements of elem (1, 2 or 4) bytes apart."""
    out = np.zeros(len(src), dtype=U8)
    swapMask = 4 // elem
    if height <= 0 or rowBytes <= 0:
        return out
    row, i = np.divmod(np.arange(height * rowBytes, dtype=I64), rowBytes)
    linear = (row * rowBytes + i) & M32
    swapped = linear ^ np.where(row & 1 != 0, swapMask, 0)
    d, s = (swapped, linear) if write else (linear, swapped)
    copyBytes(out, d * elem, src, s * elem, elem)
    return out


N64_RGBA, N64_CI, N64_IA, N64_I = 0, 2, 3, 4


def _rgba5551(v, opaque):
    v = v.astype(I64)
    r = ((v >> 11) >> 2) | ((v >> 8) & 0xF8)
    g, b = (v >> 6) & 0x1F, (v >> 1) & 0x1F
    a = np.where((v & 1 == 0) & (not opaque), 0, 0xFF)
    return np.stack([r & 0xFF, ((g >> 2) | (g << 3)) & 0xFF, ((b >> 2) | (b << 3)) & 0xFF, a], axis=-1)


def n64DecodeRGBA32(tex, pal, width, height, fmt, size, flags):
    """imageN64DecodeRGBA32: fmt the RDP color format (0 RGBA, 2 CI, 3 IA, 4 I), size the texel
    size index (0-3: 4/8/16/32 bits). Flags: 1 ignores alpha, 2 reads 16/32-bit data
    little-endian, 4 gives I texels alpha. Unsupported combinations give zeroed pixels.
    Returns (pixels, None) or (None, error message)."""
    if not len(tex) or not 0 <= size <= 3:
        return None, "Bad arguments."
    bits = (4, 8, 16, 32)[size]
    opaque = flags & 1 != 0
    swap = flags & 2 == 0
    if cdiv(wrap32(wrap32(bits * width) + 7), 8) & 7:
        return None, "Rows must be aligned to 64 bits."
    colors = (16 if bits == 4 else 256) if fmt == N64_CI else 0
    if colors and (pal is None or len(pal) < colors * 2):
        return None, "Not enough palette data provided for color format."
    n = wrap32(width * height)
    if n < 0:
        return None, "Bad arguments."
    out = np.zeros((n, 4), dtype=U8)
    i = np.arange(n, dtype=I64)

    def word16(at):
        lo, hi = byteAt(tex, at).astype(I64), byteAt(tex, at + 1).astype(I64)
        return (lo << 8 | hi) if swap else (lo | hi << 8)

    def nibbles(hiValue, loValue):
        """pixel pairs from the bytes at i >> 1 (the odd pixel of the last pair may fall off)."""
        px = np.zeros((len(hiValue) * 2, 4), dtype=I64)
        px[0::2] = hiValue
        px[1::2] = loValue
        return px[:n]

    if colors:
        c = np.arange(colors, dtype=I64)
        v = pal[c * 2].astype(I64) | pal[c * 2 + 1].astype(I64) << 8
        if swap:
            v = (v >> 8) | (v & 0xFF) << 8
        lut = _rgba5551(v, opaque)
        if bits == 4:
            b = byteAt(tex, np.arange(0, n, 2, dtype=I64) >> 1).astype(I64)
            out[:] = nibbles(lut[b >> 4], lut[b & 0xF])
        else:
            out[:] = lut[byteAt(tex, i)]
        return out.ravel(), None
    if fmt == N64_RGBA and bits == 32:
        b = [byteAt(tex, i * 4 + k).astype(I64) for k in range(4)]
        if not swap:
            b = b[::-1]
        a = np.full(n, 0xFF) if opaque else b[3]
        out[:] = np.stack([b[0], b[1], b[2], a], axis=-1)
    elif fmt == N64_RGBA and bits == 16:
        out[:] = _rgba5551(word16(i * 2), opaque)
    elif fmt == N64_IA and bits == 16:
        v = word16(i * 2)
        l = v >> 8
        out[:] = np.stack([l, l, l, np.full(n, 0xFF) if opaque else v & 0xFF], axis=-1)
    elif fmt == N64_IA and bits == 8:
        b = byteAt(tex, i).astype(I64)
        l = ((b >> 4) << 4 | b >> 4) & 0xFF
        out[:] = np.stack([l, l, l, np.full(n, 0xFF) if opaque else (b << 4 | b & 0xF) & 0xFF], axis=-1)
    elif fmt == N64_IA and bits == 4:
        b = byteAt(tex, np.arange(0, n, 2, dtype=I64) >> 1).astype(I64)

        def expand3(v):
            return (v | (v << 3 | v) << 2) & 0xFF

        def alpha(bit):
            return np.where(opaque | (bit != 0), 0xFF, 0)
        hi, lo = expand3(b >> 5), expand3((b & 0xF) >> 1)
        out[:] = nibbles(np.stack([hi, hi, hi, alpha((b >> 4) & 1)], axis=-1),
                         np.stack([lo, lo, lo, alpha(b & 1)], axis=-1))
    elif fmt == N64_I and bits == 8:
        b = byteAt(tex, i).astype(I64)
        out[:] = np.stack([b, b, b, b if flags & 4 else np.full(n, 0xFF)], axis=-1)
    elif fmt == N64_I and bits == 4:
        b = byteAt(tex, np.arange(0, n, 2, dtype=I64) >> 1).astype(I64)
        hi, lo = b >> 4 | (b >> 4) << 4, (b & 0xF | b << 4) & 0xFF
        ah = hi if flags & 4 else np.full(len(b), 0xFF)
        al = lo if flags & 4 else np.full(len(b), 0xFF)
        out[:] = nibbles(np.stack([hi, hi, hi, ah], axis=-1), np.stack([lo, lo, lo, al], axis=-1))
    return out.ravel(), None


# --- 8x8 text -----------------------------------------------------------------------------

_OUTLINE = ((-1, 0), (-1, -1), (0, -1), (1, -1), (1, 0), (1, 1), (0, 1), (-1, 1))


def drawText8x8(img, width, height, x, y, flags, color, text):
    """imageDrawText8x8 (NoesisMisc_DrawText8x8): text (bytes) at (x, y) in the font8x8_basic
    font; bytes above 0x7f draw as spaces. Flags: 1 centers on x, 2 also plots the 8
    neighbours of every set pixel. Translucent colors blend over non-transparent pixels (each
    plot again), the result is opaque."""
    n = len(text)
    if flags & 1:
        x -= cdiv(n, 2) * 8
        if n & 1:
            x -= 4
    if not n:
        return
    c = np.frombuffer(bytes(text), dtype=U8).astype(I64)
    c = np.where(c > 0x7F, 0x20, c)
    i, row, col = np.meshgrid(np.arange(n, dtype=I64), np.arange(8, dtype=I64), np.arange(8, dtype=I64), indexing="ij")
    bits = FONT8X8[c[i] * 8 + row]
    on = (bits >> col) & 1 != 0
    px = (x + i * 8 + col)[on]
    py = (y + row)[on]
    if flags & 2:
        d = np.array(((0, 0),) + _OUTLINE, dtype=I64)
        px = (px[:, None] + d[:, 0]).ravel()
        py = (py[:, None] + d[:, 1]).ravel()
    ok = (px >= 0) & (px < width) & (py >= 0) & (py < height)
    at = wrap32(wrap32(wrap32(width * py[ok]) + px[ok]) * 4)
    at = at[(at >= 0) & (at + 4 <= len(img))]
    if not len(at):
        return
    pixels, counts = np.unique(at, return_counts=True)
    color = np.asarray(color, dtype=U8)
    if color[3] == 0xFF:
        img[pixels[:, None] + np.arange(3)] = color[:3]
        img[pixels + 3] = 0xFF
        return
    f = np.float32(color[3]) / np.float32(255.0)
    g = np.float32(1.0) - f
    for k in range(counts.max()):
        p = pixels[counts > k]
        rgb = p[:, None] + np.arange(3)
        cur = img[rgb]
        blended = np.clip(color[:3].astype(np.float32) * f + g * cur.astype(np.float32), 0.0, 255.0).astype(U8)
        img[rgb] = np.where((img[p + 3] != 0)[:, None], blended, color[:3])
        img[p + 3] = 0xFF


# --- Midway T-unit DMA --------------------------------------------------------------------

def mwDmaGfxCopy(dest, x, y, dw, dh, pal, src, control, bitOffset, width, height):
    """mw_tw_dmagfxcopy (NoesisMisc_MwTW_DmaGfxCopy): the Midway T-unit / Wolf-unit DMA blitter.
    control: bit 0 draws zero pixels, 1 non-zero pixels, 4/5 x/y flip, 7 a per-row skip byte,
    8-9 / 10-11 shifts for its low / high nibble, 12-14 bits per pixel; bitOffset the source
    position in bits. The source is read LSB first; a read past its end gives 0 and leaves
    the position where it was."""
    lowShift, highShift = (control >> 8) & 3, (control >> 10) & 3
    bpp = (control >> 12) & 7
    total = len(src) * 8
    pos = bitOffset & M32
    srcBits = np.unpackbits(src, bitorder="little").astype(I64) if len(src) else np.zeros(0, dtype=I64)

    def read(count, nbits):
        """count reads of nbits from pos: values (0 for the ones that fail) and the new pos."""
        if nbits == 0:
            return np.zeros(count, dtype=I64), pos
        ok = max(min(count, (total - pos) // nbits if total >= pos else 0), 0)
        vals = np.zeros(count, dtype=I64)
        if ok:
            idx = pos + np.arange(ok * nbits, dtype=I64)
            vals[:ok] = (srcBits[idx].reshape(ok, nbits) * (1 << np.arange(nbits, dtype=I64))).sum(axis=1)
        return vals, pos + ok * nbits
    for row in range(max(height, 0)):
        flippedRow = height - 1 - row
        skip = 0
        if control & 0x80:
            v, pos = read(1, 8)
            skip = int(v[0])
        pre = (skip & 0xF) << lowShift
        post = (skip >> 4) << highShift
        count = width - post - pre
        if count <= 0:
            continue
        v, pos = read(count, bpp)
        i = np.arange(count, dtype=I64)
        draw = np.where(v != 0, control & 2, control & 1) != 0
        px = x + (i + pre if control & 0x10 == 0 else width - pre - 1 - i)
        py = y + (row if control & 0x20 == 0 else flippedRow)
        ok = draw & (px >= 0) & (px < dw) & (py >= 0) & (py < dh)
        at = (py * dw + px[ok]) * 4
        copyBytes(dest, at, pal, v[ok] * 4, 4, ordered=True)
