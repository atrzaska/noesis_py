"""Texture loading and saving, as Noesis does it: through the registered image handlers
(loadRGBA / writeRGBA) first, then the image types Noesis reads and writes natively.

Built in here: reading PNG, JPEG, BMP, TGA and GIF (util/imagecodecs: ports of openoesis' PNG,
JPEG, BMP, TGA and GIF Image handlers, their type checks included; a GIF gives its first frame)
and DDS (DXT1/3/5, ATI1/2 and uncompressed, cube maps); writing PNG, TGA, BMP and DDS (RGBA32),
and with -pngpal a texture's palette as an 8-bit paletted PNG (encodePNGIndexed).
Everything ends up as NoeTexture (ported from openoesis' textures.py)."""
import os
import struct
import zlib


def _noesis():
    import noesis
    return noesis


def _handlersFor(path):
    return _noesis().host.handlersFor(path)


# --- conversions ---

def toRGBA32(texture):
    """RGBA32 bytes for a NoeTexture's top mip (the first face of a cube map), or None for
    unsupported pixel types."""
    import rapi

    noesis = _noesis()
    w, h, data, kind = texture.width, texture.height, texture.pixelData, texture.pixelType
    if data is None:
        return None
    if kind == noesis.NOESISTEX_RGBA32:
        return bytes(data[:w * h * 4])
    if kind == noesis.NOESISTEX_RGB24:
        return bytes(rapi.imageDecodeRaw(data, w, h, "r8g8b8"))
    if kind in (noesis.NOESISTEX_DXT1, noesis.NOESISTEX_DXT3, noesis.NOESISTEX_DXT5,
                noesis.FOURCC_DXT1, noesis.FOURCC_DXT3, noesis.FOURCC_DXT5, noesis.FOURCC_ATI1,
                noesis.FOURCC_ATI2):
        return bytes(rapi.imageDecodeDXT(data, w, h, kind))
    return None


# --- reading ---

def loadByHandler(data, ext):
    """Like rapi.loadTexByHandler: the first image handler for `ext` that accepts the data,
    else the built-in reader for the extension; None when nothing reads it."""
    for handler in _handlersFor("x" + ext):
        if handler.loadRGBA is None:
            continue
        if handler.checkType is not None and not handler.checkType(data):
            continue
        textures = []
        if handler.loadRGBA(data, textures) and textures:
            return textures[0]
    return builtinRead(data, ext)


BUILTIN_READ = (".png", ".jpg", ".jpeg", ".bmp", ".tga", ".gif", ".dds")


def builtinRead(data, ext):
    ext = ext.lower()
    if ext not in BUILTIN_READ:
        return None
    try:
        if ext == ".dds" or bytes(data[:4]) == b"DDS ":
            return readDDS(data)
        image = decodeImage(data, ext)
    except Exception:
        return None
    if image is None:
        return None
    import inc_noesis
    width, height, rgba = image
    return inc_noesis.NoeTexture("", width, height, rgba, _noesis().NOESISTEX_RGBA32)


def pngTransIndex():
    """setPreviewOption("pngtransindex"): the palette index the PNG reader makes transparent,
    -1 when off (any call turns it on, so "-1" matches none)."""
    import rapi
    from NoesisPreviewOptions import canonical, strtol
    for key, value in getattr(rapi.this, "previewOptions", {}).items():
        if canonical(key) == "pngtransindex":
            return strtol(value)
    return -1


def decodeImage(data, ext):
    """(width, height, RGBA32 bytearray) of a PNG, JPEG, BMP, TGA or GIF (its first frame) that
    the type's handler accepts, else None."""
    from util.imagecodecs import bmp, gif, jpeg, png, tga

    if ext == ".png":
        return png.decode(data, pngTransIndex()) if png.checkType(data) else None
    if ext in (".jpg", ".jpeg"):
        return jpeg.decode(data) if jpeg.checkType(data) else None
    if ext == ".bmp":
        return bmp.decode(data) if bmp.checkType(data) else None
    if ext == ".tga":
        return tga.decode(data) if tga.checkType(data) else None
    if ext == ".gif" and gif.checkType(data):
        width, height, frames = gif.decode(data)
        return (width, height, frames[0][0]) if frames else None
    return None


DDSD_MIPMAPCOUNT = 0x20000
DDPF_ALPHAPIXELS, DDPF_FOURCC, DDPF_RGB, DDPF_LUMINANCE = 0x1, 0x4, 0x40, 0x20000
DDSCAPS2_CUBEMAP = 0x200


def _maskChannel(pixels, mask):
    import numpy as np
    if not mask:
        return None
    shift = (mask & -mask).bit_length() - 1
    bits = bin(mask).count("1")
    v = (pixels & mask) >> shift
    return ((v * 255 + ((1 << bits) - 1) // 2) // ((1 << bits) - 1)).astype(np.uint8)


def readDDS(data):
    """A DDS file as a NoeTexture: DXT1/3/5 stay compressed (NOESISTEX_DXT*), everything else
    is decoded to RGBA32. Cube maps keep the top mip of each face, one after another, with
    NTEXFLAG_CUBEMAP."""
    import numpy as np

    import inc_noesis
    import rapi

    noesis = _noesis()
    data = bytes(data)
    if data[:4] != b"DDS " or len(data) < 128:
        return None
    (size, flags, height, width, pitch, depth, mips) = struct.unpack_from("<7I", data, 4)
    pfFlags, fourcc, bitCount, rMask, gMask, bMask, aMask = struct.unpack_from("<7I", data, 80)
    caps2 = struct.unpack_from("<I", data, 112)[0]
    mips = mips if flags & DDSD_MIPMAPCOUNT and mips else 1
    offset = 128
    if pfFlags & DDPF_FOURCC and fourcc == noesis.FOURCC_DX10:
        dxgi = struct.unpack_from("<I", data, 128)[0]
        offset += 20
        fourcc = {71: noesis.FOURCC_DXT1, 72: noesis.FOURCC_DXT1, 74: noesis.FOURCC_DXT3,
                  75: noesis.FOURCC_DXT3, 77: noesis.FOURCC_DXT5, 78: noesis.FOURCC_DXT5,
                  80: noesis.FOURCC_ATI1, 83: noesis.FOURCC_ATI2}.get(dxgi)
        if fourcc is None:
            if dxgi in (28, 29):  # R8G8B8A8_UNORM(_SRGB)
                pfFlags, bitCount, rMask, gMask, bMask, aMask = (DDPF_RGB | DDPF_ALPHAPIXELS, 32, 0xff,
                                                                 0xff00, 0xff0000, 0xff000000)
            elif dxgi in (87, 91):  # B8G8R8A8_UNORM(_SRGB)
                pfFlags, bitCount, rMask, gMask, bMask, aMask = (DDPF_RGB | DDPF_ALPHAPIXELS, 32, 0xff0000,
                                                                 0xff00, 0xff, 0xff000000)
            else:
                return None
    faces = 6 if caps2 & DDSCAPS2_CUBEMAP else 1
    compressed = pfFlags & DDPF_FOURCC
    if compressed:
        blockBytes = 8 if fourcc in (noesis.FOURCC_DXT1, noesis.FOURCC_ATI1) else 16
        if fourcc not in (noesis.FOURCC_DXT1, noesis.FOURCC_DXT3, noesis.FOURCC_DXT5, noesis.FOURCC_ATI1,
                          noesis.FOURCC_ATI2):
            return None

        def mipSize(w, h):
            return max(1, (w + 3) // 4) * max(1, (h + 3) // 4) * blockBytes
    else:
        bpp = bitCount // 8
        if bpp not in (1, 2, 3, 4):
            return None

        def mipSize(w, h):
            return w * h * bpp
    faceSize = sum(mipSize(max(1, width >> i), max(1, height >> i)) for i in range(mips))
    out = bytearray()
    kind = noesis.NOESISTEX_RGBA32
    for face in range(faces):
        top = data[offset + face * faceSize:offset + face * faceSize + mipSize(width, height)]
        if compressed:
            native = {noesis.FOURCC_DXT1: noesis.NOESISTEX_DXT1, noesis.FOURCC_DXT3: noesis.NOESISTEX_DXT3,
                      noesis.FOURCC_DXT5: noesis.NOESISTEX_DXT5}.get(fourcc)
            if native is not None:
                kind = native
                out += top
            else:
                out += rapi.imageDecodeDXT(top, width, height, fourcc)
        else:
            raw = np.frombuffer(top, dtype=np.uint8).reshape(-1, bpp)
            pixels = np.zeros(len(raw), dtype=np.uint64)
            for i in range(bpp):
                pixels |= raw[:, i].astype(np.uint64) << np.uint64(8 * i)
            rgba = np.empty((len(raw), 4), dtype=np.uint8)
            if pfFlags & DDPF_LUMINANCE and not pfFlags & DDPF_RGB:
                lum = _maskChannel(pixels, rMask or 0xff)
                rgba[:, 0] = rgba[:, 1] = rgba[:, 2] = lum
            else:
                for c, mask in enumerate((rMask, gMask, bMask)):
                    channel = _maskChannel(pixels, mask)
                    rgba[:, c] = 0 if channel is None else channel
            alpha = _maskChannel(pixels, aMask) if pfFlags & DDPF_ALPHAPIXELS or aMask else None
            rgba[:, 3] = 255 if alpha is None else alpha
            out += rgba.tobytes()
    texture = inc_noesis.NoeTexture("", width, height, out, kind)
    if faces == 6:
        texture.flags |= noesis.NTEXFLAG_CUBEMAP
    return texture


def candidateExtensions():
    """Extensions of the registered image readers, in registration order, then the built-in
    ones."""
    exts = [e for h in _noesis().plugins if h.loadRGBA for e in h.extensions]
    return list(dict.fromkeys(exts + list(BUILTIN_READ)))


def findExternal(name, directory):
    """Path of an image named `name` (with or without extension) in `directory`, or None."""
    base = os.path.join(directory, name.replace("\\", "/"))
    if os.path.splitext(base)[1] and os.path.isfile(base):
        return base
    stem = os.path.splitext(base)[0]
    for ext in candidateExtensions():
        for path in (base + ext, stem + ext):
            if os.path.isfile(path):
                return path
    return None


def loadExternal(name, directory):
    path = findExternal(name, directory)
    if path is None:
        return None
    with open(path, "rb") as f:
        texture = loadByHandler(f.read(), os.path.splitext(path)[1])
    if texture is not None:
        texture.name = name
    return texture


def loadFile(path):
    """First image in a file as a NoeTexture, or None."""
    if not os.path.isfile(path):
        return None
    with open(path, "rb") as f:
        texture = loadByHandler(f.read(), os.path.splitext(path)[1])
    if texture is not None and not texture.name:
        texture.name = os.path.basename(path)
    return texture


# --- writing ---

def encodePNG(rgba, width, height):
    """A PNG file of RGBA32 pixels (8-bit RGBA, every row with filter 0)."""
    stride = width * 4
    raw = bytearray()
    rgba = bytes(rgba)
    for y in range(height):
        raw.append(0)
        raw += rgba[y * stride:(y + 1) * stride]

    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xffffffff)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(raw), 6)) + chunk(b"IEND", b""))


def encodePNGIndexed(indices, width, height, palette):
    """The engine's paletted PNG (noesis.dll 180130ca0 with a palette, as the PNG writer uses it
    with -pngpal; openoesis-core filters.rs write_png_indexed): 8-bit indices, PLTE with the 256
    RGB entries of `palette` (RGBA32, at least 256 entries; missing ones are 0), tRNS with the
    alpha of every entry up to the last one that isn't 255 (none if all are), each row
    unfiltered (libpng's default for palette images), zlib level 1 with the default strategy,
    the stream fed row by row and cut into IDATs of 8 KiB as libpng 1.2.5 does. openoesis runs
    the engine's zlib 1.2.1 (ported); this uses Python's zlib, which gave the same bytes on the
    images checked (a zlib whose level-1 output differs would still give the same image)."""
    pal = bytes(palette[:256 * 4]).ljust(256 * 4, b"\0")
    plte = b"".join(pal[i * 4:i * 4 + 3] for i in range(256))
    alphas = pal[3::4]
    last = max((i for i in range(256) if alphas[i] != 0xFF), default=None)
    idx = bytes(indices[:width * height]).ljust(width * height, b"\0")
    z = zlib.compressobj(1, zlib.DEFLATED, 15, 8, zlib.Z_DEFAULT_STRATEGY)
    stream = b"".join(z.compress(b"\0" + idx[y * width:(y + 1) * width]) for y in range(height)) + z.flush()

    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xffffffff)

    out = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 3, 0, 0, 0))
    out += chunk(b"PLTE", plte)
    if last is not None:
        out += chunk(b"tRNS", alphas[:last + 1])
    for at in range(0, len(stream), 8192):
        out += chunk(b"IDAT", stream[at:at + 8192])
    return out + chunk(b"IEND", b"")


def encodePNGTexture(rgba, width, height):
    """The built-in PNG writer (18001e6b0): with -pngpal, the texture being written as a
    paletted PNG when it carries palette data and has the size being written
    (openoesis.imageopts.texPaletteIndices, -paltransindex / -paltranscolor applied); else RGBA."""
    from openoesis import plugin

    tex = textureBeingWritten()
    if plugin.builtinOption("-pngpal") and tex is not None and (tex.width, tex.height) == (width, height):
        pal = plugin.texPaletteIndices(tex, 256)
        if pal is not None:
            return encodePNGIndexed(pal[1], width, height, pal[0])
    return encodePNG(rgba, width, height)


def encodeTGA(rgba, width, height):
    import rapi
    return bytes(rapi.imageGetTGAFromRGBA32(rgba, width, height))


def encodeBMP(rgba, width, height):
    """A 32-bit BGRA bottom-up BMP."""
    import numpy as np
    img = np.frombuffer(bytes(rgba[:width * height * 4]), dtype=np.uint8).reshape(height, width, 4)
    pixels = img[::-1, :, [2, 1, 0, 3]].tobytes()
    header = struct.pack("<2sIHHI", b"BM", 54 + len(pixels), 0, 0, 54)
    info = struct.pack("<IiiHHIIiiII", 40, width, height, 1, 32, 0, len(pixels), 2835, 2835, 0, 0)
    return header + info + pixels


def encodeDDS(rgba, width, height):
    """An uncompressed 32-bit DDS (A8R8G8B8 masks over RGBA bytes: A8B8G8R8)."""
    header = struct.pack("<4s7I44x", b"DDS ", 124, 0x100f, height, width, width * 4, 0, 1)
    pf = struct.pack("<8I", 32, DDPF_RGB | DDPF_ALPHAPIXELS, 0, 32, 0xff, 0xff00, 0xff0000, 0xff000000)
    caps = struct.pack("<5I", 0x1000, 0, 0, 0, 0)
    return header + pf + caps + bytes(rgba[:width * height * 4])


BUILTIN_WRITE = {".png": encodePNGTexture, ".tga": encodeTGA, ".bmp": encodeBMP, ".dds": encodeDDS}


def hasWriter(path):
    lower = path.lower()
    return any(h.writeRGBA is not None for h in _handlersFor(path)) or any(
        lower.endswith(e) for e in BUILTIN_WRITE)


def writeRGBA(path, rgba, width, height):
    """Write RGBA32 pixels to `path` with the first writeRGBA handler for its extension that
    succeeds, else the built-in writer. Returns True on success."""
    import inc_noesis
    import rapi

    for handler in _handlersFor(path):
        if handler.writeRGBA is None:
            continue
        bs = inc_noesis.NoeBitStream()
        previous, rapi.this.outputName = rapi.this.outputName, os.path.abspath(path)
        previousExporting, rapi.this.exporting = rapi.this.exporting, True
        try:
            ok = handler.writeRGBA(bytearray(rgba), width, height, bs)
        finally:
            rapi.this.outputName, rapi.this.exporting = previous, previousExporting
        if ok:
            with open(path, "wb") as f:
                f.write(bs.getBuffer())
            return True
    encode = BUILTIN_WRITE.get(os.path.splitext(path)[1].lower())
    if encode is None:
        return False
    with open(path, "wb") as f:
        f.write(encode(rgba, width, height))
    return True


_beingWritten = []


def textureBeingWritten():
    """The NoeTexture saveTexture is writing (openoesis' plugin.getTextureBeingWritten), or
    None when the pixels being written aren't a texture's."""
    return _beingWritten[-1] if _beingWritten else None


def saveTexture(path, texture):
    rgba = toRGBA32(texture)
    if rgba is None:
        return False
    _beingWritten.append(texture)
    try:
        return writeRGBA(path, rgba, texture.width, texture.height)
    finally:
        _beingWritten.pop()
