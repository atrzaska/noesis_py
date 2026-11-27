"""Mesh and keyframe arrays for noesis_py models (openoesis' model.py, for noesis_py's meshes).

rapi.rpgConstructModel meshes keep the bound buffers as numpy arrays (rapi/Context.py): every
committed mesh shares the whole bound vertex buffers and its own index buffer (strips and fans
as given), bone indices are local to the mesh's bone map, integer colours/weights are raw.
meshArrays() turns that into what Noesis' rpgeo would have built (triangles, only the vertices
the mesh uses, model bone indices, normalised weights); exportMesh() builds a NoeMesh with the
official attribute types (NoeVec3 lists, NoeVertWeight, ...) from it, which the writers get.

NoeKeyFramedBone channels can be given as arrays (setKeyArrays); the rotationKeys/... lists are
built the first time a plugin reads them, and samplers/writers read keyArrays().
"""
import numpy as np

import noesis
from rapi.Context import ARRAYS, triangulate


def _float(arr, width=None):
    if arr is None or not hasattr(arr, "shape") or not len(arr):
        return None
    a = np.asarray(arr)
    if a.dtype.kind in "iu":
        # normalised integer data (colours, weights)
        a = a.astype(np.float64) / float(np.iinfo(a.dtype).max)
    a = a.astype(np.float32)
    if a.ndim == 1:
        a = a.reshape(-1, 1)
    if width is not None and a.shape[1] < width:
        a = np.hstack([a, np.zeros((len(a), width - a.shape[1]), np.float32)])
    return a


def _lazyArrays(mesh):
    """meshArrays of an rpgeo-built mesh (rapi/Context.py's arrays), or None."""
    d = mesh.__dict__
    raw = d.get(ARRAYS)
    if raw is None:
        return None

    def get(name):
        # a list the plugin set (or built) wins over the raw array
        return d[name] if name in d else raw.get(name)

    positions = get("positions")
    positions = np.asarray([tuple(p)[:3] for p in positions], np.float32) if isinstance(positions, list) else _float(
        positions, 3)
    if positions is None:
        positions = np.zeros((0, 3), np.float32)
    n = len(positions)
    indices = get("indices")
    tris = triangulate(indices if indices is not None else [], getattr(mesh, "shape", noesis.RPGEO_TRIANGLE))
    if len(tris) and tris.max() >= n:
        tris = tris[(tris < n).all(axis=1)]

    def perVertex(name, width):
        v = get(name)
        if isinstance(v, list):
            v = np.asarray([tuple(x) for x in v], np.float32) if v else None
        v = _float(v)
        if v is None or len(v) != n:
            return None
        return v[:, :width] if v.shape[1] >= width else np.hstack([v, np.zeros((n, width - v.shape[1]), np.float32)])

    normals = perVertex("normals", 3)
    uvs = perVertex("uvs", 2)
    uvs1 = perVertex("lmUVs", 2)
    colors = perVertex("colors", 4)
    if colors is not None:
        raw_c = raw.get("colors")
        if hasattr(raw_c, "shape") and raw_c.ndim == 2 and raw_c.shape[1] < 4:
            colors[:, 3] = 1.0  # no alpha channel bound
    boneIndices = boneWeights = None
    w, bi = raw.get("weights"), raw.get("boneIndexBuffer")
    if hasattr(w, "shape") and hasattr(bi, "shape") and len(w) == n and len(bi) == n:
        local = np.asarray(bi).astype(np.int64).reshape(n, -1)
        wts = np.asarray(w).astype(np.float64).reshape(n, -1)
        k = min(local.shape[1], wts.shape[1])
        local, wts = local[:, :k], wts[:, :k]
        boneMap = list(getattr(mesh, "boneMap", None) or [])
        if boneMap:
            lut = np.array(boneMap + [0], dtype=np.int64)
            local = lut[np.clip(local, 0, len(boneMap))]
        total = wts.sum(axis=1, keepdims=True)
        total[total == 0] = 1.0
        boneIndices, boneWeights = local.astype(np.int32), (wts / total).astype(np.float32)
    # only the vertices the triangles use, as Noesis' commit does
    if len(tris):
        used, remap = np.unique(tris, return_inverse=True)
        tris = remap.reshape(-1, 3)
    else:
        used = np.zeros(0, np.int64)

    def pick(a):
        return a[used] if a is not None else None

    return {
        "positions": positions[used], "normals": pick(normals), "uvs": pick(uvs), "uvs1": pick(uvs1),
        "uvx": [], "colors": pick(colors), "triangles": tris.astype(np.uint32).reshape(-1),
        "boneIndices": pick(boneIndices), "boneWeights": pick(boneWeights), "tangents": None, "morphs": [],
        "twoSided": False,
    }


def _vecs(values, width):
    if not values:
        return None
    return np.array([tuple(v)[:width] for v in values], dtype=np.float32).reshape(-1, width)


def meshArrays(mesh):
    """Numpy arrays of a NoeMesh: positions (n,3), normals, uvs (n,2), uvs1, uvx (list), colors
    (n,4), triangles (flat), boneIndices/boneWeights (n,k) (model bone indices), tangents (n,4),
    morphs (list of (positions, normals or None)); None where absent."""
    lazy = _lazyArrays(mesh)
    if lazy is not None:
        return lazy
    weights = getattr(mesh, "weights", None)
    out = {
        "positions": _vecs(mesh.positions, 3),
        "normals": _vecs(getattr(mesh, "normals", None), 3),
        "colors": _vecs(getattr(mesh, "colors", None), 4),
        "uvs": _vecs(getattr(mesh, "uvs", None), 2),
        "uvs1": _vecs(getattr(mesh, "lmUVs", None), 2),
        "uvx": [_vecs(u, 2) for u in (getattr(mesh, "uvxList", None) or [])],
        "triangles": np.array(list(mesh.indices or []), dtype=np.uint32),
        "boneIndices": None, "boneWeights": None, "tangents": None, "twoSided": False,
        "morphs": [(_vecs(f.positions, 3), _vecs(f.normals, 3)) for f in (getattr(mesh, "morphList", None) or [])],
    }
    if weights:
        k = max(len(w.indices) for w in weights)
        idx = np.zeros((len(weights), k), np.int32)
        wts = np.zeros((len(weights), k), np.float32)
        for i, w in enumerate(weights):
            idx[i, :len(w.indices)] = w.indices
            wts[i, :len(w.weights)] = w.weights
        out["boneIndices"], out["boneWeights"] = idx, wts
    return out


def exportMesh(mesh):
    """The NoeMesh a writer gets for `mesh`: rpgeo-built meshes (rapi/Context.py arrays) become
    plain NoeMeshes with Noesis' attribute types and only the vertices they use; other meshes
    are returned as they are."""
    import inc_noesis as N

    if mesh.__dict__.get(ARRAYS) is None:
        return mesh
    a = _lazyArrays(mesh)
    vec3 = lambda arr: [N.NoeVec3(tuple(v)) for v in arr.tolist()] if arr is not None else []  # noqa: E731
    out = N.NoeMesh(a["triangles"].tolist(), vec3(a["positions"]), mesh.name, mesh.matName)
    # the rest of the mesh as it is, without noesis_py's commit details (now triangles)
    skip = {ARRAYS, "indices", "positions", "name", "matName", "normals", "uvs", "lmUVs", "colors", "weights",
            "boneIndexBuffer", "shape", "type", "numIdx", "usePlotMap", "uvScaleBias"}
    for key, value in mesh.__dict__.items():
        if key not in skip:
            out.__dict__[key] = value
    out.boneMap = []  # the weights below are model bone indices
    out.setNormals(vec3(a["normals"]))
    if a["uvs"] is not None:
        out.setUVs([N.NoeVec3((u, v, 0.0)) for u, v in a["uvs"].tolist()])
    if a["uvs1"] is not None:
        out.setUVs([N.NoeVec3((u, v, 0.0)) for u, v in a["uvs1"].tolist()], 1)
    if a["colors"] is not None:
        out.setColors([N.NoeVec4(tuple(c)) for c in a["colors"].tolist()])
    if a["boneIndices"] is not None:
        out.setWeights([N.NoeVertWeight(i, w) for i, w in zip(a["boneIndices"].tolist(), a["boneWeights"].tolist())])
    return out


def exportModel(mdl):
    """A shallow copy of `mdl` whose meshes are exportMesh()es (the model itself unchanged)."""
    import copy

    if not any(m.__dict__.get(ARRAYS) is not None for m in mdl.meshes):
        return mdl
    out = copy.copy(mdl)
    out.meshes = [exportMesh(m) for m in mdl.meshes]
    return out


def engineMaterial(name):
    """The NoeMaterial NoesisPython makes from a default engine material: texture name =
    material name."""
    import inc_noesis as N

    mat = N.NoeMaterial(name, name)
    mat.setFlags(0, 0)
    mat.setAlphaTest(0.0)
    mat.setDiffuseColor(N.NoeVec4((1.0, 1.0, 1.0, 1.0)))
    mat.setSpecularColor(N.NoeVec4((1.0, 1.0, 1.0, 32.0)))
    mat.setFlags2(0)
    mat.setAmbientColor(N.NoeVec4((0.0, 0.0, 0.0, 0.0)))
    mat.setEnvColor(N.NoeVec4((1.0, 1.0, 1.0, float(np.float32(0.8)))))
    mat.setRimLighting(N.NoeVec3((0.0, 0.0, 0.0)), 0.0, 0.0, 0.0, N.NoeVec3((0.0, 0.0, 0.0)))
    mat.setRoughness(1.0, 0.0)
    mat.setMetal(1.0, 0.0)
    mat.setAnisotropy(0.0, 0.0)
    mat.setOcclusionScale(1.0)
    return mat


# NoeKeyFramedBone channels kept as arrays (setKeyArrays), built into NoeKeyFramedValue lists
# by a __getattr__ hook the first time a plugin reads rotationKeys/translationKeys/scaleKeys
KEYS = "__openoesis_keys__"
CHANNELS = {"rotation": "rotationKeys", "translation": "translationKeys", "scale": "scaleKeys"}
KEY_ATTRS = {v: k for k, v in CHANNELS.items()}


def setKeyArrays(kb, rotation=None, translation=None, scale=None):
    """Gives a NoeKeyFramedBone channels as arrays instead of NoeKeyFramedValue lists; each is
    (times (n,), values (n,k)): rotation quaternions (n,4) as NoeQuat values, translation (n,3)
    as NoeVec3, scale (n,3) as NoeVec3 (NOEKF_SCALE_VECTOR_3) or (n,)/(n,1) as floats
    (NOEKF_SCALE_SCALAR_1). Sets the channel's type and linear interpolation as setRotation &
    co. would; the key lists are built the first time something reads them."""
    installHooks()
    store = kb.__dict__.setdefault(KEYS, {})
    types = {"rotation": noesis.NOEKF_ROTATION_QUATERNION_4, "translation": noesis.NOEKF_TRANSLATION_VECTOR_3}
    for channel, arg in (("rotation", rotation), ("translation", translation), ("scale", scale)):
        if arg is None:
            continue
        times, values = arg
        times = np.asarray(times).reshape(-1)
        values = np.asarray(values)
        if values.ndim == 1:
            values = values.reshape(-1, 1)
        if channel == "scale":
            ktype = noesis.NOEKF_SCALE_SCALAR_1 if values.shape[1] == 1 else noesis.NOEKF_SCALE_VECTOR_3
        else:
            ktype = types[channel]
        setattr(kb, channel + "Type", ktype)
        setattr(kb, channel + "Interpolation", noesis.NOEKF_INTERPOLATE_LINEAR)
        kb.__dict__.pop(CHANNELS[channel], None)
        store[channel] = (times, values)


def _buildKeys(times, values):
    import inc_noesis as N

    t = times.tolist()
    if values.shape[1] == 4:
        return [N.NoeKeyFramedValue(a, N.NoeQuat(tuple(v))) for a, v in zip(t, values.tolist())]
    if values.shape[1] == 3:
        return [N.NoeKeyFramedValue(a, N.NoeVec3(tuple(v))) for a, v in zip(t, values.tolist())]
    return [N.NoeKeyFramedValue(a, v) for a, v in zip(t, values[:, 0].tolist())]


def _noeKFBoneGetattr(self, name):
    # only reached when normal lookup fails, i.e. for key lists not built yet
    channel = KEY_ATTRS.get(name)
    store = self.__dict__.get(KEYS)
    if channel is not None and store is not None and channel in store:
        value = _buildKeys(*store[channel])
        self.__dict__[name] = value
        return value
    raise AttributeError("'NoeKeyFramedBone' object has no attribute '%s'" % name)


def _keyValues(keys):
    import inc_noesis as N

    attr = {N.NoeQuat: "quat", N.NoeVec3: "vec3"}.get(type(keys[0].value))
    if attr is not None and all(type(k.value) is type(keys[0].value) for k in keys):
        try:
            return np.array([getattr(k.value, attr) for k in keys], np.float64)
        except (TypeError, ValueError):
            pass

    def one(value):
        try:
            return list(value)
        except TypeError:
            return [float(value)]
    return np.array([one(k.value) for k in keys], np.float64)


def keyArrays(kb, channel):
    """(times (n,), values (n,k)) float64 arrays of a NoeKeyFramedBone channel ("rotation",
    "translation" or "scale"), or None without keys."""
    attr = CHANNELS[channel]
    d = kb.__dict__
    store = d.get(KEYS)
    if attr not in d and store is not None and channel in store:
        times, values = store[channel]
        if not len(times):
            return None
        return np.asarray(times, np.float64), np.asarray(values, np.float64)
    keys = getattr(kb, attr, None)
    if not keys:
        return None
    return np.array([float(k.time) for k in keys], np.float64), _keyValues(keys)


def installHooks():
    import inc_noesis

    if getattr(inc_noesis.NoeKeyFramedBone, "__getattr__", None) is not _noeKFBoneGetattr:
        inc_noesis.NoeKeyFramedBone.__getattr__ = _noeKFBoneGetattr
