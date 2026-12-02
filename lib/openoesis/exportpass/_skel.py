"""Skeleton, animation and skinning helpers for the export pass steps that edit bones
(bones.py, skelscale.py), ported from noesis.dll with its float32 operation order.

Matrices are flat float32 arrays of 12 (..., 12), laid out as NoeMat43: three rotation rows,
then the translation. mul(a, b) is the engine's Math_MatrixMultiply (180073980): a applied
after b, i.e. NoeMat43 `b * a`; a bone's world matrix is mul(parentWorld, local).
"""
import numpy as np

f32 = np.float32


def mul(a, b):
    """180073980: o = a * b (column vectors), a and b (..., 12)."""
    a = np.asarray(a, f32)
    b = np.asarray(b, f32)
    o = np.empty(np.broadcast_shapes(a.shape, b.shape), f32)
    for r in range(3):
        for c in range(3):
            o[..., r * 3 + c] = a[..., r * 3] * b[..., c] + a[..., r * 3 + 1] * b[..., 3 + c] + a[..., r * 3 + 2] * b[..., 6 + c]
        o[..., 9 + r] = a[..., r * 3] * b[..., 9] + a[..., r * 3 + 1] * b[..., 10] + a[..., r * 3 + 2] * b[..., 11] + a[..., 9 + r]
    return o


def inverse(m):
    """180072020 (Math_MatrixInverse): the transposed rotation, each row rescaled by 1/len^2
    unless within 0.001 of unit length, and the inverted translation."""
    m = np.asarray(m, f32)
    o = np.empty_like(m)
    one = f32(1.0)
    for r in range(3):
        row = m[..., [r, r + 3, r + 6]]
        x, y, z = row[..., 0], row[..., 1], row[..., 2]
        length = np.sqrt(x * x + y * y + z * z)
        rescale = (length != 0) & (np.abs(one - length) > f32(0.001))
        with np.errstate(divide="ignore", invalid="ignore"):
            s = (one / length) * (one / length)
        o[..., r * 3:r * 3 + 3] = np.where(rescale[..., None], row * s[..., None], row)
    t9, t10, t11 = m[..., 9], m[..., 10], m[..., 11]
    zero = f32(0.0)
    for r in range(3):
        o[..., 9 + r] = zero - t9 * o[..., r * 3] - o[..., r * 3 + 1] * t10 - o[..., r * 3 + 2] * t11
    return o


def normalize3(v):
    """180071cb0 on (..., 3): v / sqrt(x*x + y*y + z*z) unless the length is 0."""
    v = np.asarray(v, f32)
    length = np.sqrt(v[..., 0] * v[..., 0] + v[..., 1] * v[..., 1] + v[..., 2] * v[..., 2])
    with np.errstate(divide="ignore", invalid="ignore"):
        inv = f32(1.0) / length
    out = v * inv[..., None]
    return np.where((length != 0)[..., None], out, v).astype(f32)


def normalizeRows(m):
    """180071cb0 on each rotation row of (..., 12) matrices."""
    m = np.array(m, f32)
    for r in range(3):
        m[..., r * 3:r * 3 + 3] = normalize3(m[..., r * 3:r * 3 + 3])
    return m


def transformPoint(m, p):
    """180071f10: m (..., 12) applied to p (..., 3)."""
    m = np.asarray(m, f32)
    p = np.asarray(p, f32)
    return np.stack([m[..., r * 3 + 1] * p[..., 1] + m[..., r * 3] * p[..., 0] + m[..., r * 3 + 2] * p[..., 2] + m[..., 9 + r]
                     for r in range(3)], axis=-1).astype(f32)


def transformNormal(m, p):
    """180071fa0: the rotation of m (..., 12) applied to p (..., 3)."""
    m = np.asarray(m, f32)
    p = np.asarray(p, f32)
    return np.stack([m[..., r * 3 + 1] * p[..., 1] + m[..., r * 3] * p[..., 0] + m[..., r * 3 + 2] * p[..., 2]
                     for r in range(3)], axis=-1).astype(f32)


def axisRotation(angle, axis):
    """The matrix Math_RotateMatrixTP (noesis.dll 180074510, NoeMat43.rotate) multiplies by for
    `angle` degrees about one axis (0 x, 1 y, 2 z), exact (rotating the identity)."""
    import inc_noesis as N
    import noesis

    v = [0.0, 0.0, 0.0]
    v[axis] = 1.0
    return toFlat(noesis.mat43Rotate(N.NoeMat43(), float(angle), N.NoeVec3(v), 0))


def rotateTP(m, angle, axis):
    """180176ee0 -> 180074510 (Math_RotateMatrixTP) by `angle` degrees about one axis:
    m = mul(m, R)."""
    return mul(m, axisRotation(angle, axis))


def toFlat(mat):
    """NoeMat43 -> (12,) float32."""
    return np.array([mat[r][c] for r in range(4) for c in range(3)], f32)


def toMat43(flat):
    import inc_noesis as N

    v = [float(x) for x in np.asarray(flat, f32)]
    return N.NoeMat43((N.NoeVec3(v[0:3]), N.NoeVec3(v[3:6]), N.NoeVec3(v[6:9]), N.NoeVec3(v[9:12])))


# ---------------------------------------------------------------- skeletons

def parents(bones):
    """Each bone's parent position in the list or -1: by parentName (case-insensitive, as the
    engine's bone lookups), else by parentIndex matched to NoeBone.index."""
    byName = {}
    for i, b in enumerate(bones):
        byName.setdefault(str(b.name).lower(), i)
    byIndex = {}
    for i, b in enumerate(bones):
        byIndex.setdefault(b.index, i)
    out = []
    for i, b in enumerate(bones):
        p = -1
        if b.parentName:
            p = byName.get(str(b.parentName).lower(), -1)
        elif b.parentIndex is not None and b.parentIndex >= 0:
            p = byIndex.get(b.parentIndex, -1)
        out.append(p if p != i else -1)
    return out


def worlds(bones):
    return np.array([toFlat(b.getMatrix()) for b in bones], f32).reshape(-1, 12)


def setWorlds(bones, mats):
    for b, m in zip(bones, mats):
        b.setMatrix(toMat43(m))


def locals_(world, par):
    """Bind locals (18011c910, 18011ebf0): world for a root, mul(inverse(parentWorld), world)."""
    out = np.array(world, f32)
    for i, p in enumerate(par):
        if p >= 0:
            out[i] = mul(inverse(world[p]), world[i])
    return out


def worldsFromLocals(local, par):
    """180105490 / 18010a440 / 180101e60: world = mul(parentWorld, local), parents first."""
    out = np.array(local, f32)
    done = [False] * len(par)

    def place(i):
        if done[i]:
            return
        done[i] = True
        p = par[i]
        if p >= 0:
            place(p)
            out[i] = mul(out[p], local[i])
    for i in range(len(par)):
        place(i)
    return out


def findBone(bones, name):
    """18010b4e0: the first bone whose name matches case-insensitively, or -1."""
    lower = str(name).lower()
    for i, b in enumerate(bones):
        if str(b.name).lower() == lower:
            return i
    return -1


# ---------------------------------------------------------------- animations

def animFrames(anim):
    """(frames (numFrames, numBones, 12) float32 local matrices, bones) of a NoeAnim or
    NoeKeyFramedAnim; key-framed ones are sampled at their frame rate as the engine does when
    it takes them in (Noesis_AnimFromBonesAndKeyFramedAnim, openoesis.anim)."""
    bones = list(anim.bones or [])
    n = len(bones)
    if hasattr(anim, "kfBones"):
        from openoesis.anim import KeyFramedAnim, Skeleton

        kf = KeyFramedAnim(Skeleton(bones), anim)
        frames = np.empty((kf.numFrames, n, 12), f32)
        for f in range(kf.numFrames):
            local = kf.local(f)  # row-vector 4x4: columns are the NoeMat43 rows
            for r in range(3):
                frames[f, :, r * 3:r * 3 + 3] = local[:, :3, r]
            frames[f, :, 9:12] = local[:, 3, :3]
        return frames, bones
    mats = list(anim.frameMats or [])
    if not n:
        return np.zeros((0, 0, 12), f32), bones
    count = len(mats) // n
    flat = np.array([[m[r][c] for r in range(4) for c in range(3)] for m in mats[:count * n]], f32)
    return flat.reshape(count, n, 12), bones


def frameAnim(anim, frames, bones):
    """A NoeAnim with these local frames, keeping the anim's name, frame rate and flags."""
    import inc_noesis as N

    mats = [toMat43(m) for m in np.asarray(frames, f32).reshape(-1, 12)]
    out = N.NoeAnim(anim.name, list(bones), len(frames), mats, anim.frameRate)
    flags = getattr(anim, "flags", 0)
    if not hasattr(anim, "kfBones"):
        out.flags = flags
    for k, v in anim.__dict__.items():
        if k not in out.__dict__:
            out.__dict__[k] = v
    return out


# ---------------------------------------------------------------- meshes

def meshes(mdl):
    return list(getattr(mdl, "meshes", None) or [])


def skinWeights(arrays):
    """(indices (n,k) int, weights (n,k) float32) of a mesh's vertex weights, or None."""
    idx, wts = arrays["boneIndices"], arrays["boneWeights"]
    if idx is None or wts is None or not len(idx):
        return None
    return np.asarray(idx, np.int64), np.asarray(wts, f32)


def setVertexData(mesh, positions=None, normals=None, tangents=None, dropTangents=False):
    """Replace a mesh's positions/normals ((n,3) float32) and tangents ((n,4): xyz rotated, w
    kept); in the native arrays when the plugin left them lazy (as smoothnorm.setNormals)."""
    import inc_noesis as N
    from openoesis.model import DATA

    d = mesh.__dict__
    native = d.get(DATA)
    for attr, key, value in (("positions", "positions", positions), ("normals", "normals", normals)):
        if value is None:
            continue
        if native is not None and attr not in d:
            native[key] = np.ascontiguousarray(value, f32)
        else:
            setattr(mesh, attr, [N.NoeVec3(tuple(v)) for v in np.asarray(value, f32).tolist()])
    if dropTangents:
        if native is not None and "tangents" not in d:
            native["tangents"] = None
        else:
            mesh.tangents = []
    elif tangents is not None:
        if native is not None and "tangents" not in d:
            native["tangents"] = np.ascontiguousarray(tangents, f32)
        else:
            mesh.tangents = tangents


def setBoneIndices(mesh, idx):
    """Replace a mesh's vertex weight bone indices ((n,k))."""
    import inc_noesis as N
    from openoesis.model import DATA

    d = mesh.__dict__
    native = d.get(DATA)
    if native is not None and "weights" not in d:
        native["boneIndices"] = np.ascontiguousarray(idx, np.int32)
        return
    weights = list(getattr(mesh, "weights", None) or [])
    out = []
    for w, row in zip(weights, np.asarray(idx).tolist()):
        out.append(N.NoeVertWeight(row[:len(w.indices)], list(w.weights)))
    mesh.weights = out
