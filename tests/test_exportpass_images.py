"""The export pass' image operations (lib/openoesis/exportpass/images.py, as openoesis'
tests/test_exportpass_images.py; noesis.dll 180123aa0 lines
773-920): -imgresz, -imgcrop, -imgcropio, -imgcroplr, -imgcroprect, -imgmcut, -imgbicubic."""
import numpy as np
import pytest

import inc_noesis as N
import noesis
import rapi
import exporter
from NoesisApplication import parseOptions, splitArgs
from openoesis import exportpass
from openoesis.exportpass import images


def ramp(w, h):
    """A w x h RGBA32 image whose pixel (x, y) is (x, y, x + y, 255)."""
    y, x = np.mgrid[0:h, 0:w]
    return np.stack([x, y, x + y, np.full_like(x, 255)], -1).astype(np.uint8).tobytes()


def pix(data, w, x, y):
    o = (y * w + x) * 4
    return tuple(data[o:o + 4])


def run(texture, *tokens):
    options, errors = parseOptions(list(tokens))
    assert not errors
    log = []
    images.processTextures([texture], options, log.append)
    return log


def test_options_parse_with_their_numbers(clean_state):
    tokens = ["-imgresz", "8", "4", "-imgcroprect", "1", "2", "3", "4", "-imgmcut", "16", "-imgbicubic"]
    files, opts = splitArgs(["a.png"] + tokens + ["b.png"])
    assert files == ["a.png", "b.png"] and opts == tokens
    options, errors = parseOptions(opts)
    assert not errors
    assert options == {"-imgresz": ("8", "4"), "-imgcroprect": ("1", "2", "3", "4"), "-imgmcut": "16", "-imgbicubic": None}
    assert images.operations(options) == [(0, [8, 4]), (4, [1, 2, 3, 4]), (5, [16])]
    assert parseOptions(["-imgresz", "8"])[1] == ["option -imgresz needs 2 arguments"]


def test_resize_bilinear_and_bicubic(clean_state):
    src = np.random.RandomState(1).randint(0, 256, 16 * 8 * 4).astype(np.uint8).tobytes()
    t = N.NoeTexture("a", 16, 8, src)
    assert run(t, "-imgresz", "4", "4") == ["Performing resize: 16x8 to 4x4\n"]
    assert (t.width, t.height) == (4, 4)
    assert t.pixelData == bytes(rapi.imageResample(src, 16, 8, 4, 4))
    # -imgbicubic: Noesis_ResampleImageBilinear resamples bicubic, continuity 0
    t = N.NoeTexture("a", 16, 8, src)
    run(t, "-imgresz", "4", "4", "-imgbicubic")
    assert t.pixelData == bytes(rapi.imageResampleBicubic(src, 16, 8, 4, 4, 0.0))
    assert t.pixelData != bytes(rapi.imageResample(src, 16, 8, 4, 4))


@pytest.mark.parametrize("option, origin", [("-imgcrop", (3, 2)), ("-imgcropio", (0, 0)), ("-imgcroplr", (6, 4))])
def test_crop_modes(clean_state, option, origin):
    """-imgcrop centres (the engine's mode 0; Noesis' help says from upper left), -imgcropio
    starts at the origin, -imgcroplr at the lower right."""
    t = N.NoeTexture("a", 10, 8, ramp(10, 8))
    assert run(t, option, "4", "4") == ["Performing crop: 10x8 to 4x4\n"]
    assert (t.width, t.height) == (4, 4)
    ox, oy = origin
    assert all(pix(t.pixelData, 4, x, y) == (x + ox, y + oy, x + ox + y + oy, 255) for y in range(4) for x in range(4))


def test_crop_larger_than_the_image(clean_state):
    """Pixels outside the source are 0; the centre offset is a C division (-3 / 2 = -1)."""
    t = N.NoeTexture("a", 3, 2, ramp(3, 2))
    run(t, "-imgcrop", "6", "3")
    assert (t.width, t.height) == (6, 3)
    # offset (-1, 0)
    assert pix(t.pixelData, 6, 0, 0) == (0, 0, 0, 0)
    assert pix(t.pixelData, 6, 1, 0) == (0, 0, 0, 255)
    assert pix(t.pixelData, 6, 3, 1) == (2, 1, 3, 255)
    assert pix(t.pixelData, 6, 4, 0) == (0, 0, 0, 0)
    assert pix(t.pixelData, 6, 1, 2) == (0, 0, 0, 0)


def test_crop_rect(clean_state):
    t = N.NoeTexture("a", 8, 8, ramp(8, 8))
    assert run(t, "-imgcroprect", "2", "3", "5", "7") == []
    assert (t.width, t.height) == (3, 4)
    assert pix(t.pixelData, 3, 0, 0) == (2, 3, 5, 255) and pix(t.pixelData, 3, 2, 3) == (4, 6, 10, 255)
    t = N.NoeTexture("a", 8, 8, ramp(8, 8))
    assert run(t, "-imgcroprect", "5", "3", "5", "7") == ["Error: Crop rect resulted in no pixels: 0 x 4\n"]
    assert (t.width, t.height) == (8, 8) and t.pixelData == ramp(8, 8)


def test_median_cut(clean_state):
    src = ramp(16, 16)
    t = N.NoeTexture("a", 16, 16, src)
    assert run(t, "-imgmcut", "4") == ["Performing cut: 4 colors\n"]
    assert t.pixelData == bytes(rapi.imageMedianCut(src, 4, 16, 16, 4, 1))
    assert len(set(np.frombuffer(t.pixelData, np.uint32))) <= 4
    # a count below 1 does nothing
    t = N.NoeTexture("a", 16, 16, src)
    run(t, "-imgmcut", "0")
    assert t.pixelData == src


def test_operations_in_order_and_texture_becomes_rgba32(clean_state):
    """Crop then resize; the result is RGBA32 without mips or the cube map flag, also from
    another pixel type."""
    rgb = np.frombuffer(ramp(8, 8), np.uint8).reshape(-1, 4)[:, :3].tobytes()
    t = N.NoeTexture("a", 8, 8, rgb, noesis.NOESISTEX_RGB24)
    t.setFlags(noesis.NTEXFLAG_CUBEMAP | noesis.NTEXFLAG_WRAP_CLAMP)
    t.setMipCount(4)
    log = run(t, "-imgcropio", "4", "4", "-imgresz", "2", "2")
    assert log == ["Performing crop: 8x8 to 4x4\n", "Performing resize: 4x4 to 2x2\n"]
    want = rapi.imageResample(images.crop(ramp(8, 8), 8, 8, 4, 4, 0, 0), 4, 4, 2, 2)
    assert t.pixelData == bytes(want)
    assert (t.pixelType, t.mipCount, t.flags) == (noesis.NOESISTEX_RGBA32, 0, noesis.NTEXFLAG_WRAP_CLAMP)


def test_export_pass_runs_on_the_models_textures(clean_state):
    a, b = N.NoeTexture("a", 4, 4, ramp(4, 4)), N.NoeTexture("b", 8, 2, ramp(8, 2))
    mdl = N.NoeModel([], [], [], N.NoeModelMaterials([a, b], []))
    # a second model sharing the texture list: each texture is processed once
    other = N.NoeModel([], [], [], N.NoeModelMaterials([a], []))
    clean_state.invokedOptions["-imgresz"] = ("2", "2")
    log = []
    exportpass.run([mdl, other], log.append)
    assert log == ["Performing resize: 4x4 to 2x2\n", "Performing resize: 8x2 to 2x2\n"]
    assert [(t.width, t.height) for t in (a, b)] == [(2, 2), (2, 2)]
    # -imgbicubic alone has nothing to do
    clean_state.invokedOptions.clear()
    clean_state.invokedOptions["-imgbicubic"] = None
    exportpass.run([mdl], log.append)
    assert len(log) == 2


def test_image_conversion_applies_them(clean_state, tmp_path):
    """Noesis' image conversions go through the same pass: exporter.exportTextures."""
    clean_state.invokedOptions["-imgcroplr"] = ("2", "3")
    t = N.NoeTexture("in.png", 5, 5, ramp(5, 5))
    out = tmp_path / "out.png"
    assert exporter.exportTextures([t], str(out))
    back = rapi.loadTexByHandler(out.read_bytes(), ".png")
    assert (back.width, back.height) == (2, 3)
    assert pix(rapi.imageGetTexRGBA(back), 2, 0, 0) == (3, 2, 5, 255)
