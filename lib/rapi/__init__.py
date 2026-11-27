import os
import struct
import itertools
import numpy as np
import sys
import noesis
import inc_noesis
import rapi.pvr
import rapi.image
from rapi.imageops import (imageDecodeRaw, imageDecodeDXT, imageDecodeRawPal, imageApplyPalette,
    imageEncodeRaw, imageFlipRGBA32, imageResample, imageResampleBox, imageResampleNearest,
    imageResampleBicubic, imageScaleRGBA32, imageBlit32, imageOpaqueAlphaRGBA32,
    imageSwapChannelRGBA32, imageCopyChannelRGBA32, imageShiftUpTo8, imageToLinear, imageToGamma,
    imageNormalSwizzle, imageExpandU8Normals, imagePackU8Normals, imageGetDDSFromDXT,
    imageGetTGAFromRGBA32, imageWritePNGBuffer,
    imageInterpolatedSample, imageKernelProcess, imageGetTexRGBAFloat)
from rapi.decomp import (decompInflate, getInflatedSize, compressDeflate, decompLZMA, decompLZ4,
    decompLZO, decompPRS, getPRSSize, decompLZNT1, getLZNT1Size, decompLZS01)
from rapi.Context import Context
import rapi.rpgimm as _imm
import rapi.rpgeo
from rapi.crypto import decryptAES, encryptAES
from rapi.audio import decodeADPCMBlock, decodeXboxADPCMBlock
from rapi.splines import splineToMeshBuffers
from rapi.mathfn import swapEndianArray, beckmannToBlinnPhong, blinnPhongToBeckmann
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
from rapi.anim import (mergeKeyFramedFloats)
from util import logNotImplementedMethod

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

UNPACK_DTYPES = {
    noesis.RPGEODATA_BYTE: '<i1',
    noesis.RPGEODATA_FLOAT: '<f4',
    noesis.RPGEODATA_HALFFLOAT: '<f2',
    noesis.RPGEODATA_INT: '<i4',
    noesis.RPGEODATA_SHORT: '<i2',
    noesis.RPGEODATA_UBYTE: '<u1',
    noesis.RPGEODATA_UINT: '<u4',
    noesis.RPGEODATA_USHORT: '<u2',
    noesis.RPGEODATA_DOUBLE: '<f8',
}

def createProceduralAnim(bones, animations, numFrames):
    logNotImplementedMethod('createProceduralAnim', locals())

def createTriStrip(*args):
    logNotImplementedMethod('createTriStrip', locals())

def dataToFloatList(*args):
    logNotImplementedMethod('dataToFloatList', locals())

def dataToIntList(data, size, rpgeodataType, endianess):
    logNotImplementedMethod('dataToIntList', locals())

def decodeNormals32(normals, stride, xBits, yBits, zBits, endianness):
    logNotImplementedMethod('decodeNormals32', locals())

def decodePSPVert(*args):
    logNotImplementedMethod('decodePSPVert', locals())

def decodeTangents32(*args):
    logNotImplementedMethod('decodeTangents32', locals())

def decompBlast(*args):
    logNotImplementedMethod('decompBlast', locals())

def decompFPK(*args):
    logNotImplementedMethod('decompFPK', locals())

def decompLZHMelt(data, size):
    logNotImplementedMethod('decompLZHMelt', locals())

def decompLZO2(*args):
    logNotImplementedMethod('decompLZO2', locals())

def decompPuff(*args):
    logNotImplementedMethod('decompPuff', locals())

def decompressEdgeIndices(*args):
    logNotImplementedMethod('decompressEdgeIndices', locals())

def decompXMemLZX(*args):
    logNotImplementedMethod('decompXMemLZX', locals())

def getLZHMeltSize(*args):
    logNotImplementedMethod('getLZHMeltSize', locals())

def imageDecodePVRTC(data, width, height, bitsPerPixel, decodeFlags = 0):
    # TODO: not a real decode yet: returns a 1/8-size image of the blocks' colour A (see TODO)
    return pvr.decode(data, width, height, bitsPerPixel)

def imageDXTRemoveFlatFractionBlocks(*args):
    logNotImplementedMethod('imageDXTRemoveFlatFractionBlocks', locals())

def imageEncodeDXT(data, sourcePixelStrideInBytes, width, height, encodeFormat):
    logNotImplementedMethod('imageEncodeDXT', locals())

def imageFromMortonOrder(data, width, height, dxtBlockBytes):
    logNotImplementedMethod('imageFromMortonOrder', locals())

def imageGaussianBlur(data, width, height, unk_2_0):
    logNotImplementedMethod('imageGaussianBlur', locals())

def imageGetPalette(data, exportWidth, exportHeight, unk_16, null_0, null_1):
    logNotImplementedMethod('imageGetPalette', locals())

def imageMedianCut(*args):
    logNotImplementedMethod('imageMedianCut', locals())

def imageNormalMapFromHeightMap(data, width, height, unk_2_0, unk_1_0):
    logNotImplementedMethod('imageNormalMapFromHeightMap', locals())

def imageToMortonOrder(sourceImageArray, width, height, bytesPerPixel = None, length = None, additionalFlags = None):
    logNotImplementedMethod('imageToMortonOrder', locals())

def imageTwiddlePS2(*args):
    logNotImplementedMethod('imageTwiddlePS2', locals())

def imageUntile360DXT(data, width, height, unk):
    logNotImplementedMethod('imageUntile360DXT', locals())

def imageUntile360Raw(data, width, height, unk_4):
    logNotImplementedMethod('imageUntile360Raw', locals())

def imageUntwiddlePS2(*args):
    logNotImplementedMethod('imageUntwiddlePS2', locals())

def imageUntwiddlePSP(*args):
    logNotImplementedMethod('imageUntwiddlePSP', locals())

# immediate mode (rapi/rpgimm.py)

def immBegin(shape):
    _imm.begin(this.context, shape)

def immEnd():
    _imm.end(this.context)

def immVertex3(vertex):
    _imm.feedList(this.context, _imm.POSITION, vertex, 3)

def immNormal3(normal):
    _imm.feedList(this.context, _imm.NORMAL, normal, 3)

def immTangent4(tangent):
    _imm.feedList(this.context, _imm.TANGENT, tangent, 4)

def immUV2(uv, slot=0):
    _imm.feedList(this.context, _imm.UV, uv, 2, max(0, slot))

def immLMUV2(lmuv):
    _imm.feedList(this.context, _imm.UV, lmuv, 2, 1)

def immColor3(color):
    _imm.feedList(this.context, _imm.COLOR, color, 3)

def immColor4(color):
    _imm.feedList(this.context, _imm.COLOR, color, 4)

def immBoneIndex(boneIndex):
    _imm.feedList(this.context, _imm.BONEINDEX, boneIndex, None)

def immBoneWeight(boneWeight):
    _imm.feedList(this.context, _imm.BONEWEIGHT, boneWeight, None)

def _typedFeed(attr, type, count):
    def feed(data, offset=0):
        _imm.feedData(this.context, attr, data, type, count, offset)
    return feed

def _uvFeed(type):
    def feed(data, offset=0, slot=0):
        _imm.feedData(this.context, _imm.UV, data, type, 2, offset, max(0, slot))
    return feed

def _countedFeed(attr, type):
    def feed(data, count, offset=0):
        _imm.feedData(this.context, attr, data, type, count, offset)
    return feed

def _anyFeed(attr, slot=0):
    def feed(data, type, count, offset=0):
        _imm.feedData(this.context, attr, data, type, count, offset, slot)
    return feed

_F, _HF, _S, _US = noesis.RPGEODATA_FLOAT, noesis.RPGEODATA_HALFFLOAT, noesis.RPGEODATA_SHORT, noesis.RPGEODATA_USHORT
immVertex3f, immVertex3hf, immVertex3s, immVertex3us = (_typedFeed(_imm.POSITION, t, 3) for t in (_F, _HF, _S, _US))
immNormal3f, immNormal3hf, immNormal3s, immNormal3us = (_typedFeed(_imm.NORMAL, t, 3) for t in (_F, _HF, _S, _US))
immTangent4f, immTangent4hf, immTangent4s, immTangent4us = (_typedFeed(_imm.TANGENT, t, 4) for t in (_F, _HF, _S, _US))
immColor3f, immColor3hf, immColor3s, immColor3us = (_typedFeed(_imm.COLOR, t, 3) for t in (_F, _HF, _S, _US))
immColor4f, immColor4hf, immColor4s, immColor4us = (_typedFeed(_imm.COLOR, t, 4) for t in (_F, _HF, _S, _US))
immUV2f, immUV2hf, immUV2s, immUV2us = (_uvFeed(t) for t in (_F, _HF, _S, _US))
immLMUV2f, immLMUV2hf, immLMUV2s, immLMUV2us = (
    lambda data, offset=0, _t=t: _imm.feedData(this.context, _imm.UV, data, _t, 2, offset, 1) for t in (_F, _HF, _S, _US))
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

def immUserData(*args):
    logNotImplementedMethod('immUserData', locals())

def immVertMorphIndex(*args):
    logNotImplementedMethod('immVertMorphIndex', locals())

def rpgBindBoneIndexBuffer(data, type, stride, count):
    return rpgBindBoneIndexBufferOfs(data, type, stride, 0, count)

def rpgBindBoneIndexBufferOfs(data, type, stride, offset, count):
    unpackedBuffer = unpackBuffer(data, type, stride, offset, count)
    this.context.boneIndexBuffer = unpackedBuffer

def rpgBindBoneWeightBuffer(data, type, stride, count):
    return rpgBindBoneWeightBufferOfs(data, type, stride, 0, count)

def rpgBindBoneWeightBufferOfs(data, type, stride, offset, count):
    unpackedBuffer = unpackBuffer(data, type, stride, offset, count)
    this.context.boneWeightBuffer = unpackedBuffer

def rpgBindColorBuffer(data, type, stride, count):
    return rpgBindColorBufferOfs(data, type, stride, 0, count)

def rpgBindColorBufferOfs(data, type, stride, offset, count):
    if not 1 <= count <= 4:
        noesis.doException('rpgBindColorBufferOfs, count argument must be one of 1, 2, 3, 4')

    unpackedBuffer = unpackBuffer(data, type, stride, offset, count)
    this.context.colorBuffer = unpackedBuffer

def rpgBindNormalBuffer(data, type, stride):
    return rpgBindNormalBufferOfs(data, type, stride, 0)

def rpgBindNormalBufferOfs(data, type, stride, offset):
    unpackedBuffer = unpackBuffer(data, type, stride, offset, 3)
    this.context.normalBuffer = unpackedBuffer

def rpgBindPositionBuffer(data, type, stride):
    return rpgBindPositionBufferOfs(data, type, stride, 0)

def rpgBindPositionBufferOfs(data, type, stride, offset):
    unpackedBuffer = unpackBuffer(data, type, stride, offset, 3)
    this.context.vertexBuffer = unpackedBuffer

def rpgBindTangentBuffer(data, type, stride):
    return rpgBindTangentBufferOfs(data, type, stride, 0)

def rpgBindTangentBufferOfs(data, type, stride, offset):
    logNotImplementedMethod('rpgBindTangentBufferOfs', locals())

def rpgBindUserDataBuffer(data, type, stride):
    return rpgBindUserDataBufferOfs(data, type, stride, 0)

def rpgBindUserDataBufferOfs(data, type, stride, offset):
    logNotImplementedMethod('rpgBindUserDataBufferOfs', locals())

def rpgBindUV1Buffer(data, type, stride):
    return rpgBindUV1BufferOfs(data, type, stride, 0)

def rpgBindUV1BufferOfs(data, type, stride, offset):
    unpackedBuffer = unpackBuffer(data, type, stride, offset, 2)
    this.context.uvBuffer = unpackedBuffer

def rpgBindUV2Buffer(data, type, stride):
    return rpgBindUV2BufferOfs(data, type, stride, 0)

def rpgBindUV2BufferOfs(data, type, stride, offset):
    unpackedBuffer = unpackBuffer(data, type, stride, offset, 2)
    this.context.uv2Buffer = unpackedBuffer

def rpgClearBufferBinds():
    this.context.clearBuffers()

def rpgClearMaterials(*args):
    logNotImplementedMethod('rpgClearMaterials', locals())

def rpgClearMorphs(*args):
    logNotImplementedMethod('rpgClearMorphs', locals())

def rpgClearNames(*args):
    logNotImplementedMethod('rpgClearNames', locals())

def rpgCommitMorphFrame(numMFPos):
    logNotImplementedMethod('rpgCommitMorphFrame', locals())

def rpgCommitMorphFrameSet():
    logNotImplementedMethod('rpgCommitMorphFrameSet', locals())

def rpgCommitTriangles(data, type, numIdx, shape, usePlotMap=1):
    if data is None:
        # no index data: the bound vertices in order (the index type is not used)
        unpackedBuffer = np.arange(numIdx, dtype=np.uint32)
        type = noesis.RPGEODATA_UINT
    else:
        unpackedBuffer = np.frombuffer(data, dtype=UNPACK_DTYPES[type], count=numIdx).copy()
    this.context.commit(unpackedBuffer, type, numIdx, shape, usePlotMap)

def rpgConstructModel():
    meshes = this.context.meshes
    model = inc_noesis.NoeModel(meshes)
    return model

def rpgConstructModelSlim():
    return rpgConstructModel()

def rpgCreateContext():
    context = Context()
    this.context = context
    return context

def rpgCreatePlaneSpaceUVs():
    logNotImplementedMethod('rpgCreatePlaneSpaceUVs', locals())

def rpgFeedMorphTargetNormals(morphNrmAr, type, stride):
    logNotImplementedMethod('rpgFeedMorphTargetNormals', locals())

def rpgFeedMorphTargetNormalsOfs(morphNrmAr, type, stride, offset):
    logNotImplementedMethod('rpgFeedMorphTargetNormalsOfs', locals())

def rpgFeedMorphTargetPositions(morphPosAr, type, stride):
    logNotImplementedMethod('rpgFeedMorphTargetPositions', locals())

def rpgFeedMorphTargetPositionsOfs(morphPosAr, type, stride, offset):
    logNotImplementedMethod('rpgFeedMorphTargetPositionsOfs', locals())

def rpgFlatNormals():
    rapi.rpgeo.flatNormals(this.context)

def rpgGetMorphBase(*args):
    logNotImplementedMethod('rpgGetMorphBase', locals())

def rpgGetOption(*args):
    logNotImplementedMethod('rpgGetOption', locals())

def rpgGetStripEnder(*args):
    logNotImplementedMethod('rpgGetStripEnder', locals())

def rpgGetTriangleCount(*args):
    logNotImplementedMethod('rpgGetTriangleCount', locals())

def rpgGetVertexCount():
    logNotImplementedMethod('rpgGetVertexCount', locals())

def rpgOptimize():
    rapi.rpgeo.optimize(this.context)

def rpgReset():
    logNotImplementedMethod('rpgReset', locals())

def rpgSetActiveContext(*args):
    logNotImplementedMethod('rpgSetActiveContext', locals())

def rpgSetBoneMap(boneMap):
    this.context.boneMap = boneMap

def rpgSetEndian(bigEndian):
    logNotImplementedMethod('rpgSetEndian', locals())

def rpgSetLightmap(name):
    this.context.lightMap = name
    Context.register(this.context.materialTable, name)

def rpgSetMaterial(material):
    this.context.material = material
    Context.register(this.context.materialTable, material)

def rpgSetMorphBase(*args):
    logNotImplementedMethod('rpgSetMorphBase', locals())

def rpgSetName(name):
    this.context.name = name
    Context.register(this.context.nameTable, name)

def rpgSetOption(key, value):
    logNotImplementedMethod('rpgSetOption', locals())

def rpgSetPosScaleBias(*args):
    logNotImplementedMethod('rpgSetPosScaleBias', locals())

def rpgSetStripEnder(*args):
    logNotImplementedMethod('rpgSetStripEnder', locals())

def rpgSetTransform(transform):
    # NoeMat43 applied to positions (as points) and normals (rotated, renormalized) of the
    # following commits; None clears it
    this.context.setTransform(transform)

def rpgSetTriWinding(*args):
    logNotImplementedMethod('rpgSetTriWinding', locals())

def rpgSetUVScaleBias(scale, bias):
    this.context.uvScaleBias = { "scale": scale, "bias": bias }

def rpgSkinPreconstructedVertsToBones(bindCorrectionBones, numPreCommitVerts, numVertsToSkin):
    logNotImplementedMethod('rpgSkinPreconstructedVertsToBones', locals())

def rpgSmoothNormals(*args):
    logNotImplementedMethod('rpgSmoothNormals', locals())

def rpgSmoothTangents():
    logNotImplementedMethod('rpgSmoothTangents', locals())

def rpgUnifyBinormals(unk_1):
    logNotImplementedMethod('rpgUnifyBinormals', locals())

def setPreviewOption(key, value):
    # Stored for the viewer (e.g. "setAnimSpeed" -> frames per second).
    this.previewOptions[key] = value

def getPreviewOption(key, default=None):
    # noesis_py only: lets the viewer read options set by the loading plugin
    return this.previewOptions.get(key, default)

def unpackPS2VIF(*args):
    logNotImplementedMethod('unpackPS2VIF', locals())

def setLastCheckedName(name):
    this.lastCheckedName = name

def unpackBuffer(data, type, stride, offset, count):
    """(vertices, count) numpy array of the `count` values at `offset` in every `stride`
    bytes of `data`; vertices whose values would run past the end are dropped."""
    dtype = np.dtype(UNPACK_DTYPES[type])
    data = memoryview(data).cast('B')
    need = offset + dtype.itemsize * count
    n = (len(data) - need) // stride + 1 if len(data) >= need else 0
    view = np.ndarray((n, count), dtype=dtype, buffer=data, offset=offset,
                      strides=(stride, dtype.itemsize))
    return view.copy()
