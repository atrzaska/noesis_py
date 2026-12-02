"""openoesis' extension API for format plugins (the subset noesis_py has).

A plugin should use the official API wherever it has an equivalent and this module only for
the rest; a plugin importing it does not load in real Noesis. See openoesis'
python/openoesis/plugin.py for the full API.

- Mesh data: meshArrays(mesh), numpy arrays of a NoeMesh's vertex data.
- Keyframes: setKeyArrays(kb, rotation=(times, quats), translation=..., scale=...) and
  keyArrays(kb, "rotation"|"translation"|"scale") -> (times, values) or None.
- Materials: defaultMaterial(name), the NoeMaterial Noesis makes for a default engine material.
- Animation: Skeleton, KeyFramedAnim, FrameMatAnim, which sample a model's animations into
  bone matrices per frame.
- Material sidecar: materialSidecar(matList, texList) -> dict, applyMaterialSidecar(dict,
  matList, texList); MaterialEncoder/MaterialDecoder.
- Export report: reportLosses(mdl, kept), reportUnrepresented(feature, count=1,
  unit="materials"); the export prints one summary line.
- leftHandedPreference(): Noesis_GetLeftHandedPreference (setPreviewOption("swapHandedness")).
- builtinOption(name): a Noesis built-in command-line option a writer reads (openoesis/
  fmtopts.py: -ddsnohdr, -pngpal), None when not given.
- getTextureBeingWritten(): the NoeTexture whose pixels a writeRGBA handler is writing, or None.
- Texture palettes (openoesis/imageopts.py): texPaletteRgba(tex, minColors) and
  texPaletteIndices(tex, minColors), as Noesis_GetTexPalRgba / Noesis_GetTexPalIndicesRgba:
  the palette a NoeTexture carries (setPaletteData) with -paltransindex / -paltranscolor
  applied, and its 8-bit indices.
- Image decoders (util/imagecodecs, numpy ports of openoesis' Rust ones, the same pixels):
  pngDecode(data, transIndex=-1), jpegDecode(data), gifDecode(data, noAlpha) -> (width, height,
  [(rgba, delay), ...]) raise RuntimeError on bad data; bmpDecode(data), tgaDecode(data) return
  None for headers the engine rejects. pngTransIndex(): setPreviewOption("pngtransindex"), None
  when off.
Not here (openoesis-only): the other native codecs (jpegEncode, gifEncode, icoDecode,
fbxParse, ...), ddsAti2NoNormalize.
"""
from openoesis.anim import FrameMatAnim, KeyFramedAnim, Skeleton
from openoesis.model import engineMaterial as defaultMaterial
from openoesis.model import keyArrays, meshArrays, setKeyArrays
from openoesis.sidecar import MaterialDecoder, MaterialEncoder, applyMaterialSidecar, materialSidecar

__all__ = ["meshArrays", "setKeyArrays", "keyArrays", "defaultMaterial", "Skeleton", "KeyFramedAnim", "FrameMatAnim",
           "MaterialEncoder", "MaterialDecoder", "materialSidecar", "applyMaterialSidecar", "reportUnrepresented",
           "reportLosses", "leftHandedPreference", "builtinOption", "getTextureBeingWritten", "texPaletteRgba",
           "texPaletteIndices", "pngDecode", "jpegDecode", "gifDecode", "bmpDecode", "tgaDecode", "pngTransIndex"]


def reportUnrepresented(feature, count=1, unit="materials"):
    """A writer's note that the format can't hold `feature` of the model being exported, for
    `count` `unit` (materials, meshes, ...); the export prints one line summing them up."""
    from openoesis import exportreport

    exportreport.report(feature, count, unit)


def reportLosses(mdl, kept):
    """Reports every feature of `mdl` (materials, meshes, skeleton, animations) the writer
    doesn't keep: `kept` names those it does (openoesis/exportreport.py has the keys)."""
    from openoesis import exportreport

    exportreport.reportLosses(mdl, kept)


def leftHandedPreference():
    """Noesis_GetLeftHandedPreference: setPreviewOption("swapHandedness") (noesis_py has no
    preferences dialog)."""
    import rapi

    for name, value in rapi.this.previewOptions.items():
        if name.lower() == "swaphandedness":
            try:
                return int(str(value).strip() or "0") != 0
            except ValueError:
                return False
    return False


def builtinOption(name):
    """A Noesis built-in option of the image writers (openoesis/fmtopts.py) as given on the
    command line: its argument, True for a flag, None when not given."""
    import noesis

    from openoesis import fmtopts

    if name not in fmtopts.OPTIONS or not fmtopts.invoked(name):
        return None
    arg = noesis.this.invokedOptions[name]
    return True if arg is None else arg


def getTextureBeingWritten():
    """The NoeTexture whose pixels the writeRGBA handler being called is writing (a model's
    texture on export, an image conversion, noesis.saveImageRGBA), or None."""
    from util import textures

    return textures.textureBeingWritten()


def texPaletteRgba(tex, minColors=0):
    """Noesis_GetTexPalRgba: the palette the NoeTexture carries (setPaletteData) as RGBA32 bytes
    of max(colour count, minColors) entries, -paltransindex / -paltranscolor applied; None
    without one."""
    from openoesis import imageopts

    return imageopts.texPaletteRgba(tex, minColors)


def texPaletteIndices(tex, minColors=0):
    """Noesis_GetTexPalIndicesRgba: (texPaletteRgba, one 8-bit index per pixel), or None."""
    from openoesis import imageopts

    return imageopts.texPaletteIndices(tex, minColors)


def _codec(name):
    import importlib
    return importlib.import_module("util.imagecodecs." + name)


def pngTransIndex():
    """setPreviewOption("pngtransindex"): the palette index decoded as transparent, None when
    off (any call turns it on, so "-1" matches no index)."""
    import rapi
    from NoesisPreviewOptions import canonical
    if not any(canonical(k) == "pngtransindex" for k in getattr(rapi.this, "previewOptions", {})):
        return None
    from util import textures
    return textures.pngTransIndex()


def _raising(decode, *args):
    try:
        return decode(*args)
    except (ValueError, IndexError, KeyError) as e:
        raise RuntimeError(str(e))


def pngDecode(data, transIndex=-1):
    """(width, height, RGBA32 bytearray) of PNG data; RuntimeError when it can't be read."""
    return _raising(_codec("png").decode, data, transIndex)


def jpegDecode(data):
    """(width, height, RGBA32 bytearray) of JPEG data; RuntimeError when it can't be read."""
    return _raising(_codec("jpeg").decode, data)


def gifDecode(data, noAlpha=False):
    """(screen width, screen height, [(RGBA32 bytearray, delay in centiseconds), ...])."""
    return _raising(_codec("gif").decode, data, noAlpha)


def bmpDecode(data):
    """(width, height, RGBA32 bytearray) of a BMP, None for sizes the engine can't hold."""
    return _codec("bmp").decode(data)


def tgaDecode(data):
    """(width, height, RGBA32 bytearray) of a TGA, None for headers the engine rejects."""
    return _codec("tga").decode(data)
