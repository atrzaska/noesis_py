"""rapi.imm*: immediate-mode geometry (immBegin, attribute feeds, immVertex*, immEnd). (The module
is not named imm*: rapi would then list it among the imm* functions.)

Ported from openoesis (crates/openoesis-python/src/imm.rs, openoesis-core rpgeo.rs), which
follows NoesisPython.dll (argument formats and messages: the list reader 18006f580, the typed
reader 180070330) and noesis.dll (rpgBegin/rpgEnd, rpgVertex*, GenerateTriList 18000b370):

- The attribute state belongs to the context: a fed value stays for every following vertex,
  across immBegin/immEnd blocks, until changed or unset (fed None). Feeds work outside
  immBegin/immEnd too; vertices fed outside a block are dropped.
- immVertex* ("must be called last") emits a vertex with the current attributes.
- immEnd turns the block into triangles as the engine does (the whole block is one strip) and
  adds them to the vertex pool like rpgCommitTriangles (rapi/Context.py): the context's name,
  material, lightmap, bone map, scale/bias and transform, tangents, every uv slot, user data
  (immUserData) and morph frames (immVertMorphIndex).
- Plain feeds take a list or tuple; typed feeds read a buffer at an optional byte offset,
  8/16-bit integers normalized (rpgDataToFloat), normals and tangents of unsigned types biased
  to -1..1 and always renormalized.
"""
import numpy as np

import noesis

BAD_DATA = "The data provided cannot be interpreted as a bytearray or is too small for the requested data."

# RPGEODATA_*: numpy type and rpgDataToFloat's divisor (8- and 16-bit integers are normalized)
DATA_TYPES = {
    0: ("<f4", 1.0), 1: ("<i4", 1.0), 2: ("<u4", 1.0), 3: ("<i2", 32767.0), 4: ("<u2", 65535.0),
    5: ("<f2", 1.0), 6: ("<f8", 1.0), 7: ("<i1", 127.0), 8: ("<u1", 255.0),
}
UNSIGNED_SMALL = (4, 8)  # RPGEODATA_USHORT, RPGEODATA_UBYTE

POSITION, NORMAL, TANGENT, COLOR, UV, BONEINDEX, BONEWEIGHT = range(7)


class ImmState:
    """The context's immediate-mode attribute state and the block in progress."""

    def __init__(self):
        self.normal = None
        self.tangent = None
        self.color = None
        self.uvs = []  # per uv slot: (u, v, w) or None
        self.boneIndices = []
        self.boneWeights = []
        self.user = []  # immUserData: (name, bytes)
        self.morph = None  # immVertMorphIndex: (morph vertex, set start, set end)
        self.prim = None  # the block's primitive type while immBegin..immEnd is open
        self.vertices = []

    def snapshot(self, position):
        return (position, self.normal, self.tangent, self.color, tuple(self.uvs), tuple(self.boneIndices),
                tuple(self.boneWeights), tuple(self.user), self.morph)


def _state(context):
    if context.imm is None:
        context.imm = ImmState()
    return context.imm


def _floats(values, n):
    """NoesisPython's list reader: a list or tuple (not any sequence) holding at least `n`
    numbers; n None takes them all."""
    if isinstance(values, tuple):
        kind = "tuple"
    elif isinstance(values, list):
        kind = "list"
    else:
        raise RuntimeError("Invalid list type")
    if n is None:
        n = len(values)
    if len(values) < n:
        raise RuntimeError("Not enough items in %s" % kind)
    out = []
    for v in values[:n]:
        try:
            if isinstance(v, (str, bytes, bytearray)):
                raise TypeError
            out.append(float(np.float32(float(v))))
        except (TypeError, ValueError):
            raise RuntimeError("Unparsable entry in %s" % kind)
    return out


def _normalize(v):
    """Math_VecNorm in 32-bit float: scaled by 1 / length unless the length is 0."""
    x, y, z = (np.float32(c) for c in v[:3])
    length = np.sqrt(x * x + y * y + z * z)
    if length != 0:
        inv = np.float32(1.0) / length
        x, y, z = x * inv, y * inv, z * inv
    return [float(x), float(y), float(z)] + list(v[3:])


def _decode(data, type, count, offset, attr):
    """`count` values of `type` at `offset` of a buffer, converted like the engine; None
    when data is None (the attribute is unset)."""
    if isinstance(type, bool) or type not in DATA_TYPES:
        raise RuntimeError("Invalid data type.")
    if count < 1:
        raise RuntimeError("Invalid element count.")
    if data is None:
        return None
    try:
        raw = memoryview(data).cast("B")
    except TypeError:
        raise RuntimeError(BAD_DATA)
    dtype, scale = DATA_TYPES[type]
    size = np.dtype(dtype).itemsize
    if not len(raw) or offset < 0 or offset + count * size > len(raw):
        raise RuntimeError(BAD_DATA)
    values = np.frombuffer(raw, dtype=dtype, count=count, offset=offset)
    if attr == BONEINDEX:
        return [int(v) for v in values.astype(np.int64)]
    out = (values.astype(np.float64) / scale).astype(np.float32)
    if attr in (NORMAL, TANGENT) and count >= 3:
        if type in UNSIGNED_SMALL:
            out = out * np.float32(2) - np.float32(1)
        out = out.tolist()
        if type != noesis.RPGEODATA_FLOAT:
            out = _normalize(out)
        return _normalize(out)
    return out.tolist()


def _pad(values, width, defaults):
    return tuple(values[i] if i < len(values) else defaults[i] for i in range(width))


def feed(context, attr, values, slot=0):
    """Set (a list) or unset (None) an attribute; a position emits a vertex."""
    s = _state(context)
    if attr == POSITION:
        if values is not None and s.prim is not None:
            s.vertices.append(s.snapshot(_pad(values, 3, (0.0, 0.0, 0.0))))
        return
    if attr == NORMAL:
        s.normal = None if values is None else _pad(values, 3, (0.0, 0.0, 0.0))
    elif attr == TANGENT:
        s.tangent = None if values is None else _pad(values, 4, (0.0, 0.0, 0.0, 1.0))
    elif attr == COLOR:
        s.color = None if values is None else _pad(values, 4, (0.0, 0.0, 0.0, 1.0))
    elif attr == UV:
        if values is None:
            if slot < len(s.uvs):
                s.uvs[slot] = None
            return
        while len(s.uvs) <= slot:
            s.uvs.append(None)
        s.uvs[slot] = _pad(values, 3, (0.0, 0.0, 0.0))
    elif attr == BONEINDEX:
        s.boneIndices = [] if values is None else [int(v) for v in values]
    elif attr == BONEWEIGHT:
        s.boneWeights = [] if values is None else list(values)


def feedList(context, attr, values, n, slot=0):
    feed(context, attr, None if values is None else _floats(values, n), slot)


def feedData(context, attr, data, type, count, offset, slot=0):
    feed(context, attr, _decode(data, type, count, offset, attr), slot)


def begin(context, prim):
    """immBegin; a second immBegin before immEnd is ignored (the engine warns)."""
    s = _state(context)
    if s.prim is None:
        s.prim = prim
        s.vertices = []


def userData(context, name, data):
    """immUserData: named per-vertex bytes for the following vertices (None unsets them)."""
    from rapi.Context import acquireBytes

    raw = None if data is None else bytes(acquireBytes(data))
    s = _state(context)
    s.user = [(n, d) for n, d in s.user if n != name]
    if raw is not None:
        s.user.append((name, raw))


def morphIndex(context, index):
    """immVertMorphIndex (noesis.dll 180001e90): following vertices take the current morph
    set's values at morph vertex `index`. A negative index, or no current set, clears it."""
    s = _state(context)
    valid = index >= 0 and context.morphCount >= 1 and 0 <= context.morphBase < context.morphCount
    s.morph = (index, context.morphBase, context.morphCount) if valid else None


def end(context):
    """immEnd: the block's vertices and triangles become a piece of the vertex pool, like a
    commit: the context's name, material, lightmap, bone map (indices mapped, unmapped ones
    kept; weights not normalized), scale/bias and transform; morph frames from the set of the
    first vertex with a morph index (zeros for vertices without one)."""
    from rapi.Context import generateTriList

    s = _state(context)
    if s.prim is None:
        return
    prim, verts = s.prim, s.vertices
    s.prim, s.vertices = None, []
    if not verts:
        return
    n = len(verts)
    piece = context.newPiece()
    piece.positions = np.array([v[0] for v in verts], np.float32).reshape(n, 3)
    if any(v[1] is not None for v in verts):
        piece.normals = np.array([v[1] or (0.0, 0.0, 0.0) for v in verts], np.float32)
    if any(v[2] is not None for v in verts):
        piece.tangents = np.array([v[2] or (0.0, 0.0, 0.0, 1.0) for v in verts], np.float32)
    if any(v[3] is not None for v in verts):
        piece.colors = np.array([v[3] or (1.0, 1.0, 1.0, 1.0) for v in verts], np.float32)
    slots = max(len(v[4]) for v in verts)
    for slot in range(slots):
        if any(len(v[4]) > slot and v[4][slot] is not None for v in verts):
            while len(piece.uvs) <= slot:
                piece.uvs.append(None)
            piece.uvs[slot] = np.array([(v[4][slot] if len(v[4]) > slot and v[4][slot] else (0.0, 0.0, 0.0))
                                        for v in verts], np.float32)
    k = max(max(len(v[5]), len(v[6])) for v in verts)
    if k:
        idx = np.array([_pad(v[5], k, (0,) * k) for v in verts], np.int64).reshape(n, k)
        if context.boneMap is not None:
            lut = np.asarray(context.boneMap, np.int64)
            inside = (idx >= 0) & (idx < len(lut))
            idx = np.where(inside, lut[np.clip(idx, 0, len(lut) - 1)], idx)
        piece.boneIndices = idx.astype(np.int32)
        piece.boneWeights = np.array([_pad(v[6], k, (0.0,) * k) for v in verts], np.float32).reshape(n, k)
    names = []
    for v in verts:
        for name, _ in v[7]:
            if name not in names:
                names.append(name)
    for name in names:
        values = [dict(v[7]).get(name, b"") for v in verts]
        elem = max(len(d) for d in values)
        piece.userStreams.append([name, b"".join(d + bytes(elem - len(d)) for d in values), elem, 0])
    context.applyTransforms(piece)
    morph = next((v[8] for v in verts if v[8] is not None), None)
    if morph is not None:
        sources = np.array([v[8][0] if v[8] is not None else -1 for v in verts], np.int64)
        context.attachMorphSet(piece, morph[1], morph[2], sources)
    piece.triangles = generateTriList(prim, np.arange(n), None)
    context.pieces.append(piece)
