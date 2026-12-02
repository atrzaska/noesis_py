"""-morphframe # (openoesis/exportpass/morphframe.py; noesis.dll 180109090)."""
import numpy as np

import inc_noesis as N
import noesis
from openoesis import exportpass, model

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


# --- -morphframe ---

def test_morphframe(clean_state):
    f0 = (TRI * 2, -UP)
    f1 = (TRI * 3, UP * 0.5)
    m = mesh(TRI, UP, [0, 1, 2], morphs=[f0, f1])
    m.setTangents([N.NoeMat43((N.NoeVec3((0, 0, 1)), N.NoeVec3((1, 0, 0)), N.NoeVec3((0, 1, 0)), N.NoeVec3((0, 0, 0))))] * 3)
    short = mesh(TRI, UP, [0, 1, 2], morphs=[f0])
    _, log = run([N.NoeModel([m, short])], {"-morphframe": "1"}, clean_state)
    assert "Force morph frame: 1." in log
    a = model.meshArrays(m)
    assert np.array_equal(a["positions"], TRI * 3) and np.array_equal(a["normals"], UP * 0.5)
    assert a["tangents"] is None
    # a mesh with fewer frames keeps its geometry
    assert np.array_equal(model.meshArrays(short)["positions"], TRI)
    for arg in ("-1", "5"):
        m = mesh(TRI, UP, [0, 1, 2], morphs=[f0])
        run([N.NoeModel([m])], {"-morphframe": arg}, clean_state)
        assert np.array_equal(model.meshArrays(m)["positions"], TRI)


def test_morphframe_native(clean_state, rpg):
    import rapi
    from test_rpgeo_helpers import bindQuad, commit, floats

    bindQuad()
    rapi.rpgFeedMorphTargetPositions(floats(*[0, 0, 1] * 4), noesis.RPGEODATA_FLOAT, 12)
    rapi.rpgCommitMorphFrame(4)
    rapi.rpgCommitMorphFrameSet()
    commit([0, 1, 2])
    mdl = rapi.rpgConstructModel()
    run([mdl], {"-morphframe": "0"}, clean_state)
    assert np.array_equal(model.meshArrays(mdl.meshes[0])["positions"], [[0, 0, 1]] * 3)


