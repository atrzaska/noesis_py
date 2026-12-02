"""-maxvertweights, -maxbones, -maxverts/-maxtris and -combinemeshes (openoesis.meshsplit), against
direct ports of the engine loops (noesis.dll 18010b830, 180111530, 180111740, 18010bea0)."""
import numpy as np
import pytest

import NoesisApplication as app
from openoesis import exportpass, meshdata, meshsplit, model

F = np.float32


# 18010b830, literally (one vertex)
def refTrim(idx, wts, m):
    n = len(wts)
    if n <= m:
        return list(idx), [F(w) for w in wts]
    si, sw = list(idx[:m]), [F(w) for w in wts[:m]]
    lo = 0
    for k in range(m):
        if sw[k] < sw[lo]:
            lo = k
    for j in range(m, n):
        w = F(wts[j])
        if sw[lo] <= w and w != sw[lo]:
            sw[lo], si[lo] = w, idx[j]
            cur = lo
            for k in range(m):
                if sw[k] <= sw[cur] and sw[cur] != sw[k]:
                    cur = k
            lo = cur
    total = F(0)
    for w in sw:
        total = F(total + w)
    d = F(F(1.0) - total)
    return si, [F(F(d / F(m)) + w) for w in sw]


@pytest.mark.parametrize("limit", [1, 2, 3, 4])
def test_trim_matches_the_engine(limit):
    rng = np.random.default_rng(limit)
    n, k = 400, 7
    widx = rng.integers(0, 50, (n, k)).astype(np.int32)
    # quantized weights: many ties
    wwt = (rng.integers(0, 6, (n, k)) / 8).astype(np.float32)
    wcnt = rng.integers(0, k + 1, n).astype(np.int32)
    oi, ow, oc = meshsplit.trimWeights(widx, wwt, wcnt, limit)
    for v in range(n):
        c = wcnt[v]
        ri, rw = refTrim(widx[v, :c].tolist(), wwt[v, :c].tolist(), limit)
        assert oc[v] == len(ri)
        assert oi[v, :oc[v]].tolist() == ri
        assert ow[v, :oc[v]].tobytes() == np.array(rw, np.float32).tobytes()


def test_trim_leaves_meshes_within_the_limit():
    widx = np.zeros((3, 2), np.int32)
    assert meshsplit.trimWeights(widx, np.ones((3, 2), np.float32), np.array([2, 1, 0], np.int32), 2) is None


def test_msvc_qsort():
    rng = np.random.default_rng(1)
    for n in (0, 1, 2, 5, 8, 9, 40, 1000):
        keys = rng.integers(0, 5, n).tolist()
        p = meshsplit.msvcQsort(keys)
        assert sorted(p) == list(range(n))
        assert [keys[i] for i in p] == sorted(keys)
    # not stable: shortsort moves the first of the largest to the end
    assert meshsplit.msvcQsort([5, 5]) == [1, 0]
    assert meshsplit.msvcQsort([1, 2, 2]) == [0, 2, 1]


# 180111530's loop, literally
def refGeoRuns(tris, maxv, maxt):
    nv = max(max(t) for t in tris) + 1
    runs, seen, nverts, ntris, start, t = [], [-1] * nv, 0, 0, 0, 0
    while t < len(tris):
        for v in tris[t]:
            if seen[v] == -1:
                seen[v] = nverts
                nverts += 1
        ntris += 1
        if start != t and (nverts > maxv or ntris > maxt):
            runs.append((start, t))
            seen, nverts, ntris, start = [-1] * nv, 0, 0, t
            continue
        t += 1
    runs.append((start, len(tris)))
    return runs


@pytest.mark.parametrize("maxv,maxt", [(3, 2 ** 31 - 1), (10, 2 ** 31 - 1), (2 ** 31 - 1, 7), (25, 9), (2, 2 ** 31 - 1)])
def test_geo_runs_match_the_engine(maxv, maxt):
    rng = np.random.default_rng(maxv + maxt % 97)
    tris = rng.integers(0, 60, (300, 3))
    assert meshsplit.geoRuns(tris, maxv, maxt) == refGeoRuns(tris.tolist(), maxv, maxt)


# 180111740's loop, literally (the endless loop on a lone triangle over the limit replaced by a
# piece of its own); vertex v's weights: bones[v] (first bone first)
def refBoneRuns(tris, bones, limit):
    bones = [list(b) for b in bones]
    runs, firsts, cur, start, t = [], [], set(), 0, 0
    while t < len(tris):
        c0 = tris[t][0]
        for k, v in enumerate(tris[t]):
            if limit < 4 and k > 0 and bones[v] and bones[c0]:
                bones[v][0] = bones[c0][0]
            cur.update(bones[v])
        if len(cur) > limit:
            if t == start:
                runs.append((start, t + 1))
                firsts.append([list(b) for b in bones])
                start, cur = t + 1, set()
            else:
                runs.append((start, t))
                firsts.append([list(b) for b in bones])
                start, cur = t, set()
                continue
        t += 1
    if runs and start < len(tris):
        runs.append((start, len(tris)))
        firsts.append([list(b) for b in bones])
    return runs, firsts, bones


def boneMesh(rng, nv=60, nt=200, nbones=12, k=3):
    md = meshdata.MeshData()
    md.pos = rng.random((nv, 3)).astype(np.float32)
    md.tris = rng.integers(0, nv, (nt, 3))
    md.widx = rng.integers(0, nbones, (nv, k)).astype(np.int32)
    md.wwt = np.full((nv, k), 1 / k, np.float32)
    md.wcnt = rng.integers(1, k + 1, nv).astype(np.int32)
    return md


@pytest.mark.parametrize("limit", [2, 3, 4, 6, 9])
def test_bone_runs_match_the_engine(limit):
    rng = np.random.default_rng(limit)
    md = boneMesh(rng)
    bones = [md.widx[v, :md.wcnt[v]].tolist() for v in range(len(md.wcnt))]
    want, firsts, final = refBoneRuns(md.tris.tolist(), bones, limit)
    runs, mutated = meshsplit.boneRuns(md, limit)
    assert runs == want
    if limit < 4:
        snaps, first = mutated
        ub = md.boneSet()
        assert [ub[r] for r in first if r >= 0] == [b[0] for b in final if b]
        for (s, e), snap, ref in zip(runs, snaps, firsts):
            for v, r in snap.items():
                assert ub[r] == ref[v][0]
    else:
        assert mutated is None


def test_triangle_sort_key():
    md = meshdata.MeshData()
    md.tris = np.array([[0, 1, 2], [2, 3, 0]])
    md.widx = np.array([[3, 9], [1, 0], [5, 0], [0, 0]], np.int32)
    md.wcnt = np.array([1, 1, 2, 0], np.int32)
    md.wwt = np.ones((4, 2), np.float32)
    assert meshsplit.triangleBoneKeys(md).tolist() == [5, 5]


def listMesh(name, mat, tris, pos, weights=None, lm=False):
    import inc_noesis as N

    mesh = N.NoeMesh(list(tris), [N.NoeVec3(tuple(p)) for p in pos], name, mat)
    mesh.setUVs([N.NoeVec3((p[0], p[1], 0.0)) for p in pos])
    if lm:
        mesh.setUVs([N.NoeVec3((p[1], p[0], 0.0)) for p in pos], 1)
    if weights is not None:
        mesh.setWeights([N.NoeVertWeight(i, w) for i, w in weights])
    return mesh


def quad(offset=0.0):
    pos = [(offset, 0, 0), (offset + 1, 0, 0), (offset + 1, 1, 0), (offset, 1, 0)]
    return [0, 1, 2, 0, 2, 3], pos


def test_combine_rule():
    t, p = quad()
    a = listMesh("m", "mat", t, p)
    b = listMesh("m", "mat", *quad(2))
    c = listMesh("other", "mat", *quad(4))
    d = listMesh("m", "mat2", *quad(6))
    e = listMesh("m", "mat", *quad(8), lm=True)
    out = meshsplit.combine([a, b, c, d, e], 0, 0)
    assert len(out) == 4 and out[1:] == [c, d, e]
    arr = model.meshArrays(out[0])
    assert len(arr["positions"]) == 8
    assert arr["triangles"].tolist() == t + [i + 4 for i in t]
    assert np.array_equal(arr["positions"][4:], np.array(quad(2)[1], np.float32))


def test_merging_drops_lightmap_uvs():
    """18010a520 does not copy lightmap uvs: a merged mesh then no longer matches one with them."""
    a = listMesh("m", "mat", *quad(), lm=True)
    b = listMesh("m", "mat", *quad(2), lm=True)
    c = listMesh("m", "mat", *quad(4), lm=True)
    d = listMesh("m", "mat", *quad(6))
    out = meshsplit.combine([a, b, c, d], 0, 0)
    # a takes b (both have lightmap uvs); the merge has none, so it then takes d, not c
    assert len(out) == 2 and out[1] is c
    assert len(model.meshArrays(out[0])["positions"]) == 12
    assert model.meshArrays(out[0])["uvs1"] is None


def test_combine_bone_limit():
    t, p = quad()
    w = lambda b: [([b], [1.0])] * 4
    meshes = [listMesh("m", "mat", t, p, w(0)), listMesh("m", "mat", *quad(2), weights=w(1)),
              listMesh("m", "mat", *quad(4), weights=w(2))]
    out = meshsplit.combine(meshes, 2, 3)
    assert len(out) == 2 and out[1] is meshes[2]
    assert len(meshsplit.combine(meshes, 0, 3)) == 1
    # no skeleton: no limit
    assert len(meshsplit.combine(meshes, 2, 0)) == 1


def test_rename_duplicates():
    import inc_noesis as N

    meshes = [N.NoeMesh([], [], n) for n in ("a", "A", "b", "a", "a_noegeosplit_000")]
    meshsplit.renameDuplicates(meshes, "noegeosplit")
    assert [m.name for m in meshes] == ["a", "a_noegeosplit_000", "b", "a_noegeosplit_001", "a_noegeosplit_000_noegeosplit_000"]


def test_geo_split_pieces():
    rng = np.random.default_rng(5)
    md = boneMesh(rng, nv=40, nt=50)
    md.nrm = rng.random((40, 3)).astype(np.float32)
    md.morphs = [(md.pos + 1, None)]
    md.name = "body"
    mesh = meshdata.toMesh(md)
    out = meshsplit.geoSplitModel([mesh], 20, 0)
    runs = refGeoRuns(md.tris.tolist(), 20, 2 ** 31 - 1)
    assert len(out) == len(runs) > 1
    # in reverse order, the first keeps the name
    assert [m.name for m in out] == ["body"] + ["body_noegeosplit_%03i" % i for i in range(len(runs) - 1)]
    for mesh, (s, e) in zip(out, reversed(runs)):
        a = model.meshArrays(mesh)
        tris = md.tris[s:e].reshape(-1)
        _, first = np.unique(tris, return_index=True)
        order = tris[np.sort(first)]
        assert np.array_equal(a["positions"], md.pos[order])
        assert np.array_equal(a["normals"], md.nrm[order])
        assert np.array_equal(order[a["triangles"]], tris)
        assert np.array_equal(a["boneIndices"], md.widx[order]) or mesh.weights
        assert a["morphs"] == []
        assert len(a["positions"]) <= 20


def test_per_vertex_user_streams_are_dropped():
    import inc_noesis as N

    md = boneMesh(np.random.default_rng(2), nv=10, nt=10)
    md.streams = [("x", bytes(40), 4, 0)]
    logs = []
    piece = meshdata.subset(md, md.tris[:2], logs.append)
    assert piece.streams == [] and logs == ["WARNING: Discarding per-vertex user streams while splitting meshes.\n"]
    md.streams = [("x", bytes(4), 4, 0)]
    assert meshdata.subset(md, md.tris[:2]).streams == md.streams
    del N


def test_bone_split_model():
    rng = np.random.default_rng(3)
    md = boneMesh(rng, nbones=10)
    md.name = "skin"
    mesh = meshdata.toMesh(md)
    logs = []
    out = meshsplit.boneSplitModel([mesh], 5, 10, logs.append)
    assert logs[-1] == "Merging meshes.\n"
    assert len(out) > 1
    for m in out:
        # (a lone triangle over the limit gets a mesh of its own)
        piece = meshdata.fromMesh(m)
        assert len(piece.boneSet()) <= 5 or len(piece.tris) == 1
    total = sum(len(meshdata.fromMesh(m).tris) for m in out)
    assert total == len(md.tris)
    # fewer bones in the model than the limit: only the sort
    mesh = meshdata.toMesh(md)
    assert meshsplit.boneSplitModel([mesh], 11, 10) == [mesh]
    keys = meshsplit.triangleBoneKeys(meshdata.fromMesh(mesh))
    assert np.all(np.diff(keys) >= 0)


def test_options_on_export(clean_state):
    import inc_noesis as N

    _, tokens = app.splitArgs(["x.fbx", "-maxvertweights", "2", "-maxverts", "4", "-combinemeshes",
                               "-maxbones", "8", "-maxtris", "0"])
    options, errors = app.parseOptions(tokens)
    assert not errors
    t, p = quad()
    w = [([0, 1, 2], [0.5, 0.3, 0.2])] * 4
    a = listMesh("m", "mat", t, p, w)
    b = listMesh("m", "mat", *quad(2), weights=w)
    mdl = N.NoeModel([a, b], [N.NoeBone(i, "b%d" % i, N.NoeMat43()) for i in range(3)])
    clean_state.invokedOptions.update(options)
    logs = []
    models = exportpass.run([mdl], logs.append)
    assert logs.count("4 weights trimmed.\n") == 2
    # -maxbones 8 is over the model's 3 bones: only the triangle sort; -maxverts 4 splits
    # neither quad but renames the second, so -combinemeshes does not merge them
    names = [m.name for m in models[0].meshes]
    assert names == ["m", "m_noegeosplit_000"]
    wts = model.meshArrays(models[0].meshes[0])["boneWeights"]
    assert wts.shape[1] == 2 and np.allclose(wts.sum(axis=1), 1.0)
