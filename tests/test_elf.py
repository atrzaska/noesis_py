"""rapi.elfLoader*: hand-built ELF32 files (both byte orders, with relocations) and an LLVM
x86-64 object (tests/data/elf_llvm_x86_64.o, built from elf_llvm_x86_64.c with
`clang -target x86_64-linux-gnu -O1 -c -fno-asynchronous-unwind-tables -fno-addrsig`)."""
import os
import struct

import pytest

import rapi

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")


def build_elf32(big_endian=False, etype=2, relocs=True):
    e = ">" if big_endian else "<"
    shstr = b"\0.text\0.data\0.symtab\0.strtab\0.shstrtab\0.rel.text\0"
    names = {n: shstr.index(n.encode() + b"\0") for n in (".text", ".data", ".symtab", ".strtab", ".shstrtab", ".rel.text")}
    strtab = b"\0foo\0ext\0"
    text = bytes(8)
    data = b"ABCD"
    sym = lambda name, value, size, info, shndx: struct.pack(e + "IIIBBH", name, value, size, info, 0, shndx)
    symtab = sym(0, 0, 0, 0, 0) + sym(1, 0x10, 4, 0x11, 2) + sym(5, 0, 0, 0x10, 0)
    rel = struct.pack(e + "II", 4, 1 << 8 | 2)
    blobs = [text, data, symtab, strtab, shstr, rel]
    offset = 52
    offsets = []
    for b in blobs:
        offsets.append(offset)
        offset += len(b)
    shoff = offset
    sh = lambda *f: struct.pack(e + "10I", *f)
    sections = [bytes(40),
                sh(names[".text"], 1, 6, 0x200, offsets[0], 8, 0, 0, 4, 0),
                sh(names[".data"], 1, 3, 0x300, offsets[1], 4, 0, 0, 4, 0),
                sh(names[".symtab"], 2, 0, 0, offsets[2], len(symtab), 4, 2, 4, 16),
                sh(names[".strtab"], 3, 0, 0, offsets[3], len(strtab), 0, 0, 1, 0),
                sh(names[".shstrtab"], 3, 0, 0, offsets[4], len(shstr), 0, 0, 1, 0)]
    if relocs:
        sections.append(sh(names[".rel.text"], 9, 0, 0, offsets[5], 8, 3, 1, 4, 8))
    ident = b"\x7fELF" + bytes([1, 2 if big_endian else 1, 1]) + bytes(9)
    header = ident + struct.pack(e + "HHIIIIIHHHHHH", etype, 8, 1, 0, 0, shoff, 0, 52, 32, 0, 40, len(sections), 5)
    return header + b"".join(blobs) + b"".join(sections)


def test_elf32_exec_load():
    h = rapi.elfLoaderInit(0x1000, 0)
    assert rapi.elfLoaderLoadData(h, build_elf32()) is True
    assert rapi.elfLoaderSectionCount(h) == 7
    name, vaddr, offset, loaded, size = rapi.elfLoaderSectionInfo(h, 2)
    assert (name, vaddr, loaded, size) == (".data", 0x300, 0x300, 4)
    assert offset == 52 + 8
    assert rapi.elfLoaderSectionInfo(h, 1)[0] == ".text"
    data = rapi.elfLoaderReadMemory(h, 0x300, 4)
    assert type(data) is bytearray and data == bytearray(b"ABCD")
    # without the relocate flag symbols keep their values and nothing is dropped
    assert rapi.elfLoaderSymbolCount(h) == 3
    assert rapi.elfLoaderSymbolInfo(h, 0) == ("", 0, 0, 0)
    assert rapi.elfLoaderSymbolInfo(h, 1) == ("foo", 0x10, 4, 0x11 | 2 << 16)
    assert rapi.elfLoaderSymbolInfo(h, 2) == ("ext", 0, 0, 0x10)
    with pytest.raises(RuntimeError, match="Bad symbol index."):
        rapi.elfLoaderSymbolInfo(h, 5)
    with pytest.raises(RuntimeError, match="Bad section index."):
        rapi.elfLoaderSectionInfo(h, 7)
    with pytest.raises(RuntimeError, match="Bad read address/size."):
        rapi.elfLoaderReadMemory(h, 0xFFE, 4)
    assert rapi.elfLoaderFree(h) is None


def test_elf32_relocations():
    # high 16 bits of the init flags == 1: relocate symbol values, apply type 2 relocations
    # and drop the undefined symbols (the null one included)
    h = rapi.elfLoaderInit(0x1000, 0x10000)
    assert rapi.elfLoaderLoadData(h, build_elf32()) is True
    assert rapi.elfLoaderSymbolCount(h) == 1
    assert rapi.elfLoaderSymbolInfo(h, 0)[:2] == ("foo", 0x310)
    # .text + 4 got a 32-bit add of foo's value
    assert struct.unpack("<I", rapi.elfLoaderReadMemory(h, 0x204, 4))[0] == 0x310
    rapi.elfLoaderFree(h)


def test_elf32_big_endian_reports_raw_section_fields():
    h = rapi.elfLoaderInit(0x1000, 0)
    assert rapi.elfLoaderLoadData(h, build_elf32(big_endian=True)) is True
    assert rapi.elfLoaderReadMemory(h, 0x300, 4) == bytearray(b"ABCD")
    name, vaddr, _, loaded, size = rapi.elfLoaderSectionInfo(h, 2)
    # the header fields come back as stored in the file (byte-swapped), the load address not;
    # the name offset is used unswapped too, so no name is found
    assert (name, vaddr, loaded, size) == ("", 0x00030000, 0x300, 0x04000000)
    assert rapi.elfLoaderSymbolInfo(h, 1)[:3] == ("foo", 0x10, 4)
    rapi.elfLoaderFree(h)


def test_elf32_relocatable_objects_are_packed():
    h = rapi.elfLoaderInit(0x1000, 0)
    assert rapi.elfLoaderLoadData(h, build_elf32(etype=1, relocs=False))
    # .text at 0, .data at the next 0x10 boundary
    assert rapi.elfLoaderSectionInfo(h, 1)[3] == 0
    assert rapi.elfLoaderSectionInfo(h, 2)[3] == 0x10
    assert rapi.elfLoaderReadMemory(h, 0x10, 4) == bytearray(b"ABCD")
    # a second object continues after the first; resetting starts over at 0
    assert rapi.elfLoaderLoadData(h, build_elf32(etype=1, relocs=False))
    assert rapi.elfLoaderSectionInfo(h, 2)[3] == 0x30
    rapi.elfLoaderResetLoadedSectionSize(h)
    assert rapi.elfLoaderLoadData(h, build_elf32(etype=1, relocs=False))
    assert rapi.elfLoaderSectionInfo(h, 1)[3] == 0
    # symbols accumulate across loads
    assert rapi.elfLoaderSymbolCount(h) == 9
    # flag 2 packs at 0x800
    h2 = rapi.elfLoaderInit(0x2000, 2)
    rapi.elfLoaderLoadData(h2, build_elf32(etype=1, relocs=False))
    assert rapi.elfLoaderSectionInfo(h2, 2)[3] == 0x800


def test_elf_rejects_bad_types():
    h = rapi.elfLoaderInit(0x100, 0)
    assert rapi.elfLoaderLoadData(h, build_elf32(etype=3)) is False
    assert rapi.elfLoaderLoadPath(h, "/nonexistent/file.elf") is False


def test_llvm_x86_64_object():
    h = rapi.elfLoaderInit(0x10000, 0x10000)
    assert rapi.elfLoaderLoadPath(h, os.path.join(DATA, "elf_llvm_x86_64.o")) is True
    symbols = {rapi.elfLoaderSymbolInfo(h, i)[0]: rapi.elfLoaderSymbolInfo(h, i) for i in range(rapi.elfLoaderSymbolCount(h))}
    assert symbols["get"][2] == 7 and symbols["counter"][2] == 4
    # LLVM keeps section names in .strtab, not .shstrtab: the names come back empty
    assert all(rapi.elfLoaderSectionInfo(h, i)[0] == "" for i in range(rapi.elfLoaderSectionCount(h)))
    # ET_REL: sections packed from 0 at 0x10 alignment; .text holds "mov eax, [rip+x]; ret"
    assert rapi.elfLoaderReadMemory(h, 0, 7) == bytearray(bytes.fromhex("8b0500000000c3"))
    # counter = 42 in .data, the next packed section
    assert struct.unpack("<i", rapi.elfLoaderReadMemory(h, 0x10, 4))[0] == 42
    rapi.elfLoaderFree(h)
