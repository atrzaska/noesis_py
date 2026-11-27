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
from NoesisHelp import HelpIcon, helpText
import NoesisOverlay
import NoesisShadows
import NoesisSwitches as switches
from NoesisPreviewOptions import PreviewFile  # noqa: F401 (the viewer's file type)

SCALE = int(os.getenv('SCALE', '1'))
WIDTH = 1280 * SCALE
HEIGHT = 720 * SCALE

#: B cycles the background through these (black is the default, as in Noesis)
BACKGROUNDS = [(0.0, 0.0, 0.0), (0.2, 0.2, 0.2), (0.5, 0.5, 0.5), (1.0, 1.0, 1.0), (0.25, 0.5, 1.0)]

HELP = helpText()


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
        # the shaders' switches (NoesisSwitches; not in Noesis, the defaults render as it
        # does): per-pixel lighting (off: Noesis' "Force disable PPL"), material features
        # switched off, the view mode, shadows, the - / = build step
        self.perPixel = True
        self.off = 0
        self.viewMode = 0
        self.shadows = False
        self.buildStep = switches.NOESIS_STEP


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
    def __init__(self, files, screenshot=None, background=None, exposure=None, shadows=False):
        if files and not isinstance(files[0], PreviewFile):
            files = [PreviewFile(".", files)]  # a plain model list
        self.files = files
        self.screenshot = screenshot
        self.view = ViewState()
        if background is not None:
            self.view.background = tuple(background)
        if exposure is not None:
            self.view.exposure = float(exposure)
        self.view.shadows = bool(shadows)
        self.gpu = None
        self.size = (WIDTH, HEIGHT)
        self.help = HelpIcon(SCALE)
        # the key feedback (top-left) and the recent log lines (bottom-left)
        self.overlays = NoesisOverlay.Overlays(SCALE)
        self.mouse = None
        self.pendingScreenshot = False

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
        """Show `message` over the preview for a moment (top-left)."""
        self.overlays.flash.set(message)

    def caption(self):
        pygame.display.set_caption(NoesisOverlay.windowTitle([f.path for f in self.files]))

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
        # the shaders (per-pixel lighting, PBR, shadows, the views); without them Noesis'
        # fixed-function path only
        try:
            from NoesisGPU import Gpu
            self.gpu = Gpu()
        except Exception as e:
            print("No shaders (%s): fixed-function lighting only" % e)
            self.gpu = None

    def load(self):
        handlers = list(getattr(noesis, "plugins", []))
        for f in self.files:
            f.loaders = []
            for model in f.models:
                loader = NoesisLoader(model, f.options, f.directory, handlers)
                loader.render(self.gpu)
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

    def shadowPass(self, shown):
        """The shadow map for this frame (shadows on, or the shadow mask view), None without:
        fitted to what the camera looks at, from the first drawn model's first light."""
        view = self.view
        if self.gpu is None or view.wireframe or not (view.shadows or view.viewMode == switches.VIEW_SHADOW):
            return None
        models = [(loader.posedCenter(), loader.radius, loader.lights[0]["pos"]) for _, _, loader in shown]
        inv = np.linalg.inv(self.camera.view())
        focus = NoesisShadows.shadowFocus(inv[:3, 3], self.camera.center, self.camera.fovY, self.aspect())
        fit = NoesisShadows.fitShadow(models, focus)
        if fit is None:
            return None
        self.gpu.shadowMap.begin()
        for _, _, loader in shown:
            loader.drawShadowCasters(fit)
        self.gpu.shadowMap.end()
        return fit

    def drawScene(self):
        view = self.view
        shown = self.shownLoaders()
        if self.gpu is not None:
            from NoesisGPU import Frame
            self.gpu.programs.frame = Frame(view, self.camera.view(), self.shadowPass(shown))
        glClearColor(view.background[0], view.background[1], view.background[2], 1.0)
        glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT)
        glMatrixMode(GL_PROJECTION)
        glLoadMatrixf(self.camera.projection(self.aspect()).T.astype(np.float32))
        glMatrixMode(GL_MODELVIEW)
        glLoadMatrixf(self.camera.view().T.astype(np.float32))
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
        """Saves the next frame drawn (without the help icon)."""
        self.pendingScreenshot = True

    def cycleModel(self):
        cycled = False
        for f in self.files:
            if len(f.loaders) > 1:
                f.selected = (f.selected + 1) % len(f.loaders)
                cycled = True
        if cycled:
            self.update(0.0)
            self.centerModel()
            self.flash(', '.join('model %d / %d' % (f.selected + 1, len(f.loaders))
                                 for f in self.files if len(f.loaders) > 1))

    def materialKey(self, e):
        """The shaders' switches (as openoesis-gui): 1 lighting mode, 2 shadows, O / 3-9
        material features (N too for normal maps), 0 the view, - / = build steps. True when
        the key was one of them."""
        features = {K_o: switches.OFF_OCCLUSION, K_3: switches.OFF_NORMAL_MAPS, K_n: switches.OFF_NORMAL_MAPS,
                    K_4: switches.OFF_SPECULAR, K_5: switches.OFF_VERTEX_COLORS, K_6: switches.OFF_RIM,
                    K_7: switches.OFF_TRANSPARENCY, K_8: switches.OFF_AMBIENT, K_9: switches.OFF_GAMMA}
        view = self.view
        if e.key == K_1:
            self.flash(switches.cycleLighting(view))
        elif e.key == K_2:
            self.toggle("shadows", "shadows")
        elif e.key in features:
            name, on = switches.toggleFeature(view, features[e.key])
            self.flash("%s %s" % (name, "on" if on else "off"))
        elif e.key == K_0:
            self.flash("view: " + switches.cycleView(view))
        elif e.key in (K_MINUS, K_KP_MINUS, K_EQUALS, K_PLUS, K_KP_PLUS):
            step = view.buildStep + (-1 if e.key in (K_MINUS, K_KP_MINUS) else 1)
            name = switches.setBuildStep(view, step)
            self.flash("step %d / %d: %s" % (view.buildStep, len(switches.BUILD_STEPS) - 1, name))
        else:
            return False
        return True

    def toggle(self, attr, name):
        setattr(self.view, attr, not getattr(self.view, attr))
        self.flash('%s %s' % (name, 'on' if getattr(self.view, attr) else 'off'))

    def keyDown(self, e):
        mods = pygame.key.get_mods()
        shift = mods & KMOD_SHIFT
        toggles = {K_l: ("lighting", "lighting"), K_t: ("textures", "textures"), K_w: ("wireframe", "wireframe"),
                   K_s: ("skeleton", "skeleton"), K_v: ("faceCull", "face culling")}
        if e.key == K_F12 or (e.key == K_s and shift and mods & (KMOD_META | KMOD_CTRL)):
            self.takeScreenshot()
            return
        if e.key == K_ESCAPE:
            sys.exit()
        elif self.materialKey(e):
            return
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
        self.playbackKey(e)

    def playbackKey(self, e):
        """Space, Left / Right, , / ., Up / Down and R, for every model shown; the first
        animated one's state is flashed (as openoesis-gui's)."""
        message = None
        for f, i, loader in self.shownLoaders():
            a = loader.animator
            if e.key == K_SPACE:
                a.playing = not a.playing
            elif e.key in (K_RIGHT, K_LEFT):
                # seek 5 seconds, as openoesis-gui
                a.step((1 if e.key == K_RIGHT else -1) * 5.0 * a.fps())
            elif e.key in (K_PERIOD, K_COMMA):
                a.playing = False
                a.step(1 if e.key == K_PERIOD else -1)
            elif e.key == K_UP:
                a.next(1)
            elif e.key == K_DOWN:
                a.next(-1)
            elif e.key == K_r:
                a.bindPose = not a.bindPose
            if message is None and a.anim and f.animated(i):
                if e.key == K_SPACE:
                    message = "play" if a.playing else "pause"
                elif e.key in (K_RIGHT, K_LEFT, K_PERIOD, K_COMMA):
                    message = NoesisOverlay.frameLabel(a)
                elif e.key in (K_UP, K_DOWN):
                    message = NoesisOverlay.animationLabel(a)
                elif e.key == K_r:
                    message = "bind pose %s" % ("on" if a.bindPose else "off")
        if message is not None:
            self.flash(message)

    def call(self):
        pygame.init()
        pygame.display.set_mode(self.size, OPENGL | DOUBLEBUF)
        self.setupGL()
        self.load()
        if not self.screenshot:
            # to the console only, not the log overlay
            out = getattr(sys.stdout, "stream", sys.stdout)
            out.write(HELP + "\n")
        self.update(0.0)
        self.makeCamera()
        self.caption()
        # what was printed while loading shows from the first frame on
        NoesisOverlay.log.renew()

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
                    self.mouse = e.pos
                    dx, dy = e.rel
                    if rotate:
                        self.camera.rotate(dx, dy)
                    if move:
                        self.camera.pan(dx, dy, self.size[1])

            if not self.screenshot:
                self.update(seconds)
            self.updateBounds()
            self.drawScene()
            if self.screenshot:
                saveScreenshot(self.screenshot, *self.size)
                return
            if self.pendingScreenshot:
                self.pendingScreenshot = False
                saveScreenshot(time.strftime("noesis-py-%Y%m%d-%H%M%S.png"), *self.size)
            # the overlays are drawn after the screenshots were read
            self.overlays.draw(self.size)
            self.help.draw(self.size, self.mouse)
            pygame.display.flip()
