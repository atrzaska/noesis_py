"""Built-in options of the image writers (as openoesis' python/openoesis/fmtopts.py); the
writers read them through openoesis.plugin.builtinOption.

- -ddsnohdr (0xe4d, read by the DDS writer 180017c90): a texture's HDR data isn't written with
  a DX10 header. noesis_py's DDS writer (util/textures.encodeDDS) only writes RGBA32 and never
  writes HDR data, so the option is accepted and changes nothing (openoesis' fmt_dds writes the
  texture's own data, HDR as DX10, unless -ddsnohdr).
- -pngpal (0xe63, read by the PNG writer 18001e6b0): a texture with palette data of the size
  being written is written as an 8-bit paletted PNG (180130ca0: PLTE of 256 entries, tRNS up
  to the last entry that isn't opaque, unfiltered rows), its palette from
  Noesis_GetTexPalIndicesRgba (openoesis.imageopts, with -paltransindex / -paltranscolor)
  (util/textures.encodePNGIndexed). The sprite set writer (1800b92e0) reads it too; noesis_py
  doesn't have it.

-md2strips and -md2painskin (read by Noesis_GetOption, 18005a140) are for the MD2 writer of
quakemd2.dll, which noesis_py doesn't have, so they aren't accepted.
"""
import noesis

OPTIONS = {"-ddsnohdr": False, "-pngpal": False}
NOTES = {"-ddsnohdr": "accepted; the DDS writer never writes HDR data", "-pngpal": "PNG writer"}


def invoked(name):
    return name in noesis.this.invokedOptions
