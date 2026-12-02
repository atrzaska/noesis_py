"""rapi decompressors and compressors (ported from openoesis' decomp*.rs, after noesis.dll; the
argument checks and messages of the NoesisPython.dll wrappers).

Inflate/deflate use Python's zlib with the engine's window-bits rules and call pattern, LZMA
Python's lzma; LZ4, LZO1X, LZO2, PRS, LZNT1, LZS01, puff (decompPuff/decompBlast), FPK and LZJag are
pure-Python ports of the engine's decoders, as are LZH melt (rapi/lzh.py), XMemLZX
(rapi/lzx.py), Sega Channel SA (rapi/sega.py) and noesis_misc's RNC (rapi/rnc.py) and canonical
Huffman (rapi/huffman.py)."""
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


# --- LZO2 (Decomp_LZO2: segmented, bounds-checked LZO1X, Retro Studios' games) ---

_LZO2_INPUT_END = 1
_LZO2_OUTPUT_FULL = 2
_LZO2_BAD_DISTANCE = 4
_LZO2_ERROR = 8


def _lzo2Segment(src, out, base):
    """One segment of LZO1X data decoded into out[base:]; returns (bytes written, status).
    Stops at the first status bit (_LZO2_ERROR for a corrupt stream). Matches cannot reach
    before the segment's own output."""
    n = len(src)
    cap = len(out) - base
    st = [0, 0, 0]  # ip, op, status

    def byte():
        ip = st[0]
        if ip < n:
            st[0] = ip + 1
            return src[ip]
        st[2] |= _LZO2_INPUT_END
        return 1

    def length(code, mask):
        if code & mask:
            return code & mask
        extra = 0
        b = byte()
        while b == 0:
            extra += 255
            b = byte()
        return b + mask + extra

    def literals(count):
        ip, op = st[0], st[1]
        if ip + count > n:
            count = n - ip
            st[2] |= _LZO2_INPUT_END
        if op + count > cap:
            count = cap - op
            st[2] |= _LZO2_OUTPUT_FULL
        out[base + op:base + op + count] = src[ip:ip + count]
        st[0] = ip + count
        st[1] = op + count

    def copy(dist, count):
        op = st[1]
        if dist > op:
            st[2] |= _LZO2_BAD_DISTANCE
            return
        if op + count > cap:
            count = cap - op
            st[2] |= _LZO2_OUTPUT_FULL
        p = base + op
        if dist >= count:
            out[p:p + count] = out[p - dist:p - dist + count]
        else:  # overlapping: repeats
            for k in range(count):
                out[p + k] = out[p + k - dist]
        st[1] = op + count

    code = byte()
    if code > 17:
        literals(code - 17)
        code = byte()
        if code < 16:
            st[2] |= _LZO2_ERROR
    afterLiterals = False
    while st[2] == 0:
        if code < 16:
            if afterLiterals:
                dist = (code >> 2) + 1 + byte() * 4
                count = 2
            else:
                literals(length(code, 15) + 3)
                code = byte()
                afterLiterals = False
                if code >= 16:
                    continue
                dist = (code >> 2) + 0x801 + byte() * 4
                count = 3
            trailing = code
        elif code >= 64:
            count = (code >> 5) + 1
            dist = ((code >> 2) & 7) + 1 + byte() * 8
            trailing = code
        elif code < 32:
            m = length(code, 7)
            lo = byte()
            hi = byte()
            d = (lo >> 2) + ((code & 8) + 8) * 0x800 + hi * 64
            if d == 0x4000:
                if m != 1:
                    st[2] |= _LZO2_ERROR
                break
            dist = d
            count = m + 2
            trailing = lo
        else:
            m = length(code, 31)
            lo = byte()
            hi = byte()
            dist = hi * 64 + 1 + (lo >> 2)
            count = m + 2
            trailing = lo
        copy(dist, count)
        afterLiterals = trailing & 3 != 0
        if afterLiterals:
            literals(trailing & 3)
        code = byte()
    return st[1], st[2]


def lzoSegmented(src, dstSize):
    """Decomp_LZO2: segments of a big-endian u16 size and that many bytes of LZO1X data
    (clipped to the input), each decoded into the remaining destination. A segment stops at
    the end of its input, a full destination or a bad distance; only a corrupt stream fails
    (None). Output is exactly dstSize bytes (zero where nothing was written). Where the
    engine would read segment headers past the end of the input this stops."""
    out = bytearray(dstSize)
    done = at = 0
    while done < dstSize and at + 2 <= len(src):
        size = min(src[at] << 8 | src[at + 1], len(src) - at - 2)
        at += 2
        written, status = _lzo2Segment(src[at:at + size], out, done)
        if status & _LZO2_ERROR:
            return None
        done += written
        at += size
    return out


def decompLZO2(data, dstSize, unused=0):
    src, dstSize = _source(data, dstSize)
    return _decompressed(lzoSegmented(src, dstSize))


# --- puff (zlib's contrib/puff, behind Decomp_Puff and Decomp_Blast) ---

_PUFF_LBASE = (3, 4, 5, 6, 7, 8, 9, 10, 11, 13, 15, 17, 19, 23, 27, 31, 35, 43, 51, 59, 67, 83,
               99, 115, 131, 163, 195, 227, 258)
_PUFF_LEXT = (0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 2, 2, 2, 2, 3, 3, 3, 3, 4, 4, 4, 4, 5, 5, 5, 5, 0)
_PUFF_DISTS = (1, 2, 3, 4, 5, 7, 9, 13, 17, 25, 33, 49, 65, 97, 129, 193, 257, 385, 513, 769,
               1025, 1537, 2049, 3073, 4097, 6145, 8193, 12289, 16385, 24577)
_PUFF_DEXT = (0, 0, 0, 0, 1, 1, 2, 2, 3, 3, 4, 4, 5, 5, 6, 6, 7, 7, 8, 8, 9, 9, 10, 10, 11, 11,
              12, 12, 13, 13)
_PUFF_ORDER = (16, 17, 18, 0, 8, 7, 9, 6, 10, 5, 11, 4, 12, 3, 13, 2, 14, 1, 15)


def _puffConstruct(lengths):
    """puff's construct(): (count, symbol, left); left 0 complete, > 0 incomplete, < 0
    over-subscribed."""
    count = [0] * 16
    for l in lengths:
        count[l] += 1
    symbol = [0] * len(lengths)
    if count[0] == len(lengths):
        return count, symbol, 0
    left = 1
    for length in range(1, 16):
        left = (left << 1) - count[length]
        if left < 0:
            return count, symbol, left
    offs = [0] * 16
    for length in range(1, 15):
        offs[length + 1] = offs[length] + count[length]
    for sym, l in enumerate(lengths):
        if l:
            symbol[offs[l]] = sym
            offs[l] += 1
    return count, symbol, left


class _Puff:
    """puff(): run() returns (code, bytes written): 0 ok, 1 output full, 2 input exhausted,
    negative for bad data. The older version noesis.dll embeds: no check for a missing
    end-of-block code; an incomplete code is allowed when it has a single symbol."""

    def __init__(self, src, dstSize):
        self.src = src
        self.out = bytearray(dstSize)
        self.outcnt = self.incnt = self.bitbuf = self.bitcnt = 0

    def bits(self, need):
        val = self.bitbuf
        while self.bitcnt < need:
            if self.incnt >= len(self.src):
                raise _Short
            val |= self.src[self.incnt] << self.bitcnt
            self.incnt += 1
            self.bitcnt += 8
        self.bitbuf = val >> need
        self.bitcnt -= need
        return val & ((1 << need) - 1)

    def decode(self, h):
        count, symbol = h[0], h[1]
        code = first = index = 0
        for length in range(1, 16):
            code |= self.bits(1)
            c = count[length]
            if code - c < first:
                return symbol[index + code - first]
            index += c
            first = (first + c) << 1
            code <<= 1
        return -10

    def stored(self):
        self.bitbuf = self.bitcnt = 0
        src, i = self.src, self.incnt
        if i + 4 > len(src):
            return 2
        length = src[i] | src[i + 1] << 8
        if src[i + 2] != (~length & 0xff) or src[i + 3] != (~length >> 8 & 0xff):
            return -2
        i += 4
        self.incnt = i
        if i + length > len(src):
            return 2
        if self.outcnt + length > len(self.out):
            return 1
        self.out[self.outcnt:self.outcnt + length] = src[i:i + length]
        self.outcnt += length
        self.incnt = i + length
        return 0

    def codes(self, lencode, distcode):
        out = self.out
        while True:
            symbol = self.decode(lencode)
            if symbol < 0:
                return symbol
            if symbol < 256:
                if self.outcnt == len(out):
                    return 1
                out[self.outcnt] = symbol
                self.outcnt += 1
            elif symbol > 256:
                symbol -= 257
                if symbol >= 29:
                    return -10
                length = _PUFF_LBASE[symbol] + self.bits(_PUFF_LEXT[symbol])
                symbol = self.decode(distcode)
                if symbol < 0:
                    return symbol
                dist = _PUFF_DISTS[symbol] + self.bits(_PUFF_DEXT[symbol])
                if dist > self.outcnt:
                    return -11
                if self.outcnt + length > len(out):
                    return 1
                for _ in range(length):
                    out[self.outcnt] = out[self.outcnt - dist]
                    self.outcnt += 1
            else:
                return 0

    def fixed(self):
        lengths = [8] * 144 + [9] * 112 + [7] * 24 + [8] * 8
        return self.codes(_puffConstruct(lengths), _puffConstruct([5] * 30))

    def dynamic(self):
        nlen = self.bits(5) + 257
        ndist = self.bits(5) + 1
        ncode = self.bits(4) + 4
        if nlen > 286 or ndist > 30:
            return -3
        lengths = [0] * (286 + 30)
        for o in _PUFF_ORDER[:ncode]:
            lengths[o] = self.bits(3)
        lencode = _puffConstruct(lengths[:19])
        if lencode[2] != 0:
            return -4
        index = 0
        while index < nlen + ndist:
            symbol = self.decode(lencode)
            if symbol < 0:
                return symbol
            if symbol < 16:
                lengths[index] = symbol
                index += 1
                continue
            length = 0
            if symbol == 16:
                if index == 0:
                    return -5
                length = lengths[index - 1]
                symbol = 3 + self.bits(2)
            elif symbol == 17:
                symbol = 3 + self.bits(3)
            else:
                symbol = 11 + self.bits(7)
            if index + symbol > nlen + ndist:
                return -6
            lengths[index:index + symbol] = [length] * symbol
            index += symbol
        lencode = _puffConstruct(lengths[:nlen])
        err = lencode[2]
        if err < 0 or (err > 0 and nlen - lencode[0][0] != 1):
            return -7
        distcode = _puffConstruct(lengths[nlen:nlen + ndist])
        err = distcode[2]
        if err < 0 or (err > 0 and ndist - distcode[0][0] != 1):
            return -8
        return self.codes(lencode, distcode)

    def run(self):
        try:
            while True:
                last = self.bits(1)
                kind = self.bits(2)
                if kind == 0:
                    err = self.stored()
                elif kind == 1:
                    err = self.fixed()
                elif kind == 2:
                    err = self.dynamic()
                else:
                    err = -1
                if err != 0 or last:
                    break
        except _Short:
            err = 2
        return err, self.outcnt


def puff(src):
    """Decomp_Puff (Decomp_Blast is the same engine function) as rapi.decompPuff/decompBlast
    return it. The engine zeroes the destination length it hands to puff, so any decoded byte
    stops puff with "output full" and the length it reports back stays 0: the result is
    always empty, or None (the wrapper's "Decompression failure.") when puff reports bad data
    before the first output byte. (Not zlib: zlib rejects streams puff accepts and the other
    way round, and the result here never depends on more than the first symbols.)"""
    code, _ = _Puff(src, 0).run()
    return bytearray() if code >= 0 else None


def decompPuff(data, dstSize, unused=0):
    src, dstSize = _source(data, dstSize)
    return _decompressed(puff(src))


decompBlast = decompPuff


# --- FPK (Decomp_FPK, noesis.dll 18007ada0 / 180079230) ---

def fpk(src, dstSize):
    """An LZ77 with an MSB-first flag bit stream interleaved with the byte stream: dstSize
    bytes, zero past the decoded data. Bytes read past the end of the input are zero; the bit
    reader stops early (with the bits so far) once the input position is at the end."""
    n = len(src)
    dst = bytearray(dstSize)
    pos = bitsLeft = cur = out = 0

    def byteAt(ofs):
        return src[ofs] if ofs < n else 0

    while pos < n:
        # bits(1)
        if bitsLeft == 0:
            cur = src[pos]
            pos += 1
            bitsLeft = 8
        flag = cur >> 7
        cur = (cur << 1) & 0xff
        bitsLeft -= 1
        if flag:
            if out < dstSize:
                if n <= pos:
                    return dst
                dst[out] = src[pos]
                pos += 1
                out += 1
            continue
        # bits(1), then bits(2), each stopping at the end of the input
        kind = 0
        if pos < n:
            if bitsLeft == 0:
                cur = src[pos]
                pos += 1
                bitsLeft = 8
            kind = cur >> 7
            cur = (cur << 1) & 0xff
            bitsLeft -= 1
        if kind == 0:
            v = 0
            for _ in range(2):
                if n <= pos:
                    break
                v *= 2
                if bitsLeft == 0:
                    cur = src[pos]
                    pos += 1
                    bitsLeft = 8
                v |= cur >> 7
                cur = (cur << 1) & 0xff
                bitsLeft -= 1
            count = v + 2
            ofs = byteAt(pos) - 0x100
            pos += 1
        else:
            b1 = byteAt(pos + 1)
            ofs = ((byteAt(pos) - 0x100) << 8 | b1) >> 3
            if b1 & 7 == 0:
                count = byteAt(pos + 2) + 1
                pos += 3
            else:
                count = (b1 & 7) + 2
                pos += 2
        frm = ofs + out
        for _ in range(count):
            if out >= dstSize:
                break
            if frm < 0 or frm >= out:
                dst[out] = 0
            else:
                dst[out] = dst[frm]
                frm += 1
            out += 1
    return dst


def decompFPK(data, dstSize, unused=0):
    src, dstSize = _source(data, dstSize)
    return bytearray(fpk(src, dstSize))


# --- LZH melt (rapi/lzh.py) / XMemLZX (rapi/lzx.py) ---

def decompLZHMelt(data, dstSize, unused=0):
    from rapi.lzh import lzhMelt

    src, dstSize = _source(data, dstSize)
    return lzhMelt(src, dstSize)


def getLZHMeltSize(data):
    from rapi.lzh import lzhMeltSize

    return lzhMeltSize(_sizeSource(data))


def decompXMemLZX(data, dstSize, windowBits=17, resetInterval=-1, frameSize=-1):
    from rapi.lzx import xmemLzx

    windowBits = pyarg.cint(windowBits)
    resetInterval = pyarg.cint(resetInterval)
    frameSize = pyarg.cint(frameSize)
    src, dstSize = _source(data, dstSize)
    return _decompressed(xmemLzx(src, dstSize, windowBits, resetInterval, frameSize))


# --- LZJag (NoesisPython's own decoder) ---

def lzjag(dst, src, indexBits, lengthBits, breakeven):
    """The LZJag decoder of NoesisPython (decompLZJag/getLZJagSize, openoesis decomp.rs): an
    LZSS bit stream read MSB-first. A set flag bit is a literal byte; otherwise an
    `indexBits` window position (0 ends the stream) and a `lengthBits` count copy
    `count + breakeven + 1` bytes from a zeroed `1 << indexBits` ring buffer. `indexBits` 0
    selects 13/4/2. Writes into `dst` (a bytearray or None) as far as it reaches and returns
    the decompressed size. A read past the end stops decoding (the original would spin)."""
    if indexBits == 0:
        indexBits, lengthBits, breakeven = 13, 4, 2
    windowSize = 1 << (indexBits & 31)
    mask = windowSize - 1
    window = bytearray(windowSize)
    dstLen = len(dst) if dst is not None else 0
    totalBits = len(src) * 8
    pos = 0
    written = 0

    def read(bits):
        # None when the stream runs out (the position stays put)
        nonlocal pos
        if bits <= 0:
            return 0
        bits = min(bits, 32)
        if pos + bits > totalBits:
            return None
        end = pos + bits
        v = int.from_bytes(src[pos >> 3:(end + 7) >> 3], 'big')
        v = (v >> (-end & 7)) & ((1 << bits) - 1)
        pos = end
        return v

    while pos >> 3 < len(src):
        flag = read(1)
        if flag is None:
            break
        if flag:
            b = read(8)
            if b is None:
                break
            if written < dstLen:
                dst[written] = b
            window[written & mask] = b
            written += 1
            continue
        position = read(indexBits)
        if position is None or position == 0:
            break
        count = read(lengthBits)
        if count is None:
            break
        frm = position - 1
        for _ in range(count + breakeven + 1):
            b = window[frm & mask]
            if written < dstLen:
                dst[written] = b
            window[written & mask] = b
            written += 1
            frm = (frm & mask) + 1
    return written


def _lzjagSource(data):
    """decompLZJag/getLZJagSize: any buffer problem is "Bad buffer."."""
    src = _get(data)
    if not src:
        _fail("Bad buffer.")
    return src


def decompLZJag(data, dstSize, indexBits=0, lengthBits=0, breakeven=0):
    """Returns bytes (not a bytearray) of exactly `dstSize`, like the original."""
    dstSize = pyarg.cint(dstSize)
    indexBits, lengthBits, breakeven = pyarg.cint(indexBits), pyarg.cint(lengthBits), pyarg.cint(breakeven)
    src = _lzjagSource(data)
    if dstSize < 0:
        raise SystemError("Negative size passed to PyBytes_FromStringAndSize")
    out = bytearray(dstSize)
    lzjag(out, src, indexBits, lengthBits, breakeven)
    return bytes(out)


def getLZJagSize(data, indexBits=0, lengthBits=0, breakeven=0):
    indexBits, lengthBits, breakeven = pyarg.cint(indexBits), pyarg.cint(lengthBits), pyarg.cint(breakeven)
    return pyarg.toCInt(lzjag(None, _lzjagSource(data), indexBits, lengthBits, breakeven))


# --- noesis_misc extensions: RNC (rapi/rnc.py), canonical Huffman (rapi/huffman.py) ---

def _extension(data, dstSize, f):
    """The noesis_misc extension wrappers (decompRNC, decompHuffmanCanonical): the result is
    as long as the extension reports."""
    dstSize = pyarg.cint(dstSize)
    src = _get(data)
    if not src:
        _fail("Bad params.")
    out = f(src, max(dstSize, 0))
    if out is None:
        _fail("Failed to decompress data.")
    return bytearray(out)


def decompRNC(data, dstSize):
    from rapi.rnc import rnc

    return _extension(data, dstSize, rnc)


def decompHuffmanCanonical(data, dstSize):
    from rapi import huffman

    return _extension(data, dstSize, huffman.decomp)


def compressHuffmanCanonical(data):
    from rapi import huffman

    src = _get(data)
    if not src:
        _fail("Bad params.")
    out = huffman.compress(src)
    # the original encodes into a buffer of twice the input plus 1 KiB
    if len(out) > len(src) * 2 + 0x400:
        _fail("Failed to compress data.")
    return bytearray(out)


# --- Sega Channel SA (rapi/sega.py) ---

def decompSegaChanSA(data, dstSize, unused=0):
    """Decomp_SegaChannel_SA fails only when its byte count overflows to negative."""
    from rapi import sega

    src, dstSize = _source(data, dstSize)
    out = bytearray(dstSize)
    if sega.decomp(out, src, dstSize) < 0:
        _fail("Decompression failure.")
    return out


def getSegaChanSASize(data):
    from rapi import sega

    src = _sizeSource(data)
    # the wrapper passes no destination and twice the source size plus 16 KiB as its size
    return sega.decomp(None, src, (len(src) * 2 + 0x4000) & 0xffffffff)


def compressSegaChanSA(data):
    from rapi import sega

    src = _get(data)
    if not src:
        _fail("Bad params.")
    cap = (len(src) * 2 + 0x4000) & 0xffffffff
    out, size = sega.compress(src, cap)
    if pyarg.toCInt(size) < 1:
        _fail("Failed to compress data.")
    # the stream never outgrows the buffer in practice; past it the original reads the heap
    out = out[:size] + bytes(max(0, size - len(out)))
    return out
