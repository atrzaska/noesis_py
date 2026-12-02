"""rapi.elfLoader*: the NoesisPython wrappers around the ELF loader in lib/openoesis/elf.py
(ported from openoesis' api/rapi_impl.py). Like Noesis, a handle is an 8-byte bytes object
holding the loader's address; here it is a key into _elfLoaders."""

_elfLoaders = {}
_elfNextHandle = [0x10000]


def _elf(handle):
    """The loader behind a handle, or None (Noesis passes a null loader on)."""
    if not isinstance(handle, (bytes, bytearray)):
        raise RuntimeError("Invalid bytes/array type specified.")
    if len(handle) != 8:
        return None
    return _elfLoaders.get(int.from_bytes(handle, "little"))


def elfLoaderInit(memorySize, flags):
    from openoesis.elf import ElfLoader

    key = _elfNextHandle[0]
    _elfNextHandle[0] += 0x10
    _elfLoaders[key] = ElfLoader(memorySize & 0xFFFFFFFFFFFFFFFF, flags & 0xFFFFFFFF)
    return key.to_bytes(8, "little")


def elfLoaderFree(handle):
    loader = _elf(handle)
    if loader is not None:
        del _elfLoaders[int.from_bytes(handle, "little")]


def elfLoaderLoadData(handle, data, flags=0):
    loader = _elf(handle)
    if not isinstance(data, (bytes, bytearray)):
        raise RuntimeError("Bad arguments.")
    return loader is not None and loader.loadData(data, flags & 0xFFFFFFFF)


def elfLoaderLoadPath(handle, path, flags=0):
    loader = _elf(handle)
    if not isinstance(path, str):
        raise TypeError("elfLoaderLoadPath() argument 2 must be str, not %s" % type(path).__name__)
    if loader is None or not path:
        return False
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError:
        return False
    return loader.loadData(data, flags & 0xFFFFFFFF)


def elfLoaderSymbolCount(handle):
    loader = _elf(handle)
    if loader is None:
        return 0
    loader.resolveSymbols()
    return len(loader.symbols)


def elfLoaderSymbolInfo(handle, index):
    loader = _elf(handle)
    info = loader.symbolInfo(index & 0xFFFFFFFF) if loader is not None else None
    if info is None:
        raise RuntimeError("Bad symbol index.")
    return info


def elfLoaderSectionCount(handle):
    loader = _elf(handle)
    return loader.sectionCount if loader is not None else 0


def elfLoaderSectionInfo(handle, index):
    loader = _elf(handle)
    info = loader.sectionInfo(index & 0xFFFFFFFF) if loader is not None else None
    if info is None:
        raise RuntimeError("Bad section index.")
    return info


def elfLoaderResetLoadedSectionSize(handle):
    loader = _elf(handle)
    if loader is not None:
        loader.packedSize = 0


def elfLoaderReadMemory(handle, address, size):
    loader = _elf(handle)
    mask = 0xFFFFFFFFFFFFFFFF
    data = loader.read(address & mask, size & mask) if loader is not None else None
    if data is None:
        raise RuntimeError("Bad read address/size.")
    return data
