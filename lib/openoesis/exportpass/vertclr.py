"""-vertclr (noesis.dll 180123aa0 line 1371).

Near the end of each model's pass, every mesh without vertex colours gets them: RGBA
(1.0, 1.0, 1.0, 1.0) on every vertex (float, the engine's +0x580 colour list). Meshes with
colours keep them.

Ported unchanged from openoesis' python/openoesis/exportpass/vertclr.py (same results).
"""
import numpy as np

from openoesis.exportpass import _engine as E

#: "-vertclr - forces vertex color chunks into all meshes."
OPTIONS = {"-vertclr": False}


def apply(ctx):
    for mdl in ctx.models:
        for mesh in getattr(mdl, "meshes", None) or []:
            colors = E.getArray(mesh, "colors")
            if colors is not None and len(colors):
                continue
            p = E.getArray(mesh, "positions")
            E.setArray(mesh, "colors", np.ones((0 if p is None else len(p), 4), np.float32))
