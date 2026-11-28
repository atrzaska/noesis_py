"""The 3D Manufacturing Format plugin (lib/plugins/fmt_3mf.py, from openoesis; not a Noesis
format), ported from openoesis' tests/test_fmt_3mf.py."""
import io
import os
import subprocess
import sys
import zipfile
import xml.etree.ElementTree as ET

import numpy as np
import pytest

import inc_noesis
import noesis
import rapi
from openoesis import model
import fmt_3mf

LIB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib")
CORE = "{%s}" % fmt_3mf.NS_CORE
MAT = "{%s}" % fmt_3mf.NS_MATERIAL

CONTENT_TYPES = b"""<?xml version="1.0" encoding="UTF-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
 <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
 <Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>
 <Default Extension="png" ContentType="image/png"/>
</Types>"""


def rels(*targets, kind=fmt_3mf.REL_MODEL):
    body = "".join('<Relationship Target="%s" Id="r%d" Type="%s"/>' % (t, i, kind) for i, t in enumerate(targets))
    return ('<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '%s</Relationships>' % body).encode()


def model_xml(resources, build, unit="millimeter", extra=""):
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<model unit="%s" xml:lang="en-US" '
            'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" '
            'xmlns:m="http://schemas.microsoft.com/3dmanufacturing/material/2015/02" '
            'xmlns:p="http://schemas.microsoft.com/3dmanufacturing/production/2015/06" %s>'
            '<resources>%s</resources><build>%s</build></model>' % (unit, extra, resources, build)).encode()


def package(model, parts=None, start="/3D/3dmodel.model", modelName="3D/3dmodel.model", rootRels=True):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("[Content_Types].xml", CONTENT_TYPES)
        if rootRels:
            z.writestr("_rels/.rels", rels(start))
        z.writestr(modelName, model)
        for name, data in (parts or {}).items():
            z.writestr(name, data)
    return out.getvalue()


CUBE_V = [(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0), (0, 0, 10), (10, 0, 10), (10, 10, 10), (0, 10, 10)]
# counter-clockwise seen from outside
CUBE_T = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4),
          (1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7)]


def mesh_xml(verts=CUBE_V, tris=CUBE_T, triAttrs=None):
    v = "".join('<vertex x="%g" y="%g" z="%g"/>' % p for p in verts)
    t = "".join('<triangle v1="%d" v2="%d" v3="%d"%s/>' % (a, b, c, (" " + triAttrs[i]) if triAttrs else "")
                for i, (a, b, c) in enumerate(tris))
    return "<mesh><vertices>%s</vertices><triangles>%s</triangles></mesh>" % (v, t)


def cube(oid=1, name="cube", attrs="", **kw):
    return '<object id="%d" type="model" name="%s" %s>%s</object>' % (oid, name, attrs, mesh_xml(**kw))


def load(data):
    models = []
    assert fmt_3mf.tmfLoadModel(data, models) == 1
    assert len(models) == 1
    return models[0]


def all_corners(mdl):
    """Every triangle's corner positions over all meshes, as a sorted (n, 3, 3) array."""
    out = []
    for mesh in mdl.meshes:
        a = model.meshArrays(mesh)
        out.append(a["positions"][a["triangles"].astype(int)].reshape(-1, 3, 3))
    tris = np.concatenate(out)
    return tris


def tri_set(tris):
    """Triangles as a set of rotation-normalized corner tuples (winding kept)."""
    out = set()
    for t in np.round(tris, 4).tolist():
        t = [tuple(p) for p in t]
        k = t.index(min(t))
        out.add(tuple(t[k:] + t[:k]))
    return out


def cube_tris(offset=(0, 0, 0)):
    v = np.array(CUBE_V, np.float32) + offset
    return v[np.array(CUBE_T)]


def png_bytes(w, h, rgba):
    return fmt_3mf._encodePNG(w, h, bytes(rgba))


@pytest.fixture
def handler(clean_state):
    fmt_3mf.registerNoesisTypes()
    return clean_state.plugins[-1]


@pytest.fixture
def image_plugins(clean_state):
    """openoesis registers its bundled image plugins here; noesis_py reads and writes PNG with
    its built-in image readers when no image handler is registered."""
    return clean_state


def test_registration(handler):
    assert handler.name == "3D Manufacturing Format"
    assert handler.extensions == [".3mf"]
    assert handler.typeCheck and handler.loadModel and handler.writeModel


def test_type_check():
    data = package(model_xml(cube(), '<item objectid="1"/>'))
    assert fmt_3mf.tmfCheckType(data)
    # no .rels: 3D/3dmodel.model is enough
    assert fmt_3mf.tmfCheckType(package(model_xml(cube(), '<item objectid="1"/>'), rootRels=False))
    # a start part elsewhere
    assert fmt_3mf.tmfCheckType(package(model_xml(cube(), '<item objectid="1"/>'), start="/3D/build.model",
                                        modelName="3D/build.model"))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("a.txt", b"x")
    assert not fmt_3mf.tmfCheckType(out.getvalue())
    assert not fmt_3mf.tmfCheckType(b"solid x")


def test_cube():
    rapi.this.previewOptions.pop("setAngOfs", None)
    mdl = load(package(model_xml(cube(), '<item objectid="1"/>')))
    assert rapi.getPreviewOption("setAngOfs") == "0 270 0"  # Z up, shown upright
    assert rapi.getPreviewOption("lightAxis") == "2"  # lights in front and behind
    assert [m.name for m in mdl.meshes] == ["cube"]
    assert mdl.meshes[0].matName == "3mf_default"
    tris = all_corners(mdl)
    assert tri_set(tris) == tri_set(cube_tris())
    # flat normals pointing outwards (3MF: counter-clockwise outwards, kept)
    a = model.meshArrays(mdl.meshes[0])
    centre = np.array([5, 5, 5], np.float32)
    assert (np.einsum("ij,ij->i", a["normals"], a["positions"] - centre) > 0).all()
    # welded per face: 6 faces x 4 corners
    assert len(a["positions"]) == 24


def test_objects_not_in_build_and_start_part():
    res = cube(1, "a") + cube(2, "b")
    mdl = load(package(model_xml(res, '<item objectid="2"/>'), start="/3D/build.model", modelName="3D/build.model"))
    assert [m.name for m in mdl.meshes] == ["b"]
    # no build items: the top-level objects
    mdl = load(package(model_xml(res, "")))
    assert sorted(m.name for m in mdl.meshes) == ["a", "b"]


def test_build_item_and_component_transforms():
    res = (cube(1, "part") +
           '<object id="2" type="model" name="asm"><components>'
           '<component objectid="1"/>'
           '<component objectid="1" transform="1 0 0 0 1 0 0 0 1 20 0 0"/>'
           '</components></object>')
    # item: rotate 90 degrees about z (x -> y, y -> -x) then move by (0, 0, 5)
    build = '<item objectid="2" transform="0 1 0 -1 0 0 0 0 1 0 0 5"/><item objectid="1" transform="2 0 0 0 2 0 0 0 2 0 0 0"/>'
    mdl = load(package(model_xml(res, build)))
    names = sorted(set(m.name for m in mdl.meshes))
    assert names == ["asm", "part"]
    asm = np.concatenate([all_corners(inc_noesis.NoeModel([m])) for m in mdl.meshes if m.name == "asm"])
    rot = np.array([[0, 1, 0], [-1, 0, 0], [0, 0, 1]], np.float32)
    want = np.concatenate([cube_tris() @ rot + (0, 0, 5), (cube_tris() + (20, 0, 0)) @ rot + (0, 0, 5)])
    assert tri_set(asm) == tri_set(want)
    part = np.concatenate([all_corners(inc_noesis.NoeModel([m])) for m in mdl.meshes if m.name == "part"])
    assert tri_set(part) == tri_set(cube_tris() * 2)


def test_instances_named_and_mirror_keeps_outward_winding():
    build = '<item objectid="1"/><item objectid="1" transform="-1 0 0 0 1 0 0 0 1 0 0 0"/>'
    mdl = load(package(model_xml(cube(), build)))
    assert sorted(set(m.name for m in mdl.meshes)) == ["cube", "cube_2"]
    mirrored = [m for m in mdl.meshes if m.name == "cube_2"][0]
    a = model.meshArrays(mirrored)
    centre = np.array([-5, 5, 5], np.float32)
    assert (np.einsum("ij,ij->i", a["normals"], a["positions"] - centre) > 0).all()


def test_units(clean_state, capsys):
    data = package(model_xml(cube(), '<item objectid="1"/>', unit="inch"))
    mdl = load(data)
    assert "unit inch; coordinates kept as stored" in capsys.readouterr().out
    assert all_corners(mdl).max() == 10
    clean_state.invokedOptions["-3mfmm"] = None
    mdl = load(data)
    assert np.isclose(all_corners(mdl).max(), 254)


def test_production_path():
    sub = model_xml(cube(5, "inner"), "")
    root = model_xml('<object id="1" type="model" name="outer"><components>'
                     '<component p:path="/3D/Objects/object_1.model" objectid="5" transform="1 0 0 0 1 0 0 0 1 0 0 3"/>'
                     '</components></object>', '<item objectid="1"/>', extra='requiredextensions="p"')
    data = package(root, {"3D/Objects/object_1.model": sub,
                          "3D/_rels/3dmodel.model.rels": rels("/3D/Objects/object_1.model")})
    mdl = load(data)
    assert [m.name for m in mdl.meshes] == ["outer"]
    assert tri_set(all_corners(mdl)) == tri_set(cube_tris((0, 0, 3)))
    # an item pointing into another part
    root = model_xml("", '<item objectid="5" p:path="/3D/Objects/object_1.model"/>')
    mdl = load(package(root, {"3D/Objects/object_1.model": sub}))
    assert [m.name for m in mdl.meshes] == ["inner"]


def test_unknown_required_extension_is_logged(capsys):
    data = package(model_xml(cube(), '<item objectid="1"/>',
                             extra='xmlns:s="http://schemas.microsoft.com/3dmanufacturing/slice/2015/07" '
                                   'requiredextensions="s"'))
    load(data)
    assert "requires the unsupported extension http://schemas.microsoft.com/3dmanufacturing/slice/2015/07" in \
        capsys.readouterr().out


def test_basematerials():
    res = ('<basematerials id="7"><base name="Red" displaycolor="#FF0000"/>'
           '<base name="Blue" displaycolor="#0000FF80"/></basematerials>' +
           cube(1, attrs='pid="7" pindex="0"', triAttrs=['pid="7" p1="1"'] * 2 + [""] * 10))
    mdl = load(package(model_xml(res, '<item objectid="1"/>')))
    mats = dict((m.name, m) for m in mdl.modelMats.matList)
    assert sorted(mats) == ["Blue", "Red"]
    assert list(mats["Red"].diffuseColor) == [1, 0, 0, 1]
    np.testing.assert_allclose(list(mats["Blue"].diffuseColor), [0, 0, 1, 128 / 255.0])
    counts = dict((m.matName, len(m.indices) // 3) for m in mdl.meshes)
    assert counts == {"Red": 10, "Blue": 2}


def test_colorgroup_per_corner():
    res = ('<m:colorgroup id="3"><m:color color="#FF0000"/><m:color color="#00FF00"/>'
           '<m:color color="#0000FFFF"/></m:colorgroup>' +
           cube(1, attrs='pid="3" pindex="1"', triAttrs=['p1="0" p2="1" p3="2"'] + [""] * 11))
    mdl = load(package(model_xml(res, '<item objectid="1"/>')))
    assert [m.matName for m in mdl.meshes] == ["3mf_vertexcolor"]
    a = model.meshArrays(mdl.meshes[0])
    pos, col = a["positions"], a["colors"]
    corner = lambda p: col[np.where((pos == p).all(axis=1))[0]].tolist()
    # triangle 0 is (0, 2, 1): red, green, blue at its corners; the rest green
    assert [1, 0, 0, 1] in corner(CUBE_V[0])
    assert [0, 0, 1, 1] in corner(CUBE_V[1])
    assert [0, 1, 0, 1] in corner(CUBE_V[2])
    assert (col == [0, 1, 0, 1]).all(axis=1).sum() >= 20
    assert len(col) == len(pos)


def test_composite_and_multiproperties():
    res = ('<basematerials id="1"><base name="W" displaycolor="#FFFFFF"/><base name="K" displaycolor="#000000"/>'
           '</basematerials>'
           '<m:compositematerials id="2" matid="1" matindices="0 1"><m:composite values="0.25 0.75"/>'
           '</m:compositematerials>'
           '<m:colorgroup id="3"><m:color color="#FF8000"/></m:colorgroup>'
           '<m:multiproperties id="4" pids="1 3" blendmethods="multiply"><m:multi pindices="0 0"/></m:multiproperties>' +
           cube(1, attrs='pid="2" pindex="0"', triAttrs=['pid="4" p1="0"'] + [""] * 11))
    mdl = load(package(model_xml(res, '<item objectid="1"/>')))
    byMat = dict((m.matName, model.meshArrays(m)) for m in mdl.meshes)
    np.testing.assert_allclose(byMat["3mf_vertexcolor"]["colors"][0], [0.25, 0.25, 0.25, 1])
    np.testing.assert_allclose(byMat["W"]["colors"][0], [1, 128 / 255.0, 0, 1])


def test_texture(image_plugins):
    rgba = bytes([255, 0, 0, 255, 0, 255, 0, 255, 0, 0, 255, 255, 255, 255, 255, 255])
    res = ('<m:texture2d id="2" path="/3D/Texture/tex.png" contenttype="image/png" tilestyleu="clamp"/>'
           '<m:texture2dgroup id="3" texid="2"><m:tex2coord u="0" v="0"/><m:tex2coord u="1" v="0"/>'
           '<m:tex2coord u="1" v="0.25"/></m:texture2dgroup>' +
           cube(1, attrs='pid="3" pindex="0"', triAttrs=['p1="0" p2="1" p3="2"'] * 12))
    parts = {"3D/Texture/tex.png": png_bytes(2, 2, rgba),
             "3D/_rels/3dmodel.model.rels": rels("/3D/Texture/tex.png", kind=fmt_3mf.REL_TEXTURE)}
    mdl = load(package(model_xml(res, '<item objectid="1"/>'), parts))
    tex = mdl.modelMats.texList
    assert [t.name for t in tex] == ["tex.png"] and (tex[0].width, tex[0].height) == (2, 2)
    assert [m.name for m in mdl.modelMats.matList] == ["tex.png"]
    assert mdl.modelMats.matList[0].texName == "tex.png"
    a = model.meshArrays(mdl.meshes[0])
    # v flipped to Noesis' top-down convention
    assert sorted(set(map(tuple, a["uvs"].tolist()))) == [(0, 1), (1, 0.75), (1, 1)]


def test_bad_input(capsys):
    assert fmt_3mf.tmfLoadModel(b"PK\x03\x04junk", []) == 0
    data = package(b"<model><resources>")
    assert fmt_3mf.tmfLoadModel(data, []) == 0
    assert "unreadable" in capsys.readouterr().out


# writing

def write(mdl):
    bs = inc_noesis.NoeBitStream()
    assert fmt_3mf.tmfWriteModel(mdl, bs) == 1
    return bytes(bs.getBuffer())


def parse_model(data):
    z = zipfile.ZipFile(io.BytesIO(data))
    return z, ET.fromstring(z.read("3D/3dmodel.model"))


def build_model(tris, colors=None, uvs=None, mat=None, texList=(), name="mesh"):
    """A model from unwelded triangle corners, as a reader of an unwelded format makes it."""
    rapi.rpgCreateContext()
    rapi.rpgSetName(name)
    rapi.rpgSetMaterial(mat.name if mat else "plain")
    pos = np.ascontiguousarray(np.asarray(tris, np.float32).reshape(-1, 3))
    rapi.rpgBindPositionBuffer(pos.tobytes(), noesis.RPGEODATA_FLOAT, 12)
    if colors is not None:
        rapi.rpgBindColorBuffer(np.asarray(colors, np.float32).tobytes(), noesis.RPGEODATA_FLOAT, 16, 4)
    if uvs is not None:
        rapi.rpgBindUV1Buffer(np.asarray(uvs, np.float32).tobytes(), noesis.RPGEODATA_FLOAT, 8)
    n = len(pos)
    rapi.rpgCommitTriangles(np.arange(n, dtype="<i4").tobytes(), noesis.RPGEODATA_INT, n, noesis.RPGEO_TRIANGLE, 1)
    rapi.rpgClearBufferBinds()
    mdl = rapi.rpgConstructModel()
    mats = [mat] if mat else [inc_noesis.NoeMaterial("plain", "")]
    mdl.setModelMaterials(inc_noesis.NoeModelMaterials(list(texList), mats))
    return mdl


def test_write_structure_and_weld():
    mat = inc_noesis.NoeMaterial("Orange", "")
    mat.setDiffuseColor(inc_noesis.NoeVec4([1.0, 0.5, 0.0, 1.0]))
    mdl = build_model(cube_tris(), mat=mat, name="box")
    data = write(mdl)
    z, root = parse_model(data)
    assert z.namelist()[0] == "[Content_Types].xml"
    types = ET.fromstring(z.read("[Content_Types].xml"))
    assert set(d.get("Extension") for d in types) == {"rels", "model", "png"}
    rel = ET.fromstring(z.read("_rels/.rels"))[0]
    assert rel.get("Target") == "/3D/3dmodel.model" and rel.get("Type") == fmt_3mf.REL_MODEL
    assert root.tag == CORE + "model" and root.get("unit") == "millimeter"
    assert root.get("{http://www.w3.org/XML/1998/namespace}lang") == "en-US"
    assert root.get("requiredextensions") is None
    base = root.find(CORE + "resources/" + CORE + "basematerials/" + CORE + "base")
    assert (base.get("name"), base.get("displaycolor")) == ("Orange", "#FF8000")
    obj = root.find(CORE + "resources/" + CORE + "object")
    assert (obj.get("name"), obj.get("type"), obj.get("pid"), obj.get("pindex")) == ("box", "model", "1", "0")
    verts = obj.findall(CORE + "mesh/" + CORE + "vertices/" + CORE + "vertex")
    assert len(verts) == 8  # welded: watertight
    tris = obj.findall(CORE + "mesh/" + CORE + "triangles/" + CORE + "triangle")
    assert len(tris) == 12
    vp = np.array([[float(v.get(k)) for k in "xyz"] for v in verts])
    written = vp[np.array([[int(t.get(k)) for k in ("v1", "v2", "v3")] for t in tris])]
    assert tri_set(written) == tri_set(cube_tris())  # same winding: counter-clockwise outwards
    item = root.find(CORE + "build/" + CORE + "item")
    assert item.get("objectid") == obj.get("id") and item.get("transform") is None
    # round trip
    back = load(data)
    assert tri_set(all_corners(back)) == tri_set(cube_tris())
    assert [m.name for m in back.modelMats.matList] == ["Orange"]


def test_write_drops_degenerate(capsys):
    tris = [[(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 0, 0), (0, 0, 0), (0, 1, 0)]]
    data = write(build_model(tris))
    assert "1 degenerate triangles left out." in capsys.readouterr().out
    _, root = parse_model(data)
    assert len(root.findall(".//" + CORE + "triangle")) == 1


def test_write_vertex_colours_round_trip():
    tris = cube_tris()
    rng = np.random.default_rng(3)
    colors = np.round(rng.random((36, 4)) * 255) / 255
    colors[:, 3] = 1
    data = write(build_model(tris, colors=colors))
    _, root = parse_model(data)
    group = root.find(".//" + MAT + "colorgroup")
    assert group is not None
    tri = root.find(".//" + CORE + "triangle")
    assert tri.get("pid") == group.get("id") and tri.get("p1") is not None
    back = load(data)
    got = {}
    for mesh in back.meshes:
        a = model.meshArrays(mesh)
        for t in range(0, len(a["triangles"]), 3):
            idx = a["triangles"][t:t + 3].astype(int)
            for i in idx:
                got.setdefault(tuple(np.round(a["positions"][i], 4)), set()).add(
                    tuple(np.round(a["colors"][i] * 255).astype(int).tolist()))
    for p, c in zip(tris.reshape(-1, 3), colors):
        assert tuple(np.round(c * 255).astype(int).tolist()) in got[tuple(np.round(p, 4))]


def test_write_texture_round_trip(image_plugins, tmp_path):
    rgba = bytearray(range(64))
    tex = inc_noesis.NoeTexture("skin.dds", 4, 4, rgba, noesis.NOESISTEX_RGBA32)
    mat = inc_noesis.NoeMaterial("skinmat", "skin.dds")
    tris = cube_tris()
    uvs = np.tile([[0, 0], [1, 0], [0.5, 0.25]], (12, 1))
    colors = np.tile([[1, 0.5, 0.25, 1]], (36, 1))
    data = write(build_model(tris, uvs=uvs, colors=colors, mat=mat, texList=[tex]))
    z, root = parse_model(data)
    assert "3D/Textures/skin.png" in z.namelist()
    rel = ET.fromstring(z.read("3D/_rels/3dmodel.model.rels"))[0]
    assert rel.get("Target") == "/3D/Textures/skin.png" and rel.get("Type") == fmt_3mf.REL_TEXTURE
    t2d = root.find(".//" + MAT + "texture2d")
    assert t2d.get("path") == "/3D/Textures/skin.png" and t2d.get("contenttype") == "image/png"
    group = root.find(".//" + MAT + "texture2dgroup")
    assert group.get("texid") == t2d.get("id")
    coords = set((float(c.get("u")), float(c.get("v"))) for c in group)
    assert coords == {(0, 1), (1, 1), (0.5, 0.75)}  # v back to bottom-up
    multi = root.find(".//" + MAT + "multiproperties")
    assert multi.get("blendmethods") == "multiply"
    assert root.find(".//" + CORE + "triangle").get("pid") == multi.get("id")
    back = load(data)
    assert [t.name for t in back.modelMats.texList] == ["skin.png"]
    assert bytes(rapi.imageGetTexRGBA(back.modelMats.texList[0])) == bytes(rgba)
    a = model.meshArrays(back.meshes[0])
    assert set(map(tuple, np.round(a["uvs"], 4).tolist())) == {(0, 0), (1, 0), (0.5, 0.25)}
    np.testing.assert_allclose(a["colors"][0], [1, 128 / 255.0, 64 / 255.0, 1])


def test_write_notex(image_plugins):
    tex = inc_noesis.NoeTexture("skin.png", 1, 1, bytearray(4), noesis.NOESISTEX_RGBA32)
    mat = inc_noesis.NoeMaterial("skinmat", "skin.png")
    image_plugins.invokedOptions["-notex"] = None
    data = write(build_model(cube_tris(), uvs=np.zeros((36, 2)), mat=mat, texList=[tex]))
    z, root = parse_model(data)
    assert not any(n.startswith("3D/Textures") for n in z.namelist())
    assert root.find(".//" + MAT + "texture2d") is None


def test_write_unit_option(handler, clean_state):
    clean_state.invokedOptions["-3mfunit"] = "inch"
    _, root = parse_model(write(build_model(cube_tris())))
    assert root.get("unit") == "inch"


def test_write_nothing(capsys):
    assert fmt_3mf.tmfWriteModel(inc_noesis.NoeModel([]), inc_noesis.NoeBitStream()) == 0
    assert "ERROR: No triangles to export!" in capsys.readouterr().out


def test_write_without_openoesis(monkeypatch, capsys):
    """Real Noesis has no openoesis.plugin: the NoeMesh lists and a log line."""
    colors = np.tile([[0, 1, 0, 1]], (36, 1))
    mdl = build_model(cube_tris(), colors=colors)
    mdl.setBones([inc_noesis.NoeBone(0, "root", inc_noesis.NoeMat43())])
    monkeypatch.setattr(fmt_3mf, "_oo", None)
    data = write(mdl)
    assert "3mf: not representable: skeleton (1 bones)" in capsys.readouterr().out
    _, root = parse_model(data)
    assert len(root.findall(".//" + CORE + "vertex")) == 8
    assert [c.get("color") for c in root.find(".//" + MAT + "colorgroup")] == ["#00FF00"]


def run(*args):
    environ = dict(os.environ, SDL_VIDEODRIVER="dummy", SDL_AUDIODRIVER="dummy",
                   PYTHONPATH=os.pathsep.join(p for p in sys.path if p))
    return subprocess.run([sys.executable, os.path.join(LIB, "NoesisApplication.py")] + [str(a) for a in args],
                          capture_output=True, text=True, env=environ, timeout=120, stdin=subprocess.DEVNULL)


def test_cli(tmp_path):
    src = tmp_path / "a.stl"
    tris = cube_tris()
    import struct
    src.write_bytes(b"x".ljust(80, b"\0") + struct.pack("<i", len(tris)) +
                    b"".join(struct.pack("<3f", 0, 0, 0) + t.astype("<f4").tobytes() + b"\0\0" for t in tris))
    out = tmp_path / "b.3mf"
    r = run(src, "-o", out)
    assert r.returncode == 0, r.stdout + r.stderr
    z, root = parse_model(out.read_bytes())
    assert len(root.findall(".//" + CORE + "vertex")) == 8
    back = tmp_path / "c.stl"
    r = run(out, "-o", back)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "with '3D Manufacturing Format'" in r.stdout
    assert len(back.read_bytes()) == 84 + 12 * 50
