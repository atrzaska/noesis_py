"""The preview's text overlays, as openoesis-gui's (crates/openoesis-app/src/app.rs): the key
feedback in the top-left corner (paint_flash) and the newest log lines in the bottom-left
corner (paint_recent_log), plus the text drawing they share with the help icon (egui's fonts
rendered to images by util/ttf.py, drawn by NoesisRenderer.present as textured quads over the
preview).

The pure logic (RecentLog, Flash, wrapLine) has no GPU dependency; times are time.monotonic()
seconds."""
import math
import sys
import time


def now():
    return time.monotonic()


class RecentLog:
    """The log lines (text, error, when last written to), as openoesis' Log: text is split
    into lines, a line without its newline yet stays open and later text of the same kind
    (output / error) is appended to it (and renews its time)."""

    #: lines kept (only the newest MAX_LINES are shown)
    LIMIT = 200
    #: shown for SHOW seconds after the line was written, fading over the last FADE seconds
    SHOW = 5.0
    FADE = 1.0
    MAX_LINES = 8

    def __init__(self):
        self.lines = []
        self.openLine = False

    def push(self, text, error=False, at=None):
        at = now() if at is None else at
        for i, part in enumerate(text.split("\n")):
            if i > 0:
                self.openLine = False
            if not part:
                continue
            last = self.lines[-1] if self.lines else None
            if last is not None and self.openLine and last[1] == error:
                self.lines[-1] = (last[0] + part, error, at)
            else:
                self.lines.append((part, error, at))
            self.openLine = True
        if text.endswith("\n"):
            self.openLine = False
        del self.lines[:-self.LIMIT]

    def renew(self, at=None):
        """Show the lines written so far from `at` on (the window opens after the files were
        loaded; their messages show for SHOW seconds from then)."""
        at = now() if at is None else at
        self.lines = [(text, error, at) for text, error, _ in self.lines]

    def visible(self, at=None):
        """(text, error, alpha) of the lines shown at `at`, oldest first (newest at the
        bottom): the newest MAX_LINES still younger than SHOW."""
        at = now() if at is None else at
        shown = []
        for text, error, written in reversed(self.lines[-self.MAX_LINES:]):
            age = at - written
            if age >= self.SHOW:
                break
            shown.append((text, error, min((self.SHOW - age) / self.FADE, 1.0)))
        return shown[::-1]


class Flash:
    """The key feedback ("exposure 1.00", "skeleton on"): shown for SHOW seconds, fading over
    the last FADE."""

    SHOW = 2.0
    FADE = 0.5

    def __init__(self):
        self.text = None
        self.at = 0.0

    def set(self, text, at=None):
        self.text = text
        self.at = now() if at is None else at

    def current(self, at=None):
        """(text, alpha), or None once it's gone."""
        if self.text is None:
            return None
        age = (now() if at is None else at) - self.at
        if age >= self.SHOW:
            self.text = None
            return None
        return self.text, min((self.SHOW - age) / self.FADE, 1.0)


def wrapLine(text, width):
    """`text` in rows of at most `width` characters (a monospaced font), breaking after the
    last space that fits, else mid-word. Tabs become spaces, other control characters are
    dropped."""
    text = "".join(c for c in text.replace("\t", "    ") if c >= " ")
    width = max(int(width), 1)
    rows = []
    while len(text) > width:
        cut = text.rfind(" ", 0, width + 1)
        if cut <= 0:
            rows.append(text[:width])
            text = text[width:]
        else:
            rows.append(text[:cut])
            text = text[cut + 1:]
    rows.append(text)
    return rows


class Tee:
    """sys.stdout / sys.stderr replacement: everything is written to the original stream as
    before and goes to the log for the overlay too."""

    def __init__(self, stream, log, error):
        self.stream = stream
        self.log = log
        self.error = error

    def write(self, text):
        n = self.stream.write(text)
        try:
            self.log.push(str(text), self.error)
        except Exception:
            pass
        return n

    def flush(self):
        self.stream.flush()

    def __getattr__(self, name):
        return getattr(self.stream, name)


#: what plugins and the viewer print, for the log overlay (captureOutput)
log = RecentLog()


def captureOutput():
    """Tee sys.stdout and sys.stderr into `log` (once)."""
    if not isinstance(sys.stdout, Tee):
        sys.stdout = Tee(sys.stdout, log, False)
    if not isinstance(sys.stderr, Tee):
        sys.stderr = Tee(sys.stderr, log, True)


# --- drawing ---------------------------------------------------------------------------------

class Image:
    """RGBA pixels (top row first) to draw over the preview; `key` names them for the
    renderer's texture cache."""

    def __init__(self, key, data, width, height):
        self.key, self.data, self.width, self.height = key, data, width, height


class Layer:
    """What is drawn over the preview this frame, in target pixels (y down): textured or plain
    rectangles, tinted (NoesisRenderer.present draws them in order, blended)."""

    def __init__(self):
        self.items = []

    def rect(self, x0, y0, x1, y1, colour):
        """A filled rectangle."""
        self.items.append(("rect", (x0, y0, x1, y1), (0.0, 0.0, 1.0, 1.0), tuple(colour), None))

    def image(self, image, x, y, alpha=1.0):
        """An Image at (x, y from the top-left), its alpha times `alpha`."""
        x, y = int(round(x)), int(round(y))
        self.items.append(("image", (x, y, x + image.width, y + image.height), (0.0, 0.0, 1.0, 1.0),
                           (1.0, 1.0, 1.0, alpha), image))


def eguiSize(points, scale):
    """A font size in pixels as egui rounds it (scale_in_pixels.round(): halves away from 0)."""
    return int(math.floor(points * scale + 0.5))


def face(monospace, points, scale=1):
    """The font openoesis-gui draws with (egui's Ubuntu-Light, or Hack for monospace) at
    `points` egui points."""
    from util import ttf
    return ttf.Face(ttf.MONOSPACE if monospace else ttf.PROPORTIONAL, eguiSize(points, scale))


class Text:
    """Text rendered with util/ttf.py Faces into Images; renders are cached."""

    def __init__(self):
        self._cache = {}

    def render(self, font, string, colour, bold=False):
        """The Image of `string` in the Face `font`."""
        key = ("text", id(font), string, colour, bold)
        if key not in self._cache:
            if len(self._cache) > 512:
                self._cache.clear()
            w, h, rgba = font.render(string, colour, bold)
            self._cache[key] = Image(key, rgba, w, h)
        return self._cache[key]


class Overlays:
    """Draws the flash message (top-left: white, 16 px proportional, on a black box at 140/255
    alpha) and the recent log lines (bottom-left: 12 px monospace, errors red), each fading
    out. Sizes in window pixels times `scale`."""

    def __init__(self, scale=1, flash=None, recent=None):
        self.scale = scale
        self.flash = flash if flash is not None else Flash()
        self.log = recent if recent is not None else log
        #: ` hides / shows the log lines (openoesis-gui's log window key)
        self.showLog = True
        self.text = Text()
        self._fonts = None

    def fonts(self):
        if self._fonts is None:
            self._fonts = (face(False, 16, self.scale), face(True, 12, self.scale))
        return self._fonts

    def draw(self, layer, size, at=None):
        """Into `layer` (a Layer) over a preview of `size` pixels."""
        at = now() if at is None else at
        flash = self.flash.current(at)
        lines = self.log.visible(at) if self.showLog else []
        if flash is not None:
            self.drawFlash(layer, *flash)
        if lines:
            self.drawLog(layer, size, lines)

    def drawFlash(self, layer, text, alpha):
        s = self.scale
        image = self.text.render(self.fonts()[0], text, (255, 255, 255))
        w, h = image.width, image.height
        x, y = 16 * s, 12 * s
        layer.rect(x - 8 * s, y - 4 * s, x + w + 8 * s, y + h + 4 * s, (0.0, 0.0, 0.0, 140 / 255.0 * alpha))
        layer.image(image, x, y, alpha)

    def drawLog(self, layer, size, lines):
        s = self.scale
        font = self.fonts()[1]
        charW = max(int(math.ceil(font.width("M"))), 1)
        rowH = font.lineHeight
        y = size[1] - 12 * s
        x = 16 * s
        for text, error, alpha in reversed(lines):
            colour = (255, 120, 120) if error else (230, 230, 230)
            rows = wrapLine(text, (size[0] - 48 * s) // charW)
            height = rowH * len(rows)
            y -= height + 4 * s
            width = max(font.textSize(r)[0] for r in rows)
            layer.rect(x - 6 * s, y - 2 * s, x + width + 6 * s, y + height + 2 * s, (0.0, 0.0, 0.0, 140 / 255.0 * alpha))
            for i, row in enumerate(rows):
                if row:
                    layer.image(self.text.render(font, row, colour), x, y + i * rowH, alpha)


# --- the playback keys' feedback (openoesis-gui's flash texts) --------------------------------

def frameLabel(animator):
    """After a seek or a frame step: "frame 1988 / 11520"."""
    return "frame %d / %d" % (int(animator.frame), animator.anim.numFrames)


def animationLabel(animator):
    """After Up / Down: "animation 2 / 5: name"."""
    return "animation %d / %d: %s" % (animator.current + 1, len(animator.anims), animator.anim.name)


def windowTitle(paths):
    """The window title: the app and the files shown ("Noesis-Py - model.pmx")."""
    import os
    names = [os.path.basename(p) for p in paths if p]
    return "Noesis-Py" + (" - " + ", ".join(names) if names else "")
