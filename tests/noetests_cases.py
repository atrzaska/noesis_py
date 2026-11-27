from inc_noesis import *
from noesis import *
import rapi
import os

# Pure-Python cannot bit-reproduce the native module's sinf/cosf/atan2, so the
# angle/quaternion/matrix conversions land within ~1-2 ULP rather than exactly.
# By default noeassert allows that tolerance; set NOETESTS_EXACT=true to require
# exact equality (useful for spotting real regressions in the exact functions).
FLOAT_TOLERANCE = 0.0 if os.getenv('NOETESTS_EXACT') == 'true' else 1e-5

def registerNoesisTypes():
    handle = register('Test Format', '.test')
    setHandlerTypeCheck(handle, checkType)
    setHandlerLoadModel(handle, loadModel)
    return 1

def checkType(data):
    return 1

def valuesClose(result, expected):
    if isinstance(expected, (bytes, bytearray)):
        return result == expected
    if isinstance(expected, bool):
        return result == expected
    if isinstance(expected, (int, float)):
        if not isinstance(result, (int, float)):
            return False
        return abs(result - expected) <= FLOAT_TOLERANCE * max(1.0, abs(result), abs(expected))
    # Noe* types, tuples and lists expose __len__/__getitem__; compare elementwise.
    if hasattr(expected, '__len__') and hasattr(expected, '__getitem__'):
        if not (hasattr(result, '__len__') and hasattr(result, '__getitem__')):
            return False
        if len(result) != len(expected):
            return False
        return all(valuesClose(result[i], expected[i]) for i in range(len(expected)))
    return result == expected

def noeassert(name, result, expected):
    classMatching = result.__class__.__name__ == expected.__class__.__name__
    valueMatching = valuesClose(result, expected)

    if classMatching and valueMatching:
        print('OK ' + name)
    else:
        print('ERR ' + name)
        print('    exptected: ' + str(expected))
        print('          got: ' + str(result))

def loadModel(data, mdlList):
    print('Constants')
    noeassert('BITSTREAMFL_BIGENDIAN', BITSTREAMFL_BIGENDIAN, 65536)
    noeassert('BITSTREAMFL_DESCENDINGBITS', BITSTREAMFL_DESCENDINGBITS, 131072)
    noeassert('BITSTREAMFL_USERFLAG1', BITSTREAMFL_USERFLAG1, 16777216)
    noeassert('BITSTREAMFL_USERFLAG2', BITSTREAMFL_USERFLAG2, 33554432)
    noeassert('BITSTREAMFL_USERFLAG3', BITSTREAMFL_USERFLAG3, 67108864)
    noeassert('BITSTREAMFL_USERFLAG4', BITSTREAMFL_USERFLAG4, 134217728)
    noeassert('BITSTREAMFL_USERFLAG5', BITSTREAMFL_USERFLAG5, 268435456)
    noeassert('BITSTREAMFL_USERFLAG6', BITSTREAMFL_USERFLAG6, 536870912)
    noeassert('BITSTREAMFL_USERFLAG7', BITSTREAMFL_USERFLAG7, 1073741824)
    noeassert('BITSTREAMFL_USERFLAG8', BITSTREAMFL_USERFLAG8, -2147483648)
    noeassert('BLITFLAG_ALPHABLEND', BLITFLAG_ALPHABLEND, 1)
    noeassert('BONEFLAG_DECOMPLERP', BONEFLAG_DECOMPLERP, 8)
    noeassert('BONEFLAG_DIRECTLERP', BONEFLAG_DIRECTLERP, 2)
    noeassert('BONEFLAG_NOLERP', BONEFLAG_NOLERP, 4)
    noeassert('BONEFLAG_ORTHOLERP', BONEFLAG_ORTHOLERP, 1)
    noeassert('DECODEFLAG_PS2SHIFT', DECODEFLAG_PS2SHIFT, 1)
    noeassert('FOURCC_ATI1', FOURCC_ATI1, 826889281)
    noeassert('FOURCC_ATI2', FOURCC_ATI2, 843666497)
    noeassert('FOURCC_BC1', FOURCC_BC1, 827611204)
    noeassert('FOURCC_BC2', FOURCC_BC2, 861165636)
    noeassert('FOURCC_BC3', FOURCC_BC3, 894720068)
    noeassert('FOURCC_BC4', FOURCC_BC4, 826889281)
    noeassert('FOURCC_BC5', FOURCC_BC5, 843666497)
    noeassert('FOURCC_BC6H', FOURCC_BC6H, 1211515714)
    noeassert('FOURCC_BC6S', FOURCC_BC6S, 1396065090)
    noeassert('FOURCC_BC7', FOURCC_BC7, 1480016706)
    noeassert('FOURCC_DX10', FOURCC_DX10, 808540228)
    noeassert('FOURCC_DXT1', FOURCC_DXT1, 827611204)
    noeassert('FOURCC_DXT1NORMAL', FOURCC_DXT1NORMAL, 1311855684)
    noeassert('FOURCC_DXT3', FOURCC_DXT3, 861165636)
    noeassert('FOURCC_DXT5', FOURCC_DXT5, 894720068)
    noeassert('g_flDegToRad', g_flDegToRad, 0.01745329238474369)
    noeassert('g_flPI', g_flPI, 3.1415927410125732)
    noeassert('g_flRadToDeg', g_flRadToDeg, 57.2957763671875)
    noeassert('MAX_NOESIS_PATH', MAX_NOESIS_PATH, 4096)
    noeassert('NANIMFLAG_FORCENAMEMATCH', NANIMFLAG_FORCENAMEMATCH, 1)
    noeassert('NANIMFLAG_INVALIDHIERARCHY', NANIMFLAG_INVALIDHIERARCHY, 2)
    noeassert('NFORMATFLAG_ANIMWRITE', NFORMATFLAG_ANIMWRITE, 32)
    noeassert('NFORMATFLAG_ARCREAD', NFORMATFLAG_ARCREAD, 1)
    noeassert('NFORMATFLAG_IMGREAD', NFORMATFLAG_IMGREAD, 2)
    noeassert('NFORMATFLAG_IMGWRITE', NFORMATFLAG_IMGWRITE, 4)
    noeassert('NFORMATFLAG_MODELREAD', NFORMATFLAG_MODELREAD, 8)
    noeassert('NFORMATFLAG_MODELWRITE', NFORMATFLAG_MODELWRITE, 16)
    noeassert('NMATFLAG_BLENDEDNORMALS', NMATFLAG_BLENDEDNORMALS, 16)
    noeassert('NMATFLAG_ENV_FLIP', NMATFLAG_ENV_FLIP, 1048576)
    noeassert('NMATFLAG_GAMMACORRECT', NMATFLAG_GAMMACORRECT, 8192)
    noeassert('NMATFLAG_KAJIYAKAY', NMATFLAG_KAJIYAKAY, 32)
    noeassert('NMATFLAG_NMAPSWAPRA', NMATFLAG_NMAPSWAPRA, 1)
    noeassert('NMATFLAG_NORMAL_UV1', NMATFLAG_NORMAL_UV1, 33554432)
    noeassert('NMATFLAG_NORMALMAP_FLIPY', NMATFLAG_NORMALMAP_FLIPY, 131072)
    noeassert('NMATFLAG_NORMALMAP_NODERZ', NMATFLAG_NORMALMAP_NODERZ, 262144)
    noeassert('NMATFLAG_PBR_ALBEDOENERGYCON', NMATFLAG_PBR_ALBEDOENERGYCON, 4194304)
    noeassert('NMATFLAG_PBR_COMPENERGYCON', NMATFLAG_PBR_COMPENERGYCON, 8388608)
    noeassert('NMATFLAG_PBR_METAL', NMATFLAG_PBR_METAL, 65536)
    noeassert('NMATFLAG_PBR_ROUGHNESS_NRMALPHA', NMATFLAG_PBR_ROUGHNESS_NRMALPHA, 536870912)
    noeassert('NMATFLAG_PBR_SPEC', NMATFLAG_PBR_SPEC, 32768)
    noeassert('NMATFLAG_PBR_SPEC_IR_RG', NMATFLAG_PBR_SPEC_IR_RG, 524288)
    noeassert('NMATFLAG_PREVIEWLOAD', NMATFLAG_PREVIEWLOAD, 4)
    noeassert('NMATFLAG_SORT01', NMATFLAG_SORT01, 64)
    noeassert('NMATFLAG_SPEC_UV1', NMATFLAG_SPEC_UV1, 67108864)
    noeassert('NMATFLAG_SPRITE_FACINGXY', NMATFLAG_SPRITE_FACINGXY, 16777216)
    noeassert('NMATFLAG_TWOSIDED', NMATFLAG_TWOSIDED, 2)
    noeassert('NMATFLAG_USELMUVS', NMATFLAG_USELMUVS, 8)
    noeassert('NMATFLAG_VCOLORSUBTRACT', NMATFLAG_VCOLORSUBTRACT, 16384)
    noeassert('NMSHAREDFL_BONEPALETTE', NMSHAREDFL_BONEPALETTE, 1024)
    noeassert('NMSHAREDFL_FLATWEIGHTS', NMSHAREDFL_FLATWEIGHTS, 8)
    noeassert('NMSHAREDFL_FLATWEIGHTS_FORCE4', NMSHAREDFL_FLATWEIGHTS_FORCE4, 16)
    noeassert('NMSHAREDFL_REVERSEWINDING', NMSHAREDFL_REVERSEWINDING, 32)
    noeassert('NMSHAREDFL_UNIQUEVERTS', NMSHAREDFL_UNIQUEVERTS, 256)
    noeassert('NMSHAREDFL_WANTGLOBALARRAY', NMSHAREDFL_WANTGLOBALARRAY, 2)
    noeassert('NMSHAREDFL_WANTNEIGHBORS', NMSHAREDFL_WANTNEIGHBORS, 1)
    noeassert('NMSHAREDFL_WANTTANGENTS', NMSHAREDFL_WANTTANGENTS, 4)
    noeassert('NMSHAREDFL_WANTTANGENTS4', NMSHAREDFL_WANTTANGENTS4, 64)
    noeassert('NMSHAREDFL_WANTTANGENTS4R', NMSHAREDFL_WANTTANGENTS4R, 128)
    noeassert('NOE_ENCODEDXT_BC1', NOE_ENCODEDXT_BC1, 0)
    noeassert('NOE_ENCODEDXT_BC3', NOE_ENCODEDXT_BC3, 1)
    noeassert('NOE_ENCODEDXT_BC4', NOE_ENCODEDXT_BC4, 2)
    noeassert('NOEBLEND_DST_ALPHA', NOEBLEND_DST_ALPHA, 7)
    noeassert('NOEBLEND_DST_COLOR', NOEBLEND_DST_COLOR, 9)
    noeassert('NOEBLEND_NONE', NOEBLEND_NONE, 0)
    noeassert('NOEBLEND_ONE', NOEBLEND_ONE, 2)
    noeassert('NOEBLEND_ONE_MINUS_DST_ALPHA', NOEBLEND_ONE_MINUS_DST_ALPHA, 8)
    noeassert('NOEBLEND_ONE_MINUS_DST_COLOR', NOEBLEND_ONE_MINUS_DST_COLOR, 10)
    noeassert('NOEBLEND_ONE_MINUS_SRC_ALPHA', NOEBLEND_ONE_MINUS_SRC_ALPHA, 6)
    noeassert('NOEBLEND_ONE_MINUS_SRC_COLOR', NOEBLEND_ONE_MINUS_SRC_COLOR, 4)
    noeassert('NOEBLEND_SRC_ALPHA', NOEBLEND_SRC_ALPHA, 5)
    noeassert('NOEBLEND_SRC_ALPHA_SATURATE', NOEBLEND_SRC_ALPHA_SATURATE, 11)
    noeassert('NOEBLEND_SRC_COLOR', NOEBLEND_SRC_COLOR, 3)
    noeassert('NOEBLEND_ZERO', NOEBLEND_ZERO, 1)
    noeassert('NOEFSMODE_READBINARY', NOEFSMODE_READBINARY, 0)
    noeassert('NOEFSMODE_READWRITEBINARY', NOEFSMODE_READWRITEBINARY, 2)
    noeassert('NOEFSMODE_WRITEBINARY', NOEFSMODE_WRITEBINARY, 1)
    noeassert('NOEKF_INTERPOLATE_LINEAR', NOEKF_INTERPOLATE_LINEAR, 0)
    noeassert('NOEKF_INTERPOLATE_NEAREST', NOEKF_INTERPOLATE_NEAREST, 1)
    noeassert('NOEKF_ROTATION_QUATERNION_4', NOEKF_ROTATION_QUATERNION_4, 0)
    noeassert('NOEKF_SCALE_SCALAR_1', NOEKF_SCALE_SCALAR_1, 0)
    noeassert('NOEKF_SCALE_SINGLE', NOEKF_SCALE_SINGLE, 1)
    noeassert('NOEKF_SCALE_TRANSPOSED_VECTOR_3', NOEKF_SCALE_TRANSPOSED_VECTOR_3, 3)
    noeassert('NOEKF_SCALE_VECTOR_3', NOEKF_SCALE_VECTOR_3, 2)
    noeassert('NOEKF_TRANSLATION_SINGLE', NOEKF_TRANSLATION_SINGLE, 1)
    noeassert('NOEKF_TRANSLATION_VECTOR_3', NOEKF_TRANSLATION_VECTOR_3, 0)
    noeassert('NOESIS_PLUGIN_VERSION', NOESIS_PLUGIN_VERSION, 3)
    noeassert('NOESIS_PLUGINAPI_VERSION', NOESIS_PLUGINAPI_VERSION, 83)
    noeassert('NOESISTEX_DXT1', NOESISTEX_DXT1, 3)
    noeassert('NOESISTEX_DXT3', NOESISTEX_DXT3, 4)
    noeassert('NOESISTEX_DXT5', NOESISTEX_DXT5, 5)
    noeassert('NOESISTEX_RGB24', NOESISTEX_RGB24, 2)
    noeassert('NOESISTEX_RGBA32', NOESISTEX_RGBA32, 1)
    noeassert('NOESISTEX_UNKNOWN', NOESISTEX_UNKNOWN, 0)
    noeassert('NOESPLINEFLAG_CLOSED', NOESPLINEFLAG_CLOSED, 1)
    noeassert('NOEUSERVAL_BOOL', NOEUSERVAL_BOOL, 4)
    noeassert('NOEUSERVAL_FILEPATH', NOEUSERVAL_FILEPATH, 5)
    noeassert('NOEUSERVAL_FLOAT', NOEUSERVAL_FLOAT, 2)
    noeassert('NOEUSERVAL_FOLDERPATH', NOEUSERVAL_FOLDERPATH, 6)
    noeassert('NOEUSERVAL_INT', NOEUSERVAL_INT, 3)
    noeassert('NOEUSERVAL_NONE', NOEUSERVAL_NONE, 0)
    noeassert('NOEUSERVAL_SAVEFILEPATH', NOEUSERVAL_SAVEFILEPATH, 7)
    noeassert('NOEUSERVAL_STRING', NOEUSERVAL_STRING, 1)
    noeassert('NSEQFLAG_NONLOOPING', NSEQFLAG_NONLOOPING, 1)
    noeassert('NSEQFLAG_REVERSE', NSEQFLAG_REVERSE, 2)
    noeassert('NTEXFLAG_CUBEMAP', NTEXFLAG_CUBEMAP, 256)
    noeassert('NTEXFLAG_FILTER_NEAREST', NTEXFLAG_FILTER_NEAREST, 16)
    noeassert('NTEXFLAG_HDRISLINEAR', NTEXFLAG_HDRISLINEAR, 2048)
    noeassert('NTEXFLAG_ISLINEAR', NTEXFLAG_ISLINEAR, 1024)
    noeassert('NTEXFLAG_ISNORMALMAP', NTEXFLAG_ISNORMALMAP, 1)
    noeassert('NTEXFLAG_PREVIEWLOAD', NTEXFLAG_PREVIEWLOAD, 128)
    noeassert('NTEXFLAG_SEGMENTED', NTEXFLAG_SEGMENTED, 2)
    noeassert('NTEXFLAG_STEREO', NTEXFLAG_STEREO, 4)
    noeassert('NTEXFLAG_STEREO_SWAP', NTEXFLAG_STEREO_SWAP, 8)
    noeassert('NTEXFLAG_WANTSEAMLESS', NTEXFLAG_WANTSEAMLESS, 4096)
    noeassert('NTEXFLAG_WRAP_CLAMP', NTEXFLAG_WRAP_CLAMP, 32)
    noeassert('NTEXFLAG_WRAP_MIRROR_CLAMP', NTEXFLAG_WRAP_MIRROR_CLAMP, 16384)
    noeassert('NTEXFLAG_WRAP_MIRROR_REPEAT', NTEXFLAG_WRAP_MIRROR_REPEAT, 8192)
    noeassert('NTEXFLAG_WRAP_REPEAT', NTEXFLAG_WRAP_REPEAT, 0)
    noeassert('NTOOLFLAG_CONTEXTITEM', NTOOLFLAG_CONTEXTITEM, 1)
    noeassert('NTOOLFLAG_USERBITS', NTOOLFLAG_USERBITS, -268435456)
    noeassert('NUM_NOE_BLENDS', NUM_NOE_BLENDS, 12)
    noeassert('NUM_NOEKF_INTERPOLATION_TYPES', NUM_NOEKF_INTERPOLATION_TYPES, 7)
    noeassert('NUM_NOEKF_ROTATION_TYPES', NUM_NOEKF_ROTATION_TYPES, 4)
    noeassert('NUM_NOEKF_SCALE_TYPES', NUM_NOEKF_SCALE_TYPES, 4)
    noeassert('NUM_NOEKF_TRANSLATION_TYPES', NUM_NOEKF_TRANSLATION_TYPES, 2)
    noeassert('NUM_RPGEO_DATATYPES', NUM_RPGEO_DATATYPES, 9)
    noeassert('NUM_RPGEO_TYPES', NUM_RPGEO_TYPES, 12)
    noeassert('OPTFLAG_WANTARG', OPTFLAG_WANTARG, 1)
    noeassert('PS2_VIFCODE_BASE', PS2_VIFCODE_BASE, 3)
    noeassert('PS2_VIFCODE_DIRECT', PS2_VIFCODE_DIRECT, 80)
    noeassert('PS2_VIFCODE_DIRECTHL', PS2_VIFCODE_DIRECTHL, 81)
    noeassert('PS2_VIFCODE_FLUSH', PS2_VIFCODE_FLUSH, 17)
    noeassert('PS2_VIFCODE_FLUSHA', PS2_VIFCODE_FLUSHA, 19)
    noeassert('PS2_VIFCODE_FLUSHE', PS2_VIFCODE_FLUSHE, 16)
    noeassert('PS2_VIFCODE_ITOP', PS2_VIFCODE_ITOP, 4)
    noeassert('PS2_VIFCODE_MARK', PS2_VIFCODE_MARK, 7)
    noeassert('PS2_VIFCODE_MPG', PS2_VIFCODE_MPG, 74)
    noeassert('PS2_VIFCODE_MSCAL', PS2_VIFCODE_MSCAL, 20)
    noeassert('PS2_VIFCODE_MSCALF', PS2_VIFCODE_MSCALF, 21)
    noeassert('PS2_VIFCODE_MSCNT', PS2_VIFCODE_MSCNT, 23)
    noeassert('PS2_VIFCODE_MSKPATH3', PS2_VIFCODE_MSKPATH3, 6)
    noeassert('PS2_VIFCODE_NOP', PS2_VIFCODE_NOP, 0)
    noeassert('PS2_VIFCODE_OFFSET', PS2_VIFCODE_OFFSET, 2)
    noeassert('PS2_VIFCODE_STCOL', PS2_VIFCODE_STCOL, 49)
    noeassert('PS2_VIFCODE_STCYCL', PS2_VIFCODE_STCYCL, 1)
    noeassert('PS2_VIFCODE_STMASK', PS2_VIFCODE_STMASK, 32)
    noeassert('PS2_VIFCODE_STMOD', PS2_VIFCODE_STMOD, 5)
    noeassert('PS2_VIFCODE_STROW', PS2_VIFCODE_STROW, 48)
    noeassert('PVRTC_DECODE_BICUBIC', PVRTC_DECODE_BICUBIC, 4)
    noeassert('PVRTC_DECODE_LINEARORDER', PVRTC_DECODE_LINEARORDER, 2)
    noeassert('PVRTC_DECODE_PVRTC2', PVRTC_DECODE_PVRTC2, 1)
    noeassert('PVRTC_DECODE_PVRTC2_NO_OR_WITH_0_ALPHA', PVRTC_DECODE_PVRTC2_NO_OR_WITH_0_ALPHA, 16)
    noeassert('PVRTC_DECODE_PVRTC2_ROTATE_BLOCK_PAL', PVRTC_DECODE_PVRTC2_ROTATE_BLOCK_PAL, 8)
    noeassert('RPGEO_NONE', RPGEO_NONE, 0)
    noeassert('RPGEO_POINTS', RPGEO_POINTS, 1)
    noeassert('RPGEO_POLYGON', RPGEO_POLYGON, 5)
    noeassert('RPGEO_QUAD', RPGEO_QUAD, 4)
    noeassert('RPGEO_QUAD_ABC_ACD', RPGEO_QUAD_ABC_ACD, 10)
    noeassert('RPGEO_QUAD_ABC_BCD', RPGEO_QUAD_ABC_BCD, 9)
    noeassert('RPGEO_QUAD_ABC_DCA', RPGEO_QUAD_ABC_DCA, 11)
    noeassert('RPGEO_QUAD_STRIP', RPGEO_QUAD_STRIP, 7)
    noeassert('RPGEO_TRIANGLE', RPGEO_TRIANGLE, 2)
    noeassert('RPGEO_TRIANGLE_FAN', RPGEO_TRIANGLE_FAN, 6)
    noeassert('RPGEO_TRIANGLE_STRIP', RPGEO_TRIANGLE_STRIP, 3)
    noeassert('RPGEO_TRIANGLE_STRIP_FLIPPED', RPGEO_TRIANGLE_STRIP_FLIPPED, 8)
    noeassert('RPGEODATA_BYTE', RPGEODATA_BYTE, 7)
    noeassert('RPGEODATA_DOUBLE', RPGEODATA_DOUBLE, 6)
    noeassert('RPGEODATA_FLOAT', RPGEODATA_FLOAT, 0)
    noeassert('RPGEODATA_HALFFLOAT', RPGEODATA_HALFFLOAT, 5)
    noeassert('RPGEODATA_INT', RPGEODATA_INT, 1)
    noeassert('RPGEODATA_SHORT', RPGEODATA_SHORT, 3)
    noeassert('RPGEODATA_UBYTE', RPGEODATA_UBYTE, 8)
    noeassert('RPGEODATA_UINT', RPGEODATA_UINT, 2)
    noeassert('RPGEODATA_USHORT', RPGEODATA_USHORT, 4)
    noeassert('RPGOPT_BIGENDIAN', RPGOPT_BIGENDIAN, 1)
    noeassert('RPGOPT_DERIVEBONEORIS', RPGOPT_DERIVEBONEORIS, 8)
    noeassert('RPGOPT_FILLINWEIGHTS', RPGOPT_FILLINWEIGHTS, 16)
    noeassert('RPGOPT_MORPH_RELATIVENORMALS', RPGOPT_MORPH_RELATIVENORMALS, 256)
    noeassert('RPGOPT_MORPH_RELATIVEPOSITIONS', RPGOPT_MORPH_RELATIVEPOSITIONS, 128)
    noeassert('RPGOPT_SWAPHANDEDNESS', RPGOPT_SWAPHANDEDNESS, 32)
    noeassert('RPGOPT_TANMATROTATE', RPGOPT_TANMATROTATE, 4)
    noeassert('RPGOPT_TRIWINDBACKWARD', RPGOPT_TRIWINDBACKWARD, 2)
    noeassert('RPGOPT_UNSAFE', RPGOPT_UNSAFE, 64)
    noeassert('RPGVUFLAG_NOREUSE', RPGVUFLAG_NOREUSE, 2)
    noeassert('RPGVUFLAG_PERINSTANCE', RPGVUFLAG_PERINSTANCE, 1)
    noeassert('SHAREDSTRIP_LIST', SHAREDSTRIP_LIST, 0)
    noeassert('SHAREDSTRIP_STRIP', SHAREDSTRIP_STRIP, 1)

    print('Methods')

    m11 = 2.5
    m12 = 3.6
    m13 = 4.7
    m14 = 5.8
    m21 = 2.9
    m22 = 3.1
    m23 = 4.3
    m24 = 5.2
    m31 = 6.5
    m32 = 7.6
    m33 = 8.7
    m34 = 5.3
    m41 = 1.1
    m42 = 9.4
    m43 = 3.2
    m44 = 4.1

    noeAngles = NoeAngles((m11, m12, m13))

    result = anglesAngleVectors(noeAngles)
    expected = NoeMat43((
        NoeVec3((0.9970768690109253, 0.06273075193166733, -0.04361938685178757)),
        NoeVec3((0.05901231989264488, -0.9948951601982117, -0.08186052739620209)),
        NoeVec3((0.04853188991546631, -0.07904715090990067, 0.9956888556480408)),
        NoeVec3((0.0, 0.0, 0.0))
    ))
    noeassert('anglesAngleVectors', result, expected)

    result = anglesNormalize180(noeAngles)
    expected = NoeAngles((2.5, 3.5999999046325684, 4.699999809265137))
    noeassert('anglesNormalize180', result, expected)

    result = anglesNormalize360(noeAngles)
    expected = NoeAngles((2.5, 3.5999999046325684, 4.699999809265137))
    noeassert('anglesNormalize360', result, expected)

    result = anglesToMat43(noeAngles)
    expected = NoeMat43((
        NoeVec3((0.9946707487106323, -0.06629780679941177, 0.0789601057767868)),
        NoeVec3((0.06257937103509903, 0.9968523979187012, 0.04867337644100189)),
        NoeVec3((-0.08193850517272949, -0.043472710996866226, 0.9956888556480408)),
        NoeVec3((0.0, 0.0, 0.0))
    ))
    noeassert('anglesToMat43', result, expected)

    result = anglesToQuat(noeAngles)
    expected = NoeQuat((0.023073436692357063, -0.04028910771012306, -0.032270923256874084, 0.9984001517295837))
    noeassert('anglesToQuat', result, expected)

    result = anglesToVec3(noeAngles)
    expected = NoeVec3((0.9970768690109253, 0.06273075193166733, -0.04361938685178757))
    noeassert('anglesToVec3', result, expected)

    noeMat43 = NoeMat43((
        NoeVec3((m11, m12, m13)),
        NoeVec3((m21, m22, m23)),
        NoeVec3((m31, m32, m33)),
        NoeVec3((m41, m42, m43))
    ))
    other = NoeMat43((
        NoeVec3((m11, m12, m13)),
        NoeVec3((m21, m22, m23)),
        NoeVec3((m31, m32, m33)),
        NoeVec3((m41, m42, m43))
    ))

    result = mat43Add(noeMat43, other)
    expected = NoeMat43((
        NoeVec3((5.0, 7.199999809265137, 9.399999618530273)),
        NoeVec3((5.800000190734863, 6.199999809265137, 8.600000381469727)),
        NoeVec3((13.0, 15.199999809265137, 17.399999618530273)),
        NoeVec3((2.200000047683716, 18.799999237060547, 6.400000095367432))
    ))
    noeassert('mat43Add', result, expected)

    input = NoeMat43((
        NoeVec3((1, 0, 0)),
        NoeVec3((0, 1, 0)),
        NoeVec3((0, 0, 1)),
        NoeVec3((0, 0, 0))
    ))

    expected = NoeMat43((
        NoeVec3((1.0, 0.0, 0.0)),
        NoeVec3((0.0, 1.0, 0.0)),
        NoeVec3((0.0, 0.0, 1.0)),
        NoeVec3((0.0, 0.0, 0.0))
    ))
    noeassert('mat43Inverse 1', input.inverse(), expected)


    input = NoeMat43((
        NoeVec3((0.0, 0.0, 1.0)),
        NoeVec3((0.0, 1.0, 0.0)),
        NoeVec3((-1.0, 0.0, 0.0)),
        NoeVec3((0.0, 32.29199981689453, -3.2665998935699463))
    ))

    expected = NoeMat43((
        NoeVec3((0.0, 0.0, -1.0)),
        NoeVec3((0.0, 1.0, 0.0)),
        NoeVec3((1.0, 0.0, 0.0)),
        NoeVec3((-3.2665998935699463, -32.29199981689453, 0.0))
    ))
    noeassert('mat43Inverse 2', input.inverse(), expected)

    input = NoeMat43((
        NoeVec3((0.0, 0.0, 2.0)),
        NoeVec3((0.0, 2.0, 0.0)),
        NoeVec3((-2.0, 0.0, 0.0)),
        NoeVec3((0.0, 32.29199981689453, -3.2665998935699463))
    ))

    expected = NoeMat43((
        NoeVec3((0.0, 0.0, -0.5)),
        NoeVec3((0.0, 0.5, 0.0)),
        NoeVec3((0.5, 0.0, 0.0)),
        NoeVec3((-1.6332999467849731, -16.145999908447266, 0.0))
    ))
    noeassert('mat43Inverse 3', input.inverse(), expected)

    input = NoeMat43((
        NoeVec3((2.0, 0.0, 2.0)),
        NoeVec3((0.0, 2.0, 0.0)),
        NoeVec3((-2.0, 0.0, 0.0)),
        NoeVec3((0.0, 32.29199981689453, -3.2665998935699463))
    ))

    expected = NoeMat43((
        NoeVec3((0.2499999850988388, 0.0, -0.2499999850988388)),
        NoeVec3((0.0, 0.5, 0.0)),
        NoeVec3((0.5, 0.0, 0.0)),
        NoeVec3((-0.8166499137878418, -16.145999908447266, 0.0))
    ))
    noeassert('mat43Inverse 4', input.inverse(), expected)

    input = NoeMat43((
        NoeVec3((2.5, 3.6, 4.7)),
        NoeVec3((2.9, 3.1, 4.3)),
        NoeVec3((6.5, 7.6, 8.7)),
        NoeVec3((1.1, 9.4, 3.2))
    ))

    expected = NoeMat43((
        NoeVec3((0.04392901062965393, 0.05095765367150307, 0.1142154261469841)),
        NoeVec3((0.044815145432949066, 0.038590818643569946, 0.09460975229740143)),
        NoeVec3((0.04042314738035202, 0.036982882767915726, 0.07482582330703735)),
        NoeVec3((-0.8928132057189941, -0.714801549911499, -0.6315471529960632))
    ))
    noeassert('mat43Inverse 5', input.inverse(), expected)

    input = NoeMat43((
        NoeVec3((0.1, 0.2, 0.3)),
        NoeVec3((0.4, 0.5, 0.6)),
        NoeVec3((0.7, 0.8, 0.9)),
        NoeVec3((0.0, 0.5, 0.2))
    ))

    expected = NoeMat43((
        NoeVec3((0.1515151709318161, 0.6060606837272644, 1.0606061220169067)),
        NoeVec3((0.2150537520647049, 0.5376343727111816, 0.8602150082588196)),
        NoeVec3((0.2380952537059784, 0.4761905074119568, 0.7142857313156128)),
        NoeVec3((-0.5151515603065491, -0.44086018204689026, -0.380952388048172))
    ))
    noeassert('mat43Inverse 6', input.inverse(), expected)

    result = mat43IsSkewed(noeMat43)
    expected = 1
    noeassert('mat43IsSkewed', result, expected)

    result = mat43Mul(noeMat43, other)
    expected = NoeMat43((
        NoeVec3((47.23999786376953, 55.87999725341797, 68.1199951171875)),
        NoeVec3((44.19000244140625, 52.72999954223633, 64.37000274658203)),
        NoeVec3((94.83999633789062, 113.07999420166016, 138.9199981689453)),
        NoeVec3((52.72999572753906, 55.48999786376953, 109.62999725341797))
    ))
    noeassert('mat43Mul', result, expected)

    result = mat43Orthogonalize(noeMat43)
    expected = NoeMat43((
        NoeVec3((0.38901376724243164, 0.5601798295974731, 0.7313458919525146)),
        NoeVec3((0.8933345079421997, -0.42327600717544556, -0.1509665995836258)),
        NoeVec3((0.8258339166641235, 0.13975638151168823, -0.546320915222168)),
        NoeVec3((1.100000023841858, 9.399999618530273, 3.200000047683716))
    ))
    noeassert('mat43Orthogonalize', result, expected)

    result = mat43Sub(noeMat43, other)
    expected = NoeMat43((
        NoeVec3((0.0, 0.0, 0.0)),
        NoeVec3((0.0, 0.0, 0.0)),
        NoeVec3((0.0, 0.0, 0.0)),
        NoeVec3((0.0, 0.0, 0.0))
    ))
    noeassert('mat43Sub', result, expected)

    result = mat43ToAngles(noeMat43)
    expected = NoeAngles((0.0, 310.73211669921875, 270.0))
    noeassert('mat43ToAngles', result, expected)

    result = mat43ToBytes(noeMat43)
    expected = bytearray(b'\x00\x00 @fff@ff\x96@\x9a\x999@ffF@\x9a\x99\x89@\x00\x00\xd0@33\xf3@33\x0bA\xcd\xcc\x8c?ff\x16A\xcd\xccL@')
    noeassert('mat43ToBytes', result, expected)

    result = mat43ToMat44(noeMat43)
    expected = NoeMat44((
        NoeVec4((2.5, 2.9000000953674316, 6.5, 0.0)),
        NoeVec4((3.5999999046325684, 3.0999999046325684, 7.599999904632568, 0.0)),
        NoeVec4((4.699999809265137, 4.300000190734863, 8.699999809265137, 0.0)),
        NoeVec4((1.100000023841858, 9.399999618530273, 3.200000047683716, 1.0))
    ))
    noeassert('mat43ToMat44', result, expected)

    result = mat43ToQuat(noeMat43)
    expected = NoeQuat((0.04322695732116699, -0.07532716542482376, 0.025080988183617592, 0.7997509241104126))
    noeassert('mat43ToQuat', result, expected)

    result = mat43Transpose(noeMat43)
    expected = NoeMat43((
        NoeVec3((2.5, 2.9000000953674316, 6.5)),
        NoeVec3((3.5999999046325684, 3.0999999046325684, 7.599999904632568)),
        NoeVec3((4.699999809265137, 4.300000190734863, 8.699999809265137)),
        NoeVec3((1.100000023841858, 9.399999618530273, 3.200000047683716))
    ))
    noeassert('mat43Transpose', result, expected)

    noeMat44 = NoeMat44((
        NoeVec4(((m11, m12, m13, m14))),
        NoeVec4(((m21, m22, m23, m24))),
        NoeVec4(((m31, m32, m33, m34))),
        NoeVec4(((m41, m42, m43, m44)))
    ))
    other = NoeMat44((
        NoeVec4(((m11, m12, m13, m14))),
        NoeVec4(((m21, m22, m23, m24))),
        NoeVec4(((m31, m32, m33, m34))),
        NoeVec4(((m41, m42, m43, m44)))
    ))

    result = mat44Add(noeMat44, other)
    expected = NoeMat44((
        NoeVec4((5.0, 7.199999809265137, 9.399999618530273, 11.600000381469727)),
        NoeVec4((5.800000190734863, 6.199999809265137, 8.600000381469727, 10.399999618530273)),
        NoeVec4((13.0, 15.199999809265137, 17.399999618530273, 10.600000381469727)),
        NoeVec4((2.200000047683716, 18.799999237060547, 6.400000095367432, 8.199999809265137))
    ))
    noeassert('mat44Add', result, expected)

    result = mat44Inverse(noeMat44)
    expected = NoeMat44((
        NoeVec4((-1.610483169555664, 1.787597894668579, -0.03347308188676834, 0.054317232221364975)),
        NoeVec4((-0.2320033758878708, 0.1409837156534195, 0.0013440571492537856, 0.14765407145023346)),
        NoeVec4((1.5607200860977173, -1.8485857248306274, 0.25772276520729065, -0.19645412266254425)),
        NoeVec4((-0.2541317641735077, 0.6399680376052856, -0.1952504962682724, 0.044135697185993195))
    ))
    noeassert('mat44Inverse', result, expected)

    result = mat44Mul(noeMat44, other)
    expected = NoeMat44((
        NoeVec4((53.619998931884766, 110.39999389648438, 86.68000030517578, 81.90999603271484)),
        NoeVec4((49.90999984741211, 101.60999298095703, 81.01000213623047, 77.05000305175781)),
        NoeVec4((100.66999816894531, 162.89999389648438, 155.8800048828125, 145.05999755859375)),
        NoeVec4((55.31999969482422, 95.95999908447266, 86.55000305175781, 89.02999877929688))
    ))
    noeassert('mat44Mul', result, expected)

    result = mat44Sub(noeMat44, other)
    expected = NoeMat44((
        NoeVec4((0.0, 0.0, 0.0, 0.0)),
        NoeVec4((0.0, 0.0, 0.0, 0.0)),
        NoeVec4((0.0, 0.0, 0.0, 0.0)),
        NoeVec4((0.0, 0.0, 0.0, 0.0))
    ))
    noeassert('mat44Sub', result, expected)

    result = mat44ToBytes(noeMat44)
    expected = bytearray(b'\x00\x00 @fff@ff\x96@\x9a\x99\xb9@\x9a\x999@ffF@\x9a\x99\x89@ff\xa6@\x00\x00\xd0@33\xf3@33\x0bA\x9a\x99\xa9@\xcd\xcc\x8c?ff\x16A\xcd\xccL@33\x83@')
    noeassert('mat44ToBytes', result, expected)

    result = mat44ToMat43(noeMat44)
    expected = NoeMat43((
        NoeVec3((2.5, 2.9000000953674316, 6.5)),
        NoeVec3((3.5999999046325684, 3.0999999046325684, 7.599999904632568)),
        NoeVec3((4.699999809265137, 4.300000190734863, 8.699999809265137)),
        NoeVec3((1.100000023841858, 9.399999618530273, 3.200000047683716))
    ))
    noeassert('mat44ToMat43', result, expected)

    result = mat44Transpose(noeMat44)
    expected = NoeMat44((
        NoeVec4((2.5, 2.9000000953674316, 6.5, 1.100000023841858)),
        NoeVec4((3.5999999046325684, 3.0999999046325684, 7.599999904632568, 9.399999618530273)),
        NoeVec4((4.699999809265137, 4.300000190734863, 8.699999809265137, 3.200000047683716)),
        NoeVec4((5.800000190734863, 5.199999809265137, 5.300000190734863, 4.099999904632568))
    ))
    noeassert('mat44Transpose', result, expected)

    noeQuat3 = NoeQuat3((m11, m12, m13))
    other = NoeQuat3((m21, m22, m23))

    result = quat3ToBytes(noeQuat3)
    expected = bytearray(b'\x00\x00 @fff@ff\x96@')
    noeassert('quat3ToBytes', result, expected)

    result = quat3ToQuat(noeQuat3)
    expected = NoeQuat((2.5, 3.5999999046325684, 4.699999809265137, 6.3482279777526855))
    noeassert('quat3ToQuat', result, expected)

    noeQuat = NoeQuat((m11, m12, m13, m14))
    other = NoeQuat((m21, m22, m23, m24))

    result = quatAdd(noeQuat, other)
    expected = NoeQuat((5.400000095367432, 6.699999809265137, 9.0, 11.0))
    noeassert('quatAdd', result, expected)

    result = quatLen(noeQuat)
    expected = 8.656789779663086
    noeassert('quatLen', result, expected)

    result = quatMul(noeQuat, other)
    expected = NoeQuat((30.73000144958496, 39.57999801635742, 46.689998626708984, -8.460000038146973))
    noeassert('quatMul', result, expected)

    result = quatNormalize(noeQuat)
    expected = NoeQuat((0.28879064321517944, 0.41585853695869446, 0.5429264307022095, 0.6699943542480469))
    noeassert('quatNormalize', result, expected)

    result = quatSub(noeQuat, other)
    expected = NoeQuat((-0.40000009536743164, 0.5, 0.39999961853027344, 0.6000003814697266))
    noeassert('quatSub', result, expected)

    result = quatToAngles(noeQuat)
    expected = NoeAngles((0.0, 232.48338317871094, 270.0))
    noeassert('quatToAngles', result, expected)

    result = quatToBytes(noeQuat)
    expected = bytearray(b'\x00\x00 @fff@ff\x96@\x9a\x99\xb9@')
    noeassert('quatToBytes', result, expected)

    result = quatToQuat3(noeQuat)
    expected = NoeQuat3((2.5, 3.5999999046325684, 4.699999809265137))
    noeassert('quatToQuat3', result, expected)

    result = quatTranspose(noeQuat)
    expected = NoeQuat((0.1489858776330948, 0.3312559127807617, 0.6690264344215393, -0.43000486493110657))
    noeassert('quatTranspose', result, expected)

    noeVec3 = NoeVec3((m11, m12, m13))
    other = NoeVec3((m21, m22, m23))

    result = vec3Add(noeVec3, other)
    expected = NoeVec3((5.400000095367432, 6.699999809265137, 9.0))
    noeassert('vec3Add', result, expected)

    result = vec3Cross(noeVec3, other)
    expected = NoeVec3((0.9100013375282288, 2.8799993991851807, -2.690000295639038))
    noeassert('vec3Cross', result, expected)

    result = vec3Div(noeVec3, other)
    expected = NoeVec3((0.8620689511299133, 1.1612902879714966, 1.0930231809616089))
    noeassert('vec3Div', result, expected)

    result = vec3Len(noeVec3)
    expected = 6.426507472991943
    noeassert('vec3Len', result, expected)

    result = vec3LenSq(noeVec3)
    expected = 41.29999923706055
    noeassert('vec3LenSq', result, expected)

    result = vec3Mul(noeVec3, other)
    expected = NoeVec3((7.25, 11.159998893737793, 20.21000099182129))
    noeassert('vec3Mul', result, expected)

    result = vec3Norm(noeVec3)
    expected = NoeVec3((0.38901376724243164, 0.5601798295974731, 0.7313458919525146))
    noeassert('vec3Norm', result, expected)

    result = vec3Sub(noeVec3, other)
    expected = NoeVec3((-0.40000009536743164, 0.5, 0.39999961853027344))
    noeassert('vec3Sub', result, expected)

    result = vec3ToAngles(noeVec3)
    expected = NoeAngles((-46.99934387207031, 55.22216796875, 0.0))
    noeassert('vec3ToAngles', result, expected)

    result = vec3ToBytes(noeVec3)
    expected = bytearray(b'\x00\x00 @fff@ff\x96@')
    noeassert('vec3ToBytes', result, expected)

    result = vec3ToMat43(noeVec3)
    expected = NoeMat43((
        NoeVec3((2.5, 3.5999999046325684, 4.699999809265137)),
        NoeVec3((-0.821370005607605, 0.570395827293396, 0.0)),
        NoeVec3((-2.6808602809906006, -3.860438823699951, 4.3829216957092285)),
        NoeVec3((0.0, 0.0, 0.0))
    ))
    noeassert('vec3ToMat43', result, expected)

    result = vec3ToVec4(noeVec3)
    expected = NoeVec4((2.5, 3.5999999046325684, 4.699999809265137, 0.0))
    noeassert('vec3ToVec4', result, expected)

    noeVec4 = NoeVec4((m11, m12, m13, m14))
    other = NoeVec4((m21, m22, m23, m24))

    result = vec4Add(noeVec4, other)
    expected = NoeVec4((5.400000095367432, 6.699999809265137, 9.0, 11.0))
    noeassert('vec4Add', result, expected)

    result = vec4Div(noeVec4, other)
    expected = NoeVec4((0.8620689511299133, 1.1612902879714966, 1.0930231809616089, 1.34883713722229))
    noeassert('vec4Div', result, expected)

    result = vec4Dot(noeVec4, other)
    expected = 68.77999877929688
    noeassert('vec4Dot', result, expected)

    result = vec4Len(noeVec4)
    expected = 8.656789779663086
    noeassert('vec4Len', result, expected)

    result = vec4LenSq(noeVec4)
    expected = 74.94000244140625
    noeassert('vec4LenSq', result, expected)

    result = vec4Mul(noeVec4, other)
    expected = NoeVec4((7.25, 11.159998893737793, 20.21000099182129, 30.15999984741211))
    noeassert('vec4Mul', result, expected)

    result = vec4Norm(noeVec4)
    expected = NoeVec4((0.28879064321517944, 0.41585853695869446, 0.5429264307022095, 0.6699943542480469))
    noeassert('vec4Norm', result, expected)

    result = vec4Sub(noeVec4, other)
    expected = NoeVec4((-0.40000009536743164, 0.5, 0.39999961853027344, 0.6000003814697266))
    noeassert('vec4Sub', result, expected)

    result = vec4ToBytes(noeVec4)
    expected = bytearray(b'\x00\x00 @fff@ff\x96@\x9a\x99\xb9@')
    noeassert('vec4ToBytes', result, expected)

    result = vec4ToVec3(noeVec4)
    expected = NoeVec3((2.5, 3.5999999046325684, 4.699999809265137))
    noeassert('vec4ToVec3', result, expected)

    verificationCases()
    cornerCases()

    return 1


def noeprobe(name, fn):
    # Corner cases where the native result is unknown (and where this pure-Python
    # port may raise instead of returning inf/nan). Just dump what real Noesis
    # produces so the value can be captured and asserted / matched afterwards.
    try:
        print('PROBE ' + name + ' = ' + repr(fn()))
    except Exception as e:
        print('PROBE ' + name + ' EXCEPTION ' + repr(e))


# =============================================================================
# Verification against real Noesis
# -----------------------------------------------------------------------------
# The 'expected' values below were produced by this open-source reimplementation
# using well-conditioned inputs (proper rotation matrices, a unit quaternion,
# general vectors) where the algorithms are expected to be exact.
#
# HOW TO USE: run this .test file in REAL Noesis. For every case:
#   * "OK <name>"  -> the reimplementation already matches real Noesis. Good.
#   * "ERR <name>" -> a mismatch. The "got:" line printed by real Noesis IS the
#                     ground-truth value; send that line back and the
#                     reimplementation will be corrected to match it.
#
# These cases specifically exercise the functions that the fixed test data above
# could not pin down (degenerate inputs / a suspicious vec4Div value):
#   mat43ToAngles, mat43ToQuat, quatToAngles, quatTranspose, quatToMat43,
#   mat43IsSkewed (both branches), vec4Div, plus the forward angle/vector ops.
# =============================================================================
def verificationCases():
    print('Verification (run in real Noesis; ERR "got:" lines are ground truth)')

    A = NoeAngles((30.0, 45.0, 60.0))
    Qn = quatNormalize(NoeQuat((0.1, 0.2, 0.3, 0.9)))
    M = anglesToMat43(A)
    V = NoeVec3((1.0, 2.0, 3.0))
    skewM = NoeMat43((NoeVec3((1.0, 0.5, 0.0)), NoeVec3((0.0, 1.0, 0.0)), NoeVec3((0.0, 0.0, 1.0)), NoeVec3((0.0, 0.0, 0.0))))
    D1 = NoeVec4((6.0, 8.0, 9.0, 10.0))
    D2 = NoeVec4((2.0, 4.0, 3.0, 5.0))
    D3 = NoeVec3((6.0, 8.0, 9.0))
    D4 = NoeVec3((2.0, 4.0, 3.0))

    result = anglesToMat43(A)
    expected = NoeMat43((
        NoeVec3((0.3535533845424652, -0.918558657169342, 0.1767766922712326)),
        NoeVec3((0.3535533845424652, 0.3061862289905548, 0.8838834762573242)),
        NoeVec3((-0.8660253882408142, -0.25, 0.4330126941204071)),
        NoeVec3((0.0, 0.0, 0.0))
    ))
    noeassert('anglesToMat43(rot)', result, expected)

    result = anglesToQuat(A)
    expected = NoeQuat((0.3919038474559784, -0.36042341589927673, -0.43967974185943604, 0.7233173847198486))
    noeassert('anglesToQuat(rot)', result, expected)

    result = anglesToVec3(A)
    expected = NoeVec3((0.6123723983764648, 0.6123723983764648, -0.5))
    noeassert('anglesToVec3(rot)', result, expected)

    result = anglesAngleVectors(A)
    expected = NoeMat43((
        NoeVec3((0.6123723983764648, 0.6123723983764648, -0.5)),
        NoeVec3((0.04736712574958801, -0.65973961353302, -0.75)),
        NoeVec3((0.7891491651535034, -0.4355957806110382, 0.4330126643180847)),
        NoeVec3((0.0, 0.0, 0.0))
    ))
    noeassert('anglesAngleVectors(rot)', result, expected)

    result = mat43ToAngles(M)
    expected = NoeAngles((30.0, 45.0, 60.000003814697266))
    noeassert('mat43ToAngles(rot)', result, expected)

    result = mat43ToQuat(M)
    # same rotation as anglesToQuat(A) above (mat43ToQuat is the inverse of quatToMat43)
    expected = NoeQuat((0.3919038474559784, -0.36042341589927673, -0.43967974185943604, 0.7233173847198486))
    noeassert('mat43ToQuat(rot)', result, expected)

    result = mat43Inverse(M)
    expected = NoeMat43((
        NoeVec3((0.3535534143447876, 0.3535534143447876, -0.8660255074501038)),
        NoeVec3((-0.918558657169342, 0.3061862289905548, -0.25)),
        NoeVec3((0.1767766922712326, 0.8838834762573242, 0.4330126941204071)),
        NoeVec3((0.0, 0.0, 0.0))
    ))
    noeassert('mat43Inverse(rot)', result, expected)

    result = mat43Orthogonalize(M)
    expected = NoeMat43((
        NoeVec3((0.3535533845424652, -0.918558657169342, 0.1767766922712326)),
        NoeVec3((0.3535533845424652, 0.3061861991882324, 0.8838834762573242)),
        NoeVec3((-0.8660255074501038, -0.25, 0.4330127537250519)),
        NoeVec3((0.0, 0.0, 0.0))
    ))
    noeassert('mat43Orthogonalize(rot)', result, expected)

    result = mat43IsSkewed(M)
    expected = 0
    noeassert('mat43IsSkewed(rot)', result, expected)

    result = mat43IsSkewed(skewM)
    expected = 1
    noeassert('mat43IsSkewed(skew)', result, expected)

    result = quatToAngles(Qn)
    expected = NoeAngles((4.037710189819336, 324.0715026855469, 333.76171875))
    noeassert('quatToAngles(unit)', result, expected)

    result = quatToMat43(Qn, 0)
    expected = NoeMat43((
        NoeVec3((0.7263157963752747, 0.6105262637138367, -0.31578946113586426)),
        NoeVec3((-0.5263157486915588, 0.7894737124443054, 0.31578946113586426)),
        NoeVec3((0.442105233669281, -0.06315789371728897, 0.8947368264198303)),
        NoeVec3((0.0, 0.0, 0.0))
    ))
    noeassert('quatToMat43(unit)', result, expected)

    result = quatTranspose(Qn)
    expected = NoeQuat((-0.10259783267974854, -0.20519566535949707, -0.3077934980392456, 0.9233804941177368))
    noeassert('quatTranspose(unit)', result, expected)

    result = quatNormalize(NoeQuat((0.1, 0.2, 0.3, 0.9)))
    expected = NoeQuat((0.10259783267974854, 0.20519566535949707, 0.3077934980392456, 0.9233804941177368))
    noeassert('quatNormalize(unit)', result, expected)

    result = vec3ToAngles(V)
    expected = NoeAngles((-53.30077362060547, 63.4349479675293, 0.0))
    noeassert('vec3ToAngles(gen)', result, expected)

    result = vec3ToMat43(V)
    expected = NoeMat43((
        NoeVec3((1.0, 2.0, 3.0)),
        NoeVec3((-0.8944271802902222, 0.4472135901451111, 0.0)),
        NoeVec3((-1.3416407108306885, -2.683281421661377, 2.2360680103302)),
        NoeVec3((0.0, 0.0, 0.0))
    ))
    noeassert('vec3ToMat43(gen)', result, expected)

    result = vec4Div(D1, D2)
    expected = NoeVec4((3.0, 2.0, 3.0, 10.0 / 3.0))  # Noesis divides w by the divisor's z
    noeassert('vec4Div(clean)', result, expected)

    result = vec3Div(D3, D4)
    expected = NoeVec3((3.0, 2.0, 3.0))
    noeassert('vec3Div(clean)', result, expected)


# =============================================================================
# Corner cases (run in real Noesis, then report the PROBE lines back)
# -----------------------------------------------------------------------------
# These exercise the edges where a reimplementation is most likely to diverge:
#   * gimbal lock (pitch = +/-90) and angle wrapping (>360, negative)
#   * quaternion branch coverage: identity + 180-degree rotations about X/Y/Z
#     drive mat43ToQuat through each of its trace<=0 cases
#   * degenerate inputs -- normalize / divide / invert with a zero magnitude.
#     This port now mirrors C by returning inf/nan (see cDiv in noesis), instead
#     of raising. The PROBE output from real Noesis confirms whether Noesis does
#     the same or guards these; the values can then be asserted.
# =============================================================================
def cornerCases():
    print('Corner cases (send the PROBE lines from real Noesis back)')

    ident = NoeMat43((NoeVec3((1.0, 0.0, 0.0)), NoeVec3((0.0, 1.0, 0.0)), NoeVec3((0.0, 0.0, 1.0)), NoeVec3((0.0, 0.0, 0.0))))
    rot180x = NoeMat43((NoeVec3((1.0, 0.0, 0.0)), NoeVec3((0.0, -1.0, 0.0)), NoeVec3((0.0, 0.0, -1.0)), NoeVec3((0.0, 0.0, 0.0))))
    rot180y = NoeMat43((NoeVec3((-1.0, 0.0, 0.0)), NoeVec3((0.0, 1.0, 0.0)), NoeVec3((0.0, 0.0, -1.0)), NoeVec3((0.0, 0.0, 0.0))))
    rot180z = NoeMat43((NoeVec3((-1.0, 0.0, 0.0)), NoeVec3((0.0, -1.0, 0.0)), NoeVec3((0.0, 0.0, 1.0)), NoeVec3((0.0, 0.0, 0.0))))
    zerocol = NoeMat43((NoeVec3((0.0, 0.0, 0.0)), NoeVec3((0.0, 1.0, 0.0)), NoeVec3((0.0, 0.0, 1.0)), NoeVec3((0.0, 0.0, 0.0))))
    singular = NoeMat44((NoeVec4((1.0, 2.0, 3.0, 4.0)), NoeVec4((1.0, 2.0, 3.0, 4.0)), NoeVec4((5.0, 6.0, 7.0, 8.0)), NoeVec4((9.0, 8.0, 7.0, 6.0))))

    # angle conversions: gimbal lock and wrapping
    noeprobe('anglesToMat43 gimbal+90', lambda: anglesToMat43(NoeAngles((90.0, 0.0, 0.0))))
    noeprobe('anglesToMat43 zero', lambda: anglesToMat43(NoeAngles((0.0, 0.0, 0.0))))
    noeprobe('anglesToMat43 wrap360', lambda: anglesToMat43(NoeAngles((360.0, 0.0, 0.0))))
    noeprobe('anglesToQuat gimbal+90', lambda: anglesToQuat(NoeAngles((90.0, 0.0, 0.0))))
    noeprobe('anglesToQuat 180', lambda: anglesToQuat(NoeAngles((180.0, 0.0, 0.0))))
    noeprobe('anglesToVec3 gimbal+90', lambda: anglesToVec3(NoeAngles((90.0, 0.0, 0.0))))
    noeprobe('anglesNormalize180 wrap', lambda: anglesNormalize180(NoeAngles((270.0, -90.0, 540.0))))
    noeprobe('anglesNormalize180 bound', lambda: anglesNormalize180(NoeAngles((180.0, -180.0, 0.0))))
    noeprobe('anglesNormalize360 wrap', lambda: anglesNormalize360(NoeAngles((-45.0, 720.0, 400.0))))

    # matrix/quat extraction: gimbal + branch coverage
    noeprobe('mat43ToAngles ident', lambda: mat43ToAngles(ident))
    noeprobe('mat43ToAngles gimbal', lambda: mat43ToAngles(anglesToMat43(NoeAngles((90.0, 0.0, 0.0)))))
    noeprobe('mat43ToQuat ident', lambda: mat43ToQuat(ident))
    noeprobe('mat43ToQuat 180x', lambda: mat43ToQuat(rot180x))
    noeprobe('mat43ToQuat 180y', lambda: mat43ToQuat(rot180y))
    noeprobe('mat43ToQuat 180z', lambda: mat43ToQuat(rot180z))
    noeprobe('quatToAngles ident', lambda: quatToAngles(NoeQuat((0.0, 0.0, 0.0, 1.0))))
    noeprobe('quatTranspose ident', lambda: quatTranspose(NoeQuat((0.0, 0.0, 0.0, 1.0))))

    # quat3 reconstruction: at, below and above the unit sphere
    noeprobe('quat3ToQuat zero', lambda: quat3ToQuat(NoeQuat3((0.0, 0.0, 0.0))))
    noeprobe('quat3ToQuat sub-unit', lambda: quat3ToQuat(NoeQuat3((0.5, 0.5, 0.5))))
    noeprobe('quat3ToQuat over-unit', lambda: quat3ToQuat(NoeQuat3((1.0, 1.0, 1.0))))

    # degenerate: zero-magnitude normalize / divide / invert (native gives inf/nan)
    noeprobe('quatNormalize zero', lambda: quatNormalize(NoeQuat((0.0, 0.0, 0.0, 0.0))))
    noeprobe('vec3Norm zero', lambda: vec3Norm(NoeVec3((0.0, 0.0, 0.0))))
    noeprobe('vec3ToAngles up', lambda: vec3ToAngles(NoeVec3((0.0, 0.0, 1.0))))
    noeprobe('vec3ToAngles down', lambda: vec3ToAngles(NoeVec3((0.0, 0.0, -1.0))))
    noeprobe('vec3ToAngles zero', lambda: vec3ToAngles(NoeVec3((0.0, 0.0, 0.0))))
    noeprobe('vec3ToMat43 zaxis', lambda: vec3ToMat43(NoeVec3((0.0, 0.0, 1.0))))
    noeprobe('vec3Div byzero', lambda: vec3Div(NoeVec3((6.0, 8.0, 9.0)), NoeVec3((2.0, 0.0, 3.0))))
    noeprobe('vec4Div byzero', lambda: vec4Div(NoeVec4((6.0, 8.0, 9.0, 10.0)), NoeVec4((1.0, 0.0, 1.0, 1.0))))
    noeprobe('mat43Inverse ident', lambda: mat43Inverse(ident))
    noeprobe('mat43Inverse zerocol', lambda: mat43Inverse(zerocol))
    noeprobe('mat44Inverse singular', lambda: mat44Inverse(singular))
    noeprobe('mat43IsSkewed ident', lambda: mat43IsSkewed(ident))
