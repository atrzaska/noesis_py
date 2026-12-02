"""-smoothnorm # (lib/openoesis/smoothnorm.py, ported from openoesis' tests/test_smoothnorm.py): the engine's vertex normal smoothing (noesis.dll
1800f9cb0/1800f9a00), checked against a direct port of its loops."""
import struct

import numpy as np
import pytest

import NoesisApplication as app
from openoesis import model, smoothnorm
import fmt_stl

f32 = np.float32


def _sub(a, b):
    return [f32(a[0] - b[0]), f32(a[1] - b[1]), f32(a[2] - b[2])]


def _len(v):
    return f32(np.sqrt(f32(f32(v[0] * v[0]) + f32(v[1] * v[1])) + f32(v[2] * v[2])))


def _norm(v):
    length = _len(v)
    if length == 0:
        return v
    inv = f32(f32(1.0) / length)
    return [f32(v[0] * inv), f32(v[1] * inv), f32(v[2] * inv)]


def _plane(a, b, c):
    e1, e2 = _sub(a, b), _sub(c, b)
    n = [f32(e1[2] * e2[1] - e1[1] * e2[2]), f32(e1[0] * e2[2] - e2[0] * e1[2]),
         f32(e2[0] * e1[1] - e1[0] * e2[1])]
    return _norm(n)


def reference(meshes, tol):
    """1800f9cb0 as written: every vertex against every triangle of every mesh whose bounds
    (expanded by 4) overlap, in mesh/triangle order, float32 throughout."""
    tol = f32(tol)
    pos = [[[f32(x) for x in v] for v in np.asarray(p, np.float32).reshape(-1, 3)] for p, _, _ in meshes]
    tris = [np.asarray(t).reshape(-1, 3).tolist() for _, t, _ in meshes]
    box = [smoothnorm.bounds(np.asarray(p, np.float32).reshape(-1, 3), m) for p, _, m in meshes]
    out = []
    for a, p in enumerate(pos):
        normals = []
        for v in p:
            acc = [f32(0), f32(0), f32(0)]
            for b, (q, t) in enumerate(zip(pos, tris)):
                if box[a] is not None and box[b] is not None and not smoothnorm.overlap(box[a], box[b]):
                    continue
                for i0, i1, i2 in t:
                    c0, c1, c2 = q[i0], q[i1], q[i2]
                    if _len(_sub(v, c0)) <= tol or _len(_sub(v, c1)) <= tol or _len(_sub(v, c2)) <= tol:
                        n = _norm(_plane(c0, c1, c2))
                        acc = [f32(acc[0] + n[0]), f32(acc[1] + n[1]), f32(acc[2] + n[2])]
            normals.append(_norm(acc))
        out.append(np.array(normals, np.float32).reshape(-1, 3))
    return out


def randomMesh(rng, nv, nt, offset=0.0):
    p = (rng.random((nv, 3)) * 2.0 + offset).astype(np.float32)
    # snap some coordinates so corners coincide and sit exactly on cell edges
    p[: nv // 3] = np.round(p[: nv // 3] * 4) / 4
    t = rng.integers(0, nv, (nt, 3)).astype(np.uint32)
    return p, t.ravel(), []


@pytest.mark.parametrize("tol", [0.0, 0.1, 0.25, 0.7, 3.0, float("inf")])
def test_matches_the_engine_loops(tol):
    rng = np.random.default_rng(7)
    meshes = [randomMesh(rng, 40, 50), randomMesh(rng, 30, 40, 0.5), randomMesh(rng, 20, 25, 1.5)]
    got = smoothnorm.smoothNormals(meshes, tol)
    want = reference(meshes, tol)
    for g, w in zip(got, want):
        assert g.dtype == np.float32
        assert np.array_equal(g.view(np.uint32), w.view(np.uint32))


def test_small_batches_match():
    rng = np.random.default_rng(3)
    meshes = [randomMesh(rng, 50, 60)]
    want = smoothnorm.smoothNormals(meshes, 0.3)
    saved = smoothnorm.BATCH
    smoothnorm.BATCH = 7
    try:
        got = smoothnorm.smoothNormals(meshes, 0.3)
    finally:
        smoothnorm.BATCH = saved
    assert np.array_equal(got[0], want[0])


def test_meshes_with_apart_bounds_do_not_mix():
    """Bounds are moved out by 4: with a large tolerance, a mesh more than 8 units away is
    left out, one closer is not."""
    tri = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], np.float32)
    flipped = np.array([[0, 0, 0], [0, 1, 0], [1, 0, 0]], np.float32)
    idx = np.array([0, 1, 2], np.uint32)
    far = smoothnorm.smoothNormals([(tri, idx, []), (flipped + [9.5, 0, 0], idx, [])], 100.0)
    assert np.allclose(far[0], [0, 0, 1]) and np.allclose(far[1], [0, 0, -1])
    near = smoothnorm.smoothNormals([(tri, idx, []), (flipped + [7.5, 0, 0], idx, [])], 100.0)
    assert np.allclose(near[0], 0) and np.allclose(near[1], 0)
    # morph frame positions count in the bounds
    moved = smoothnorm.smoothNormals([(tri, idx, [tri + [5, 0, 0]]), (flipped + [9.5, 0, 0], idx, [])], 100.0)
    assert np.allclose(moved[0], 0)


def test_negative_or_nan_tolerance_zeroes_the_normals():
    tri = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], np.float32)
    for tol in (-1.0, float("nan")):
        out = smoothnorm.smoothNormals([(tri, np.array([0, 1, 2]), [])], tol)
        assert np.array_equal(out[0], np.zeros((3, 3), np.float32))


def test_atof():
    assert smoothnorm.atof("0.5") == 0.5
    assert smoothnorm.atof(" 2e-1x") == 0.2
    assert smoothnorm.atof(".25") == 0.25
    assert smoothnorm.atof("abc") == 0.0
    assert smoothnorm.atof("") == 0.0


def cubeSTL():
    """A unit cube, two triangles per face, as binary STL."""
    c = [(x, y, z) for x in (0, 1) for y in (0, 1) for z in (0, 1)]
    faces = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    tris = []
    for a, b, cc, d in faces:
        tris += [(c[a], c[b], c[cc]), (c[a], c[cc], c[d])]
    out = b"cube".ljust(80, b"\0") + struct.pack("<i", len(tris))
    for t in tris:
        out += struct.pack("<3f", 0, 0, 0) + b"".join(struct.pack("<3f", *v) for v in t) + b"\0\0"
    return out


def test_option_on_load(clean_state, tmp_path):
    fmt_stl.registerNoesisTypes()
    path = tmp_path / "cube.stl"
    path.write_bytes(cubeSTL())
    files, tokens = app.splitArgs([str(path), "-smoothnorm", "0.1"])
    assert files == [str(path)] and tokens == ["-smoothnorm", "0.1"]
    options, errors = app.parseOptions(tokens)
    assert not errors and options == {"-smoothnorm": "0.1"}

    loader = app.NoesisApplication()
    loader.loadFile(str(path))
    flat = model.meshArrays(loader.models[0].meshes[0])
    # STL normals are flat: axis-aligned on a cube
    assert np.all(np.sum(np.abs(flat["normals"]) == 1, axis=1) == 1)

    clean_state.invokedOptions.update(options)
    loader = app.NoesisApplication()
    loader.loadFile(str(path))
    models = loader.models
    a = model.meshArrays(models[0].meshes[0])
    want = reference([(a["positions"], a["triangles"], [])], 0.1)[0]
    assert np.array_equal(a["normals"], want)
    # every corner of the cube: the three face directions, not equally weighted (a corner is in
    # one or two triangles of each face)
    assert np.all(np.sum(np.abs(a["normals"]) > 0.1, axis=1) == 3)
    # the lazy NoeVec3 lists see the new normals too
    assert np.allclose([tuple(n) for n in models[0].meshes[0].normals], want)


def test_plugin_built_lists(clean_state):
    """A mesh whose plugin set the vertex lists itself gets NoeVec3 normals."""
    import inc_noesis as N

    mesh = N.NoeMesh([0, 1, 2], [N.NoeVec3((0, 0, 0)), N.NoeVec3((1, 0, 0)), N.NoeVec3((0, 1, 0))])
    mdl = N.NoeModel([mesh])
    clean_state.invokedOptions["-smoothnorm"] = "0.5"
    smoothnorm.apply([mdl])
    assert [tuple(n) for n in mesh.normals] == [(0.0, 0.0, 1.0)] * 3


def test_conversion_smooths_in_the_export_pass(clean_state, tmp_path):
    """A conversion load stays flat; the export pass (openoesis.exportpass, Noesis' model pass)
    smooths, with the same normals as the preview."""
    from openoesis import exportpass

    fmt_stl.registerNoesisTypes()
    path = tmp_path / "cube.stl"
    path.write_bytes(cubeSTL())
    clean_state.invokedOptions["-smoothnorm"] = "0.1"
    loader = app.NoesisApplication()
    loader.loadFile(str(path), preview=False)
    flat = model.meshArrays(loader.models[0].meshes[0])["normals"]
    assert np.all(np.sum(np.abs(flat) == 1, axis=1) == 1)
    models = exportpass.run(loader.models, lambda text: None)
    a = model.meshArrays(models[0].meshes[0])
    assert np.array_equal(a["normals"], reference([(a["positions"], a["triangles"], [])], 0.1)[0])
