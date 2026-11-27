"""rapi.createTriStrip: the stripifier behind noesis.dll's rpgGenerateStripLists /
rpgGenerateStripListsEx, which is NVIDIA's NvTriStrip (GenerateStrips, NvStripifier;
noesis.dll 1801656e0, Stripify 18016d8c0, CreateStrips 18016a2b0) with its default settings:
cache size 16, strips stitched into one, min strip size 0, no lists, and an optional restart
value instead of stitching degenerates (createTriStrip's strip ender).

Ported from openoesis (crates/openoesis-core/src/tristrip.rs) operation for operation,
including the float32 math of the reset-point jumps and cache scoring, so the strips come out
in the same order. Where the original dereferences a missing edge or an empty face list
(undefined behaviour) the port stops safely instead.
"""
import numpy as np

F32 = np.float32
CACHE_INEFFICIENCY = 6
NUM_SAMPLES = 10


class _Face:
    __slots__ = ("v", "stripId", "testStripId", "experimentId")

    def __init__(self, v0, v1, v2):
        self.v = (v0, v1, v2)
        self.stripId = self.testStripId = self.experimentId = -1


class _Edge:
    __slots__ = ("v0", "v1", "face0", "face1", "nextV0", "nextV1")

    def __init__(self, v0, v1, face0, nextV0, nextV1):
        self.v0, self.v1 = v0, v1
        self.face0, self.face1 = face0, None
        self.nextV0, self.nextV1 = nextV0, nextV1


class _Strip:
    __slots__ = ("start", "faces", "stripId", "experimentId", "visited", "numDegenerates")

    def __init__(self, start, stripId, experimentId):
        self.start = start  # (face, edge, toV1)
        self.faces = []
        self.stripId = stripId
        self.experimentId = experimentId
        self.visited = False
        self.numDegenerates = 0


NO_START = (None, None, False)


class _Cache:
    def __init__(self, size):
        self.entries = [-1] * max(size, 1)

    def has(self, entry):
        return entry in self.entries

    def add(self, entry):
        self.entries = [entry] + self.entries[:-1]


def _degenerate(v):
    return v[0] == v[1] or v[0] == v[2] or v[1] == v[2]


def _uniqueVertexInB(a, b):
    for x in b:
        if x != a[0] and x != a[1] and x != a[2]:
            return x
    return -1


def _sharedVertices(a, b):
    v0 = -1
    for x in b:
        if x == a[0] or x == a[1] or x == a[2]:
            if v0 == -1:
                v0 = x
            else:
                return v0, x
    return v0, -1


def _nextIndex(indices, f):
    """The vertex of face f that follows the last two indices."""
    v0, v1 = indices[-2], indices[-1]
    for x in f:
        if x != v0 and x != v1:
            return x
    if f[0] == f[1] or f[0] == f[2]:
        return f[0]
    if f[1] == f[2]:
        return f[1]
    return -1


def _isCW(f, v0, v1):
    if f[0] == v0:
        return f[1] == v1
    if f[1] == v0:
        return f[2] == v1
    return f[0] == v1


class _Stripifier:
    def __init__(self):
        self.faces = []
        self.edges = []
        self.heads = []
        self.strips = []
        self.cacheSize = max(16 - CACHE_INEFFICIENCY, 1)
        self.minStripLength = 0
        self.meshJump = F32(0.0)
        self.firstTimeReset = True

    def findEdge(self, v0, v1):
        if v0 < 0 or v0 >= len(self.heads):
            return None
        it = self.heads[v0]
        edges = self.edges
        while it is not None:
            e = edges[it]
            if e.v0 == v0:
                if e.v1 == v1:
                    return it
                it = e.nextV0
            else:
                if e.v0 == v1:
                    return it
                it = e.nextV1
        return None

    def findOtherFace(self, v0, v1, face):
        e = self.findEdge(v0, v1)
        if e is None:
            return None  # a degenerate (an assert in the original)
        e = self.edges[e]
        return e.face1 if e.face0 == face else e.face0

    def newEdge(self, v0, v1, face):
        i = len(self.edges)
        self.edges.append(_Edge(v0, v1, face, self.heads[v0], self.heads[v1]))
        self.heads[v0] = i
        self.heads[v1] = i
        return i

    def alreadyExists(self, face, infos):
        v = self.faces[face].v
        return any(self.faces[f].v == v for f in infos)

    def buildStripifyInfo(self, indices, maxIndex):
        infos = []
        self.heads = [None] * (maxIndex + 1)
        for t in range(0, len(indices) - len(indices) % 3, 3):
            v0, v1, v2 = indices[t], indices[t + 1], indices[t + 2]
            if _degenerate((v0, v1, v2)):
                continue
            face = len(self.faces)
            self.faces.append(_Face(v0, v1, v2))
            mightExist = True
            updated = [None, None, None]
            for k, (a, b) in enumerate(((v0, v1), (v1, v2), (v2, v0))):
                e = self.findEdge(a, b)
                if e is None:
                    mightExist = False
                    self.newEdge(a, b, face)
                elif self.edges[e].face1 is None:
                    # a third triangle on an edge is not recorded
                    self.edges[e].face1 = face
                    updated[k] = e
            if mightExist and self.alreadyExists(face, infos):
                for e in updated:
                    if e is not None:
                        self.edges[e].face1 = None
            else:
                infos.append(face)
        return infos

    def findStartPoint(self, infos):
        bestCtr, bestIndex = -1, -1
        for i, f in enumerate(infos):
            v = self.faces[f].v
            ctr = sum(1 for a, b in ((v[0], v[1]), (v[1], v[2]), (v[2], v[0])) if self.findOtherFace(a, b, f) is None)
            if ctr > bestCtr:
                bestCtr, bestIndex = ctr, i
        return -1 if bestCtr == 0 else bestIndex

    def findGoodResetPoint(self, infos):
        numFaces = len(infos)
        if numFaces == 0:
            return None
        if self.firstTimeReset:
            self.firstTimeReset = False
            start = self.findStartPoint(infos)
        else:
            start = int((F32(numFaces) - F32(1.0)) * self.meshJump)
        if start == -1:
            start = int((F32(numFaces) - F32(1.0)) * self.meshJump)
        start = min(max(start, 0), numFaces - 1)
        result = None
        i = start
        while True:
            if self.faces[infos[i]].stripId < 0:
                result = infos[i]
                break
            i += 1
            if i >= numFaces:
                i = 0
            if i == start:
                break
        self.meshJump = F32(self.meshJump + F32(0.1))
        if self.meshJump > F32(1.0):
            self.meshJump = F32(0.05)
        return result

    def isMarked(self, s, f):
        strip, face = self.strips[s], self.faces[f]
        return face.stripId >= 0 or (strip.experimentId >= 0 and face.experimentId == strip.experimentId)

    def markTriangle(self, s, f):
        strip, face = self.strips[s], self.faces[f]
        if strip.experimentId >= 0:
            face.experimentId = strip.experimentId
            face.testStripId = strip.stripId
        else:
            face.experimentId = -1
            face.stripId = strip.stripId

    def isInStrip(self, s, f):
        if f is None:
            return False
        strip, face = self.strips[s], self.faces[f]
        if strip.experimentId >= 0:
            return face.testStripId == strip.stripId
        return face.stripId == strip.stripId

    def unique(self, faces, f):
        v = self.faces[f].v
        b0 = b1 = b2 = False
        for o in faces:
            w = self.faces[o].v
            b0 = b0 or v[0] in w
            b1 = b1 or v[1] in w
            b2 = b2 or v[2] in w
            if b0 and b1 and b2:
                return False
        return True

    def addStrip(self, start, stripId, experimentId):
        self.strips.append(_Strip(start, stripId, experimentId))
        return len(self.strips) - 1

    def extend(self, s, startFace, scratch, nv0, nv1, out, all=None):
        """Extends the strip from its start face in one direction while faces are free; the
        "unique" test (backward pass only) stops strips that wrap around."""
        nxt = self.findOtherFace(nv0, nv1, startFace)
        while nxt is not None:
            nf = nxt
            if self.isMarked(s, nf):
                break
            if all is not None and not self.unique(all, nf):
                break
            testNv0 = nv1
            testNv1 = _nextIndex(scratch, self.faces[nf].v)
            nextNext = self.findOtherFace(testNv0, testNv1, nf)
            if nextNext is None or self.isMarked(s, nextNext):
                # dead end ahead: swap if that buys another face
                testNext = self.findOtherFace(nv0, testNv1, nf)
                if testNext is not None and not self.isMarked(s, testNext):
                    fake = len(self.faces)
                    self.faces.append(_Face(nv0, nv1, nv0))
                    out.append(fake)
                    self.markTriangle(s, fake)
                    scratch.append(nv0)
                    testNv0 = nv0
                    self.strips[s].numDegenerates += 1
            out.append(nf)
            if all is not None:
                all.append(nf)
            self.markTriangle(s, nf)
            scratch.append(testNv1)
            nv0, nv1 = testNv0, testNv1
            nxt = self.findOtherFace(nv0, nv1, nf)

    def build(self, s):
        startFace, edge, toV1 = self.strips[s].start
        if startFace is None:
            return
        self.markTriangle(s, startFace)
        forward = [startFace]
        if edge is None:
            self.strips[s].faces = forward
            return
        e = self.edges[edge]
        v0, v1 = (e.v0, e.v1) if toV1 else (e.v1, e.v0)
        scratch = [v0, v1]
        v2 = _nextIndex(scratch, self.faces[startFace].v)
        scratch.append(v2)
        self.extend(s, startFace, scratch, v1, v2, forward)
        all = list(forward)
        backward = []
        self.extend(s, startFace, [v2, v1, v0], v1, v0, backward, all)
        self.strips[s].faces.extend(reversed(backward))
        self.strips[s].faces.extend(forward)

    def sharesEdge(self, s, f):
        v = self.faces[f].v
        for a, b in ((v[0], v[1]), (v[1], v[2]), (v[2], v[0])):
            e = self.findEdge(a, b)
            if e is not None and (self.isInStrip(s, self.edges[e].face0) or self.isInStrip(s, self.edges[e].face1)):
                return True
        return False

    def commitStrips(self, all, strips):
        for s in strips:
            self.strips[s].experimentId = -1
            all.append(s)
            for f in list(self.strips[s].faces):
                self.markTriangle(s, f)

    def findTraversal(self, s):
        startFace, edge, toV1 = self.strips[s].start
        if edge is None:
            return None
        e = self.edges[edge]
        v = e.v1 if toV1 else e.v0
        untouched = None
        it = self.heads[v] if 0 <= v < len(self.heads) else None
        while it is not None:
            ed = self.edges[it]
            f0, f1 = ed.face0, ed.face1
            if f0 is not None and not self.isInStrip(s, f0) and f1 is not None and not self.isMarked(s, f1):
                untouched = f1
                break
            if f1 is not None and not self.isInStrip(s, f1) and f0 is not None and not self.isMarked(s, f0):
                untouched = f0
                break
            it = ed.nextV0 if ed.v0 == v else ed.nextV1
        if it is None or untouched is None:
            return None
        if self.sharesEdge(s, untouched):
            toV1 = self.edges[it].v0 == v
        else:
            toV1 = self.edges[it].v1 == v
        return (untouched, it, toV1)

    def avgStripSize(self, strips):
        acc = 0
        for s in strips:
            acc += len(self.strips[s].faces) - self.strips[s].numDegenerates
        return F32(acc) / F32(len(strips))

    def findAllStrips(self, infos):
        all = []
        experimentId = stripId = 0
        done = False
        while not done:
            # phase 1: six experiments (one per edge direction) from up to NUM_SAMPLES faces
            experiments = []
            resetPoints = set()
            for _ in range(NUM_SAMPLES):
                face = self.findGoodResetPoint(infos)
                if face is None:
                    done = True
                    break
                if face in resetPoints:
                    continue
                resetPoints.add(face)
                v = self.faces[face].v
                for a, b, toV1 in ((v[0], v[1], True), (v[0], v[1], False), (v[1], v[2], True), (v[1], v[2], False),
                                   (v[2], v[0], True), (v[2], v[0], False)):
                    edge = self.findEdge(a, b)
                    s = self.addStrip((face, edge, toV1), stripId, experimentId)
                    stripId += 1
                    experimentId += 1
                    experiments.append([s])
            # phase 2: build each experiment's strips
            for exp in experiments:
                first = exp[0]
                self.build(first)
                eid = self.strips[first].experimentId
                it = first
                while True:
                    start = self.findTraversal(it)
                    if start is None:
                        break
                    it = self.addStrip(start, stripId, eid)
                    stripId += 1
                    self.build(it)
                    exp.append(it)
            # phase 3: the experiment with the longest average strips
            best, bestValue = 0, 0.0
            for i, exp in enumerate(experiments):
                value = F32(len(exp)) * F32(0.0) + self.avgStripSize(exp)
                if float(value) > bestValue:
                    bestValue = float(value)
                    best = i
            # phase 4: commit it
            if best < len(experiments):
                self.commitStrips(all, list(experiments[best]))
        return all

    def updateCacheFace(self, cache, f):
        for x in self.faces[f].v:
            if not cache.has(x):
                cache.add(x)

    def hitsFace(self, cache, f):
        return sum(1 for x in self.faces[f].v if cache.has(x))

    def hitsStrip(self, cache, s):
        faces = self.strips[s].faces
        return F32(sum(self.hitsFace(cache, f) for f in faces)) / F32(len(faces))

    def numNeighbors(self, f):
        v = self.faces[f].v
        return sum(1 for a, b in ((v[0], v[1]), (v[1], v[2]), (v[2], v[0])) if self.findOtherFace(a, b, f) is not None)

    def removeSmallStrips(self, strips):
        big, tempFaces = [], []
        for s in strips:
            if len(self.strips[s].faces) < self.minStripLength:
                tempFaces.extend(self.strips[s].faces)
            else:
                big.append(s)
        faceList = []
        if tempFaces:
            visited = [False] * len(tempFaces)
            cache = _Cache(self.cacheSize)
            while True:
                bestHits, best = -1, 0
                for i, f in enumerate(tempFaces):
                    if visited[i]:
                        continue
                    hits = self.hitsFace(cache, f)
                    if hits > bestHits:
                        bestHits, best = hits, i
                if bestHits == -1:
                    break
                visited[best] = True
                self.updateCacheFace(cache, tempFaces[best])
                faceList.append(tempFaces[best])
        return big, faceList

    def firstFace(self, s, pivot):
        """The strip's first face reordered so its unique vertex comes first and (with a third
        face) the vertex shared onward last; `pivot` handles a degenerate second face as
        CreateStrips does."""
        faces = self.strips[s].faces
        t = list(self.faces[faces[0]].v)
        if len(faces) > 1:
            unique = _uniqueVertexInB(self.faces[faces[1]].v, t)
            if unique == t[1]:
                t[0], t[1] = t[1], t[0]
            elif unique == t[2]:
                t[0], t[2] = t[2], t[0]
            if len(faces) > 2:
                if pivot and _degenerate(self.faces[faces[1]].v):
                    if t[1] == self.faces[faces[1]].v[1]:
                        t[1], t[2] = t[2], t[1]
                else:
                    s0, s1 = _sharedVertices(self.faces[faces[2]].v, t)
                    if s0 == t[1] and s1 == -1:
                        t[1], t[2] = t[2], t[1]
        return t

    def splitUpStripsAndOptimize(self, all):
        threshold = self.cacheSize
        temp = []
        for src in all:
            faces = list(self.strips[src].faces)

            def at(i):
                return faces[i] if 0 <= i < len(faces) else None

            actual = sum(1 for f in faces if not _degenerate(self.faces[f].v))
            if actual > threshold:
                numTimes = actual // threshold
                numLeftover = actual % threshold
                degenerateCount = 0
                j = 0
                while j < numTimes:
                    current = []
                    faceCtr = j * threshold + degenerateCount
                    firstTime = True
                    while faceCtr < threshold + j * threshold + degenerateCount:
                        f = at(faceCtr)
                        if f is None:
                            break
                        if _degenerate(self.faces[f].v):
                            degenerateCount += 1
                            # no degenerate needed at the start or the end of a piece
                            if ((faceCtr + 1 != threshold + j * threshold + degenerateCount)
                                    or (j == numTimes - 1 and 0 < numLeftover < 4)) and not firstTime:
                                current.append(f)
                            faceCtr += 1
                        else:
                            current.append(f)
                            faceCtr += 1
                            firstTime = False
                    if j == numTimes - 1 and 0 < numLeftover < 4:
                        # too small for its own strip: append to the last piece
                        ctr = 0
                        while ctr < numLeftover:
                            f = at(faceCtr)
                            if f is None:
                                break
                            if _degenerate(self.faces[f].v):
                                degenerateCount += 1
                            else:
                                ctr += 1
                            current.append(f)
                            faceCtr += 1
                        numLeftover = 0
                    s = self.addStrip(NO_START, 0, -1)
                    self.strips[s].faces = current
                    temp.append(s)
                    j += 1
                leftOff = j * threshold + degenerateCount
                if numLeftover != 0:
                    current = []
                    ctr = 0
                    firstTime = True
                    while ctr < numLeftover:
                        f = at(leftOff)
                        if f is None:
                            break
                        if not _degenerate(self.faces[f].v):
                            ctr += 1
                            firstTime = False
                            current.append(f)
                        elif not firstTime:
                            current.append(f)
                        leftOff += 1
                    s = self.addStrip(NO_START, 0, -1)
                    self.strips[s].faces = current
                    temp.append(s)
            else:
                s = self.addStrip(NO_START, 0, -1)
                self.strips[s].faces = faces
                temp.append(s)
        # pieces may come out empty only on input the original would crash on
        temp = [s for s in temp if self.strips[s].faces]

        temp2, faceList = self.removeSmallStrips(temp)
        out = []
        if not temp2:
            return out, faceList
        # order the pieces for the vertex cache, starting with the one with fewest neighbors
        cache = _Cache(self.cacheSize)
        first, minCost = 0, F32(10000.0)
        for i, s in enumerate(temp2):
            faces = self.strips[s].faces
            cost = F32(sum(self.numNeighbors(f) for f in faces)) / F32(len(faces))
            if cost < minCost:
                minCost, first = cost, i
        for f in self.strips[temp2[first]].faces:
            self.updateCacheFace(cache, f)
        out.append(temp2[first])
        self.strips[temp2[first]].visited = True
        wantsCW = len(self.strips[temp2[first]].faces) % 2 == 0
        while True:
            bestHits, best = F32(-1.0), 0
            for i, s in enumerate(temp2):
                if self.strips[s].visited:
                    continue
                hits = self.hitsStrip(cache, s)
                if hits > bestHits:
                    bestHits, best = hits, i
                elif hits >= bestHits:
                    # equal score: prefer the strip that keeps the winding polarity
                    t = self.firstFace(s, False)
                    if wantsCW == _isCW(self.faces[self.strips[s].faces[0]].v, t[0], t[1]):
                        best = i
            if bestHits == F32(-1.0):
                break
            s = temp2[best]
            self.strips[s].visited = True
            for f in self.strips[s].faces:
                self.updateCacheFace(cache, f)
            out.append(s)
            if len(self.strips[s].faces) % 2 != 0:
                wantsCW = not wantsCW
        return out, faceList

    def createStrips(self, strips, stitch, restart):
        """The strip indices of `strips`, stitched with degenerates or ended by `restart`."""
        out = []
        count = len(strips)
        for i, s in enumerate(strips):
            faces = self.strips[s].faces
            first = self.firstFace(s, True)
            face0 = self.faces[faces[0]].v
            if i == 0 or not stitch or restart is not None:
                if not _isCW(face0, first[0], first[1]):
                    out.append(first[0])
            else:
                # double tap the first index of the new strip
                out.append(first[0])
                if (len(out) % 2 == 0) != _isCW(face0, first[0], first[1]):
                    out.append(first[0])
            out.extend(first)
            last = list(first)
            for f in faces[1:]:
                fv = self.faces[f].v
                unique = _uniqueVertexInB(last, fv)
                if unique != -1:
                    out.append(unique)
                    last = [last[1], last[2], unique]
                else:
                    # a degenerate
                    out.append(fv[2])
                    last = list(fv)
            if stitch and restart is None:
                if i != count - 1:
                    out.append(last[2])
            elif restart is not None:
                out.append(restart)
            else:
                out.append(-1)
        return out


def triStrip(indices, restart=None):
    """One stitched strip for the triangle list `indices` (ints 0..0xFFFF; NvTriStrip with
    Noesis' settings); with `restart`, strips are separated by (and end with) that value
    instead of degenerate joins. None where Noesis reports "Error generating strip list." (no
    triangle survives, or the strip comes out empty)."""
    st = _Stripifier()
    infos = st.buildStripifyInfo(list(indices), max(indices) if indices else 0)
    if not infos:
        return None  # the original indexes an empty face list here
    all = st.findAllStrips(infos)
    strips, faces = st.splitUpStripsAndOptimize(all)
    if faces or not strips:
        return None  # a separate list group: not the single strip group createTriStrip accepts
    out = st.createStrips(strips, True, restart)
    if not out:
        return None
    return [i & 0xFFFF for i in out]
