"""The preview's GPU side, on wgpu (wgpu-py): a port of openoesis-gui's renderer (noesis_rs
crates/openoesis-app/src/render.rs, pbr_env.rs) drawing with its shaders (lib/shaders/
preview.wgsl, pbr_env.wgsl; overlay.wgsl is noesis_py's own: the window blit, the overlays and
the skeleton's joints).

- One device; the models render into a 4x multisampled RGBA8 target with a reversed-Z
  Depth32Float buffer, resolved into a texture that the window shows (blit + overlays) or a
  screenshot reads back.
- Pipelines per (blend, decal, faces culled), made on first use; bind groups as render.rs's:
  0 the frame (Globals, the shadow map and its comparison sampler), 1 the mesh pass
  (MeshUniform, its textures and samplers), 2 the model's bones (a storage buffer of its
  skinning palette: meshes with up to 4 weights a vertex are skinned in the vertex shader,
  the others on the CPU).
- The shadow map pass, the meshes in the renderer's draw order with their next passes, the
  lightmap passes, the wireframe and the skeleton, as render.rs draws them.
- Textures: RGBA8, or BC1-3 as they are when the device has texture-compression-bc (else the
  loader decodes them); cube maps as 6-layer textures; the PBR environment inputs (prefiltered
  cube with mips, irradiance cube, BRDF integration map) made with pbr_env.wgsl's compute
  shaders.

The pure parts (meshUniform, globalsData, blendState, edges) need no device and are tested in
tests/viewer/test_renderer.py.
"""
import os

import numpy as np

import NoesisShading as shading
from NoesisShadows import SHADOW_SIZE

SHADER_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "shaders")

COLOR_FORMAT = "rgba8unorm"
DEPTH_FORMAT = "depth32float"
#: the window's surface format (not sRGB: the shaders write display values, as GL does)
SURFACE_FORMAT = "bgra8unorm"
SAMPLES = 4
ENV_FORMAT = "rgba16float"

#: preview.wgsl's PATH_LIGHTMAP
PATH_LIGHTMAP = 4

#: the wireframe's colour (noesis_py's white lines)
WIRE_COLOR = (1.0, 1.0, 1.0, 1.0)
#: the skeleton: bones green, joints yellow squares 4 pixels wide
BONE_COLOR = (0.0, 1.0, 0.0, 1.0)
JOINT_COLOR = (1.0, 1.0, 0.0, 1.0)
JOINT_HALF_SIZE = 2.0

# the PBR environment inputs (pbr_env.rs): Noesis' option defaults ("Prefilter sample count",
# "Irradiance map size") are set at run time and were not found; these are openoesis' choices.
# noesis.dll's integration map is 128x128.
PREFILTER_SAMPLES = 64
IRRADIANCE_SIZE = 32
IRRADIANCE_SAMPLES = 1024
LUT_SIZE = 128
LUT_SAMPLES = 512

#: GL blend factor enums (NoesisShading.GL_FACTORS values) as wgpu blend factors
GL_TO_WGPU_FACTOR = {0x0: "zero", 0x1: "one", 0x300: "src", 0x301: "one-minus-src", 0x302: "src-alpha",
                     0x303: "one-minus-src-alpha", 0x304: "dst-alpha", 0x305: "one-minus-dst-alpha",
                     0x306: "dst", 0x307: "one-minus-dst", 0x308: "src-alpha-saturated"}

#: compressed NoeTexture pixel types: (wgpu format, bytes per 4x4 block)
BC_FORMATS = {"bc1": ("bc1-rgba-unorm", 8), "bc2": ("bc2-rgba-unorm", 16), "bc3": ("bc3-rgba-unorm", 16)}


def shaderSource(name):
    with open(os.path.join(SHADER_DIR, name), encoding="utf-8") as f:
        return f.read()


# --- pure helpers (no device) ----------------------------------------------------------------

def envMips(size):
    """The prefiltered cube's mip count: down to 1x1."""
    return max(1, int(size)).bit_length()


def meshUniform(s, alphaTest=0.0, bits=0):
    """preview.wgsl's Mesh uniform (480 bytes) of a NoesisShading.Shading: `bits` as
    render.rs sets them (1 skinned, 2 discard alpha 0 (the default blend), 16 lightmap mask,
    32 vertex colours times the diffuse); the vertex colours bit and the path without per-pixel
    lighting come from the shading."""
    out = np.zeros(120, np.float32)
    u = out.view(np.uint32)
    out[0:4] = s.diffuse
    out[4:8] = s.spec
    mask = int(s.mask)
    u[8] = mask & 0xffffffff
    u[9] = (mask >> 32) & 0xffffffff
    u[10] = s.path
    u[11] = int(bits) | (int(bool(s.vertexColors)) << 3) | (int(s.fallback) << 16)
    out[12:16] = (alphaTest, s.fixed[0], s.fixed[1], 0.0)
    rows = (s.l1clrdif, s.l2clrdif, s.l1clramb, s.l2clramb, s.l1expon, s.l2expon, s.lposa, s.lposb, s.envm,
            s.envInfo, s.rimClr, s.rimOfs, s.rimPowWid, s.roughMetal, s.brdfClamp, s.aniso, s.envUVWScale,
            s.occlScale, s.bnrf, (1.0, 1.0, 0.0, 0.0))
    for i, row in enumerate(rows):
        out[16 + i * 4:20 + i * 4] = row
    out[96:112] = s.swizzle
    # sprite, sprite_size: off
    return out.tobytes()


def column(m):
    """A column-vector 4x4 matrix as WGSL reads a mat4x4 (column-major)."""
    return np.asarray(m, np.float64).T.reshape(-1)


#: GL clip depth (-1..1) to wgpu's (0..1), for the shadow map's light view-projection
GL_TO_WGPU_DEPTH = np.array([[1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0], [0.0, 0.0, 0.5, 0.5], [0.0, 0.0, 0.0, 1.0]])


#: the depth of one pixel of the multisampled depth buffer: the nearest of its samples (the
#: largest with reversed-Z; 0 is the background); multisampled textures can't be copied to a
#: buffer, so one compute thread loads it (render.rs PICK_SHADER)
PICK_SHADER = """
@group(0) @binding(0) var depth: texture_depth_multisampled_2d;
@group(0) @binding(1) var<uniform> pixel: vec4<u32>;
@group(0) @binding(2) var<storage, read_write> out: array<f32>;

@compute @workgroup_size(1)
fn pick() {
    var d = 0.0;
    let n = i32(textureNumSamples(depth));
    for (var i = 0; i < n; i = i + 1) {
        d = max(d, textureLoad(depth, vec2<i32>(pixel.xy), i));
    }
    out[0] = d;
}
"""


def unproject(viewProj, px, py, width, height, depth):
    """World position of pixel (px, py) (top-left origin) at clip depth `depth` (0..1, 0 the
    background with reversed-Z) under `viewProj` (column vectors), None for the background
    (camera.rs unproject)."""
    if not (0.0 < depth <= 1.0) or width <= 0 or height <= 0:
        return None
    ndc = np.array([(px + 0.5) / width * 2.0 - 1.0, 1.0 - (py + 0.5) / height * 2.0, depth, 1.0])
    p = np.linalg.inv(viewProj) @ ndc
    if abs(p[3]) <= 1e-12:
        return None
    q = p[:3] / p[3]
    return q if np.isfinite(q).all() else None


def globalsData(view, proj, state, shadow=None):
    """preview.wgsl's Globals (256 bytes): the camera (`view`, `proj`: column-vector matrices,
    proj reversed-Z), the view switches of a NoesisViewer.ViewState and the shadow map
    (a NoesisShadows.ShadowFit, its projection GL's)."""
    out = np.zeros(64, np.float32)
    u = out.view(np.uint32)
    view = np.asarray(view, np.float64)
    out[0:16] = column(np.asarray(proj, np.float64) @ view)
    inv = np.linalg.inv(view)
    out[16:20] = inv[:, 3]
    out[20:24] = (float(state.lighting), float(state.textures), float(state.perPixel), state.exposure)
    out[24:28] = WIRE_COLOR
    out[28:31] = inv[:3, 0]
    out[32:35] = inv[:3, 1]
    out[36:39] = -inv[:3, 2]
    u[40] = state.off
    u[41] = state.viewMode
    if shadow is not None:
        out[44:60] = column(GL_TO_WGPU_DEPTH @ shadow.viewProj)
        out[60:64] = (1.0, shadow.offset, 1.0 / SHADOW_SIZE, 0.0)
    else:
        out[44:60] = column(np.eye(4))
    return out.tobytes()


def blendState(blend):
    """A NoesisShading.blendOf value as a wgpu blend state (None: opaque)."""
    if blend == shading.OPAQUE:
        return None
    if blend == shading.DEFAULT:
        c = {"operation": "add", "src_factor": "src-alpha", "dst_factor": "one-minus-src-alpha"}
        return {"color": c, "alpha": c}
    src, dst, useMax = blend
    if useMax:
        # the max equation ignores the factors (as in GL)
        c = {"operation": "max", "src_factor": "one", "dst_factor": "one"}
    else:
        c = {"operation": "add", "src_factor": GL_TO_WGPU_FACTOR.get(src, "one"),
             "dst_factor": GL_TO_WGPU_FACTOR.get(dst, "zero")}
    return {"color": c, "alpha": c}


def edges(triangles):
    """The triangles' unique edges as line-list indices (uint32), for the wireframe."""
    t = np.asarray(triangles, np.uint32).reshape(-1, 3)
    if not len(t):
        return np.zeros(0, np.uint32)
    e = np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]])
    e.sort(axis=1)
    return np.unique(e, axis=0).astype(np.uint32).reshape(-1)


def uvPairs(uv0, uv1, n):
    """uv0 and uv1 per vertex (4 floats, render.rs interleave_uvs): a missing set reads zeros."""
    out = np.zeros((n, 4), np.float32)
    if uv0 is not None and len(uv0) == n:
        out[:, :2] = uv0
    if uv1 is not None and len(uv1) == n:
        out[:, 2:] = uv1
    return out


# --- the device ------------------------------------------------------------------------------

def requestDevice():
    """(adapter, device): the high-performance adapter, with BC texture compression when it
    has it."""
    import wgpu
    adapter = wgpu.gpu.request_adapter_sync(power_preference="high-performance")
    if adapter is None:
        raise RuntimeError("no GPU adapter (wgpu)")
    features = [f for f in ("texture-compression-bc",) if f in adapter.features]
    device = adapter.request_device_sync(required_features=features)
    return adapter, device


class Texture:
    """A texture on the GPU: `view` (2D, or cube with `cube`), `size` (a cube's face size),
    `first` (a cube's first face as a 2D view)."""

    def __init__(self, texture, view, cube=False, size=0, first=None):
        self.texture, self.view, self.cube, self.size, self.first = texture, view, cube, size, first
        self.width, self.height = texture.size[0], texture.size[1]


class Bones:
    """A model's skinning palette: its storage buffer and bind group."""

    def __init__(self, buffer, bind, count):
        self.buffer, self.bind, self.count = buffer, bind, count


class GpuMesh:
    """A MeshBuffers' vertex and index buffers (render.rs vertex_layouts: positions, normals,
    uv0+uv1, colours, joints, weights, tangents, uv2). The vertex shader skins the bind pose
    by the joints and weights (MeshBuffers.gpuSkin); for meshes the CPU skins, positions,
    normals and tangents are rewritten when the skinning changed them."""

    def __init__(self, renderer, buf):
        import wgpu
        device = self.device = renderer.device
        n = len(buf.positions)
        self.n = n
        vb = wgpu.BufferUsage.VERTEX
        self.cpuSkin = buf.skinned and not buf.gpuSkin
        dyn = vb | wgpu.BufferUsage.COPY_DST if self.cpuSkin else vb

        def make(data, usage=vb):
            data = np.ascontiguousarray(data)
            return device.create_buffer_with_data(data=data.tobytes() if data.nbytes else bytes(16), usage=usage)

        self.buf = buf
        self.positions = make(np.asarray(buf.drawPositions, np.float32), dyn)
        self.normals = make(np.asarray(buf.drawNormals, np.float32), dyn)
        tangents = buf.drawTangents if buf.drawTangents is not None else np.zeros((n, 4), np.float32)
        self.tangents = make(np.asarray(tangents, np.float32), dyn)
        colors = buf.colors if buf.colors is not None else np.ones((n, 4), np.float32)
        self.colors = make(np.asarray(colors, np.float32))
        if buf.gpuSkin:
            joints, weights = buf.gpuJoints()
            self.joints, self.weights = make(joints), make(weights)
        else:
            self.joints = self.weights = make(np.zeros((n, 4), np.float32))
        # the third uv set, else the first (noegl_opengl.dll's attribNUV.zw): noesis_py has none
        self.uv2 = make(np.asarray(buf.uvs, np.float32))
        self._uvs = {}
        self.index = make(np.asarray(buf.triangles, np.uint32).reshape(-1), wgpu.BufferUsage.INDEX)
        self.count = int(np.asarray(buf.triangles).size)
        self._wire = None
        self.version = buf.version

    def uvs(self, useLmUVs):
        """uv0 (the lightmap uvs with NMATFLAG_USELMUVS) and uv1 (the lightmap uvs)."""
        if useLmUVs not in self._uvs:
            import wgpu
            buf = self.buf
            uv0 = buf.lmUVs if useLmUVs and buf.lmUVs is not None else buf.uvs
            data = uvPairs(uv0, buf.lmUVs, self.n)
            self._uvs[useLmUVs] = self.device.create_buffer_with_data(
                data=data.tobytes() if data.nbytes else bytes(16), usage=wgpu.BufferUsage.VERTEX)
        return self._uvs[useLmUVs]

    def wire(self):
        if self._wire is None:
            import wgpu
            e = edges(self.buf.triangles)
            self._wire = (self.device.create_buffer_with_data(data=e.tobytes() if e.nbytes else bytes(16),
                                                         usage=wgpu.BufferUsage.INDEX), int(e.size))
        return self._wire

    def sync(self, queue):
        """Upload the skinned positions, normals and tangents if they changed."""
        buf = self.buf
        if self.version == buf.version or not self.cpuSkin:
            return
        self.version = buf.version
        if not self.n:
            return
        queue.write_buffer(self.positions, 0, np.ascontiguousarray(buf.drawPositions, np.float32).tobytes())
        queue.write_buffer(self.normals, 0, np.ascontiguousarray(buf.drawNormals, np.float32).tobytes())
        if buf.drawTangents is not None:
            queue.write_buffer(self.tangents, 0, np.ascontiguousarray(buf.drawTangents, np.float32).tobytes())

    def bindVertices(self, rpass, useLmUVs):
        for slot, b in enumerate((self.positions, self.normals, self.uvs(useLmUVs), self.colors, self.joints,
                                  self.weights, self.tangents, self.uv2)):
            rpass.set_vertex_buffer(slot, b)


class EnvGenerator:
    """The PBR shader's environment inputs (pbr_env.rs Generator)."""

    def __init__(self, device):
        self.device = device
        module = device.create_shader_module(code=shaderSource("pbr_env.wgsl"))
        self.prefilter = device.create_compute_pipeline(layout="auto", compute={"module": module, "entry_point": "prefilter"})
        self.irradiance = device.create_compute_pipeline(layout="auto", compute={"module": module, "entry_point": "irradiance"})
        self.brdf = device.create_compute_pipeline(layout="auto", compute={"module": module, "entry_point": "brdf_lut"})
        self.sampler = device.create_sampler(mag_filter="linear", min_filter="linear")

    def _run(self, encoder, pipeline, info, texel, source, out, layers):
        import wgpu
        params = np.zeros(8, np.float32)
        params.view(np.uint32)[0:4] = info
        params[4:8] = texel
        ubuf = self.device.create_buffer_with_data(data=params.tobytes(), usage=wgpu.BufferUsage.UNIFORM)
        entries = [{"binding": 0, "resource": {"buffer": ubuf, "offset": 0, "size": ubuf.size}}]
        if source is not None:
            entries += [{"binding": 1, "resource": source}, {"binding": 2, "resource": self.sampler}]
        entries.append({"binding": 3, "resource": out})
        bind = self.device.create_bind_group(layout=pipeline.get_bind_group_layout(0), entries=entries)
        cpass = encoder.begin_compute_pass()
        cpass.set_pipeline(pipeline)
        cpass.set_bind_group(0, bind)
        groups = (info[1] + 7) // 8
        cpass.dispatch_workgroups(groups, groups, layers)
        cpass.end()

    def _texture(self, size, layers, mips=1):
        import wgpu
        return self.device.create_texture(
            size=(size, size, layers), mip_level_count=mips, format=ENV_FORMAT,
            usage=wgpu.TextureUsage.TEXTURE_BINDING | wgpu.TextureUsage.STORAGE_BINDING)

    @staticmethod
    def _level(texture, mip):
        return texture.create_view(dimension="2d-array", base_mip_level=mip, mip_level_count=1)

    def lut(self):
        """The BRDF integration map (u: n . v, v: roughness; x: scale, y: bias)."""
        texture = self._texture(LUT_SIZE, 1)
        encoder = self.device.create_command_encoder()
        self._run(encoder, self.brdf, (LUT_SAMPLES, LUT_SIZE, 0, 0), (0.0,) * 4, None, self._level(texture, 0), 1)
        self.device.queue.submit([encoder.finish()])
        return texture.create_view(dimension="2d")

    def envMaps(self, source, size):
        """(prefiltered cube view, mips, irradiance cube view) of an environment cube with
        `size`-pixel faces."""
        size = max(1, int(size))
        mips = envMips(size)
        prefiltered = self._texture(size, 6, mips)
        irradiance = self._texture(IRRADIANCE_SIZE, 6)
        encoder = self.device.create_command_encoder()
        for mip in range(mips):
            face = max(1, size >> mip)
            roughness = mip / float(mips - 1) if mips > 1 else 0.0
            self._run(encoder, self.prefilter, (PREFILTER_SAMPLES, face, 0, 0), (1.0 / face, roughness, 0.0, 0.0),
                      source, self._level(prefiltered, mip), 6)
        self._run(encoder, self.irradiance, (IRRADIANCE_SAMPLES, IRRADIANCE_SIZE, 0, 0),
                  (1.0 / IRRADIANCE_SIZE, 0.0, 0.0, 0.0), source, self._level(irradiance, 0), 6)
        self.device.queue.submit([encoder.finish()])
        return prefiltered.create_view(dimension="cube"), mips, irradiance.create_view(dimension="cube")


def vertexLayouts():
    """render.rs vertex_layouts: one buffer per attribute."""
    def layout(stride, fmt, location):
        return {"array_stride": stride, "step_mode": "vertex",
                "attributes": [{"format": fmt, "offset": 0, "shader_location": location}]}
    return [layout(12, "float32x3", 0), layout(12, "float32x3", 1), layout(16, "float32x4", 2),
            layout(16, "float32x4", 3), layout(16, "uint32x4", 4), layout(16, "float32x4", 5),
            layout(16, "float32x4", 6), layout(8, "float32x2", 7)]


class Target:
    """The preview's render target at one size: multisampled colour and depth, and the
    resolved colour texture (shown, or read back for screenshots)."""

    def __init__(self, device, size):
        import wgpu
        w, h = size
        att = wgpu.TextureUsage.RENDER_ATTACHMENT
        self.size = size
        self.msaa = device.create_texture(size=(w, h, 1), format=COLOR_FORMAT, sample_count=SAMPLES,
                                          usage=att).create_view()
        # also read by the pick (the depth under a pixel)
        self.depth = device.create_texture(size=(w, h, 1), format=DEPTH_FORMAT, sample_count=SAMPLES,
                                           usage=att | wgpu.TextureUsage.TEXTURE_BINDING).create_view()
        self.color = device.create_texture(size=(w, h, 1), format=COLOR_FORMAT, usage=att
                                           | wgpu.TextureUsage.TEXTURE_BINDING | wgpu.TextureUsage.COPY_SRC)
        self.view = self.color.create_view()


class Renderer:
    """The preview renderer on one device (render.rs Renderer)."""

    def __init__(self, device):
        import wgpu
        self.device = device
        self.queue = device.queue
        self.bc = "texture-compression-bc" in device.features
        self.shader = device.create_shader_module(code=shaderSource("preview.wgsl"))
        self.overlayShader = device.create_shader_module(code=shaderSource("overlay.wgsl"))
        VF = wgpu.ShaderStage.VERTEX | wgpu.ShaderStage.FRAGMENT
        F = wgpu.ShaderStage.FRAGMENT
        uniform = lambda b, vis: {"binding": b, "visibility": vis, "buffer": {"type": "uniform"}}
        tex = lambda b, dim="2d": {"binding": b, "visibility": F,
                                   "texture": {"sample_type": "float", "view_dimension": dim, "multisampled": False}}
        samp = lambda b, kind="filtering": {"binding": b, "visibility": F, "sampler": {"type": kind}}
        self.globalsLayout = device.create_bind_group_layout(entries=[
            uniform(0, VF),
            {"binding": 1, "visibility": F, "texture": {"sample_type": "depth", "view_dimension": "2d"}},
            samp(2, "comparison")])
        shadowGlobalsLayout = device.create_bind_group_layout(entries=[uniform(0, VF)])
        self.meshLayout = device.create_bind_group_layout(entries=[
            uniform(0, VF), tex(1), samp(2), tex(3), tex(4), tex(5), tex(6), tex(7, "cube"), tex(8, "cube"), tex(9),
            samp(10)])
        bonesLayout = self.bonesLayout = device.create_bind_group_layout(entries=[
            {"binding": 0, "visibility": wgpu.ShaderStage.VERTEX, "buffer": {"type": "read-only-storage"}}])
        self.modelLayout = device.create_pipeline_layout(
            bind_group_layouts=[self.globalsLayout, self.meshLayout, bonesLayout])
        lineLayout = device.create_pipeline_layout(bind_group_layouts=[self.globalsLayout])
        shadowLayout = device.create_pipeline_layout(bind_group_layouts=[shadowGlobalsLayout, self.meshLayout, bonesLayout])

        self.globals = device.create_buffer(size=256, usage=wgpu.BufferUsage.UNIFORM | wgpu.BufferUsage.COPY_DST)
        self.shadowView = device.create_texture(
            size=(SHADOW_SIZE, SHADOW_SIZE, 1), format=DEPTH_FORMAT,
            usage=wgpu.TextureUsage.RENDER_ATTACHMENT | wgpu.TextureUsage.TEXTURE_BINDING).create_view()
        shadowSampler = device.create_sampler(mag_filter="linear", min_filter="linear", compare="less-equal")
        gbuf = {"buffer": self.globals, "offset": 0, "size": 256}
        self.globalsBind = device.create_bind_group(layout=self.globalsLayout, entries=[
            {"binding": 0, "resource": gbuf}, {"binding": 1, "resource": self.shadowView},
            {"binding": 2, "resource": shadowSampler}])
        self.shadowGlobalsBind = device.create_bind_group(layout=shadowGlobalsLayout,
                                                          entries=[{"binding": 0, "resource": gbuf}])
        bones = device.create_buffer_with_data(data=column(np.eye(4)).astype(np.float32).tobytes(),
                                               usage=wgpu.BufferUsage.STORAGE)
        self.bonesBind = device.create_bind_group(layout=bonesLayout, entries=[
            {"binding": 0, "resource": {"buffer": bones, "offset": 0, "size": bones.size}}])

        layouts = vertexLayouts()
        self.layouts = layouts

        def shadowPipeline(fs):
            return device.create_render_pipeline(
                layout=shadowLayout,
                vertex={"module": self.shader, "entry_point": "vs_shadow", "buffers": layouts},
                primitive={"topology": "triangle-list"},
                depth_stencil={"format": DEPTH_FORMAT, "depth_write_enabled": True, "depth_compare": "less",
                               # against shadow acne, with the receivers' normal offset
                               "depth_bias": 2, "depth_bias_slope_scale": 2.0},
                multisample={"count": 1},
                fragment={"module": self.shader, "entry_point": fs, "targets": []} if fs else None)
        self.shadowOpaque = shadowPipeline(None)
        self.shadowCutout = shadowPipeline("fs_shadow")
        alpha = blendState(shading.DEFAULT)
        # the wireframe: just the triangles' edges (no surfaces), all of them
        self.wirePipeline = self._pipeline(self.modelLayout, ("vs_wire", "fs_wire"), layouts, "line-list", alpha,
                                           (False, "greater-equal"))
        line = [{"array_stride": 28, "step_mode": "vertex", "attributes": [
            {"format": "float32x3", "offset": 0, "shader_location": 0},
            {"format": "float32x4", "offset": 12, "shader_location": 1}]}]
        self.linePipeline = self._pipeline(lineLayout, ("vs_line", "fs_line"), line, "line-list", alpha, (False, "always"))

        # the overlay shader: screen uniform + sampler, then a texture
        self.screenLayout = device.create_bind_group_layout(entries=[uniform(0, VF), samp(1)])
        self.imageLayout = device.create_bind_group_layout(entries=[
            {"binding": 0, "visibility": F, "texture": {"sample_type": "float", "view_dimension": "2d"}}])
        overlayLayout = device.create_pipeline_layout(bind_group_layouts=[self.screenLayout, self.imageLayout])
        jointLayout = device.create_pipeline_layout(bind_group_layouts=[self.screenLayout])
        self.screen = device.create_buffer(size=80, usage=wgpu.BufferUsage.UNIFORM | wgpu.BufferUsage.COPY_DST)
        self.sceneScreen = device.create_buffer(size=80, usage=wgpu.BufferUsage.UNIFORM | wgpu.BufferUsage.COPY_DST)
        linear = device.create_sampler(mag_filter="linear", min_filter="linear")
        self.screenBind = device.create_bind_group(layout=self.screenLayout, entries=[
            {"binding": 0, "resource": {"buffer": self.screen, "offset": 0, "size": 80}},
            {"binding": 1, "resource": linear}])
        self.sceneScreenBind = device.create_bind_group(layout=self.screenLayout, entries=[
            {"binding": 0, "resource": {"buffer": self.sceneScreen, "offset": 0, "size": 80}},
            {"binding": 1, "resource": linear}])
        joint = [{"array_stride": 28, "step_mode": "instance", "attributes": [
            {"format": "float32x3", "offset": 0, "shader_location": 0},
            {"format": "float32x4", "offset": 12, "shader_location": 1}]}]
        self.jointPipeline = device.create_render_pipeline(
            layout=jointLayout,
            vertex={"module": self.overlayShader, "entry_point": "vs_joint", "buffers": joint},
            primitive={"topology": "triangle-list"},
            depth_stencil={"format": DEPTH_FORMAT, "depth_write_enabled": False, "depth_compare": "always"},
            multisample={"count": SAMPLES},
            fragment={"module": self.overlayShader, "entry_point": "fs_joint",
                      "targets": [{"format": COLOR_FORMAT, "write_mask": wgpu.ColorWrite.RED | wgpu.ColorWrite.GREEN
                                   | wgpu.ColorWrite.BLUE}]})
        self.overlayLayout = overlayLayout
        self._surfacePipelines = {}

        self.sampler = device.create_sampler(address_mode_u="repeat", address_mode_v="repeat",
                                             mag_filter="linear", min_filter="linear")
        self.clampSampler = device.create_sampler(mag_filter="linear", min_filter="linear", mipmap_filter="linear")
        self.white = self.texture(1, 1, bytes([255] * 4))
        self.flatNormal = self.texture(1, 1, bytes([128, 128, 255, 255]))
        self.blackCube = self.texture(1, 1, bytes([0, 0, 0, 255] * 6), layers=6)
        self._env = None
        self._lut = None
        self.envCache = {}
        self.solid = {}
        self.target = None
        self.images = {}

    # --- pipelines ---

    def _pipeline(self, layout, entries, buffers, topology, blend, depth, bias=(0, 0.0), cull="none"):
        import wgpu
        vs, fs = entries
        return self.device.create_render_pipeline(
            layout=layout,
            vertex={"module": self.shader, "entry_point": vs, "buffers": buffers},
            primitive={"topology": topology, "cull_mode": cull, "front_face": "ccw"},
            depth_stencil={"format": DEPTH_FORMAT, "depth_write_enabled": depth[0], "depth_compare": depth[1],
                           "depth_bias": bias[0], "depth_bias_slope_scale": bias[1]},
            multisample={"count": SAMPLES},
            fragment={"module": self.shader, "entry_point": fs, "targets": [{
                "format": COLOR_FORMAT, "blend": blend,
                # the target's alpha stays 1 (the clear value), so screenshots are opaque and
                # DST_ALPHA factors see an opaque framebuffer
                "write_mask": wgpu.ColorWrite.RED | wgpu.ColorWrite.GREEN | wgpu.ColorWrite.BLUE}]})

    def solidPipeline(self, blend, decal, cull):
        """The mesh pipeline of a blend (NoesisShading.blendOf), decal depth bias and culled
        faces ("none", "back", "front"): a setBlendMode blend doesn't write depth."""
        key = (blend, decal, cull)
        if key not in self.solid:
            depth = (False, "greater-equal") if isinstance(blend, tuple) else (True, "greater")
            # glPolygonOffset(-2, -2), the renderer's default for decals (towards the camera,
            # which is +depth with reversed-Z)
            bias = (2, 2.0) if decal else (0, 0.0)
            self.solid[key] = self._pipeline(self.modelLayout, ("vs_main", "fs_main"), self.layouts, "triangle-list",
                                             blendState(blend), depth, bias, cull)
        return self.solid[key]

    # --- textures ---

    def texture(self, width, height, data, fmt="rgba8unorm", layers=1):
        """A texture of `layers` layers (6: a cube map, +X -X +Y -Y +Z -Z) from tightly packed
        pixel data: RGBA8, or BC1-3 blocks (fmt "bc1" / "bc2" / "bc3")."""
        import wgpu
        width, height = max(1, int(width)), max(1, int(height))
        limit = self.device.limits.get("max-texture-dimension-2d", 8192)
        if width > limit or height > limit:
            return None
        if fmt in BC_FORMATS:
            fmt, block = BC_FORMATS[fmt]
            rowBytes = (width + 3) // 4 * block
            rows = (height + 3) // 4
        else:
            rowBytes, rows = width * 4, height
        size = rowBytes * rows
        data = memoryview(data).cast("B") if not isinstance(data, (bytes, bytearray)) else data
        if len(data) < size * layers:
            return None
        t = self.device.create_texture(size=(width, height, layers), format=fmt,
                                       usage=wgpu.TextureUsage.TEXTURE_BINDING | wgpu.TextureUsage.COPY_DST)
        self.queue.write_texture({"texture": t, "mip_level": 0, "origin": (0, 0, 0)}, bytes(data[:size * layers]),
                                 {"offset": 0, "bytes_per_row": rowBytes, "rows_per_image": rows}, (width, height, layers))
        if layers == 6 and width == height:
            first = t.create_view(dimension="2d", base_array_layer=0, array_layer_count=1)
            return Texture(t, t.create_view(dimension="cube"), True, width, first)
        return Texture(t, t.create_view(dimension="2d", base_array_layer=0, array_layer_count=1))

    def bcSupported(self, fmt, width, height):
        """BC blocks upload as they are when the device has them and the size is whole blocks
        (WebGPU's rule)."""
        return self.bc and fmt in BC_FORMATS and width % 4 == 0 and height % 4 == 0

    def lut(self):
        if self._lut is None:
            self._lut = self.envGenerator().lut()
        return self._lut

    def envGenerator(self):
        if self._env is None:
            self._env = EnvGenerator(self.device)
        return self._env

    def envMaps(self, cube):
        """(prefiltered cube view, mips, irradiance cube view) of a cube Texture, made once."""
        key = id(cube)
        if key not in self.envCache:
            self.envCache[key] = (cube,) + self.envGenerator().envMaps(cube.view, cube.size)
        return self.envCache[key][1:]

    # --- meshes ---

    def meshBind(self, uniform, tex=None, nrm=None, spec=None, mask=None, occl=None, env=None, irrad=None, lut=None):
        """A mesh pass's bind group: its Mesh uniform bytes and texture views (None: the
        defaults: white, a flat normal, a black cube)."""
        import wgpu
        ubuf = self.device.create_buffer_with_data(data=uniform, usage=wgpu.BufferUsage.UNIFORM)
        white = self.white.view
        views = [tex or white, nrm or self.flatNormal.view, spec or white, mask or white, occl or white,
                 env or self.blackCube.view, irrad or self.blackCube.view, lut or white]
        entries = [{"binding": 0, "resource": {"buffer": ubuf, "offset": 0, "size": ubuf.size}},
                   {"binding": 1, "resource": views[0]}, {"binding": 2, "resource": self.sampler}]
        entries += [{"binding": b, "resource": v} for b, v in zip((3, 4, 5, 6, 7, 8, 9), views[1:])]
        entries.append({"binding": 10, "resource": self.clampSampler})
        return self.device.create_bind_group(layout=self.meshLayout, entries=entries)

    def gpuMesh(self, buf):
        return GpuMesh(self, buf)

    def bones(self, count):
        """A model's skinning palette on the GPU (its bind group for group 2), identity."""
        import wgpu
        count = max(1, int(count))
        data = np.tile(np.eye(4, dtype=np.float32), (count, 1, 1))
        buffer = self.device.create_buffer_with_data(data=data.tobytes(),
                                                     usage=wgpu.BufferUsage.STORAGE | wgpu.BufferUsage.COPY_DST)
        bind = self.device.create_bind_group(layout=self.bonesLayout, entries=[
            {"binding": 0, "resource": {"buffer": buffer, "offset": 0, "size": buffer.size}}])
        return Bones(buffer, bind, count)

    def setBones(self, bones, palette):
        """The palette ((bones, 4, 4) row-vector matrices, uploaded as they are: WGSL reads each
        transposed, a column-vector matrix); None: the bind pose."""
        if palette is None:
            data = np.tile(np.eye(4, dtype=np.float32), (bones.count, 1, 1))
        else:
            data = np.zeros((bones.count, 4, 4), np.float32)
            p = np.asarray(palette, np.float32)[:bones.count]
            data[:len(p)] = p
        self.queue.write_buffer(bones.buffer, 0, data.tobytes())

    # --- frames ---

    def ensureTarget(self, size):
        size = (max(1, min(int(size[0]), 8192)), max(1, min(int(size[1]), 8192)))
        if self.target is None or self.target.size != size:
            self.target = Target(self.device, size)
        return self.target

    def renderScene(self, size, view, proj, state, loaders, shadow=None, skeletons=()):
        """Renders the models (NoesisLoaders, made with render(renderer)) into the target: the
        shadow map (with `shadow`, a NoesisShadows.ShadowFit), each model's meshes in Noesis'
        draw order with their next passes, the lightmap passes, or the wireframe; the skeletons
        ((joint positions, parents) each) on top. Returns the Target."""
        target = self.ensureTarget(size)
        queue = self.queue
        # the last frame's view-projection, for pickPoint
        self.lastViewProj = np.asarray(proj, np.float64) @ np.asarray(view, np.float64)
        queue.write_buffer(self.globals, 0, globalsData(view, proj, state, shadow))
        for loader in loaders:
            for buf in loader.buffers:
                if getattr(buf, "gpu", None) is not None:
                    buf.gpu.sync(queue)
        encoder = self.device.create_command_encoder()
        if shadow is not None:
            self._shadowPass(encoder, loaders, shadow)
        r, g, b = state.background
        rpass = encoder.begin_render_pass(
            color_attachments=[{"view": target.msaa, "resolve_target": target.view, "clear_value": (r, g, b, 1.0),
                                "load_op": "clear", "store_op": "discard"}],
            # depth is kept after the pass for pickPoint (render.rs stores it too)
            depth_stencil_attachment={"view": target.depth, "depth_clear_value": 0.0, "depth_load_op": "clear",
                                      "depth_store_op": "store"})
        rpass.set_bind_group(0, self.globalsBind)
        rpass.set_bind_group(2, self.bonesBind)
        # a mirroring view (swapHandedness) turns the triangles' winding around
        face = "front" if state.mirrored else "back"

        def cull(twoSided):
            return face if state.faceCull and not twoSided else "none"

        if state.wireframe:
            rpass.set_pipeline(self.wirePipeline)
            for loader in loaders:
                rpass.set_bind_group(2, bonesOf(loader, self.bonesBind))
                for buf in loader.buffers:
                    if not drawable(buf):
                        continue
                    index, count = buf.gpu.wire()
                    if not count:
                        continue
                    rpass.set_bind_group(1, buf.passes[0].bind)
                    buf.gpu.bindVertices(rpass, False)
                    rpass.set_index_buffer(index, "uint32")
                    rpass.draw_indexed(count, 1)
        else:
            for loader in loaders:
                rpass.set_bind_group(2, bonesOf(loader, self.bonesBind))
                for i in loader.order:
                    buf = loader.buffers[i]
                    if not drawable(buf):
                        continue
                    bound = None
                    for p in buf.passes:
                        rpass.set_pipeline(self.solidPipeline(p.blend, p.decal, cull(p.twoSided)))
                        if bound != p.useLmUVs:
                            buf.gpu.bindVertices(rpass, p.useLmUVs)
                            rpass.set_index_buffer(buf.gpu.index, "uint32")
                            bound = p.useLmUVs
                        rpass.set_bind_group(1, p.bind)
                        rpass.draw_indexed(buf.gpu.count, 1)
            # the lightmap passes: baked lighting and shadows, off with occlusion (O), only in
            # the final view, with textures
            from NoesisSwitches import OFF_OCCLUSION
            if state.textures and not state.off & OFF_OCCLUSION and state.viewMode == 0:
                for loader in loaders:
                    rpass.set_bind_group(2, bonesOf(loader, self.bonesBind))
                    for buf in loader.buffers:
                        lm = getattr(buf, "lightmapBind", None)
                        if lm is None or not drawable(buf):
                            continue
                        blend, bind = lm
                        main = buf.passes[0]
                        rpass.set_pipeline(self.solidPipeline(blend, False, cull(main.twoSided)))
                        buf.gpu.bindVertices(rpass, main.useLmUVs)
                        rpass.set_index_buffer(buf.gpu.index, "uint32")
                        rpass.set_bind_group(1, bind)
                        rpass.draw_indexed(buf.gpu.count, 1)
        if skeletons:
            self._skeleton(rpass, size, view, proj, skeletons)
        rpass.end()
        queue.submit([encoder.finish()])
        return target

    def _shadowPass(self, encoder, loaders, fit):
        from NoesisShadows import encloses
        spass = encoder.begin_render_pass(
            color_attachments=[],
            depth_stencil_attachment={"view": self.shadowView, "depth_clear_value": 1.0, "depth_load_op": "clear",
                                      "depth_store_op": "store"})
        spass.set_bind_group(0, self.shadowGlobalsBind)
        spass.set_bind_group(2, self.bonesBind)
        for loader in loaders:
            spass.set_bind_group(2, bonesOf(loader, self.bonesBind))
            for buf in loader.buffers:
                if not drawable(buf):
                    continue
                # meshes around the whole shadowed area (sky domes, floors) cast none
                if fit.area is not None and encloses(buf.bounds, *fit.area):
                    continue
                main = buf.passes[0]
                # texture alpha cuts holes (hair cards), except where the material ignores it
                spass.set_pipeline(self.shadowOpaque if main.blend == shading.OPAQUE else self.shadowCutout)
                spass.set_bind_group(1, main.bind)
                buf.gpu.bindVertices(spass, main.useLmUVs)
                spass.set_index_buffer(buf.gpu.index, "uint32")
                spass.draw_indexed(buf.gpu.count, 1)
        spass.end()

    def _skeleton(self, rpass, size, view, proj, skeletons):
        """Bones as lines from each joint to its parent, the joints as squares, on top."""
        import wgpu
        lines, joints = [], []
        for positions, parents in skeletons:
            positions = np.asarray(positions, np.float32).reshape(-1, 3)
            for i, p in enumerate(parents):
                if p >= 0:
                    lines += [tuple(positions[p]) + BONE_COLOR, tuple(positions[i]) + BONE_COLOR]
            joints += [tuple(q) + JOINT_COLOR for q in positions]
        if lines:
            data = np.array(lines, np.float32)
            vb = self.device.create_buffer_with_data(data=data.tobytes(), usage=wgpu.BufferUsage.VERTEX)
            rpass.set_pipeline(self.linePipeline)
            rpass.set_vertex_buffer(0, vb)
            rpass.draw(len(lines), 1)
        if joints:
            screen = np.zeros(20, np.float32)
            screen[0:3] = (size[0], size[1], JOINT_HALF_SIZE)
            screen[4:20] = column(np.asarray(proj, np.float64) @ np.asarray(view, np.float64))
            self.queue.write_buffer(self.sceneScreen, 0, screen.tobytes())
            data = np.array(joints, np.float32)
            vb = self.device.create_buffer_with_data(data=data.tobytes(), usage=wgpu.BufferUsage.VERTEX)
            rpass.set_pipeline(self.jointPipeline)
            rpass.set_bind_group(0, self.sceneScreenBind)
            rpass.set_vertex_buffer(0, vb)
            rpass.draw(6, len(joints))
            rpass.set_bind_group(0, self.globalsBind)

    def pickCenter(self):
        """World position of the surface in the middle of the last frame, None on background
        (render.rs pick_center)."""
        if self.target is None:
            return None
        w, h = self.target.size
        return self.pickPoint(w // 2, h // 2)

    def pickPoint(self, x, y):
        """World position of the surface under pixel (x, y) of the last frame (top-left
        origin), None on background: the nearest of the multisampled depth's samples (the
        largest with reversed-Z), read by a one-thread compute pass, unprojected (render.rs
        pick_point, camera.rs unproject)."""
        import wgpu
        target = self.target
        if target is None or getattr(self, "lastViewProj", None) is None:
            return None
        w, h = target.size
        if not (0 <= x < w and 0 <= y < h):
            return None
        if getattr(self, "_pick", None) is None:
            module = self.device.create_shader_module(code=PICK_SHADER)
            self._pick = self.device.create_compute_pipeline(layout="auto", compute={"module": module, "entry_point": "pick"})
        pixel = self.device.create_buffer_with_data(data=np.array([x, y, 0, 0], np.uint32).tobytes(),
                                                    usage=wgpu.BufferUsage.UNIFORM)
        result = self.device.create_buffer(size=4, usage=wgpu.BufferUsage.STORAGE | wgpu.BufferUsage.COPY_SRC)
        bind = self.device.create_bind_group(layout=self._pick.get_bind_group_layout(0), entries=[
            {"binding": 0, "resource": target.depth},
            {"binding": 1, "resource": {"buffer": pixel, "offset": 0, "size": 16}},
            {"binding": 2, "resource": {"buffer": result, "offset": 0, "size": 4}}])
        encoder = self.device.create_command_encoder()
        cpass = encoder.begin_compute_pass()
        cpass.set_pipeline(self._pick)
        cpass.set_bind_group(0, bind)
        cpass.dispatch_workgroups(1, 1, 1)
        cpass.end()
        self.queue.submit([encoder.finish()])
        depth = float(np.frombuffer(bytes(self.queue.read_buffer(result)), np.float32)[0])
        return unproject(self.lastViewProj, x, y, w, h, depth)

    def readPixels(self):
        """The last rendered frame as tightly packed RGBA rows (top row first) and its size."""
        w, h = self.target.size
        data = self.queue.read_texture({"texture": self.target.color, "mip_level": 0, "origin": (0, 0, 0)},
                                       {"offset": 0, "bytes_per_row": w * 4, "rows_per_image": h}, (w, h, 1))
        return bytes(data), (w, h)

    # --- the window ---

    def _surfacePipeline(self, fmt, kind):
        key = (fmt, kind)
        if key not in self._surfacePipelines:
            if kind == "blit":
                layout = self.device.create_pipeline_layout(bind_group_layouts=[self.screenLayout, self.imageLayout])
                buffers, blend, vs, fs = [], None, "vs_blit", "fs_blit"
            else:
                layout = self.overlayLayout
                buffers = [{"array_stride": 48, "step_mode": "instance", "attributes": [
                    {"format": "float32x4", "offset": 0, "shader_location": 0},
                    {"format": "float32x4", "offset": 16, "shader_location": 1},
                    {"format": "float32x4", "offset": 32, "shader_location": 2}]}]
                blend, vs, fs = blendState(shading.DEFAULT), "vs_quad", "fs_quad"
            self._surfacePipelines[key] = self.device.create_render_pipeline(
                layout=layout,
                vertex={"module": self.overlayShader, "entry_point": vs, "buffers": buffers},
                primitive={"topology": "triangle-list"},
                fragment={"module": self.overlayShader, "entry_point": fs,
                          "targets": [{"format": fmt, "blend": blend}]})
        return self._surfacePipelines[key]

    def imageBind(self, view):
        return self.device.create_bind_group(layout=self.imageLayout, entries=[{"binding": 0, "resource": view}])

    def overlayImage(self, image):
        """The GPU texture of an overlay image (NoesisOverlay.Image), uploaded once."""
        entry = self.images.get(image.key)
        if entry is None:
            if len(self.images) > 512:
                self.images.clear()
            t = self.texture(image.width, image.height, image.data)
            entry = self.images[image.key] = self.imageBind(t.view) if t is not None else None
        return entry

    def present(self, surface, fmt, overlay=None):
        """The rendered preview onto the window's `surface` texture (format `fmt`), with the
        overlay (a NoesisOverlay.Layer, in target pixels) over it."""
        import wgpu
        target = self.target
        view = surface.create_view()
        encoder = self.device.create_command_encoder()
        rpass = encoder.begin_render_pass(color_attachments=[{"view": view, "clear_value": (0, 0, 0, 1),
                                                              "load_op": "clear", "store_op": "store"}])
        screen = np.zeros(20, np.float32)
        screen[0:2] = surface.size[:2]
        self.queue.write_buffer(self.screen, 0, screen.tobytes())
        rpass.set_bind_group(0, self.screenBind)
        if target is not None and target.size == tuple(surface.size[:2]):
            rpass.set_pipeline(self._surfacePipeline(fmt, "blit"))
            rpass.set_bind_group(1, self.imageBind(target.view))
            rpass.draw(3, 1)
        if overlay is not None and overlay.items:
            quads, binds = [], []
            for kind, rect, uv, color, image in overlay.items:
                bind = self.overlayImage(image) if image is not None else self.whiteBind()
                if bind is None:
                    continue
                quads.append(tuple(rect) + tuple(uv) + tuple(color))
                binds.append(bind)
            if quads:
                data = np.array(quads, np.float32)
                vb = self.device.create_buffer_with_data(data=data.tobytes(), usage=wgpu.BufferUsage.VERTEX)
                rpass.set_pipeline(self._surfacePipeline(fmt, "quad"))
                rpass.set_vertex_buffer(0, vb)
                for i, bind in enumerate(binds):
                    rpass.set_bind_group(1, bind)
                    rpass.draw(6, 1, 0, i)
        rpass.end()
        self.queue.submit([encoder.finish()])

    def whiteBind(self):
        if not hasattr(self, "_whiteBind"):
            self._whiteBind = self.imageBind(self.white.view)
        return self._whiteBind


def bonesOf(loader, default):
    """The bind group of a model's skinning palette (the identity one without)."""
    bones = getattr(loader, "bones", None)
    return bones.bind if bones is not None else default


def drawable(buf):
    return getattr(buf, "gpu", None) is not None and buf.gpu.count and not getattr(buf, "skip", False)
