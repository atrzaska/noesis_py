"""setPreviewOption as the engine reads it (NoesisPreviewOptions)."""
import numpy as np

import NoesisPreviewOptions as po
from NoesisPreviewOptions import PreviewOptions


def test_strtol():
    s = po.strtol
    assert [s(None), s(""), s("1"), s(" \t-12x"), s("+7"), s("0x10"), s("abc"), s("1.9"), s("-"), s(1)] == \
        [0, 0, 1, -12, 7, 0, 0, 1, 0, 1]
    assert s("99999999999") == 2 ** 31 - 1 and s("-99999999999") == -2 ** 31


def test_names_are_case_insensitive():
    opts = PreviewOptions.afterLoad({"DRAWALLMODELS": "1", "SetAngOfs": "0 270 0", "customThing": "x"})
    assert opts.flag("drawAllModels") and opts.angOfs() == [0.0, 270.0, 0.0]
    assert opts.values["customThing"] == "x"
    assert not opts.flag("animateAllModels") and opts.value("lightAxis") == 0


def test_reset_rules():
    store = {"drawAllModels": "1", "LIGHTAXIS": "1", "setAngOfs": "0 0 0", "ddsati2nonorm": "1",
             "setAnimSpeed": "30", "setAnimPlay": "1", "setSkelToShow": "1", "custom": "x"}
    po.resetForPreview(store)
    # the per-load state and the command-line block go; the speed, one-shots and unknown stay
    assert store == {"setAnimSpeed": "30", "setAnimPlay": "1", "setSkelToShow": "1", "custom": "x"}
    store["setanimplay"] = "0"
    opts = PreviewOptions.afterLoad(store)
    # the one-shots are consumed by the load
    assert store == {"setAnimSpeed": "30", "custom": "x"}
    assert opts.animSpeed() == 30.0
    assert set(opts.oneShots) == {"setAnimPlay", "setSkelToShow"} and opts.oneShots["setSkelToShow"]


def test_preview_angle_offset():
    assert PreviewOptions({}).angleTransform() is None
    # a Z-up model at yaw 270: up is the view's up, its front (-Y) faces the camera (+Z)
    m = PreviewOptions({"setAngOfs": "0 270 0"}).angleTransform()
    assert np.allclose(m @ [0, 0, 1], [0, 1, 0], atol=1e-6)
    assert np.allclose(m @ [0, -1, 0], [0, 0, 1], atol=1e-6)
    # the default angles are no rotation; sscanf stops at the first bad field
    assert np.allclose(PreviewOptions({"setAngOfs": "0 270 90"}).angleTransform(), np.eye(3), atol=1e-6)
    m = PreviewOptions({"setAngOfs": "0 x 90"}).angleTransform()  # as "0 0 0"
    assert np.allclose(m @ [0, 0, 1], [0, 1, 0], atol=1e-6) and np.allclose(m @ [0, -1, 0], [1, 0, 0], atol=1e-6)


def test_swap_handedness():
    m = PreviewOptions({"swapHandedness": "1"}).angleTransform()
    assert np.allclose(m, np.diag([-1, 1, 1]), atol=1e-6)
    m = PreviewOptions({"swapHandedness": "1", "setAngOfs": "0 270 0"}).angleTransform()
    assert np.allclose(m @ [0, 0, 1], [0, 1, 0], atol=1e-6) and np.allclose(m @ [-1, 0, 0], [1, 0, 0], atol=1e-6)
    assert np.linalg.det(m) < 0
    flipped = PreviewOptions({}, prefs={"flipHandedness": True})
    assert np.allclose(flipped.angleTransform(), np.diag([-1, 1, 1]), atol=1e-6)


def test_light_axis():
    assert PreviewOptions({}).lightAxis() == 2
    assert PreviewOptions({"lightAxis": "1"}).lightAxis() == 0
    assert PreviewOptions({"lightAxis": "-4"}).lightAxis() == 1
    # a setAngOfs yaw of 180 drops the +2
    assert PreviewOptions({"lightAxis": "1", "setAngOfs": "0 180 0"}).lightAxis() == 1


def test_auto_load_non_diffuse_default_on():
    assert PreviewOptions({}).autoLoadNonDiffuse()
    assert not PreviewOptions({}, prefs={"autoLoadNonDiffuse": False}).autoLoadNonDiffuse()
    assert PreviewOptions({"autoLoadNonDiffuse": "1"}, prefs={"autoLoadNonDiffuse": False}).autoLoadNonDiffuse()
