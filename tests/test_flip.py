"""-flipax, -flipuv, -flipuvidx, -flipuv1m (openoesis/exportpass/flip.py; noesis.dll 180123aa0
lines 1031-1220)."""
import numpy as np
import pytest

import inc_noesis as N
import noesis
import NoesisApplication as app
from openoesis import exportpass, model
from openoesis.exportpass import _engine as E
from openoesis.exportpass import flip, transform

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


# --- -flipax ---

@pytest.mark.parametrize("arg,axis", [("1", 0), ("2", 1), ("3", 2), ("7", 2)])
def test_flipax(clean_state, arg, axis):
    pos = TRI + [1, 2, 3]
    nrm = E.normalize(np.array([[1, 2, 3]] * 3, np.float32))
    mp = pos * 2
    m = mesh(pos, nrm, [0, 1, 2], morphs=[(mp, nrm)])
    run([N.NoeModel([m])], {"-flipax": arg}, clean_state)
    a = model.meshArrays(m)
    sign = np.ones(3, np.float32)
    sign[axis] = -1
    assert np.array_equal(a["positions"], pos * sign)
    assert np.array_equal(a["normals"], nrm * sign)
    assert np.array_equal(a["morphs"][0][0], mp * sign) and np.array_equal(a["morphs"][0][1], nrm * sign)
    # the winding is reversed: first and last corners swapped
    assert a["triangles"].tolist() == [2, 1, 0]


@pytest.mark.parametrize("arg", ["0", "-2", "x"])
def test_flipax_off(clean_state, arg):
    m = mesh(TRI, UP, [0, 1, 2])
    run([N.NoeModel([m])], {"-flipax": arg}, clean_state)
    assert np.array_equal(model.meshArrays(m)["positions"], TRI)
    assert m.indices == [0, 1, 2]


def test_flipax_with_rotate_flips_normals_before_rotating_them(clean_state):
    """Positions are rotated at line 707, before the flip (1031); normals after it (1099)."""
    nrm = E.normalize(np.array([[1, 2, 3]] * 3, np.float32))
    m = mesh(TRI + [1, 2, 3], nrm, [0, 1, 2])
    opts = {"-rotate": ("0", "90", "0"), "-flipax": "1"}
    run([N.NoeModel([m])], opts, clean_state)
    rot = transform.Transform(opts).rot
    a = model.meshArrays(m)
    p = E.xform(rot, TRI + [1, 2, 3])
    p[:, 0] = -p[:, 0]
    assert np.array_equal(a["positions"], p)
    n = nrm.copy()
    n[:, 0] = -n[:, 0]
    assert np.array_equal(a["normals"], E.normalize(E.xformNormal(rot, n)))
    # rotated once only
    m = mesh(TRI, nrm, [0, 1, 2])
    run([N.NoeModel([m])], {"-rotate": ("0", "90", "0"), "-flipax": "0"}, clean_state)
    assert np.array_equal(model.meshArrays(m)["normals"], E.normalize(E.xformNormal(rot, nrm)))


# --- UV flips ---

UVS = np.array([[0.25, 0.25, 0], [1, 0.75, 0], [0, -0.5, 0]], np.float32)


def test_flipuv(clean_state):
    m = mesh(TRI, uvs=UVS)
    _, log = run([N.NoeModel([m])], {"-flipuv": None}, clean_state)
    assert "Enabled UV flip." in log
    assert np.array_equal(model.meshArrays(m)["uvs"], UVS[:, :2] * [1, -1])
    m = mesh(TRI, uvs=UVS)
    run([N.NoeModel([m])], {"-flipuv": None, "-flipuv1m": None}, clean_state)
    assert np.array_equal(model.meshArrays(m)["uvs"], np.c_[UVS[:, 0], f32(1) - UVS[:, 1]])
    # -flipuv1m alone flips nothing
    m = mesh(TRI, uvs=UVS)
    run([N.NoeModel([m])], {"-flipuv1m": None}, clean_state)
    assert np.array_equal(model.meshArrays(m)["uvs"], UVS[:, :2])


def test_flipuvidx_channels(clean_state):
    m = mesh(TRI, uvs=UVS)
    m.setUVs(vec3s(UVS), 1)
    m.setUVs(vec3s(UVS), 2)
    _, log = run([N.NoeModel([m])], {"-flipuvidx": "2"}, clean_state)
    assert "Flip UV set: 2" in log
    a = model.meshArrays(m)
    assert np.array_equal(a["uvs"], UVS[:, :2]) and np.array_equal(a["uvs1"], UVS[:, :2])
    assert np.array_equal(a["uvx"][0], UVS[:, :2] * [1, -1])
    run([N.NoeModel([m])], {"-flipuvidx": "1"}, clean_state)
    assert np.array_equal(model.meshArrays(m)["uvs1"], UVS[:, :2] * [1, -1])
    # channels past the engine's 10 are ignored
    run([N.NoeModel([m])], {"-flipuvidx": "10"}, clean_state)


def test_uv_channel_list_order():
    """-flipuv after -flipuvidx is refused (its handler warns); before, both are kept."""
    log = []
    assert flip.uvChannels({"-flipuvidx": "1", "-flipuv": None}, log.append) == [1]
    assert "Warning: UV flips already specified" in "".join(log)
    assert flip.uvChannels({"-flipuv": None, "-flipuvidx": "1"}) == [0, 1]


def test_native_uvs(clean_state, rpg):
    import rapi
    from test_rpgeo_helpers import bindQuad, commit, floats

    bindQuad()
    rapi.rpgBindUV1Buffer(floats(0, 0, 1, 0, 0, 1, 1, 1), noesis.RPGEODATA_FLOAT, 8)
    commit([0, 1, 2])
    mdl = rapi.rpgConstructModel()
    run([mdl], {"-flipuv": None, "-flipax": "2"}, clean_state)
    mesh0 = mdl.meshes[0]
    a = model.meshArrays(mesh0)
    assert np.array_equal(a["uvs"], [[0, -0.0], [1, -0.0], [0, -1]])
    assert np.array_equal(a["positions"], [[0, -0.0, 0], [1, -0.0, 0], [0, -1, 0]])
    assert a["triangles"].tolist() == [2, 1, 0]
    assert [tuple(v)[:2] for v in mesh0.uvs] == [(0, 0), (1, 0), (0, -1)]


def test_options_on_the_command_line(clean_state):
    options, errors = app.parseOptions(["-flipax", "2", "-flipuv", "-flipuvidx", "1", "-flipuv1m"])
    assert not errors and options == {"-flipax": "2", "-flipuv": None, "-flipuvidx": "1", "-flipuv1m": None}
