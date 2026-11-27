"""rpgeo: commits without index data (ported from openoesis' tests/test_rpgeo_commit.py)."""
import struct

import numpy as np
import pytest

import inc_noesis
import noesis
import rapi
from openoesis import model

F32 = np.float32


def floats(*values):
    return struct.pack("<%df" % len(values), *values)


def ushorts(*values):
    return struct.pack("<%dH" % len(values), *values)


# a unit quad in the xy plane: 0 (0,0), 1 (1,0), 2 (0,1), 3 (1,1)
QUAD = floats(0, 0, 0, 1, 0, 0, 0, 1, 0, 1, 1, 0)


def bindQuad():
    rapi.rpgBindPositionBuffer(QUAD, noesis.RPGEODATA_FLOAT, 12)


def commit(indices, prim=noesis.RPGEO_TRIANGLE, plotMap=1):
    rapi.rpgCommitTriangles(ushorts(*indices), noesis.RPGEODATA_USHORT, len(indices), prim, plotMap)


def meshes():
    return rapi.rpgConstructModel().meshes


def mesh0():
    return meshes()[0]


def vecs(lst):
    return [tuple(v) for v in lst]


def tris(mesh):
    i = mesh.indices
    return [tuple(i[k:k + 3]) for k in range(0, len(i), 3)]


def positionsOfTris(mesh):
    p = vecs(mesh.positions)
    return [tuple(p[v] for v in t) for t in tris(mesh)]


# --- commits without index data ---

def test_none_index_data_draws_vertices_in_order(rpg):
    rapi.rpgBindPositionBuffer(floats(0, 0, 0, 1, 1, 0, 2, 4, 0, 3, 9, 0), noesis.RPGEODATA_FLOAT, 12)
    rapi.rpgCommitTriangles(None, noesis.RPGEODATA_USHORT, 4, noesis.RPGEO_TRIANGLE_STRIP)
    m = mesh0()
    assert len(m.positions) == 4
    assert model.meshArrays(m)["triangles"].tolist() == [0, 1, 2, 2, 1, 3]


def test_none_index_data_ignores_the_index_type(rpg):
    bindQuad()
    rapi.rpgCommitTriangles(None, 99, 3, noesis.RPGEO_TRIANGLE)
    assert tris(mesh0()) == [(0, 1, 2)]
