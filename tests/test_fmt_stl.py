"""The bundled STL format (lib/plugins/fmt_stl.py, openoesis' port of noesis_misc.dll's), ported
from openoesis' tests/test_fmt_stl.py."""
import os
import struct
import subprocess
import sys

import numpy as np
import pytest

import inc_noesis
import noesis
import rapi
from openoesis import model
import fmt_stl

LIB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib")

ASCII = b"""solid cube_part
  facet normal 0 0 1
    outer loop
      vertex 0 0 0
      vertex 1 0 0
      vertex 0 1 0
    endloop
  endfacet
  facet normal 9 9 9 ; the file's normals are ignored
    outer loop
      vertex 1.5e0 -2 +0.25
      vertex .5 3 -1E-1
      vertex 7 8 9
    endloop
  endfacet
endsolid cube_part
"""

TRIS = [((0, 0, 0), (1, 0, 0), (0, 1, 0)), ((1.5, -2, 0.25), (0.5, 3, -0.1), (7, 8, 9))]


def binarySTL(tris, header=b"made by a test", normal=(0, 0, 0)):
    out = header.ljust(80, b"\0") + struct.pack("<i", len(tris))
    for tri in tris:
        out += struct.pack("<3f", *normal) + b"".join(struct.pack("<3f", *v) for v in tri) + b"\x07\x00"
    return out


@pytest.fixture
def handler(clean_state):
    fmt_stl.registerNoesisTypes()
    return clean_state.plugins[-1]


def load(data):
    models = []
    assert fmt_stl.stlLoadModel(data, models) == 1
    assert len(models) == 1
    return models[0]


def arrays(mdl):
    assert len(mdl.meshes) == 1
    return model.meshArrays(mdl.meshes[0])


def test_registration(handler):
    assert handler.name == "Standard Tessellation Language Model"
    assert handler.extensions == [".stl"]
    assert handler.typeCheck and handler.loadModel and handler.writeModel


def test_type_check():
    assert fmt_stl.stlCheckType(b"solid ")
    assert not fmt_stl.stlCheckType(b"solid")  # needs more than 5 bytes
    assert not fmt_stl.stlCheckType(b"SOLID x")  # case-sensitive
    data = binarySTL(TRIS)
    assert fmt_stl.stlCheckType(data)
    assert not fmt_stl.stlCheckType(data[:-1])  # 84 + 50 * count must fit
    assert not fmt_stl.stlCheckType(binarySTL([]) + b"\0" * 50)  # no triangles
    assert not fmt_stl.stlCheckType(data[:80] + struct.pack("<i", 0x1000000) + data[84:])
    # the size is computed in 32-bit ints: 0x7fffffff triangles wrap around to 34 bytes
    assert fmt_stl.stlCheckType(data[:80] + struct.pack("<i", 0x7FFFFFFF) + data[84:])


def test_ascii():
    a = arrays(load(ASCII))
    mdl = load(ASCII)
    assert mdl.meshes[0].name == "cube_part"
    assert mdl.meshes[0].matName == "stlmaterial"
    np.testing.assert_allclose(a["positions"], np.array(TRIS, np.float32).reshape(-1, 3))
    assert a["triangles"].tolist() == [0, 1, 2, 3, 4, 5]
    # flat normals, one per triangle corner
    np.testing.assert_allclose(a["normals"][:3], [[0, 0, 1]] * 3, atol=1e-6)
    n = np.cross(np.subtract(TRIS[1][2], TRIS[1][1]), np.subtract(TRIS[1][0], TRIS[1][1]))
    np.testing.assert_allclose(a["normals"][3], n / np.linalg.norm(n), atol=1e-6)


def test_ascii_tokens(capsys):
    # an unnamed solid (its next token is on another line) keeps the default mesh name;
    # unknown tokens are reported and skipped
    data = b"solid\nfacet normal 0 0 0 outer loop vertex 0 0 0 vertex 1 0 0 vertex 0 1 0 endloop endfacet bogus\nendsolid"
    mdl = load(data)
    assert mdl.meshes[0].name != "stlmesh"
    assert "WARNING: Unknown token 'bogus'!" in capsys.readouterr().out
    assert len(model.meshArrays(mdl.meshes[0])["positions"]) == 3
    # the last named solid names the mesh; "solid" at the very end names it "solid"
    two = ASCII + ASCII.replace(b"cube_part", b"second")
    assert load(two).meshes[0].name == "second"
    assert len(arrays(load(two))["positions"]) == 12
    assert load(ASCII + b"solid").meshes[0].name == "solid"


def test_tokenizer():
    toks = list(fmt_stl.tokens(b'a "b c" d"e ;comment\n  f { g } h } ignored'))
    assert toks == [("a", 0), ("b c", 0), ("d", 0), ("e", 0), ("f", 1), ("g", 1), ("h", 1)]
    assert fmt_stl.atof("1.5e3x") == 1500.0 and fmt_stl.atof("x") == 0.0 and fmt_stl.atof("-.5") == -0.5


def test_binary():
    mdl = load(binarySTL(TRIS, normal=(5, 5, 5)))
    assert mdl.meshes[0].name == "stlmesh"
    assert mdl.meshes[0].matName == "stlmaterial"
    a = arrays(mdl)
    np.testing.assert_array_equal(a["positions"], np.array(TRIS, np.float32).reshape(-1, 3))
    np.testing.assert_allclose(a["normals"][:3], [[0, 0, 1]] * 3, atol=1e-6)


def test_commit_matches_immediate_mode():
    """The loader commits whole triangles as a buffer; Noesis feeds them with rpgVertex3f."""
    pos = np.random.default_rng(1).random((30, 3), dtype=np.float32)

    def build(feed):
        rapi.rpgCreateContext()
        rapi.rpgSetName("stlmesh")
        rapi.rpgSetMaterial("stlmaterial")
        feed()
        rapi.rpgFlatNormals()
        mdl = rapi.rpgConstructModel()
        a = arrays(mdl)
        return mdl.meshes[0].name, [a[k].tolist() for k in ("positions", "normals", "triangles")]

    def imm():
        rapi.immBegin(noesis.RPGEO_TRIANGLE)
        for p in pos.tolist():
            rapi.immVertex3(p)
        rapi.immEnd()

    assert build(lambda: fmt_stl._addTriangles(pos)) == build(imm)


def test_write(tmp_path, capsys):
    mdl = load(binarySTL(TRIS))
    bs = inc_noesis.NoeBitStream()
    assert fmt_stl.stlWriteModel(mdl, bs) == 1
    assert "Exporting 2 triangles." in capsys.readouterr().out
    out = bytes(bs.getBuffer())
    assert out[:80] == b"STL File created by Noesis".ljust(80, b"\0")
    assert struct.unpack_from("<i", out, 80)[0] == 2
    assert len(out) == 84 + 2 * 50
    for i, tri in enumerate(TRIS):
        rec = struct.unpack_from("<12fH", out, 84 + 50 * i)
        np.testing.assert_array_equal(rec[3:12], np.array(tri, np.float32).ravel())
        assert rec[12] == 0
    assert struct.unpack_from("<3f", out, 84) == (0.0, 0.0, 1.0)
    # PlaneFromPoints(v0, v1, v2): (v2 - v1) x (v0 - v1), normalized
    n = np.cross(np.subtract(TRIS[1][2], TRIS[1][1]), np.subtract(TRIS[1][0], TRIS[1][1]))
    np.testing.assert_allclose(struct.unpack_from("<3f", out, 134), n / np.linalg.norm(n), atol=1e-6)
    # round trip
    np.testing.assert_array_equal(arrays(load(out))["positions"], arrays(mdl)["positions"])


def test_write_nothing(capsys):
    mdl = inc_noesis.NoeModel([])
    assert fmt_stl.stlWriteModel(mdl, inc_noesis.NoeBitStream()) == 0
    assert "ERROR: No triangles to export!" in capsys.readouterr().out


def test_write_matches_plane_from_points():
    """The vectorized normals equal noesis.planeFromPoints + normalize for every triangle."""
    rng = np.random.default_rng(7)
    corners = (rng.random((50, 3, 3), dtype=np.float32) - 0.5) * 100
    got = fmt_stl._faceNormals(corners[:, 0], corners[:, 1], corners[:, 2])
    for c, n in zip(corners, got):
        p = noesis.planeFromPoints(*(inc_noesis.NoeVec3(v.tolist()) for v in c))
        np.testing.assert_allclose(n, np.array(p.vec4[:3]) / np.linalg.norm(p.vec4[:3]), rtol=0, atol=2e-7)


def run(*args):
    environ = dict(os.environ, SDL_VIDEODRIVER="dummy", SDL_AUDIODRIVER="dummy",
                   PYTHONPATH=os.pathsep.join(p for p in sys.path if p))
    return subprocess.run([sys.executable, os.path.join(LIB, "NoesisApplication.py")] + [str(a) for a in args],
                          capture_output=True, text=True, env=environ, timeout=120, stdin=subprocess.DEVNULL)


def test_app_load_and_cli(tmp_path):
    path = tmp_path / "a.stl"
    path.write_bytes(ASCII)
    out = tmp_path / "b.stl"
    r = run(path, "-o", out)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "with 'Standard Tessellation Language Model'" in r.stdout
    data = out.read_bytes()
    assert data.startswith(b"STL File created by Noesis") and len(data) == 84 + 2 * 50


def test_preview_shows_z_up_upright(clean_state):
    load(binarySTL(TRIS))
    assert rapi.getPreviewOption("setAngOfs") == "0 270 0"
    assert rapi.getPreviewOption("lightAxis") == "2"
