"""rapi functions of the host: file names and file access, paired files, textures, archives,
audio, deferred animations and the tools' global data (ported from openoesis'
api/rapi_impl.py; return types and error messages follow NoesisPython.dll)."""
import os
import sys


def _noesis():
    return sys.modules["noesis"]


def _state():
    return sys.modules["rapi"].this


def _application():
    return _noesis().this.application


# file names

def getInputName():
    return _state().inputName or ""


def getOutputName():
    return _state().outputName or ""


def getLastCheckedName():
    return _state().lastCheckedName or ""


def checkFileExt(fileName, ext):
    """Noesis_CheckFileExt: the name's extension (from its last '.', not looking past a path
    separator) compared case-insensitively with `ext`, which includes the dot."""
    for i in range(len(fileName) - 1, -1, -1):
        c = fileName[i]
        if c in "/\\":
            return 0
        if c == ".":
            return 1 if fileName[i:].lower() == ext.lower() else 0
    return 0


def getLocalFileName(path):
    return os.path.basename(path.replace("\\", "/"))


def getExtensionlessName(fileName):
    """Noesis_GetExtensionlessName: cut at the last '.', wherever it is (directory names and a
    leading dot included)."""
    i = fileName.rfind(".")
    return fileName[:i] if i >= 0 else fileName


def getDirForFilePath(fileName):
    """Noesis_GetDirForFilePath: up to and including the last '/' or '\\' after the first
    character, separators kept as given; "" when there is none."""
    i = max(fileName.rfind("/"), fileName.rfind("\\"))
    return fileName[:i + 1] if i > 0 else ""


def checkFileExists(fileName):
    return 1 if os.path.isfile(fileName) else 0


def loadIntoByteArray(fileName):
    with open(fileName, "rb") as f:
        return bytearray(f.read())


def _pairedPath(extension):
    base = getExtensionlessName(getLastCheckedName())
    for candidate in (base + extension, base + extension.upper()):
        if os.path.isfile(candidate):
            return candidate
    return None


def loadPairedFile(description, extension):
    path = _pairedPath(extension)
    if path is None:
        _noesis().doException("Unable to load required paired file.")
    return loadIntoByteArray(path)


def loadPairedFileOptional(description, extension):
    path = _pairedPath(extension)
    return loadIntoByteArray(path) if path else None


def loadPairedFileGetPath(description, extension):
    path = _pairedPath(extension)
    return (loadIntoByteArray(path), path) if path else None


def lastCheckedPartialChecksum(offset, size):
    import zlib

    try:
        with open(getLastCheckedName(), "rb") as f:
            f.seek(offset)
            chunk = f.read(size)
    except OSError:
        return None
    if len(chunk) != size:
        return None
    return zlib.crc32(chunk)


def _inputDir():
    return os.path.dirname(getLastCheckedName() or getInputName())


# textures

def imageGetTexRGBA(texture):
    import inc_noesis
    from util import textures

    if not isinstance(texture, inc_noesis.NoeTexture):
        _noesis().doException("Invalid texture object.")
    rgba = textures.toRGBA32(texture)
    if rgba is None:
        _noesis().doException("Invalid texture object.")
    return bytearray(rgba)


def loadTexByHandler(data, ext, flags=0):
    from util import textures

    if data is None:
        _noesis().doException("Bad source buffer parameter.")
    texture = textures.loadByHandler(data, ext)
    if texture is None:
        sys.stdout.write("WARNING: Could not load external texture\n")
    return texture


def loadExternalTex(name):
    from util import textures

    return textures.loadExternal(name, _inputDir())


def loadFileOnTexturePaths(name):
    from util import textures

    path = textures.findExternal(name, _inputDir())
    return loadIntoByteArray(path) if path else None


def loadMdlTextures(mdl):
    """Load the textures named by the model's meshes' materials next to the input file, as
    RGBA32, and point each mesh's texRefIndex at its texture."""
    import inc_noesis
    from util import textures

    if not isinstance(mdl, inc_noesis.NoeModel):
        _noesis().doException("loadMdlTextures cannot be called on a model without an internal handle.")
    directory = _inputDir()
    loaded, byName = [], {}
    materials = {m.name: m for m in mdl.modelMats.matList} if mdl.modelMats else {}
    for mesh in mdl.meshes:
        material = materials.get(mesh.matName)
        name = material.texName if material is not None and material.texName else mesh.matName
        if name not in byName:
            texture = textures.loadExternal(name, directory)
            if texture is not None:
                rgba = textures.toRGBA32(texture)
                texture = inc_noesis.NoeTexture(name, texture.width, texture.height, bytearray(rgba),
                                                _noesis().NOESISTEX_RGBA32)
                loaded.append(texture)
            byName[name] = len(loaded) - 1 if texture is not None else -1
        mesh.texRefIndex = byName[name]
    return tuple(loaded)


# handlers

def deferToOtherHandler(name, data):
    if not any(h.name == name for h in _noesis().plugins):
        _noesis().doException("Noesis_DeferToOtherHandler failed, check the log for more information.")
    _state().deferral = (name, None if data is None else bytes(data))


def callExtensionMethod(name, *args):
    method = _state().extensionMethods.get(name)
    if method is None:
        _noesis().doException("Extension method not found.")
    return method(*args)


def noesisIsExporting():
    return 1 if _state().exporting else 0


def isGeometryTarget():
    return 0


# archives (exportArchiveFile writes into the extraction folder, when extracting)

def exportArchiveFileGetName(fileName):
    exportDir = _state().exportDir
    if exportDir is None:
        _noesis().doException("Not extracting an archive.")
    path = os.path.join(exportDir, fileName.replace("\\", "/").lstrip("/"))
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    return os.path.abspath(path)


def exportArchiveFileCheck(fileName):
    return 1 if _state().exportDir is not None and os.path.exists(exportArchiveFileGetName(fileName)) else 0


def exportArchiveFile(fileName, data):
    """Returns 1 when the file was written, 0 (with a warning) without valid data."""
    if not isinstance(data, (bytes, bytearray, memoryview)):
        sys.stdout.write("WARNING: exportArchiveFile called without valid data.\n")
        return 0
    path = exportArchiveFileGetName(fileName)
    with open(path, "wb") as f:
        f.write(bytes(data))
    print("Exported " + path)
    return 1


# audio

def createPCMWaveHeader(dataSize, bitsPerSample, sampleRate, channels):
    """Noesis_FillOutPCMWaveHeader (noesis.dll 180078680): a 44-byte RIFF header. The byte rate
    is (bits * channels * rate) >> 3 in unsigned 32-bit arithmetic, the block align
    bits * channels / 8 (C division); bits and channels are stored as 16-bit values."""
    import struct

    bits, chans = bitsPerSample & 0xFFFF, channels & 0xFFFF
    frameBits = bits * chans
    byteRate = ((frameBits * sampleRate) & 0xFFFFFFFF) >> 3
    return bytearray(struct.pack("<4sI4s4sIHHIIHH4sI", b"RIFF", (36 + dataSize) & 0xFFFFFFFF, b"WAVE", b"fmt ", 16, 1,
                                 chans, sampleRate & 0xFFFFFFFF, byteRate, (frameBits // 8) & 0xFFFF, bits, b"data",
                                 dataSize & 0xFFFFFFFF))


def writePCMWaveFile(fileName, data, bitsPerSample, sampleRate, channels):
    """Writes the header and the data; returns None, raises "Failed to write PCM wave file."."""
    header = createPCMWaveHeader(len(data), bitsPerSample, sampleRate, channels)
    try:
        with open(fileName, "wb") as f:
            f.write(header)
            f.write(bytes(data))
    except OSError:
        _noesis().doException("Failed to write PCM wave file.")


# animation

def setDeferredAnims(anims):
    _state().deferredAnims = list(anims)


def getDeferredAnims():
    return list(_state().deferredAnims)


# global data (tools load, inspect and export models through these)

def toolLoadGData(fileName):
    from NoesisApplication import NoesisApplication

    app = NoesisApplication()
    if app.loadFile(fileName) is None:
        return False
    _state().gdata = list(app.models)
    _state().gdataSelected = 0
    return True


def toolSetGData(models):
    _state().gdata = list(models)
    _state().gdataSelected = 0
    return True


def toolFreeGData():
    _state().gdata = None


def toolGetLoadedModelCount():
    """Noesis_GetLoadedModelCount: 0 without global data."""
    gdata = _state().gdata
    return len(gdata) if gdata is not None else 0


def toolGetLoadedModel(index):
    """Noesis_GetLoadedModel: None without global data or for an index out of range."""
    models = _state().gdata
    if models is None or not 0 <= index < len(models):
        return None
    return models[index]


def toolSetSelectedModelIndex(index):
    """Noesis_SetSelectedModel fails without global data or for an index out of range."""
    gdata = _state().gdata
    if gdata is None or not 0 <= index < len(gdata):
        _noesis().doException("Invalid model index.")
    _state().gdataSelected = index


def toolExportGData(fileName, options=""):
    import exporter

    gdata = _state().gdata
    if gdata is None:
        _noesis().doException("No global data is loaded.")
    return exporter.exportModels(gdata, fileName) is not None


# instance options and commands: Noesis' "-name [arg]" option syntax

def _parseOptions(text):
    import shlex

    invoked = _noesis().this.invokedOptions
    tokens = shlex.split(text or "")
    i = 0
    while i < len(tokens):
        name = tokens[i]
        if not name.startswith("-"):
            i += 1
            continue
        if i + 1 < len(tokens) and not tokens[i + 1].startswith("-"):
            invoked[name] = tokens[i + 1]
            i += 2
        else:
            invoked[name] = None
            i += 1


def parseInstanceOptions(options):
    _parseOptions(options)


def processCommands(commands):
    _parseOptions(commands)


def simulateDragAndDrop(fileName):
    app = _application()
    if app is None:
        from NoesisApplication import NoesisApplication
        app = NoesisApplication()
    return app.loadFile(fileName) is not None


def forcePreviewAnimUI():
    _state().previewOptions["forceAnimUI"] = "1"


def getInternalViewData():
    return None  # no preview view state to export


def setInternalViewData(data):
    return False
