"""ELF loader behind rapi.elfLoader*, ported from CNoeElfLoader in Noesis' noesis_misc
extension (NoesisMisc_ElfLoader_*), including its quirks:

- Init flags (low 16 bits): 1 big-endian (default for forced-class loads), 2 pack sections at
  0x800 alignment instead of 0x10, 4 64-bit (overridden by every load), 8 always pack sections
  instead of using their addresses (ET_REL objects are always packed), 0x10 add each section's
  load address to its symbols' values. High 16 bits == 1: also relocate symbol values and
  collect SHT_REL/SHT_RELA entries, which are resolved by symbol name across all loaded ELFs and
  applied (type 2 only: a 32-bit add of the symbol value, addend ignored) the next time symbols
  are queried; undefined symbols are then dropped.
- Load flags: 1 force ELF32, 2 force ELF64, else the class and byte order come from e_ident.
- No magic check; only e_type (REL/EXEC) and EI_CLASS are validated.
- Sections with a nonzero file offset and size, lying inside the file and having any of
  SHF_WRITE/ALLOC/EXECINSTR, are copied from the file (SHT_NOBITS too) to their address or the
  packing cursor. Program headers with any of PF_X/W/R are copied as well (e_phnum is read
  without byte swapping, and ELF64 program headers use Noesis' packed 32-bit field order).
- Only the section named ".shstrtab" (case-insensitive, SHT_STRTAB) names sections, and
  elfLoaderSectionInfo reports the raw (not byte-swapped) section header fields.
- Symbols (SHT_SYMTAB with the standard entry size) accumulate across loads; packinfo is
  st_info | st_other << 8 | st_shndx << 16.

Where the original would read or write out of bounds, this reads zeros / skips the copy.
"""
import struct
import sys

M32 = 0xFFFFFFFF
M64 = 0xFFFFFFFFFFFFFFFF


def _log(text):
    noesis = sys.modules.get("noesis")
    if noesis is not None and hasattr(noesis, "logOutput"):
        noesis.logOutput(text)


def _cstring(buf, at):
    end = buf.find(b"\0", at)
    return bytes(buf[at:end if end >= 0 else len(buf)])


def _slice(data, at, size):
    """data[at:at+size], zero-padded where it runs past the end."""
    part = bytes(data[at:at + size]) if 0 <= at < len(data) else b""
    return part + bytes(size - len(part))


class _Symbol:
    __slots__ = ("name", "value", "size", "info", "other", "shndx")

    def __init__(self, name, value, size, info, other, shndx):
        self.name, self.value, self.size = name, value, size
        self.info, self.other, self.shndx = info, other, shndx


# per class: ehdr (type, phoff, shoff, phnum, shnum), phdr (offset, vaddr, filesz, flags),
# shdr size, phdr size, symbol entry size, value mask
_LAYOUT = {
    False: dict(phoff=(0x1C, "I"), shoff=(0x20, "I"), phnum=0x2C, shnum=0x30,
                shsize=0x28, phsize=0x20, symsize=0x10, mask=M32, word="I",
                ph=((4, "I"), (8, "I"), (0x10, "I"), (0x18, "I")), rel=(8, 12)),
    True: dict(phoff=(0x20, "Q"), shoff=(0x28, "Q"), phnum=0x38, shnum=0x3C,
               shsize=0x40, phsize=0x38, symsize=0x18, mask=M64, word="Q",
               ph=((4, "Q"), (0xC, "Q"), (0x1C, "Q"), (0x2C, "I")), rel=(0x10, 0x18)),
}


class ElfLoader:
    def __init__(self, memorySize, flags):
        low, high = flags & 0xFFFF, flags >> 16
        self.memory = bytearray(memorySize)
        self.bigEndian = bool(low & 1)
        self.is64 = bool(low & 4)
        self.packAll = bool(low & 8)
        self.relocateSymbols = bool(low & 0x10)
        self.align = 0x800 if low & 2 else 0x10
        self.relocate = 1 if high == 1 else 0
        self.packedSize = 0
        # the most recent ELF: raw section headers, load addresses, .shstrtab
        self.sectionHeaders = b""
        self.sectionCount = 0
        self.loaded = []
        self.shstrtab = None
        # across ELFs
        self.symbols = []
        self.strtab = bytearray()
        self.relocs = []  # (memory address, symbol index, type)

    # loading

    def loadData(self, data, flags):
        if not data:
            return False
        if flags & 1:
            self.is64 = False
        elif flags & 2:
            self.is64 = True
        else:
            self.is64 = data[4:5] == b"\x02"
            self.bigEndian = data[5:6] == b"\x02"
        return self._load(data)

    def _load(self, data):
        L = _LAYOUT[self.is64]
        e = ">" if self.bigEndian else "<"
        mask = L["mask"]

        def get(at, fmt):
            return struct.unpack(e + fmt, _slice(data, at, struct.calcsize(fmt)))[0]

        etype = get(0x10, "H")
        if not (1 <= etype <= 2 and 1 <= (data[4] if len(data) > 4 else 0) <= 2):
            return False
        symBase = len(self.symbols)
        shnum = get(L["shnum"], "H")
        shoff = get(*L["shoff"])
        shsize = L["shsize"]
        word = L["word"]

        # the section table and .shstrtab
        self.sectionCount = shnum
        self.sectionHeaders = _slice(data, shoff, shnum * shsize) if shnum else b""
        self.loaded = [0] * shnum
        self.shstrtab = None

        def section(i):
            h = self.sectionHeaders[i * shsize:(i + 1) * shsize]
            if self.is64:
                return struct.unpack(e + "IIQQQQIIQQ", h)
            return struct.unpack(e + "IIIIIIIIII", h)

        headers = [section(i) for i in range(shnum)]
        for name, kind, _, _, offset, size, _, _, _, _ in headers:
            if offset and size and offset + size <= len(data) and kind == 3 and name < size:
                if _cstring(data, offset + name).lower() == b".shstrtab":
                    self.shstrtab = bytes(data[offset:offset + size])
                    break

        # sections
        for i, (_, kind, sflags, addr, offset, size, link, _, _, entsize) in enumerate(headers):
            if not (offset and size):
                continue
            load = self.packedSize if etype == 1 or self.packAll else addr
            self.loaded[i] = load
            if offset + size > len(data):
                continue
            if kind == 2 and link < shnum and entsize == L["symsize"]:
                strOffset, strSize = headers[link][4], headers[link][5] & M32
                self._addSymbols(data[offset:offset + size], size // L["symsize"],
                                 _slice(data, strOffset, strSize), e)
            if sflags & 7:
                end = load + size
                if end > M64 or len(self.memory) < end:
                    _log("CNoeElfLoader::LoadIntoMemory: Virtual address of section data exceeds "
                         "system memory size. (%016X)\n" % load)
                else:
                    self.memory[load:end] = data[offset:offset + size]
                    a = self.align - 1
                    self.packedSize = (self.packedSize + a + size) & ~a & M64

        # program headers (e_phnum is not byte-swapped by the original)
        phoff = get(*L["phoff"])
        if phoff:
            phnum = struct.unpack("<H", _slice(data, L["phnum"], 2))[0]
            (o_off, f_off), (o_va, f_va), (o_sz, f_sz), (o_fl, f_fl) = L["ph"]
            for i in range(phnum):
                at = phoff + i * L["phsize"]
                if at + L["phsize"] > len(data):
                    break
                if not get(at + o_fl, f_fl) & 7:
                    continue
                vaddr, filesz = get(at + o_va, f_va), get(at + o_sz, f_sz)
                end = vaddr + filesz
                if end > M64 or len(self.memory) < end:
                    _log("CNoeElfLoader::LoadIntoMemory: Virtual address of program data exceeds "
                         "system memory size. (%016X)\n" % vaddr)
                else:
                    self.memory[vaddr:end] = _slice(data, get(at + o_off, f_off), filesz)

        # symbol values relative to their section's load address
        if self.relocate or self.relocateSymbols:
            for sym in self.symbols[symBase + 1:]:
                if 0 < sym.shndx < shnum:
                    sym.value = (sym.value + self.loaded[sym.shndx]) & mask

        # relocations, applied when symbols are next queried
        if self.relocate:
            for _, kind, _, _, offset, size, _, info, _, _ in headers:
                if kind not in (9, 4) or not (offset and size) or offset + size > len(data):
                    continue
                entsize = L["rel"][kind == 4]
                base = self.loaded[info] if info < shnum else 0
                for at in range(offset, offset + size // entsize * entsize, entsize):
                    rOffset, rInfo = struct.unpack_from(e + word * 2, data, at)
                    self.relocs.append(((base + rOffset) & M64, ((rInfo >> 8) + symBase) & M32,
                                        rInfo & 0xFF))
        return True

    def _addSymbols(self, table, count, strtab, e):
        strBase = len(self.strtab)
        for i in range(count):
            if self.is64:
                name, info, other, shndx, value, size = struct.unpack_from(e + "IBBHQQ", table, i * 0x18)
            else:
                name, value, size, info, other, shndx = struct.unpack_from(e + "IIIBBH", table, i * 0x10)
            self.symbols.append(_Symbol((name + strBase) & M32, value, size, info, other, shndx))
        self.strtab += strtab

    # queries

    def _symbolName(self, sym):
        return _cstring(self.strtab, sym.name) if sym.name < len(self.strtab) else b""

    def resolveSymbols(self):
        """Run before every symbol query: link undefined symbols by name, apply the collected
        relocations and drop the undefined symbols."""
        if not self.relocs or not self.symbols:
            return
        defined = {}
        keep = []
        for i, sym in enumerate(self.symbols):
            if sym.shndx:
                defined[self._symbolName(sym)] = i
                keep.append(i)
        for sym in self.symbols:
            if not sym.shndx:
                j = defined.get(self._symbolName(sym))
                if j is not None:
                    sym.value, sym.shndx = self.symbols[j].value, self.symbols[j].shndx
        e = ">" if self.bigEndian else "<"
        for addr, index, kind in self.relocs:
            if index < len(self.symbols) and self.symbols[index].shndx and self.relocate == 1 \
                    and kind == 2 and addr + 4 <= len(self.memory):
                value = struct.unpack_from(e + "I", self.memory, addr)[0]
                struct.pack_into(e + "I", self.memory, addr, (value + self.symbols[index].value) & M32)
        self.relocs = []
        self.symbols = [self.symbols[i] for i in keep]

    def symbolInfo(self, index):
        """(name, address, size, packinfo) or None for a bad index."""
        self.resolveSymbols()
        if index >= len(self.symbols):
            return None
        sym = self.symbols[index]
        name = self._symbolName(sym).decode("utf-8")
        return name, sym.value, sym.size, sym.info | sym.other << 8 | sym.shndx << 16

    def sectionInfo(self, index):
        """(name, virtual address, file offset, loaded address, size) or None; the header fields
        are reported as stored in the file (not byte-swapped), as the original does."""
        if index >= self.sectionCount:
            return None
        if self.is64:
            h = _slice(self.sectionHeaders, index * 0x40, 0x40)
            name, = struct.unpack_from("<I", h, 0)
            addr, offset, size = struct.unpack_from("<QQQ", h, 0x10)
        else:
            h = _slice(self.sectionHeaders, index * 0x28, 0x28)
            name, = struct.unpack_from("<I", h, 0)
            addr, offset, size = struct.unpack_from("<III", h, 0xC)
        text = b""
        if self.shstrtab is not None and name < len(self.shstrtab):
            text = _cstring(self.shstrtab, name)
        loaded = self.loaded[index] if index < len(self.loaded) else 0
        return text.decode("utf-8"), addr, offset, loaded, size

    def read(self, address, size):
        """Memory bytes, or None when the range is outside it."""
        if address + size > len(self.memory):
            return None
        return bytearray(self.memory[address:address + size])
