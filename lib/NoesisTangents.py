"""Tangents for the per-pixel lighting and PBR shaders' normal maps (a port of openoesis'
host.py generateTangents, the engine's tangent generator noesis.dll 1800062f0 behind
rpgCalcTangents): the preview generates them for a mesh whose material has a normal map when
the mesh has none of its own."""
import numpy as np


def meshTangents(mesh, count):
    """A mesh's own tangents as (count, 4) float32 (xyz, bitangent sign), None without them:
    a `tangents` array (n, 4), or NoeMesh.tangents as NoeMat43s (row 0 the normal, row 1 the
    tangent, row 2 the bitangent; the sign is the bitangent's side of normal x tangent)."""
    from rapi.Context import meshArray

    value = meshArray(mesh, "tangents")
    if value is None or len(value) != count:
        return None
    try:
        a = np.asarray(value, np.float32)
    except (TypeError, ValueError):
        a = None
    if a is not None and a.ndim == 2 and a.shape[1] >= 4:
        return np.ascontiguousarray(a[:, :4])
    try:
        rows = np.array([[list(m[r]) for r in range(3)] for m in value], np.float32)
    except (TypeError, ValueError, IndexError):
        return None
    if rows.shape != (count, 3, 3):
        return None
    nrm, tan, bit = rows[:, 0], rows[:, 1], rows[:, 2]
    w = np.where(np.sum(np.cross(nrm, tan) * bit, axis=1) >= 0.0, 1.0, -1.0).astype(np.float32)
    return np.ascontiguousarray(np.concatenate([tan, w[:, None]], axis=1))


def generateTangents(positions, normals, uvs, triangles):
    """Per-vertex tangents (n, 4) as the engine's generator makes them: each triangle's
    UV-space derivatives dP/du and dP/dv are averaged per vertex, dP/du is made orthogonal to
    the normal and normalized, and w is the handedness, sign(dot(cross(normal, dP/du), dP/dv)).
    A vertex with a degenerate result gets any perpendicular of its normal."""
    p = np.asarray(positions, np.float32).reshape(-1, 3)
    nrm = np.asarray(normals, np.float32).reshape(-1, 3)
    uv = np.asarray(uvs, np.float32).reshape(-1, 2)
    n = len(p)
    tris = np.asarray(triangles, np.int64).reshape(-1, 3)
    tan = np.zeros((n, 3), np.float32)
    bit = np.zeros((n, 3), np.float32)
    count = np.zeros(n, np.float32)
    if len(tris):
        p0, p1, p2 = p[tris[:, 0]], p[tris[:, 1]], p[tris[:, 2]]
        u0, u1, u2 = uv[tris[:, 0]], uv[tris[:, 1]], uv[tris[:, 2]]
        e1, e2 = p1 - p0, p2 - p0
        s1, s2 = (u1[:, 0] - u0[:, 0])[:, None], (u2[:, 0] - u0[:, 0])[:, None]
        t1, t2 = (u1[:, 1] - u0[:, 1])[:, None], (u2[:, 1] - u0[:, 1])[:, None]
        det = t2 * s1 - t1 * s2
        # the engine's quirk: a degenerate UV triangle adds its unscaled terms
        r = np.where(det == 0.0, np.float32(1.0), np.float32(1.0) / np.where(det == 0.0, np.float32(1.0), det))
        sdir = (t2 * e1 - t1 * e2) * r
        tdir = (s1 * e2 - s2 * e1) * r
        for k in range(3):
            np.add.at(tan, tris[:, k], sdir)
            np.add.at(bit, tris[:, k], tdir)
            np.add.at(count, tris[:, k], 1.0)
    scale = np.where(count < 1, np.float32(1.0), np.float32(1.0) / np.maximum(count, 1))[:, None]
    tan *= scale
    bit *= scale
    t = tan - np.sum(nrm * tan, axis=1, keepdims=True) * nrm
    length = np.linalg.norm(t, axis=1)
    bad = (length == 0.0) | (np.sum(bit * bit, axis=1) == 0.0)
    t = t / np.where(length == 0.0, 1.0, length)[:, None]
    if bad.any():
        # any perpendicular of the normal (the engine's 180075070)
        nb = nrm[bad]
        f = nb[:, 0] ** 2 + nb[:, 1] ** 2
        rf = np.where(f == 0.0, 0.0, 1.0 / np.sqrt(np.where(f == 0.0, 1.0, f)))
        perp = np.stack([-rf * nb[:, 1], rf * nb[:, 0], np.zeros_like(rf)], axis=1)
        perp[f == 0.0] = (1.0, 0.0, 0.0)
        t[bad] = perp
        bit[bad] = np.cross(nb, perp)
    w = np.where(np.sum(np.cross(nrm, tan) * bit, axis=1) >= 0.0, 1.0, -1.0)
    return np.ascontiguousarray(np.concatenate([t, w[:, None]], axis=1), dtype=np.float32)
