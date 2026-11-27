"""openoesis.texexport: the texture files Noesis writes next to an exported model
(noesis.dll 180123aa0 / 18010f1d0)."""
import os

import pytest

from openoesis import texexport



def test_materials_follow_the_written_files(tmp_path):
    # a duplicate renamed, a folder dropped, ".png" added: the materials follow
    import inc_noesis

    a = inc_noesis.NoeTexture("tex/skin", 1, 1, bytes(4), 1)
    b = inc_noesis.NoeTexture("skin", 1, 1, bytes(4), 1)
    mat = inc_noesis.NoeMaterial("m", "tex/skin")
    mat.setNormalTexture("skin")
    files = {"tex/skin": str(tmp_path / "skin.png"), "skin": str(tmp_path / "skin_noesisdupname_001.png")}
    mdl = inc_noesis.NoeModel([], [], [], inc_noesis.NoeModelMaterials([a, b], [mat]))
    texexport.retargetMaterials([mdl], files, str(tmp_path / "out.obj"))
    assert (mat.texName, mat.nrmTexName) == ("skin.png", "skin_noesisdupname_001.png")


class Tex:
    def __init__(self, name, flags=0):
        self.name, self.flags, self.pixelData = name, flags, b"\0" * 4
        self.width = self.height = 1


@pytest.fixture
def written(monkeypatch):
    out = []
    monkeypatch.setattr(texexport, "_hasImageWriter", lambda path: path.endswith((".png", ".tga")))
    from util import textures as tex

    monkeypatch.setattr(tex, "saveTexture", lambda path, t: out.append(path) or True)
    return out


def test_names_paths_and_range(written, tmp_path, capsys):
    out = str(tmp_path / "m.fbx")
    d = str(tmp_path) + os.sep
    texs = [Tex("a.png"), Tex("sub/b.tga"), Tex("c.dds"), Tex("A.PNG"), Tex(None), Tex("p.png", 128)]
    texexport.writeTextures(texs, 0, out, {})
    log = capsys.readouterr().out
    # a later texture with an earlier one's name is renamed; .dds without a writer becomes .png;
    # the folder of a name is dropped; preview-only and unnamed textures are skipped
    assert "Texture name conflict, renaming textures." in log
    assert texs[3].name == "A_noesisdupname_003"
    assert written == [d + "a.png", d + "b.tga", d + "c.png", d + "A_noesisdupname_003.png"]
    assert "Ignoring texture with NTEXFLAG_PREVIEWLOAD." in log

    del written[:]
    texs = [Tex("a.png"), Tex("b.png"), Tex("c.png"), Tex("d.png")]
    texexport.writeTextures(texs, 0, out, {"-texexidx": "1", "-texexcnt": "2"})
    assert written == [d + "b.png", d + "c.png"]

    del written[:]
    texexport.writeTextures([Tex("x.png")], 2, out, {"-fulltexpath": None})
    # the second and later models: "_mdl<i>.png" after the name
    assert written == [d + "x.png_mdl2.png"]

    del written[:]
    texexport.writeTextures([Tex("x.png"), Tex("p.png", 128)], 0, out, {"-exportprvtex": None, "-forcedeppath": "deps/"})
    assert written == ["deps/x.png", "deps/p.png"]


def test_sanitize():
    assert texexport._sanitize('/a/b*c?"<x>:y') == "/a/b_c___x__y"
    assert texexport._sanitize("c:x") == "c:x"
