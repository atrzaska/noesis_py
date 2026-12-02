"""The glTF writer of noesis_misc.dll (18018c770 and its helpers), for fmt_gltf.

The JSON is emitted the way Noesis does it: 4-space indentation, one value per line, floats
printed with "%.64f" and trailing zeros stripped. Geometry, skin and animation data go to
"<name>0.bin", textures to "<name>0_texNN.png" next to the output file.

noesis_py: openoesis' writer unchanged except that the .glb's embedded PNGs come from
rapi.imageWritePNGBuffer directly (what openoesis' bundled fmt_png.encode calls; noesis_py has
no fmt_png); plugin.gltfDecompose / gltfReduceKeys are numpy ports of openoesis' Rust giving
the same float32 results.
"""
import json as _json
import math
import os

import numpy as np

import noesis
import rapi
import inc_noesis as N
from openoesis import plugin

import fmt_gltf as G

GL_ARRAY_BUFFER, GL_ELEMENT_ARRAY_BUFFER = 34962, 34963
GL_LINEAR_MIPMAP_LINEAR = 0x2703
TARGETS = (GL_ELEMENT_ARRAY_BUFFER, GL_ARRAY_BUFFER, 0, 0, 0, 0)
FLOAT, USHORT, UINT = 0x1406, 0x1403, 0x1405
CAT_INDICES, CAT_VERTEX, CAT_SKIN, CAT_ANIM = 0, 1, 2, 3
CAT_IMAGE = 4  # openoesis extension: embedded .glb images
CAT_RAW = 5  # openoesis extension: OPENOESIS_material binary data
TYPE_NAMES = {2: "VEC2", 3: "VEC3", 4: "VEC4", 9: "MAT3", 16: "MAT4"}

# material flags
TWOSIDED, SORT01, PBR_SPEC, PBR_METAL, IR_RG = 0x2, 0x40, 0x8000, 0x10000, 0x80000
NORMAL_UV1, SPEC_UV1, FORCESELFSORT, DIFFUSE_UV1 = 0x2000000, 0x4000000, 0x10000000, 0x40000000
NMAPSWAPRA, NORMALMAP_FLIPY, NORMALMAP_NODERZ = 0x1, 0x20000, 0x40000
PBR_ANY = PBR_SPEC | PBR_METAL | IR_RG
OCCL_UV1, OCCL_ISLM, OCCL_BLUE, DECAL, BLEND_MAX = 0x10, 0x20, 0x40, 0x100, 0x8000

TEX_DIFFUSE, TEX_NORMAL, TEX_SPEC, TEX_EMISSIVE, TEX_LIGHTMAP = 0, 1, 2, 3, 4


def _fmtFloat(v):
    """FUN_18018ac80: "%.64f" of the float, trailing zeros removed down to one decimal."""
    s = "%.64f" % float(np.float32(v))
    i = len(s) - 1
    while i > 0 and s[i - 1] != "." and s[i] == "0":
        i -= 1
    return s[:i + 1]


class Float(float):
    pass


class Raw(str):
    """A value written as is (true)."""


class Exact(float):
    """A float written with Python's shortest exact form (OPENOESIS_material), not as float32."""


class Text(str):
    """A string written JSON-escaped (OPENOESIS_material); Noesis writes names unescaped."""


class _Json:
    """Serializes nested dicts/lists the way Noesis' emitter lays them out."""

    def __init__(self):
        self.out = []

    def dump(self, doc):
        self.out.append("{\n")
        self.members(doc, 1)
        self.out.append("}\n")
        return "".join(self.out)

    def value(self, v):
        if isinstance(v, Raw):
            return str(v)
        if isinstance(v, Text):
            return _json.dumps(str(v))
        if isinstance(v, Exact):
            return repr(float(v))
        if v is None:
            return "null"
        if isinstance(v, str):
            return '"%s"' % v
        if isinstance(v, (Float, float, np.floating)):
            return _fmtFloat(v)
        if isinstance(v, bool):
            return "true" if v else "false"
        return "%i" % int(v)

    def members(self, d, level):
        items = list(d.items())
        for i, (k, v) in enumerate(items):
            self.item('"%s": ' % k, v, level, i == len(items) - 1)

    def item(self, prefix, v, level, last):
        ind = "    " * level
        comma = "" if last else ","
        if isinstance(v, dict):
            self.out.append("%s%s{\n" % (ind, prefix))
            self.members(v, level + 1)
            self.out.append("%s}%s\n" % (ind, comma))
        elif isinstance(v, list):
            self.out.append("%s%s[\n" % (ind, prefix))
            for j, e in enumerate(v):
                self.item("", e, level + 1, j == len(v) - 1)
            self.out.append("%s]%s\n" % (ind, comma))
        else:
            self.out.append("%s%s%s%s\n" % (ind, prefix, self.value(v), comma))


class _Item:
    """A buffer item (0x29 bytes in Noesis): data for one accessor."""
    __slots__ = ("data", "comps", "category", "count", "componentType", "view", "offset")

    def __init__(self, data, comps, category, componentType):
        self.data = np.ascontiguousarray(data)
        self.comps = comps
        self.category = category
        self.count = self.data.shape[0] if self.data.ndim > 1 else len(self.data) // comps
        self.componentType = componentType
        self.view = -1
        self.offset = 0


def _vec(m, i):
    return m[i * 3:i * 3 + 3]


def _decompose(m):
    """Translation, rotation and scale of a Noesis matrix as the writer derives them: the
    rotation from the transposed matrix (Math_MatToQuat), the scale from its row lengths."""
    t = G._transpose(m)
    q = G._matToQuat(t)
    s = [float(np.float32(math.sqrt(float(np.float32(t[r * 3] * t[r * 3] + t[r * 3 + 1] * t[r * 3 + 1] + t[r * 3 + 2] * t[r * 3 + 2])))))
         for r in range(3)]
    return [float(v) for v in t[9:12]], q, s


class _Writer:
    def __init__(self, mdl, anims, outPath, glb=False):
        self.glb = glb  # openoesis extension: binary container, see writeGlb
        self.images = []  # (bufferView placeholder item index, png bytes) when embedding
        self.rawRefs = []  # OPENOESIS_material data references, bufferView set by layoutBuffers
        self.mdl = mdl
        self.anims = anims
        self.outPath = outPath
        self.items = []
        self.log = noesis.logOutput

    # --- helpers

    def addItem(self, item):
        self.items.append(item)
        return len(self.items) - 1

    def bones(self):
        if self.mdl is not None:
            return list(self.mdl.bones or [])
        return list(self.anims[0].bones) if self.anims else []

    def write(self, bs):
        outPath = self.outPath
        directory = os.path.dirname(outPath)
        stem = os.path.splitext(os.path.basename(outPath))[0]
        self.binName = "%s0.bin" % stem
        self.directory = directory
        self.stem = stem
        transcene = G._opt(G.OPT_TRANSCENE)
        self.sceneT = list(G.IDENTITY)  # Noesis_GetPreviewAngleTransform: no preview angles here
        leftHanded = plugin.leftHandedPreference()  # Noesis_GetLeftHandedPreference

        bones = self.bones()
        numBones = len(bones)
        boneWorld = [G._flat(b.getMatrix()) for b in bones]
        byIndex = {b.index: i for i, b in enumerate(bones)}
        byName = {b.name.lower(): i for i, b in enumerate(bones)}
        parents = []
        for b in bones:
            p = -1
            if getattr(b, "parentIndex", -1) is not None and b.parentIndex >= 0:
                p = byIndex.get(b.parentIndex, -1)
            elif b.parentName:
                p = byName.get(b.parentName.lower(), -1)
            parents.append(p)

        animSeqs = self.animSequences(bones)
        if animSeqs is False:
            return 0

        meshes = list(self.mdl.meshes) if self.mdl is not None else []
        mats = self.mdl.modelMats if self.mdl is not None else None
        matList = list(mats.matList) if mats is not None and mats.matList else []
        haveMats = bool(matList)
        matIndex = {}
        for i, m in enumerate(matList):
            matIndex.setdefault(m.name, i)
        self.ext = None if G._opt(G.OPT_NOOPENOESIS) else _OpenoesisMaterial(self)
        self.meshData = [self.meshArrays(m) for m in meshes]
        meshMat = [matIndex.get(m.matName, -1) for m in meshes]
        groups = self.groupMeshes(meshes, meshMat, matList)
        numGroups = len(groups)

        # skin joints: bones in order of first use by any vertex weight slot
        skinned = False
        joints, jointOf = [], {}
        if numBones:
            for d in self.meshData:
                if d["joints"] is not None:
                    skinned = True
                    for b in d["joints"].ravel().tolist():
                        b = b if b >= 0 else 0
                        if b not in jointOf:
                            jointOf[b] = len(joints)
                            joints.append(b)

        doc = {"asset": {"generator": "Noesis", "version": "2.0"}, "scene": 0}
        sceneNodes = list(range(numGroups)) + [numGroups + i for i in range(numBones) if parents[i] < 0]
        scene = {}
        usesNoesisExt = False
        if not G._opt(G.OPT_NONOEEX) and (transcene or leftHanded):
            ni = {}
            if transcene:
                ni["sceneTransform"] = [Float(v) for v in G._toGL(self.sceneT)]
            if leftHanded:
                ni["wantLeftHanded"] = Raw("true")
            scene["extensions"] = {"NOESIS_extendedInformation": ni}
            usesNoesisExt = True
        scene["nodes"] = sceneNodes
        doc["scenes"] = [scene]

        nodes = []
        for g, (name, _) in enumerate(groups):
            node = {"name": "%s%s%04i" % (name if name is not None else "mesh", G.MESHNODE_TAG, g),
                    "translation": [Float(0.0)] * 3, "rotation": [Float(0.0)] * 3 + [Float(1.0)],
                    "scale": [Float(1.0)] * 3, "mesh": g}
            if skinned:
                node["skin"] = 0
            nodes.append(node)
        children = [[] for _ in range(numBones)]
        for i in range(numBones):
            if parents[i] >= 0:
                children[parents[i]].append(numGroups + i)
        self.bindTRS = []
        for i, b in enumerate(bones):
            node = {}
            if b.name:
                node["name"] = b.name
            if parents[i] >= 0:
                local = G._mmul(G._inverse(boneWorld[parents[i]]), boneWorld[i])
            else:
                local = list(boneWorld[i])
                if transcene:
                    local = G._mmul(self.sceneT, local)
            if children[i]:
                node["children"] = children[i]
            t, q, s = _decompose(local)
            node["translation"] = [Float(v) for v in t]
            node["rotation"] = [Float(v) for v in q]
            node["scale"] = [Float(v) for v in s]
            self.bindTRS.append((t, q, s))
            nodes.append(node)
        doc["nodes"] = nodes

        if numGroups:
            doc["meshes"] = [self.writeMesh(g, name, idxs, meshMat if haveMats else None, skinned, jointOf, transcene)
                             for g, (name, idxs) in enumerate(groups)]
            if skinned:
                ibms = []
                for b in joints:
                    w = boneWorld[b]
                    if transcene:
                        w = G._mmul(self.sceneT, w)
                    ibms.append(G._toGL(G._inverse(w)))
                acc = self.addItem(_Item(np.array(ibms, np.float32).reshape(-1, 16), 16, CAT_SKIN, FLOAT))
                doc["skins"] = [{"inverseBindMatrices": acc, "joints": [numGroups + b for b in joints]}]

        if animSeqs and len(self.bindTRS) == numBones:
            doc["animations"] = [self.writeAnim(seq, numGroups, numBones, parents, transcene) for seq in animSeqs]

        usesGloss = False
        self.texEntries = []
        # openoesis extension: standard KHR material extensions the materials use (_khrMaterial)
        self.khrUsed = set()
        if haveMats:
            self.texList = self.textureList(mats)
            out = []
            for i, mat in enumerate(matList):
                mj, gloss, noe = self.writeMaterial(i, mat)
                usesGloss |= gloss
                usesNoesisExt |= noe
                out.append(mj)
            if self.ext is not None:
                self.ext.addMaterials(out, matList, list(mats.texList or []))
            doc["materials"] = out
        if self.texEntries:
            self.writeTextures(doc)
        if self.ext is not None:
            self.ext.writeFaceImages(doc)

        binData = self.layoutBuffers(doc)
        if binData:
            doc["buffers"] = [{"byteLength": len(binData)} if self.glb else
                              {"byteLength": len(binData), "uri": self.binName}]
        rootExt = self.ext.root() if self.ext is not None else None
        if rootExt is not None:
            doc["extensions"] = {_OpenoesisMaterial.NAME: rootExt}
        if usesGloss or usesNoesisExt or self.khrUsed or (self.ext is not None and self.ext.used):
            used = []
            if usesGloss:
                used.append("KHR_materials_pbrSpecularGlossiness")
            used += sorted(self.khrUsed)
            if usesNoesisExt:
                used.append("NOESIS_extendedInformation")
            if self.ext is not None and self.ext.used:
                used.append(_OpenoesisMaterial.NAME)
            doc["extensionsUsed"] = used

        text = _Json().dump(doc).encode("utf-8")
        if self.glb:
            bs.writeBytes(_glbContainer(text, binData))
            return 1
        bs.writeBytes(text)
        if binData:
            self.log("Writing glTF buffer: %s\n" % self.binName)
            try:
                with open(os.path.join(directory, self.binName), "wb") as f:
                    f.write(binData)
            except OSError:
                self.log("Error: Failed to write buffer file.\n")
        return 1

    # --- meshes

    def meshArrays(self, mesh):
        from openoesis import plugin

        a = plugin.meshArrays(mesh)
        pos = a["positions"]
        n = 0 if pos is None else len(pos)
        tris = a["triangles"]
        d = {"name": mesh.name, "source": getattr(mesh, "sourceName", None) or None, "n": n,
             "positions": pos, "normals": a["normals"], "tangents": a["tangents"], "uvs": a["uvs"],
             "uvs1": a["uvs1"], "uvx": a["uvx"], "colors": a["colors"], "triangles": tris,
             "joints": None, "weights": None, "lightmap": getattr(mesh, "lmMatName", None) or ""}
        idx, wts = a["boneIndices"], a["boneWeights"]
        if idx is not None and wts is not None and len(idx):
            # NMSHAREDFL_FLATWEIGHTS_FORCE4: four weights per vertex
            k = min(idx.shape[1], wts.shape[1])
            j4 = np.zeros((n, 4), np.int32)
            w4 = np.zeros((n, 4), np.float32)
            j4[:, :min(k, 4)] = idx[:, :min(k, 4)]
            w4[:, :min(k, 4)] = wts[:, :min(k, 4)]
            d["joints"], d["weights"] = j4, w4
        return d

    def groupMeshes(self, meshes, meshMat, matList):
        disc = G._opt(G.OPT_DISCNOREN)

        def discarded(i):
            m = meshMat[i]
            return disc and 0 <= m < len(matList) and bool(getattr(matList[m], "skipRender", 0))

        arg = G._optArg(G.OPT_MESHGROUP)
        mode = G._atoi(arg) if arg is not None else 1
        if mode < 1:
            return [(meshes[i].name, [i]) for i in range(len(meshes)) if not discarded(i)]
        if mode == 1:
            useSource = any(d["source"] is not None for d in self.meshData)
            groups = []
            for i, d in enumerate(self.meshData):
                if discarded(i):
                    continue
                key = d["source"] if useSource else d["name"]
                for g in groups:
                    if g[0] == key:
                        g[1].append(i)
                        break
                else:
                    groups.append((key, [i]))
            return groups
        return [("meshes", [i for i in range(len(meshes)) if not discarded(i)])]

    def writeMesh(self, g, name, idxs, meshMat, skinned, jointOf, transcene):
        prims = []
        for i in idxs:
            d = self.meshData[i]
            n = d["n"]
            tris = d["triangles"]
            # indices are written as unsigned shorts (the low 16 bits of each index)
            ind = self.addItem(_Item((tris.astype(np.uint32) & 0xFFFF).astype(np.uint16), 1, CAT_INDICES, USHORT))
            attrs = {}
            pos = d["positions"]
            nrm, tan = d["normals"], d["tangents"]
            if transcene:
                pos = _transformPoints(self.sceneT, pos)
                if nrm is not None:
                    nrm = _transformNormals(self.sceneT, nrm)
                if tan is not None:
                    t3 = _transformNormals(self.sceneT, tan[:, :3])
                    tan = np.concatenate([t3, tan[:, 3:4]], axis=1)
            attrs["POSITION"] = self.addItem(_Item(pos.astype(np.float32), 3, CAT_VERTEX, FLOAT))
            if nrm is not None:
                attrs["NORMAL"] = self.addItem(_Item(nrm.astype(np.float32), 3, CAT_VERTEX, FLOAT))
            if tan is not None:
                attrs["TANGENT"] = self.addItem(_Item(tan.astype(np.float32), 4, CAT_VERTEX, FLOAT))
            if d["uvs"] is not None:
                attrs["TEXCOORD_0"] = self.addItem(_Item(d["uvs"].astype(np.float32), 2, CAT_VERTEX, FLOAT))
            if d["uvs1"] is not None:
                attrs["TEXCOORD_1"] = self.addItem(_Item(d["uvs1"].astype(np.float32), 2, CAT_VERTEX, FLOAT))
            for k, u in enumerate(d["uvx"]):
                if u is not None:
                    attrs["TEXCOORD_%i" % (k + 2)] = self.addItem(_Item(u.astype(np.float32), 2, CAT_VERTEX, FLOAT))
            if d["colors"] is not None:
                attrs["COLOR_0"] = self.addItem(_Item(d["colors"].astype(np.float32), 4, CAT_VERTEX, FLOAT))
            if skinned and d["joints"] is not None:
                j = d["joints"]
                remap = np.array([jointOf.get(b if b >= 0 else 0, 0) for b in range(int(j.max()) + 1 if j.size else 1)], np.int64)
                jj = np.where(d["weights"] == 0.0, 0, np.where(j < 0, 0, remap[np.clip(j, 0, len(remap) - 1)]))
                attrs["JOINTS_0"] = self.addItem(_Item(jj.astype(np.uint16), 4, CAT_VERTEX, USHORT))
                attrs["WEIGHTS_0"] = self.addItem(_Item(d["weights"].astype(np.float32), 4, CAT_VERTEX, FLOAT))
            prim = {"attributes": attrs, "indices": ind}
            if meshMat is not None and meshMat[i] >= 0:
                prim["material"] = meshMat[i]
            prim["mode"] = 4
            if self.ext is not None and d["lightmap"]:
                prim["extensions"] = {_OpenoesisMaterial.NAME: self.ext.primitive(d["lightmap"])}
            prims.append(prim)
        return {"primitives": prims, "name": name if name is not None else "mesh%04i" % g}

    # --- animations

    def animSequences(self, bones):
        """[(name, frames, fps)] with frames a (numFrames, numBones, 12) local matrix array, [] when
        there is nothing to write, False on a bone count mismatch."""
        if not self.anims:
            return []
        seqs = []
        for anim in self.anims:
            if len(anim.bones) != len(bones):
                self.log("Error: Anim and model mismatch, aborting export.\n")
                return False
            frames = _animFrames(anim, bones)
            if frames is None or not len(frames):
                continue
            seqs.append([anim.name, frames, float(anim.frameRate)])
        if not seqs:
            return []
        if G._opt(G.OPT_ONEANIM) and len(seqs) > 1:
            seqs = [["default_sequence", np.concatenate([s[1] for s in seqs]), seqs[0][2]]]
        return seqs

    def writeAnim(self, seq, numGroups, numBones, parents, transcene):
        name, frames, fps = seq
        rate = G._animRate()
        if rate > 0.0:
            fps = rate
        fps = max(fps, 0.0001)
        from openoesis import plugin

        count = len(frames)
        times = (np.arange(count, dtype=np.float64) * (1.0 / fps)).astype(np.float32)
        reduce = not G._opt(G.OPT_NOARED)
        if reduce:
            self.log("Performing channel reduction.\n")
        # per bone: (times, values) of the translation, rotation and scale channels; the
        # decomposition and the reduction (the writer's _decompose, FUN_1801939e0/180193bf0) run
        # in openoesis.plugin (openoesis_formats::gltf in openoesis; numpy here), a track at a time
        tracks = []
        for b in range(numBones):
            mats = frames[:, b]
            if transcene and parents[b] < 0:
                mats = [G._mmul(self.sceneT, [float(v) for v in m]) for m in mats]
            mats = np.ascontiguousarray(mats, np.float32)
            trs = np.frombuffer(plugin.gltfDecompose(mats), np.float32).reshape(count, 10)
            channels = []
            for (lo, hi, slerp), bind in zip(((0, 3, False), (3, 7, True), (7, 10, False)), self.bindTRS[b]):
                t, v = times, np.ascontiguousarray(trs[:, lo:hi])
                if reduce:
                    kept = np.frombuffer(plugin.gltfReduceKeys(t, v, hi - lo, slerp), np.uint32)
                    t, v = t[kept], v[kept]
                    if len(t) == 1 and _near(v[0], bind):
                        t, v = t[:0], v[:0]
                channels.append((t, v))
            tracks.append(channels)
        if reduce and numBones and all(not len(t) for channels in tracks for t, _ in channels):
            tracks[0][0] = (np.zeros(1, np.float32), np.array([self.bindTRS[0][0]], np.float32))
        out = {}
        if name:
            out["name"] = name
        channels, samplers = [], []
        for b in range(numBones):
            for path, (times, values) in zip(("translation", "rotation", "scale"), tracks[b]):
                if not len(times):
                    continue
                inp = self.addItem(_Item(times, 1, CAT_ANIM, FLOAT))
                outp = self.addItem(_Item(values, values.shape[1], CAT_ANIM, FLOAT))
                channels.append({"sampler": len(samplers), "target": {"node": numGroups + b, "path": path}})
                samplers.append({"input": inp, "interpolation": "LINEAR", "output": outp})
        out["channels"] = channels
        if samplers:
            out["samplers"] = samplers
        return out

    # --- materials and textures

    def textureList(self, mats):
        """The model's textures plus any a material names that can be loaded from disk, as
        Noesis_LoadTexturesForModelEx makes them available."""
        texList = list(mats.texList or [])
        names = {t.name.lower() for t in texList if t.name}
        directory = os.path.dirname(rapi.getInputName()) if rapi.getInputName() else ""
        for mat in mats.matList:
            for attr in ("texName", "nrmTexName", "specTexName", "occlTexName"):
                name = getattr(mat, attr, None)
                if name and name.lower() not in names and directory:
                    t = rapi.loadExternalTex(name)
                    if t is not None:
                        texList.append(t)
                        names.add(name.lower())
        return texList

    def texIndex(self, name):
        if not name:
            return -1
        low = name.lower()
        for i, t in enumerate(self.texList):
            if t.name and t.name.lower() == low:
                return i
        return -1

    def registerTex(self, texIdx, kind, matIdx):
        """FUN_18018bc80: the texture entry for (texture, kind), shared where Noesis shares it."""
        if texIdx < 0:
            return -1
        processed = kind in (TEX_SPEC, TEX_LIGHTMAP)
        for i, e in enumerate(self.texEntries):
            if e["tex"] == texIdx:
                if not processed or e["kind"] == kind or e["kind"] in (TEX_SPEC, TEX_LIGHTMAP):
                    return i
        if texIdx >= len(self.texList):
            return -1
        self.texEntries.append({"tex": texIdx, "kind": kind, "mat": matIdx, "pixels": None, "opaque": None})
        return len(self.texEntries) - 1

    def writeMaterial(self, i, mat):
        flags = int(getattr(mat, "flags", 0) or 0)
        flags2 = int(getattr(mat, "flags2", 0) or 0)
        diffuse = tuple(getattr(mat, "diffuseColor", (1.0, 1.0, 1.0, 1.0)))
        specular = tuple(getattr(mat, "specularColor", (1.0, 1.0, 1.0, 32.0)))
        roughScale = float(getattr(mat, "roughnessScale", 1.0))
        roughBias = float(getattr(mat, "roughnessBias", 0.0))
        metalScale = float(getattr(mat, "metalScale", 1.0))
        metalBias = float(getattr(mat, "metalBias", 0.0))
        anisoScale = float(getattr(mat, "anisoScale", 0.0))
        occlScale = float(getattr(mat, "occlScale", 1.0))
        envColor = tuple(getattr(mat, "envColor", (1.0, 1.0, 1.0, 0.8)))
        alphaTest = float(getattr(mat, "alphaTest", 0.0))
        noDefaultBlend = not getattr(mat, "defaultBlend", 1)
        blend = _blendPair(mat)
        nextPass = getattr(mat, "nextPass", None)

        diffuseTex = self.registerTex(self.texIndex(getattr(mat, "texName", "")), TEX_DIFFUSE, i)
        normalTex = self.registerTex(self.texIndex(getattr(mat, "nrmTexName", "")), TEX_NORMAL, i)
        specTex = self.registerTex(self.texIndex(getattr(mat, "specTexName", "")), TEX_SPEC, i) if flags & PBR_ANY else -1
        occlTex = -1
        if flags & PBR_ANY and not flags2 & OCCL_BLUE:
            occlTex = self.registerTex(self.texIndex(getattr(mat, "occlTexName", "")), TEX_SPEC, i)

        metalMin = 0.0 if G._opt(G.OPT_NOMETALHACK) else 0.001
        metal = max(metalScale, metalMin) if flags & PBR_METAL else 0.0
        metal = float(np.float32(metal))
        noMetal = G._opt(G.OPT_NOMETALHACK) and metal <= 0.0
        rough = roughScale if flags & PBR_METAL and not noMetal else 1.0

        out = {}
        pbr = {}
        if diffuseTex >= 0:
            info = {"index": diffuseTex}
            if flags & DIFFUSE_UV1:
                info["texCoord"] = 1
            pbr["baseColorTexture"] = info
        if any(np.float32(c) != 1.0 for c in diffuse[:4]):
            pbr["baseColorFactor"] = [Float(c) for c in diffuse[:4]]
        if specTex >= 0 and roughScale >= 0.0:
            self.processTex(specTex, mat)
            info = {"index": specTex}
            if flags & SPEC_UV1:
                info["texCoord"] = 1
            pbr["metallicRoughnessTexture"] = info
        if np.float32(rough) != 1.0 and rough >= 0.0:
            pbr["roughnessFactor"] = Float(rough)
        if np.float32(metal) != 1.0:
            pbr["metallicFactor"] = Float(metal)
        out["pbrMetallicRoughness"] = pbr
        if normalTex >= 0:
            self.processTex(normalTex, mat)
            info = {"index": normalTex}
            if flags & NORMAL_UV1:
                info["texCoord"] = 1
            out["normalTexture"] = info
        lightmapOccl = False
        if occlTex < 0:
            if nextPass is not None and _blendPair(nextPass) == (1, 3):
                t = self.registerTex(self.texIndex(getattr(nextPass, "texName", "")), TEX_LIGHTMAP, i)
                if t >= 0:
                    self.processTex(t, mat)
                    info = {"index": t}
                    if int(getattr(nextPass, "flags", 0) or 0) & DIFFUSE_UV1:
                        info["texCoord"] = 1
                    out["occlusionTexture"] = info
                    lightmapOccl = True
        else:
            self.processTex(occlTex, mat)
            info = {"index": occlTex}
            if flags2 & OCCL_UV1:
                info["texCoord"] = 1
            if np.float32(occlScale) != 1.0:
                info["strength"] = Float(occlScale)
            out["occlusionTexture"] = info
            lightmapOccl = bool(flags2 & OCCL_ISLM)
        if nextPass is not None and _blendPair(nextPass) == (2, 2) \
                and not int(getattr(nextPass, "flags2", 0) or 0) & BLEND_MAX:
            t = self.registerTex(self.texIndex(getattr(nextPass, "texName", "")), TEX_EMISSIVE, i)
            if t >= 0:
                info = {"index": t}
                if int(getattr(nextPass, "flags", 0) or 0) & DIFFUSE_UV1:
                    info["texCoord"] = 1
                out["emissiveTexture"] = info
                out["emissiveFactor"] = [Float(c) for c in tuple(getattr(nextPass, "diffuseColor", (1.0, 1.0, 1.0, 1.0)))[:3]]
        maskedDefault = False
        if blend == (noesis.NOEBLEND_SRC_ALPHA, noesis.NOEBLEND_ONE_MINUS_SRC_ALPHA):
            out["alphaMode"] = "BLEND"
        elif (not noDefaultBlend or alphaTest != 0.0) and alphaTest < 1.0 and diffuseTex >= 0:
            if not self.texOpaque(diffuseTex):
                out["alphaMode"] = "MASK"
                out["alphaCutoff"] = Float(alphaTest if alphaTest != 0.0 else 0.2)
                maskedDefault = not noDefaultBlend
        if self.ext is not None and self.ext.blended(blend, diffuse, noDefaultBlend):
            # openoesis extension: any blend is BLEND for other tools (Noesis: only alpha blending)
            out.pop("alphaCutoff", None)
            out["alphaMode"] = "BLEND"
            maskedDefault = False
        if flags & TWOSIDED:
            out["doubleSided"] = Raw("true")

        gloss = not G._opt(G.OPT_NOGLOSS) and flags & PBR_ANY and not flags & PBR_METAL
        aniso = anisoScale > 0.0
        roughB = roughBias != 0.0 and roughScale >= 0.0
        metalB = metalBias != 0.0 and metalScale >= 0.0
        sortHint = 2 if flags & FORCESELFSORT else (1 if flags & SORT01 else 0)
        decal = 1 if flags2 & DECAL else 0
        env = any(np.float32(c) != 1.0 for c in envColor[:3])
        noe = not G._opt(G.OPT_NONOEEX) and (aniso or roughB or metalB or sortHint or decal or env or maskedDefault or lightmapOccl)
        if gloss or noe:
            ext = {}
            if gloss:
                sg = {"specularFactor": [Float(c) for c in specular[:3]],
                      "glossinessFactor": Float(1.0 - abs(np.float32(roughScale)))}
                if specTex >= 0 and roughScale < 0.0:
                    info = {"index": specTex}
                    if flags & SPEC_UV1:
                        info["texCoord"] = 1
                    sg["specularGlossinessTexture"] = info
                ext["KHR_materials_pbrSpecularGlossiness"] = sg
            if noe:
                ni = {}
                if aniso:
                    ni["specAnisoFactor"] = Float(anisoScale)
                    ni["specAnisoAngle"] = Float(getattr(mat, "anisoAngle", 0.0))
                if roughB:
                    ni["roughnessBias"] = Float(roughBias)
                if metalB:
                    ni["metallicBias"] = Float(metalBias)
                if sortHint:
                    ni["sortHint"] = sortHint
                if decal:
                    ni["decalFlag"] = decal
                if env:
                    ni["envFactor"] = [Float(c) for c in envColor[:3]]
                if maskedDefault:
                    ni["maskedDefaultBlend"] = Raw("true")
                if lightmapOccl:
                    ni["occlusionIsLightmap"] = Raw("true")
                ext["NOESIS_extendedInformation"] = ni
            out["extensions"] = ext
        if self.ext is not None:
            self.khrMaterial(i, mat, out, pbr, flags, specular)
        out["name"] = mat.name if mat.name else "material_%04i" % i
        return out, bool(gloss), bool(noe)

    def khrMaterial(self, i, mat, out, pbr, flags, specular):
        """openoesis extension (with OPENOESIS_material; off with -gltfnoopenoesis): what other
        tools can show of a material, in standard glTF:
        - a Phong material (no NMATFLAG_PBR_*): metallic 0, roughness from the specular exponent
          n as GGX alpha = sqrt(2 / (n + 2)), roughness = sqrt(alpha), and its specular map and
          colour as KHR_materials_specular (specularColorTexture, specularColorFactor; glTF scales
          them by its dielectric F0 of 0.04, so a white map is ordinary dielectric specular);
        - disableLighting: KHR_materials_unlit;
        - an emissive factor above 1: scaled to 1 with KHR_materials_emissive_strength.
        Environment maps and blend factors other than alpha blending have no glTF equivalent and
        stay in OPENOESIS_material."""
        ext = out.get("extensions") or {}
        if getattr(mat, "disableLighting", 0):
            ext["KHR_materials_unlit"] = {}
        elif not flags & PBR_ANY:
            n = float(specular[3]) if len(specular) > 3 else 0.0
            if n > 0.0:
                pbr["roughnessFactor"] = Float(math.sqrt(math.sqrt(2.0 / (n + 2.0))))
            spec = {}
            specTex = self.registerTex(self.texIndex(getattr(mat, "specTexName", "")), TEX_DIFFUSE, i)
            if specTex >= 0:
                info = {"index": specTex}
                if flags & SPEC_UV1:
                    info["texCoord"] = 1
                spec["specularColorTexture"] = info
            if any(np.float32(c) != 1.0 for c in specular[:3]):
                spec["specularColorFactor"] = [Float(max(0.0, c)) for c in specular[:3]]
            if spec:
                ext["KHR_materials_specular"] = spec
        ef = out.get("emissiveFactor")
        if ef is not None:
            peak = max(float(c) for c in ef)
            if peak > 1.0:
                out["emissiveFactor"] = [Float(float(c) / peak) for c in ef]
                ext["KHR_materials_emissive_strength"] = {"emissiveStrength": Float(peak)}
        for name in ext:
            if name.startswith("KHR_") and name != "KHR_materials_pbrSpecularGlossiness":
                self.khrUsed.add(name)
        if ext:
            out["extensions"] = ext

    def rgba(self, tex):
        data = _texRGBA(tex)
        return None if data is None else np.frombuffer(bytes(data), np.uint8)[:tex.width * tex.height * 4].reshape(-1, 4)

    def texOpaque(self, entry):
        """FUN_18018b610: no pixel of the texture has alpha below 255."""
        e = self.texEntries[entry]
        if e["opaque"] is None:
            px = self.rgba(self.texList[e["tex"]])
            e["opaque"] = True if px is None else bool((px[:, 3] == 255).all())
        return e["opaque"]

    def processTex(self, entry, mat):
        """FUN_18018b6d0: converts normal maps and spec/metal/roughness maps to glTF's layout."""
        e = self.texEntries[entry]
        if G._opt(G.OPT_NOTEXP) or e["pixels"] is not None:
            return
        flags = int(getattr(mat, "flags", 0) or 0)
        tex = self.texList[e["tex"]]
        if e["kind"] == TEX_NORMAL:
            swapRA = bool(flags & NMAPSWAPRA)
            flipY = bool(flags & NORMALMAP_FLIPY)
            deriveZ = not flags & NORMALMAP_NODERZ
            if not (deriveZ or flipY or swapRA):
                return
            px = self.rgba(tex)
            if px is None:
                return
            out = px.astype(np.float32)
            if flipY:
                g = out[:, 1]
                v = (-((g / 255.0 + g / 255.0) - 1.0) * 0.5 + 0.5) * 255.0
                out[:, 1] = np.floor(np.maximum(np.minimum(v, 255.0), 0.0))
            e["pixels"] = _swizzleNormals(out.astype(np.uint8), swapRA, deriveZ)
            return
        if e["kind"] != TEX_SPEC:
            return
        if not flags & PBR_ANY:
            return
        swizzle = getattr(mat, "specularSwizzle", None)
        sw = None
        if swizzle is not None:
            sw = np.array([[float(v) for v in row] for row in tuple(swizzle)], np.float32).reshape(4, 4)
        if not flags & (PBR_METAL | IR_RG) and sw is None:
            return
        if sw is not None:
            f = sw.ravel()
            if flags & IR_RG:
                if f[2] == 1.0 and f[5] == 1.0:
                    return
            elif f[6] == 1.0 and f[13] == 1.0:
                return
        px = self.rgba(tex)
        if px is None:
            return
        c = px.astype(np.float32) / 255.0
        if sw is not None:
            c = c @ sw  # out[c] = sum_r in[r] * m[r][c]
        r, g, b, a = (c[:, k] for k in range(4))
        out = np.empty((len(c), 4), np.uint8)
        clamp = lambda v: np.minimum(v, 255.0).astype(np.int64).astype(np.uint8)
        if not flags & (PBR_METAL | IR_RG):
            out[:, 0], out[:, 1], out[:, 2], out[:, 3] = clamp(r * 255), clamp(g * 255), clamp(b * 255), clamp(a * 255)
        else:
            out[:, 3] = 255
            out[:, 0] = clamp(b * 255)
            if flags & IR_RG:
                out[:, 2] = clamp(r * 255)
                out[:, 1] = clamp(g * 255)
            else:
                out[:, 2] = clamp(g * 255)
                out[:, 1] = clamp(a * 255)
        e["pixels"] = out

    def writeTextures(self, doc):
        samplers, texOut, images = [], [], []
        for i, e in enumerate(self.texEntries):
            tex = self.texList[e["tex"]]
            s = _sampler(getattr(tex, "flags", 0) or 0)
            if self.ext is not None:
                s = self.ext.sampler(s, tex)
            if s in samplers:
                si = samplers.index(s)
            else:
                si = len(samplers)
                samplers.append(s)
            texOut.append({"sampler": si, "source": i})
        for i, e in enumerate(self.texEntries):
            tex = self.texList[e["tex"]]
            if self.glb:
                images.append(self.embedImage(e, tex, i))
                continue
            base = "%s0_tex%02i" % (self.stem, i)
            path = os.path.join(self.directory, base + ".png")
            if e["pixels"] is not None:
                rgbaTex = N.NoeTexture(tex.name, tex.width, tex.height, e["pixels"].tobytes(), noesis.NOESISTEX_RGBA32)
                ok = noesis.saveImageRGBA(path, rgbaTex)
            else:
                ok = noesis.saveImageRGBA(path, tex)
            if ok:
                uri = os.path.basename(path)
                self.log("Wrote texture: %s\n" % uri)
            else:
                self.log("Error: Failed to export texture, stubbing uri.\n")
                uri = "tex_error_%02i" % i
            images.append({"uri": uri})
        doc["textures"] = texOut
        doc["images"] = images
        if samplers:
            doc["samplers"] = [{"magFilter": s[0], "minFilter": s[1], "wrapS": s[2], "wrapT": s[3]} for s in samplers]

    def embedImage(self, e, tex, i):
        """openoesis extension (.glb): the image as PNG in its own bufferView."""
        rgba = e["pixels"].tobytes() if e["pixels"] is not None else _texRGBA(tex)
        return self.embedRGBA(rgba, tex.width, tex.height, i)

    def embedRGBA(self, rgba, width, height, i):
        png = _encodePng(rgba, width, height) if rgba is not None else None
        if png is None:
            self.log("Error: Failed to export texture, stubbing uri.\n")
            return {"uri": "tex_error_%02i" % i}
        item = _Item(np.frombuffer(png, np.uint8), 1, CAT_IMAGE, 0)
        self.items.append(item)
        image = {"bufferView": item, "mimeType": "image/png"}
        self.images.append(image)
        return image

    # --- buffers

    def layoutBuffers(self, doc):
        """Buffer views: one for all indices, one per vertex attribute (with byteStride), one
        for skin data and one for animation data; each item 4-byte aligned in one buffer."""
        if not self.items:
            return b""
        out = bytearray()
        views = []
        for cat in range(len(TARGETS)):
            view = -1
            for item in self.items:
                if item.category != cat:
                    continue
                if view < 0 or cat in (CAT_VERTEX, CAT_IMAGE, CAT_RAW):
                    views.append({"buffer": 0, "byteOffset": len(out), "byteLength": 0,
                                  "stride": -1, "target": TARGETS[cat]})
                    view = len(views) - 1
                v = views[view]
                raw = item.data.tobytes()
                v["byteLength"] = len(raw) if cat == CAT_RAW else (v["byteLength"] + len(raw) + 3) & ~3
                if cat == CAT_VERTEX:
                    v["stride"] = item.comps * item.data.itemsize
                item.view = view
                item.offset = len(out) - v["byteOffset"]
                out += raw
                out += bytes((-len(out)) % 4)
        for image in self.images:
            image["bufferView"] = image["bufferView"].view
        for ref in self.rawRefs:
            ref["bufferView"] = ref["bufferView"].view
        accessors = []
        for item in self.items:
            if item.category in (CAT_IMAGE, CAT_RAW):
                continue
            a = {"bufferView": item.view, "byteOffset": item.offset, "componentType": item.componentType,
                 "count": item.count}
            vals = item.data.reshape(item.count, item.comps) if item.count else item.data.reshape(0, item.comps)
            if item.count:
                mx, mn = vals.max(axis=0), vals.min(axis=0)
                if item.componentType == FLOAT:
                    a["max"] = [Float(v) for v in mx.tolist()]
                    a["min"] = [Float(v) for v in mn.tolist()]
                else:
                    a["max"] = [int(v) for v in mx.tolist()]
                    a["min"] = [int(v) for v in mn.tolist()]
            a["type"] = TYPE_NAMES.get(item.comps, "SCALAR")
            accessors.append(a)
        doc["accessors"] = accessors
        bvs = []
        for v in views:
            bv = {"buffer": 0, "byteOffset": v["byteOffset"], "byteLength": v["byteLength"]}
            if v["stride"] >= 0:
                bv["byteStride"] = v["stride"]
            if v["target"]:
                bv["target"] = v["target"]
            bvs.append(bv)
        doc["bufferViews"] = bvs
        return bytes(out)


# setBlendMode's GL names (case-insensitive), as NOEBLEND_* values (index + 1)
BLEND_NAMES = ("GL_ZERO", "GL_ONE", "GL_SRC_COLOR", "GL_ONE_MINUS_SRC_COLOR", "GL_SRC_ALPHA",
               "GL_ONE_MINUS_SRC_ALPHA", "GL_DST_ALPHA", "GL_ONE_MINUS_DST_ALPHA", "GL_DST_COLOR",
               "GL_ONE_MINUS_DST_COLOR", "GL_SRC_ALPHA_SATURATE")


def _blendFactor(value):
    """A blendSrc/blendDst value as the NOEBLEND_* value of the engine material NoesisPython
    makes from it: GL names (what setBlendMode documents) or NOEBLEND_* numbers; 0 otherwise."""
    if isinstance(value, bytes):
        value = value.decode("latin-1")
    if isinstance(value, str):
        name = value.strip().upper()
        return BLEND_NAMES.index(name) + 1 if name in BLEND_NAMES else 0
    try:
        value = int(value)
    except (TypeError, ValueError):
        return 0
    return value if 0 <= value <= len(BLEND_NAMES) else 0


def _blendPair(mat):
    return _blendFactor(getattr(mat, "blendSrc", 0)), _blendFactor(getattr(mat, "blendDst", 0))


def _sampler(flags):
    """FUN_18018bc00: GL sampler values from texture flags."""
    filt = G.GL_LINEAR if not flags & noesis.NTEXFLAG_FILTER_NEAREST else G.GL_NEAREST
    if flags & noesis.NTEXFLAG_WRAP_CLAMP:
        ws = G.GL_CLAMP_TO_EDGE
    elif flags & noesis.NTEXFLAG_WRAP_MIRROR_REPEAT:
        ws = G.GL_MIRRORED_REPEAT
    else:
        ws = G.GL_REPEAT
    if not flags & noesis.NTEXFLAG_WRAP_SEP_ST:
        wt = ws
    elif flags & noesis.NTEXFLAG_WRAP_T_CLAMP:
        wt = G.GL_CLAMP_TO_EDGE
    elif flags & noesis.NTEXFLAG_WRAP_T_MIRROR_REPEAT:
        wt = G.GL_MIRRORED_REPEAT
    else:
        wt = G.GL_REPEAT
    return (filt, filt, ws, wt)


def _swizzleNormals(px, swapRA, deriveZ):
    """Noesis_SwizzleNormalPix (engine 180025200) over RGBA pixels."""
    src = px.astype(np.float32)
    x = ((src[:, 3] if swapRA else src[:, 0]) / 255.0 - 0.5) * 2.0
    y = (src[:, 1] / 255.0 - 0.5) * 2.0
    z = (src[:, 2] / 255.0 - 0.5) * 2.0
    if deriveZ:
        d = np.clip(x * x + y * y, 0.0, 1.0)
        z = np.sqrt(1.0 - d)
    ln = np.sqrt(x * x + y * y + z * z)
    s = np.where(ln != 0.0, 1.0 / np.where(ln == 0.0, 1.0, ln), 1.0)
    x, y, z = x * s, y * s, z * s
    out = np.empty_like(px)
    for k, v in enumerate((x, y, z)):
        out[:, k] = np.minimum((v + 1.0) * 0.5 * 255.0, 255.0).astype(np.int64).astype(np.uint8)
    out[:, 3] = 255
    return out


def _transformPoints(m, p):
    r = np.array(m[:9], np.float32).reshape(3, 3)
    return (p @ r.T + np.array(m[9:12], np.float32)).astype(np.float32)


def _transformNormals(m, n):
    r = np.array(m[:9], np.float32).reshape(3, 3)
    v = (n @ r.T).astype(np.float32)
    ln = np.sqrt((v * v).sum(axis=1))
    return np.where(ln[:, None] != 0.0, v / np.where(ln == 0.0, 1.0, ln)[:, None], v).astype(np.float32)


def _near(a, b):
    return all(abs(np.float32(x) - np.float32(y)) <= np.float32(0.001) for x, y in zip(a, b))


def _animFrames(anim, bones):
    """(numFrames, numBones, 12) local bone matrices of a NoeAnim or a NoeKeyFramedAnim."""
    numBones = len(bones)
    if hasattr(anim, "kfBones"):
        return _sampleKeyFramed(anim, bones)
    mats = anim.frameMats
    if not mats or not numBones:
        return None
    n = len(mats) // numBones
    return np.array([G._flat(m) for m in mats[:n * numBones]], np.float32).reshape(n, numBones, 12)


def _sampleKeyFramed(anim, bones):
    """Samples a NoeKeyFramedAnim at its frame rate the way Noesis_AnimFromBonesAndKeyFramedAnim
    counts frames (int(rate * duration + 0.5 with KFANIMFLAG_ROUNDUP) + 1 with
    KFANIMFLAG_PLUSONE); channels without keys keep the bind pose."""
    numBones = len(bones)
    byIndex = {b.index: i for i, b in enumerate(bones)}
    byName = {b.name.lower(): i for i, b in enumerate(bones)}
    world = [G._flat(b.getMatrix()) for b in bones]
    bind = []
    for i, b in enumerate(bones):
        p = byIndex.get(b.parentIndex, -1) if getattr(b, "parentIndex", -1) is not None and b.parentIndex >= 0 else \
            (byName.get(b.parentName.lower(), -1) if b.parentName else -1)
        bind.append(G._mmul(G._inverse(world[p]), world[i]) if p >= 0 else list(world[i]))
    from openoesis import plugin

    # the channels as arrays (plugin.keyArrays), without building NoeKeyFramedValue lists
    tracks = [tuple(plugin.keyArrays(kb, c) for c in ("rotation", "translation", "scale")) for kb in anim.kfBones]
    keyed = [t for kbTracks in tracks for t in kbTracks if t is not None]
    if not keyed:
        return None
    t0, t1 = float(min(t[0].min() for t in keyed)), float(max(t[0].max() for t in keyed))
    fps = float(anim.frameRate)
    count = int(fps * (t1 - t0) + (0.5 if anim.flags & noesis.KFANIMFLAG_ROUNDUP else 0.0))
    if anim.flags & noesis.KFANIMFLAG_PLUSONE:
        count += 1
    count = max(count, 1)
    frames = np.tile(np.array(bind, np.float32)[None], (count, 1, 1))
    for kb, (rotKeys, posKeys, sclKeys) in zip(anim.kfBones, tracks):
        b = kb.boneIndex
        if not 0 <= b < numBones:
            continue
        bm = bind[b]
        rot = [float(v) for v in bm[:9]]
        bs = []
        for r in range(3):
            ln = math.sqrt(sum(x * x for x in rot[r * 3:r * 3 + 3]))
            bs.append(ln)
            if ln:
                rot[r * 3:r * 3 + 3] = [x / ln for x in rot[r * 3:r * 3 + 3]]
        # every frame of this bone at once (a long animation has thousands of frames and keys)
        t = t0 + np.arange(count) / fps if fps > 0 else np.full(count, t0)
        m = np.empty((count, 12), np.float64)
        if rotKeys is not None:
            # a Noesis quaternion's matrix (the glTF loader converted the keys with
            # Math_QuatToMat(transposed) + Math_MatToQuat)
            m[:, :9] = _quatsToMats(_sampleQuats(rotKeys, t))
        else:
            m[:, :9] = rot
        if sclKeys is not None:
            sc = _sampleTrack(sclKeys, t)
            sc = np.repeat(sc[:, :1], 3, axis=1) if sc.shape[1] == 1 else sc[:, :3]
        else:
            sc = np.tile(np.array(bs, np.float64), (count, 1))
        m[:, :9] *= np.repeat(sc, 3, axis=1)
        m[:, 9:12] = _sampleTrack(posKeys, t)[:, :3] if posKeys is not None else bm[9:12]
        frames[:, b] = m
    return frames


def _trackSegments(track, t):
    """For sample times t: the keys before/after each sample (i, j), the blend factor and the
    key values, as _sampleKeys picks them (clamped to the first/last key outside the keys).
    track: (times, values) of plugin.keyArrays."""
    times, vals = track
    i = np.clip(np.searchsorted(times, t, side="right") - 1, 0, len(times) - 1)
    j = np.minimum(i + 1, len(times) - 1)
    span = times[j] - times[i]
    f = np.where(span > 0, (t - times[i]) / np.where(span > 0, span, 1.0), 0.0)
    f = np.clip(f, 0.0, 1.0)
    f[t <= times[0]] = 0.0
    last = t >= times[-1]
    i[last], j[last], f[last] = len(times) - 1, len(times) - 1, 0.0
    return i, j, f, vals


def _sampleTrack(track, t):
    """Linear samples of a vector/scalar key track at times t, (len(t), components)."""
    i, j, f, vals = _trackSegments(track, t)
    return vals[i] + (vals[j] - vals[i]) * f[:, None]


def _sampleQuats(track, t):
    """Quaternion samples at times t with Math_QuatSlerp (noesis.quatSLerp), in float32."""
    i, j, f, vals = _trackSegments(track, t)
    a = vals[i].astype(np.float32)
    b = vals[j].astype(np.float32)
    f = f.astype(np.float32)
    cosom = np.einsum("ij,ij->i", b, a)
    neg = cosom < 0
    b[neg] = -b[neg]
    cosom = np.abs(cosom)
    near = (1.0 - cosom) <= 1.0e-6
    s2 = np.where(near, np.float32(1), 1.0 - cosom * cosom).astype(np.float32)
    inv = (1.0 / np.sqrt(s2)).astype(np.float32)
    omega = np.arctan2(inv * s2, cosom).astype(np.float32)
    k0 = np.where(near, 1.0 - f, np.sin((1.0 - f) * omega) * inv).astype(np.float32)
    k1 = np.where(near, f, np.sin(omega * f) * inv).astype(np.float32)
    q = a * k0[:, None] + b * k1[:, None]
    # the engine returns `from` at t <= 0 and `to` (unflipped) at t >= 1 or from == to
    start = f <= 0
    q[start] = vals[i][start]
    end = (f >= 1) | np.all(vals[i] == vals[j], axis=1)
    end &= ~start
    q[end] = vals[j][end]
    return q.astype(np.float32)


def _quatsToMats(q):
    """Math_QuatToMat (not transposed) of each quaternion, as 9 floats (float32 maths)."""
    q = q.astype(np.float32)
    x, y, z, w = q[:, 0], q[:, 1], q[:, 2], q[:, 3]
    z2, y2 = z + z, y + y
    xx2, wx2, yz2 = x * (x + x), w * (x + x), y * z2
    m = np.empty((len(q), 9), np.float32)
    m[:, 0] = 1.0 - (z * z2 + y * y2)
    m[:, 1] = w * z2 + x * y2
    m[:, 2] = x * z2 - w * y2
    m[:, 3] = x * y2 - w * z2
    m[:, 4] = 1.0 - (z * z2 + xx2)
    m[:, 5] = wx2 + yz2
    m[:, 6] = w * y2 + x * z2
    m[:, 7] = yz2 - wx2
    m[:, 8] = 1.0 - (y * y2 + xx2)
    return m


def _keyValue(value):
    """A key's value as a list: vectors and quaternions as they are, a scalar (e.g. a
    NOEKF_SCALE_SCALAR_1 scale) as a one-element list."""
    try:
        return list(value)
    except TypeError:
        return [float(value)]


def _sampleKeys(keys, t, quat):
    if t <= keys[0].time:
        return _keyValue(keys[0].value)
    if t >= keys[-1].time:
        return _keyValue(keys[-1].value)
    for a, b in zip(keys, keys[1:]):
        if a.time <= t <= b.time:
            f = (t - a.time) / (b.time - a.time) if b.time > a.time else 0.0
            if quat:
                return list(noesis.quatSLerp(N.NoeQuat(tuple(a.value)), N.NoeQuat(tuple(b.value)), f).quat)
            return [x + (y - x) * f for x, y in zip(_keyValue(a.value), _keyValue(b.value))]
    return _keyValue(keys[-1].value)


def _texRGBA(tex):
    """RGBA32 bytes of a texture's top mip, or None when its pixel type can't be converted."""
    try:
        return bytes(rapi.imageGetTexRGBA(tex))
    except RuntimeError:
        return None


def _reportLosses(mdl):
    """With OPENOESIS_material (the default) the file keeps every material attribute; without
    it (-gltfnoopenoesis) only what Noesis' writer puts in the standard material."""
    if G._opt(G.OPT_NOOPENOESIS):
        plugin.reportLosses(mdl, {"texture", "normal", "occlusion", "transparency", "alphatest", "twosided", "pbr",
                                  "vertexColours", "uv2", "morphs", "skeleton", "animations"})


def gltfWriteModel(mdl, bs):
    _reportLosses(mdl)
    anims = list(mdl.anims or []) or list(rapi.getDeferredAnims() or [])
    return _Writer(mdl, anims, rapi.getOutputName()).write(bs)


def gltfWriteAnim(anims, bs):
    if not anims:
        return 0
    return _Writer(None, list(anims), rapi.getOutputName()).write(bs)


# --- openoesis extension: writing .glb ------------------------------------------------------
#
# Noesis registers "glTF Binary Model" without a writer. openoesis adds one: the .gltf writer's
# JSON and buffer, packed as a GLB container (12-byte header, a JSON chunk padded with spaces, a
# BIN chunk padded with zeros; buffers[0] has no uri) and with the images embedded as PNGs in
# their own bufferViews instead of written next to the file.

GLB_MAGIC, GLB_VERSION, CHUNK_JSON, CHUNK_BIN = 0x46546C67, 2, 0x4E4F534A, 0x004E4942


def _glbContainer(text, binData):
    import struct

    text = text + b" " * ((-len(text)) % 4)
    chunks = struct.pack("<2I", len(text), CHUNK_JSON) + text
    if binData:
        binData = binData + bytes((-len(binData)) % 4)
        chunks += struct.pack("<2I", len(binData), CHUNK_BIN) + binData
    return struct.pack("<3I", GLB_MAGIC, GLB_VERSION, 12 + len(chunks)) + chunks


def _encodePng(rgba, width, height):
    """PNG data as the PNG writer makes it (rapi.imageWritePNGBuffer, which openoesis' bundled
    fmt_png.encode calls), or None."""
    try:
        return bytes(rapi.imageWritePNGBuffer(bytes(rgba[:width * height * 4]), width, height))
    except Exception:
        return None


def glbWriteModel(mdl, bs):
    _reportLosses(mdl)
    anims = list(mdl.anims or []) or list(rapi.getDeferredAnims() or [])
    return _Writer(mdl, anims, rapi.getOutputName(), glb=True).write(bs)


# --- openoesis extension: OPENOESIS_material -------------------------------------------------
#
# glTF's material model holds a fraction of a NoeMaterial (no blend factors, most flags, env
# maps, rim lighting, expressions, passes...), and its images only RGBA pixels. The writer stores
# what the model has in the OPENOESIS_material extension (listed in extensionsUsed, never in
# extensionsRequired, so other tools and Noesis ignore it); the glTF reader rebuilds the
# materials and textures from it instead of from the standard glTF material. -gltfnoopenoesis
# leaves it out (the output is then Noesis' writer's).
#
# - materials[i].extensions.OPENOESIS_material = {"attributes": {...}}: every instance
#   attribute of the NoeMaterial, in its order. Materials only reachable as another material's
#   pass (setNextPass) are appended to "materials" (name and extension only) with
#   "passOnly": true, and are left out of the model's material list on reading.
# - extensions.OPENOESIS_material = {"textures": [{"attributes": {...}}, ...]}: the model's
#   texture list (NoeModelMaterials.texList, in order) with every attribute; pixel, palette and
#   HDR data are stored as they are (any pixel type, all mips, cube map faces in Noesis' order
#   +x -x +y -y +z -z) in bufferViews. A texture referenced from an attribute but not in the
#   list is appended with "listed": false.
# - meshes[].primitives[].extensions.OPENOESIS_material = {"lightmap": name}: the mesh's
#   lightmap material (NoeMesh.lmMatName, rpgSetLightmap).
#
# The attribute values are the material sidecar's (openoesis/sidecar.py, one schema for every
# format); glTF's data references are {"type": "bytes" | "bytearray" | "ndarray", ...,
# "bufferView": n}, and cube map textures also get "cubeFaces": their faces as image indices.


class _OpenoesisMaterial(plugin.MaterialEncoder):
    """The material sidecar (openoesis.plugin.MaterialEncoder, one schema for every format) as
    glTF stores it: binary data in bufferViews, cube faces also as images, JSON written the way
    the rest of the document is (Text/Exact/Raw values)."""
    NAME = "OPENOESIS_material"

    def __init__(self, writer):
        plugin.MaterialEncoder.__init__(self)
        self.w = writer
        self.used = False
        self.faces = []  # (cubeFaces list, texture index, texture, 6 RGBA faces)

    # Standard glTF parts the writer makes differently while the extension is on, on glTF's own
    # terms:

    @staticmethod
    def blended(blend, diffuse, noDefaultBlend):
        """alphaMode BLEND for any blend mode but none/(ONE, ZERO), and for a diffuse colour alpha
        below 1 under the default blend (Noesis' writer: only for SRC_ALPHA/ONE_MINUS_SRC_ALPHA).
        BLEND is glTF's only way to say a material is drawn blended at all; other factor pairs
        (additive, multiply) keep their exact factors in the extension."""
        if blend not in ((0, 0), (noesis.NOEBLEND_ONE, noesis.NOEBLEND_ZERO)) and blend[0] and blend[1]:
            return True
        return not noDefaultBlend and np.float32(diffuse[3]) < 1.0

    @staticmethod
    def sampler(s, tex):
        """minFilter LINEAR_MIPMAP_LINEAR for linear textures with mipmaps (Noesis' writer: LINEAR):
        a sampler should tell viewers the texture is meant to be mipmapped."""
        if s[1] == G.GL_LINEAR and int(getattr(tex, "mipCount", 0) or 0) > 1:
            return (s[0], GL_LINEAR_MIPMAP_LINEAR, s[2], s[3])
        return s

    def primitive(self, lightmap):
        self.used = True
        return {"lightmap": Text(lightmap)}

    def addMaterials(self, out, matList, texList):
        """Adds the extension to the written materials `out` (one per matList entry) and appends
        the pass-only materials."""
        self.used = True
        entries = plugin.MaterialEncoder.addMaterials(self, matList, texList)
        for e in self.textures:
            _mark(e)
        for i, (m, ext) in enumerate(zip(self.allMats, entries)):
            _mark(ext)
            if i < len(out):
                # Noesis' key order: extensions, then name
                name = out[i].pop("name", None)
                out[i].setdefault("extensions", {})[self.NAME] = ext
                if name is not None:
                    out[i]["name"] = name
            else:
                ext["passOnly"] = Raw("true")
                name = getattr(m, "name", None)
                out.append({"extensions": {self.NAME: ext},
                            "name": Text(name) if isinstance(name, str) and name else "pass_%04i" % i})

    def root(self):
        if self.textures is None:
            return None
        return {"textures": self.textures}

    def textureAdded(self, entry, index, texture):
        faces = _cubeFaces(texture)
        if faces is not None:
            entry["cubeFaces"] = []  # image indices, filled by writeFaceImages
            self.faces.append((entry["cubeFaces"], index, texture, faces))

    def writeFaceImages(self, doc):
        """The faces of cube map textures as PNG images after the others (for other tools; the
        reader takes the stored pixel data)."""
        if not self.faces:
            return
        images = doc.setdefault("images", [])
        w = self.w
        for refs, ti, tex, faces in self.faces:
            for f, rgba in enumerate(faces):
                k = len(images)
                if w.glb:
                    images.append(w.embedRGBA(rgba, tex.width, tex.height, k))
                else:
                    name = "%s0_cube%02i_%i.png" % (w.stem, ti, f)
                    face = N.NoeTexture(name, tex.width, tex.height, rgba, noesis.NOESISTEX_RGBA32)
                    if noesis.saveImageRGBA(os.path.join(w.directory, name), face):
                        w.log("Wrote texture: %s\n" % name)
                    else:
                        w.log("Error: Failed to export texture, stubbing uri.\n")
                        name = "tex_error_cube%02i_%i" % (ti, f)
                    images.append({"uri": name})
                refs.append(k)

    def data(self, kind, buf, extra=None):
        item = _Item(np.frombuffer(buf, np.uint8), 1, CAT_RAW, 0)
        self.w.items.append(item)
        ref = {"type": kind}
        if extra:
            ref.update(extra)
        ref["bufferView"] = item
        self.w.rawRefs.append(ref)
        return ref


def _mark(v):
    """A sidecar value as this writer's JSON: strings JSON-escaped, floats exact, null/booleans
    as is (in place: data references stay the dicts the buffer layout fills in)."""
    if isinstance(v, dict):
        for k, x in v.items():
            v[k] = _mark(x)
        return v
    if isinstance(v, list):
        for i, x in enumerate(v):
            v[i] = _mark(x)
        return v
    if isinstance(v, (Raw, Text, Exact)):
        return v
    if v is None or isinstance(v, bool):
        return Raw("null" if v is None else ("true" if v else "false"))
    if type(v) is float:
        return Exact(v)
    if type(v) is str:
        return Text(v)
    return v


def _cubeFaces(tex):
    """The 6 faces (+x -x +y -y +z -z, as Noesis stores them one after another, each with its
    mips) of an NTEXFLAG_CUBEMAP texture as RGBA32 top mips, or None."""
    import copy

    if not int(getattr(tex, "flags", 0) or 0) & noesis.NTEXFLAG_CUBEMAP:
        return None
    try:
        data = bytes(tex.pixelData)
    except TypeError:
        return None
    if not data or len(data) % 6:
        return None
    size = len(data) // 6
    faces = []
    for f in range(6):
        face = copy.copy(tex)
        face.pixelData = data[f * size:(f + 1) * size]
        face.flags = int(tex.flags) & ~noesis.NTEXFLAG_CUBEMAP
        rgba = _texRGBA(face)
        if rgba is None or len(rgba) < tex.width * tex.height * 4:
            return None
        faces.append(rgba[:tex.width * tex.height * 4])
    return faces

