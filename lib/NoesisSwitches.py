"""The preview's material switches and views, as openoesis-gui has them (app.rs LIGHTING_MODES,
MATERIAL_SWITCHES, BUILD_STEPS; not in Noesis, their defaults render as Noesis does):

- 1 cycles the lighting: off (Noesis' unlit draw), simple (its fixed-function lighting, "Force
  disable PPL") and per-pixel (its per-pixel lighting and PBR shaders, the default);
- 2 shadows; O and 3-9 switch material features of the shaders off (bits of `off`);
- 0 cycles what the preview shows (final, normals, shadow mask, lighting only, albedo only,
  clay);
- - / = build the shading up step by step, from clay to the final look.
"""

OFF_OCCLUSION = 1
OFF_NORMAL_MAPS = 2
OFF_SPECULAR = 4
OFF_VERTEX_COLORS = 8
OFF_RIM = 16
OFF_TRANSPARENCY = 32
OFF_AMBIENT = 64
OFF_GAMMA = 128

#: (key, bit, name): O switches the baked shadows (occlusion maps and lightmaps); N is the
#: normal maps' letter, as 3
MATERIAL_SWITCHES = [
    ("O", OFF_OCCLUSION, "occlusion + lightmaps"),
    ("3", OFF_NORMAL_MAPS, "normal maps"),
    ("4", OFF_SPECULAR, "specular + reflections"),
    ("5", OFF_VERTEX_COLORS, "vertex colours"),
    ("6", OFF_RIM, "rim light"),
    ("7", OFF_TRANSPARENCY, "transparency"),
    ("8", OFF_AMBIENT, "ambient light"),
    ("9", OFF_GAMMA, "gamma correction"),
]

#: the 0 key's views (preview.wgsl VIEW_*)
VIEW_NAMES = ["final", "normals", "shadow mask", "lighting only", "albedo only", "clay (geometry only)"]
VIEW_SHADOW = 2
VIEW_CLAY = 5

#: the 1 key's lighting modes
LIGHTING_MODES = ["lighting off", "simple lighting (fixed-function)", "per-pixel lighting"]

#: the - / = steps: (name, lighting mode, features off, shadows); step 0 is the clay view.
#: Shadows come after the rim light.
BUILD_STEPS = [
    ("geometry only (no materials)", 0, 0, False),
    ("+ materials and textures, unlit", 0, 0, False),
    ("simple lighting", 1, 0, False),
    ("per-pixel lighting", 2, OFF_NORMAL_MAPS | OFF_SPECULAR | OFF_RIM | OFF_OCCLUSION, False),
    ("+ normal maps", 2, OFF_SPECULAR | OFF_RIM | OFF_OCCLUSION, False),
    ("+ specular + reflections", 2, OFF_RIM | OFF_OCCLUSION, False),
    ("+ rim light", 2, OFF_OCCLUSION, False),
    ("+ shadows", 2, OFF_OCCLUSION, True),
    ("+ occlusion + lightmaps: final", 2, 0, True),
]
#: the step with everything Noesis' shaders have on (shadows aside), where the preview starts
NOESIS_STEP = len(BUILD_STEPS) - 1


def lightingMode(view):
    """The 1 key's mode of a view state (`lighting`, `perPixel`)."""
    if not view.lighting:
        return 0
    return 2 if view.perPixel else 1


def setLightingMode(view, mode):
    view.lighting = mode > 0
    view.perPixel = mode > 1


def cycleLighting(view):
    """1: the next lighting mode; returns its name."""
    mode = (lightingMode(view) + 1) % len(LIGHTING_MODES)
    setLightingMode(view, mode)
    return LIGHTING_MODES[mode]


def toggleFeature(view, bit):
    """O, 3-9: one material feature on/off; returns (name, on)."""
    view.off ^= bit
    name = next(n for _, b, n in MATERIAL_SWITCHES if b == bit)
    return name, not view.off & bit


def cycleView(view):
    """0: the next view; returns its name."""
    view.viewMode = (view.viewMode + 1) % len(VIEW_NAMES)
    return VIEW_NAMES[view.viewMode]


def setBuildStep(view, step):
    """- / =: the switches of build step `step` (clamped); returns its name."""
    view.buildStep = max(0, min(step, len(BUILD_STEPS) - 1))
    name, mode, off, shadows = BUILD_STEPS[view.buildStep]
    setLightingMode(view, mode)
    view.off = off
    view.shadows = shadows
    view.viewMode = VIEW_CLAY if view.buildStep == 0 else 0
    return name
