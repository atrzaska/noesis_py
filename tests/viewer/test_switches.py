"""The material switches, views and build steps (lib/NoesisSwitches.py, as openoesis-gui's)."""
from types import SimpleNamespace

import NoesisSwitches as sw


def ViewState():
    """The switches of a viewer's view state, at their defaults."""
    return SimpleNamespace(lighting=True, perPixel=True, off=0, viewMode=0, shadows=False, buildStep=sw.NOESIS_STEP)


def test_lighting_modes_cycle():
    v = ViewState()
    assert sw.lightingMode(v) == 2
    assert sw.cycleLighting(v) == "lighting off" and (v.lighting, v.perPixel) == (False, False)
    assert sw.cycleLighting(v) == "simple lighting (fixed-function)" and (v.lighting, v.perPixel) == (True, False)
    assert sw.cycleLighting(v) == "per-pixel lighting" and (v.lighting, v.perPixel) == (True, True)
    # L turns lighting off without forgetting per-pixel
    v.lighting = False
    assert sw.lightingMode(v) == 0 and v.perPixel


def test_feature_switches_and_views():
    v = ViewState()
    assert sw.toggleFeature(v, sw.OFF_SPECULAR) == ("specular + reflections", False)
    assert v.off == sw.OFF_SPECULAR
    assert sw.toggleFeature(v, sw.OFF_SPECULAR) == ("specular + reflections", True) and v.off == 0
    bits = [b for _, b, _ in sw.MATERIAL_SWITCHES]
    assert len(set(bits)) == len(bits) == 8 and sum(bits) == 255
    names = [sw.cycleView(v) for _ in sw.VIEW_NAMES]
    assert names[-1] == "final" and names[0] == "normals" and v.viewMode == 0


def test_build_steps():
    v = ViewState()
    assert sw.setBuildStep(v, 0) == "geometry only (no materials)"
    assert (v.viewMode, v.lighting) == (sw.VIEW_CLAY, False)
    sw.setBuildStep(v, 2)
    assert (v.viewMode, v.lighting, v.perPixel) == (0, True, False)
    sw.setBuildStep(v, 3)
    assert v.perPixel and v.off & sw.OFF_NORMAL_MAPS and not v.shadows
    # clamped at both ends; the last turns everything on, with shadows
    sw.setBuildStep(v, 99)
    assert (v.buildStep, v.off, v.shadows) == (sw.NOESIS_STEP, 0, True)
    sw.setBuildStep(v, -1)
    assert v.buildStep == 0


def test_viewer_defaults_render_as_noesis():
    from NoesisViewer import ViewState as Viewer
    v = Viewer()
    assert (v.lighting, v.perPixel, v.off, v.viewMode, v.shadows) == (True, True, 0, 0, False)
    # the preview starts at the last build step: Noesis' look (shadows aside)
    assert v.buildStep == sw.NOESIS_STEP
    name, mode, off, shadows = sw.BUILD_STEPS[sw.NOESIS_STEP]
    assert (mode, off) == (sw.lightingMode(v), v.off)
