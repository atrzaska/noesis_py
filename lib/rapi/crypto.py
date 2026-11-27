"""rapi.decryptAES/encryptAES (ported from openoesis' crypto.rs): AES-128/192/256, ECB without
an IV, CBC with one. No padding: a trailing partial block is passed through unchanged.
Pure Python (table based); fine for keys and headers, slow for large archives."""


def _tables():
    sbox = [0] * 256
    p = q = 1
    while True:  # multiplicative inverse via generator 3, affine transform
        p = p ^ ((p << 1) & 0xff) ^ (0x1b if p & 0x80 else 0)
        q ^= q << 1
        q ^= q << 2
        q ^= q << 4
        q &= 0xff
        if q & 0x80:
            q ^= 0x09
        x = q ^ ((q << 1 | q >> 7) & 0xff) ^ ((q << 2 | q >> 6) & 0xff) ^ ((q << 3 | q >> 5) & 0xff) ^ (
            (q << 4 | q >> 4) & 0xff)
        sbox[p] = x ^ 0x63
        if p == 1:
            break
    sbox[0] = 0x63
    inv = [0] * 256
    for i, v in enumerate(sbox):
        inv[v] = i
    return sbox, inv


SBOX, INV_SBOX = _tables()


def _xt(a):
    return ((a << 1) ^ (0x1b if a & 0x80 else 0)) & 0xff


def _mul(a, b):
    r = 0
    while b:
        if b & 1:
            r ^= a
        a = _xt(a)
        b >>= 1
    return r


MUL = {k: [_mul(i, k) for i in range(256)] for k in (2, 3, 9, 11, 13, 14)}


def _expand(key):
    nk = len(key) // 4
    rounds = nk + 6
    w = [list(key[4 * i:4 * i + 4]) for i in range(nk)]
    rcon = 1
    for i in range(nk, 4 * (rounds + 1)):
        t = list(w[i - 1])
        if i % nk == 0:
            t = [SBOX[b] for b in t[1:] + t[:1]]
            t[0] ^= rcon
            rcon = _xt(rcon)
        elif nk > 6 and i % nk == 4:
            t = [SBOX[b] for b in t]
        w.append([a ^ b for a, b in zip(w[i - nk], t)])
    return [sum(w[4 * r:4 * r + 4], []) for r in range(rounds + 1)]


def _encrypt(s, keys):
    s = [a ^ b for a, b in zip(s, keys[0])]
    m2, m3 = MUL[2], MUL[3]
    for r in range(1, len(keys)):
        s = [SBOX[b] for b in s]
        s = [s[(i + 4 * (i % 4)) % 16] for i in range(16)]  # shift rows (column-major state)
        if r != len(keys) - 1:
            out = []
            for c in range(4):
                a0, a1, a2, a3 = s[4 * c:4 * c + 4]
                out += [m2[a0] ^ m3[a1] ^ a2 ^ a3, a0 ^ m2[a1] ^ m3[a2] ^ a3, a0 ^ a1 ^ m2[a2] ^ m3[a3],
                        m3[a0] ^ a1 ^ a2 ^ m2[a3]]
            s = out
        s = [a ^ b for a, b in zip(s, keys[r])]
    return s


def _decrypt(s, keys):
    s = [a ^ b for a, b in zip(s, keys[-1])]
    m9, m11, m13, m14 = MUL[9], MUL[11], MUL[13], MUL[14]
    for r in range(len(keys) - 2, -1, -1):
        s = [s[(i - 4 * (i % 4)) % 16] for i in range(16)]  # inverse shift rows
        s = [INV_SBOX[b] for b in s]
        s = [a ^ b for a, b in zip(s, keys[r])]
        if r:
            out = []
            for c in range(4):
                a0, a1, a2, a3 = s[4 * c:4 * c + 4]
                out += [m14[a0] ^ m11[a1] ^ m13[a2] ^ m9[a3], m9[a0] ^ m14[a1] ^ m11[a2] ^ m13[a3],
                        m13[a0] ^ m9[a1] ^ m14[a2] ^ m11[a3], m11[a0] ^ m13[a1] ^ m9[a2] ^ m14[a3]]
            s = out
    return s


def _buffer(obj):
    if obj is None or isinstance(obj, str):
        raise RuntimeError("Bad params.")
    try:
        return bytes(memoryview(obj).cast('B'))
    except TypeError:
        raise RuntimeError("Bad params.")


def aes(data, key, iv, encrypt):
    data, key = _buffer(data), _buffer(key)
    iv = None if iv is None else _buffer(iv)
    if len(key) not in (16, 24, 32) or (iv is not None and len(iv) != 16):
        raise RuntimeError("Bad params.")
    keys = _expand(key)
    out = bytearray(data)
    prev = list(iv) if iv is not None else None
    for at in range(0, len(data) - len(data) % 16, 16):
        block = list(data[at:at + 16])
        if encrypt:
            if prev is not None:
                block = [a ^ b for a, b in zip(block, prev)]
            res = _encrypt(block, keys)
            if prev is not None:
                prev = res
        else:
            res = _decrypt(block, keys)
            if prev is not None:
                res, prev = [a ^ b for a, b in zip(res, prev)], block
        out[at:at + 16] = bytes(res)
    return out


def decryptAES(data, key, iv=None):
    return aes(data, key, iv, False)


def encryptAES(data, key, iv=None):
    return aes(data, key, iv, True)
