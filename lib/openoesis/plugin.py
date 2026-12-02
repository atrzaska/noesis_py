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
- ddsAti2NoNormalize(): whether ATI2/BC5 is decoded as plain red/green (setPreviewOption
  "ddsati2nonorm" or -ddsati2nonorm), for the DDS reader (plugins/fmt_dds.py).
- Texture palettes (openoesis/imageopts.py): texPaletteRgba(tex, minColors) and
  texPaletteIndices(tex, minColors), as Noesis_GetTexPalRgba / Noesis_GetTexPalIndicesRgba:
  the palette a NoeTexture carries (setPaletteData) with -paltransindex / -paltranscolor
  applied, and its 8-bit indices.
- glTF writer hot paths (openoesis' crates/openoesis-formats/src/gltf.rs, here in numpy with the
  same float32 results): gltfDecompose(mats), gltfReduceKeys(times, values, comps, slerp).
- Image decoders (util/imagecodecs, numpy ports of openoesis' Rust ones, the same pixels):
  pngDecode(data, transIndex=-1), jpegDecode(data), gifDecode(data, noAlpha) -> (width, height,
  [(rgba, delay), ...]) raise RuntimeError on bad data; bmpDecode(data), tgaDecode(data) return
  None for headers the engine rejects. pngTransIndex(): setPreviewOption("pngtransindex"), None
  when off.
Not here (openoesis-only): the other native codecs (jpegEncode, gifEncode, icoDecode,
fbxParse, ...).
"""
import numpy as np

from openoesis.anim import FrameMatAnim, KeyFramedAnim, Skeleton
from openoesis.model import engineMaterial as defaultMaterial
from openoesis.model import keyArrays, meshArrays, setKeyArrays
from openoesis.sidecar import MaterialDecoder, MaterialEncoder, applyMaterialSidecar, materialSidecar

__all__ = ["meshArrays", "setKeyArrays", "keyArrays", "defaultMaterial", "Skeleton", "KeyFramedAnim", "FrameMatAnim",
           "MaterialEncoder", "MaterialDecoder", "materialSidecar", "applyMaterialSidecar", "reportUnrepresented",
           "reportLosses", "leftHandedPreference", "builtinOption", "getTextureBeingWritten", "ddsAti2NoNormalize",
           "texPaletteRgba", "texPaletteIndices", "gltfDecompose", "gltfReduceKeys", "pngDecode", "jpegDecode",
           "gifDecode", "bmpDecode", "tgaDecode", "pngTransIndex"]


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


def ddsAti2NoNormalize():
    """Whether ATI2/BC5 is decoded as plain red/green (rapi.imageDecodeDXT flag 1), without
    deriving Z and renormalizing: setPreviewOption("ddsati2nonorm") during this load or export,
    or the -ddsati2nonorm command-line option (the engine's convertDxtExParams_t
    ati2NoNormalize)."""
    import noesis
    import rapi

    from NoesisPreviewOptions import snapshot, strtol

    return strtol(snapshot(rapi.this.previewOptions).get("ddsati2nonorm")) != 0 or \
        "-ddsati2nonorm" in noesis.this.invokedOptions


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


# --- glTF writer hot paths (openoesis_formats::gltf, noesis_misc.dll 18018c770) ---------------

_F = np.float32
_GLTF_EPS = _F(0.001)


def _floats(data):
    return np.frombuffer(memoryview(data).cast("B"), "<f4") if not isinstance(data, np.ndarray) \
        else np.ascontiguousarray(data, "<f4").ravel()


def gltfDecompose(mats):
    """Float32 data of 4x3 Noesis matrices (12 floats each) -> float32 bytes of translation (3),
    rotation (4) and scale (3) per matrix, as the glTF writer derives them: the rotation from
    the transposed matrix (Math_MatToQuat), the scale from the transposed matrix's row lengths
    (summed in double, rounded to float, square root in double, rounded to float)."""
    m = _floats(mats)
    m = m[:len(m) // 12 * 12].reshape(-1, 12)
    t = m[:, [0, 3, 6, 1, 4, 7, 2, 5, 8, 9, 10, 11]]
    out = np.empty((len(m), 10), _F)
    out[:, 0:3] = t[:, 9:12]
    with np.errstate(all="ignore"):
        # Math_MatToQuat: rows normalized (Math_VecNorm: unless zero length), then the branches
        r = t[:, :9].copy()
        for a in (0, 3, 6):
            x, y, z = r[:, a], r[:, a + 1], r[:, a + 2]
            length = np.sqrt(x * x + y * y + z * z)
            inv = _F(1.0) / length
            nz = length != 0.0
            r[:, a:a + 3] = np.where(nz[:, None], np.stack([x * inv, y * inv, z * inv], 1), r[:, a:a + 3])
        q = np.empty((len(m), 4), _F)
        one, two, quarter = _F(1.0), _F(2.0), _F(0.25)
        tr = r[:, 4] + r[:, 0] + r[:, 8]
        s = _F(0.5) / np.sqrt(tr + one)
        b0 = np.stack([(r[:, 5] - r[:, 7]) * s, (r[:, 6] - r[:, 2]) * s, (r[:, 1] - r[:, 3]) * s, quarter / s], 1)
        t1 = np.sqrt(((r[:, 0] + one) - r[:, 4]) - r[:, 8]) * two
        b1 = np.stack([t1 * quarter, (r[:, 3] + r[:, 1]) / t1, (r[:, 6] + r[:, 2]) / t1, (r[:, 5] - r[:, 7]) / t1], 1)
        t2 = np.sqrt(((r[:, 4] + one) - r[:, 0]) - r[:, 8]) * two
        b2 = np.stack([(r[:, 3] + r[:, 1]) / t2, t2 * quarter, (r[:, 7] + r[:, 5]) / t2, (r[:, 6] - r[:, 2]) / t2], 1)
        t3 = np.sqrt(((r[:, 8] + one) - r[:, 0]) - r[:, 4]) * two
        b3 = np.stack([(r[:, 6] + r[:, 2]) / t3, (r[:, 7] + r[:, 5]) / t3, t3 * quarter, (r[:, 1] - r[:, 3]) / t3], 1)
        c0 = ~(tr <= 0.0)
        c1 = ~c0 & ~((r[:, 0] <= r[:, 4]) | (r[:, 0] <= r[:, 8]))
        c2 = ~c0 & ~c1 & ~(r[:, 4] <= r[:, 8])
        q[:] = b3
        q[c2] = b2[c2]
        q[c1] = b1[c1]
        q[c0] = b0[c0]
        out[:, 3:7] = q
        d = t[:, :9].astype(np.float64).reshape(-1, 3, 3)
        sq = (d[:, :, 0] * d[:, :, 0] + d[:, :, 1] * d[:, :, 1] + d[:, :, 2] * d[:, :, 2]).astype(_F)
        out[:, 7:10] = np.sqrt(sq.astype(np.float64)).astype(_F)
    return out.tobytes()


def _gltfNear(a, b):
    return bool(np.all(np.abs(a - b) <= _GLTF_EPS))


def _gltfLerpTest(t0, t1, t2, v0, v1, v2):
    """FUN_18018c210: the middle key is within 0.001 of the lerp of its neighbours."""
    d = t2 - t0
    if d <= 0.0:
        return True
    f = (t1 - t0) / d
    with np.errstate(all="ignore"):
        return bool(np.all(np.abs(v0 + (v2 - v0) * f - v1) <= _GLTF_EPS))


def _gltfSlerpTest(t0, t1, t2, q0, q1, q2):
    """FUN_18018c350: the middle key is within 0.001 of the slerp of its neighbours."""
    from noesis import mathops

    d = t2 - t0
    if not d > 0.0:
        return True
    f = (t1 - t0) / d
    with np.errstate(all="ignore"):
        q = np.array(mathops.quatSlerp(list(q0), list(q2), f), _F)
        return bool(np.all(np.abs(q - q1) <= _GLTF_EPS))


def gltfReduceKeys(times, values, comps, slerp):
    """Float32 data of key times and values (`comps` per key) -> uint32 bytes of the indices of
    the keys left after dropping keys their neighbours interpolate to (lerp, or slerp for
    rotations) and the second of two equal keys, repeated until nothing changes
    (FUN_1801939e0/180193bf0)."""
    t = _floats(times)
    v = _floats(values)
    comps = int(comps)
    if comps <= 0 or len(v) != len(t) * comps or (slerp and comps != 4):
        raise RuntimeError("Bad params.")
    v = v.reshape(-1, comps)
    tl = list(t)  # float32 scalars
    vl = list(v)
    test = _gltfSlerpTest if slerp else _gltfLerpTest
    # The DLL walks the list with j and i = j - 1, deleting key i when the keys j - 2, i, j pass
    # the test; a pass is a compaction: each key is pushed after popping the last kept key if it
    # lies between the one before it and this key. Two keys left at the start of a pass: the
    # second goes if it is equal to the first.
    keys = list(range(len(tl)))
    while len(keys) >= 2:
        if len(keys) == 2:
            if _gltfNear(vl[keys[0]], vl[keys[1]]):
                keys = keys[:1]
            break
        changed = False
        kept = keys[:2]
        for c in keys[2:]:
            a, b = kept[-2], kept[-1]
            if test(tl[a], tl[b], tl[c], vl[a], vl[b], vl[c]):
                kept.pop()
                changed = True
            kept.append(c)
        keys = kept
        if not changed:
            break
    return np.array(keys, "<u4").tobytes()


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
