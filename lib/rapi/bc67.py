"""BC6H and BC7 block decoding behind rapi.imageDecodeDXT (FOURCC_BC6H / BC6S / BC7), ported
from openoesis-core's image_codecs/bc67.rs, itself a port of DirectXTex's BC6HBC7.cpp
(D3DX_BC6H::Decode, D3DX_BC7::Decode), which noesis.dll embeds (engine 18008e950 / 180090910).

Vectorised with numpy: the blocks' 128 bits are unpacked LSB first, blocks are grouped by mode,
and each mode's fixed header layout is read as columns; the per-texel index fields (whose
widths depend on the partition shape's anchor texels) are gathered through per-shape start/
length tables. Integer arithmetic as in the Rust (i32 there, int64 here: no value overflows
either), so the results are bit-exact with openoesis.

BC6H tables: BC6_INFO per mode is (partitions, transformed, index precision, [[endpoint A,
endpoint B] precision per region] as rgb); BC6_DESC gives (field, bit) for each header bit
(fields: 0 none, 1 mode, 2 shape, 3..6 red w/x/y/z, 7..10 green, 11..14 blue)."""
import functools

import numpy as np

from rapi.bc67_tables import (BC6_DESC, BC6_INFO, BC6_MODE_TO_INFO, FIXUP, PARTITION, WEIGHTS2, WEIGHTS3,
                              WEIGHTS4)

_PARTITION = np.array(PARTITION, dtype=np.intp)  # (3, 64, 16)
_WEIGHTS = {2: np.array(WEIGHTS2, np.int64), 3: np.array(WEIGHTS3, np.int64), 4: np.array(WEIGHTS4, np.int64)}
_MODE_TO_INFO = np.array(BC6_MODE_TO_INFO, dtype=np.int64)

# BC7 modes: (partitions, partition bits, p-bits, rotation bits, index mode bits, index
# precision, second index precision, RGBA precision, RGBA precision with p-bit)
BC7_INFO = [
    (2, 4, 6, 0, 0, 3, 0, (4, 4, 4, 0), (5, 5, 5, 0)),
    (1, 6, 2, 0, 0, 3, 0, (6, 6, 6, 0), (7, 7, 7, 0)),
    (2, 6, 0, 0, 0, 2, 0, (5, 5, 5, 0), (5, 5, 5, 0)),
    (1, 6, 4, 0, 0, 2, 0, (7, 7, 7, 0), (8, 8, 8, 0)),
    (0, 0, 0, 2, 1, 2, 3, (5, 5, 5, 6), (5, 5, 5, 6)),
    (0, 0, 0, 2, 0, 2, 2, (7, 7, 7, 8), (7, 7, 7, 8)),
    (0, 0, 2, 0, 0, 4, 0, (7, 7, 7, 7), (8, 8, 8, 8)),
    (1, 6, 4, 0, 0, 2, 0, (5, 5, 5, 5), (6, 6, 6, 6)),
]


def _unpackBits(blocks):
    """(N, 16) uint8 blocks -> (N, 128) uint8 bits, LSB first."""
    return np.unpackbits(blocks, axis=1, bitorder="little")


def _field(bits, pos, n):
    """The n-bit LSB-first value at bit `pos` of every block, as int64."""
    if n == 0:
        return np.zeros(len(bits), np.int64)
    return bits[:, pos:pos + n].astype(np.int64) @ (np.int64(1) << np.arange(n, dtype=np.int64))


@functools.lru_cache(maxsize=None)
def _indexLayout(partitions, prec, start):
    """(64 shapes, 16) start bit and width of each texel's index: `prec` bits, one less for the
    anchor (fix-up) texels of the shape's regions."""
    lengths = np.full((64, 16), prec, np.int64)
    for shape in range(64):
        for p in range(partitions + 1):
            lengths[shape, FIXUP[partitions][shape][p]] = prec - 1
    starts = start + np.concatenate([np.zeros((64, 1), np.int64), np.cumsum(lengths, axis=1)[:, :-1]], axis=1)
    return starts, lengths


def _indices(bits, shapes, partitions, prec, start):
    """(N, 16) texel indices read at `start` for each block's partition shape."""
    starts, lengths = _indexLayout(partitions, prec, start)
    st, ln = starts[shapes], lengths[shapes]
    k = np.arange(prec, dtype=np.int64)
    pos = np.minimum(st[..., None] + k, 127)
    b = np.take_along_axis(bits, pos.reshape(len(bits), -1), axis=1).reshape(pos.shape).astype(np.int64)
    return (np.where(k < ln[..., None], b, 0) << k).sum(axis=-1)


# --- BC7 ------------------------------------------------------------------------------------

def decodeBC7(blocks):
    """(N, 16) uint8 BC7 blocks -> (N, 16 texels, 4) uint8 RGBA. Blocks without a mode (first
    byte 0) are all zero."""
    n = len(blocks)
    out = np.zeros((n, 16, 4), np.uint8)
    if not n:
        return out
    bits = _unpackBits(blocks)
    head = bits[:, :8]
    first = np.argmax(head, axis=1)
    hasMode = head.any(axis=1)
    for mode, (partitions, partBits, pbits, rotBits, imBits, iprec, iprec2, prec, precP) in enumerate(BC7_INFO):
        sel = np.nonzero(hasMode & (first == mode))[0]
        if not len(sel):
            continue
        b = bits[sel]
        k = len(sel)
        pos = mode + 1
        shape = _field(b, pos, partBits)
        pos += partBits
        rotation = _field(b, pos, rotBits)
        pos += rotBits
        indexMode = _field(b, pos, imBits)
        pos += imBits
        endpoints = (partitions + 1) << 1
        c = np.zeros((k, 6, 4), np.int64)
        for ch in range(4):
            for e in range(endpoints):
                c[:, e, ch] = _field(b, pos, prec[ch])
                pos += prec[ch]
        p = [_field(b, pos + i, 1) for i in range(pbits)]
        pos += pbits
        if pbits:
            for i in range(endpoints):
                pi = i * pbits // endpoints
                for ch in range(4):
                    if prec[ch] != precP[ch]:
                        c[:, i, ch] = (c[:, i, ch] << 1) | p[pi]
        for ch in range(4):
            if ch == 3 and precP[3] == 0:
                c[:, :endpoints, 3] = 255
            else:
                q = precP[ch]
                v = (c[:, :endpoints, ch] << (8 - q)) & 0xFF
                c[:, :endpoints, ch] = v | (v >> q)
        w1 = _indices(b, shape, partitions, iprec, pos)
        pos += 16 * iprec - (partitions + 1)
        if iprec2:
            w2 = _indices(b, np.zeros(k, np.int64), 0, iprec2, pos)
            first1, second = _WEIGHTS[iprec][w1], _WEIGHTS[iprec2][w2]
            im0 = (indexMode == 0)[:, None]
            wc = np.where(im0, first1, second)
            wa = np.where(im0, second, first1)
        else:
            wc = wa = _WEIGHTS[iprec][w1]
        region = _PARTITION[partitions][shape]  # (k, 16)
        rows = np.arange(k)[:, None]
        e0 = c[rows, region << 1]  # (k, 16, 4)
        e1 = c[rows, (region << 1) + 1]
        px = np.empty((k, 16, 4), np.int64)
        px[..., :3] = (e0[..., :3] * (64 - wc[..., None]) + e1[..., :3] * wc[..., None] + 32) >> 6
        px[..., 3] = (e0[..., 3] * (64 - wa) + e1[..., 3] * wa + 32) >> 6
        px &= 0xFF
        for r, ch in ((1, 0), (2, 1), (3, 2)):
            rot = rotation == r
            if rot.any():
                px[rot, :, ch], px[rot, :, 3] = px[rot, :, 3].copy(), px[rot, :, ch].copy()
        out[sel] = px.astype(np.uint8)
    return out


# --- BC6H -----------------------------------------------------------------------------------

def _signExtend(v, prec):
    if prec == 0 or prec >= 32:
        return v
    return np.where(v & (1 << (prec - 1)), v | (np.int64(-1) << prec), v)


def _unquantize(comp, prec, signed):
    if not signed:
        if prec >= 15:
            return comp
        return np.where(comp == 0, 0, np.where(comp == (1 << prec) - 1, 0xFFFF, ((comp << 16) + 0x8000) >> prec))
    if prec >= 16:
        return comp
    c = np.abs(comp)
    unq = np.where(c == 0, 0, np.where(c >= (1 << (prec - 1)) - 1, 0x7FFF, ((c << 15) + 0x4000) >> (prec - 1)))
    return np.where(comp < 0, -unq, unq)


def _finishUnquantize(comp, signed):
    if not signed:
        return (comp * 31) >> 6
    return np.where(comp < 0, -(((-comp) * 31) >> 5), (comp * 31) >> 5)


def decodeBC6H(blocks, signed):
    """(N, 16) uint8 BC6H blocks -> (N, 16 texels, 4) float32 RGBA (alpha 1), the half floats
    as XMConvertHalfToFloat gives them. Reserved modes give opaque black."""
    n = len(blocks)
    out = np.zeros((n, 16, 4), np.float32)
    out[..., 3] = 1.0
    if not n:
        return out
    bits = _unpackBits(blocks)
    m2 = _field(bits, 0, 2)
    info = _MODE_TO_INFO[np.where(m2 < 2, m2, _field(bits, 0, 5))]
    for m in range(14):
        sel = np.nonzero(info == m)[0]
        if not len(sel):
            continue
        partitions, transformed, iprec, prec = BC6_INFO[m]
        b = bits[sel]
        k = len(sel)
        headerBits = 82 if partitions else 65
        ep = np.zeros((k, 2, 2, 3), np.int64)  # [region][A/B][rgb]
        shape = np.zeros(k, np.int64)
        bad = np.zeros(k, bool)
        for cur in range(2 if m < 2 else 5, headerBits):
            field, bit = BC6_DESC[m][cur]
            if field == 1:
                continue
            v = b[:, cur].astype(np.int64)
            if field == 2:
                shape |= v << bit
            elif 3 <= field <= 14:
                f = field - 3
                which = f % 4
                ep[:, which // 2, which % 2, f // 4] |= v << bit
            else:
                bad |= v != 0
        base = prec[0][0]
        if signed:
            for c in range(3):
                ep[:, 0, 0, c] = _signExtend(ep[:, 0, 0, c], base[c])
        if signed or transformed:
            for p in range(partitions + 1):
                for c in range(3):
                    if p:
                        ep[:, p, 0, c] = _signExtend(ep[:, p, 0, c], prec[p][0][c])
                    ep[:, p, 1, c] = _signExtend(ep[:, p, 1, c], prec[p][1][c])
        if transformed:
            for c in range(3):
                mask = (1 << base[c]) - 1
                a = ep[:, 0, 0, c]
                for p, e in ((0, 1), (1, 0), (1, 1)):
                    ep[:, p, e, c] = (ep[:, p, e, c] + a) & mask
                    if signed:
                        ep[:, p, e, c] = _signExtend(ep[:, p, e, c], base[c])
        index = _indices(b, shape, partitions, iprec, headerBits)
        w = _WEIGHTS[3 if partitions else 4][index]
        region = _PARTITION[partitions][shape]
        rows = np.arange(k)[:, None]
        for c in range(3):
            lo = _unquantize(ep[rows, region, 0, c], base[c], signed)
            hi = _unquantize(ep[rows, region, 1, c], base[c], signed)
            v = _finishUnquantize((lo * (64 - w) + hi * w + 32) >> 6, signed)
            half = np.where(v < 0, 0x8000 | (-v), v) if signed else v
            texels = (half & 0xFFFF).astype(np.uint16).view(np.float16).astype(np.float32)
            out[sel, :, c] = np.where(bad[:, None], np.float32(0), texels)
    return out
