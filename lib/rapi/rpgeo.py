"""rpgeo processing passes over the committed meshes: rpgFlatNormals and rpgOptimize.

Ported from openoesis (crates/openoesis-core/src/rpgeo_ops.rs), which follows noesis.dll, for
noesis_py's Context: every committed mesh keeps the bound vertex buffers (numpy arrays) and its
own index buffer; its triangles are the index buffer triangulated as the viewer does
(Context.triangulate), and only triangles whose corners are inside the vertex buffer count.
Everything is computed in 32-bit float in the engine's operation order.
"""
import numpy as np

import inc_noesis
import noesis
from rapi.Context import ARRAYS, LAZY, installHook, triangulate

INDEX_LIMIT = 60000  # rpgOptimize's triangle index range (0x10002 with RPGOPT_NOINDEXLIMIT)


def _arrays(mesh):
    return mesh.__dict__.get(ARRAYS)


def _float(a, width=None):
    """A buffer as float32 rows (integer data normalized, as openoesis/model.py reads it), or
    None when there is none."""
    if a is None or not hasattr(a, "shape") or not len(a):
        return None
    a = np.asarray(a)
    if a.dtype.kind in "iu":
        a = a.astype(np.float64) / float(np.iinfo(a.dtype).max)
    a = a.astype(np.float32)
    if a.ndim == 1:
        a = a.reshape(-1, 1)
    if width is not None and a.shape[1] != width:
        out = np.zeros((len(a), width), np.float32)
        out[:, :min(width, a.shape[1])] = a[:, :width]
        a = out
    return a


def _positions(arrays):
    p = _float(arrays.get("positions"), 3)
    return p if p is not None else np.zeros((0, 3), np.float32)


def _triangles(mesh, arrays, n):
    """The mesh's triangles as (t, 3) vertex indices inside the n vertices."""
    indices = arrays.get("indices")
    tris = triangulate(indices if indices is not None else [], getattr(mesh, "shape", noesis.RPGEO_TRIANGLE))
    tris = np.asarray(tris, np.int64).reshape(-1, 3)
    return tris[(tris < n).all(axis=1)] if len(tris) else tris


def _normalize(x, y, z):
    """180071cb0: scaled by 1 / length unless the length is zero (float32 arrays)."""
    length = np.sqrt(x * x + y * y + z * z)
    nz = length != 0
    inv = np.float32(1.0) / np.where(nz, length, np.float32(1.0))
    return np.where(nz, x * inv, x), np.where(nz, y * inv, y), np.where(nz, z * inv, z)


def faceNormals(p0, p1, p2):
    """The engine's triangle plane normal (1800752b0): (p2 - p1) x (p0 - p1), normalized inside
    and again by the callers."""
    e1, e2 = p0 - p1, p2 - p1
    x = e1[:, 2] * e2[:, 1] - e1[:, 1] * e2[:, 2]
    y = e1[:, 0] * e2[:, 2] - e2[:, 0] * e1[:, 2]
    z = e2[:, 0] * e1[:, 1] - e1[:, 0] * e2[:, 1]
    x, y, z = _normalize(x, y, z)
    x, y, z = _normalize(x, y, z)
    return np.stack([x, y, z], axis=1).astype(np.float32)


def _setArray(mesh, name, value):
    _arrays(mesh)[name] = value
    mesh.__dict__.pop(name, None)  # a list built from the old array


def flatNormals(context):
    """rpgFlatNormals (noesis.dll 180004d20 with SMNRMPARM flag 1): each triangle in order
    writes its unit face normal to its three corners; corners shared by several triangles keep
    the last one's. No vertices are split (each commit has its own vertices: meshes sharing a
    bound buffer get their own normals); vertices no triangle uses keep their normal (0 when
    the mesh had none)."""
    for mesh in context.meshes:
        arrays = _arrays(mesh)
        if arrays is None:
            continue
        pos = _positions(arrays)
        n = len(pos)
        tris = _triangles(mesh, arrays, n)
        if not len(tris):
            continue
        normals = _float(arrays.get("normals"), 3)
        normals = normals.copy() if normals is not None and len(normals) == n else np.zeros((n, 3), np.float32)
        f = faceNormals(pos[tris[:, 0]], pos[tris[:, 1]], pos[tris[:, 2]])
        corners = tris.reshape(-1)
        # the last write of each vertex wins: its first occurrence in the reversed corner list
        verts, first = np.unique(corners[::-1], return_index=True)
        normals[verts] = np.repeat(f, 3, axis=0)[::-1][first]
        _setArray(mesh, "normals", normals)


# --- rpgOptimize ---

def _engineFlags(attrs):
    """The engine's per-vertex attribute flags (RichPGeo vertex flags); rpgOptimize sorts by them."""
    f = 1
    for name, bit in (("normals", 2), ("uvs", 4), ("lmUVs", 8), ("colors", 0x10), ("boneIndexBuffer", 0x20)):
        if attrs.get(name) is not None:
            f |= bit
    return f


def _meshVertices(mesh):
    """The mesh's per-vertex data as float32 arrays (positions, normals, uvs, lmUVs, colors as
    RGBA, weights) and int32 local bone indices; attributes not given for every vertex are left
    out (as the viewer and the exporter leave them out)."""
    arrays = _arrays(mesh)
    pos = _positions(arrays)
    n = len(pos)
    out = {"positions": pos}
    for name, width in (("normals", 3), ("uvs", 2), ("lmUVs", 2)):
        a = _float(arrays.get(name), width)
        out[name] = a if a is not None and len(a) == n else None
    raw = arrays.get("colors")
    colors = _float(raw)
    if colors is not None and len(colors) == n:
        c = np.zeros((n, 4), np.float32)
        c[:, :min(4, colors.shape[1])] = colors[:, :4]
        if colors.shape[1] < 4:
            c[:, 3] = 1.0  # no alpha channel bound
        out["colors"] = c
    else:
        out["colors"] = None
    w, bi = arrays.get("weights"), arrays.get("boneIndexBuffer")
    out["weights"] = out["boneIndexBuffer"] = None
    if hasattr(w, "shape") and hasattr(bi, "shape") and len(w) == n and len(bi) == n and n:
        bi = np.asarray(bi).astype(np.int64).reshape(n, -1)
        w = _float(w)
        k = min(bi.shape[1], w.shape[1])
        out["boneIndexBuffer"], out["weights"] = bi[:, :k].astype(np.int32), np.ascontiguousarray(w[:, :k])
    return out


def _class(context, mesh, attrs):
    """What a vertex must share with another to be merged, and the triangle sort key: the
    material, lightmap and name table indices, the vertex flags and weight count (the engine's),
    and the bone map (noesis_py keeps bone indices local to it)."""
    k = attrs["weights"].shape[1] if attrs["weights"] is not None else 0
    ids = (context.tableIndex(context.materialTable, mesh.matName),
           context.tableIndex(context.materialTable, mesh.lmMatName),
           context.tableIndex(context.nameTable, mesh.name), -1)
    return ids, _engineFlags(attrs), k, tuple(getattr(mesh, "boneMap", None) or [])


def _keys(attrs):
    """Every vertex's values as the engine's vertex comparison (180004220) sees them: floats
    compare with ==, so -0 matches 0 and NaN matches nothing (the second array flags those);
    bone indices and weights compare bytewise."""
    floats = [attrs[name] for name in ("positions", "normals", "uvs", "lmUVs", "colors") if attrs[name] is not None]
    f = np.ascontiguousarray(np.hstack(floats) + np.float32(0.0))  # -0 + 0 = +0
    nan = np.isnan(f).any(axis=1)
    cols = [f.view(np.uint32)]
    if attrs["boneIndexBuffer"] is not None:
        cols += [attrs["boneIndexBuffer"].view(np.uint32), attrs["weights"].view(np.uint32)]
    return np.ascontiguousarray(np.hstack(cols)), nan


def optimize(context):
    """rpgOptimize (noesis.dll 18000d6d0), over everything committed. Triangles are taken in
    commit order; triangles with a repeated corner are dropped; each corner is merged with the
    first earlier vertex equal in every attribute (of a mesh of the same class, see _class),
    else appended to the new vertex pool; triangles whose merged corners coincide are dropped;
    a triangle whose corners would span the index limit (60000) gets three fresh copies
    instead. If nothing is left the context is left untouched. The triangles are then sorted by
    material, lightmap and name (table order), vertex flags and weight count, then by their
    highest corner; the context then holds one mesh per such class, in sorted order, with that
    class's pool vertices in pool order, as a triangle list (RPGEO_TRIANGLE, uint indices).

    Differences: the engine sorts with the CRT qsort, which may leave triangles with equal keys
    (the same class and highest corner) in another order than this stable sort."""
    meshes = [m for m in context.meshes if _arrays(m) is not None]
    if not meshes:
        return
    attrs = [_meshVertices(m) for m in meshes]
    classes = [_class(context, m, a) for m, a in zip(meshes, attrs)]
    classIds = []
    for c in classes:
        classIds.append(next(i for i, d in enumerate(classes) if d == c))

    # every corner's merge key: equal keys are equal vertices of meshes of the same class
    keyIds = [None] * len(meshes)
    nextId = 0
    for cid in sorted(set(classIds)):
        members = [i for i, c in enumerate(classIds) if c == cid]
        rows = [_keys(attrs[i]) for i in members]
        keys = np.vstack([r[0] for r in rows])
        nan = np.concatenate([r[1] for r in rows])
        if len(keys):
            void = keys.view(np.dtype((np.void, keys.dtype.itemsize * keys.shape[1]))).reshape(-1)
            _, inverse = np.unique(void, return_inverse=True)
            ids = inverse.reshape(-1).astype(np.int64) + nextId
            nextId += int(inverse.max()) + 1 if len(inverse) else 0
            # a vertex with a NaN matches nothing, not even itself
            ids[nan] = nextId + np.arange(int(nan.sum()))
            nextId += int(nan.sum())
        else:
            ids = np.zeros(0, np.int64)
        start = 0
        for i in members:
            n = len(attrs[i]["positions"])
            keyIds[i] = ids[start:start + n]
            start += n

    # triangles in commit order, as (mesh, corners)
    triMesh, triCorners = [], []
    for i, m in enumerate(meshes):
        t = _triangles(m, _arrays(m), len(attrs[i]["positions"]))
        t = t[(t[:, 0] != t[:, 1]) & (t[:, 0] != t[:, 2]) & (t[:, 1] != t[:, 2])] if len(t) else t
        triCorners.append(t)
        triMesh.append(np.full(len(t), i, np.int64))
    corners = np.concatenate(triCorners) if triCorners else np.zeros((0, 3), np.int64)
    cornerMesh = np.concatenate(triMesh)
    if not len(corners):
        return
    keys = np.concatenate([keyIds[mi][c] for mi, c in enumerate(triCorners)])
    flatKeys = keys.reshape(-1)
    flatMesh = np.repeat(cornerMesh, 3)
    flatVert = corners.reshape(-1)

    # the new pool: each key at its first use
    uniq, first = np.unique(flatKeys, return_index=True)
    order = np.argsort(first, kind="stable")
    rank = np.empty(len(uniq), np.int64)
    rank[order] = np.arange(len(uniq))
    tris = rank[np.searchsorted(uniq, flatKeys)].reshape(-1, 3)
    poolMesh, poolVert = flatMesh[first[order]], flatVert[first[order]]
    keep = (tris[:, 0] != tris[:, 1]) & (tris[:, 0] != tris[:, 2]) & (tris[:, 1] != tris[:, 2])
    tris, triSource = tris[keep], cornerMesh[keep]
    if len(tris) and (tris.max(axis=1) - tris.min(axis=1) >= INDEX_LIMIT).any():
        # a triangle spans the index limit: its fresh copies move every later pool position,
        # so merge one corner at a time (the same up to that triangle)
        tris, triSource, poolMesh, poolVert = _mergeWithLimit(flatKeys, flatMesh, flatVert)
    if not len(tris):
        return

    # sort: class ids, flags, weight count, highest corner (stable)
    ids = np.array([c[0] for c in classes], np.int64)[triSource]
    flags = np.array([c[1] for c in classes], np.int64)[triSource]
    weights = np.array([c[2] for c in classes], np.int64)[triSource]
    high = tris.max(axis=1)
    sortOrder = np.lexsort((high, weights, flags, ids[:, 3], ids[:, 2], ids[:, 1], ids[:, 0]))
    tris, triSource = tris[sortOrder], triSource[sortOrder]

    poolClass = np.array(classIds, np.int64)[poolMesh]
    triClass = np.array(classIds, np.int64)[triSource]
    _, firstTri = np.unique(triClass, return_index=True)
    out = []
    for cid in triClass[np.sort(firstTri)]:
        verts = np.nonzero(poolClass == cid)[0]
        local = np.full(len(poolMesh), -1, np.int64)
        local[verts] = np.arange(len(verts))
        t = local[tris[triClass == cid]]
        template = meshes[poolMesh[verts[0]]]
        out.append(_gather(template, attrs, poolMesh[verts], poolVert[verts], t))
    context.meshes = out


def _mergeWithLimit(flatKeys, flatMesh, flatVert):
    """The merge one corner at a time, with the fresh copies of triangles spanning the limit."""
    seen = {}
    poolMesh, poolVert = [], []
    tris, source = [], []
    keys = flatKeys.tolist()
    meshOf, vertOf = flatMesh.tolist(), flatVert.tolist()
    for t in range(len(keys) // 3):
        c = []
        for k in range(3 * t, 3 * t + 3):
            v = seen.get(keys[k])
            if v is None:
                v = seen[keys[k]] = len(poolMesh)
                poolMesh.append(meshOf[k])
                poolVert.append(vertOf[k])
            c.append(v)
        if c[0] == c[1] or c[0] == c[2] or c[1] == c[2]:
            continue
        if max(c) - min(c) >= INDEX_LIMIT:
            c = []
            for k in range(3 * t, 3 * t + 3):
                c.append(len(poolMesh))
                poolMesh.append(meshOf[k])
                poolVert.append(vertOf[k])
        tris.append(c)
        source.append(meshOf[3 * t])
    return (np.array(tris, np.int64).reshape(-1, 3), np.array(source, np.int64), np.array(poolMesh, np.int64),
            np.array(poolVert, np.int64))


def _gather(template, attrs, srcMesh, srcVert, tris):
    """A mesh with the template's name, material and state holding the given (mesh, vertex)s;
    the meshes are of one class, so they have the same attributes."""
    installHook()
    mesh = inc_noesis.NoeMesh([], [])
    for name in LAZY:
        mesh.__dict__.pop(name, None)
    arrays = {"indices": tris.astype(np.uint32).reshape(-1)}
    sources = np.unique(srcMesh)
    for name in ("positions", "normals", "uvs", "lmUVs", "colors", "weights", "boneIndexBuffer"):
        sample = attrs[sources[0]][name]
        if sample is None:
            arrays[name] = []
            continue
        out = np.empty((len(srcMesh), sample.shape[1]), sample.dtype)
        for mi in sources:
            sel = srcMesh == mi
            out[sel] = attrs[mi][name][srcVert[sel]]
        arrays[name] = out
    mesh.__dict__[ARRAYS] = arrays
    mesh.setName(template.name)
    mesh.setMaterial(template.matName)
    mesh.setLightmap(template.lmMatName)
    mesh.setBoneMap(list(getattr(template, "boneMap", None) or []))
    mesh.uvScaleBias = getattr(template, "uvScaleBias", None)
    mesh.type = noesis.RPGEODATA_UINT
    mesh.numIdx = len(arrays["indices"])
    mesh.shape = noesis.RPGEO_TRIANGLE
    mesh.usePlotMap = 1
    return mesh
