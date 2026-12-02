"""Noesis' -edgewelder and -killdupfaces options of the export model pass (noesis.dll 180123aa0).

-edgewelder # (option 18003a350: atof, float32; the pass logs "Welding edges." and runs
1801092c0): in each mesh, for each vertex i in order, every other vertex j whose position is
nearer than # to i's current position (float32 |p_j - p_i| < #) takes i's position; each such
pair counts as a welded edge ("Welded %i edges.", the total over the model). Then each mesh with
normals gets them recomputed (1800f8fa0): per vertex the sum, in triangle order, of its
triangles' normalized Math_PlaneFromPoints normals, normalized.
  Positions only ever take another vertex's (original) position, and whether two positions
  are near never changes, so this works on the distinct positions and the pairs of them nearer
  than # (found with a grid), simulating the engine's loop only over vertices whose position
  has such a neighbour; the result is the engine's.

-killdupfaces (1800fb2f0, "Removed %i overlapping triangle(s).", the total over the model): in
each mesh, triangles with two equal indices are removed, and of triangles using the same three
vertices (in any order or winding) only the first is kept. (The engine also removes triangles
with two equal corner positions, but only in its decimation, which sets the flag around its
own call.)
"""
import numpy as np

from openoesis import meshdata, smoothnorm
from openoesis.meshdata import fromMesh

F32 = np.float32


# -edgewelder

def _length(d):
    """180071d80: sqrt(x*x + y*y + z*z) in float32."""
    d = d.astype(np.float32)
    return np.sqrt((d[:, 0] * d[:, 0] + d[:, 1] * d[:, 1] + d[:, 2] * d[:, 2]).astype(np.float32))


def _nearPairs(points, tol, batch=1 << 16):
    """(a, b) index pairs, a < b, of the points nearer than tol (float32 |a - b| < tol)."""
    n = len(points)
    if n < 2:
        return np.zeros(0, np.int64), np.zeros(0, np.int64)
    finite = np.all(np.isfinite(points), axis=1)
    idx = np.flatnonzero(finite)
    pts = points[idx].astype(np.float64)
    if not len(idx):
        return np.zeros(0, np.int64), np.zeros(0, np.int64)
    extent = float(np.max(pts.max(axis=0) - pts.min(axis=0)))
    cell = max(float(tol) * (1 + 1e-5), extent / 2 ** 20, 1e-30)
    cells = np.floor(pts / cell).astype(np.int64)
    lo = cells.min(axis=0) - 1
    dims = cells.max(axis=0) - lo + 2
    key = lambda c: ((c[:, 0] - lo[0]) * dims[1] + (c[:, 1] - lo[1])) * dims[2] + (c[:, 2] - lo[2])
    k = key(cells)
    order = np.argsort(k, kind="stable")
    sk = k[order]
    starts = np.flatnonzero(np.r_[True, sk[1:] != sk[:-1]])
    ukeys = sk[starts]
    counts = np.diff(np.r_[starts, len(sk)])
    A, B = [], []
    for s in range(0, len(idx), batch):
        base = k[s:s + batch]
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    q = base + (dx * dims[1] + dy) * dims[2] + dz
                    i = np.minimum(np.searchsorted(ukeys, q), len(ukeys) - 1)
                    hit = np.flatnonzero(ukeys[i] == q)
                    if not len(hit):
                        continue
                    ci = i[hit]
                    m = counts[ci]
                    vi = np.repeat(hit, m) + s
                    offs = np.arange(len(vi)) - np.repeat(np.cumsum(m) - m, m)
                    oj = order[np.repeat(starts[ci], m) + offs]
                    keep = vi < oj
                    vi, oj = vi[keep], oj[keep]
                    d = _length(points[idx[vi]] - points[idx[oj]])
                    near = d < tol
                    A.append(idx[vi[near]])
                    B.append(idx[oj[near]])
    if not A:
        return np.zeros(0, np.int64), np.zeros(0, np.int64)
    return np.concatenate(A), np.concatenate(B)


def weldPositions(pos, tol):
    """1801092c0's loop on one mesh's positions: (new positions, welded pair count)."""
    pos = np.asarray(pos, np.float32).reshape(-1, 3)
    n = len(pos)
    tol = F32(tol)
    if not n or not tol > 0:
        return pos, 0
    bits = np.ascontiguousarray(pos).view(np.uint32).reshape(-1, 3)
    ubits, inverse, mult = _uniqueRows(bits)
    upos = ubits.view(np.float32).reshape(-1, 3)
    a, b = _nearPairs(upos, tol)
    nu = len(upos)
    deg = np.bincount(np.r_[a, b], minlength=nu)
    # positions without a near neighbour never change: each of their m vertices welds the
    # other m - 1 (distance 0)
    lone = deg == 0
    count = int(np.sum(mult[lone].astype(np.int64) * (mult[lone] - 1)))
    if not len(a):
        return pos, count
    # connected groups of near positions; a group whose positions are all near each other
    # ends at the position of its first vertex (that vertex pulls in all the others), each of
    # its M vertices welding the other M - 1
    comp = _components(nu, a, b)
    size = np.bincount(comp, minlength=nu)
    edges = np.bincount(comp[a], minlength=nu)
    clique = edges * 2 == size * (size - 1)
    vcomp = comp[inverse]
    firstVert = np.full(nu, n, np.int64)
    np.minimum.at(firstVert, vcomp, np.arange(n))
    out = pos.copy()
    simple = clique[vcomp] & ~lone[inverse]
    out[simple] = pos[firstVert[vcomp[simple]]]
    m = np.bincount(vcomp[simple], minlength=nu).astype(np.int64)
    count += int(np.sum(m * (m - 1)))
    hard = ~clique[comp] & ~lone
    if not np.any(hard):
        return out, count
    # the other groups: the engine's loop, vertex by vertex, over the distinct positions
    keep = hard[a]
    a, b = a[keep], b[keep]
    src = np.r_[a, b]
    dst = np.r_[b, a]
    o = np.argsort(src, kind="stable")
    src, dst = src[o], dst[o]
    rowStart = np.searchsorted(src, np.arange(nu + 1))
    adjStart, adj = rowStart.tolist(), dst.tolist()
    parent = list(range(nu))
    occ = mult.tolist()

    def find(u):
        root = u
        while parent[root] != root:
            root = parent[root]
        while parent[u] != root:
            parent[u], u = root, parent[u]
        return root

    inv = inverse.tolist()
    verts = np.flatnonzero(hard[inverse]).tolist()
    for i in verts:
        s = find(inv[i])
        count += occ[s] - 1
        for t in adj[adjStart[s]:adjStart[s + 1]]:
            if occ[t]:
                count += occ[t]
                occ[s] += occ[t]
                occ[t] = 0
                parent[t] = s
    for i in verts:
        out[i] = upos[find(inv[i])]
    return out, count


def _components(n, a, b):
    """Connected component label (the smallest member) of each of n nodes with edges a-b."""
    label = np.arange(n)
    while True:
        m = np.minimum(label[a], label[b])
        new = label.copy()
        np.minimum.at(new, a, m)
        np.minimum.at(new, b, m)
        new = new[new]
        if np.array_equal(new, label):
            return label
        label = new


def _uniqueRows(rows):
    """np.unique(rows, axis=0, return_inverse=True, return_counts=True), faster."""
    o = np.lexsort(rows.T[::-1])
    sr = rows[o]
    new = np.r_[True, np.any(sr[1:] != sr[:-1], axis=1)]
    group = np.cumsum(new) - 1
    inverse = np.empty(len(rows), np.int64)
    inverse[o] = group
    return sr[new], inverse, np.bincount(group)


def vertexNormals(pos, tris):
    """1800f8fa0: per vertex the sum, in triangle order, of its triangles' normalized plane
    normals, normalized (zero without triangles)."""
    pos = np.asarray(pos, np.float32)
    tris = np.asarray(tris, np.int64).reshape(-1, 3)
    acc = np.zeros((len(pos), 3), np.float32)
    if len(tris):
        fn = smoothnorm.faceNormals(pos[tris[:, 0]], pos[tris[:, 1]], pos[tris[:, 2]])
        np.add.at(acc, tris.reshape(-1), np.repeat(fn, 3, axis=0))
    return smoothnorm.normalize(acc)


def weld(models, tol, log=None):
    """-edgewelder on the models."""
    tol = F32(tol)
    for mdl in models:
        total = 0
        if log:
            log("Welding edges.\n")
        for mesh in list(getattr(mdl, "meshes", None) or []):
            md = fromMesh(mesh)
            pos, n = weldPositions(md.pos, tol)
            total += n
            if n:
                meshdata.setPositions(mesh, pos)
            if md.nrm is not None and len(md.nrm):
                smoothnorm.setNormals(mesh, vertexNormals(pos, md.tris))
        if log:
            log("Welded %i edges.\n" % total)


# -killdupfaces

def killDupFaces(tris):
    """1800fb2f0 on one mesh's triangles ((t,3)): (kept triangles, removed count)."""
    tris = np.asarray(tris, np.int64).reshape(-1, 3)
    if not len(tris):
        return tris, 0
    a, b, c = tris[:, 0], tris[:, 1], tris[:, 2]
    ok = (a != b) & (a != c) & (b != c)
    s = np.sort(tris, axis=1)
    _, first = np.unique(s[ok], axis=0, return_index=True)
    keep = np.zeros(len(tris), bool)
    keep[np.flatnonzero(ok)[first]] = True
    return tris[keep], int(len(tris) - keep.sum())


def killDuplicateFaces(models, log=None):
    """-killdupfaces on the models."""
    for mdl in models:
        total = 0
        for mesh in list(getattr(mdl, "meshes", None) or []):
            md = fromMesh(mesh)
            kept, n = killDupFaces(md.tris)
            if n:
                meshdata.setTriangles(mesh, kept)
            total += n
        if log:
            log("Removed %i overlapping triangle(s).\n" % total)
