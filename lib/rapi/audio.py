"""rapi ADPCM decoding (ported from openoesis' audio.rs): decodeADPCMBlock (noesis.dll's
Noesis_DecodeADPCMBlock, a generic filter ADPCM) and decodeXboxADPCMBlock (NoesisPython's
Xbox IMA ADPCM block decoder). Argument checks and messages as NoesisPython.dll."""
import struct

from noesis import pyarg


def _bytes(data):
    if data is None or isinstance(data, str):
        raise RuntimeError("Bad source buffer.")
    try:
        return bytes(memoryview(data).cast('B'))
    except TypeError:
        raise RuntimeError("Bad source buffer.")


def _filterADPCM(data, bits, count, lshift, f0, f1, history, bitOffset, bitStride, scale):
    """Sample i is the `bits`-bit field at bit bitOffset + i * stride, taken from one byte
    (fields crossing a byte lose their upper bits), sign-extended and shifted left by lshift
    as a 32-bit int. The prediction old * f0 + sample + f1 * older stays unclamped in
    `history`; the output is it times `scale`, clamped to +-32767 and truncated."""
    stride = (bits if bitStride < 1 else bitStride) & 0xffffffff
    scale = 1.0 if scale <= 0.0 else scale
    mask = ((1 << (bits & 31)) - 1) & 0xffffffff if bits & 0xffffffff < 32 else 0xffffffff
    sign = (1 << ((bits - 1) & 31)) & 0xffffffff
    pos = bitOffset & 0xffffffff
    out = []
    n = len(data)
    for _ in range(count):
        at = pos >> 3
        byte = data[at] if at < n else 0
        field = (byte >> (pos & 7)) & mask
        value = pyarg.toCInt(((sign ^ field) - sign) & 0xffffffff) if field & sign else field
        old, older = history
        shifted = pyarg.toCInt(value << (lshift & 31))
        predicted = old * f0 + shifted + f1 * older
        history[0], history[1] = predicted, old
        scaled = predicted * scale
        sample = min(scaled, 32767.0) if scaled >= -32767.0 else -32767.0
        out.append(int(sample))
        pos = (pos + stride) & 0xffffffff
    return struct.pack("<%dh" % len(out), *out)


def decodeADPCMBlock(data, bits, count, lshift, filter, table0, table1, history, bitOffset=0, bitStride=0,
                     scale=0.0):
    src = _bytes(data)
    bits, count, lshift, filter = (pyarg.cint(v) for v in (bits, count, lshift, filter))
    bitOffset, bitStride, scale = pyarg.cint(bitOffset), pyarg.cint(bitStride), pyarg.double(scale)
    seq = (list, tuple)
    if not isinstance(table0, seq) or not isinstance(table1, seq) or len(table0) != len(table1):
        raise RuntimeError("filter tables must be lists, each of the same size.")
    if len(table0) <= max(filter, 0):
        raise RuntimeError("filter index is out of range for filter table size.")
    if not isinstance(history, seq) or len(history) != 2:
        raise RuntimeError("oldsamples should be a list of 2 integers.")
    needed = (((count * bits) & 0xffffffff) + 7) & 0xffffffff
    needed >>= 3
    if needed > len(src):
        raise RuntimeError("Not enough bytes in source data bytearray: %d vs %d." % (pyarg.toCInt(needed), len(src)))
    if count < 0:
        raise SystemError("Negative size passed to PyByteArray_FromStringAndSize")
    if filter < 0:
        raise IndexError("list index out of range")
    h = [float(history[0]), float(history[1])]
    out = _filterADPCM(src, bits, count, lshift, float(table0[filter]), float(table1[filter]), h, bitOffset,
                       bitStride, scale)
    if isinstance(history, list):
        history[0], history[1] = h
    return bytearray(out)


IMA_STEPS = (
    7, 8, 9, 10, 11, 12, 13, 14, 16, 17, 19, 21, 23, 25, 28, 31, 34, 37, 41, 45, 50, 55, 60, 66, 73, 80, 88, 97, 107,
    118, 130, 143, 157, 173, 190, 209, 230, 253, 279, 307, 337, 371, 408, 449, 494, 544, 598, 658, 724, 796, 876,
    963, 1060, 1166, 1282, 1411, 1552, 1707, 1878, 2066, 2272, 2499, 2749, 3024, 3327, 3660, 4026, 4428, 4871, 5358,
    5894, 6484, 7132, 7845, 8630, 9493, 10442, 11487, 12635, 13899, 15289, 16818, 18500, 20350, 22385, 24623,
    27086, 29794, 32767)
IMA_INDEX = (-1, -1, -1, -1, 2, 4, 6, 8)


def decodeXboxADPCMBlock(data, channels):
    """One Xbox IMA ADPCM block: per channel a 4-byte header (i16 sample, step index in the
    upper 16 bits, clamped to 0..88), then 8 rounds of one 4-byte word per channel holding 8
    nibbles (low first). 65 interleaved 16-bit samples per channel (the header sample first)."""
    src = _bytes(data)
    channels = pyarg.cint(channels)
    if not 1 <= channels <= 6:
        raise RuntimeError("Invalid channel count.")
    if len(src) < channels * 36:
        raise RuntimeError("Not enough bytes provided for source block.")
    words = struct.unpack_from("<%dI" % (channels * 9), src)
    pred, index, out = [], [], []
    for c in range(channels):
        header = words[c]
        p = header & 0xffff
        pred.append(p - 0x10000 if p & 0x8000 else p)
        index.append(min(max(header >> 16, 0), 88))
        out.append(pred[c])
    for rnd in range(8):
        samples = [[0] * 8 for _ in range(channels)]
        for c in range(channels):
            w = words[channels + rnd * channels + c]
            for k in range(8):
                nib = w & 15
                w >>= 4
                step = IMA_STEPS[index[c]]
                diff = step >> 3
                if nib & 1:
                    diff += step >> 2
                if nib & 2:
                    diff += step >> 1
                if nib & 4:
                    diff += step
                if nib & 8:
                    diff = -diff
                pred[c] = min(max(pred[c] + diff, -32768), 32767)
                index[c] = min(max(index[c] + IMA_INDEX[nib & 7], 0), 88)
                samples[c][k] = pred[c]
        for k in range(8):
            for c in range(channels):
                out.append(samples[c][k])
    return bytearray(struct.pack("<%dh" % len(out), *out))
