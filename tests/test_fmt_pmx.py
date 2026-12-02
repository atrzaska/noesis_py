"""The MikuMikuDance PMX plugin (lib/plugins/fmt_MikuMikuDance_pmx.py): written models read back
with their material specular; vertex morphs read as morph frames with -pmxmorphs."""
import os
import struct

import pytest

import noesis
import rapi
import exporter
from inc_noesis import NoeModelMaterials, NoeMaterial, NoeVec4
import fmt_MikuMikuDance_pmx as pmx

QUAD = (0, 0, 0, 1, 0, 0, 0, 1, 0, 1, 1, 0)


def model(frames=((), ())):
    """Two quad meshes ("left" at x 0..1, "right" at x 2..3), with the given morph frames per
    mesh (each a list of per-vertex (x, y, z) offsets) and specular colours."""
    rapi.rpgCreateContext()
    for m, (name, offs) in enumerate(zip(("left", "right"), frames)):
        base = [c + (2.0 * m if i % 3 == 0 else 0.0) for i, c in enumerate(QUAD)]
        rapi.rpgSetName(name)
        rapi.rpgSetMaterial("m_" + name)
        rapi.rpgBindPositionBuffer(struct.pack("<12f", *base), noesis.RPGEODATA_FLOAT, 12)
        rapi.rpgBindNormalBuffer(struct.pack("<12f", *([0, 0, 1] * 4)), noesis.RPGEODATA_FLOAT, 12)
        for f in offs:
            pos = [base[i] + f[i // 3][i % 3] for i in range(12)]
            rapi.rpgFeedMorphTargetPositions(struct.pack("<12f", *pos), noesis.RPGEODATA_FLOAT, 12)
            rapi.rpgCommitMorphFrame(4)
        if offs:
            rapi.rpgCommitMorphFrameSet()
        rapi.rpgCommitTriangles(struct.pack("<6H", 0, 1, 2, 2, 1, 3), noesis.RPGEODATA_USHORT, 6, noesis.RPGEO_TRIANGLE)
        rapi.rpgSetMorphBase(-1)
    mdl = rapi.rpgConstructModel()
    mats = []
    for i, name in enumerate(("m_left", "m_right")):
        mat = NoeMaterial(name, "")
        mat.setSpecularColor(NoeVec4((0.25 * (i + 1), 0.5, 0.75, 12.0 + i)))
        mats.append(mat)
    mdl.setModelMaterials(NoeModelMaterials([], mats))
    return mdl


@pytest.fixture
def handler(clean_state):
    pmx.registerNoesisTypes()
    return clean_state


def write(mdl, path, *options):
    noesis.this.invokedOptions.clear()
    noesis.this.invokedOptions.update((o, None) for o in options)
    assert exporter.exportModels([mdl], str(path)) is not None
    noesis.this.invokedOptions.clear()


def read(path, *options):
    noesis.this.invokedOptions.clear()
    noesis.this.invokedOptions.update((o, None) for o in options)
    models = []
    saved = rapi.this.lastCheckedName
    rapi.this.lastCheckedName = str(path)
    try:
        with open(str(path), "rb") as f:
            assert pmx.loadModel(f.read(), models) == 1
    finally:
        rapi.this.lastCheckedName = saved
        noesis.this.invokedOptions.clear()
    return models[0]


def test_specular_round_trip(handler, tmp_path):
    out = tmp_path / "spec.pmx"
    write(model(), out)
    mats = dict((m.name, m) for m in read(out).modelMats.matList)
    assert tuple(mats["m_left"].specularColor) == (0.25, 0.5, 0.75, 12.0)
    assert tuple(mats["m_right"].specularColor) == (0.5, 0.5, 0.75, 13.0)


def text(s):
    data = s.encode("utf-16-le")
    return struct.pack("<i", len(data)) + data


def tinyPmx():
    """A PMX 2.0 triangle (one material, one bone) with a vertex morph あ, a group morph of it
    at 0.5, a bone morph and a group of only the bone morph."""
    out = b"PMX " + struct.pack("<fB", 2.0, 8) + bytes((0, 0, 1, 1, 1, 1, 1, 1))
    out += text("tiny") + text("tiny") + text("") + text("")
    verts = ((0, 0, 0), (1, 0, 0), (0, 1, 0))
    out += struct.pack("<i", 3)
    for v in verts:
        out += struct.pack("<8f", v[0], v[1], v[2], 0, 0, -1, 0, 0) + b"\0\0" + struct.pack("<f", 1)
    out += struct.pack("<i", 3) + bytes((0, 1, 2))
    out += struct.pack("<i", 0)
    out += struct.pack("<i", 1) + text("mat") + text("mat") + struct.pack("<4f3ff3f", 1, 1, 1, 1, 0.1, 0.2, 0.3, 7, 0.5, 0.5, 0.5)
    out += struct.pack("<B4ff", 0, 0, 0, 0, 1, 0) + struct.pack("<bbBBb", -1, -1, 0, 0, -1) + text("") + struct.pack("<i", 3)
    out += struct.pack("<i", 1) + text("root") + text("root") + struct.pack("<3f", 0, 0, 0) + struct.pack("<biH", -1, 0, 0x1e) + struct.pack("<3f", 0, 1, 0)
    out += struct.pack("<i", 5)
    out += text("\u3042") + text("a") + struct.pack("<BBi", 3, 1, 2) + b"\1" + struct.pack("<3f", 0, 0.5, 1) + b"\2" + struct.pack("<3f", 2, 0, 0)
    out += text("half") + text("half") + struct.pack("<BBi", 4, 0, 1) + b"\0" + struct.pack("<f", 0.5)
    out += text("bone") + text("bone") + struct.pack("<BBi", 4, 2, 1) + b"\0" + struct.pack("<3f4f", 0, 0, 0, 0, 0, 0, 1)
    out += text("bonegroup") + text("bonegroup") + struct.pack("<BBi", 4, 0, 1) + b"\2" + struct.pack("<f", 1)
    out += text("empty") + text("empty") + struct.pack("<BBi", 4, 1, 0)
    return out + struct.pack("<iii", 0, 0, 0)


def frameOffsets(mdl):
    """Per morph frame: {base position (x, y, z): offset} over all meshes."""
    out = []
    for f in range(len(mdl.meshes[0].morphList)):
        offs = {}
        for mesh in mdl.meshes:
            for p, q in zip(mesh.positions, mesh.morphList[f].positions):
                d = tuple(round(q[i] - p[i], 5) for i in range(3))
                if any(d):
                    offs[tuple(round(c, 5) for c in p)] = d
        out.append(offs)
    return out


def test_read_morphs(handler, tmp_path, capsys):
    path = tmp_path / "tiny.pmx"
    path.write_bytes(tinyPmx())
    assert [len(m.morphList) for m in read(path).meshes] == [0]
    mdl = read(path, "-pmxmorphs")
    assert "pmx: 2 morphs skipped" in capsys.readouterr().out
    assert mdl.meshes[0].pmxMorphNames == ["\u3042", "half", "empty"]
    # Z negated like the positions; the group at half weight; the empty morph kept
    assert frameOffsets(mdl) == [{(1, 0, 0): (0, 0.5, -1), (0, 1, 0): (2, 0, 0)},
                                 {(1, 0, 0): (0, 0.25, -0.5), (0, 1, 0): (1, 0, 0)}, {}]
    assert [tuple(n) for n in mdl.meshes[0].morphList[0].normals] == [tuple(n) for n in mdl.meshes[0].normals]
    assert tuple(mdl.modelMats.matList[0].specularColor) == pytest.approx((0.1, 0.2, 0.3, 7))


# left mesh: frame 0 moves vertex 1 up and towards +Z, frame 1 nothing; right mesh: frame 0
# nothing, frame 1 moves vertex 3 along X
FRAMES = (([(0, 0, 0), (0, 0.5, 0.25), (0, 0, 0), (0, 0, 0)], [(0, 0, 0)] * 4),
          ([(0, 0, 0)] * 4, [(0, 0, 0), (0, 0, 0), (0, 0, 0), (1.5, 0, 0)]))
OFFSETS = [{(1, 0, 0): (0, 0.5, 0.25)}, {(3, 1, 0): (1.5, 0, 0)}]


def morphModel(names):
    mdl = model(FRAMES)
    if names is not None:
        for mesh in mdl.meshes:
            mesh.pmxMorphNames = list(names)
    return mdl


def test_write_morphs(handler, tmp_path):
    out = tmp_path / "morph.pmx"
    write(morphModel(["vrc.v_aa", "Fcl_EYE_Close_R"]), out)
    mdl = read(out, "-pmxmorphs")
    assert mdl.meshes[0].pmxMorphNames == ["あ", "ウィンク右"]
    # the file holds Z negated (MMD's left-handed space); read back it is negated again
    assert frameOffsets(mdl) == OFFSETS
    mats = dict((m.name, m) for m in mdl.modelMats.matList)
    assert tuple(mats["m_right"].specularColor) == (0.5, 0.5, 0.75, 13.0)
    # without -pmxmorphs the model reads as before
    assert [len(m.morphList) for m in read(out).meshes] == [0, 0]


def test_write_morphs_names(handler, tmp_path):
    out = tmp_path / "morph.pmx"
    write(morphModel(None), out)
    assert read(out, "-pmxmorphs").meshes[0].pmxMorphNames == ["morph0", "morph1"]
    write(morphModel(["A", "blink"]), out, "-pmxnomorphmap")
    assert read(out, "-pmxmorphs").meshes[0].pmxMorphNames == ["A", "blink"]
    write(morphModel(["A", "blink"]), out)
    assert read(out, "-pmxmorphs").meshes[0].pmxMorphNames == ["あ", "まばたき"]


def test_morph_name_map():
    names = pmx.pmxMorphNames(["aa", "vrc.v_AA", "Blink_L", "う", "BrowUp", "smile", "MTH_Fun", "E"])
    assert names == [("あ", "aa", 3), ("vrc.v_AA", "vrc.v_AA", 3), ("ウィンク", "Blink_L", 2),
                     ("う", "う", 3), ("BrowUp", "BrowUp", 1), ("smile", "smile", 4),
                     ("MTH_Fun", "MTH_Fun", 3), ("え", "E", 3)]
    assert pmx.pmxMorphNames(["aa"], False) == [("aa", "aa", 3)]


UNICORN = os.path.expanduser("~/Downloads/unicorn_pusheen_pmx/unicorn_pusheen.pmx")


@pytest.mark.skipif(not os.path.isfile(UNICORN), reason="local test model")
def test_unicorn_round_trip(handler, tmp_path):
    src = read(UNICORN, "-pmxmorphs")
    names = src.meshes[0].pmxMorphNames
    assert names == ["あ", "い", "う", "え", "お", "まばたき"]
    out = tmp_path / "unicorn.pmx"
    write(src, out)
    back = read(out, "-pmxmorphs")
    assert back.meshes[0].pmxMorphNames == names
    a, b = frameOffsets(src), frameOffsets(back)
    assert all(a) and [sorted(f) for f in a] == [sorted(f) for f in b]
    for fa, fb in zip(a, b):
        for k in fa:
            assert fb[k] == pytest.approx(fa[k], abs=1e-4)
