"""The wgpu renderer's data (lib/NoesisRenderer.py): preview.wgsl's uniform layouts, blends,
wireframe edges."""
import math
from types import SimpleNamespace

import numpy as np

import NoesisRenderer as nr
import NoesisShading as sh
from NoesisShadows import ShadowFit, SHADOW_SIZE


def shadingOf(material=None, **avail):
    lights = sh.modelLights([np.array([(-1.0, -1.0, -1.0), (1.0, 1.0, 1.0)])])
    return sh.meshShading(material, True, False, lights, (False, False), sh.Available(**avail))


def test_mesh_uniform_layout():
    s = shadingOf(SimpleNamespace(flags=sh.NMATFLAG_PBR_METAL, flags2=0, diffuseColor=(0.5, 0.25, 1.0, 0.75)),
                  diffuse=True, normal=True)
    s.mask |= 0x2000000000  # a high bit
    data = nr.meshUniform(s, alphaTest=0.5, bits=2)
    assert len(data) == 480
    f = np.frombuffer(data, np.float32)
    u = np.frombuffer(data, np.uint32)
    assert tuple(f[0:4]) == (0.5, 0.25, 1.0, 0.75)
    assert u[8] == s.mask & 0xffffffff and u[9] == 0x20 and u[10] == sh.PATH_PBR
    # bits, the vertex colours bit (3) and the path without per-pixel lighting (16-17)
    assert u[11] == 2 | (s.fallback << 16)
    assert f[12] == 0.5 and math.isclose(f[13], s.fixed[0], rel_tol=1e-6)
    # lposa, uv_xform (identity), the swizzle matrix
    assert np.allclose(f[40:44], s.lposa)
    assert tuple(f[92:96]) == (1.0, 1.0, 0.0, 0.0)
    assert tuple(f[96:112]) == sh.IDENTITY_SWIZZLE
    assert f[19] == np.float32(sh.FLT_MAX)  # l1clrdif.a: no attenuation


def test_globals_layout():
    state = SimpleNamespace(lighting=True, textures=False, perPixel=True, exposure=1.5, off=6, viewMode=3)
    view = np.eye(4)
    view[:3, 3] = (0.0, 0.0, -5.0)  # the camera at z = 5
    proj = np.diag([2.0, 3.0, 1.0, 1.0])
    f = np.frombuffer(nr.globalsData(view, proj, state), np.float32)
    u = np.frombuffer(nr.globalsData(view, proj, state), np.uint32)
    assert len(f) == 64
    # column-major view-projection: the translation in the last column
    assert tuple(f[12:16]) == (0.0, 0.0, -5.0, 1.0) and f[0] == 2.0 and f[5] == 3.0
    assert tuple(f[16:20]) == (0.0, 0.0, 5.0, 1.0)
    assert tuple(f[20:24]) == (1.0, 0.0, 1.0, 1.5)
    assert tuple(f[36:39]) == (0.0, 0.0, -1.0)  # looking down -z
    assert tuple(u[40:42]) == (6, 3)
    assert f[60] == 0.0  # no shadows


def test_globals_shadow_depth_to_wgpu():
    state = SimpleNamespace(lighting=True, textures=True, perPixel=True, exposure=1.0, off=0, viewMode=0)
    from NoesisShadows import ortho
    fit = ShadowFit(ortho(-1, 1, -1, 1, 1.0, 3.0), 0.01, 0.015, None)
    f = np.frombuffer(nr.globalsData(np.eye(4), np.eye(4), state, fit), np.float32)
    m = f[44:60].reshape(4, 4).T  # back to rows
    # GL's -1..1 clip depth becomes 0..1: the near plane (z = -1) at 0, the far one at 1
    for z, depth in ((-1.0, 0.0), (-3.0, 1.0)):
        p = m @ (0.0, 0.0, z, 1.0)
        assert math.isclose(p[2] / p[3], depth, abs_tol=1e-6)
    assert tuple(f[60:64]) == (1.0, np.float32(0.015), np.float32(1.0 / SHADOW_SIZE), 0.0)


def test_blend_states():
    assert nr.blendState(sh.OPAQUE) is None
    assert nr.blendState(sh.DEFAULT)["color"]["dst_factor"] == "one-minus-src-alpha"
    b = nr.blendState((0x1, 0x1, False))  # GL_ONE, GL_ONE: additive
    assert b["color"] == {"operation": "add", "src_factor": "one", "dst_factor": "one"}
    assert nr.blendState((0x0, 0x300, False))["color"]["src_factor"] == "zero"
    # the max equation ignores the factors
    assert nr.blendState((0x302, 0x303, True))["color"] == {"operation": "max", "src_factor": "one", "dst_factor": "one"}


def test_wire_edges_are_unique():
    e = nr.edges(np.array([[0, 1, 2], [2, 1, 3]], np.uint32)).reshape(-1, 2)
    assert sorted(map(tuple, e)) == [(0, 1), (0, 2), (1, 2), (1, 3), (2, 3)]
    assert nr.edges(np.zeros((0, 3), np.uint32)).size == 0


def test_uv_pairs():
    uv = nr.uvPairs(np.ones((2, 2), np.float32), None, 2)
    assert uv.tolist() == [[1, 1, 0, 0], [1, 1, 0, 0]]
    assert nr.envMips(256) == 9 and nr.envMips(1) == 1
