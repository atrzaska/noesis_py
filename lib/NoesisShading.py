"""How Noesis' GL renderer (noegl_opengl.dll) draws a mesh, on the CPU side (a port of
openoesis-gui's shading.rs / render.rs; no GL calls here):

- the engine's two default lights per model (noesis.dll 1801217a0 defaults, 180113680
  placement): point lights on the light axis through the centre of the model's bind pose
  bounds, 3 bounds diagonals in front and behind; ambient 0.45 (0.1 when a material has
  NMATFLAG_GAMMACORRECT), diffuse 1 (specular 0.25, exponent 32: unused by the fixed-function
  path, whose GL material has no specular);
- the fixed-function lighting rules: the default GL material (ambient 0.2, diffuse 0.8)
  under those lights, whose colours are the material's diffuse colour times the light's; or
  unlit (diffuse colour or vertex colours, times the texture) for disableLighting materials,
  materials with a setBlendMode blend, meshes without normals, models whose every mesh has one
  normal for all its vertices, and meshes drawn with vertex colours (only when some mesh of the
  model has colours that are not all the same);
- the blend of a material (setBlendMode names, setDefaultBlend) and the renderer's mesh draw
  order (its qsort comparator 18000adc0);
- which path a mesh takes (meshShading: fixed-function, unlit, the per-pixel lighting shader,
  the PBR shader or the basic blend shader), the 64-bit feature mask the renderer selects its
  shader tokens by, and the shader constants (the renderer's mesh draw 18000f270 and shader
  setup 18000cde0 / 18000ca40 / 18000c930). The shader side is NoesisGLSL.py.
"""
import numpy as np

# material flags (official values; getattr on noesis is not needed for these)
NMATFLAG_TWOSIDED = 1 << 1
NMATFLAG_USELMUVS = 1 << 3
NMATFLAG_SORT01 = 1 << 6
NMATFLAG_GAMMACORRECT = 1 << 13
NMATFLAG2_LMMASK = 1 << 0
NMATFLAG2_VCOLORMATDIFFUSE = 1 << 1
NMATFLAG2_DECAL = 1 << 8
NMATFLAG2_BLEND_MAX = 1 << 15
NMATFLAG_NMAPSWAPRA = 1 << 0
NMATFLAG_BLENDEDNORMALS = 1 << 4
NMATFLAG_KAJIYAKAY = 1 << 5
NMATFLAG_VCOLORSUBTRACT = 1 << 14
NMATFLAG_PBR_SPEC = 1 << 15
NMATFLAG_PBR_METAL = 1 << 16
NMATFLAG_NORMALMAP_FLIPY = 1 << 17
NMATFLAG_NORMALMAP_NODERZ = 1 << 18
NMATFLAG_PBR_SPEC_IR_RG = 1 << 19
NMATFLAG_ENV_FLIP = 1 << 20
NMATFLAG_PBR_ALBEDOENERGYCON = 1 << 22
NMATFLAG_NORMAL_UV1 = 1 << 25
NMATFLAG_SPEC_UV1 = 1 << 26
NMATFLAG_BASICBLEND = 1 << 27
NMATFLAG_PBR_ROUGHNESS_NRMALPHA = 1 << 29
NMATFLAG_DIFFUSE_UV1 = 1 << 30
NMATFLAG_PBR_ANY = NMATFLAG_PBR_SPEC | NMATFLAG_PBR_METAL | NMATFLAG_PBR_SPEC_IR_RG
NMATFLAG2_PREFERPPL = 1 << 2
NMATFLAG2_SPEC_IS_GAMMASPACE = 1 << 3
NMATFLAG2_OCCL_UV1 = 1 << 4
NMATFLAG2_OCCL_ISLM = 1 << 5
NMATFLAG2_OCCL_BLUE = 1 << 6
NMATFLAG2_ENV_FLIP_Y = 1 << 7
NMATFLAG2_CAVITY_PBR_BLUE = 1 << 9
NMATFLAG2_OPACITY_UV1 = 1 << 10
NMATFLAG2_OPACITY_UV2 = 1 << 11
NMATFLAG2_PBR_ROUGHNESS_NRMBLUE = 1 << 12
NMATFLAG2_OCCL_GREEN = 1 << 13
NMATFLAG2_PBR_METAL_SPECBLUE = 1 << 14

# the paths a mesh is drawn by (NoesisGLSL PATH_*)
PATH_FIXED = 0
PATH_UNLIT = 1
PATH_PPL = 2
PATH_PBR = 3
#: NMATFLAG_BASICBLEND's shader: unlit, texture * diffuse * vertex colours
PATH_BASIC = 5

# setBlendMode's GL factor names in NOEBLEND_* order (NOEBLEND_ZERO = 1 ...)
BLEND_NAMES = ("GL_ZERO", "GL_ONE", "GL_SRC_COLOR", "GL_ONE_MINUS_SRC_COLOR", "GL_SRC_ALPHA",
               "GL_ONE_MINUS_SRC_ALPHA", "GL_DST_ALPHA", "GL_ONE_MINUS_DST_ALPHA", "GL_DST_COLOR",
               "GL_ONE_MINUS_DST_COLOR", "GL_SRC_ALPHA_SATURATE")
NOEBLEND_ZERO, NOEBLEND_ONE, NOEBLEND_SRC_COLOR = 1, 2, 3
# NOEBLEND_* -> GL enum
GL_FACTORS = {1: 0x0, 2: 0x1, 3: 0x300, 4: 0x301, 5: 0x302, 6: 0x303, 7: 0x304, 8: 0x305, 9: 0x306,
              10: 0x307, 11: 0x308}

OPAQUE = "opaque"
DEFAULT = "default"  # (src alpha, 1 - src alpha) with depth writes

GL_DEFAULT_MATERIAL_AMBIENT = 0.2
GL_DEFAULT_MATERIAL_DIFFUSE = 0.8


def _int(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def flags(material):
    return _int(getattr(material, "flags", 0)) if material is not None else 0


def flags2(material):
    return _int(getattr(material, "flags2", 0)) if material is not None else 0


def blendFactor(value):
    """A setBlendMode argument as a NOEBLEND_* value (0: none). Noesis takes the GL names
    (case-insensitive; anything else is none); numbers are taken as NOEBLEND_* values or as GL
    enum values from GL_SRC_COLOR (0x300) up, which Noesis ignores."""
    if isinstance(value, bytes):
        value = value.decode("latin-1")
    if isinstance(value, str):
        name = value.strip().upper()
        return BLEND_NAMES.index(name) + 1 if name in BLEND_NAMES else 0
    value = _int(value, 0)
    if 0 <= value <= len(BLEND_NAMES):
        return value
    if 0x300 <= value <= 0x308:
        return value - 0x300 + 3
    return 0


def blendFactors(material):
    """(src, dst) NOEBLEND_* values of the material's setBlendMode, (0, 0) without one."""
    if material is None:
        return 0, 0
    return blendFactor(getattr(material, "blendSrc", None)), blendFactor(getattr(material, "blendDst", None))


def explicitBlend(material):
    """The material sets its own blend mode (both factors valid)."""
    src, dst = blendFactors(material)
    return src > 0 and dst > 0


def blendOf(material):
    """OPAQUE, DEFAULT or (src GL enum, dst GL enum, max equation) for the material."""
    src, dst = blendFactors(material)
    if src and dst:
        useMax = bool(flags2(material) & NMATFLAG2_BLEND_MAX)
        if (src, dst) == (NOEBLEND_ONE, NOEBLEND_ZERO) and not useMax:
            return OPAQUE
        return GL_FACTORS[src], GL_FACTORS[dst], useMax
    if material is None or _int(getattr(material, "defaultBlend", 1), 1):
        return DEFAULT
    return OPAQUE


def lightmapBlend(material):
    """The blend of a lightmap pass: the lightmap material's own factors, else multiply
    (GL_ZERO, GL_SRC_COLOR), as noegl_opengl.dll's lightmap loop (180018ae0) sets them."""
    blend = blendOf(material)
    if isinstance(blend, tuple):
        return blend
    return GL_FACTORS[NOEBLEND_ZERO], GL_FACTORS[NOEBLEND_SRC_COLOR], False


def isDecal(material):
    return bool(flags2(material) & NMATFLAG2_DECAL)


def drawOrderKey(material, index):
    """noegl_opengl.dll's draw order of a model's meshes as a sort key: meshes with a blend mode
    after the others, then NMATFLAG_SORT01 ones, then those with the default blend (decals
    before the others there), then model order."""
    explicit = explicitBlend(material)
    sort01 = bool(flags(material) & NMATFLAG_SORT01)
    decal = isDecal(material)
    defaultBlend = (material is None or bool(_int(getattr(material, "defaultBlend", 1), 1))) and not decal
    return explicit, sort01, defaultBlend, index


def twoSided(material, geoTwoSided=False):
    """Never culled: an NMATFLAG_TWOSIDED material or geometry built with
    RPGOPT_GEOTWOSIDEDPRV (`geoTwoSided`)."""
    return bool(flags(material) & NMATFLAG_TWOSIDED) or bool(geoTwoSided)


def _bounds(positions):
    pts = [np.asarray(p, np.float64).reshape(-1, 3) for p in positions if len(p)]
    pts = [p[np.isfinite(p).all(axis=1)] for p in pts]
    pts = [p for p in pts if len(p)]
    if not pts:
        return np.zeros(3), np.zeros(3)
    pts = np.concatenate(pts)
    return pts.min(axis=0), pts.max(axis=0)


def modelLights(positions, axis=2, gammaCorrect=False):
    """The model's two lights [{"pos", "ambient", "diffuse", "specular", "exponent"}] from its
    meshes' bind pose positions (a list of (n, 3) arrays): on the axis `axis` through the
    bounds centre, 3 bounds diagonals away on either side."""
    lo, hi = _bounds(positions)
    if (lo == hi).all():
        # a point: grown by half its |x| (0.01 at the origin)
        e = abs(lo[0]) * 0.5 or 0.01
        lo, hi = lo - e, hi + e
    center = (hi - lo) * 0.5 + lo
    offset = np.zeros(3)
    offset[min(axis, 2)] = np.linalg.norm(hi - lo) * 3.0
    ambient = 0.1 if gammaCorrect else 0.45
    return [{"pos": center + offset, "ambient": ambient, "diffuse": 1.0, "specular": 0.25, "exponent": 32.0},
            {"pos": center - offset, "ambient": ambient, "diffuse": 1.0, "specular": 0.25, "exponent": 32.0}]


def _allSame(a):
    a = np.asarray(a)
    return len(a) == 0 or bool((a == a[:1]).all())


def modelFacts(meshes):
    """(vertexColors, flatNormals) of a model from its meshes' (normals or None, colors or
    None) arrays: vertex colours are drawn only when some mesh's colours are not all the same,
    and a model whose every mesh has one normal for all its vertices is drawn unlit."""
    vertexColors = any(c is not None and not _allSame(c) for _, c in meshes)
    flatNormals = all(n is None or _allSame(n) for n, _ in meshes)
    return vertexColors, flatNormals


def fixedLit(material, hasNormals, flatNormals, drawsVertexColors):
    """The fixed-function path lights the mesh: unless the material is unlit or blends, the mesh
    has no normals (or the model only flat ones) or draws vertex colours."""
    if material is not None and (_int(getattr(material, "disableLighting", 0)) or explicitBlend(material)):
        return False
    return hasNormals and not flatNormals and not drawsVertexColors


def fixedLightColors(light, diffuse):
    """GL light colours (ambient, diffuse RGBA) the renderer sets for a mesh: the light's
    times the material's diffuse colour."""
    d = diffuse
    a, k = light["ambient"], light["diffuse"]
    return (a * d[0], a * d[1], a * d[2], 1.0), (k * d[0], k * d[1], k * d[2], 1.0)


# --- the shaders: per-pixel lighting and PBR (openoesis shading.rs mesh_shading) ---

# the engine's material defaults (noesis.dll 180038e40 / 180038ec0), where a NoeMaterial lacks
# the attribute
DEFAULT_SPECULAR = (1.0, 1.0, 1.0, 32.0)
DEFAULT_ENV_COLOR = (1.0, 1.0, 1.0, 0.8)
DEFAULT_AMBIENT = (0.0, 0.0, 0.0, 0.0)
#: the engine's blendedNormalFracs (not settable from Python)
BLENDED_NORMAL_FRACS = (0.3, 0.15, 0.15, 0.0)
IDENTITY_SWIZZLE = (1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0)
# the renderer's view options that change the shading (Noesis' data viewer settings, at
# their defaults): material env intensity, "Global Env power" (0: each material's envColor
# alpha), "BRDF clamp"
MATERIAL_ENV_INTENSITY = 1.0
GLOBAL_ENV_POWER = 0.0
BRDF_CLAMP = 4.0


def _float(value, default):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _vec(value, n, default):
    """n floats of a sequence, the missing ones from `default` (all of it when not numbers)."""
    try:
        v = tuple(float(c) for c in value)[:n]
    except (TypeError, ValueError):
        return tuple(default)
    return v + tuple(default)[len(v):]


def swizzleOf(value):
    """setSpecularSwizzle's NoeMat44 (or 4 sequences of 4) as 16 floats: rows as given, which
    GLSL reads as columns (the matrix NoesisPython hands the shader); None when unset."""
    if value is None:
        return None
    try:
        rows = [list(r) for r in (value.mat44 if hasattr(value, "mat44") else value)]
        out = tuple(float(c) for r in rows[:4] for c in r[:4])
    except (TypeError, ValueError):
        return None
    return out if len(out) == 16 else None


class MaterialData:
    """What the shaders read of a NoeMaterial (None: no material), with the engine's defaults
    where it lacks an attribute (openoesis host.py _material)."""

    def __init__(self, material):
        get = (lambda name, default=None: getattr(material, name, default)) if material is not None \
            else (lambda name, default=None: default)
        self.present = material is not None
        self.flags = flags(material)
        self.flags2 = flags2(material)
        self.noLighting = bool(_int(get("disableLighting", 0)))
        self.blendSet = explicitBlend(material)
        self.diffuse = _vec(get("diffuseColor"), 4, (1.0, 1.0, 1.0, 1.0))
        self.specular = _vec(get("specularColor"), 4, DEFAULT_SPECULAR)
        self.envColor = _vec(get("envColor"), 4, DEFAULT_ENV_COLOR)
        self.ambientColor = _vec(get("ambientColor"), 4, DEFAULT_AMBIENT)
        self.rimColor = _vec(get("rimColor"), 3, (0.0, 0.0, 0.0))
        self.rimSize = _float(get("rimSize"), 0.0)
        self.rimPow = _float(get("rimPow"), 0.0)
        self.rimBias = _float(get("rimBias"), 0.0)
        self.rimOfs = _vec(get("rimOfs"), 3, (0.0, 0.0, 0.0))
        self.roughness = (_float(get("roughnessScale"), 1.0), _float(get("roughnessBias"), 0.0))
        self.metal = (_float(get("metalScale"), 1.0), _float(get("metalBias"), 0.0))
        self.aniso = (_float(get("anisoScale"), 0.0), _float(get("anisoAngle"), 0.0))
        self.occlScale = _float(get("occlScale"), 1.0)
        self.fresnelScale = _float(get("pbrFresnelScale"), 1.0)
        self.swizzle = swizzleOf(get("specularSwizzle"))


class Available:
    """The textures a mesh's material can actually use: loaded, the normal map only with
    tangents, the environment map only as a cube map."""

    def __init__(self, diffuse=False, normal=False, specular=False, opacity=False, occlusion=False, env=False):
        self.diffuse, self.normal, self.specular = diffuse, normal, specular
        self.opacity, self.occlusion, self.env = opacity, occlusion, env


class Shading:
    """Everything the shaders need for one mesh with one material (NoesisGLSL's uniforms):
    the path (and `fallback`, the path with per-pixel lighting off), the feature mask and the
    constants."""


def meshShading(material, hasNormals, hasColors, lights, facts, avail, envMips=0):
    """The shading of a mesh (`hasNormals`, `hasColors`: it has normals / vertex colours) with
    `material` (a NoeMaterial or None) in a model with `lights` (modelLights) and `facts`
    ((vertexColors, flatNormals) of modelFacts); `avail` an Available, `envMips` the mip count
    of the prefiltered environment (PBR)."""
    mat = MaterialData(material)
    f, f2 = mat.flags, mat.flags2
    vertexColors = bool(facts[0]) and hasColors
    # the fixed-function path: lit unless the material is unlit, blends, the mesh has no
    # normals (or the model only flat ones) or draws vertex colours
    fixedLitMesh = (not mat.present or (not mat.noLighting and not mat.blendSet)) and hasNormals \
        and not facts[1] and not vertexColors
    fallback = PATH_FIXED if fixedLitMesh else PATH_UNLIT
    # the shaders need a diffuse and a normal texture, unless NMATFLAG2_PREFERPPL
    prefer = bool(f2 & NMATFLAG2_PREFERPPL)
    ppl = mat.present and not mat.noLighting and not f & NMATFLAG_BASICBLEND and hasNormals \
        and (avail.diffuse or prefer) and (avail.normal or prefer)
    pbr = ppl and bool(f & NMATFLAG_PBR_ANY)
    basic = mat.present and bool(f & NMATFLAG_BASICBLEND)
    path = PATH_PBR if pbr else PATH_PPL if ppl else PATH_BASIC if basic else fallback

    mask = 0
    if not avail.normal:
        mask |= 0x1000000
    if f & NMATFLAG_NORMALMAP_FLIPY:
        mask |= 0x4000
    if f & NMATFLAG_NORMALMAP_NODERZ:
        mask |= 0x4
    if f & (NMATFLAG_NORMAL_UV1 | NMATFLAG_SPEC_UV1 | NMATFLAG_DIFFUSE_UV1) \
            or f2 & (NMATFLAG2_OPACITY_UV1 | NMATFLAG2_OPACITY_UV2 | NMATFLAG2_OCCL_UV1):
        mask |= 0x40000
    if f & NMATFLAG_NORMAL_UV1:
        mask |= 0x100000
    if f & NMATFLAG_SPEC_UV1:
        mask |= 0x200000
    # the fixed-function path only takes the diffuse uvs from uv1 when the data viewer picks a
    # uv set, which the preview has no setting for
    if f & NMATFLAG_DIFFUSE_UV1 and ppl:
        mask |= 0x80000
    if avail.occlusion:
        mask |= 0x4000000
        if f2 & NMATFLAG2_OCCL_UV1:
            mask |= 0xc040000
        if f2 & NMATFLAG2_OCCL_ISLM:
            mask |= 0x10000000
        elif f2 & NMATFLAG2_OCCL_BLUE:
            mask |= 0x20000000
        elif f2 & NMATFLAG2_OCCL_GREEN:
            mask |= 0x4000000000
    if avail.opacity:
        mask |= 0x40000000
    if f2 & NMATFLAG2_SPEC_IS_GAMMASPACE:
        mask |= 0x2000000
    aniso = mat.aniso[0] != 0.0 or mat.aniso[1] != 0.0
    if pbr:
        if f & NMATFLAG_PBR_METAL:
            mask |= 0x100
            if f2 & NMATFLAG2_PBR_METAL_SPECBLUE:
                mask |= 0x1000
        if f & NMATFLAG_PBR_SPEC_IR_RG:
            mask |= 0x400
        if f & NMATFLAG_PBR_ROUGHNESS_NRMALPHA:
            mask |= 0x800000
        if f2 & NMATFLAG2_PBR_ROUGHNESS_NRMBLUE:
            mask |= 0x2000000000
        if f & NMATFLAG_PBR_ALBEDOENERGYCON:
            mask |= 0x8
        if f2 & NMATFLAG2_OPACITY_UV1:
            mask |= 0x800000000
        elif f2 & NMATFLAG2_OPACITY_UV2:
            mask |= 0x1000000000
        if aniso and avail.normal:
            mask |= 0x200
        if mat.swizzle is not None:
            mask |= 0x400000
        if f2 & NMATFLAG2_CAVITY_PBR_BLUE:
            mask |= 0x400000000
    if f & NMATFLAG_NMAPSWAPRA:
        mask |= 0x1
    if not pbr:
        if f & NMATFLAG_VCOLORSUBTRACT and vertexColors:
            mask |= 0x80
        if f & NMATFLAG_BLENDEDNORMALS:
            mask |= 0x800
        if f & NMATFLAG_KAJIYAKAY:
            mask |= 0x8
    # the environment map: mEnvm is its colour times the material env intensity, the alpha
    # the global env power or the material's envColor alpha; without one the PBR shader adds
    # the lights' ambient as mEnvm
    envUVWScale = (1.0, 1.0, 1.0, 1.0)
    if avail.env:
        mask |= 0x2
        flip, flipY = bool(f & NMATFLAG_ENV_FLIP), bool(f2 & NMATFLAG2_ENV_FLIP_Y)
        if flip or flipY:
            mask |= 0x8000
            envUVWScale = (1.0, -1.0 if flipY else 1.0, -1.0 if flip else 1.0, 1.0)
        power = GLOBAL_ENV_POWER or mat.envColor[3]
        envm = tuple(c * MATERIAL_ENV_INTENSITY for c in mat.envColor[:3]) + (power,)
        if power not in (0.0, 1.0) and abs(power - 0.8) > 1e-7:
            mask |= 0x10000
    else:
        a = sum(l["ambient"] * 0.25 for l in lights)
        envm = (a, a, a, 1.0)
    if vertexColors:
        mask |= 0x10
    if mat.rimSize != 0.0 and mat.rimPow != 0.0 and mat.rimColor != (0.0, 0.0, 0.0):
        mask |= 0x20
    if not pbr and f & NMATFLAG_GAMMACORRECT:
        mask |= 0x40

    d, s = mat.diffuse, mat.specular
    l1, l2 = lights[0], lights[1]

    def clrdif(l):
        if pbr:
            return (l["diffuse"],) * 3 + (FLT_MAX,)
        return (l["diffuse"] * d[0], l["diffuse"] * d[1], l["diffuse"] * d[2], FLT_MAX)

    def clramb(l):
        a = mat.ambientColor
        return (0.1 * l["ambient"] + a[0], 0.1 * l["ambient"] + a[1], 0.1 * l["ambient"] + a[2], 1.0)

    def expon(l):
        if pbr:
            return (1.0, 1.0, 1.0, 1.0)
        if avail.specular:
            return tuple(s)
        e = l["exponent"] if s[3] <= 0.0 or s[3] >= 1024.0 else s[3]
        return (l["specular"] * s[0], l["specular"] * s[1], l["specular"] * s[2], e)

    # the anisotropy angle in degrees from the tangent, as the rotation of the tangent frame
    angle = (mat.aniso[1] + 90.0) * -0.017453292
    out = Shading()
    out.path, out.fallback, out.mask, out.vertexColors = path, fallback, mask, vertexColors
    out.diffuse = d
    out.spec = (s[0], s[1], s[2], mat.fresnelScale) if pbr else s
    # GL: (scene ambient + 2 lights' ambient) * material ambient 0.2, diffuse * 0.8
    out.fixed = (GL_DEFAULT_MATERIAL_AMBIENT * (l2["ambient"] + l1["ambient"] + l2["ambient"]),
                 GL_DEFAULT_MATERIAL_DIFFUSE * l1["diffuse"])
    out.l1clrdif, out.l2clrdif = clrdif(l1), clrdif(l2)
    out.l1clramb, out.l2clramb = clramb(l1), clramb(l2)
    out.l1expon, out.l2expon = expon(l1), expon(l2)
    out.lposa = tuple(float(v) for v in l1["pos"]) + (1.0,)
    out.lposb = tuple(float(v) for v in l2["pos"]) + (1.0,)
    out.envm = envm
    out.envInfo = (float(envMips), 0.0, 0.0, 0.0)
    out.rimClr = tuple(mat.rimColor) + (1.0,)
    out.rimOfs = tuple(mat.rimOfs) + (0.0,)
    out.rimPowWid = (mat.rimPow, mat.rimSize, mat.rimBias, 0.0)
    out.roughMetal = (mat.roughness[0], mat.roughness[1], mat.metal[0], mat.metal[1])
    out.brdfClamp = (BRDF_CLAMP, 0.0, 0.0, 0.0)
    out.aniso = (np.cos(angle), np.sin(angle), mat.aniso[0], 0.0)
    out.envUVWScale = envUVWScale
    out.occlScale = (mat.occlScale,) * 4
    out.bnrf = BLENDED_NORMAL_FRACS
    out.swizzle = mat.swizzle or IDENTITY_SWIZZLE
    return out


#: no attenuation: the lights' radius (squared) is FLT_MAX
FLT_MAX = 3.4028234663852886e38


def effectivePath(shading, lighting=True, perPixel=True):
    """The path a mesh is drawn by under the view switches: lighting off draws it unlit,
    per-pixel lighting off (Noesis' "Force disable PPL") falls back to the fixed-function
    path (or unlit)."""
    path = shading.path
    if path in (PATH_PPL, PATH_PBR, PATH_BASIC) and not perPixel:
        path = shading.fallback
    if not lighting:
        path = PATH_UNLIT
    return path
