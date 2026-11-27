"""rpgeo processing passes over the committed meshes: rpgFlatNormals.

Ported from openoesis (crates/openoesis-core/src/rpgeo_ops.rs), which follows noesis.dll, for
noesis_py's Context: every committed mesh keeps the bound vertex buffers (numpy arrays) and its
own index buffer; its triangles are the index buffer triangulated as the viewer does
(Context.triangulate), and only triangles whose corners are inside the vertex buffer count.
Everything is computed in 32-bit float in the engine's operation order.
"""
import numpy as np

import noesis
from rapi.Context import ARRAYS, triangulate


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
