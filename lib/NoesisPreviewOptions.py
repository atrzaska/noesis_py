"""rapi.setPreviewOption state, read the way Noesis' engine reads it.

NoesisPython's setPreviewOption handles "setAnimSpeed" (a float) and "setAngOfs" ("%f %f %f")
itself and hands every other name to the engine (noesis.dll 180059b00), which compares it
case-insensitively against the options below and parses the value with
strtol(value, NULL, 10). Unknown names do nothing. rapi keeps the values as given in
rapi.previewOptions; this module reads them the engine's way (a port of openoesis'
previewopts.py, working on that dict).

When the engine clears them:
- PER_LOAD are the preview's per-file state, zeroed on every preview load before the plugin
  runs (180051b70), so a plugin's request lasts until the next file is previewed;
- COMMAND live in the engine's command-line options block, cleared before every preview load
  (18003d3c0 via 180050a00);
- ONE_SHOT are flags the preview consumes (reads and clears) once the file has loaded (180113680).
"""
import os

import numpy as np

# the engine's option names (180059b00) and NoesisPython's own two, in their canonical spelling
NAMES = ("setAnimSpeed", "setAngOfs", "drawAllModels", "animateAllModels", "noTextureLoad", "setAnimPlay",
         "setSkelToShow", "swapHandedness", "lightAxis", "autoLoadNonDiffuse", "ddsati2nonorm", "pngtransindex")
_CANONICAL = {n.lower(): n for n in NAMES}

PER_LOAD = ("drawAllModels", "animateAllModels", "noTextureLoad", "swapHandedness", "lightAxis",
            "autoLoadNonDiffuse", "setAngOfs")
COMMAND = ("ddsati2nonorm", "pngtransindex")
ONE_SHOT = ("setAnimPlay", "setSkelToShow")

#: Noesis' default preview angles (pitch, yaw, roll; noesis.dll 1801029f0)
DEFAULT_PREVIEW_ANGLES = (0.0, 270.0, 90.0)

#: the viewer's copy of the Noesis data viewer settings loading reads: "Auto-load non-diffuse
#: textures" and "Flip handedness" (the setting Noesis_GetLeftHandedPreference ORs
#: swapHandedness with). autoLoadNonDiffuse defaults to on, unlike Noesis (as in openoesis):
#: the maps a model names on disk all load.
preferences = {"autoLoadNonDiffuse": True, "flipHandedness": False}


def noPreviewTex():
    """Whether -nopreviewtex was given on the command line."""
    import noesis

    return "-nopreviewtex" in noesis.this.invokedOptions


def canonical(name):
    """The option's canonical spelling (names compare case-insensitively), or the name as given
    for one Noesis doesn't know."""
    return _CANONICAL.get(str(name).lower(), name)


def strtol(value):
    """strtol(value, NULL, 10) as the engine reads the value (MSVC: 32-bit long, saturating):
    leading whitespace, a sign and decimal digits; anything else reads as 0. None is 0."""
    if value is None:
        return 0
    s = str(value).lstrip(" \t\n\v\f\r")
    i, sign = 0, 1
    if s[:1] and s[0] in "+-":
        sign = -1 if s[0] == "-" else 1
        i = 1
    digits = ""
    while i < len(s) and "0" <= s[i] <= "9":
        digits += s[i]
        i += 1
    if not digits:
        return 0
    return max(-2 ** 31, min(2 ** 31 - 1, sign * int(digits)))


def snapshot(options):
    """{canonical name: value} of a rapi.previewOptions dict (keys in any case; a later key
    of the same option wins)."""
    return {canonical(k): v for k, v in options.items()}


def resetForPreview(options):
    """Before a preview load: drop the per-load preview state and the command-line block from
    a rapi.previewOptions dict (in place)."""
    for key in [k for k in options if canonical(k) in PER_LOAD + COMMAND]:
        del options[key]


def takeOneShots(options):
    """{name: bool} of the one-shot flags, removed from the rapi.previewOptions dict (the
    preview consumes them once the file has loaded)."""
    shots = {name: False for name in ONE_SHOT}
    for key in [k for k in options if canonical(k) in ONE_SHOT]:
        shots[canonical(key)] = strtol(options.pop(key)) != 0
    return shots


class PreviewOptions:
    """The options one file's load left (a snapshot), read as the engine does."""

    def __init__(self, values=None, oneShots=None, prefs=None):
        self.values = dict(values or {})
        self.oneShots = dict(oneShots or {})
        self.prefs = dict(preferences if prefs is None else prefs)

    @classmethod
    def afterLoad(cls, options):
        """The state a load left in the rapi.previewOptions dict `options`; consumes its
        one-shot flags."""
        values = snapshot(options)
        return cls(values, takeOneShots(options))

    def raw(self, name):
        return self.values.get(name)

    def value(self, name):
        """The engine's integer for an option (0 when not set)."""
        return strtol(self.values.get(name))

    def flag(self, name):
        return self.value(name) != 0

    def animSpeed(self):
        """setAnimSpeed (frames per second), None when not set or not a number."""
        try:
            speed = float(self.values.get("setAnimSpeed"))
        except (TypeError, ValueError):
            return None
        return speed or None

    def angOfs(self):
        """The setAngOfs angles [pitch, yaw, roll] (sscanf "%f %f %f" into zeroed floats), None
        without the option."""
        value = self.values.get("setAngOfs")
        if value is None:
            return None
        angles = [0.0, 0.0, 0.0]
        for i, token in enumerate(str(value).split()[:3]):
            try:
                angles[i] = float(token)
            except ValueError:
                break  # sscanf stops at the first field it can't read
        return angles

    def leftHanded(self):
        """Noesis_GetLeftHandedPreference: swapHandedness or the "Flip handedness" setting."""
        return self.flag("swapHandedness") or bool(self.prefs.get("flipHandedness"))

    def noTextureLoad(self):
        """Whether the preview loads no textures from disk: noTextureLoad, or the -nopreviewtex
        command-line option (0xe80), which the preview's texture set-up (noesis.dll 1801217a0)
        ORs with it for 1801203b0's "don't load" argument (openoesis.previewopts)."""
        return self.flag("noTextureLoad") or noPreviewTex()

    def autoLoadNonDiffuse(self):
        return self.flag("autoLoadNonDiffuse") or bool(self.prefs.get("autoLoadNonDiffuse"))

    def lightAxis(self):
        """The axis the preview's lights sit on (noesis.dll 180113680): (lightAxis + 2) % 3 (Z
        by default), or lightAxis % 3 when setAngOfs gave a yaw of exactly 180. The engine
        indexes with C's %, so a negative lightAxis writes out of range; here it wraps."""
        ang = self.angOfs()
        shift = 0 if ang is not None and np.float32(ang[1]) == 180.0 else 2
        return (self.value("lightAxis") + shift) % 3

    def angleTransform(self):
        """The rotation from Noesis' default preview angles to setAngOfs' (as
        Noesis_GetPreviewAngleTransform computes it: the offset angles' matrix times the inverse
        of the default angles'), as a 3x3 matrix for column vectors (world to the orbit
        camera's frame), or None without an offset. With swapHandedness (or the "Flip
        handedness" setting) it also mirrors the model in x (determinant -1: the viewer then
        culls the other faces)."""
        angles = self.angOfs()
        swap = self.leftHanded()
        if angles is None and not swap:
            return None
        angles = list(angles or DEFAULT_PREVIEW_ANGLES)
        if swap:
            # the preview's glScalef(-1, 1, 1) before its angle rotations (noesis.dll 180102910,
            # with the yaw negated): the model mirrored in x and the pitch turned the other way
            angles[0] = -angles[0]
        t = previewAngles(angles) @ np.linalg.inv(previewAngles(DEFAULT_PREVIEW_ANGLES))
        m = t[:3, :3].T
        if swap:
            m = m @ np.diag([-1.0, 1.0, 1.0])
        return m


def previewAngles(a):
    """The preview's rotation for angles (pitch, yaw, roll) as Noesis_GetPreviewAngleTransform
    builds it (noesis.dll 1800598c0): Math_RotateMatrix4x4 about z by yaw, then y by pitch,
    then x by roll."""
    m = np.eye(4)
    for axis, deg in ((2, a[1]), (1, a[0]), (0, a[2])):
        s, c = np.sin(np.radians(deg)), np.cos(np.radians(deg))
        r = np.eye(4)
        i, j = [(1, 2), (0, 2), (0, 1)][axis]
        r[i, i], r[i, j], r[j, i], r[j, j] = c, s, -s, c
        m = r @ m
    return m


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
