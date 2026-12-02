"""noesis.jaguarRISCDisassemble: the Atari Jaguar GPU/DSP disassembler of Noesis64.exe
(NPAPI_JaguarRISCDisassemble 14001fe00 and its operand formatters 14001d930..140021540),
ported from openoesis-core image_tiles/jaguar_risc.rs."""
from noesis import pyarg

# operand formats (one formatter function each in the original)
(Rn, RnRn, Load, Store, Imm, ImmShl, Imm32, ImmSigned, Pc, Movei, Jump, Jr, Name, Pack, LoadR14,
 LoadR15, StoreR14, StoreR15, LoadR14R, LoadR15R, StoreR14R, StoreR15R) = range(22)

DSP_FORMS = (
    RnRn, RnRn, Imm32, Imm32, RnRn, RnRn, Imm32, Imm32, Rn, RnRn, RnRn, RnRn, Rn, Imm, Imm, Imm,
    RnRn, RnRn, RnRn, Rn, RnRn, RnRn, Rn, RnRn, ImmShl, Imm32, RnRn, Imm32, RnRn, Imm32, RnRn, ImmSigned,
    Imm32, Rn, RnRn, Imm, RnRn, RnRn, Movei, Load, Load, Load, Rn, LoadR14, LoadR15, Store,
    Store, Store, Rn, StoreR14, StoreR15, Pc, Jump, Jr, RnRn, RnRn, RnRn, Name, LoadR14R, LoadR15R, StoreR14R, StoreR15R,
    Name, Imm32,
)

GPU_FORMS = (
    RnRn, RnRn, Imm32, Imm32, RnRn, RnRn, Imm32, Imm32, Rn, RnRn, RnRn, RnRn, Rn, Imm, Imm, Imm,
    RnRn, RnRn, RnRn, Rn, RnRn, RnRn, Rn, RnRn, ImmShl, Imm32, RnRn, Imm32, RnRn, Imm32, RnRn, ImmSigned,
    Rn, Rn, RnRn, Imm, RnRn, RnRn, Movei, Load, Load, Load, Load, LoadR14, LoadR15, Store,
    Store, Store, Store, StoreR14, StoreR15, Pc, Jump, Jr, RnRn, RnRn, RnRn, Name, LoadR14R, LoadR15R, StoreR14R, StoreR15R,
    Rn, Pack,
)

DSP_NAMES = (
    "add", "addc", "addq", "addqt", "sub", "subc", "subq", "subqt", "neg", "and", "or", "xor", "not",
    "btst", "bset", "bclr", "mult", "imult", "imultn", "resmac", "imacn", "div", "abs", "sh", "shlq",
    "shrq", "sha", "sharq", "ror", "rorq", "cmp", "cmpq", "subqmod", "sat16s", "move", "moveq",
    "moveta", "movefa", "movei", "loadb", "loadw", "load", "sat32s", "load", "load", "storeb",
    "storew", "store", "mirror", "store", "store", "move", "jump", "jr", "mmult", "mtoi", "normi",
    "nop", "load", "load", "store", "store", "invalid", "addqmod",
)

GPU_NAMES = (
    "add", "addc", "addq", "addqt", "sub", "subc", "subq", "subqt", "neg", "and", "or", "xor", "not",
    "btst", "bset", "bclr", "mult", "imult", "imultn", "resmac", "imacn", "div", "abs", "sh", "shlq",
    "shrq", "sha", "sharq", "ror", "rorq", "cmp", "cmpq", "sat8", "sat16", "move", "moveq", "moveta",
    "movefa", "movei", "loadb", "loadw", "load", "loadp", "load", "load", "storeb", "storew", "store",
    "storep", "store", "store", "move", "jump", "jr", "mmult", "mtoi", "normi", "nop", "load", "load",
    "store", "store", "sat24", "(un)pack",
)


def _condition(c):
    """Jump condition prefix: "!z", "z", "!c"/"!n", "c"/"n" run together, then a comma if any."""
    s = ""
    if c & 1:
        s += "!z"
    if c & 2:
        s += "z"
    flag = "n" if c & 0x10 else "c"
    if c & 4:
        s += "!" + flag
    if c & 8:
        s += flag
    return s + "," if s else s


def _wordBE(data, at):
    hi = data[at] if at < len(data) else 0
    lo = data[at + 1] if at + 1 < len(data) else 0
    return hi << 8 | lo


def _sext5(v):
    return v - 32 if v & 16 else v


def _instruction(data, at, gpu):
    """One instruction at data[at:]: (size in bytes, text)."""
    w = _wordBE(data, at)
    op = w >> 10
    name = (GPU_NAMES if gpu else DSP_NAMES)[op]
    form = (GPU_FORMS if gpu else DSP_FORMS)[op]
    src, dst = (w >> 5) & 31, w & 31
    if form == Rn:
        text = "%s r%d" % (name, dst)
    elif form == RnRn:
        text = "%s r%d,r%d" % (name, src, dst)
    elif form == Load:
        text = "%s (r%d),r%d" % (name, src, dst)
    elif form == Store:
        text = "%s r%d,(r%d)" % (name, dst, src)
    elif form == Imm:
        text = "%s #%d,r%d" % (name, src, dst)
    elif form == ImmShl:
        text = "%s #%d,r%d" % (name, 32 - src, dst)
    elif form == Imm32:
        text = "%s #%d,r%d" % (name, src or 32, dst)
    elif form == ImmSigned:
        text = "%s #%d,r%d" % (name, _sext5(src), dst)
    elif form == Pc:
        text = "%s pc,r%d" % (name, dst)
    elif form == Movei:
        v = _wordBE(data, at + 4) << 16 | _wordBE(data, at + 2)
        return 6, "%s #$%08X,r%d" % (name, v, dst)
    elif form == Jump:
        text = "%s %s(r%d)" % (name, _condition(dst), src)
    elif form == Jr:
        text = "%s %s%d" % (name, _condition(dst), _sext5(src) * 2)
    elif form == Name:
        text = name
    elif form == Pack:
        text = "%s r%d" % ("unpack" if src == 1 else "pack", dst)
    elif form in (LoadR14, LoadR15):
        text = "%s (r%d+%d),r%d" % (name, 14 if form == LoadR14 else 15, (src or 32) * 4, dst)
    elif form in (StoreR14, StoreR15):
        text = "%s r%d,(r%d+%d)" % (name, dst, 14 if form == StoreR14 else 15, (src or 32) * 4)
    elif form == LoadR14R:
        text = "%s (r14+r%d),r%d" % (name, src, dst)
    elif form == LoadR15R:
        text = "%s (r15+r%d),r%d" % (name, src, dst)
    elif form == StoreR14R:
        text = "%s r%d,(r14+r%d)" % (name, dst, src)
    else:  # StoreR15R
        text = "%s r%d,(r15+r%d)" % (name, dst, src)
    return 2, text


def disassemble(data, count, gpu):
    """Up to `count` instructions (all for a negative count): (bytes consumed, text with one
    line per instruction when count > 1), or None for less than 2 bytes of data. `gpu` selects
    the GPU opcode set, else the DSP's."""
    if len(data) < 2:
        return None
    at = 0
    text = ""
    n = 0
    while (n < count or count < 0) and at + 2 <= len(data):
        size, s = _instruction(data, at, gpu)
        at += size
        text += s
        if count > 1:
            text += "\n"
        n += 1
    return at, text


def jaguarRISCDisassemble(data, riscType):
    """(size, text) of the instruction at the start of `data` (riscType 0: GPU, else DSP), or
    None for less than 2 bytes."""
    gpu = pyarg.cint(riscType) == 0
    if data is None or isinstance(data, str):
        raise RuntimeError("Invalid bytes/array type specified.")
    try:
        raw = memoryview(data).cast("B")
    except (TypeError, ValueError):
        raise RuntimeError("Invalid bytes/array type specified.")
    return disassemble(raw.tobytes(), 1, gpu)
