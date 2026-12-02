"""noesis_misc's canonical Huffman byte coder (NoesisMisc_Decomp/Compress_HuffmanCanonical)
behind rapi.decompHuffmanCanonical / compressHuffmanCanonical, ported from openoesis'
huffman.rs.

Stream: a byte holding the longest code length minus one; for each length from 1, a symbol
count byte (0xff means the next byte plus 0x80) followed by that many symbol bytes; then the
codes, MSB of each code first, packed LSB-first into bytes. Codes of a length are assigned in
listed order, canonically. Pure-Python bit loops (about 1 MB/s)."""
import bisect


def decomp(src, dstSize):
    """Decode exactly `dstSize` symbols (the stream carries no size). None for codes that run
    out before `dstSize` symbols."""
    at = 0
    n = len(src)

    def byte():
        # header reads past the end yield 0
        nonlocal at
        b = src[at] if at < n else 0
        at = min(at + 1, n)
        return b

    lengths = byte() + 1
    symbols = []
    for _ in range(lengths):
        count = byte()
        if count == 0xff:
            count = byte() + 0x80
        symbols.append(bytes(byte() for _ in range(count)))
    # (count, symbols) per length
    tables = [(len(s), s) for s in symbols]
    empty = all(c == 0 for c, _ in tables)
    bitPos = at * 8
    totalBits = n * 8
    out = bytearray()
    while len(out) < dstSize:
        code = first = 0
        found = False
        for count, lst in tables:
            if bitPos >= totalBits:
                return None
            code |= src[bitPos >> 3] >> (bitPos & 7) & 1
            bitPos += 1
            if code - count < first:
                out.append(lst[code - first])
                found = True
                break
            first = (first + count) * 2
            code <<= 1
        if not found and empty:
            return None
    return out


def compress(src):
    """NoesisMisc_Compress_HuffmanCanonical. The 256 symbol entries are sorted by (code length,
    count, symbol). Leaves of the used symbols, in (count, symbol) order, are merged two at a
    time from the front of a weight-ordered list, each new node going before the nodes of equal
    weight; a symbol's code length is its depth. Codes are then assigned canonically in
    (length, symbol) order and each length's group is listed, with empty groups (count 0) for
    skipped lengths and counts of 0x80 or more escaped as 0xff, count - 0x80.

    With a single distinct byte the tree is one leaf of depth 0, and the original looks up entry
    255 of the re-sorted table (symbol 0xff, whatever the input) and codes the input with a
    stray entry; here (as in openoesis) those bytes take no bits, as for 0xff."""
    count = [0] * 256
    for b in src:
        count[b] += 1
    order = sorted(range(256), key=lambda s: (count[s], s))
    first = next((i for i, s in enumerate(order) if count[s]), 256)

    # nodes: weight and parent; leaves first
    weight = [count[s] for s in order[first:]]
    parent = [-1] * len(weight)
    lst = list(range(len(weight)))
    keys = list(weight)  # the weights of lst, kept sorted alongside it
    while len(lst) > 1:
        a, b = lst[0], lst[1]
        node = len(weight)
        w = weight[a] + weight[b]
        weight.append(w)
        parent.append(-1)
        parent[a] = parent[b] = node
        del lst[:2]
        del keys[:2]
        at = bisect.bisect_left(keys, w)
        lst.insert(at, node)
        keys.insert(at, w)
    length = [0] * 256
    for leaf, s in enumerate(order[first:]):
        nd = leaf
        while parent[nd] != -1:
            nd = parent[nd]
            length[s] = (length[s] + 1) & 0xff
    order = sorted(range(256), key=lambda s: (length[s], s))

    # canonical codes and the (count, first index) of each non-empty length group
    code = [0] * 256
    groups = []
    current, nxt, inGroup, start = 1, 0, 0, first
    for i in range(first, 256):
        s = order[i]
        ln = length[s]
        if ln > current:
            if inGroup:
                groups.append((inGroup, start))
                inGroup = 0
            nxt = (nxt << (ln - current)) & 0xffffffff
            current = ln
            start = i
        code[s] = nxt
        nxt = (nxt + 1) & 0xffffffff
        inGroup += 1
    groups.append((inGroup, start))

    out = bytearray([(len(groups) - 1) & 0xff])
    padding = 0
    previous = 0
    for n, start in groups:
        ln = length[order[start]] if start < 256 else 0
        while True:
            previous += 1
            if ln <= previous:
                break
            out.append(0)
            padding += 1
        previous = ln
        if n < 0x80:
            out.append(n)
        else:
            out.append(0xff)
            out.append((n - 0x80) & 0xff)
        out += bytes(order[start:start + n])
    if padding:
        out[0] = (padding + len(groups) - 1) & 0xff

    # the coded symbols' entries; a lone symbol is looked up as 0xff (see above)
    coded = [False] * 256
    for s in order[first:]:
        coded[s] = True
    # each symbol's bits, MSB first, as a string of '0'/'1' joined then packed LSB-first
    bitsOf = [format(code[s], '0%db' % length[s])[-length[s]:] if coded[s] and length[s] else ''
              for s in range(256)]
    stream = ''.join(bitsOf[b] for b in src)
    stream += '0' * (-len(stream) % 8)
    if stream:
        # LSB-first within each byte: reverse each 8-bit group
        out += bytes(int(stream[i:i + 8][::-1], 2) for i in range(0, len(stream), 8))
    return out
