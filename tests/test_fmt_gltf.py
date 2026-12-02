"""The bundled glTF Model (.gltf) and glTF Binary Model (.glb) formats (lib/plugins/fmt_gltf.py,
_gltf_write.py: openoesis' port of noesis_misc.dll's glTF loader and writer), ported from
openoesis' tests/test_fmt_gltf.py.

Fixtures in tests/data/gltf are Khronos glTF-Sample-Assets (github.com/KhronosGroup/
glTF-Sample-Assets): Box, BoxTextured, BoxAnimated, AnimatedMorphCube, RiggedSimple,
SimpleSparseAccessor, TextureSettingsTest. CesiumMan (430 KB) is downloaded once per session
and those tests are skipped when offline.
"""
import json
import os
import struct
import subprocess
import sys
import urllib.request

import numpy as np
import pytest

import noesis
import rapi
from inc_noesis import NoeBone, NoeMat43, NoeModel
import exporter
from NoesisApplication import NoesisApplication
from openoesis import model

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "gltf")
LIB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib")
state = noesis.this  # openoesis' state: invokedOptions; handlers are noesis.this.plugins


@pytest.fixture
def image_plugins(clean_state):
    """openoesis registers its bundled image plugins here; noesis_py reads and writes PNG with
    its built-in image readers when no image handler is registered."""
    return clean_state


class app:
    """openoesis' app.loadFile / exportModels on noesis_py's loader and exporter."""

    @staticmethod
    def loadFile(path):
        a = NoesisApplication()
        handler = a.loadFile(path, preview=False)
        return handler, a.models, a.textures

    exportModels = staticmethod(exporter.exportModels)
CESIUM_URL = "https://raw.githubusercontent.com/KhronosGroup/glTF-Sample-Assets/main/Models/CesiumMan/glTF-Binary/CesiumMan.glb"


@pytest.fixture(autouse=True)
def gltf(image_plugins):
    import fmt_gltf

    fmt_gltf.registerNoesisTypes()
    yield fmt_gltf


@pytest.fixture
def opts():
    """Set Noesis options for the load/write, like -name [arg] on the command line."""
    def set_(**kw):
        for k, v in kw.items():
            state.invokedOptions["-gltf" + k] = None if v is True else str(v)
    return set_


def load(path):
    handler, models, _ = app.loadFile(path)
    assert handler is not None and len(models) == 1
    return handler, models[0]


def glbJson(path):
    data = open(path, "rb").read()
    n = struct.unpack_from("<I", data, 12)[0]
    return json.loads(data[20:20 + n]), data


def gltfAccessor(doc, bins, i):
    """Float/int array of a glTF accessor, read the standard way (for expectations)."""
    a = doc["accessors"][i]
    bv = doc["bufferViews"][a["bufferView"]]
    comps = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}[a["type"]]
    dt = {5126: "<f4", 5123: "<u2", 5121: "u1", 5125: "<u4"}[a["componentType"]]
    off = bv.get("byteOffset", 0) + a.get("byteOffset", 0)
    stride = bv.get("byteStride", np.dtype(dt).itemsize * comps)
    buf = bins[bv["buffer"]]
    rows = [np.frombuffer(buf, dt, comps, off + k * stride) for k in range(a["count"])]
    return np.array(rows, dtype=np.float64)


def glMat(m16):
    return np.array(m16, np.float64).reshape(4, 4).T  # column-major


def trsMat(node):
    if "matrix" in node:
        return glMat(node["matrix"])
    x, y, z, w = node.get("rotation", (0, 0, 0, 1))
    r = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
                  [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
                  [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)]])
    m = np.eye(4)
    m[:3, :3] = r * np.array(node.get("scale", (1, 1, 1)))[None, :]
    m[:3, 3] = node.get("translation", (0, 0, 0))
    return m


def worlds(doc):
    nodes = doc["nodes"]
    parent = {c: i for i, n in enumerate(nodes) for c in n.get("children", [])}
    out = {}

    def w(i):
        if i not in out:
            out[i] = trsMat(nodes[i]) if i not in parent else w(parent[i]) @ trsMat(nodes[i])
        return out[i]
    for i in range(len(nodes)):
        w(i)
    return out


def apply(m, p):
    return p @ m[:3, :3].T + m[:3, 3]


def boneMat(bone):
    """A NoeBone's matrix as a column-convention 4x4 (Noesis applies m[0..2] as the first row)."""
    m = np.eye(4)
    rows = bone.getMatrix().mat43
    m[:3, :3] = np.array([tuple(rows[r]) for r in range(3)])
    m[:3, 3] = tuple(rows[3])
    return m


@pytest.fixture(scope="session")
def cesium(tmp_path_factory):
    cache = os.path.join(os.path.expanduser("~"), ".cache", "openoesis", "CesiumMan.glb")
    if not os.path.isfile(cache):
        try:
            data = urllib.request.urlopen(CESIUM_URL, timeout=20).read()
        except Exception:
            pytest.skip("CesiumMan.glb not available offline")
        os.makedirs(os.path.dirname(cache), exist_ok=True)
        with open(cache, "wb") as f:
            f.write(data)
    return cache


# --- registration and type checks

def test_registers_types_and_options(gltf):
    names = {h.name: h for h in state.plugins}
    g, b = names["glTF Model"], names["glTF Binary Model"]
    assert g.extensions == [".gltf"] and b.extensions == [".glb"]
    assert g.typeCheck and g.loadModel and g.writeModel and g.writeAnim
    assert g.exportOptions == "-notex_internal -convertlegacylm"
    assert b.writeModel is not None  # openoesis extension, Noesis' .glb type is read-only
    opts = {o.name: o.flags for o in g.options}
    assert len(opts) == 20 and "-gltfnoopenoesis" in opts  # 19 of Noesis', one openoesis extension
    wantArg = {n for n, f in opts.items() if f & noesis.OPTFLAG_WANTARG}
    assert wantArg == {"-gltfscene", "-gltfanimrate", "-gltfmeshgroup"}


def test_type_checks(gltf):
    assert gltf.gltfCheckType(b'{"asset": {"version": "2.0"}}') == 1
    assert gltf.gltfCheckType(b'{"scenes": []}') == 0
    assert gltf.gltfCheckType(b"not json") == 0
    glb = open(os.path.join(DATA, "Box.glb"), "rb").read()
    assert gltf.glbCheckType(glb) == 1
    assert gltf.glbCheckType(b"glTF" + glb[4:8].replace(b"\x02", b"\x03") + glb[8:]) == 0
    assert gltf.glbCheckType(b"xxxx" + glb[4:]) == 0
    assert gltf.glbCheckType(glb[:20]) == 0


# --- loading

def test_box_nodes_become_bones_and_place_the_mesh(gltf):
    handler, mdl = load(os.path.join(DATA, "Box.gltf"))
    assert handler.name == "glTF Model"
    doc = json.load(open(os.path.join(DATA, "Box.gltf")))
    bins = [open(os.path.join(DATA, "Box0.bin"), "rb").read()]
    assert [b.name for b in mdl.bones] == ["node_unnamed_0000", "node_unnamed_0001"]
    assert mdl.bones[1].parentIndex == 0 and mdl.bones[0].parentIndex == -1
    w = worlds(doc)
    assert np.allclose(boneMat(mdl.bones[0]), w[0], atol=1e-6)
    a = model.meshArrays(mdl.meshes[0])
    raw = gltfAccessor(doc, bins, doc["meshes"][0]["primitives"][0]["attributes"]["POSITION"])
    assert len(a["positions"]) == 24 and len(a["triangles"]) == 36
    assert np.allclose(a["positions"], apply(w[1], raw), atol=1e-6)
    # unskinned mesh nodes are weighted to their node's bone
    assert set(a["boneIndices"][:, 0].tolist()) == {1} and np.all(a["boneWeights"][:, 0] == 1.0)
    mat = mdl.modelMats.matList[0]
    assert mat.name == "Red"
    assert mdl.meshes[0].matName == "Red"
    assert np.allclose(tuple(mat.diffuseColor), (0.8, 0.0, 0.0, 1.0))
    assert mat.flags == 0x408000  # PBR_SPEC | ALBEDOENERGYCON; metallicFactor 0: not PBR_METAL
    assert np.allclose(tuple(mat.specularColor)[:3], 0.04)
    assert mat.flags2 == 0x4


def test_glb_matches_gltf(gltf):
    _, a = load(os.path.join(DATA, "Box.gltf"))
    _, b = load(os.path.join(DATA, "Box.glb"))
    pa, pb = model.meshArrays(a.meshes[0]), model.meshArrays(b.meshes[0])
    assert np.array_equal(pa["positions"], pb["positions"])
    assert np.array_equal(pa["normals"], pb["normals"])


def test_embedded_texture_and_sampler(gltf):
    _, mdl = load(os.path.join(DATA, "BoxTextured.glb"))
    tex = mdl.modelMats.texList
    assert len(tex) == 1 and tex[0].name == "texture_000" and (tex[0].width, tex[0].height) == (256, 256)
    assert tex[0].flags & noesis.NTEXFLAG_WRAP_SEP_ST
    assert mdl.modelMats.matList[0].texName == "texture_000"
    uvs = model.meshArrays(mdl.meshes[0])["uvs"]
    assert uvs is not None and uvs.min() >= 0.0 and uvs.max() <= 6.0


def test_texture_settings_sampler_flags(gltf):
    _, mdl = load(os.path.join(DATA, "TextureSettingsTest.glb"))
    doc, _ = glbJson(os.path.join(DATA, "TextureSettingsTest.glb"))
    assert len(mdl.meshes) == 10
    for t, tj in enumerate(doc["textures"]):
        s = doc["samplers"][tj["sampler"]]
        flags = mdl.modelMats.texList[t].flags
        assert bool(flags & noesis.NTEXFLAG_WRAP_CLAMP) == (s.get("wrapS") == 33071)
        assert bool(flags & noesis.NTEXFLAG_WRAP_MIRROR_REPEAT) == (s.get("wrapS") == 33648)
        assert bool(flags & noesis.NTEXFLAG_WRAP_T_CLAMP) == (s.get("wrapT") == 33071)
        assert bool(flags & noesis.NTEXFLAG_FILTER_NEAREST) == (s.get("magFilter") == 9728)


def test_skinned_mesh_is_moved_into_the_node_pose(gltf):
    path = os.path.join(DATA, "RiggedSimple.glb")
    _, mdl = load(path)
    doc, data = glbJson(path)
    bins = [data[28 + struct.unpack_from("<I", data, 12)[0]:]]
    assert [b.name for b in mdl.bones] == ["Z_UP", "Armature", "Cylinder", "Bone", "Bone.001"]
    w = worlds(doc)
    for i, b in enumerate(mdl.bones):
        assert np.allclose(boneMat(b), w[i], atol=1e-5)
    prim = doc["meshes"][0]["primitives"][0]
    pos = gltfAccessor(doc, bins, prim["attributes"]["POSITION"])
    joints = gltfAccessor(doc, bins, prim["attributes"]["JOINTS_0"]).astype(int)
    weights = gltfAccessor(doc, bins, prim["attributes"]["WEIGHTS_0"])
    skin = doc["skins"][0]
    ibm = gltfAccessor(doc, bins, skin["inverseBindMatrices"])
    mats = [w[j] @ glMat(ibm[k]) for k, j in enumerate(skin["joints"])]
    weights = weights / weights.sum(axis=1)[:, None]
    expect = np.zeros_like(pos)
    for k in range(4):
        for j in range(len(mats)):
            sel = joints[:, k] == j
            expect[sel] += apply(mats[j], pos[sel]) * weights[sel, k:k + 1]
    a = model.meshArrays(mdl.meshes[0])
    order = np.lexsort(np.round(a["positions"], 4).T)
    order2 = np.lexsort(np.round(expect, 4).T)
    assert len(a["positions"]) == len(pos)
    assert np.allclose(a["positions"][order], expect[order2], atol=1e-4)
    # the skin's joints map through the bone map to bones 3 and 4
    assert set(a["boneIndices"].ravel().tolist()) <= {3, 4}


def test_animation_becomes_keyframed_anim(gltf):
    _, mdl = load(os.path.join(DATA, "RiggedSimple.glb"))
    anim = mdl.anims[0]
    assert anim.name == "animation_000" and anim.frameRate == 30.0
    assert anim.flags == noesis.KFANIMFLAG_PLUSONE | noesis.KFANIMFLAG_ROUNDUP
    kb = {k.boneIndex: k for k in anim.kfBones}
    assert set(kb) == {4}  # all channels target Bone.001
    assert len(kb[4].translationKeys) == 50 and kb[4].scaleType == noesis.NOEKF_SCALE_VECTOR_3
    q = kb[4].rotationKeys[0].value
    assert abs(sum(v * v for v in q) - 1.0) < 1e-4
    assert rapi.this.previewOptions.get("setAnimSpeed") == "30.0"


def test_anim_rate_option(gltf, opts):
    opts(animrate=60)
    _, mdl = load(os.path.join(DATA, "RiggedSimple.glb"))
    assert mdl.anims[0].frameRate == 60.0


def test_morph_targets_only_with_option(gltf, opts):
    _, mdl = load(os.path.join(DATA, "AnimatedMorphCube.glb"))
    assert len(model.meshArrays(mdl.meshes[0])["positions"]) == 24 and mdl.meshes[0].morphList == []
    opts(morphs=True)
    _, mdl = load(os.path.join(DATA, "AnimatedMorphCube.glb"))
    assert len(mdl.meshes[0].morphList) == 2
    assert len(mdl.meshes[0].morphList[0].positions) == 24


def test_morph_targets_are_displacements(gltf, opts):
    # glTF morph targets hold offsets from the mesh: the frames are the mesh moved by them
    # (Noesis feeds the offsets as positions, collapsing the frames towards the origin)
    path = os.path.join(DATA, "AnimatedMorphCube.glb")
    doc, data = glbJson(path)
    n = struct.unpack_from("<I", data, 12)[0]
    bins = [data[20 + n + 8:]]
    targets = doc["meshes"][0]["primitives"][0]["targets"]
    opts(morphs=True)
    _, mdl = load(path)
    mesh = mdl.meshes[0]
    base = model.meshArrays(mesh)["positions"]
    for frame, target in zip(mesh.morphList, targets):
        moved = np.array([v.vec3 for v in frame.positions]) - base
        delta = gltfAccessor(doc, bins, target["POSITION"])
        # the node scales by 100 (and rotates); the commit may reorder vertices
        assert np.allclose(np.sort(np.linalg.norm(moved, axis=1)), np.sort(np.linalg.norm(delta, axis=1)) * 100, atol=1e-4)
        assert len(frame.normals) == 24
        assert np.allclose(np.linalg.norm([v.vec3 for v in frame.normals], axis=1), 1.0, atol=1e-5)


def test_sparse_accessor(gltf):
    path = os.path.join(DATA, "SimpleSparseAccessor.gltf")
    _, mdl = load(path)
    p = model.meshArrays(mdl.meshes[0])["positions"]
    assert len(p) == 14
    assert p[:, 1].max() > 1.5  # the sparse values lift some vertices


def test_skrefn_and_keepmeshnodes(gltf, opts):
    opts(skrefn=True)
    _, mdl = load(os.path.join(DATA, "RiggedSimple.glb"))
    assert [b.name for b in mdl.bones] == ["Z_UP", "Armature", "Bone", "Bone.001"]


def test_norgdwgt_and_mirror(gltf, opts):
    _, ref = load(os.path.join(DATA, "Box.gltf"))
    opts(norgdwgt=True, mirror=True)
    _, mdl = load(os.path.join(DATA, "Box.gltf"))
    a, r = model.meshArrays(mdl.meshes[0]), model.meshArrays(ref.meshes[0])
    assert a["boneIndices"] is None
    assert np.allclose(np.sort(a["positions"][:, 0]), np.sort(-r["positions"][:, 0]))


def test_keepbind_uses_inverse_bind_matrices(gltf, opts):
    path = os.path.join(DATA, "RiggedSimple.glb")
    doc, data = glbJson(path)
    bins = [data[28 + struct.unpack_from("<I", data, 12)[0]:]]
    opts(keepbind=True)
    _, mdl = load(path)
    ibm = gltfAccessor(doc, bins, doc["skins"][0]["inverseBindMatrices"])
    assert np.allclose(boneMat(mdl.bones[3]), np.linalg.inv(glMat(ibm[0])), atol=1e-5)
    raw = gltfAccessor(doc, bins, doc["meshes"][0]["primitives"][0]["attributes"]["POSITION"])
    p = model.meshArrays(mdl.meshes[0])["positions"]
    assert np.allclose(np.sort(p[:, 2]), np.sort(raw[:, 2]), atol=1e-5)


def scenesDoc(tmp_path, **extra):
    """Two scenes over two triangle meshes; scene 1 shows mesh 1 only."""
    tri = struct.pack("<9f", 0, 0, 0, 1, 0, 0, 0, 1, 0)
    import base64
    uri = "data:application/octet-stream;base64," + base64.b64encode(tri).decode()
    doc = {"asset": {"version": "2.0"}, "scene": 0,
           "scenes": [{"nodes": [0]}, {"nodes": [1]}],
           "nodes": [{"mesh": 0, "name": "a"}, {"mesh": 1, "name": "b", "translation": [5, 0, 0]}],
           "meshes": [{"name": "m0", "primitives": [{"attributes": {"POSITION": 0}}]},
                      {"name": "m1", "primitives": [{"attributes": {"POSITION": 0}}]}],
           "accessors": [{"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3"}],
           "bufferViews": [{"buffer": 0, "byteLength": 36}],
           "buffers": [{"byteLength": 36, "uri": uri}]}
    doc.update(extra)
    path = tmp_path / "scenes.gltf"
    path.write_text(json.dumps(doc))
    return str(path)


def test_scene_option_and_unreferenced_meshes(gltf, opts, tmp_path):
    path = scenesDoc(tmp_path)
    _, mdl = load(path)
    assert [b.name for b in mdl.bones] == ["a"] and mdl.meshes[0].name == "m0"
    opts(scene=1)
    _, mdl = load(path)
    assert [b.name for b in mdl.bones] == ["b"]
    assert model.meshArrays(mdl.meshes[0])["positions"][:, 0].min() == 5.0
    state.invokedOptions.clear()
    opts(drawunref=True)
    _, mdl = load(path)
    assert sorted(m.name for m in mdl.meshes) == ["m0", "m1"]


def test_scene_index_out_of_range(gltf, opts, tmp_path):
    opts(scene=7)
    handler, models, _ = app.loadFile(scenesDoc(tmp_path))
    assert models == []


# --- writing

def export(mdl, path):
    assert app.exportModels([mdl], str(path)) is not None


def test_write_layout_of_a_triangle(gltf, tmp_path, opts):
    opts(noopenoesis=True)  # Noesis' output
    rapi.rpgCreateContext()
    rapi.rpgSetName("tri")
    rapi.rpgSetMaterial("mat")
    rapi.rpgBindPositionBuffer(struct.pack("<9f", 0, 0, 0, 1, 0, 0, 0, 0.5, 0), noesis.RPGEODATA_FLOAT, 12)
    rapi.rpgCommitTriangles(None, noesis.RPGEODATA_INT, 3, noesis.RPGEO_TRIANGLE, 1)
    export(rapi.rpgConstructModel(), tmp_path / "tri.gltf")
    text = (tmp_path / "tri.gltf").read_text()
    assert text.startswith('{\n    "asset": {\n        "generator": "Noesis",\n        "version": "2.0"\n    },\n'
                           '    "scene": 0,\n    "scenes": [\n        {\n            "nodes": [\n                0\n')
    assert '"name": "tri_noesis_meshnode_0000",' in text
    assert '                0.5,\n' in text and '"metallicFactor": 0.0\n' in text
    doc = json.loads(text)
    assert list(doc) == ["asset", "scene", "scenes", "nodes", "meshes", "materials", "accessors", "bufferViews", "buffers"]
    assert doc["bufferViews"] == [
        {"buffer": 0, "byteOffset": 0, "byteLength": 8, "target": 34963},
        {"buffer": 0, "byteOffset": 8, "byteLength": 36, "byteStride": 12, "target": 34962}]
    assert doc["accessors"][0] == {"bufferView": 0, "byteOffset": 0, "componentType": 5123, "count": 3,
                                   "max": [2], "min": [0], "type": "SCALAR"}
    assert doc["accessors"][1]["max"] == [1.0, 0.5, 0.0]
    assert doc["buffers"] == [{"byteLength": 44, "uri": "tri0.bin"}]
    assert os.path.getsize(tmp_path / "tri0.bin") == 44


def test_gltf_round_trip_box(gltf, tmp_path):
    _, src = load(os.path.join(DATA, "Box.gltf"))
    export(src, tmp_path / "out.gltf")
    doc = json.load(open(tmp_path / "out.gltf"))
    assert doc["nodes"][0]["name"] == "Mesh_noesis_meshnode_0000" and doc["nodes"][0]["skin"] == 0
    # joints in order of first use by a weight slot; the padding slots of the four flat weights
    # (bone 0, weight 0) count too
    assert doc["skins"][0]["joints"] == [2, 1] and doc["scenes"][0]["nodes"] == [0, 1]
    _, back = load(str(tmp_path / "out.gltf"))
    # mesh nodes are not bones on import
    assert [b.name for b in back.bones] == ["node_unnamed_0000", "node_unnamed_0001"]
    a, b = model.meshArrays(src.meshes[0]), model.meshArrays(back.meshes[0])
    assert np.allclose(a["positions"], b["positions"], atol=1e-5)
    assert np.allclose(a["normals"], b["normals"], atol=1e-5)
    assert back.modelMats.matList[0].name == "Red"
    assert np.allclose(tuple(back.modelMats.matList[0].diffuseColor), (0.8, 0.0, 0.0, 1.0))


def test_keepmeshnodes_reads_back_mesh_nodes(gltf, opts, tmp_path):
    _, src = load(os.path.join(DATA, "Box.gltf"))
    export(src, tmp_path / "out.gltf")
    opts(keepmeshnodes=True)
    _, back = load(str(tmp_path / "out.gltf"))
    assert back.bones[0].name == "Mesh_noesis_meshnode_0000"


def test_round_trip_texture_and_animation(gltf, tmp_path, opts):
    _, src = load(os.path.join(DATA, "BoxTextured.glb"))
    export(src, tmp_path / "tex.gltf")
    _, back = load(str(tmp_path / "tex.gltf"))
    assert back.modelMats.texList[0].name == "texture_000"  # kept by OPENOESIS_material
    opts(noopenoesis=True)
    export(src, tmp_path / "tex.gltf")
    doc = json.load(open(tmp_path / "tex.gltf"))
    assert doc["images"] == [{"uri": "tex0_tex00.png"}] and os.path.isfile(tmp_path / "tex0_tex00.png")
    assert doc["textures"] == [{"sampler": 0, "source": 0}]
    assert doc["samplers"] == [{"magFilter": 9729, "minFilter": 9729, "wrapS": 10497, "wrapT": 10497}]
    _, back = load(str(tmp_path / "tex.gltf"))
    assert back.modelMats.texList[0].name == "tex0_tex00.png"

    _, src = load(os.path.join(DATA, "RiggedSimple.glb"))
    export(src, tmp_path / "anim.gltf")
    doc = json.load(open(tmp_path / "anim.gltf"))
    anim = doc["animations"][0]
    assert anim["name"] == "animation_000"
    assert {c["target"]["path"] for c in anim["channels"]} <= {"translation", "rotation", "scale"}
    assert all(s["interpolation"] == "LINEAR" for s in anim["samplers"])
    bvs = doc["bufferViews"]
    assert [v.get("target") for v in bvs][-2:] == [None, None]  # skin data, then animation data
    _, back = load(str(tmp_path / "anim.gltf"))
    assert len(back.bones) == 5 and len(back.anims) == 1
    a, b = model.meshArrays(src.meshes[0]), model.meshArrays(back.meshes[0])
    assert np.allclose(np.sort(a["positions"], axis=0), np.sort(b["positions"], axis=0), atol=1e-4)


def test_scalar_scale_keys_write(gltf, tmp_path):
    # NOEKF_SCALE_SCALAR_1 keys are plain floats (plugins hide bones with scale 0)
    from inc_noesis import NoeKeyFramedAnim, NoeKeyFramedBone, NoeKeyFramedValue

    _, src = load(os.path.join(DATA, "RiggedSimple.glb"))
    kb = NoeKeyFramedBone(1)
    kb.setScale([NoeKeyFramedValue(0.0, 1.0), NoeKeyFramedValue(1.0, 0.0)], noesis.NOEKF_SCALE_SCALAR_1)
    src.setAnims([NoeKeyFramedAnim("hide", src.bones, [kb], 30.0)])
    export(src, tmp_path / "hide.gltf")
    doc = json.load(open(tmp_path / "hide.gltf"))
    bins = {0: open(tmp_path / "hide0.bin", "rb").read()}
    anim = doc["animations"][0]
    scale = [c for c in anim["channels"] if c["target"]["path"] == "scale"]
    assert scale
    out = gltfAccessor(doc, bins, anim["samplers"][scale[0]["sampler"]]["output"])
    # uniform, from 1 down towards 0 (sampled per frame, so the last sample is one frame early)
    assert np.allclose(out, out[:, :1], atol=1e-6)
    assert np.allclose(out[0], 1.0) and out[-1, 0] < 0.05 and np.all(np.diff(out[:, 0]) <= 1e-6)


def test_channel_reduction_option(gltf, opts, tmp_path):
    _, src = load(os.path.join(DATA, "RiggedSimple.glb"))
    export(src, tmp_path / "red.gltf")
    reduced = json.load(open(tmp_path / "red.gltf"))
    opts(noared=True)
    export(src, tmp_path / "full.gltf")
    full = json.load(open(tmp_path / "full.gltf"))
    count = lambda d: sum(d["accessors"][s["input"]]["count"] for s in d["animations"][0]["samplers"])
    assert count(full) > count(reduced)
    assert len(full["animations"][0]["channels"]) == 3 * 5


def test_meshgroup_option(gltf, opts, tmp_path):
    _, src = load(os.path.join(DATA, "BoxAnimated.glb"))
    export(src, tmp_path / "a.gltf")
    assert len(json.load(open(tmp_path / "a.gltf"))["meshes"]) == 2
    opts(meshgroup=2)
    export(src, tmp_path / "b.gltf")
    doc = json.load(open(tmp_path / "b.gltf"))
    assert [m["name"] for m in doc["meshes"]] == ["meshes"] and len(doc["meshes"][0]["primitives"]) == 2


def test_writes_extension_flags(gltf, tmp_path, opts):
    _, src = load(os.path.join(DATA, "Box.gltf"))
    mat = src.modelMats.matList[0]
    mat.setFlags(mat.flags | 0x40)  # NMATFLAG_SORT01 -> sortHint 1
    export(src, tmp_path / "e.gltf")
    doc = json.load(open(tmp_path / "e.gltf"))
    assert doc["materials"][0]["extensions"]["NOESIS_extendedInformation"] == {"sortHint": 1}
    assert "NOESIS_extendedInformation" in doc["extensionsUsed"]
    opts(nonoeex=True)
    export(src, tmp_path / "f.gltf")
    doc = json.load(open(tmp_path / "f.gltf"))
    assert "NOESIS_extendedInformation" not in json.dumps(doc)


def test_writes_want_left_handed(gltf, tmp_path, opts):
    """Noesis_GetLeftHandedPreference (setPreviewOption("swapHandedness") or the host's "Flip
    handedness") marks the scene wantLeftHanded."""
    _, src = load(os.path.join(DATA, "Box.gltf"))
    export(src, tmp_path / "r.gltf")
    assert "wantLeftHanded" not in json.dumps(json.load(open(tmp_path / "r.gltf")))
    rapi.setPreviewOption("swapHandedness", "1")
    try:
        export(src, tmp_path / "l.gltf")
    finally:
        rapi.this.previewOptions.pop("swapHandedness", None)
    doc = json.load(open(tmp_path / "l.gltf"))
    assert doc["scenes"][0]["extensions"]["NOESIS_extendedInformation"] == {"wantLeftHanded": True}


def test_writer_takes_blend_modes_as_gl_names(gltf, tmp_path, opts):
    # setBlendMode documents GL names; NoesisPython turns them into the engine's NOEBLEND_* values
    opts(noopenoesis=True)  # Noesis' alphaMode choice
    _, src = load(os.path.join(DATA, "Box.gltf"))
    for blend in (("GL_SRC_ALPHA", "gl_one_minus_src_alpha"), (noesis.NOEBLEND_SRC_ALPHA, noesis.NOEBLEND_ONE_MINUS_SRC_ALPHA)):
        src.modelMats.matList[0].setBlendMode(*blend)
        export(src, tmp_path / "b.gltf")
        assert json.load(open(tmp_path / "b.gltf"))["materials"][0]["alphaMode"] == "BLEND"
    src.modelMats.matList[0].setBlendMode("GL_ONE", "GL_ONE")
    export(src, tmp_path / "b.gltf")
    assert "alphaMode" not in json.load(open(tmp_path / "b.gltf"))["materials"][0]


# --- .glb writing (openoesis extension)

def test_glb_write_container_and_round_trip(gltf, tmp_path):
    _, src = load(os.path.join(DATA, "BoxTextured.glb"))
    export(src, tmp_path / "out.glb")
    data = open(tmp_path / "out.glb", "rb").read()
    magic, version, length = struct.unpack_from("<3I", data)
    assert (magic, version, length) == (0x46546C67, 2, len(data))
    jlen, jtype = struct.unpack_from("<2I", data, 12)
    assert jtype == 0x4E4F534A and jlen % 4 == 0
    blen, btype = struct.unpack_from("<2I", data, 20 + jlen)
    assert btype == 0x004E4942 and blen % 4 == 0 and 28 + jlen + blen == len(data)
    doc = json.loads(data[20:20 + jlen])
    assert "uri" not in doc["buffers"][0]
    assert doc["images"][0]["mimeType"] == "image/png" and "bufferView" in doc["images"][0]
    assert not os.path.exists(tmp_path / "out0.bin")
    _, back = load(str(tmp_path / "out.glb"))
    a, b = model.meshArrays(src.meshes[0]), model.meshArrays(back.meshes[0])
    assert np.allclose(a["positions"], b["positions"], atol=1e-5)
    assert np.allclose(a["uvs"], b["uvs"], atol=1e-6)
    t = back.modelMats.texList[0]
    assert (t.width, t.height) == (256, 256)
    # the embedded image is what the bundled PNG writer (the engine's writer) makes of the pixels
    view = doc["bufferViews"][doc["images"][0]["bufferView"]]
    png = data[28 + jlen + view.get("byteOffset", 0):][:view["byteLength"]]
    src = src.modelMats.texList[0]
    expect = bytes(rapi.imageWritePNGBuffer(rapi.imageGetTexRGBA(src), src.width, src.height))
    assert png[:len(expect)] == expect


# --- command line

def cli(*args):
    environ = dict(os.environ, PYTHONPATH=os.pathsep.join(sys.path))
    return subprocess.run([sys.executable, os.path.join(LIB, "NoesisApplication.py")] + [str(a) for a in args],
                          capture_output=True, text=True, env=environ, timeout=120, stdin=subprocess.DEVNULL)


def test_cli_info_and_convert(tmp_path):
    # noesis_py has no --info: a conversion's load line names the handler
    out = cli(os.path.join(DATA, "RiggedSimple.glb"), "-o", tmp_path / "r.glb")
    assert "Loading " in out.stdout and " with 'glTF Binary Model'" in out.stdout, out.stdout + out.stderr
    target = tmp_path / "y.gltf"
    out = cli(os.path.join(DATA, "Box.glb"), "-o", target, "-gltfmeshgroup", "0")
    assert "Wrote " in out.stdout and " with 'glTF Model'" in out.stdout, out.stdout + out.stderr
    assert os.path.isfile(target) and os.path.isfile(tmp_path / "y0.bin")


# --- CesiumMan (downloaded)

def test_cesium_man(gltf, cesium, tmp_path):
    _, mdl = load(cesium)
    a = model.meshArrays(mdl.meshes[0])
    assert len(a["positions"]) == 3273 and len(a["triangles"]) == 4672 * 3
    assert len(mdl.bones) == 22 and len(mdl.anims) == 1
    lo, hi = a["positions"].min(axis=0), a["positions"].max(axis=0)
    assert abs(hi[1] - 1.5) < 0.05 and abs(lo[1]) < 0.01  # standing, Y up after the Z_UP node
    export(mdl, tmp_path / "c.gltf")
    _, back = load(str(tmp_path / "c.gltf"))
    b = model.meshArrays(back.meshes[0])
    assert np.allclose(np.sort(a["positions"], axis=0), np.sort(b["positions"], axis=0), atol=1e-4)
    assert len(back.anims) == 1


def test_vectorized_animation_sampling_matches_per_frame_sampling(gltf):
    """_animFrames samples whole tracks at once; it must give what sampling every frame with
    _sampleKeys, noesis.quatSLerp and Math_QuatToMat gives."""
    import _gltf_write as W
    import fmt_gltf as G
    from inc_noesis import NoeBone, NoeKeyFramedAnim, NoeKeyFramedBone, NoeKeyFramedValue, NoeMat43, NoeQuat, NoeVec3

    rng = np.random.default_rng(7)

    def quat():
        q = rng.normal(size=4)
        return NoeQuat(tuple(q / np.linalg.norm(q)))

    bones = [NoeBone(0, "root", NoeMat43()), NoeBone(1, "a", NoeMat43(), None, 0), NoeBone(2, "b", NoeMat43(), None, 1)]
    for rate in (30.0, 1.0):
        kbs = []
        for b in range(3):
            kb = NoeKeyFramedBone(b)
            times = np.sort(rng.uniform(0, 4, 12))
            times[5] = times[4]  # a duplicate key time
            kb.setRotation([NoeKeyFramedValue(float(t), quat()) for t in times])
            kb.setTranslation([NoeKeyFramedValue(float(t), NoeVec3(tuple(rng.normal(size=3)))) for t in times[::2]])
            if b == 1:
                kb.setScale([NoeKeyFramedValue(float(t), float(rng.uniform(0, 2))) for t in times[::3]],
                            noesis.NOEKF_SCALE_SCALAR_1)
            kbs.append(kb)
        anim = NoeKeyFramedAnim("r", bones, kbs, rate)
        got = W._animFrames(anim, bones)
        # the per-frame reference: the writer's sampling before it was vectorized
        times = [k.time for kb in kbs for keys in (kb.rotationKeys, kb.translationKeys, kb.scaleKeys) for k in keys]
        t0 = min(times)
        for f in range(0, got.shape[0], 7):
            t = t0 + f / rate
            for kb in kbs:
                m = list(G._quatToMat(W._sampleKeys(kb.rotationKeys, t, True), 0)[:9]) + [0.0] * 3
                sc = W._sampleKeys(kb.scaleKeys, t, False) if kb.scaleKeys else [1.0, 1.0, 1.0]
                sc = sc * 3 if len(sc) == 1 else sc
                for r in range(3):
                    for c in range(3):
                        m[r * 3 + c] *= sc[r]
                m[9:12] = W._sampleKeys(kb.translationKeys, t, False)[:3]
                assert np.allclose(got[f, kb.boneIndex], m, atol=2e-5), (rate, f, kb.boneIndex)


def test_vectorized_rotation_key_conversion_is_exact(gltf):
    """_glQuats converts all of a channel's rotation keys at once; it must give exactly what
    _glQuat (Math_QuatToMat transposed + Math_MatToQuat) gives for each key."""
    import fmt_gltf as G

    rng = np.random.default_rng(3)
    q = rng.normal(size=(2000, 4))
    q /= np.linalg.norm(q, axis=1)[:, None]
    edge = [[0, 0, 0, 1], [1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, -1],
            [0.7071068, 0, 0, 0.7071068], [0, 0, 0, 0]]
    q = np.vstack([edge, q])
    new = G._glQuats(q)
    old = np.array([G._glQuat(tuple(v)) for v in q], np.float32)
    assert np.array_equal(new, old, equal_nan=True)


# --- OPENOESIS_material (openoesis extension)

EXPRS = ["vpos_x", "vpos_y", "vpos_z", "vnrm_x", "vnrm_y", "vnrm_z", "vuv_u", "vuv_v", "vclr_r", "vclr_g",
         "vclr_b", "vclr_a", "diffuse_r", "diffuse_g", "diffuse_b", "diffuse_a", "specular_r", "specular_g",
         "specular_b", "specular_exp", "uvtrans_x", "uvtrans_y", "uvtrans_z", "uvrot_x", "uvrot_y", "uvrot_z",
         "texidx", "normaltexidx", "speculartexidx"]


def richModel():
    """Two quads (the second with lightmap uvs and a lightmap material) and materials that set
    every NoeMaterial attribute, a pass chain, textures of several kinds."""
    from inc_noesis import NoeMat44, NoeMaterial, NoeModelMaterials, NoeTexture, NoeVec3, NoeVec4

    rapi.rpgCreateContext()
    quad = struct.pack("<12f", 0, 0, 0, 1, 0, 0, 1, 1, 0, 0, 1, 0)
    uvs = struct.pack("<8f", 0, 0, 1, 0, 1, 1, 0, 1)
    idx = struct.pack("<6i", 0, 1, 2, 0, 2, 3)
    for name, mat, lm in (("body", "glow", ""), ("stage", "floor", "floor_lm")):
        rapi.rpgSetName(name)
        rapi.rpgSetMaterial(mat)
        if lm:
            rapi.rpgSetLightmap(lm)
            rapi.rpgBindUV2Buffer(uvs, noesis.RPGEODATA_FLOAT, 8)
        rapi.rpgBindPositionBuffer(quad, noesis.RPGEODATA_FLOAT, 12)
        rapi.rpgBindUV1Buffer(uvs, noesis.RPGEODATA_FLOAT, 8)
        rapi.rpgCommitTriangles(idx, noesis.RPGEODATA_INT, 6, noesis.RPGEO_TRIANGLE, 1)
        rapi.rpgClearBufferBinds()
    mdl = rapi.rpgConstructModel()

    rgba = bytes(range(256)) + bytes(84)  # 8x8 RGBA32 and its mips
    diffuse = NoeTexture("flare.dds", 8, 8, rgba, noesis.NOESISTEX_RGBA32)
    diffuse.setFlags(noesis.NTEXFLAG_WRAP_MIRROR_REPEAT)
    diffuse.setMipCount(4)
    normal = NoeTexture("nrm.dds", 4, 4, bytes(8), noesis.NOESISTEX_DXT1)  # stays DXT1
    normal.setFlags(noesis.NTEXFLAG_ISNORMALMAP)
    normal.setMipCount(1)
    faces = b"".join(bytes([f * 40, 255 - f * 40, 7, 255]) * 16 for f in range(6))
    cube = NoeTexture("env_cube", 4, 4, faces, noesis.NOESISTEX_RGBA32)
    cube.setFlags(noesis.NTEXFLAG_CUBEMAP)
    hdr = NoeTexture("sky.hdr", 2, 1, bytearray(8), noesis.NOESISTEX_RGBA32)
    hdr.setHDRData(bytearray(struct.pack("<6f", 1.5, 2.0, 0.25, 9.0, 0.0, 3.5)), noesis.kNHDRTF_RGB_F96, 0)
    pal = NoeTexture("pal.tga", 2, 2, bytes(16), noesis.NOESISTEX_RGBA32)
    pal.setPaletteData(bytes(range(16)), 4, bytes([0, 1, 2, 3]), 1, 0)
    pal.setFrameInfo(2, 100)
    lmTex = NoeTexture("lightmap.png", 2, 2, bytes([128] * 16), noesis.NOESISTEX_RGBA32)
    textures = [diffuse, normal, cube, hdr, pal, lmTex]

    glow = NoeMaterial("glow", "flare.dds")
    glow.setFlags(noesis.NMATFLAG_TWOSIDED | noesis.NMATFLAG_SPRITE_FACINGXY | noesis.NMATFLAG_BASICBLEND
                  | noesis.NMATFLAG_PBR_SPEC | noesis.NMATFLAG_NORMALMAP_FLIPY, 1)
    glow.setFlags2(noesis.NMATFLAG2_DECAL | noesis.NMATFLAG2_OCCL_ISLM | noesis.NMATFLAG2_ENV_FLIP_Y)
    glow.setBlendMode("GL_ONE", "GL_ONE")  # additive
    glow.setDefaultBlend(0)
    glow.setAlphaTest(0.125)
    glow.setSkipRender(0)
    glow.setNormalTexture("nrm.dds")
    glow.setSpecularTexture("flare.dds")
    glow.setOpacityTexture("pal.tga")
    glow.setBumpTexture("nrm.dds")
    glow.setEnvTexture("env_cube")
    glow.setOcclTexture("lightmap.png")
    glow.setDiffuseColor(NoeVec4([1.0, 0.5, 0.25, 0.1]))
    glow.setSpecularColor(NoeVec4([0.1, 0.2, 0.3, 64.0]))
    glow.setAmbientColor(NoeVec4([0.01, 0.02, 0.03, 0.0]))
    glow.setEnvColor(NoeVec4([0.7, 0.8, 0.9, 0.3]))
    glow.setRimLighting(NoeVec3([0.9, 0.1, 0.2]), 0.3, 2.5, 0.05, NoeVec3([0.0, 0.1, 0.0]))
    glow.setRoughness(0.35, 0.05)
    glow.setMetal(0.6, 0.02)
    glow.setAnisotropy(0.4, 1.25)
    glow.setOcclusionScale(0.75)
    glow.pbrFresnelScale = 0.9
    glow.setSpecularSwizzle(NoeMat44([NoeVec4([0, 0, 1, 0]), NoeVec4([0, 1, 0, 0]), NoeVec4([1, 0, 0, 0]),
                                      NoeVec4([0, 0, 0, 1])]))
    glow.setUserData(b"OPNTEST0", b"\x00\x01binary\xff")
    for i, e in enumerate(EXPRS):
        getattr(glow, "setExpr_" + e)("sin(time*%d)+\"q\"\\" % i)
    # a pass chain: glow -> halo (only a pass) -> floor (also in the list)
    halo = NoeMaterial("halo", "flare.dds")
    halo.setBlendMode(noesis.NOEBLEND_SRC_ALPHA, noesis.NOEBLEND_ONE)  # NOEBLEND numbers stay numbers
    halo.setFlags(noesis.NMATFLAG_SORT01)
    halo.custom = {"note": "kept", "values": (1, 2.5, None, [True])}
    floor = NoeMaterial("floor", "")
    floor.setDiffuseColor(NoeVec4([0.5, 0.5, 0.5, 1.0]))
    floor.unstorable = len  # a Python callable can't be stored
    halo.setNextPass(floor)
    glow.setNextPass(halo)
    lm = NoeMaterial("floor_lm", "lightmap.png")
    lm.setBlendMode("GL_ZERO", "GL_SRC_COLOR")
    lm.setFlags(noesis.NMATFLAG_USELMUVS)
    sky = NoeMaterial("sky", "sky.hdr")
    sky.setSkipRender(1)
    sky.setFlags(0, 1)
    mdl.setModelMaterials(NoeModelMaterials(textures, [glow, floor, lm, sky]))
    return mdl


def attrsOf(obj, seen=None):
    """Comparable form of an object's attributes (materials by name, bytes as bytes)."""
    from inc_noesis import NoeMaterial, NoeTexture

    def conv(v):
        if isinstance(v, NoeMaterial):
            return ("material", v.name)
        if isinstance(v, NoeTexture):
            return ("texture", v.name)
        if isinstance(v, (list, tuple)):
            return (type(v).__name__, [conv(x) for x in v])
        if isinstance(v, dict):
            return {k: conv(x) for k, x in v.items()}
        if isinstance(v, np.ndarray):
            return ("ndarray", v.dtype.str, v.shape, v.tobytes())
        if hasattr(v, "__dict__") and type(v).__module__ == "inc_noesis":
            return (type(v).__name__, attrsOf(v))
        return (type(v).__name__, v)
    return [(k, conv(v)) for k, v in vars(obj).items()]


@pytest.mark.parametrize("ext", [".gltf", ".glb"])
def test_openoesis_material_round_trip(gltf, tmp_path, ext):
    src = richModel()
    export(src, tmp_path / ("rich" + ext))
    doc = glbJson(tmp_path / "rich.glb")[0] if ext == ".glb" else json.load(open(tmp_path / "rich.gltf"))
    assert "OPENOESIS_material" in doc["extensionsUsed"] and "extensionsRequired" not in doc
    # the pass-only material is appended after the model's materials
    assert [m["name"] for m in doc["materials"]] == ["glow", "floor", "floor_lm", "sky", "halo"]
    assert doc["materials"][4]["extensions"]["OPENOESIS_material"]["passOnly"] is True
    assert doc["materials"][1]["extensions"]["OPENOESIS_material"]["notStored"] == {"unstorable": "builtin_function_or_method"}
    cube = doc["extensions"]["OPENOESIS_material"]["textures"][2]
    assert cube["attributes"]["name"] == "env_cube" and len(cube["cubeFaces"]) == 6
    assert all(("bufferView" if ext == ".glb" else "uri") in doc["images"][i] for i in cube["cubeFaces"])
    glow = doc["materials"][0]["extensions"]["OPENOESIS_material"]["attributes"]
    assert (glow["blendSrc"], glow["blendDst"], glow["nextPass"]) == ("GL_ONE", "GL_ONE", {"type": "material", "index": 4})

    _, back = load(str(tmp_path / ("rich" + ext)))
    sm, bm = src.modelMats, back.modelMats
    assert [m.name for m in bm.matList] == ["glow", "floor", "floor_lm", "sky"]
    for a, b in zip(sm.matList, bm.matList):
        expect = [(k, v) for k, v in attrsOf(a) if k != "unstorable"]
        assert attrsOf(b) == expect, a.name
    # the chain is made of the same objects again: halo's next pass is the listed floor
    glow2 = bm.matList[0]
    assert attrsOf(glow2.nextPass) == attrsOf(sm.matList[0].nextPass)
    assert glow2.nextPass.nextPass is bm.matList[1]
    assert [t.name for t in bm.texList] == [t.name for t in sm.texList]
    for a, b in zip(sm.texList, bm.texList):
        assert attrsOf(b) == attrsOf(a), a.name
    assert bm.texList[2].flags & noesis.NTEXFLAG_CUBEMAP and len(bm.texList[2].pixelData) == 6 * 64
    assert [(m.matName, m.lmMatName) for m in back.meshes] == [("glow", ""), ("floor", "floor_lm")]


def stripOpenoesis(doc):
    """The document without OPENOESIS_material and what only it refers to."""
    doc = json.loads(json.dumps(doc))
    doc.get("extensions", {}).pop("OPENOESIS_material", None)
    if not doc.get("extensions", True):
        del doc["extensions"]
    used = [u for u in doc.get("extensionsUsed", []) if u != "OPENOESIS_material"]
    doc["extensionsUsed"] = used
    if not used:
        del doc["extensionsUsed"]
    doc["materials"] = [m for m in doc.get("materials", [])
                        if not m.get("extensions", {}).get("OPENOESIS_material", {}).get("passOnly")]
    for o in doc.get("materials", []) + [p for m in doc.get("meshes", []) for p in m["primitives"]]:
        o.get("extensions", {}).pop("OPENOESIS_material", None)
        if "extensions" in o and not o["extensions"]:
            del o["extensions"]
    return doc


def stripKhr(ext, std):
    """Remove from `ext` what the KHR material layer adds over Noesis' document `std` (KHR_
    material extensions other than pbrSpecularGlossiness, their extensionsUsed entries, and the
    roughness given to Phong materials); returns {material index: the removed parts}."""
    removed = {}
    for i, (m, ms) in enumerate(zip(ext.get("materials", []), std.get("materials", []))):
        part = {}
        e = m.get("extensions", {})
        for k in [k for k in e if k.startswith("KHR_") and k != "KHR_materials_pbrSpecularGlossiness"]:
            part[k] = e.pop(k)
        if not e:
            m.pop("extensions", None)
        r, rs = m.get("pbrMetallicRoughness", {}), ms.get("pbrMetallicRoughness", {})
        if r.get("roughnessFactor") != rs.get("roughnessFactor"):
            part["roughnessFactor"] = r.pop("roughnessFactor", None)
            if "roughnessFactor" in rs:
                r["roughnessFactor"] = rs["roughnessFactor"]
        if m.get("emissiveFactor") != ms.get("emissiveFactor") and "emissiveFactor" in ms:
            part["emissiveFactor"] = m["emissiveFactor"]
            m["emissiveFactor"] = ms["emissiveFactor"]
        if part:
            removed[i] = part
    used = [u for u in ext.get("extensionsUsed", []) if not u.startswith("KHR_") or u == "KHR_materials_pbrSpecularGlossiness"]
    if "extensionsUsed" in ext:
        ext["extensionsUsed"] = used
    return removed


def test_openoesis_material_standard_parts(gltf, tmp_path, opts):
    """With the extension the standard document is Noesis' one with the extension added, the
    cube map faces as extra images and pddt-player's conventions for alphaMode and minFilter."""
    src = richModel()
    os.mkdir(tmp_path / "ext")
    os.mkdir(tmp_path / "std")
    export(src, tmp_path / "ext" / "m.gltf")
    opts(noopenoesis=True)
    export(src, tmp_path / "std" / "m.gltf")
    std = json.load(open(tmp_path / "std" / "m.gltf"))
    ext = stripOpenoesis(json.load(open(tmp_path / "ext" / "m.gltf")))
    assert "OPENOESIS" not in json.dumps(std)
    # the additive material with alpha test: MASK in Noesis' output, BLEND here
    assert (std["materials"][0]["alphaMode"], std["materials"][0]["alphaCutoff"]) == ("MASK", 0.125)
    assert ext["materials"][0]["alphaMode"] == "BLEND" and "alphaCutoff" not in ext["materials"][0]
    ext["materials"][0] = std["materials"][0]
    # the multiplying lightmap material: masked under the default blend in Noesis' output
    assert std["materials"][2]["alphaMode"] == "MASK" and ext["materials"][2]["alphaMode"] == "BLEND"
    ext["materials"][2] = std["materials"][2]
    # the mipmapped diffuse texture
    tex = [t for t in std["textures"] if std["images"][t["source"]]["uri"] == "m0_tex00.png"][0]
    assert std["samplers"][tex["sampler"]] == {"magFilter": 9729, "minFilter": 9729, "wrapS": 33648, "wrapT": 33648}
    assert ext["samplers"][tex["sampler"]]["minFilter"] == 9987
    ext["samplers"][tex["sampler"]]["minFilter"] = 9729
    # cube faces after Noesis' images, raw data after its buffer views
    n = len(std["images"])
    cube = json.load(open(tmp_path / "ext" / "m.gltf"))["extensions"]["OPENOESIS_material"]["textures"][2]
    assert ext["images"][n:] == [{"uri": "m0_cube02_%i.png" % f} for f in range(6)]
    assert cube["cubeFaces"] == list(range(n, n + 6))
    ext["images"] = ext["images"][:n]
    n = len(std["bufferViews"])
    assert ext["bufferViews"][:n] == std["bufferViews"]
    ext["bufferViews"] = ext["bufferViews"][:n]
    ext["buffers"][0]["byteLength"] = std["buffers"][0]["byteLength"]
    # the standard KHR material extensions added for other tools (Phong roughness, specular,
    # unlit): checked in test_khr_materials; set aside here
    khr = stripKhr(ext, std)
    assert khr
    assert ext == std
    a, b = open(tmp_path / "std" / "m0.bin", "rb").read(), open(tmp_path / "ext" / "m0.bin", "rb").read()
    assert len(b) > len(a) and b[:len(a)] == a
    for f in os.listdir(tmp_path / "std"):
        if f not in ("m.gltf", "m0.bin"):
            assert open(tmp_path / "std" / f, "rb").read() == open(tmp_path / "ext" / f, "rb").read()
    # a face is the face's pixels
    face = rapi.loadTexByHandler(open(tmp_path / "ext" / "m0_cube02_3.png", "rb").read(), ".png")
    assert bytes(rapi.imageGetTexRGBA(face)) == bytes([120, 135, 7, 255]) * 16


# --- the writer's animation hot paths (openoesis_formats::gltf) against the Python they replace

def _refLerpTest(t0, t1, t2, v0, v1, v2):
    d = np.float32(t2) - np.float32(t0)
    if d <= 0.0:
        return True
    f = (np.float32(t1) - np.float32(t0)) / d
    return all(abs(np.float32(a) + (np.float32(c) - np.float32(a)) * f - np.float32(b)) <= np.float32(0.001)
               for a, b, c in zip(v0, v1, v2))


def _refSlerpTest(t0, t1, t2, q0, q1, q2):
    from inc_noesis import NoeQuat

    d = np.float32(t2) - np.float32(t0)
    if not d > 0.0:
        return True
    f = float((np.float32(t1) - np.float32(t0)) / d)
    q = noesis.quatSLerp(NoeQuat(tuple(q0)), NoeQuat(tuple(q2)), f).quat
    return all(abs(np.float32(a) - np.float32(b)) <= np.float32(0.001) for a, b in zip(q, q1))


def _refReduce(keys, test):
    """The writer's former Python key reduction (FUN_1801939e0/180193bf0)."""
    import _gltf_write as W

    while True:
        changed = False
        if len(keys) < 2:
            return
        i, j = 0, 1
        restart = False
        while True:
            if len(keys) == 2 and W._near(keys[i][1], keys[j][1]):
                del keys[j]
                restart = True
                break
            if j > 1 and test(keys[j - 2][0], keys[i][0], keys[j][0], keys[j - 2][1], keys[i][1], keys[j][1]):
                del keys[i]
                j -= 1
                i -= 1
                changed = True
            j += 1
            i += 1
            if len(keys) <= j:
                break
        if restart:
            continue
        if not changed:
            return


def test_writer_decompose_and_key_reduction_match_the_python_reference(gltf):
    import _gltf_write as W
    from openoesis import plugin

    rng = np.random.default_rng(7)
    _, src = load(os.path.join(DATA, "RiggedSimple.glb"))
    frames = W._animFrames(src.anims[0], src.bones)
    # plus noisy and stepped tracks: random rotations/scales/translations with plateaus
    n = 400
    axis = rng.normal(size=(n, 3))
    angle = np.cumsum(rng.normal(scale=0.05, size=n)) * (rng.random(n) > 0.3)
    extra = []
    for k in range(n):
        x, y, z = axis[k] / np.linalg.norm(axis[k])
        c, s = np.cos(angle[k]), np.sin(angle[k])
        r = np.array([[c + x * x * (1 - c), x * y * (1 - c) - z * s, x * z * (1 - c) + y * s],
                      [y * x * (1 - c) + z * s, c + y * y * (1 - c), y * z * (1 - c) - x * s],
                      [z * x * (1 - c) - y * s, z * y * (1 - c) + x * s, c + z * z * (1 - c)]])
        r *= 1.0 + (k // 50) * 0.25
        extra.append(list(r.ravel()) + list(np.round(rng.normal(size=3), 1 if k % 3 else 4)))
    tracks = [frames[:, b] for b in range(frames.shape[1])] + [np.array(extra, np.float32)]
    for mats in tracks:
        mats = np.ascontiguousarray(mats, np.float32)
        count = len(mats)
        trs = np.frombuffer(plugin.gltfDecompose(mats), np.float32).reshape(count, 10)
        ref = [W._decompose([float(v) for v in m]) for m in mats]
        assert np.array_equal(trs, np.array([t + q + s for t, q, s in ref], np.float32))
        times = (np.arange(count, dtype=np.float64) * (1.0 / 30.0)).astype(np.float32)
        for c, (lo, hi, slerp) in enumerate(((0, 3, False), (3, 7, True), (7, 10, False))):
            keys = [(float(times[f]), ref[f][c]) for f in range(count)]
            _refReduce(keys, _refSlerpTest if slerp else _refLerpTest)
            kept = np.frombuffer(plugin.gltfReduceKeys(times, np.ascontiguousarray(trs[:, lo:hi]), hi - lo, slerp), np.uint32)
            assert [times[k] for k in kept] == [np.float32(t) for t, _ in keys]


def test_reduce_keys_and_decompose_basics():
    """openoesis_formats::gltf's unit tests (linear_keys_reduce_to_the_ends,
    decompose_identity_and_scale) on noesis_py's numpy port."""
    from openoesis import plugin

    def reduce(values):
        t = np.array([0, 1, 2, 3], np.float32)
        return np.frombuffer(plugin.gltfReduceKeys(t, np.array(values, np.float32), 1, False), np.uint32).tolist()

    assert reduce([0, 1, 2, 3]) == [0, 3]
    assert reduce([5] * 4) == [0]
    assert reduce([0, 1, 0, 1]) == [0, 1, 2, 3]
    m = np.array([2, 0, 0, 0, 3, 0, 0, 0, 4, 5, 6, 7], np.float32)
    assert np.frombuffer(plugin.gltfDecompose(m), np.float32).tolist() == [5, 6, 7, 0, 0, 0, 1, 2, 3, 4]
    with pytest.raises(RuntimeError, match="Bad params."):
        plugin.gltfReduceKeys(np.zeros(2, np.float32), np.zeros(3, np.float32), 4, True)


# --- lazily built animation keys

def test_animation_keys_stay_arrays_until_read(gltf):
    """The loader keeps channels as arrays (plugin.setKeyArrays); the key lists a plugin reads
    are the ones the loader used to build: accessor times, _glQuats rotations, NoeVec3s."""
    import fmt_gltf as G
    from inc_noesis import NoeQuat, NoeVec3

    path = os.path.join(DATA, "RiggedSimple.glb")
    doc, data = glbJson(path)
    n = struct.unpack_from("<I", data, 12)[0]
    bins = [data[20 + n + 8:]]
    _, mdl = load(path)
    kb = mdl.anims[0].kfBones[0]
    assert not any(k in vars(kb) for k in ("rotationKeys", "translationKeys", "scaleKeys"))
    a = doc["animations"][0]
    for ch in a["channels"]:
        s = a["samplers"][ch["sampler"]]
        times = gltfAccessor(doc, bins, s["input"])[:, 0].astype(np.float32)
        values = gltfAccessor(doc, bins, s["output"]).astype(np.float32)
        path_ = ch["target"]["path"]
        keys = getattr(kb, path_ + "Keys")
        if path_ == "rotation":
            values, cls = G._glQuats(values), NoeQuat
        else:
            cls = NoeVec3
        assert [k.time for k in keys] == times.tolist()
        assert all(type(k.value) is cls for k in keys)
        assert [tuple(k.value) for k in keys] == [tuple(v) for v in values.tolist()]
    assert kb.scaleType == noesis.NOEKF_SCALE_VECTOR_3


def _materialize(mdl):
    for anim in mdl.anims:
        for kb in anim.kfBones:
            kb.rotationKeys, kb.translationKeys, kb.scaleKeys  # builds the lists
            assert all(c + "Keys" in vars(kb) for c in vars(kb)[model.KEYS])


def test_lazy_keys_give_the_same_frames_and_files(gltf, tmp_path, cesium):
    """Sampling (anim.py) and the writers read the key arrays; with the key lists built (the
    list path, as before the arrays) the frames and written files are the same."""
    from openoesis import anim

    # noesis_py has no FBX or COLLADA writer (openoesis also checks those): glTF only
    def outputs(mdl):
        out = {}
        a = anim.Animator(mdl)
        out["frames"] = np.array([a.anims[0].local(i) for i in range(a.anims[0].numFrames)])
        for ext in ("glb", "gltf"):
            export(mdl, tmp_path / ("out." + ext))
            out[ext] = (tmp_path / ("out." + ext)).read_bytes()
        return out

    for path in (os.path.join(DATA, "RiggedSimple.glb"), os.path.join(DATA, "BoxAnimated.glb"), cesium):
        _, mdl = load(path)
        lazy = outputs(mdl)
        # nothing built the key lists of the channels kept as arrays
        assert not any(c + "Keys" in vars(kb) for kb in mdl.anims[0].kfBones for c in vars(kb)[model.KEYS])
        _materialize(mdl)
        eager = outputs(mdl)
        assert np.array_equal(lazy.pop("frames"), eager.pop("frames"))
        assert lazy == eager, path


def test_khr_materials(gltf, tmp_path, opts):
    """openoesis adds standard KHR material extensions for other tools: a Phong material's
    specular map and colour as KHR_materials_specular with a roughness from its exponent, an
    unlit material as KHR_materials_unlit; read back without OPENOESIS_material, the specular
    map and unlit come back; -gltfnoopenoesis leaves them out (Noesis' output)."""
    from inc_noesis import NoeMaterial, NoeModelMaterials, NoeTexture, NoeVec4

    def model():
        rapi.rpgCreateContext()
        quad = struct.pack("<12f", 0, 0, 0, 1, 0, 0, 1, 1, 0, 0, 1, 0)
        uvs = struct.pack("<8f", 0, 0, 1, 0, 1, 1, 0, 1)
        for name, mat in (("lit", "phong"), ("flat", "unlit")):
            rapi.rpgSetName(name)
            rapi.rpgSetMaterial(mat)
            rapi.rpgBindPositionBuffer(quad, noesis.RPGEODATA_FLOAT, 12)
            rapi.rpgBindUV1Buffer(uvs, noesis.RPGEODATA_FLOAT, 8)
            rapi.rpgCommitTriangles(struct.pack("<6i", 0, 1, 2, 0, 2, 3), noesis.RPGEODATA_INT, 6, noesis.RPGEO_TRIANGLE, 1)
        mdl = rapi.rpgConstructModel()
        px = bytes([200, 100, 50, 255] * 4)
        texs = [NoeTexture("col", 2, 2, px, noesis.NOESISTEX_RGBA32), NoeTexture("col_s", 2, 2, px, noesis.NOESISTEX_RGBA32)]
        phong = NoeMaterial("phong", "col")
        phong.setSpecularTexture("col_s")
        phong.setSpecularColor(NoeVec4((0.5, 0.5, 0.5, 30.0)))
        unlit = NoeMaterial("unlit", "col")
        unlit.setFlags(0, 1)
        mdl.setModelMaterials(NoeModelMaterials(texs, [phong, unlit]))
        return mdl

    export(model(), tmp_path / "k.gltf")
    doc = json.load(open(tmp_path / "k.gltf"))
    lit, flat = doc["materials"][0], doc["materials"][1]
    assert lit["pbrMetallicRoughness"]["roughnessFactor"] == pytest.approx((2.0 / 32.0) ** 0.25, abs=1e-6)
    spec = lit["extensions"]["KHR_materials_specular"]
    assert spec["specularColorFactor"] == [0.5, 0.5, 0.5]
    assert doc["images"][doc["textures"][spec["specularColorTexture"]["index"]]["source"]]["uri"].endswith(".png")
    assert flat["extensions"]["KHR_materials_unlit"] == {}
    assert {"KHR_materials_specular", "KHR_materials_unlit"} <= set(doc["extensionsUsed"])
    assert "KHR_materials_specular" not in doc.get("extensionsRequired", [])

    # another tool's file: the standard parts only
    (tmp_path / "plain").mkdir()
    for f in os.listdir(tmp_path):
        if f.startswith("k0"):
            os.link(tmp_path / f, tmp_path / "plain" / f)
    json.dump(stripOpenoesis(doc), open(tmp_path / "plain" / "k.gltf", "w"))
    _, back = load(str(tmp_path / "plain" / "k.gltf"))
    mats = {m.name: m for m in back.modelMats.matList}
    assert mats["phong"].specTexName and mats["phong"].specularColor[0] == pytest.approx(0.02)
    assert mats["unlit"].disableLighting and not mats["phong"].disableLighting

    # Noesis' output: none of it
    opts(noopenoesis=True)
    export(model(), tmp_path / "n.gltf")
    text = (tmp_path / "n.gltf").read_text()
    assert "KHR_materials_specular" not in text and "KHR_materials_unlit" not in text
