import copy
import os
import numpy as np
import noesis
from NoesisAnimator import Animator
from NoesisRenderer import meshUniform, PATH_LIGHTMAP
import NoesisShading as shading
import NoesisShadows
import NoesisTangents
import NoesisPreviewOptions
import NoesisTextures
# one triangulation for the viewer and the export path (strip restarts, fans)
from rapi.Context import meshArray, triangulate

#: NoeTexture pixel types uploaded as they are (BC blocks when the device has them, else
#: decoded to RGBA); the others are decoded to RGBA
PIXEL_FORMATS = {
    noesis.NOESISTEX_DXT1: "bc1",
    noesis.NOESISTEX_DXT3: "bc2",
    noesis.NOESISTEX_DXT5: "bc3",
    noesis.NOESISTEX_RGB24: "rgb",
    noesis.NOESISTEX_RGBA32: "rgba",
    noesis.NOESISTEX_UNKNOWN: "rgba",
}

#: next passes a mesh is drawn with at most (setNextPass chains that loop back don't hang)
MAX_PASSES = 16


def uvArray(value, n):
    if value is None or len(value) != n:
        return None
    return np.ascontiguousarray(np.asarray(value)[:, :2], dtype=np.float32)


class MeshBuffers:
    """Vertex arrays for one NoeMesh, with optional skinning data."""

    def __init__(self, mesh, boneCount):
        self.mesh = mesh
        self.material = mesh.matName
        positions = meshArray(mesh, "positions")
        self.positions = (positions.astype(np.float32).reshape(-1, 3) if positions is not None
                          else np.zeros((0, 3), dtype=np.float32))
        n = len(self.positions)
        normals = meshArray(mesh, "normals")
        self.hasNormals = normals is not None and len(normals) == n
        self.normals = (normals.astype(np.float32).reshape(-1, 3) if self.hasNormals
                        else np.zeros((n, 3), dtype=np.float32))
        self.uvs = uvArray(meshArray(mesh, "uvs"), n)
        self.hasUVs = self.uvs is not None
        if self.uvs is None:
            self.uvs = np.zeros((n, 2), dtype=np.float32)
        # the mesh's own tangents (xyz, bitangent sign); generated when a normal map needs them
        self.tangents = NoesisTangents.meshTangents(mesh, n)
        self.lmUVs = uvArray(meshArray(mesh, "lmUVs"), n)
        colors = meshArray(mesh, "colors")
        self.colors = None
        if colors is not None and len(colors) == n:
            c = np.asarray(colors)[:, :4].astype(np.float32)
            if c.shape[1] == 3:
                c = np.hstack([c, np.ones((n, 1), np.float32)])
            self.colors = c
        indices = meshArray(mesh, "indices")
        self.triangles = triangulate(indices if indices is not None else [], getattr(mesh, "shape", noesis.RPGEO_TRIANGLE))
        self.skinned = False
        weights = meshArray(mesh, "weights")
        boneIndices = meshArray(mesh, "boneIndexBuffer")
        if boneCount and weights is not None and boneIndices is not None and len(weights) == n and len(boneIndices) == n:
            boneMap = list(mesh.boneMap) if getattr(mesh, "boneMap", None) else None
            local = boneIndices.astype(np.int64).reshape(n, -1)
            w = weights.astype(np.float32).reshape(n, -1)
            k = min(local.shape[1], w.shape[1])
            local, w = local[:, :k], w[:, :k]
            if boneMap:
                lut = np.array(boneMap + [0], dtype=np.int64)
                local = lut[np.clip(local, 0, len(boneMap))]
            local = np.clip(local, 0, boneCount - 1)
            total = w.sum(axis=1, keepdims=True)
            total[total == 0] = 1.0
            self.boneIndices, self.boneWeights = local, w / total
            self.skinned = True
        self.compact()
        # skinned on the GPU (preview.wgsl, up to 4 weights a vertex); the CPU skins the others
        self.gpuSkin = self.skinned and self.boneIndices.shape[1] <= 4
        #: the palette the draw arrays are posed with (GPU-skinned meshes: posed on demand)
        self.posedWith = None
        self.drawPositions, self.drawNormals, self.drawTangents = self.positions, self.normals, self.tangents
        # counts the changes of the draw arrays (the renderer uploads them again)
        self.version = 0
        self.posed = False
        # bind pose bounding sphere, to keep enclosing meshes (sky domes, floors) from casting
        # shadows over everything inside them
        self.bounds = NoesisShadows.boundsSphere(self.positions)

    def ensureTangents(self):
        """The tangents a normal map needs: the mesh's own, else the engine's generator's
        (from the normals and uvs); None without normals or uvs."""
        if self.tangents is None and self.hasNormals and self.hasUVs and len(self.positions):
            self.tangents = NoesisTangents.generateTangents(self.positions, self.normals, self.uvs, self.triangles)
            self.drawTangents = self.tangents
        return self.tangents

    def compact(self):
        """Keep only the vertices the triangles use: rapi meshes share every buffer bound for
        the commit, so without this each mesh would skin the whole buffer every frame."""
        n = len(self.positions)
        if not len(self.triangles) or self.triangles.max() >= n:
            return
        used, remap = np.unique(self.triangles, return_inverse=True)
        if len(used) == n:
            return
        self.triangles = remap.reshape(-1, 3).astype(np.uint32)
        self.positions, self.normals, self.uvs = self.positions[used], self.normals[used], self.uvs[used]
        if self.lmUVs is not None:
            self.lmUVs = self.lmUVs[used]
        if self.tangents is not None:
            self.tangents = self.tangents[used]
        if self.colors is not None:
            self.colors = self.colors[used]
        if self.skinned:
            self.boneIndices, self.boneWeights = self.boneIndices[used], self.boneWeights[used]

    def gpuJoints(self):
        """(joints (n, 4) uint32, weights (n, 4) float32) for the GPU's skinning."""
        n, k = self.boneIndices.shape
        joints = np.zeros((n, 4), np.uint32)
        weights = np.zeros((n, 4), np.float32)
        joints[:, :k] = self.boneIndices
        weights[:, :k] = self.boneWeights
        return joints, weights

    def skin(self, palette):
        """palette: (bones, 4, 4) row-vector skinning matrices."""
        self.posedWith = palette
        if not self.skinned:
            return
        m = np.einsum("vk,vkij->vij", self.boneWeights, palette[self.boneIndices])
        p = self.positions
        self.drawPositions = (np.einsum("vj,vji->vi", p, m[:, :3, :3]) + m[:, 3, :3]).astype(np.float32)
        nrm = np.einsum("vj,vji->vi", self.normals, m[:, :3, :3])
        self.drawNormals = nrm.astype(np.float32)
        if self.tangents is not None:
            t = np.einsum("vj,vji->vi", self.tangents[:, :3], m[:, :3, :3])
            self.drawTangents = np.ascontiguousarray(np.concatenate([t, self.tangents[:, 3:]], axis=1), np.float32)
        self.version += 1
        self.posed = True

    def bindPose(self):
        self.posedWith = None
        self.drawPositions, self.drawNormals, self.drawTangents = self.positions, self.normals, self.tangents
        if self.posed:
            self.version += 1
            self.posed = False


class Pass:
    """One draw of a mesh with one material (the mesh's own, or one of its setNextPass chain):
    its blend, the path and uniforms of the shaders (NoesisShading.meshShading) and the
    textures each sampler reads, bound as one bind group (NoesisRenderer.meshBind)."""

    def __init__(self, loader, buf, material, mainPass):
        self.material = material
        self.maps = loader.materialTextures(material, buf.material if mainPass else None, mainPass)
        self.texture = self.maps["texture"]
        self.blend = shading.blendOf(material)
        self.alphaTest = float(getattr(material, "alphaTest", 0) or 0) if material is not None else 0.0
        self.decal = shading.isDecal(material)
        self.twoSided = shading.twoSided(material, buf.mesh.__dict__.get("twoSided"))
        self.colorTimesDiffuse = bool(shading.flags2(material) & shading.NMATFLAG2_VCOLORMATDIFFUSE)
        # NMATFLAG_USELMUVS: the lightmap uvs replace the uvs
        self.useLmUVs = bool(shading.flags(material) & shading.NMATFLAG_USELMUVS) and buf.lmUVs is not None
        self.shading = None
        self.bind = None
        if loader.renderer is not None:
            self.prepareShaders(loader, buf, material)

    def prepareShaders(self, loader, buf, material):
        """The shaders' path, feature mask and uniforms (NoesisShading.meshShading) and the
        textures each sampler reads (render.rs material_bind)."""
        renderer, maps = loader.renderer, self.maps
        normal = maps["normal"]
        if normal is not None and buf.ensureTangents() is None:
            normal = None
        avail = shading.Available(diffuse=maps["texture"] is not None, normal=normal is not None,
                                  specular=maps["specular"] is not None, opacity=maps["opacity"] is not None,
                                  occlusion=maps["occl"] is not None, env=maps["env"] is not None)
        args = (buf.hasNormals, buf.colors is not None, loader.lights, (loader.vertexColors, loader.flatNormals), avail)
        s = shading.meshShading(material, *args)
        # the cubes bound at 7 and 8: the environment map itself for the per-pixel lighting
        # shader, its prefiltered and irradiance cubes for the PBR one
        env = maps["env"].view if maps["env"] is not None else None
        irradiance = lut = None
        if s.path == shading.PATH_PBR:
            lut = renderer.lut()
            if maps["env"] is not None:
                env, mips, irradiance = renderer.envMaps(maps["env"])
                s.envInfo = (float(mips), 0.0, 0.0, 0.0)
        self.shading = s
        # bit 1: discard fully transparent fragments (the default blend); bit 5: the vertex
        # colours times the diffuse (NMATFLAG2_VCOLORMATDIFFUSE)
        bits = (2 if self.blend == shading.DEFAULT else 0) | (32 if self.colorTimesDiffuse else 0)
        # bit 0: skinned by the vertex shader
        if buf.gpuSkin and getattr(loader, "bones", None) is not None:
            bits |= 1
        view = lambda t: t.view if t is not None else None
        self.bind = renderer.meshBind(meshUniform(s, self.alphaTest, bits), tex=view(maps["texture"]),
                                      nrm=view(normal), spec=view(maps["specular"]), mask=view(maps["opacity"]),
                                      occl=view(maps["occl"]), env=env, irrad=irradiance, lut=lut)


# NMATFLAG_PBR_SPEC | NMATFLAG_PBR_METAL | NMATFLAG_PBR_SPEC_IR_RG: the engine auto-loads a
# missing environment map of such a material even without autoLoadNonDiffuse (1801203b0)
PBR_FLAGS = 0x98000
#: a material's texture slots and the NoeMaterial attributes naming them
SLOTS = (("texture", "texName"), ("normal", "nrmTexName"), ("specular", "specTexName"),
         ("opacity", "opacTexName"), ("occl", "occlTexName"), ("env", "envTexName"))


class NoesisLoader:
    """One model of a previewed file, prepared to be drawn the way Noesis' GL renderer
    (noegl_opengl.dll) draws it (NoesisShading: fixed-function lighting, unlit, per-pixel
    lighting, PBR, basic blend) by NoesisRenderer: its meshes' arrays (skinned on the CPU),
    passes, lightmaps, draw order and textures."""

    def __init__(self, model, options=None, directory="", imageHandlers=()):
        self.model = model
        self.modelMats = model.modelMats
        self.meshes = model.meshes
        self.options = options
        self.directory = directory
        self.imageExtensions = NoesisTextures.imageExtensions(imageHandlers)
        self.imageHandlers = [h for h in imageHandlers if getattr(h, "loadRGBA", None)]
        self.noTextureLoad = options.noTextureLoad() if options else NoesisPreviewOptions.noPreviewTex()
        self.loadedTextures = {}
        self.autoLoaded = {}
        self.renderer = None
        self.animator = Animator(model, options.animSpeed() if options else None)
        boneCount = self.animator.skeleton.count if self.animator.skeleton else 0
        self.buffers = [MeshBuffers(m, boneCount) for m in self.meshes]
        self.vertexColors, self.flatNormals = shading.modelFacts(
            [(b.normals if b.hasNormals else None, b.colors) for b in self.buffers])
        mats = (self.modelMats.matList or []) if self.modelMats else []
        gamma = any(shading.flags(m) & shading.NMATFLAG_GAMMACORRECT for m in mats)
        axis = options.lightAxis() if options else 2
        # placed once from the bind pose: they stay put during animation, as in Noesis
        self.lights = shading.modelLights([b.positions for b in self.buffers], axis, gamma)
        # the bind pose bounding sphere and the skinning palette drawn, for the shadow map's fit
        pts = [b.positions for b in self.buffers if len(b.positions)]
        self.bindCenter, self.radius = NoesisShadows.boundsSphere(np.concatenate(pts) if pts else np.zeros((0, 3)))
        self.palette = None
        self.poseVersion = 0
        #: the skinning palette on the GPU (NoesisRenderer.Bones), None without bones
        self.bones = None

        if self.animator.anims:
            print('Animations: ' + ', '.join('%s (%d frames)' % (a.name, a.numFrames) for a in self.animator.anims))

    # textures, passes and the GPU buffers are made here, with the renderer
    # (NoesisRenderer.Renderer; None: the passes without their GPU side)
    def render(self, renderer=None):
        self.renderer = renderer
        skeleton = self.animator.skeleton
        if renderer is not None and skeleton is not None and any(b.gpuSkin for b in self.buffers):
            self.bones = renderer.bones(skeleton.count)
        for buf in self.buffers:
            material = self.material(buf.material)
            buf.skip = bool(material is not None and getattr(material, "skipRender", 0))
            buf.passes = [Pass(self, buf, material, True)]
            nextPass = self.nextPass(material)
            while nextPass is not None and len(buf.passes) < MAX_PASSES:
                buf.passes.append(Pass(self, buf, nextPass, False))
                nextPass = self.nextPass(nextPass)
            buf.lightmap = None
            buf.lightmapBind = None
            lmMaterial = self.material(getattr(buf.mesh, "lmMatName", None))
            if lmMaterial is not None and buf.lmUVs is not None:
                buf.lightmap = (self.diffuseTexture(lmMaterial, None), shading.lightmapBlend(lmMaterial),
                                bool(shading.flags2(lmMaterial) & shading.NMATFLAG2_LMMASK))
            buf.gpu = None
            if renderer is not None and len(buf.triangles):
                buf.gpu = renderer.gpuMesh(buf)
                if buf.lightmap is not None and buf.lightmap[0] is not None:
                    buf.lightmapBind = (buf.lightmap[1], self.lightmapBind(buf))
        # the renderer's mesh draw order (noegl_opengl.dll 18000adc0)
        self.order = sorted(range(len(self.buffers)),
                            key=lambda i: shading.drawOrderKey(self.material(self.buffers[i].material), i))

    def material(self, materialName):
        if not materialName or not self.modelMats:
            return None
        return next((x for x in self.modelMats.matList or [] if x.name == materialName), None)

    def nextPass(self, material):
        """The material's setNextPass material (a NoeMaterial, a matList index or a name)."""
        nextPass = getattr(material, "nextPass", None) if material is not None else None
        if nextPass is None or nextPass == "" or (isinstance(nextPass, int) and nextPass < 0):
            return None
        if isinstance(nextPass, int):
            mats = (self.modelMats.matList or []) if self.modelMats else []
            return mats[nextPass] if nextPass < len(mats) else None
        if isinstance(nextPass, str):
            return self.material(nextPass)
        return nextPass

    def lightmapBind(self, buf):
        """The lightmap pass's bindings (render.rs): the lightmap at the lightmap uvs, the
        mesh's own diffuse texture as the opacity texture (NMATFLAG2_LMMASK discards where its
        alpha is < 0.5), the main pass's uniforms on the lightmap path."""
        texture, _, mask = buf.lightmap
        main = buf.passes[0]
        s = copy.copy(main.shading)
        s.path = PATH_LIGHTMAP
        diffuse = main.texture.view if main.texture is not None else None
        bits = (16 if mask else 0) | (1 if buf.gpuSkin and self.bones is not None else 0)
        return self.renderer.meshBind(meshUniform(s, 0.0, bits), tex=texture.view, mask=diffuse)

    def update(self, seconds, animate=True):
        if animate:
            self.animator.advance(seconds)
        palette = self.animator.skinMatrices() if animate else None
        if palette is not None and palette is self.palette:
            # the pose is cached per frame: the meshes are skinned already
            return
        if palette is None and self.palette is None and self.poseVersion:
            return
        self.palette = palette
        # counts the pose changes (the viewer's bounds follow them)
        self.poseVersion += 1
        if self.bones is not None:
            self.renderer.setBones(self.bones, palette)
        for buf in self.buffers:
            if buf.gpuSkin and self.bones is not None:
                # the vertex shader skins it; the arrays are posed when framing needs them
                continue
            if palette is not None:
                buf.skin(palette)
            else:
                buf.bindPose()

    def posedPositions(self):
        """The drawn vertices as they are posed now, for framing."""
        pts = []
        for b in self.buffers:
            if not len(b.positions) or getattr(b, "skip", False):
                continue
            if b.gpuSkin and b.posedWith is not self.palette:
                if self.palette is not None:
                    b.skin(self.palette)
                else:
                    b.bindPose()
            pts.append(b.drawPositions)
        return np.concatenate(pts) if pts else np.zeros((0, 3), np.float32)

    def posedSphere(self):
        """A sphere around the model as posed now, for the far plane: in the bind pose its
        vertices' bounding sphere; posed, the one around the bind pose bounds moved by every
        bone and unmoved (each vertex is a weighted mean of points in those), without skinning
        the vertices."""
        if self.palette is None:
            from NoesisCamera import boundingSphere
            pts = self.posedPositions()
            return boundingSphere(pts) if len(pts) else None
        m = np.asarray(self.palette, np.float64)
        centers = np.asarray(self.bindCenter, np.float64) @ m[:, :3, :3] + m[:, 3, :3]
        radii = float(self.radius) * np.linalg.norm(m[:, :3, :3], ord=2, axis=(1, 2))
        # meshes without weights stay in the bind pose
        centers = np.vstack([centers, np.asarray(self.bindCenter, np.float64)])
        radii = np.append(radii, float(self.radius))
        lo, hi = (centers - radii[:, None]).min(axis=0), (centers + radii[:, None]).max(axis=0)
        center = (lo + hi) / 2
        return center, float(np.max(np.linalg.norm(centers - center, axis=1) + radii))

    def posedCenter(self):
        """Where the model went (for the shadow map's fit)."""
        return NoesisShadows.posedCenter(self.bindCenter, self.palette)

    # textures

    def diffuseTexture(self, material, fallbackName):
        """The texture of a material's diffuse (materialTextures)."""
        name = getattr(material, "texName", None) if material is not None else None
        texture = self.textureListEntry(name)
        if texture is not None:
            return self.loadNoeTexture(texture)
        return self.autoLoad(name or fallbackName, quiet=not name)

    def materialTextures(self, material, fallbackName, mainPass):
        """The textures (NoesisRenderer.Texture, None: none) of a material's diffuse, normal, specular, opacity,
        occlusion and environment maps (openoesis host.py _materialTextures): from the model's
        texList, plus the engine's auto-load (noesis.dll 1801203b0): the diffuse when
        unresolved (its texName, else `fallbackName`: the mesh's material name; next passes
        have none); with autoLoadNonDiffuse (on by default, as in openoesis) also the normal,
        specular and occlusion maps and a cube map environment; a main PBR material with
        diffuse, normal and specular maps gets a missing cube map environment loaded
        regardless. Opacity maps are never auto-loaded. Nothing is read from disk with
        setPreviewOption("noTextureLoad") or -nopreviewtex."""
        def get(attr):
            return (getattr(material, attr, None) or None) if material is not None else None

        slots = {k: self.textureById(get(a)) for k, a in SLOTS}
        # the environment map must be a cube map, the others flat
        for k in slots:
            cube = slots[k] is not None and slots[k].cube
            if cube != (k == "env"):
                slots[k] = None
        nonDiffuse = self.options.autoLoadNonDiffuse() if self.options is not None else True
        pbr = mainPass and material is not None and shading.flags(material) & PBR_FLAGS
        if pbr and slots["env"] is None and None not in (slots["texture"], slots["normal"], slots["specular"]):
            slots["env"] = self.autoLoad(get("envTexName"), cube=True)
        if slots["texture"] is None or (nonDiffuse and material is not None and any(
                slots[k] is None and get(a) for k, a in SLOTS if k in ("normal", "specular", "occl", "env"))):
            if slots["texture"] is None:
                slots["texture"] = self.autoLoad(get("texName") or fallbackName, quiet=not get("texName"))
                if slots["texture"] is None and not nonDiffuse:
                    return slots
            if nonDiffuse and material is not None:
                for k, a in SLOTS:
                    if k in ("normal", "specular", "occl") and slots[k] is None:
                        slots[k] = self.autoLoad(get(a), flat=True)
                if slots["env"] is None:
                    slots["env"] = self.autoLoad(get("envTexName"), cube=True)
        return slots

    def textureById(self, name):
        """The texture of a texList entry by name, None without one."""
        texture = self.textureListEntry(name)
        return self.loadNoeTexture(texture) if texture is not None else None

    def textureListEntry(self, name):
        if not name or not self.modelMats:
            return None
        return next((x for x in self.modelMats.texList or [] if x.name == name), None)

    def textureByName(self, name):
        """The texture for a model texture name (2D or cube), loading it on first use."""
        texture = self.textureListEntry(name)
        return self.loadNoeTexture(texture) if texture is not None else self.autoLoad(name)

    def autoLoad(self, name, quiet=False, cube=False, flat=False):
        """The texture the preview loads from disk for `name`, None when not found; with
        `cube` only a cube map is taken (the engine keeps an auto-loaded environment map only
        when it is one), with `flat` only a 2D texture."""
        if not name or self.noTextureLoad:
            return None
        key = name.lower()
        if key not in self.autoLoaded:
            path = NoesisTextures.findPreviewTexture(name, self.directory, self.imageExtensions)
            textureId = self.loadFileTexture(name, path) if path else None
            if textureId is None and not quiet:
                print('Texture not found: ' + name)
            self.autoLoaded[key] = textureId
        textureId = self.autoLoaded[key]
        isCube = textureId is not None and textureId.cube
        if (cube and not isCube) or (flat and isCube):
            return None
        return textureId

    def loadFileTexture(self, name, path):
        """A texture file: by a plugin image handler for its extension (loadRGBA), else the
        built-in readers (pygame's, DDS)."""
        ext = os.path.splitext(path)[1].lower()
        with open(path, "rb") as f:
            data = f.read()
        for handler in self.imageHandlers:
            if ext not in [e.strip().lower() for e in str(handler.format).split(";")]:
                continue
            if handler.checkType is not None and not handler.checkType(data):
                continue
            textures = []
            try:
                ok = handler.loadRGBA(data, textures)
            except Exception as e:
                print('Failed to load %s: %s' % (path, e))
                ok = False
            if ok and textures:
                textures[0].name = name
                return self.loadNoeTexture(textures[0])
        if ext not in NoesisTextures.PYGAME_EXTENSIONS:
            # the image types Noesis reads natively beyond pygame's (DDS, cube maps too)
            from util import textures
            texture = textures.builtinRead(data, ext)
            if texture is None:
                return None
            texture.name = name
            return self.loadNoeTexture(texture)
        import pygame
        try:
            surf = pygame.image.load(path)
        except pygame.error as e:
            print('Failed to load %s: %s' % (path, e))
            return None
        width, height = surf.get_size()
        return self.loadTextureFromData(name, pygame.image.tobytes(surf, 'RGBA'), width, height, "rgba")

    def loadNoeTexture(self, texture):
        name = texture.name

        if name in self.loadedTextures:
            return self.loadedTextures[name]

        width = texture.width
        height = texture.height
        data = texture.pixelData
        fmt = PIXEL_FORMATS.get(texture.pixelType)
        cube = bool(getattr(texture, "flags", 0) & getattr(noesis, "NTEXFLAG_CUBEMAP", 0))
        faces = 6 if cube else 1
        if fmt is not None and fmt.startswith("bc") and not self.renderer.bcSupported(fmt, width, height):
            fmt = None
        if fmt is None:
            # other pixel types decoded to RGBA32 (ATI1/ATI2 normal maps, ...; BC1-3 without
            # the device's support)
            data = self.decodeRGBA(texture, faces)
            if data is None:
                print('Unsupported texture pixel type %s: %s' % (texture.pixelType, name))
                self.loadedTextures[name] = None
                return None
            fmt = "rgba"
        return self.loadTextureFromData(name, data, width, height, fmt, faces)

    @staticmethod
    def decodeRGBA(texture, faces=1):
        """RGBA32 bytes of a NoeTexture (each of `faces` faces, stored one after another), None
        for pixel types the decoders don't know."""
        from util import textures
        data = bytes(texture.pixelData or b"")
        size = len(data) // faces
        out = []
        for f in range(faces):
            face = copy.copy(texture)
            face.pixelData = data[f * size:(f + 1) * size]
            try:
                rgba = textures.toRGBA32(face)
            except Exception:
                rgba = None
            if rgba is None or len(rgba) < texture.width * texture.height * 4:
                return None
            out.append(bytes(rgba[:texture.width * texture.height * 4]))
        return b"".join(out)

    def loadTextureFromData(self, name, data, width, height, fmt, faces=1):
        """A texture (`faces` 6: a cube map, its faces +X -X +Y -Y +Z -Z stored one after
        another) from RGBA ("rgba"), RGB ("rgb") or BC1-3 ("bc1".."bc3") data."""
        data = bytes(data or b"")
        if fmt == "rgb":
            n = width * height * faces
            rgb = np.frombuffer(data, np.uint8)[:n * 3]
            if len(rgb) < n * 3:
                rgb = np.concatenate([rgb, np.zeros(n * 3 - len(rgb), np.uint8)])
            data = np.concatenate([rgb.reshape(n, 3), np.full((n, 1), 255, np.uint8)], axis=1).tobytes()
            fmt = "rgba"
        elif fmt.startswith("bc") and faces > 1:
            # each face of whole blocks (the data may carry mips after each face)
            block = 8 if fmt == "bc1" else 16
            face = (width + 3) // 4 * ((height + 3) // 4) * block
            stride = len(data) // faces
            data = b"".join(data[f * stride:f * stride + face] for f in range(faces))
        elif fmt == "rgba" and faces > 1:
            face = width * height * 4
            stride = len(data) // faces
            data = b"".join(data[f * stride:f * stride + face] for f in range(faces))
        texture = self.renderer.texture(width, height, data, "rgba8unorm" if fmt == "rgba" else fmt,
                                        layers=faces if faces == 6 and width == height else 1)
        self.loadedTextures[name] = texture
        return texture
