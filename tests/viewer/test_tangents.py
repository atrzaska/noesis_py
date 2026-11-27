"""Tangents for normal maps (lib/NoesisTangents.py): the engine's generator, ported from
openoesis' host.generateTangents (its tests too), and a mesh's own tangents."""
import numpy as np

import NoesisTangents as nt
from inc_noesis import NoeMat43, NoeMesh, NoeVec3


def quad():
    pos = np.array([(-1, 1, 0), (1, 1, 0), (1, -1, 0), (-1, -1, 0)], np.float32)
    nrm = np.tile(np.float32((0, 0, 1)), (4, 1))
    uv = np.array([(0, 0), (1, 0), (1, 1), (0, 1)], np.float32)
    tris = np.array([0, 2, 1, 0, 3, 2], np.uint32)
    return pos, nrm, uv, tris


def test_generated_tangents_match_analytic_ones():
    # u runs along +x, v along -y: the tangent is +x and the bitangent
    # (cross(normal, tangent) * w) is dP/dv = -y, i.e. w = -1
    pos, nrm, uv, tris = quad()
    assert np.allclose(nt.generateTangents(pos, nrm, uv, tris), [(1, 0, 0, -1)] * 4)
    # uvs mirrored in u: the tangent flips; scaled and rotated uvs give the rotated tangent
    assert np.allclose(nt.generateTangents(pos, nrm, uv * (-1, 1), tris), [(-1, 0, 0, 1)] * 4)
    assert np.allclose(nt.generateTangents(pos, nrm, uv[:, ::-1] * 3, tris), [(0, -1, 0, 1)] * 4)
    # tilted normals: the tangent is made orthogonal to them and stays unit length
    tilted = np.tile(np.float32((0.6, 0, 0.8)), (4, 1))
    t = nt.generateTangents(pos, tilted, uv, tris)
    assert np.allclose(np.sum(t[:, :3] * tilted, axis=1), 0, atol=1e-6)
    assert np.allclose(t[:, :3], [(0.8, 0, -0.6)] * 4)
    # degenerate uvs: any unit perpendicular of the normal
    t = nt.generateTangents(pos, nrm, np.zeros((4, 2), np.float32), tris)
    assert np.allclose(t[:, :3], [(1, 0, 0)] * 4)
    assert t.dtype == np.float32 and t.flags["C_CONTIGUOUS"]


def test_mesh_tangents():
    mesh = NoeMesh([0, 1, 2], [NoeVec3((0, 0, 0))] * 3)
    assert nt.meshTangents(mesh, 3) is None
    # NoeMat43 rows: normal, tangent, bitangent; the sign from the bitangent's side
    up = NoeMat43((NoeVec3((0, 0, 1)), NoeVec3((1, 0, 0)), NoeVec3((0, -1, 0)), NoeVec3((0, 0, 0))))
    mesh.setTangents([up] * 3)
    assert np.allclose(nt.meshTangents(mesh, 3), [(1, 0, 0, -1)] * 3)
    assert nt.meshTangents(mesh, 4) is None
    mesh.tangents = np.tile(np.float32((0, 1, 0, 1)), (3, 1))
    assert np.allclose(nt.meshTangents(mesh, 3), [(0, 1, 0, 1)] * 3)
