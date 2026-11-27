"""The preview's text overlays, as openoesis-gui's (crates/openoesis-app/src/app.rs): the key
feedback in the top-left corner (paint_flash), plus the text drawing it shares with the help
icon (pygame fonts blitted with glDrawPixels in a window-pixel ortho pass).

The pure logic (Flash) has no GL or pygame dependency; times are time.monotonic() seconds."""
import time
from contextlib import contextmanager


def now():
    return time.monotonic()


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
    alpha), fading out. Sizes in window pixels times `scale`."""

    def __init__(self, scale=1, flash=None):
        self.scale = scale
        self.flash = flash if flash is not None else Flash()
        self.text = Text()
        self._fonts = None

    def fonts(self):
        if self._fonts is None:
            import pygame
            pygame.font.init()
            # pygame's default font at 22 is about egui's 16 px proportional
            self._fonts = (pygame.font.Font(None, 22 * self.scale),)
        return self._fonts

    def draw(self, size, at=None):
        at = now() if at is None else at
        flash = self.flash.current(at)
        if flash is None:
            return
        with orthoPass(size):
            self.drawFlash(size, *flash)

    def drawFlash(self, size, text, alpha):
        s = self.scale
        data, (w, h) = self.text.render(self.fonts()[0], text, (255, 255, 255))
        x, y = 16 * s, 12 * s
        rect(x - 8 * s, y - 4 * s, x + w + 8 * s, y + h + 4 * s, (0.0, 0.0, 0.0, 140 / 255.0 * alpha))
        self.text.blit(data, w, h, x, y, size, alpha)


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
