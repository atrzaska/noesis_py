"""The built-in readers for Noesis' native image types (lib/util/imagecodecs: PNG, JPEG, BMP,
TGA, GIF), ported from openoesis' bundled plugins; the tests are openoesis'
tests/test_fmt_images.py (the reading half), run through util/textures.builtinRead, plus
pixel hashes of JPEG fixtures as openoesis decodes them (tests/fixtures/images)."""
import hashlib
import os
import random
import struct
import zlib

import pytest

import noesis
import rapi
from util import textures
from util.imagecodecs import bmp, gif, jpeg, png, tga

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "images")


def pixels(data, ext):
    """(width, height, RGBA32) the built-in reader for `ext` makes of `data`, or None."""
    t = textures.builtinRead(bytearray(data), ext)
    if t is None:
        return None
    assert t.pixelType == noesis.NOESISTEX_RGBA32
    return t.width, t.height, bytes(t.pixelData)


def fixture(name):
    with open(os.path.join(DATA, name), "rb") as f:
        return f.read()


# --- PNG -----------------------------------------------------------------------------------

def chunk(kind, body):
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))


def png_(w, h, colorType, depth, rows, plte=None, trns=None, interlace=False):
    """A PNG from unfiltered sample rows (bytes per row, packed as the format wants)."""
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[colorType]
    bitsPerPixel = channels * depth
    if interlace:
        assert bitsPerPixel % 8 == 0
        bpp = bitsPerPixel // 8
        raw = b""
        for x0, y0, dx, dy in ((0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4), (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2)):
            for y in range(y0, h, dy):
                line = b"".join(rows[y][x * bpp:(x + 1) * bpp] for x in range(x0, w, dx))
                if line:
                    raw += b"\0" + line
    else:
        raw = b"".join(b"\0" + r for r in rows)
    out = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, depth, colorType, 0, 0, int(interlace)))
    if plte is not None:
        out += chunk(b"PLTE", plte)
    if trns is not None:
        out += chunk(b"tRNS", trns)
    return out + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def test_png_type_check_and_name():
    data = textures.encodePNG(bytes([1, 2, 3, 4]), 1, 1)
    assert png.checkType(data) == 1 and png.checkType(data[:8]) == 0
    assert png.checkType(b"\x89PNX\r\n\x1a\n\0") == 0
    assert pixels(data, ".png") == (1, 1, bytes([1, 2, 3, 4]))
    assert pixels(b"\x89PNG\r\n\x1a\n" + bytes(30), ".png") is None


def test_png_rgba_rgb_grey():
    rgba = bytes([1, 2, 3, 4, 5, 6, 7, 8])
    assert pixels(png_(2, 1, 6, 8, [rgba]), ".png") == (2, 1, rgba)
    assert pixels(png_(1, 1, 2, 8, [bytes([9, 8, 7])]), ".png") == (1, 1, bytes([9, 8, 7, 255]))
    assert pixels(png_(2, 1, 4, 8, [bytes([10, 20, 30, 40])]), ".png") == (2, 1, bytes([10, 10, 10, 20, 30, 30, 30, 40]))
    # 16-bit: the high byte
    assert pixels(png_(1, 1, 6, 16, [bytes([0x12, 0x34, 0x56, 0x78, 0x9A, 0xBC, 0xDE, 0xF0])]), ".png") == \
        (1, 1, bytes([0x12, 0x56, 0x9A, 0xDE]))
    # 1-bit grey: 0 / 255; 2- and 4-bit grey are shifted up, not scaled (the engine's quirk)
    assert pixels(png_(3, 1, 0, 1, [bytes([0b10100000])]), ".png")[2] == bytes([255] * 4 + [0, 0, 0, 255] + [255] * 4)
    assert pixels(png_(2, 1, 0, 2, [bytes([0b11010000])]), ".png")[2] == bytes([0xC0] * 3 + [255] + [0x40] * 3 + [255])
    assert pixels(png_(1, 1, 0, 4, [bytes([0xF0])]), ".png")[2] == bytes([0xF0] * 3 + [255])
    # tRNS of a grey/RGB image is ignored
    assert pixels(png_(1, 1, 2, 8, [bytes([9, 8, 7])], trns=bytes([0, 9, 0, 8, 0, 7])), ".png")[2] == bytes([9, 8, 7, 255])


def test_png_palettes():
    plte = bytes([255, 0, 0, 0, 255, 0, 0, 0, 255])
    # 8-bit: alpha from tRNS, 255 past its end
    assert pixels(png_(3, 1, 3, 8, [bytes([0, 1, 2])], plte, bytes([7, 8])), ".png")[2] == \
        bytes([255, 0, 0, 7, 0, 255, 0, 8, 0, 0, 255, 255])
    # 4-bit: high nibble first
    assert pixels(png_(3, 1, 3, 4, [bytes([0x21, 0x00])], plte, bytes([7])), ".png")[2] == \
        bytes([0, 0, 255, 255, 0, 255, 0, 255, 255, 0, 0, 7])
    # 1-bit: opaque even with tRNS
    assert pixels(png_(2, 1, 3, 1, [bytes([0b01000000])], plte, bytes([7, 8])), ".png")[2] == \
        bytes([255, 0, 0, 255, 0, 255, 0, 255])
    # 2-bit: all zero (the engine has no case for it)
    assert pixels(png_(2, 1, 3, 2, [bytes([0b01100000])], plte), ".png")[2] == bytes(8)
    # an RGB image with a suggested palette goes through it, red as the index (png_image.rs)
    assert pixels(png_(1, 1, 2, 8, [bytes([2, 0, 0])], plte), ".png")[2] == bytes([0, 0, 255, 255])


def test_png_trans_index():
    """setPreviewOption("pngtransindex"): any call turns it on; palette indices tRNS doesn't
    cover get alpha 0 when they equal the value (8/4-bit), "-1" matches none."""
    plte = bytes([255, 0, 0, 0, 255, 0, 0, 0, 255])
    alpha = lambda data: pixels(data, ".png")[2][3::4]
    eight = png_(3, 1, 3, 8, [bytes([0, 1, 2])], plte)
    try:
        assert alpha(eight) == bytes([255, 255, 255])
        rapi.setPreviewOption("pngtransindex", "0")
        assert alpha(eight) == bytes([0, 255, 255])
        assert alpha(png_(3, 1, 3, 8, [bytes([0, 1, 2])], plte, bytes([7]))) == bytes([7, 255, 255])  # tRNS wins
        rapi.this.previewOptions.pop("pngtransindex")
        rapi.setPreviewOption("PngTransIndex", "2")
        assert alpha(png_(3, 1, 3, 4, [bytes([0x21, 0x20])], plte)) == bytes([0, 255, 0])
        assert alpha(png_(2, 1, 3, 1, [bytes([0b01000000])], plte)) == bytes([255, 255])  # 1-bit: opaque
        rapi.this.previewOptions.pop("PngTransIndex")
        rapi.setPreviewOption("pngtransindex", "-1")
        assert alpha(eight) == bytes([255, 255, 255])
    finally:
        for key in ("pngtransindex", "PngTransIndex"):
            rapi.this.previewOptions.pop(key, None)


def test_png_interlaced():
    rows = [bytes((x * 30 + y * 7 + c * 50) & 255 for x in range(5) for c in range(4)) for y in range(6)]
    plain = pixels(png_(5, 6, 6, 8, rows), ".png")
    assert plain == (5, 6, b"".join(rows))
    assert pixels(png_(5, 6, 6, 8, rows, interlace=True), ".png") == plain


def paeth(a, b, c):
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    return a if pa <= pb and pa <= pc else (b if pb <= pc else c)


def filtered(rows, bpp, kinds):
    """Rows filtered with the given filter type per row (the reference, per byte)."""
    out, prev = b"", bytes(len(rows[0]))
    for r, kind in zip(rows, kinds):
        line = bytearray([kind])
        for i, x in enumerate(r):
            a = r[i - bpp] if i >= bpp else 0
            b = prev[i]
            c = prev[i - bpp] if i >= bpp else 0
            line.append((x - [0, a, b, (a + b) >> 1, paeth(a, b, c)][kind]) & 255)
        out += bytes(line)
        prev = r
    return out


@pytest.mark.parametrize("colorType,depth,bpp", [(6, 8, 4), (2, 16, 6), (0, 8, 1), (0, 2, 1), (4, 8, 2)])
def test_png_every_filter(colorType, depth, bpp):
    """Rows with each of the five filters (the anti-diagonal unfiltering): the samples come
    back as they were."""
    rng = random.Random(colorType * 100 + depth)
    w, h = 23, 19
    rowBytes = (w * {0: 1, 2: 3, 4: 2, 6: 4}[colorType] * depth + 7) // 8
    rows = [bytes(rng.randrange(256) for _ in range(rowBytes)) for _ in range(h)]
    kinds = [rng.randrange(5) for _ in range(h)]
    raw = filtered(rows, bpp, kinds)
    data = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, depth, colorType, 0, 0, 0))
    data += chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")
    plain = png_(w, h, colorType, depth, rows)
    assert pixels(data, ".png") == pixels(plain, ".png")
    # only None / Sub / Up rows take the row-by-row path
    kinds = [k % 3 for k in kinds]
    data = data.replace(chunk(b"IDAT", zlib.compress(raw)), chunk(b"IDAT", zlib.compress(filtered(rows, bpp, kinds))))
    assert pixels(data, ".png") == pixels(plain, ".png")


# --- JPEG ----------------------------------------------------------------------------------

#: (file, width, height, md5 of the RGBA32 openoesis' JPEG Image handler decodes)
JPEG_FIXTURES = [
    ("cmyk_37x23.jpg", 37, 23, "2986a656398dc51d8baaafe696cc618c"),
    ("grey.jpg", 16, 16, "aa0bf516202880e56fcfaeed3218e7b1"),
    ("grey_37x23.jpg", 37, 23, "74f1a085f8d94c212c81d94a3399f9f2"),
    ("grey_progressive_37x23.jpg", 37, 23, "74f1a085f8d94c212c81d94a3399f9f2"),
    ("progressive.jpg", 16, 16, "f4aa26f3396834183a3348f0b37bd5a9"),
    ("ycc411_37x23.jpg", 37, 23, "2eccff753ff991811de49853d87e0999"),
    ("ycc420_16x16.jpg", 16, 16, "2126e2a635d46572f97bf6e29139b5f6"),
    ("ycc420_257x131.jpg", 257, 131, "73a1545b6a0bd9c3ec7094d0ed85c0bd"),
    ("ycc420_37x23.jpg", 37, 23, "67959342d543fba25d01a816f046c164"),
    ("ycc420_progressive_37x23.jpg", 37, 23, "67959342d543fba25d01a816f046c164"),
    ("ycc420_restart_37x23.jpg", 37, 23, "67959342d543fba25d01a816f046c164"),
    ("ycc422_37x23.jpg", 37, 23, "a52592df17b558bf24da33915d9b952e"),
    ("ycc440_37x23.jpg", 37, 23, "ec86f50e5978510fd9ff3f6d931259e7"),
    ("ycc444_37x23.jpg", 37, 23, "f85a0be493696ed274374651e58857cf"),
    ("ycc444_progressive_37x23.jpg", 37, 23, "f85a0be493696ed274374651e58857cf"),
    ("ycck_37x23.jpg", 37, 23, "62315d3edc1da5ac6e5bbf7ec95143e3"),
]


@pytest.mark.parametrize("name,w,h,md5", JPEG_FIXTURES)
def test_jpeg_matches_openoesis(name, w, h, md5):
    """Baseline and progressive, every chroma subsampling, restart intervals, grey, CMYK and
    YCCK (as zune-jpeg lays those out): openoesis' pixels exactly."""
    width, height, px = pixels(fixture(name), ".jpg")
    assert (width, height) == (w, h)
    assert hashlib.md5(px).hexdigest() == md5


def test_jpeg_progressive_with_restarts():
    """zune-jpeg 0.4 (openoesis) fails on progressive files with restart intervals; they are
    read here (the same pixels as the baseline file of the same image)."""
    px = pixels(fixture("ycc420_progressive_restart_37x23.jpg"), ".jpg")[2]
    assert hashlib.md5(px).hexdigest() == "67959342d543fba25d01a816f046c164"


def test_jpeg_rgb_is_rejected():
    """Adobe transform 0 with three components (RGB): zune-jpeg has no RGB to RGBA path."""
    assert pixels(fixture("adobe_rgb_37x23.jpg"), ".jpg") is None


def test_jpeg_progressive():
    w, h, px = pixels(fixture("progressive.jpg"), ".jpg")
    assert (w, h) == (16, 16)
    left, right = px[(5 * 16 + 2) * 4:][:4], px[(5 * 16 + 13) * 4:][:4]
    assert left[0] > 200 and left[2] < 50 and right[2] > 200 and right[0] < 50, (left, right)


def test_jpeg_grey():
    w, h, px = pixels(fixture("grey.jpg"), ".jpg")
    top, bottom = px[(1 * 16 + 4) * 4:][:4], px[(14 * 16 + 4) * 4:][:4]
    assert top[0] == top[1] == top[2] and top[0] > 200 and bottom[0] < 50 and top[3] == 255


def test_jpeg_bad_data():
    assert jpeg.checkType(b"\xff\xd8\xff\xe0") == 1 and jpeg.checkType(b"\xff\xd8\xfe\0") == 0
    assert pixels(b"\xff\xd8\xff\xe0" + bytes(20), ".jpg") is None
    assert pixels(b"\xff\xd8\xff\xe0" + bytes(20), ".jpeg") is None


def test_jpeg_idct_dc_only():
    """A block with only DC: (dc + 4 + 1024) >> 3 everywhere, as zune-jpeg's shortcut."""
    import numpy as np
    blocks = np.zeros((3, 8, 8), np.int32)
    blocks[:, 0, 0] = [-1024, 37, 1016]
    out = jpeg.idct(blocks)
    for i, dc in enumerate([-1024, 37, 1016]):
        assert (out[i] == min(max((dc + 4 + 1024) >> 3, 0), 255)).all()


def test_jpeg_upsampling_edges():
    """zune-jpeg's horizontal triangle filter: the first output is the first sample, the last
    two are (3 in[n-2] + in[n-1] + 2) >> 2 and in[n-1]."""
    import numpy as np
    out = jpeg.upsampleH(np.array([[0, 100, 200, 40]], np.int32))
    # interior: (3 in[i] + in[i -+ 1] + 2) >> 2; the second-to-last uses in[n-2] as the near one
    assert out.tolist() == [[0, 25, 75, 125, 175, 160, (3 * 200 + 40 + 2) >> 2, 40]]
    v = jpeg.upsampleV(np.array([[0], [100]], np.int32))
    assert v[:, 0].tolist() == [0, 25, 75, 100]


# --- BMP -----------------------------------------------------------------------------------

def bmp_(w, h, bits, body, palette=(), compression=0):
    off = 0x36 + 4 * len(palette)
    head = struct.pack("<2sIHHI", b"BM", off + len(body), 0, 0, off)
    head += struct.pack("<IiiHHIIiiII", 40, w, h, 1, bits, compression, 0, 0, 0, len(palette), 0)
    data = head + b"".join(bytes([b, g, r, 0]) for r, g, b in palette) + body
    return data + bytes(max(0, 0x39 - len(data)))


def test_bmp_type_check():
    assert bmp.checkType(bmp_(1, 1, 24, bytes(4))) == 1
    assert bmp.checkType(bmp_(1, 1, 32, bytes(4), compression=3)) == 0   # bitfields
    assert bmp.checkType(bmp_(1, 1, 8, bytes(4), compression=2)) == 0
    assert bmp.checkType(bmp_(1, 1, 4, bytes(4), compression=2)) == 1
    assert bmp.checkType(bmp_(1, 1, 2, bytes(4))) == 0
    assert bmp.checkType(bmp_(1, 1, 24, bytes(4))[:0x38]) == 0


def test_bmp_true_colour():
    # 24-bit 2x2, bottom-up, rows padded to 8 bytes
    body = bytes([1, 2, 3, 4, 5, 6, 0, 0, 7, 8, 9, 10, 11, 12, 0, 0])
    assert pixels(bmp_(2, 2, 24, body), ".bmp") == (2, 2, bytes([9, 8, 7, 255, 12, 11, 10, 255, 3, 2, 1, 255, 6, 5, 4, 255]))
    # 32-bit: the fourth byte is ignored
    assert pixels(bmp_(1, 1, 32, bytes([1, 2, 3, 4])), ".bmp")[2] == bytes([3, 2, 1, 255])
    # 16-bit X1R5G5B5 scaled by 255/31
    assert pixels(bmp_(2, 1, 16, struct.pack("<2H", 0x7FFF, 0x0421)), ".bmp")[2] == bytes([255] * 4 + [8, 8, 8, 255])
    # top-down (negative height) bitmaps are not read
    assert pixels(bmp_(1, -1, 24, bytes(4)), ".bmp") is None


def test_bmp_palettes_and_rle():
    pal = [(255, 0, 0), (0, 255, 0), (0, 0, 255)]
    assert pixels(bmp_(3, 1, 8, bytes([2, 1, 0, 0]), pal), ".bmp")[2] == bytes([0, 0, 255, 255, 0, 255, 0, 255, 255, 0, 0, 255])
    assert pixels(bmp_(2, 1, 1, bytes([0x40, 0, 0, 0]), pal[:2]), ".bmp")[2] == bytes([255, 0, 0, 255, 0, 255, 0, 255])
    # 4-bit, 16 wide: 8 bytes a row, which the engine's 8-byte realignment reads correctly
    rows = bytes([0x12] * 8) + bytes([0x21] * 8)
    w, h, px = pixels(bmp_(16, 2, 4, rows, pal), ".bmp")
    assert px[:8] == bytes([0, 0, 255, 255, 0, 255, 0, 255]) and px[64:72] == bytes([0, 255, 0, 255, 0, 0, 255, 255])
    # RLE8: run of 2 x colour 1, end of line, absolute run of 3, end of bitmap; the rest is colour 0
    rle8 = bytes([2, 1, 0, 0, 0, 3, 2, 1, 2, 0, 0, 1])
    assert pixels(bmp_(3, 2, 8, rle8, pal, 1), ".bmp")[2] == \
        bytes([0, 0, 255, 255, 0, 255, 0, 255, 0, 0, 255, 255]) + bytes([0, 255, 0, 255] * 2 + [255, 0, 0, 255])
    # RLE4: run of 3 alternating 1/2, delta (+0, +1), absolute 3 nibbles (clipped at the
    # row end), end
    rle4 = bytes([3, 0x12, 0, 2, 0, 1, 0, 3, 0x21, 0x20, 0, 1])
    px = pixels(bmp_(4, 2, 4, rle4, pal, 2), ".bmp")[2]
    assert px[16:32] == bytes([0, 255, 0, 255, 0, 0, 255, 255, 0, 255, 0, 255, 255, 0, 0, 255])
    assert px[:16] == bytes([255, 0, 0, 255] * 3 + [0, 0, 255, 255])


def test_bmp_odd_widths():
    """1-bit rows are max(1, width / 8) bytes rounded up to 4 (bmp.rs: a 12-wide row is 4
    bytes, its last 4 pixels read from the row's second byte); 4-bit rows realign to 8."""
    pal = [(0, 0, 0), (255, 255, 255)]
    body = bytes([0xFF, 0x0F, 0, 0]) + bytes([0x00, 0xF0, 0, 0])
    w, h, px = pixels(bmp_(12, 2, 1, body, pal), ".bmp")
    top = px[:48][0::4]       # the second row in the file
    bottom = px[48:][0::4]
    assert list(bottom) == [255] * 8 + [0] * 4 and list(top) == [0] * 8 + [255] * 4


# --- TGA -----------------------------------------------------------------------------------

def tga_(kind, w, h, bits, body, desc=0, cmap=b"", cmapLen=0, cmapBits=0):
    return struct.pack("<BBBHHBHHHHBB", 0, 1 if cmap else 0, kind, 0, cmapLen, cmapBits, 0, 0, w, h, bits, desc) + cmap + body


def test_tga_type_check():
    assert tga.checkType(tga_(2, 1, 1, 32, bytes(4))) == 1
    assert tga.checkType(tga_(2, 2, 1, 32, bytes(4))) == 0     # short data
    assert tga.checkType(tga_(10, 2, 1, 32, bytes(4))) == 1    # RLE: not size checked
    assert tga.checkType(tga_(3, 1, 1, 8, bytes(1))) == 1
    assert tga.checkType(tga_(2, 1, 1, 15, bytes(2))) == 0


def test_tga_true_colour_and_grey():
    body = bytes([1, 2, 3, 4, 5, 6, 7, 8])
    assert pixels(tga_(2, 1, 2, 32, body), ".tga") == (1, 2, bytes([7, 6, 5, 8, 3, 2, 1, 4]))  # bottom-up
    assert pixels(tga_(2, 1, 2, 32, body, 0x20), ".tga")[2] == bytes([3, 2, 1, 4, 7, 6, 5, 8])
    assert pixels(tga_(2, 2, 1, 24, body[:6], 0x20), ".tga")[2] == bytes([3, 2, 1, 255, 6, 5, 4, 255])
    assert pixels(tga_(3, 2, 1, 8, bytes([9, 200]), 0x20), ".tga")[2] == bytes([9, 9, 9, 255, 200, 200, 200, 255])


def test_tga_16_bit_alpha():
    opaque = tga_(2, 2, 1, 16, struct.pack("<2H", 0x7C00, 0x03E0), 0x20)
    assert pixels(opaque, ".tga")[2] == bytes([255, 0, 0, 255, 0, 255, 0, 255])
    # once a pixel has the alpha bit, the bit is the alpha
    masked = tga_(2, 2, 1, 16, struct.pack("<2H", 0xFC00, 0x03E0), 0x20)
    assert pixels(masked, ".tga")[2] == bytes([255, 0, 0, 255, 0, 255, 0, 0])


def test_tga_colour_map_and_rle():
    cmap = bytes([i for e in range(256) for i in (e, 255 - e, 7)])
    assert pixels(tga_(1, 2, 1, 8, bytes([1, 254]), 0x20, cmap, 256, 24), ".tga")[2] == \
        bytes([7, 254, 1, 255, 7, 1, 254, 255])
    # RLE: a run of 2 and a raw packet of 1, 32-bit
    rle = bytes([0x81, 1, 2, 3, 4, 0x00, 5, 6, 7, 8])
    assert pixels(tga_(10, 3, 1, 32, rle, 0x20), ".tga")[2] == bytes([3, 2, 1, 4, 3, 2, 1, 4, 7, 6, 5, 8])
    # runs wrap rows
    rle = bytes([0x83, 9, 9, 9])
    assert pixels(tga_(10, 2, 2, 24, rle), ".tga")[2] == bytes([9, 9, 9, 255] * 4)
    # pixels past the end of the data stay 0
    assert pixels(tga_(10, 2, 1, 24, bytes([0x00, 1, 2, 3])), ".tga")[2] == bytes([3, 2, 1, 255, 0, 0, 0, 0])


def test_tga_writer_round_trip():
    rgba = bytes(range(16))
    out = bytes(rapi.imageGetTGAFromRGBA32(rgba, 2, 2))
    assert pixels(out, ".tga") == (2, 2, rgba)


# --- GIF -----------------------------------------------------------------------------------

def test_gif_animated_fixture():
    data = fixture("anim.gif")
    assert gif.checkType(data) == 1 and gif.checkType(b"GIF90a\0") == 0
    w, h, frames = gif.decode(data)
    assert (w, h) == (4, 4) and [d for _, d in frames] == [20, 30]
    red, blue, green = bytes([255, 0, 0, 255]), bytes([0, 0, 255, 255]), bytes([0, 255, 0, 255])
    # frame 0 (interlaced): red with a blue pixel at (1, 3) (as ImageMagick reads it too)
    assert bytes(frames[0][0]) == red * 13 + blue + red * 2
    # frame 1: green columns 0-1, transparent elsewhere -> disposal 2: background colour, alpha 0
    assert bytes(frames[1][0]) == (green * 2 + bytes([255, 0, 0, 0]) * 2) * 4
    # -gifnoalpha
    assert all(bytes(f)[3::4] == bytes([255] * 16) for f, _ in gif.decode(data, True)[2])
    # the built-in reader gives the first frame
    assert pixels(data, ".gif") == (4, 4, bytes(frames[0][0]))


def lzwEncode(indices, minSize):
    """A plain GIF LZW encoder (a clear code first, no table resets) for the tests."""
    clear, end = 1 << minSize, (1 << minSize) + 1
    table = {bytes([i]): i for i in range(clear)}
    size, nextCode = minSize + 1, end + 1
    codes = [(clear, size)]
    cur = b""
    for i in indices:
        nxt = cur + bytes([i])
        if nxt in table:
            cur = nxt
            continue
        codes.append((table[cur], size))
        if nextCode < 4096:
            table[nxt] = nextCode
            nextCode += 1
            if nextCode - 1 == (1 << size) and size < 12:
                size += 1
        cur = bytes([i])
    codes.append((table[cur], size))
    codes.append((end, size))
    acc = bits = 0
    out = bytearray()
    for code, n in codes:
        acc |= code << bits
        bits += n
        while bits >= 8:
            out.append(acc & 255)
            acc >>= 8
            bits -= 8
    if bits:
        out.append(acc)
    return bytes(out)


def test_gif_lzw_long_stream():
    """A frame long enough for the code size to grow to 12 bits."""
    rng = random.Random(3)
    w, h = 97, 61
    indices = bytes(rng.randrange(16) for _ in range(w * h))
    stream = lzwEncode(indices, 4)
    blocks = b"".join(bytes([len(stream[i:i + 255])]) + stream[i:i + 255] for i in range(0, len(stream), 255)) + b"\0"
    pal = bytes(range(48))
    data = b"GIF89a" + struct.pack("<HHBBB", w, h, 0x83, 0, 0) + pal.ljust(48, b"\0")
    data += b"\x2c" + struct.pack("<HHHHB", 0, 0, w, h, 0) + b"\x04" + blocks + b"\x3b"
    sw, sh, frames = gif.decode(data)
    expect = b"".join(pal[i * 3:i * 3 + 3] + b"\xff" for i in indices)
    assert (sw, sh) == (w, h) and bytes(frames[0][0]) == expect and frames[0][1] == 10


def test_gif_truncated():
    with pytest.raises(ValueError):
        gif.decode(b"GIF89a" + struct.pack("<HHBBB", 4, 4, 0, 0, 0) + b"\x2c" + struct.pack("<HHHHB", 0, 0, 4, 4, 0) + b"\x02\x01\x44\x00")


# --- through the textures module -------------------------------------------------------

@pytest.mark.parametrize("ext", [".png", ".bmp", ".tga"])
def test_builtin_writers_read_back(tmp_path, ext):
    rgba = bytes([220, 20, 20, 255, 20, 20, 220, 255] * 8)
    path = str(tmp_path / ("t" + ext))
    assert textures.writeRGBA(path, rgba, 4, 4)
    t = textures.loadFile(path)
    assert (t.width, t.height) == (4, 4) and bytes(t.pixelData) == rgba


def test_openoesis_plugin_decoders():
    """openoesis' plugin.pngDecode / jpegDecode / gifDecode / bmpDecode / tgaDecode, for
    plugins written for openoesis."""
    from openoesis import plugin
    data = textures.encodePNG(bytes([1, 2, 3, 4]), 1, 1)
    assert plugin.pngDecode(data) == (1, 1, bytearray([1, 2, 3, 4]))
    with pytest.raises(RuntimeError):
        plugin.pngDecode(b"\x89PNG\r\n\x1a\n" + bytes(30))
    with pytest.raises(RuntimeError):
        plugin.jpegDecode(b"\xff\xd8\xff\xe0" + bytes(20))
    assert plugin.jpegDecode(fixture("grey.jpg"))[:2] == (16, 16)
    assert [d for _, d in plugin.gifDecode(fixture("anim.gif"), False)[2]] == [20, 30]
    assert plugin.bmpDecode(bmp_(1, -1, 24, bytes(4))) is None
    assert plugin.tgaDecode(tga_(2, 1, 1, 32, bytes([1, 2, 3, 4]))) == (1, 1, bytearray([3, 2, 1, 4]))
    assert plugin.pngTransIndex() is None
    try:
        rapi.setPreviewOption("pngTransIndex", "-1")
        assert plugin.pngTransIndex() == -1
    finally:
        rapi.this.previewOptions.pop("pngTransIndex", None)
