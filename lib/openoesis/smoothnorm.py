"""Noesis' -smoothnorm # option: smooth vertex normals with # unit tolerance (as openoesis'
smoothnorm.py).

The option (noesis.dll 18003a070) sets a flag and the tolerance (atof; the block's default
0.1, 18003d3c0, is always replaced since the option needs its number). After a file has
loaded, the engine's model pass (180123aa0) logs "Generating smoothed normals." and runs
1800f9cb0 on the model's meshes:
- every mesh gets its bounds (1800f97a0): the positions and morph frame positions, each side
  moved out by 4.0;
- each vertex's normal (1800f9a00) is the sum, over the triangles of every mesh whose bounds
  overlap its mesh's (180075220, inclusive), in mesh then triangle order, of the triangle's
  Math_PlaneFromPoints normal (1800752b0, normalized) normalized again, for each triangle with
  a corner no further than the tolerance from the vertex; the sum is then normalized (a zero
  sum stays zero).
All of it in 32-bit float. The engine compares every vertex with every triangle; this finds
the corners near a vertex with a grid of tolerance-sized cells instead, with the same result.
"""
import numpy as np

import noesis

#: Noesis' built-in command-line options read here: name -> whether it takes an argument
#: ("-smoothnorm # - smooth vertex normals with # unit tolerance.")
OPTIONS = {"-smoothnorm": True}

BOUNDS_MARGIN = np.float32(4.0)
#: vertices handled per batch (bounds the candidate pair arrays)
BATCH = 1 << 16


def atof(text):
    """C atof: the longest leading float, 0.0 without one."""
    import re

    m = re.match(r"\s*([+-]?(?:\d+\.?\d*(?:[eE][+-]?\d+)?|\.\d+(?:[eE][+-]?\d+)?|inf(?:inity)?|nan))",
                 text or "", re.I)
    return float(m.group(1)) if m else 0.0


def tolerance():
    """The -smoothnorm tolerance of the current load, None when the option is not given."""
    invoked = noesis.this.invokedOptions
    if "-smoothnorm" not in invoked:
        return None
    return np.float32(atof(invoked["-smoothnorm"]))


def faceNormals(a, b, c):
    """Math_PlaneFromPoints(a, b, c) normals (1800752b0: cross of a - b and c - b, normalized
    with 180071cb0), normalized again, float32."""
    e1, e2 = (a - b).astype(np.float32), (c - b).astype(np.float32)
    n = np.stack([e1[:, 2] * e2[:, 1] - e1[:, 1] * e2[:, 2],
                  e1[:, 0] * e2[:, 2] - e2[:, 0] * e1[:, 2],
                  e2[:, 0] * e1[:, 1] - e1[:, 0] * e2[:, 1]], axis=1).astype(np.float32)
    return normalize(normalize(n))


def normalize(v):
    """180071cb0 per row: v * (1 / |v|), unchanged where |v| == 0."""
    v = np.asarray(v, np.float32)
    length = np.sqrt(v[:, 0] * v[:, 0] + v[:, 1] * v[:, 1] + v[:, 2] * v[:, 2])
    nz = length != 0
    inv = np.float32(1.0) / np.where(nz, length, np.float32(1.0))
    return np.where(nz[:, None], v * inv[:, None], v).astype(np.float32)


def bounds(positions, morphs=()):
    """1800f97a0: (min, max) of the positions and morph positions, moved out by 4.0; None for
    a mesh without vertices."""
    if not len(positions):
        return None
    pts = [np.asarray(positions, np.float32)] + [np.asarray(m, np.float32) for m in morphs if m is not None and len(m)]
    lo = np.min([p.min(axis=0) for p in pts], axis=0).astype(np.float32)
    hi = np.max([p.max(axis=0) for p in pts], axis=0).astype(np.float32)
    return lo - BOUNDS_MARGIN, hi + BOUNDS_MARGIN


def overlap(a, b):
    """180075220 on two bounds: they touch or overlap (no bounds: always)."""
    if a is None or b is None:
        return True
    return bool(np.all(b[0] <= a[1]) and np.all(a[0] <= b[1]))


def smoothNormals(meshes, tol):
    """The smoothed normals of `meshes`, a list of (positions (n,3), triangles (flat), morph
    positions list): one (n,3) float32 array per mesh."""
    tol = np.float32(tol)
    pos = [np.asarray(p, np.float32).reshape(-1, 3) for p, _, _ in meshes]
    tris = [np.asarray(t, np.int64).reshape(-1, 3) for _, t, _ in meshes]
    box = [bounds(p, m) for p, (_, _, m) in zip(pos, meshes)]
    # every triangle of every mesh in order: its mesh, corners and normal
    triMesh = np.concatenate([np.full(len(t), i, np.int64) for i, t in enumerate(tris)]) if tris else np.zeros(0, np.int64)
    corners = np.concatenate([p[t] for p, t in zip(pos, tris)]) if tris else np.zeros((0, 3, 3), np.float32)
    fn = faceNormals(corners[:, 0], corners[:, 1], corners[:, 2]) if len(corners) else np.zeros((0, 3), np.float32)
    touch = np.array([[overlap(a, b) for b in box] for a in box], bool).reshape(len(box), len(box))
    flat = corners.reshape(-1, 3)
    out = []
    if not tol >= 0 or not len(flat):
        # no corner can be near: every sum is zero (NaN tolerance: no comparison holds)
        return [np.zeros_like(p) for p in pos]
    # a little over the tolerance: a pair whose float32 distance passes is in a neighbour cell
    cell = float(tol) * (1 + 1e-5) if tol > 0 else 1.0
    grid = _Grid(flat, cell)
    nT = len(fn)
    for mi, p in enumerate(pos):
        # the result depends on the position only: work on each distinct one once
        uniq, inverse = np.unique(p, axis=0, return_inverse=True)
        inverse = inverse.reshape(-1)
        normals = np.zeros((len(uniq), 3), np.float32)
        for s in range(0, len(uniq), BATCH):
            v = uniq[s:s + BATCH]
            vi, ti = grid.near(v, tol)
            keep = touch[mi, triMesh[ti]]
            # once per (vertex, triangle), in triangle order (mesh then triangle)
            pair = np.unique(vi[keep] * nT + ti[keep])
            normals[s:s + BATCH] = normalize(_sumInOrder(len(v), pair // nT, fn[pair % nT]))
        out.append(normals[inverse])
    return out


class _Grid:
    """The triangle corners bucketed by cell (one int64 key per cell)."""

    def __init__(self, flat, cell):
        # at most 2**20 cells a side (the key fits in int64); larger cells only add candidates
        extent = float(np.max(flat.max(axis=0).astype(np.float64) - flat.min(axis=0)))
        if np.isfinite(cell) and np.isfinite(extent):
            cell = max(cell, extent / 2 ** 20)
        self.flat, self.cell = flat, cell
        keys = self.cells(flat)
        self.lo = keys.min(axis=0) - 1
        self.dims = keys.max(axis=0) - self.lo + 2
        k = self.key(keys)
        self.order = np.argsort(k, kind="stable")
        sk = k[self.order]
        self.starts = np.flatnonzero(np.r_[True, sk[1:] != sk[:-1]])
        self.ukeys = sk[self.starts]
        self.counts = np.diff(np.r_[self.starts, len(sk)])

    def cells(self, pts):
        return np.floor(pts.astype(np.float64) / self.cell).astype(np.int64)

    def key(self, cells):
        c = cells - self.lo
        return (c[:, 0] * self.dims[1] + c[:, 1]) * self.dims[2] + c[:, 2]

    def near(self, v, tol):
        """(vertex index, triangle index) for every corner within tol of a vertex of v."""
        vc = np.clip(self.cells(v), self.lo, self.lo + self.dims - 1)
        base = self.key(vc)
        vis, cis = [], []
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    q = base + (dx * self.dims[1] + dy) * self.dims[2] + dz
                    i = np.minimum(np.searchsorted(self.ukeys, q), len(self.ukeys) - 1)
                    hit = np.flatnonzero(self.ukeys[i] == q)
                    if not len(hit):
                        continue
                    ci = i[hit]
                    n = self.counts[ci]
                    vi = np.repeat(hit, n)
                    offs = np.arange(len(vi)) - np.repeat(np.cumsum(n) - n, n)
                    vis.append(vi)
                    cis.append(self.order[np.repeat(self.starts[ci], n) + offs])
        if not vis:
            return np.zeros(0, np.int64), np.zeros(0, np.int64)
        vi, ci = np.concatenate(vis), np.concatenate(cis)
        d = (v[vi] - self.flat[ci]).astype(np.float32)
        near = np.sqrt(d[:, 0] * d[:, 0] + d[:, 1] * d[:, 1] + d[:, 2] * d[:, 2]) <= tol
        return vi[near], ci[near] // 3


def _sumInOrder(n, rows, values):
    """Per row, the float32 running sum of its values in the given order (rows sorted)."""
    acc = np.zeros((n, 3), np.float32)
    if not len(rows):
        return acc
    first = np.r_[0, np.flatnonzero(rows[1:] != rows[:-1]) + 1]
    rank = np.arange(len(rows)) - np.repeat(first, np.diff(np.r_[first, len(rows)]))
    for r in range(int(rank.max()) + 1):
        sel = rank == r
        acc[rows[sel]] += values[sel]
    return acc


def apply(models, log=None):
    """Smooth the normals of every model when -smoothnorm is given (after a load)."""
    tol = tolerance()
    if tol is None or not models:
        return
    from openoesis import model as modelmod

    if log:
        log("Generating smoothed normals.\n")
    for mdl in models:
        meshes = list(getattr(mdl, "meshes", None) or [])
        arrays = [modelmod.meshArrays(m) for m in meshes]
        data = [(a["positions"] if a["positions"] is not None else np.zeros((0, 3), np.float32),
                 a["triangles"] if a["triangles"] is not None else np.zeros(0, np.uint32),
                 [p for p, _ in a["morphs"]]) for a in arrays]
        for mesh, normals in zip(meshes, smoothNormals(data, tol)):
            setNormals(mesh, normals)


def setNormals(mesh, normals):
    """Replace a NoeMesh's normals (the native arrays when the plugin left them lazy)."""
    import inc_noesis
    from openoesis.model import DATA

    d = mesh.__dict__
    native = d.get(DATA)
    if native is not None and "normals" not in d:
        native["normals"] = normals
    else:
        mesh.normals = [inc_noesis.NoeVec3(tuple(v)) for v in normals.tolist()]
