"""Shared helpers for the rpgeo tests (no tests here): small packed buffers and model readers.
Ported from openoesis' tests (as test_rpgeo_commit/buffers/state, test_model_construct, test_imm)."""
import struct

import numpy as np

import noesis
import rapi

F32 = np.float32


def f32(x):
    return float(F32(x))


def pack(fmt, *values):
    return struct.pack("<" + fmt, *values)


def floats(*values):
    return struct.pack("<%df" % len(values), *values)


def ushorts(*values):
    return struct.pack("<%dH" % len(values), *values)


def ints(*values):
    return struct.pack("<%di" % len(values), *values)


# a unit quad in the xy plane: 0 (0,0), 1 (1,0), 2 (0,1), 3 (1,1)
QUAD = floats(0, 0, 0, 1, 0, 0, 0, 1, 0, 1, 1, 0)


def bindQuad():
    rapi.rpgBindPositionBuffer(QUAD, noesis.RPGEODATA_FLOAT, 12)


def commit(indices, prim=noesis.RPGEO_TRIANGLE, plotMap=1):
    rapi.rpgCommitTriangles(ushorts(*indices), noesis.RPGEODATA_USHORT, len(indices), prim, plotMap)


def construct():
    return rapi.rpgConstructModel()


def mesh0():
    return construct().meshes[0]


def committed():
    """The active context's committed pieces as NoeMesh objects, before rpgConstructModel
    groups them (per-vertex conversion tests use these; points-only contexts lose normals and
    uvs at construction, as in the engine)."""
    from rapi import rpgbuild

    return [rpgbuild.meshFromPiece(p) for p in rapi.this.context.pieces]


def tris(mesh):
    i = mesh.indices
    return [tuple(i[k:k + 3]) for k in range(0, len(i), 3)]


def vecs(lst):
    return [tuple(v) for v in lst]


def positionsOfTris(mesh):
    """Each triangle as a tuple of its vertex positions (independent of vertex order)."""
    p = vecs(mesh.positions)
    return [tuple(p[v] for v in t) for t in tris(mesh)]
