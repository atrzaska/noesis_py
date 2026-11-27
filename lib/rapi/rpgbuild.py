"""rpgConstructModel: the model's meshes from an rpgeo context's vertex pool, as the engine builds
them, and the NoeModel/NoeMesh objects returned to the plugin.

Ported from openoesis (crates/openoesis-core/src/rpgeo_build.rs, python/openoesis/model.py),
which follows noesis.dll's model construction (FUN_18000ddf0) and NoesisPython.dll's model
translation (180018e00):

- RPGOPT_SWAPHANDEDNESS negates X of positions, normals, tangents (and tangent w) and morph
  frames; RPGOPT_FIXTRIWINDINGS flips triangles facing away from their vertex normals.
- The pool's triangles, in commit order, go into the same mesh while their name, material and
  lightmap and the vertex layout (attributes, weight count, morph frames, user streams) stay
  the same and the vertex index span stays within the limit (60000, 0x10002 with
  RPGOPT_NOINDEXLIMIT). Each mesh takes the contiguous pool range its triangles reference. So
  consecutive commits with the same name/material merge, and very large commits split.
- RPGOPT_SNAPTANGENTW makes tangent w +-1; a backward winding (RPGOPT_TRIWINDBACKWARD,
  inverted by RPGOPT_SWAPHANDEDNESS) writes every triangle as (c, b, a).
- A context without triangles becomes one mesh of every pool vertex (positions, colours,
  weights, user streams).
- Two named meshes sharing a name (ignoring case): every named mesh is renamed "%04i_name"
  and keeps its name as sourceName.

The NoeMesh objects are genuine inc_noesis NoeMeshes (validateListType checks exact types).
Their vertex data stays in numpy arrays (mesh.__dict__[ARRAYS]); the usual attributes
(positions as NoeVec3 lists, weights as NoeVertWeight, tangents as NoeMat43, ...) are built
the first time a plugin reads them, by a NoeMesh.__getattr__ hook (inc_noesis.py itself is
unchanged). The viewer and writers read the arrays (meshArray, openoesis.model.meshArrays).
"""
import numpy as np

import inc_noesis
import noesis
from rapi.Context import (F32, OPT_FIXTRIWINDINGS, OPT_GEOTWOSIDEDPRV, OPT_NOINDEXLIMIT, OPT_SNAPTANGENTW,
                          OPT_SWAPHANDEDNESS, OPT_TANGENT0HACK, OPT_TANMATROTATE, OPT_TRIWINDBACKWARD, Piece,
                          normalize)

ARRAYS = "_rapiArrays"
LAZY = ("indices", "positions", "normals", "uvs", "lmUVs", "uvxList", "tangents", "lmTangents", "colors",
        "weights", "morphList", "userStreams")


# --- construction ---

def swapHandedness(p):
    p = p.copy()
    p.positions[:, 0] = -p.positions[:, 0]
    if p.normals is not None:
        p.normals[:, 0] = -p.normals[:, 0]
    if p.tangents is not None:
        p.tangents[:, 0] = -p.tangents[:, 0]
        p.tangents[:, 3] = -p.tangents[:, 3]
    for pos, nrm in p.morphs:
        pos[:, 0] = -pos[:, 0]
        if nrm is not None:
            nrm[:, 0] = -nrm[:, 0]
    return p


def fixWindings(p):
    """RPGOPT_FIXTRIWINDINGS: a triangle whose face normal (p2-p1) x (p0-p1) points away from
    the sum of its vertex normals gets its first and last corners swapped."""
    if p.normals is None or not len(p.triangles):
        return p
    t = p.triangles
    pos, nrm = p.positions, p.normals
    pa, pb, pc = pos[t[:, 0]], pos[t[:, 1]], pos[t[:, 2]]
    e1, e2 = pc - pb, pa - pb
    face = np.stack([e1[:, 1] * e2[:, 2] - e1[:, 2] * e2[:, 1], e1[:, 2] * e2[:, 0] - e1[:, 0] * e2[:, 2],
                     e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]], axis=1)
    face = normalize(face)
    total = normalize(nrm[t[:, 0]] + nrm[t[:, 1]] + nrm[t[:, 2]])
    flip = face[:, 0] * total[:, 0] + face[:, 1] * total[:, 1] + face[:, 2] * total[:, 2] < 0
    if flip.any():
        p = p.copy()
        p.triangles[flip] = p.triangles[flip][:, ::-1]
    return p


def layoutKey(p):
    """What has to match for two pieces' triangles to share a mesh."""
    return (p.name, p.material, p.lightmap, p.normals is not None, p.tangents is not None, p.colors is not None,
            tuple(u is not None for u in p.uvs), p.weightsPerVertex, p.boneIndices is not None,
            len(p.morphs), tuple(n is not None for _, n in p.morphs),
            tuple((s[0], s[2], s[3]) for s in p.userStreams))


def poolPositions(pieces):
    """Pool position of every vertex of every piece: its poolIndex, or right after the previous
    pieces' vertices."""
    base = 0
    out = []
    for p in pieces:
        n = p.vertexCount
        if p.poolIndex is not None and len(p.poolIndex) == n:
            out.append(np.asarray(p.poolIndex, np.int64))
        else:
            out.append(np.arange(base, base + n, dtype=np.int64))
        base += n
    return out


def poolOwners(pieces, positions):
    """For each pool position, the (piece, vertex) holding it (-1 for none). After rpgOptimize
    the pool can be larger than the pieces' vertices: vertices only dropped triangles reached
    keep their positions."""
    total = max([sum(p.vertexCount for p in pieces)] +
                [int(pos.max()) + 1 for pos in positions if len(pos)])
    owner = np.full(total, -1, np.int64)
    vert = np.zeros(total, np.int64)
    for pi, pos in enumerate(positions):
        owner[pos] = pi
        vert[pos] = np.arange(len(pos))
    return owner, vert


def _take(pieces, owners, verts, getter, width, dtype=F32):
    """Rows of an attribute for the given (piece, vertex)s; zeros where a piece has none."""
    out = np.zeros((len(owners), width), dtype)
    for pi in np.unique(owners).tolist():
        if pi < 0:
            continue
        src = getter(pieces[pi])
        if src is None:
            continue
        sel = owners == pi
        w = min(width, src.shape[1])
        out[sel, :w] = src[verts[sel], :w]
    return out


def slicePool(pieces, owner, vert, lo, hi, template):
    """Pool vertices [lo, hi] copied out of the pieces into one piece with the template's
    name, material and layout."""
    owners, verts = owner[lo:hi + 1], vert[lo:hi + 1]
    t = template
    out = Piece(t.name, t.material, t.lightmap)
    single = len(owners) == t.vertexCount and (owners == owners[0]).all() and pieces[owners[0]] is t and \
        (verts == np.arange(len(verts))).all()
    if single:
        out = t.copy()
        out.poolIndex = None
        out.triangles = np.zeros((0, 3), np.int64)
        return out
    out.positions = _take(pieces, owners, verts, lambda p: p.positions, 3)
    if t.normals is not None:
        out.normals = _take(pieces, owners, verts, lambda p: p.normals, 3)
    if t.tangents is not None:
        out.tangents = _take(pieces, owners, verts, lambda p: p.tangents, 4)
    if t.colors is not None:
        out.colors = _take(pieces, owners, verts, lambda p: p.colors, 4)
    out.uvs = [_take(pieces, owners, verts, lambda p, s=s: p.uv(s), 3) if u is not None else None
               for s, u in enumerate(t.uvs)]
    k = t.weightsPerVertex
    if t.boneIndices is not None:
        out.boneIndices = _take(pieces, owners, verts, lambda p: p.boneIndices, k, np.int32)
        out.boneWeights = _take(pieces, owners, verts, lambda p: p.boneWeights, k)
    for f, (_, nrm) in enumerate(t.morphs):
        pos = _take(pieces, owners, verts, lambda p, f=f: p.morphs[f][0] if f < len(p.morphs) else None, 3)
        nn = None
        if nrm is not None:
            nn = _take(pieces, owners, verts, lambda p, f=f: p.morphs[f][1] if f < len(p.morphs) else None, 3)
        out.morphs.append((pos, nn))
    for u, (name, data, elem, flags) in enumerate(t.userStreams):
        if flags & noesis.RPGVUFLAG_PERINSTANCE:
            out.userStreams.append([name, data, elem, flags])
            continue

        def rows(p, u=u, elem=elem):
            if u >= len(p.userStreams) or p.userStreams[u][3] & noesis.RPGVUFLAG_PERINSTANCE:
                return None
            return np.frombuffer(p.userStreams[u][1], np.uint8).reshape(-1, elem)
        out.userStreams.append([name, _take(pieces, owners, verts, rows, elem, np.uint8).tobytes(), elem, flags])
    return out


def group(pieces, options):
    """The model's meshes (as pieces) from the pool's triangles, as the engine groups them."""
    limit = 0x10002 if options & OPT_NOINDEXLIMIT else 60000
    positions = poolPositions(pieces)
    owner, vert = poolOwners(pieces, positions)
    out = []
    current = None  # [template piece index, key, [triangle arrays in pool positions], lo, hi]

    def flush():
        if current is None:
            return
        ti, _, tris, lo, hi = current
        mesh = slicePool(pieces, owner, vert, lo, hi, pieces[ti])
        mesh.triangles = np.vstack(tris) - lo
        out.append(mesh)

    for pi, p in enumerate(pieces):
        if not len(p.triangles):
            # the engine builds meshes from triangles only (a context without any is handled
            # by pointsMesh)
            continue
        key = layoutKey(p)
        tris = positions[pi][p.triangles]
        triLo, triHi = tris.min(axis=1), tris.max(axis=1)
        start = 0
        while start < len(tris):
            if current is None or current[1] != key:
                flush()
                current = [pi, key, [tris[start:start + 1]], int(triLo[start]), int(triHi[start])]
                start += 1
                continue
            lo = np.minimum(np.minimum.accumulate(triLo[start:]), current[3])
            hi = np.maximum(np.maximum.accumulate(triHi[start:]), current[4])
            bad = np.nonzero(hi - lo > limit)[0]
            end = start + (int(bad[0]) if len(bad) else len(tris) - start)
            if end > start:
                current[2].append(tris[start:end])
                current[3] = int(lo[end - start - 1])
                current[4] = int(hi[end - start - 1])
            if end < len(tris):
                flush()
                current = None
            start = end
    flush()
    return out


def pointsMesh(pieces):
    """A context without any triangles: as the engine (noesis.dll FUN_180008ec0), one mesh of
    every pool vertex with positions, colours (white where a vertex has none), bone weights and
    per-vertex user streams; no normals, uvs or tangents. None for an empty pool."""
    total = sum(p.vertexCount for p in pieces)
    if not total:
        return None
    out = Piece("default", "default", "")
    out.positions = np.vstack([p.positions for p in pieces])
    out.colors = np.vstack([p.colors if p.colors is not None else np.ones((p.vertexCount, 4), F32) for p in pieces])
    k = max(p.weightsPerVertex for p in pieces)
    if k and any(p.boneIndices is not None for p in pieces):
        idx, wts = [], []
        for p in pieces:
            i = np.zeros((p.vertexCount, k), np.int32)
            w = np.zeros((p.vertexCount, k), F32)
            if p.boneIndices is not None:
                i[:, :p.weightsPerVertex] = p.boneIndices
                w[:, :p.weightsPerVertex] = p.boneWeights
            idx.append(i)
            wts.append(w)
        out.boneIndices, out.boneWeights = np.vstack(idx), np.vstack(wts)
    streams = []
    for p in pieces:
        for name, data, elem, flags in p.userStreams:
            if flags & noesis.RPGVUFLAG_PERINSTANCE:
                continue
            s = next((s for s in streams if s[0] == name), None)
            if s is None:
                streams.append([name, data, elem, flags])
            else:
                s[1] = s[1] + data
    out.userStreams = streams
    return out


def construct(context):
    """The model's meshes (as pieces) for the context's options."""
    options = context.options
    pieces = context.pieces
    if options & OPT_SWAPHANDEDNESS:
        pieces = [swapHandedness(p) for p in pieces]
    if options & OPT_FIXTRIWINDINGS:
        pieces = [fixWindings(p) for p in pieces]
    if not any(len(p.triangles) for p in pieces):
        mesh = pointsMesh(pieces)
        return [mesh] if mesh is not None else []
    out = group(pieces, options)
    for m in out:
        if options & OPT_SNAPTANGENTW and m.tangents is not None:
            m.tangents[:, 3] = np.where(m.tangents[:, 3] >= 0, F32(1.0), F32(-1.0))
        if bool(options & OPT_TRIWINDBACKWARD) != bool(options & OPT_SWAPHANDEDNESS):
            m.triangles = m.triangles[:, ::-1]
    return out


def constructModel(context):
    """The NoeModel for rpgConstructModel, built like NoesisPython.dll's model translation
    (180018e00): NoeModel((), (), (), None), setMeshes, and when the rpgeo material table is
    not empty, model materials: one default material per table entry (materials and
    lightmaps, in the order they were first set) and no texture list."""
    from openoesis.model import engineMaterial

    pieces = construct(context)
    if not pieces:
        # the engine's construction returns no model without geometry
        raise RuntimeError("Failed to construct model from rpgeo context.")
    named = [context.tableIndex(context.nameTable, p.name) >= 0 for p in pieces]
    lower = [p.name.lower() for p in pieces]
    duplicates = any(named[i] and any(named[j] and lower[i] == lower[j] for j in range(i + 1, len(pieces)))
                     for i in range(len(pieces)))
    options = context.options
    meshes = []
    for i, p in enumerate(pieces):
        mesh = meshFromPiece(p, options)
        if duplicates and named[i]:
            mesh.setName("%04d_%s" % (i, p.name))
            mesh.setSourceName(p.name)
        meshes.append(mesh)
    mdl = inc_noesis.NoeModel((), (), (), None)
    mdl.internalModel = InternalModel()
    mdl.setMeshes(tuple(meshes))
    if context.materialTable:
        mdl.setModelMaterials(inc_noesis.NoeModelMaterials(None, tuple(engineMaterial(n) for n in context.materialTable)))
    return mdl


class InternalModel:
    """Stand-in for the native model handle Noesis attaches as NoeModel.internalModel."""


def meshFromPiece(p, options=0):
    installHook()
    mesh = inc_noesis.NoeMesh([], [], p.name, p.material)
    mesh.setLightmap(p.lightmap)
    for name in LAZY:
        mesh.__dict__.pop(name, None)
    mesh.__dict__[ARRAYS] = {
        "positions": p.positions,
        "triangles": p.triangles.astype(np.uint32).reshape(-1),
        "normals": p.normals,
        "tangents": p.tangents,
        "colors": p.colors,
        "uvs": list(p.uvs),
        "boneIndices": p.boneIndices,
        "boneWeights": p.boneWeights,
        "morphs": list(p.morphs),
        "userStreams": [tuple(s) for s in p.userStreams],
        "tanMatRotate": bool(options & OPT_TANMATROTATE),
        "tangent0Hack": bool(options & OPT_TANGENT0HACK),
    }
    if options & OPT_GEOTWOSIDEDPRV:
        # Noesis keeps the flag on its native mesh (the preview doesn't cull it); NoeMesh has
        # no attribute for it, the viewer reads this one
        mesh.twoSided = True
    return mesh


# --- the NoeMesh lazy attributes ---

def tangentMatrices(t, nrm, rotate, hack):
    """NoeMesh.tangents as the engine builds tangent matrices from normal + tan4: rows are the
    normal, cross(normal, tangent) * w and the tangent; RPGOPT_TANMATROTATE swaps the last two;
    RPGOPT_TANGENT0HACK makes w == 0 rows all normal."""
    N = inc_noesis
    if nrm is None:
        nrm = np.zeros((len(t), 3), F32)
    crossed = (np.cross(nrm, t[:, :3]) * t[:, 3:4]).astype(F32)
    zero = N.NoeVec3((0.0, 0.0, 0.0))
    rows = []
    for n, tv, b, w in zip(nrm.tolist(), t[:, :3].tolist(), crossed.tolist(), t[:, 3].tolist()):
        if hack and w == 0.0:
            r1 = r2 = n
        elif rotate:
            r1, r2 = tv, b
        else:
            r1, r2 = b, tv
        rows.append(N.NoeMat43((N.NoeVec3(tuple(n)), N.NoeVec3(tuple(r1)), N.NoeVec3(tuple(r2)), zero)))
    return rows


def materialize(a, name):
    N = inc_noesis

    def vec3s(arr):
        return [N.NoeVec3(tuple(v)) for v in arr.tolist()] if arr is not None else []

    uvs = a["uvs"]
    if name == "indices":
        return a["triangles"].tolist()
    if name == "positions":
        return vec3s(a["positions"])
    if name == "normals":
        return vec3s(a["normals"])
    if name == "uvs":
        return vec3s(uvs[0] if len(uvs) > 0 else None)
    if name == "lmUVs":
        return vec3s(uvs[1] if len(uvs) > 1 else None)
    if name == "uvxList":
        return [vec3s(u) for u in uvs[2:]]
    if name == "colors":
        c = a["colors"]
        return [N.NoeVec4(tuple(v)) for v in c.tolist()] if c is not None else []
    if name == "tangents":
        t = a["tangents"]
        return tangentMatrices(t, a["normals"], a["tanMatRotate"], a["tangent0Hack"]) if t is not None else []
    if name == "lmTangents":
        return []
    if name == "userStreams":
        return [N.NoeUserStream(n, bytearray(data), size, flags) for n, data, size, flags in a["userStreams"]]
    if name == "morphList":
        return [N.NoeMorphFrame(vec3s(p), vec3s(n)) for p, n in a["morphs"]]
    if name == "weights":
        idx, wts = a["boneIndices"], a["boneWeights"]
        if idx is None or wts is None:
            return []
        return [N.NoeVertWeight(i, w) for i, w in zip(idx.tolist(), wts.tolist())]
    raise AttributeError(name)


def _noeMeshGetattr(self, name):
    # only reached when normal lookup fails, i.e. for lazy attributes not built yet
    arrays = self.__dict__.get(ARRAYS)
    if arrays is not None and name in LAZY:
        value = materialize(arrays, name)
        self.__dict__[name] = value
        return value
    raise AttributeError("'NoeMesh' object has no attribute '%s'" % name)


def installHook():
    # at first use rather than import time: inc_noesis imports rapi before defining NoeMesh
    if getattr(inc_noesis.NoeMesh, "__getattr__", None) is not _noeMeshGetattr:
        inc_noesis.NoeMesh.__getattr__ = _noeMeshGetattr


# --- arrays for the viewer ---

def _rows(values, width):
    """A plugin's list of NoeVec3/NoeVec4/tuples as (n, width) float32, or None."""
    if values is None or not len(values):
        return None
    try:
        return np.array([tuple(v)[:width] for v in values], np.float32).reshape(-1, width)
    except (TypeError, ValueError):
        return None


def _weightRows(weights):
    if not weights:
        return None, None
    k = max(len(w.indices) for w in weights)
    idx = np.zeros((len(weights), k), np.int32)
    wts = np.zeros((len(weights), k), np.float32)
    for i, w in enumerate(weights):
        idx[i, :len(w.indices)] = list(w.indices)
        wts[i, :len(w.weights)] = list(w.weights)
    return idx, wts


def meshArray(mesh, name):
    """A mesh attribute as a numpy array (None when absent or empty): positions, normals, uvs,
    lmUVs (n, 3), colors (n, 4), indices (flat), weights (n, k) and boneIndexBuffer (n, k model
    bone indices). An rpgConstructModel mesh's arrays are read without building its lists,
    unless the plugin set (or read) the attribute."""
    d = mesh.__dict__
    arrays = d.get(ARRAYS)
    attr = {"boneIndexBuffer": "weights"}.get(name, name)
    if arrays is not None and attr not in d:
        if name == "indices":
            value = arrays["triangles"]
        elif name in ("positions", "normals", "colors"):
            value = arrays[name]
        elif name in ("uvs", "lmUVs"):
            slot = 0 if name == "uvs" else 1
            value = arrays["uvs"][slot] if len(arrays["uvs"]) > slot else None
        elif name == "weights":
            value = arrays["boneWeights"]
        elif name == "boneIndexBuffer":
            value = arrays["boneIndices"]
        elif name == "tangents":
            value = arrays["tangents"]  # (n, 4): xyz, bitangent sign
        else:
            value = None
        return value if value is not None and len(value) else None
    value = d.get(attr) if attr in d else getattr(mesh, attr, None)
    if name == "indices":
        return np.asarray(value, np.int64).reshape(-1) if value is not None and len(value) else None
    if name == "tangents":
        # as the plugin set it ((n, 4) or NoeMat43s); the viewer converts (NoesisTangents)
        return value if value is not None and len(value) else None
    if name in ("weights", "boneIndexBuffer"):
        if value is not None and len(value) and isinstance(value[0], inc_noesis.NoeVertWeight):
            idx, wts = _weightRows(value)
            return wts if name == "weights" else idx
        if name == "boneIndexBuffer" and "boneIndexBuffer" in d:
            value = d["boneIndexBuffer"]
        if value is None or not len(value):
            return None
        return np.asarray(value)
    if hasattr(value, "shape"):
        return value if len(value) else None
    return _rows(value, 4 if name == "colors" else 3)
