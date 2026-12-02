import sys
import struct
import math
from noesis.Handler import Handler
from noesis.host import (logOutput, logError, logFlush, logPopup, doException, register,
    setHandlerTypeCheck, setHandlerLoadModel, setHandlerWriteModel, setHandlerWriteAnim,
    setHandlerLoadRGBA, setHandlerWriteRGBA, setHandlerExtractArc, setTypeExportOptions,
    setTypeSharedModelFlags, disableFormatByDescription, getFormatExtensionFlags,
    isSupportedFileExtension, fileIsLoadable, addOption, optWasInvoked, optGetArg, registerTool,
    checkToolMenuItem, setToolFlags, getToolFlags, setToolSubMenuName, setToolVisibleCallback,
    registerCleanupFunction, getMainPath, getOpenPreviewFile, getSelectedFile, getSelectedDirectory,
    setSelectedDirectory, getScenesPath, getPluginsPath, getAPIVersion, getWindowHandle, userPrompt,
    messagePrompt, pumpModalStatus, clearModalStatus, openFile, openAndRemoveTempFile,
    loadImageRGBA, saveImageRGBA, saveImageFromTexture, nativeYield, getResourceHandle,
    isPreviewModuleRAPIValid, setPreviewModuleRAPI, openDataViewer, closeDataViewer, getDataViewerSetting,
    setDataViewerSetting)
from noesis.AllocType import (dangle, allocType, allocBytes, getFloat16, encodeFloat16, bsReadBytes,
    bsReadBits, bsReadRevBits, bsReadBool, bsReadByte, bsReadUByte, bsReadShort, bsReadUShort,
    bsReadInt, bsReadUInt, bsReadInt64, bsReadUInt64, bsReadFloat, bsReadDouble, bsReadUInt24,
    bsReadString, bsReadLine, bsWriteBytes, bsWriteBits, bsWriteBool, bsWriteByte, bsWriteUByte,
    bsWriteShort, bsWriteUShort, bsWriteInt, bsWriteUInt, bsWriteInt64, bsWriteUInt64,
    bsWriteFloat, bsWriteDouble, bsWriteString, bsGetBuffer, bsGetBufferSlice, bsGetSize,
    bsGetOfs, bsSetOfs, bsGetBitOfs, bsSetBitOfs, bsSetEndian, bsGetFlags, bsSetFlags)
from noesis.mathops import (validateListType, validateListTypes, vec3Validate, quat3Validate,
    anglesValidate, vec4Validate, quatValidate, mat43Validate, mat44Validate, vec3Add, vec3Sub,
    vec3Mul, vec3Div, vec3Dot, vec3Cross, vec3Len, vec3LenSq, vec3Norm, vec3Lerp, vec3FromBytes,
    vec3ToBytes, vec3ToAngles, vec3ToVec4, vec3ToMat43, vec4Add, vec4Sub, vec4Mul, vec4Div, vec4Dot,
    vec4Len, vec4LenSq, vec4Norm, vec4Lerp, vec4FromBytes, vec4ToBytes, vec4ToVec3, anglesMod,
    anglesNormalize180, anglesNormalize360, anglesAngleVectors, anglesALerp, anglesToVec3,
    anglesToMat43, anglesToMat43_XYZ, anglesToQuat, mat43Add, mat43Sub, mat43Mul,
    mat43TransformPoint, mat43TransformNormal, mat43TransformVec4, mat43Transpose, mat43Inverse,
    mat43Orthogonalize, mat43IsSkewed, mat43Rotate, mat43Translate, mat43Lerp, mat43SLerp,
    mat43SwapHandedness, mat43ToQuat, mat43ToAngles, mat43ToMat44, mat43FromBytes, mat43ToBytes,
    mat44Add, mat44Sub, mat44Mul, mat44TransformVec4, mat44Transpose, mat44Inverse, mat44Rotate,
    mat44Translate, mat44SwapHandedness, mat44ToMat43, mat44FromBytes, mat44ToBytes, quat3ToQuat,
    quat3FromBytes, quat3ToBytes, quatAdd, quatSub, quatMul, quatTransformPoint,
    quatTransformNormal, quatTranspose, quatLen, quatNormalize, quatLerp, quatSLerp, quatToQuat3,
    quatToMat43, quatToAngles, quatFromBytes, quatToBytes, constLerp, linLerp, bilinLerp, triLerp,
    cubicLerp, hermiteLerp, nextPow2, countBits, signedBits, transformBits, transformBitsInverse,
    transformBitsArray, transformBitsInverseArray, planeFromPoints, cubicBezier3D, bezier3D,
    bezierTangent3D, morton2D, log2, getMFFP, encodeMFFP, getArbitraryFloat, encodeArbitraryFloat,
    nybbleSwap, lerpSamples, swapEndianArray, deinterleaveBytes, interleaveUniformBytes)
from noesis.splines import getCharSplineSet
from noesis.hardware import (comGetPortPaths, comOpenPort, comClosePort, comRead, comWrite,
    comGetInfo, comSetInfo, comGetTimeouts, comSetTimeouts, usbOpenDevice, usbCloseDevice,
    usbControlTransfer, usbGetEndpointCount, usbGetEndpointInfo, usbReadEndpoint,
    usbReadEndpointId, usbWriteEndpoint, usbWriteEndpointId, usbSetAltInterface,
    usbSetEndpointTimeout, usbSetEndpointTimeoutId, desktopCapStart, desktopCapEnd,
    desktopCapAvailableBufferCount, desktopCapGetOldestBuffer, desktopCapClearOldestBuffer,
    desktopCapClearOldestBufferIfAvailable, registerDebuggerDataHandler,
    registerDebuggerTickCallback, debuggerReadData, debuggerWriteData, registerVrMenuItem,
    enterCustomVrMenuState, setCustomVrMenuItem)
from noesis.jaguar import jaguarRISCDisassemble
from util import logNotImplementedMethod, notImplemented

jaguarM68KDisassemble = notImplemented("noesis.jaguarM68KDisassemble",
    "Noesis uses the Musashi 68k disassembler; not ported")

BITSTREAMFL_BIGENDIAN = 65536
BITSTREAMFL_DESCENDINGBITS = 131072
BITSTREAMFL_USERFLAG1 = 16777216
BITSTREAMFL_USERFLAG2 = 33554432
BITSTREAMFL_USERFLAG3 = 67108864
BITSTREAMFL_USERFLAG4 = 134217728
BITSTREAMFL_USERFLAG5 = 268435456
BITSTREAMFL_USERFLAG6 = 536870912
BITSTREAMFL_USERFLAG7 = 1073741824
BITSTREAMFL_USERFLAG8 = -2147483648
BLITFLAG_ALLOWCLIP = 2
BLITFLAG_ALPHABLEND = 1
BLITFLAG_ALPHATEST = 4
BONEFLAG_DECOMPLERP = 8
BONEFLAG_DIRECTLERP = 2
BONEFLAG_NOLERP = 4
BONEFLAG_ORTHOLERP = 1
DECODEFLAG_PS2SHIFT = 1
FOURCC_ATI1 = 826889281
FOURCC_ATI2 = 843666497
FOURCC_BC1 = 827611204
FOURCC_BC2 = 861165636
FOURCC_BC3 = 894720068
FOURCC_BC4 = 826889281
FOURCC_BC5 = 843666497
FOURCC_BC6H = 1211515714
FOURCC_BC6S = 1396065090
FOURCC_BC7 = 1480016706
FOURCC_DX10 = 808540228
FOURCC_DXT1 = 827611204
FOURCC_DXT1NORMAL = 1311855684
FOURCC_DXT3 = 861165636
FOURCC_DXT5 = 894720068
g_flDegToRad = 0.01745329238474369
g_flPI = 3.1415927410125732
g_flRadToDeg = 57.2957763671875
KFANIMFLAG_PLUSONE = 8
KFANIMFLAG_ROUNDUP = 16
KFANIMFLAG_SEPARATETS = 1
KFANIMFLAG_TRANSPOSESCALE = 2
KFANIMFLAG_USEBONETIMES = 4
KFBONEFLAG_ADDITIVE = 2
KFBONEFLAG_ADDITIVE_TP = 4
KFBONEFLAG_MODELSPACE = 1
KFBONEFLAG_NLERP = 8
KFBONEFLAG_NLERP_TP = 16
KFDFLAG_COMPONENT_MASK = 7
KFDFLAG_EASE = 8
KFDFLAG_SMOOTHTANGENTS = 64
KFDFLAG_WRAP_TO_FIRST = 32
KFDFLAG_WRAP_TO_LAST = 16
kNHDRTF_Lum_F32 = 2
kNHDRTF_RGB_F96 = 0
kNHDRTF_RGBA_F128 = 1
kNHDRTF_RGBA_F64 = 3
MAX_NOESIS_PATH = 4096
NANIMFLAG_FORCENAMEMATCH = 1
NANIMFLAG_INVALIDHIERARCHY = 2
NFORMATFLAG_ANIMWRITE = 32
NFORMATFLAG_ARCREAD = 1
NFORMATFLAG_IMGREAD = 2
NFORMATFLAG_IMGWRITE = 4
NFORMATFLAG_MODELREAD = 8
NFORMATFLAG_MODELWRITE = 16
NMATFLAG2_CAVITY_PBR_BLUE = 512
NMATFLAG2_DECAL = 256
NMATFLAG2_ENV_FLIP_Y = 128
NMATFLAG2_LMMASK = 1
NMATFLAG2_OCCL_BLUE = 64
NMATFLAG2_OCCL_ISLM = 32
NMATFLAG2_OCCL_UV1 = 16
NMATFLAG2_OPACITY_UV1 = 1024
NMATFLAG2_OPACITY_UV2 = 2048
NMATFLAG2_PREFERPPL = 4
NMATFLAG2_SPEC_IS_GAMMASPACE = 8
NMATFLAG2_UV1_ANY = 1040
NMATFLAG2_UV2_ANY = 2048
NMATFLAG2_VCOLORMATDIFFUSE = 2
NMATFLAG_BASICBLEND = 134217728
NMATFLAG_BLENDEDNORMALS = 16
NMATFLAG_DIFFUSE_UV1 = 1073741824
NMATFLAG_ENV_FLIP = 1048576
NMATFLAG_FORCESELFSORT = 268435456
NMATFLAG_GAMMACORRECT = 8192
NMATFLAG_KAJIYAKAY = 32
NMATFLAG_NMAPSWAPRA = 1
NMATFLAG_NORMAL_UV1 = 33554432
NMATFLAG_NORMALMAP_FLIPY = 131072
NMATFLAG_NORMALMAP_NODERZ = 262144
NMATFLAG_PBR_ALBEDOENERGYCON = 4194304
NMATFLAG_PBR_COMPENERGYCON = 8388608
NMATFLAG_PBR_METAL = 65536
NMATFLAG_PBR_ROUGHNESS_NRMALPHA = 536870912
NMATFLAG_PBR_SPEC = 32768
NMATFLAG_PBR_SPEC_IR_RG = 524288
NMATFLAG_PREVIEWLOAD = 4
NMATFLAG_SORT01 = 64
NMATFLAG_SPEC_UV1 = 67108864
NMATFLAG_SPRITE_FACINGXY = 16777216
NMATFLAG_TWOSIDED = 2
NMATFLAG_USELMUVS = 8
NMATFLAG_UV1_ANY = 1174405120
NMATFLAG_VCOLORSUBTRACT = 16384
NMSHAREDFL_BONEPALETTE = 1024
NMSHAREDFL_FLATWEIGHTS = 8
NMSHAREDFL_FLATWEIGHTS_FORCE4 = 16
NMSHAREDFL_NO_CREATE_UVS = 4096
NMSHAREDFL_REVERSEWINDING = 32
NMSHAREDFL_UNIQUEVERTS = 256
NMSHAREDFL_WANTGLOBALARRAY = 2
NMSHAREDFL_WANTNEIGHBORS = 1
NMSHAREDFL_WANTTANGENTS = 4
NMSHAREDFL_WANTTANGENTS4 = 64
NMSHAREDFL_WANTTANGENTS4R = 128
NOE_ENCODEDXT_BC1 = 0
NOE_ENCODEDXT_BC2 = 3
NOE_ENCODEDXT_BC3 = 1
NOE_ENCODEDXT_BC4 = 2
NOE_ENCODEDXT_BC5 = 4
NOE_ENCODEDXT_BC6H = 5
NOE_ENCODEDXT_BC6S = 6
NOE_ENCODEDXT_BC7 = 7
NOEBLEND_DST_ALPHA = 7
NOEBLEND_DST_COLOR = 9
NOEBLEND_NONE = 0
NOEBLEND_ONE = 2
NOEBLEND_ONE_MINUS_DST_ALPHA = 8
NOEBLEND_ONE_MINUS_DST_COLOR = 10
NOEBLEND_ONE_MINUS_SRC_ALPHA = 6
NOEBLEND_ONE_MINUS_SRC_COLOR = 4
NOEBLEND_SRC_ALPHA = 5
NOEBLEND_SRC_ALPHA_SATURATE = 11
NOEBLEND_SRC_COLOR = 3
NOEBLEND_ZERO = 1
NOEFSMODE_READBINARY = 0
NOEFSMODE_READWRITEBINARY = 2
NOEFSMODE_WRITEBINARY = 1
NOEKF_INTERPOLATE_BEZIER = 5
NOEKF_INTERPOLATE_BEZIER_R = 6
NOEKF_INTERPOLATE_CATMULLROM = 2
NOEKF_INTERPOLATE_HERMITE = 4
NOEKF_INTERPOLATE_LINEAR = 0
NOEKF_INTERPOLATE_NEAREST = 1
NOEKF_INTERPOLATE_TCB = 3
NOEKF_ROTATION_EULER_SINGLE = 2
NOEKF_ROTATION_EULER_XYZ_3 = 1
NOEKF_ROTATION_MATRIX_33 = 3
NOEKF_ROTATION_QUATERNION_4 = 0
NOEKF_SCALE_SCALAR_1 = 0
NOEKF_SCALE_SINGLE = 1
NOEKF_SCALE_TRANSPOSED_VECTOR_3 = 3
NOEKF_SCALE_VECTOR_3 = 2
NOEKF_TRANSLATION_SINGLE = 1
NOEKF_TRANSLATION_VECTOR_3 = 0
NOESIS_PLUGIN_VERSION = 3
NOESIS_PLUGINAPI_VERSION = 83
NOESISTEX_DXT1 = 3
NOESISTEX_DXT3 = 4
NOESISTEX_DXT5 = 5
NOESISTEX_RGB24 = 2
NOESISTEX_RGBA32 = 1
NOESISTEX_UNKNOWN = 0
NOESPLINEFLAG_CLOSED = 1
NOEUSERVAL_BOOL = 4
NOEUSERVAL_FILEPATH = 5
NOEUSERVAL_FLOAT = 2
NOEUSERVAL_FOLDERPATH = 6
NOEUSERVAL_INT = 3
NOEUSERVAL_NONE = 0
NOEUSERVAL_SAVEFILEPATH = 7
NOEUSERVAL_STRING = 1
NSEQFLAG_NONLOOPING = 1
NSEQFLAG_REVERSE = 2
NTEXFLAG_CUBEMAP = 256
NTEXFLAG_FILTER_NEAREST = 16
NTEXFLAG_HDRISLINEAR = 2048
NTEXFLAG_ISLINEAR = 1024
NTEXFLAG_ISNORMALMAP = 1
NTEXFLAG_PREVIEWLOAD = 128
NTEXFLAG_SEGMENTED = 2
NTEXFLAG_STEREO = 4
NTEXFLAG_STEREO_SWAP = 8
NTEXFLAG_WANTSEAMLESS = 4096
NTEXFLAG_WRAP_CLAMP = 32
NTEXFLAG_WRAP_MIRROR_CLAMP = 16384
NTEXFLAG_WRAP_MIRROR_REPEAT = 8192
NTEXFLAG_WRAP_REPEAT = 0
NTEXFLAG_WRAP_SEP_ST = 32768
NTEXFLAG_WRAP_T_CLAMP = 65536
NTEXFLAG_WRAP_T_MIRROR_CLAMP = 262144
NTEXFLAG_WRAP_T_MIRROR_REPEAT = 131072
NTEXFLAG_WRAP_T_REPEAT = 0
NTOOLFLAG_CONTEXTITEM = 1
NTOOLFLAG_USERBITS = -268435456
NUM_NOE_BLENDS = 12
NUM_NOEKF_INTERPOLATION_TYPES = 7
NUM_NOEKF_ROTATION_TYPES = 4
NUM_NOEKF_SCALE_TYPES = 4
NUM_NOEKF_TRANSLATION_TYPES = 2
NUM_RPGEO_DATATYPES = 9
NUM_RPGEO_TYPES = 12
OPTFLAG_WANTARG = 1
PS2_VIFCODE_BASE = 3
PS2_VIFCODE_DIRECT = 80
PS2_VIFCODE_DIRECTHL = 81
PS2_VIFCODE_FLUSH = 17
PS2_VIFCODE_FLUSHA = 19
PS2_VIFCODE_FLUSHE = 16
PS2_VIFCODE_ITOP = 4
PS2_VIFCODE_MARK = 7
PS2_VIFCODE_MPG = 74
PS2_VIFCODE_MSCAL = 20
PS2_VIFCODE_MSCALF = 21
PS2_VIFCODE_MSCNT = 23
PS2_VIFCODE_MSKPATH3 = 6
PS2_VIFCODE_NOP = 0
PS2_VIFCODE_OFFSET = 2
PS2_VIFCODE_STCOL = 49
PS2_VIFCODE_STCYCL = 1
PS2_VIFCODE_STMASK = 32
PS2_VIFCODE_STMOD = 5
PS2_VIFCODE_STROW = 48
PVRTC_DECODE_BICUBIC = 4
PVRTC_DECODE_LINEARORDER = 2
PVRTC_DECODE_PVRTC2 = 1
PVRTC_DECODE_PVRTC2_NO_OR_WITH_0_ALPHA = 16
PVRTC_DECODE_PVRTC2_ROTATE_BLOCK_PAL = 8
RPGEO_NONE = 0
RPGEO_POINTS = 1
RPGEO_POLYGON = 5
RPGEO_QUAD = 4
RPGEO_QUAD_ABC_ACD = 10
RPGEO_QUAD_ABC_BCD = 9
RPGEO_QUAD_ABC_DCA = 11
RPGEO_QUAD_STRIP = 7
RPGEO_TRIANGLE = 2
RPGEO_TRIANGLE_FAN = 6
RPGEO_TRIANGLE_STRIP = 3
RPGEO_TRIANGLE_STRIP_FLIPPED = 8
RPGEODATA_BYTE = 7
RPGEODATA_DOUBLE = 6
RPGEODATA_FLOAT = 0
RPGEODATA_HALFFLOAT = 5
RPGEODATA_INT = 1
RPGEODATA_SHORT = 3
RPGEODATA_UBYTE = 8
RPGEODATA_UINT = 2
RPGEODATA_USHORT = 4
RPGOPT_BIGENDIAN = 1
RPGOPT_DERIVEBONEORIS = 8
RPGOPT_FILLINWEIGHTS = 16
RPGOPT_FIXTRIWINDINGS = 8192
RPGOPT_GEOTWOSIDEDPRV = 2048
RPGOPT_MORPH_RELATIVENORMALS = 256
RPGOPT_MORPH_RELATIVEPOSITIONS = 128
RPGOPT_NOINDEXLIMIT = 16384
RPGOPT_SANITIZEWEIGHTS = 4096
RPGOPT_SNAPTANGENTW = 512
RPGOPT_SWAPHANDEDNESS = 32
RPGOPT_TANMATROTATE = 4
RPGOPT_TRIWINDBACKWARD = 2
RPGOPT_UNSAFE = 64
RPGVUFLAG_NOREUSE = 2
RPGVUFLAG_PERINSTANCE = 1
SHAREDSTRIP_LIST = 0
SHAREDSTRIP_STRIP = 1
TEXRGBAFLOAT_FLAG_NOHDR = 1
TEXRGBAFLOAT_FLAG_NORMALIZE = 32
TEXRGBAFLOAT_FLAG_RGB = 4
TEXRGBAFLOAT_FLAG_SCALEANDBIAS = 2
TEXRGBAFLOAT_FLAG_TOGAMMA = 16
TEXRGBAFLOAT_FLAG_TOLINEAR = 8
TILE_CHOP_FLAG_MIRROR_X = 16777216
TILE_CHOP_FLAG_MIRROR_Y = 33554432

# state

this = sys.modules[__name__]
this.plugins = []
this.modules = {}  # instantiateModule handle -> saved rapi state
this.nextModuleHandle = 1
this.rapiStack = []  # pushRAPIContext / setModuleRAPI
this.storedRapi = None
this.tools = []  # registerTool
this.cleanupFunctions = []  # registerCleanupFunction
this.invokedOptions = {}  # command-line options: name -> argument (None for flags)
this.selectedFile = None  # getSelectedFile for tools
this.application = None  # the running NoesisApplication (openFile)

def freeModule(handle):
    this.modules.pop(handle, None)

def instantiateModule():
    """A module instance: its own rapi state (file names and rpgeo context); returns a handle."""
    handle = this.nextModuleHandle
    this.nextModuleHandle += 1
    this.modules[handle] = (None, None, None, None)
    return handle

def setModuleRAPI(handle):
    """Make rapi act on the module's state; a negative handle switches back to the state before
    the first switch."""
    if handle < 0:
        if this.rapiStack:
            _restoreRapi(this.rapiStack.pop(0))
            this.rapiStack.clear()
        return
    if handle not in this.modules:
        doException("Invalid module handle.")
    if not this.rapiStack:
        this.rapiStack.append(_captureRapi())
    _restoreRapi(this.modules[handle])


def pushRAPIContext():
    this.rapiStack.append(_captureRapi())


def popRAPIContext():
    if this.rapiStack:
        _restoreRapi(this.rapiStack.pop())


def storeCurrentRAPI():
    this.storedRapi = _captureRapi()


def restoreCurrentRAPI():
    if this.storedRapi is not None:
        _restoreRapi(this.storedRapi)


def _captureRapi():
    import rapi
    return (rapi.this.inputName, rapi.this.outputName, rapi.this.lastCheckedName, rapi.this.context)


def _restoreRapi(saved):
    import rapi
    rapi.this.inputName, rapi.this.outputName, rapi.this.lastCheckedName, rapi.this.context = saved

import inc_noesis
