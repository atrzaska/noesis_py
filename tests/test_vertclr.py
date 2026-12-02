"""-vertclr (openoesis/exportpass/vertclr.py; noesis.dll 180123aa0 line 1371)."""
import numpy as np

import inc_noesis as N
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


# --- -vertclr ---

def test_vertclr(clean_state):
    plain = mesh(TRI, tris=[0, 1, 2])
    red = [(1.0, 0.0, 0.0, 0.5)] * 3
    coloured = mesh(TRI, tris=[0, 1, 2], colors=red)
    run([N.NoeModel([plain, coloured])], {"-vertclr": None}, clean_state)
    assert np.array_equal(model.meshArrays(plain)["colors"], np.ones((3, 4), np.float32))
    assert [tuple(c) for c in coloured.colors] == red


def test_vertclr_native(clean_state, rpg):
    import rapi
    from test_rpgeo_helpers import bindQuad, commit

    bindQuad()
    commit([0, 1, 2])
    mdl = rapi.rpgConstructModel()
    assert model.meshArrays(mdl.meshes[0])["colors"] is None
    run([mdl], {"-vertclr": None}, clean_state)
    assert np.array_equal(model.meshArrays(mdl.meshes[0])["colors"], np.ones((3, 4), np.float32))

