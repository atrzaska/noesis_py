"""The wgpu renderer's data (lib/NoesisRenderer.py): preview.wgsl's uniform layouts, blends,
wireframe edges; and, when a GPU is there, a frame rendered offscreen."""
import math
from types import SimpleNamespace

import numpy as np
import pytest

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


def test_reversed_z_projection():
    from NoesisCamera import OrbitCamera
    cam = OrbitCamera(distance=10.0)
    cam.bounds = (np.zeros(3), 1.0)
    near, far = cam.clipPlanes()
    p = cam.projection(16 / 9)
    for z, depth in ((-near, 1.0), (-far, 0.0)):
        c = p @ (0.0, 0.0, z, 1.0)
        assert math.isclose(c[2] / c[3], depth, abs_tol=1e-9)


@pytest.fixture(scope="module")
def renderer():
    pytest.importorskip("wgpu")
    try:
        _, device = nr.requestDevice()
    except Exception as e:
        pytest.skip("no GPU: %s" % e)
    return nr.Renderer(device)


def test_offscreen_frame(renderer):
    """A unit quad, unlit red, fills the middle of a frame on a grey background."""
    from inc_noesis import NoeMesh
    from NoesisLoader import MeshBuffers, Pass

    m = NoeMesh([], [])
    m.positions = np.array([(-1, 1, 0), (1, 1, 0), (1, -1, 0), (-1, -1, 0)], np.float32)
    m.indices = np.array([0, 2, 1, 0, 3, 2], np.uint32)
    buf = MeshBuffers(m, 0)
    loader = SimpleNamespace(renderer=renderer, lights=sh.modelLights([buf.positions]), vertexColors=False,
                             flatNormals=True, materialTextures=lambda *a: {k: None for k in
                                                                            ("texture", "normal", "specular",
                                                                             "opacity", "occl", "env")})
    material = SimpleNamespace(name="red", flags=0, flags2=0, diffuseColor=(1.0, 0.0, 0.0, 1.0))
    buf.passes = [Pass(loader, buf, material, True)]
    buf.gpu = renderer.gpuMesh(buf)
    buf.skip = False
    model = SimpleNamespace(buffers=[buf], order=[0])
    view = np.eye(4)
    view[2, 3] = -3.0
    state = SimpleNamespace(lighting=True, textures=True, perPixel=True, exposure=1.0, off=0, viewMode=0,
                            background=(0.2, 0.2, 0.2), mirrored=False, faceCull=False, wireframe=False)
    from NoesisCamera import OrbitCamera
    cam = OrbitCamera(distance=3.0)
    renderer.renderScene((64, 32), view, cam.projection(2.0), state, [model])
    data, (w, h) = renderer.readPixels()
    img = np.frombuffer(data, np.uint8).reshape(h, w, 4)
    assert (w, h) == (64, 32)
    assert tuple(img[16, 32]) == (255, 0, 0, 255)
    assert tuple(img[1, 1]) == (51, 51, 51, 255)
    # the depth pick (openoesis' pick_point): the quad's centre at z = 0, background None
    p = renderer.pickCenter()
    # (the centre pixel's middle is half a pixel off the frame's centre)
    assert p is not None and abs(p[2]) < 1e-4 and np.abs(p[:2]).max() < 0.1
    assert renderer.pickPoint(0, 0) is None


def test_unproject_inverts_the_projection():
    from NoesisCamera import OrbitCamera
    cam = OrbitCamera(distance=5.0)
    cam.yaw, cam.pitch = 30.0, -20.0
    vp = cam.projection(1.5) @ cam.view()
    world = np.array([0.3, -0.2, 0.1, 1.0])
    clip = vp @ world
    ndc = clip[:3] / clip[3]
    w, h = 300.0, 200.0
    px, py = (ndc[0] + 1) / 2 * w - 0.5, (1 - ndc[1]) / 2 * h - 0.5
    assert np.allclose(nr.unproject(vp, px, py, w, h, ndc[2]), world[:3], atol=1e-6)
    assert nr.unproject(vp, px, py, w, h, 0.0) is None
