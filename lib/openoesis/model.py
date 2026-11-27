"""Mesh and keyframe arrays for noesis_py models (openoesis' model.py).

rapi.rpgConstructModel returns NoeMeshes as Noesis builds them (rapi/rpgbuild.py): triangle
lists, only the vertices each mesh uses, model bone indices, normalized weights. Their vertex
data stays in numpy arrays; the usual attribute lists (NoeVec3, NoeVertWeight, ...) are built
the first time a plugin reads them. meshArrays() gives writers the arrays without building
those lists (or converts the lists of a plugin-built mesh).

NoeKeyFramedBone channels can be given as arrays (setKeyArrays); the rotationKeys/... lists are
built the first time a plugin reads them, and samplers/writers read keyArrays().
"""
import numpy as np

import noesis
from rapi.rpgbuild import ARRAYS

DATA = ARRAYS  # the arrays of an rpgConstructModel mesh in its __dict__ (openoesis' name)


def _vecs(values, width):
    if not values:
        return None
    return np.array([tuple(v)[:width] for v in values], dtype=np.float32).reshape(-1, width)


def _tan4(mats):
    """NoeMesh.tangents matrices (rows normal, bitangent, tangent) -> (n,4) tangents with the
    bitangent sign in w, or None."""
    if not mats:
        return None
    m = np.array([[tuple(r) for r in tuple(t)[:3]] for t in mats], dtype=np.float32)
    n, b, t = m[:, 0], m[:, 1], m[:, 2]
    w = np.where(np.einsum("ij,ij->i", np.cross(n, t), b) < 0.0, -1.0, 1.0).astype(np.float32)
    return np.concatenate([t, w[:, None]], axis=1)


def meshArrays(mesh):
    """Numpy arrays of a NoeMesh: positions (n,3), normals, uvs (n,2), uvs1 (lightmap uvs),
    uvx (list of (n,2) or None), colors (n,4), triangles (flat), boneIndices/boneWeights (n,k)
    (model bone indices), tangents (n,4), morphs (list of (positions, normals or None)),
    twoSided (built with RPGOPT_GEOTWOSIDEDPRV); None where absent. Uses an rpgeo mesh's arrays
    unless the plugin built or replaced the attribute lists itself."""
    d = mesh.__dict__
    native = d.get(ARRAYS)

    def pick(attr, key, convert):
        if native is not None and attr not in d:
            return native[key]
        return convert(getattr(mesh, attr, None))

    uvs = pick("uvs", "uvs", lambda v: [_vecs(v, 3)])
    weights = getattr(mesh, "weights", None) if native is None or "weights" in d else None
    out = {
        "positions": pick("positions", "positions", lambda v: _vecs(v, 3)),
        "normals": pick("normals", "normals", lambda v: _vecs(v, 3)),
        "colors": pick("colors", "colors", lambda v: _vecs(v, 4)),
        "uvs": uvs[0][:, :2] if uvs and uvs[0] is not None else None,
        "triangles": pick("indices", "triangles", lambda v: np.array(list(v or []), dtype=np.uint32)),
        "boneIndices": native["boneIndices"] if weights is None and native is not None else None,
        "boneWeights": native["boneWeights"] if weights is None and native is not None else None,
    }
    if out["positions"] is None:
        out["positions"] = np.zeros((0, 3), np.float32)
    lm = pick("lmUVs", "uvs", lambda v: [None, _vecs(v, 3)])
    out["uvs1"] = lm[1][:, :2] if len(lm) > 1 and lm[1] is not None else None
    uvx = pick("uvxList", "uvs", lambda v: [None, None] + [_vecs(u, 3) for u in (v or [])])
    out["uvx"] = [u[:, :2] if u is not None else None for u in uvx[2:]]
    out["twoSided"] = bool(d.get("twoSided"))
    if native is not None and "tangents" not in d:
        out["tangents"] = native["tangents"]
    else:
        out["tangents"] = _tan4(getattr(mesh, "tangents", None))
    if weights:
        k = max(len(w.indices) for w in weights)
        idx = np.zeros((len(weights), k), np.int32)
        wts = np.zeros((len(weights), k), np.float32)
        for i, w in enumerate(weights):
            idx[i, :len(w.indices)] = list(w.indices)
            wts[i, :len(w.weights)] = list(w.weights)
        out["boneIndices"], out["boneWeights"] = idx, wts
    if native is not None and "morphList" not in d:
        out["morphs"] = native["morphs"]
    else:
        out["morphs"] = [(_vecs(f.positions, 3), _vecs(f.normals, 3)) for f in (getattr(mesh, "morphList", None) or [])]
    return out


def exportMesh(mesh):
    """The NoeMesh a writer gets for `mesh`: rpgConstructModel meshes already are what Noesis
    builds (their attribute lists are built when the writer reads them)."""
    return mesh


def exportModel(mdl):
    """The model a writer gets: its rpgeo meshes already are what Noesis builds. Noesis gives
    writers the model translated back from its own, whose materials always have a texture
    list: rpgConstructModel's default materials (texList None) get an empty one on a copy."""
    import copy

    mm = mdl.modelMats
    if mm is None or mm.texList is not None:
        return mdl
    out = copy.copy(mdl)
    out.modelMats = copy.copy(mm)
    out.modelMats.texList = []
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
