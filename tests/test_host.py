"""noesis_py's host: command-line options, file loading through the registered handlers
(type checks, deferral), rapi contexts, texture loading/saving and the tools' global data."""
import struct

import pytest

import inc_noesis
import noesis
import rapi
from NoesisApplication import NoesisApplication, parseOptions, splitArgs


def triangleModel():
    mesh = inc_noesis.NoeMesh([0, 1, 2], [inc_noesis.NoeVec3((0, 0, 0)), inc_noesis.NoeVec3((1, 0, 0)),
                                          inc_noesis.NoeVec3((0, 1, 0))], "tri", "mat")
    return inc_noesis.NoeModel([mesh])


@pytest.fixture
def files(clean_state, tmp_path):
    return tmp_path


# --- options ---

def test_command_line_options(clean_state):
    h = noesis.register("Format", ".fmt")
    noesis.addOption(h, "-flag", "a flag", 0)
    noesis.addOption(h, "-pmxvmd", "motion", noesis.OPTFLAG_WANTARG)
    files, opts = splitArgs(["model.fmt", "-pmxvmd", "-motion.vmd", "-flag", "b.fmt"])
    assert files == ["model.fmt", "b.fmt"]
    assert opts == ["-pmxvmd", "-motion.vmd", "-flag"]
    assert parseOptions(opts) == ({"-pmxvmd": "-motion.vmd", "-flag": None}, [])
    assert parseOptions(["-nope", "-pmxvmd"]) == ({}, ["unknown option -nope", "option -pmxvmd needs an argument"])


def test_options_reach_the_plugin(files):
    seen = {}

    def load(data, mdlList):
        seen["invoked"] = noesis.optWasInvoked("-motion")
        seen["arg"] = noesis.optGetArg("-motion")
        mdlList.append(triangleModel())
        return 1

    h = noesis.register("Format", ".fmt")
    noesis.setHandlerLoadModel(h, load)
    noesis.addOption(h, "-motion", "a motion", noesis.OPTFLAG_WANTARG)
    (files / "a.fmt").write_bytes(b"x")
    app = NoesisApplication()
    tokens = [str(files / "a.fmt"), "-motion", "dance.vmd"]
    names, opts = splitArgs(tokens)
    noesis.this.invokedOptions.update(parseOptions(opts)[0])
    assert app.loadFile(names[0]) is noesis.plugins[h]
    assert seen == {"invoked": 1, "arg": "dance.vmd"}
    assert rapi.getInputName() == str(files / "a.fmt")


# --- loading ---

def test_load_file_picks_the_first_accepting_handler(files):
    calls = []
    for name, accept in (("A", False), ("B", True), ("C", True)):
        h = noesis.register(name, ".fmt")
        noesis.setHandlerTypeCheck(h, lambda data, accept=accept: 1 if accept else 0)
        noesis.setHandlerLoadModel(h, lambda data, mdlList, name=name: calls.append(name) or mdlList.append(
            triangleModel()) or 1)
    (files / "a.fmt").write_bytes(b"x")
    app = NoesisApplication()
    assert app.loadFile(str(files / "a.fmt")).name == "B"
    assert calls == ["B"] and len(app.models) == 1


def test_defer_to_other_handler(files):
    def check(data):
        rapi.deferToOtherHandler("Real", b"new data")
        return 1

    got = []
    h = noesis.register("Front", ".fmt")
    noesis.setHandlerTypeCheck(h, check)
    noesis.setHandlerLoadModel(h, lambda data, mdlList: 0)
    real = noesis.register("Real", ".other")
    noesis.setHandlerLoadModel(real, lambda data, mdlList: got.append(bytes(data)) or mdlList.append(triangleModel()) or 1)
    (files / "a.fmt").write_bytes(b"x")
    assert NoesisApplication().loadFile(str(files / "a.fmt")).name == "Real"
    assert got == [b"new data"]
    with pytest.raises(RuntimeError, match="DeferToOtherHandler failed"):
        rapi.deferToOtherHandler("Missing", None)


# --- rapi contexts ---

def test_push_pop_and_module_rapi(rpg):
    noesis.pushRAPIContext()
    other = rapi.rpgCreateContext()
    assert rapi.this.context is other
    noesis.popRAPIContext()
    assert rapi.this.context is rpg
    m = noesis.instantiateModule()
    assert type(m) is int
    noesis.setModuleRAPI(m)
    rapi.rpgCreateContext()
    noesis.setModuleRAPI(-1)
    assert rapi.this.context is rpg
    noesis.storeCurrentRAPI()
    rapi.rpgCreateContext()
    noesis.restoreCurrentRAPI()
    assert rapi.this.context is rpg
    noesis.freeModule(m)
    with pytest.raises(RuntimeError, match="Invalid module handle."):
        noesis.setModuleRAPI(m)


# --- textures ---

RGBA = bytes([255, 0, 0, 255, 0, 255, 0, 128, 0, 0, 255, 0, 10, 20, 30, 40])


@pytest.mark.parametrize("ext", [".png", ".tga", ".bmp", ".dds"])
def test_save_and_load_image(image_plugins, tmp_path, ext):
    tex = inc_noesis.NoeTexture("t", 2, 2, bytearray(RGBA), noesis.NOESISTEX_RGBA32)
    path = str(tmp_path / ("img" + ext))
    assert noesis.saveImageRGBA(path, tex)
    back = noesis.loadImageRGBA(path)
    assert (back.width, back.height) == (2, 2)
    # the engine's BMP reader ignores the fourth byte of 32-bit pixels: alpha is 255
    expect = bytes(255 if ext == ".bmp" and i % 4 == 3 else b for i, b in enumerate(RGBA))
    assert bytes(rapi.imageGetTexRGBA(back)) == expect


def test_png_writer_layout():
    from util import textures
    png = textures.encodePNG(RGBA, 2, 2)
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    assert struct.unpack(">4sIIBBBBB", png[12:29]) == (b"IHDR", 2, 2, 8, 6, 0, 0, 0)


def test_image_handlers_win(files):
    h = noesis.register("My PNG", ".png")
    noesis.setHandlerLoadRGBA(h, lambda data, texList: texList.append(
        inc_noesis.NoeTexture("mine", 1, 1, bytearray(4), noesis.NOESISTEX_RGBA32)) or 1)
    tex = rapi.loadTexByHandler(b"anything", ".png")
    assert tex.name == "mine"


def test_load_external_and_mdl_textures(files):
    tex = inc_noesis.NoeTexture("t", 2, 2, bytearray(RGBA), noesis.NOESISTEX_RGBA32)
    noesis.saveImageRGBA(str(files / "skin.png"), tex)
    rapi.this.lastCheckedName = str(files / "model.fmt")
    assert rapi.loadExternalTex("skin").width == 2
    assert rapi.loadExternalTex("skin.png").name == "skin.png"
    assert rapi.loadExternalTex("missing") is None
    mdl = triangleModel()
    mdl.setModelMaterials(inc_noesis.NoeModelMaterials([], [inc_noesis.NoeMaterial("mat", "skin.png")]))
    loaded = rapi.loadMdlTextures(mdl)
    assert len(loaded) == 1 and mdl.meshes[0].texRefIndex == 0


# --- archives and global data ---

def test_export_archive_file(tmp_path, capsys):
    rapi.this.exportDir = str(tmp_path)
    try:
        assert rapi.exportArchiveFile("sub\\a.bin", b"abc") == 1
        assert (tmp_path / "sub" / "a.bin").read_bytes() == b"abc"
        assert rapi.exportArchiveFileCheck("sub/a.bin") == 1
        assert rapi.exportArchiveFile("b.bin", None) == 0
    finally:
        rapi.this.exportDir = None
    with pytest.raises(RuntimeError, match="Not extracting an archive."):
        rapi.exportArchiveFileGetName("x")


def test_tool_gdata():
    rapi.toolSetGData([triangleModel()])
    assert rapi.toolGetLoadedModelCount() == 1
    assert isinstance(rapi.toolGetLoadedModel(0), inc_noesis.NoeModel)
    assert rapi.toolGetLoadedModel(1) is None
    rapi.toolFreeGData()
    assert rapi.toolGetLoadedModelCount() == 0


def test_deferred_anims():
    rapi.setDeferredAnims([1, 2])
    assert rapi.getDeferredAnims() == [1, 2]
    rapi.setDeferredAnims([])


def test_builtin_png_writer_is_the_engines():
    """The built-in .png writer uses the engine's PNG encoder (rapi.imageWritePNGBuffer), as
    openoesis' fmt_png does: adaptive filters and zlib level 1, not zlib level 6 unfiltered."""
    import numpy as np
    import rapi
    from util import textures

    rgba = np.arange(64 * 48 * 4, dtype=np.uint32).astype(np.uint8).tobytes()
    png = textures.encodePNG(rgba, 64, 48)
    assert png == bytes(rapi.imageWritePNGBuffer(rgba, 64, 48))
    assert textures.builtinRead(png, ".png") is not None


def test_save_image_from_texture(image_plugins, tmp_path):
    # openoesis' test_save_image_rgba_and_from_texture: saveImageRGBA with the options unused
    rgba = bytes([10, 20, 30, 255, 40, 50, 60, 128])
    tex = inc_noesis.NoeTexture("t", 2, 1, rgba, noesis.NOESISTEX_RGBA32)
    for options in ((), ("-opt",)):
        path = str(tmp_path / "b.tga")
        assert noesis.saveImageFromTexture(path, tex, *options) is True
        assert bytes(rapi.imageGetTexRGBA(noesis.loadImageRGBA(path))) == rgba
    assert noesis.saveImageFromTexture(str(tmp_path / "e.nowriter"), tex) is False
