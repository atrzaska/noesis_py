import math

import numpy as np

from NoesisCamera import OrbitCamera, boundingSphere, framingBox
from NoesisPreviewOptions import PreviewOptions


def test_view_puts_the_pivot_in_front():
    cam = OrbitCamera(center=(1.0, 2.0, 3.0), distance=10.0)
    p = cam.view() @ (1.0, 2.0, 3.0, 1.0)
    assert np.allclose(p[:3], (0.0, 0.0, -10.0))
    assert np.allclose(cam.eye(), (1.0, 2.0, 13.0))
    cam.yaw, cam.pitch = 30.0, -20.0
    assert np.allclose((cam.view() @ (1.0, 2.0, 3.0, 1.0))[:3], (0.0, 0.0, -10.0))
    assert np.allclose(cam.view() @ np.append(cam.eye(), 1.0), (0, 0, 0, 1), atol=1e-9)


def test_basis_turns_a_z_up_model_upright():
    # setAngOfs "0 270 0": world +Z shows as the view's up
    cam = OrbitCamera(basis=PreviewOptions({"setAngOfs": "0 270 0"}).angleTransform())
    assert np.allclose(cam.up(), (0.0, 0.0, 1.0), atol=1e-6)
    assert not cam.mirrored()
    assert OrbitCamera(basis=PreviewOptions({"swapHandedness": "1"}).angleTransform()).mirrored()


def test_framing_box_ignores_far_outliers():
    rng = np.random.default_rng(1)
    pts = rng.uniform(-1, 1, (1000, 3))
    lo, hi = framingBox(pts)
    assert np.allclose(lo, pts.min(axis=0)) and np.allclose(hi, pts.max(axis=0))
    pts[0] = (500.0, 0.0, 0.0)  # a huge floor vertex
    lo, hi = framingBox(pts)
    assert hi[0] < 2.0 and np.isclose(hi[1], pts[:, 1].max())
    assert framingBox(np.zeros((0, 3))) is None


def test_fit_distance_keeps_the_box_in_view():
    cam = OrbitCamera()
    lo, hi = np.array([-1.0, -2.0, -0.5]), np.array([1.0, 2.0, 0.5])
    aspect = 16 / 9
    d = cam.fitDistance(lo, hi, aspect)
    cam.center, cam.distance = (lo + hi) / 2, d
    mvp = cam.projection(aspect) @ cam.view()
    for i in range(8):
        c = np.array([hi[0] if i & 1 else lo[0], hi[1] if i & 2 else lo[1], hi[2] if i & 4 else lo[2], 1.0])
        ndc = mvp @ c
        ndc = ndc[:3] / ndc[3]
        assert (np.abs(ndc[:2]) <= 1.0).all()
    # tall box at 60 degrees: the height decides, the front face at z = 0.5
    assert math.isclose(d, (0.5 + 2.0 / math.tan(math.radians(30))) * 1.05, rel_tol=1e-9)


def test_fit_points_fills_the_view():
    """X: a long thin diagonal bar at an angle fills the view, centred (openoesis-gui's
    fit_points_fills_the_view); its box corners would leave wide gaps."""
    cam = OrbitCamera()
    cam.yaw, cam.pitch = 35.0, -25.0
    t = np.linspace(0.0, 1.0, 101)[:, None]
    pts = np.concatenate([np.hstack([t * 4.0, t * 3.0 + dy, t * 3.0 + dz])
                          for dy, dz in ((0, 0), (0.3, 0), (0, 0.3), (0.3, 0.3))])
    aspect = 1.5
    lo, hi = framingBox(pts)
    boxDistance = cam.fitDistance(lo, hi, aspect)
    cam.fit(pts, aspect)
    mvp = cam.projection(aspect) @ cam.view()
    clip = np.hstack([pts, np.ones((len(pts), 1))]) @ mvp.T
    assert (clip[:, 3] > 0).all()
    ndc = clip[:, :2] / clip[:, 3:4]
    (x0, y0), (x1, y1) = ndc.min(axis=0), ndc.max(axis=0)
    assert x0 >= -1 and x1 <= 1 and y0 >= -1 and y1 <= 1
    assert abs(x0 + x1) < 1e-6 and abs(y0 + y1) < 1e-6
    assert math.isclose(max(x1 - x0, y1 - y0) / 2, 1 / 1.05, rel_tol=1e-6)
    assert boxDistance > cam.distance * 1.3


def test_clip_planes_cover_the_scene():
    cam = OrbitCamera(distance=10.0)
    cam.bounds = boundingSphere([(-1, -1, -1), (1, 1, 1)])
    near, far = cam.clipPlanes()
    assert near == 0.1 and math.isclose(far, 10.0 + math.sqrt(3) * 1.5)


def test_pivot_moves_to_the_surface_in_the_middle_of_the_view():
    import numpy as np
    from NoesisCamera import OrbitCamera
    cam = OrbitCamera(distance=10.0)
    cam.yaw, cam.pitch = 20.0, 10.0
    eye, fwd = cam.eye(), cam.forward()
    cam.setPivotDepth(eye + fwd * 4.0 + cam.right() * 0.5)
    assert np.isclose(cam.distance, 4.0) and np.allclose(cam.eye(), eye)
    cam.setPivotDepth(eye - fwd)  # behind the camera: ignored
    assert np.isclose(cam.distance, 4.0)
