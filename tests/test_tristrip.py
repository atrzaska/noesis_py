"""rapi.createTriStrip (rapi/tristrip.py), ported from openoesis' tests/test_model_helpers.py."""
import random
import struct

import numpy as np
import pytest

import inc_noesis
import noesis
import rapi
from test_rpgeo_helpers import tris


def canonical(triangles):
    """Triangles as rotation-independent oriented triples."""
    out = []
    for t in triangles:
        k = t.index(min(t))
        out.append(tuple(t[k:] + t[:k]))
    return sorted(out)


def strip_triangles(strip, ender=None):
    """Triangles of a strip as the engine draws them (rpgCommitTriangles, no plot map)."""
    rapi.rpgCreateContext()
    if ender is not None:
        rapi.rpgSetStripEnder(ender)
    n = max(i for i in strip if i != ender) + 1
    pos = np.zeros((n, 3), np.float32)
    pos[:, 0] = np.arange(n)
    rapi.rpgBindPositionBuffer(pos.tobytes(), noesis.RPGEODATA_FLOAT, 12)
    rapi.rpgCommitTriangles(struct.pack("<%dH" % len(strip), *strip), noesis.RPGEODATA_USHORT, len(strip),
                            noesis.RPGEO_TRIANGLE_STRIP, 1)
    m = rapi.rpgConstructModel().meshes[0]
    xs = [int(p[0]) for p in m.positions]
    return [tuple(xs[v] for v in t) for t in tris(m)]


# --- createTriStrip ---

def test_tri_strip_simple():
    assert rapi.createTriStrip([0, 1, 2]) == (0, 1, 2)
    assert rapi.createTriStrip([0, 1, 2, 2, 1, 3]) == (0, 1, 2, 3)
    assert rapi.createTriStrip((0, 1, 2, 2, 1, 3)) == (0, 1, 2, 3)


def test_tri_strip_joins_strips():
    tri = [0, 1, 2, 2, 1, 3, 4, 5, 6]
    # degenerate joins by default
    strip = rapi.createTriStrip(tri)
    assert type(strip) is tuple
    assert canonical(strip_triangles(list(strip))) == canonical([(0, 1, 2), (2, 1, 3), (4, 5, 6)])
    # or the given ender
    strip = rapi.createTriStrip(tri, 0xFFFF)
    assert strip.count(0xFFFF) == 2
    assert canonical(strip_triangles(list(strip), 0xFFFF)) == canonical([(0, 1, 2), (2, 1, 3), (4, 5, 6)])


def test_tri_strip_round_trip():
    # a 6x6 grid of quads, triangles in random order
    rnd = random.Random(1)
    quads = []
    for y in range(6):
        for x in range(6):
            a, b, c, d = y * 7 + x, y * 7 + x + 1, (y + 1) * 7 + x, (y + 1) * 7 + x + 1
            quads += [(a, b, c), (c, b, d)]
    rnd.shuffle(quads)
    tri = [i for t in quads for i in t]
    strip = rapi.createTriStrip(tri)
    assert canonical(strip_triangles(list(strip))) == canonical(quads)
    assert len(strip) < len(tri)


def test_tri_strip_errors():
    with pytest.raises(RuntimeError, match="^Indices must be in list form.$"):
        rapi.createTriStrip(b"\0\1\2")
    with pytest.raises(RuntimeError, match="^Provided index out of range.$"):
        rapi.createTriStrip([0, 1, 0x10000])
    with pytest.raises(RuntimeError, match="^Provided index out of range.$"):
        rapi.createTriStrip([0, 1, "x"])


def grid(w, h):
    t = []
    for y in range(h):
        for x in range(w):
            i = y * (w + 1) + x
            t += [i, i + w + 1, i + 1, i + 1, i + w + 1, i + w + 2]
    return t


def test_tri_strip_grid_keeps_every_triangle_and_its_winding():
    tri = grid(7, 5)
    want = canonical([tuple(tri[k:k + 3]) for k in range(0, len(tri), 3)])
    assert canonical(strip_triangles(list(rapi.createTriStrip(tri)))) == want
    ended = rapi.createTriStrip(tri, 0xFFFF)
    assert ended[-1] == 0xFFFF
    assert canonical(strip_triangles(list(ended), 0xFFFF)) == want


def test_tri_strip_separate_triangles_and_degenerates():
    strip = rapi.createTriStrip([0, 1, 2, 4, 5, 6, 7, 7, 8])
    assert canonical(strip_triangles(list(strip))) == canonical([(0, 1, 2), (4, 5, 6)])
    for tri in ([1, 1, 2], []):
        with pytest.raises(RuntimeError, match="^Error generating strip list.$"):
            rapi.createTriStrip(tri)
