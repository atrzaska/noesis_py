"""The export loss report: what of a model the output format can't hold.

Writers name the features they keep (plugin.reportLosses(mdl, kept)) or report single items
(plugin.reportUnrepresented); noesis_py's model export (exporter.py) prints one line per export, e.g.
"box.obj: not representable: environment maps (16 materials), vertex colours (3 meshes)".
"""
import os

import inc_noesis as N
import noesis


# the export in progress' notes: {(feature, unit): count}, or None when not exporting
unrepresented = None

_PBR_ANY = 0x8000 | 0x10000 | 0x80000  # NMATFLAG_PBR_SPEC | _PBR_METAL | _PBR_SPEC_IR_RG
_ALPHA = ({"GL_SRC_ALPHA", 5}, {"GL_ONE_MINUS_SRC_ALPHA", 6})
_NONE = ({"GL_ONE", 2}, {"GL_ZERO", 1})


def _set(m, attr):
    v = getattr(m, attr, None)
    return isinstance(v, str) and bool(v)


def _blend(m):
    """'alpha' for the usual alpha blend, 'other' for any other factor pair, else None."""
    src, dst = getattr(m, "blendSrc", None), getattr(m, "blendDst", None)
    if not src or not dst or (src in _NONE[0] and dst in _NONE[1]):
        return None
    return "alpha" if src in _ALPHA[0] and dst in _ALPHA[1] else "other"


def _alphaBlended(m):
    if _blend(m) == "alpha":
        return True
    c = getattr(m, "diffuseColor", None)
    try:
        return getattr(m, "defaultBlend", 1) != 0 and float(c[3]) < 1.0
    except (TypeError, IndexError, ValueError):
        return False


# material features: key -> (label, test)
MATERIAL = [
    ("texture", "colour textures", lambda m: _set(m, "texName")),
    ("normal", "normal maps", lambda m: _set(m, "nrmTexName")),
    ("specular", "specular maps", lambda m: _set(m, "specTexName")),
    ("env", "environment maps", lambda m: _set(m, "envTexName")),
    ("bump", "bump maps", lambda m: _set(m, "bumpTexName")),
    ("opacity", "opacity maps", lambda m: _set(m, "opacTexName")),
    ("occlusion", "occlusion maps", lambda m: _set(m, "occlTexName")),
    ("transparency", "alpha blending", _alphaBlended),
    ("blend", "additive/multiply blending", lambda m: _blend(m) == "other"),
    ("alphatest", "alpha test", lambda m: (getattr(m, "alphaTest", 0) or 0) > 0),
    ("twosided", "two-sided", lambda m: bool((getattr(m, "flags", 0) or 0) & noesis.NMATFLAG_TWOSIDED)),
    ("unlit", "unlit materials", lambda m: bool(getattr(m, "disableLighting", 0))),
    ("pbr", "PBR (metal/roughness)", lambda m: bool((getattr(m, "flags", 0) or 0) & _PBR_ANY)),
    ("rim", "rim lighting", lambda m: getattr(m, "rimColor", None) is not None),
    ("passes", "extra render passes", lambda m: getattr(m, "nextPass", None) is not None),
]


def _meshArrays(mesh):
    from openoesis.model import meshArrays

    try:
        return meshArrays(mesh)
    except Exception:  # a plugin's odd mesh: nothing to report about it
        return {}


# mesh features: key -> (label, test(mesh, arrays))
MESH = [
    ("vertexColours", "vertex colours", lambda m, a: a.get("colors") is not None),
    ("uv2", "second UV sets", lambda m, a: a.get("uvs1") is not None),
    ("morphs", "morph targets", lambda m, a: bool(getattr(m, "morphList", None))),
]


def materialsOf(mdl):
    mats = getattr(mdl, "modelMats", None)
    out, seen = [], set()
    for m in (getattr(mats, "matList", None) or []) if mats is not None else []:
        if isinstance(m, N.NoeMaterial) and id(m) not in seen:
            seen.add(id(m))
            out.append(m)
    return out


def reportLosses(mdl, kept):
    """Reports every material/mesh/model feature `mdl` has that isn't in `kept` (keys of
    MATERIAL and MESH, plus "skeleton" and "animations")."""
    kept = set(kept)
    mats = materialsOf(mdl)
    for key, label, test in MATERIAL:
        if key not in kept:
            n = sum(1 for m in mats if test(m))
            if n:
                report(label, n, "materials")
    meshes = list(getattr(mdl, "meshes", None) or [])
    if meshes and any(k not in kept for k, _, _ in MESH):
        arrays = [_meshArrays(m) for m in meshes]
        for key, label, test in MESH:
            if key not in kept:
                n = sum(1 for m, a in zip(meshes, arrays) if test(m, a))
                if n:
                    report(label, n, "meshes")
    bones = list(getattr(mdl, "bones", None) or [])
    if bones and "skeleton" not in kept:
        report("skeleton", len(bones), "bones")
    anims = list(getattr(mdl, "anims", None) or [])
    if anims and "animations" not in kept:
        report("animations", len(anims), "animations")


def report(feature, count=1, unit="materials"):
    if unrepresented is None:
        return
    key = (str(feature), str(unit))
    unrepresented[key] = unrepresented.get(key, 0) + int(count)


def begin():
    global unrepresented
    unrepresented = {}


def end(outPath):
    """The summary line of the export just written, or None."""
    global unrepresented
    notes, unrepresented = unrepresented, None
    if not notes:
        return None
    parts = []
    for (feature, unit), n in notes.items():
        if unit == feature:  # e.g. "animations (2 animations)"
            parts.append("%s (%i)" % (feature, n))
        else:
            parts.append("%s (%i %s)" % (feature, n, unit[:-1] if n == 1 and unit.endswith("s") else unit))
    return "%s: not representable: %s" % (os.path.basename(outPath), ", ".join(parts))
