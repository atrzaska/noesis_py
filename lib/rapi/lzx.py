"""XMemDecompress LZX behind rapi.decompXMemLZX, ported from openoesis' lzx.rs (after the
engine's Decomp_XMemLZX, noesis.dll 18014b890, 18014dce0, 18014dd00): an old libmspack lzxd
(lzxd_init 18014c150, lzxd_decompress 18014c2e0, make_decode_table 18014b930, read_lens
18014bb70) with Noesis' changes:

- the frame size is a parameter (default 0x8000);
- a negative reset interval selects Xbox framing: at every frame start the input is
  byte-aligned and a chunk header is skipped (0xFF + u16 frame size + u16 block size, another
  byte >= 0x80 + u16, or a nonzero u16); 00 00 resets the decoder state and reads R0-R2 as
  single bytes, and a second 00 00 in a row ends the stream. Below -1, the state is also reset
  every (-interval - 1) frames.

The engine's input callback hands out zeros once the data runs out, so reading never fails.
Window bytes not yet written read as zero (the engine's window is uninitialized), and writes
the engine would make past the window (frame sizes above the window size) fail the stream
instead."""

MAINTREE_MAXSYMBOLS = 656
LENGTH_MAXSYMBOLS = 250
PRETREE_MAXSYMBOLS = 20
ALIGNED_MAXSYMBOLS = 8
LENTABLE_SAFETY = 64

ERR_DECRUNCH = 11
M32 = 0xffffffff


def _i32(v):
    v &= M32
    return v - (1 << 32) if v & 0x80000000 else v


def _staticTables():
    extra = [0] * 51
    base = [0] * 51
    j = 0
    for i in range(0, 50, 2):
        extra[i] = extra[i + 1] = j
        if i != 0 and j < 17:
            j += 1
    extra[50] = 17
    b = 0
    for i in range(51):
        base[i] = b
        b = (b + (1 << extra[i])) & M32
    return extra, base


EXTRA_BITS, POSITION_BASE = _staticTables()


def makeDecodeTable(nsyms, nbits, length, table):
    """make_decode_table: True when the lengths do not form a usable code."""
    pos = 0
    tableMask = 1 << nbits
    bitMask = tableMask >> 1
    nextSymbol = bitMask
    for bitNum in range(1, nbits + 1):
        for sym in range(nsyms):
            if length[sym] != bitNum:
                continue
            leaf = pos
            pos += bitMask
            if pos > tableMask:
                return True
            table[leaf:leaf + bitMask] = [sym] * bitMask
        bitMask >>= 1
    if pos == tableMask:
        return False
    for sym in range(pos, tableMask):
        table[sym] = 0xffff
    pos <<= 16
    tableMask <<= 16
    bitMask = 1 << 15
    n = len(table)
    for bitNum in range(nbits + 1, 17):
        for sym in range(nsyms):
            if length[sym] != bitNum:
                continue
            leaf = pos >> 16
            for fill in range(bitNum - nbits):
                if leaf < n and table[leaf] == 0xffff:
                    k = nextSymbol << 1
                    if k + 1 >= n:
                        return True
                    table[k] = 0xffff
                    table[k + 1] = 0xffff
                    table[leaf] = nextSymbol & 0xffff
                    nextSymbol += 1
                if leaf >= n:
                    return True
                leaf = table[leaf] << 1
                if (pos >> (15 - fill)) & 1:
                    leaf += 1
            if leaf >= n:
                return True
            table[leaf] = sym
            pos += bitMask
            if pos > tableMask:
                return True
        bitMask >>= 1
    if pos == tableMask:
        return False
    return any(length[:nsyms])


class _Error(Exception):
    def __init__(self, code=ERR_DECRUNCH):
        self.code = code


class _Lzx:
    def __init__(self, src, dstSize, windowBits, resetInterval, frameSize):
        self.src = src
        self.iPtr = 0
        self.bitBuffer = 0
        self.bitsLeft = 0
        self.windowSize = 1 << windowBits
        self.window = bytearray(self.windowSize)
        self.windowPosn = 0
        self.framePosn = 0
        self.frame = 0
        self.resetInterval = resetInterval
        self.frameSizeParam = frameSize
        self.length = dstSize & M32
        self.offset = 0
        self.r = [1, 1, 1]
        self.blockLength = 0
        self.blockRemaining = 0
        self.blockType = 0
        self.headerRead = False
        self.intelFilesize = 0
        self.intelCurpos = 0
        self.intelStarted = False
        self.posnSlots = {21: 50, 20: 42}.get(windowBits, windowBits * 2)
        self.pretreeLen = [0] * (PRETREE_MAXSYMBOLS + LENTABLE_SAFETY)
        self.maintreeLen = [0] * (MAINTREE_MAXSYMBOLS + LENTABLE_SAFETY)
        self.lengthLen = [0] * (LENGTH_MAXSYMBOLS + LENTABLE_SAFETY)
        self.alignedLen = [0] * (ALIGNED_MAXSYMBOLS + LENTABLE_SAFETY)
        self.pretreeTable = [0] * ((1 << 6) + PRETREE_MAXSYMBOLS * 2)
        self.maintreeTable = [0] * ((1 << 12) + MAINTREE_MAXSYMBOLS * 2)
        self.lengthTable = [0] * ((1 << 12) + LENGTH_MAXSYMBOLS * 2)
        self.alignedTable = [0] * ((1 << 7) + ALIGNED_MAXSYMBOLS * 2)
        # (table, lengths, table bits, max symbols)
        self.trees = {
            "pre": (self.pretreeTable, self.pretreeLen, 6, PRETREE_MAXSYMBOLS),
            "main": (self.maintreeTable, self.maintreeLen, 12, MAINTREE_MAXSYMBOLS),
            "length": (self.lengthTable, self.lengthLen, 12, LENGTH_MAXSYMBOLS),
            "aligned": (self.alignedTable, self.alignedLen, 7, ALIGNED_MAXSYMBOLS),
        }
        self.streamEnded = False

    # --- bit input (16-bit little-endian words, MSB first) ---

    def byte(self):
        i = self.iPtr
        self.iPtr = i + 1
        return self.src[i] if 0 <= i < len(self.src) else 0

    def ensure(self, n):
        while self.bitsLeft < n:
            b0 = self.byte()
            b1 = self.byte()
            self.bitBuffer = (self.bitBuffer | ((b1 << 8 | b0) << ((16 - self.bitsLeft) & 0x1f))) & M32
            self.bitsLeft += 16

    def remove(self, n):
        self.bitBuffer = 0 if n >= 32 else (self.bitBuffer << n) & M32
        self.bitsLeft -= n

    def readBits(self, n):
        if n == 0:
            return 0
        self.ensure(n)
        v = self.bitBuffer >> ((32 - n) & 0x1f)
        self.remove(n)
        return v

    def readHuffsym(self, tree):
        self.ensure(16)
        bitBuffer = self.bitBuffer
        table, lens, bits, maxsym = self.trees[tree]
        sym = table[bitBuffer >> (32 - bits)]
        if sym >= maxsym:
            i = 1 << (32 - bits)
            while True:
                i >>= 1
                if i == 0:
                    raise _Error
                idx = ((sym * 2) & 0xffff) | (1 if bitBuffer & i else 0)
                if idx >= len(table):
                    raise _Error
                sym = table[idx]
                if sym < maxsym:
                    break
        self.remove(lens[sym])
        return sym

    def build(self, tree):
        table, lens, bits, maxsym = self.trees[tree]
        if makeDecodeTable(maxsym, bits, lens, table):
            raise _Error

    def readLens(self, lens, first, last):
        """read_lens (18014bb70) into the main or length tree lengths."""
        for x in range(20):
            self.pretreeLen[x] = self.readBits(4)
        self.build("pre")
        x = first
        n = len(lens)
        while x < last:
            z = self.readHuffsym("pre")
            if z == 17:
                run, value = self.readBits(4) + 4, 0
            elif z == 18:
                run, value = self.readBits(5) + 20, 0
            elif z == 19:
                run = self.readBits(1) + 4
                z = self.readHuffsym("pre")
                value = (lens[x] if x < n else 0) - z
                if value < 0:
                    value += 17
            else:
                run = 1
                value = (lens[x] if x < n else 0) - z
                if value < 0:
                    value += 17
            value &= 0xff
            for _ in range(run):
                if x < n:
                    lens[x] = value
                x += 1

    def resetState(self):
        """lzxd_reset_state (18014c0f0)"""
        self.r = [1, 1, 1]
        self.blockRemaining = 0
        self.blockType = 0
        self.headerRead = False
        self.maintreeLen[:MAINTREE_MAXSYMBOLS] = [0] * MAINTREE_MAXSYMBOLS
        self.lengthLen[:LENGTH_MAXSYMBOLS] = [0] * LENGTH_MAXSYMBOLS

    def xboxHeader(self):
        """The Xbox chunk header read at a frame start for a negative reset interval. Returns
        False when two 00 00 headers in a row end the stream."""
        if self.bitsLeft > 0:
            self.iPtr -= self.bitsLeft // 8
        reset = False
        while True:
            b0 = self.byte()
            self.bitBuffer = 0
            self.bitsLeft = 0
            if b0 >= 0x80:
                self.byte()
                self.byte()
                if b0 == 0xff:
                    self.byte()
                    self.byte()
                return True
            b1 = self.byte()
            if b0 != 0 or b1 != 0:
                return True
            if reset:
                return False
            self.resetState()
            self.r = [self.byte(), self.byte(), self.byte()]
            reset = True

    def copyMatch(self, matchOffset, matchLength):
        ws = self.windowSize
        wp = self.windowPosn
        window = self.window
        if ws < ((wp + matchLength) & M32):
            raise _Error
        if wp < matchOffset:
            j = (matchOffset - wp) & M32
            if ws < _i32(j) or j > ws:
                # (j > ws: the engine's offset would point before its window)
                raise _Error
            src = ws - j
            dst = wp
            i = matchLength
            if j < i:
                i -= j
                window[dst:dst + j] = window[src:src + j]
                dst += j
                src = 0
            for k in range(i):
                window[dst + k] = window[src + k]
        else:
            src = wp - matchOffset
            if matchOffset >= matchLength:
                window[wp:wp + matchLength] = window[src:src + matchLength]
            else:
                for k in range(matchLength):
                    window[wp + k] = window[src + k]

    def decodeRun(self, thisRun, aligned):
        """One verbatim or aligned run of at least thisRun bytes; returns what is left
        (negative when the last match overran)."""
        window = self.window
        while thisRun > 0:
            mainElement = self.readHuffsym("main")
            if mainElement < 256:
                if self.windowPosn >= self.windowSize:
                    raise _Error
                window[self.windowPosn] = mainElement
                self.windowPosn += 1
                thisRun -= 1
                continue
            mainElement -= 256
            matchLength = mainElement & 7
            if matchLength == 7:
                matchLength += self.readHuffsym("length")
            matchLength += 2
            slot = mainElement >> 3
            r0, r1, r2 = self.r
            if slot == 0:
                matchOffset = r0
            elif slot == 1:
                self.r = [r1, r0, r2]
                matchOffset = r1
            elif slot == 2:
                self.r = [r2, r1, r0]
                matchOffset = r2
            else:
                if slot == 3:
                    off = 1
                else:
                    extra = EXTRA_BITS[slot]
                    base = (POSITION_BASE[slot] - 2) & M32
                    if not aligned:
                        off = base + self.readBits(extra)
                    elif extra > 3:
                        v = self.readBits(extra - 3)
                        a = self.readHuffsym("aligned")
                        off = base + (v << 3) + a
                    elif extra == 3:
                        off = base + self.readHuffsym("aligned")
                    elif extra > 0:
                        off = base + self.readBits(extra)
                    else:
                        off = 1
                    off &= M32
                self.r = [off, r0, r1]
                matchOffset = off
            self.copyMatch(matchOffset, matchLength)
            thisRun -= matchLength
            self.windowPosn += matchLength
        return thisRun

    def decompress(self, out):
        """lzxd_decompress (18014c2e0) of len(out) bytes; returns the libmspack error code."""
        outBytes = len(out) & M32
        endFrame = (_cdiv(_i32(self.offset + outBytes), _i32(self.frameSizeParam)) + 1) & M32
        while self.frame < endFrame:
            try:
                outBytes = self.frameStep(out, outBytes)
            except _Error as e:
                return e.code
            if self.streamEnded:
                break
        return ERR_DECRUNCH if outBytes != 0 else 0

    def frameStep(self, out, outBytes):
        if self.resetInterval < 0:
            if not self.xboxHeader():
                self.streamEnded = True
                return outBytes
            if self.resetInterval < -1 and self.frame % ((-self.resetInterval - 1) & M32) == 0:
                self.resetState()
            if self.frame == 0:
                self.resetState()
        elif self.resetInterval != 0 and self.frame % self.resetInterval == 0:
            if self.blockRemaining != 0:
                raise _Error
            self.resetState()
        if not self.headerRead:
            i = j = 0
            if self.readBits(1):
                i = self.readBits(16)
                j = self.readBits(16)
            self.intelFilesize = _i32(i << 16 | j)
            self.headerRead = True
        frameSize = self.frameSizeParam
        if self.length != 0:
            left = (self.length - self.offset) & M32
            if _i32(left) < _i32(frameSize):
                frameSize = left
        bytesTodo = _i32(self.framePosn - self.windowPosn + frameSize)
        while bytesTodo > 0:
            if self.blockRemaining == 0:
                if self.blockType == 3 and self.blockLength & 1:
                    self.iPtr += 1
                self.blockType = self.readBits(3)
                i = self.readBits(16)
                j = self.readBits(8)
                self.blockLength = (i << 8 | j) & M32
                self.blockRemaining = self.blockLength
                if self.blockType in (1, 2):
                    if self.blockType == 2:
                        for k in range(8):
                            self.alignedLen[k] = self.readBits(3)
                        self.build("aligned")
                    self.readLens(self.maintreeLen, 0, 256)
                    self.readLens(self.maintreeLen, 256, 256 + self.posnSlots * 8)
                    self.build("main")
                    if self.maintreeLen[0xe8] != 0:
                        self.intelStarted = True
                    self.readLens(self.lengthLen, 0, LENGTH_MAXSYMBOLS - 1)
                    self.build("length")
                elif self.blockType == 3:
                    self.intelStarted = True
                    self.ensure(16)
                    if self.bitsLeft > 16:
                        self.iPtr -= 2
                    self.bitsLeft = 0
                    self.bitBuffer = 0
                    r = []
                    for _ in range(3):
                        b = [self.byte() for _ in range(4)]
                        r.append(b[0] | b[1] << 8 | b[2] << 16 | b[3] << 24)
                    self.r = r
                else:
                    raise _Error
            thisRun = min(_i32(self.blockRemaining), bytesTodo)
            bytesTodo -= thisRun
            self.blockRemaining = (self.blockRemaining - thisRun) & M32
            if self.blockType == 1:
                left = self.decodeRun(thisRun, False)
            elif self.blockType == 2:
                left = self.decodeRun(thisRun, True)
            elif self.blockType == 3:
                start = self.windowPosn
                if thisRun > 0:
                    if start + thisRun > len(self.window):
                        raise _Error
                    i = self.iPtr
                    chunk = self.src[i:i + thisRun] if 0 <= i < len(self.src) else b""
                    self.window[start:start + thisRun] = chunk + bytes(thisRun - len(chunk))
                    self.iPtr = i + thisRun
                self.windowPosn = (self.windowPosn + thisRun) & M32
                left = 0
            else:
                raise _Error
            if left < 0:
                if self.blockRemaining < -left:
                    raise _Error
                self.blockRemaining += left
        # re-align the bitstream to 16 bits
        if 1 <= self.bitsLeft < 16:
            self.ensure(16)
        k = self.bitsLeft & 15
        if k:
            self.remove(k)
        # the frame, E8-translated when needed
        fs = frameSize
        fp = self.framePosn
        frame = bytearray(self.window[fp:fp + fs])
        if len(frame) < fs:
            frame += bytes(fs - len(frame))
        if self.intelStarted and self.intelFilesize != 0 and self.frame <= 0x8000 and frameSize > 10:
            filesize = self.intelFilesize
            curpos = self.intelCurpos
            end = fs - 10
            i = 0
            while i < end:
                if frame[i] != 0xe8:
                    i += 1
                    curpos = _i32(curpos + 1)
                    continue
                i += 1
                absv = _i32(frame[i] | frame[i + 1] << 8 | frame[i + 2] << 16 | frame[i + 3] << 24)
                if absv >= _i32(-curpos) and absv < filesize:
                    rel = _i32(absv - curpos) if absv >= 0 else _i32(absv + filesize)
                    frame[i:i + 4] = (rel & M32).to_bytes(4, "little")
                i += 4
                curpos = _i32(curpos + 5)
            self.intelCurpos = _i32(self.intelCurpos + frameSize)
        elif self.intelFilesize != 0:
            self.intelCurpos = _i32(self.intelCurpos + frameSize)
        n = max(min(_i32(outBytes), _i32(frameSize)), 0)
        o = self.offset
        if o + n > len(out):
            raise _Error(4)
        out[o:o + n] = frame[:n]
        self.framePosn = (self.framePosn + frameSize) & M32
        self.offset += n
        self.frame += 1
        outBytes -= n
        if self.windowPosn == self.windowSize:
            self.windowPosn = 0
        if self.framePosn == self.windowSize:
            self.framePosn = 0
        return outBytes


def _cdiv(a, b):
    """C integer division (truncating toward zero)."""
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b >= 0) else -q


def xmemLzx(src, dstSize, windowBits, resetInterval, frameSize):
    """Decomp_XMemLZX: dstSize bytes, or None when the engine reports failure. frameSize below
    zero means 0x8000."""
    frameSize = 0x8000 if frameSize < 0 else frameSize
    if not 15 <= windowBits <= 21 or frameSize == 0:
        return None
    lzx = _Lzx(src, dstSize, windowBits, resetInterval, frameSize)
    lzx.resetState()
    out = bytearray(dstSize)
    err = lzx.decompress(out)
    if err == 0 or err == 3 or (err == ERR_DECRUNCH and _i32(lzx.offset) > 0):
        return out
    return None
