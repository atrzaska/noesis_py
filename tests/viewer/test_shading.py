import numpy as np

import NoesisShading as sh
from inc_noesis import NoeMaterial


def mat(**attrs):
    m = NoeMaterial("m", "")
    for k, v in attrs.items():
        setattr(m, k, v)
    return m


def test_blend_factor_names_and_numbers():
    assert sh.blendFactor("GL_SRC_ALPHA") == 5 and sh.blendFactor("gl_one") == 2
    assert sh.blendFactor("GL_NOPE") == 0 and sh.blendFactor(None) == 0
    assert sh.blendFactor(9) == 9 and sh.blendFactor(0x303) == 6 and sh.blendFactor(0x1000) == 0


def test_blend_of():
    assert sh.blendOf(None) == sh.DEFAULT
    assert sh.blendOf(mat()) == sh.DEFAULT
    assert sh.blendOf(mat(defaultBlend=0)) == sh.OPAQUE
    assert sh.blendOf(mat(blendSrc="GL_ONE", blendDst="GL_ZERO")) == sh.OPAQUE
    assert sh.blendOf(mat(blendSrc="GL_SRC_ALPHA", blendDst="GL_ONE")) == (0x302, 0x1, False)
    # one factor alone is no blend mode
    assert sh.blendOf(mat(blendSrc="GL_ONE")) == sh.DEFAULT
    # lightmaps multiply unless their material blends
    assert sh.lightmapBlend(mat()) == (0x0, 0x300, False)
    assert sh.lightmapBlend(mat(blendSrc="GL_ONE", blendDst="GL_ONE")) == (0x1, 0x1, False)


def test_draw_order():
    mats = [mat(blendSrc="GL_ONE", blendDst="GL_ONE"), mat(flags=sh.NMATFLAG_SORT01), mat(),
            mat(flags2=sh.NMATFLAG2_DECAL), mat(defaultBlend=0), None]
    order = sorted(range(len(mats)), key=lambda i: sh.drawOrderKey(mats[i], i))
    # opaque and decals first (model order), then the default blend, then SORT01, then blend modes
    assert order == [3, 4, 2, 5, 1, 0]


def test_model_lights():
    a, b = sh.modelLights([np.array([[-1.0, 0.0, 0.0], [1.0, 2.0, 0.0]])], axis=2)
    diag = np.linalg.norm([2.0, 2.0, 0.0])
    assert np.allclose(a["pos"], (0.0, 1.0, 3 * diag)) and np.allclose(b["pos"], (0.0, 1.0, -3 * diag))
    assert (a["ambient"], a["diffuse"]) == (0.45, 1.0)
    assert sh.modelLights([np.zeros((1, 3))], gammaCorrect=True)[0]["ambient"] == 0.1
    # a point at the origin grows by 0.01
    p = sh.modelLights([np.zeros((1, 3))], axis=0)[0]["pos"]
    assert np.allclose(p, (3 * np.linalg.norm([0.02] * 3), 0, 0))


def test_fixed_function_rules():
    n = np.array([[0, 0, 1.0], [0, 1.0, 0]])
    flatN = np.array([[0, 0, 1.0], [0, 0, 1.0]])
    c = np.array([[1, 0, 0, 1.0], [0, 1, 0, 1.0]])
    white = np.ones((2, 4))
    assert sh.modelFacts([(n, white)]) == (False, False)
    assert sh.modelFacts([(flatN, None), (None, c)]) == (True, True)
    assert sh.fixedLit(mat(), True, False, False)
    assert sh.fixedLit(None, True, False, False)
    assert not sh.fixedLit(mat(disableLighting=1), True, False, False)
    assert not sh.fixedLit(mat(blendSrc="GL_ONE", blendDst="GL_ONE"), True, False, False)
    assert not sh.fixedLit(mat(), False, False, False)
    assert not sh.fixedLit(mat(), True, True, False)
    assert not sh.fixedLit(mat(), True, False, True)


def test_two_sided():
    assert sh.twoSided(mat(flags=sh.NMATFLAG_TWOSIDED))
    assert sh.twoSided(None, True)
    assert not sh.twoSided(mat())


def shade(m, avail=None, hasNormals=True, hasColors=False, facts=(False, False), envMips=0):
    lights = sh.modelLights([np.array([[0.0, 0.0, 0.0], [1.0, 2.0, 0.0]])])
    return sh.meshShading(m, hasNormals, hasColors, lights, facts, avail or sh.Available(), envMips)


def test_shading_paths():
    # (openoesis shading.rs `paths`)
    both = sh.Available(diffuse=True, normal=True)
    plain = mat()
    assert shade(plain).path == sh.PATH_FIXED
    # the shaders need a diffuse and a normal texture, or NMATFLAG2_PREFERPPL
    assert shade(plain, both).path == sh.PATH_PPL
    assert shade(plain, sh.Available(diffuse=True)).path == sh.PATH_FIXED
    s = shade(mat(flags2=sh.NMATFLAG2_PREFERPPL))
    assert (s.path, s.mask & 0x1000000) == (sh.PATH_PPL, 0x1000000)
    metal = mat(flags=sh.NMATFLAG_PBR_METAL)
    assert shade(metal, both).path == sh.PATH_PBR and shade(metal, both).mask & 0x100
    # no material: never the shaders
    assert shade(None, both).path == sh.PATH_FIXED
    # blending or unlit materials skip fixed-function lighting
    blended = mat(blendSrc="GL_SRC_ALPHA", blendDst="GL_ONE")
    assert shade(blended).path == sh.PATH_UNLIT and shade(blended, both).path == sh.PATH_PPL
    assert shade(mat(disableLighting=1), both).path == sh.PATH_UNLIT
    s = shade(mat(flags=sh.NMATFLAG_BASICBLEND), both)
    assert (s.path, s.fallback) == (sh.PATH_BASIC, sh.PATH_FIXED)
    # no normals; flat normals or vertex colours fall back to unlit
    assert shade(plain, both, hasNormals=False).path == sh.PATH_UNLIT
    assert shade(plain, facts=(False, True)).path == sh.PATH_UNLIT
    assert shade(plain, hasColors=True, facts=(True, False)).path == sh.PATH_UNLIT
    # occlusion and opacity bits, and their uv sets
    occl = mat(flags2=sh.NMATFLAG2_PREFERPPL | sh.NMATFLAG2_OCCL_UV1 | sh.NMATFLAG2_OCCL_BLUE | sh.NMATFLAG2_OPACITY_UV2,
               flags=sh.NMATFLAG_PBR_METAL | sh.NMATFLAG_DIFFUSE_UV1)
    m = shade(occl, sh.Available(occlusion=True, opacity=True)).mask
    assert m & 0xfc0c0000 == 0x6c0c0000 and m & 0x1800000000 == 0x1000000000
    # the fixed-function path ignores NMATFLAG_DIFFUSE_UV1
    assert shade(mat(flags=sh.NMATFLAG_DIFFUSE_UV1)).mask & 0x80000 == 0
    # the default lights: (0.45 * 3) * 0.2 ambient, 0.8 diffuse
    f = shade(plain).fixed
    assert abs(f[0] - 0.27) < 1e-6 and f[1] == 0.8


def test_shading_constants():
    both = sh.Available(diffuse=True, normal=True)
    # PPL: the light colours times the diffuse; specular 0.25 * the specular colour with its
    # power (the light's 32 outside (0, 1024)); with a specular map the colour as is
    m = mat(diffuseColor=(0.5, 1.0, 1.0, 1.0), specularColor=(1.0, 0.5, 1.0, 64.0))
    s = shade(m, both)
    assert s.l1clrdif[:3] == (0.5, 1.0, 1.0) and s.l1expon == (0.25, 0.125, 0.25, 64.0)
    assert shade(mat(specularColor=(1, 1, 1, 0)), both).l1expon[3] == 32.0
    assert shade(m, sh.Available(diffuse=True, normal=True, specular=True)).l2expon == (1.0, 0.5, 1.0, 64.0)
    # ambient: 0.1 * the light's plus the material's ambient colour
    assert abs(s.l1clramb[0] - 0.045) < 1e-9
    # without an environment map mEnvm is the lights' ambient / 4 each
    assert np.allclose(s.envm, (0.225, 0.225, 0.225, 1.0))
    # an env map: its colour and power; a power other than 0, 1, 0.8 sets 0x10000
    env = shade(mat(envColor=(0.5, 0.5, 0.5, 0.5), flags=sh.NMATFLAG_ENV_FLIP), sh.Available(True, True, env=True))
    assert env.envm == (0.5, 0.5, 0.5, 0.5) and env.mask & 0x10002 == 0x10002
    assert env.mask & 0x8000 and env.envUVWScale == (1.0, 1.0, -1.0, 1.0)
    assert shade(mat(), sh.Available(True, True, env=True)).mask & 0x10000 == 0
    # rim light needs size, power and colour; KAJIYAKAY / BLENDEDNORMALS not for PBR
    rim = mat(rimColor=(1, 1, 1), rimSize=1.0, rimPow=3.0)
    assert shade(rim, both).mask & 0x20 and not shade(mat(rimSize=1.0, rimPow=3.0), both).mask & 0x20
    assert shade(mat(flags=sh.NMATFLAG_KAJIYAKAY | sh.NMATFLAG_BLENDEDNORMALS), both).mask & 0x808 == 0x808
    pbr = shade(mat(flags=sh.NMATFLAG_PBR_SPEC | sh.NMATFLAG_KAJIYAKAY), both)
    assert pbr.mask & 0x808 == 0 and pbr.l1clrdif[:3] == (1.0, 1.0, 1.0) and pbr.spec[3] == 1.0
    # the per-pixel and lighting switches
    assert sh.effectivePath(s) == sh.PATH_PPL
    assert sh.effectivePath(s, perPixel=False) == sh.PATH_FIXED
    assert sh.effectivePath(s, lighting=False) == sh.PATH_UNLIT
    assert sh.effectivePath(shade(mat(blendSrc="GL_ONE", blendDst="GL_ONE"), both), perPixel=False) == sh.PATH_UNLIT
