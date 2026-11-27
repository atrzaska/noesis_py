"""rapi decompressors and compressors (ported from openoesis' decomp*.rs, after noesis.dll; the
argument checks and messages of the NoesisPython.dll wrappers).

Inflate/deflate use Python's zlib with the engine's window-bits rules and call pattern, LZMA
Python's lzma; LZ4, LZO1X, PRS, LZNT1 and LZS01 are pure-Python ports of the engine's
decoders."""
import lzma
import zlib

from noesis import pyarg


def _fail(message):
    raise RuntimeError(message)


def _get(data):
    if data is None or isinstance(data, str):
        return None
    try:
        return bytes(memoryview(data).cast('B'))
    except (TypeError, ValueError):
        return None


def _source(data, dstSize):
    """The decompX wrappers' check: a non-empty buffer and a positive destination size."""
    src = _get(data)
    dstSize = pyarg.cint(dstSize)
    if src is None or not src or dstSize < 1:
        _fail("Bad params.")
    return src, dstSize


def _sizeSource(data):
    src = _get(data)
    if not src:
        _fail("Bad source buffer parameter.")
    return src


def _decompressed(out):
    if out is None:
        _fail("Decompression failure.")
    return bytearray(out)


# --- inflate / deflate (zlib 1.2.1's inflate as noesis.dll drives it) ---

CHUNK = 0x10000


def _windowBitsValid(windowBits):
    """inflateInit2's rules: 8..15 zlib, negative raw, +16 gzip only, +32 zlib or gzip."""
    if windowBits < 0:
        bits = -windowBits
    else:
        bits = windowBits & 15 if windowBits < 48 else windowBits
    return 8 <= bits <= 15


def _inflateRun(src, windowBits, stopAfter=None):
    """Feeds the input in 64 KiB pieces and drains the output in 64 KiB pieces, as the engine
    does. Returns (status, total output at the end of the last completed call, output);
    status is "end", "input" (input ran out) or "error"; stops early once more than
    `stopAfter` bytes came out."""
    d = zlib.decompressobj(windowBits)
    out = bytearray()
    for at in range(0, len(src), CHUNK):
        piece = src[at:at + CHUNK]
        while True:
            try:
                chunk = d.decompress(piece, CHUNK)
            except zlib.error:
                return "error", len(out), out
            out += chunk
            if d.eof:
                return "end", len(out), out
            if stopAfter is not None and len(out) > stopAfter:
                return "more", len(out), out
            piece = d.unconsumed_tail
            if not piece and len(chunk) < CHUNK:
                break
    return "input", len(out), out


def inflate(src, dstSize, windowBits):
    """Decomp_Inflate2: dstSize bytes (zero past a shorter stream), or None on failure. It
    succeeds at the end of the stream, or as soon as more than the requested size has come
    out; input running out or bad data fail."""
    if not _windowBitsValid(windowBits):
        return None
    try:
        status, total, out = _inflateRun(src, windowBits, dstSize)
    except ValueError:
        return None
    if status == "error" and total <= dstSize or status == "input":
        return None
    out = out[:dstSize]
    return out + bytes(dstSize - len(out))


def inflatedSize(src, windowBits):
    """Noesis_GetInflatedSize2: the output of every inflate() call until the end of the
    stream, the end of the input or an error (-1 for window bits inflateInit2 rejects)."""
    if not _windowBitsValid(windowBits):
        return -1
    try:
        return _inflateRun(src, windowBits)[1]
    except ValueError:
        return -1


def decompInflate(data, dstSize, windowBits=0):
    src, dstSize = _source(data, dstSize)
    # 0 selects Decomp_Inflate, which passes 15 (a zlib stream)
    windowBits = pyarg.cint(windowBits) or 15
    return _decompressed(inflate(src, dstSize, windowBits))


def getInflatedSize(data, windowBits=0):
    src = _sizeSource(data)
    return inflatedSize(src, pyarg.cint(windowBits) or 15)


def compressDeflate(data, windowBits=0):
    """Compress_Deflate (window bits 0: zlib level 9, 15-bit window) or Compress_Deflate2
    (level 9 with the given window bits: negative raw, above 15 gzip)."""
    src = _get(data)
    if not src:
        _fail("Bad params.")
    windowBits = pyarg.cint(windowBits) or 15
    try:
        c = zlib.compressobj(9, zlib.DEFLATED, windowBits)
        out = c.compress(src) + c.flush()
    except (ValueError, zlib.error):
        out = b""
    if not out:
        _fail("Failed to compress data.")
    return bytearray(out)


# --- LZMA ---

def _lzmaDecode(stream, size, props):
    header = bytes(props[:5]) + (0xffffffffffffffff if size is None else size).to_bytes(8, "little")
    d = lzma.LZMADecompressor(lzma.FORMAT_ALONE)
    out = d.decompress(header + stream)
    if not d.eof and (size is None or len(out) < size):
        raise lzma.LZMAError("input ran out")
    return out


def decompLZMA(data, dstSize, props):
    """Decomp_LZMA: LzmaDecode on a raw stream (properties given separately) into exactly
    dstSize bytes; decoding stops when the destination is full or at an end marker
    (zero-filled after it). Fails on fewer than 5 input bytes, bad properties, a first
    range-coder byte other than 0, corrupt data, or input running out."""
    src, dstSize = _source(data, dstSize)
    props = _get(props) or b""  # unusable properties reach the engine as an empty buffer
    if len(src) < 5 or len(props) < 5 or props[0] >= 9 * 5 * 5 or src[0] != 0:
        _fail("Decompression failure.")
    try:
        out = _lzmaDecode(src, dstSize, props)
    except lzma.LZMAError:
        try:  # a stream ending earlier at an end marker
            out = _lzmaDecode(src, None, props)
        except lzma.LZMAError:
            _fail("Decompression failure.")
    out = out[:dstSize]
    return bytearray(out + bytes(dstSize - len(out)))


# --- LZ4 (LZ4_decompress_safe of the r1xx era) ---

def lz4(src, dstSize):
    out = bytearray(dstSize)
    iend, oend = len(src), dstSize
    if not oend:
        return out if (len(src) == 1 and src[0] == 0) else None
    ip = op = 0
    while True:
        if ip >= iend:
            return None
        token = src[ip]
        ip += 1
        length = token >> 4
        if length == 15:
            while True:
                if ip >= iend:
                    return None
                s = src[ip]
                ip += 1
                length += s
                if ip >= iend - 15 or s != 255:
                    break
        cpy = op + length
        if cpy > oend - 12 or ip + length > iend - 8:
            if ip + length != iend or cpy > oend:
                return None
            out[op:cpy] = src[ip:iend]
            return out
        out[op:cpy] = src[ip:ip + length]
        ip += length
        op = cpy
        offset = src[ip] | src[ip + 1] << 8
        ip += 2
        start = op - offset
        if start < 0:
            return None
        length = token & 15
        if length == 15:
            while True:
                if ip > iend - 5:
                    return None
                s = src[ip]
                ip += 1
                length += s
                if s != 255:
                    break
        end = op + length + 4
        if end > oend - 5:
            return None
        if offset >= length + 4:
            out[op:end] = out[start:start + length + 4]
        else:  # byte by byte, so overlapping copies repeat
            for i in range(length + 4):
                out[op + i] = out[start + i]
        op = end


def decompLZ4(data, dstSize, unused=0):
    src, dstSize = _source(data, dstSize)
    return _decompressed(lz4(src, dstSize))


# --- LZO1X (liblzo2's lzo1x_decompress) ---

class _Short(Exception):
    pass


def lzo1x(src, dstSize):
    """The first dstSize decoded bytes (zero-padded when the stream is shorter), or None when
    the stream does not end exactly at the end of the input. Bytes past dstSize are dropped
    and a match reaching before the start reads zeros."""
    out = bytearray()
    n = len(src)
    state = {"ip": 0, "pos": 0}

    def byte():
        ip = state["ip"]
        if ip >= n:
            raise _Short
        state["ip"] = ip + 1
        return src[ip]

    def longLen(base):
        t = 0
        while True:
            if state["ip"] >= n:
                raise _Short
            if src[state["ip"]] != 0:
                break
            t += 255
            state["ip"] += 1
        return t + base + byte()

    def literals(count):
        ip = state["ip"]
        if ip + count > n:
            raise _Short
        push(src[ip:ip + count])
        state["ip"] = ip + count

    def push(b):
        room = dstSize - len(out)
        if room > 0:
            out.extend(b[:room])
        state["pos"] += len(b)

    def copyBack(dist, length):
        for _ in range(length):
            frm = state["pos"] - dist
            push(bytes([out[frm] if 0 <= frm < len(out) else 0]))

    try:
        if n and src[0] > 17:
            state["ip"] = 1
            t = src[0] - 17
            if t < 4:
                nxt = ("matchnext", t)
            else:
                literals(t)
                nxt = ("first", 0)
        else:
            nxt = ("literal", 0)
        while True:
            kind, t = nxt
            if kind == "literal":
                t = byte()
                if t >= 16:
                    nxt = ("match", t)
                else:
                    if t == 0:
                        t = longLen(15)
                    literals(t + 3)
                    nxt = ("first", 0)
            elif kind == "first":
                t = byte()
                if t >= 16:
                    nxt = ("match", t)
                else:
                    dist = 1 + 0x800 + (t >> 2) + (byte() << 2)
                    copyBack(dist, 3)
                    nxt = ("literal", 0) if t & 3 == 0 else ("matchnext", t & 3)
            elif kind == "match":
                if t >= 64:
                    dist, length = 1 + ((t >> 2) & 7) + (byte() << 3), (t >> 5) + 1
                elif t >= 32:
                    count = t & 31 or longLen(31)
                    d = byte()
                    d |= byte() << 8
                    dist, length = 1 + (d >> 2), count + 2
                elif t >= 16:
                    count = t & 7 or longLen(7)
                    lo = byte()
                    lo |= byte() << 8
                    d = (t & 8) << 11 | lo >> 2
                    if d == 0:  # end of stream
                        if state["ip"] != n:
                            return None
                        return out + bytes(dstSize - len(out))
                    dist, length = d + 0x4000, count + 2
                else:
                    dist, length = 1 + (t >> 2) + (byte() << 2), 2
                copyBack(dist, length)
                # the low two bits of the opcode's last offset byte: trailing literals
                low = src[state["ip"] - 2] & 3
                nxt = ("literal", 0) if low == 0 else ("matchnext", low)
            else:
                literals(t)
                nxt = ("match", byte())
    except _Short:
        return None


def decompLZO(data, dstSize, unused=0):
    src, dstSize = _source(data, dstSize)
    return _decompressed(lzo1x(src, dstSize))


# --- Sega PRS ---

def _prsCommands(src):
    """Yields ("lit", byte) / ("copy", distance, length) until the end marker or the input
    runs out. Flag bits LSB-first, fetched a byte at a time from the data stream."""
    at, flags, left = 0, 0, 0
    n = len(src)

    def take():
        nonlocal at
        if at >= n:
            raise _Short
        at += 1
        return src[at - 1]

    def bit():
        nonlocal flags, left
        if left == 0:
            flags = take()
            left = 8
        b = flags & 1
        flags >>= 1
        left -= 1
        return b

    try:
        while True:
            if bit():
                yield ("lit", take())
                continue
            if bit():
                word = take()
                word |= take() << 8
                if word == 0:
                    return
                distance = 0x2000 - (word >> 3)
                length = take() + 1 if word & 7 == 0 else (word & 7) + 2
                yield ("copy", distance, length)
            else:
                length = ((bit() << 1) | bit()) + 2
                yield ("copy", 0x100 - take(), length)
    except _Short:
        return


def prs(src, dstSize):
    """Decomp_PRS: exactly dstSize bytes; fails only when the stream produced nothing. A copy
    from before the start reads zeros."""
    out = bytearray(dstSize)
    count = 0
    for cmd in _prsCommands(src):
        if cmd[0] == "lit":
            if count < dstSize:
                out[count] = cmd[1]
            count += 1
        else:
            _, distance, length = cmd
            for _ in range(length):
                if count < dstSize:
                    frm = count - distance
                    out[count] = out[frm] if frm >= 0 else 0
                count += 1
    return out if count else None


def decompPRS(data, dstSize):
    src, dstSize = _source(data, dstSize)
    return _decompressed(prs(src, dstSize))


def getPRSSize(data):
    src = _sizeSource(data)
    return sum(1 if c[0] == "lit" else c[2] for c in _prsCommands(src))


# --- LZNT1 (noesis.dll's own decoder) ---

def _lznt1(src, dstSize):
    """(decoded bytes or None, size); dstSize None: measure only, no destination limit."""
    n = len(src)
    measure = dstSize is None
    dst = 0xffffffff if measure else dstSize
    out = None if measure else bytearray(dstSize + 8)
    ip = op = 0

    def u8():
        nonlocal ip
        if ip < n:
            ip += 1
            return src[ip - 1]
        return 0

    def u16():
        nonlocal ip
        if ip + 2 <= n:
            ip += 2
            return src[ip - 2] | src[ip - 1] << 8
        return 0

    if n <= 1:
        return (bytearray() if not measure else None), 0
    while True:
        if op >= dst:
            break
        header = u16()
        if header & 0x7000 != 0x3000:
            break
        length = (header & 0xfff) + 1
        inEnd = ip + length
        if not header & 0x8000:
            if measure:
                op += length
                ip += length
            else:
                inEnd = min(inEnd, n)
                outEnd = min(op + length, dst)
                while ip < inEnd and op < outEnd:
                    out[op] = u8()
                    op += 1
        else:
            if inEnd > n:
                break
            chunk = op
            lengthBits = 12
            done = False
            while ip < inEnd and not done:
                if op >= dst:
                    break
                flags = u8()
                for bit in range(8):
                    if ip >= inEnd:
                        done = True
                        break
                    if not (flags >> bit) & 1:
                        b = u8()
                        if not measure:
                            out[op] = b
                        op += 1
                        continue
                    while (1 << (16 - lengthBits)) < op - chunk and lengthBits > 1:
                        lengthBits -= 1
                    token = u16()
                    dist = (token >> lengthBits) + 1
                    count = (token & ((1 << lengthBits) - 1)) + 3
                    if measure:
                        op += count
                        continue
                    end = min(op + count, dst)
                    while op < end:
                        frm = op - dist
                        out[op] = out[frm] if frm >= chunk else 0
                        op += 1
        if ip >= n - 1:
            break
    if measure:
        return None, pyarg.toCInt(op)
    return out[:op], op


def decompLZNT1(data, dstSize, unused=0):
    src, dstSize = _source(data, dstSize)
    return bytearray(_lznt1(src, dstSize)[0])


def getLZNT1Size(data):
    return _lznt1(_sizeSource(data), None)[1]


# --- LZS01 (4 KiB-window LZSS) ---

def lzs01(src, dstSize):
    """Decomp_LZS01: dstSize bytes, or None when nothing was decoded. Input running out inside
    a flag byte keeps the remaining tokens going on the last bytes read, as in the engine."""
    n = len(src)
    buf = bytearray(dstSize)
    pos = out = 0
    b0 = b1 = 0
    while pos < n:
        flags = src[pos]
        pos += 1
        for bit in range(8):
            if not (flags >> bit) & 1:
                if pos < n:
                    b0 = src[pos]
                    pos += 1
                if pos < n:
                    b1 = src[pos]
                    pos += 1
                count = (b1 & 0xf) + 3
                ofs = ((b1 & 0xf0) << 4) | b0
                frm = out - ((out - ofs - 0x12) & 0xfff)
                if len(buf) < out + count:
                    buf.extend(bytes(out + count - len(buf)))
                for _ in range(count):
                    buf[out] = 0 if frm < 0 else buf[frm]
                    out += 1
                    frm += 1
            elif pos < n:
                if len(buf) <= out:
                    buf.extend(bytes(out + 1 - len(buf)))
                buf[out] = src[pos]
                pos += 1
                out += 1
    if out == 0:
        return None
    del buf[out:]
    return buf[:dstSize] + bytes(max(0, dstSize - out))


def decompLZS01(data, dstSize, unused=0):
    src, dstSize = _source(data, dstSize)
    return _decompressed(lzs01(src, dstSize))
