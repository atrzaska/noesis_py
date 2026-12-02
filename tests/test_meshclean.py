"""-edgewelder and -killdupfaces (openoesis.meshclean) against direct ports of the engine loops
(noesis.dll 1801092c0, 1800f8fa0, 1800fb2f0)."""
import numpy as np
import pytest

import NoesisApplication as app
from openoesis import exportpass, meshclean, meshdata, model, smoothnorm

F = np.float32


# 1801092c0's loop on one mesh, literally
def refWeld(pos, tol):
    p = [list(map(F, v)) for v in pos]
    count = 0
    for i in range(len(p)):
        for j in range(len(p)):
            if i == j:
                continue
            d = [F(p[j][k] - p[i][k]) for k in range(3)]
            length = F(np.sqrt(F(F(F(d[0] * d[0]) + F(d[1] * d[1])) + F(d[2] * d[2]))))
            if length < tol:
                count += 1
                p[j] = list(p[i])
    return np.array(p, np.float32), count


@pytest.mark.parametrize("seed", range(6))
def test_weld_matches_the_engine(seed):
    rng = np.random.default_rng(seed)
    tol = F(0.1)
    # clusters, chains of points 0.06 apart (near neighbours that are not all near each
    # other), exact duplicates and lone points
    pts = [rng.random((30, 3)) * 10]
    for _ in range(8):
        c = rng.random(3) * 10
        pts.append(c + rng.normal(0, 0.03, (4, 3)))
    for _ in range(4):
        c, d = rng.random(3) * 10, rng.normal(0, 1, 3)
        d /= np.linalg.norm(d)
        pts.append(c + np.arange(6)[:, None] * 0.06 * d)
    pos = np.concatenate(pts).astype(np.float32)
    pos = np.concatenate([pos, pos[rng.integers(0, len(pos), 10)]])
    pos = pos[rng.permutation(len(pos))]
    want, wantCount = refWeld(pos, tol)
    got, count = meshclean.weldPositions(pos, tol)
    assert count == wantCount
    assert got.tobytes() == want.tobytes()


def test_weld_zero_tolerance():
    pos = np.zeros((3, 3), np.float32)
    got, count = meshclean.weldPositions(pos, 0.0)
    assert count == 0 and np.array_equal(got, pos)
    assert meshclean.weldPositions(pos, 1.0)[1] == 6


def refNormals(pos, tris):
    """1800f8fa0 literally."""
    acc = np.zeros((len(pos), 3), np.float32)
    for t in tris:
        n = smoothnorm.faceNormals(pos[t[0]][None], pos[t[1]][None], pos[t[2]][None])[0]
        for v in t:
            acc[v] = (acc[v] + n).astype(np.float32)
    return smoothnorm.normalize(acc)


def test_vertex_normals():
    rng = np.random.default_rng(0)
    pos = rng.random((30, 3)).astype(np.float32)
    tris = rng.integers(0, 25, (60, 3))
    assert meshclean.vertexNormals(pos, tris).tobytes() == refNormals(pos, tris).tobytes()


# 1800fb2f0 on one mesh, literally
def refKill(tris):
    tris = [list(t) for t in tris]
    removed, i = 0, 0
    while i < len(tris):
        a, b, c = tris[i]
        if a == b or a == c or b == c:
            del tris[i]
            removed += 1
            continue
        j = i + 1
        while j < len(tris):
            if all(v in tris[j] for v in tris[i]):
                del tris[j]
                removed += 1
                continue
            j += 1
        i += 1
    return tris, removed


def test_killdupfaces_matches_the_engine():
    rng = np.random.default_rng(4)
    tris = rng.integers(0, 6, (300, 3))
    want, n = refKill(tris.tolist())
    got, m = meshclean.killDupFaces(tris)
    assert m == n and got.tolist() == want


def test_options_on_export(clean_state):
    import inc_noesis as N

    _, tokens = app.splitArgs(["x.obj", "-edgewelder", "0.01", "-killdupfaces"])
    options, errors = app.parseOptions(tokens)
    assert not errors and options == {"-edgewelder": "0.01", "-killdupfaces": None}
    md = meshdata.MeshData()
    md.pos = np.array([(0, 0, 0), (1, 0, 0), (0, 1, 0), (1.005, 0, 0), (0, 1, 0)], np.float32)
    md.tris = np.array([[0, 1, 2], [2, 1, 0], [0, 3, 4], [1, 1, 2]])
    md.nrm = np.zeros((5, 3), np.float32)
    mesh = meshdata.toMesh(md)
    clean_state.invokedOptions.update(options)
    logs = []
    exportpass.run([N.NoeModel([mesh])], logs.append)
    assert logs == ["Welding edges.\n", "Welded 4 edges.\n", "Removed 2 overlapping triangle(s).\n"]
    a = model.meshArrays(mesh)
    assert a["positions"][3].tolist() == [1, 0, 0]
    assert a["triangles"].tolist() == [0, 1, 2, 0, 3, 4]
    assert np.allclose(a["normals"][0], (0, 0, 1))
    # the lazy lists see the change
    assert tuple(mesh.positions[3]) == (1.0, 0.0, 0.0)
