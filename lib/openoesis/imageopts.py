"""(As openoesis' python/openoesis/imageopts.py.)

-paltransindex #, -paltranscolor # # #: palette transparency, and the texture palette access
(Noesis_GetTexPalRgba, Noesis_GetTexPalIndicesRgba) that applies it.

The handlers (noesis.dll 180039d60, 180039dd0) parse with atoi and set an "on" byte and the
index (0xe64, 0xe65) or the colour, each component truncated to a byte (0xe69..0xe6c). No decoder
reads them: Noesis_GetTexPalRgba (18005d3f0) does, the palette a texture carries (its pPal,
from NoeTexture.setPaletteData through NoesisPython or a native loader) as RGBA32 for the
writers that keep a texture's palette: the GIF writer (gifimage.dll 180001290, always), the PNG
writer with -pngpal (18001e6b0) and two others (DeluxePaint in noesis_misc.dll, the sprite set
in 1800b92e0). noesis_py writes no GIFs and has neither of the other two, so only the PNG
writer with -pngpal reads it (util/textures.py). It builds max(colour count, minColors) entries
(zeros past the palette), RGB888 palettes with alpha 255, then makes the -paltransindex entry
(if inside the palette) and every entry of the -paltranscolor colour transparent (alpha 0). The
palette's own PALFL_TRANSPARENT_INDEX isn't applied.

Noesis_GetTexPalIndicesRgba (18005d5b0) adds the indices: the original 8-bit indices when the
texture still has the size they were given for, else the texture's RGBA32 mapped to the palette
(Noesis_ApplyPaletteRGBA, 180025090, over 256 entries).

NoesisPython (18000c430) takes a NoeTexture's palette when palColorData, palColorSize (3 or 4:
RGB888 or RGBA8888), palIndexData and palIndexSize (the index bits; only 8 is used as is) are
all set and both buffers non-empty; palFlags isn't read. The size the indices were given for
is the texture's at that point; the export pass' image operations record it in
PALETTE_SIZE_ATTR when they change the texture's size.
"""
import noesis

from openoesis import previewopts

OPTIONS = {"-paltransindex": True, "-paltranscolor": 3}
NOTES = {o: "palettes of textures written as PNG with -pngpal" for o in OPTIONS}

#: NoeTexture attribute with the (width, height) its palette indices were given for, when the
#: texture's size has changed since (openoesis.exportpass.images)
PALETTE_SIZE_ATTR = "_openoesisPaletteSize"


def _palette(texture):
    """(colour data, bytes per colour, colour count, index data, index bits) of a NoeTexture's
    palette as NoesisPython takes it, or None."""
    attrs = [getattr(texture, n, None) for n in ("palColorData", "palColorSize", "palIndexData", "palIndexSize")]
    if any(a is None for a in attrs):
        return None
    colors, colorSize, indices, indexSize = attrs
    try:
        colorSize, indexSize = int(colorSize), int(indexSize)
        colors, indices = bytes(colors), bytes(indices)
    except (TypeError, ValueError):
        return None
    if colorSize not in (3, 4) or not colors or not indices:
        return None
    return colors, colorSize, len(colors) // colorSize, indices, indexSize


def hasPalette(texture):
    return texture is not None and _palette(texture) is not None


def transparentIndex(opts=None):
    """The -paltransindex index, or None."""
    opts = noesis.this.invokedOptions if opts is None else opts
    return previewopts.strtol(opts["-paltransindex"]) if "-paltransindex" in opts else None


def transparentColor(opts=None):
    """The -paltranscolor (r, g, b), each truncated to a byte as the handler stores it, or None."""
    opts = noesis.this.invokedOptions if opts is None else opts
    arg = opts.get("-paltranscolor")
    if "-paltranscolor" not in opts or not isinstance(arg, tuple):
        return None
    return tuple(previewopts.strtol(a) & 0xFF for a in arg[:3])


def texPaletteRgba(texture, minColors=0):
    """Noesis_GetTexPalRgba: the texture's palette as RGBA32 bytes with max(colour count,
    minColors) entries, -paltransindex / -paltranscolor applied; None without a palette."""
    pal = _palette(texture) if texture is not None else None
    if pal is None or pal[2] < 1:
        return None
    colors, size, count = pal[:3]
    out = bytearray(max(count, minColors) * 4)
    for i in range(count):
        if size == 3:
            out[i * 4:i * 4 + 3] = colors[i * 3:i * 3 + 3]
            out[i * 4 + 3] = 0xFF
        else:
            out[i * 4:i * 4 + 4] = colors[i * 4:i * 4 + 4]
    index = transparentIndex()
    if index is not None and 0 <= index < count:
        out[index * 4 + 3] = 0
    color = transparentColor()
    if color is not None:
        for i in range(count):
            if tuple(out[i * 4:i * 4 + 3]) == color:
                out[i * 4 + 3] = 0
    return bytes(out)


def texPaletteIndices(texture, minColors=0):
    """Noesis_GetTexPalIndicesRgba: (palette as in texPaletteRgba, one 8-bit index per pixel),
    or None without a palette or RGBA32 pixels."""
    import rapi

    from util import textures

    pal = texPaletteRgba(texture, minColors)
    if pal is None:
        return None
    rgba = textures.toRGBA32(texture)
    if rgba is None:
        return None
    w, h = int(texture.width), int(texture.height)
    _, _, _, indices, bits = _palette(texture)
    size = getattr(texture, PALETTE_SIZE_ATTR, (w, h))
    if bits == 8 and tuple(size) == (w, h):
        return pal, indices[:w * h].ljust(w * h, b"\0")
    # Noesis_ApplyPaletteRGBA over the first 256 entries
    table = pal[:256 * 4].ljust(256 * 4, b"\0")
    return pal, bytes(rapi.imageApplyPalette(rgba, w, h, table, 256))
