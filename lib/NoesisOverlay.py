"""The preview's text overlays, as openoesis-gui's (crates/openoesis-app/src/app.rs): the key
feedback in the top-left corner (paint_flash) and the newest log lines in the bottom-left
corner (paint_recent_log), plus the text drawing they share with the help icon (pygame fonts
blitted with glDrawPixels in a window-pixel ortho pass).

The pure logic (RecentLog, Flash, wrapLine) has no GL or pygame dependency; times are
time.monotonic() seconds."""
import sys
import time
from contextlib import contextmanager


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
    dropped (pygame can't render them)."""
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

class Text:
    """Text rendered with pygame fonts and blitted with glDrawPixels; renders are cached."""

    def __init__(self):
        self._cache = {}

    def render(self, font, string, colour, bold=False):
        """(RGBA bytes bottom row first, (w, h)) of `string`."""
        import pygame
        key = (id(font), string, colour, bold)
        if key not in self._cache:
            if len(self._cache) > 512:
                self._cache.clear()
            font.set_bold(bold)
            surf = font.render(string, True, colour)
            font.set_bold(False)
            self._cache[key] = (pygame.image.tobytes(surf, "RGBA", True), surf.get_size())
        return self._cache[key]

    @staticmethod
    def blit(data, w, h, x, y, size, alpha=1.0):
        """RGBA pixels at window position (x, y from the top-left), their alpha times
        `alpha`."""
        from OpenGL.GL import glWindowPos2i, glDrawPixels, glPixelTransferf, GL_RGBA, GL_UNSIGNED_BYTE, GL_ALPHA_SCALE
        if alpha < 1.0:
            glPixelTransferf(GL_ALPHA_SCALE, alpha)
        glWindowPos2i(int(x), int(size[1] - y - h))
        glDrawPixels(w, h, GL_RGBA, GL_UNSIGNED_BYTE, data)
        if alpha < 1.0:
            glPixelTransferf(GL_ALPHA_SCALE, 1.0)


def rect(x0, y0, x1, y1, colour):
    """A filled rectangle (window pixels, y down) in an ortho pass."""
    from OpenGL.GL import glColor4f, glBegin, glEnd, glVertex2f, GL_QUADS
    glColor4f(*colour)
    glBegin(GL_QUADS)
    glVertex2f(x0, y0)
    glVertex2f(x1, y0)
    glVertex2f(x1, y1)
    glVertex2f(x0, y1)
    glEnd()


@contextmanager
def orthoPass(size):
    """Draw in window pixels (origin top-left) over the frame, blended, without depth, lighting
    or textures; the GL state is restored after."""
    from OpenGL.GL import (glPushAttrib, glPopAttrib, glDisable, glEnable, glBlendFunc, glPolygonMode,
                           glMatrixMode, glPushMatrix, glPopMatrix, glLoadIdentity, glOrtho, glUseProgram,
                           GL_ALL_ATTRIB_BITS, GL_LIGHTING, GL_DEPTH_TEST, GL_CULL_FACE, GL_TEXTURE_2D, GL_BLEND,
                           GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA, GL_FRONT_AND_BACK, GL_FILL, GL_PROJECTION,
                           GL_MODELVIEW)
    glPushAttrib(GL_ALL_ATTRIB_BITS)
    try:
        glUseProgram(0)
    except Exception:
        pass
    glDisable(GL_LIGHTING)
    glDisable(GL_DEPTH_TEST)
    glDisable(GL_CULL_FACE)
    glDisable(GL_TEXTURE_2D)
    glEnable(GL_BLEND)
    glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
    glPolygonMode(GL_FRONT_AND_BACK, GL_FILL)
    glMatrixMode(GL_PROJECTION)
    glPushMatrix()
    glLoadIdentity()
    glOrtho(0, size[0], size[1], 0, -1, 1)
    glMatrixMode(GL_MODELVIEW)
    glPushMatrix()
    glLoadIdentity()
    try:
        yield
    finally:
        glMatrixMode(GL_PROJECTION)
        glPopMatrix()
        glMatrixMode(GL_MODELVIEW)
        glPopMatrix()
        glPopAttrib()


class Overlays:
    """Draws the flash message (top-left: white, 16 px proportional, on a black box at 140/255
    alpha) and the recent log lines (bottom-left: 12 px monospace, errors red), each fading
    out. Sizes in window pixels times `scale`."""

    MONOSPACE = "menlo,dejavusansmono,consolas,couriernew,monospace"

    def __init__(self, scale=1, flash=None, recent=None):
        self.scale = scale
        self.flash = flash if flash is not None else Flash()
        self.log = recent if recent is not None else log
        self.text = Text()
        self._fonts = None

    def fonts(self):
        if self._fonts is None:
            import pygame
            pygame.font.init()
            mono = pygame.font.match_font(self.MONOSPACE)
            # pygame's default font at 22 is about egui's 16 px proportional
            self._fonts = (pygame.font.Font(None, 22 * self.scale), pygame.font.Font(mono, 12 * self.scale))
        return self._fonts

    def draw(self, size, at=None):
        at = now() if at is None else at
        flash = self.flash.current(at)
        lines = self.log.visible(at)
        if flash is None and not lines:
            return
        with orthoPass(size):
            if flash is not None:
                self.drawFlash(size, *flash)
            if lines:
                self.drawLog(size, lines)

    def drawFlash(self, size, text, alpha):
        s = self.scale
        data, (w, h) = self.text.render(self.fonts()[0], text, (255, 255, 255))
        x, y = 16 * s, 12 * s
        rect(x - 8 * s, y - 4 * s, x + w + 8 * s, y + h + 4 * s, (0.0, 0.0, 0.0, 140 / 255.0 * alpha))
        self.text.blit(data, w, h, x, y, size, alpha)

    def drawLog(self, size, lines):
        s = self.scale
        font = self.fonts()[1]
        charW = max(font.size("M")[0], 1)
        rowH = font.get_linesize()
        y = size[1] - 12 * s
        x = 16 * s
        for text, error, alpha in reversed(lines):
            colour = (255, 120, 120) if error else (230, 230, 230)
            rows = wrapLine(text, (size[0] - 48 * s) // charW)
            height = rowH * len(rows)
            y -= height + 4 * s
            width = max(font.size(r)[0] for r in rows)
            rect(x - 6 * s, y - 2 * s, x + width + 6 * s, y + height + 2 * s, (0.0, 0.0, 0.0, 140 / 255.0 * alpha))
            for i, row in enumerate(rows):
                if row:
                    data, (w, h) = self.text.render(font, row, colour)
                    self.text.blit(data, w, h, x, y + i * rowH, size, alpha)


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
