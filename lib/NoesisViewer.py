import os
import sys
import time
import numpy as np
import pygame
from pygame.locals import *
from OpenGL.GL import *
import noesis
from NoesisLoader import NoesisLoader
from NoesisCamera import OrbitCamera, boundingSphere
from NoesisPreviewOptions import PreviewOptions

SCALE = int(os.getenv('SCALE', '1'))
WIDTH = 1280 * SCALE
HEIGHT = 720 * SCALE

#: B cycles the background through these (black is the default, as in Noesis)
BACKGROUNDS = [(0.0, 0.0, 0.0), (0.2, 0.2, 0.2), (0.5, 0.5, 0.5), (1.0, 1.0, 1.0), (0.25, 0.5, 1.0)]

HELP = """Controls:
  left mouse drag  rotate        right/middle drag  pan       wheel  zoom
  space            play/pause    left/right         step frame (shift: 10)
  up/down or n/p   next/previous animation          r      toggle bind pose
  l  lighting      t  textures   w  wireframe       s      skeleton
  v  face culling  x  center model                  z      reset camera
  F2 next model    m  draw all models               b      background colour
  [ ] exposure down/up           \\ exposure 1      F12    screenshot
  esc              quit"""


class PreviewFile:
    """One loaded file: its models and the preview options its load left
    (NoesisPreviewOptions.PreviewOptions)."""

    def __init__(self, path, models, options=None):
        self.path = path
        self.directory = os.path.dirname(os.path.abspath(path))
        self.models = models
        self.options = options or PreviewOptions()
        #: the model shown when the file has several (F2 cycles, as Noesis' "Cycle sub-models")
        self.selected = 0
        self.loaders = []

    def shown(self, drawAll=False):
        """Indices of the models drawn: the selected one, or all with drawAllModels (or the
        viewer's "Draw all models")."""
        if drawAll or self.options.flag("drawAllModels"):
            return list(range(len(self.loaders)))
        return [self.selected] if self.loaders else []

    def animated(self, index):
        """Models drawn but not selected stay in their bind pose without animateAllModels."""
        return index == self.selected or self.options.flag("animateAllModels")


class ViewState:
    """The viewer's switches."""

    def __init__(self):
        self.lighting = True
        self.textures = True
        self.wireframe = False
        self.skeleton = False
        # off by default, as in Noesis ("Toggle face cull")
        self.faceCull = False
        self.drawAll = False
        self.background = BACKGROUNDS[0]
        self.exposure = 1.0
        self.mirrored = False


def saveScreenshot(path, width, height):
    """The frame just drawn (back buffer) as an image file (PNG/BMP/TGA/JPEG by extension)."""
    glPixelStorei(GL_PACK_ALIGNMENT, 1)
    glReadBuffer(GL_BACK)
    data = glReadPixels(0, 0, width, height, GL_RGB, GL_UNSIGNED_BYTE)
    surface = pygame.image.frombytes(bytes(data), (width, height), "RGB", True)
    pygame.image.save(surface, path)
    print("Saved " + path)


def applyExposure(exposure):
    """Multiply the frame by `exposure` (the viewer's brightness, 1 as in Noesis) with blended
    full-screen quads: dst * e for e < 1, dst + dst * (e - 1) per doubling above."""
    if abs(exposure - 1.0) < 1e-6:
        return
    glMatrixMode(GL_PROJECTION)
    glPushMatrix()
    glLoadIdentity()
    glMatrixMode(GL_MODELVIEW)
    glPushMatrix()
    glLoadIdentity()
    glDisable(GL_DEPTH_TEST)
    glDisable(GL_LIGHTING)
    glDisable(GL_TEXTURE_2D)
    glEnable(GL_BLEND)
    remaining = exposure
    while abs(remaining - 1.0) > 1e-6:
        if remaining < 1.0:
            glBlendFunc(GL_DST_COLOR, GL_ZERO)
            c, remaining = remaining, 1.0
        else:
            step = min(remaining, 2.0)
            glBlendFunc(GL_DST_COLOR, GL_ONE)
            c, remaining = step - 1.0, remaining / step
        glColor4f(c, c, c, 1.0)
        glBegin(GL_QUADS)
        for x, y in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            glVertex2f(x, y)
        glEnd()
    glDisable(GL_BLEND)
    glEnable(GL_DEPTH_TEST)
    glColor4f(1.0, 1.0, 1.0, 1.0)
    glPopMatrix()
    glMatrixMode(GL_PROJECTION)
    glPopMatrix()
    glMatrixMode(GL_MODELVIEW)


class NoesisViewer:
    def __init__(self, files, screenshot=None, background=None, exposure=None):
        if files and not isinstance(files[0], PreviewFile):
            files = [PreviewFile(".", files)]  # a plain model list
        self.files = files
        self.screenshot = screenshot
        self.view = ViewState()
        if background is not None:
            self.view.background = tuple(background)
        if exposure is not None:
            self.view.exposure = float(exposure)
        self.message = ""
        self.size = (WIDTH, HEIGHT)

    @property
    def loaders(self):
        return [loader for f in self.files for loader in f.loaders]

    def shownLoaders(self):
        """(file, model index, loader) of every model drawn."""
        return [(f, i, f.loaders[i]) for f in self.files for i in f.shown(self.view.drawAll)]

    def posedPoints(self):
        pts = [loader.posedPositions() for _, _, loader in self.shownLoaders()]
        pts = [p for p in pts if len(p)]
        return np.concatenate(pts) if pts else np.zeros((0, 3))

    def aspect(self):
        return self.size[0] / float(self.size[1])

    def resetCamera(self):
        """Z: the default angles, framing the models shown in their bind pose."""
        pts = [b.positions for _, _, loader in self.shownLoaders() for b in loader.buffers if len(b.positions)]
        self.camera.frame(np.concatenate(pts) if pts else np.zeros((0, 3)))

    def centerModel(self):
        """X: the models shown, as posed at the current frame, centred and all in view at the
        current angles."""
        self.camera.fit(self.posedPoints(), self.aspect())

    def flash(self, message):
        self.message = message
        print(message)

    def caption(self):
        parts = []
        for f in self.files:
            if len(f.loaders) > 1:
                parts.append('model %d/%d' % (f.selected + 1, len(f.loaders)))
            for i in f.shown(self.view.drawAll):
                a = f.loaders[i].animator
                if a.anim and f.animated(i):
                    parts.append('%s %d/%d%s' % (a.anim.name, int(a.frame), a.anim.numFrames,
                                                 '' if a.playing else ' (paused)'))
        if self.message:
            parts.append(self.message)
        pygame.display.set_caption('Noesis-Py' + (' - ' + ', '.join(parts) if parts else ''))

    def setupGL(self):
        # the default GL material (ambient 0.2, diffuse 0.8, no specular) under two point lights
        # without attenuation; the loaders set their colours per mesh
        glDisable(GL_COLOR_MATERIAL)
        for light in (GL_LIGHT0, GL_LIGHT1):
            glLightfv(light, GL_SPECULAR, (0.0, 0.0, 0.0, 1.0))
            glEnable(light)
        glLightModeli(GL_LIGHT_MODEL_TWO_SIDE, GL_FALSE)
        glEnable(GL_DEPTH_TEST)
        glDepthFunc(GL_LEQUAL)
        glShadeModel(GL_SMOOTH)
        glTexEnvi(GL_TEXTURE_ENV, GL_TEXTURE_ENV_MODE, GL_MODULATE)

    def load(self):
        handlers = list(getattr(noesis, "plugins", []))
        for f in self.files:
            f.loaders = []
            for model in f.models:
                loader = NoesisLoader(model, f.options, f.directory, handlers)
                loader.render()
                f.loaders.append(loader)
            # setSkelToShow turns the skeleton on until toggled (a one-shot)
            if f.options.oneShots.get("setSkelToShow"):
                self.view.skeleton = True
            # setAnimPlay starts playback; "0" does not pause (a load plays already)
            if f.options.oneShots.get("setAnimPlay"):
                for loader in f.loaders:
                    loader.animator.playing = True

    def makeCamera(self):
        # the first file's preview angles (setAngOfs / swapHandedness) turn the orbit frame
        basis = self.files[0].options.angleTransform() if self.files else None
        self.camera = OrbitCamera(basis=basis)
        self.view.mirrored = self.camera.mirrored()
        everything = [b.positions for loader in self.loaders for b in loader.buffers if len(b.positions)]
        self.camera.bounds = boundingSphere(np.concatenate(everything)) if everything else None
        self.resetCamera()

    def updateBounds(self):
        """Keep the far plane past posed geometry that left the bind pose bounds."""
        pts = self.posedPoints()
        sphere = boundingSphere(pts) if len(pts) else None
        if sphere is None:
            return
        if self.camera.bounds is None:
            self.camera.bounds = sphere
            return
        (c0, r0), (c1, r1) = self.camera.bounds, sphere
        d = float(np.linalg.norm(c1 - c0))
        if d + r1 > r0:
            self.camera.bounds = (c0, d + r1)

    def drawScene(self):
        view = self.view
        glClearColor(view.background[0], view.background[1], view.background[2], 1.0)
        glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT)
        glMatrixMode(GL_PROJECTION)
        glLoadMatrixf(self.camera.projection(self.aspect()).T.astype(np.float32))
        glMatrixMode(GL_MODELVIEW)
        glLoadMatrixf(self.camera.view().T.astype(np.float32))
        shown = self.shownLoaders()
        if view.wireframe:
            for _, _, loader in shown:
                loader.drawWireframe()
        else:
            for _, _, loader in shown:
                loader.draw(view)
            for _, _, loader in shown:
                loader.drawLightmaps(view)
        if view.skeleton:
            for f, i, loader in shown:
                loader.drawSkeleton(f.animated(i))
        applyExposure(view.exposure)

    def update(self, seconds):
        for f in self.files:
            shown = set(f.shown(self.view.drawAll))
            for i, loader in enumerate(f.loaders):
                if i in shown:
                    loader.update(seconds, f.animated(i))

    def takeScreenshot(self):
        path = time.strftime("noesis-py-%Y%m%d-%H%M%S.png")
        saveScreenshot(path, *self.size)

    def cycleModel(self):
        cycled = False
        for f in self.files:
            if len(f.loaders) > 1:
                f.selected = (f.selected + 1) % len(f.loaders)
                cycled = True
        if cycled:
            self.update(0.0)
            self.centerModel()
            self.flash(', '.join('model %d/%d' % (f.selected + 1, len(f.loaders))
                                 for f in self.files if len(f.loaders) > 1))

    def toggle(self, attr, name):
        setattr(self.view, attr, not getattr(self.view, attr))
        self.flash('%s %s' % (name, 'on' if getattr(self.view, attr) else 'off'))

    def keyDown(self, e):
        shift = pygame.key.get_mods() & KMOD_SHIFT
        toggles = {K_l: ("lighting", "lighting"), K_t: ("textures", "textures"), K_w: ("wireframe", "wireframe"),
                   K_s: ("skeleton", "skeleton"), K_v: ("faceCull", "face culling")}
        if e.key == K_ESCAPE:
            sys.exit()
        elif e.key in toggles:
            self.toggle(*toggles[e.key])
        elif e.key == K_m:
            self.toggle("drawAll", "draw all models")
            self.update(0.0)
        elif e.key == K_F2:
            self.cycleModel()
        elif e.key == K_x:
            self.centerModel()
            self.flash("center model")
        elif e.key == K_z:
            self.resetCamera()
            self.flash("reset camera")
        elif e.key == K_b:
            i = BACKGROUNDS.index(self.view.background) if self.view.background in BACKGROUNDS else -1
            self.view.background = BACKGROUNDS[(i + 1) % len(BACKGROUNDS)]
            self.flash("background %.2f %.2f %.2f" % self.view.background)
        elif e.key in (K_LEFTBRACKET, K_RIGHTBRACKET):
            f = 0.9 if e.key == K_LEFTBRACKET else 1.0 / 0.9
            self.view.exposure = min(max(self.view.exposure * f, 0.01), 100.0)
            self.flash("exposure %.2f" % self.view.exposure)
        elif e.key == K_BACKSLASH:
            self.view.exposure = 1.0
            self.flash("exposure 1.00")
        elif e.key == K_F12:
            self.takeScreenshot()
        for f, i, loader in self.shownLoaders():
            a = loader.animator
            if e.key == K_SPACE:
                a.playing = not a.playing
            elif e.key == K_RIGHT:
                a.playing = False
                a.step(10 if shift else 1)
            elif e.key == K_LEFT:
                a.playing = False
                a.step(-10 if shift else -1)
            elif e.key in (K_UP, K_n):
                a.next(1)
            elif e.key in (K_DOWN, K_p):
                a.next(-1)
            elif e.key == K_r:
                a.bindPose = not a.bindPose

    def call(self):
        pygame.init()
        pygame.display.set_mode(self.size, OPENGL | DOUBLEBUF)
        self.setupGL()
        self.load()
        if not self.screenshot:
            print(HELP)
        self.update(0.0)
        self.makeCamera()

        clock = pygame.time.Clock()
        rotate = move = False
        while 1:
            seconds = clock.tick(60) / 1000.0
            for e in pygame.event.get():
                if e.type == QUIT:
                    sys.exit()
                elif e.type == KEYDOWN:
                    self.keyDown(e)
                elif e.type == MOUSEBUTTONDOWN:
                    if e.button == 1: rotate = True
                    elif e.button in (2, 3): move = True
                elif e.type == MOUSEBUTTONUP:
                    if e.button == 1: rotate = False
                    elif e.button in (2, 3): move = False
                elif e.type == MOUSEWHEEL:
                    self.camera.zoom(e.y)
                elif e.type == MOUSEMOTION:
                    dx, dy = e.rel
                    if rotate:
                        self.camera.rotate(dx, dy)
                    if move:
                        self.camera.pan(dx, dy, self.size[1])

            if not self.screenshot:
                self.update(seconds)
            self.updateBounds()
            self.caption()
            self.drawScene()
            if self.screenshot:
                saveScreenshot(self.screenshot, *self.size)
                return
            pygame.display.flip()
