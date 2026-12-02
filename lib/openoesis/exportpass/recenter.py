"""-recenter (noesis.dll 180123aa0 line 1316, "Re-centering model.", 1801079a0).

For each model: the bounds of every mesh's positions (180075160: the first position, then
each smaller / larger component replaces the bound), centre = (max - min) * 0.5 + min; when a
component of the centre is at least 0.0001 from 0, the centre is subtracted from every
position and from the translation of the skeleton's (world) bone matrices. Morph frames and
animations are not moved. 32-bit float.

Ported unchanged from openoesis' python/openoesis/exportpass/recenter.py (same results).
"""
import numpy as np

from openoesis.exportpass import _engine as E

#: "-recenter - re-centers entire model."
OPTIONS = {"-recenter": False}

THRESHOLD = E.f32(9.9999997e-05)  # DAT_1801a6274


def bounds(points):
    """180075160 over the points in order: NaN only where the first point has one."""
    lo, hi = points[0].copy(), points[0].copy()
    if len(points) > 1:
        with np.errstate(invalid="ignore"):
            rlo, rhi = np.fmin.reduce(points[1:], axis=0), np.fmax.reduce(points[1:], axis=0)
            lo = np.where(rlo < lo, rlo, lo)
            hi = np.where(rhi > hi, rhi, hi)
    return lo.astype(np.float32), hi.astype(np.float32)


def center(points):
    lo, hi = bounds(points)
    return (hi - lo) * E.f32(0.5) + lo


def apply(ctx):
    for mdl in ctx.models:
        meshes = list(getattr(mdl, "meshes", None) or [])
        if not meshes:
            continue
        ctx.log("Re-centering model.\n")
        pos = [(m, E.getArray(m, "positions")) for m in meshes]
        pos = [(m, p) for m, p in pos if p is not None and len(p)]
        if not pos:
            continue
        c = center(np.concatenate([p for _, p in pos]))
        if not np.any(np.abs(c) >= THRESHOLD):
            continue
        for m, p in pos:
            E.setArray(m, "positions", p - c)
        for b in getattr(mdl, "bones", None) or []:
            mat = E.matFromNoe(b.getMatrix())
            mat[9:12] = mat[9:12] - c
            b.setMatrix(E.matToNoe(mat))
