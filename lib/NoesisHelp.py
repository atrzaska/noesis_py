"""The viewer's help icon: a "?" ring in the top-right corner of the preview that lists the
controls while the mouse is over it (shown right away, as openoesis-gui's)."""
import pygame
from OpenGL.GL import *
from NoesisOverlay import Text, orthoPass, rect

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
    ("F2", "next model of a file with several"),
    ("M", "draw all models"),
    ("B", "background colour"),
    ("F12, Cmd/Ctrl+Shift+S", "save screenshot"),
    ("Esc", "quit"),
]

MOUSE_HELP = ["Mouse: left drag rotates, right / middle drag pans, wheel zooms."]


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

    def fonts(self):
        if self._fonts is None:
            pygame.font.init()
            self._fonts = (pygame.font.Font(None, 22 * self.scale), pygame.font.Font(None, 17 * self.scale))
            self._fonts[1].set_bold(False)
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

    def blit(self, data, w, h, x, y, size):
        """RGBA text at window position (x, y from the top-left)."""
        Text.blit(data, w, h, x, y, size)

    def draw(self, size, mouse):
        with orthoPass(size):
            hovered = self.hovered(size, mouse)
            self.drawIcon(size, hovered)
            if hovered:
                self.drawPanel(size)

    def drawIcon(self, size, hovered):
        import math
        x, y, s = self.rect(size)
        cx, cy, r = x + s / 2.0, y + s / 2.0, s / 2.0
        n = 48
        if hovered:
            # only the ring and the "?" over the preview; a faint fill while hovered
            glColor4f(1.0, 1.0, 1.0, 30 / 255.0)
            glBegin(GL_TRIANGLE_FAN)
            glVertex2f(cx, cy)
            for i in range(n + 1):
                a = 2 * math.pi * i / n
                glVertex2f(cx + r * math.cos(a), cy + r * math.sin(a))
            glEnd()
        glColor4f(220 / 255.0, 220 / 255.0, 220 / 255.0, 1.0)
        glLineWidth(1.5 * self.scale)
        glEnable(GL_LINE_SMOOTH)
        glBegin(GL_LINE_LOOP)
        for i in range(n):
            a = 2 * math.pi * i / n
            glVertex2f(cx + r * math.cos(a), cy + r * math.sin(a))
        glEnd()
        data, (w, h) = self.text(self.fonts()[0], "?", (255, 255, 255))
        self.blit(data, w, h, cx - w / 2.0, cy - h / 2.0, size)

    def drawPanel(self, size):
        font = self.fonts()[1]
        pad, gap = self.PAD * self.scale, 12 * self.scale
        rows = [(self.text(font, k, (255, 255, 255), True), self.text(font, d, (210, 210, 210))) for k, d in self.keybinds]
        notes = [self.text(font, l, (210, 210, 210)) for l in MOUSE_HELP]
        keyW = max(k[1][0] for k, _ in rows)
        descW = max(d[1][0] for _, d in rows)
        lineH = max(max(k[1][1], d[1][1]) for k, d in rows) + 4 * self.scale
        width = int(max(keyW + gap + descW, max(n[1][0] for n in notes)) + 2 * pad)
        height = int(lineH * (len(rows) + len(notes)) + 6 * self.scale + 2 * pad)
        x0, y0, s = self.rect(size)
        left, top = max(0, x0 + s - width), y0 + s + 6 * self.scale
        rect(left, top, left + width, top + height, (0.06, 0.06, 0.07, 0.92))
        y = top + pad
        for (kd, (kw, kh)), (dd, (dw, dh)) in rows:
            self.blit(kd, kw, kh, left + pad, y, size)
            self.blit(dd, dw, dh, left + pad + keyW + gap, y, size)
            y += lineH
        y += 6 * self.scale
        for nd, (nw, nh) in notes:
            self.blit(nd, nw, nh, left + pad, y, size)
            y += lineH
