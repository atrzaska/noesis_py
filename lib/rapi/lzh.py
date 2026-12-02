"""LHA -lh5- "melt" (Okumura's ar002 decoder: 8 KiB dictionary, NC 510, NP 14, NT 19) behind
rapi.decompLZHMelt / getLZHMeltSize, ported from openoesis' lzh.rs (after the engine's
Decomp_LZHMelt / Noesis_GetLZHMeltSize, noesis.dll 18016ff00 and the routines below it).

The engine keeps the decoder in globals and reads through a 0xfe0-byte input buffer; past the
end of the input the bit reader yields zeros. When only measuring (getLZHMeltSize) running out
of input stops decoding; when decompressing, decoding continues on zero bits until the
destination size is reached. Table writes that would leave their arrays in the original
(corrupt data) are dropped."""

DICSIZ = 0x2000
NC = 0x1fe
NT = 0x13
NP = 0xe
PT_LEN_SIZE = 0x18  # pt_len has 0x18 bytes of storage in the engine (followed by c_table)
TREE_SIZE = 2 * NC - 1
_READ = 0xfe0


def _get(arr, i):
    return arr[i] if 0 <= i < len(arr) else 0


def _set(arr, i, v):
    if 0 <= i < len(arr):
        arr[i] = v


class _Melt:
    def __init__(self, src, measure):
        self.src = src
        self.inPos = 0
        self.measure = measure
        self.eof = False
        self.bufPos = 0  # the input buffer is a window of src: [bufPos, bufPos + bufLeft)
        self.bufLeft = 0
        self.bitbuf = 0
        self.subbitbuf = 0
        self.bitcount = 0
        self.blocksize = 0
        self.left = [0] * TREE_SIZE
        self.right = [0] * TREE_SIZE
        self.cLen = [0] * NC
        self.ptLen = [0] * PT_LEN_SIZE
        self.cTable = [0] * 4096
        self.ptTable = [0] * 256
        self.copyLeft = 0
        self.copyPos = 0
        self.fillbuf(16)

    def fillbuf(self, n):
        bitbuf = (self.bitbuf << (n & 0x1f)) & 0xffff
        count = self.bitcount
        if count < n:
            while True:
                n -= self.bitcount
                bitbuf |= ((self.subbitbuf & 0xffff) << (n & 0x1f)) & 0xffff
                if self.bufLeft == 0:
                    # the input callback: up to 0xfe0 bytes
                    got = min(_READ, len(self.src) - self.inPos)
                    self.bufPos = self.inPos
                    self.inPos += got
                    self.bufLeft = got
                    if got == 0 and self.measure:
                        self.eof = True
                if self.bufLeft == 0:
                    self.subbitbuf = 0
                else:
                    self.bufLeft -= 1
                    self.subbitbuf = self.src[self.bufPos]
                    self.bufPos += 1
                count = 8
                self.bitcount = 8
                if n <= 8:
                    break
        self.bitcount = count - n
        self.bitbuf = bitbuf | ((self.subbitbuf >> (self.bitcount & 0x1f)) & 0xffff)

    def getbits(self, n):
        x = (self.bitbuf >> ((16 - n) & 0x1f)) & 0xffff
        self.fillbuf(n)
        return x

    def walk(self, j, limit, mask):
        left, right, bitbuf = self.left, self.right, self.bitbuf
        while j > limit:
            j = _get(right, j) if bitbuf & mask else _get(left, j)
            mask >>= 1
        return j

    def makeTable(self, nchar, pt, tablebits):
        """make_table (18016f3e0) for the c (pt False) or pt table. `a` mirrors the engine's
        stack array: start[i] is a[i + 1], count[i] and later weight[i] are a[0x15 + i]
        (lengths above 16 from corrupt data read these as the engine does; slots it leaves
        uninitialized are zero here). Returns True for a bad table, which is left as it was."""
        bitlen = self.ptLen[:min(nchar, PT_LEN_SIZE)] if pt else self.cLen[:nchar]
        table = self.ptTable if pt else self.cTable
        a = [0] * 64
        for l in bitlen:
            if 0x15 + l < 64:
                a[0x15 + l] = (a[0x15 + l] + 1) & 0xffff
        a[2] = 0
        for i in range(1, 17):
            a[i + 2] = ((a[0x15 + i] << (16 - i)) + a[i + 1]) & 0xffff
        if a[0x12] != 0:
            return True
        tb = tablebits
        jutbits = 16 - tablebits
        for i in range(1, tb + 1):
            a[i + 1] >>= jutbits
            a[0x15 + i] = 1 << (tb - i)
        for i in range(tb + 1, 17):
            a[0x15 + i] = 1 << (16 - i)
        i = a[tb + 2] >> jutbits
        tableLen = 1 << tb
        if i != 0 and i < tableLen:
            for k in range(i, tableLen):
                table[k] = 0
        avail = nchar
        mask = 1 << (15 - tablebits)
        left, right = self.left, self.right
        for ch, length in enumerate(bitlen):
            if length == 0:
                continue
            k = _get(a, length + 1)
            nextcode = _get(a, 0x15 + length) + k
            if length > tb:
                kk = k
                # p: (array, index)
                p = (table, kk >> jutbits)
                for _ in range(length - tb):
                    if _get(*p) == 0:
                        if avail < TREE_SIZE:
                            right[avail] = 0
                            left[avail] = 0
                        _set(p[0], p[1], avail & 0xffff)
                        avail += 1
                    node = _get(*p)
                    p = (right, node) if kk & mask else (left, node)
                    kk = (kk * 2) & 0xffffffff
                _set(p[0], p[1], ch)
            else:
                end = min(nextcode, len(table))
                for t in range(k, end):
                    table[t] = ch
            if length + 1 < 64:
                a[length + 1] = nextcode & 0xffff
        return False

    def readPtLen(self, nn, nbit, iSpecial):
        """read_pt_len (18016f690)"""
        ptLen = self.ptLen
        n = self.getbits(nbit)
        if n == 0:
            c = self.getbits(nbit)
            for i in range(nn):
                _set(ptLen, i, 0)
            self.ptTable[:] = [c] * 256
            return
        i = 0
        while True:
            c = self.bitbuf >> 13
            if c == 7:
                mask = 0x1000
                while mask & self.bitbuf:
                    mask >>= 1
                    c += 1
            self.fillbuf(3 if c < 7 else c - 3)
            _set(ptLen, i, c & 0xff)
            i += 1
            if i == iSpecial:
                c = self.getbits(2)
                for k in range(c):
                    _set(ptLen, i + k, 0)
                i += c
            if i >= n:
                break
        for k in range(max(i, 0), nn):
            _set(ptLen, k, 0)
        self.makeTable(nn, True, 8)

    def readCLen(self):
        """read_c_len (18016f810)"""
        cLen = self.cLen
        n = self.getbits(9)
        if n == 0:
            c = self.getbits(9)
            cLen[:] = [0] * NC
            self.cTable[:] = [c] * 4096
            return
        i = 0
        while True:
            c = self.walk(self.ptTable[self.bitbuf >> 8], 0x12, 0x80)
            self.fillbuf(_get(self.ptLen, c))
            if c < 3:
                if c == 0:
                    run = 1
                elif c == 1:
                    run = self.getbits(4) + 3
                else:
                    run = self.getbits(9) + 0x14
                for _ in range(run):
                    _set(cLen, i, 0)
                    i += 1
            else:
                _set(cLen, i, (c - 2) & 0xff)
                i += 1
            if i >= n:
                break
        if i <= 0x1fd:
            for k in range(max(i, 0), NC):
                cLen[k] = 0
        self.makeTable(NC, False, 12)

    def decodeC(self):
        """decode_c (18016f9d0)"""
        if self.blocksize == 0:
            self.blocksize = self.getbits(16)
            self.readPtLen(NT, 5, 3)
            self.readCLen()
            self.readPtLen(NP, 4, -1)
        self.blocksize = (self.blocksize - 1) & 0xffffffff
        j = self.walk(self.cTable[self.bitbuf >> 4], 0x1fd, 8)
        self.fillbuf(_get(self.cLen, j))
        return j

    def decodeP(self):
        """decode_p (18016faa0)"""
        j = self.walk(self.ptTable[self.bitbuf >> 8], 0xd, 0x80)
        self.fillbuf(_get(self.ptLen, j))
        if j == 0:
            return 0
        return (((1 << ((j - 1) & 0x1f)) & 0xffff) + self.getbits(j - 1)) & 0xffff

    def decode(self, count, buf):
        """decode (18016fb90): up to `count` bytes into the dictionary buffer."""
        i = 0
        while True:
            self.copyLeft -= 1
            if self.copyLeft < 0:
                break
            buf[i] = buf[self.copyPos]
            self.copyPos = (self.copyPos + 1) & (DICSIZ - 1)
            i += 1
            if i == count:
                return i
        c = self.decodeC()
        while True:
            if self.eof:
                return i
            if c < 0x100:
                buf[i] = c
                i += 1
                if i == count:
                    return i
            else:
                self.copyLeft = c - 0xfd
                p = self.decodeP()
                self.copyPos = (i - p - 1) & (DICSIZ - 1)
                while True:
                    self.copyLeft -= 1
                    if self.copyLeft < 0:
                        break
                    buf[i] = buf[self.copyPos]
                    self.copyPos = (self.copyPos + 1) & (DICSIZ - 1)
                    i += 1
                    if i == count:
                        return i
            c = self.decodeC()


def lzhMelt(src, dstSize):
    """Decomp_LZHMelt: exactly dstSize bytes."""
    out = bytearray()
    m = _Melt(src, False)
    buf = bytearray(DICSIZ)
    left = dstSize
    while left:
        n = min(left, DICSIZ)
        m.decode(n, buf)
        out += buf[:n]
        left -= n
    return out


def lzhMeltSize(src):
    """Noesis_GetLZHMeltSize: the bytes decoded until the input runs out."""
    m = _Melt(src, True)
    buf = bytearray(DICSIZ)
    total = 0
    while True:
        n = m.decode(DICSIZ, buf)
        if n == 0:
            break
        total += n
        if total > 0x7fffffff:
            # the engine's counter would wrap; corrupt data that never ends
            break
    return total if total <= 0x7fffffff else total - (1 << 32)
