import copy
import os
import numpy as np
import pygame
import noesis
from OpenGL.GL import *
from OpenGL.GL.EXT.texture_compression_s3tc import *
from NoesisAnimator import Animator
import NoesisShading as shading
import NoesisShadows
import NoesisSwitches as switches
import NoesisTangents
import NoesisTextures
from NoesisGLSL import TANGENT_ATTRIB, UNITS
# one triangulation for the viewer and the export path (strip restarts, fans)
from rapi.Context import meshArray, triangulate

PIXELFORMAT_TO_OPENGL_INTERNAL_TYPE = {
    noesis.NOESISTEX_DXT1: GL_COMPRESSED_RGBA_S3TC_DXT1_EXT,
    noesis.NOESISTEX_DXT3: GL_COMPRESSED_RGBA_S3TC_DXT3_EXT,
    noesis.NOESISTEX_DXT5: GL_COMPRESSED_RGBA_S3TC_DXT5_EXT,
    noesis.NOESISTEX_RGB24: GL_RGB,
    noesis.NOESISTEX_RGBA32: GL_RGBA,
    noesis.NOESISTEX_UNKNOWN: GL_RGBA
}

CUBE_FACES = [GL_TEXTURE_CUBE_MAP_POSITIVE_X, GL_TEXTURE_CUBE_MAP_NEGATIVE_X,
              GL_TEXTURE_CUBE_MAP_POSITIVE_Y, GL_TEXTURE_CUBE_MAP_NEGATIVE_Y,
              GL_TEXTURE_CUBE_MAP_POSITIVE_Z, GL_TEXTURE_CUBE_MAP_NEGATIVE_Z]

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
        self.drawPositions, self.drawNormals, self.drawTangents = self.positions, self.normals, self.tangents
        # bind pose bounding sphere, to keep enclosing meshes (sky domes, floors) from casting
        # shadows over everything inside them
        self.bounds = NoesisShadows.boundsSphere(self.positions)
        self._zeroUVs = None

    def zeroUVs(self):
        if self._zeroUVs is None:
            self._zeroUVs = np.zeros((len(self.positions), 2), np.float32)
        return self._zeroUVs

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

    def skin(self, palette):
        """palette: (bones, 4, 4) row-vector skinning matrices."""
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

    def bindPose(self):
        self.drawPositions, self.drawNormals, self.drawTangents = self.positions, self.normals, self.tangents


class Pass:
    """One draw of a mesh with one material (the mesh's own, or one of its setNextPass chain)."""

    def __init__(self, loader, buf, material, mainPass):
        self.material = material
        self.maps = loader.materialTextures(material, buf.material if mainPass else None, mainPass)
        self.texture = self.maps["texture"]
        self.blend = shading.blendOf(material)
        self.alphaTest = float(getattr(material, "alphaTest", 0) or 0) if material is not None else 0.0
        self.decal = shading.isDecal(material)
        self.twoSided = shading.twoSided(material, buf.mesh.__dict__.get("twoSided"))
        diffuse = getattr(material, "diffuseColor", None) if material is not None else None
        self.diffuse = tuple(float(c) for c in diffuse)[:4] if diffuse is not None else (1.0, 1.0, 1.0, 1.0)
        self.diffuse += (1.0,) * (4 - len(self.diffuse))
        self.vertexColors = loader.vertexColors and buf.colors is not None
        self.lit = shading.fixedLit(material, buf.hasNormals, loader.flatNormals, self.vertexColors)
        self.colorTimesDiffuse = bool(shading.flags2(material) & shading.NMATFLAG2_VCOLORMATDIFFUSE)
        # NMATFLAG_USELMUVS: the lightmap uvs replace the uvs
        self.useLmUVs = bool(shading.flags(material) & shading.NMATFLAG_USELMUVS) and buf.lmUVs is not None
        self.shading = None
        if loader.gpu is not None:
            self.prepareShaders(loader, buf, material)

    def prepareShaders(self, loader, buf, material):
        """The shaders' path, feature mask and uniforms (NoesisShading.meshShading) and the
        textures each sampler reads."""
        gpu, maps = loader.gpu, self.maps
        normal = maps["normal"]
        if normal is not None and buf.ensureTangents() is None:
            normal = None
        avail = shading.Available(diffuse=maps["texture"] is not None, normal=normal is not None,
                                  specular=maps["specular"] is not None, opacity=maps["opacity"] is not None,
                                  occlusion=maps["occl"] is not None, env=maps["env"] is not None)
        args = (buf.hasNormals, buf.colors is not None, loader.lights, (loader.vertexColors, loader.flatNormals), avail)
        s = shading.meshShading(material, *args)
        if s.path == shading.PATH_PBR and not gpu.pbr:
            # without the PBR shader's needs: as Noesis' "Force disable PBR", per-pixel
            # lighting without the specular map
            plain = copy.copy(material)
            plain.flags = shading.flags(material) & ~shading.NMATFLAG_PBR_ANY
            avail.specular = False
            maps = dict(maps, specular=None)
            s = shading.meshShading(plain, *args)
        d = loader.gpu.defaults
        env, irradiance, lut = maps["env"] or d.blackCube, d.blackCube, d.white
        if s.path == shading.PATH_PBR:
            lut = gpu.lut()
            if maps["env"] is not None:
                env, mips, irradiance = gpu.envMaps(maps["env"], loader.textureSizes.get(maps["env"], 1))
                s.envInfo = (float(mips), 0.0, 0.0, 0.0)
        self.shading = s
        self.units = [(UNITS["uTex"], GL_TEXTURE_2D, maps["texture"] or d.white),
                      (UNITS["uNrm"], GL_TEXTURE_2D, normal or d.flatNormal),
                      (UNITS["uSpec"], GL_TEXTURE_2D, maps["specular"] or d.white),
                      (UNITS["uMask"], GL_TEXTURE_2D, maps["opacity"] or d.white),
                      (UNITS["uOccl"], GL_TEXTURE_2D, maps["occl"] or d.white),
                      (UNITS["uEnv"], GL_TEXTURE_CUBE_MAP, env),
                      (UNITS["uIrrad"], GL_TEXTURE_CUBE_MAP, irradiance),
                      (UNITS["uLut"], GL_TEXTURE_2D, lut),
                      (UNITS["uShadowMap"], GL_TEXTURE_2D, gpu.shadowMap.texture)]
        self.uniforms = {
            "uDiffuse": s.diffuse,
            # alpha test, the fixed-function ambient and diffuse terms, discard alpha 0 (the
            # default blend)
            "uParams": (self.alphaTest, s.fixed[0], s.fixed[1], 1.0 if self.blend == shading.DEFAULT else 0.0),
            "uBits": (1.0 if s.vertexColors else 0.0, 1.0 if self.colorTimesDiffuse else 0.0, 0.0, 0.0),
            "uLposA": s.lposa, "uLposB": s.lposb, "uSpecColor": s.spec,
            "uL1clrdif": s.l1clrdif, "uL2clrdif": s.l2clrdif, "uL1clramb": s.l1clramb, "uL2clramb": s.l2clramb,
            "uL1expon": s.l1expon, "uL2expon": s.l2expon, "uEnvm": s.envm, "uEnvInfo": s.envInfo,
            "uRimClr": s.rimClr, "uRimOfs": s.rimOfs, "uRimPowWid": s.rimPowWid, "uRoughMetal": s.roughMetal,
            "uBrdfClamp": s.brdfClamp, "uAniso": s.aniso, "uEnvUVWScale": s.envUVWScale,
            "uOcclScale": s.occlScale, "uBnrf": s.bnrf, "uSwizzle": s.swizzle,
        }
        self.uniforms = {k: tuple(float(x) for x in v) for k, v in self.uniforms.items()}


# NMATFLAG_PBR_SPEC | NMATFLAG_PBR_METAL | NMATFLAG_PBR_SPEC_IR_RG: the engine auto-loads a
# missing environment map of such a material even without autoLoadNonDiffuse (1801203b0)
PBR_FLAGS = 0x98000
#: a material's texture slots and the NoeMaterial attributes naming them
SLOTS = (("texture", "texName"), ("normal", "nrmTexName"), ("specular", "specTexName"),
         ("opacity", "opacTexName"), ("occl", "occlTexName"), ("env", "envTexName"))


class NoesisLoader:
    """One model of a previewed file, drawn the way Noesis' GL renderer (noegl_opengl.dll) draws
    it: with its shaders (NoesisGLSL: fixed-function lighting, unlit, per-pixel lighting, PBR)
    when the GL context has them, else its fixed-function path (NoesisShading)."""

    def __init__(self, model, options=None, directory="", imageHandlers=()):
        self.model = model
        self.modelMats = model.modelMats
        self.meshes = model.meshes
        self.options = options
        self.directory = directory
        self.imageExtensions = NoesisTextures.imageExtensions(imageHandlers)
        self.imageHandlers = [h for h in imageHandlers if getattr(h, "loadRGBA", None)]
        self.noTextureLoad = bool(options and options.flag("noTextureLoad"))
        self.loadedTextures = {}
        self.autoLoaded = {}
        # cube map face sizes by GL texture
        self.textureSizes = {}
        self.gpu = None
        self.animator = Animator(model, options.animSpeed() if options else None)
        boneCount = self.animator.skeleton.count if self.animator.skeleton else 0
        self.buffers = [MeshBuffers(m, boneCount) for m in self.meshes]
        self.textureTargets = {}
        self.vertexColors, self.flatNormals = shading.modelFacts(
            [(b.normals if b.hasNormals else None, b.colors) for b in self.buffers])
        mats = self.modelMats.matList if self.modelMats else []
        gamma = any(shading.flags(m) & shading.NMATFLAG_GAMMACORRECT for m in mats)
        axis = options.lightAxis() if options else 2
        # placed once from the bind pose: they stay put during animation, as in Noesis
        self.lights = shading.modelLights([b.positions for b in self.buffers], axis, gamma)
        # the bind pose bounding sphere and the skinning palette drawn, for the shadow map's fit
        pts = [b.positions for b in self.buffers if len(b.positions)]
        self.bindCenter, self.radius = NoesisShadows.boundsSphere(np.concatenate(pts) if pts else np.zeros((0, 3)))
        self.palette = None

        if not glInitTextureCompressionS3TcEXT():
            print('ERROR: glInitTextureCompressionS3TcEXT not supported')

        if self.animator.anims:
            print('Animations: ' + ', '.join('%s (%d frames)' % (a.name, a.numFrames) for a in self.animator.anims))

    # textures and passes are prepared here, once the GL context exists; `gpu` (NoesisGPU.Gpu)
    # draws with the shaders
    def render(self, gpu=None):
        self.gpu = gpu
        for buf in self.buffers:
            material = self.material(buf.material)
            buf.skip = bool(material is not None and getattr(material, "skipRender", 0))
            buf.passes = [Pass(self, buf, material, True)]
            nextPass = self.nextPass(material)
            while nextPass is not None and len(buf.passes) < MAX_PASSES:
                buf.passes.append(Pass(self, buf, nextPass, False))
                nextPass = self.nextPass(nextPass)
            buf.lightmap = None
            lmMaterial = self.material(getattr(buf.mesh, "lmMatName", None))
            if lmMaterial is not None and buf.lmUVs is not None:
                buf.lightmap = (self.diffuseTexture(lmMaterial, None), shading.lightmapBlend(lmMaterial),
                                bool(shading.flags2(lmMaterial) & shading.NMATFLAG2_LMMASK))
        # the renderer's mesh draw order (noegl_opengl.dll 18000adc0)
        self.order = sorted(range(len(self.buffers)),
                            key=lambda i: shading.drawOrderKey(self.material(self.buffers[i].material), i))

    def material(self, materialName):
        if not materialName or not self.modelMats:
            return None
        return next((x for x in self.modelMats.matList if x.name == materialName), None)

    def nextPass(self, material):
        """The material's setNextPass material (a NoeMaterial, a matList index or a name)."""
        nextPass = getattr(material, "nextPass", None) if material is not None else None
        if nextPass is None or nextPass == "" or (isinstance(nextPass, int) and nextPass < 0):
            return None
        if isinstance(nextPass, int):
            mats = self.modelMats.matList if self.modelMats else []
            return mats[nextPass] if nextPass < len(mats) else None
        if isinstance(nextPass, str):
            return self.material(nextPass)
        return nextPass

    def update(self, seconds, animate=True):
        if animate:
            self.animator.advance(seconds)
        palette = self.animator.skinMatrices() if animate else None
        self.palette = palette
        for buf in self.buffers:
            if palette is not None:
                buf.skin(palette)
            else:
                buf.bindPose()

    def posedPositions(self):
        """The drawn vertices as they are posed now, for framing."""
        pts = [b.drawPositions for b in self.buffers if len(b.drawPositions) and not getattr(b, "skip", False)]
        return np.concatenate(pts) if pts else np.zeros((0, 3), np.float32)

    # drawing

    def setLights(self, p, lighting):
        """GL state for a pass: fixed-function lighting with the model's two lights (their
        colours times the material's diffuse colour, the default GL material), or unlit."""
        if not (lighting and p.lit):
            glDisable(GL_LIGHTING)
            return
        glEnable(GL_LIGHTING)
        for i, light in enumerate(self.lights):
            ambient, diffuse = shading.fixedLightColors(light, p.diffuse)
            glLightfv(GL_LIGHT0 + i, GL_AMBIENT, ambient)
            glLightfv(GL_LIGHT0 + i, GL_DIFFUSE, diffuse)
        # the renderer's scene ambient is its last light's ambient
        glLightModelfv(GL_LIGHT_MODEL_AMBIENT, shading.fixedLightColors(self.lights[-1], p.diffuse)[0])

    def placeLights(self):
        """Light positions, in the model's space (call with the view matrix loaded)."""
        for i, light in enumerate(self.lights):
            x, y, z = (float(v) for v in light["pos"])
            glLightfv(GL_LIGHT0 + i, GL_POSITION, (x, y, z, 1.0))

    def setBlend(self, blend, alphaTest):
        """Blend, depth writes and alpha test: a setBlendMode blend doesn't write depth; the
        default blend (src alpha, 1 - src alpha) does and drops fully transparent texels; the
        alpha test drops alpha below the material's threshold."""
        if blend == shading.OPAQUE:
            glDisable(GL_BLEND)
        else:
            glEnable(GL_BLEND)
            if blend == shading.DEFAULT:
                glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
                glBlendEquation(GL_FUNC_ADD)
            else:
                src, dst, useMax = blend
                glBlendFunc(src, dst)
                glBlendEquation(GL_MAX if useMax else GL_FUNC_ADD)
        glDepthMask(GL_FALSE if isinstance(blend, tuple) else GL_TRUE)
        if alphaTest > 0.0:
            glEnable(GL_ALPHA_TEST)
            glAlphaFunc(GL_GEQUAL, alphaTest)
        elif blend == shading.DEFAULT:
            glEnable(GL_ALPHA_TEST)
            glAlphaFunc(GL_GREATER, 0.0)
        else:
            glDisable(GL_ALPHA_TEST)

    def setCull(self, view, twoSided):
        if view.faceCull and not twoSided:
            glEnable(GL_CULL_FACE)
            # a mirroring view (swapHandedness) turns the triangles' winding around
            glCullFace(GL_FRONT if view.mirrored else GL_BACK)
        else:
            glDisable(GL_CULL_FACE)

    def bindTexture(self, texture, enabled):
        if texture is not None and enabled and self.textureTargets.get(texture, GL_TEXTURE_2D) == GL_TEXTURE_2D:
            glEnable(GL_TEXTURE_2D)
            glBindTexture(GL_TEXTURE_2D, texture)
        else:
            glDisable(GL_TEXTURE_2D)

    def drawPass(self, buf, p, view):
        self.setLights(p, view.lighting)
        self.setBlend(p.blend, p.alphaTest)
        self.setCull(view, p.twoSided)
        if p.decal:
            # NMATFLAG2_DECAL: the renderer's default polygon offset
            glEnable(GL_POLYGON_OFFSET_FILL)
            glPolygonOffset(-2.0, -2.0)
        else:
            glDisable(GL_POLYGON_OFFSET_FILL)
        self.bindTexture(p.texture, view.textures)
        if p.vertexColors:
            colors = buf.colors * np.array(p.diffuse, np.float32) if p.colorTimesDiffuse else buf.colors
            glEnableClientState(GL_COLOR_ARRAY)
            glColorPointer(4, GL_FLOAT, 0, np.ascontiguousarray(colors, np.float32))
        else:
            glDisableClientState(GL_COLOR_ARRAY)
            glColor4f(*p.diffuse)
        glTexCoordPointer(2, GL_FLOAT, 0, buf.lmUVs if p.useLmUVs else buf.uvs)
        glDrawElements(GL_TRIANGLES, buf.triangles.size, GL_UNSIGNED_INT, buf.triangles)

    def beginArrays(self, buf):
        glVertexPointer(3, GL_FLOAT, 0, buf.drawPositions)
        glNormalPointer(GL_FLOAT, 0, buf.drawNormals)

    def draw(self, view):
        """The model's meshes in the renderer's order, each with its passes."""
        self.placeLights()
        glEnable(GL_NORMALIZE)
        glFrontFace(GL_CCW)
        glEnableClientState(GL_VERTEX_ARRAY)
        glEnableClientState(GL_NORMAL_ARRAY)
        glEnableClientState(GL_TEXTURE_COORD_ARRAY)
        for i in self.order:
            buf = self.buffers[i]
            if not len(buf.triangles) or buf.skip:
                continue
            self.beginArrays(buf)
            for p in buf.passes:
                if p.shading is not None and self.drawShaded(buf, p, view):
                    continue
                if self.gpu is not None:
                    glUseProgram(0)
                self.drawPass(buf, p, view)
        self.endShaded()
        self.endDraw()

    def drawShaded(self, buf, p, view):
        """A pass drawn by its shader (the path under the view's lighting switches); False when
        the shader is not available (the caller draws it fixed-function)."""
        path = shading.effectivePath(p.shading, view.lighting, view.perPixel)
        programs = self.gpu.programs
        program = programs.get(path, p.shading.mask)
        if program is None:
            return False
        programs.use(program)
        for name, value in p.uniforms.items():
            program.set(name, value)
        for unit, target, texture in p.units:
            glActiveTexture(GL_TEXTURE0 + unit)
            glBindTexture(target, texture)
        glActiveTexture(GL_TEXTURE0)
        glDisable(GL_LIGHTING)
        self.setBlend(p.blend, 0.0)
        # the shader discards below the alpha test (and fully transparent texels with the
        # default blend)
        glDisable(GL_ALPHA_TEST)
        self.setCull(view, p.twoSided)
        if p.decal:
            glEnable(GL_POLYGON_OFFSET_FILL)
            glPolygonOffset(-2.0, -2.0)
        else:
            glDisable(GL_POLYGON_OFFSET_FILL)
        glClientActiveTexture(GL_TEXTURE0)
        glTexCoordPointer(2, GL_FLOAT, 0, buf.lmUVs if p.useLmUVs else buf.uvs)
        # uv1: the lightmap uvs; uv2: the first uvs (noesis_py has no third set)
        glClientActiveTexture(GL_TEXTURE1)
        glEnableClientState(GL_TEXTURE_COORD_ARRAY)
        glTexCoordPointer(2, GL_FLOAT, 0, buf.lmUVs if buf.lmUVs is not None else buf.zeroUVs())
        glClientActiveTexture(GL_TEXTURE2)
        glEnableClientState(GL_TEXTURE_COORD_ARRAY)
        glTexCoordPointer(2, GL_FLOAT, 0, buf.uvs)
        glClientActiveTexture(GL_TEXTURE0)
        if buf.colors is not None:
            glEnableClientState(GL_COLOR_ARRAY)
            glColorPointer(4, GL_FLOAT, 0, buf.colors)
        else:
            glDisableClientState(GL_COLOR_ARRAY)
            glColor4f(1.0, 1.0, 1.0, 1.0)
        if buf.drawTangents is not None:
            glEnableVertexAttribArray(TANGENT_ATTRIB)
            glVertexAttribPointer(TANGENT_ATTRIB, 4, GL_FLOAT, GL_FALSE, 0, buf.drawTangents)
        else:
            glDisableVertexAttribArray(TANGENT_ATTRIB)
            glVertexAttrib4f(TANGENT_ATTRIB, 0.0, 0.0, 0.0, 1.0)
        glDrawElements(GL_TRIANGLES, buf.triangles.size, GL_UNSIGNED_INT, buf.triangles)
        return True

    def endShaded(self):
        if self.gpu is None:
            return
        glUseProgram(0)
        glDisableVertexAttribArray(TANGENT_ATTRIB)
        for unit in (GL_TEXTURE1, GL_TEXTURE2):
            glClientActiveTexture(unit)
            glDisableClientState(GL_TEXTURE_COORD_ARRAY)
        glClientActiveTexture(GL_TEXTURE0)
        for unit in sorted(UNITS.values(), reverse=True):
            glActiveTexture(GL_TEXTURE0 + unit)
            glBindTexture(GL_TEXTURE_2D, 0)
            glBindTexture(GL_TEXTURE_CUBE_MAP, 0)

    def posedCenter(self):
        """Where the model went (for the shadow map's fit)."""
        return NoesisShadows.posedCenter(self.bindCenter, self.palette)

    def drawShadowCasters(self, fit):
        """The meshes into the shadow map (NoesisGPU.ShadowMap bound): depth only, cut where a
        blending material's texture alpha is below max(alpha test, 0.5); meshes around the
        whole shadowed area cast none."""
        program = self.gpu.programs.shadowProgram()
        glUseProgram(program.id)
        program.set("uLightVP", fit.viewProj.T.reshape(-1))
        glDisable(GL_CULL_FACE)
        glDisable(GL_BLEND)
        glDisable(GL_ALPHA_TEST)
        glDepthMask(GL_TRUE)
        glEnableClientState(GL_VERTEX_ARRAY)
        glClientActiveTexture(GL_TEXTURE0)
        glEnableClientState(GL_TEXTURE_COORD_ARRAY)
        glActiveTexture(GL_TEXTURE0)
        for buf in self.buffers:
            if not len(buf.triangles) or buf.skip:
                continue
            if fit.area is not None and NoesisShadows.encloses(buf.bounds, *fit.area):
                continue
            main = buf.passes[0]
            program.set("uDiffuse", main.diffuse)
            program.set("uParams", (main.alphaTest, 0.0 if main.blend == shading.OPAQUE else 1.0, 0.0, 0.0))
            glBindTexture(GL_TEXTURE_2D, main.texture or self.gpu.defaults.white)
            glVertexPointer(3, GL_FLOAT, 0, buf.drawPositions)
            glTexCoordPointer(2, GL_FLOAT, 0, buf.lmUVs if main.useLmUVs else buf.uvs)
            glDrawElements(GL_TRIANGLES, buf.triangles.size, GL_UNSIGNED_INT, buf.triangles)
        glBindTexture(GL_TEXTURE_2D, 0)
        glUseProgram(0)
        self.endDraw()

    def drawLightmaps(self, view):
        """The lightmap passes (NoeMesh.setLightmap): the lightmap material's texture over the
        mesh through its lightmap uvs, with its blend or multiply, unlit; NMATFLAG2_LMMASK
        drops it where the mesh's diffuse alpha is below 0.5. Lightmaps are baked lighting and
        shadows: off with occlusion (O), and only in the final view."""
        if not view.textures or view.off & switches.OFF_OCCLUSION or view.viewMode != 0:
            return
        bufs = [b for b in self.buffers if getattr(b, "lightmap", None) and b.lightmap[0] is not None
                and len(b.triangles) and not b.skip]
        if not bufs:
            return
        glDisable(GL_LIGHTING)
        glDisable(GL_POLYGON_OFFSET_FILL)
        glDisableClientState(GL_COLOR_ARRAY)
        glColor4f(1.0, 1.0, 1.0, 1.0)
        glEnableClientState(GL_VERTEX_ARRAY)
        for buf in bufs:
            texture, blend, mask = buf.lightmap
            main = buf.passes[0]
            self.setBlend(blend, 0.0)
            self.setCull(view, main.twoSided)
            glVertexPointer(3, GL_FLOAT, 0, buf.drawPositions)
            if mask and main.texture is not None:
                # unit 0: the mesh's texture, for its alpha only; unit 1: the lightmap's colour
                glActiveTexture(GL_TEXTURE0)
                glClientActiveTexture(GL_TEXTURE0)
                glEnableClientState(GL_TEXTURE_COORD_ARRAY)
                glTexCoordPointer(2, GL_FLOAT, 0, buf.lmUVs if main.useLmUVs else buf.uvs)
                self.bindTexture(main.texture, True)
                glActiveTexture(GL_TEXTURE1)
                glClientActiveTexture(GL_TEXTURE1)
                glEnableClientState(GL_TEXTURE_COORD_ARRAY)
                glTexCoordPointer(2, GL_FLOAT, 0, buf.lmUVs)
                self.bindTexture(texture, True)
                glTexEnvi(GL_TEXTURE_ENV, GL_TEXTURE_ENV_MODE, GL_COMBINE)
                glTexEnvi(GL_TEXTURE_ENV, GL_COMBINE_RGB, GL_REPLACE)
                glTexEnvi(GL_TEXTURE_ENV, GL_SOURCE0_RGB, GL_TEXTURE)
                glTexEnvi(GL_TEXTURE_ENV, GL_COMBINE_ALPHA, GL_REPLACE)
                glTexEnvi(GL_TEXTURE_ENV, GL_SOURCE0_ALPHA, GL_PREVIOUS)
                glEnable(GL_ALPHA_TEST)
                glAlphaFunc(GL_GEQUAL, 0.5)
                glDrawElements(GL_TRIANGLES, buf.triangles.size, GL_UNSIGNED_INT, buf.triangles)
                glTexEnvi(GL_TEXTURE_ENV, GL_TEXTURE_ENV_MODE, GL_MODULATE)
                glDisable(GL_TEXTURE_2D)
                glDisableClientState(GL_TEXTURE_COORD_ARRAY)
                glActiveTexture(GL_TEXTURE0)
                glClientActiveTexture(GL_TEXTURE0)
            else:
                glEnableClientState(GL_TEXTURE_COORD_ARRAY)
                glTexCoordPointer(2, GL_FLOAT, 0, buf.lmUVs)
                self.bindTexture(texture, True)
                # the lightmap replaces the colour (its alpha too), then blends
                glTexEnvi(GL_TEXTURE_ENV, GL_TEXTURE_ENV_MODE, GL_REPLACE)
                glDisable(GL_ALPHA_TEST)
                glDrawElements(GL_TRIANGLES, buf.triangles.size, GL_UNSIGNED_INT, buf.triangles)
                glTexEnvi(GL_TEXTURE_ENV, GL_TEXTURE_ENV_MODE, GL_MODULATE)
        self.endDraw()

    def drawWireframe(self, color=(1.0, 1.0, 1.0, 1.0)):
        """Just the triangles' edges, unlit and untextured."""
        glDisable(GL_LIGHTING)
        glDisable(GL_TEXTURE_2D)
        glDisable(GL_BLEND)
        glDisable(GL_ALPHA_TEST)
        glDisable(GL_CULL_FACE)
        glDisable(GL_POLYGON_OFFSET_FILL)
        glDisableClientState(GL_COLOR_ARRAY)
        glColor4f(*color)
        glPolygonMode(GL_FRONT_AND_BACK, GL_LINE)
        glEnableClientState(GL_VERTEX_ARRAY)
        for buf in self.buffers:
            if len(buf.triangles) and not getattr(buf, "skip", False):
                glVertexPointer(3, GL_FLOAT, 0, buf.drawPositions)
                glDrawElements(GL_TRIANGLES, buf.triangles.size, GL_UNSIGNED_INT, buf.triangles)
        glPolygonMode(GL_FRONT_AND_BACK, GL_FILL)
        self.endDraw()

    def drawSkeleton(self, animated=True):
        """Bones as lines from each joint to its parent, over the meshes."""
        joints = self.animator.joints(animated)
        if joints is None:
            return
        positions, parents = joints
        lines = [(positions[p], positions[i]) for i, p in enumerate(parents) if p >= 0]
        glDisable(GL_LIGHTING)
        glDisable(GL_TEXTURE_2D)
        glDisable(GL_BLEND)
        glDisable(GL_ALPHA_TEST)
        glDisable(GL_DEPTH_TEST)
        glDisableClientState(GL_COLOR_ARRAY)
        glEnableClientState(GL_VERTEX_ARRAY)
        if lines:
            glColor4f(0.0, 1.0, 0.0, 1.0)
            glVertexPointer(3, GL_FLOAT, 0, np.ascontiguousarray(np.array(lines, np.float32).reshape(-1, 3)))
            glDrawArrays(GL_LINES, 0, len(lines) * 2)
        glColor4f(1.0, 1.0, 0.0, 1.0)
        glPointSize(4.0)
        glVertexPointer(3, GL_FLOAT, 0, np.ascontiguousarray(positions, np.float32))
        glDrawArrays(GL_POINTS, 0, len(positions))
        glEnable(GL_DEPTH_TEST)
        self.endDraw()

    def endDraw(self):
        glDisableClientState(GL_COLOR_ARRAY)
        glColor4f(1.0, 1.0, 1.0, 1.0)
        glDisableClientState(GL_TEXTURE_COORD_ARRAY)
        glDisableClientState(GL_NORMAL_ARRAY)
        glDisableClientState(GL_VERTEX_ARRAY)
        glDepthMask(GL_TRUE)
        glDisable(GL_ALPHA_TEST)
        glDisable(GL_BLEND)
        glBlendEquation(GL_FUNC_ADD)
        glDisable(GL_CULL_FACE)
        glDisable(GL_POLYGON_OFFSET_FILL)
        glDisable(GL_TEXTURE_2D)

    # textures

    def diffuseTexture(self, material, fallbackName):
        """The GL texture of a material's diffuse (materialTextures)."""
        name = getattr(material, "texName", None) if material is not None else None
        texture = self.textureListEntry(name)
        if texture is not None:
            return self.loadNoeTexture(texture)
        return self.autoLoad(name or fallbackName, quiet=not name)

    def materialTextures(self, material, fallbackName, mainPass):
        """The GL textures (None: none) of a material's diffuse, normal, specular, opacity,
        occlusion and environment maps (openoesis host.py _materialTextures): from the model's
        texList, plus the engine's auto-load (noesis.dll 1801203b0): the diffuse when
        unresolved (its texName, else `fallbackName`: the mesh's material name; next passes
        have none); with autoLoadNonDiffuse (on by default, as in openoesis) also the normal,
        specular and occlusion maps and a cube map environment; a main PBR material with
        diffuse, normal and specular maps gets a missing cube map environment loaded
        regardless. Opacity maps are never auto-loaded. Nothing is read from disk with
        setPreviewOption("noTextureLoad")."""
        def get(attr):
            return (getattr(material, attr, None) or None) if material is not None else None

        slots = {k: self.textureById(get(a)) for k, a in SLOTS}
        # the environment map must be a cube map, the others flat
        for k in slots:
            cube = slots[k] is not None and self.textureTargets.get(slots[k]) == GL_TEXTURE_CUBE_MAP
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
        """The GL texture of a texList entry by name, None without one."""
        texture = self.textureListEntry(name)
        return self.loadNoeTexture(texture) if texture is not None else None

    def textureListEntry(self, name):
        if not name or not self.modelMats:
            return None
        return next((x for x in self.modelMats.texList if x.name == name), None)

    def textureByName(self, name):
        """GL texture for a model texture name (2D or cube), loading it on first use."""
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
        isCube = textureId is not None and self.textureTargets.get(textureId) == GL_TEXTURE_CUBE_MAP
        if (cube and not isCube) or (flat and isCube):
            return None
        return textureId

    def loadFileTexture(self, name, path):
        """A texture file: by a plugin image handler for its extension (loadRGBA), else pygame."""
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
        try:
            surf = pygame.image.load(path)
        except pygame.error as e:
            print('Failed to load %s: %s' % (path, e))
            return None
        if surf.get_bitsize() == 24:
            data, internalType = pygame.image.tobytes(surf, 'RGB'), GL_RGB
        else:
            if surf.get_bitsize() != 32:
                surf = surf.convert_alpha()
            data, internalType = pygame.image.tobytes(surf, 'RGBA'), GL_RGBA
        width, height = surf.get_size()
        return self.loadTextureFromData(name, data, width, height, internalType)

    def loadNoeTexture(self, texture):
        name = texture.name

        if name in self.loadedTextures:
            return self.loadedTextures[name]

        width = texture.width
        height = texture.height
        data = texture.pixelData
        pixelType = texture.pixelType
        internalType = PIXELFORMAT_TO_OPENGL_INTERNAL_TYPE.get(pixelType)
        cube = bool(getattr(texture, "flags", 0) & getattr(noesis, "NTEXFLAG_CUBEMAP", 0))
        if internalType is None:
            # other pixel types decoded to RGBA32 (ATI1/ATI2 normal maps, ...)
            data = self.decodeRGBA(texture, 6 if cube else 1)
            if data is None:
                print('Unsupported texture pixel type %s: %s' % (pixelType, name))
                self.loadedTextures[name] = None
                return None
            internalType = GL_RGBA
        if cube:
            return self.loadCubeFromData(name, data, width, height, internalType)

        return self.loadTextureFromData(texture.name, data, width, height, internalType)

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

    def loadCubeFromData(self, name, data, width, height, internalType):
        """Cube map: the six faces (+X -X +Y -Y +Z -Z) stored one after another."""
        textureId = glGenTextures(1)
        glBindTexture(GL_TEXTURE_CUBE_MAP, textureId)
        size = len(data) // 6
        for i, target in enumerate(CUBE_FACES):
            face = bytes(data[i * size:(i + 1) * size])
            if internalType in (GL_RGB, GL_RGBA):
                glPixelStorei(GL_UNPACK_ALIGNMENT, 1)
                glTexImage2D(target, 0, internalType, width, height, 0, internalType, GL_UNSIGNED_BYTE, face)
            else:
                glCompressedTexImage2D(target, 0, internalType, width, height, 0, face)
        glTexParameteri(GL_TEXTURE_CUBE_MAP, GL_TEXTURE_MIN_FILTER, GL_LINEAR)
        glTexParameteri(GL_TEXTURE_CUBE_MAP, GL_TEXTURE_MAG_FILTER, GL_LINEAR)
        for wrap in (GL_TEXTURE_WRAP_S, GL_TEXTURE_WRAP_T, GL_TEXTURE_WRAP_R):
            glTexParameteri(GL_TEXTURE_CUBE_MAP, wrap, GL_CLAMP_TO_EDGE)
        glBindTexture(GL_TEXTURE_CUBE_MAP, 0)
        self.loadedTextures[name] = textureId
        self.textureTargets[textureId] = GL_TEXTURE_CUBE_MAP
        self.textureSizes[textureId] = width
        return textureId

    def loadTextureFromData(self, name, data, width, height, internalType):
        textureId = glGenTextures(1)
        glBindTexture(GL_TEXTURE_2D, textureId)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_REPEAT)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_REPEAT)

        if internalType == GL_RGB or internalType == GL_RGBA:
            glPixelStorei(GL_UNPACK_ALIGNMENT, 1)  # rows are tightly packed (GL expects 4-byte rows)
            glTexImage2D(GL_TEXTURE_2D, 0, internalType, width, height, 0, internalType, GL_UNSIGNED_BYTE, data)
        else:
            glCompressedTexImage2D(GL_TEXTURE_2D, 0, internalType, width, height, 0, data)

        self.loadedTextures[name] = textureId
        return textureId
