"""The overlays' text and icon drawing without pygame: the TrueType rasterizer (lib/util/ttf.py)
with egui's fonts (lib/fonts), the overlay text (NoesisOverlay) and the help icon's ring and
panel (NoesisHelp)."""
import os
import subprocess
import sys

import numpy as np
import pytest

import NoesisHelp
import NoesisOverlay as ov
from util import ttf


def rgba(image):
    return np.frombuffer(bytes(image.data), np.uint8).reshape(image.height, image.width, 4)


# --- the font files --------------------------------------------------------------------------

def test_bundled_fonts_and_licences():
    for name in ("Ubuntu-Light.ttf", "UFL.txt", "Hack-Regular.ttf", "Hack-Regular.txt"):
        assert os.path.isfile(os.path.join(ttf.FONTS, name))


def test_font_tables():
    f = ttf.Font.load(ttf.PROPORTIONAL)
    assert (f.unitsPerEm, f.ascender, f.descender, f.lineGap) == (1000, 932, -189, 28)
    a = f.glyphIndex("A")
    assert a and f.glyphIndex("B") not in (0, a)
    assert f.advance(f.glyphIndex(" ")) > 0
    # every contour of a simple glyph is closed and has on-curve points
    for contour in f.outline(a):
        assert any(on for _, _, on in contour)
    # an accented letter is a composite glyph: its base letter's outline plus the accent
    e, eacute = f.outline(f.glyphIndex("e")), f.outline(f.glyphIndex("é"))
    assert len(eacute) > len(e)
    # characters the font lacks map to glyph 0 (.notdef, drawn as a box)
    assert f.glyphIndex("式") == 0
    mono = ttf.Font.load(ttf.MONOSPACE)
    assert len({mono.advance(mono.glyphIndex(c)) for c in "iMW .:"}) == 1


def test_egui_sizes():
    """egui's font size is ascent - descent in pixels (ab_glyph's PxScale); the row is the
    rounded ascent - descent + line gap."""
    face = ttf.Face(ttf.PROPORTIONAL, 16)
    assert face.scale == pytest.approx(16 / 1121.0)
    assert (face.ascent, face.descent, face.lineGap, face.lineHeight) == (13, -3, 0, 16)
    assert ov.eguiSize(12.5, 1) == 13 and ov.eguiSize(16, 2) == 32 and ov.eguiSize(12.5, 3) == 38


# --- the rasterizer --------------------------------------------------------------------------

def square(r, x0, y0, x1, y1):
    r.line(x0, y0, x1, y0)
    r.line(x1, y0, x1, y1)
    r.line(x1, y1, x0, y1)
    r.line(x0, y1, x0, y0)


def test_rasterizer_exact_area():
    r = ttf.Rasterizer(4, 4)
    square(r, 1, 1, 3, 3)
    cov = r.coverage()
    assert cov[1:3, 1:3].tolist() == [[1, 1], [1, 1]] and cov.sum() == 4
    # half-pixel edges give half coverage, the total is the area
    r = ttf.Rasterizer(4, 4)
    square(r, 0.5, 0.5, 2.5, 1.5)
    cov = r.coverage()
    assert cov[0].tolist() == pytest.approx([0.25, 0.5, 0.25, 0])
    assert cov.sum() == pytest.approx(2.0)
    # a triangle: area 4.5, winding either way
    for points in (((0, 0), (3, 0), (0, 3)), ((0, 0), (0, 3), (3, 0))):
        r = ttf.Rasterizer(4, 4)
        for (ax, ay), (bx, by) in zip(points, points[1:] + points[:1]):
            r.line(ax, ay, bx, by)
        assert r.coverage().sum() == pytest.approx(4.5, abs=1e-5)


def test_rasterizer_quad_curves():
    """A quarter disc from three quadratic segments: about pi r^2 / 4."""
    r = ttf.Rasterizer(20, 20)
    r.line(0, 0, 0, 16)
    last = (0.0, 16.0)
    for i in range(3):
        a0, a1 = np.radians(90 - 30 * i), np.radians(60 - 30 * i)
        mid = (a0 + a1) / 2
        control = (16 / np.cos(np.radians(15)) * np.cos(mid), 16 / np.cos(np.radians(15)) * np.sin(mid))
        end = (16 * np.cos(a1), 16 * np.sin(a1))
        r.quad(last, control, end)
        last = end
    r.line(last[0], last[1], 0, 0)
    assert r.coverage().sum() == pytest.approx(np.pi * 256 / 4, rel=0.02)


# --- text ------------------------------------------------------------------------------------

def test_render_text():
    face = ttf.Face(ttf.PROPORTIONAL, 16)
    w, h, data = face.render("Hello", (255, 255, 255))
    px = np.frombuffer(data, np.uint8).reshape(h, w, 4)
    assert h == 16 and w == int(np.ceil(face.width("Hello")))
    assert (px[..., :3] == 255).all() and px[..., 3].max() >= 250 and px[..., 3].min() == 0
    # alpha is egui's 2c - c^2 of the coverage
    cov = face.coverage("Hello")
    assert np.abs(px[..., 3] - np.round((2 * cov - cov * cov) * 255)).max() <= 1
    # ink sits between the ascent and the descent
    rows = np.nonzero(px[..., 3].max(axis=1))[0]
    assert rows.min() >= 1 and rows.max() <= 13
    # bold is wider by a pixel a glyph at this size, and darker
    wb, hb, bold = face.render("Hello", (255, 255, 255), True)
    assert wb == w + 5 and np.frombuffer(bold, np.uint8)[3::4].astype(int).sum() > px[..., 3].astype(int).sum()
    assert face.render("", (0, 0, 0))[:2] == (0, 16)


def test_monospace_columns():
    face = ttf.Face(ttf.MONOSPACE, 12)
    assert face.width("MMMM") == pytest.approx(4 * face.width("i"))
    assert face.lineHeight == 12  # round(9.57) - round(-2.43) + 0


def test_text_cache():
    text = ov.Text()
    face = ov.face(False, 16)
    a = text.render(face, "frame 1 / 2", (255, 255, 255))
    assert text.render(face, "frame 1 / 2", (255, 255, 255)) is a
    assert text.render(face, "frame 1 / 2", (255, 255, 255), True) is not a
    assert rgba(a).shape == (16, a.width, 4)


def test_overlays_draw_flash_and_log():
    log = ov.RecentLog()
    log.push("one\n", at=0.0)
    log.push("an error line\n", error=True, at=0.0)
    flash = ov.Flash()
    flash.set("exposure 1.00", at=0.0)
    layer = ov.Layer()
    ov.Overlays(1, flash, log).draw(layer, (640, 360), at=0.5)
    kinds = [item[0] for item in layer.items]
    assert kinds == ["rect", "image", "rect", "image", "rect", "image"]
    flashBox, flashText = layer.items[0], layer.items[1]
    assert flashText[1][:2] == (16, 12) and flashText[4].height == 16
    # the box is the text padded by 8 x 4
    assert flashBox[1] == (8, 8, 16 + flashText[4].width + 8, 12 + 16 + 4)
    # log lines: 12 px Hack rows, errors red, newest at the bottom
    error, line = layer.items[3], layer.items[5]
    assert error[4].height == line[4].height == 12
    assert tuple(rgba(error[4])[0, 0, :3]) == (255, 120, 120) and tuple(rgba(line[4])[0, 0, :3]) == (230, 230, 230)
    assert error[1][1] == 360 - 12 - (12 + 4) and line[1][1] == error[1][1] - (12 + 4)


# --- the help icon ---------------------------------------------------------------------------

def test_ring_image():
    side = 26
    px = np.frombuffer(NoesisHelp.ringImage(side, 11.0, 1.5, (220, 220, 220)), np.uint8).reshape(side, side, 4)
    # empty centre; the ring covers 10.25..11.75 from the centre: 3/4 of pixels 23 and 24
    assert px[13, 13, 3] == 0 and px[13, 23, 3] == px[13, 24, 3] == 191
    assert px[13, 0, 3] == 0 and (px[..., :3] == 220).all()
    assert (px[..., 3] == px[::-1, :, 3]).all() and (px[..., 3] == px[:, ::-1, 3]).all()
    assert px[13, 22, 3] == px[13, 25, 3] == 0 and ((px[..., 3] > 0) & (px[..., 3] < 191)).any()
    hovered = np.frombuffer(NoesisHelp.ringImage(side, 11.0, 1.5, (220, 220, 220), (255, 255, 255, 30)),
                            np.uint8).reshape(side, side, 4)
    assert tuple(hovered[13, 13]) == (255, 255, 255, 30)
    assert hovered[13, 23, 3] > px[13, 23, 3]


def test_help_icon_draws_without_pygame():
    icon = NoesisHelp.HelpIcon()
    layer = ov.Layer()
    x, y, s = icon.rect((1280, 720))
    icon.draw(layer, (1280, 720), (x + s // 2, y + s // 2))
    images = [item[4] for item in layer.items if item[0] == "image"]
    assert images[0].width == images[0].height == 22 + 4                # the ring
    assert images[1].height == 15                                       # "?" at egui's 15
    rows = len(NoesisHelp.KEYBINDS)
    # keys (bold, white) and descriptions, then the mouse notes
    assert len(images) == 2 + 2 * rows + len(NoesisHelp.MOUSE_HELP)
    assert all(i.height == 13 for i in images[2:])                      # egui's 12.5 body
    assert "pygame" not in sys.modules


def test_viewer_modules_never_import_pygame(tmp_path):
    """The overlays, the help icon, the texture readers and the screenshot writer, with any
    `import pygame` failing."""
    lib = os.path.dirname(ov.__file__)
    code = r"""
import sys
sys.modules["pygame"] = None
sys.path.insert(0, %r)
import numpy as np
import NoesisOverlay as ov, NoesisHelp, NoesisViewer
from util import textures
layer = ov.Layer()
f = ov.Flash(); f.set("x", at=0.0)
ov.Overlays(1, f, ov.RecentLog()).draw(layer, (100, 100), at=0.0)
NoesisHelp.HelpIcon().draw(layer, (100, 100), (79, 21))
png = textures.encodePNG(bytes(range(16)), 2, 2)
assert textures.builtinRead(png, ".png").width == 2
NoesisViewer.saveImage(%r, bytes(16), (2, 2))
print("ok")
""" % (lib, str(tmp_path / "shot.png"))
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=lib)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip().endswith("ok")
    assert (tmp_path / "shot.png").read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
