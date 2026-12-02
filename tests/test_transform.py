"""-scale, -rotate, -posoffset (lib/openoesis/exportpass/transform.py, as openoesis'
tests/test_transform.py): the engine's mesh, skeleton and animation transforms (noesis.dll
18010aa80, 18010b000, 18010b140, 180108a80, 1800662f0), checked against direct ports of its
loops. openoesis' GUI host round trip has no noesis_py counterpart; its glTF end-to-end test
converts to STL here."""
import os
import struct

import numpy as np
import pytest

import inc_noesis as N
import noesis
import NoesisApplication as app
from openoesis import exportpass, model
from openoesis.exportpass import _engine as E
from openoesis.exportpass import transform

f32 = np.float32


def run(models, opts, clean_state):
    clean_state.invokedOptions.clear()
    clean_state.invokedOptions.update(opts)
    log = []
    return exportpass.run(models, log.append), "".join(log)


# --- the command line ---

def test_options_with_three_numbers(clean_state):
    files, tokens = app.splitArgs(["a.stl", "-rotate", "90", "-0", "0", "-posoffset", "1", "2", "3", "b.stl"])
    assert files == ["a.stl", "b.stl"]
    assert tokens == ["-rotate", "90", "-0", "0", "-posoffset", "1", "2", "3"]
    options, errors = app.parseOptions(tokens + ["-scale", "2"])
    assert not errors
    assert options == {"-rotate": ("90", "-0", "0"), "-posoffset": ("1", "2", "3"), "-scale": "2"}
    _, errors = app.parseOptions(["-rotate", "1", "2"])
    assert errors == ["option -rotate needs 3 arguments"]
    _, errors = app.parseOptions(["-scale"])
    assert errors == ["option -scale needs an argument"]


# --- the engine's math ---

def _mat(rng):
    return (rng.random(12) * 4 - 2).astype(np.float32)


def test_matrix_math_matches_the_native_ports():
    """matmul/inverse are Math_MatrixMultiply/Math_MatrixInverse bit for bit (openoesis-core
    ports them; NoeMat43 a * b is Math_MatrixMultiply(b, a))."""
    rng = np.random.default_rng(1)
    for _ in range(50):
        a, b = _mat(rng), _mat(rng)
        want = E.matFromNoe(noesis.mat43Mul(E.matToNoe(b), E.matToNoe(a)))
        assert np.array_equal(E.matmul(a, b).view(np.uint32), want.view(np.uint32))
        want = E.matFromNoe(noesis.mat43Inverse(E.matToNoe(a)))
        assert np.array_equal(E.inverse(a).view(np.uint32), want.view(np.uint32))
        v = (rng.random(3) * 10 - 5).astype(np.float32)
        p = E.xform(a, v[None])[0]
        want = noesis.mat43TransformPoint(E.matToNoe(a), N.NoeVec3(tuple(float(x) for x in v)))
        assert np.array_equal(p, np.array(tuple(want), np.float32))
        n = E.xformNormal(a, v[None])[0]
        want = noesis.mat43TransformNormal(E.matToNoe(a), N.NoeVec3(tuple(float(x) for x in v)))
        assert np.array_equal(n, np.array(tuple(want), np.float32))
    # unit rows are not rescaled, the translation is 0 - ... (never -0)
    ident = np.array([1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0], np.float32)
    assert not np.signbit(E.inverse(ident)[9:]).any()


def test_rotate_matrix_is_math_anglestomat():
    m = E.anglesToMat((90, 0, 0))
    # x stays, y -> -z, z -> y: a Z-up model becomes Y-up
    assert np.allclose(E.xform(m, np.array([[1, 2, 3]], np.float32)), [[1, 3, -2]], atol=1e-6)


# --- meshes: direct port of the engine loops ---

def refMesh(pos, nrm, morphs, scale, rot, off):
    """18010aa80 / 18010aed0 / 18010b030 and the normal loop of 180123aa0 (line 1099), one
    float at a time."""
    pos = [[f32(x) for x in v] for v in pos]
    nrm = [[f32(x) for x in v] for v in nrm]
    morphs = [([[f32(x) for x in v] for v in p], [[f32(x) for x in v] for v in n]) for p, n in morphs]

    def xf(m, v, trans=True):
        out = [f32(f32(f32(m[3 * i + 1] * v[1]) + f32(m[3 * i] * v[0])) + f32(m[3 * i + 2] * v[2])) for i in range(3)]
        return [f32(out[i] + m[9 + i]) for i in range(3)] if trans else out

    def norm(v):
        length = f32(np.sqrt(f32(f32(f32(v[0] * v[0]) + f32(v[1] * v[1])) + f32(v[2] * v[2]))))
        if length == 0:
            return v
        inv = f32(f32(1) / length)
        return [f32(v[0] * inv), f32(v[1] * inv), f32(v[2] * inv)]

    if scale != 0:
        pos = [[f32(scale * x) for x in v] for v in pos]
        morphs = [([[f32(scale * x) for x in v] for v in p], n) for p, n in morphs]
    if rot is not None:
        pos = [xf(rot, v) for v in pos]
        morphs = [([xf(rot, v) for v in p], n) for p, n in morphs]
    if off is not None:
        pos = [[f32(off[i] + v[i]) for i in range(3)] for v in pos]
        morphs = [([[f32(off[i] + v[i]) for i in range(3)] for v in p], n) for p, n in morphs]
    if rot is not None:
        nrm = [norm(xf(rot, v, False)) for v in nrm]
        morphs = [(p, [norm(xf(rot, v, False)) for v in n]) for p, n in morphs]
    return pos, nrm, morphs


def listMesh(rng, n=7, frames=2):
    pos = (rng.random((n, 3)) * 6 - 3).astype(np.float32)
    nrm = E.normalize(rng.random((n, 3)) * 2 - 1)
    mesh = N.NoeMesh(list(range(n - n % 3)), [N.NoeVec3(tuple(v)) for v in pos.tolist()])
    mesh.setNormals([N.NoeVec3(tuple(v)) for v in nrm.tolist()])
    morphs = []
    for _ in range(frames):
        p = (rng.random((n, 3)) * 6 - 3).astype(np.float32)
        q = E.normalize(rng.random((n, 3)) * 2 - 1)
        morphs.append((p, q))
    mesh.setMorphList([N.NoeMorphFrame([N.NoeVec3(tuple(v)) for v in p.tolist()],
                                       [N.NoeVec3(tuple(v)) for v in q.tolist()]) for p, q in morphs])
    return mesh, pos, nrm, morphs


@pytest.mark.parametrize("opts", [
    {"-scale": "2.5"},
    {"-rotate": ("90", "0", "0")},
    {"-rotate": ("-33.3", "721", "12.5")},
    {"-posoffset": ("1", "-2.25", "1e-3")},
    {"-scale": "0.3", "-rotate": ("10", "20", "30"), "-posoffset": ("4", "5", "6")},
    {"-scale": "0", "-rotate": ("0", "0", "0")},
])
def test_meshes_match_the_engine_loops(clean_state, opts):
    rng = np.random.default_rng(5)
    mesh, pos, nrm, morphs = listMesh(rng)
    models, log = run([N.NoeModel([mesh])], opts, clean_state)
    t = transform.Transform(opts)
    want = refMesh(pos, nrm, morphs, t.scale, t.rot, t.offset)
    a = model.meshArrays(models[0].meshes[0])
    assert np.array_equal(a["positions"], np.array(want[0], np.float32))
    assert np.array_equal(a["normals"], np.array(want[1], np.float32))
    for (p, n), (wp, wn) in zip(a["morphs"], want[2]):
        assert np.array_equal(p, np.array(wp, np.float32))
        assert np.array_equal(n, np.array(wn, np.float32))
    assert ("Scaling vertices." in log) == (t.scale != 0)
    assert ("Rotating vertices." in log) == ("-rotate" in opts)
    assert ("Offsetting vertex positions." in log) == ("-posoffset" in opts)


def test_native_arrays_are_replaced(clean_state, rpg):
    """An rpgConstructModel mesh keeps its arrays native (lazy NoeVec3 lists)."""
    import rapi
    from test_rpgeo_helpers import bindQuad, commit, floats

    bindQuad()
    rapi.rpgBindNormalBuffer(floats(*[0, 0, 1] * 4), noesis.RPGEODATA_FLOAT, 12)
    rapi.rpgFeedMorphTargetPositions(floats(*[0, 0, 1] * 4), noesis.RPGEODATA_FLOAT, 12)
    rapi.rpgCommitMorphFrame(4)
    rapi.rpgCommitMorphFrameSet()
    commit([0, 1, 2, 2, 1, 3])
    mdl = rapi.rpgConstructModel()
    models, _ = run([mdl], {"-rotate": ("90", "0", "0"), "-posoffset": ("0", "1", "0")}, clean_state)
    mesh = models[0].meshes[0]
    assert model.DATA in mesh.__dict__ and "positions" not in mesh.__dict__
    a = model.meshArrays(mesh)
    assert np.allclose(a["positions"], [[0, 1, 0], [1, 1, 0], [0, 1, -1], [1, 1, -1]], atol=1e-6)
    assert np.allclose(a["normals"], [[0, 1, 0]] * 4, atol=1e-6)
    assert np.allclose(a["morphs"][0][0], [[0, 2, 0]] * 4, atol=1e-6)
    # the lazy lists see the new arrays
    assert np.allclose([tuple(v) for v in mesh.positions], a["positions"])


# --- skeleton and animations ---

def bone(i, name, mat, parent=None):
    return N.NoeBone(i, name, E.matToNoe(mat), parent)


def refBones(world, parents, scale, rot, off):
    """180108a80 + 180061160 one bone at a time with the native matrix functions."""
    noe = [E.matToNoe(m) for m in world]
    local = []
    for i, p in enumerate(parents):
        if p >= 0:
            local.append(E.matFromNoe(noe[i] * noesis.mat43Inverse(noe[p])))
        else:
            m = world[i].copy()
            if scale != 0:
                m = np.array([f32(scale * x) for x in m], np.float32)
            if rot is not None:
                m = E.matFromNoe(E.matToNoe(m) * E.matToNoe(rot))
            if off is not None:
                m[9:] = [f32(off[k] + m[9 + k]) for k in range(3)]
            local.append(m)
    out = [None] * len(world)
    for i, p in enumerate(parents):  # parents come first here
        out[i] = local[i] if p < 0 else E.matFromNoe(E.matToNoe(local[i]) * E.matToNoe(out[p]))
    return np.array(out, np.float32)


def skeleton():
    rng = np.random.default_rng(9)
    r = E.anglesToMat((10, 20, 30))
    root = r.copy()
    root[9:] = [1, 2, 3]
    child = E.matmul(root, np.r_[E.anglesToMat((5, 0, 40))[:9], [0, 1.5, 0]].astype(np.float32))
    child2 = E.matmul(child, np.r_[E.anglesToMat((0, 70, 0))[:9], [0.5, 0, 0]].astype(np.float32))
    other = (rng.random(12) * 2 - 1).astype(np.float32)
    world = np.array([root, child, child2, other], np.float32)
    return world, [-1, 0, 1, -1]


def test_skeleton_matches_the_engine(clean_state):
    world, parents = skeleton()
    bones = [bone(0, "root", world[0]), bone(1, "child", world[1], "root"), bone(2, "c2", world[2], "child"),
             bone(3, "other", world[3])]
    mesh = N.NoeMesh([0, 1, 2], [N.NoeVec3((0, 0, 0))] * 3)
    anim = N.NoeAnim("a", [bone(b.index, b.name, E.matFromNoe(b.getMatrix()), b.parentName) for b in bones], 0, [])
    mdl = N.NoeModel([mesh], bones, [anim])
    opts = {"-scale": "1.5", "-rotate": ("90", "10", "0"), "-posoffset": ("1", "2", "3")}
    t = transform.Transform(opts)
    want = refBones(world, parents, t.scale, t.rot, t.offset)
    run([mdl], opts, clean_state)
    got = np.array([E.matFromNoe(b.getMatrix()) for b in mdl.bones], np.float32)
    assert np.array_equal(got, want)
    # the animation's bone list gets the same matrices
    assert np.array_equal(np.array([E.matFromNoe(b.getMatrix()) for b in anim.bones], np.float32), want)
    # the skeleton moved with the vertices: the root's origin went where a vertex there goes
    p = t.offset + E.xform(t.rot, t.scale * world[0][None, 9:])[0]
    assert np.allclose(got[0][9:], p, atol=1e-5)


def test_skeleton_needs_meshes(clean_state):
    world, _ = skeleton()
    bones = [bone(0, "root", world[0])]
    run([N.NoeModel([], bones)], {"-posoffset": ("1", "0", "0")}, clean_state)
    assert np.array_equal(E.matFromNoe(bones[0].getMatrix()), world[0])


def test_animation_root_frames(clean_state):
    """1800662f0: in every frame only root bones' local matrices change; logs the count."""
    world, parents = skeleton()
    bones = [bone(0, "root", world[0]), bone(1, "child", world[1], "root"), bone(2, "c2", world[2], "child"),
             bone(3, "other", world[3])]
    rng = np.random.default_rng(2)
    frames = (rng.random((3, 4, 12)) * 2 - 1).astype(np.float32)
    anim = N.NoeAnim("a", bones, 3, [E.matToNoe(m) for m in frames.reshape(-1, 12)])
    opts = {"-scale": "2", "-rotate": ("0", "90", "0"), "-posoffset": ("0", "0", "5")}
    t = transform.Transform(opts)
    _, log = run([N.NoeModel([], [], [anim]), N.NoeModel([], [], [anim])], opts, clean_state)
    # once per animation, 3 operations x 3 frames x 2 roots
    assert log.count("Performing animation bone transforms...") == 1
    assert "Performed 18 transforms." in log
    got = np.array([E.matFromNoe(m) for m in anim.frameMats], np.float32).reshape(3, 4, 12)
    for f in range(3):
        for b in range(4):
            if parents[b] >= 0:
                assert np.array_equal(got[f, b], frames[f, b])
            else:
                m = np.array([f32(t.scale * x) for x in frames[f, b]], np.float32)
                m = E.matFromNoe(E.matToNoe(m) * E.matToNoe(t.rot))
                m[9:] = t.offset + m[9:]
                assert np.array_equal(got[f, b], m)


# --- end to end: a Z-up STL made upright for glTF ---

def zUpBoxSTL():
    """A 1 x 2 x 3 box standing on z (z up), two triangles per face, as binary STL."""
    c = [(x, y, z) for x in (0, 1) for y in (0, 2) for z in (0, 3)]
    faces = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    tris = []
    for a, b, cc, d in faces:
        tris += [(c[a], c[b], c[cc]), (c[a], c[cc], c[d])]
    out = b"box".ljust(80, b"\0") + struct.pack("<i", len(tris))
    for t in tris:
        out += struct.pack("<3f", 0, 0, 0) + b"".join(struct.pack("<3f", *v) for v in t) + b"\0\0"
    return out


def readSTL(path):
    data = path.read_bytes()
    n = struct.unpack_from("<i", data, 80)[0]
    rec = np.frombuffer(data[84:84 + n * 50], np.dtype([("n", "<3f4"), ("v", "<9f4"), ("a", "<u2")]))
    return rec["v"].reshape(-1, 3), rec["n"]


def test_z_up_stl_to_upright_stl(clean_state, tmp_path):
    """openoesis converts to glTF here; noesis_py has no glTF writer, so the box goes back to
    STL (the writer takes the facet normals from the positions; the in-memory normals are
    checked directly)."""
    import exporter
    import fmt_stl

    fmt_stl.registerNoesisTypes()
    src = tmp_path / "box.stl"
    src.write_bytes(zUpBoxSTL())
    files, tokens = app.splitArgs([str(src), "-rotate", "90", "0", "0"])
    options, errors = app.parseOptions(tokens)
    assert not errors
    clean_state.invokedOptions.update(options)
    loader = app.NoesisApplication()
    loader.loadFile(str(src), preview=False)
    models = loader.models
    before = model.meshArrays(models[0].meshes[0])
    lo, hi = before["positions"].min(axis=0), before["positions"].max(axis=0)
    assert np.allclose(hi - lo, [1, 2, 3])
    out = tmp_path / "out.stl"
    assert exporter.exportModels(models, str(out)) is not None
    pos, facetNormals = readSTL(out)
    # upright: the 3 units of height are on y now, the 2 of depth on z (negated)
    assert np.allclose(pos.min(axis=0), [0, 0, -2], atol=1e-6) and np.allclose(pos.max(axis=0), [1, 3, 0], atol=1e-6)
    # positions and normals rotated together: each triangle's normal is its facet's
    a = model.meshArrays(models[0].meshes[0])
    tri = a["positions"][a["triangles"].reshape(-1, 3)]
    face = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    face /= np.linalg.norm(face, axis=1)[:, None]
    n = a["normals"][a["triangles"].reshape(-1, 3)[:, 0]]
    assert np.allclose(np.einsum("ij,ij->i", face, n), 1, atol=1e-5)
    assert np.allclose(np.abs(np.einsum("ij,ij->i", face, facetNormals)), 1, atol=1e-5)
