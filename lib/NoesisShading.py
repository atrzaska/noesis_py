"""How Noesis' GL renderer (noegl_opengl.dll) draws a mesh with its fixed-function path, on the
CPU side (a port of openoesis-gui's shading.rs / render.rs; no GL calls here):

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
  order (its qsort comparator 18000adc0).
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
    """The model's two lights [{"pos", "ambient", "diffuse"}] from its meshes' bind pose
    positions (a list of (n, 3) arrays): on the axis `axis` through the bounds centre, 3 bounds
    diagonals away on either side."""
    lo, hi = _bounds(positions)
    if (lo == hi).all():
        # a point: grown by half its |x| (0.01 at the origin)
        e = abs(lo[0]) * 0.5 or 0.01
        lo, hi = lo - e, hi + e
    center = (hi - lo) * 0.5 + lo
    offset = np.zeros(3)
    offset[min(axis, 2)] = np.linalg.norm(hi - lo) * 3.0
    ambient = 0.1 if gammaCorrect else 0.45
    return [{"pos": center + offset, "ambient": ambient, "diffuse": 1.0},
            {"pos": center - offset, "ambient": ambient, "diffuse": 1.0}]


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
