"""The window's input (lib/NoesisViewer.py): rendercanvas events to the viewer's keys, the
camera's mouse controls."""
import math

import NoesisViewer as nv
from NoesisCamera import OrbitCamera


def viewer():
    v = nv.NoesisViewer([])
    v.camera = OrbitCamera(distance=10.0)
    v.size = (2560, 1440)
    v.pixelRatio = 2.0
    return v


def test_key_names():
    assert nv.keyName({"key": "S"}) == "s"  # with Shift
    assert nv.keyName({"key": "ArrowLeft"}) == "ArrowLeft"
    # glfw's keypad keys come as their key codes' characters
    assert nv.keyName({"key": chr(333)}) == "-"
    assert nv.keyName({"key": chr(334).lower()}) == "+"


def test_keys_switch_the_view():
    v = viewer()
    v.onEvent({"event_type": "key_down", "key": "w", "modifiers": ()})
    assert v.view.wireframe and v.overlays.flash.text == "wireframe on"
    v.onEvent({"event_type": "key_down", "key": "]", "modifiers": ()})
    assert math.isclose(v.view.exposure, 1 / 0.9)
    v.onEvent({"event_type": "key_down", "key": "\\", "modifiers": ()})
    assert v.view.exposure == 1.0
    v.onEvent({"event_type": "key_down", "key": chr(333), "modifiers": ()})
    assert v.view.buildStep == len(nv.switches.BUILD_STEPS) - 2


def test_screenshot_keys():
    v = viewer()
    v.onEvent({"event_type": "key_down", "key": "S", "modifiers": ("Meta", "Shift")})
    assert v.pendingScreenshot and not v.view.skeleton
    v.pendingScreenshot = False
    v.onEvent({"event_type": "key_down", "key": "F12", "modifiers": ()})
    assert v.pendingScreenshot


def test_mouse_rotates_pans_and_zooms():
    v = viewer()
    v.onEvent({"event_type": "pointer_down", "x": 100.0, "y": 100.0, "button": 1})
    v.onEvent({"event_type": "pointer_move", "x": 110.0, "y": 95.0, "button": 0})
    # as openoesis-gui: 0.005 radians per logical pixel, dragging right turns the model right
    k = math.degrees(0.005)
    assert math.isclose(v.camera.yaw, 10 * k) and math.isclose(v.camera.pitch, -5 * k)
    v.onEvent({"event_type": "pointer_up", "x": 110.0, "y": 95.0, "button": 1})
    v.onEvent({"event_type": "pointer_down", "x": 110.0, "y": 95.0, "button": 2})
    center = v.camera.center.copy()
    v.onEvent({"event_type": "pointer_move", "x": 120.0, "y": 95.0, "button": 0})
    # the pivot follows the mouse: 10 logical pixels of the 720 the view is high
    moved = float(((v.camera.center - center) ** 2).sum()) ** 0.5
    assert math.isclose(moved, 10 * 10.0 * 2 * math.tan(math.radians(30)) / 720, rel_tol=1e-9)
    v.onEvent({"event_type": "wheel", "dx": 0.0, "dy": -100.0, "x": 0.0, "y": 0.0})
    assert math.isclose(v.camera.distance, 9.0)


def test_backtick_hides_the_log_lines():
    import NoesisViewer
    v = NoesisViewer.NoesisViewer([])
    assert v.overlays.showLog
    v.keyDown("`")
    assert not v.overlays.showLog
    v.keyDown("`")
    assert v.overlays.showLog


def test_c_toggles_face_culling_and_escape_leaves_fullscreen():
    import NoesisViewer
    v = NoesisViewer.NoesisViewer([])
    before = v.view.faceCull
    v.keyDown("c")
    assert v.view.faceCull != before
    quits = []
    v.quit = lambda: quits.append(1)
    v.fullscreen = True
    v.toggleFullscreen = lambda: setattr(v, "fullscreen", False)
    v.keyDown("Escape")
    assert not v.fullscreen and not quits
    v.keyDown("Escape")
    assert quits == [1]
