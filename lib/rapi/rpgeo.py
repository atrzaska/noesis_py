"""rpgeo processing passes over a context's vertex pool: rpgSmoothNormals, rpgFlatNormals,
rpgSmoothTangents, rpgUnifyBinormals, rpgOptimize, the rpgConstructModelAndSort triangle sort,
rpgSkinPreconstructedVertsToBones and rpgCreatePlaneSpaceUVs.

Ported from openoesis (crates/openoesis-core/src/rpgeo_ops.rs), which follows noesis.dll
(180004d20 normals and plane-space uvs, 1800096c0 / 1800062f0 tangents, 180005ab0 binormals,
18000d6d0 optimize, the CRT qsort 180178c80). The passes work on the pieces of
rapi/Context.py, numpy-vectorized, in 32-bit float in the engine's operation order.
"""
import numpy as np

import noesis
from rapi.Context import F32, OPT_NOINDEXLIMIT, Piece
from rapi.rpgbuild import poolPositions

INDEX_LIMIT = 60000  # 0x10002 with RPGOPT_NOINDEXLIMIT


def _norm3(x, y, z):
    """180071cb0: scaled by 1 / length unless the length is zero (float32 arrays); returns the
    components and the length."""
    length = np.sqrt(x * x + y * y + z * z)
    nz = length != 0
    inv = F32(1.0) / np.where(nz, length, F32(1.0))
    return np.where(nz, x * inv, x), np.where(nz, y * inv, y), np.where(nz, z * inv, z), length


def normalizeRows(v):
    x, y, z, _ = _norm3(v[:, 0], v[:, 1], v[:, 2])
    return np.stack([x, y, z], axis=1).astype(F32)


def faceNormals(p0, p1, p2):
    """The engine's triangle plane normal (1800752b0): (p2 - p1) x (p0 - p1), normalized inside
    and again by the callers."""
    e1, e2 = p0 - p1, p2 - p1
    x = e1[:, 2] * e2[:, 1] - e1[:, 1] * e2[:, 2]
    y = e1[:, 0] * e2[:, 2] - e2[:, 0] * e1[:, 2]
    z = e2[:, 0] * e1[:, 1] - e1[:, 0] * e2[:, 1]
    x, y, z, _ = _norm3(x, y, z)
    x, y, z, _ = _norm3(x, y, z)
    return np.stack([x, y, z], axis=1).astype(F32)


def crossEngine(a, b):
    """1801731f0, the engine's cross product with its operation order (rows)."""
    return np.stack([b[:, 2] * a[:, 1] - a[:, 2] * b[:, 1], a[:, 2] * b[:, 0] - a[:, 0] * b[:, 2],
                     a[:, 0] * b[:, 1] - b[:, 0] * a[:, 1]], axis=1)


def validTriangles(p):
    """The piece's triangles whose corners are all inside it."""
    t = p.triangles
    if not len(t):
        return t
    return t[(t < p.vertexCount).all(axis=1) & (t >= 0).all(axis=1)]


def lastWrite(corners, values, target):
    """target[corners[i]] = values[i] in order: the last write of a vertex wins."""
    rev = corners[::-1]
    verts, first = np.unique(rev, return_index=True)
    target[verts] = values[::-1][first]


# --- normals ---

def smoothNormals(context):
    """rpgSmoothNormals (noesis.dll 180004d20 without options), over everything committed:
    vertices are welded by their exact position bytes across all pieces; each triangle adds its
    unit face normal to its corners' welded positions; every vertex gets the normalized sum."""
    pieces = context.pieces
    tris = [validTriangles(p) for p in pieces]
    if not any(len(t) for t in tris):
        return
    allPos = np.vstack([p.positions for p in pieces])
    bits = np.ascontiguousarray(allPos).view(np.uint32)
    void = bits.view(np.dtype((np.void, 12))).reshape(-1)
    _, group = np.unique(void, return_inverse=True)
    group = group.reshape(-1)
    acc = np.zeros((group.max() + 1, 3), F32)
    base = 0
    for p, t in zip(pieces, tris):
        if len(t):
            pos = p.positions
            f = faceNormals(pos[t[:, 0]], pos[t[:, 1]], pos[t[:, 2]])
            np.add.at(acc, group[base + t.reshape(-1)], np.repeat(f, 3, axis=0))
        base += p.vertexCount
    base = 0
    for p in pieces:
        p.normals = normalizeRows(acc[group[base:base + p.vertexCount]])
        base += p.vertexCount


def flatNormals(context):
    """rpgFlatNormals (180004d20 with SMNRMPARM flag 1): each triangle in order writes its unit
    face normal to its three corners (shared corners keep the last triangle's); no vertices are
    split; vertices no triangle uses keep their normal (0 when the piece had none)."""
    for p in context.pieces:
        t = validTriangles(p)
        if not len(t):
            continue
        pos = p.positions
        f = faceNormals(pos[t[:, 0]], pos[t[:, 1]], pos[t[:, 2]])
        normals = p.normals.copy() if p.normals is not None else np.zeros((p.vertexCount, 3), F32)
        lastWrite(t.reshape(-1), np.repeat(f, 3, axis=0), normals)
        p.normals = normals


def planeSpaceUVs(context):
    """rpgCreatePlaneSpaceUVs: the engine's normal pass with SMNRMPARM_PLANESPACEUVS
    (180004d20). Each triangle in order maps its corners into a basis built from its plane
    normal (origin at the first corner) and gives them UV1 = (y, z) there; corners shared with
    later triangles take the later value. Normals are left alone."""
    for p in context.pieces:
        n = p.vertexCount
        if not p.uvs:
            p.uvs.append(None)
        uvs = p.uvs[0].copy() if p.uvs[0] is not None else np.zeros((n, 3), F32)
        t = validTriangles(p)
        if len(t):
            pos = p.positions
            p0, p1, p2 = pos[t[:, 0]], pos[t[:, 1]], pos[t[:, 2]]
            x = faceNormals(p0, p1, p2)
            x0, x1, x2 = x[:, 0], x[:, 1], x[:, 2]
            up = x2 >= 0
            with np.errstate(divide="ignore", invalid="ignore"):
                s = np.where(up, F32(1.0) / (x2 + F32(1.0)), F32(1.0) / (F32(1.0) - x2)).astype(F32)
            bu = -(x1 * x0 * s)
            bd = x1 * x0 * s
            y = np.where(up[:, None], np.stack([F32(1.0) - x0 * x0 * s, bu, -x0], 1),
                         np.stack([F32(1.0) - x0 * x0 * s, -bd, x0], 1)).astype(F32)
            z = np.where(up[:, None], np.stack([bu, F32(1.0) - x1 * x1 * s, -x1], 1),
                         np.stack([bd, x1 * x1 * s - F32(1.0), -x1], 1)).astype(F32)
            rows = []
            for r in (x, y, z):
                length = np.sqrt(r[:, 1] * r[:, 1] + r[:, 0] * r[:, 0] + r[:, 2] * r[:, 2])
                rescale = (length != 0) & (np.abs(F32(1.0) - length) > F32(0.001))
                with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
                    sc = (F32(1.0) / length) * (F32(1.0) / length)
                    rows.append(np.where(rescale[:, None], r * sc[:, None], r).astype(F32))
            ofs = [((F32(0.0) - p0[:, 0] * r[:, 0]) - r[:, 1] * p0[:, 1]) - r[:, 2] * p0[:, 2] for r in rows]
            values = []
            for k in range(3):
                q = pos[t[:, k]]

                def tr(i):
                    r = rows[i]
                    return r[:, 1] * q[:, 1] + r[:, 0] * q[:, 0] + r[:, 2] * q[:, 2] + ofs[i]
                values.append(np.stack([tr(1), tr(2)], axis=1))
            vals = np.stack(values, axis=1).reshape(-1, 2)
            target = uvs[:, :2].copy()
            lastWrite(t.reshape(-1), vals, target)
            uvs[:, :2] = target
        p.uvs[0] = uvs


# --- tangents ---

def generateTangents(verts, tris, backward):
    """The engine's tangent generator (noesis.dll 1800062f0) on float records (position,
    normal, uv): per-triangle UV-space derivatives averaged per vertex, made orthogonal to the
    normal; w is the handedness of the averaged bitangent."""
    n = len(verts)
    tan = np.zeros((n, 3), F32)
    bit = np.zeros((n, 3), F32)
    count = np.zeros(n, np.int64)
    if len(tris):
        t = tris[:, ::-1] if backward else tris
        v0, v1, v2 = verts[t[:, 0]], verts[t[:, 1]], verts[t[:, 2]]
        x1, x2 = v1[:, 0] - v0[:, 0], v2[:, 0] - v0[:, 0]
        y1, y2 = v1[:, 1] - v0[:, 1], v2[:, 1] - v0[:, 1]
        z1, z2 = v1[:, 2] - v0[:, 2], v2[:, 2] - v0[:, 2]
        t1, t2 = v1[:, 7] - v0[:, 7], v2[:, 7] - v0[:, 7]
        s1, s2 = v1[:, 6] - v0[:, 6], v2[:, 6] - v0[:, 6]
        det = t2 * s1 - t1 * s2
        with np.errstate(divide="ignore"):
            r = np.where(det == 0, F32(1.0), F32(1.0) / np.where(det == 0, F32(1.0), det)).astype(F32)
        sdir = np.stack([(t2 * x1 - t1 * x2) * r, (t2 * y1 - t1 * y2) * r, (t2 * z1 - t1 * z2) * r], 1).astype(F32)
        tdir = np.stack([(s1 * x2 - s2 * x1) * r, (s1 * y2 - s2 * y1) * r, (s1 * z2 - s2 * z1) * r], 1).astype(F32)
        corners = t.reshape(-1)
        np.add.at(tan, corners, np.repeat(sdir, 3, axis=0))
        np.add.at(bit, corners, np.repeat(tdir, 3, axis=0))
        np.add.at(count, corners, 1)
    s = np.where(count < 1, F32(1.0), F32(1.0) / np.maximum(count, 1).astype(F32)).astype(F32)
    tv = np.stack([s * tan[:, 0], tan[:, 1] * s, tan[:, 2] * s], 1)
    b = np.stack([s * bit[:, 0], bit[:, 1] * s, bit[:, 2] * s], 1)
    nrm = verts[:, 3:6]
    d = nrm[:, 1] * tv[:, 1] + nrm[:, 0] * tv[:, 0] + nrm[:, 2] * tv[:, 2]
    tx, ty, tz, length = _norm3(tv[:, 0] - d * nrm[:, 0], tv[:, 1] - d * nrm[:, 1], tv[:, 2] - d * nrm[:, 2])
    out = np.stack([tx, ty, tz], 1).astype(F32)
    perp = (length == 0) | (b[:, 0] * b[:, 0] + b[:, 1] * b[:, 1] + b[:, 2] * b[:, 2] == 0)
    if perp.any():
        # any perpendicular (180075070)
        nn = nrm[perp]
        f = nn[:, 0] * nn[:, 0] + nn[:, 1] * nn[:, 1]
        with np.errstate(divide="ignore"):
            rr = F32(1.0) / np.sqrt(np.where(f == 0, F32(1.0), f))
        alt = np.where((f == 0)[:, None], np.array([[1.0, 0.0, 0.0]], F32),
                       np.stack([-(rr * nn[:, 1]), nn[:, 0] * rr, np.zeros(len(nn), F32)], 1)).astype(F32)
        out[perp] = alt
        b[perp] = crossEngine(nn, alt)
    c = crossEngine(nrm, tv)
    w = np.where(c[:, 1] * b[:, 1] + c[:, 0] * b[:, 0] + c[:, 2] * b[:, 2] >= 0, F32(1.0), F32(-1.0))
    return np.concatenate([out, w[:, None]], axis=1).astype(F32)


def smoothTangents(context):
    """rpgSmoothTangents (noesis.dll 1800096c0): vertices are welded by position, normal and
    UV1 bytes, tangents are generated on the welded vertices (the engine's generator, with each
    triangle taken as (c, b, a) when the winding is backward) and every vertex gets its welded
    vertex's tangent, normalized again.

    Engine quirks kept: a vertex without a normal is welded and processed with position y = 0
    and normal (0, 0, 1) (the engine's default stores land one float early); one without UV1
    uses (0.5, 0.5)."""
    pieces = context.pieces
    tris = [validTriangles(p) for p in pieces]
    if not any(len(t) for t in tris):
        return
    records = []
    for p in pieces:
        r = np.zeros((p.vertexCount, 8), F32)
        r[:, :3] = p.positions
        if p.normals is not None:
            r[:, 3:6] = p.normals
        else:
            r[:, 1] = 0
            r[:, 5] = 1
        uv = p.uv(0)
        if uv is not None:
            r[:, 6:8] = uv[:, :2]
        else:
            r[:, 6:8] = 0.5
        records.append(r)
    allRec = np.ascontiguousarray(np.vstack(records))
    void = allRec.view(np.uint32).view(np.dtype((np.void, 32))).reshape(-1)
    _, first, ids = np.unique(void, return_index=True, return_inverse=True)
    ids = ids.reshape(-1)
    unique = allRec[first]
    corners = []
    base = 0
    for p, t in zip(pieces, tris):
        if len(t):
            corners.append(ids[base + t])
        base += p.vertexCount
    gen = generateTangents(unique, np.vstack(corners), context.backwardWinding())
    base = 0
    for p in pieces:
        g = gen[ids[base:base + p.vertexCount]]
        p.tangents = np.concatenate([normalizeRows(g[:, :3]), g[:, 3:4]], axis=1).astype(F32)
        base += p.vertexCount


def unifyBinormals(context, flip):
    """rpgUnifyBinormals (noesis.dll 180005ab0): for each triangle whose corners all have a
    tangent, a normal and UV1, the tangent w of its corners becomes 1 (-1 with `flip`), negated
    when the triangle's UVs wind clockwise (z of the normalized UV edges' cross product <= 0).
    Triangles with a degenerate UV edge are skipped; shared corners keep the last value."""
    for p in context.pieces:
        uv = p.uv(0)
        if p.tangents is None or p.normals is None or uv is None:
            continue
        t = validTriangles(p)
        if not len(t):
            continue
        u0, u1, u2 = uv[t[:, 0], :2], uv[t[:, 1], :2], uv[t[:, 2], :2]
        e1x, e1y, _, l1 = _norm3(u1[:, 0] - u0[:, 0], u1[:, 1] - u0[:, 1], np.zeros(len(t), F32))
        e2x, e2y, _, l2 = _norm3(u2[:, 0] - u0[:, 0], u2[:, 1] - u0[:, 1], np.zeros(len(t), F32))
        ok = (l1 > 0) & (l2 > 0)
        z = e1x * e2y - e2x * e1y
        w = np.where(z <= 0, F32(-1.0), F32(1.0)) * (F32(-1.0) if flip else F32(1.0))
        t, w = t[ok], w[ok]
        tangents = p.tangents.copy()
        target = tangents[:, 3].copy()
        lastWrite(t.reshape(-1), np.repeat(w, 3), target)
        tangents[:, 3] = target
        p.tangents = tangents


# --- rpgOptimize and the AndSort triangle sort ---

def engineFlags(p):
    """The engine's per-vertex attribute flags (RichPGeo vertex flags) for a piece's layout."""
    f = 1
    if p.normals is not None:
        f |= 2
    if p.uv(0) is not None:
        f |= 4
    if p.uv(1) is not None:
        f |= 8
    if p.colors is not None:
        f |= 0x10
    if p.boneIndices is not None:
        f |= 0x20
    if p.morphs:
        f |= 0x40
    if p.tangents is not None:
        f |= 0x80
    if p.userStreams:
        f |= 0x100
    if any(u is not None for u in p.uvs[2:]):
        f |= 0x400
    return f


def classOf(context, p):
    """What a vertex must share with another to be merged by rpgOptimize besides its values:
    the triangle sort key the engine stores per vertex (material, lightmap and name table
    indices, source name), its attribute flags and weight count, and (finer than the engine,
    which keeps per-vertex data) the exact layout of the pieces' arrays."""
    ids = (context.tableIndex(context.materialTable, p.material), context.tableIndex(context.materialTable, p.lightmap),
           context.tableIndex(context.nameTable, p.name), -1)
    layout = (tuple(u is not None for u in p.uvs), tuple(n is not None for _, n in p.morphs),
              tuple((s[0], s[2], s[3]) for s in p.userStreams))
    return ids, engineFlags(p), p.weightsPerVertex, layout


def vertexKeys(p):
    """Every vertex's values as the engine's vertex comparison (180004220) sees them, as rows of
    uint32: floats compare with ==, so -0 matches 0 and NaN matches nothing (flagged in the
    second array); weights, morph data and user data compare bytewise."""
    floats = [p.positions]
    if p.normals is not None:
        floats.append(p.normals)
    if p.tangents is not None:
        floats.append(p.tangents)
    for slot, uv in enumerate(p.uvs):
        if uv is not None:
            floats.append(uv[:, :2] if slot < 2 else uv)
    if p.colors is not None:
        floats.append(p.colors)
    f = np.ascontiguousarray(np.hstack(floats).astype(F32) + F32(0.0))  # -0 + 0 = +0
    nan = np.isnan(f).any(axis=1)
    cols = [f.view(np.uint32)]
    if p.boneIndices is not None:
        k = p.weightsPerVertex
        pair = np.empty((p.vertexCount, 2 * k), np.uint32)
        pair[:, 0::2] = p.boneIndices.view(np.uint32)
        pair[:, 1::2] = np.ascontiguousarray(p.boneWeights.astype(F32)).view(np.uint32)
        cols.append(pair)
    for pos, nrm in p.morphs:
        cols.append(np.ascontiguousarray(pos.astype(F32)).view(np.uint32))
        if nrm is not None:
            cols.append(np.ascontiguousarray(nrm.astype(F32)).view(np.uint32))
    for name, data, elem, flags in p.userStreams:
        if not flags & noesis.RPGVUFLAG_PERINSTANCE:
            cols.append(np.frombuffer(data, np.uint8).reshape(-1, elem).astype(np.uint32))
    return np.ascontiguousarray(np.hstack(cols)), nan


def optimize(context):
    """rpgOptimize (noesis.dll 18000d6d0). Triangles are taken in pool order; triangles with a
    repeated corner are dropped; each corner is merged with the first earlier vertex that is
    equal in every attribute (of a piece of the same class), else appended to the new pool;
    triangles whose merged corners coincide are dropped (their merged corners stay in the pool); when a triangle's corners would span
    the index limit (60000, 0x10002 with RPGOPT_NOINDEXLIMIT) it gets three fresh copies
    instead. Vertices no triangle reached are dropped. If nothing is left (or a triangle still
    spans the limit) the context is left untouched. Otherwise the triangles are sorted (see
    sortAndRegroup) and the context holds one piece per class, with its vertices at their new
    pool positions."""
    limit = 0x10002 if context.options & OPT_NOINDEXLIMIT else INDEX_LIMIT
    pieces = context.pieces
    if not pieces:
        return
    classes = [classOf(context, p) for p in pieces]
    classIds = [classes.index(c) for c in classes]
    # every vertex's merge key: equal keys are equal vertices of pieces of the same class
    keyIds = [None] * len(pieces)
    nextId = 0
    for cid in sorted(set(classIds)):
        members = [i for i, c in enumerate(classIds) if c == cid]
        rows = [vertexKeys(pieces[i]) for i in members]
        keys = np.vstack([r[0] for r in rows])
        nan = np.concatenate([r[1] for r in rows])
        if len(keys):
            void = keys.view(np.dtype((np.void, keys.dtype.itemsize * keys.shape[1]))).reshape(-1)
            _, inverse = np.unique(void, return_inverse=True)
            ids = inverse.reshape(-1).astype(np.int64) + nextId
            nextId += int(inverse.max()) + 1
            ids[nan] = nextId + np.arange(int(nan.sum()))  # a NaN vertex matches nothing
            nextId += int(nan.sum())
        else:
            ids = np.zeros(0, np.int64)
        start = 0
        for i in members:
            n = pieces[i].vertexCount
            keyIds[i] = ids[start:start + n]
            start += n

    triCorners, triPiece = [], []
    for i, p in enumerate(pieces):
        t = validTriangles(p)
        if len(t):
            t = t[(t[:, 0] != t[:, 1]) & (t[:, 0] != t[:, 2]) & (t[:, 1] != t[:, 2])]
        triCorners.append(t)
        triPiece.append(np.full(len(t), i, np.int64))
    corners = np.vstack(triCorners) if triCorners else np.zeros((0, 3), np.int64)
    cornerPiece = np.concatenate(triPiece)
    if not len(corners):
        return
    flatKeys = np.concatenate([keyIds[i][c] for i, c in enumerate(triCorners)]).reshape(-1)
    flatPiece = np.repeat(cornerPiece, 3)
    flatVert = corners.reshape(-1)

    # the new pool: each key at its first use
    uniq, first = np.unique(flatKeys, return_index=True)
    order = np.argsort(first, kind="stable")
    rank = np.empty(len(uniq), np.int64)
    rank[order] = np.arange(len(uniq))
    tris = rank[np.searchsorted(uniq, flatKeys)].reshape(-1, 3)
    poolPiece, poolVert = flatPiece[first[order]], flatVert[first[order]]
    keep = (tris[:, 0] != tris[:, 1]) & (tris[:, 0] != tris[:, 2]) & (tris[:, 1] != tris[:, 2])
    tris, triSource = tris[keep], cornerPiece[keep]
    if len(tris) and (tris.max(axis=1) - tris.min(axis=1) >= limit).any():
        # a triangle spans the index limit: its fresh copies move every later pool position,
        # so merge one corner at a time (the same up to that triangle)
        tris, triSource, poolPiece, poolVert = _mergeWithLimit(flatKeys, flatPiece, flatVert, limit)
    if not len(tris):
        return
    if len(poolPiece) >= limit - 1 and (tris.max(axis=1) - tris.min(axis=1) >= limit).any():
        return  # "::Optimize produced dangerous triangle ranges!"
    context.pieces = sortAndRegroup(pieces, classes, poolPiece, poolVert, tris, triSource)


def _mergeWithLimit(flatKeys, flatPiece, flatVert, limit):
    """The merge one corner at a time, with the fresh copies of triangles spanning the limit."""
    seen = {}
    poolPiece, poolVert, tris, source = [], [], [], []
    keys, pieceOf, vertOf = flatKeys.tolist(), flatPiece.tolist(), flatVert.tolist()
    for t in range(len(keys) // 3):
        c = []
        for k in range(3 * t, 3 * t + 3):
            v = seen.get(keys[k])
            if v is None:
                v = seen[keys[k]] = len(poolPiece)
                poolPiece.append(pieceOf[k])
                poolVert.append(vertOf[k])
            c.append(v)
        if c[0] == c[1] or c[0] == c[2] or c[1] == c[2]:
            continue
        if max(c) - min(c) >= limit:
            c = []
            for k in range(3 * t, 3 * t + 3):
                c.append(len(poolPiece))
                poolPiece.append(pieceOf[k])
                poolVert.append(vertOf[k])
        tris.append(c)
        source.append(pieceOf[3 * t])
    return (np.array(tris, np.int64).reshape(-1, 3), np.array(source, np.int64), np.array(poolPiece, np.int64),
            np.array(poolVert, np.int64))


def sortTriangles(context):
    """rpgConstructModelAndSort's triangle sort (18000ddf0 with sorting on): the context's
    triangles are sorted in place as rpgOptimize sorts them, vertices stay where they are in the
    pool. Pieces without triangles are kept as they are."""
    pieces = context.pieces
    classes = [classOf(context, p) for p in pieces]
    positions = poolPositions(pieces)
    total = max([sum(p.vertexCount for p in pieces)] + [int(pos.max()) + 1 for pos in positions if len(pos)])
    poolPiece = np.full(total, -1, np.int64)
    poolVert = np.zeros(total, np.int64)
    tris, source = [], []
    for i, (p, pos) in enumerate(zip(pieces, positions)):
        if not len(p.triangles):
            continue
        poolPiece[pos] = i
        poolVert[pos] = np.arange(len(pos))
        t = validTriangles(p)
        tris.append(pos[t])
        source.append(np.full(len(t), i, np.int64))
    if not tris or not sum(len(t) for t in tris):
        return
    out = sortAndRegroup(pieces, classes, poolPiece, poolVert, np.vstack(tris), np.concatenate(source))
    for p, pos in zip(pieces, positions):
        if not len(p.triangles):
            q = p.copy()
            q.poolIndex = pos
            out.append(q)
    context.pieces = out


def sortAndRegroup(pieces, classes, poolPiece, poolVert, tris, triSource):
    """Sort pool triangles (corners as pool positions, with their source piece) as the engine
    does (CRT qsort, comparator 180004040: material, lightmap and name table indices, source
    name, vertex flags and weight count, then the highest corner) and build one piece per
    vertex class, in sorted order, holding that class's pool vertices in pool order."""
    classKeys = sorted(set((c[0], c[1], c[2]) for c in classes))
    classRank = np.array([classKeys.index((c[0], c[1], c[2])) for c in classes], np.int64)
    high = tris.max(axis=1)
    keys = (classRank[triSource] * (int(high.max()) + 1) + high).tolist()
    order = qsortOrder(keys)
    tris, triSource = tris[order], triSource[order]

    classIndex = [classes.index(c) for c in classes]
    triClass = np.array(classIndex, np.int64)[triSource]
    poolClass = np.where(poolPiece >= 0, np.array(classIndex + [-1], np.int64)[poolPiece], -1)
    _, firstTri = np.unique(triClass, return_index=True)
    out = []
    for cid in triClass[np.sort(firstTri)].tolist():
        verts = np.nonzero(poolClass == cid)[0]
        local = np.full(len(poolPiece), -1, np.int64)
        local[verts] = np.arange(len(verts))
        template = pieces[poolPiece[verts[0]]]
        piece = gather(pieces, template, poolPiece[verts], poolVert[verts])
        piece.triangles = local[tris[triClass == cid]]
        piece.poolIndex = verts
        out.append(piece)
    # a class whose triangles all merged degenerate keeps its pool vertices (the engine rebuilds
    # the pool from every merged corner, so rpgGetVertexCount counts them): a piece without
    # triangles, after the others
    done = set(triClass.tolist())
    _, firstPool = np.unique(poolClass, return_index=True)
    for cid in poolClass[np.sort(firstPool)].tolist():
        if cid < 0 or cid in done:
            continue
        verts = np.nonzero(poolClass == cid)[0]
        piece = gather(pieces, pieces[poolPiece[verts[0]]], poolPiece[verts], poolVert[verts])
        piece.triangles = np.zeros((0, 3), np.int64)
        piece.poolIndex = verts
        out.append(piece)
    return out


def gather(pieces, template, srcPiece, srcVert):
    """A piece with the template's name, material and layout holding the given (piece,
    vertex)s (zeros from pieces without an attribute)."""
    from rapi.rpgbuild import _take

    out = Piece(template.name, template.material, template.lightmap)
    out.positions = _take(pieces, srcPiece, srcVert, lambda p: p.positions, 3)
    if template.normals is not None:
        out.normals = _take(pieces, srcPiece, srcVert, lambda p: p.normals, 3)
    if template.tangents is not None:
        out.tangents = _take(pieces, srcPiece, srcVert, lambda p: p.tangents, 4)
    if template.colors is not None:
        out.colors = _take(pieces, srcPiece, srcVert, lambda p: p.colors, 4)
    out.uvs = [_take(pieces, srcPiece, srcVert, lambda p, s=s: p.uv(s), 3) if u is not None else None
               for s, u in enumerate(template.uvs)]
    k = template.weightsPerVertex
    if template.boneIndices is not None:
        out.boneIndices = _take(pieces, srcPiece, srcVert, lambda p: p.boneIndices, k, np.int32)
        out.boneWeights = _take(pieces, srcPiece, srcVert, lambda p: p.boneWeights, k)
    for f, (_, nrm) in enumerate(template.morphs):
        pos = _take(pieces, srcPiece, srcVert, lambda p, f=f: p.morphs[f][0] if f < len(p.morphs) else None, 3)
        nn = None
        if nrm is not None:
            nn = _take(pieces, srcPiece, srcVert, lambda p, f=f: p.morphs[f][1] if f < len(p.morphs) else None, 3)
        out.morphs.append((pos, nn))
    for u, (name, data, elem, flags) in enumerate(template.userStreams):
        if flags & noesis.RPGVUFLAG_PERINSTANCE:
            out.userStreams.append([name, data, elem, flags])
            continue

        def rows(p, u=u, elem=elem):
            if u >= len(p.userStreams):
                return None
            return np.frombuffer(p.userStreams[u][1], np.uint8).reshape(-1, elem)
        out.userStreams.append([name, _take(pieces, srcPiece, srcVert, rows, elem, np.uint8).tobytes(), elem, flags])
    return out


def qsortOrder(keys):
    """The order in which the Visual Studio 2010 CRT qsort (noesis.dll 180178c80) leaves
    `keys` (ints compared as they are): median-of-three quicksort with an explicit stack and a
    selection sort for partitions of up to 8 elements. Not stable; this reproduces the order it
    leaves equal elements in. When every key is distinct any sort gives that order."""
    n = len(keys)
    if n < 2:
        return np.arange(n)
    if len(set(keys)) == n:
        return np.argsort(np.array(keys, dtype=object) if max(keys) >= 1 << 62 else np.array(keys, np.int64),
                          kind="stable")
    v = list(range(n))
    k = keys
    stack = []
    lo, hi = 0, n - 1
    while True:
        size = hi - lo + 1
        if size <= 8:
            h = hi
            while h > lo:
                mx = lo
                for q in range(lo + 1, h + 1):
                    if k[v[q]] > k[v[mx]]:
                        mx = q
                v[mx], v[h] = v[h], v[mx]
                h -= 1
        else:
            mid = lo + size // 2
            if k[v[lo]] > k[v[mid]]:
                v[lo], v[mid] = v[mid], v[lo]
            if k[v[lo]] > k[v[hi]]:
                v[lo], v[hi] = v[hi], v[lo]
            if k[v[mid]] > k[v[hi]]:
                v[mid], v[hi] = v[hi], v[mid]
            loguy, higuy = lo, hi
            while True:
                if mid > loguy:
                    while True:
                        loguy += 1
                        if loguy >= mid or k[v[loguy]] > k[v[mid]]:
                            break
                if mid <= loguy:
                    while True:
                        loguy += 1
                        if loguy > hi or k[v[loguy]] > k[v[mid]]:
                            break
                while True:
                    higuy -= 1
                    if higuy <= mid or not k[v[higuy]] > k[v[mid]]:
                        break
                if higuy < loguy:
                    break
                v[loguy], v[higuy] = v[higuy], v[loguy]
                if mid == higuy:
                    mid = loguy
            higuy += 1
            if mid < higuy:
                while True:
                    higuy -= 1
                    if higuy <= mid or k[v[higuy]] != k[v[mid]]:
                        break
            if mid >= higuy:
                while True:
                    higuy -= 1
                    if higuy <= lo or k[v[higuy]] != k[v[mid]]:
                        break
            if higuy - lo >= hi - loguy:
                if lo < higuy:
                    stack.append((lo, higuy))
                if loguy < hi:
                    lo = loguy
                    continue
            else:
                if loguy < hi:
                    stack.append((loguy, hi))
                if lo < higuy:
                    hi = higuy
                    continue
        if not stack:
            break
        lo, hi = stack.pop()
    return np.array(v, np.int64)


# --- rpgSkinPreconstructedVertsToBones ---

def skinToBones(context, mats, start, count):
    """Transform vertices given in bone space into model space: each vertex becomes the
    weight-blended result of its bones' matrices (12 floats each: rows, origin). `start` and
    `count` (None: to the end) select vertices by their index in the context's vertex pool.
    Normals and tangents are blended without the translation and normalized."""
    if not mats:
        return
    bones = np.array(mats, F32).reshape(-1, 4, 3)
    end = start + count if count is not None else None
    for p, pos in zip(context.pieces, poolPositions(context.pieces)):
        if p.boneIndices is None or p.boneWeights is None:
            continue
        sel = pos >= start
        if end is not None:
            sel &= pos < end
        if not sel.any():
            continue
        idx, wts = p.boneIndices[sel], p.boneWeights[sel]

        def blend(v, translate):
            o = np.zeros((len(v), 3), F32)
            for j in range(idx.shape[1]):
                b, w = idx[:, j], wts[:, j]
                ok = (w != 0) & (b >= 0) & (b < len(bones))
                m = bones[np.clip(b, 0, len(bones) - 1)]
                r = v[:, 0:1] * m[:, 0] + v[:, 1:2] * m[:, 1] + v[:, 2:3] * m[:, 2]
                if translate:
                    r = r + m[:, 3]
                o = np.where(ok[:, None], o + r * w[:, None], o).astype(F32)
            return o

        def unit(v):
            length = np.sqrt((v * v).sum(axis=1, dtype=F32))
            return np.where((length > 0)[:, None], v / np.where(length > 0, length, 1)[:, None], v).astype(F32)

        positions = p.positions.copy()
        positions[sel] = blend(p.positions[sel], True)
        p.positions = positions
        if p.normals is not None:
            normals = p.normals.copy()
            normals[sel] = unit(blend(p.normals[sel], False))
            p.normals = normals
        if p.tangents is not None:
            tangents = p.tangents.copy()
            tangents[sel, :3] = unit(blend(p.tangents[sel, :3], False))
            p.tangents = tangents
