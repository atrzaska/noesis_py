import os
import sys
import time
import numpy as np
import noesis
from NoesisLoader import NoesisLoader
from NoesisCamera import OrbitCamera, boundingSphere
from NoesisHelp import HelpIcon, helpText
import NoesisOverlay
import NoesisShadows
import NoesisSwitches as switches
from NoesisPreviewOptions import PreviewFile  # noqa: F401 (the viewer's file type)

# the image and font modules are imported later, after the log overlay started taking the output
os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")

#: the window's size in logical points (rendercanvas scales it for HiDPI screens)
WIDTH = 1280
HEIGHT = 720

#: B cycles the background through these (black is the default, as in Noesis)
BACKGROUNDS = [(0.0, 0.0, 0.0), (0.2, 0.2, 0.2), (0.5, 0.5, 0.5), (1.0, 1.0, 1.0), (0.25, 0.5, 1.0)]

HELP = helpText()

#: keypad keys as rendercanvas names them (glfw's key code as a character)
KEYPAD = {chr(code).lower(): key for code, key in ((333, "-"), (334, "+"), (336, "="))}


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


def saveImage(path, rgba, size):
    """RGBA pixels (top row first) as an image file, opaque: by the built-in writer of the
    extension (PNG, TGA, BMP, DDS); other extensions are written as PNG with ".png" added."""
    from util import textures
    w, h = size
    pixels = np.frombuffer(rgba, np.uint8).reshape(h, w, 4).copy()
    pixels[:, :, 3] = 255
    encode = textures.BUILTIN_WRITE.get(os.path.splitext(path)[1].lower())
    if encode is None:
        path, encode = path + ".png", textures.encodePNG
    with open(path, "wb") as f:
        f.write(encode(pixels.tobytes(), w, h))
    print("Saved " + path)


def enclosingSphere(spheres):
    """(centre, radius) around spheres (centre, radius each)."""
    if len(spheres) == 1:
        return spheres[0]
    c = np.array([c for c, _ in spheres], np.float64)
    r = np.array([r for _, r in spheres], np.float64)
    lo, hi = (c - r[:, None]).min(axis=0), (c + r[:, None]).max(axis=0)
    center = (lo + hi) / 2
    return center, float(np.max(np.linalg.norm(c - center, axis=1) + r))


def keyName(event):
    """A rendercanvas key event's key as the viewer matches it: letters lower case (with
    Shift too), the keypad's - / + / = as the main keys."""
    key = event.get("key", "")
    if len(key) == 1:
        key = key.lower()
        key = KEYPAD.get(key, key)
    return key


def cocoaWindow(window):
    """The NSWindow of a glfw window (through rubicon-objc, which wgpu uses on macOS), allowed
    to go fullscreen; None when it can't be had."""
    try:
        import glfw
        from rubicon.objc import ObjCInstance
        ns = ObjCInstance(glfw.get_cocoa_window(window))
        # NSWindowCollectionBehaviorFullScreenPrimary
        ns.collectionBehavior = ns.collectionBehavior | (1 << 7)
        return ns
    except Exception:
        return None


class NoesisViewer:
    def __init__(self, files, screenshot=None, background=None, exposure=None, shadows=False, frame=None):
        if files and not isinstance(files[0], PreviewFile):
            files = [PreviewFile(".", files)]  # a plain model list
        self.files = files
        self.screenshot = screenshot
        #: --frame: the animation frame the first load starts paused at (openoesis-gui's --frame)
        self.startFrame = frame
        self.view = ViewState()
        if background is not None:
            self.view.background = tuple(background)
        if exposure is not None:
            self.view.exposure = float(exposure)
        self.view.shadows = bool(shadows)
        self.renderer = None
        #: the preview's size in pixels (the window's physical size)
        self.size = (WIDTH, HEIGHT)
        #: the window's pixels per logical pixel (mouse positions are logical)
        self.pixelRatio = 1.0
        self.help = HelpIcon()
        # the key feedback (top-left) and the recent log lines (bottom-left)
        self.overlays = NoesisOverlay.Overlays()
        self.mouse = None
        self.pendingScreenshot = False
        self.canvas = None
        self.buttons = set()
        #: F: fullscreen, with the window's place and size to go back to
        self.fullscreen = False
        self.windowedRect = None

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

    def title(self):
        return NoesisOverlay.windowTitle([f.path for f in self.files])

    def setupDevice(self):
        """The GPU device and the renderer (NoesisRenderer)."""
        from NoesisRenderer import Renderer, requestDevice
        self.adapter, self.device = requestDevice()
        self.renderer = Renderer(self.device)

    def load(self):
        handlers = list(getattr(noesis, "plugins", []))
        for f in self.files:
            f.loaders = []
            for model in f.models:
                loader = NoesisLoader(model, f.options, f.directory, handlers)
                loader.render(self.renderer)
                f.loaders.append(loader)
            # setSkelToShow turns the skeleton on until toggled (a one-shot)
            if f.options.oneShots.get("setSkelToShow"):
                self.view.skeleton = True
            # setAnimPlay starts playback; "0" does not pause (a load plays already)
            if f.options.oneShots.get("setAnimPlay"):
                for loader in f.loaders:
                    loader.animator.playing = True
        if self.startFrame is not None:
            for loader in self.loaders:
                a = loader.animator
                if a.anim:
                    a.frame = min(max(self.startFrame, 0.0), max(a.anim.numFrames - 1, 0))
                a.playing = False
            self.startFrame = None  # only the first load; F5 starts over at frame 0

    def makeCamera(self):
        # the first file's preview angles (setAngOfs / swapHandedness) turn the orbit frame
        basis = self.files[0].options.angleTransform() if self.files else None
        self.camera = OrbitCamera(basis=basis)
        self.view.mirrored = self.camera.mirrored()
        everything = [b.positions for loader in self.loaders for b in loader.buffers if len(b.positions)]
        self.camera.bounds = boundingSphere(np.concatenate(everything)) if everything else None
        self.resetCamera()

    def updateBounds(self):
        """Keep the far plane past posed geometry that left the bind pose bounds (looked at
        again when a model shown changed its pose)."""
        poses = tuple((id(loader), loader.poseVersion) for _, _, loader in self.shownLoaders())
        if poses == getattr(self, "_boundsPoses", None):
            return
        self._boundsPoses = poses
        spheres = [s for s in (loader.posedSphere() for _, _, loader in self.shownLoaders()) if s is not None]
        if not spheres:
            return
        sphere = enclosingSphere(spheres)
        if self.camera.bounds is None:
            self.camera.bounds = sphere
            return
        (c0, r0), (c1, r1) = self.camera.bounds, sphere
        d = float(np.linalg.norm(c1 - c0))
        if d + r1 > r0:
            self.camera.bounds = (c0, d + r1)

    def shadowFit(self, shown):
        """The shadow map for this frame (shadows on, or the shadow mask view), None without:
        fitted to what the camera looks at, from the first drawn model's first light."""
        view = self.view
        if view.wireframe or not (view.shadows or view.viewMode == switches.VIEW_SHADOW):
            return None
        models = [(loader.posedCenter(), loader.radius, loader.lights[0]["pos"]) for _, _, loader in shown]
        inv = np.linalg.inv(self.camera.view())
        focus = NoesisShadows.shadowFocus(inv[:3, 3], self.camera.center, self.camera.fovY, self.aspect())
        return NoesisShadows.fitShadow(models, focus)

    def drawScene(self):
        """Renders the models shown into the renderer's target."""
        view = self.view
        shown = self.shownLoaders()
        skeletons = []
        if view.skeleton:
            for f, i, loader in shown:
                joints = loader.animator.joints(f.animated(i))
                if joints is not None:
                    skeletons.append(joints)
        return self.renderer.renderScene(self.size, self.camera.view(), self.camera.projection(self.aspect()), view,
                                         [loader for _, _, loader in shown], self.shadowFit(shown), skeletons)

    def update(self, seconds):
        for f in self.files:
            shown = set(f.shown(self.view.drawAll))
            for i, loader in enumerate(f.loaders):
                if i in shown:
                    loader.update(seconds, f.animated(i))

    def takeScreenshot(self):
        """Saves the next frame drawn (without the overlays)."""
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

    def materialKey(self, key):
        """The shaders' switches (as openoesis-gui): 1 lighting mode, 2 shadows, O / 3-9
        material features (N too for normal maps), 0 the view, - / = build steps. True when
        the key was one of them."""
        features = {"o": switches.OFF_OCCLUSION, "3": switches.OFF_NORMAL_MAPS, "n": switches.OFF_NORMAL_MAPS,
                    "4": switches.OFF_SPECULAR, "5": switches.OFF_VERTEX_COLORS, "6": switches.OFF_RIM,
                    "7": switches.OFF_TRANSPARENCY, "8": switches.OFF_AMBIENT, "9": switches.OFF_GAMMA}
        view = self.view
        if key == "1":
            self.flash(switches.cycleLighting(view))
        elif key == "2":
            self.toggle("shadows", "shadows")
        elif key in features:
            name, on = switches.toggleFeature(view, features[key])
            self.flash("%s %s" % (name, "on" if on else "off"))
        elif key == "0":
            self.flash("view: " + switches.cycleView(view))
        elif key in ("-", "=", "+"):
            step = view.buildStep + (-1 if key == "-" else 1)
            name = switches.setBuildStep(view, step)
            self.flash("step %d / %d: %s" % (view.buildStep, len(switches.BUILD_STEPS) - 1, name))
        else:
            return False
        return True

    def toggle(self, attr, name):
        setattr(self.view, attr, not getattr(self.view, attr))
        self.flash('%s %s' % (name, 'on' if getattr(self.view, attr) else 'off'))

    def keyDown(self, key, modifiers=()):
        """A key pressed (keyName's names; `modifiers` rendercanvas' "Shift", "Control",
        "Meta", ...)."""
        toggles = {"l": ("lighting", "lighting"), "t": ("textures", "textures"), "w": ("wireframe", "wireframe"),
                   "s": ("skeleton", "skeleton"), "v": ("faceCull", "face culling")}
        if key == "F12" or (key == "s" and "Shift" in modifiers and ("Meta" in modifiers or "Control" in modifiers)):
            self.takeScreenshot()
            return
        if key == "Escape":
            # Esc leaves fullscreen first, as openoesis-gui's
            if self.fullscreen:
                self.toggleFullscreen()
            else:
                self.quit()
            return
        elif key == "f":
            self.toggleFullscreen()
        elif key == "F5":
            self.reload()
        elif key == "`":
            self.overlays.showLog = not self.overlays.showLog
            self.flash("log %s" % ("on" if self.overlays.showLog else "off"))
        elif self.materialKey(key):
            return
        elif key in toggles:
            self.toggle(*toggles[key])
        elif key == "m":
            self.toggle("drawAll", "draw all models")
            self.update(0.0)
        elif key == "F2":
            self.cycleModel()
        elif key == "x":
            self.centerModel()
            self.flash("center model")
        elif key == "z":
            self.resetCamera()
            self.flash("reset camera")
        elif key == "b":
            i = BACKGROUNDS.index(self.view.background) if self.view.background in BACKGROUNDS else -1
            self.view.background = BACKGROUNDS[(i + 1) % len(BACKGROUNDS)]
            self.flash("background %.2f %.2f %.2f" % self.view.background)
        elif key in ("[", "]"):
            f = 0.9 if key == "[" else 1.0 / 0.9
            self.view.exposure = min(max(self.view.exposure * f, 0.01), 100.0)
            self.flash("exposure %.2f" % self.view.exposure)
        elif key == "\\":
            self.view.exposure = 1.0
            self.flash("exposure 1.00")
        self.playbackKey(key)

    def playbackKey(self, key):
        """Space, Left / Right, , / ., Up / Down and R, for every model shown; the first
        animated one's state is flashed (as openoesis-gui's)."""
        message = None
        for f, i, loader in self.shownLoaders():
            a = loader.animator
            if key == " ":
                a.playing = not a.playing
            elif key in ("ArrowRight", "ArrowLeft"):
                # seek 5 seconds, as openoesis-gui
                a.step((1 if key == "ArrowRight" else -1) * 5.0 * a.fps())
            elif key in (".", ","):
                a.playing = False
                a.step(1 if key == "." else -1)
            elif key == "ArrowUp":
                a.next(1)
            elif key == "ArrowDown":
                a.next(-1)
            elif key == "r":
                a.bindPose = not a.bindPose
            if message is None and a.anim and f.animated(i):
                if key == " ":
                    message = "play" if a.playing else "pause"
                elif key in ("ArrowRight", "ArrowLeft", ".", ","):
                    message = NoesisOverlay.frameLabel(a)
                elif key in ("ArrowUp", "ArrowDown"):
                    message = NoesisOverlay.animationLabel(a)
                elif key == "r":
                    message = "bind pose %s" % ("on" if a.bindPose else "off")
        if message is not None:
            self.flash(message)

    # --- the window (rendercanvas) ---

    def onEvent(self, e):
        kind = e["event_type"]
        if kind == "key_down":
            self.keyDown(keyName(e), e.get("modifiers", ()))
        elif kind == "pointer_down":
            self.buttons.add(e.get("button"))
            self.mouse = (e["x"], e["y"])
            if e.get("button") == 1:
                # a left drag orbits around the surface in the middle of the view: the pivot
                # moves along the view axis to its depth (the view doesn't move); on background
                # it stays (openoesis-gui)
                point = self.renderer.pickCenter() if self.renderer is not None else None
                if point is not None:
                    self.camera.setPivotDepth(point)
        elif kind == "pointer_up":
            self.buttons.discard(e.get("button"))
        elif kind == "pointer_move":
            x, y = e["x"], e["y"]
            if self.mouse is not None:
                dx, dy = x - self.mouse[0], y - self.mouse[1]
                if 1 in self.buttons:
                    self.camera.rotate(dx, dy)
                if 2 in self.buttons or 3 in self.buttons:
                    self.camera.pan(dx, dy, self.size[1] / self.pixelRatio)
            self.mouse = (x, y)
        elif kind == "pointer_leave":
            if not self.buttons:
                self.mouse = None
        elif kind == "wheel":
            # rendercanvas: 100 per wheel step, positive down
            self.camera.zoom(-e["dy"] / 100.0)
        elif kind == "resize":
            self.pixelRatio = float(e.get("pixel_ratio", 1.0)) or 1.0

    def toggleFullscreen(self):
        """F: the window fills the screen (F or Esc goes back), as openoesis-gui's. On macOS it
        is the system's fullscreen (its own Space, the menu bar hidden, as the green button and
        egui do); elsewhere glfw's monitor fullscreen."""
        window = getattr(self.canvas, "_window", None) if self.canvas is not None else None
        if window is None:
            return
        import glfw
        if sys.platform == "darwin":
            nsWindow = cocoaWindow(window)
            if nsWindow is not None:
                nsWindow.toggleFullScreen_(None)
                self.fullscreen = not self.fullscreen
                return
        if not self.fullscreen:
            self.windowedRect = glfw.get_window_pos(window) + glfw.get_window_size(window)
            monitor = glfw.get_primary_monitor()
            mode = glfw.get_video_mode(monitor)
            glfw.set_window_monitor(window, monitor, 0, 0, mode.size.width, mode.size.height, mode.refresh_rate)
        else:
            x, y, w, h = self.windowedRect
            glfw.set_window_monitor(window, None, x, y, w, h, 0)
        self.fullscreen = not self.fullscreen

    def reload(self):
        """F5: the files loaded again with the same options (openoesis-gui's reload); the
        camera and view settings stay."""
        app = getattr(noesis.this, "application", None)
        if app is None or not hasattr(app, "loadFile"):
            return
        paths = [f.path for f in self.files]
        app.models, app.textures, app.files = [], [], []
        for path in paths:
            app.loadFile(path)
        if not app.files:
            self.flash("reload failed")
            return
        self.files = app.files
        self.load()
        self.update(0.0)
        self.flash("reloaded")

    def quit(self):
        if self.canvas is not None:
            self.canvas.close()

    def frame(self):
        """One window frame: advance, render, save a screenshot if asked, show it with the
        overlays."""
        # first: before the window shows (or while it is hidden) wgpu cancels the draw here
        # (DrawCancelled, which rendercanvas takes), and nothing has changed yet
        surface = self.context.get_current_texture()
        t = time.perf_counter()
        seconds = min(t - self.lastFrame, 0.25)
        self.lastFrame = t
        self.size = tuple(int(v) for v in self.canvas.get_physical_size())
        if self.size[0] < 1 or self.size[1] < 1:
            return
        self.update(seconds)
        self.updateBounds()
        self.drawScene()
        if self.pendingScreenshot:
            self.pendingScreenshot = False
            saveImage(time.strftime("noesis-py-%Y%m%d-%H%M%S.png"), *self.renderer.readPixels())
        # the overlays are drawn after the screenshots were read, in physical pixels
        scale = self.pixelRatio
        self.overlays.scale = self.help.scale = max(1, int(round(scale)))
        layer = NoesisOverlay.Layer()
        self.overlays.draw(layer, self.size)
        mouse = (self.mouse[0] * scale, self.mouse[1] * scale) if self.mouse is not None else None
        self.help.draw(layer, self.size, mouse)
        self.renderer.present(surface, self.surfaceFormat, layer)

    def call(self):
        self.setupDevice()
        self.load()
        if not self.screenshot:
            # to the console only, not the log overlay
            out = getattr(sys.stdout, "stream", sys.stdout)
            out.write(HELP + "\n")
        self.update(0.0)
        self.makeCamera()
        if self.screenshot:
            # offscreen, no window (as openoesis-gui's headless.rs)
            self.updateBounds()
            self.drawScene()
            saveImage(self.screenshot, *self.renderer.readPixels())
            return
        from rendercanvas.glfw import RenderCanvas, loop
        self.canvas = RenderCanvas(size=(WIDTH, HEIGHT), title=self.title(), update_mode="continuous", max_fps=60)
        self.context = self.canvas.get_wgpu_context()
        from NoesisRenderer import SURFACE_FORMAT
        self.surfaceFormat = SURFACE_FORMAT
        self.context.configure(device=self.device, format=self.surfaceFormat)
        self.pixelRatio = float(self.canvas.get_pixel_ratio()) or 1.0
        self.canvas.add_event_handler(self.onEvent, "key_down", "pointer_down", "pointer_up", "pointer_move",
                                      "pointer_leave", "wheel", "resize")
        # what was printed while loading shows from the first frame on
        NoesisOverlay.log.renew()
        self.lastFrame = time.perf_counter()
        self.canvas.request_draw(self.frame)
        loop.run()
