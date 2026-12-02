"""Rob Northen Compression (ProPack) methods 1 and 2 behind rapi.decompRNC, ported from
openoesis' rnc.rs (after noesis_misc's NoesisMisc_Decomp_RNC, a port of the rnc_propack
library, without an encryption key). The original streams through 64 KiB windows; this works
on whole buffers, which produces the same bytes. Pure-Python bit loops (about 1 MB/s)."""

# Bytes past the end of the packed data read as zero; a stream that keeps going this far
# beyond it is treated as corrupt (the original would run off its buffer).
OVERREAD_LIMIT = 16


def crc16(data):
    """CRC-16/ARC, RNC's checksum for both the packed and the unpacked data."""
    crc = 0
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


class _Corrupt(Exception):
    pass


class _Unpacker:
    def __init__(self, src):
        self.src = src
        self.at = 0
        self.bitbuf = 0
        self.bitcount = 0
        self.out = bytearray()
        self.processed = 0

    def byte(self):
        if self.at >= len(self.src) + OVERREAD_LIMIT:
            raise _Corrupt()
        b = self.src[self.at] if self.at < len(self.src) else 0
        self.at += 1
        return b

    def peek(self, n):
        v = 0
        for i in range(n):
            j = self.at + i
            v |= (self.src[j] if j < len(self.src) else 0) << (8 * i)
        return v

    def bits1(self, n):
        """Method 1 bits: LSB-first from 16-bit little-endian words, with the next word kept
        above them for table lookups."""
        value = 0
        for i in range(n):
            if self.bitcount == 0:
                lo = self.byte()
                hi = self.byte()
                self.bitbuf = lo | hi << 8 | self.peek(2) << 16
                self.bitcount = 16
            value |= (self.bitbuf & 1) << i
            self.bitbuf >>= 1
            self.bitcount -= 1
        return value

    def bits2(self, n):
        """Method 2 bits: MSB-first from single bytes."""
        value = 0
        for _ in range(n):
            if self.bitcount == 0:
                self.bitbuf = self.byte()
                self.bitcount = 8
            value = value << 1 | (self.bitbuf >> 7 & 1)
            self.bitcount -= 1
            self.bitbuf = self.bitbuf << 1 & 0xff
        return value

    def literal(self):
        self.out.append(self.byte())

    def copy(self, distance, count):
        """Copy `count` bytes from `distance` back; bytes before the start of the output read
        as 0."""
        out = self.out
        for _ in range(count):
            out.append(out[len(out) - distance] if distance <= len(out) else 0)

    def table(self):
        """One method 1 Huffman table: 16 entries of [code, depth]."""
        table = [[0, 0] for _ in range(16)]
        count = min(self.bits1(5), 16)
        if count == 0:
            return table
        for entry in table[:count]:
            entry[1] = self.bits1(4)
        val = 0
        div = 0x80000000
        for depth in range(1, 17):
            for entry in table[:count]:
                if entry[1] == depth:
                    v = val // div
                    code = 0
                    for _ in range(depth):
                        code = code << 1 | (v & 1)
                        v >>= 1
                    entry[0] = code
                    val = (val + div) & 0xffffffff
            div >>= 1
        return table

    def decode(self, table):
        for index, (code, depth) in enumerate(table):
            if depth != 0 and code == self.bitbuf & ((1 << depth) - 1):
                break
        else:
            raise _Corrupt()
        self.bits1(depth)
        if index < 2:
            return index
        return self.bits1(index - 1) | 1 << (index - 1)

    def method1(self, unpacked):
        while self.processed < unpacked:
            raw = self.table()
            pos = self.table()
            ln = self.table()
            subchunks = self.bits1(16)
            if subchunks == 0:
                continue
            while True:
                subchunks -= 1
                n = self.decode(raw)
                self.processed = (self.processed + n) & 0xffffffff
                if n:
                    for _ in range(n):
                        self.literal()
                    # re-peek the bytes after the literals above the bits still pending
                    mask = (1 << self.bitcount) - 1
                    self.bitbuf = (self.peek(3) << self.bitcount | (self.bitbuf & mask)) & 0xffffffff
                if subchunks == 0:
                    break
                distance = self.decode(pos) + 1
                count = self.decode(ln) + 2
                self.processed = (self.processed + count) & 0xffffffff
                self.copy(distance, count)

    def distance2(self):
        """Method 2 distance: optional high bits, then a byte."""
        hi = 0
        if self.bits2(1):
            hi = self.bits2(1)
            if self.bits2(1):
                hi = ((hi | 2) << 1) | self.bits2(1)
                if not self.bits2(1):
                    hi = hi << 1 | self.bits2(1)
            elif hi == 0:
                hi = self.bits2(1) + 2
        return (hi << 8 | self.byte()) + 1

    def method2(self, unpacked):
        while self.processed < unpacked:
            while True:
                if not self.bits2(1):
                    self.literal()
                    self.processed = (self.processed + 1) & 0xffffffff
                    continue
                if self.bits2(1):
                    break
                count = self.bits2(1) + 4
                if self.bits2(1):
                    count = ((count - 1) << 1) + self.bits2(1)
                if count == 9:
                    n = self.bits2(4) * 4 + 12
                    self.processed = (self.processed + n) & 0xffffffff
                    for _ in range(n):
                        self.literal()
                else:
                    distance = self.distance2()
                    self.processed = (self.processed + count) & 0xffffffff
                    self.copy(distance, count)
            if not self.bits2(1):
                distance = self.byte() + 1
                self.processed = (self.processed + 2) & 0xffffffff
                self.copy(distance, 2)
                continue
            if not self.bits2(1):
                count = 3
            else:
                count = self.byte() + 8
                if count == 8:
                    # end of a chunk
                    self.bits2(1)
                    continue
            distance = self.distance2()
            self.processed = (self.processed + count) & 0xffffffff
            self.copy(distance, count)


def rnc(src, dstSize):
    """NoesisMisc_Decomp_RNC: the unpacked data cut to at most `dstSize` bytes, or None when
    the header, either checksum or the stream is bad."""
    if len(src) < 0x12 or src[:3] != b"RNC":
        return None
    method = src[3] & 3
    unpacked = int.from_bytes(src[4:8], 'big')
    packed = int.from_bytes(src[8:12], 'big')
    unpackedCrc = int.from_bytes(src[12:14], 'big')
    packedCrc = int.from_bytes(src[14:16], 'big')
    if 0x12 + packed > len(src):
        return None
    data = src[0x12:0x12 + packed]
    if crc16(data) != packedCrc:
        return None
    u = _Unpacker(data)
    flag = u.bits2 if method == 2 else u.bits1
    try:
        # a "locked" stream, then one needing a decryption key: neither is supported
        if flag(1) or flag(1):
            return None
        if method == 1:
            u.method1(unpacked)
        elif method == 2:
            u.method2(unpacked)
    except _Corrupt:
        return None
    if crc16(u.out) != unpackedCrc:
        return None
    return u.out[:dstSize]
