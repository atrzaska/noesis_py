"""-scale #, -rotate # # #, -posoffset # # # (noesis.dll 180123aa0).

The handlers: -scale (18003c220) stores atof as a float (0 = off), -rotate (18003a1a0) builds
Math_AnglesToMat (180072c70) of its three atof angles, -posoffset (18003a270) stores three
floats. For each model the engine's pass then transforms, in this order:
- its animations (1800662f0, "Performing animation bone transforms...", once per animation):
  in every frame, each root bone's local matrix is scaled whole (all 12 floats), multiplied
  by the rotation (Math_MatrixMultiply(rot, m)) and offset (translation + offset); the count
  of these operations is logged ("Performed %i transforms."). Child bones are not touched.
- its skeleton (180108a80, when the model has meshes): the bones' local matrices (inverse of
  the parent's world matrix times the bone's), the roots transformed as above, then the world
  matrices rebuilt from the parents down (180061160/180057550); the animations' bone lists get
  the new matrices when they have as many bones.
- its meshes (line 707): "Scaling vertices." (18010aa80: positions and morph positions times
  the scale), "Rotating vertices." (18010b000: positions and morph positions by
  Math_TransformPointByMatrix), "Offsetting vertex positions." (18010b140: positions and
  morph positions plus the offset).
- its normals and morph normals, later in the pass (line 1099, after -flipax): rotated
  (Math_TransformPointByMatrixNoTrans) and normalized (180071cb0). openoesis does that here,
  or in the flip step (exportpass/flip.py) when -flipax flips an axis first.
Tangents are left as they are, as the engine does. All of it in 32-bit float.

Not ported: -transleg (the legacy joint transforms: translations scaled on every bone instead
of the root matrices, and animations transformed elsewhere, 180066950), which openoesis does
not apply yet; NoeKeyFramedAnim animations are left as they are (the engine transforms its own
frame-matrix animations, which Noesis samples keyframed ones into); the scale of the mesh's
float3 list at +0x55c (an engine-only per-mesh list with no NoeMesh counterpart).

Ported unchanged from openoesis' python/openoesis/exportpass/transform.py (same results).
"""
import numpy as np

from openoesis.exportpass import _engine as E

#: "-scale # - scale all vertices on the model, where # is the scale factor."
#: "-rotate # # # - transform all vertices by the given angles."
#: "-posoffset # # # - translate all vertices by given offset."
OPTIONS = {"-scale": True, "-rotate": 3, "-posoffset": 3}


class Transform:
    """The settings of the three options; scale 0 and None mean not given."""

    def __init__(self, opts):
        self.scale = E.f32(E.atof(opts["-scale"])) if "-scale" in opts else E.f32(0.0)
        self.rot = E.anglesToMat(E.floats(opts["-rotate"], 3)) if "-rotate" in opts else None
        self.offset = E.floats(opts["-posoffset"], 3) if "-posoffset" in opts else None

    def any(self):
        return self.scale != 0 or self.rot is not None or self.offset is not None

    def root(self, m):
        """A root bone's local matrices (..., 12): scaled, rotated, offset. Returns them and
        the number of operations (as 1800662f0 counts them)."""
        m = np.array(m, np.float32)
        ops = 0
        if self.scale != 0:
            m = self.scale * m
            ops += 1
        if self.rot is not None:
            m = E.matmul(self.rot, m)
            ops += 1
        if self.offset is not None:
            m[..., 9:12] = self.offset + m[..., 9:12]
            ops += 1
        return m, ops


def flipAxis(opts):
    """The -flipax axis (1-3, 0 none), clamped as its handler (18003c490) does."""
    if "-flipax" not in opts:
        return 0
    return min(max(E.atoi(opts["-flipax"]), 0), 3)


def apply(ctx):
    t = Transform(ctx.opts)
    done = set()
    for mdl in ctx.models:
        transformAnims(mdl, t, done, ctx.log)
        transformSkeleton(mdl, t)
        meshes = list(getattr(mdl, "meshes", None) or [])
        if not meshes:
            continue
        if t.scale != 0:
            ctx.log("Scaling vertices.\n")
            _meshes(meshes, lambda p: t.scale * p)
        if t.rot is not None:
            ctx.log("Rotating vertices.\n")
            _meshes(meshes, lambda p: E.xform(t.rot, p))
        if t.offset is not None:
            ctx.log("Offsetting vertex positions.\n")
            _meshes(meshes, lambda p: p + t.offset)
        if t.rot is not None and not flipAxis(ctx.opts):
            rotateNormals(meshes, t.rot)


def _meshes(meshes, fn):
    """fn on the positions and morph frame positions of every mesh."""
    for mesh in meshes:
        p = E.getArray(mesh, "positions")
        if p is not None and len(p):
            E.setArray(mesh, "positions", fn(p))
        morphs = E.getMorphs(mesh)
        if any(m[0] is not None for m in morphs):
            E.setMorphs(mesh, [(fn(p) if p is not None else None, n) for p, n in morphs])


def rotateNormals(meshes, rot):
    """180123aa0 line 1099: normals and morph normals rotated and normalized."""
    def fn(n):
        return E.normalize(E.xformNormal(rot, n))

    for mesh in meshes:
        n = E.getArray(mesh, "normals")
        if n is not None and len(n):
            E.setArray(mesh, "normals", fn(n))
        morphs = E.getMorphs(mesh)
        if any(m[1] is not None for m in morphs):
            E.setMorphs(mesh, [(p, fn(n) if n is not None else None) for p, n in morphs])


def transformAnims(mdl, t, done, log):
    """1800662f0 on each NoeAnim of the model not transformed yet (`done`: ids)."""
    for anim in getattr(mdl, "anims", None) or []:
        if id(anim) in done or not hasattr(anim, "frameMats"):
            continue
        done.add(id(anim))
        bones = list(anim.bones or [])
        mats = list(anim.frameMats or [])
        n = len(bones)
        frames = len(mats) // n if n else 0
        if not frames:
            continue
        log("Performing animation bone transforms...\n")
        ops = 0
        roots = [i for i, p in enumerate(E.boneParents(bones)) if p < 0]
        for i in roots:
            idx = [f * n + i for f in range(frames)]
            m, count = t.root(np.array([E.matFromNoe(mats[k]) for k in idx], np.float32))
            ops += count * frames
            for k, row in zip(idx, m):
                mats[k] = E.matToNoe(row)
        anim.frameMats = mats if isinstance(anim.frameMats, list) else tuple(mats)
        log("Performed %i transforms.\n" % ops)


def transformSkeleton(mdl, t):
    """180108a80: the skeleton of a model with meshes; the animations' bone lists of the same
    length get the new matrices."""
    bones = list(getattr(mdl, "bones", None) or [])
    if not bones or not getattr(mdl, "meshes", None):
        return
    world = np.array([E.matFromNoe(b.getMatrix()) for b in bones], np.float32)
    new = transformBones(world, E.boneParents(bones), t)
    for b, m in zip(bones, new):
        b.setMatrix(E.matToNoe(m))
    for anim in getattr(mdl, "anims", None) or []:
        abones = list(getattr(anim, "bones", None) or [])
        if len(abones) == len(bones) and any(a is not b for a, b in zip(abones, bones)):
            for b, m in zip(abones, new):
                b.setMatrix(E.matToNoe(m))


def transformBones(world, parents, t):
    """(n,12) world matrices -> the transformed world matrices (180108a80, 180061160)."""
    local = world.copy()
    for i, p in enumerate(parents):
        if p >= 0:
            local[i] = E.matmul(E.inverse(world[p]), world[i])
        else:
            local[i] = t.root(world[i])[0]
    # a bone in a parent cycle keeps its old world matrix where the cycle closes
    out = world.copy()
    state = [0] * len(parents)

    def build(i):
        # 180057550: parents first (a cycle is cut where it closes)
        if state[i]:
            return
        state[i] = 1
        p = parents[i]
        if p >= 0:
            build(p)
            out[i] = E.matmul(out[p], local[i])
        else:
            out[i] = local[i]

    for i in range(len(parents)):
        build(i)
    return out
