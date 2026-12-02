"""Texture palettes and palette transparency (lib/openoesis/imageopts.py: -paltransindex,
-paltranscolor, Noesis_GetTexPalRgba / Noesis_GetTexPalIndicesRgba) and the writer options
(lib/openoesis/fmtopts.py: -pngpal, -ddsnohdr) of the built-in PNG and DDS writers (as
openoesis' tests/test_imageopts.py; noesis_py has no GIF writer)."""
import struct
import zlib

import noesis
import rapi
from inc_noesis import NoeTexture
import exporter
from NoesisApplication import parseOptions
from openoesis import imageopts, plugin
from openoesis.exportpass import images


def paletted(w=2, h=2, size=3):
    """A w x h RGBA32 texture of a 4-colour palette (RGB888 or RGBA8888) and its indices."""
    colours = [(255, 0, 0, 255), (0, 255, 0, 255), (0, 0, 255, 128), (9, 8, 7, 255)]
    indices = bytes(i % 4 for i in range(w * h))
    rgba = b"".join(bytes(colours[i]) for i in indices)
    t = NoeTexture("p", w, h, rgba, noesis.NOESISTEX_RGBA32)
    pal = b"".join(bytes(c[:size]) for c in colours)
    t.setPaletteData(pal, size, indices, 8, 0)
    return t


def options(clean_state, *tokens):
    opts, errors = parseOptions(list(tokens))
    assert not errors
    clean_state.invokedOptions.update(opts)


def entries(pal):
    return [tuple(pal[i:i + 4]) for i in range(0, len(pal), 4)]


def test_palette_rgba(clean_state):
    t = paletted()
    pal = plugin.texPaletteRgba(t, 6)
    assert entries(pal) == [(255, 0, 0, 255), (0, 255, 0, 255), (0, 0, 255, 255), (9, 8, 7, 255), (0, 0, 0, 0), (0, 0, 0, 0)]
    # RGBA8888 palettes keep their alpha; the colour count wins over a smaller minColors
    assert entries(plugin.texPaletteRgba(paletted(size=4), 2))[2] == (0, 0, 255, 128)
    # no palette, or not all four attributes / a colour size other than 3 or 4
    assert plugin.texPaletteRgba(NoeTexture("x", 1, 1, bytes(4))) is None
    t = paletted()
    t.palColorSize = 2
    assert plugin.texPaletteRgba(t) is None


def test_transparent_index_and_colour(clean_state):
    options(clean_state, "-paltransindex", "1")
    assert [e[3] for e in entries(plugin.texPaletteRgba(paletted()))] == [255, 0, 255, 255]
    # out of the palette: nothing
    options(clean_state, "-paltransindex", "4")
    assert [e[3] for e in entries(plugin.texPaletteRgba(paletted(), 8))][:4] == [255] * 4
    # the colour's components are truncated to bytes as the handler stores them
    clean_state.invokedOptions.clear()
    options(clean_state, "-paltranscolor", "265", "264", "7")
    assert imageopts.transparentColor() == (9, 8, 7)
    assert [e[3] for e in entries(plugin.texPaletteRgba(paletted()))] == [255, 255, 255, 0]


def test_indices_original_or_mapped(clean_state):
    t = paletted(4, 2)
    pal, idx = plugin.texPaletteIndices(t, 256)
    assert len(pal) == 256 * 4 and idx == bytes([0, 1, 2, 3, 0, 1, 2, 3])
    # once the export pass resized it, the pixels are mapped to the palette
    images.processTextures([t], {"-imgcropio": ("2", "1")}, lambda s: None)
    assert getattr(t, imageopts.PALETTE_SIZE_ATTR) == (4, 2)
    pal, idx = plugin.texPaletteIndices(t, 256)
    want = rapi.imageApplyPalette(t.pixelData, 2, 1, pal[:1024], 256)
    assert idx == bytes(want) == bytes([0, 1])


def chunks(png):
    out, i = [], 8
    while i < len(png):
        n = struct.unpack(">I", png[i:i + 4])[0]
        out.append((png[i + 4:i + 8], png[i + 8:i + 8 + n]))
        i += 12 + n
    return out


def test_pngpal_writes_a_paletted_png(clean_state, tmp_path):
    t = paletted(3, 2)
    out = str(tmp_path / "p.png")
    # without -pngpal: RGBA
    assert exporter.exportTextures([t], out)
    assert open(out, "rb").read()[25] == 6
    options(clean_state, "-pngpal", "-paltransindex", "0")
    assert exporter.exportTextures([t], out)
    png = open(out, "rb").read()
    c = dict(chunks(png))
    assert png[24:26] == bytes([8, 3])
    assert [k for k, _ in chunks(png)] == [b"IHDR", b"PLTE", b"tRNS", b"IDAT", b"IEND"]
    assert c[b"PLTE"][:12] == bytes([255, 0, 0, 0, 255, 0, 0, 0, 255, 9, 8, 7]) and len(c[b"PLTE"]) == 768
    # alpha up to the last entry that isn't opaque: index 0 made transparent, and the zeroed
    # entries past the palette's 4 colours
    assert c[b"tRNS"] == bytes([0, 255, 255, 255]) + bytes(252)
    # unfiltered rows of the original indices
    assert zlib.decompress(c[b"IDAT"]) == bytes([0, 0, 1, 2, 0, 3, 0, 1])
    # read back: index 0 transparent
    back = rapi.loadTexByHandler(png, ".png")
    assert bytes(rapi.imageGetTexRGBA(back))[:8] == bytes([255, 0, 0, 0, 0, 255, 0, 255])
    # a texture without palette data is written as RGBA
    assert exporter.exportTextures([NoeTexture("x", 1, 1, bytes(4))], out)
    assert open(out, "rb").read()[25] == 6


def test_ddsnohdr(clean_state, tmp_path):
    out = str(tmp_path / "h.dds")
    tex = NoeTexture("t", 1, 1, bytes([1, 2, 3, 4]), noesis.NOESISTEX_RGBA32)
    tex.setHDRData(bytearray(struct.pack("<3f", 0.25, 0.5, 1.0)), noesis.kNHDRTF_RGB_F96, 0)
    assert plugin.builtinOption("-ddsnohdr") is None
    # noesis_py's DDS writer never writes HDR data: the RGBA32 pixels, with or without the option
    assert noesis.saveImageRGBA(out, tex)
    data = open(out, "rb").read()
    assert data[84:88] == bytes(4) and data[128:] == bytes([1, 2, 3, 4])
    options(clean_state, "-ddsnohdr")
    assert plugin.builtinOption("-ddsnohdr") is True
    assert noesis.saveImageRGBA(out, tex)
    assert open(out, "rb").read() == data
