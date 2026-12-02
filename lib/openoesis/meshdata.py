"""NoeMesh vertex data as numpy arrays, for the export pass' mesh edits (openoesis.exportpass:
-maxverts/-maxbones splits, -combinemeshes, -edgewelder, -killdupfaces, ...).

MeshData holds every per-vertex array of a mesh (from the native rpgConstructModel arrays, or
from the lists a plugin set) and builds new NoeMeshes from them without per-vertex Python
objects. The in-place setters (setPositions, ...) change a mesh as smoothnorm.setNormals does:
the native arrays when the plugin left the attribute lazy, else the attribute list.

noesis_py: the native arrays are rapi/rpgbuild.py's (mesh.__dict__[model.DATA] =
rpgbuild.ARRAYS, the same keys as openoesis' except twoSided, which noesis_py keeps as the
mesh's own twoSided attribute); built meshes get rpgbuild's lazy-list hook.
"""
import re

import numpy as np

from openoesis import model as modelmod
from rapi import rpgbuild


def atoi(text):
    """C atoi (noesis.dll 18017b490 is the CRT's): the leading decimal integer, 0 without one."""
    m = re.match(r"\s*([+-]?\d+)", text or "")
    if not m:
        return 0
    v = int(m.group(1))
    # 32-bit wrap as the engine stores an int
    return (v + 2 ** 31) % 2 ** 32 - 2 ** 31


def _vecs(values, width):
    if not values:
        return None
    return np.array([tuple(v)[:width] for v in values], dtype=np.float32).reshape(-1, width)


class MeshData:
    """A mesh's arrays. pos (n,3) float32, tris (t,3) int64; nrm (n,3), tan (n,4) (tan4, native
    meshes) or tanMats (n,4,3) (NoeMat43 lists), clr (n,4), uvs [uv0, lightmap uv, uvx...] each
    (n,3) or None, weights widx (n,k) int32 / wwt (n,k) float32 / wcnt (n,) int32 (the first
    wcnt[v] entries of row v are the vertex's weights; bone indices global), morphs [(pos,
    nrm)], streams [(name, data, elemSize, flags)]; None where absent."""

    def __init__(self):
        self.name = self.matName = "default"
        self.lmMatName = ""
        self.sourceName = None
        self.pos = np.zeros((0, 3), np.float32)
        self.tris = np.zeros((0, 3), np.int64)
        self.nrm = self.tan = self.tanMats = self.clr = None
        self.uvs = []
        self.widx = self.wwt = self.wcnt = None
        self.morphs = []
        self.streams = []
        self.flags = {"tanMatRotate": False, "tangent0Hack": False, "twoSided": False}

    @property
    def vertexCount(self):
        return len(self.pos)

    def hasWeights(self):
        return self.wcnt is not None and int(self.wcnt.sum()) > 0

    def weightEntries(self):
        """Bone index and weight of every weight entry, vertex by vertex (the engine's flat
        weight list)."""
        if self.wcnt is None:
            return np.zeros(0, np.int32), np.zeros(0, np.float32)
        mask = np.arange(self.widx.shape[1])[None, :] < self.wcnt[:, None]
        return self.widx[mask], self.wwt[mask]

    def boneSet(self):
        """The distinct bones of the weight entries."""
        return np.unique(self.weightEntries()[0])

    def uvPresence(self):
        return [u is not None for u in self.uvs]

    def hasTangents(self):
        return self.tan is not None or self.tanMats is not None

    def tan4(self):
        """The tangents as tan4 (n,4): tangent and the bitangent sign (as model._tan4)."""
        if self.tan is not None or self.tanMats is None:
            return self.tan
        n, b, t = self.tanMats[:, 0], self.tanMats[:, 1], self.tanMats[:, 2]
        w = np.where(np.einsum("ij,ij->i", np.cross(n, t), b) < 0.0, -1.0, 1.0).astype(np.float32)
        return np.concatenate([t, w[:, None]], axis=1).astype(np.float32)


def fromMesh(mesh, globalBones=True):
    """The MeshData of a NoeMesh; weight indices through the mesh's bone map when globalBones
    (else as the NoeVertWeights have them)."""
    d = mesh.__dict__
    native = d.get(modelmod.DATA)
    md = MeshData()
    md.name = getattr(mesh, "name", "default")
    md.matName = getattr(mesh, "matName", "default")
    md.lmMatName = getattr(mesh, "lmMatName", "")
    md.sourceName = d.get("sourceName")

    def pick(attr, key, width):
        if native is not None and attr not in d:
            v = native[key]
            return None if v is None else np.asarray(v, np.float32)
        return _vecs(getattr(mesh, attr, None), width)

    md.pos = pick("positions", "positions", 3)
    if md.pos is None:
        md.pos = np.zeros((0, 3), np.float32)
    if native is not None and "indices" not in d:
        md.tris = np.asarray(native["triangles"], np.int64).reshape(-1, 3)
    else:
        idx = getattr(mesh, "indices", None) or []
        md.tris = np.asarray(idx, np.int64)[: len(idx) // 3 * 3].reshape(-1, 3)
    md.nrm = pick("normals", "normals", 3)
    md.clr = pick("colors", "colors", 4)
    if native is not None and "tangents" not in d:
        md.tan = None if native["tangents"] is None else np.asarray(native["tangents"], np.float32)
    else:
        mats = getattr(mesh, "tangents", None)
        if mats:
            md.tanMats = np.array([[tuple(r) for r in tuple(t)] for t in mats], np.float32).reshape(-1, 4, 3)
    uvs = list(native["uvs"]) if native is not None else []
    uvs += [None] * (2 - len(uvs))
    if native is None or "uvs" in d:
        uvs[0] = _vecs(getattr(mesh, "uvs", None), 3)
    if native is None or "lmUVs" in d:
        uvs[1] = _vecs(getattr(mesh, "lmUVs", None), 3)
    if native is None or "uvxList" in d:
        uvs[2:] = [_vecs(u, 3) for u in (getattr(mesh, "uvxList", None) or [])]
    md.uvs = [None if u is None else np.asarray(u, np.float32) for u in uvs]
    while md.uvs and md.uvs[-1] is None:
        md.uvs.pop()

    if native is not None and "weights" not in d:
        if native["boneIndices"] is not None and native["boneWeights"] is not None:
            md.widx = np.asarray(native["boneIndices"], np.int32)
            md.wwt = np.asarray(native["boneWeights"], np.float32)
            md.wcnt = np.full(len(md.widx), md.widx.shape[1], np.int32)
    else:
        weights = getattr(mesh, "weights", None)
        if weights:
            k = max(len(w.indices) for w in weights)
            md.widx = np.zeros((len(weights), k), np.int32)
            md.wwt = np.zeros((len(weights), k), np.float32)
            md.wcnt = np.zeros(len(weights), np.int32)
            for i, w in enumerate(weights):
                n = len(w.indices)
                md.widx[i, :n] = w.indices
                md.wwt[i, :n] = w.weights[:n]
                md.wcnt[i] = n
    boneMap = getattr(mesh, "boneMap", None)
    if md.wcnt is not None and boneMap and globalBones:
        # NoeVertWeight indices into the mesh's bone map: global bone indices
        bm = np.asarray(boneMap, np.int32)
        md.widx = np.where((md.widx >= 0) & (md.widx < len(bm)), bm[np.clip(md.widx, 0, len(bm) - 1)], md.widx).astype(np.int32)

    if native is not None and "morphList" not in d:
        md.morphs = [(np.asarray(p, np.float32), None if n is None else np.asarray(n, np.float32)) for p, n in native["morphs"]]
    else:
        md.morphs = [(_vecs(f.positions, 3), _vecs(f.normals, 3)) for f in (getattr(mesh, "morphList", None) or [])]
    if native is not None and "userStreams" not in d:
        md.streams = list(native["userStreams"])
    else:
        md.streams = [(s.name, bytes(s.data), s.elemSize, s.flags) for s in (getattr(mesh, "userStreams", None) or [])]
    if native is not None:
        for k in md.flags:
            md.flags[k] = bool(native.get(k, False))
    md.flags["twoSided"] = bool(d.get("twoSided"))
    return md


def toMesh(md):
    """A new NoeMesh with the MeshData's arrays (kept as native arrays, built lazily)."""
    import inc_noesis as N

    rpgbuild.installHook()
    mesh = N.NoeMesh([], [], md.name, md.matName)
    mesh.setLightmap(md.lmMatName)
    if md.sourceName is not None:
        mesh.setSourceName(md.sourceName)
    for name in rpgbuild.LAZY:
        mesh.__dict__.pop(name, None)
    uniform = md.wcnt is not None and len(md.wcnt) and bool(np.all(md.wcnt == md.widx.shape[1]))
    mesh.__dict__[modelmod.DATA] = {
        "positions": np.ascontiguousarray(md.pos, np.float32),
        "triangles": np.ascontiguousarray(md.tris.reshape(-1), np.uint32),
        "normals": md.nrm,
        "tangents": md.tan,
        "colors": md.clr,
        "uvs": list(md.uvs),
        "boneIndices": md.widx if uniform else None,
        "boneWeights": md.wwt if uniform else None,
        "morphs": list(md.morphs),
        "userStreams": list(md.streams),
        "tanMatRotate": md.flags["tanMatRotate"],
        "tangent0Hack": md.flags["tangent0Hack"],
    }
    if md.flags["twoSided"]:
        mesh.twoSided = True
    if md.tanMats is not None:
        mesh.__dict__["tangents"] = [N.NoeMat43([N.NoeVec3(tuple(r)) for r in m]) for m in md.tanMats.tolist()]
    if md.wcnt is not None and not uniform:
        mesh.__dict__["weights"] = _weightList(md.widx, md.wwt, md.wcnt)
    return mesh


def _weightList(idx, wts, cnt):
    import inc_noesis as N

    return [N.NoeVertWeight(i[:c], w[:c]) for i, w, c in zip(idx.tolist(), wts.tolist(), cnt.tolist())]


def perVertexStreams(md):
    """Whether a user stream is per vertex (the engine: dataElemSize > 0 and != dataSize)."""
    return any(size > 0 and len(data) != size for _, data, size, _ in md.streams)


def subset(md, tris, log=None):
    """The engine's mesh piece (noesis.dll 180110d50) made of the triangles `tris` ((t,3)
    indices into md): vertices in the order the triangles first use them, every vertex array
    gathered. Morph frames are not carried over (the engine leaves them out); user streams
    are copied unless one is per vertex, then all are dropped with the engine's warning."""
    flat = np.asarray(tris, np.int64).reshape(-1)
    uniq, first = np.unique(flat, return_index=True)
    order = uniq[np.argsort(first, kind="stable")]
    remap = np.full(md.vertexCount, -1, np.int64)
    remap[order] = np.arange(len(order))
    out = MeshData()
    out.name, out.matName, out.lmMatName, out.sourceName = md.name, md.matName, md.lmMatName, md.sourceName
    out.flags = dict(md.flags)
    out.tris = remap[flat].reshape(-1, 3)
    out.source = order
    take = lambda a: None if a is None else a[order]
    out.pos = md.pos[order]
    out.nrm, out.tan, out.tanMats, out.clr = take(md.nrm), take(md.tan), take(md.tanMats), take(md.clr)
    out.uvs = [take(u) for u in md.uvs]
    out.widx, out.wwt, out.wcnt = take(md.widx), take(md.wwt), take(md.wcnt)
    if md.streams:
        if perVertexStreams(md):
            if log:
                log("WARNING: Discarding per-vertex user streams while splitting meshes.\n")
        else:
            out.streams = list(md.streams)
    return out


def merge(a, b):
    """The engine's mesh merge (noesis.dll 18010a520): a's vertices then b's, b's triangles
    moved past a's vertices. Positions, normals, tangents, uvs, colors and weights are joined
    when a has them; a's name, material and user streams; lightmap uvs, extra uv sets and
    morph frames are not carried over (the engine leaves them out)."""
    out = MeshData()
    out.name, out.matName, out.lmMatName, out.sourceName = a.name, a.matName, a.lmMatName, a.sourceName
    out.flags = dict(a.flags)
    n = a.vertexCount

    def join(x, y):
        if x is None:
            return None
        return x if y is None else np.concatenate([x, y])

    out.pos = join(a.pos, b.pos)
    out.tris = np.concatenate([a.tris, b.tris + n])
    out.nrm, out.clr = join(a.nrm, b.nrm), join(a.clr, b.clr)
    if a.tanMats is not None and b.tanMats is not None:
        out.tanMats = join(a.tanMats, b.tanMats)
    elif a.hasTangents():
        out.tan = join(a.tan4(), b.tan4())
    uv0 = join(a.uvs[0] if a.uvs else None, b.uvs[0] if b.uvs else None)
    out.uvs = [uv0] if uv0 is not None else []
    if a.wcnt is not None:
        if b.wcnt is None:
            # (the engine merges only meshes that both have weights or both have none)
            out.widx = np.concatenate([a.widx, np.zeros((b.vertexCount, a.widx.shape[1]), np.int32)])
            out.wwt = np.concatenate([a.wwt, np.zeros((b.vertexCount, a.wwt.shape[1]), np.float32)])
            out.wcnt = np.concatenate([a.wcnt, np.zeros(b.vertexCount, np.int32)])
        else:
            k = max(a.widx.shape[1], b.widx.shape[1])
            pad = lambda x, dt: np.pad(x, ((0, 0), (0, k - x.shape[1]))).astype(dt)
            out.widx = np.concatenate([pad(a.widx, np.int32), pad(b.widx, np.int32)])
            out.wwt = np.concatenate([pad(a.wwt, np.float32), pad(b.wwt, np.float32)])
            out.wcnt = np.concatenate([a.wcnt, b.wcnt])
    out.streams = list(a.streams)
    return out


# in-place changes of an existing NoeMesh

def _native(mesh, attr):
    d = mesh.__dict__
    native = d.get(modelmod.DATA)
    return native if native is not None and attr not in d else None


def setPositions(mesh, pos):
    import inc_noesis as N

    native = _native(mesh, "positions")
    if native is not None:
        native["positions"] = np.ascontiguousarray(pos, np.float32)
    else:
        mesh.positions = [N.NoeVec3(tuple(v)) for v in pos.tolist()]


def setTriangles(mesh, tris):
    native = _native(mesh, "indices")
    if native is not None:
        native["triangles"] = np.ascontiguousarray(np.asarray(tris).reshape(-1), np.uint32)
    else:
        mesh.indices = [int(i) for i in np.asarray(tris).reshape(-1).tolist()]


def setWeights(mesh, widx, wwt, wcnt):
    """Replace a mesh's weights (indices as the mesh had them, i.e. through its bone map)."""
    native = _native(mesh, "weights")
    uniform = len(wcnt) and bool(np.all(wcnt == widx.shape[1]))
    if native is not None and uniform:
        native["boneIndices"] = np.ascontiguousarray(widx, np.int32)
        native["boneWeights"] = np.ascontiguousarray(wwt, np.float32)
    else:
        mesh.weights = _weightList(widx, wwt, wcnt)
