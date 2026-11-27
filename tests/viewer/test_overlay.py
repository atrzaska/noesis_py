"""The preview's overlays' logic (lib/NoesisOverlay.py): the flash."""
from types import SimpleNamespace

import pytest

import NoesisOverlay as ov


def test_flash_shows_2_seconds_fading_over_the_last_half():
    f = ov.Flash()
    assert f.current(0.0) is None
    f.set("exposure 1.00", at=10.0)
    assert f.current(10.0) == ("exposure 1.00", 1.0)
    assert f.current(11.5) == ("exposure 1.00", 1.0)
    text, alpha = f.current(11.75)
    assert alpha == pytest.approx(0.5)
    assert f.current(12.0) is None
    assert f.text is None
    # a new message replaces the old one and starts over
    f.set("skeleton on", at=20.0)
    f.set("skeleton off", at=21.0)
    assert f.current(22.5) == ("skeleton off", 1.0)


def test_playback_labels():
    anim = SimpleNamespace(numFrames=11520, name="dance")
    a = SimpleNamespace(frame=1988.6, anim=anim, current=1, anims=[None, anim, None])
    assert ov.frameLabel(a) == "frame 1988 / 11520"
    assert ov.animationLabel(a) == "animation 2 / 3: dance"


def test_window_title():
    assert ov.windowTitle(["/x/y/model.pmx"]) == "Noesis-Py - model.pmx"
    assert ov.windowTitle(["a.pmx", "b/c.vmd"]) == "Noesis-Py - a.pmx, c.vmd"
    assert ov.windowTitle([]) == "Noesis-Py"
