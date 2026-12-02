"""-flipax #, -flipuv, -flipuvidx #, -flipuv1m (noesis.dll 180123aa0, lines 1031-1220).

The handlers: -flipax (18003c490) stores atoi clamped to 0-3; -flipuv (18003f9d0) adds UV
channel 0 to the list of channels to flip ("Enabled UV flip."), refused when the list already
has one ("Warning: UV flips already specified, use -flipuvidx to flip more than one
channel."); -flipuvidx (18003fa70) adds its channel ("Flip UV set: %i"); -flipuv1m
(1800399f0) is a flag. Then, mesh by mesh:
- -flipax 1-3: the x, y or z of the positions, normals, morph positions and morph normals has
  its sign flipped, and every triangle's first and last corners are swapped;
- -rotate (the matrix of exportpass/transform.py): the normals and morph normals are rotated
  and normalized, so after -flipax (the positions were rotated before, at line 707);
- each listed UV channel (0 uvs, 1 lmUVs, 2-9 the extra sets; others are ignored) has its v
  replaced by -v, or 1 - v with -flipuv1m.

openoesis keeps one argument per option, so a single -flipuvidx channel: Noesis keeps every
-flipuvidx given.

Ported unchanged from openoesis' python/openoesis/exportpass/flip.py (same results).
"""
import numpy as np

from openoesis.exportpass import _engine as E
from openoesis.exportpass import transform

#: "-flipax # - flip pos/nrm on axis # where # is 1-3 (x-z)." "-flipuv - flips uv y
#: coordinate." "-flipuvidx # - flips uv y coordinate on channel #." "-flipuv1m - change uv flip
#: method."
OPTIONS = {"-flipax": True, "-flipuv": False, "-flipuvidx": True, "-flipuv1m": False}
NOTES = {"-flipuvidx": "on export; one channel (the last -flipuvidx given)"}


def uvChannels(opts, log=None):
    """The UV channels to flip, in the order the options were given."""
    out = []
    for name, arg in opts.items():
        if name == "-flipuv":
            if out:
                if log:
                    log("Warning: UV flips already specified, use -flipuvidx to flip more than one channel.\n")
                continue
            out.append(0)
            if log:
                log("Enabled UV flip.\n")
        elif name == "-flipuvidx":
            out.append(E.atoi(arg))
            if log:
                log("Flip UV set: %i\n" % out[-1])
    return out


def apply(ctx):
    axis = transform.flipAxis(ctx.opts)
    rot = transform.Transform(ctx.opts).rot
    channels = uvChannels(ctx.opts, ctx.log)
    oneMinus = "-flipuv1m" in ctx.opts
    for mdl in ctx.models:
        for mesh in getattr(mdl, "meshes", None) or []:
            if axis:
                flipMeshAxis(mesh, axis - 1)
                if rot is not None:
                    transform.rotateNormals([mesh], rot)
            for c in channels:
                flipUV(mesh, c, oneMinus)


def flipMeshAxis(mesh, a):
    def flip(v):
        if v is None or not len(v):
            return v
        v = v.copy()
        v[:, a] = -v[:, a]
        return v

    for name in ("positions", "normals"):
        v = E.getArray(mesh, name)
        if v is not None and len(v):
            E.setArray(mesh, name, flip(v))
    morphs = E.getMorphs(mesh)
    if morphs:
        E.setMorphs(mesh, [(flip(p), flip(n)) for p, n in morphs])
    tris = E.getTriangles(mesh)
    if len(tris):
        t = tris[:len(tris) // 3 * 3].reshape(-1, 3)
        tris[:len(t) * 3] = t[:, [2, 1, 0]].ravel()
        E.setTriangles(mesh, tris)


def flipUV(mesh, channel, oneMinus):
    if not 0 <= channel < 10:
        return
    uv = E.getUV(mesh, channel)
    if uv is None or not len(uv):
        return
    uv[:, 1] = (E.f32(1.0) - uv[:, 1]) if oneMinus else -uv[:, 1]
    E.setUV(mesh, channel, uv)
