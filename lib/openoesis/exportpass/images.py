"""-imgresz, -imgcrop, -imgcropio, -imgcroplr, -imgcroprect, -imgmcut, -imgbicubic: the image
operations of the export pass (noesis.dll 180123aa0 lines 773-920, before the model's textures
are written by 18010f1d0).

The handlers (180041330 resize, 180040f70 / 180041060 / 180041150 crop, 180041240 crop rect,
180041410 median cut) parse their numbers with atoi and append {kind, a, b, c, d} to one list
(DAT_180666500 + 0xe1f) in command-line order. When the list isn't empty (18010fdb0), every
texture of the model's texture list is converted to RGBA32 (180107450; a texture that can't be
skips the pass) and the operations run on it in order:
- resize (kind 0): "Performing resize: %ix%i to %ix%i", Noesis_ResampleImageBilinear
  (180023b40), which resamples bicubic instead with -imgbicubic (0xe27), continuity 0;
- crop (kinds 1-3): "Performing crop: %ix%i to %ix%i", Noesis64.exe 14004b5a0 with mode 0 for
  -imgcrop (centred: (w - nw) / 2, (h - nh) / 2, C division), 1 for -imgcropio (from the
  origin), 2 for -imgcroplr (from the lower right: w - nw, h - nh); pixels outside the source
  are 0 (transparent black). Noesis' help says -imgcrop crops "from upper left"; the engine
  centres;
- crop rect (kind 4): x0 y0 x1 y1, the same copy from (x0, y0) at (x1 - x0) x (y1 - y0), no
  message; an empty rect logs "Error: Crop rect resulted in no pixels: %i x %i" and leaves the
  image;
- median cut (kind 5): "Performing cut: %i colors", Image_GetMedianCut (18002b940) with
  stride 4 and alpha; nothing for a count below 1.
The texture then holds the result as RGBA32 with mipCount 0 and NTEXFLAG_CUBEMAP cleared (its
HDR and palette data stay, as in the engine; palette indices given for another size are mapped
again from the pixels when a writer asks for them, openoesis.imageopts). With -texexsel only
the selected model's textures (the first, as openoesis.texexport) are processed.

Image conversions go through the same pass in the engine (the loaded image is a texture list
written by the image type's writer, 180050460), so exporter.exportTextures runs processTextures
too.

Ported from openoesis' python/openoesis/exportpass/images.py. The resamplers are rapi's
(rapi/imageops.py, engine-matched like openoesis' Rust ones), the median cut rapi.imageMedianCut
(rapi/palette.py, a port of openoesis-core's palette.rs); results match openoesis byte for byte.

Differences (as openoesis): the option table keeps one entry per option, so a repeated option
applies once (with its last numbers) in the place it was first given; Noesis applies each occurrence. A
texture several models share is processed once (the engine processes each model's list). A
resize to a size below 1 is skipped (the engine makes an invalid texture). rapi.imageResample
doesn't follow -imgbicubic (Noesis_ResampleImageBilinear does, for every caller).
"""
import numpy as np

import rapi
from openoesis import imageopts, previewopts
from util import textures as tex

# kind of each operation (the handler's first word), in the order Noesis lists the options
OPS = {"-imgresz": 0, "-imgcrop": 1, "-imgcropio": 2, "-imgcroplr": 3, "-imgcroprect": 4, "-imgmcut": 5}
OPTIONS = {"-imgresz": 2, "-imgcrop": 2, "-imgcropio": 2, "-imgcroplr": 2, "-imgcroprect": 4,
           "-imgbicubic": False, "-imgmcut": True}
NOTES = {o: "on export and image conversion; a repeated option applies once" for o in OPS}
NOTES["-imgbicubic"] = "the export's -imgresz (rapi.imageResample ignores it)"

NOESISTEX_RGBA32 = 1
NTEXFLAG_CUBEMAP = 0x100


def operations(opts):
    """[(kind, numbers)] of the image operations in `opts`, in order."""
    out = []
    for name, arg in opts.items():
        if name not in OPS:
            continue
        args = arg if isinstance(arg, tuple) else (arg,)
        out.append((OPS[name], [previewopts.strtol(a) for a in args]))
    return out


def _cdiv2(v):
    """v / 2 in C (truncating)."""
    return int(v / 2) if v < 0 else v // 2


def crop(rgba, w, h, nw, nh, x0, y0):
    """nw x nh pixels of the w x h image from (x0, y0); outside the source 0 (14004b5a0)."""
    src = np.frombuffer(rgba, np.uint8).reshape(h, w, 4)
    out = np.zeros((nh, nw, 4), np.uint8)
    sx0, sy0 = max(x0, 0), max(y0, 0)
    sx1, sy1 = min(x0 + nw, w), min(y0 + nh, h)
    if sx0 < sx1 and sy0 < sy1:
        out[sy0 - y0:sy1 - y0, sx0 - x0:sx1 - x0] = src[sy0:sy1, sx0:sx1]
    return out.tobytes()


def cropOrigin(mode, w, h, nw, nh):
    """Where 14004b5a0 starts reading: mode 1 the origin, 2 the lower right, else centred."""
    if mode & 1:
        return 0, 0
    if mode & 2:
        return w - nw, h - nh
    return _cdiv2(w - nw), _cdiv2(h - nh)


def resample(rgba, w, h, nw, nh, bicubic):
    """Noesis_ResampleImageBilinear (180023b40): bicubic with -imgbicubic, continuity 0."""
    if bicubic:
        return bytes(rapi.imageResampleBicubic(rgba, w, h, nw, nh, 0.0))
    return bytes(rapi.imageResample(rgba, w, h, nw, nh))


def medianCut(rgba, w, h, colors):
    """Image_GetMedianCut (18002b940) with stride 4 and alpha; None for a count below 1."""
    if colors < 1:
        return None
    return bytes(rapi.imageMedianCut(rgba, 4, w, h, colors, 1))


def processTexture(texture, ops, bicubic, log):
    """Run the operations on one NoeTexture (in place). False when it has no RGBA32 form."""
    rgba = tex.toRGBA32(texture)
    if rgba is None:
        return False
    w, h = int(texture.width), int(texture.height)
    for kind, n in ops:
        if kind == 0:
            nw, nh = n
            log("Performing resize: %ix%i to %ix%i\n" % (w, h, nw, nh))
            if nw < 1 or nh < 1:
                continue
            rgba, w, h = resample(rgba, w, h, nw, nh, bicubic), nw, nh
        elif kind in (1, 2, 3):
            nw, nh = n
            log("Performing crop: %ix%i to %ix%i\n" % (w, h, nw, nh))
            if nw < 1 or nh < 1:
                continue
            mode = 2 if kind == 3 else int(kind == 2)
            rgba, w, h = crop(rgba, w, h, nw, nh, *cropOrigin(mode, w, h, nw, nh)), nw, nh
        elif kind == 4:
            x0, y0, x1, y1 = n
            nw, nh = x1 - x0, y1 - y0
            if nw > 0 and nh > 0:
                rgba, w, h = crop(rgba, w, h, nw, nh, x0, y0), nw, nh
            else:
                log("Error: Crop rect resulted in no pixels: %i x %i\n" % (nw, nh))
        elif kind == 5:
            log("Performing cut: %i colors\n" % n[0])
            cut = medianCut(rgba, w, h, n[0])
            if cut is not None:
                rgba = cut
    # a palette's indices stay for the size they were given for (imageopts.texPaletteIndices)
    if (w, h) != (texture.width, texture.height) and not hasattr(texture, imageopts.PALETTE_SIZE_ATTR):
        setattr(texture, imageopts.PALETTE_SIZE_ATTR, (int(texture.width), int(texture.height)))
    texture.width, texture.height = w, h
    texture.pixelData = bytes(rgba)
    texture.pixelType = NOESISTEX_RGBA32
    texture.mipCount = 0
    texture.flags = int(getattr(texture, "flags", 0) or 0) & ~NTEXFLAG_CUBEMAP
    return True


def processTextures(textures, opts, log):
    """The image operations of `opts` on every texture (each once). Returns how many changed."""
    ops = operations(opts)
    if not ops:
        return 0
    bicubic = "-imgbicubic" in opts
    done, count = set(), 0
    for texture in textures:
        if texture is None or id(texture) in done:
            continue
        done.add(id(texture))
        count += processTexture(texture, ops, bicubic, log)
    return count


def apply(ctx):
    texs = []
    for i, mdl in enumerate(ctx.models):
        # -texexsel: the selected model's textures only (the first, as openoesis.texexport)
        if "-texexsel" in ctx.opts and i != 0:
            continue
        mats = getattr(mdl, "modelMats", None)
        texs += list(getattr(mats, "texList", None) or []) if mats is not None else []
    processTextures(texs, ctx.opts, ctx.log)
