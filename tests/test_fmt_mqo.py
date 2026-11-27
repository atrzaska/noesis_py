"""The Metasequoia plugin (lib/plugins/fmt_Metasequoia_mqo.py) with the engine's rpgeo
semantics: morph frames written to the .mqx and read back as each object's morph frame set,
which must not stay current for the following objects."""
import struct

import noesis
import rapi
import exporter
import fmt_Metasequoia_mqo as mqo

QUAD = struct.pack("<12f", 0, 0, 0, 1, 0, 0, 0, 1, 0, 1, 1, 0)


def model():
    rapi.rpgCreateContext()
    for name, frames in (("morphed", [[0, 0, 1] * 4, [0, 0, 2] * 4]), ("plain", [])):
        rapi.rpgSetName(name)
        rapi.rpgSetMaterial("m_" + name)
        rapi.rpgBindPositionBuffer(QUAD, noesis.RPGEODATA_FLOAT, 12)
        for f in frames:
            rapi.rpgFeedMorphTargetPositions(struct.pack("<12f", *f), noesis.RPGEODATA_FLOAT, 12)
            rapi.rpgCommitMorphFrame(4)
        if frames:
            rapi.rpgCommitMorphFrameSet()
        rapi.rpgCommitTriangles(struct.pack("<6H", 0, 1, 2, 2, 1, 3), noesis.RPGEODATA_USHORT, 6, noesis.RPGEO_TRIANGLE)
        rapi.rpgSetMorphBase(-1)
    return rapi.rpgConstructModel()


def test_morphs_round_trip(clean_state, tmp_path):
    mqo.registerNoesisTypes()
    mdl = model()
    assert [(m.name, len(m.morphList)) for m in mdl.meshes] == [("morphed", 2), ("plain", 0)]
    out = str(tmp_path / "morph.mqo")
    assert exporter.exportModels([mdl], out) is not None
    models = []
    saved = rapi.this.inputName
    rapi.this.inputName = out  # the .mqx is found next to the input
    try:
        with open(out, "rb") as f:
            assert mqo.noepyLoadModel(f.read(), models) == 1
    finally:
        rapi.this.inputName = saved
    meshes = dict((m.name, m) for m in models[0].meshes)
    morphed = meshes["morphed"].morphList
    assert [sorted(set(tuple(p) for p in f.positions)) for f in morphed] == [[(0, 0, 1)], [(0, 0, 2)]]
    assert meshes["plain"].morphList == []
