"""Noesis' model pass for exports and conversions (noesis.dll 180123aa0), as openoesis'
python/openoesis/exportpass.

The engine runs it only from its conversions (180050a50, 180050c20, 180051390) and the in-memory
export (180042ba0), never for the preview: exporter.exportModels runs it on the loaded models
before the writer. The built-in options it reads (-scale, -rotate, -recenter, -smoothnorm, ...) apply
to exports only.

Steps run in the engine's order (STEPS, with the line of the decompiled 180123aa0 where each is
read). Each is a module of this package with
  OPTIONS   {option: whether it takes an argument, or how many argument tokens}
  NOTES     optional {option: how openoesis applies it, for the options table}
  REPEAT    optional: options kept every time they are given (ctx.opts has a list of values)
  apply(ctx)  ctx.models: the NoeModels (a step may replace the list), ctx.opts: the invoked
              options ({name: argument or None}), ctx.log(text): the export log
A step does nothing unless one of its options was given. A step module that doesn't exist yet is
skipped.
"""
import importlib
import sys

import noesis

STEPS = (
    "morphframe",    # -morphframe (210)
    "bones",         # -renamebone, -brem, -brot, -bmoda (1801156a0, at the start of each model)
    "transform",     # -scale, -rotate, -posoffset (707-717), meshes, skeleton and animations
    "skelscale",     # -bakeposescale, -bakeanimscale, -removeskelscale (719-723)
    "select",        # -noanims (727), -modelindex (728), -nogeo (956), -noskel
    "anims",         # -loadanim, -loadanimsingle, -loadanimscale, -animfilter
    "images",        # -imgresz, -imgcrop*, -imgbicubic, -imgmcut (798)
    "flip",          # -flipax (1031), -flipuv, -flipuvidx (1148), -flipuv1m (1172)
    "split",         # -maxverts, -maxtris (1236), -maxbones, -maxvertweights
    "combine",       # -combinemeshes (1239)
    "weld",          # -edgewelder (1307)
    "recenter",      # -recenter (1316)
    "smoothnorm",    # -smoothnorm (1329)
    "killdupfaces",  # -killdupfaces (1358)
    "vertclr",       # -vertclr (1371)
)


def steps():
    out = []
    for name in STEPS:
        try:
            out.append(importlib.import_module(__name__ + "." + name))
        except ModuleNotFoundError as e:
            if e.name != __name__ + "." + name:
                raise
    return out


class Context:
    def __init__(self, models, opts, log):
        self.models, self.opts, self.log = models, opts, log


def run(models, log=None):
    """The models as the engine hands them to a writer: every step whose options were given,
    in order. Returns the (possibly new) list of models."""
    ctx = Context(list(models), dict(noesis.this.invokedOptions), log or sys.stdout.write)
    for step in steps():
        if any(o in ctx.opts for o in step.OPTIONS):
            step.apply(ctx)
    return ctx.models


def __getattr__(name):
    # OPTIONS / NOTES / REPEAT: every step's, for openoesis.builtin_options
    if name in ("OPTIONS", "NOTES"):
        out = {}
        for step in steps():
            out.update(getattr(step, name, {}))
        return out
    if name == "REPEAT":
        return set().union(*(getattr(step, "REPEAT", ()) for step in steps()))
    raise AttributeError(name)
