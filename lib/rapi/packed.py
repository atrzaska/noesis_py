"""Packed vertex and index data: rapi.decodeNormals32/decodeTangents32, decodePSPVert,
decompressEdgeIndices (PS3 Edge index lists) and unpackPS2VIF (PS2 VIF codes). Ported from
openoesis (packed.rs, edge.rs, ps2.rs, rapi_impl.decodePSPVert) with the NoesisPython.dll
wrappers' argument checks and messages."""
import sys

import numpy as np

from noesis import pyarg


def _fail(message):
    raise RuntimeError(message)


def _buffer(data):
    """A non-empty buffer object's bytes, else "Failed to acquire buffer bytes"."""
    if data is not None and not isinstance(data, str):
        try:
            src = bytes(memoryview(data).cast('B'))
        except (TypeError, ValueError):
            src = None
        if src:
            return src
    _fail("Failed to acquire buffer bytes")


# --- decodeNormals32 / decodeTangents32 ---

def decodePacked32(src, stride, bits, bigEndian):
    """32-bit packed vectors every `stride` bytes as float32s. `bits` gives each component's
    width from the lowest bits up; a negative width means a signed component. Unsigned fields
    map to -1..1 as v/max*2-1, signed ones to v/(2^(b-1)-1). xyz are normalized afterwards
    (Math_VecNorm in 32-bit float), as Noesis does."""
    if stride <= 0 or len(src) < 4:
        return np.zeros((0, len(bits)), np.float32)
    count = (len(src) - 4) // stride + 1
    raw = np.lib.stride_tricks.as_strided(np.frombuffer(src, np.uint8), (count, 4), (stride, 1))
    values = raw.copy().view('>u4' if bigEndian else '<u4')[:, 0].astype(np.uint64)
    out = np.zeros((count, len(bits)), np.float32)
    shift = 0
    with np.errstate(divide='ignore', invalid='ignore', over='ignore'):
        for c, b in enumerate(bits):
            width = abs(b)
            if width == 0:
                continue
            mask = (1 << width) - 1
            field = ((values >> np.uint64(shift)) & np.uint64(mask)).astype(np.int64)
            if b < 0:
                sign = 1 << (width - 1)
                v = np.where(field & sign, (field ^ sign) - sign, field)
                out[:, c] = v.astype(np.int32).astype(np.float32) / np.float32(pyarg.toCInt(sign - 1))
            else:
                v = field.astype(np.uint32).view(np.int32).astype(np.float32)
                out[:, c] = (v / np.float32(pyarg.toCInt(mask))) * np.float32(2) - np.float32(1)
            shift += width
        if len(bits) >= 3:
            x, y, z = out[:, 0], out[:, 1], out[:, 2]
            length = np.sqrt(x * x + y * y + z * z)
            nz = length != 0
            inv = np.float32(1) / length[nz]
            out[nz, 0] = x[nz] * inv
            out[nz, 1] = y[nz] * inv
            out[nz, 2] = z[nz] * inv
    return out


def _packed(data, stride, bits, bigEndian, message):
    stride = pyarg.cint(stride)
    bits = [pyarg.cint(b) for b in bits]
    bigEndian = pyarg.cint(bigEndian)
    if sum(abs(b) for b in bits) > 32:
        _fail(message)
    src = _buffer(data)
    return bytearray(decodePacked32(src, max(stride, 0), bits, bigEndian != 0).astype('<f4').tobytes())


def decodeNormals32(data, stride, xBits, yBits, zBits, bigEndian):
    return _packed(data, stride, (xBits, yBits, zBits), bigEndian,
                   "xbits+ybits+zbits should not be > 32")


def decodeTangents32(data, stride, xBits, yBits, zBits, wBits, bigEndian):
    return _packed(data, stride, (xBits, yBits, zBits, wBits), bigEndian,
                   "xbits+ybits+zbits+wbits should not be > 32")


# --- decodePSPVert ---

def decodePSPVert(vtype):
    """NoePSPVert for a PSP GE vertex type word, laid out as NoesisPython computes it
    (attribute order weights, uv, color, normal, position; each aligned to its component
    size; vertexSize is the aligned vertex size times the morph count)."""
    import inc_noesis

    vtype = pyarg.masked(vtype, 32)
    M = 0xFFFFFFFF

    def align(at, a):
        return ((at - 1) + a) & ~(a - 1) & M

    uvT, colT, nrmT, posT = vtype & 3, (vtype >> 2) & 7, (vtype >> 5) & 3, (vtype >> 7) & 3
    wT, idxT = (vtype >> 9) & 3, (vtype >> 11) & 3
    numWeights, numMorphs = ((vtype >> 14) & 7) + 1, ((vtype >> 18) & 7) + 1
    size, maxAlign = 0, 0
    ofs = {"uv": 0, "color": 0, "normal": 0, "pos": 0}
    if wT:
        size += (0, 1, 2, 4)[wT] * numWeights
        maxAlign = max(maxAlign, (0, 1, 2, 4)[wT])
    if uvT:
        a = (0, 1, 2, 4)[uvT]
        ofs["uv"] = align(size, a)
        size = ofs["uv"] + (0, 2, 4, 8)[uvT]
        maxAlign = max(maxAlign, a)
    if colT:
        a = (0, 0, 0, 0, 2, 2, 2, 4)[colT]
        ofs["color"] = align(size, a)
        size = ofs["color"] + (0, 0, 0, 0, 2, 2, 2, 4)[colT]
        maxAlign = max(maxAlign, a)
    if nrmT:
        a = (0, 1, 2, 4)[nrmT]
        ofs["normal"] = align(size, a)
        size = ofs["normal"] + (0, 3, 6, 12)[nrmT]
        maxAlign = max(maxAlign, a)
    a = (0, 1, 2, 4)[posT]
    ofs["pos"] = align(size, a)
    maxAlign = max(maxAlign, a)
    vertexSize = align(ofs["pos"] + (0, 3, 6, 12)[posT], maxAlign) if maxAlign else 0
    return inc_noesis.NoePSPVert({
        "posType": posT, "posOfs": ofs["pos"], "normalType": nrmT, "normalOfs": ofs["normal"],
        "uvType": uvT, "uvOfs": ofs["uv"], "colorType": colT, "colorOfs": ofs["color"],
        "indexType": idxT, "weightType": wT, "numWeights": numWeights if wT else 0,
        "numMorphs": numMorphs, "vertexSize": (vertexSize * numMorphs) & M,
    })


# --- decompressEdgeIndices (Noesis_DecompressEdgeIndices, noesis.dll 1801702c0) ---

def _byteAt(data, ofs):
    return data[ofs] if 0 <= ofs < len(data) else 0


def _u16(buf, ofs):
    return _byteAt(buf, ofs) | _byteAt(buf, ofs + 1) << 8


def _putU16(buf, ofs, v):
    if 0 <= ofs and ofs + 2 <= len(buf):
        buf[ofs] = v & 0xff
        buf[ofs + 1] = (v >> 8) & 0xff


def edgeIndices(src, numIdx, bigEndian):
    """numIdx indices as little-endian u16s; bigEndian applies to the 16-bit header fields.
    None for a negative count. The engine works on heap buffers sized like the SPU code it
    mirrors and reads past them for malformed input (and, for the first triangle, before the
    output); here every such read yields zero, and the scratch buffers keep the engine's
    layout (the triangle type bits are copied right behind the decoded index list in the same
    buffer) so in-bounds quirks match."""
    if numIdx < 0:
        return None
    M = 0xFFFFFFFF

    def hdr(i):
        v = _u16(src, i * 2)
        return ((v & 0xff) << 8 | v >> 8) if bigEndian else v

    numTris = numIdx // 3
    numReuseBits = hdr(2)
    bitCount = numReuseBits * 8
    typesOfs = ((bitCount + 7) >> 3) + 8
    numUnique = hdr(0)
    unique32 = (numUnique + 0x1f) & ~0x1f
    unique = bytearray(unique32 * 2 + 0x40)
    bits = _byteAt(src, 6)
    base = hdr(1)

    # unpack unique32 big-endian bits-wide values
    packed = ((numTris * 2 + 7) >> 3) + typesOfs
    bitpos = ((unique32 - 1) * bits) & M
    for i in range(unique32 - 1, -1, -1):
        o = packed + (bitpos >> 3)
        w = _byteAt(src, o) << 16 | _byteAt(src, o + 1) << 8 | _byteAt(src, o + 2)
        v = (((w << 8) << (bitpos & 7)) & M) >> ((32 - bits) & 0x1f)
        _putU16(unique, i * 2, v)
        bitpos = (bitpos - bits) & M

    # eight interleaved running sums, minus the base
    acc = [0] * 8
    for g in range(((numUnique + 0x1f) >> 3) & 0x1ffffffc):
        for j in range(8):
            o = (g * 8 + j) * 2
            acc[j] = (acc[j] - base + _u16(unique, o)) & 0xffff
            _putU16(unique, o, acc[j])

    # index list: a set bit takes the next reused index, a clear bit a new sequential one
    outSize = ((numTris + 7) & ~7) * 3 * 2
    lst = bytearray(numReuseBits * 0x10 + 0x20 + outSize)
    count = (bitCount + 0xf) & ~0xf
    nextNew, reuse, mask, flags = 0, 0, 0x80, 8
    for i in range(count):
        if _byteAt(src, flags) & mask == 0:
            v = nextNew
            nextNew = (nextNew + 1) & 0xffff
        else:
            v = _u16(unique, reuse * 2)
            reuse += 1
        _putU16(lst, i * 2, v)
        mask >>= 1
        if mask == 0:
            mask = 0x80
            flags += 1
    types = count * 2
    typeBytes = ((numTris * 2 + 7) >> 3) & 0x1fffffff
    copied = 0
    while True:
        for k in range(16):
            d = types + copied + k
            if d < len(lst):
                lst[d] = _byteAt(src, typesOfs + copied + k)
        copied += 16
        if copied >= typeBytes:
            break

    # triangles: two bits each, 0-2 share an edge of the previous triangle, 3 is all new
    out = bytearray(outSize)

    def at(idx):
        return 0 if idx < 0 else _u16(out, idx * 2)

    nxt, t, w = 0, types, 0
    for _ in range(((numTris + 7) >> 2) & 0x3ffffffe):
        b = _byteAt(lst, t)
        t += 1
        for _ in range(4):
            kind = b & 0xc0
            if kind == 0x00:
                tri = (at(w - 3), at(w - 1), _u16(lst, nxt * 2))
                nxt += 1
            elif kind == 0x40:
                tri = (at(w - 1), at(w - 2), _u16(lst, nxt * 2))
                nxt += 1
            elif kind == 0x80:
                tri = (at(w - 2), at(w - 3), _u16(lst, nxt * 2))
                nxt += 1
            else:
                tri = (_u16(lst, nxt * 2), _u16(lst, nxt * 2 + 2), _u16(lst, nxt * 2 + 4))
                nxt += 3
            for k, v in enumerate(tri):
                _putU16(out, (w + k) * 2, v)
            w += 3
            b = (b << 2) & 0xff
    del out[numIdx * 2:]
    out += bytes(numIdx * 2 - len(out))
    return out


def decompressEdgeIndices(data, numIdx, bigEndian=1):
    numIdx = pyarg.cint(numIdx)
    bigEndian = pyarg.cint(bigEndian)
    out = edgeIndices(_buffer(data), numIdx, bigEndian == 1)
    if out is None:
        _fail("Failed to decompress indices")
    return out


# --- unpackPS2VIF (Noesis_PS2_ProcessVIFCodes, noesis.dll 18011dfc0, and NoesisPython's
# unpack callback, NoesisPython.dll 1800672a0) ---

# ps2UnpackInfo_t (noesis.dll 1801e80c0), indexed by vn * 4 + vl: (numElem, elemBits, type)
UNPACK_INFO = (
    (1, 32, 1), (1, 16, 2), (1, 8, 3), (1, 8, 3),
    (2, 32, 4), (2, 16, 5), (2, 8, 6), (2, 8, 6),
    (3, 32, 7), (3, 16, 8), (3, 8, 9), (3, 8, 9),
    (4, 32, 10), (4, 16, 11), (4, 8, 12), (4, 16, 13),
)
VU_MEM_SIZE = 0x40000
_ADVANCE4 = frozenset((0x00, 0x06, 0x10, 0x11, 0x13, 0x01, 0x02, 0x03, 0x04, 0x05, 0x07, 0x14,
                       0x15, 0x17))


def unpackVIF(data):
    """(unpacks, messages): each unpack (bytes, numElems, elemBits) in order, and the
    messages the engine prints. unpackPS2VIF passes no ps2VifExParams_t, so the context starts
    zeroed, mFullUnpack is off and every UNPACK copies its raw data into a 256 KiB VU memory at
    imm * 16; the callback copies each logged unpack back out of VU memory with the element
    layout of its unpack type. Reads past the end of the VIF data are zero."""
    unpacks, messages = [], []
    vu = bytearray(VU_MEM_SIZE)
    size = min(len(data), 0x7fffffff)

    def chunk(pos, n):
        part = data[pos:pos + n]
        return part + bytes(n - len(part))

    ofs = 0
    while ofs < size:
        code = int.from_bytes(chunk(ofs, 4), "little")
        imm = code & 0xffff
        num = (code >> 16) & 0xff
        c = (code >> 24) & 0x7f
        if c in _ADVANCE4:
            ofs += 4
        elif c == 0x20:
            ofs += 8
        elif c in (0x30, 0x31):
            ofs += 0x14
        elif c == 0x4a:  # MPG
            ofs += 5 + (num or 0x100) * 2
        elif c in (0x50, 0x51):  # DIRECT/DIRECTHL
            ofs += 5 + (imm or 0x10000) * 4
        elif c & 0x6c == 0:
            messages.append("WARNING: Unknown VIF: %02x\n" % c)
            ofs = size
        else:
            # UNPACK (and anything else with bits 0x6c set)
            dataOfs = ofs + 4
            numElem, elemBits, kind = UNPACK_INFO[(c & 3) + ((c >> 2) & 3) * 4]
            elemSize = 2 if kind == 0xd else (elemBits >> 3) * numElem
            unpackSize = elemSize * num
            dst = (imm & 0x3ff) * 0x10
            if dst + unpackSize > VU_MEM_SIZE:
                messages.append("ERROR: Tried to write off the end of VU memory.\n")
                break
            vu[dst:dst + unpackSize] = chunk(dataOfs, unpackSize)
            ofs = (dataOfs + unpackSize + 3) & ~3
            if unpackSize == 0:
                messages.append("WARNING: Unpack with 0 data size.\n")
            else:
                unpacks.append((bytes(vu[dst:dst + unpackSize]), numElem, elemBits))
    return unpacks, messages


def unpackPS2VIF(data):
    """A tuple of inc_noesis.NoePS2VIFUnpack (looked up when called: plugins may reload
    inc_noesis); the engine's messages go to sys.stdout."""
    unpacks, messages = unpackVIF(_buffer(data))
    for m in messages:
        sys.stdout.write(m)
    inc = sys.modules.get("inc_noesis")
    if inc is None:
        _fail("inc_noesis is not loaded")
    cls = inc.NoePS2VIFUnpack
    return tuple(cls(bytearray(d), n, b) for d, n, b in unpacks)
