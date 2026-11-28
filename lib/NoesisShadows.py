"""Shadows (the 2 key; not in Noesis, off renders as Noesis does), as openoesis-gui casts them
(render.rs): a directional light from the first drawn model's first light's side towards the
scene, raised to at least 45 degrees above the horizon (shadowLightDir),
an orthographic shadow map fitted to what the camera looks at (camera.rs shadow_focus), depth
over the whole scene so whatever stands between the light and the focus casts; meshes around
the whole shadowed area (sky domes, cloud shells, floors) cast none; receivers look the map up
a normal offset (1.5 texels) towards the light. The shader side is preview.wgsl's shadow_at.
Column vector matrices (numpy), GL's clip space (NoesisRenderer.globalsData turns the depth into
wgpu's 0..1)."""
import math

import numpy as np

#: the shadow map's size in texels
SHADOW_SIZE = 2048
#: the receivers' normal offset, in shadow map texels
NORMAL_OFFSET_TEXELS = 1.5


def lookAt(eye, center, up):
    """A right-handed view matrix (gluLookAt)."""
    eye, center, up = (np.asarray(v, np.float64) for v in (eye, center, up))
    f = center - eye
    f /= np.linalg.norm(f)
    s = np.cross(f, up)
    s /= np.linalg.norm(s)
    u = np.cross(s, f)
    m = np.eye(4)
    m[0, :3], m[1, :3], m[2, :3] = s, u, -f
    m[:3, 3] = -m[:3, :3] @ eye
    return m


def ortho(left, right, bottom, top, near, far):
    """glOrtho: depth near..far to -1..1."""
    m = np.eye(4)
    m[0, 0] = 2.0 / (right - left)
    m[1, 1] = 2.0 / (top - bottom)
    m[2, 2] = -2.0 / (far - near)
    m[0, 3] = -(right + left) / (right - left)
    m[1, 3] = -(top + bottom) / (top - bottom)
    m[2, 3] = -(far + near) / (far - near)
    return m


def shadowFocus(eye, target, fovYDegrees, aspect):
    """The area the shadow map covers (centre, radius): the camera's target and the half
    diagonal of the view there, with a margin (camera.rs shadow_focus). Spread over a whole
    stage, the map gets so coarse that a character shadows herself all over."""
    halfH = float(np.linalg.norm(np.asarray(eye, np.float64) - np.asarray(target, np.float64))) \
        * math.tan(math.radians(fovYDegrees) * 0.5)
    return np.asarray(target, np.float64), halfH * math.sqrt(1.0 + aspect * aspect) * 1.25


def boundsSphere(positions):
    """(centre, radius) of the bounding box of (n, 3) points (radius half its diagonal);
    ((0, 0, 0), 0) without finite points."""
    p = np.asarray(positions, np.float64).reshape(-1, 3)
    p = p[np.isfinite(p).all(axis=1)]
    if not len(p):
        return np.zeros(3), 0.0
    lo, hi = p.min(axis=0), p.max(axis=0)
    return (lo + hi) * 0.5, float(np.linalg.norm(hi - lo)) * 0.5


def posedCenter(bindCenter, palette):
    """Where a model went: its bind pose centre moved by each bone's skinning matrix (row
    vector, (bones, 4, 4)), averaged; the bind centre without bones."""
    c = np.asarray(bindCenter, np.float64)
    if palette is None or not len(palette):
        return c
    m = np.asarray(palette, np.float64)
    return (c @ m[:, :3, :3] + m[:, 3, :3]).mean(axis=0)


def encloses(bounds, center, radius):
    """A mesh (bounds: its centre and radius) around the whole shadowed area: it would shadow
    everything inside it from a light outside."""
    c, r = bounds
    return r > 0.75 * radius and float(np.linalg.norm(np.asarray(c) - np.asarray(center))) < r


def shadowLightDir(direction, up):
    """The direction shadows are cast from (towards the light): the light's, raised to at least
    45 degrees above the horizon of `up` (openoesis render.rs shadow_light_dir). Noesis' preview
    lights sit level with the model on its light axis, so their shadows would fall sideways onto
    walls and never reach the floor."""
    d, up = np.asarray(direction, np.float64), np.asarray(up, np.float64)
    height = float(d @ up)
    across = d - up * height
    side = float(np.linalg.norm(across))
    if side < 1e-6:
        # straight above stays; straight below comes from above
        return up.copy()
    if height >= side:
        return d
    v = across / side + up
    return v / np.linalg.norm(v)


class ShadowFit:
    """The shadow map's light view-projection (`viewProj`), one texel in world units
    (`texel`), the receivers' normal offset (`offset`) and the area fitted to the focus
    (`area`: (centre, radius), None when the map covers the whole scene, which leaves no
    mesh out)."""

    def __init__(self, viewProj, texel, offset, area):
        self.viewProj, self.texel, self.offset, self.area = viewProj, texel, offset, area


def fitShadow(models, focus=None, size=SHADOW_SIZE, up=(0.0, 1.0, 0.0)):
    """The shadow map for the drawn models, each (posed centre, bind radius, first light
    position); `focus` the camera's (centre, radius); `up` the scene's up axis. None without
    models."""
    if not models:
        return None
    centers = np.array([m[0] for m in models], np.float64)
    sceneCenter = centers.mean(axis=0)
    sceneR = max(max(float(np.linalg.norm(c - sceneCenter)) + float(r) for c, r, _ in models), 1e-3) * 1.05
    d = np.asarray(models[0][2], np.float64) - sceneCenter
    n = float(np.linalg.norm(d))
    direction = shadowLightDir(d / n if n > 0.0 and np.isfinite(n) else np.array([0.0, 0.0, 1.0]), up)
    up = np.array([0.0, 0.0, 1.0]) if abs(direction[1]) > 0.99 else np.array([0.0, 1.0, 0.0])
    area = None
    center, r = sceneCenter, sceneR
    if focus is not None:
        fc, fr = np.asarray(focus[0], np.float64), float(focus[1])
        if np.isfinite(fc).all() and math.isfinite(fr) and 0.0 < fr < sceneR:
            # only a map fitted to the focus leaves out meshes around it: over the whole
            # scene, a mesh that big may be the whole model
            area = (fc, fr)
            center, r = fc, fr
    depth = sceneR + float(np.linalg.norm(center - sceneCenter))
    view = lookAt(center + direction * depth * 2.0, center, up)
    proj = ortho(-r, r, -r, r, depth * 0.9, depth * 3.1)
    texel = 2.0 * r / size
    return ShadowFit(proj @ view, texel, texel * NORMAL_OFFSET_TEXELS, area)
