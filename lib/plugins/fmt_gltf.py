"""glTF Model (.gltf) and glTF Binary Model (.glb), as noesis_misc.dll implements them.

Ported from Ghidra decompiles of noesis_misc.dll (Noesis 4.474; the registration at
1801fbfe0, type checks 180182b90/180182d80, loader 180184c90, GLB loader 18018abb0, writer
18018c770). Like Noesis, only the .gltf type has a writer; .glb is read-only.

Loading follows the native loader: the nodes of the selected scene become bones (world
matrices from the node TRS/matrix), meshes are committed through rpgeo per referencing node
(placed by the node's world transform, or skinned into the node pose), materials map to
NoeMaterial PBR settings, and each glTF animation becomes a NoeKeyFramedAnim. glTF 1.0 files
are not supported (Noesis has a separate 1.0 path).

Writing produces Noesis' JSON layout (4-space indentation, "%.64f" floats), a "<name>0.bin"
buffer and "<name>0_texNN.png" images next to the output file.
"""
import base64
import json
import math
import os
import struct

import numpy as np

import noesis
import rapi
import inc_noesis as N

# option names; in Noesis they live in one store the glTF loader and writer share
OPT_SCENE = "-gltfscene"
OPT_KEEPBIND = "-gltfkeepbind"
OPT_DRAWUNREF = "-gltfdrawunref"
OPT_ANIMRATE = "-gltfanimrate"
OPT_MORPHS = "-gltfmorphs"
OPT_NOENV = "-gltfnoenv"
OPT_NORGDWGT = "-gltfnorgdwgt"
OPT_NOGLOSS = "-gltfnogloss"
OPT_SKREFN = "-gltfskrefn"
OPT_KEEPMESHNODES = "-gltfkeepmeshnodes"
OPT_NOTEXP = "-gltfnotexp"
OPT_NOARED = "-gltfnoared"
OPT_ONEANIM = "-gltfoneanim"
OPT_NOMETALHACK = "-gltfnometalhack"
OPT_TRANSCENE = "-gltftranscene"
OPT_DISCNOREN = "-gltfdiscnoren"
OPT_NONOEEX = "-gltfnonoeex"
OPT_MIRROR = "-gltfmirror"
OPT_MESHGROUP = "-gltfmeshgroup"
OPT_NOOPENOESIS = "-gltfnoopenoesis"  # openoesis extension (OPENOESIS_material)

OPTIONS = (
    (OPT_SCENE, "explicitly select scene.", True),
    (OPT_KEEPBIND, "don't transform geometry to fit nodes.", False),
    (OPT_DRAWUNREF, "draw any meshes not referenced by nodes.", False),
    (OPT_ANIMRATE, "anim sample rate.", True),
    (OPT_MORPHS, "enable loading morph targets as vertex anim frames.", False),
    (OPT_NOENV, "don't auto-load default envmap.", False),
    (OPT_NORGDWGT, "don't generate skin weights for unskinned mesh nodes.", False),
    (OPT_NOGLOSS, "don't use glossiness mat ext.", False),
    (OPT_SKREFN, "only make bones for skin-ref nodes.", False),
    (OPT_KEEPMESHNODES, "create bones for noesis mesh nodes on import.", False),
    (OPT_NOTEXP, "disable texture processing for spec/normal.", False),
    (OPT_NOARED, "disable animation key reduction.", False),
    (OPT_ONEANIM, "force all sequences to be shoved into a single anim.", False),
    (OPT_NOMETALHACK, "don't set min metal based on metal mat flag.", False),
    (OPT_TRANSCENE, "apply format-dependent scene transform.", False),
    (OPT_DISCNOREN, "discard meshes with skip-render materials.", False),
    (OPT_NONOEEX, "don't write noesis extensions.", False),
    (OPT_MIRROR, "mirror x axis on import. (not export)", False),
    (OPT_MESHGROUP, "regroup meshes on export. 1=by source name, 2=all.", True),
)

MESHNODE_TAG = "_noesis_meshnode_"
GLB_MAGIC = 0x46546C67  # 'glTF'
CHUNK_JSON = 0x4E4F534A
CHUNK_BIN = 0x004E4942

# componentType -> (RPGEODATA type, size); a missing componentType counts as 5120
COMPONENT_TYPES = {
    0x1400: (noesis.RPGEODATA_BYTE, 1),
    0x1401: (noesis.RPGEODATA_UBYTE, 1),
    0x1402: (noesis.RPGEODATA_SHORT, 2),
    0x1403: (noesis.RPGEODATA_USHORT, 2),
    0x1404: (noesis.RPGEODATA_INT, 4),
    0x1405: (noesis.RPGEODATA_UINT, 4),
    0x1406: (noesis.RPGEODATA_FLOAT, 4),
}
NUMPY_TYPES = {
    noesis.RPGEODATA_FLOAT: "<f4", noesis.RPGEODATA_INT: "<i4", noesis.RPGEODATA_UINT: "<u4",
    noesis.RPGEODATA_SHORT: "<i2", noesis.RPGEODATA_USHORT: "<u2", noesis.RPGEODATA_BYTE: "i1",
    noesis.RPGEODATA_UBYTE: "u1",
}
ACCESSOR_COMPONENTS = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT2": 4, "MAT3": 9, "MAT4": 16}
MIME_EXTENSIONS = {"image/jpeg": ".jpg", "image/png": ".png", "image/gif": ".gif", "image/x-icon": ".ico",
                   "image/bmp": ".bmp", "image/x-windows-bmp": ".bmp"}
PRIMITIVE_MODES = {4: noesis.RPGEO_TRIANGLE, 5: noesis.RPGEO_TRIANGLE_STRIP, 6: noesis.RPGEO_TRIANGLE_FAN}

# GL sampler values
GL_NEAREST, GL_LINEAR = 0x2600, 0x2601
GL_REPEAT, GL_CLAMP_TO_EDGE, GL_MIRRORED_REPEAT = 0x2901, 0x812F, 0x8370

IDENTITY = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0)

_typeHandle = None


def registerNoesisTypes():
    # imported here, not at module level: _gltf_write imports this module, and the plugin
    # loader may import either one first
    from _gltf_write import gltfWriteModel, gltfWriteAnim, glbWriteModel

    global _typeHandle
    h = noesis.register("glTF Model", ".gltf")
    _typeHandle = h
    noesis.setHandlerTypeCheck(h, gltfCheckType)
    noesis.setHandlerLoadModel(h, gltfLoadModel)
    noesis.setHandlerWriteModel(h, gltfWriteModel)
    noesis.setHandlerWriteAnim(h, gltfWriteAnim)
    noesis.setTypeExportOptions(h, "-notex_internal -convertlegacylm")
    for name, desc, wantArg in OPTIONS:
        noesis.addOption(h, name, desc, noesis.OPTFLAG_WANTARG if wantArg else 0)
    # openoesis extension: OPENOESIS_material (see _gltf_write)
    noesis.addOption(h, OPT_NOOPENOESIS, "don't write the OPENOESIS_material extension.", 0)
    h = noesis.register("glTF Binary Model", ".glb")
    noesis.setHandlerTypeCheck(h, glbCheckType)
    noesis.setHandlerLoadModel(h, glbLoadModel)
    # openoesis extension: Noesis' .glb type is read-only
    noesis.setHandlerWriteModel(h, glbWriteModel)
    # the .glb embeds its textures: no separate texture files (as .gltf's options)
    noesis.setTypeExportOptions(h, "-notex_internal -convertlegacylm")
    return 1


def _opt(name):
    return bool(noesis.optWasInvoked(name))


def _optArg(name):
    return noesis.optGetArg(name) if noesis.optWasInvoked(name) else None


def _animRate():
    """-gltfanimrate's value (atof), 0 when not given."""
    arg = _optArg(OPT_ANIMRATE)
    return _atof(arg) if arg is not None else 0.0


def _atof(s):
    """C atof: the longest leading number, else 0."""
    s = str(s).strip()
    for end in range(len(s), 0, -1):
        try:
            return float(s[:end])
        except ValueError:
            pass
    return 0.0


def _atoi(s):
    s = str(s).strip()
    n = 0
    sign = 1
    i = 0
    if s[:1] in "+-" and s:
        sign = -1 if s[0] == "-" else 1
        i = 1
    while i < len(s) and s[i].isdigit():
        n = n * 10 + int(s[i])
        i += 1
    return sign * n


def _f32(x):
    return float(np.float32(x))


# --- JSON parsing ---------------------------------------------------------------------------

_parseCache = (None, None)


def _parseJson(data):
    """The document, or None when the data is not JSON (rapidjson in Noesis)."""
    global _parseCache
    key = bytes(data)
    if _parseCache[0] == key:
        return _parseCache[1]
    try:
        text = key.decode("utf-8")
        doc = json.loads(text)
    except Exception:
        doc = None
    _parseCache = (key, doc)
    return doc


def gltfCheckType(data):
    doc = _parseJson(data)
    return 1 if isinstance(doc, dict) and "asset" in doc else 0


def glbCheckType(data):
    if len(data) <= 0x14:
        return 0
    magic, version, length = struct.unpack_from("<3I", data, 0)
    if magic != GLB_MAGIC or length > len(data) or version >= 3:
        return 0
    c0len, c0type = struct.unpack_from("<2I", data, 12)
    if version < 2:
        return 1 if c0type == 0 and c0len <= length else 0
    return 1 if c0len != 0 and c0len + 0x14 <= len(data) and c0type == CHUNK_JSON else 0


# --- loading --------------------------------------------------------------------------------

def gltfLoadModel(data, mdlList):
    return _Loader(_parseJson(data), []).load(mdlList)


def glbLoadModel(data, mdlList):
    data = bytes(data)
    version, length = struct.unpack_from("<2I", data, 4)
    if version < 2:
        # binary glTF 1.0 (KHR_binary_glTF) goes through Noesis' glTF 1.0 path, not ported
        noesis.logOutput("Error: glTF 1.0 files are not supported by openoesis.\n")
        return 0
    c0len = struct.unpack_from("<I", data, 12)[0]
    jsonText = data[0x14:0x14 + c0len]
    chunks = []
    pos = c0len + 0x14
    while pos < length and pos + 8 <= len(data):
        clen, ctype = struct.unpack_from("<2I", data, pos)
        if ctype == CHUNK_BIN:
            chunks.append(data[pos + 8:pos + 8 + clen])
        pos += 8 + clen
    try:
        doc = json.loads(jsonText.split(b"\0")[0].decode("utf-8"))
    except Exception:
        doc = None
    return _Loader(doc, chunks).load(mdlList)


def _isNumber(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _num(v, default=0.0):
    return float(v) if _isNumber(v) else default


def _int(v, default=0):
    if isinstance(v, bool) or not _isNumber(v):
        return default
    return int(v)


class _Accessor:
    __slots__ = ("bufferView", "byteOffset", "type", "count", "comps", "size", "stride", "sparse", "packed")

    def __init__(self, a):
        self.bufferView = _int(a.get("bufferView"), -1) if "bufferView" in a else -1
        self.byteOffset = _int(a.get("byteOffset"), 0)
        self.stride = _int(a.get("byteStride"), -1) if "byteStride" in a else -1
        ct = _int(a.get("componentType"), 0x1400) if "componentType" in a else 0x1400
        self.type, self.size = COMPONENT_TYPES.get(ct, (noesis.RPGEODATA_BYTE, 1))
        self.count = _int(a.get("count"), 0)
        t = a.get("type", "SCALAR")
        self.comps = ACCESSOR_COMPONENTS.get(t.upper(), 1) if isinstance(t, str) else 1
        sp = a.get("sparse")
        self.sparse = sp if isinstance(sp, dict) and "count" in sp and "indices" in sp and "values" in sp else None
        self.packed = None


class _Node:
    __slots__ = ("bone", "parent", "meshes", "skin", "local", "world", "done")

    def __init__(self):
        self.bone = -1
        self.parent = -1
        self.meshes = []
        self.skin = -1
        self.local = list(IDENTITY)
        self.world = list(IDENTITY)
        self.done = False


def _mat(m):
    return N.NoeMat43((tuple(m[0:3]), tuple(m[3:6]), tuple(m[6:9]), tuple(m[9:12])))


def _flat(mat):
    return [float(v) for row in mat.mat43 for v in row]


def _mmul(a, b):
    """Math_MatrixMultiply(a, b): b first, then a (NoeMat43 multiplies the other way round)."""
    return _flat(noesis.mat43Mul(_mat(b), _mat(a)))


def _fromGL(m16):
    """Math_ModelMatFromGL."""
    return [m16[0], m16[4], m16[8], m16[1], m16[5], m16[9], m16[2], m16[6], m16[10], m16[12], m16[13], m16[14]]


def _toGL(m):
    """Math_ModelMatToGL."""
    return [m[0], m[3], m[6], 0.0, m[1], m[4], m[7], 0.0, m[2], m[5], m[8], 0.0, m[9], m[10], m[11], 1.0]


def _quatToMat(q, transposed=1):
    return _flat(noesis.quatToMat43(N.NoeQuat(tuple(_f32(v) for v in q)), transposed))


def _matToQuat(m):
    return [float(v) for v in noesis.mat43ToQuat(_mat(m)).quat]


def _transpose(m):
    return [m[0], m[3], m[6], m[1], m[4], m[7], m[2], m[5], m[8], m[9], m[10], m[11]]


def _inverse(m):
    return _flat(noesis.mat43Inverse(_mat(m)))


class _Loader:
    def __init__(self, doc, binChunks):
        self.doc = doc
        self.binChunks = binChunks

    def log(self, msg):
        noesis.logOutput(msg)

    def load(self, mdlList):
        doc = self.doc
        if not isinstance(doc, dict):
            self.log("Error: Unexpected parsing failure.\n")
            return 0
        asset = doc.get("asset") if isinstance(doc.get("asset"), dict) else {}
        version = 2.0
        if "version" in asset or "minVersion" in asset:
            v = asset.get("minVersion", asset.get("version"))
            version = _f32(v) if _isNumber(v) else _f32(_atof(v if isinstance(v, str) else ""))
            if version < 1.0 or version > 2.0:
                self.log("Warning: Version %.02f file is not supported, but parsing anyway.\n" % version)
        if "scenes" not in doc or "nodes" not in doc:
            self.log("Error: File does not contain required scene/node properties.\n")
            return 0
        if version < 2.0:
            # Noesis reads glTF 1.0 (named objects) on a separate path that is not ported
            self.log("Error: glTF 1.0 files are not supported by openoesis.\n")
            return 0
        scenes, nodes = doc["scenes"], doc["nodes"]
        if not isinstance(scenes, list) or not isinstance(nodes, list):
            self.log("Error: scene/node properties are not in the required form.\n")
            return 0
        scene = self.pickScene(scenes)
        if scene is False:
            return 0
        if not isinstance(scene, dict) or "nodes" not in scene:
            self.log("Error: Selected scene contains no data of interest.\n")
            return 0
        self.nodesJson = nodes
        self.numNodes = numNodes = len(nodes)
        inScene = [False] * numNodes
        parents = [-1] * numNodes
        roots = scene["nodes"] if isinstance(scene["nodes"], list) else []
        for r in roots:
            r = _int(r, -1)
            if r < 0 or r >= numNodes:
                self.log("Warning: Scene node index out of range: %i\n" % r)
            else:
                self.walk(r, inScene, parents)

        isBone = self.boneFilter(inScene, parents)
        self.nodes = [_Node() for _ in range(numNodes)]
        drawUnref = _opt(OPT_DRAWUNREF)
        referenced = set()
        skins = doc.get("skins") if isinstance(doc.get("skins"), list) else None
        numBones = 0
        for i, nj in enumerate(nodes):
            if not inScene[i]:
                continue
            node = self.nodes[i]
            nj = nj if isinstance(nj, dict) else {}
            if isBone is None or isBone[i]:
                node.bone = numBones
                numBones += 1
            node.parent = parents[i]
            if "skin" in nj and skins is not None:
                node.skin = _int(nj["skin"], -1)
            if "mesh" in nj:
                m = _int(nj["mesh"], -1)
                if drawUnref:
                    referenced.add(m)
                node.meshes.append(m)
        for i, nj in enumerate(nodes):
            self.nodes[i].local = self.localMatrix(nj if isinstance(nj, dict) else {})
        for i in range(numNodes):
            self.computeWorld(i)

        self.bones = []
        for i, nj in enumerate(nodes):
            node = self.nodes[i]
            if node.bone < 0:
                continue
            nj = nj if isinstance(nj, dict) else {}
            name = nj["name"] if isinstance(nj.get("name"), str) else "node_unnamed_%04i" % i
            name = name[:127]
            parentBone = -1
            if node.parent >= 0 and self.nodes[node.parent].bone >= 0:
                parentBone = self.nodes[node.parent].bone
            self.bones.append(N.NoeBone(node.bone, name, _mat(node.world), None, parentBone))
        for b in self.bones:
            if b.parentIndex >= 0:
                b.parentName = self.bones[b.parentIndex].name

        rapi.rpgCreateContext()
        self.loadBuffers()
        self.textures = []
        # openoesis extension: materials and textures stored by the writer (OPENOESIS_material)
        self.ext = _OpenoesisMaterial.read(self)
        self.lightmapSet = False
        if self.ext is None or not self.ext.allMaterials:
            self.loadTextures()
        self.materials = []
        self.envTex = -1
        self.loadMaterials()
        self.accessors = []
        if isinstance(doc.get("accessors"), list) and self.buffers:
            self.accessors = [_Accessor(a if isinstance(a, dict) else {}) for a in doc["accessors"]]
        self.skins = []
        if skins is not None and self.accessors and self.buffers:
            self.loadSkins(skins)
        self.anims = []
        if self.bones and isinstance(doc.get("animations"), list):
            self.loadAnims(doc["animations"])
        self.loadMeshes(drawUnref, referenced)

        if _opt(OPT_MIRROR):
            rapi.rpgSetOption(noesis.RPGOPT_SWAPHANDEDNESS, 1)
        rapi.rpgOptimize()
        mdl = rapi.rpgConstructModel()
        textures, materials = self.textures, self.materials
        if self.ext is not None:
            textures, materials = self.ext.lists(textures, materials)
        haveMats = bool(materials or textures)
        if mdl is None and (haveMats or self.anims):
            mdl = N.NoeModel()
        if mdl is None:
            return 0
        if haveMats:
            mdl.setModelMaterials(N.NoeModelMaterials(textures, materials))
        if self.bones:
            mdl.setBones(self.bones)
        if self.anims:
            mdl.setAnims(self.anims)
        mdlList.append(mdl)
        return 1

    def pickScene(self, scenes):
        doc = self.doc
        if "scene" not in doc:
            self.log("Warning: Could not find initial scene. Default to first.\n")
            return scenes[0] if scenes else None
        arg = _optArg(OPT_SCENE)
        if arg is not None:
            idx = _atoi(arg)
        else:
            idx = _int(doc["scene"], 0)
        if idx < 0 or idx >= len(scenes):
            self.log("Error: scene index out of range.\n")
            return False
        return scenes[idx]

    def walk(self, n, inScene, parents):
        stack = [n]
        while stack:
            n = stack.pop()
            if inScene[n]:
                continue
            inScene[n] = True
            nj = self.nodesJson[n] if isinstance(self.nodesJson[n], dict) else {}
            children = nj.get("children")
            if not isinstance(children, list):
                continue
            pending = []
            for c in children:
                c = _int(c, -1)
                if 0 <= c < self.numNodes:
                    parents[c] = n
                    pending.append(c)
                else:
                    self.log("Warning: Child node index out of range: %i\n" % (c & 0xFFFFFFFF if c < 0 else c))
            # depth first in child order, like the recursive original
            stack.extend(reversed(pending))

    def boneFilter(self, inScene, parents):
        """Per-node bone flags, or None when every scene node is a bone."""
        n = self.numNodes
        if _opt(OPT_SKREFN):
            flags = [False] * n
            skins = self.doc.get("skins")
            for skin in skins if isinstance(skins, list) else []:
                joints = skin.get("joints") if isinstance(skin, dict) else None
                for j in joints if isinstance(joints, list) else []:
                    j = _int(j, -1)
                    if not 0 <= j < n:
                        continue
                    flags[j] = True
                    p = parents[j]
                    while p >= 0:
                        flags[p] = True
                        p = parents[p]
            return flags
        if _opt(OPT_KEEPMESHNODES):
            return None
        flags = [False] * n
        for i in range(n):
            if inScene[i]:
                nj = self.nodesJson[i] if isinstance(self.nodesJson[i], dict) else {}
                name = nj.get("name")
                flags[i] = not (isinstance(name, str) and MESHNODE_TAG in name)
        return flags

    def localMatrix(self, nj):
        m = list(IDENTITY)
        if "matrix" in nj:
            g = nj["matrix"]
            if isinstance(g, list) and len(g) == 16:
                m = _fromGL([_f32(_num(v)) for v in g])
            return m
        r = nj.get("rotation")
        if isinstance(r, list) and len(r) >= 4:
            m[:9] = _quatToMat([_num(v) for v in r[:4]], 1)[:9]
        t = nj.get("translation")
        if isinstance(t, list) and len(t) >= 3:
            m[9:12] = [_f32(_num(v)) for v in t[:3]]
        s = nj.get("scale")
        if isinstance(s, list) and len(s) >= 3:
            for row in range(3):
                f = np.float32(_num(s[row]))
                for c in range(3):
                    m[row * 3 + c] = float(np.float32(m[row * 3 + c]) * f)
        return m

    def computeWorld(self, i):
        chain = []
        while i >= 0 and not self.nodes[i].done:
            chain.append(i)
            i = self.nodes[i].parent
        for i in reversed(chain):
            node = self.nodes[i]
            node.done = True
            if node.parent < 0:
                node.world = list(node.local)
            else:
                node.world = _mmul(self.nodes[node.parent].world, node.local)

    # buffers, accessors

    def loadBuffers(self):
        doc = self.doc
        self.buffers = []
        self.bufferViews = []
        if "bufferViews" not in doc or "buffers" not in doc:
            return
        buffers = doc["buffers"] if isinstance(doc["buffers"], list) else []
        count = max(len(buffers), len(self.binChunks))
        for i in range(count):
            data = None
            if i < len(buffers):
                b = buffers[i] if isinstance(buffers[i], dict) else {}
                if isinstance(b.get("uri"), str):
                    data = self.loadUri(b["uri"])
                if data is None:
                    if i < len(self.binChunks):
                        data = self.binChunks[i]
                    else:
                        self.log("Warning: Failed to load uri for buffer %i.\n" % i)
            else:
                data = self.binChunks[i]
            self.buffers.append(data)
        views = doc["bufferViews"] if isinstance(doc["bufferViews"], list) else []
        for v in views:
            v = v if isinstance(v, dict) else {}
            self.bufferViews.append((
                _int(v.get("buffer"), -1) if "buffer" in v else -1,
                _int(v.get("byteOffset"), 0),
                _int(v.get("byteLength"), 0),
                _int(v.get("byteStride"), -1) if "byteStride" in v else -1,
            ))

    def loadUri(self, uri):
        if uri[:5].lower() == "data:":
            comma = uri.find(",", 5)
            payload = uri[comma + 1:] if comma >= 0 else ""
            try:
                data = base64.b64decode(payload)
            except Exception:
                return None
            return data or None
        path = os.path.join(os.path.dirname(rapi.getLastCheckedName()), uri)
        try:
            with open(path, "rb") as f:
                data = f.read()
        except OSError:
            return None
        return data

    def viewData(self, index):
        """(buffer bytes, offset, byteLength) of a bufferView, or None."""
        if not 0 <= index < len(self.bufferViews):
            return None
        b, off, length, _ = self.bufferViews[index]
        if not 0 <= b < len(self.buffers) or self.buffers[b] is None:
            return None
        return self.buffers[b], off, length

    def accessorData(self, acc):
        """(bytes, offset) of the accessor's elements, as FUN_1801835e0: the buffer itself when
        the bufferView holds count * elements and there is no sparse data, else a zero-filled
        packed copy with the sparse values applied."""
        raw = self.viewData(acc.bufferView) if acc.bufferView >= 0 else None
        need = acc.count * acc.comps * acc.size
        if acc.sparse is None and raw is not None and need <= raw[2]:
            return raw[0], raw[1] + acc.byteOffset
        if acc.packed is None and need:
            out = bytearray(need)
            if raw is not None:
                src = raw[0][raw[1] + acc.byteOffset:raw[1] + acc.byteOffset + min(raw[2], need)]
                out[:len(src)] = src
            sp = acc.sparse
            if sp is not None:
                self.applySparse(acc, sp, out)
            acc.packed = bytes(out)
        if acc.packed is None:
            return None
        return acc.packed, 0

    def applySparse(self, acc, sp, out):
        # Noesis ignores the byteOffset of the sparse indices and values
        ind, val = sp["indices"], sp["values"]
        if not isinstance(ind, dict) or not isinstance(val, dict) or "bufferView" not in ind or "bufferView" not in val:
            return
        count = _int(sp["count"], 0)
        ct = _int(ind.get("componentType"), 0x1400) if "componentType" in ind else 0x1400
        itype = {0x1401: "u1", 0x1402: "<i2", 0x1403: "<u2", 0x1405: "<u4", 0x1406: "<f4"}.get(ct, "i1")
        iv = self.viewData(_int(ind["bufferView"], -1))
        vv = self.viewData(_int(val["bufferView"], -1))
        if iv is None or vv is None or count <= 0:
            return
        isize = np.dtype(itype).itemsize
        idx = np.frombuffer(iv[0], dtype=itype, count=count, offset=iv[1]) if iv[1] + count * isize <= len(iv[0]) else None
        if idx is None:
            return
        idx = idx.astype(np.int64)
        elem = acc.comps * acc.size
        for k, i in enumerate(idx.tolist()):
            s = vv[1] + k * elem
            if 0 <= i * elem and i * elem + elem <= len(out):
                out[i * elem:i * elem + elem] = vv[0][s:s + elem]

    def stride(self, acc):
        if acc.bufferView >= 0 and acc.bufferView < len(self.bufferViews) and self.viewData(acc.bufferView) is not None:
            s = self.bufferViews[acc.bufferView][3]
            if s >= 0:
                return s
        if acc.stride >= 1:
            return acc.stride
        return acc.size * acc.comps

    def elements(self, acc, stride=None):
        """The accessor's bytes from its first element to the end of its last one."""
        d = self.accessorData(acc)
        if d is None:
            return None, 0
        data, off = d
        stride = self.stride(acc) if stride is None else stride
        end = off + max(acc.count - 1, 0) * stride + acc.comps * acc.size
        return data[off:end], stride

    def floats(self, acc):
        """The accessor as float32 (count, comps) like rpgDataToFloat (no normalization)."""
        d = self.accessorData(acc)
        if d is None:
            return None
        data, off = d
        n = acc.count * acc.comps
        dt = np.dtype(NUMPY_TYPES.get(acc.type, "i1"))
        if off + n * dt.itemsize > len(data):
            return None
        a = np.frombuffer(data, dtype=dt, count=n, offset=off).astype(np.float32)
        return a.reshape(acc.count, acc.comps) if acc.comps else a

    # textures and materials

    def loadTextures(self):
        doc = self.doc
        if "textures" not in doc or "images" not in doc:
            return
        textures = doc["textures"] if isinstance(doc["textures"], list) else []
        images = doc["images"] if isinstance(doc["images"], list) else []
        samplers = doc.get("samplers") if isinstance(doc.get("samplers"), list) else []
        for t, tj in enumerate(textures):
            tj = tj if isinstance(tj, dict) else {}
            tex = None
            if "source" in tj:
                src = _int(tj["source"], -1)
                if 0 <= src < len(images):
                    tex = self.loadImage(images[src] if isinstance(images[src], dict) else {})
            if tex is None:
                self.log("Warning: Failed to load image, generating default.\n")
                tex = N.NoeTexture("default_tex_%03i" % t, 4, 4, bytearray(64), noesis.NOESISTEX_RGBA32)
            if not tex.name:
                # embedded images: Noesis keeps the image handler's name ("pngout.png" for every
                # PNG) and its materials refer to textures by index; materials here refer by
                # name, so they get one from their index
                tex.name = "texture_%03i" % t
            if "sampler" in tj:
                s = _int(tj["sampler"], -1)
                sj = samplers[s] if 0 <= s < len(samplers) and isinstance(samplers[s], dict) else {}
                flags = getattr(tex, "flags", 0)
                if _int(sj.get("magFilter"), 0) == GL_NEAREST:
                    flags |= noesis.NTEXFLAG_FILTER_NEAREST
                ws = _int(sj.get("wrapS"), GL_REPEAT) if "wrapS" in sj else GL_REPEAT
                wt = _int(sj.get("wrapT"), GL_REPEAT) if "wrapT" in sj else GL_REPEAT
                flags |= noesis.NTEXFLAG_WRAP_SEP_ST
                if ws == GL_MIRRORED_REPEAT:
                    flags |= noesis.NTEXFLAG_WRAP_MIRROR_REPEAT
                elif ws == GL_CLAMP_TO_EDGE:
                    flags |= noesis.NTEXFLAG_WRAP_CLAMP
                if wt == GL_MIRRORED_REPEAT:
                    flags |= noesis.NTEXFLAG_WRAP_T_MIRROR_REPEAT
                elif wt == GL_CLAMP_TO_EDGE:
                    flags |= noesis.NTEXFLAG_WRAP_T_CLAMP
                tex.flags = flags
            self.textures.append(tex)

    def loadImage(self, img):
        tex = None
        uri = img.get("uri")
        if isinstance(uri, str):
            data = self.loadUri(uri)
            if data is not None:
                isFile = uri[:5].lower() != "data:"
                if not isFile:
                    mime = uri[5:]
                    for sep in (";", ","):
                        mime = mime.split(sep)[0]
                    ext = MIME_EXTENSIONS.get(mime.lower(), "")
                else:
                    dot = uri.rfind(".")
                    ext = uri[dot:] if dot > 0 else uri
                tex = rapi.loadTexByHandler(data, ext) if ext else None
                if tex is not None:
                    tex.name = uri if isFile else ""
        if tex is None and "mimeType" in img and "bufferView" in img:
            mime = img["mimeType"] if isinstance(img["mimeType"], str) else ""
            ext = MIME_EXTENSIONS.get(mime.lower(), "")
            view = self.viewData(_int(img["bufferView"], -1))
            if ext and view is not None:
                buf, off, length = view
                tex = rapi.loadTexByHandler(buf[off:off + length], ext)
                if tex is not None:
                    tex.name = ""
        return tex

    def texIndex(self, info):
        if not isinstance(info, dict) or "index" not in info:
            return -1
        i = _int(info["index"], -1)
        return i if 0 <= i < len(self.textures) else -1

    @staticmethod
    def uv1(info, index):
        """FUN_180184850: whether a valid texture reference samples uv set 1."""
        return index >= 0 and isinstance(info, dict) and _int(info.get("texCoord"), 0) == 1 and "texCoord" in info

    def texName(self, index):
        return self.textures[index].name if index >= 0 else ""

    def loadMaterials(self):
        from openoesis import plugin

        mats = self.doc.get("materials")
        if not isinstance(mats, list):
            return
        names = [m.get("name") if isinstance(m, dict) and isinstance(m.get("name"), str) else None for m in mats]
        lowered = [n.lower() for n in names if n is not None]
        duplicates = len(set(lowered)) != len(lowered)
        noEnv = _opt(OPT_NOENV)
        for i, mj in enumerate(mats):
            mj = mj if isinstance(mj, dict) else {}
            if self.ext is not None and i < len(self.ext.materials) and self.ext.materials[i] is not None:
                self.materials.append(self.ext.materials[i])
                continue
            if names[i] is None:
                name = "unnamed_mtl_%04i" % i
            else:
                name = "%04i %s" % (i, names[i]) if duplicates else names[i]
            mat = plugin.defaultMaterial(name)
            mat.setTexture("")
            flags, flags2 = 0, 0
            if mj.get("doubleSided") is True:
                flags |= 0x2  # NMATFLAG_TWOSIDED
            mode = mj["alphaMode"] if isinstance(mj.get("alphaMode"), str) else "OPAQUE"
            mode = mode.upper()
            if mode == "OPAQUE":
                mat.setDefaultBlend(0)
            elif mode == "MASK":
                mat.setDefaultBlend(0)
                mat.setAlphaTest(0.5)
            elif mode == "BLEND":
                mat.setDefaultBlend(0)
                mat.setBlendMode(noesis.NOEBLEND_SRC_ALPHA, noesis.NOEBLEND_ONE_MINUS_SRC_ALPHA)
            if "alphaCutoff" in mj:
                mat.setAlphaTest(_f32(_num(mj["alphaCutoff"])))
            pbr = mj.get("pbrMetallicRoughness")
            if "pbrMetallicRoughness" in mj:
                pbr = pbr if isinstance(pbr, dict) else {}
                flags2 |= 0x4  # NMATFLAG2_PREFERPPL
                metal = _f32(_num(pbr["metallicFactor"])) if "metallicFactor" in pbr else 1.0
                rough = _f32(_num(pbr["roughnessFactor"])) if "roughnessFactor" in pbr else 1.0
                flags |= 0x408000  # NMATFLAG_PBR_SPEC | NMATFLAG_PBR_ALBEDOENERGYCON
                mat.setRoughness(rough, 0.0)
                mat.setMetal(metal, 0.0)
                if metal <= 0.0:
                    s = mat.specularColor
                    mat.setSpecularColor(N.NoeVec4((_f32(0.04), _f32(0.04), _f32(0.04), s[3])))
                else:
                    flags |= 0x10000  # NMATFLAG_PBR_METAL
                bc = pbr.get("baseColorFactor")
                if isinstance(bc, list) and len(bc) == 4:
                    mat.setDiffuseColor(N.NoeVec4(tuple(_f32(_num(v)) for v in bc)))
                if "baseColorTexture" in pbr:
                    t = self.texIndex(pbr["baseColorTexture"])
                    mat.setTexture(self.texName(t))
                    flags = _uvFlag(flags, 0x40000000, self.uv1(pbr["baseColorTexture"], t))
                if "metallicRoughnessTexture" in pbr:
                    t = self.texIndex(pbr["metallicRoughnessTexture"])
                    mat.setSpecularTexture(self.texName(t))
                    flags = _uvFlag(flags, 0x4000000, self.uv1(pbr["metallicRoughnessTexture"], t))
                    if t >= 0:
                        flags |= 0x80000  # NMATFLAG_PBR_SPEC_IR_RG
                        mat.setSpecularSwizzle(N.NoeMat44(((0.0, 0.0, 1.0, 0.0), (0.0, 1.0, 0.0, 0.0),
                                                           (1.0, 0.0, 0.0, 0.0), (0.0, 0.0, 0.0, 1.0))))
                if "normalTexture" in mj:
                    t = self.texIndex(mj["normalTexture"])
                    mat.setNormalTexture(self.texName(t))
                    flags = _uvFlag(flags, 0x2000000, self.uv1(mj["normalTexture"], t))
                    if t >= 0:
                        flags |= 0x40000  # NMATFLAG_NORMALMAP_NODERZ
                if "occlusionTexture" in mj:
                    info = mj["occlusionTexture"]
                    t = self.texIndex(info)
                    mat.setOcclTexture(self.texName(t))
                    flags2 = _uvFlag(flags2, 0x10, self.uv1(info, t))
                    if isinstance(info, dict) and "strength" in info:
                        mat.setOcclusionScale(_f32(_num(info["strength"])))
                if "emissiveTexture" in mj:
                    info = mj["emissiveTexture"]
                    t = self.texIndex(info)
                    if t >= 0:
                        em = plugin.defaultMaterial("%s emissive" % name)
                        em.setTexture(self.texName(t))
                        em.setBlendMode(noesis.NOEBLEND_ONE, noesis.NOEBLEND_ONE)
                        emFlags = _uvFlag(0x8000000, 0x40000000, self.uv1(info, t))  # NMATFLAG_BASICBLEND
                        em.setFlags(emFlags)
                        ef = mj.get("emissiveFactor")
                        if isinstance(ef, list) and len(ef) >= 3:
                            d = em.diffuseColor
                            em.setDiffuseColor(N.NoeVec4(tuple(_f32(_num(v)) for v in ef[:3]) + (d[3],)))
                        mat.setNextPass(em)
            ext = mj.get("extensions") if isinstance(mj.get("extensions"), dict) else {}
            flags, unlit = self.khrMaterial(mat, mj, ext, flags)
            sg = ext.get("KHR_materials_pbrSpecularGlossiness")
            if "KHR_materials_pbrSpecularGlossiness" in ext:
                sg = sg if isinstance(sg, dict) else {}
                flags2 |= 0x4
                flags |= 0x408000
                if isinstance(sg.get("diffuseFactor"), list) and len(sg["diffuseFactor"]) >= 4:
                    mat.setDiffuseColor(N.NoeVec4(tuple(_f32(_num(v)) for v in sg["diffuseFactor"][:4])))
                if isinstance(sg.get("specularFactor"), list) and len(sg["specularFactor"]) >= 3:
                    s = mat.specularColor
                    mat.setSpecularColor(N.NoeVec4(tuple(_f32(_num(v)) for v in sg["specularFactor"][:3]) + (s[3],)))
                if "glossinessFactor" in sg:
                    mat.setRoughness(_f32(1.0 - np.float32(_num(sg["glossinessFactor"]))), mat.roughnessBias)
                if "diffuseTexture" in sg:
                    t = self.texIndex(sg["diffuseTexture"])
                    mat.setTexture(self.texName(t))
                    flags = _uvFlag(flags, 0x40000000, self.uv1(sg["diffuseTexture"], t))
                if "specularGlossinessTexture" in sg:
                    t = self.texIndex(sg["specularGlossinessTexture"])
                    mat.setSpecularTexture(self.texName(t))
                    flags = _uvFlag(flags, 0x4000000, self.uv1(sg["specularGlossinessTexture"], t))
                    if t >= 0:
                        flags &= ~0x80000
                        if hasattr(mat, "specularSwizzle"):
                            del mat.specularSwizzle
                        mat.setRoughness(-mat.roughnessScale, 1.0)
                        flags2 |= 0x8  # NMATFLAG2_SPEC_IS_GAMMASPACE
            if "NOESIS_extendedInformation" in ext and isinstance(ext["NOESIS_extendedInformation"], dict):
                ni = ext["NOESIS_extendedInformation"]
                aniso = list((mat.anisoScale, mat.anisoAngle))
                if "specAnisoFactor" in ni:
                    aniso[0] = _f32(_num(ni["specAnisoFactor"]))
                if "specAnisoAngle" in ni:
                    aniso[1] = _f32(_num(ni["specAnisoAngle"]))
                mat.setAnisotropy(aniso[0], aniso[1])
                if "roughnessBias" in ni:
                    mat.setRoughness(mat.roughnessScale, _f32(_num(ni["roughnessBias"])))
                if "metallicBias" in ni:
                    mat.setMetal(mat.metalScale, _f32(_num(ni["metallicBias"])))
                if "sortHint" in ni:
                    hint = _int(ni["sortHint"], 0)
                    if hint == 2:
                        flags |= 0x10000000 | 0x40
                    elif hint == 1:
                        flags |= 0x40
                if _int(ni.get("decalFlag"), 0) != 0:
                    flags2 |= 0x100
                ef = ni.get("envFactor")
                if "envFactor" in ni and isinstance(ef, list) and len(ef) >= 3:
                    e = mat.envColor
                    mat.setEnvColor(N.NoeVec4(tuple(_f32(_num(v)) for v in ef[:3]) + (e[3],)))
                if "maskedDefaultBlend" in ni:
                    mat.setDefaultBlend(1 if ni["maskedDefaultBlend"] is True else 0)
                if ni.get("occlusionIsLightmap") is True:
                    flags2 |= 0x20
            if not noEnv and flags2 & 0x4:
                if self.envTex < 0:
                    self.loadEnvTexture()
                if self.envTex >= 0:
                    mat.setEnvTexture(self.textures[self.envTex].name)
            mat.setFlags(flags, 1 if unlit else mat.disableLighting)
            mat.setFlags2(flags2)
            self.materials.append(mat)

    def khrMaterial(self, mat, mj, ext, flags):
        """openoesis extension: the KHR material extensions other tools (and openoesis' writer)
        use, which Noesis' reader ignores. Returns (flags, unlit).
        - KHR_materials_specular: without a metallicRoughness texture, the specularColorTexture
          becomes the specular texture of Noesis' PBR shader and specularColorFactor *
          specularFactor * 0.04 (glTF's dielectric F0) its specular colour;
        - KHR_materials_unlit: lighting off;
        - KHR_materials_emissive_strength: scales the emissive pass' colour."""
        spec = ext.get("KHR_materials_specular")
        pbr = mj.get("pbrMetallicRoughness") if isinstance(mj.get("pbrMetallicRoughness"), dict) else {}
        if isinstance(spec, dict) and "metallicRoughnessTexture" not in pbr:
            factor = _f32(_num(spec["specularFactor"])) if "specularFactor" in spec else 1.0
            col = spec.get("specularColorFactor")
            col = [_f32(_num(v)) for v in col[:3]] if isinstance(col, list) and len(col) >= 3 else [1.0, 1.0, 1.0]
            s = mat.specularColor
            mat.setSpecularColor(N.NoeVec4(tuple(_f32(0.04 * c * factor) for c in col) + (s[3],)))
            if "specularColorTexture" in spec:
                t = self.texIndex(spec["specularColorTexture"])
                mat.setSpecularTexture(self.texName(t))
                flags = _uvFlag(flags, 0x4000000, self.uv1(spec["specularColorTexture"], t))
        strength = ext.get("KHR_materials_emissive_strength")
        nxt = getattr(mat, "nextPass", None)
        if isinstance(strength, dict) and "emissiveStrength" in strength and nxt is not None:
            k = _f32(_num(strength["emissiveStrength"]))
            d = nxt.diffuseColor
            nxt.setDiffuseColor(N.NoeVec4((_f32(d[0] * k), _f32(d[1] * k), _f32(d[2] * k), d[3])))
        return flags, "KHR_materials_unlit" in ext

    def loadEnvTexture(self):
        path = noesis.getScenesPath() + "sample_pbr_e3.dds"
        try:
            with open(path, "rb") as f:
                data = f.read()
        except OSError:
            return
        tex = rapi.loadTexByHandler(data, ".dds")
        if tex is None:
            return
        tex.name = path
        self.envTex = len(self.textures)
        self.textures.append(tex)

    # skins and animations

    def loadSkins(self, skins):
        for sj in skins:
            sj = sj if isinstance(sj, dict) else {}
            joints = sj.get("joints") if isinstance(sj.get("joints"), list) else []
            ibmIndex = _int(sj.get("inverseBindMatrices"), -1) if "inverseBindMatrices" in sj else -1
            boneIdx, ibms, skinMats = [], [], []
            ibm = None
            if 0 <= ibmIndex < len(self.accessors):
                acc = self.accessors[ibmIndex]
                if acc.comps == 16 and acc.type == noesis.RPGEODATA_FLOAT:
                    d = self.accessorData(acc)
                    if d is not None:
                        data, off = d
                        n = min(acc.count, max(0, (len(data) - off) // 64))
                        ibm = (np.frombuffer(data, dtype="<f4", count=n * 16, offset=off).reshape(n, 16), acc.count)
            for k, j in enumerate(joints):
                j = _int(j, -1)
                if j < 0:
                    boneIdx.append(0)
                    continue
                node = self.nodes[j] if j < self.numNodes else None
                bone = node.bone if node is not None else -1
                boneIdx.append(bone if bone >= 0 else 0)
                m = list(IDENTITY)
                if bone >= 0:
                    if ibm is not None and k < ibm[1]:
                        g = [float(v) for v in ibm[0][k]] if k < len(ibm[0]) else [0.0] * 16
                        im = _fromGL(g)
                        ibms.append(im)
                        m = _mmul(im, IDENTITY)
                    m = _mmul(node.world, m)
                skinMats.append(m)
            self.skins.append({"boneIdx": boneIdx, "ibms": ibms, "mats": skinMats})
        if _opt(OPT_KEEPBIND):
            for skin in self.skins:
                if len(skin["boneIdx"]) != len(skin["ibms"]):
                    continue
                for b, im in zip(skin["boneIdx"], skin["ibms"]):
                    if b >= 0:
                        self.bones[b].setMatrix(_mat(_inverse(im)))

    def loadAnims(self, anims):
        rate = _animRate()
        fps = rate if rate > 0.0 else 30.0
        for a, aj in enumerate(anims):
            aj = aj if isinstance(aj, dict) else {}
            channels, samplers = aj.get("channels"), aj.get("samplers")
            kfBones = {}
            if "channels" in aj and "samplers" in aj and isinstance(channels, list) and isinstance(samplers, list):
                for ch in channels:
                    self.loadChannel(ch, samplers, kfBones)
            if not kfBones:
                continue
            name = aj["name"] if isinstance(aj.get("name"), str) else "animation_%03i" % len(self.anims)
            kfAnim = N.NoeKeyFramedAnim(name, self.bones, list(kfBones.values()), fps,
                                        noesis.KFANIMFLAG_PLUSONE | noesis.KFANIMFLAG_ROUNDUP)
            rapi.setPreviewOption("setAnimSpeed", str(fps))
            self.anims.append(kfAnim)

    def loadChannel(self, ch, samplers, kfBones):
        if not isinstance(ch, dict) or "sampler" not in ch or "target" not in ch:
            return
        s = _int(ch["sampler"], -1)
        target = ch["target"] if isinstance(ch["target"], dict) else {}
        if "node" not in target or "path" not in target:
            return
        node = _int(target["node"], -1)
        if not 0 <= node < self.numNodes or self.nodes[node].bone < 0:
            return
        path = target["path"] if isinstance(target["path"], str) else ""
        kind = {"translation": 0, "rotation": 1, "scale": 2}.get(path.lower(), 3)
        if kind == 3:
            return
        sj = samplers[s] if 0 <= s < len(samplers) and isinstance(samplers[s], dict) else {}
        inp = _int(sj.get("input"), -1) if "input" in sj else -1
        out = _int(sj.get("output"), -1) if "output" in sj else -1
        if not (0 <= inp < len(self.accessors) and 0 <= out < len(self.accessors)):
            return
        ia, oa = self.accessors[inp], self.accessors[out]
        if not (ia.comps == 1 and oa.comps == (3, 4, 3)[kind] and ia.count == oa.count):
            self.log("Warning: Unexpected anim accessor values: %i %i %i %i\n" % (ia.comps, oa.comps, ia.count, oa.count))
            return
        times, values = self.floats(ia), self.floats(oa)
        if times is None or values is None:
            return
        bone = self.nodes[node].bone
        kb = kfBones.get(bone)
        if kb is None:
            kb = kfBones[bone] = N.NoeKeyFramedBone(bone)
        from openoesis import plugin

        # the channel stays in arrays (plugin.setKeyArrays); the NoeKeyFramedValue lists are
        # only built if a plugin reads them (long animations have millions of keys)
        times = times[:, 0]
        if kind == 1:
            plugin.setKeyArrays(kb, rotation=(times, _glQuats(values)))
        elif kind == 0:
            plugin.setKeyArrays(kb, translation=(times, values))
        else:
            plugin.setKeyArrays(kb, scale=(times, values))

    # meshes

    def loadMeshes(self, drawUnref, referenced):
        doc = self.doc
        if "meshes" not in doc or not self.accessors or not self.buffers:
            return
        meshes = doc["meshes"] if isinstance(doc["meshes"], list) else []
        if drawUnref:
            if self.numNodes:
                for m in range(len(meshes)):
                    if m not in referenced:
                        self.nodes[0].meshes.append(m)
            else:
                self.log("Error: There are no nodes present. This is not a valid glTF file.")
        anyMesh = False
        for node in self.nodes:
            skin = self.skins[node.skin] if 0 <= node.skin < len(self.skins) else None
            for m in node.meshes:
                anyMesh = True
                rapi.rpgSetTransform(None if skin is not None else _mat(node.world))
                mj = meshes[m] if 0 <= m < len(meshes) and isinstance(meshes[m], dict) else {}
                if isinstance(mj.get("name"), str):
                    rapi.rpgSetName(mj["name"])
                else:
                    rapi.rpgClearNames()
                prims = mj.get("primitives") if isinstance(mj.get("primitives"), list) else []
                for prim in prims:
                    self.loadPrimitive(prim if isinstance(prim, dict) else {}, node, skin)
        if not anyMesh:
            self.log("Warning: Although the file contains meshes, the scene contains no mesh references.\nTry -gltfdrawunref.\n")
        rapi.rpgSetTransform(None)

    def loadPrimitive(self, prim, node, skin):
        if "attributes" not in prim:
            self.log("Warning: Primitive without required properties.\n")
            return
        mode = _int(prim.get("mode"), 4) if "mode" in prim else 4
        primType = PRIMITIVE_MODES.get(mode)
        if primType is None:
            self.log("Warning: Importer doesn't support primitive mode %i.\n" % mode)
            return
        matName = ""
        if "material" in prim:
            mi = _int(prim["material"], -1)
            if 0 <= mi < len(self.materials):
                matName = self.materials[mi].name
        rapi.rpgSetMaterial(matName)
        if self.ext is not None:
            lm = _OpenoesisMaterial.lightmap(prim)
            if lm or self.lightmapSet:
                rapi.rpgSetLightmap(lm)
                self.lightmapSet = bool(lm)
        attrs = prim["attributes"] if isinstance(prim["attributes"], dict) else {}
        slots = {}
        for key, value in attrs.items():
            k = key.upper()
            slot = {"POSITION": "pos", "NORMAL": "nrm", "TANGENT": "tan", "TEXCOORD_0": "uv0", "TEXCOORDS": "uv0",
                    "TEXCOORD": "uv0", "TEXCOORD_1": "uv1", "TEXCOORD_2": "uv2", "TEXCOORD_3": "uv3",
                    "COLOR_0": "clr", "COLORS_0": "clr", "COLOR": "clr", "COLORS": "clr",
                    "JOINT": "jnt", "JOINTS": "jnt", "JOINT_0": "jnt", "JOINTS_0": "jnt",
                    "WEIGHT": "wgt", "WEIGHTS": "wgt", "WEIGHT_0": "wgt", "WEIGHTS_0": "wgt"}.get(k)
            if slot is not None:
                slots[slot] = _int(value, -1)
        acc = lambda slot: self.accessors[slots[slot]] if 0 <= slots.get(slot, -1) < len(self.accessors) else None
        pos = acc("pos")
        if pos is None:
            return
        rapi.rpgSetBoneMap(None)
        boneMap = skin["boneIdx"] if skin is not None and skin["boneIdx"] else None
        if boneMap is not None:
            rapi.rpgSetBoneMap(boneMap)
        if pos.comps <= 2:
            return
        jnt, wgt = acc("jnt"), acc("wgt")
        skinMats = None
        vcount = rapi.rpgGetVertexCount()
        if (not _opt(OPT_KEEPBIND) and skin is not None and skin["mats"] and len(skin["mats"]) == len(skin["boneIdx"])
                and jnt is not None and wgt is not None):
            skinMats = skin
        if _opt(OPT_MORPHS) and isinstance(prim.get("targets"), list):
            self.loadMorphs(prim["targets"], pos, acc("nrm"), skinMats, jnt, wgt)
        try:
            if not self.bindPrimitive(pos, acc, node, skinMats, jnt, wgt):
                return
            ii = _int(prim["indices"], -1) if "indices" in prim else -1
            ind = self.accessors[ii] if 0 <= ii < len(self.accessors) else None
            if ind is None:
                rapi.rpgCommitTriangles(None, noesis.RPGEODATA_INT, pos.count, primType, 1)
            else:
                data, _ = self.elements(ind, ind.size)
                if data is not None:
                    rapi.rpgCommitTriangles(data, ind.type, ind.count, primType, 1)
        except RuntimeError as e:
            self.log("Warning: Failed to commit primitive: %s\n" % e)
        finally:
            rapi.rpgClearBufferBinds()

    def bindPrimitive(self, pos, acc, node, skin, jnt, wgt):
        # skinned meshes are moved into the node pose the way rpgSkinPreconstructedVertsToTransforms
        # does it after the commit: weighted bone transforms of positions, normals and tangents
        deform = None
        if skin is not None:
            deform = self.skinDeformer(skin, jnt, wgt, pos.count)
        if deform is None:
            data, stride = self.elements(pos)
            if data is None:
                return False
            rapi.rpgBindPositionBuffer(data, pos.type, stride)
        else:
            p = self.floats(pos)
            if p is None:
                return False
            rapi.rpgBindPositionBuffer(deform(p[:, :3], True).tobytes(), noesis.RPGEODATA_FLOAT, 12)
        a = acc("nrm")
        if a is not None and a.comps > 2:
            if deform is None:
                self.bind(rapi.rpgBindNormalBuffer, a)
            else:
                n = self.floats(a)
                if n is not None:
                    rapi.rpgBindNormalBuffer(_normalize(deform(n[:, :3], False)).tobytes(), noesis.RPGEODATA_FLOAT, 12)
        a = acc("tan")
        if a is not None and a.comps > 3:
            if deform is None:
                self.bind(rapi.rpgBindTangentBuffer, a)
            else:
                t = self.floats(a)
                if t is not None:
                    out = np.empty((len(t), 4), np.float32)
                    out[:, :3] = _normalize(deform(t[:, :3], False))
                    out[:, 3] = t[:, 3]
                    rapi.rpgBindTangentBuffer(out.tobytes(), noesis.RPGEODATA_FLOAT, 16)
        a = acc("uv0")
        if a is not None and a.comps > 1:
            self.bind(rapi.rpgBindUV1Buffer, a)
        a = acc("uv1")
        if a is not None and a.comps > 1:
            self.bind(rapi.rpgBindUV2Buffer, a)
        for slot, index in (("uv2", 2), ("uv3", 3)):
            a = acc(slot)
            if a is not None and a.comps > 1:
                data, stride = self.elements(a)
                if data is not None:
                    rapi.rpgBindUVXBuffer(data, a.type, stride, index, a.comps)
        a = acc("clr")
        if a is not None and a.comps > 2:
            data, stride = self.elements(a)
            if data is not None:
                rapi.rpgBindColorBuffer(data, a.type, stride, a.comps)
        if jnt is not None and wgt is not None:
            for fn, a in ((rapi.rpgBindBoneIndexBuffer, jnt), (rapi.rpgBindBoneWeightBuffer, wgt)):
                data, stride = self.elements(a)
                if data is not None:
                    fn(data, a.type, stride, a.comps)
        elif skin is None and node.bone >= 0 and not _opt(OPT_NORGDWGT) and self.nodeSkinless(node):
            # unskinned mesh nodes are rigidly weighted to their node's bone
            rapi.rpgBindBoneIndexBuffer(np.full(pos.count, node.bone, np.int32).tobytes(), noesis.RPGEODATA_INT, 4, 1)
            rapi.rpgBindBoneWeightBuffer(np.ones(pos.count, np.float32).tobytes(), noesis.RPGEODATA_FLOAT, 4, 1)
        return True

    def nodeSkinless(self, node):
        return not 0 <= node.skin < len(self.skins)

    def bind(self, fn, a):
        data, stride = self.elements(a)
        if data is not None:
            fn(data, a.type, stride)

    def skinDeformer(self, skin, jnt, wgt, count):
        """A function transforming (n,3) vectors by each vertex's weighted skin matrices."""
        ja, wa = self.floats(jnt), self.floats(wgt)
        if ja is None or wa is None or len(ja) < count or len(wa) < count:
            return None
        numBones = len(self.bones)
        mats = np.tile(np.array(IDENTITY, np.float32), (numBones, 1))
        for b, m in zip(skin["boneIdx"], skin["mats"]):
            if 0 <= b < numBones:
                mats[b] = m
        k = jnt.comps
        idx = ja[:count].astype(np.int64)
        if jnt.type == noesis.RPGEODATA_UBYTE:
            idx[idx == 0xFF] = -1
        boneMap = np.array(skin["boneIdx"], np.int64)
        mapped = np.where((idx >= 0) & (idx < len(boneMap)), boneMap[np.clip(idx, 0, max(len(boneMap) - 1, 0))], 0)
        w = np.zeros((count, k), np.float32)
        wc = min(wgt.comps, k)
        scale = {noesis.RPGEODATA_UBYTE: 255.0, noesis.RPGEODATA_USHORT: 65535.0}.get(wgt.type, 1.0)
        w[:, :wc] = wa[:count, :wc] / np.float32(scale)
        if wc == k - 1:
            w[:, k - 1] = np.maximum(1.0 - w[:, :wc].sum(axis=1), 0.0)
        s = w.sum(axis=1)
        bad = s <= 0.0
        w = np.where(bad[:, None], np.eye(k, dtype=np.float32)[0][None, :], w / np.where(bad, 1.0, s)[:, None])

        def deform(v, point):
            out = np.zeros_like(v, dtype=np.float32)
            hit = np.zeros(len(v), bool)
            for j in range(k):
                b = mapped[:, j]
                wj = w[:, j]
                use = (wj > 0.0) & (b >= 0) & (b < numBones)
                if not use.any():
                    continue
                m = mats[np.clip(b, 0, numBones - 1)]
                r = m[:, :9].reshape(-1, 3, 3)
                t = np.einsum("nij,nj->ni", r, v)
                if point:
                    t = t + m[:, 9:12]
                out += np.where(use[:, None], t * wj[:, None], 0.0)
                hit |= use
            return np.where(hit[:, None], out, v).astype(np.float32)

        return deform

    def loadMorphs(self, targets, pos, nrm, skin, jnt, wgt):
        """glTF morph targets as morph frames. Noesis feeds a target's POSITION and NORMAL as
        they are, but glTF stores displacements from the mesh, so its frames collapse towards
        the origin; openoesis adds the mesh's positions and normals (and skins them into the
        node pose with the mesh) and feeds absolute frames."""
        count = pos.count
        base = self.floats(pos)
        if base is None:
            return
        base = base[:, :3]
        baseNrm = self.floats(nrm) if nrm is not None and nrm.comps > 2 and nrm.count == count else None
        if baseNrm is not None:
            baseNrm = baseNrm[:, :3]
        deform = self.skinDeformer(skin, jnt, wgt, count) if skin is not None else None
        frames = 0
        for tj in targets:
            tj = tj if isinstance(tj, dict) else {}
            d = self.morphDelta(tj, "POSITION", count)
            if d is None:
                continue
            p = base + d
            if deform is not None:
                p = deform(p, True)
            rapi.rpgFeedMorphTargetPositions(np.ascontiguousarray(p, np.float32).tobytes(), noesis.RPGEODATA_FLOAT, 12)
            if baseNrm is not None:
                d = self.morphDelta(tj, "NORMAL", count)
                n = baseNrm if d is None else baseNrm + d
                if deform is not None:
                    n = deform(n, False)
                rapi.rpgFeedMorphTargetNormals(_normalize(n).tobytes(), noesis.RPGEODATA_FLOAT, 12)
            rapi.rpgCommitMorphFrame(count)
            frames += 1
        if frames:
            rapi.rpgCommitMorphFrameSet()

    def morphDelta(self, tj, key, count):
        """A morph target attribute as float32 (count, 3), None when missing or mismatched."""
        if key not in tj:
            return None
        i = _int(tj[key], -1)
        if not 0 <= i < len(self.accessors):
            return None
        a = self.accessors[i]
        if a.count != count or a.comps < 3:
            return None
        d = self.floats(a)
        return None if d is None else d[:, :3]


class _OpenoesisMaterial:
    """openoesis extension: reads the OPENOESIS_material extension the writer adds (the
    material sidecar, openoesis.plugin.MaterialDecoder, with binary data in bufferViews).
    Materials with the extension are rebuilt from it, with every attribute as it was; the
    model's texture list is the stored one (raw pixel data)."""
    NAME = "OPENOESIS_material"

    @classmethod
    def read(cls, loader):
        doc = loader.doc
        ext = doc.get("extensions")
        root = ext.get(cls.NAME) if isinstance(ext, dict) else None
        mats = doc.get("materials") if isinstance(doc.get("materials"), list) else []
        matExt = [m.get("extensions", {}).get(cls.NAME) if isinstance(m, dict) and isinstance(m.get("extensions"), dict)
                  else None for m in mats]
        matExt = [m if isinstance(m, dict) and isinstance(m.get("attributes"), dict) else None for m in matExt]
        if not isinstance(root, dict) and not any(m is not None for m in matExt):
            used = doc.get("extensionsUsed")
            # primitives may still carry lightmaps
            return cls(loader, {}, []) if isinstance(used, list) and cls.NAME in used else None
        return cls(loader, root if isinstance(root, dict) else {}, matExt)

    def __init__(self, loader, root, matExt):
        self.loader = loader
        from openoesis import plugin

        texExt = root.get("textures") if isinstance(root.get("textures"), list) else []
        dec = plugin.MaterialDecoder(texExt, matExt, data=self.data)
        self.textures, self.materials = dec.textures, dec.materials
        self.allMaterials = bool(matExt) and all(m is not None for m in dec.matEntries)
        self.listed, self.passOnly = dec.listed, dec.passOnly

    def lists(self, textures, materials):
        """The model's texture and material lists: the stored textures, then any the standard
        materials use; the materials without the pass-only ones."""
        tex = [t for t, listed in zip(self.textures, self.listed) if t is not None and listed]
        mats = [m for i, m in enumerate(materials) if not (i < len(self.passOnly) and self.passOnly[i])]
        return tex + textures, mats

    @classmethod
    def lightmap(cls, prim):
        ext = prim.get("extensions")
        e = ext.get(cls.NAME) if isinstance(ext, dict) else None
        lm = e.get("lightmap") if isinstance(e, dict) else None
        return lm if isinstance(lm, str) else ""

    def data(self, v):
        view = self.loader.viewData(_int(v.get("bufferView"), -1))
        if view is None:
            return b""
        buf, off, length = view
        return bytes(buf[off:off + length])


def _uvFlag(flags, bit, on):
    flags &= ~bit
    return flags | bit if on else flags


def _normalize(v):
    n = np.sqrt((v * v).sum(axis=1))
    return np.where(n[:, None] != 0.0, v / np.where(n == 0.0, 1.0, n)[:, None], v).astype(np.float32)


def _glQuat(q):
    """glTF rotation -> Noesis quaternion: Math_QuatToMat(transposed) then Math_MatToQuat."""
    m = _quatToMat(q, 1)
    m[9:12] = [0.0, 0.0, 0.0]
    return tuple(_matToQuat(m))


def _glQuats(q):
    """_glQuat of every row of an (n, 4) array at once, with the engine's float32 operations in
    its order (Math_QuatToMat transposed, then Math_MatToQuat with normalized axes). Long
    animations have millions of rotation keys."""
    q = np.asarray(q, np.float32).reshape(-1, 4)
    x, y, z, w = q[:, 0], q[:, 1], q[:, 2], q[:, 3]
    z2, y2 = z + z, y + y
    xx2, wx2, yz2 = x * (x + x), w * (x + x), y * z2
    m = np.empty((len(q), 9), np.float32)
    m[:, 0] = 1.0 - (z * z2 + y * y2)
    m[:, 1] = x * y2 - w * z2
    m[:, 2] = w * y2 + x * z2
    m[:, 3] = w * z2 + x * y2
    m[:, 4] = 1.0 - (z * z2 + xx2)
    m[:, 5] = yz2 - wx2
    m[:, 6] = x * z2 - w * y2
    m[:, 7] = wx2 + yz2
    m[:, 8] = 1.0 - (y * y2 + xx2)
    for r in range(0, 9, 3):  # norm_rows (a zero row is left as it is)
        a, b, c = m[:, r], m[:, r + 1], m[:, r + 2]
        ln = np.sqrt(a * a + b * b + c * c)
        nz = ln != 0
        inv = np.float32(1.0) / np.where(nz, ln, np.float32(1.0))
        m[nz, r:r + 3] = m[nz, r:r + 3] * inv[nz, None]
    out = np.empty((len(q), 4), np.float32)
    with np.errstate(divide="ignore", invalid="ignore"):
        tr = m[:, 4] + m[:, 0] + m[:, 8]
        b0 = ~(tr <= 0)
        b1 = ~b0 & ~((m[:, 0] <= m[:, 4]) | (m[:, 0] <= m[:, 8]))
        b2 = ~b0 & ~b1 & ~(m[:, 4] <= m[:, 8])
        b3 = ~b0 & ~b1 & ~b2
        k = b0
        s = np.float32(0.5) / np.sqrt(tr[k] + np.float32(1.0))
        out[k] = np.stack([(m[k, 5] - m[k, 7]) * s, (m[k, 6] - m[k, 2]) * s, (m[k, 1] - m[k, 3]) * s,
                           np.float32(0.25) / s], 1)
        k = b1
        t = np.sqrt(((m[k, 0] + np.float32(1.0)) - m[k, 4]) - m[k, 8]) * np.float32(2.0)
        out[k] = np.stack([t * np.float32(0.25), (m[k, 3] + m[k, 1]) / t, (m[k, 6] + m[k, 2]) / t,
                           (m[k, 5] - m[k, 7]) / t], 1)
        k = b2
        t = np.sqrt(((m[k, 4] + np.float32(1.0)) - m[k, 0]) - m[k, 8]) * np.float32(2.0)
        out[k] = np.stack([(m[k, 3] + m[k, 1]) / t, t * np.float32(0.25), (m[k, 7] + m[k, 5]) / t,
                           (m[k, 6] - m[k, 2]) / t], 1)
        k = b3
        t = np.sqrt(((m[k, 8] + np.float32(1.0)) - m[k, 0]) - m[k, 4]) * np.float32(2.0)
        out[k] = np.stack([(m[k, 6] + m[k, 2]) / t, (m[k, 7] + m[k, 5]) / t, t * np.float32(0.25),
                           (m[k, 1] - m[k, 3]) / t], 1)
    return out

