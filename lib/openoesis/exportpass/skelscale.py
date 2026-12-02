"""-bakeposescale, -bakeanimscale, -removeskelscale (noesis.dll 180123aa0 lines 719-723).

-bakeposescale / -bakeanimscale: 18011ebf0 per model. Without bones: "WARNING: Scale baking
options are useless on non-skeletal meshes." It takes the model's first animation (or, without
one or when its bone count differs from the model's, a one-frame animation of the bind
pose), "WARNING: Anim bone count mismatch in scale bake." when its frames have another bone
count. The target pose T is the animation's frame 0 (180101f40: world = mul(parentWorld,
local)), or the bind pose with -bakeposescale. Each vertex is skinned from the bind pose to T
(the weighted sum of transformPoint(mul(T, inverse(bind)), v), normals likewise, not
normalized; tangents dropped), each bone's world matrix becomes T with its rows normalized,
and every frame of that animation is rebuilt from its world matrices with the rows normalized
(local = world for a root, else mul(inverse(parentWorld), world)).

-removeskelscale: 18010fdf0 per model. Every frame matrix of every animation gets its rows
normalized; the bind locals (world, or mul(inverse(parentWorld), world)) get their rows
normalized, the world matrices are rebuilt from them (18010a440), and the vertices, normals,
tangents and morph frames are skinned from the old to the new pose (18010a010: weighted sums
of each bone's transform, normals and tangents normalized).
"""
import numpy as np

from openoesis.exportpass import _skel as S

f32 = np.float32

OPTIONS = {"-bakeposescale": False, "-bakeanimscale": False, "-removeskelscale": False}


def skinPoints(skin, idx, wts, pts, point=True, normalize=False):
    """Weighted sum over each vertex's weights of the bone's transform of pts (from 0.0, in
    order), as 18011ebf0 and 18010a010 do; normalized for normals/tangents in 18010a010."""
    fn = S.transformPoint if point else S.transformNormal
    acc = np.zeros((len(pts), 3), f32)
    for k in range(idx.shape[1]):
        acc = acc + fn(skin[idx[:, k]], pts) * wts[:, k:k + 1]
    acc = acc.astype(f32)
    return S.normalize3(acc) if normalize else acc


def _weights(mesh, nbones):
    from openoesis.model import meshArrays

    a = meshArrays(mesh)
    if a["positions"] is None or not len(a["positions"]):
        return None, a
    w = S.skinWeights(a)
    if w is None:
        return None, a
    idx, wts = w
    return (np.clip(idx, 0, nbones - 1), wts), a


def _morphs(mesh):
    """[(positions, normals or None)] of a mesh's morph frames and a setter."""
    from openoesis.model import DATA

    d = mesh.__dict__
    native = d.get(DATA)
    if native is not None and "morphList" not in d:
        def put(frames):
            native["morphs"] = [(np.ascontiguousarray(p, f32), None if n is None else np.ascontiguousarray(n, f32))
                                for p, n in frames]
        return list(native.get("morphs") or []), put
    import inc_noesis as N

    frames = list(getattr(mesh, "morphList", None) or [])
    vecs = lambda v: np.array([tuple(x) for x in v], f32).reshape(-1, 3) if v else None

    def put(new):
        mesh.morphList = [N.NoeMorphFrame([N.NoeVec3(tuple(x)) for x in p.tolist()],
                                          [N.NoeVec3(tuple(x)) for x in n.tolist()] if n is not None else [])
                          for p, n in new]
    return [(vecs(f.positions), vecs(f.normals)) for f in frames], put


def bakeScale(mdl, opts, log):
    """18011ebf0 for one model."""
    bones = list(getattr(mdl, "bones", None) or [])
    if not bones:
        log("WARNING: Scale baking options are useless on non-skeletal meshes.\n")
        return
    n = len(bones)
    world = S.worlds(bones)
    anims = list(getattr(mdl, "anims", None) or [])
    temp = not anims or (len(anims[0].bones or []) > 0 and len(anims[0].bones) != n)
    if temp:
        par = S.parents(bones)
        frames = S.locals_(world, par)[None]
    else:
        frames, abones = S.animFrames(anims[0])
        par = S.parents(abones) if abones else S.parents(bones)
    if frames.ndim != 3 or frames.shape[1] != n:
        log("WARNING: Anim bone count mismatch in scale bake.\n")
        return
    target = S.worldsFromLocals(frames[0], par)
    if "-bakeposescale" in opts:
        target = world.copy()
    skin = S.mul(target, S.inverse(world))
    S.setWorlds(bones, S.normalizeRows(target))

    for mesh in S.meshes(mdl):
        w, a = _weights(mesh, n)
        if w is None:
            continue
        idx, wts = w
        pos = skinPoints(skin, idx, wts, a["positions"])
        nrm = skinPoints(skin, idx, wts, a["normals"], point=False) if a["normals"] is not None else None
        S.setVertexData(mesh, pos, nrm, dropTangents=True)

    if temp:
        return
    out = np.empty_like(frames)
    for f in range(len(frames)):
        wf = S.normalizeRows(S.worldsFromLocals(frames[f], par))
        for i, p in enumerate(par):
            out[f, i] = wf[i] if p < 0 else S.mul(S.inverse(wf[p]), wf[i])
    mdl.setAnims([S.frameAnim(anims[0], out, abones)] + anims[1:])


def removeScale(mdl, log):
    """18010fdf0 for one model."""
    anims = list(getattr(mdl, "anims", None) or [])
    if anims:
        out = []
        for anim in anims:
            frames, abones = S.animFrames(anim)
            out.append(S.frameAnim(anim, S.normalizeRows(frames), abones) if frames.ndim == 3 and frames.size else anim)
        mdl.setAnims(out)
    bones = list(getattr(mdl, "bones", None) or [])
    if not bones:
        return
    world = S.worlds(bones)
    par = S.parents(bones)
    local = S.normalizeRows(S.locals_(world, par))
    newWorld = S.worldsFromLocals(local, par)
    S.setWorlds(bones, newWorld)
    skin = S.mul(newWorld, S.inverse(world))
    for mesh in S.meshes(mdl):
        w, a = _weights(mesh, len(bones))
        if w is None:
            continue
        idx, wts = w
        pos = skinPoints(skin, idx, wts, a["positions"])
        nrm = skinPoints(skin, idx, wts, a["normals"], point=False, normalize=True) if a["normals"] is not None else None
        tan = None
        if a["tangents"] is not None:
            from openoesis.model import DATA

            if DATA in mesh.__dict__ and "tangents" not in mesh.__dict__:
                tan = np.array(a["tangents"], f32)
                tan[:, :3] = skinPoints(skin, idx, wts, tan[:, :3], point=False, normalize=True)
            else:
                import inc_noesis as N

                mats = list(getattr(mesh, "tangents", None) or [])
                rows = [np.array([tuple(t[r]) for t in mats], f32) for r in range(3)]
                rows = [skinPoints(skin, idx, wts, r, point=False, normalize=True) for r in rows]
                tan = [N.NoeMat43(tuple(N.NoeVec3(tuple(float(x) for x in rows[r][v])) for r in range(3))
                                  + tuple(t.mat43[3:4])) for v, t in enumerate(mats)]
        S.setVertexData(mesh, pos, nrm, tan)
        frames, put = _morphs(mesh)
        if frames:
            put([(skinPoints(skin, idx, wts, p),
                  skinPoints(skin, idx, wts, q, point=False, normalize=True) if q is not None else None)
                 for p, q in frames])


def apply(ctx):
    opts, log = ctx.opts, ctx.log
    if "-bakeposescale" in opts or "-bakeanimscale" in opts:
        for mdl in ctx.models:
            bakeScale(mdl, opts, log)
    if "-removeskelscale" in opts:
        for mdl in ctx.models:
            removeScale(mdl, log)
