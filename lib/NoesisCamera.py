"""The viewer's orbit camera (a port of openoesis-gui's camera.rs):

    view = translate(0, 0, -distance) * rotX(pitch) * rotY(yaw) * basis * translate(-center)

for column vectors, `basis` the plugin's preview angle offset (setAngOfs / swapHandedness:
NoesisPreviewOptions.PreviewOptions.angleTransform; identity by default), so a Z-up model
orbits upright while the scene stays in world space. `center` is the orbit pivot and always
sits in the middle of the view; panning moves it.
"""
import math

import numpy as np

#: the near plane, as a fraction of the distance to the pivot
NEAR_FRACTION = 0.01
#: the scene's bounding radius is scaled by this for the far plane, so animation that moves
#: geometry out of its bind pose bounds is not clipped
BOUNDS_MARGIN = 1.5


#: orbit speed of a left drag, as openoesis-gui's (and pddt-player's free camera)
ROTATE_DEGREES_PER_PIXEL = math.degrees(0.005)


def rotX(deg):
    s, c = math.sin(math.radians(deg)), math.cos(math.radians(deg))
    return np.array([[1, 0, 0], [0, c, -s], [0, s, c]], dtype=np.float64)


def rotY(deg):
    s, c = math.sin(math.radians(deg)), math.cos(math.radians(deg))
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]], dtype=np.float64)


def finitePoints(points):
    p = np.asarray(points, dtype=np.float64).reshape(-1, 3)
    return p[np.isfinite(p).all(axis=1)]


def framingBox(points):
    """The box the camera frames for points (n, 3): (min, max corners), None without points.
    Per axis the bounding box, except where a few points reach far beyond the rest (the full
    extent more than twice the 2nd-98th percentile's): there the percentiles, so a few huge
    meshes (sky domes, floors) don't push the camera away from everything else."""
    p = finitePoints(points)
    if not len(p):
        return None
    lo, hi = p.min(axis=0), p.max(axis=0)
    plo, phi = np.percentile(p, 2.0, axis=0), np.percentile(p, 98.0, axis=0)
    wide = (hi - lo) > 2.0 * (phi - plo)
    return np.where(wide, plo, lo), np.where(wide, phi, hi)


def boundingSphere(points):
    """(centre of the bounding box, radius to its farthest point), None without points."""
    p = finitePoints(points)
    if not len(p):
        return None
    center = (p.min(axis=0) + p.max(axis=0)) / 2
    return center, float(np.linalg.norm(p - center, axis=1).max())


class OrbitCamera:
    def __init__(self, center=(0.0, 0.0, 0.0), distance=5.0, basis=None, fovY=60.0):
        self.center = np.array(center, dtype=np.float64)
        self.distance = float(distance)
        self.yaw = 0.0  # degrees
        self.pitch = 0.0  # degrees
        self.fovY = fovY
        self.basis = np.eye(3) if basis is None else np.asarray(basis, dtype=np.float64)
        #: bounding sphere (centre, radius) of the scene, for the far plane
        self.bounds = None

    def resetTo(self, center, distance):
        """Back to the default angles looking at `center` from `distance`."""
        self.center = np.array(center, dtype=np.float64)
        self.distance = float(distance)
        self.yaw = self.pitch = 0.0

    def frame(self, points):
        """Centre on and fit the framing box of points at the default angles."""
        box = framingBox(points)
        if box is None:
            self.resetTo((0.0, 0.0, 0.0), 5.0)
            return
        lo, hi = box
        self.resetTo((lo + hi) / 2, max(float((hi - lo).max()) * 1.2, 1e-3))

    def rotation(self):
        """World to view rotation (3x3, column vectors)."""
        return rotX(self.pitch) @ rotY(self.yaw) @ self.basis

    def orientation(self):
        """Camera to world rotation."""
        return self.rotation().T

    def right(self):
        return self.orientation() @ (1.0, 0.0, 0.0)

    def up(self):
        return self.orientation() @ (0.0, 1.0, 0.0)

    def forward(self):
        return self.orientation() @ (0.0, 0.0, -1.0)

    def eye(self):
        return self.center - self.forward() * self.distance

    def setPivotDepth(self, point):
        """Moves the pivot along the view axis to the depth of `point` (the surface in the
        middle of the view) without moving or turning the camera: the distance becomes the
        point's depth, so rotation orbits around it and the wheel zooms towards it; points
        behind the camera are ignored (camera.rs set_pivot_depth)."""
        eye, forward = self.eye(), self.forward()
        depth = float(np.dot(np.asarray(point, np.float64) - eye, forward))
        if math.isfinite(depth) and depth > 1e-6:
            self.distance = depth
            self.center = eye + forward * depth

    def view(self):
        """4x4 view matrix (column vectors)."""
        r = self.rotation()
        m = np.eye(4)
        m[:3, :3] = r
        m[:3, 3] = -r @ self.center + (0.0, 0.0, -self.distance)
        return m

    def mirrored(self):
        """True when the view mirrors the scene (swapHandedness): front faces turn around."""
        return np.linalg.det(self.basis) < 0

    def rotate(self, dx, dy, degreesPerPixel=ROTATE_DEGREES_PER_PIXEL):
        """Mouse drag in (logical) pixels (left button), as openoesis-gui's camera.rs: dragging
        right turns the model right (yaw grows), 0.005 radians per pixel."""
        self.yaw += dx * degreesPerPixel
        self.pitch += dy * degreesPerPixel

    def pan(self, dx, dy, height):
        """Mouse drag in pixels (screen y down): moves the pivot along the view's right/up axes,
        so the scene follows the mouse."""
        scale = self.distance * 2.0 * math.tan(math.radians(self.fovY) / 2) / max(height, 1)
        self.center = self.center + (-self.right() * dx + self.up() * dy) * scale

    def zoom(self, steps):
        """Wheel: positive steps zoom in."""
        self.distance = max(self.distance * 0.9 ** steps, 1e-6)

    def fitDistance(self, lo, hi, aspect):
        """The distance from the box's centre at which the whole box (min, max corners) is in
        view at the current angles, field of view and aspect (width / height), with a small
        margin."""
        lo, hi = np.asarray(lo, np.float64), np.asarray(hi, np.float64)
        center = (lo + hi) / 2
        tanV = math.tan(math.radians(self.fovY) / 2)
        tanH = tanV * max(aspect, 1e-3)
        right, up, back = self.right(), self.up(), -self.forward()
        d = 0.0
        for i in range(8):
            corner = np.array([hi[0] if i & 1 else lo[0], hi[1] if i & 2 else lo[1], hi[2] if i & 4 else lo[2]])
            q = corner - center
            # the corner is q.back nearer the camera than the centre: in view when its offsets
            # across the view fit the frustum at that depth
            z = q @ back
            d = max(d, z + abs(q @ right) / tanH, z + abs(q @ up) / tanV)
        return max(d * 1.05, 1e-3)

    def fitPoints(self, points, lo, hi, aspect):
        """(pivot, distance) at which the points that lie in the box (lo, hi; framingBox's, so
        far outliers are left out) fill the view at the current angles, field of view and
        aspect, 5% in from the edges, as openoesis-gui's fit_points. The pivot moves only across
        the view (at the box centre's depth), so the projected extents are centred; None without
        such points."""
        p = np.asarray(points, np.float64).reshape(-1, 3)
        lo, hi = np.asarray(lo, np.float64), np.asarray(hi, np.float64)
        p = p[np.all((p >= lo) & (p <= hi), axis=1)]
        if not len(p):
            return None
        origin = (lo + hi) / 2
        tanV = math.tan(math.radians(self.fovY) / 2) / 1.05
        tanH = tanV * max(aspect, 1e-3)
        right, up, back = self.right(), self.up(), -self.forward()
        q = p - origin
        x, y, z = q @ right, q @ up, q @ back
        # a point (x, y across the view, z towards the camera) is in view from distance d with the
        # pivot moved by c when |x - c| <= tan * (d - z); the smallest d is the mean of
        # max(z + x / tan) and max(z - x / tan), at c = tan * (their difference) / 2
        m = [np.max(z + x / tanH), np.max(z - x / tanH), np.max(z + y / tanV), np.max(z - y / tanV)]
        dh, dv = (m[0] + m[1]) / 2, (m[2] + m[3]) / 2
        # never on top of a point (a thin part pointing at the camera)
        d = max(dh, dv, np.max(z) + np.linalg.norm(hi - lo) * 0.05, 1e-3)

        def centre(v, closed, exact):
            # the offset that centres one axis's projected extent from d (closed form where that
            # axis decides d, else bisection: the extent's ends fall as the offset grows)
            if exact:
                return closed
            a, b = v.min(), v.max()
            for _ in range(40):
                c = (a + b) / 2
                s = (v - c) / (d - z)
                a, b = (c, b) if s.min() + s.max() > 0 else (a, c)
            return (a + b) / 2

        cx = centre(x, tanH * (m[0] - m[1]) / 2, d == dh)
        cy = centre(y, tanV * (m[2] - m[3]) / 2, d == dv)
        return origin + right * cx + up * cy, d

    def fit(self, points, aspect):
        """X (center model): the points (those in their framing box) centred and filling the
        view at the current angles."""
        box = framingBox(points)
        if box is None:
            return
        fitted = self.fitPoints(points, box[0], box[1], aspect)
        if fitted is not None:
            self.center, self.distance = fitted

    def clipPlanes(self):
        """(near, far): near a fraction of the distance to the pivot, far just past the scene's
        bounding sphere (with a margin)."""
        near = max(self.distance * NEAR_FRACTION, 1e-6)
        if self.bounds is None:
            return near, near * 1e5
        c, r = self.bounds
        far = max(float(np.linalg.norm(self.eye() - c)) + r * BOUNDS_MARGIN, near * 2.0)
        return near, far

    def projection(self, aspect):
        """4x4 right-handed reversed-Z perspective (column vectors, as camera.rs): depth 1 at
        the near plane, 0 at the far plane (wgpu's 0..1 clip depth)."""
        near, far = self.clipPlanes()
        f = 1.0 / math.tan(math.radians(self.fovY) / 2)
        m = np.zeros((4, 4))
        m[0, 0] = f / max(aspect, 1e-6)
        m[1, 1] = f
        m[2, 2] = near / (far - near)
        m[2, 3] = far * near / (far - near)
        m[3, 2] = -1.0
        return m
