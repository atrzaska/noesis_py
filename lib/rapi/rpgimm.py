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
  commits them like rpgCommitTriangles: one mesh with the context's name, material, lightmap,
  bone map and transform.
- Plain feeds take a list or tuple; typed feeds read a buffer at an optional byte offset,
  8/16-bit integers normalized (rpgDataToFloat), normals and tangents of unsigned types biased
  to -1..1 and always renormalized.

Not supported by noesis_py's meshes (fed, then dropped at immEnd): tangents and uv slots
above 1 (UVX sets). immUserData and immVertMorphIndex are still stubs.
"""
import numpy as np

import noesis
from util import logNotImplementedMethod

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
        self.prim = None  # the block's primitive type while immBegin..immEnd is open
        self.vertices = []

    def snapshot(self, position):
        return (position, self.normal, self.tangent, self.color, tuple(self.uvs), tuple(self.boneIndices),
                tuple(self.boneWeights))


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


def end(context):
    """immEnd: the block's vertices and triangles become a committed mesh."""
    s = _state(context)
    if s.prim is None:
        return
    prim, verts = s.prim, s.vertices
    s.prim, s.vertices = None, []
    if not verts:
        return
    n = len(verts)
    arrays = {"positions": np.array([v[0] for v in verts], np.float32)}
    if any(v[1] is not None for v in verts):
        arrays["normals"] = np.array([v[1] or (0.0, 0.0, 0.0) for v in verts], np.float32)
    if any(v[2] is not None for v in verts):
        logNotImplementedMethod("immTangent4 (tangents are not kept on noesis_py meshes)", {})
    if any(v[3] is not None for v in verts):
        arrays["colors"] = np.array([v[3] or (1.0, 1.0, 1.0, 1.0) for v in verts], np.float32)
    for slot, name in ((0, "uvs"), (1, "lmUVs")):
        if any(len(v[4]) > slot and v[4][slot] is not None for v in verts):
            arrays[name] = np.array([(v[4][slot] if len(v[4]) > slot and v[4][slot] else (0.0, 0.0, 0.0))[:2]
                                     for v in verts], np.float32)
    if any(len(v[4]) > 2 and any(u is not None for u in v[4][2:]) for v in verts):
        logNotImplementedMethod("immUV2 (uv slots above 1 are not kept on noesis_py meshes)", {})
    k = max(max(len(v[5]), len(v[6])) for v in verts)
    if k:
        arrays["boneIndexBuffer"] = np.array([_pad(v[5], k, (0,) * k) for v in verts], np.int32).reshape(n, k)
        arrays["weights"] = np.array([_pad(v[6], k, (0.0,) * k) for v in verts], np.float32).reshape(n, k)
    tris = np.array(generateTriList(prim, n), np.uint32)
    context.commitArrays(arrays, tris, noesis.RPGEODATA_UINT, len(tris), noesis.RPGEO_TRIANGLE, 1)


def generateTriList(prim, n):
    """The engine's triangle list generation (noesis.dll 18000b370, "GenerateTriList") for an
    immBegin/immEnd block of n vertices, which is one strip:

    - triangles: nothing unless n is a multiple of 3; degenerate triangles are kept.
    - strips: (a, b, c) to start (reversed for the flipped strip), then alternately (i, i-1, i-2)
      and (i-2, i-1, i); in immediate mode the flipped strip starts on the other parity.
    - quad strips: like strips, but the start consumes 4 vertices for one triangle (a, b, c).
    - fans: (0, i-1, i). Polygons: (0, 1, 2), then (i, 0, i-1).
    - quads: (a, b, c) and then (d, c, b) for RPGEO_QUAD, (b, c, d), (a, c, d) and (d, c, a) for
      the ABC_BCD, ABC_ACD and ABC_DCA variants.
    Points and unknown types give no triangles. Indices are the vertices' block positions."""
    tris = []

    def push(a, b, c, skipDegenerate):
        if not skipDegenerate or (a != b and a != c and b != c):
            tris.extend((a, b, c))

    if prim == noesis.RPGEO_TRIANGLE:
        if n % 3 == 0:
            tris.extend(range(n))
    elif prim in (noesis.RPGEO_TRIANGLE_STRIP, noesis.RPGEO_TRIANGLE_STRIP_FLIPPED, noesis.RPGEO_QUAD_STRIP):
        quad = prim == noesis.RPGEO_QUAD_STRIP
        flipped = prim == noesis.RPGEO_TRIANGLE_STRIP_FLIPPED
        if not quad and n < 3:
            return tris
        startBelow = 4 if quad else 3
        parity = flipped
        counter = i = 0
        while i < n:
            if counter < startBelow:
                if n < i + 3:
                    break
                if flipped:
                    push(i + 2, i + 1, i, True)
                else:
                    push(i, i + 1, i + 2, True)
                skip = 3 if quad else 2
                i += skip
                counter += skip
            else:
                if parity:
                    push(i - 2, i - 1, i, True)
                else:
                    push(i, i - 1, i - 2, True)
                parity = not parity
            i += 1
            counter += 1
    elif prim == noesis.RPGEO_TRIANGLE_FAN:
        counter = i = 0
        while i < n:
            if counter < 3:
                if n < i + 3:
                    break
                push(i, i + 1, i + 2, True)
                i += 2
                counter += 2
            else:
                push(0, i - 1, i, True)
            i += 1
            counter += 1
    elif prim == noesis.RPGEO_POLYGON:
        if n >= 3:
            push(0, 1, 2, False)
            for i in range(3, n):
                push(i, 0, i - 1, False)
    elif prim in (noesis.RPGEO_QUAD, noesis.RPGEO_QUAD_ABC_BCD, noesis.RPGEO_QUAD_ABC_ACD, noesis.RPGEO_QUAD_ABC_DCA):
        second = {
            noesis.RPGEO_QUAD: (3, 2, 1), noesis.RPGEO_QUAD_ABC_BCD: (1, 2, 3),
            noesis.RPGEO_QUAD_ABC_ACD: (0, 2, 3), noesis.RPGEO_QUAD_ABC_DCA: (3, 2, 0),
        }[prim]
        for q in range(0, n - n % 4, 4):
            push(q, q + 1, q + 2, False)
            push(q + second[0], q + second[1], q + second[2], False)
    return tris
