""""Sega Channel SA" 16-bit LZ behind rapi.decompSegaChanSA / getSegaChanSASize /
compressSegaChanSA, ported from openoesis' sega.rs (after the engine's Decomp_SegaChannel_SA,
noesis.dll 18005a510, and Compress_SegaChannel_SA, 180069a40, 18005a3f0, 18005a320).

The stream is big-endian 16-bit words: a flag word (MSB first, one bit per token), then per
token either a literal word or a match word `distance << 4 | (count - 1)` in words.
Pure-Python loops: the decoder runs at a few MB/s, the compressor (the engine's brute-force
match search over 4095 words) at tens of KB/s."""
import array
import sys


def decomp(dst, src, dstSize):
    """Decomp_SegaChannel_SA: decodes into `dst` (a bytearray or None, writing at most
    `dstSize / 2` words) and returns the decoded byte count, including words past the end of
    `dst`, as a C int."""
    if len(src) < 2:
        return 0
    words = len(src) // 2
    limit = (dstSize & 0xffffffff) >> 1
    if dst is not None:
        limit = min(limit, len(dst) // 2)
    else:
        limit = 0
    written = 0
    at = 0
    while at < words:
        flags = src[at * 2] << 8 | src[at * 2 + 1]
        at += 1
        for _ in range(16):
            if words <= at:
                return _wrap(written)
            i = at * 2
            if not flags & 0x8000:
                if written < limit:
                    dst[written * 2:written * 2 + 2] = src[i:i + 2]
                written += 1
            else:
                m = src[i] << 8 | src[i + 1]
                count = (m & 0xf) + 1
                frm = written - (m >> 4)
                for _ in range(count):
                    if written < limit:
                        o = written * 2
                        if frm < 0:
                            dst[o] = dst[o + 1] = 0
                        else:
                            dst[o] = dst[frm * 2]
                            dst[o + 1] = dst[frm * 2 + 1]
                    written += 1
                    frm += 1
            at += 1
            flags <<= 1
    return _wrap(written)


def _wrap(written):
    v = (written * 2) & 0xffffffff
    return v - (1 << 32) if v & 0x80000000 else v


def _findMatch(buf, cur):
    """18005a320: the longest earlier match (2..=16 words, at most 0xfff words back) for the
    words at `cur`, as (distance, length), or None."""
    base = cur - 0xfff if cur >= 0xfff else 0
    best = 0
    bestDist = 0
    word = buf[cur]
    cand = base
    while True:
        # the candidates holding the current word, in order
        try:
            cand = buf.index(word, cand, cur)
        except ValueError:
            break
        dist = cur - cand
        n = 0
        c = cand
        while c != cur:
            c += 1
            n += 1
            if buf[c + dist] != buf[c]:
                break
        if n > 1 and best < n:
            bestDist = dist
            if n > 16:
                return bestDist, 16
            best = n
        cand += 1
    return (bestDist, best) if best else None


def _swap(w):
    return (w >> 8 | w << 8) & 0xffff


def _compressBlock(buf, cur, words):
    """18005a3f0: up to 399 flag words of tokens for `words` source words starting at `cur`;
    a block that ends the data gets a terminating match word 0. Words are stored as the engine
    stores them (byte-swapped tokens in native order). Returns (words, new cur)."""
    out = []
    left = words
    bit = 0x0100  # the byte-swapped 1, rotated right before each token
    bitsLeft = 0
    flagAt = 0
    flagWords = 400
    while True:
        if bitsLeft == 0:
            flagWords -= 1
            if flagWords == 0:
                return out, cur
            flagAt = len(out)
            out.append(0)
            bitsLeft = 16
        bit = (bit >> 1 | bit << 15) & 0xffff
        bitsLeft -= 1
        found = _findMatch(buf, cur) if left >= 0x11 else None
        if found is not None:
            dist, n = found
            out.append(_swap(dist << 4 | (n - 1)))
            left -= n
            cur += n
            out[flagAt] |= bit
        else:
            out.append(buf[cur])
            cur += 1
            left -= 1
        if left < 1:
            break
    if bitsLeft == 0:
        flagAt = len(out)
        out.append(0)
    bit = (bit >> 1 | bit << 15) & 0xffff
    out[flagAt] |= bit
    out.append(0)
    return out, cur


def compress(src, dstSize):
    """Compress_SegaChannel_SA into a buffer of `dstSize` bytes. Returns the buffer and the
    stream size (u32); chunks that do not fit `dstSize` are left out of the buffer (zero), as
    in the engine, but still counted."""
    srcLen = len(src)
    pad = srcLen * 2 + 0x100000
    # native-endian (little) words of the source, zero padded like the engine's work buffer
    n = (pad + 1) // 2 + 1
    data = bytes(src) + bytes(n * 2 - srcLen)
    words = array.array('H')
    words.frombytes(data)
    if sys.byteorder == 'big':
        words.byteswap()
    buf = words.tolist()
    dst = bytearray(dstSize)
    total = 0
    remaining = srcLen
    cur = 0
    while remaining > 0:
        start = cur
        out, cur = _compressBlock(buf, cur, remaining >> 1)
        size = len(out) * 2
        if size < 1:
            break
        if total + size <= dstSize and total <= dstSize and min(dstSize - total, size) != 0:
            for i, w in enumerate(out):
                o = total + i * 2
                dst[o] = w & 0xff
                dst[o + 1] = w >> 8
        total = (total + size) & 0xffffffff
        remaining -= (cur - start) * 2
    return dst, total
