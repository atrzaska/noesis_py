"""The preview's text overlays: the text drawing shared with the help icon (pygame fonts
blitted with glDrawPixels in a window-pixel ortho pass)."""
from contextlib import contextmanager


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
