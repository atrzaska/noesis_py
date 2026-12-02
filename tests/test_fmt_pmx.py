"""The MikuMikuDance PMX plugin (lib/plugins/fmt_MikuMikuDance_pmx.py): written models read back
with their material specular."""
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
