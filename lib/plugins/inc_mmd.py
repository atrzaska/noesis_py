"""MMD motion helpers for the PMX and PMD plugins: VMD reading and MMD's bone evaluation
(bezier keys, append ("grant") rotation/translation, CCD IK), baked into a NoeKeyFramedAnim.
Not a plugin (no registerNoesisTypes): imported from the plugin folder."""

from inc_noesis import *
import math
import os
import struct
import noesis


# ---- VMD motions ----
# All MMD math is done in the file's own (left-handed) space; the baked local transforms are
# mirrored to the model's (Z negated) at the end. Semantics follow MMD as reimplemented by
# saba (MMDNode/MMDIkSolver) and three.js' MMDLoader: bezier key interpolation, append
# ("grant") rotation/translation, and CCD IK with per-link angle limits (a link limited on one
# axis only, such as a knee, is solved as a hinge). Physics, morphs and cameras are not used.

VMD_FPS = 30.0
IDENTITY_Q = (0.0, 0.0, 0.0, 1.0)


class MmdBone:
    """A bone as MMD evaluates it: model space position, parent, deform layer, append ("grant")
    rotation/translation from another bone and IK (target, loops, limit angle per iteration,
    [(link, min angles, max angles)], the angles None for an unlimited link)."""

    def __init__(self, name, parent, position, layer=0, afterPhysics=False, appendParent=-1,
                 appendRatio=0.0, appendRotate=False, appendTranslate=False, appendLocal=False, ik=None):
        self.name = name
        self.parent = parent
        self.position = tuple(position)
        self.layer = layer
        self.afterPhysics = afterPhysics
        self.appendParent = appendParent
        self.appendRatio = appendRatio
        self.appendRotate = appendRotate and appendParent >= 0
        self.appendTranslate = appendTranslate and appendParent >= 0
        self.appendLocal = appendLocal
        self.ik = ik


def vmdName(raw):
    """A VMD name field: bytes up to the first NUL (Shift-JIS, possibly cut mid-character)."""
    end = raw.find(b'\0')
    return raw if end < 0 else raw[:end]


def sjisName(name, size):
    """A PMX name as a VMD stores it: Shift-JIS, cut to the field size."""
    try:
        data = name.encode('cp932')
    except (UnicodeError, LookupError):
        data = name.encode('utf-8', 'replace')
    return data[:size]


class VmdMotion:
    def __init__(self, data):
        bs = NoeBitStream(data)
        header = bs.readBytes(30)
        nameSize = 10 if header.startswith(b'Vocaloid Motion Data file') else 20
        bs.readBytes(nameSize)
        self.boneKeys = {} # raw name -> [(frame, pos, rot, interp)]
        self.ikKeys = {} # raw name (20 bytes) -> [(frame, enabled)]
        count = bs.readUInt()
        for i in range(count):
            name = vmdName(bs.readBytes(15))
            frame = bs.readUInt()
            pos = struct.unpack('<3f', bs.readBytes(12))
            rot = struct.unpack('<4f', bs.readBytes(16))
            interp = bs.readBytes(64)
            self.boneKeys.setdefault(name, []).append((frame, pos, rot, interp))
        for keys in self.boneKeys.values():
            keys.sort(key=lambda k: k[0])
        if not self.skip(bs, 23): # morphs
            return
        if not self.skip(bs, 61): # camera
            return
        if not self.skip(bs, 28): # light
            return
        if not self.skip(bs, 9): # self shadow
            return
        if bs.tell() + 4 > len(data):
            return
        count = bs.readUInt()
        for i in range(count):
            frame = bs.readUInt()
            bs.readUByte() # show
            ikCount = bs.readUInt()
            for j in range(ikCount):
                name = vmdName(bs.readBytes(20))
                enabled = bs.readUByte() != 0
                self.ikKeys.setdefault(name, []).append((frame, enabled))
        for keys in self.ikKeys.values():
            keys.sort(key=lambda k: k[0])

    def skip(self, bs, size):
        """Skips a counted section of fixed-size records; False when the file ends first."""
        if bs.tell() + 4 > bs.getSize():
            return False
        count = bs.readUInt()
        if bs.tell() + count * size > bs.getSize():
            return False
        bs.seek(count * size, NOESEEK_REL)
        return True


def qmul(a, b):
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (aw * bx + ax * bw + ay * bz - az * by,
            aw * by - ax * bz + ay * bw + az * bx,
            aw * bz + ax * by - ay * bx + az * bw,
            aw * bw - ax * bx - ay * by - az * bz)


def qinv(q):
    return (-q[0], -q[1], -q[2], q[3])


def qrot(q, v):
    x, y, z, w = q
    tx = 2.0 * (y * v[2] - z * v[1])
    ty = 2.0 * (z * v[0] - x * v[2])
    tz = 2.0 * (x * v[1] - y * v[0])
    return (v[0] + w * tx + y * tz - z * ty,
            v[1] + w * ty + z * tx - x * tz,
            v[2] + w * tz + x * ty - y * tx)


def qnormalize(q):
    l = math.sqrt(q[0] * q[0] + q[1] * q[1] + q[2] * q[2] + q[3] * q[3])
    if l < 1e-12:
        return IDENTITY_Q
    return (q[0] / l, q[1] / l, q[2] / l, q[3] / l)


def qslerp(a, b, t):
    d = a[0] * b[0] + a[1] * b[1] + a[2] * b[2] + a[3] * b[3]
    if d < 0.0:
        b = (-b[0], -b[1], -b[2], -b[3])
        d = -d
    if d > 0.9999:
        return qnormalize(tuple(a[i] + (b[i] - a[i]) * t for i in range(4)))
    angle = math.acos(min(d, 1.0))
    s = math.sin(angle)
    wa = math.sin((1.0 - t) * angle) / s
    wb = math.sin(t * angle) / s
    return (a[0] * wa + b[0] * wb, a[1] * wa + b[1] * wb, a[2] * wa + b[2] * wb, a[3] * wa + b[3] * wb)


def qaxis(axis, angle):
    s = math.sin(angle * 0.5)
    return (axis[0] * s, axis[1] * s, axis[2] * s, math.cos(angle * 0.5))


AXES = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))


def qeulerxyz(e):
    """Rx * Ry * Rz (saba's glm::rotate order)."""
    return qmul(qmul(qaxis(AXES[0], e[0]), qaxis(AXES[1], e[1])), qaxis(AXES[2], e[2]))


def normalizeAngle(a):
    twoPi = 2.0 * math.pi
    a = math.fmod(a, twoPi)
    return a + twoPi if a < 0.0 else a


def diffAngle(a, b):
    d = normalizeAngle(a) - normalizeAngle(b)
    if d > math.pi:
        return d - 2.0 * math.pi
    if d < -math.pi:
        return d + 2.0 * math.pi
    return d


def eulerxyz(q, before):
    """The XYZ Euler angles of q (as qeulerxyz builds it) closest to `before` (saba's Decompose)."""
    x, y, z, w = q
    m02 = 2.0 * (x * z + y * w)
    m12 = 2.0 * (y * z - x * w)
    m22 = 1.0 - 2.0 * (x * x + y * y)
    m01 = 2.0 * (x * y - z * w)
    m00 = 1.0 - 2.0 * (y * y + z * z)
    m10 = 2.0 * (x * y + z * w)
    m11 = 1.0 - 2.0 * (x * x + z * z)
    sy = max(-1.0, min(1.0, m02))
    if 1.0 - abs(sy) < 1e-6:
        r = (0.0, math.asin(sy), math.atan2(m10, m11))
    else:
        r = (math.atan2(-m12, m22), math.asin(sy), math.atan2(-m01, m00))
    pi = math.pi
    best = r
    bestErr = sum(abs(diffAngle(r[i], before[i])) for i in range(3))
    for sx in (pi, -pi):
        for sy2 in (pi, -pi):
            for sz in (pi, -pi):
                t = (r[0] + sx, sy2 - r[1], r[2] + sz)
                err = sum(abs(diffAngle(t[i], before[i])) for i in range(3))
                if err < bestErr:
                    best, bestErr = t, err
    return best


def bezier(x1, x2, y1, y2, x):
    """MMD's interpolation curve (control points (x1, y1), (x2, y2) in 0..1), y at x."""
    c = 0.5
    t = c
    s = 1.0 - t
    sst3 = stt3 = ttt = 0.0
    for i in range(15):
        sst3 = 3.0 * s * s * t
        stt3 = 3.0 * s * t * t
        ttt = t * t * t
        ft = sst3 * x1 + stt3 * x2 + ttt - x
        if abs(ft) < 1e-5:
            break
        c *= 0.5
        t += c if ft < 0 else -c
        s = 1.0 - t
    return sst3 * y1 + stt3 * y2 + ttt


class BoneTrack:
    """A bone's VMD keys, evaluated at increasing frames."""

    def __init__(self, keys):
        self.keys = keys
        self.k = 0

    def curve(self, interp, ch, t):
        x1, y1, x2, y2 = interp[ch], interp[ch + 4], interp[ch + 8], interp[ch + 12]
        if x1 == y1 and x2 == y2:
            return t # linear
        return bezier(x1 / 127.0, x2 / 127.0, y1 / 127.0, y2 / 127.0, t)

    def at(self, frame):
        keys = self.keys
        if frame <= keys[0][0]:
            return keys[0][1], keys[0][2]
        if frame >= keys[-1][0]:
            return keys[-1][1], keys[-1][2]
        while keys[self.k + 1][0] < frame:
            self.k += 1
        f0, p0, r0, i0 = keys[self.k]
        f1, p1, r1, i1 = keys[self.k + 1]
        if f1 == frame:
            return p1, r1
        t = float(frame - f0) / (f1 - f0)
        pos = tuple(p0[c] + (p1[c] - p0[c]) * self.curve(i1, c, t) for c in range(3))
        rot = qslerp(r0, r1, self.curve(i1, 3, t))
        return pos, rot


class MmdMotionBaker:
    def __init__(self, bones, vmd):
        self.bones = bones
        n = len(bones)
        self.offsets = []
        for b in bones:
            p = bones[b.parent].position if 0 <= b.parent < n else (0.0, 0.0, 0.0)
            self.offsets.append((b.position[0] - p[0], b.position[1] - p[1], b.position[2] - p[2]))
        self.parents = [b.parent if 0 <= b.parent < n else -1 for b in bones]
        # VMD keys by bone, matched on the Shift-JIS name cut to the VMD's field size
        self.tracks = {}
        self.ikSwitches = {}
        lastFrame = 0
        for i, b in enumerate(bones):
            keys = vmd.boneKeys.get(sjisName(b.name, 15))
            if keys:
                self.tracks[i] = BoneTrack(keys)
                lastFrame = max(lastFrame, keys[-1][0])
            if b.ik is not None:
                switches = vmd.ikKeys.get(sjisName(b.name, 20))
                if switches:
                    self.ikSwitches[i] = switches
        self.keyedBones = len(self.tracks)
        self.frameCount = lastFrame + 1
        # the order MMD transforms bones in: before physics, then after; by layer, then index
        self.order = sorted(range(n), key=lambda i: (bones[i].afterPhysics, bones[i].layer, i))
        self.ikLinks = set()
        for b in bones:
            if b.ik is not None:
                for link in b.ik[3]:
                    if 0 <= link[0] < n:
                        self.ikLinks.add(link[0])
        appended = set(i for i, b in enumerate(bones) if b.appendRotate or b.appendTranslate)
        self.dynamic = sorted(set(self.tracks) | self.ikLinks | appended)

    def ikEnabled(self, i, frame):
        switches = self.ikSwitches.get(i)
        if not switches:
            return True
        enabled = switches[0][1]
        for f, e in switches:
            if f > frame:
                break
            enabled = e
        return enabled

    # transforms of the frame being solved

    def localRot(self, i):
        return qmul(qmul(self.ikRot.get(i, IDENTITY_Q), self.animRot[i]), self.appRot[i])

    def localPos(self, i):
        o, a, p = self.offsets[i], self.animPos[i], self.appPos[i]
        return (o[0] + a[0] + p[0], o[1] + a[1] + p[1], o[2] + a[2] + p[2])

    def world(self, i):
        g = self.cache.get(i)
        if g is None:
            r, t = self.localRot(i), self.localPos(i)
            p = self.parents[i]
            if p >= 0:
                pr, pt = self.world(p)
                pt2 = qrot(pr, t)
                g = (qmul(pr, r), (pt[0] + pt2[0], pt[1] + pt2[1], pt[2] + pt2[2]))
            else:
                g = (r, t)
            self.cache[i] = g
        return g

    def changed(self):
        self.cache = {}

    def solveAppend(self, i):
        b = self.bones[i]
        a = b.appendParent
        ab = self.bones[a]
        if b.appendRotate:
            if not b.appendLocal and (ab.appendRotate or ab.appendTranslate):
                rot = self.appRot[a]
            else:
                rot = self.animRot[a]
            if a in self.ikLinks:
                rot = qmul(self.ikRot.get(a, IDENTITY_Q), rot)
            self.appRot[i] = qslerp(IDENTITY_Q, rot, b.appendRatio)
        if b.appendTranslate:
            if not b.appendLocal and (ab.appendRotate or ab.appendTranslate):
                pos = self.appPos[a]
            else:
                pos = self.animPos[a]
            self.appPos[i] = (pos[0] * b.appendRatio, pos[1] * b.appendRatio, pos[2] * b.appendRatio)
        self.changed()

    def solveIK(self, i):
        target, loops, limit, links = self.bones[i].ik
        n = len(self.bones)
        if not 0 <= target < n:
            return
        links = [l for l in links if 0 <= l[0] < n]
        for l in links:
            self.ikRot[l[0]] = IDENTITY_Q
        self.changed()
        prev = [[0.0, 0.0, 0.0] for l in links]
        plane = [0.0] * len(links)
        best, saved = None, None
        for it in range(max(loops, 1)):
            self.solveIKStep(i, target, limit, links, it, prev, plane)
            tp = self.world(target)[1]
            ip = self.world(i)[1]
            dist = math.sqrt(sum((tp[c] - ip[c]) ** 2 for c in range(3)))
            if best is None or dist < best:
                best = dist
                saved = [self.ikRot[l[0]] for l in links]
            else:
                for l, r in zip(links, saved):
                    self.ikRot[l[0]] = r
                self.changed()
                break

    def linkVectors(self, link, ikBone, target):
        """Unit vectors from the link to the IK goal and to the effector, in the link's frame."""
        lr, lt = self.world(link)
        inv = qinv(lr)
        ip = self.world(ikBone)[1]
        tp = self.world(target)[1]
        iv = qrot(inv, (ip[0] - lt[0], ip[1] - lt[1], ip[2] - lt[2]))
        tv = qrot(inv, (tp[0] - lt[0], tp[1] - lt[1], tp[2] - lt[2]))
        il = math.sqrt(iv[0] * iv[0] + iv[1] * iv[1] + iv[2] * iv[2])
        tl = math.sqrt(tv[0] * tv[0] + tv[1] * tv[1] + tv[2] * tv[2])
        if il < 1e-9 or tl < 1e-9:
            return None, None
        return (iv[0] / il, iv[1] / il, iv[2] / il), (tv[0] / tl, tv[1] / tl, tv[2] / tl)

    def solveIKStep(self, ikBone, target, limit, links, it, prev, plane):
        for c, (link, mn, mx) in enumerate(links):
            if link == target:
                continue
            if mn is not None:
                hinge = None
                for a in range(3):
                    others = [o for o in range(3) if o != a]
                    if (mn[a] != 0.0 or mx[a] != 0.0) and all(mn[o] == 0.0 or mx[o] == 0.0 for o in others):
                        hinge = a
                        break
                if hinge is not None:
                    self.solvePlane(ikBone, target, limit, link, mn, mx, hinge, it, plane, c)
                    continue
            iv, tv = self.linkVectors(link, ikBone, target)
            if iv is None:
                continue
            d = max(-1.0, min(1.0, iv[0] * tv[0] + iv[1] * tv[1] + iv[2] * tv[2]))
            angle = math.acos(d)
            if math.degrees(angle) < 1e-3:
                continue
            angle = max(-limit, min(limit, angle))
            axis = (tv[1] * iv[2] - tv[2] * iv[1], tv[2] * iv[0] - tv[0] * iv[2], tv[0] * iv[1] - tv[1] * iv[0])
            al = math.sqrt(axis[0] * axis[0] + axis[1] * axis[1] + axis[2] * axis[2])
            if al < 1e-9:
                continue
            axis = (axis[0] / al, axis[1] / al, axis[2] / al)
            anim = self.animRot[link]
            chainRot = qmul(qmul(self.ikRot.get(link, IDENTITY_Q), anim), qaxis(axis, angle))
            if mn is not None:
                e = eulerxyz(chainRot, prev[c])
                e = [max(mn[a], min(mx[a], e[a])) for a in range(3)]
                e = [max(-limit, min(limit, e[a] - prev[c][a])) + prev[c][a] for a in range(3)]
                prev[c] = e
                chainRot = qeulerxyz(e)
            self.ikRot[link] = qmul(chainRot, qinv(anim))
            self.changed()

    def solvePlane(self, ikBone, target, limit, link, mn, mx, a, it, plane, c):
        iv, tv = self.linkVectors(link, ikBone, target)
        if iv is None:
            return
        d = max(-1.0, min(1.0, iv[0] * tv[0] + iv[1] * tv[1] + iv[2] * tv[2]))
        angle = max(-limit, min(limit, math.acos(d)))
        t1 = qrot(qaxis(AXES[a], angle), tv)
        t2 = qrot(qaxis(AXES[a], -angle), tv)
        d1 = t1[0] * iv[0] + t1[1] * iv[1] + t1[2] * iv[2]
        d2 = t2[0] * iv[0] + t2[1] * iv[1] + t2[2] * iv[2]
        newAngle = plane[c] + (angle if d1 > d2 else -angle)
        if it == 0 and (newAngle < mn[a] or newAngle > mx[a]):
            if mn[a] < -newAngle < mx[a]:
                newAngle = -newAngle
            else:
                half = (mn[a] + mx[a]) * 0.5
                if abs(half - newAngle) > abs(half + newAngle):
                    newAngle = -newAngle
        newAngle = max(mn[a], min(mx[a], newAngle))
        plane[c] = newAngle
        self.ikRot[link] = qmul(qaxis(AXES[a], newAngle), qinv(self.animRot[link]))
        self.changed()

    def bake(self, name, noeBones):
        n = len(self.bones)
        if not self.tracks:
            return None
        zero = (0.0, 0.0, 0.0)
        rots = dict((i, []) for i in self.dynamic)
        poss = dict((i, []) for i in self.dynamic)
        for frame in range(self.frameCount):
            self.animRot = [IDENTITY_Q] * n
            self.animPos = [zero] * n
            for i, track in self.tracks.items():
                self.animPos[i], self.animRot[i] = track.at(frame)
            self.appRot = [IDENTITY_Q] * n
            self.appPos = [zero] * n
            self.ikRot = {}
            self.changed()
            for i in self.order:
                b = self.bones[i]
                if b.appendRotate or b.appendTranslate:
                    self.solveAppend(i)
                if b.ik is not None and self.ikEnabled(i, frame):
                    self.solveIK(i)
            for i in self.dynamic:
                rots[i].append(self.localRot(i))
                poss[i].append(self.localPos(i))
        kfBones = []
        last = self.frameCount - 1
        for i in self.dynamic:
            kb = NoeKeyFramedBone(i)
            # to the model's space (Z negated: a mirror, so the rotation is (-x, -y, z, w)), then
            # Noesis' keyframe quaternion, the conjugate of the textbook one: (x, y, -z, w)
            rot = [NoeKeyFramedValue(f / VMD_FPS, NoeQuat((q[0], q[1], -q[2], q[3])))
                   for f, q in keptKeys(rots[i], last)]
            pos = [NoeKeyFramedValue(f / VMD_FPS, NoeVec3((p[0], p[1], -p[2])))
                   for f, p in keptKeys(poss[i], last)]
            kb.setRotation(rot, noesis.NOEKF_ROTATION_QUATERNION_4, noesis.NOEKF_INTERPOLATE_LINEAR)
            kb.setTranslation(pos, noesis.NOEKF_TRANSLATION_VECTOR_3, noesis.NOEKF_INTERPOLATE_LINEAR)
            kfBones.append(kb)
        # frame f at f / 30 s; ROUNDUP + PLUSONE make Noesis count frames 0..last
        return NoeKeyFramedAnim(name, noeBones, kfBones, VMD_FPS, noesis.KFANIMFLAG_PLUSONE | noesis.KFANIMFLAG_ROUNDUP)


def keptKeys(values, last):
    """(frame, value) of the baked frames, without the middle ones of runs of equal values."""
    out = []
    for f, v in enumerate(values):
        if f == 0 or f == last or v != values[f - 1] or v != values[f + 1]:
            out.append((f, v))
    return out


def vmdPath(options, baseName):
    """The VMD to load: the first of `options` given (-xxx PATH), else asked for (cancel or
    empty: none)."""
    for opt in options:
        try:
            if noesis.optWasInvoked(opt):
                return noesis.optGetArg(opt)
        except Exception:
            pass # an option no loaded plugin registered
    path = noesis.userPrompt(noesis.NOEUSERVAL_FILEPATH, "VMD motion",
                             "VMD motion for " + baseName + " (empty for none)", "", None)
    return path or ""


def loadVmdAnim(bones, path, noeBones, tag):
    """The VMD at `path` baked for `bones` (MmdBone list matching `noeBones`), or None."""
    if not os.path.isfile(path):
        print("%s: VMD motion not found: %s" % (tag, path))
        return None
    with open(path, "rb") as f:
        vmd = VmdMotion(f.read())
    baker = MmdMotionBaker(bones, vmd)
    name = os.path.splitext(os.path.basename(path))[0]
    anim = baker.bake(name, noeBones)
    if anim is not None:
        print("%s: motion %s: %d frames, %d of %d bones keyed by name" % (tag, name, baker.frameCount, baker.keyedBones, len(bones)))
    return anim


# ---- writing VMD motions ----
# A NoeAnim (frameMats) or NoeKeyFramedAnim is sampled at 30 fps into world transforms, which
# are re-expressed for an MMD skeleton whose bones rest at the same positions with no rotation
# (what the PMX writer writes): with bind world B and animated world W of a bone, the MMD bone
# moves with A = W * B^-1 * T(B.origin), i.e. rotation W.R * B.R^T, origin W.t. The VMD key is
# A relative to its parent's A, its translation minus the rest offset, mirrored back to MMD's
# space (Z negated). Transforms below are (R, t) pairs, R a textbook 3x3 matrix whose rows are
# a NoeMat43's first three vectors (p' = R p + t), composed parent * local.

VMD_LINEAR = (bytes(bytearray([20] * 8 + [107] * 8))) * 4


def rtFromMat(m):
    return ([[m[r][0], m[r][1], m[r][2]] for r in range(3)], [m[3][0], m[3][1], m[3][2]])


def rtMul(a, b):
    Ra, ta = a
    Rb, tb = b
    R = [[Ra[i][0] * Rb[0][j] + Ra[i][1] * Rb[1][j] + Ra[i][2] * Rb[2][j] for j in range(3)] for i in range(3)]
    t = [ta[i] + Ra[i][0] * tb[0] + Ra[i][1] * tb[1] + Ra[i][2] * tb[2] for i in range(3)]
    return R, t


def rtInv(a):
    R, t = a
    Rt = [[R[j][i] for j in range(3)] for i in range(3)]
    return Rt, [-(Rt[i][0] * t[0] + Rt[i][1] * t[1] + Rt[i][2] * t[2]) for i in range(3)]


def quatFromR(R):
    """Textbook quaternion (x, y, z, w) of a rotation matrix."""
    tr = R[0][0] + R[1][1] + R[2][2]
    if tr > 0.0:
        s = math.sqrt(tr + 1.0) * 2.0
        q = ((R[2][1] - R[1][2]) / s, (R[0][2] - R[2][0]) / s, (R[1][0] - R[0][1]) / s, 0.25 * s)
    elif R[0][0] > R[1][1] and R[0][0] > R[2][2]:
        s = math.sqrt(1.0 + R[0][0] - R[1][1] - R[2][2]) * 2.0
        q = (0.25 * s, (R[0][1] + R[1][0]) / s, (R[0][2] + R[2][0]) / s, (R[2][1] - R[1][2]) / s)
    elif R[1][1] > R[2][2]:
        s = math.sqrt(1.0 + R[1][1] - R[0][0] - R[2][2]) * 2.0
        q = ((R[0][1] + R[1][0]) / s, 0.25 * s, (R[1][2] + R[2][1]) / s, (R[0][2] - R[2][0]) / s)
    else:
        s = math.sqrt(1.0 + R[2][2] - R[0][0] - R[1][1]) * 2.0
        q = ((R[0][2] + R[2][0]) / s, (R[1][2] + R[2][1]) / s, 0.25 * s, (R[1][0] - R[0][1]) / s)
    return qnormalize(q)


def rFromQuat(q):
    x, y, z, w = q
    return [[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]]


def bindLocals(bones):
    """Each bone's bind transform relative to its parent (by list position), and the worlds."""
    worlds = [rtFromMat(b.getMatrix()) for b in bones]
    byIndex = dict((b.index, i) for i, b in enumerate(bones))
    parents = [byIndex.get(b.parentIndex, -1) if b.parentIndex >= 0 else -1 for b in bones]
    locals_ = [rtMul(rtInv(worlds[p]), worlds[i]) if p >= 0 else worlds[i] for i, p in enumerate(parents)]
    return locals_, worlds, parents


def keySample(keys, t, value):
    """A NoeKeyFramedValue list at time t: linear between keys, `value` turns a key's value into
    a list of floats; quaternions interpolate component-wise, renormalized, the shorter way."""
    if t <= keys[0].time:
        return value(keys[0].value)
    if t >= keys[-1].time:
        return value(keys[-1].value)
    lo, hi = 0, len(keys) - 1
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if keys[mid].time <= t:
            lo = mid
        else:
            hi = mid
    a, b = value(keys[lo].value), value(keys[hi].value)
    span = keys[hi].time - keys[lo].time
    s = (t - keys[lo].time) / span if span > 0 else 0.0
    if len(a) == 4:
        if sum(x * y for x, y in zip(a, b)) < 0.0:
            b = [-x for x in b]
        q = [x + (y - x) * s for x, y in zip(a, b)]
        n = math.sqrt(sum(x * x for x in q)) or 1.0
        return [x / n for x in q]
    return [x + (y - x) * s for x, y in zip(a, b)]


def sampleAnim(anim):
    """(frames, locals) of an animation at 30 fps: locals[frame][bone] (R, t) relative to the
    parent, for anim.bones."""
    bones = anim.bones
    n = len(bones)
    bind, worlds, parents = bindLocals(bones)
    if hasattr(anim, "kfBones"):
        tracks = {}
        start, end = None, None
        for kb in anim.kfBones:
            for keys in (kb.rotationKeys, kb.translationKeys):
                if keys:
                    start = keys[0].time if start is None else min(start, keys[0].time)
                    end = keys[-1].time if end is None else max(end, keys[-1].time)
            tracks[kb.boneIndex] = kb
        if start is None:
            return 1, [bind]
        frames = int(round((end - start) * VMD_FPS)) + 1
        out = []
        for f in range(frames):
            t = start + f / VMD_FPS
            frame = list(bind)
            for bi, kb in tracks.items():
                if not 0 <= bi < n:
                    continue
                R, pos = bind[bi]
                if kb.rotationKeys:
                    q = keySample(kb.rotationKeys, t, lambda v: [v[0], v[1], v[2], v[3]])
                    m = NoeQuat(q).toMat43()
                    R = [[m[r][0], m[r][1], m[r][2]] for r in range(3)]
                if kb.translationKeys:
                    pos = keySample(kb.translationKeys, t, lambda v: [v[0], v[1], v[2]])
                frame[bi] = (R, pos)
            out.append(frame)
        return frames, out
    # a NoeAnim: parent-relative matrices per frame, resampled to 30 fps
    rate = float(anim.frameRate) or VMD_FPS
    count = anim.numFrames
    mats = anim.frameMats
    def local(f, b):
        m = mats[f * n + b] if f * n + b < len(mats) else None
        return rtFromMat(m) if m is not None else bind[b]
    frames = int(round((count - 1) * VMD_FPS / rate)) + 1 if count > 0 else 1
    out = []
    for f in range(frames):
        src = min(f * rate / VMD_FPS, count - 1)
        f0 = int(src)
        f1 = min(f0 + 1, count - 1)
        s = src - f0
        frame = []
        for b in range(n):
            a = local(f0, b)
            if s <= 0.0 or f1 == f0:
                frame.append(a)
                continue
            c = local(f1, b)
            qa, qc = quatFromR(a[0]), quatFromR(c[0])
            if sum(x * y for x, y in zip(qa, qc)) < 0.0:
                qc = tuple(-x for x in qc)
            q = qnormalize(tuple(x + (y - x) * s for x, y in zip(qa, qc)))
            frame.append((rFromQuat(q), [x + (y - x) * s for x, y in zip(a[1], c[1])]))
        out.append(frame)
    return frames, out


def vmdKeys(anim):
    """{bone position: [(frame, pos, rot)]} in MMD's space, for a skeleton resting at the bind
    origins without rotation; runs of equal keys are cut to their ends."""
    bones = anim.bones
    n = len(bones)
    bind, bindWorlds, parents = bindLocals(bones)
    frames, locs = sampleAnim(anim)
    tracks = dict((b, []) for b in range(n))
    for f in range(frames):
        worlds = [None] * n
        moved = [None] * n
        for b in range(n):
            p = parents[b]
            worlds[b] = rtMul(worlds[p], locs[f][b]) if p >= 0 and worlds[p] is not None else locs[f][b]
        for b in range(n):
            BR = bindWorlds[b][0]
            BRt = [[BR[j][i] for j in range(3)] for i in range(3)]
            moved[b] = (rtMul((worlds[b][0], [0.0, 0.0, 0.0]), (BRt, [0.0, 0.0, 0.0]))[0], worlds[b][1])
        for b in range(n):
            p = parents[b]
            if p >= 0:
                R, t = rtMul(rtInv(moved[p]), moved[b])
                rest = [bindWorlds[b][1][i] - bindWorlds[p][1][i] for i in range(3)]
            else:
                R, t = moved[b]
                rest = bindWorlds[b][1]
            pos = [t[i] - rest[i] for i in range(3)]
            q = quatFromR(R)
            # mirrored to MMD's space: Z negated, quaternion (-x, -y, z, w)
            tracks[b].append((f, (pos[0], pos[1], -pos[2]), (-q[0], -q[1], q[2], q[3])))
    out = {}
    for b, keys in tracks.items():
        kept = []
        for i, k in enumerate(keys):
            if i == 0 or i == len(keys) - 1 or not (sameKey(k, keys[i - 1]) and sameKey(k, keys[i + 1])):
                kept.append(k)
        out[b] = kept
    return frames, out


def sameKey(a, b, eps=1e-6):
    return all(abs(x - y) <= eps for x, y in zip(a[1], b[1])) and \
        (all(abs(x - y) <= eps for x, y in zip(a[2], b[2])) or all(abs(x + y) <= eps for x, y in zip(a[2], b[2])))


def vmdSafeNames(names):
    """Bone names a VMD can tell apart: VMD keys hold the first 15 Shift-JIS bytes of a name, so
    names that only differ after that (j_ribon06_l_a_01_wj / _02_wj) get a short unique name:
    the start of the name and a number. Both writers use this, so a written PMX and VMD match.
    Names already distinct in 15 bytes (every MMD model's) are kept."""
    cut = [sjisName(n, 15) for n in names]
    counts = {}
    for c in cut:
        counts[c] = counts.get(c, 0) + 1
    taken = set(c for c in cut if counts[c] == 1)
    out = []
    serial = 0
    for n, c in zip(names, cut):
        if counts[c] == 1:
            out.append(n)
            continue
        while True:
            serial += 1
            tag = "_%d" % serial
            # the longest start of the name that fits 15 bytes with the number (cut by
            # characters, so no half characters)
            k = len(n)
            while k > 0 and len(sjisName(n[:k] + tag, 1000)) > 15:
                k -= 1
            name = n[:k] + tag
            key = sjisName(name, 15)
            if key not in taken:
                taken.add(key)
                out.append(name)
                break
    return out


def writeVmd(anims, bs, modelName):
    """The first animation as a VMD motion (bone keys only, linear). Every bone is also given an
    IK-off key at frame 0, so a model with IK plays the baked pose instead of solving again."""
    anim = anims[0]
    if len(anims) > 1:
        print("vmd: %d animations; a VMD holds one, writing %s" % (len(anims), anim.name))
    frames, keys = vmdKeys(anim)
    bones = anim.bones
    names = vmdSafeNames([b.name for b in bones])
    bs.writeBytes(b'Vocaloid Motion Data 0002' + b'\0' * 5)
    bs.writeBytes(sjisName(modelName, 20).ljust(20, b'\0'))
    records = []
    for b, ks in keys.items():
        name = sjisName(names[b], 15).ljust(15, b'\0')
        for f, pos, rot in ks:
            records.append(name + struct.pack('<I3f4f', f, pos[0], pos[1], pos[2], rot[0], rot[1], rot[2], rot[3]) + VMD_LINEAR)
    bs.writeUInt(len(records))
    for r in records:
        bs.writeBytes(r)
    for section in range(4): # morphs, camera, light, self shadow
        bs.writeUInt(0)
    bs.writeUInt(1) # one show/IK frame
    bs.writeUInt(0)
    bs.writeUByte(1)
    bs.writeUInt(len(bones))
    for n in names:
        bs.writeBytes(sjisName(n, 20).ljust(20, b'\0'))
        bs.writeUByte(0)
    print("vmd: %s: %d frames, %d keys for %d bones" % (anim.name, frames, len(records), len(bones)))
    return frames
