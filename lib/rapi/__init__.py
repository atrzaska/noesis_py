import os
import struct
import itertools
import numpy as np
import sys
import noesis
import inc_noesis
import rapi.pvr
import rapi.image
from rapi.etc import imageDecodeETC, imageDecodePICA200ETC1
from rapi.astc import imageDecodeASTC
from rapi.imageops import (imageDecodeRaw, imageDecodeDXT, imageDecodeRawPal, imageApplyPalette,
    imageMedianCut, imageGetPalette,
    imageEncodeRaw, imageFlipRGBA32, imageResample, imageResampleBox, imageResampleNearest,
    imageResampleBicubic, imageScaleRGBA32, imageBlit32, imageOpaqueAlphaRGBA32,
    imageSwapChannelRGBA32, imageCopyChannelRGBA32, imageShiftUpTo8, imageToLinear, imageToGamma,
    imageNormalSwizzle, imageExpandU8Normals, imagePackU8Normals, imageGetDDSFromDXT,
    imageGetTGAFromRGBA32, imageWritePNGBuffer,
    imageInterpolatedSample, imageKernelProcess, imageGetTexRGBAFloat,
    imageEncodeDXT, imageDXTRemoveFlatFractionBlocks, imageUntile360DXT, imageUntile360Raw,
    imageFromMortonOrder, imageToMortonOrder, imageUntwiddlePSP, imageTwiddlePSP,
    imageUntwiddlePS2, imageTwiddlePS2, imagePS2WriteAndReadback32, imageGaussianBlur,
    imageNormalMapFromHeightMap, imagePrefilterRoughness)
from rapi.decomp import (decompInflate, getInflatedSize, compressDeflate, decompLZMA, decompLZ4,
    decompLZO, decompPRS, getPRSSize, decompLZNT1, getLZNT1Size, decompLZS01, decompLZO2,
    decompPuff, decompBlast, decompFPK, decompLZHMelt, getLZHMeltSize, decompXMemLZX,
    decompLZJag, getLZJagSize, decompRNC, decompHuffmanCanonical, compressHuffmanCanonical,
    decompSegaChanSA, getSegaChanSASize, compressSegaChanSA)
from rapi.packed import (decodeNormals32, decodeTangents32, decodePSPVert,
    decompressEdgeIndices, unpackPS2VIF)
from rapi.Context import Context
_rpgctx = sys.modules["rapi.Context"]  # (rapi.Context is the class)
import rapi.rpgbuild as _rpgbuild
import rapi.rpgimm as _imm
import rapi.rpgeo
from rapi.crypto import decryptAES, encryptAES
from rapi.audio import decodeADPCMBlock, decodeXboxADPCMBlock
from rapi.splines import splineToMeshBuffers
from rapi.mathfn import (swapEndianArray, beckmannToBlinnPhong, blinnPhongToBeckmann,
    scaleAndBiasPackedFloats, tangentMatricesToTan4)
from rapi.host import (getInputName, getOutputName, getLastCheckedName, checkFileExt,
    getLocalFileName, getExtensionlessName, getDirForFilePath, checkFileExists, loadIntoByteArray,
    loadPairedFile, loadPairedFileOptional, loadPairedFileGetPath, lastCheckedPartialChecksum,
    imageGetTexRGBA, loadTexByHandler, loadExternalTex, loadFileOnTexturePaths, loadMdlTextures,
    deferToOtherHandler, callExtensionMethod, noesisIsExporting, isGeometryTarget,
    exportArchiveFileGetName, exportArchiveFileCheck, exportArchiveFile, createPCMWaveHeader,
    writePCMWaveFile, setDeferredAnims, getDeferredAnims, toolLoadGData, toolSetGData,
    toolFreeGData, toolGetLoadedModelCount, toolGetLoadedModel, toolSetSelectedModelIndex,
    toolExportGData, parseInstanceOptions, processCommands, simulateDragAndDrop, forcePreviewAnimUI,
    getInternalViewData, setInternalViewData)
from rapi.bones import (multiplyBones, createBoneMap, getFlatWeights)
from rapi.anim import (mergeKeyFramedFloats, createProceduralAnim)
from rapi.imagetiles import (imageUntileBlockLinearGOB, imageTileBlockLinearGOB,
    imageBlockLinearGOBBlockHeight, imageBlockLinearGOBMaxBlockHeight, imageUntile1dThin,
    imageTile1dThin, imageUntilePICA200Raw, imageTilePICA200Raw, imageUntilePICA200ETC,
    imageTilePICA200ETC, imageArrangeTiles, imageChopTiles8x8, imageTileInto32,
    imageN64ReadTMEM, imageN64WriteTMEM, imageN64DecodeRGBA32, imageNESDrawTile,
    imageNESEncodeChar32, imageSNESDecodeCharMode1B0, imageSNESDecodeCharMode4B0,
    imageSNESEncodeCharMode1B0, imageSNESEncodeCharMode4B0, imageSNESExpandPalette,
    imageSNESMode1B0DrawTile, imageSNESMode4B0DrawTile, imageGenVDPDecodeChar,
    imageGenVDPEncodeChar, imageGenVDPExpandPalette, imageGenVDPDrawTile, imageGameBoyDrawTile,
    imageK052109DrawTile, imageJaguarCRYToRGBA, imageJaguarRGBAToCRY, imageJaguarDecodeWidth,
    imageJaguarClosestWidth, imageDrawText8x8, imagePSXDecodeVideoFrame, imagePSXMDEC,
    mw_tw_dmagfxcopy)
from util import logNotImplementedMethod, notImplemented
from rapi.elfloader import (elfLoaderInit, elfLoaderFree, elfLoaderLoadData, elfLoaderLoadPath,
    elfLoaderSymbolCount, elfLoaderSymbolInfo, elfLoaderSectionCount, elfLoaderSectionInfo,
    elfLoaderResetLoadedSectionSize, elfLoaderReadMemory)

imageTransformTangentSpaceNormals = notImplemented("rapi.imageTransformTangentSpaceNormals",
    "needs Noesis' software UV-space rasterizer and dilation pass (noesis_misc.dll); not ported")

# state

this = sys.modules[__name__]
this.context = None
this.lastCheckedName = None
this.inputName = None  # the file being loaded (getInputName)
this.outputName = None  # the file being written (getOutputName)
this.exporting = False  # true while a write handler runs (noesisIsExporting)
this.deferral = None  # deferToOtherHandler request: (handler name, data or None)
this.deferredAnims = []  # setDeferredAnims
this.exportDir = None  # archive extraction folder (exportArchiveFile), None when not extracting
this.extensionMethods = {}  # callExtensionMethod: name -> callable
this.gdata = None  # toolLoadGData/toolSetGData models
this.gdataSelected = 0
this.previewOptions = {}

# left out on purpose, as in openoesis (spec/unimplemented.json)
_ADDRLIB_R600 = "needs AMD's AddrLib (R600), which Noesis embeds; not ported"
_ADDRLIB_GFX10 = "needs AMD's AddrLib (Gfx10 swizzle equations and pattern tables); not ported"
_JAGUAR_BPEG = "Noesis runs the original Jaguar decoder in an embedded Jaguar emulator; not ported"
imageTileAMDR600 = notImplemented("rapi.imageTileAMDR600", _ADDRLIB_R600)
imageUntileAMDR600 = notImplemented("rapi.imageUntileAMDR600", _ADDRLIB_R600)
imageTileAMDRDNA = notImplemented("rapi.imageTileAMDRDNA", _ADDRLIB_GFX10)
imageUntileAMDRDNA = notImplemented("rapi.imageUntileAMDRDNA", _ADDRLIB_GFX10)
imageCalculateAMDRDNAMipInfo = notImplemented("rapi.imageCalculateAMDRDNAMipInfo",
    "needs AMD's AddrLib (Gfx10 surface computation); not ported")
imageJaguarDecodeBPEG = notImplemented("rapi.imageJaguarDecodeBPEG", _JAGUAR_BPEG)
imageJaguarGetBPEGSize = notImplemented("rapi.imageJaguarGetBPEGSize", _JAGUAR_BPEG)

def createTriStrip(triangles, stripEnder=-1):
    """A triangle strip for a list/tuple of triangle list indices (each 0..0xFFFF), as a tuple
    (NoesisPython.dll 18006c8f0, NvTriStrip in rapi/tristrip.py). A negative ender joins the
    strips with degenerates (rpgGenerateStripLists), otherwise strips end with it
    (rpgGenerateStripListsEx)."""
    import rapi.tristrip

    if not isinstance(triangles, (list, tuple)):
        raise RuntimeError("Indices must be in list form.")
    indices = []
    for item in triangles:
        # PyArg_Parse("i") leaves -1 behind when the item is not an int
        v = item if isinstance(item, int) and -2 ** 31 <= item < 2 ** 31 else -1
        if v & 0xFFFFFFFF > 0xFFFF:
            raise RuntimeError("Provided index out of range.")
        indices.append(v)
    strip = rapi.tristrip.triStrip(indices, stripEnder if stripEnder >= 0 else None)
    if strip is None:
        raise RuntimeError("Error generating strip list.")
    return tuple(strip)

def _dataElements(data, count, type, bigEndian):
    """count values of an RPGEODATA_ type from the start of a buffer (NoesisPython's
    dataTo*List checks)."""
    if isinstance(type, bool) or type not in _rpgctx.DATA_TYPES:
        raise RuntimeError("Bad data type.")
    try:
        raw = memoryview(data).cast("B")
    except (TypeError, ValueError):
        raise RuntimeError("Failed to acquire buffer bytes")
    count = max(count, 0)
    dtype = _rpgctx.dtypeOf(type, bigEndian != 0)
    if dtype.itemsize * count > len(raw):
        raise RuntimeError("Provided data is not large enough for specified element count and data type")
    return np.frombuffer(raw, dtype=dtype, count=count)

def dataToIntList(data, count, type, bigEndian):
    """The values as C ints (floats truncated, 32-bit values wrapped)."""
    values = _dataElements(data, count, type, bigEndian)
    if values.dtype.kind == "f":
        values = np.trunc(np.nan_to_num(values.astype(np.float64)))
    return values.astype(np.int64).astype(np.int32).tolist()

def dataToFloatList(data, count, type, bigEndian, scaleBias=0):
    """The values as floats; with scaleBias, rpgDataToFloat's normalization (8/16-bit integers
    to 0..1 or -1..1) and unsigned integer types mapped to -1..1."""
    values = _dataElements(data, count, type, bigEndian)
    if not scaleBias:
        return values.astype(np.float32).astype(np.float64).tolist()
    out = _rpgctx.toFloat(values, type)
    if type in (noesis.RPGEODATA_UBYTE, noesis.RPGEODATA_USHORT, noesis.RPGEODATA_UINT):
        out = out * np.float32(2.0) - np.float32(1.0)
    return out.astype(np.float64).tolist()

imageEncodeETC = notImplemented("rapi.imageEncodeETC",
    "Noesis embeds the full etcpack encoder (noesis_misc.dll); not ported")
imageEncodeASTC = notImplemented("rapi.imageEncodeASTC",
    "Noesis embeds the full ARM astcenc 1.x encoder (noesis_misc.dll); not ported")

def imageDecodePVRTC(data, width, height, bitsPerPixel, decodeFlags = 0):
    # TODO: not a real decode yet: returns a 1/8-size image of the blocks' colour A (see TODO)
    return pvr.decode(data, width, height, bitsPerPixel)

# --- rpgeo contexts (rapi/Context.py; construction rapi/rpgbuild.py, passes rapi/rpgeo.py) ---

def _ctx():
    if this.context is None:
        raise RuntimeError(_rpgctx.NO_CONTEXT)
    return this.context


def rpgCreateContext():
    context = Context()
    this.context = context
    return context


def rpgSetActiveContext(ctx):
    if not isinstance(ctx, Context):
        raise RuntimeError("Bad or no dangle type.")
    this.context = ctx


def rpgReset():
    _ctx().reset()


def _bufferBind(data, type, stride, offset, count=None):
    """NoesisPython's generic buffer binder (NoesisPython.dll 1800741c0): the type must be an
    RPGEODATA_ value, the stride at least 1 and the offset not negative ("Invalid parameter");
    the buffer must not be empty ("Failed to acquire buffer bytes") and must reach the offset.
    Counted binds (colors, bone indices/weights) need a count of at least 1."""
    if isinstance(type, bool) or type not in _rpgctx.DATA_TYPES or stride < 1 or offset < 0:
        raise RuntimeError("Invalid parameter")
    raw = _rpgctx.acquireBytes(data)
    if len(raw) < offset:
        raise RuntimeError("Buffer offset is > size of buffer")
    if count is not None and count < 1:
        raise RuntimeError("Invalid parameter")
    return data


def _bind(attr, data, type, stride, offset, components, counted=False):
    c = _ctx()
    if data is None:
        c.binds.pop(attr, None)
        return
    data = _bufferBind(data, type, stride, offset, components if counted else None)
    c.binds[attr] = (data, type, stride, offset, max(components, 0))


def rpgBindPositionBuffer(data, type, stride, unused=-1):
    _bind(_rpgctx.POSITION, data, type, stride, 0, 3)

def rpgBindPositionBufferOfs(data, type, stride, offset, unused=-1):
    _bind(_rpgctx.POSITION, data, type, stride, offset, 3)

def rpgBindNormalBuffer(data, type, stride, unused=-1):
    _bind(_rpgctx.NORMAL, data, type, stride, 0, 3)

def rpgBindNormalBufferOfs(data, type, stride, offset, unused=-1):
    _bind(_rpgctx.NORMAL, data, type, stride, offset, 3)

def rpgBindTangentBuffer(data, type, stride, unused=-1):
    _bind(_rpgctx.TANGENT, data, type, stride, 0, 4)

def rpgBindTangentBufferOfs(data, type, stride, offset, unused=-1):
    _bind(_rpgctx.TANGENT, data, type, stride, offset, 4)

def rpgBindUV1Buffer(data, type, stride, unused=-1):
    _bind(_rpgctx.uvAttr(0), data, type, stride, 0, 2)

def rpgBindUV1BufferOfs(data, type, stride, offset, unused=-1):
    _bind(_rpgctx.uvAttr(0), data, type, stride, offset, 2)

def rpgBindUV2Buffer(data, type, stride, unused=-1):
    _bind(_rpgctx.uvAttr(1), data, type, stride, 0, 2)

def rpgBindUV2BufferOfs(data, type, stride, offset, unused=-1):
    _bind(_rpgctx.uvAttr(1), data, type, stride, offset, 2)

def rpgBindUVXBuffer(data, type, stride, index, count, unused=-1):
    """UVX sets follow UV1/UV2: they end up in NoeMesh.uvxList."""
    _bind(_rpgctx.uvAttr(2 + max(index, 0)), data, type, stride, 0, count)

def rpgBindUVXBufferOfs(data, type, stride, index, count, offset, unused=-1):
    _bind(_rpgctx.uvAttr(2 + max(index, 0)), data, type, stride, offset, count)

def rpgBindColorBuffer(data, type, stride, count=-1):
    _bind(_rpgctx.COLOR, data, type, stride, 0, count, True)

def rpgBindColorBufferOfs(data, type, stride, offset, count=-1):
    _bind(_rpgctx.COLOR, data, type, stride, offset, count, True)

def rpgBindBoneIndexBuffer(data, type, stride, count=-1):
    _bind(_rpgctx.BONEINDEX, data, type, stride, 0, count, True)

def rpgBindBoneIndexBufferOfs(data, type, stride, offset, count=-1):
    _bind(_rpgctx.BONEINDEX, data, type, stride, offset, count, True)

def rpgBindBoneWeightBuffer(data, type, stride, count=-1):
    _bind(_rpgctx.BONEWEIGHT, data, type, stride, 0, count, True)

def rpgBindBoneWeightBufferOfs(data, type, stride, offset, count=-1):
    _bind(_rpgctx.BONEWEIGHT, data, type, stride, offset, count, True)


def rpgBindUserDataBuffer(name, data, elemSize, stride, offset=0):
    """Per-vertex user data (stride 0: one element for the whole mesh, per instance). None
    unbinds the name; the buffer must not be empty and the offset inside it ("Bad
    data/offset."), the element size at least 1 and the stride not negative ("Bad elem
    size/stride.")."""
    c = _ctx()
    if data is None:
        c.userBinds = [u for u in c.userBinds if u[0] != name]
        return
    try:
        raw = _rpgctx.acquireBytes(data)
    except RuntimeError:
        raise RuntimeError("Bad data/offset.")
    if offset < 0 or offset >= len(raw):
        raise RuntimeError("Bad data/offset.")
    if elemSize < 1 or stride < 0:
        raise RuntimeError("Bad elem size/stride.")
    c.userBinds = [u for u in c.userBinds if u[0] != name] + [(name, data, elemSize, stride, offset)]


def rpgClearBufferBinds():
    c = _ctx()
    c.binds = {}
    c.userBinds = []


def rpgCommitTriangles(data, type, numIdx, shape, usePlotMap=1):
    """NoesisPython's checks (NoesisPython.dll 180076f10) on the index buffer and the index count
    for the primitive type, then the engine's checked commit (rapi/Context.py). Without index
    data (None) the vertices are drawn in order and the index type is not used."""
    c = _ctx()
    if data is not None:
        raw = _rpgctx.acquireBytes(data)
        if isinstance(type, bool) or type not in _rpgctx.DATA_TYPES or numIdx < 0:
            raise RuntimeError("Invalid parameter")
        if len(raw) < np.dtype(_rpgctx.DATA_TYPES[type][0]).itemsize * numIdx:
            raise RuntimeError("The buffer you provided is not larger enough to provide an index list in the given "
                               "data type")
    if numIdx <= 0:
        return
    if shape == noesis.RPGEO_TRIANGLE and numIdx % 3:
        raise RuntimeError("Number of indices must be evenly divisible by 3 with RPGEO_TRIANGLE")
    if shape in (noesis.RPGEO_QUAD, noesis.RPGEO_QUAD_ABC_BCD, noesis.RPGEO_QUAD_ABC_ACD,
                 noesis.RPGEO_QUAD_ABC_DCA) and numIdx % 4:
        raise RuntimeError("Number of indices must be evenly divisible by 4 with RPGEO_QUAD")
    if shape in (noesis.RPGEO_TRIANGLE_STRIP, noesis.RPGEO_TRIANGLE_FAN, noesis.RPGEO_TRIANGLE_STRIP_FLIPPED) \
            and numIdx < 3:
        raise RuntimeError("At least 3 indices must be provided for triangle primitive types")
    if shape not in range(0, 12):
        shape = noesis.RPGEO_NONE  # the engine warns and adds the vertices without triangles
    c.commit(data, type, numIdx, shape, usePlotMap)


def rpgSetName(name):
    _ctx().setName(name)

def rpgSetMaterial(material):
    _ctx().setMaterial(material)

def rpgSetLightmap(name):
    _ctx().setLightmap(name)

def rpgClearMaterials():
    _ctx().clearMaterials()

def rpgClearNames():
    _ctx().clearNames()


def rpgSetBoneMap(boneMap):
    """None clears the map; otherwise a non-empty list or tuple ("Did not pass valid list" /
    "List is not a valid size"); entries that are not ints are 0."""
    c = _ctx()
    if boneMap is None:
        c.boneMap = None
        return
    if not isinstance(boneMap, (list, tuple)):
        raise RuntimeError("Did not pass valid list")
    if len(boneMap) < 1:
        raise RuntimeError("List is not a valid size")
    c.boneMap = [int(v) if isinstance(v, int) and -2 ** 31 <= v < 2 ** 31 else 0 for v in boneMap]


def _vec3(v):
    return np.array([float(v[0]), float(v[1]), float(v[2])], np.float32)


def rpgSetTransform(transform):
    """NoeMat43 (rows: axes, origin) applied to the following commits' positions (as points) and
    normals (3x3, renormalized); None clears it."""
    c = _ctx()
    if transform is None:
        c.transform = None
        return
    try:
        c.transform = np.stack([_vec3(transform[r]) for r in range(4)])
    except Exception:
        raise RuntimeError("Invalid matrix")


def _scaleBias(scale, bias):
    if scale is None and bias is None:
        return None
    s = np.ones(3, np.float32) if scale is None else _vec3(scale)
    b = np.zeros(3, np.float32) if bias is None else _vec3(bias)
    return s, b


def rpgSetPosScaleBias(scale, bias):
    sb = _scaleBias(scale, bias)
    _ctx().posScaleBias = sb


def rpgSetUVScaleBias(scale, bias, slot=0):
    """slot 0 is UV1, 1 UV2, 2..9 the UVX sets (noesis.dll rpgSetUVXScaleBias); only x and y are
    used. None, None disables it for the slot."""
    sb = _scaleBias(scale, bias)
    c = _ctx()
    if 0 <= slot < 10:
        c.uvScaleBias[slot] = (sb[0][:2], sb[1][:2]) if sb is not None else None


def rpgSetOption(option, value):
    _ctx().setOption(option, value != 0)

def rpgGetOption(option):
    return 1 if _ctx().options & option else 0

def rpgSetEndian(bigEndian):
    _ctx().setOption(noesis.RPGOPT_BIGENDIAN, bigEndian != 0)

def rpgSetTriWinding(backward):
    _ctx().setOption(noesis.RPGOPT_TRIWINDBACKWARD, backward != 0)

def rpgSetStripEnder(value):
    _ctx().stripEnder = ((int(value) + 2 ** 31) % 2 ** 32) - 2 ** 31

def rpgGetStripEnder():
    return _ctx().stripEnder

def rpgGetVertexCount():
    return _ctx().vertexCount()

def rpgGetTriangleCount():
    return _ctx().triangleCount()


# morphs

def _feedMorph(slot, data, type, stride, offset):
    c = _ctx()
    if data is None:
        c.morphFeeds[slot] = None
        return
    c.morphFeeds[slot] = (_bufferBind(data, type, stride, offset), type, stride, offset)

def rpgFeedMorphTargetPositions(data, type, stride, unused=-1):
    _feedMorph(0, data, type, stride, 0)

def rpgFeedMorphTargetPositionsOfs(data, type, stride, offset, unused=-1):
    _feedMorph(0, data, type, stride, offset)

def rpgFeedMorphTargetNormals(data, type, stride, unused=-1):
    _feedMorph(1, data, type, stride, 0)

def rpgFeedMorphTargetNormalsOfs(data, type, stride, offset, unused=-1):
    _feedMorph(1, data, type, stride, offset)

def rpgCommitMorphFrame(numMFPos):
    _ctx().commitMorphFrame(numMFPos)

def rpgCommitMorphFrameSet():
    _ctx().commitMorphFrameSet()

def rpgClearMorphs():
    c = _ctx()
    c.morphFeeds = [None, None]
    c.clearMorphs()

def rpgGetMorphBase():
    return _ctx().morphBase

def rpgSetMorphBase(base):
    _ctx().setMorphBase(base)


# processing passes over everything committed so far (rapi/rpgeo.py)

def rpgSmoothNormals():
    rapi.rpgeo.smoothNormals(_ctx())

def rpgFlatNormals():
    rapi.rpgeo.flatNormals(_ctx())

def rpgSmoothTangents():
    rapi.rpgeo.smoothTangents(_ctx())

def rpgUnifyBinormals(flip):
    rapi.rpgeo.unifyBinormals(_ctx(), flip != 0)

def rpgCreatePlaneSpaceUVs():
    rapi.rpgeo.planeSpaceUVs(_ctx())

def rpgOptimize():
    rapi.rpgeo.optimize(_ctx())


def rpgSkinPreconstructedVertsToBones(bones, start=0, count=-1):
    """Skin the committed vertices with the bones' matrices (NoesisPython parses the list as for
    multiplyBones: bones sit at their NoeBone.index, gaps are identity)."""
    from rapi.bones import _parseBones

    c = _ctx()
    native = _parseBones(bones)
    if not native:
        noesis.doException("Invalid bone list")
    rapi.rpgeo.skinToBones(c, [b.mat for b in native], max(start, 0), count if count >= 0 else None)


# model construction (rapi/rpgbuild.py)

def rpgConstructModel():
    return _rpgbuild.constructModel(_ctx())

def rpgConstructModelSlim():
    return rpgConstructModel()

def rpgConstructModelAndSort():
    c = _ctx()
    rapi.rpgeo.sortTriangles(c)  # it stays sorted in the context, as in the engine
    return _rpgbuild.constructModel(c)

def rpgConstructModelAndSortSlim():
    return rpgConstructModelAndSort()


# immediate mode (rapi/rpgimm.py)

def immBegin(shape):
    _imm.begin(_ctx(), shape)

def immEnd():
    _imm.end(_ctx())

def immVertex3(vertex):
    _imm.feedList(_ctx(), _imm.POSITION, vertex, 3)

def immNormal3(normal):
    _imm.feedList(_ctx(), _imm.NORMAL, normal, 3)

def immTangent4(tangent):
    _imm.feedList(_ctx(), _imm.TANGENT, tangent, 4)

def immUV2(uv, slot=0):
    _imm.feedList(_ctx(), _imm.UV, uv, 2, max(0, slot))

def immLMUV2(lmuv):
    _imm.feedList(_ctx(), _imm.UV, lmuv, 2, 1)

def immColor3(color):
    _imm.feedList(_ctx(), _imm.COLOR, color, 3)

def immColor4(color):
    _imm.feedList(_ctx(), _imm.COLOR, color, 4)

def immBoneIndex(boneIndex):
    _imm.feedList(_ctx(), _imm.BONEINDEX, boneIndex, None)

def immBoneWeight(boneWeight):
    _imm.feedList(_ctx(), _imm.BONEWEIGHT, boneWeight, None)

def immUserData(name, data, flags=0):
    _imm.userData(_ctx(), name, data)

def immVertMorphIndex(index):
    _imm.morphIndex(_ctx(), index)

def _typedFeed(attr, type, count):
    def feed(data, offset=0):
        _imm.feedData(_ctx(), attr, data, type, count, offset)
    return feed

def _uvFeed(type):
    def feed(data, offset=0, slot=0):
        _imm.feedData(_ctx(), _imm.UV, data, type, 2, offset, max(0, slot))
    return feed

def _countedFeed(attr, type):
    def feed(data, count, offset=0):
        _imm.feedData(_ctx(), attr, data, type, count, offset)
    return feed

def _anyFeed(attr, slot=0):
    def feed(data, type, count, offset=0):
        _imm.feedData(_ctx(), attr, data, type, count, offset, slot)
    return feed

_F, _HF, _S, _US = noesis.RPGEODATA_FLOAT, noesis.RPGEODATA_HALFFLOAT, noesis.RPGEODATA_SHORT, noesis.RPGEODATA_USHORT
immVertex3f, immVertex3hf, immVertex3s, immVertex3us = (_typedFeed(_imm.POSITION, t, 3) for t in (_F, _HF, _S, _US))
immNormal3f, immNormal3hf, immNormal3s, immNormal3us = (_typedFeed(_imm.NORMAL, t, 3) for t in (_F, _HF, _S, _US))
immTangent4f, immTangent4hf, immTangent4s, immTangent4us = (_typedFeed(_imm.TANGENT, t, 4) for t in (_F, _HF, _S, _US))
immColor3f, immColor3hf, immColor3s, immColor3us = (_typedFeed(_imm.COLOR, t, 3) for t in (_F, _HF, _S, _US))
immColor4f, immColor4hf, immColor4s, immColor4us = (_typedFeed(_imm.COLOR, t, 4) for t in (_F, _HF, _S, _US))
immUV2f, immUV2hf, immUV2s, immUV2us = (_uvFeed(t) for t in (_F, _HF, _S, _US))
immLMUV2f, immLMUV2hf, immLMUV2s, immLMUV2us = (
    lambda data, offset=0, _t=t: _imm.feedData(_ctx(), _imm.UV, data, _t, 2, offset, 1) for t in (_F, _HF, _S, _US))
immBoneIndexb, immBoneIndexi, immBoneIndexs, immBoneIndexub, immBoneIndexui, immBoneIndexus = (
    _countedFeed(_imm.BONEINDEX, t) for t in (noesis.RPGEODATA_BYTE, noesis.RPGEODATA_INT, _S, noesis.RPGEODATA_UBYTE,
                                             noesis.RPGEODATA_UINT, _US))
immBoneWeightf, immBoneWeighthf, immBoneWeightub, immBoneWeightus = (
    _countedFeed(_imm.BONEWEIGHT, t) for t in (_F, _HF, noesis.RPGEODATA_UBYTE, _US))
immVertexX = _anyFeed(_imm.POSITION)
immNormalX = _anyFeed(_imm.NORMAL)
immTangentX = _anyFeed(_imm.TANGENT)
immUVX = _anyFeed(_imm.UV, 0)
immLMUVX = _anyFeed(_imm.UV, 1)
immColorX = _anyFeed(_imm.COLOR)
immBoneIndexX = _anyFeed(_imm.BONEINDEX)
immBoneWeightX = _anyFeed(_imm.BONEWEIGHT)

def setPreviewOption(key, value):
    # Stored for the viewer (e.g. "setAnimSpeed" -> frames per second).
    this.previewOptions[key] = value

def getPreviewOption(key, default=None):
    # noesis_py only: lets the viewer read options set by the loading plugin
    return this.previewOptions.get(key, default)

def setLastCheckedName(name):
    this.lastCheckedName = name
