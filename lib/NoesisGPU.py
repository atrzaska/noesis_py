"""The GL side of the preview's shaders (NoesisGLSL): compiled programs per (path, feature mask),
their uniforms, the default textures unused samplers read, the shadow map, and the PBR shader's
environment inputs (a prefiltered cube with mips, an irradiance cube and the BRDF integration
map, made on the GPU as openoesis' pbr_env.wgsl makes them).

Needs a GL 2.1 context with GLSL 1.20, framebuffer objects, depth textures and (for PBR)
ARB_shader_texture_lod and float textures; without them the viewer keeps Noesis'
fixed-function path for everything."""
import ctypes

import numpy as np
from OpenGL.GL import *

import NoesisGLSL as glsl
from NoesisShadows import SHADOW_SIZE

# GL_TEXTURE_CUBE_MAP_SEAMLESS, GL_RGBA16F (ARB_texture_float)
SEAMLESS_CUBE = 0x884F
RGBA16F = 0x881A


def compileProgram(vertex, fragment, attribs=()):
    """A linked program, or raises RuntimeError with the GL log."""
    shaders = []
    for kind, src in ((GL_VERTEX_SHADER, vertex), (GL_FRAGMENT_SHADER, fragment)):
        s = glCreateShader(kind)
        glShaderSource(s, src)
        glCompileShader(s)
        if not glGetShaderiv(s, GL_COMPILE_STATUS):
            log = glGetShaderInfoLog(s)
            raise RuntimeError("shader compile failed: %s" % (log.decode("latin-1", "replace") if isinstance(log, bytes) else log))
        shaders.append(s)
    p = glCreateProgram()
    for s in shaders:
        glAttachShader(p, s)
    for name, location in attribs:
        glBindAttribLocation(p, location, name)
    glLinkProgram(p)
    if not glGetProgramiv(p, GL_LINK_STATUS):
        log = glGetProgramInfoLog(p)
        raise RuntimeError("shader link failed: %s" % (log.decode("latin-1", "replace") if isinstance(log, bytes) else log))
    for s in shaders:
        glDeleteShader(s)
    return p


class Program:
    """A linked program and its uniform locations."""

    def __init__(self, vertex, fragment, attribs=(), units=None):
        self.id = compileProgram(vertex, fragment, attribs)
        self.locations = {}
        # the values set, so unchanged ones are not set again
        self.values = {}
        self.frame = None
        glUseProgram(self.id)
        for name, unit in (units or {}).items():
            loc = self.loc(name)
            if loc >= 0:
                glUniform1i(loc, unit)
        glUseProgram(0)

    def loc(self, name):
        if name not in self.locations:
            self.locations[name] = glGetUniformLocation(self.id, name)
        return self.locations[name]

    def set(self, name, value):
        """A float, vecN (N values) or mat4 (16 values, column-major) uniform."""
        loc = self.loc(name)
        if loc < 0:
            return
        if isinstance(value, (int, float, np.floating)):
            value = float(value)
            if self.values.get(name) != value:
                self.values[name] = value
                glUniform1f(loc, value)
            return
        v = value if type(value) is tuple else tuple(float(x) for x in value)
        if self.values.get(name) == v:
            return
        self.values[name] = v
        if len(v) == 16:
            glUniformMatrix4fv(loc, 1, GL_FALSE, np.asarray(v, np.float32))
        elif len(v) == 4:
            glUniform4f(loc, *v)
        elif len(v) == 3:
            glUniform3f(loc, *v)
        elif len(v) == 2:
            glUniform2f(loc, *v)


class Frame:
    """The uniforms every mesh program gets once per frame (the camera, the view switches,
    the shadow map)."""

    def __init__(self, view, viewMatrix, shadow=None):
        inv = np.linalg.inv(np.asarray(viewMatrix, np.float64))
        self.values = {
            "uEye": inv[:3, 3], "uCamRight": inv[:3, 0], "uCamUp": inv[:3, 1], "uCamFwd": -inv[:3, 2],
            "uOffA": [(view.off >> i) & 1 for i in range(4)],
            "uOffB": [(view.off >> i) & 1 for i in range(4, 8)],
            # the shadow mask view looks the map up with shadows off too
            "uView": [view.viewMode, 1.0 if view.textures else 0.0,
                      1.0 if shadow is not None else 0.0, shadow.offset if shadow else 0.0],
            "uLightVP": (shadow.viewProj if shadow else np.eye(4)).T.reshape(-1),
            "uShadowTexel": 1.0 / SHADOW_SIZE,
        }
        self.values = {k: v if isinstance(v, float) else tuple(float(x) for x in v) for k, v in self.values.items()}


class Programs:
    """The mesh programs by (path, mask), compiled on first use, and the shadow pass's."""

    def __init__(self):
        self.cache = {}
        self.frame = None
        self.broken = False
        self.shadow = None

    def get(self, path, mask):
        """The program, None when it doesn't compile (the caller falls back to the
        fixed-function path)."""
        key = glsl.variantKey(path, mask)
        if key not in self.cache:
            try:
                vertex, fragment = glsl.sources(*key)
                self.cache[key] = Program(vertex, fragment, [("aTangent", glsl.TANGENT_ATTRIB)], glsl.UNITS)
            except Exception as e:
                print("Shader for path %d mask 0x%x failed, using fixed-function: %s" % (key[0], key[1], e))
                self.cache[key] = None
        return self.cache[key]

    def use(self, program):
        """Make `program` current with this frame's uniforms."""
        glUseProgram(program.id)
        if program.frame is not self.frame and self.frame is not None:
            program.frame = self.frame
            for name, value in self.frame.values.items():
                program.set(name, value)

    def shadowProgram(self):
        if self.shadow is None:
            self.shadow = Program(glsl.SHADOW_VERTEX, glsl.SHADOW_FRAGMENT, (), {"uTex": 0})
        return self.shadow


def texture2D(width, height, rgba, internal=GL_RGBA, wrap=GL_REPEAT):
    t = glGenTextures(1)
    glBindTexture(GL_TEXTURE_2D, t)
    glPixelStorei(GL_UNPACK_ALIGNMENT, 1)
    glTexImage2D(GL_TEXTURE_2D, 0, internal, width, height, 0, GL_RGBA, GL_UNSIGNED_BYTE, rgba)
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR)
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR)
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, wrap)
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, wrap)
    glBindTexture(GL_TEXTURE_2D, 0)
    return t


def solidCube(rgba):
    t = glGenTextures(1)
    glBindTexture(GL_TEXTURE_CUBE_MAP, t)
    for face in range(6):
        glTexImage2D(GL_TEXTURE_CUBE_MAP_POSITIVE_X + face, 0, GL_RGBA, 1, 1, 0, GL_RGBA, GL_UNSIGNED_BYTE, bytes(rgba))
    glTexParameteri(GL_TEXTURE_CUBE_MAP, GL_TEXTURE_MIN_FILTER, GL_LINEAR)
    glTexParameteri(GL_TEXTURE_CUBE_MAP, GL_TEXTURE_MAG_FILTER, GL_LINEAR)
    glBindTexture(GL_TEXTURE_CUBE_MAP, 0)
    return t


class Defaults:
    """What unused samplers read: white, a flat normal, a black cube."""

    def __init__(self):
        self.white = texture2D(1, 1, bytes([255, 255, 255, 255]))
        self.flatNormal = texture2D(1, 1, bytes([128, 128, 255, 255]))
        self.blackCube = solidCube([0, 0, 0, 255])


class Gpu:
    """The shader side of the preview: programs, default textures, the shadow map and the
    PBR environment inputs (made per environment cube, once)."""

    def __init__(self):
        version = glGetString(GL_SHADING_LANGUAGE_VERSION) or b"0"
        major, minor = (int(x) for x in version.decode("latin-1").split()[0].split(".")[:2])
        if (major, minor) < (1, 20):
            raise RuntimeError("GLSL %d.%d (needs 1.20)" % (major, minor))
        self.programs = Programs()
        self.defaults = Defaults()
        self.shadowMap = ShadowMap()
        # the PBR shader needs explicit cube map levels and float textures
        extensions = (glGetString(GL_EXTENSIONS) or b"").decode("latin-1").split()
        self.pbr = "GL_ARB_shader_texture_lod" in extensions and "GL_ARB_texture_float" in extensions
        self._env = None
        self.envCache = {}
        glEnable(SEAMLESS_CUBE)

    def envMaps(self, cube, size):
        """(prefiltered cube, mips, irradiance cube) of an environment cube texture."""
        if cube not in self.envCache:
            if self._env is None:
                self._env = EnvGenerator()
            self.envCache[cube] = self._env.envMaps(cube, size)
        return self.envCache[cube]

    def lut(self):
        if self._env is None:
            self._env = EnvGenerator()
        return self._env.lut()


class ShadowMap:
    """The shadow map: a depth texture compared on lookup (sampler2DShadow), and its
    framebuffer."""

    def __init__(self, size=SHADOW_SIZE):
        self.size = size
        self.texture = glGenTextures(1)
        glBindTexture(GL_TEXTURE_2D, self.texture)
        glTexImage2D(GL_TEXTURE_2D, 0, GL_DEPTH_COMPONENT24, size, size, 0, GL_DEPTH_COMPONENT, GL_FLOAT, None)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_COMPARE_MODE, GL_COMPARE_R_TO_TEXTURE)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_COMPARE_FUNC, GL_LEQUAL)
        glTexParameteri(GL_TEXTURE_2D, GL_DEPTH_TEXTURE_MODE, GL_LUMINANCE)
        glBindTexture(GL_TEXTURE_2D, 0)
        self.fbo = glGenFramebuffers(1)
        glBindFramebuffer(GL_FRAMEBUFFER, self.fbo)
        glFramebufferTexture2D(GL_FRAMEBUFFER, GL_DEPTH_ATTACHMENT, GL_TEXTURE_2D, self.texture, 0)
        glDrawBuffer(GL_NONE)
        glReadBuffer(GL_NONE)
        status = glCheckFramebufferStatus(GL_FRAMEBUFFER)
        glBindFramebuffer(GL_FRAMEBUFFER, 0)
        glDrawBuffer(GL_BACK)
        glReadBuffer(GL_BACK)
        if status != GL_FRAMEBUFFER_COMPLETE:
            raise RuntimeError("shadow map framebuffer incomplete (0x%x)" % status)

    def begin(self):
        """Render into the map (depth only) until end()."""
        self.viewport = glGetIntegerv(GL_VIEWPORT)
        glBindFramebuffer(GL_FRAMEBUFFER, self.fbo)
        glViewport(0, 0, self.size, self.size)
        glClear(GL_DEPTH_BUFFER_BIT)
        glColorMask(GL_FALSE, GL_FALSE, GL_FALSE, GL_FALSE)
        # against shadow acne, with the receivers' normal offset
        glEnable(GL_POLYGON_OFFSET_FILL)
        glPolygonOffset(2.0, 2.0)

    def end(self):
        glDisable(GL_POLYGON_OFFSET_FILL)
        glColorMask(GL_TRUE, GL_TRUE, GL_TRUE, GL_TRUE)
        glBindFramebuffer(GL_FRAMEBUFFER, 0)
        glViewport(*[int(v) for v in self.viewport])


# ---- the PBR shader's environment inputs (openoesis pbr_env.wgsl) ----

#: Noesis' option defaults ("Prefilter sample count", "Irradiance map size") are set at run
#: time and were not found; these are openoesis' choices. noesis.dll's integration map is
#: 128x128.
PREFILTER_SAMPLES = 64
IRRADIANCE_SIZE = 32
IRRADIANCE_SAMPLES = 1024
LUT_SIZE = 128
LUT_SAMPLES = 512

ENV_COMMON = """
#version 120
const float G_PI = 3.1415926535;
uniform float uFace;
uniform float uToUV;

float sat1(float v) { return clamp(v, 0.0, 1.0); }

// the direction of texel (x, y) of a cube face (y: the row, from the face's top)
vec3 cubeTexelToRay(float face, float fx, float fy, float toUV) {
    vec3 dir = vec3(0.0, 0.0, 1.0);
    if (face < 0.5) {
        dir = vec3(1.0, 1.0 - (2.0 * fy + 1.0) * toUV, 1.0 - (2.0 * fx + 1.0) * toUV);
    } else if (face < 1.5) {
        dir = vec3(-1.0, 1.0 - (2.0 * fy + 1.0) * toUV, -1.0 + (2.0 * fx + 1.0) * toUV);
    } else if (face < 2.5) {
        dir = vec3(-1.0 + (2.0 * fx + 1.0) * toUV, 1.0, -1.0 + (2.0 * fy + 1.0) * toUV);
    } else if (face < 3.5) {
        dir = vec3(-1.0 + (2.0 * fx + 1.0) * toUV, -1.0, 1.0 - (2.0 * fy + 1.0) * toUV);
    } else if (face < 4.5) {
        dir = vec3(-1.0 + (2.0 * fx + 1.0) * toUV, 1.0 - (2.0 * fy + 1.0) * toUV, 1.0);
    } else {
        dir = vec3(1.0 - (2.0 * fx + 1.0) * toUV, 1.0 - (2.0 * fy + 1.0) * toUV, -1.0);
    }
    return normalize(dir);
}

// the bits of i mirrored about the binary point (radical_inverse_vdc), without integer ops
float radicalInverse(float i) {
    float r = 0.0;
    float f = 0.5;
    float n = i;
    for (int k = 0; k < 16; k++) {
        r += f * mod(n, 2.0);
        n = floor(n * 0.5);
        f *= 0.5;
    }
    return r;
}

vec2 hammersley2D(float i, float count) {
    return vec2(i / count, radicalInverse(i));
}

mat3 tangentFrame(vec3 normal) {
    vec3 up = abs(normal.z) < 0.999 ? vec3(0.0, 0.0, 1.0) : vec3(1.0, 0.0, 0.0);
    vec3 tx = normalize(cross(up, normal));
    vec3 ty = cross(normal, tx);
    return mat3(tx, ty, normal);
}

vec3 importanceSampleGGX(vec2 e, vec3 normal, float roughness) {
    float mx = roughness * roughness;
    float mx2 = mx * mx;
    float phi = 2.0 * G_PI * e.x;
    float cosTheta = sqrt((1.0 - e.y) / (1.0 + (mx2 - 1.0) * e.y));
    float sinTheta = sqrt(1.0 - cosTheta * cosTheta);
    vec3 h = vec3(sinTheta * cos(phi), sinTheta * sin(phi), cosTheta);
    return tangentFrame(normal) * h;
}
"""

ENV_VERTEX = """
#version 120
void main() {
    gl_Position = vec4(gl_Vertex.xy, 0.0, 1.0);
}
"""

PREFILTER = ENV_COMMON + """
uniform samplerCube uSource;
uniform float uRoughness;
#define SAMPLES %d
void main() {
    vec3 dir = cubeTexelToRay(uFace, gl_FragCoord.x - 0.5, gl_FragCoord.y - 0.5, uToUV);
    if (uRoughness == 0.0) {
        gl_FragColor = vec4(textureCube(uSource, dir).rgb, 1.0);
        return;
    }
    vec3 color = vec3(0.0);
    float weight = 0.0;
    for (int i = 0; i < SAMPLES; i++) {
        vec2 e = hammersley2D(float(i), float(SAMPLES));
        vec3 halfDir = importanceSampleGGX(e, dir, uRoughness);
        vec3 r = halfDir * 2.0 * dot(dir, halfDir) - dir;
        float nl = sat1(dot(dir, halfDir));
        if (nl > 0.0) {
            color += textureCube(uSource, r).rgb * nl;
            weight += nl;
        }
    }
    if (weight > 0.0) {
        color *= 1.0 / weight;
    }
    gl_FragColor = vec4(color, 1.0);
}
""" % PREFILTER_SAMPLES

# the mean radiance over the hemisphere around the direction, cosine weighted
IRRADIANCE = ENV_COMMON + """
uniform samplerCube uSource;
#define SAMPLES %d
void main() {
    vec3 n = cubeTexelToRay(uFace, gl_FragCoord.x - 0.5, gl_FragCoord.y - 0.5, uToUV);
    mat3 frame = tangentFrame(n);
    vec3 sum = vec3(0.0);
    for (int i = 0; i < SAMPLES; i++) {
        vec2 e = hammersley2D(float(i), float(SAMPLES));
        float phi = 2.0 * G_PI * e.x;
        float cosTheta = sqrt(1.0 - e.y);
        float sinTheta = sqrt(e.y);
        vec3 l = frame * vec3(sinTheta * cos(phi), sinTheta * sin(phi), cosTheta);
        sum += textureCube(uSource, l).rgb;
    }
    gl_FragColor = vec4(sum / float(SAMPLES), 1.0);
}
""" % IRRADIANCE_SAMPLES

# split-sum BRDF integration: u = n . v, v = roughness; x scales the specular colour, y is
# added (times the fresnel scale)
BRDF_LUT = ENV_COMMON + """
uniform float uSize;
#define SAMPLES %d
void main() {
    float nv = gl_FragCoord.x / uSize;
    float roughness = gl_FragCoord.y / uSize;
    vec3 v = vec3(sqrt(1.0 - nv * nv), 0.0, nv);
    float a = roughness * roughness;
    float k = a / 2.0;
    float sa = 0.0;
    float sb = 0.0;
    for (int i = 0; i < SAMPLES; i++) {
        vec3 h = importanceSampleGGX(hammersley2D(float(i), float(SAMPLES)), vec3(0.0, 0.0, 1.0), roughness);
        vec3 l = 2.0 * dot(v, h) * h - v;
        float nl = sat1(l.z);
        float nh = sat1(h.z);
        float vh = sat1(dot(v, h));
        if (nl > 0.0) {
            float gv = nv / (nv * (1.0 - k) + k);
            float gl = nl / (nl * (1.0 - k) + k);
            float gVis = gv * gl * vh / max(nh * nv, 1e-6);
            float fc = pow(1.0 - vh, 5.0);
            sa += (1.0 - fc) * gVis;
            sb += fc * gVis;
        }
    }
    gl_FragColor = vec4(sa / float(SAMPLES), sb / float(SAMPLES), 0.0, 1.0);
}
""" % LUT_SAMPLES


def envMips(size):
    """The prefiltered cube's mip count: down to 1x1."""
    return max(1, int(size)).bit_length()


class EnvGenerator:
    """Makes the PBR inputs with full-screen passes into float textures."""

    def __init__(self):
        units = {"uSource": 0}
        self.prefilter = Program(ENV_VERTEX, PREFILTER, (), units)
        self.irradiance = Program(ENV_VERTEX, IRRADIANCE, (), units)
        self.brdf = Program(ENV_VERTEX, BRDF_LUT)
        self.fbo = glGenFramebuffers(1)
        self._lut = None

    def _pass(self, program, size, target, texture, level, values):
        glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, target, texture, level)
        glViewport(0, 0, size, size)
        glUseProgram(program.id)
        for name, value in values.items():
            program.set(name, value)
        glBegin(GL_QUADS)
        for x, y in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            glVertex2f(x, y)
        glEnd()

    def _begin(self):
        self.saved = (glGetIntegerv(GL_VIEWPORT), glIsEnabled(GL_DEPTH_TEST), glIsEnabled(GL_BLEND))
        glDisable(GL_DEPTH_TEST)
        glDisable(GL_BLEND)
        glBindFramebuffer(GL_FRAMEBUFFER, self.fbo)

    def _end(self):
        glBindFramebuffer(GL_FRAMEBUFFER, 0)
        glUseProgram(0)
        viewport, depth, blend = self.saved
        glViewport(*[int(v) for v in viewport])
        (glEnable if depth else glDisable)(GL_DEPTH_TEST)
        (glEnable if blend else glDisable)(GL_BLEND)

    @staticmethod
    def _floatCube(size, mips):
        t = glGenTextures(1)
        glBindTexture(GL_TEXTURE_CUBE_MAP, t)
        for level in range(mips):
            s = max(1, size >> level)
            for face in range(6):
                glTexImage2D(GL_TEXTURE_CUBE_MAP_POSITIVE_X + face, level, RGBA16F, s, s, 0, GL_RGBA, GL_FLOAT, None)
        glTexParameteri(GL_TEXTURE_CUBE_MAP, GL_TEXTURE_MIN_FILTER, GL_LINEAR_MIPMAP_LINEAR if mips > 1 else GL_LINEAR)
        glTexParameteri(GL_TEXTURE_CUBE_MAP, GL_TEXTURE_MAG_FILTER, GL_LINEAR)
        glTexParameteri(GL_TEXTURE_CUBE_MAP, GL_TEXTURE_MAX_LEVEL, mips - 1)
        for wrap in (GL_TEXTURE_WRAP_S, GL_TEXTURE_WRAP_T, GL_TEXTURE_WRAP_R):
            glTexParameteri(GL_TEXTURE_CUBE_MAP, wrap, GL_CLAMP_TO_EDGE)
        glBindTexture(GL_TEXTURE_CUBE_MAP, 0)
        return t

    def lut(self):
        """The BRDF integration map (u: n . v, v: roughness; x: scale, y: bias)."""
        if self._lut is None:
            t = glGenTextures(1)
            glBindTexture(GL_TEXTURE_2D, t)
            glTexImage2D(GL_TEXTURE_2D, 0, RGBA16F, LUT_SIZE, LUT_SIZE, 0, GL_RGBA, GL_FLOAT, None)
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR)
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR)
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE)
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE)
            glBindTexture(GL_TEXTURE_2D, 0)
            self._begin()
            self._pass(self.brdf, LUT_SIZE, GL_TEXTURE_2D, t, 0, {"uSize": float(LUT_SIZE)})
            self._end()
            self._lut = t
        return self._lut

    def envMaps(self, source, size):
        """(prefiltered cube, its mip count, irradiance cube) of an environment cube map with
        `size`-pixel faces."""
        size = max(1, int(size))
        mips = envMips(size)
        prefiltered = self._floatCube(size, mips)
        irradiance = self._floatCube(IRRADIANCE_SIZE, 1)
        self._begin()
        glEnable(SEAMLESS_CUBE)
        glActiveTexture(GL_TEXTURE0)
        glBindTexture(GL_TEXTURE_CUBE_MAP, source)
        for level in range(mips):
            face = max(1, size >> level)
            roughness = level / float(mips - 1) if mips > 1 else 0.0
            for f in range(6):
                self._pass(self.prefilter, face, GL_TEXTURE_CUBE_MAP_POSITIVE_X + f, prefiltered, level,
                           {"uFace": float(f), "uToUV": 1.0 / face, "uRoughness": roughness})
        for f in range(6):
            self._pass(self.irradiance, IRRADIANCE_SIZE, GL_TEXTURE_CUBE_MAP_POSITIVE_X + f, irradiance, 0,
                       {"uFace": float(f), "uToUV": 1.0 / IRRADIANCE_SIZE})
        glBindTexture(GL_TEXTURE_CUBE_MAP, 0)
        self._end()
        return prefiltered, mips, irradiance
