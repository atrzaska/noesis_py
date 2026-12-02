"""The viewer's help icon: a "?" ring in the top-right corner of the preview that lists the
controls while the mouse is over it (shown right away, as openoesis-gui's)."""
import numpy as np

from NoesisOverlay import Image, Text, face

#: (keys, what they do), in the order the help lists them
KEYBINDS = [
    ("Space", "play / pause"),
    ("Left / Right", "seek 5 s back / forward"),
    (", / .", "pause, step one frame back / forward"),
    ("Up / Down", "next / previous animation"),
    ("R", "bind pose"),
    ("[ / ]", "exposure down / up (\\ resets)"),
    ("L", "lighting"),
    ("1", "lighting: off / simple / per-pixel"),
    ("2", "shadows (not in Noesis)"),
    ("O", "occlusion + lightmaps"),
    ("3 / N", "normal maps"),
    ("4", "specular + reflections"),
    ("5", "vertex colours"),
    ("6", "rim light"),
    ("7", "transparency"),
    ("8", "ambient light"),
    ("9", "gamma correction"),
    ("0", "view: final, normals, shadow mask, lighting only, albedo only, clay"),
    ("- / =", "build the shading step by step (clay -> final)"),
    ("T", "textures"),
    ("W", "wireframe"),
    ("S", "skeleton"),
    ("V", "face culling"),
    ("X", "center the model at the current frame"),
    ("Z", "reset the camera"),
    ("`", "log lines on / off"),
    ("F", "fullscreen (F or Esc to leave)"),
    ("F2", "next model of a file with several"),
    ("F5", "reload with the same options"),
    ("M", "draw all models"),
    ("B", "background colour"),
    ("F12, Cmd/Ctrl+Shift+S", "save screenshot"),
    ("Esc", "leave fullscreen, else quit"),
]

MOUSE_HELP = ["Mouse: left drag rotates around the surface at the view centre,", "right / middle drag pans, wheel zooms."]


def helpText(keybinds=KEYBINDS):
    """The controls as plain text (printed when the viewer starts)."""
    width = max(len(k) for k, _ in keybinds)
    return "\n".join(["Controls:"] + ["  %-*s  %s" % (width, k, d) for k, d in keybinds] + ["  " + l for l in MOUSE_HELP])


class HelpIcon:
    """Draws the icon and, while hovered, the controls. Sizes in window pixels."""

    SIZE = 22
    MARGIN = 10
    PAD = 10

    def __init__(self, scale=1, keybinds=KEYBINDS):
        self.scale = scale
        self.keybinds = keybinds
        self._fonts = None
        self._text = Text()
        self._icons = {}

    def fonts(self):
        """The "?" (egui proportional 15) and the panel's text (egui's body size, 12.5)."""
        if self._fonts is None:
            self._fonts = (face(False, 15, self.scale), face(False, 12.5, self.scale))
        return self._fonts

    def rect(self, size):
        """The icon's square (x, y from the top, side)."""
        s, m = self.SIZE * self.scale, self.MARGIN * self.scale
        return (size[0] - s - m, m, s)

    def hovered(self, size, mouse):
        x, y, s = self.rect(size)
        cx, cy = x + s / 2.0, y + s / 2.0
        return mouse is not None and (mouse[0] - cx) ** 2 + (mouse[1] - cy) ** 2 <= (s / 2.0 + 2) ** 2

    def text(self, font, string, colour, bold=False):
        return self._text.render(font, string, colour, bold)

    def draw(self, layer, size, mouse):
        """Into `layer` (NoesisOverlay.Layer) over a preview of `size` pixels."""
        hovered = self.hovered(size, mouse)
        self.drawIcon(layer, size, hovered)
        if hovered:
            self.drawPanel(layer, size)

    def iconImage(self, hovered):
        """The ring (a faint fill while hovered), antialiased, with a 2 pixel margin."""
        key = ("help icon", self.scale, hovered)
        if self._icons.get(key) is None:
            s = self.SIZE * self.scale
            side = s + 4
            rgba = ringImage(side, s / 2.0, 1.5 * self.scale, (220, 220, 220), (255, 255, 255, 30) if hovered else None)
            self._icons[key] = Image(key, rgba, side, side)
        return self._icons[key]

    def drawIcon(self, layer, size, hovered):
        x, y, s = self.rect(size)
        cx, cy = x + s / 2.0, y + s / 2.0
        icon = self.iconImage(hovered)
        layer.image(icon, cx - icon.width / 2.0, cy - icon.height / 2.0)
        mark = self.text(self.fonts()[0], "?", (255, 255, 255))
        layer.image(mark, cx - mark.width / 2.0, cy - mark.height / 2.0)

    def drawPanel(self, layer, size):
        font = self.fonts()[1]
        pad, gap = self.PAD * self.scale, 12 * self.scale
        rows = [(self.text(font, k, (255, 255, 255), True), self.text(font, d, (210, 210, 210))) for k, d in self.keybinds]
        notes = [self.text(font, l, (210, 210, 210)) for l in MOUSE_HELP]
        keyW = max(k.width for k, _ in rows)
        descW = max(d.width for _, d in rows)
        lineH = max(max(k.height, d.height) for k, d in rows) + 4 * self.scale
        width = int(max(keyW + gap + descW, max(n.width for n in notes)) + 2 * pad)
        height = int(lineH * (len(rows) + len(notes)) + 6 * self.scale + 2 * pad)
        x0, y0, s = self.rect(size)
        left, top = max(0, x0 + s - width), y0 + s + 6 * self.scale
        layer.rect(left, top, left + width, top + height, (0.06, 0.06, 0.07, 0.92))
        y = top + pad
        for k, d in rows:
            layer.image(k, left + pad, y)
            layer.image(d, left + pad + keyW + gap, y)
            y += lineH
        y += 6 * self.scale
        for n in notes:
            layer.image(n, left + pad, y)
            y += lineH


def ringImage(side, radius, width, colour, fill=None, samples=4):
    """RGBA bytes (side x side, not premultiplied) of a ring of `width` pixels centred on
    `radius` around the image centre, in `colour` (r, g, b), over an optional disc of
    radius `radius` in `fill` (r, g, b, a); anti-aliased with samples x samples per pixel."""
    offsets = (np.arange(samples) + 0.5) / samples
    pos = (np.arange(side)[:, None] + offsets[None, :]).reshape(-1) - side / 2.0
    d = np.hypot(pos[:, None], pos[None, :]).reshape(side, samples, side, samples)
    ring = (np.abs(d - radius) <= width / 2.0).mean(axis=(1, 3))
    rgb = np.empty((side, side, 3), np.float64)
    rgb[:] = colour
    alpha = ring
    if fill is not None:
        disc = (d <= radius).mean(axis=(1, 3)) * (fill[3] / 255.0)
        alpha = ring + disc * (1.0 - ring)
        safe = np.where(alpha > 0, alpha, 1.0)
        rgb = (np.array(colour, np.float64) * ring[..., None]
               + np.array(fill[:3], np.float64) * (disc * (1.0 - ring))[..., None]) / safe[..., None]
    out = np.empty((side, side, 4), np.uint8)
    out[..., :3] = np.clip(rgb + 0.5, 0, 255).astype(np.uint8)
    out[..., 3] = np.clip(alpha * 255.0 + 0.5, 0, 255).astype(np.uint8)
    return out.tobytes()
