"""Writing what was loaded, as Noesis' export does: models with the output extension's
writeModel handler (after writing their textures next to the output, openoesis/texexport.py),
animations with a writeAnim handler, images with writeRGBA handlers or the built-in writers.
Ported from openoesis' app.py/host.py."""
import os
import sys

import inc_noesis
import noesis
import rapi


def applySharedModelFlags(mdl, flags):
    """Give writeModel what the format asked for with noesis.setTypeSharedModelFlags, as Noesis
    does when it translates the model for an exporter. Supported: NMSHAREDFL_FLATWEIGHTS, which
    fills each weighted mesh's flatWeightIdx/flatWeightVal through NoeMesh.setFlatWeights."""
    from openoesis import model

    if not flags & noesis.NMSHAREDFL_FLATWEIGHTS:
        return
    for mesh in mdl.meshes:
        a = model.meshArrays(mesh)
        idx, wts = a["boneIndices"], a["boneWeights"]
        if idx is None or wts is None or not len(idx):
            continue
        k = min(idx.shape[1], wts.shape[1])
        mesh.setFlatWeights(tuple(int(i) for i in idx[:, :k].ravel()),
                            tuple(float(w) for w in wts[:, :k].ravel()), k)


def _write(handler, method, args, path):
    bs = inc_noesis.NoeBitStream()
    previous = rapi.this.outputName, rapi.this.exporting
    rapi.this.outputName, rapi.this.exporting = os.path.abspath(path), True
    try:
        ok = method(*args, bs)
    finally:
        rapi.this.outputName, rapi.this.exporting = previous
    if ok:
        with open(path, "wb") as f:
            f.write(bs.getBuffer())
    return ok


def exportModels(models, outPath):
    """Write models with the output extension's writeModel handler; with several models the
    file names get an index. The writers get the meshes rpgeo would have built
    (openoesis.model.exportModel). Returns the handler, or None if none could write them."""
    from openoesis import exportpass, exportreport, model, texexport

    # the engine's model pass for exports (-scale, -rotate, -smoothnorm, ...; openoesis.exportpass)
    if canWriteModels(outPath):
        models = exportpass.run(models, sys.stdout.write)
    for handler in noesis.host.handlersFor(outPath):
        if handler.writeModel is None:
            continue
        # Noesis writes the models' textures next to the output first; the materials point at
        # those files while the models are written, then are restored
        changes = []
        texexport.exportModelTextures(models, outPath, handler, changes)
        exportreport.begin()
        try:
            stem, ext = os.path.splitext(outPath)
            for i, mdl in enumerate(models):
                path = outPath if len(models) == 1 else "%s%d%s" % (stem, i, ext)
                out = model.exportModel(mdl)
                applySharedModelFlags(out, handler.sharedModelFlags)
                if not _write(handler, handler.writeModel, (out,), path):
                    return None
        finally:
            for mat, attr, value in reversed(changes):
                setattr(mat, attr, value)
            line = exportreport.end(outPath)
        if line:
            print(line)
        return handler
    return None


def exportAnims(models, outPath):
    """Write the models' animations with the output extension's writeAnim handler (Noesis'
    "Additional animation output"). Returns the handler, or None."""
    anims = [a for m in models for a in (m.anims or [])]
    if not anims:
        return None
    for handler in noesis.host.handlersFor(outPath):
        if handler.writeAnim is not None and _write(handler, handler.writeAnim, (anims,), outPath):
            return handler
    return None


def exportTextures(textures, outPath):
    """Write textures with the output extension's writeRGBA handlers or the built-in writers;
    with several textures the file names get an index. The export pass' image operations
    (-imgresz, -imgcrop, -imgmcut, ...: openoesis.exportpass.images) apply first, as in Noesis'
    image conversions."""
    from openoesis.exportpass import images
    from util import textures as tex

    images.processTextures(textures, noesis.this.invokedOptions, sys.stdout.write)

    stem, ext = os.path.splitext(outPath)
    for i, texture in enumerate(textures):
        path = outPath if len(textures) == 1 else "%s%d%s" % (stem, i, ext)
        if not tex.saveTexture(path, texture):
            return False
    return True


def canWriteModels(path):
    return any(h.writeModel is not None for h in noesis.host.handlersFor(path))


def exportFile(models, textures, outPath):
    """Write what a file loaded to `outPath`: models (or, for an animation format, their
    animations), else textures. Returns a message and whether it worked."""
    if models:
        if canWriteModels(outPath):
            writer = exportModels(models, outPath)
            return ("Wrote %s with '%s'" % (outPath, writer.name), True) if writer else (
                "%s: the writer failed" % outPath, False)
        writer = exportAnims(models, outPath)
        if writer:
            return "Wrote %s with '%s'" % (outPath, writer.name), True
        return "%s: no plugin can write models or animations to this format" % outPath, False
    if textures:
        if exportTextures(textures, outPath):
            return "Wrote %s" % outPath, True
        return "%s: no writer for this image format" % outPath, False
    return "%s: nothing to write" % outPath, False
