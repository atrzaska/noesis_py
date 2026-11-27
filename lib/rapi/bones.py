"""rapi bone and weight functions (multiplyBones, createBoneMap, getFlatWeights).

Ported from openoesis (from NoesisPython.dll and noesis.dll): the wrappers parse bones/weights
into the engine's native structures, the engine works on those in 32-bit float, and the
results are translated back. Warnings go to the log like Noesis' own.
"""
import sys


def _noesis():
    return sys.modules["noesis"]


def _f32(x):
    """x rounded to float32 (a C double -> float conversion)."""
    import math
    import struct

    try:
        return struct.unpack("<f", struct.pack("<f", x))[0]
    except OverflowError:
        return math.copysign(math.inf, x)


def _isList(obj):
    return isinstance(obj, (list, tuple))


def _parseInt(obj):
    """PyArg_Parse "i" (None when it would fail)."""
    import operator

    try:
        value = operator.index(obj)
    except TypeError:
        return None
    return value if -0x80000000 <= value <= 0x7FFFFFFF else None


def _parseFloat(obj):
    """PyArg_Parse "f" (None when it would fail)."""
    if not (hasattr(type(obj), "__float__") or hasattr(type(obj), "__index__")):
        return None
    try:
        return _f32(float(obj))
    except (TypeError, ValueError, OverflowError):
        return None


def _cName(text, limit):
    """A C string buffer of `limit` bytes holding `text` (UTF-8, cut at the limit)."""
    raw = text.encode("utf-8", "surrogatepass")[:limit - 1]
    return raw.decode("utf-8", "ignore")


def _stricmp(a, b):
    return a.encode("utf-8", "surrogatepass").lower() == b.encode("utf-8", "surrogatepass").lower()


def _log(text):
    _noesis().logOutput(text)


def _mat43f(mat):
    """The NoeMat43 as Noesis reads it (12 float32 values, rows then translation)."""
    return [_f32(float(mat[r][c])) for r in range(4) for c in range(3)]


def _toMat43(values):
    import inc_noesis

    return inc_noesis.NoeMat43([inc_noesis.NoeVec3(values[r * 3:r * 3 + 3]) for r in range(4)])


_IDENTITY = [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0]


class _Bone:
    """noesisBone_t as NoesisPython builds it: name and parent name are 128-byte buffers,
    `parent` the resolved parent bone."""

    def __init__(self, index):
        self.index = index
        self.name = "bone%03i" % index
        self.parentName = ""
        self.mat = list(_IDENTITY)
        self.parent = None
        self.world = [0.0] * 12


def _parseBones(bones):
    """NoesisPython's bone list parser (180dc80): bones go into an array sized by the
    highest NoeBone.index (gaps are identity "boneNNN" bones); parents are resolved by
    name, case-insensitively, the parentIndex only standing in for a missing parentName.
    None when nothing could be parsed."""
    import inc_noesis

    if not _isList(bones):
        _log("WARNING: Bad bone list object\n")
        return None
    records, maxIndex = [], -1
    for position, bone in enumerate(bones):
        if bone is None:
            _log("WARNING: Bad entry in bone list\n")
            continue
        if not isinstance(bone, inc_noesis.NoeBone):
            _log("WARNING: Found type in bone list that is not NoeBone\n")
        index = _parseInt(getattr(bone, "index", None))
        if index is None:
            _log("WARNING: Found bone with no index\n")
            continue
        name = getattr(bone, "name", None)
        if not isinstance(name, str):
            _log("WARNING: Found bone with no name\n")
            name = "__namelessbone%04i" % position
        name = _cName(name, 0x200)
        parentName, parentIndex = getattr(bone, "parentName", None), None
        if isinstance(parentName, str):
            parentName = _cName(parentName, 0x200)
        else:
            parentName = ""
            parentIndex = _parseInt(getattr(bone, "parentIndex", None))
            if parentIndex == index:
                parentIndex = -1
        matrix = getattr(bone, "_matrix", None)
        try:
            mat = _mat43f(matrix)
        except Exception:
            _log("WARNING: Found bone with no matrix, defaulting to identity\n")
            mat = list(_IDENTITY)
        maxIndex = max(maxIndex, index)
        records.append((index, name, parentName, parentIndex, mat))
    if maxIndex < 0 or not records:
        return None
    out = [_Bone(i) for i in range(maxIndex + 1)]
    for index, name, parentName, parentIndex, mat in records:
        if index < 0:
            continue  # the engine would write outside the bone array
        if len(name.encode("utf-8", "surrogatepass")) > 0x7E:
            _log("WARNING: Truncating bone name '%s'\n" % name)
        b = out[index]
        b.name, b.parentName, b.mat = _cName(name, 0x80), _cName(parentName, 0x80), mat
    for index, name, parentName, parentIndex, mat in records:
        if index >= 0 and parentIndex is not None:
            out[index].parentName = out[parentIndex].name if 0 <= parentIndex < len(out) else ""
    for b in out:
        if b.name and b.parentName and _stricmp(b.name, b.parentName):
            b.parentName = ""
        b.parent = next((p for p in out if _stricmp(p.name, b.parentName)), None) if b.parentName else None
    return out


def _bonesToPython(bones):
    """Tuple of NoeBone for native bones (NoesisPython 180014a20): index is the position,
    parentIndex the parent's position."""
    import inc_noesis

    return tuple(inc_noesis.NoeBone(i, b.name, _toMat43(b.mat), b.parentName,
                                    -1 if b.parent is None else _position(bones, b.parent))
                 for i, b in enumerate(bones))


def _position(bones, bone):
    return next(i for i, b in enumerate(bones) if b is bone)


def _matMul(a, b):
    """Math_MatrixMultiply(a, b) on float lists (NoeMat43 multiplication swaps the order)."""
    return _mat43f(_noesis().mat43Mul(_toMat43(b), _toMat43(a)))


def multiplyBones(bones):
    """Bones with parent-relative matrices turned into model space (rpgMultiplyBones,
    noesis.dll 180061160): each bone's matrix becomes Math_MatrixMultiply(parent world,
    local), parents first."""
    native = _parseBones(bones)
    if native is None:
        _noesis().doException("Could not parse bones.")
    visited = set()

    def world(i):
        # 180057550; the visited mark is set before recursing, so a cycle stops at the
        # bone whose world matrix is still being computed
        b = native[i]
        if i in visited:
            return
        visited.add(i)
        if b.parent is not None:
            p = _position(native, b.parent)
            world(p)
            b.world = _matMul(native[p].world, b.mat)
        else:
            b.world = list(b.mat)

    for i in range(len(native)):
        world(i)
    for b in native:
        b.mat = b.world
    return _bonesToPython(native)


def createBoneMap(weights):
    """Bone map for a list of NoeVertWeight (Noesis_CreateBoneMap, noesis.dll 18005bfa0):
    the used bone indices in ascending order; each weight's indices are replaced by a
    tuple of positions in that map (negative indices are kept)."""
    import inc_noesis

    if not _isList(weights):
        _noesis().doException("Weights must be in list form.")

    def pairsOf(w):
        indices, values = getattr(w, "indices", None), getattr(w, "weights", None)
        if not _isList(indices) or len(indices) < 1 or not _isList(values) or len(indices) != len(values):
            return None
        return indices

    used = []
    for w in weights:
        if w is None or not isinstance(w, inc_noesis.NoeVertWeight):
            _noesis().doException("Invalid weight in list.")
        indices = pairsOf(w)
        if indices is None:
            _log("WARNING: NoeVertWeight has index/weight size mismatch or no weights\n")
            continue
        used += [v if v is not None else 0 for v in map(_parseInt, indices)]
    if not used or max(used) < 0:
        _noesis().doException("Failed to generate bone map.")
    boneMap = sorted({i for i in used if i >= 0})
    position = {b: n for n, b in enumerate(boneMap)}
    for w in weights:
        indices = pairsOf(w)
        if indices is None:
            continue
        w.indices = tuple(position.get(i, i) for i in (v if v is not None else 0 for v in map(_parseInt, indices)))
    return tuple(boneMap)


def _flattenWeights(pairs, maxWeights):
    """NoesisPython 18005a040 on the wrapper's scratch buffer: `maxWeights` (index, weight)
    pairs out of a vertex's pairs. With more pairs than slots the heaviest are kept (each
    later pair replaces the current lightest slot if it is heavier) and the kept weights
    are shifted evenly so they sum to 1. The wrapper's buffer holds 2 * maxWeights pairs
    with the output in its second half, so input pairs past maxWeights are read after the
    output has overwritten them; that is reproduced here (inputs beyond the buffer, which
    the original writes past its allocation, are read as given)."""
    n = len(pairs)
    mem = [list(p) for p in pairs] + [[0, 0.0] for _ in range(max(0, 2 * maxWeights - n))]
    out = maxWeights  # first output slot in mem
    if n <= maxWeights:
        for i in range(maxWeights):
            mem[out + i] = list(mem[i]) if i < n else [0, 0.0]
        return [tuple(mem[out + i]) for i in range(maxWeights)]
    w = [0.0] * maxWeights
    low = 0
    for i in range(maxWeights):
        pair = list(mem[i])
        w[i] = pair[1]
        mem[out + i] = pair
        if w[i] < w[low]:
            low = i
    for j in range(maxWeights, n):
        pair = list(mem[j])
        if w[low] < pair[1]:
            w[low] = pair[1]
            mem[out + low] = pair
            for k in range(maxWeights):
                if w[k] < w[low]:
                    low = k
    total = 0.0
    for i in range(maxWeights):
        total = _f32(total + mem[out + i][1])
    shift = _f32(_f32(1.0 - total) / maxWeights)
    for i in range(maxWeights):
        mem[out + i][1] = _f32(shift + mem[out + i][1])
    return [tuple(mem[out + i]) for i in range(maxWeights)]


def getFlatWeights(weights, maxWeights):
    """bytearray: int bone indices for every vertex, then float weights for every vertex,
    `maxWeights` per vertex (below 1: the most any vertex has). See _flattenWeights."""
    import struct

    import inc_noesis

    if not _isList(weights):
        _noesis().doException("Did not pass list.")

    def pairsOf(w):
        if w is None or not isinstance(w, inc_noesis.NoeVertWeight):
            return "bad"
        indices, values = getattr(w, "indices", None), getattr(w, "weights", None)
        if not _isList(indices) or len(indices) < 1 or not _isList(values) or len(indices) != len(values):
            return None
        return [(_parseInt(i) or 0, _parseFloat(v) or 0.0) for i, v in zip(indices, values)]

    parsed = [pairsOf(w) for w in weights]
    if maxWeights < 1:
        maxWeights = 0
        for p in parsed:
            if p == "bad":
                _log("WARNING: Bad entry in weight list\n")
            elif p is None:
                _log("WARNING: NoeVertWeight has index/weight size mismatch or no weights\n")
            else:
                maxWeights = max(maxWeights, len(p))
        if maxWeights < 1:
            _noesis().doException("No valid weights in list.")
    indices, values = [], []
    for p in parsed:
        # entries the original skips keep whatever its unzeroed buffer held; zeros here
        flat = _flattenWeights(p, maxWeights) if isinstance(p, list) else [(0, 0.0)] * maxWeights
        indices += [i for i, _ in flat]
        values += [v for _, v in flat]
    return bytearray(struct.pack("<%di%df" % (len(indices), len(values)), *indices, *values))


