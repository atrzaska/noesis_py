"""Noesis' mesh splitting and merging options of the export model pass (noesis.dll 180123aa0,
after the flips): -maxvertweights, -maxbones, -maxverts/-maxtris and -combinemeshes, in that
order.

-maxvertweights # (18010bc00, per mesh with a vertex over the limit; "%i weights trimmed."):
  each vertex with more than # weights keeps # of them (18010b830): the first # in order, then
  each later weight larger than the smallest kept one replaces it (the smallest: the first
  slot with the lowest weight, searched again from the replaced slot after each replacement).
  The kept weights then get (1 - their float32 sum) / # added to each. Vertices within the
  limit are left alone.
-maxbones # (180111740): every weighted mesh's triangles are sorted (MSVC qsort, 1800fe430) by
  the highest bone index of their corners' weights. If the model has at least # bones, each
  weighted mesh is cut into runs of triangles referencing at most # bones (a run ends before
  the triangle that would take it over; with # < 4 each triangle's second and third corner
  first get the first corner's first bone as their first bone), each run a new mesh
  (180110d50), the pieces in reverse order in place of the mesh. Then the model's meshes are
  merged (18010bea0, below, limited to # bones) and same-named meshes renamed
  "<name>_noebonesplit_<nnn>" (18010c3a0).
-maxverts #, -maxtris # (180111530): a mesh with more vertices or triangles than that is cut
  into runs of triangles with at most # vertices / # triangles (a run ends before the
  triangle that would take it over; a run always gets its first triangle), each a new mesh,
  in reverse order in place of the mesh; then same-named meshes are renamed
  "<name>_noegeosplit_<nnn>".
-combinemeshes (18010bea0, "Merging meshes."): each mesh in turn absorbs every later or
  earlier mesh not yet absorbed with the same material and name, the same vertex components
  (triangles, positions, normals, tangents, uvs, colors, lightmap uvs and lightmap, extra uv
  sets, weights), the same number of morph frames and no user streams; with -maxbones # and a
  skeleton, only while the two meshes' weights reference at most # distinct bones together.
  A merged mesh (18010a520) is the first one's vertices then the second's; it has no
  lightmap uvs, extra uv sets or morph frames (the engine does not carry them over).

Pieces of a split mesh (180110d50) hold the vertices their triangles use, in the order of
first use; they lose morph frames, and user streams when one of them is per vertex ("WARNING:
Discarding per-vertex user streams while splitting meshes."). Not ported: the engine's 16-bit
triangle indices (a merge past 65536 vertices wraps them in Noesis); the engine's lightmap
index, which split and merged meshes lose (openoesis keeps the lightmap material name); and
the engine's endless loop when a single triangle is over the -maxbones limit (openoesis gives
it a mesh of its own, as the engine does for the first triangle).
"""
import numpy as np

from openoesis import meshdata
from openoesis.meshdata import fromMesh, toMesh, subset, merge

F32 = np.float32


# -maxvertweights

def trimWeights(widx, wwt, wcnt, limit):
    """18010b830 on every vertex: (widx, wwt, wcnt) with at most `limit` weights per vertex,
    or None when no vertex has more."""
    over = wcnt > limit
    if not np.any(over):
        return None
    m = limit
    n, k = widx.shape
    oi = np.zeros((n, m), np.int32)
    ow = np.zeros((n, m), np.float32)
    w = min(k, m)
    oi[:, :w], ow[:, :w] = widx[:, :w], wwt[:, :w]
    cnt = np.minimum(wcnt, m).astype(np.int32)
    for count in np.unique(wcnt[over]).tolist():
        rows = np.flatnonzero(wcnt == count)
        si = widx[rows, :m].copy()
        sw = wwt[rows, :m].astype(np.float32)
        r = np.arange(len(rows))

        def lowest(start):
            cur = start.copy()
            for j in range(m):
                cur = np.where(sw[:, j] < sw[r, cur], j, cur)
            return cur

        cur = lowest(np.zeros(len(rows), np.int64))
        for j in range(m, count):
            wj = wwt[rows, j].astype(np.float32)
            rep = np.flatnonzero(wj > sw[r, cur])
            if not len(rep):
                continue
            sw[rep, cur[rep]] = wj[rep]
            si[rep, cur[rep]] = widx[rows[rep], j]
            again = lowest(cur)
            cur[rep] = again[rep]
        total = np.zeros(len(rows), np.float32)
        for j in range(m):
            total = (total + sw[:, j]).astype(np.float32)
        add = ((F32(1.0) - total).astype(np.float32) / F32(m)).astype(np.float32)
        sw = (add[:, None] + sw).astype(np.float32)
        oi[rows], ow[rows] = si, sw
    return oi, ow, cnt


def trimMeshWeights(mesh, limit, log=None):
    """-maxvertweights on one NoeMesh (18010bc00)."""
    md = fromMesh(mesh, globalBones=False)
    if md.wcnt is None or not md.hasWeights():
        return
    out = trimWeights(md.widx, md.wwt, md.wcnt, limit)
    if out is None:
        return
    if log:
        log("%i weights trimmed.\n" % (int(md.wcnt.sum()) - int(out[2].sum())))
    meshdata.setWeights(mesh, *out)


# MSVC qsort (the CRT's, used by 1800fe450)

CUTOFF = 8


def msvcQsort(keys):
    """The permutation MSVC's qsort applies to elements with these integer keys (compared as
    1800fe430 does). qsort is not stable: equal keys end in the order its partitioning and
    shortsort leave them."""
    a = list(keys)
    p = list(range(len(a)))
    num = len(a)
    if num < 2:
        return p
    lostk, histk = [], []
    lo, hi = 0, num - 1
    while True:
        size = hi - lo + 1
        if size <= CUTOFF:
            # shortsort: move the (first) largest to the end, repeatedly
            h = hi
            while h > lo:
                mx = lo
                for q in range(lo + 1, h + 1):
                    if a[q] > a[mx]:
                        mx = q
                if mx != h:
                    a[mx], a[h] = a[h], a[mx]
                    p[mx], p[h] = p[h], p[mx]
                h -= 1
        else:
            mid = lo + (size // 2)
            if a[lo] > a[mid]:
                a[lo], a[mid] = a[mid], a[lo]
                p[lo], p[mid] = p[mid], p[lo]
            if a[lo] > a[hi]:
                a[lo], a[hi] = a[hi], a[lo]
                p[lo], p[hi] = p[hi], p[lo]
            if a[mid] > a[hi]:
                a[mid], a[hi] = a[hi], a[mid]
                p[mid], p[hi] = p[hi], p[mid]
            loguy, higuy = lo, hi
            while True:
                if mid > loguy:
                    loguy += 1
                    while loguy < mid and a[loguy] <= a[mid]:
                        loguy += 1
                if mid <= loguy:
                    loguy += 1
                    while loguy <= hi and a[loguy] <= a[mid]:
                        loguy += 1
                higuy -= 1
                while higuy > mid and a[higuy] > a[mid]:
                    higuy -= 1
                if higuy < loguy:
                    break
                a[loguy], a[higuy] = a[higuy], a[loguy]
                p[loguy], p[higuy] = p[higuy], p[loguy]
                if mid == higuy:
                    mid = loguy
            higuy += 1
            if mid < higuy:
                higuy -= 1
                while higuy > mid and a[higuy] == a[mid]:
                    higuy -= 1
            if mid >= higuy:
                higuy -= 1
                while higuy > lo and a[higuy] == a[mid]:
                    higuy -= 1
            if higuy - lo >= hi - loguy:
                if lo < higuy:
                    lostk.append(lo)
                    histk.append(higuy)
                if loguy < hi:
                    lo = loguy
                    continue
            else:
                if loguy < hi:
                    lostk.append(loguy)
                    histk.append(hi)
                if lo < higuy:
                    hi = higuy
                    continue
        if not lostk:
            return p
        lo, hi = lostk.pop(), histk.pop()


# -maxbones

def triangleBoneKeys(md):
    """1800fe450's sort key: the highest bone index of each triangle's corners' weights (-1
    without any)."""
    k = md.widx.shape[1]
    valid = np.arange(k)[None, :] < md.wcnt[:, None]
    vmax = np.where(valid, md.widx, -1).max(axis=1) if k else np.full(len(md.wcnt), -1)
    vmax = np.maximum(vmax, -1)
    return vmax[md.tris].max(axis=1) if len(md.tris) else np.zeros(0, np.int64)


def _boneMasks(md):
    """Per vertex: the bones of its weights as a Python int bit mask (bit = rank of the bone
    among the mesh's bones), and the ranks array."""
    bones = md.boneSet()
    k = md.widx.shape[1]
    valid = np.arange(k)[None, :] < md.wcnt[:, None]
    ranks = np.where(valid, np.searchsorted(bones, md.widx), -1)
    chunks = max(1, (len(bones) + 63) // 64)
    vm = np.zeros((len(md.wcnt), chunks), np.uint64)
    for j in range(k):
        r = ranks[:, j]
        ok = r >= 0
        for c in range(chunks):
            sel = ok & (r // 64 == c)
            vm[sel, c] |= np.left_shift(np.uint64(1), (r[sel] % 64).astype(np.uint64))
    return vm, ranks


def _toInts(cols):
    acc = cols[:, 0].tolist()
    for c in range(1, cols.shape[1]):
        acc = [x | (y << (64 * c)) for x, y in zip(acc, cols[:, c].tolist())]
    return acc


def boneRuns(md, limit):
    """180111740's runs of triangles over one weighted mesh: [(start, end)] and, with limit < 4,
    the first-bone ranks of every vertex at each run's end (else None). Returns ([], None)
    when the mesh is not split."""
    nt = len(md.tris)
    vm, ranks = _boneMasks(md)
    runs = []
    start = 0
    u = 0
    if limit >= 4:
        tm = _toInts(vm[md.tris[:, 0]] | vm[md.tris[:, 1]] | vm[md.tris[:, 2]]) if nt else []
        t = 0
        while t < nt:
            nu = u | tm[t]
            if nu.bit_count() > limit:
                if t == start:
                    # one triangle over the limit: a mesh of its own (the engine does so for
                    # the first triangle; later it loops forever)
                    runs.append((start, t + 1))
                    start, u = t + 1, 0
                else:
                    runs.append((start, t))
                    start, u = t, 0
                    continue
            else:
                u = nu
            t += 1
        if not runs:
            return [], None
        if start < nt:
            runs.append((start, nt))
        return runs, None
    # limit < 4: each triangle's 2nd and 3rd corner take the 1st corner's first bone
    cnt = md.wcnt.tolist()
    first = ranks[:, 0].tolist() if ranks.shape[1] else [-1] * len(cnt)
    rest = vm.copy()
    if ranks.shape[1]:
        f = ranks[:, 0]
        ok = f >= 0
        for c in range(vm.shape[1]):
            sel = ok & (f // 64 == c)
            # drop the first entry's bit unless a later entry has the same bone
            rest[sel, c] &= ~np.left_shift(np.uint64(1), (f[sel] % 64).astype(np.uint64))
        for j in range(1, ranks.shape[1]):
            r = ranks[:, j]
            ok = r >= 0
            for c in range(vm.shape[1]):
                sel = ok & (r // 64 == c)
                rest[sel, c] |= np.left_shift(np.uint64(1), (r[sel] % 64).astype(np.uint64))
    rest = _toInts(rest)
    tris = md.tris.tolist()
    snaps = []

    def vmask(v):
        return rest[v] | (1 << first[v]) if cnt[v] > 0 and first[v] >= 0 else rest[v]

    def emit(s, e):
        runs.append((s, e))
        verts = np.unique(md.tris[s:e]).tolist()
        snaps.append(dict(zip(verts, [first[v] for v in verts])))

    t = 0
    while t < nt:
        a, b, c = tris[t]
        if cnt[a] > 0:
            if cnt[b] > 0:
                first[b] = first[a]
            if cnt[c] > 0:
                first[c] = first[a]
        nu = u | vmask(a) | vmask(b) | vmask(c)
        if nu.bit_count() > limit:
            if t == start:
                emit(start, t + 1)
                start, u = t + 1, 0
            else:
                emit(start, t)
                start, u = t, 0
                continue
        else:
            u = nu
        t += 1
    if runs and start < nt:
        emit(start, nt)
    return runs, (snaps, first)


def _setFirstBones(md, ranks):
    """Set the first bone of each weighted vertex from bone ranks (into md.boneSet())."""
    bones = md.boneSet()
    r = np.asarray(ranks, np.int64)
    ok = (md.wcnt > 0) & (r >= 0)
    md.widx = md.widx.copy()
    md.widx[ok, 0] = bones[r[ok]]


def boneSplitModel(meshes, limit, boneCount, log=None):
    """-maxbones on a model's mesh list (180111740); returns the new list."""
    mds = {}
    meshes = list(meshes)
    for i, mesh in enumerate(meshes):
        md = fromMesh(mesh)
        if not md.hasWeights() or not len(md.tris):
            continue
        perm = np.asarray(msvcQsort(triangleBoneKeys(md).tolist()), np.int64)
        if np.any(perm != np.arange(len(perm))):
            md.tris = md.tris[perm]
            meshdata.setTriangles(mesh, md.tris)
        mds[i] = md
    if not (boneCount > 0 and limit <= boneCount) or limit < 1:
        return meshes
    out = []
    for i, mesh in enumerate(meshes):
        md = mds.get(i)
        if md is None:
            out.append(mesh)
            continue
        runs, mutated = boneRuns(md, limit)
        if mutated is not None:
            # the weights as they were when each piece was cut (the engine copies them then)
            snaps, final = mutated
            bones = md.boneSet()
            pieces = []
            for (s, e), snap in zip(runs, snaps):
                piece = subset(md, md.tris[s:e], log)
                r = np.array([snap[v] for v in piece.source.tolist()], np.int64)
                ok = (piece.wcnt > 0) & (r >= 0)
                piece.widx = piece.widx.copy()
                piece.widx[ok, 0] = bones[r[ok]]
                pieces.append(piece)
            if not runs:
                _setFirstBones(md, final)
                out.append(toMesh(md))
                continue
        else:
            if not runs:
                out.append(mesh)
                continue
            pieces = [subset(md, md.tris[s:e], log) for s, e in runs]
        out.extend(toMesh(p) for p in reversed(pieces))
    out = combine(out, limit, boneCount, log)
    renameDuplicates(out, "noebonesplit")
    return out


# -maxverts / -maxtris

INT_MAX = 2 ** 31 - 1


def geoRuns(tris, maxVerts, maxTris):
    """180111530's runs of triangles: [(start, end)]."""
    nt = len(tris)
    flat = np.asarray(tris, np.int64).reshape(-1)
    order = np.argsort(flat, kind="stable")
    sf = flat[order]
    prevSorted = np.r_[-1, order[:-1]]
    same = np.r_[False, sf[1:] == sf[:-1]]
    prev = np.full(len(flat), -1, np.int64)
    prev[order] = np.where(same, prevSorted, -1)
    runs = []
    s = 0
    window = max(16, min(maxTris, 2 * maxVerts + 2) if maxVerts < INT_MAX else min(maxTris, 1 << 16))
    while s < nt:
        w = window
        while True:
            e = min(nt, s + w)
            new = prev[3 * s:3 * e] < 3 * s
            verts = np.cumsum(new.reshape(-1, 3).sum(axis=1))
            count = np.arange(1, e - s + 1)
            over = (verts > maxVerts) | (count > maxTris)
            over[0] = False  # a run always takes its first triangle
            hit = np.flatnonzero(over)
            if len(hit) or e == nt:
                break
            w *= 2
        end = s + int(hit[0]) if len(hit) else nt
        runs.append((s, end))
        s = end
    return runs


def geoSplitModel(meshes, maxVerts, maxTris, log=None):
    """-maxverts/-maxtris on a model's mesh list (180111530); returns the new list."""
    maxVerts = maxVerts if maxVerts > 0 else INT_MAX
    maxTris = maxTris if maxTris > 0 else INT_MAX
    out = []
    for mesh in meshes:
        md = fromMesh(mesh)
        nt = len(md.tris)
        if not nt or not (md.vertexCount > maxVerts or nt > maxTris):
            out.append(mesh)
            continue
        runs = geoRuns(md.tris, maxVerts, maxTris)
        out.extend(toMesh(subset(md, md.tris[s:e], log)) for s, e in reversed(runs))
    renameDuplicates(out, "noegeosplit")
    return out


# -combinemeshes

def _strictLower(s):
    return s.translate(_LOWER)


_LOWER = {c: c + 32 for c in range(ord("A"), ord("Z") + 1)}


def renameDuplicates(meshes, tag):
    """18010c3a0: every later mesh with the same name as a mesh (compared ignoring ASCII
    case) is renamed "<name>_<tag>_<nnn>", nnn counting per mesh from 000."""
    names = [getattr(m, "name", None) for m in meshes]
    for i in range(len(meshes)):
        if names[i] is None:
            continue
        n = 0
        key = _strictLower(names[i])
        for j in range(i + 1, len(meshes)):
            if names[j] is not None and _strictLower(names[j]) == key:
                names[j] = "%s_%s_%03i" % (names[i], tag, n)
                n += 1
                meshes[j].setName(names[j])


def _present(a):
    return a is not None and len(a) > 0


def compatible(a, b):
    """18010bea0's test whether two meshes can be merged."""
    if a.matName != b.matName:
        return False
    if a.name is not None and b.name is not None and a.name != b.name:
        return False
    uva, uvb = a.uvs + [None] * (10 - len(a.uvs)), b.uvs + [None] * (10 - len(b.uvs))
    same = lambda x, y: _present(x) == _present(y)
    if (len(a.tris) > 0) != (len(b.tris) > 0) or not same(a.pos, b.pos) or not same(a.nrm, b.nrm):
        return False
    if a.hasTangents() != b.hasTangents() or not same(uva[0], uvb[0]) or not same(a.clr, b.clr):
        return False
    if not same(uva[1], uvb[1]) or (a.lmMatName or "") != (b.lmMatName or ""):
        return False
    if any(_present(u) for u in uva[2:]) != any(_present(u) for u in uvb[2:]):
        return False
    if not all(same(x, y) for x, y in zip(uva[2:], uvb[2:])):
        return False
    if a.hasWeights() != b.hasWeights() or len(a.morphs) != len(b.morphs):
        return False
    # user streams: the engine compares the stream pointers, so only meshes without any merge
    if a.streams or b.streams:
        return False
    return True


def combine(meshes, maxBones, boneCount, log=None):
    """18010bea0 on a model's mesh list: returns the new list."""
    if log:
        log("Merging meshes.\n")
    meshes = list(meshes)
    if not meshes:
        return meshes
    mds = [fromMesh(m) for m in meshes]
    merged = [False] * len(meshes)
    used = [False] * len(meshes)
    limit = boneCount > 0 and maxBones is not None and maxBones >= 1
    for i in range(len(meshes)):
        if used[i]:
            continue
        for j in range(len(meshes)):
            if j == i or used[j] or not compatible(mds[i], mds[j]):
                continue
            if limit and mds[i].hasWeights():
                bi = mds[i].boneSet()
                if len(bi) > maxBones or len(np.union1d(bi, mds[j].boneSet())) > maxBones:
                    continue
            mds[i] = merge(mds[i], mds[j])
            merged[i] = True
            used[j] = True
    out = []
    for i, mesh in enumerate(meshes):
        # the engine's list keeps its head even when it was merged into another
        if i and used[i]:
            continue
        out.append(toMesh(mds[i]) if merged[i] else mesh)
    return out


def options(opts):
    """The -maxvertweights, -maxbones, -maxverts, -maxtris numbers given (atoi; 0 = not
    given)."""
    get = lambda name: meshdata.atoi(opts[name]) if name in opts else 0
    return get("-maxvertweights"), get("-maxbones"), get("-maxverts"), get("-maxtris")


def splitModel(mdl, opts, log=None):
    """The split options on one NoeModel, in the engine's order."""
    maxWeights, maxBones, maxVerts, maxTris = options(opts)
    meshes = list(getattr(mdl, "meshes", None) or [])
    if maxWeights > 0:
        for mesh in meshes:
            trimMeshWeights(mesh, maxWeights, log)
    if maxBones != 0:
        meshes = boneSplitModel(meshes, maxBones, len(getattr(mdl, "bones", None) or []), log)
    if maxVerts > 0 or maxTris > 0:
        meshes = geoSplitModel(meshes, maxVerts, maxTris, log)
    mdl.setMeshes(meshes)


def combineModel(mdl, opts, log=None):
    """-combinemeshes on one NoeModel."""
    maxBones = meshdata.atoi(opts["-maxbones"]) if "-maxbones" in opts else 0
    mdl.setMeshes(combine(list(getattr(mdl, "meshes", None) or []), maxBones,
                          len(getattr(mdl, "bones", None) or []), log))
