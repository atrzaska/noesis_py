"""-recenter (openoesis/exportpass/recenter.py; noesis.dll 1801079a0)."""
import numpy as np

import inc_noesis as N
from openoesis import exportpass, model
from openoesis.exportpass import _engine as E
from openoesis.exportpass import recenter

f32 = np.float32


def run(models, opts, clean_state):
    clean_state.invokedOptions.clear()
    clean_state.invokedOptions.update(opts)
    log = []
    return exportpass.run(models, log.append), "".join(log)


def vec3s(a):
    return [N.NoeVec3(tuple(float(x) for x in v)) for v in a]


def mesh(pos, nrm=None, tris=None, uvs=None, morphs=(), colors=None):
    m = N.NoeMesh(list(tris if tris is not None else range(len(pos))), vec3s(pos))
    if nrm is not None:
        m.setNormals(vec3s(nrm))
    if uvs is not None:
        m.setUVs(vec3s(uvs))
    if colors is not None:
        m.setColors([N.NoeVec4(tuple(c)) for c in colors])
    if morphs:
        m.setMorphList([N.NoeMorphFrame(vec3s(p), vec3s(n)) for p, n in morphs])
    return m


TRI = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], np.float32)
UP = np.array([[0, 0, 1]] * 3, np.float32)


# --- -recenter ---

def test_recenter(clean_state):
    a = mesh(TRI + [10, 0, 0], tris=[0, 1, 2], morphs=[(TRI, UP)])
    b = mesh(TRI + [0, 4, -2], tris=[0, 1, 2])
    root = np.array([1, 0, 0, 0, 1, 0, 0, 0, 1, 5, 5, 5], np.float32)
    bones = [N.NoeBone(0, "root", E.matToNoe(root))]
    mdl = N.NoeModel([a, b], bones)
    _, log = run([mdl], {"-recenter": None}, clean_state)
    assert "Re-centering model." in log
    # bounds (0..11, 0..5, -2..0): centre (5.5, 2.5, -1)
    c = np.array([5.5, 2.5, -1], np.float32)
    assert np.array_equal(model.meshArrays(a)["positions"], TRI + [10, 0, 0] - c)
    assert np.array_equal(model.meshArrays(b)["positions"], TRI + [0, 4, -2] - c)
    # morph frames stay, the skeleton moves
    assert np.array_equal(model.meshArrays(a)["morphs"][0][0], TRI)
    assert np.array_equal(E.matFromNoe(bones[0].getMatrix())[9:], [5 - 5.5, 5 - 2.5, 5 + 1])


def test_recenter_threshold_and_bounds():
    pts = np.array([[-1, -1, -1], [1, 1, 1.0001]], np.float32)
    assert np.all(np.abs(recenter.center(pts)) < recenter.THRESHOLD)
    # NaN only where the first point has it
    pts = np.array([[0, np.nan, 0], [2, 2, np.nan], [4, 6, 2]], np.float32)
    lo, hi = recenter.bounds(pts)
    assert np.array_equal(lo, [0, np.nan, 0], equal_nan=True) and np.array_equal(hi, [4, np.nan, 2], equal_nan=True)


def test_recenter_near_zero_leaves_the_model(clean_state):
    pts = TRI - [0.5, 0.5, 0] + [0, 0, 0.00005]
    m = mesh(pts, tris=[0, 1, 2])
    run([N.NoeModel([m])], {"-recenter": None}, clean_state)
    assert np.array_equal(model.meshArrays(m)["positions"], pts.astype(np.float32))


