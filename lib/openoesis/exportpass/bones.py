"""Bone modifiers: -brem, -renamebone, -brot, -bmoda (noesis.dll).

The option handlers keep every use in order: -brem <name> (18003fe40) and -brot <name> # # #
(18003fcc0) add 0xa0-byte modifiers to one list (+0xe06; type 2 remove, 1 rotate with the
three angles, atof, names cut to 124 characters), -renamebone <from> <to> (18003fbe0) adds a
pair to +0xe12 (127 characters each). The model pass (180123aa0) then:

- 180115bc0, first, before anything else: each remove modifier, for each model, finds the bone
  (18010b4e0, case-insensitive) and drops it (18010e0d0): its children take its parent, the
  bones after it move down one index, vertex weights on it go to bone 0 and those on later
  bones down one. In each animation the children's frames are composed with the removed
  bone's (mul(removed, child)) and its track goes away.
- per model, 180115870 on every bone list (the model's, each animation's): each rename pair
  in order, case-insensitive; then, when two bones share a name, "WARNING: Duplicate bone
  names, overriding." and every bone becomes bone%04i_<name>.
- per animation, 1800662f0: the modifiers are looked up in the animation's bones (1801156a0,
  "WARNING: Could not find bone '%s'."), and with -bmoda each rotation modifier rotates that
  bone's local matrix in every frame ("Applying bone transforms to animation data...").
- per model, 18011c910: each rotation modifier rotates the bone's bind local matrix (z by the
  third angle, y by minus the second, x by the first, Math_RotateMatrixTP each), the world
  matrices are rebuilt from the locals (180105490) and the vertices skinned from the old to
  the new pose (1800ff010, linear blend of mul(newWorld, inverse(oldWorld))): "Transforming
  base bones and vertices."
- per model again (line 462), the lookup of 1801156a0 against the model's bones (its
  warnings).
"""
import numpy as np

from openoesis.exportpass import _skel as S

f32 = np.float32

OPTIONS = {"-renamebone": 2, "-brem": True, "-brot": 4, "-bmoda": False}
REPEAT = {"-renamebone", "-brem", "-brot"}
NOTES = {
    "-renamebone": "on export (several allowed)",
    "-brem": "on export (several allowed)",
    "-brot": "on export (several allowed); the bone is looked up by name",
    "-bmoda": "on export, with -brot",
}


def _atof(text):
    from openoesis.smoothnorm import atof

    return float(f32(atof(text)))


def _list(value):
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def removals(opts):
    return [str(n)[:124] for n in _list(opts.get("-brem"))]


def rotations(opts):
    """[(name, (x, y, z) float32)] of the -brot modifiers."""
    out = []
    for value in _list(opts.get("-brot")):
        name, x, y, z = value
        out.append((str(name)[:124], (_atof(x), _atof(y), _atof(z))))
    return out


def renames(opts):
    return [(str(a)[:127], str(b)[:127]) for a, b in _list(opts.get("-renamebone"))]


# ------------------------------------------------------------------ -brem

def removeBone(mdl, name):
    """180115bc0 for one model and one name: drop the bone (18010e0d0), fix the weights and the
    animations."""
    bones = list(getattr(mdl, "bones", None) or [])
    i = S.findBone(bones, name)
    if i < 0:
        return False
    par = S.parents(bones)
    up = par[i]
    kept = [b for j, b in enumerate(bones) if j != i]
    newIndex = lambda j: j - 1 if j > i else j
    newParents = []
    for j, b in enumerate(bones):
        if j == i:
            continue
        p = up if par[j] == i else par[j]
        newParents.append(newIndex(p) if p >= 0 else -1)
    for k, b in enumerate(kept):
        b.index = k
        p = newParents[k]
        b.parentIndex = p
        b.parentName = kept[p].name if p >= 0 else None

    # animations: children of the removed bone carry its local transform, its track goes
    anims = list(getattr(mdl, "anims", None) or [])
    if anims:
        out = []
        for anim in anims:
            frames, abones = S.animFrames(anim)
            if frames.ndim != 3 or frames.shape[1] != len(bones):
                out.append(anim)
                continue
            for c, p in enumerate(par):
                if p == i:
                    frames[:, c] = S.mul(frames[:, i], frames[:, c])
            frames = np.delete(frames, i, axis=1)
            out.append(S.frameAnim(anim, frames, kept))
        mdl.setAnims(out)
    mdl.setBones(kept)

    # weights on the removed bone go to bone 0, later ones move down
    from openoesis.model import meshArrays

    for mesh in S.meshes(mdl):
        w = S.skinWeights(meshArrays(mesh))
        if w is None:
            continue
        idx = w[0].copy()
        idx = np.where(idx == i, 0, np.where(idx > i, idx - 1, idx))
        S.setBoneIndices(mesh, idx)
    return True


# ------------------------------------------------------------------ -renamebone

def renameBones(bones, pairs, log, done=None):
    """180115870 on one bone list: the rename pairs in order, then the duplicate name check.
    `done`: ids of NoeBones already renamed (the engine's lists never share bones; an
    animation's list here may hold the model's NoeBone objects)."""
    bones = list(bones or [])
    if not bones:
        return
    done = set() if done is None else done
    # parents are pointers in the engine: a renamed parent stays the parent
    par = S.parents(bones)
    for b in bones:
        if id(b) in done:
            continue
        done.add(id(b))
        for old, new in pairs:
            if str(b.name).lower() == old.lower():
                b.name = new
    seen, duplicate = set(), False
    for b in bones:
        key = str(b.name).lower()
        if key in seen:
            duplicate = True
            break
        seen.add(key)
    if duplicate:
        log("WARNING: Duplicate bone names, overriding.\n")
        for i, b in enumerate(bones):
            b.name = ("bone%04i_%s" % (i, b.name))[:127]
    for b, p in zip(bones, par):
        if p >= 0 and (b.parentName or duplicate):
            b.parentName = bones[p].name
        elif p < 0 and duplicate:
            b.parentName = None


# ------------------------------------------------------------------ -brot

def resolve(bones, names, log):
    """1801156a0: each modifier's bone in this list, warning about the missing ones."""
    out = []
    for name in names:
        i = S.findBone(bones, name)
        if i < 0:
            log("WARNING: Could not find bone '%s'.\n" % name)
        out.append(i)
    return out


def rotateLocal(m, angles):
    """The rotation of 18011c910 / 1800662f0: z by the third angle, y by minus the second, x by
    the first (Math_RotateMatrixTP each), then the (zero) translation offset added."""
    x, y, z = angles
    m = S.rotateTP(m, z, 2)
    m = S.rotateTP(m, -y, 1)
    m = S.rotateTP(m, x, 0)
    m = np.array(m, f32)
    m[..., 9:12] = m[..., 9:12] + f32(0.0)
    return m


def rotateAnims(mdl, rots, opts, log, names):
    """1800662f0 for each animation: the lookup, and with -bmoda the rotations on its frames."""
    anims = list(getattr(mdl, "anims", None) or [])
    if not anims:
        return
    out, changed = [], False
    for anim in anims:
        abones = list(anim.bones or [])
        found = resolve(abones, names, log)
        rotIdx = found[len(names) - len(rots):]
        if "-bmoda" not in opts or not rots:
            out.append(anim)
            continue
        log("Applying bone transforms to animation data...\n")
        frames, _ = S.animFrames(anim)
        if frames.ndim != 3:
            out.append(anim)
            continue
        for i, (_, angles) in zip(rotIdx, rots):
            if 0 <= i < frames.shape[1]:
                frames[:, i] = rotateLocal(frames[:, i], angles)
        out.append(S.frameAnim(anim, frames, abones))
        changed = True
    if changed:
        mdl.setAnims(out)


def blendSkin(skin, idx, wts):
    """1800ff010's blended matrix per vertex: skin[i0] * w0 + skin[i1] * w1 + ..., in order."""
    m = skin[idx[:, 0]] * wts[:, :1]
    for k in range(1, idx.shape[1]):
        m = m + skin[idx[:, k]] * wts[:, k:k + 1]
    return m.astype(f32)


def skinMesh(mesh, skin):
    """1800ff010 (linear blend): positions, normals and tangents by each vertex's blend of the
    skinning matrices."""
    from openoesis.model import meshArrays

    a = meshArrays(mesh)
    pos, tris = a["positions"], a["triangles"]
    if pos is None or not len(pos) or tris is None or not len(tris):
        return
    w = S.skinWeights(a)
    if w is None:
        return
    idx, wts = w
    idx = np.clip(idx, 0, len(skin) - 1)
    m = blendSkin(skin, idx, wts)
    newPos = S.transformPoint(m, pos)
    newNrm = S.transformNormal(m, a["normals"]) if a["normals"] is not None else None
    tan = a["tangents"]
    newTan = None
    if tan is not None:
        from openoesis.model import DATA

        if DATA in mesh.__dict__ and "tangents" not in mesh.__dict__:
            newTan = np.array(tan, f32)
            newTan[:, :3] = S.transformNormal(m, tan[:, :3])
        else:
            # NoeMesh.tangents rows: the normal, then two rotated vectors
            import inc_noesis as N

            mats = list(getattr(mesh, "tangents", None) or [])
            newTan = []
            for v, t in enumerate(mats):
                rows = [np.array(tuple(t[r]), f32) for r in range(len(t.mat43))]
                rows[0] = newNrm[v] if newNrm is not None else rows[0]
                for r in (1, 2):
                    rows[r] = S.transformNormal(m[v], rows[r])
                newTan.append(N.NoeMat43(tuple(N.NoeVec3(tuple(float(x) for x in r)) for r in rows)))
    S.setVertexData(mesh, newPos, newNrm, newTan)


def rotateBase(mdl, rots, log):
    """18011c910: the rotation modifiers on the bind pose, the vertices following."""
    bones = list(getattr(mdl, "bones", None) or [])
    if not bones or not rots:
        return
    world = S.worlds(bones)
    par = S.parents(bones)
    local = S.locals_(world, par)
    any_ = False
    for name, angles in rots:
        i = S.findBone(bones, name)
        if 0 <= i < len(bones):
            local[i] = rotateLocal(local[i], angles)
            any_ = True
    if not any_:
        return
    log("Transforming base bones and vertices.\n")
    newWorld = S.worldsFromLocals(local, par)
    skin = S.mul(newWorld, S.inverse(world))
    for mesh in S.meshes(mdl):
        skinMesh(mesh, skin)
    S.setWorlds(bones, newWorld)


# ------------------------------------------------------------------ the step

def apply(ctx):
    opts, log = ctx.opts, ctx.log
    rem, rots, pairs = removals(opts), rotations(opts), renames(opts)
    # the option handlers' messages
    for name in rem:
        log("Added remove-bone modifier for '%s'.\n" % name)
    for name, (x, y, z) in rots:
        log("Added rotation modifier for '%s': (%f %f %f)\n" % (name, x, y, z))
    # the modifiers in one list, removals first here (the engine keeps command-line order)
    names = rem + [n for n, _ in rots]

    for name in rem:
        for mdl in ctx.models:
            removeBone(mdl, name)
    for mdl in ctx.models:
        if pairs:
            done, renamed = set(), set()
            lists = [getattr(mdl, "bones", None)] + [a.bones for a in (getattr(mdl, "anims", None) or [])]
            for bones in lists:
                if bones and id(bones) not in done:
                    done.add(id(bones))
                    renameBones(bones, pairs, log, renamed)
        if names:
            rotateAnims(mdl, rots, opts, log, names)
            rotateBase(mdl, rots, log)
    if names:
        for mdl in ctx.models:
            if getattr(mdl, "bones", None):
                resolve(list(mdl.bones), names, log)
