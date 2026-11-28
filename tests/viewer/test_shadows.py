"""The shadow map's fit (lib/NoesisShadows.py, openoesis render.rs / camera.rs)."""
import math

import numpy as np

import NoesisShadows as ns


def test_shadow_focus_covers_the_view():
    # 90 degrees, square: half height = distance, half diagonal = sqrt(2) x that
    c, r = ns.shadowFocus((0, 0, 10), (0, 0, 0), 90.0, 1.0)
    assert np.allclose(c, 0) and abs(r - 10 * math.sqrt(2) * 1.25) < 1e-9


def test_look_at_and_ortho():
    v = ns.lookAt((0, 0, 5), (0, 0, 0), (0, 1, 0))
    assert np.allclose(v @ (0, 0, 0, 1), (0, 0, -5, 1))
    p = ns.ortho(-1, 1, -1, 1, 1, 9)
    assert np.allclose(p @ (0, 0, -1, 1), (0, 0, -1, 1)) and np.allclose(p @ (0, 0, -9, 1), (0, 0, 1, 1))


def test_shadow_light_is_raised_to_45_degrees():
    """openoesis render.rs shadow_light_is_raised_to_45_degrees."""
    s = math.sqrt(0.5)
    assert np.allclose(ns.shadowLightDir((0, 0, 1), (0, 1, 0)), (0, s, s))
    assert np.allclose(ns.shadowLightDir((s, -s, 0), (0, 1, 0)), (s, s, 0))
    high = np.array([0.3, 1.0, 0.2]) / np.linalg.norm([0.3, 1.0, 0.2])
    assert np.array_equal(ns.shadowLightDir(high, (0, 1, 0)), high)
    assert np.allclose(ns.shadowLightDir((0, -1, 0), (0, 1, 0)), (0, 1, 0))
    # a Z-up scene (setAngOfs)
    assert np.allclose(ns.shadowLightDir((0, -1, 0), (0, 0, 1)), (0, -s, s))


def test_fit_whole_scene_and_focus():
    # one model at the origin, radius 1, its light far along +z (shadows from 45 degrees up)
    models = [((0.0, 0.0, 0.0), 1.0, (0.0, 0.0, 30.0))]
    fit = ns.fitShadow(models)
    r = 1.05
    assert fit.area is None and abs(fit.texel - 2 * r / ns.SHADOW_SIZE) < 1e-12
    assert abs(fit.offset - fit.texel * 1.5) < 1e-12
    # the scene centre lands in the middle of the map, between the depth planes
    c = fit.viewProj @ (0, 0, 0, 1)
    assert np.allclose(c[:2] / c[3], 0) and -1 < c[2] / c[3] < 1
    # nearer the light is nearer (smaller depth)
    assert (fit.viewProj @ (0, 0, 1, 1))[2] < c[2]
    # the edge of the scene sphere is the edge of the map
    assert abs((fit.viewProj @ (r, 0, 0, 1))[0] - 1) < 1e-9
    # a focus smaller than the scene: the map covers it, and it is the area meshes may enclose
    fit = ns.fitShadow(models, ((0.5, 0.0, 0.0), 0.25))
    assert fit.area is not None and abs(fit.texel - 0.5 / ns.SHADOW_SIZE) < 1e-12
    assert np.allclose((fit.viewProj @ (0.5, 0, 0, 1))[:2], 0)
    # a focus bigger than the scene is the whole scene
    assert ns.fitShadow(models, ((0, 0, 0), 5.0)).area is None
    assert ns.fitShadow([]) is None


def test_enclosing_meshes_and_posed_centre():
    assert ns.encloses(((0, 0, 0), 10.0), (1, 0, 0), 2.0)
    # smaller than 3/4 of the area, or off to the side: casts
    assert not ns.encloses(((0, 0, 0), 1.0), (0, 0, 0), 2.0)
    assert not ns.encloses(((20, 0, 0), 10.0), (0, 0, 0), 2.0)
    c, r = ns.boundsSphere(np.array([(0, 0, 0), (2, 0, 0), (np.nan, 0, 0)]))
    assert np.allclose(c, (1, 0, 0)) and r == 1.0
    # the bind centre moved by the bones (row vectors), averaged
    m = np.tile(np.eye(4), (2, 1, 1))
    m[1, 3, :3] = (2, 0, 0)
    assert np.allclose(ns.posedCenter((1, 0, 0), m), (2, 0, 0))
    assert np.allclose(ns.posedCenter((1, 0, 0), None), (1, 0, 0))
