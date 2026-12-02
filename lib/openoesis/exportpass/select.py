"""-noanims, -modelindex #, -nogeo, -noskel: what of the models reaches the writer.

In the engine's model pass (noesis.dll 180123aa0):
- -noanims (+0xbe5, line 727) skips the animation write of each model (its anim writer, or
  the default one when the format has none). Here writers read the animations from the
  models (mdl.anims, and exporter.exportAnims), so they are taken off.
- -modelindex # (handler 18003c360: "%s parameter accepted.", atoi into +0x1d5) picks the
  model whose animations are written (line 728) and the one model the writer gets (the end
  of 180123aa0); out of range: "WARNING: modelindex %i is out of range. Range is 0-%i." (the
  model count as the top of the range, as the engine prints it) and nothing is written.
- -nogeo (+0xbe6, line 956) skips the model write; the animation writes above still happen.
- -noskel (+0x1bf) is read by the writers themselves (1800ab3f0, 1800ac0c0, 1800ddda0,
  1800ec770, 1800efca0): no vertex weights or bones. Here the step drops the bones, the
  vertex weights and the (bone) animations before any writer.
"""
import numpy as np

OPTIONS = {"-noanims": False, "-modelindex": True, "-nogeo": False, "-noskel": False}
NOTES = {
    "-noanims": "on export: the models' animations are dropped",
    "-nogeo": "on export: no model is written",
    "-noskel": "on export, for every writer: bones, weights and animations dropped",
}


def atoi(text):
    """C atoi: the leading integer, 0 without one (wrapping as a 32-bit int)."""
    import re

    m = re.match(r"\s*([+-]?\d+)", text or "")
    if not m:
        return 0
    v = int(m.group(1)) & 0xFFFFFFFF
    return v - (1 << 32) if v & 0x80000000 else v


def dropWeights(mesh):
    from openoesis.model import DATA

    d = mesh.__dict__
    native = d.get(DATA)
    if native is not None and "weights" not in d:
        native["boneIndices"] = None
        native["boneWeights"] = None
    else:
        mesh.weights = []


def apply(ctx):
    opts, log = ctx.opts, ctx.log
    if "-noanims" in opts:
        for mdl in ctx.models:
            if getattr(mdl, "anims", None):
                mdl.setAnims([])
    if "-noskel" in opts:
        for mdl in ctx.models:
            mdl.setBones([])
            mdl.setAnims([])
            for mesh in list(getattr(mdl, "meshes", None) or []):
                dropWeights(mesh)
    if "-modelindex" in opts:
        log("-modelindex parameter accepted.\n")
        index = atoi(opts["-modelindex"])
        if 0 <= index < len(ctx.models):
            ctx.models = [ctx.models[index]]
        else:
            log("WARNING: modelindex %i is out of range. Range is 0-%i.\n" % (index, len(ctx.models)))
            ctx.models = []
    if "-nogeo" in opts:
        ctx.models = []
