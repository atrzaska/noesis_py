"""Shared helpers of the export pass steps: the engine's argument parsing, its 4x3 matrix math
in 32-bit float (noesis.dll, same operation order), and reading/replacing a NoeMesh's vertex
arrays whether they are rpgConstructModel's native arrays or lists a plugin set.

Matrices are 12 floats in NoeMat43 row order (the engine's layout). xform(m, v) is
Math_TransformPointByMatrix (180071f10): v'[i] = m[3i]*v[0] + m[3i+1]*v[1] + m[3i+2]*v[2] + m[9+i].

As openoesis' python/openoesis/exportpass/_engine.py (already numpy there). matmul, inverse,
xform and xformNormal give the same bits as noesis_py's noesis.mat43Mul / mat43Inverse /
mat43TransformPoint / mat43TransformNormal (tests/test_transform.py), as openoesis' do with its
native module.
"""
import re

import numpy as np

from openoesis.smoothnorm import atof, normalize  # noqa: F401 (re-exported for the steps)

f32 = np.float32


def atoi(text):
    """C atoi: the leading integer, 0 without one."""
    m = re.match(r"\s*([+-]?\d+)", text or "")
    return int(m.group(1)) if m else 0


def floats(arg, n):
    """An option's n numbers (atof, then float as the handlers store them)."""
    args = arg if isinstance(arg, tuple) else (arg,)
    return np.array([atof(a) for a in args[:n]] + [0.0] * (n - len(args[:n])), np.float32)


# --- matrices: (..., 12) float32 arrays ---

def matFromNoe(m):
    return np.array([float(x) for r in tuple(m)[:4] for x in tuple(r)[:3]], np.float32)


def matToNoe(a):
    import inc_noesis as N

    v = [float(x) for x in np.asarray(a, np.float32).tolist()]
    return N.NoeMat43((N.NoeVec3(tuple(v[0:3])), N.NoeVec3(tuple(v[3:6])), N.NoeVec3(tuple(v[6:9])),
                       N.NoeVec3(tuple(v[9:12]))))


def matmul(a, b):
    """Math_MatrixMultiply (180073980): b, then a (out = a o b)."""
    a, b = np.asarray(a, np.float32), np.asarray(b, np.float32)
    out = np.empty(np.broadcast_shapes(a.shape, b.shape), np.float32)
    for i in range(3):
        for j in range(3):
            out[..., 3 * i + j] = a[..., 3 * i] * b[..., j] + a[..., 3 * i + 1] * b[..., 3 + j] + a[..., 3 * i + 2] * b[..., 6 + j]
        out[..., 9 + i] = a[..., 3 * i] * b[..., 9] + a[..., 3 * i + 1] * b[..., 10] + a[..., 3 * i + 2] * b[..., 11] + a[..., 9 + i]
    return out


def inverse(m):
    """Math_MatrixInverse (180072020): the rotation transposed, each row rescaled by
    (1 / len)^2 unless its length is 0 or within 0.001 of 1, and the translation inverted."""
    m = np.asarray(m, np.float32)
    o = np.empty_like(m)
    one = f32(1.0)
    for r in range(3):
        row = np.stack([m[..., r], m[..., 3 + r], m[..., 6 + r]], axis=-1)
        length = np.sqrt(row[..., 0] * row[..., 0] + row[..., 1] * row[..., 1] + row[..., 2] * row[..., 2])
        rescale = (length != 0) & (np.abs(one - length) > f32(0.001))
        inv = one / np.where(length != 0, length, one)
        s = inv * inv
        o[..., 3 * r:3 * r + 3] = np.where(rescale[..., None], row * s[..., None], row)
    for r in range(3):
        o[..., 9 + r] = f32(0.0) - o[..., 3 * r] * m[..., 9] - o[..., 3 * r + 1] * m[..., 10] - o[..., 3 * r + 2] * m[..., 11]
    return o


def xform(m, v):
    """Math_TransformPointByMatrix (180071f10) on (n,3) points."""
    v = np.asarray(v, np.float32)
    return np.stack([m[3 * i] * v[:, 0] + m[3 * i + 1] * v[:, 1] + m[3 * i + 2] * v[:, 2] + m[9 + i]
                     for i in range(3)], axis=1).astype(np.float32)


def xformNormal(m, v):
    """Math_TransformPointByMatrixNoTrans (180071fa0) on (n,3) vectors."""
    v = np.asarray(v, np.float32)
    return np.stack([m[3 * i] * v[:, 0] + m[3 * i + 1] * v[:, 1] + m[3 * i + 2] * v[:, 2]
                     for i in range(3)], axis=1).astype(np.float32)


def anglesToMat(angles):
    """Math_AnglesToMat (180072c70), as the -rotate handler builds its matrix."""
    import inc_noesis as N
    import noesis

    return matFromNoe(noesis.anglesToMat43(N.NoeAngles(tuple(float(a) for a in angles))))


def boneParents(bones):
    """Each bone's parent position in the list (-1 for a root), as openoesis.anim resolves them:
    parentName, else parentIndex matched to the bones' indices."""
    byIndex = {b.index: i for i, b in enumerate(bones)}
    byName = {b.name: i for i, b in enumerate(bones)}
    out = []
    for b in bones:
        p = -1
        if b.parentName is not None and b.parentName in byName:
            p = byName[b.parentName]
        elif b.parentIndex is not None and b.parentIndex >= 0 and b.parentIndex in byIndex:
            p = byIndex[b.parentIndex]
        out.append(p)
    return out


# --- mesh arrays ---

def _native(mesh, attr):
    """The native arrays when the mesh's `attr` list was neither built nor set."""
    from openoesis.model import DATA

    d = mesh.__dict__
    native = d.get(DATA)
    return native if native is not None and attr not in d else None


def _vecs(values, width):
    if not values:
        return None
    return np.array([tuple(v)[:width] for v in values], np.float32).reshape(-1, width)


def _noeVecs(arr):
    import inc_noesis as N

    if arr is None:
        return []
    cls = N.NoeVec4 if arr.shape[1] == 4 else N.NoeVec3
    return [cls(tuple(v)) for v in arr.tolist()]


_VEC = {"positions": 3, "normals": 3, "colors": 4}


def getArray(mesh, name):
    """A writable float32 copy of positions (n,3), normals (n,3) or colors (n,4); None if absent."""
    native = _native(mesh, name)
    if native is not None:
        a = native.get(name)
        return None if a is None else np.array(a, np.float32)
    return _vecs(getattr(mesh, name, None), _VEC[name])


def setArray(mesh, name, arr):
    native = _native(mesh, name)
    if native is not None:
        native[name] = None if arr is None else np.ascontiguousarray(arr, np.float32)
    else:
        setattr(mesh, name, _noeVecs(arr))


def getTriangles(mesh):
    native = _native(mesh, "indices")
    if native is not None:
        return np.array(native["triangles"], np.uint32)
    return np.array(getattr(mesh, "indices", None) or [], np.uint32)


def setTriangles(mesh, tris):
    native = _native(mesh, "indices")
    if native is not None:
        native["triangles"] = np.ascontiguousarray(tris, np.uint32)
    else:
        mesh.indices = [int(i) for i in tris]


_UV_ATTRS = ("uvs", "lmUVs")


def getUV(mesh, channel):
    """UV channel `channel` (0 uvs, 1 lmUVs, 2.. uvxList) as (n,3) float32, None if absent."""
    attr = _UV_ATTRS[channel] if channel < 2 else "uvxList"
    native = _native(mesh, attr)
    if native is not None:
        uvs = native["uvs"]
        return np.array(uvs[channel], np.float32) if channel < len(uvs) and uvs[channel] is not None else None
    if channel < 2:
        return _vecs(getattr(mesh, attr, None), 3)
    uvx = getattr(mesh, "uvxList", None) or []
    return _vecs(uvx[channel - 2], 3) if channel - 2 < len(uvx) else None


def setUV(mesh, channel, arr):
    attr = _UV_ATTRS[channel] if channel < 2 else "uvxList"
    native = _native(mesh, attr)
    if native is not None:
        uvs = list(native["uvs"])
        uvs[channel] = np.ascontiguousarray(arr, np.float32)
        native["uvs"] = uvs
    elif channel < 2:
        setattr(mesh, attr, _noeVecs(arr))
    else:
        uvx = list(mesh.uvxList)
        uvx[channel - 2] = _noeVecs(arr)
        mesh.uvxList = uvx


def getMorphs(mesh):
    """[[positions (n,3) or None, normals (n,3) or None], ...] writable float32 copies."""
    native = _native(mesh, "morphList")
    if native is not None:
        return [[None if p is None else np.array(p, np.float32), None if n is None else np.array(n, np.float32)]
                for p, n in native.get("morphs", [])]
    return [[_vecs(f.positions, 3), _vecs(f.normals, 3)] for f in (getattr(mesh, "morphList", None) or [])]


def setMorphs(mesh, frames):
    native = _native(mesh, "morphList")
    if native is not None:
        native["morphs"] = [(p, n) for p, n in frames]
        return
    for f, (p, n) in zip(mesh.morphList, frames):
        f.positions = _noeVecs(p)
        f.normals = _noeVecs(n)


def clearTangents(mesh):
    native = _native(mesh, "tangents")
    if native is not None:
        native["tangents"] = None
    else:
        mesh.tangents = []
