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
