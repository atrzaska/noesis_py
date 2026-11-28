import os

from NoesisTextures import findPreviewTexture, imageExtensions


def touch(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, "wb").close()
    return path


def test_search(tmp_path):
    d = str(tmp_path)
    exts = (".png", ".tga")
    # as given (relative to the model's folder), sub-folders kept
    p = touch(os.path.join(d, "tex", "a.png"))
    assert findPreviewTexture("tex/a.png", d, exts) == p
    assert findPreviewTexture("tex\\a.png", d, exts) == p
    # else the file name in the model's folder, with the readers' extensions swapped in
    q = touch(os.path.join(d, "b.tga"))
    assert findPreviewTexture("elsewhere/b.dds", d, exts) == q
    assert findPreviewTexture("b", d, exts) == q
    # an extension the engine does not strip is kept
    assert findPreviewTexture("b.xyz", d, exts) is None
    touch(os.path.join(d, "c.xyz.png"))
    assert findPreviewTexture("c.xyz", d, exts) == os.path.join(d, "c.xyz.png")
    assert findPreviewTexture("", d, exts) is None


def test_only_relative_and_texture_path(tmp_path):
    d = str(tmp_path / "model")
    forced = str(tmp_path / "forced")
    p = touch(os.path.join(forced, "tex", "a.png"))
    assert findPreviewTexture("tex/a.png", d, (".png",), texturePath=forced) == p
    touch(os.path.join(d, "a.png"))
    # only relative: no file-name try
    assert findPreviewTexture("tex/a.png", d, (".png",), onlyRelative=True) is None


def test_image_extensions():
    class H:
        def __init__(self, fmt, rgba):
            self.format, self.loadRGBA = fmt, rgba
    exts = imageExtensions([H(".pvr", True), H(".pmx", None), H(".PNG;.astc", True)])
    assert exts[:2] == [".png", ".tga"] and exts[-2:] == [".pvr", ".astc"] and ".pmx" not in exts


def test_model_materials_with_none_lists():
    """NoeModelMaterials(None, None) passes validateListType; the viewer reads it as empty
    (fmt_stl's models: an rpgSetMaterial name without materials)."""
    from types import SimpleNamespace
    from inc_noesis import NoeModelMaterials
    from NoesisLoader import NoesisLoader

    loader = NoesisLoader.__new__(NoesisLoader)
    loader.modelMats = NoeModelMaterials(None, None)
    assert loader.material("stlmaterial") is None
    assert loader.textureListEntry("stlmaterial") is None
    assert loader.nextPass(SimpleNamespace(nextPass="x")) is None
