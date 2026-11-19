from inc_noesis import *
import math
import struct
import noesis
import rapi
from Sanae3D.Sanae import SanaeObject
from inc_mmd import MmdBone, loadVmdAnim, vmdPath

def registerNoesisTypes():
    '''Register the plugin'''

    handle = noesis.register("Miku Miku Dance", ".pmd")
    noesis.setHandlerTypeCheck(handle, noepyCheckType)
    noesis.setHandlerLoadModel(handle, noepyLoadModel) #see also noepyLoadModelRPG
    noesis.addOption(handle, "-pmdvmd", "VMD motion to load with the PMD model (-pmxvmd works too; without either, a prompt asks for one).", noesis.OPTFLAG_WANTARG)
    return 1

def noepyCheckType(data):
    '''Verify that the format is supported by this plugin.'''
    return 1

def noepyLoadModel(data, mdlList):
    '''Load the model'''

    ctx = rapi.rpgCreateContext()
    # MMD is left-handed (models face -Z): negate Z so the model faces +Z
    rapi.rpgSetTransform(NoeMat43((NoeVec3((1.0, 0.0, 0.0)), NoeVec3((0.0, 1.0, 0.0)), NoeVec3((0.0, 0.0, -1.0)), NoeVec3((0.0, 0.0, 0.0)))))
    # the mirror turns MMD's clockwise front faces counter-clockwise the wrong way round:
    # wind them backward so front faces stay front faces (face culling)
    rapi.rpgSetOption(noesis.RPGOPT_TRIWINDBACKWARD, 1)
    parser = MikuMikuDance_PMD(data)
    parser.parse_file()
    anims = []
    if parser.mmdBones:
        baseName = rapi.getExtensionlessName(rapi.getLocalFileName(rapi.getLastCheckedName()))
        path = vmdPath(("-pmdvmd", "-pmxvmd"), baseName)
        if path:
            anim = loadVmdAnim(parser.mmdBones, path, parser.boneList, "pmd")
            if anim is not None:
                anims.append(anim)
    mdl = rapi.rpgConstructModel()
    mdl.setModelMaterials(NoeModelMaterials(parser.texList, parser.matList))
    mdl.setBones(parser.boneList)
    mdl.setAnims(anims)
    mdlList.append(mdl)
    return 1

class MikuMikuDance_PMD(SanaeObject):

    def __init__(self, data):
        super(MikuMikuDance_PMD, self).__init__(data)
        self.boneList = []
        self.mmdBones = []

    def read_name(self, n):

        string = self.inFile.readBytes(n)
        index = string.find(b"\x00")
        if index != -1:
            return string[0:index]
        return string

    def encode_utf8(self, string):

        return string.decode('shift_jis').encode('UTF-8')

    def parse_vertices(self, numVerts):

        vertBuff = self.inFile.readBytes(38*numVerts)
        rapi.rpgBindPositionBufferOfs(vertBuff, noesis.RPGEODATA_FLOAT, 38, 0)
        rapi.rpgBindNormalBufferOfs(vertBuff, noesis.RPGEODATA_FLOAT, 38, 12)
        rapi.rpgBindUV1BufferOfs(vertBuff, noesis.RPGEODATA_FLOAT, 38, 24)
        # skinning: two bones (ushort) and bone 0's weight (0-100) per vertex
        indices = bytearray()
        weights = bytearray()
        for i in range(numVerts):
            b0, b1, w = struct.unpack_from('<HHB', vertBuff, 38*i + 32)
            w = min(w, 100) / 100.0
            indices += struct.pack('<2H', b0, b1)
            weights += struct.pack('<2f', w, 1.0 - w)
        self.weightIndices = bytes(indices)
        self.weightValues = bytes(weights)

    def parse_faces(self, numIdx):

        if numIdx % 3 == 0:
            return self.inFile.readBytes(2*numIdx)
        else:
            print("Quads")

    def parse_materials(self, numMat):

        matInfo = []
        for i in range(numMat):
            rgba = self.inFile.readBytes(16)
            shine = self.inFile.readFloat()
            specular = self.inFile.read('3f')
            ambient = self.inFile.read('3f')
            toon_tex = self.inFile.readUByte()
            toon_edge = self.inFile.readUByte()
            numIdx = self.inFile.readUInt()
            texName = self.read_name(20).decode('shift_jis', 'replace')
            texNames = texName.split('*')
            spa = ''

            if len(texNames) > 1:
                texName = texNames[0]
                spa = texNames[1]
            elif texName.lower().endswith(('.sph', '.spa')):
                # a sphere map on its own: the material has no diffuse texture
                texName, spa = '', texName

            matName = "material%d" %i
            material = NoeMaterial(matName, "")
            if texName:
                material.setTexture(texName)
            else:
                color = NoeVec4.fromBytes(rgba)
                material.setDiffuseColor(color)
            # PMD has no double-sided flag: MMD draws materials with alpha below 1 without culling
            if NoeVec4.fromBytes(rgba)[3] < 1.0:
                material.flags |= noesis.NMATFLAG_TWOSIDED
            self.matList.append(material)

            matInfo.append([matName, numIdx, rgba])
        return matInfo

    def parse_bones(self):
        """Bones and IK chains, as MmdBones for VMD motions (as MMD and three.js' MMDLoader
        read PMD: IK limit angle = control weight * 4, knees (ひざ) are hinges)."""

        numBones = self.inFile.readUShort()
        raw = []
        for i in range(numBones):
            name = self.read_name(20).decode('shift_jis', 'replace')
            parent, tail, boneType, ikField = struct.unpack('<HHBH', self.inFile.readBytes(7))
            position = self.inFile.read('3f')
            parent = parent if parent < numBones else -1
            raw.append((name, parent, tail, boneType, ikField, position))
            # model space position, Z negated like the geometry (rpgSetTransform); no rotation
            boneMat = NoeMat43()
            boneMat[3] = NoeVec3((position[0], position[1], -position[2]))
            self.boneList.append(NoeBone(i, name, boneMat, None, parent))

        iks = {}
        numIK = self.inFile.readUShort()
        for i in range(numIK):
            ikBone, target, chainLength, iterations, weight = struct.unpack('<HHBHf', self.inFile.readBytes(11))
            links = []
            for j in range(chainLength):
                link = self.inFile.readUShort()
                limitMin = limitMax = None
                if link < numBones and 'ひざ' in raw[link][0]:
                    # MMD bends knees about X only, one way (in the file's left-handed space)
                    limitMin, limitMax = (math.radians(-180.0), 0.0, 0.0), (math.radians(-0.5), 0.0, 0.0)
                links.append((link, limitMin, limitMax))
            if ikBone < numBones:
                iks[ikBone] = (target, iterations, weight * 4.0, links)

        for i, (name, parent, tail, boneType, ikField, position) in enumerate(raw):
            appendParent, appendRatio = -1, 0.0
            if boneType == 5 and ikField < numBones:
                # rotation influenced (回転影響下): the rotation of the bone in the IK field
                appendParent, appendRatio = ikField, 1.0
            elif boneType == 9 and tail < numBones:
                # rotation linked (回転連動, twist bones): the tail bone's rotation, IK field / 100
                appendParent, appendRatio = tail, ikField / 100.0
            self.mmdBones.append(MmdBone(name, parent, position, appendParent=appendParent,
                                         appendRatio=appendRatio, appendRotate=appendParent >= 0,
                                         ik=iks.get(i)))

    def assign_materials(self, idxBuff, matInfo):

        if self.boneList:
            rapi.rpgBindBoneIndexBufferOfs(self.weightIndices, noesis.RPGEODATA_USHORT, 4, 0, 2)
            rapi.rpgBindBoneWeightBufferOfs(self.weightValues, noesis.RPGEODATA_FLOAT, 8, 0, 2)
        start = 0
        for mat in matInfo:
            matName = mat[0]
            numIdx = mat[1]
            end = start + numIdx*2
            buff = idxBuff[start:end]

            rapi.rpgSetMaterial(matName)

            rapi.rpgCommitTriangles(buff, noesis.RPGEODATA_USHORT, numIdx, noesis.RPGEO_TRIANGLE, 1)
            start += numIdx*2

    def parse_file(self):

        idstring = self.read_string(3)
        version = self.inFile.readUInt()
        name = self.read_name(20)
        comment = self.read_name(256)

        numVerts = self.inFile.readUInt()
        self.parse_vertices(numVerts)

        numIdx = self.inFile.readUInt()
        idxBuff = self.parse_faces(numIdx)

        numMat = self.inFile.readUInt()
        matInfo = self.parse_materials(numMat)

        self.parse_bones()

        self.assign_materials(idxBuff, matInfo)
