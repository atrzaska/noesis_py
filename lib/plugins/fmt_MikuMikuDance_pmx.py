# https://gist.github.com/felixjones/f8a06bd48f9da9a4539f
# https://gist.github.com/felixjones/8ad4a1e50bbced75b46b
# TODO: implement pmx 2.1 softBodies
"""MikuMikuDance PMX models: reading (with a VMD motion: -pmxvmd) and writing (PMX 2.0).

Morphs. Noesis has no named morphs: a NoeMesh's morphList holds NoeMorphFrames (positions,
normals), which Noesis plays as vertex animation frames. This plugin keeps the names next to
them in a list of its own on each mesh, `mesh.pmxMorphNames` (name of morph frame i at index i).
- Reading, with -pmxmorphs: the vertex morphs become morph frames of every mesh (positions =
  base + offset, normals = base normals), named in `pmxMorphNames`; group morphs that reach
  vertex morphs are expanded into vertex morphs (the weighted sum of their offsets); bone, UV
  and material morphs are skipped. Without -pmxmorphs morphs are not loaded (the preview would
  play them one after the other as an animation).
- Writing: morph frame i of all meshes is PMX vertex morph i (the non-zero offsets from the
  base positions), named from `pmxMorphNames` (the first mesh that has a name for it), else
  "morph<i>". Names are mapped to MMD's standard morphs (あ い う え お まばたき ウィンク
  ウィンク右, see MMD_MORPH_NAMES: VRChat visemes, VRM and VRoid names, case-insensitive) so
  lip-sync and blink motions drive them; -pmxnomorphmap keeps the names. The English name is
  the source name. Panels: eyebrow 1, eye 2, mouth 3 by MMD's names or words in the name, else
  other (4). The morphs are listed in the 表情 display frame.
  `pmxMorphNames` is plugin data: real Noesis hands writers a model rebuilt from its own, so
  converting with Noesis itself gives "morph<i>" names; openoesis and noesis_py hand writers the
  loaded meshes, which keep them.
"""

from inc_noesis import *
import struct
import noesis
import rapi
from inc_mmd import MmdBone, loadVmdAnim, vmdPath, writeVmd, vmdSafeNames
import os
import shutil

try:
    # openoesis' extension API: the export's loss report (absent in real Noesis: a log line)
    from openoesis import plugin as _oo
except ImportError:
    _oo = None

ENCODINGS = {
    0: 'UTF16',
    1: 'UTF8'
}

WEIGHT_TYPES = {
    0: 'BDEF1',
    1: 'BDEF2',
    2: 'BDEF4',
    4: 'SDEF'
}

INDEX_TYPES = {
    'vertex': { 1: 'B', 2: 'H', 4: 'I' },
    'bone': { 1: 'b', 2: 'h', 4: 'i' },
    'texture': { 1: 'b', 2: 'h', 4: 'i' },
    'material': { 1: 'b', 2: 'h', 4: 'i' },
    'morph': { 1: 'b', 2: 'h', 4: 'i' },
    'rigidbody': { 1: 'b', 2: 'h', 4: 'i' },
}

INDICES_TYPES = {
    1: noesis.RPGEODATA_UBYTE,
    2: noesis.RPGEODATA_USHORT,
    4: noesis.RPGEODATA_INT,
}

BONEFLAG_TAILPOS_IS_BONE = 0x0001
BONEFLAG_CAN_ROTATE = 0x0002
BONEFLAG_CAN_TRANSLATE = 0x0004
BONEFLAG_IS_VISIBLE = 0x0008
BONEFLAG_CAN_MANIPULATE = 0x0010
BONEFLAG_IS_IK = 0x0020
BONEFLAG_IS_UNK1 = 0x0040
BONEFLAG_IS_UNK2 = 0x0080
BONEFLAG_IS_EXTERNAL_ROTATION = 0x0100
BONEFLAG_IS_EXTERNAL_TRANSLATION = 0x0200
BONEFLAG_HAS_FIXED_AXIS = 0x0400
BONEFLAG_HAS_LOCAL_COORDINATE = 0x0800
BONEFLAG_IS_AFTER_PHYSICS_DEFORM = 0x1000
BONEFLAG_IS_EXTERNAL_PARENT_DEFORM = 0x2000

def registerNoesisTypes():
    handle = noesis.register('Miku Miku Dance PMX', '.pmx')
    noesis.setHandlerTypeCheck(handle, checkType)
    noesis.setHandlerLoadModel(handle, loadModel)
    noesis.addOption(handle, "-pmxvmd", "VMD motion to load with the PMX model (without it, a prompt asks for one).", noesis.OPTFLAG_WANTARG)
    noesis.addOption(handle, "-pmxmorphs", "Load the PMX vertex morphs (and group morphs of them) as morph frames.", 0)
    noesis.setHandlerWriteModel(handle, writeModel)
    noesis.addOption(handle, "-pmxnosphere", "PMX export: no sphere maps from environment cube maps.", 0)
    noesis.addOption(handle, "-pmxnomorphmap", "PMX export: keep the morph names (no mapping to MMD's あいうえお/まばたき/ウィンク).", 0)
    # VMD motions are only written here (the PMX/PMD loaders read them with -pmxvmd or a prompt)
    vmd = noesis.register('MikuMikuDance Motion', '.vmd')
    noesis.setHandlerWriteAnim(vmd, writeAnim)
    return 1

def checkType(data):
    bs = NoeBitStream(data)
    signature = bs.readUInt()

    if len(data) < 4:
        return 0
    if signature != 542657872:
        return 0
    return 1

def loadModel(data, mdlList):
    loader = PmxLoader(data, mdlList)
    loader.load()
    return 1

def readFixedString(bs, length):
    return bs.readBytes(length).decode('ASCII').rstrip('\0')

def hasFlag(flags, flag):
    return (flags & flag) != 0

class PmxLoader:
    def __init__(self, data, mdlList):
        self.data = data
        self.bs = NoeBitStream(self.data)
        self.mdlList = mdlList
        self.texList = []
        self.matList = []
        self.boneList = []
        self.animList = []
        # per bone, for VMD motions: name, parent, position, flags, layer, append, IK
        self.mmdBones = []
        self.morphNames = []
        self.baseName = rapi.getExtensionlessName(rapi.getLocalFileName(rapi.getLastCheckedName()))

    def load(self):
        ctx = rapi.rpgCreateContext()
        # MMD is left-handed (models face -Z): negate Z so the model faces +Z
        rapi.rpgSetTransform(NoeMat43((NoeVec3((1.0, 0.0, 0.0)), NoeVec3((0.0, 1.0, 0.0)), NoeVec3((0.0, 0.0, -1.0)), NoeVec3((0.0, 0.0, 0.0)))))
        # the mirror turns MMD's clockwise front faces counter-clockwise the wrong way round:
        # wind them backward so front faces stay front faces (face culling)
        rapi.rpgSetOption(noesis.RPGOPT_TRIWINDBACKWARD, 1)

        self.loadModel()
        self.loadMotion()

        mdl = rapi.rpgConstructModel()
        mdl.setModelMaterials(NoeModelMaterials(self.texList, self.matList))
        mdl.setBones(self.boneList)
        mdl.setAnims(self.animList)
        if self.morphNames:
            for mesh in mdl.meshes:
                mesh.pmxMorphNames = list(self.morphNames)
        self.mdlList.append(mdl)

    def loadMotion(self):
        if not self.mmdBones:
            return
        path = vmdPath(("-pmxvmd",), self.baseName)
        if path:
            anim = loadVmdAnim(self.mmdBones, path, self.boneList, "pmx")
            if anim is not None:
                self.animList.append(anim)

    def readText(self):
        size = self.bs.readInt()
        data = self.bs.readBytes(size)
        return data.decode(self.encoding)

    def readIndex(self, type, size):
        fmt = INDEX_TYPES[type][size]
        data = self.bs.readBytes(size)
        return struct.unpack(fmt, data)[0]

    def readTextureIndex(self):
        return self.readIndex('texture', self.textureIndexSize)

    def readBoneIndex(self):
        return self.readIndex('bone', self.boneIndexSize)

    def readMorphIndex(self):
        return self.readIndex('morph', self.morphIndexSize)

    def readVertexIndex(self):
        return self.readIndex('vertex', self.vertexIndexSize)

    def readMaterialIndex(self):
        return self.readIndex('material', self.materialIndexSize)

    def readRigidbodyIndex(self):
        return self.readIndex('rigidbody', self.rigidBodyIndexSize)

    def readVec2(self):
        return self.bs.read('2f')

    def readVec3(self):
        return self.bs.read('3f')

    def readVec4(self):
        return self.bs.read('4f')

    def readQuaternion(self):
        return self.bs.read('4f')

    def readRgb(self):
        return self.bs.read('3f')

    def readRgba(self):
        return self.bs.read('4f')

    def morphOffsets(self, morphs, i, seen=()):
        """The vertex offsets of morph i ({vertex: [dx, dy, dz]}): a vertex morph's own, a group
        morph's the weighted sum of its members' (other morph types: none)."""
        name, morphType, items = morphs[i]
        out = {}
        if morphType == 1:
            for v, d in items:
                o = out.setdefault(v, [0.0, 0.0, 0.0])
                o[0] += d[0]; o[1] += d[1]; o[2] += d[2]
        elif morphType == 0:
            for m, w in items:
                if not 0 <= m < len(morphs) or m in seen or m == i:
                    continue
                for v, d in self.morphOffsets(morphs, m, seen + (i,)).items():
                    o = out.setdefault(v, [0.0, 0.0, 0.0])
                    o[0] += d[0] * w; o[1] += d[1] * w; o[2] += d[2] * w
        return out

    def loadMorphs(self, morphs, vertices, normals, vertexCount):
        """-pmxmorphs: the vertex morphs, and the group morphs reaching vertex morphs, as one
        morph frame set over the whole vertex list (base + offset; base normals); their names
        in self.morphNames."""
        skipped = 0
        for i, (name, morphType, items) in enumerate(morphs):
            offsets = self.morphOffsets(morphs, i) if morphType in (0, 1) else None
            if morphType != 1 and not offsets:
                skipped += 1
                continue
            frame = bytearray(vertices)
            for v, d in offsets.items():
                if 0 <= v < vertexCount:
                    x, y, z = struct.unpack_from('<3f', frame, v * 12)
                    struct.pack_into('<3f', frame, v * 12, x + d[0], y + d[1], z + d[2])
            rapi.rpgFeedMorphTargetPositions(bytes(frame), noesis.RPGEODATA_FLOAT, 12)
            rapi.rpgFeedMorphTargetNormals(normals, noesis.RPGEODATA_FLOAT, 12)
            rapi.rpgCommitMorphFrame(vertexCount)
            self.morphNames.append(name)
        if self.morphNames:
            rapi.rpgCommitMorphFrameSet()
        if skipped:
            print("pmx: %d morphs skipped (bone, UV and material morphs, groups without vertex morphs)" % skipped)

    def loadModel(self):
        bs = self.bs

        # header
        signature = bs.readUInt()
        version = bs.readFloat() # 2.0 or 2.1
        length = bs.readByte() # 8
        encodingId = bs.readByte() # 0 = UTF-16, 1 = UTF-8
        self.encoding = ENCODINGS[encodingId]
        self.appendixUVSize = bs.readByte() # 0-4
        self.vertexIndexSize = bs.readByte() # 1 = ubyte, 2 = ushort, 4 = int
        self.textureIndexSize = bs.readByte() # 1 = byte, 2 = short, 4 = int
        self.materialIndexSize = bs.readByte() # 1 = byte, 2 = short, 4 = int
        self.boneIndexSize = bs.readByte() # 1 = byte, 2 = short, 4 = int
        self.morphIndexSize = bs.readByte() # 1 = byte, 2 = short, 4 = int
        self.rigidBodyIndexSize = bs.readByte() # 1 = byte, 2 = short, 4 = int

        # names
        characterName = self.readText()
        englishCharacterName = self.readText()
        comment = self.readText()
        englishComment = self.readText()

        # vertices
        vertices = b''
        normals = b''
        uvs = b''

        weightIndices = bytearray()
        weightValues = bytearray()

        vertexCount = bs.readInt()

        for i in range(vertexCount):
            position = bs.readBytes(12)
            normal = bs.readBytes(12)
            uv = bs.readBytes(8)
            appendixUV = bs.readBytes(16 * self.appendixUVSize) # each additional UV is a float4
            weightTypeId = bs.readByte()

            # 0 = BDEF1, 1 = BDEF2, 2 = BDEF4, 3 = SDEF, 4 = QDEF (2.1)
            # bone index -1 means none; SDEF is skinned as BDEF2, QDEF as BDEF4
            if weightTypeId == 0:
                boneIndices = [self.readBoneIndex()]
                boneWeights = [1.0]
            elif weightTypeId in (1, 3):
                boneIndices = [self.readBoneIndex(), self.readBoneIndex()]
                weight = bs.readFloat()
                boneWeights = [weight, 1.0 - weight]
                if weightTypeId == 3:
                    bs.readBytes(36) # SDEF C, R0, R1
            elif weightTypeId in (2, 4):
                boneIndices = [self.readBoneIndex() for j in range(4)]
                boneWeights = [bs.readFloat() for j in range(4)]
            else:
                noesis.doException("unknown weight type id: " + str(weightTypeId))
            boneIndices += [-1] * (4 - len(boneIndices))
            boneWeights += [0.0] * (4 - len(boneWeights))
            for j in range(4):
                if boneIndices[j] < 0:
                    boneIndices[j], boneWeights[j] = 0, 0.0
            weightIndices += struct.pack('<4i', *boneIndices)
            weightValues += struct.pack('<4f', *boneWeights)

            edgeScale = bs.readFloat()

            vertices += position
            normals += normal
            uvs += uv

        # faces
        faceCount = bs.readInt()
        facesData = bs.readBytes(self.vertexIndexSize * faceCount)

        # textures
        textureCount = bs.readInt()
        textures = []
        for i in range(textureCount):
            fileName = self.readText().replace('\\', '/')
            textures.append(fileName)

        # materials
        materialCount = bs.readInt()
        startOffset = 0
        endOffset = 0
        # the triangles are committed after the morphs: the morph frames go with each commit
        commits = []
        for i in range(materialCount):
            name = self.readText()
            englishName = self.readText()
            diffuseColorRGBA = self.readRgba()
            specularColorRGB = self.readRgb()
            specularity = bs.readFloat()
            ambientColorRGB = self.readRgb()
            drawingModeFlag = bs.readByte() # 0x01 = Double-Sided, 0x02 = Shadow, 0x04 = Self shadow mapl 0x08 = Self shadow, 0x10 = Draw edges
            edgeColorRGBA = self.readRgba()
            edgeSize = bs.readFloat()
            textureIndex = self.readTextureIndex()
            sphereIndex = self.readTextureIndex()
            sphereMode = bs.readByte()
            toonFlag = bs.readByte()

            if toonFlag == 0:
                toonIndex = self.readTextureIndex()
            elif toonFlag == 1:
                toonIndex = bs.readByte()

            memo = self.readText()
            matFaceCount = bs.readInt()

            material = NoeMaterial(name, textures[textureIndex] if 0 <= textureIndex < len(textures) else "")
            # Noesis keeps the specular exponent in the colour's alpha
            material.setSpecularColor(NoeVec4((specularColorRGB[0], specularColorRGB[1], specularColorRGB[2], specularity)))
            if drawingModeFlag & 0x01:
                # MMD's "double-sided" drawing flag
                material.flags |= noesis.NMATFLAG_TWOSIDED
            self.matList.append(material)
            dataSize = self.vertexIndexSize * matFaceCount
            endOffset = startOffset + dataSize
            commits.append((name, facesData[startOffset:endOffset], matFaceCount))
            startOffset += self.vertexIndexSize * matFaceCount

        # bones
        boneCount = bs.readInt()
        for i in range(boneCount):
            boneName = self.readText()
            boneEnglishName = self.readText()
            position = self.readVec3()
            parentBoneIndex = self.readBoneIndex()
            # model space position, Z negated like the geometry (rpgSetTransform); no rotation
            boneMat = NoeMat43()
            boneMat[3] = NoeVec3((position[0], position[1], -position[2]))
            self.boneList.append(NoeBone(i, boneName, boneMat, None, parentBoneIndex))
            layer = bs.readInt()
            flags = bs.readShort()

            indexedTailPosition = hasFlag(flags, BONEFLAG_TAILPOS_IS_BONE)

            if indexedTailPosition:
                tailPosition = self.readBoneIndex()
            else:
                tailPosition = self.readVec3()

            externalTranslation = hasFlag(flags, BONEFLAG_IS_EXTERNAL_TRANSLATION)
            externalRotation = hasFlag(flags, BONEFLAG_IS_EXTERNAL_ROTATION)

            appendParent, appendRatio = -1, 0.0
            if externalTranslation or externalRotation:
                appendParent = self.readBoneIndex()
                appendRatio = bs.readFloat()

            fixedAxis = hasFlag(flags, BONEFLAG_HAS_FIXED_AXIS)

            if fixedAxis:
                axisDirection = self.readVec3()

            localCoordinate = hasFlag(flags, BONEFLAG_HAS_LOCAL_COORDINATE)

            if localCoordinate:
                localXVector = self.readVec3()
                localZVector = self.readVec3()

            externalParentDeform = hasFlag(flags, BONEFLAG_IS_EXTERNAL_PARENT_DEFORM)

            if externalParentDeform:
                externalKey = bs.readInt()

            ik = hasFlag(flags, BONEFLAG_IS_IK)

            ikData = None
            if ik:
                targetIndex = self.readBoneIndex()
                loopCount = bs.readInt()
                limitRadian = bs.readFloat()
                linkCount = bs.readInt()
                links = []

                for j in range(linkCount):
                    boneIndex = self.readBoneIndex()
                    hasLimits = bs.readByte()
                    angleLimitMin = angleLimitMax = None

                    if hasLimits == 1:
                        angleLimitMin = self.readVec3()
                        angleLimitMax = self.readVec3()
                    links.append((boneIndex, angleLimitMin, angleLimitMax))
                ikData = (targetIndex, loopCount, limitRadian, links)

            self.mmdBones.append(MmdBone(boneName, parentBoneIndex, position, layer,
                                         hasFlag(flags, BONEFLAG_IS_AFTER_PHYSICS_DEFORM),
                                         appendParent if appendParent < boneCount else -1, appendRatio,
                                         externalRotation, externalTranslation,
                                         hasFlag(flags, BONEFLAG_IS_UNK2), # 0x80: local append
                                         ikData))

        # morphs: (name, type, group members (morph index, weight) or vertex offsets)
        morphs = []
        morphCount = bs.readInt()
        for i in range(morphCount):
            name = self.readText()
            englishName = self.readText()
            panel = bs.readByte()
            morphType = bs.readByte()
            offsetSize = bs.readInt()
            items = []
            morphs.append((name, morphType, items))

            if morphType == 0:
                # group
                for j in range(offsetSize):
                    morphIndex = self.readMorphIndex()
                    morphValue = bs.readFloat()
                    items.append((morphIndex, morphValue))
            elif morphType == 1:
                # vertex
                for j in range(offsetSize):
                    vertexIndex = self.readVertexIndex()
                    positionOffset = self.readVec3()
                    items.append((vertexIndex, positionOffset))
            elif morphType == 2:
                # bone
                for j in range(offsetSize):
                    boneIndex = self.readBoneIndex()
                    position = self.readVec3()
                    rotation = self.readQuaternion()
            elif morphType == 3:
                # uv
                for j in range(offsetSize):
                    vertexIndex = self.readVertexIndex()
                    uv = self.readVec4()
            elif morphType == 4:
                # uv extended1
                for j in range(offsetSize):
                    vertexIndex = self.readVertexIndex()
                    uv = self.readVec4()
            elif morphType == 5:
                # uv extended2
                for j in range(offsetSize):
                    vertexIndex = self.readVertexIndex()
                    uv = self.readVec4()
            elif morphType == 6:
                # uv extended3
                for j in range(offsetSize):
                    vertexIndex = self.readVertexIndex()
                    uv = self.readVec4()
            elif morphType == 7:
                # uv extended4
                for j in range(offsetSize):
                    vertexIndex = self.readVertexIndex()
                    uv = self.readVec4()
            elif morphType == 8:
                # material
                for j in range(offsetSize):
                    materialIndex = self.readMaterialIndex()
                    calcMode = bs.readByte()
                    diffuse = self.readRgba()
                    specular = self.readRgb()
                    specularFactor = bs.readFloat()
                    ambient = self.readRgb()
                    edgeColor = self.readRgba()
                    edgeSize = bs.readFloat()
                    textureFactor = self.readRgba()
                    sphereTextureFactor = self.readRgba()
                    toonTextureFactor = self.readRgba()
            else:
                noesis.doException("unknown morph type: " + str(morphType))

        if noesis.optWasInvoked("-pmxmorphs"):
            self.loadMorphs(morphs, vertices, normals, vertexCount)

        rapi.rpgBindPositionBufferOfs(vertices, noesis.RPGEODATA_FLOAT, 12, 0)
        rapi.rpgBindNormalBufferOfs(normals, noesis.RPGEODATA_FLOAT, 12, 0)
        rapi.rpgBindUV1BufferOfs(uvs, noesis.RPGEODATA_FLOAT, 8, 0)
        rapi.rpgBindBoneIndexBufferOfs(bytes(weightIndices), noesis.RPGEODATA_INT, 16, 0, 4)
        rapi.rpgBindBoneWeightBufferOfs(bytes(weightValues), noesis.RPGEODATA_FLOAT, 16, 0, 4)
        for name, faces, count in commits:
            rapi.rpgSetMaterial(name)
            rapi.rpgCommitTriangles(faces, INDICES_TYPES[self.vertexIndexSize], count, noesis.RPGEO_TRIANGLE, 1)

        # displaySlots
        displaySlotCount = bs.readInt()
        for i in range(displaySlotCount):
            displayName = self.readText()
            englishDisplayName = self.readText()
            specialFlag = bs.readByte()
            frameCount = bs.readInt()
            references = []
            for j in range(frameCount):
                displayType = bs.readByte()
                if displayType == 0: # Bone
                    references.append((displayType, self.readBoneIndex()))
                elif displayType == 1: # Morph
                    references.append((displayType, self.readMorphIndex()))
                else:
                    noesis.doException("unknown displayType: " + str(displayType))

        # rigidBodies
        rigidBodyCount = bs.readInt()
        for i in range(rigidBodyCount):
            name = self.readText()
            englishName = self.readText()
            boneIndex = self.readBoneIndex()
            collisionGroup = bs.readByte()
            noCollisionGroup = bs.readShort()
            shapeType = bs.readByte()
            shapeSize = self.readVec3()
            shapePosition = self.readVec3()
            shapeRotation = self.readVec3()
            mass = bs.readFloat()
            linearDamping = bs.readFloat()
            angularDamping = bs.readFloat()
            restitution = bs.readFloat()
            friction = bs.readFloat()
            mode = bs.readByte()

        # joints
        jointCount = bs.readInt()
        for i in range(jointCount):
            name = self.readText()
            english_name = self.readText()
            joint_type = bs.readByte()
            rigidbody_index_a = self.readRigidbodyIndex()
            rigidbody_index_b = self.readRigidbodyIndex()
            position = self.readVec3()
            rotation = self.readVec3()
            translation_limit_min = self.readVec3()
            translation_limit_max = self.readVec3()
            rotation_limit_min = self.readVec3()
            rotation_limit_max = self.readVec3()
            spring_constant_translation = self.readVec3()
            spring_constant_rotation = self.readVec3()

        # softBodies
        if version >= 2.1:
            softBodyCount = bs.readInt()
            for i in range(softBodyCount):
                # TODO: read soft bodies
                pass


# ---- writing ----
# PMX 2.0, UTF-16: one vertex list, one material per mesh, bones resting at their bind origins
# without rotation (PMX has no bone orientations; VMD keys are written for that rest pose), the
# meshes' morph frames as vertex morphs (see the module docstring), no IK, append, rigid bodies
# or joints. Undoes the loader's conventions: Z negated and the triangles wound the other way.

# MMD's standard expression morphs (lip-sync and blink in motions use these names), from the
# names other tools use (VRChat visemes, VRM 0.x / 1.0 presets, VRoid's Fcl_*), lowercased
MMD_A, MMD_I, MMD_U, MMD_E, MMD_O = "\u3042", "\u3044", "\u3046", "\u3048", "\u304a"
MMD_BLINK, MMD_WINK, MMD_WINK_R = "\u307e\u3070\u305f\u304d", "\u30a6\u30a3\u30f3\u30af", "\u30a6\u30a3\u30f3\u30af\u53f3"
MMD_MORPH_NAMES = {}
for _mmd, _names in ((MMD_A, ("a", "aa", "vrc.v_aa", "mouth_a", "fcl_mth_a")),
                     (MMD_I, ("i", "ih", "vrc.v_ih", "mouth_i", "fcl_mth_i")),
                     (MMD_U, ("u", "ou", "vrc.v_ou", "mouth_u", "fcl_mth_u")),
                     (MMD_E, ("e", "ee", "vrc.v_e", "mouth_e", "fcl_mth_e")),
                     (MMD_O, ("o", "oh", "vrc.v_oh", "mouth_o", "fcl_mth_o")),
                     (MMD_BLINK, ("blink", "eyes_closed", "fcl_eye_close", "vrc.blink")),
                     (MMD_WINK, ("blink_left", "blink_l", "blinkleft", "fcl_eye_close_l", "vrc.blink_left")),
                     (MMD_WINK_R, ("blink_right", "blink_r", "blinkright", "fcl_eye_close_r", "vrc.blink_right"))):
    for _name in _names:
        MMD_MORPH_NAMES[_name] = _mmd

# PMX morph panels (where PMXEditor / MMD list a morph): 1 eyebrow, 2 eye, 3 mouth, 4 other.
# MMD's standard morph names, then words in other tools' names.
MMD_PANELS = {}
for _panel, _names in ((1, ("\u771f\u9762\u76ee", "\u56f0\u308b", "\u306b\u3053\u308a", "\u6012\u308a", "\u4e0a", "\u4e0b")),
                       (2, (MMD_BLINK, MMD_WINK, MMD_WINK_R, "\u7b11\u3044", "\u30a6\u30a3\u30f3\u30af\uff12", "\uff73\uff68\uff9d\uff78\uff12\u53f3",
                            "\u306a\u3054\u307f", "\u306f\u3045", "\u3073\u3063\u304f\u308a", "\u3058\u3068\u76ee", "\u30ad\u30ea\u30c3", "\u77b3\u5c0f")),
                       (3, (MMD_A, MMD_I, MMD_U, MMD_E, MMD_O, "\u03c9", "\u2227", "\u25b2", "\u306f\u3093\u3063", "\u3048\u30fc",
                            "\u306b\u3084\u308a", "\u307a\u308d\u3063"))):
    for _name in _names:
        MMD_PANELS[_name] = _panel
PANEL_WORDS = ((1, ("brow", "fcl_brw", "\u7709")), (2, ("eye", "blink", "wink", "fcl_eye", "\u76ee")),
               (3, ("mouth", "mth", "lip", "tongue", "vrc.v_", "fcl_mth", "\u53e3")))


def morphPanel(name):
    """The PMX panel for a morph name: MMD's standard names, else by words in it, else 4."""
    if name in MMD_PANELS:
        return MMD_PANELS[name]
    lower = name.lower()
    if lower in MMD_MORPH_NAMES:
        return MMD_PANELS[MMD_MORPH_NAMES[lower]]
    for panel, words in PANEL_WORDS:
        if any(w in lower for w in words):
            return panel
    return 4


def pmxMorphNames(sourceNames, mapNames=True):
    """(PMX name, English name, panel) per morph: the source names mapped to MMD's standard ones
    (case-insensitive, MMD_MORPH_NAMES; a standard name is given to the first morph that maps to
    it, later ones keep their own), the source name as the English name."""
    out = []
    used = set()
    for name in sourceNames:
        pmxName = MMD_MORPH_NAMES.get(name.lower()) if mapNames else None
        if pmxName is None or pmxName in used:
            pmxName = name
        used.add(pmxName)
        out.append((pmxName, name, morphPanel(pmxName)))
    return out


def morphFrames(meshes, bases):
    """PMX vertex morphs of the meshes' morph frames: frame i of every mesh is morph i, its
    offsets (combined vertex index, (dx, dy, dz)) the non-zero frame - base positions in PMX
    space (Z negated). Names from the first mesh with a name for it in `pmxMorphNames`, else
    "morph<i>"."""
    lists = [list(getattr(m, "morphList", None) or []) for m in meshes]
    count = max([len(l) for l in lists] or [0])
    names = []
    offsets = []
    for i in range(count):
        name = ""
        for mesh in meshes:
            given = getattr(mesh, "pmxMorphNames", None) or []
            if i < len(given) and given[i]:
                name = given[i]
                break
        names.append(name or "morph%d" % i)
        offs = []
        for mesh, frames, base in zip(meshes, lists, bases):
            if i >= len(frames):
                continue
            fp = frames[i].positions
            for v, p in enumerate(mesh.positions):
                if v >= len(fp):
                    break
                q = fp[v]
                d = (q[0] - p[0], q[1] - p[1], p[2] - q[2])
                if d[0] or d[1] or d[2]:
                    offs.append((base + v, d))
        offsets.append(offs)
    return names, offsets


PMX_BONE_FLAGS = BONEFLAG_CAN_ROTATE | BONEFLAG_CAN_TRANSLATE | BONEFLAG_IS_VISIBLE | BONEFLAG_CAN_MANIPULATE


def pmxText(text):
    data = text.encode('utf-16-le')
    return struct.pack('<i', len(data)) + data


def indexSize(count, unsigned=False):
    if unsigned:
        return 1 if count <= 0xFF else 2 if count <= 0xFFFF else 4
    return 1 if count <= 0x7F else 2 if count <= 0x7FFF else 4


def packIndex(value, size, unsigned=False):
    fmt = {1: 'b', 2: 'h', 4: 'i'}[size]
    return struct.pack('<' + (fmt.upper() if unsigned else fmt), value)


# extensions Noesis' texture export keeps (it has writers for them); others get ".png" added
KEPT_TEX_EXTS = (".png", ".dds", ".tga", ".jpg", ".jpeg", ".bmp")


def exportTexture(name, texByName, outDir):
    """The file name the PMX refers to for a material's texture. The model's own textures are
    written next to the output by Noesis' texture export (the name without its folder, ".png"
    added unless it has an image extension), so they are only referenced; a texture file next
    to the source that the model doesn't hold is copied (not with -notex). Otherwise the name
    as given."""
    if not name:
        return ""
    rel = name.replace('\\', '/')
    stem = os.path.splitext(rel)[0]
    tex = texByName.get(rel.lower()) or texByName.get(stem.lower()) or texByName.get(os.path.basename(stem).lower())
    if tex is not None:
        out = os.path.basename(tex.name.replace('\\', '/'))
        return out if os.path.splitext(out)[1].lower() in KEPT_TEX_EXTS else out + ".png"
    inDir = rapi.getDirForFilePath(rapi.getInputName() or "")
    src = os.path.join(inDir, rel) if inDir else ""
    if src and os.path.isfile(src) and not noesis.optWasInvoked("-notex"):
        dst = os.path.join(outDir, rel)
        if os.path.abspath(src) != os.path.abspath(dst):
            if os.path.dirname(dst) and not os.path.isdir(os.path.dirname(dst)):
                os.makedirs(os.path.dirname(dst))
            shutil.copyfile(src, dst)
        return rel
    print("pmx: texture %s not found; referenced by name only" % name)
    return rel


NTEXFLAG_CUBEMAP = 256
SPHERE_SIZE = 256


def cubeFaces(tex):
    """The six faces of a cube map NoeTexture (Noesis' order +X -X +Y -Y +Z -Z, the base level
    of each) as RGBA bytes; None if it isn't a cube map or can't be decoded."""
    if not (tex.flags or 0) & NTEXFLAG_CUBEMAP:
        return None
    w, h, t, data = tex.width, tex.height, tex.pixelType, tex.pixelData
    sizes = {noesis.NOESISTEX_DXT1: w * h // 2, noesis.NOESISTEX_DXT3: w * h, noesis.NOESISTEX_DXT5: w * h,
             noesis.NOESISTEX_RGBA32: w * h * 4, noesis.NOESISTEX_RGB24: w * h * 3}
    size = sizes.get(t)
    if size is None or len(data) < size * 6:
        return None
    stride = len(data) // 6  # the faces may carry their mips
    faces = []
    for f in range(6):
        face = bytes(data[f * stride:f * stride + size])
        if t in (noesis.NOESISTEX_DXT1, noesis.NOESISTEX_DXT3, noesis.NOESISTEX_DXT5):
            face = rapi.imageDecodeDXT(face, w, h, t)
        elif t == noesis.NOESISTEX_RGB24:
            face = rapi.imageDecodeRaw(face, w, h, "r8g8b8")
        faces.append(bytes(face))
    return w, h, faces


def sampleCube(cube, x, y, z):
    """The cube map's colour (0..1 floats, RGB) in direction (x, y, z), bilinear, with GL's
    cube face conventions (as the preview's wgpu/GL cube textures)."""
    w, h, faces = cube
    ax, ay, az = abs(x), abs(y), abs(z)
    if ax >= ay and ax >= az:
        f, sc, tc, ma = (0, -z, -y, ax) if x > 0 else (1, z, -y, ax)
    elif ay >= az:
        f, sc, tc, ma = (2, x, z, ay) if y > 0 else (3, x, -z, ay)
    else:
        f, sc, tc, ma = (4, x, -y, az) if z > 0 else (5, -x, -y, az)
    u = (sc / ma + 1.0) * 0.5 * w - 0.5
    v = (tc / ma + 1.0) * 0.5 * h - 0.5
    u0, v0 = int(u // 1), int(v // 1)
    fu, fv = u - u0, v - v0
    data = faces[f]
    out = [0.0, 0.0, 0.0]
    for du, dv, wt in ((0, 0, (1 - fu) * (1 - fv)), (1, 0, fu * (1 - fv)), (0, 1, (1 - fu) * fv), (1, 1, fu * fv)):
        px = min(max(u0 + du, 0), w - 1)
        py = min(max(v0 + dv, 0), h - 1)
        i = (py * w + px) * 4
        out[0] += data[i] * wt
        out[1] += data[i + 1] * wt
        out[2] += data[i + 2] * wt
    return out[0] / 255.0, out[1] / 255.0, out[2] / 255.0


def sphereMap(cube, envColor, flip, flipY, size=SPHERE_SIZE):
    """An MMD sphere map (RGBA bytes, size x size) of an environment cube map, seen from the
    front (Noesis' front view: camera on +Z looking at the model).

    MMD looks a sphere map up by the view-space normal: u = n.x * 0.5 + 0.5, v = -n.y * 0.5 +
    0.5 (its default shader), so pixel (u, v) stands for n = (2u - 1, 1 - 2v, sqrt(1 - x^2 -
    y^2)). Its colour is what Noesis' per-pixel shader adds for that normal (get_env_color_ppl):
    the cube in the reflected view direction reflect(-view, n), z negated with NMATFLAG_ENV_FLIP
    and y with NMATFLAG2_ENV_FLIP_Y, times envColor.rgb and (1 - n.view * envColor.a). Written
    as an additive sphere map (.spa mode), as the shader adds it. Outside the circle: black."""
    er, eg, eb, ea = envColor
    out = bytearray(size * size * 4)
    for j in range(size):
        ny = 1.0 - 2.0 * (j + 0.5) / size
        for i in range(size):
            nx = 2.0 * (i + 0.5) / size - 1.0
            k = (j * size + i) * 4
            out[k + 3] = 255
            r2 = nx * nx + ny * ny
            if r2 > 1.0:
                continue
            nz = (1.0 - r2) ** 0.5
            rx, ry, rz = 2.0 * nz * nx, 2.0 * nz * ny, 2.0 * nz * nz - 1.0
            if flip:
                rz = -rz
            if flipY:
                ry = -ry
            c = sampleCube(cube, rx, ry, rz)
            fd = 1.0 - nz * ea
            out[k] = min(255, int(c[0] * er * fd * 255.0 + 0.5))
            out[k + 1] = min(255, int(c[1] * eg * fd * 255.0 + 0.5))
            out[k + 2] = min(255, int(c[2] * eb * fd * 255.0 + 0.5))
    return bytes(out)


def sphereTexture(mat, texByName, outDir, done):
    """The file name of the sphere map made from the material's environment cube map, written
    next to the output (once per cube map and env parameters, through `done`), or "" if the
    material has none."""
    name = getattr(mat, "envTexName", "") or ""
    if not isinstance(name, str) or not name:
        return ""
    rel = name.replace('\\', '/')
    stem = os.path.splitext(rel)[0]
    tex = texByName.get(rel.lower()) or texByName.get(stem.lower()) or texByName.get(os.path.basename(stem).lower())
    if tex is None:
        return ""
    color = getattr(mat, "envColor", None)
    color = tuple(color[i] for i in range(4)) if color is not None else (1.0, 1.0, 1.0, 0.8)
    flip = bool((getattr(mat, "flags", 0) or 0) & noesis.NMATFLAG_ENV_FLIP)
    flipY = bool((getattr(mat, "flags2", 0) or 0) & noesis.NMATFLAG2_ENV_FLIP_Y)
    key = (tex.name, color, flip, flipY)
    if key in done:
        return done[key]
    cube = cubeFaces(tex)
    if cube is None:
        done[key] = ""
        return ""
    base = os.path.splitext(os.path.basename(tex.name.replace('\\', '/')))[0] + "_sphere"
    file, n = base + ".png", 1
    while file in done.values():
        n += 1
        file = "%s%d.png" % (base, n)
    rgba = sphereMap(cube, color, flip, flipY)
    noesis.saveImageRGBA(os.path.join(outDir, file), NoeTexture(file, SPHERE_SIZE, SPHERE_SIZE, rgba, noesis.NOESISTEX_RGBA32))
    print("pmx: sphere map %s from %s" % (file, tex.name))
    done[key] = file
    return file


def reportLosses(mdl, spheres):
    """What PMX can't hold (morph frames are written as vertex morphs): no normal/specular maps
    (one specular colour and power), MMD's own blending, one uv set, no vertex colours;
    environment maps only as sphere maps."""
    kept = {"texture", "transparency", "twosided", "skeleton", "morphs"}
    if spheres:
        kept.add("env")
    if _oo is not None:
        _oo.reportLosses(mdl, kept)
        return
    mats = list(mdl.modelMats.matList) if mdl.modelMats else []
    lost = []
    for label, attr in (("normal maps", "nrmTexName"), ("specular maps", "specTexName"),
                        ("environment maps", "envTexName" if not spheres else None)):
        n = sum(1 for m in mats if attr and getattr(m, attr, ""))
        if n:
            lost.append("%s (%d materials)" % (label, n))
    if mdl.anims:
        lost.append("animations (%d, see the .vmd writer)" % len(mdl.anims))
    if lost:
        noesis.logOutput("pmx: not representable: %s\n" % ", ".join(lost))


def writeModel(mdl, bs):
    outName = rapi.getOutputName() or "model.pmx"
    outDir = os.path.dirname(os.path.abspath(outName))
    modelName = os.path.splitext(os.path.basename(outName))[0]
    bones = list(mdl.bones or [])
    boneSlot = dict((b.index, i) for i, b in enumerate(bones))
    if not bones:
        bones = [NoeBone(0, "Root", NoeMat43(), None, -1)]
    matByName = dict((m.name, m) for m in mdl.modelMats.matList) if mdl.modelMats else {}
    texByName = {}
    if mdl.modelMats:
        for t in mdl.modelMats.texList:
            texByName[t.name.replace('\\', '/').lower()] = t

    # vertices and faces, one material per mesh
    vertexData = []
    faces = []
    materials = []
    bases = []
    base = 0
    for mesh in mdl.meshes:
        bases.append(base)
        positions, normals, uvs = mesh.positions, mesh.normals, mesh.uvs
        weights = mesh.weights
        for v in range(len(positions)):
            p = positions[v]
            nrm = normals[v] if v < len(normals) else (0.0, 0.0, 1.0)
            uv = uvs[v] if v < len(uvs) else (0.0, 0.0, 0.0)
            pairs = []
            if weights and v < len(weights):
                w = weights[v]
                pairs = [(boneSlot.get(i, 0) if mdl.bones else 0, x) for i, x in zip(w.indices, w.weights) if x > 0.0]
                pairs.sort(key=lambda a: -a[1])
                pairs = pairs[:4]
            if not pairs:
                pairs = [(0, 1.0)]
            total = sum(x for _, x in pairs)
            pairs = [(i, x / total) for i, x in pairs]
            vertexData.append(((p[0], p[1], -p[2]), (nrm[0], nrm[1], -nrm[2]), (uv[0], uv[1]), pairs))
        idx = mesh.indices
        tris = len(idx) // 3
        for t in range(tris):
            a, b, c = idx[t * 3], idx[t * 3 + 1], idx[t * 3 + 2]
            faces.append((base + a, base + c, base + b))
        base += len(positions)
        materials.append((mesh.matName or mesh.name, matByName.get(mesh.matName), tris * 3))

    texNames = []
    matTex = []
    # environment cube maps as additive sphere maps (MMD's reflections), unless -notex/-pmxnosphere
    spheres = not noesis.optWasInvoked("-notex") and not noesis.optWasInvoked("-pmxnosphere")
    reportLosses(mdl, spheres)
    sphereDone = {}
    for name, mat, count in materials:
        rel = exportTexture(getattr(mat, "texName", "") or "", texByName, outDir)
        if rel and rel not in texNames:
            texNames.append(rel)
        sph = sphereTexture(mat, texByName, outDir, sphereDone) if spheres and mat is not None else ""
        if sph and sph not in texNames:
            texNames.append(sph)
        matTex.append((texNames.index(rel) if rel else -1, texNames.index(sph) if sph else -1))

    morphNames, morphOffsets = morphFrames(mdl.meshes, bases)
    morphs = pmxMorphNames(morphNames, not noesis.optWasInvoked("-pmxnomorphmap"))

    vSize = indexSize(len(vertexData), True)
    tSize = indexSize(len(texNames))
    mSize = indexSize(len(materials))
    bSize = indexSize(len(bones))
    out = []
    out.append(b'PMX ' + struct.pack('<fB', 2.0, 8))
    mrSize = indexSize(len(morphs))
    out.append(struct.pack('<8B', 0, 0, vSize, tSize, mSize, bSize, mrSize, 1))
    out.append(pmxText(modelName) + pmxText(modelName) + pmxText("") + pmxText(""))

    out.append(struct.pack('<i', len(vertexData)))
    for pos, nrm, uv, pairs in vertexData:
        rec = struct.pack('<8f', pos[0], pos[1], pos[2], nrm[0], nrm[1], nrm[2], uv[0], uv[1])
        if len(pairs) == 1:
            rec += b'\0' + packIndex(pairs[0][0], bSize)
        elif len(pairs) == 2:
            rec += b'\1' + packIndex(pairs[0][0], bSize) + packIndex(pairs[1][0], bSize) + struct.pack('<f', pairs[0][1])
        else:
            pairs = pairs + [(0, 0.0)] * (4 - len(pairs))
            rec += b'\2' + b''.join(packIndex(i, bSize) for i, _ in pairs) + struct.pack('<4f', *[x for _, x in pairs])
        rec += struct.pack('<f', 1.0) # edge scale
        out.append(rec)

    out.append(struct.pack('<i', len(faces) * 3))
    for a, b, c in faces:
        out.append(packIndex(a, vSize, True) + packIndex(b, vSize, True) + packIndex(c, vSize, True))

    out.append(struct.pack('<i', len(texNames)))
    for t in texNames:
        out.append(pmxText(t))

    out.append(struct.pack('<i', len(materials)))
    for (name, mat, count), tex in zip(materials, matTex):
        d = getattr(mat, "diffuseColor", None) or NoeVec4((1.0, 1.0, 1.0, 1.0))
        flags = 0x02 | 0x04 | 0x08 # ground shadow, self shadow map, self shadow
        if getattr(mat, "flags", 0) & noesis.NMATFLAG_TWOSIDED:
            flags |= 0x01
        # specular rgb and power (Noesis' exponent in the alpha, as the reader sets it)
        sp = getattr(mat, "specularColor", None)
        sp = (sp[0], sp[1], sp[2], sp[3]) if sp is not None else (0.0, 0.0, 0.0, 5.0)
        out.append(pmxText(name) + pmxText(name))
        out.append(struct.pack('<4f3ff3f', d[0], d[1], d[2], d[3], sp[0], sp[1], sp[2], sp[3], d[0] * 0.5, d[1] * 0.5, d[2] * 0.5))
        out.append(struct.pack('<B4ff', flags, 0.0, 0.0, 0.0, 1.0, 0.0)) # no edge
        tex, sph = tex
        # sphere mode 2: add (.spa)
        out.append(packIndex(tex, tSize) + packIndex(sph, tSize) + struct.pack('<BB', 2 if sph >= 0 else 0, 0) + packIndex(-1, tSize))
        out.append(pmxText("") + struct.pack('<i', count))

    # bones: rest at the bind origins (Z negated), tail at the first child
    children = {}
    for i, b in enumerate(bones):
        p = boneSlot.get(b.parentIndex, -1) if b.parentIndex >= 0 else -1
        if p >= 0:
            children.setdefault(p, i)
    names = vmdSafeNames([b.name for b in bones])
    out.append(struct.pack('<i', len(bones)))
    for i, b in enumerate(bones):
        o = b.getMatrix()[3]
        parent = boneSlot.get(b.parentIndex, -1) if b.parentIndex >= 0 else -1
        child = children.get(i)
        flags = PMX_BONE_FLAGS | (BONEFLAG_TAILPOS_IS_BONE if child is not None else 0)
        rec = pmxText(names[i]) + pmxText(names[i]) + struct.pack('<3f', o[0], o[1], -o[2])
        rec += packIndex(parent, bSize) + struct.pack('<iH', 0, flags)
        rec += packIndex(child, bSize) if child is not None else struct.pack('<3f', 0.0, 0.0, 0.0)
        out.append(rec)

    # vertex morphs (type 1), one per morph frame index
    out.append(struct.pack('<i', len(morphs)))
    for (name, englishName, panel), offs in zip(morphs, morphOffsets):
        out.append(pmxText(name) + pmxText(englishName) + struct.pack('<BBi', panel, 1, len(offs)))
        out.append(b''.join(packIndex(v, vSize, True) + struct.pack('<3f', *d) for v, d in offs))
    # display frames: MMD's special Root (the first bone) and 表情 (expressions: the morphs),
    # then the bones
    out.append(struct.pack('<i', 3))
    out.append(pmxText("Root") + pmxText("Root") + struct.pack('<Bi', 1, 1) + b'\0' + packIndex(0, bSize))
    out.append(pmxText("\u8868\u60c5") + pmxText("Exp") + struct.pack('<Bi', 1, len(morphs)))
    out.append(b''.join(b'\1' + packIndex(i, mrSize) for i in range(len(morphs))))
    out.append(pmxText("Bones") + pmxText("Bones") + struct.pack('<Bi', 0, len(bones) - 1))
    for i in range(1, len(bones)):
        out.append(b'\0' + packIndex(i, bSize))
    out.append(struct.pack('<i', 0)) # rigid bodies
    out.append(struct.pack('<i', 0)) # joints
    bs.writeBytes(b''.join(out))
    print("pmx: %d vertices, %d triangles, %d materials, %d textures, %d bones, %d morphs" % (len(vertexData), len(faces), len(materials), len(texNames), len(bones), len(morphs)))
    return 1


def writeAnim(anims, bs):
    if not anims:
        return 0
    name = os.path.splitext(os.path.basename(rapi.getOutputName() or "motion.vmd"))[0]
    writeVmd(anims, bs, name)
    return 1

