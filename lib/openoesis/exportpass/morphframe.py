"""-morphframe # (noesis.dll 180123aa0 line 210, 180109090).

The handler (18003a520) logs "Force morph frame: %i." with its atoi. At the start of each
model's pass, every mesh with more morph frames than # has its positions replaced by frame
#'s positions, and its normals by frame #'s normals (both only when the mesh and the frame
have them); replacing the normals drops the mesh's tangents (the engine clears them, to make
new ones later in the pass). A negative # reads outside the engine's frame list; openoesis
does nothing then.

Ported unchanged from openoesis' python/openoesis/exportpass/morphframe.py (same results).
"""
from openoesis.exportpass import _engine as E

#: "-morphframe # - replace static geo with morph frame #."
OPTIONS = {"-morphframe": True}


def apply(ctx):
    frame = E.atoi(ctx.opts["-morphframe"])
    ctx.log("Force morph frame: %i.\n" % frame)
    if frame < 0:
        return
    for mdl in ctx.models:
        for mesh in getattr(mdl, "meshes", None) or []:
            morphs = E.getMorphs(mesh)
            if frame >= len(morphs):
                continue
            p, n = morphs[frame]
            if p is not None and E.getArray(mesh, "positions") is not None:
                E.setArray(mesh, "positions", p)
            if n is not None and E.getArray(mesh, "normals") is not None:
                E.setArray(mesh, "normals", n)
                E.clearTangents(mesh)
