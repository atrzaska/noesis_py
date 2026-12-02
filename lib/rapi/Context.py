"""RichPGeo, the geometry builder behind rapi.rpg* and rapi.imm*: an rpgeo context's state,
bound buffers and committed geometry.

Ported from openoesis (crates/openoesis-core/src/rpgeo.rs, geometry.rs and
crates/openoesis-python/src/rpgeo.rs), which follows noesis.dll's commit (18000c6d0, checked
by 18000f4a0), rpgDataToFloat (180003060), GenerateTriList (18000b370) and morph frames
(180008940). Everything is numpy, in 32-bit float in the engine's operation order.

Like the engine, binds keep a reference to the plugin's buffer and the data is decoded when
triangles are committed (with the endianness in effect then). Each rpgCommitTriangles or
immBegin/immEnd adds a Piece to the context's vertex pool: the vertices it uses (each index
value once, in first-use order, with the plot map; one per index without it), converted to
float, transformed, weighted and with the current morph set, and its triangles as a triangle
list. rpgConstructModel (rapi/rpgbuild.py) groups the pool's triangles into the model's meshes.
"""
import numpy as np

import noesis
from openoesis import rpgopts

F32 = np.float32

# RPGEODATA_*: little-endian numpy type and rpgDataToFloat's divisor (8- and 16-bit integers
# are normalized, the others converted as they are)
DATA_TYPES = {
    0: ("<f4", 1.0), 1: ("<i4", 1.0), 2: ("<u4", 1.0), 3: ("<i2", 32767.0), 4: ("<u2", 65535.0),
    5: ("<f2", 1.0), 6: ("<f8", 1.0), 7: ("<i1", 127.0), 8: ("<u1", 255.0),
}
UNSIGNED_SMALL = (noesis.RPGEODATA_USHORT, noesis.RPGEODATA_UBYTE)

OPT_BIGENDIAN = noesis.RPGOPT_BIGENDIAN
OPT_TRIWINDBACKWARD = noesis.RPGOPT_TRIWINDBACKWARD
OPT_TANMATROTATE = noesis.RPGOPT_TANMATROTATE
OPT_SWAPHANDEDNESS = noesis.RPGOPT_SWAPHANDEDNESS
OPT_MORPH_RELATIVEPOSITIONS = noesis.RPGOPT_MORPH_RELATIVEPOSITIONS
OPT_MORPH_RELATIVENORMALS = noesis.RPGOPT_MORPH_RELATIVENORMALS
OPT_SNAPTANGENTW = noesis.RPGOPT_SNAPTANGENTW
OPT_TANGENT0HACK = 0x400  # not in the noesis module; the engine reads it
OPT_GEOTWOSIDEDPRV = noesis.RPGOPT_GEOTWOSIDEDPRV
OPT_FIXTRIWINDINGS = noesis.RPGOPT_FIXTRIWINDINGS
OPT_NOINDEXLIMIT = noesis.RPGOPT_NOINDEXLIMIT

# bindable attributes; uv slots are ("uv", 0) UV1, ("uv", 1) UV2, ("uv", 2..) the UVX sets
POSITION, NORMAL, TANGENT, COLOR, BONEINDEX, BONEWEIGHT = "position", "normal", "tangent", "color", "boneIndex", \
    "boneWeight"


def uvAttr(slot):
    return ("uv", slot)


NO_CONTEXT = "Called rpg function with no rpg context!"


class Piece:
    """What one commit (or immBegin/immEnd block) added to the vertex pool: per-vertex arrays
    (None when the attribute was not bound) and its triangles as (t, 3) vertex indices."""

    def __init__(self, name, material, lightmap):
        self.name = name
        self.material = material
        self.lightmap = lightmap
        self.positions = np.zeros((0, 3), F32)
        self.normals = None  # (n, 3)
        self.tangents = None  # (n, 4)
        self.uvs = []  # per uv slot: (n, 3) or None
        self.colors = None  # (n, 4)
        self.boneIndices = None  # (n, k) int32, model bone indices (the bone map applied)
        self.boneWeights = None  # (n, k)
        self.triangles = np.zeros((0, 3), np.int64)
        self.morphs = []  # per morph frame: (positions (n, 3), normals (n, 3) or None)
        self.userStreams = []  # [name, data (bytes), element size, flags]
        # where each vertex sits in the context's pool when that is not simply after the
        # previous pieces' vertices (rpgOptimize and the AndSort construction regroup triangles
        # but keep the engine's pool order)
        self.poolIndex = None

    @property
    def vertexCount(self):
        return len(self.positions)

    @property
    def weightsPerVertex(self):
        return self.boneIndices.shape[1] if self.boneIndices is not None else 0

    def uv(self, slot):
        return self.uvs[slot] if slot < len(self.uvs) else None

    def copy(self):
        out = Piece(self.name, self.material, self.lightmap)
        for key, value in self.__dict__.items():
            if isinstance(value, np.ndarray):
                value = value.copy()
            elif key == "uvs":
                value = [u.copy() if u is not None else None for u in value]
            elif key == "morphs":
                value = [(p.copy(), n.copy() if n is not None else None) for p, n in value]
            elif key == "userStreams":
                value = [list(s) for s in value]
            out.__dict__[key] = value
        return out


def acquireBytes(data):
    """A plugin buffer as bytes: NoesisPython's buffer protocol access ("Failed to acquire
    buffer bytes" for non-buffers and empty ones)."""
    try:
        raw = memoryview(data).cast("B")
    except (TypeError, ValueError):
        try:
            raw = memoryview(bytes(memoryview(data))).cast("B")
        except (TypeError, ValueError):
            raise RuntimeError("Failed to acquire buffer bytes")
    if not len(raw):
        raise RuntimeError("Failed to acquire buffer bytes")
    return raw


def dtypeOf(type, bigEndian):
    dt = np.dtype(DATA_TYPES[type][0])
    return dt.newbyteorder(">") if bigEndian else dt


def stridedView(raw, dtype, stride, offset, components, needed):
    """(vertices, components) view of interleaved data; padded with zeros (a copy) when vertex
    `needed - 1` would reach past the end (the engine reads past the buffer there)."""
    size = dtype.itemsize
    elem = size * components
    total = offset + (needed - 1) * stride + elem if needed else 0
    if total > len(raw):
        raw = memoryview(bytes(raw) + bytes(total - len(raw))).cast("B")
    count = (len(raw) - offset - elem) // stride + 1 if len(raw) >= offset + elem else 0
    return np.ndarray((count, components), dtype=dtype, buffer=raw, offset=offset, strides=(stride, size))


def toFloat(values, type):
    """rpgDataToFloat: 8- and 16-bit integers divided by 127/255/32767/65535, the rest as they
    are, to 32-bit float."""
    scale = DATA_TYPES[type][1]
    if scale == 1.0:
        return values.astype(F32)
    return (values.astype(np.float64) / scale).astype(F32)


def normalize(v):
    """Math_VecNorm on the first three columns, rows of zero length kept (float32)."""
    v = np.asarray(v, F32)
    x, y, z = v[:, 0], v[:, 1], v[:, 2]
    length = np.sqrt(x * x + y * y + z * z)
    nz = length != 0
    inv = F32(1.0) / np.where(nz, length, F32(1.0))
    out = v.copy()
    out[:, 0] = np.where(nz, x * inv, x)
    out[:, 1] = np.where(nz, y * inv, y)
    out[:, 2] = np.where(nz, z * inv, z)
    return out


def direction(v, type):
    """Normals and tangents as the engine converts them: unsigned 8/16-bit values biased from
    0..1 to -1..1, and the xyz of any non-float type renormalized."""
    if type in UNSIGNED_SMALL:
        v = v * F32(2.0) - F32(1.0)
    if type != noesis.RPGEODATA_FLOAT:
        v = normalize(v)
    return v


def widen(v, width, fill=0.0, last=None):
    """Rows padded/cut to `width` columns; missing ones `fill` (the 4th `last` if given)."""
    if v.shape[1] == width:
        return v
    out = np.full((len(v), width), F32(fill), F32)
    if last is not None and width == 4:
        out[:, 3] = F32(last)
    k = min(width, v.shape[1])
    out[:, :k] = v[:, :k]
    return out


def transformRows(m, v, translate):
    """Math_TransformPointByMatrix / TransformNormalByMatrix: out[i] = row i . v + origin i
    (normals: + 0, as openoesis' rpgeo.rs transform, which turns a -0 sum into +0), in the
    engine's operation order (float32)."""
    out = np.empty((len(v), 3), F32)
    for i in range(3):
        r = m[i]
        c = r[1] * v[:, 1] + r[0] * v[:, 0] + r[2] * v[:, 2]
        out[:, i] = c + (m[3][i] if translate else F32(0.0))
    return out


def vertexWeights(idx, type, weights, boneMap):
    """A vertex's bone indices and weights as the engine's commit makes them: k (the bone index
    count) per vertex. Negative indices and 0xff in a ubyte buffer become 0; with a bone map,
    indices are mapped through it (past its end: 0). Weights beyond k are dropped; with no
    weight buffer the first weight is 1; with exactly k - 1 weights the last one is 1 - sum (at
    least 0). The weights are then normalized to sum to 1 (a sum of 0 or less gives 1, 0, ...)."""
    n, k = idx.shape
    idx = idx.astype(np.int64)
    zero = idx < 0
    if type == noesis.RPGEODATA_UBYTE:
        zero |= idx == 0xFF
    if boneMap is not None:
        lut = np.asarray(boneMap, np.int64)
        inside = (idx >= 0) & (idx < len(lut))
        mapped = np.where(inside, lut[np.clip(idx, 0, len(lut) - 1)], 0)
    else:
        mapped = idx
    outIdx = np.where(zero, 0, mapped).astype(np.int32)
    w = np.zeros((n, k), F32)
    wc = 0
    if weights is not None:
        wc = weights.shape[1]
        c = min(wc, k)
        w[:, :c] = weights[:, :c]
    if wc == k - 1:
        total = np.zeros(n, F32)
        for j in range(wc):
            total = total + w[:, j]
        w[:, k - 1] = np.maximum(F32(1.0) - total, F32(0.0))
    total = np.zeros(n, F32)
    for j in range(k):
        total = total + w[:, j]
    redo = total != F32(1.0)
    if redo.any():
        nonPositive = redo & (total <= 0)
        scaled = redo & ~nonPositive
        with np.errstate(divide="ignore", invalid="ignore"):
            scale = F32(1.0) / total
        w[scaled] = w[scaled] * scale[scaled][:, None]
        w[nonPositive] = 0
        w[nonPositive, 0] = 1
    return outIdx, w


class rpgContext:
    """An rpgeo context (rapi.rpgCreateContext; NoesisPython's type is named rpgContext)."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.pieces = []
        self.binds = {}  # attribute -> (buffer object, type, stride, offset, components)
        self.morphFeeds = [None, None]  # rpgFeedMorphTarget* positions, normals
        self.userBinds = []  # rpgBindUserDataBuffer: (name, buffer, element size, stride, offset)
        self.name = None
        self.material = None
        self.lightmap = None
        self.boneMap = None
        self.transform = None  # (4, 3) float32 rows: axes, origin
        self.posScaleBias = None  # (scale (3,), bias (3,))
        self.uvScaleBias = [None] * 10  # per uv slot (0 UV1, 1 UV2, 2..9 UVX): (scale (2,), bias (2,))
        # -rpgswaphand / -rpgsanweight are set on every reset (noesis.dll 180007a70)
        self.options = rpgopts.forcedOptions()
        self.stripEnder = -1  # -1: 0xFFFF for ushort indices
        self.imm = None  # immediate-mode state (rapi/rpgimm.py)
        # Every committed morph frame; [morphBase, morphCount) is the current set, which every
        # following commit gives its vertices until it is invalidated.
        self.morphFrames = []  # (positions, normals or None, (relative positions, relative normals))
        self.morphBase = 0
        self.morphCount = 0
        # the engine's string tables: rpgSetMaterial and rpgSetLightmap register into one,
        # rpgSetName into another; case-insensitive, the first spelling stays. Their order is
        # the model's material order and rpgOptimize's sort order.
        self.materialTable = []
        self.nameTable = []

    # --- state ---

    @staticmethod
    def register(table, name):
        for t in table:
            if t.lower() == name.lower():
                return t
        table.append(name)
        return name

    @staticmethod
    def tableIndex(table, name):
        try:
            return table.index(name)
        except ValueError:
            return -1

    def setMaterial(self, name):
        self.material = self.register(self.materialTable, name)

    def setLightmap(self, name):
        self.lightmap = self.register(self.materialTable, name)

    def setName(self, name):
        self.name = self.register(self.nameTable, name)

    def clearMaterials(self):
        self.materialTable = []
        self.material = self.lightmap = None

    def clearNames(self):
        self.nameTable = []
        self.name = None

    def setOption(self, option, on):
        if on:
            self.options |= option
        else:
            self.options &= ~option

    @property
    def bigEndian(self):
        return bool(self.options & OPT_BIGENDIAN)

    def backwardWinding(self):
        """The effective winding: RPGOPT_SWAPHANDEDNESS inverts RPGOPT_TRIWINDBACKWARD."""
        return bool(self.options & OPT_TRIWINDBACKWARD) != bool(self.options & OPT_SWAPHANDEDNESS)

    def vertexCount(self):
        return sum(p.vertexCount for p in self.pieces)

    def triangleCount(self):
        return sum(len(p.triangles) for p in self.pieces)

    def newPiece(self):
        return Piece(self.name if self.name is not None else "default",
                     self.material if self.material is not None else "default",
                     self.lightmap if self.lightmap is not None else "")

    # --- rpgCommitTriangles ---

    def decodeIndices(self, data, type, count):
        """count indices of `type` (read as the engine does: value -> int64 -> uint32)."""
        raw = np.frombuffer(acquireBytes(data), dtype=dtypeOf(type, self.bigEndian), count=count)
        if raw.dtype.kind == "f":
            with np.errstate(invalid="ignore"):
                raw = np.trunc(raw.astype(np.float64))
                raw = np.where(np.isfinite(raw), raw, 0)
        return (raw.astype(np.int64) & 0xFFFFFFFF).astype(np.uint32)

    def stripEnds(self, indices, type):
        """The engine's strip-end test: negative (as a 32-bit int) indices always end a strip;
        with the default ender (-1) so do ushort indices >= 0xFFFF; otherwise only the ender."""
        signed = indices.view(np.int32)
        ends = signed < 0
        if self.stripEnder < 0:
            if type == noesis.RPGEODATA_USHORT:
                ends |= signed >= 0xFFFF
        else:
            ends |= signed == self.stripEnder
        return ends

    def checkBounds(self, maxIndex, binds, userBinds):
        """The engine's bounds checks before a commit (noesis.dll 18000f4a0): each bound
        buffer's bytes from its offset must hold stride * maxIndex plus one element (3 values
        for positions and normals, 4 for tangents, 2 for every uv set, the bound count for
        colors and bone indices/weights). Colors with more than 4 channels fail too."""
        order = {POSITION: 0, NORMAL: 1, TANGENT: 2, COLOR: 5, BONEINDEX: 6, BONEWEIGHT: 7}

        def rank(attr):
            if isinstance(attr, tuple):
                return 3 if attr[1] == 0 else 4
            return order[attr]

        for attr in sorted(binds, key=rank):
            raw, type, stride, offset, comps = binds[attr]
            size = max(len(raw) - offset, 0)
            if isinstance(attr, tuple):
                components, name = 2, "UV1" if attr[1] == 0 else "UV2"
            else:
                components, name = {POSITION: (3, "Position"), NORMAL: (3, "Normal"), TANGENT: (4, "Tangent"),
                                    COLOR: (comps, "Color"), BONEINDEX: (comps, "Bone index"),
                                    BONEWEIGHT: (comps, "Bone weight")}[attr]
            if size > 0 and size < np.dtype(DATA_TYPES[type][0]).itemsize * components + stride * maxIndex:
                raise RuntimeError("%s buffer would have been read out of bounds by provided indices." % name)
            if attr == COLOR and components > 4:
                raise RuntimeError("%s buffer would have been read out of bounds by provided indices." % name)
        for name, raw, elem, stride, offset in userBinds:
            size = max(len(raw) - offset, 0)
            if size < 1 or elem < 1 or size < stride * maxIndex + elem:
                raise RuntimeError("User stream buffer would have been read out of bounds by provided indices.")

    def commit(self, data, type, count, prim, usePlotMap):
        """rpgCommitTriangles after NoesisPython's argument checks: the engine's checked commit
        (strip enders dropped from every primitive type, the index count checked for the type,
        then the bound buffers' bounds) and its commit. `data` None: indices 0..count-1."""
        if count <= 0:
            return
        if data is None:
            raw = np.arange(count, dtype=np.uint32)
            type = noesis.RPGEODATA_INT  # generated indices are ints
        else:
            raw = self.decodeIndices(data, type, count)
        ends = self.stripEnds(raw, type)
        if ends.any():
            at = np.arange(len(raw))
            lastEnd = np.maximum.accumulate(np.where(ends, at, -1))
            keep = ~ends
            entries = raw[keep].astype(np.int64)
            stripPos = (at - lastEnd - 1)[keep]
        else:
            entries = raw.astype(np.int64)
            stripPos = None
        n = len(entries)
        if prim == noesis.RPGEO_TRIANGLE:
            invalid = n < 3 or n % 3 != 0
        elif prim in (noesis.RPGEO_TRIANGLE_STRIP, noesis.RPGEO_TRIANGLE_FAN, noesis.RPGEO_TRIANGLE_STRIP_FLIPPED,
                      noesis.RPGEO_POLYGON):
            invalid = n < 3
        elif prim in (noesis.RPGEO_QUAD, noesis.RPGEO_QUAD_ABC_BCD, noesis.RPGEO_QUAD_ABC_ACD, noesis.RPGEO_QUAD_ABC_DCA):
            invalid = n < 4 or n % 4 != 0
        elif prim == noesis.RPGEO_QUAD_STRIP:
            invalid = n < 4
        else:
            invalid = False
        if invalid:
            raise RuntimeError("Index buffer was not valid for drawing.")
        maxIndex = int(entries.max()) if n else 0
        binds = dict((attr, (acquireBytes(b[0]),) + b[1:]) for attr, b in self.binds.items())
        userBinds = [(name, acquireBytes(buf), elem, stride, offset) for name, buf, elem, stride, offset in self.userBinds]
        self.checkBounds(maxIndex, binds, userBinds)
        if POSITION not in binds:
            return  # the engine only warns
        if usePlotMap:
            uniq, first, inverse = np.unique(entries, return_index=True, return_inverse=True)
            order = np.argsort(first, kind="stable")
            rank = np.empty(len(order), np.int64)
            rank[order] = np.arange(len(order))
            sources, local = uniq[order], rank[inverse.reshape(-1)]
        else:
            sources, local = entries, np.arange(n, dtype=np.int64)
        piece = self.newPiece()
        self.decodeAttributes(piece, binds, sources)
        self.applyTransforms(piece)
        self.attachMorphs(piece, sources)
        # the pool keeps the source winding; rpgConstructModel reverses the triangles when the
        # winding is backward at that point (the engine's mesh builder does)
        if stripPos is None:
            stripPos = np.arange(n, dtype=np.int64)
        piece.triangles = generateTriList(prim, local, stripPos)
        piece.userStreams = self.gatherUserData(userBinds, sources)
        self.pieces.append(piece)

    def decodeAttributes(self, piece, binds, sources):
        """Every bound attribute of the source vertices as the engine's commit converts it."""
        big = self.bigEndian
        needed = int(sources.max()) + 1 if len(sources) else 0
        weights = boneIdx = None
        for attr, (raw, type, stride, offset, comps) in binds.items():
            if attr in (POSITION, NORMAL):
                comps = 3
            elif attr == TANGENT:
                comps = 4
            elif isinstance(attr, tuple) and comps < 1:
                comps = 2
            values = stridedView(raw, dtypeOf(type, big), stride, offset, comps, needed)[sources]
            if attr == BONEINDEX:
                if values.dtype.kind == "f":
                    values = np.trunc(np.nan_to_num(values.astype(np.float64)))
                boneIdx = (values.astype(np.int64).astype(np.int32), type)
                continue
            v = toFloat(values, type)
            if attr == POSITION:
                piece.positions = v
            elif attr == NORMAL:
                piece.normals = direction(v, type)
            elif attr == TANGENT:
                piece.tangents = direction(v, type)
            elif attr == COLOR:
                piece.colors = widen(v, 4, 0.0, 1.0)
            elif attr == BONEWEIGHT:
                weights = v
            else:
                slot = attr[1]
                while len(piece.uvs) <= slot:
                    piece.uvs.append(None)
                piece.uvs[slot] = widen(v, 3)
        if boneIdx is not None:
            piece.boneIndices, piece.boneWeights = vertexWeights(boneIdx[0], boneIdx[1], weights, self.boneMap)

    def gatherUserData(self, userBinds, sources):
        streams = []
        needed = int(sources.max()) + 1 if len(sources) else 0
        for name, raw, elem, stride, offset in userBinds:
            if stride == 0:
                data = bytes(raw[offset:offset + elem])
                if len(data) == elem:
                    streams.append([name, data, elem, noesis.RPGVUFLAG_PERINSTANCE])
            else:
                rows = stridedView(raw, np.dtype(np.uint8), stride, offset, elem, needed)[sources]
                streams.append([name, rows.tobytes(), elem, 0])
        return streams

    def applyTransforms(self, piece):
        """The engine's per-vertex transforms at commit (noesis.dll 180002470, then the
        rpgSetTransform matrix): position scale/bias, uv scale/bias per uv set (x and y), then
        positions transformed as Math_TransformPointByMatrix does and normals as by the 3x3
        part, renormalized. Tangents are not transformed."""
        if self.posScaleBias is not None:
            scale, bias = self.posScaleBias
            piece.positions = scale * piece.positions + bias
        for slot, uv in enumerate(piece.uvs):
            sb = self.uvScaleBias[slot] if slot < len(self.uvScaleBias) else None
            if uv is None or sb is None:
                continue
            scale, bias = sb
            uv = uv.copy()
            uv[:, :2] = scale * uv[:, :2] + bias
            piece.uvs[slot] = uv
        if self.transform is not None:
            piece.positions = transformRows(self.transform, piece.positions, True)
            if piece.normals is not None:
                piece.normals = normalize(transformRows(self.transform, piece.normals, False))

    # --- morphs ---

    def commitMorphFrame(self, count):
        """rpgCommitMorphFrame (noesis.dll 180008940): a frame of `count` vertices from the fed
        buffers (positions zero when none were fed; normals of unsigned types biased to -1..1).
        A frame reaching past a fed buffer is dropped (the engine warns). The position
        scale/bias and the transform in effect now apply to it (normals renormalized after the
        transform), and it records whether it is relative."""
        n = max(count, 0)
        big = self.bigEndian

        def decode(feed, normal):
            if feed is None:
                return None
            data, type, stride, offset = feed
            raw = acquireBytes(data)
            dtype = dtypeOf(type, big)
            if n and offset + (n - 1) * stride + 3 * dtype.itemsize > len(raw):
                raise ValueError
            v = toFloat(stridedView(raw, dtype, stride, offset, 3, n)[:n], type)
            if normal and type in UNSIGNED_SMALL:
                v = v * F32(2.0) - F32(1.0)
            return v

        try:
            positions = decode(self.morphFeeds[0], False)
            normals = decode(self.morphFeeds[1], True)
        except ValueError:
            return
        if positions is None:
            positions = np.zeros((n, 3), F32)
        if self.posScaleBias is not None:
            scale, bias = self.posScaleBias
            positions = scale * positions + bias
        if self.transform is not None:
            positions = transformRows(self.transform, positions, True)
            if normals is not None:
                normals = normalize(transformRows(self.transform, normals, False))
        relative = (bool(self.options & OPT_MORPH_RELATIVEPOSITIONS), bool(self.options & OPT_MORPH_RELATIVENORMALS))
        self.morphFrames.append((positions, normals, relative))

    def commitMorphFrameSet(self):
        self.morphBase = self.morphCount
        self.morphCount = len(self.morphFrames)

    def setMorphBase(self, base):
        """-1 invalidates the set; other values outside the committed sets are ignored (the
        engine warns)."""
        if base == -1 or 0 <= base < self.morphCount:
            self.morphBase = base

    def clearMorphs(self):
        self.morphFrames = []
        self.morphBase = -1
        self.morphCount = 0

    def attachMorphs(self, piece, sources):
        if self.morphBase < 0 or self.morphBase >= self.morphCount:
            return
        self.attachMorphSet(piece, self.morphBase, self.morphCount, sources)

    def attachMorphSet(self, piece, base, end, sources):
        """The piece gets the frames' values at each vertex's source vertex (zeros past a
        frame's end, or for a negative source); relative frames are made absolute."""
        for positions, normals, relative in self.morphFrames[base:end]:
            def gather(v):
                inside = (sources >= 0) & (sources < len(v))
                out = np.zeros((len(sources), 3), F32)
                out[inside] = v[sources[inside]]
                return out

            p = gather(positions)
            nrm = gather(normals) if normals is not None else None
            if relative[0]:
                p = p + piece.positions
            if relative[1] and nrm is not None and piece.normals is not None:
                nrm = nrm + piece.normals
            piece.morphs.append((p, nrm))


Context = rpgContext


def generateTriList(prim, idx, stripPos=None):
    """The engine's triangle list generation (noesis.dll 18000b370, "GenerateTriList") for one
    commit or immBegin/immEnd block, as (t, 3) indices. `stripPos` holds each index's position
    in its strip (rpgCommitTriangles; strip enders already removed), None for immediate mode,
    where the whole block is one strip.

    - triangles: nothing unless the count is a multiple of 3; degenerate triangles are kept.
    - strips: (a, b, c) to start each strip (reversed, (c, b, a), for the flipped strip), then
      alternately (i, i-1, i-2) and (i-2, i-1, i); degenerate triangles are skipped. A new strip
      in a commit restarts the alternation, so only the first triangle of a flipped strip is
      flipped there; in immediate mode the flipped strip starts on the other parity.
    - quad strips: like strips, but the start consumes 4 indices for one triangle (a, b, c).
    - fans: (0, i-1, i), skipping degenerates. Polygons: (0, 1, 2), then (i, 0, i-1).
    - quads: (a, b, c) and then (d, c, b) for RPGEO_QUAD ("ABC_DCB"), (b, c, d), (a, c, d) and
      (d, c, a) for the ABC_BCD, ABC_ACD and ABC_DCA variants.
    Points, RPGEO_NONE and unknown types give no triangles."""
    idx = np.asarray(idx, np.int64)
    n = len(idx)
    empty = np.zeros((0, 3), np.int64)
    if prim == noesis.RPGEO_TRIANGLE:
        return idx.reshape(-1, 3).copy() if n % 3 == 0 else empty
    if prim in (noesis.RPGEO_TRIANGLE_STRIP, noesis.RPGEO_TRIANGLE_STRIP_FLIPPED, noesis.RPGEO_QUAD_STRIP):
        return _strips(prim, idx, stripPos)
    if prim == noesis.RPGEO_TRIANGLE_FAN:
        if n < 3:
            return empty
        rest = np.arange(3, n)
        tris = np.vstack([idx[:3].reshape(1, 3),
                          np.stack([np.full(len(rest), idx[0]), idx[rest - 1], idx[rest]], axis=1)])
        return _dropDegenerate(tris)
    if prim == noesis.RPGEO_POLYGON:
        if n < 3:
            return empty
        rest = np.arange(3, n)
        return np.vstack([idx[:3].reshape(1, 3), np.stack([idx[rest], np.full(len(rest), idx[0]), idx[rest - 1]], axis=1)])
    if prim in (noesis.RPGEO_QUAD, noesis.RPGEO_QUAD_ABC_BCD, noesis.RPGEO_QUAD_ABC_ACD, noesis.RPGEO_QUAD_ABC_DCA):
        q = idx[:n - n % 4].reshape(-1, 4)
        second = {noesis.RPGEO_QUAD: (3, 2, 1), noesis.RPGEO_QUAD_ABC_BCD: (1, 2, 3),
                  noesis.RPGEO_QUAD_ABC_ACD: (0, 2, 3), noesis.RPGEO_QUAD_ABC_DCA: (3, 2, 0)}[prim]
        return np.stack([q[:, :3], q[:, list(second)]], axis=1).reshape(-1, 3)
    return empty


def _dropDegenerate(tris):
    keep = (tris[:, 0] != tris[:, 1]) & (tris[:, 0] != tris[:, 2]) & (tris[:, 1] != tris[:, 2])
    return tris[keep]


def _strips(prim, idx, stripPos):
    n = len(idx)
    quad = prim == noesis.RPGEO_QUAD_STRIP
    flipped = prim == noesis.RPGEO_TRIANGLE_STRIP_FLIPPED
    startBelow = 4 if quad else 3
    imm = stripPos is None
    if imm:
        starts = np.array([0], np.int64)
        lengths = np.array([n], np.int64)
    else:
        starts = np.nonzero(stripPos == 0)[0]
        lengths = np.diff(np.append(starts, n))
    # the generator walks the index list; a strip shorter than its start (other than the
    # last) makes it start the next one mid-way: walked as the engine does
    if len(lengths) > 1 and (lengths[:-1] < startBelow).any():
        return _stripsWalk(prim, idx, stripPos)
    if not imm and len(starts) and starts[0] != 0:
        return _stripsWalk(prim, idx, stripPos)
    keys, rows = [], []
    for s, length in zip(starts.tolist(), lengths.tolist()):
        if length < 3:
            continue
        first = idx[s:s + 3]
        rows.append((first[::-1] if flipped else first).reshape(1, 3))
        keys.append(np.array([s], np.int64))
        if length > startBelow:
            j = np.arange(startBelow, length)
            a, b, c = idx[s + j - 2], idx[s + j - 1], idx[s + j]
            # parity: false at each commit strip start, the flipped strip starts true in
            # immediate mode; false gives (c, b, a)
            odd = (j - startBelow) % 2 == 1
            if imm and flipped:
                odd = ~odd
            rows.append(np.where(odd[:, None], np.stack([a, b, c], 1), np.stack([c, b, a], 1)))
            keys.append(s + j)
    if not rows:
        return np.zeros((0, 3), np.int64)
    tris = np.vstack(rows)
    order = np.argsort(np.concatenate(keys), kind="stable")
    return _dropDegenerate(tris[order])


def _stripsWalk(prim, idx, stripPos):
    """GenerateTriList's strip loop, one index at a time."""
    idx = idx.tolist()
    n = len(idx)
    quad = prim == noesis.RPGEO_QUAD_STRIP
    flipped = prim == noesis.RPGEO_TRIANGLE_STRIP_FLIPPED
    startBelow = 4 if quad else 3
    pos = stripPos.tolist() if stripPos is not None else None
    tris = []

    def push(a, b, c):
        if a != b and a != c and b != c:
            tris.append((a, b, c))

    parity = flipped
    counter = i = 0
    while i < n:
        if pos is not None:
            if pos[i] == 0:
                parity = False
                start = True
            else:
                start = pos[i] < startBelow
        else:
            start = counter < startBelow
        if start:
            if n < i + 3:
                break
            a, b, c = idx[i], idx[i + 1], idx[i + 2]
            if flipped:
                push(c, b, a)
            else:
                push(a, b, c)
            skip = 3 if quad else 2
            i += skip
            counter += skip
        else:
            a, b, c = idx[i - 2], idx[i - 1], idx[i]
            if parity:
                push(a, b, c)
            else:
                push(c, b, a)
            parity = not parity
        i += 1
        counter += 1
    return np.array(tris, np.int64).reshape(-1, 3)


def triangulate(indices, shape):
    """Index list -> (n, 3) triangles (for the viewer): rpgConstructModel meshes and
    plugin-built NoeMeshes hold triangle lists."""
    idx = np.asarray(indices if indices is not None else [], np.int64).reshape(-1)
    if shape not in (None, noesis.RPGEO_TRIANGLE):
        return generateTriList(shape, idx, None).astype(np.uint32)
    return idx[:len(idx) - len(idx) % 3].reshape(-1, 3).astype(np.uint32)


def meshArray(mesh, name):
    """A mesh attribute as a numpy array (None when empty), without building the Python lists
    of an rpgConstructModel mesh. Names as the viewer reads them: positions, normals, uvs,
    lmUVs, colors, indices, weights (n, k), boneIndexBuffer (n, k model bone indices)."""
    from rapi import rpgbuild
    return rpgbuild.meshArray(mesh, name)
