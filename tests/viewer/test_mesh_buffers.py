"""The loader's per-mesh arrays (lib/NoesisLoader.py MeshBuffers): tangents for normal maps,
skinned with the positions and normals."""
import numpy as np

from NoesisLoader import MeshBuffers
from inc_noesis import NoeMesh


def quadMesh(skinned=False):
    m = NoeMesh([], [])
    m.positions = np.array([(-1, 1, 0), (1, 1, 0), (1, -1, 0), (-1, -1, 0)], np.float32)
    m.normals = np.tile(np.float32((0, 0, 1)), (4, 1))
    m.uvs = np.array([(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)], np.float32)
    m.indices = np.array([0, 2, 1, 0, 3, 2], np.uint32)
    if skinned:
        m.boneIndexBuffer = np.zeros((4, 1), np.int32)
        m.weights = np.ones((4, 1), np.float32)
    return m


def test_tangents_generated_on_demand():
    buf = MeshBuffers(quadMesh(), 0)
    assert buf.tangents is None and buf.drawTangents is None
    t = buf.ensureTangents()
    assert np.allclose(t, [(1, 0, 0, -1)] * 4) and buf.drawTangents is t
    assert buf.bounds[1] > 0


def test_tangents_skinned():
    buf = MeshBuffers(quadMesh(skinned=True), 1)
    assert buf.skinned
    buf.ensureTangents()
    # one bone turning 90 degrees about z (row vectors: x -> y)
    m = np.eye(4, dtype=np.float32)
    m[:3, :3] = [(0, 1, 0), (-1, 0, 0), (0, 0, 1)]
    buf.skin(m[None])
    assert np.allclose(buf.drawTangents, [(0, 1, 0, -1)] * 4)
    assert np.allclose(buf.drawPositions[1], (-1, 1, 0))
    buf.bindPose()
    assert np.allclose(buf.drawTangents, [(1, 0, 0, -1)] * 4)
