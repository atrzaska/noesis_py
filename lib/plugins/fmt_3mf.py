"""3D Manufacturing Format (.3mf): reading and writing.

Not a Noesis format (Noesis 4.474 has no 3MF support): written as a plain Noesis Python plugin
(standard library, noesis, rapi, inc_noesis only; Python 3.2 syntax), with optional openoesis
extras through openoesis.plugin. Format: the 3MF Core Specification 1.3 and the Materials and
Properties and Production extensions (github.com/3MFConsortium/spec_core, spec_materials,
spec_production); lib3mf and Ghostkeeper's Blender3mfFormat were the behaviour guides.

A 3MF file is an OPC package (a zip): [Content_Types].xml, _rels/.rels whose StartPart
relationship (type .../2013/01/3dmodel) names the root model part, usually /3D/3dmodel.model,
and the parts it refers to (textures, other model parts).

Reading:
- The root model part is found through _rels/.rels (else 3D/3dmodel.model). Elements are matched
  by their local names, so files with other core namespace versions or unprefixed material
  elements load too. A requiredextensions entry other than the materials and production
  extensions (slices, beam lattices, secure content, ...) is logged; what the core and the
  materials extension describe is still loaded.
- Geometry: <object> meshes (<vertices>, <triangles>) and <components> (recursive, with their
  transforms), placed by the <build> items: one mesh per build item instance, named after its
  object ("<name>_<n>" for further instances; rpgeo splits it per material). Objects that are not
  in the build are not shown (as the spec says; a model without build items shows its top-level
  objects instead). Transforms are 3MF's row-major 4x3 matrices
  ("m00 m01 m02 m10 m11 m12 m20 m21 m22 m30 m31 m32") applied to points as row vectors, the
  component's first, then its parent's, then the item's. A transform with a negative determinant
  mirrors the shape: its triangles are reversed so they keep facing outwards (as the spec asks).
  The production extension's p:path on items and components points to objects in other model
  parts of the package (Bambu Studio's 3D/Objects/*.model); such a part's own unit is scaled to
  the root part's.
- Units: the coordinates are kept as stored, in the model's unit (micron, millimeter (the
  default), centimeter, inch, foot, meter); a unit other than millimeter is logged.
  -3mfmm converts to millimetres.
- Axes: kept as stored (right-handed, Z up: the build platform), as Noesis' STL reader keeps
  STL's; no axis change. The loader sets the preview's angle offset (setPreviewOption
  "setAngOfs" "0 270 0"), so the preview shows the model upright with its front (-Y) towards
  the camera, and "lightAxis" "2", so its lights sit in front and behind (Y) rather than above
  and below (Z); the vertex data stays Z up.
- Normals: 3MF has none; flat normals are generated (rpgFlatNormals, as Noesis' STL reader),
  which shows faceted CAD meshes as they are meant; then rpgOptimize welds identical vertices.
- Winding: 3MF's triangles are counter-clockwise seen from outside, as Noesis' (glTF, STL):
  kept.
- Properties: an object's pid / pindex is the default of its triangles; a triangle's pid with
  p1 (p2, p3 per corner; p1 when absent) overrides it. Every triangle corner becomes its own
  vertex, so per-corner properties work.
  - core <basematerials><base name displaycolor="#RRGGBB[AA]"/>: one NoeMaterial per base
    material (its name, the diffuse colour, sRGB as stored);
  - <m:colorgroup><m:color color=.../>: per-corner vertex colours, on a white material
    "3mf_vertexcolor"; <m:compositematerials> (mixtures of base materials): the mixed colour as
    vertex colours, the same way;
  - <m:texture2d path contenttype> + <m:texture2dgroup texid><m:tex2coord u v/>: the image
    (loaded with rapi.loadTexByHandler from the package, named after its file) on a material
    named after the texture, and the uvs. 3MF's v runs up from the bottom of the image,
    Noesis' down from the top: v is flipped (1 - v). tilestyleu/v and filter are not kept
    (Noesis materials have no per-texture wrap modes);
  - <m:multiproperties>: approximated: the texture layer gives the material and uvs (else the
    base material layer gives the material), colour layers give vertex colours, blended with
    their blendmethods (mix by the colour's alpha, or multiply);
  - triangles without any property: material "3mf_default". Display properties (PBR), slice
    data and beam lattices are ignored.

Writing: a 3MF package with [Content_Types].xml (rels, model, png), _rels/.rels (StartPart to
/3D/3dmodel.model) and 3D/3dmodel.model with unit="millimeter" (-3mfunit <unit> writes another
unit name; the values are not scaled) and xml:lang:
- one <object type="model"> per mesh with triangles, named after the mesh: positions as they
  are (no axis change), welded (identical positions become one vertex, so a mesh that was closed
  stays watertight), triangles in their winding (counter-clockwise outwards in both); triangles
  that collapse when welded (3MF wants three distinct vertices) are dropped; one <build> <item>
  per object, without a transform;
- a <basematerials> with one <base> per material the meshes use (displaycolor from the diffuse
  colour, with alpha when it is below 1); every object's pid / pindex points at its material;
- vertex colours: an <m:colorgroup> per mesh, with per-corner p1 p2 p3 on the triangles;
- diffuse textures (the material's texName found in the model's texture list) with uvs: the
  image as PNG in 3D/Textures/<name>.png (rapi.imageGetTexRGBA, encoded here), an
  <m:texture2d>, an <m:texture2dgroup> per mesh with per-corner tex2coords (v flipped back to
  3MF's bottom-up v), and the 3D/_rels/3dmodel.model.rels relationships (type
  .../2013/01/3dtexture); with both, an <m:multiproperties> of the texture and the colours
  (blendmethods multiply). -notex leaves the textures out (no uvs are written). The materials
  extension is not listed in requiredextensions: consumers without it fall back to the base
  materials. No thumbnail.
- What 3MF can't hold (skeleton, animations, morphs, normal/specular/... maps, blending, extra
  uv sets) is listed by openoesis' export loss report; in real Noesis a log line names it.
"""
from inc_noesis import *
import noesis
import rapi
import io
import os
import posixpath
import re
import struct
import zipfile
import zlib
import xml.etree.ElementTree as ET
from array import array
from xml.sax.saxutils import quoteattr

try:
    from urllib.parse import unquote
except ImportError:  # Python 2
    from urllib import unquote

try:
    # openoesis' extension API: fast mesh arrays and the export loss report (absent in real
    # Noesis, which reads the NoeMesh lists and gets a log line)
    from openoesis import plugin as _oo
except ImportError:
    _oo = None

NS_CORE = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
NS_MATERIAL = "http://schemas.microsoft.com/3dmanufacturing/material/2015/02"
NS_PRODUCTION = "http://schemas.microsoft.com/3dmanufacturing/production/2015/06"
NS_RELS = "http://schemas.openxmlformats.org/package/2006/relationships"
NS_TYPES = "http://schemas.openxmlformats.org/package/2006/content-types"
REL_MODEL = "http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"
REL_TEXTURE = "http://schemas.microsoft.com/3dmanufacturing/2013/01/3dtexture"
CT_MODEL = "application/vnd.ms-package.3dmanufacturing-3dmodel+xml"
CT_RELS = "application/vnd.openxmlformats-package.relationships+xml"
MODEL_PART = "3D/3dmodel.model"
# the unit's size in millimetres
UNITS = {"micron": 0.001, "millimeter": 1.0, "centimeter": 10.0, "inch": 25.4, "foot": 304.8, "meter": 1000.0}
KNOWN_EXTENSIONS = (NS_MATERIAL, NS_PRODUCTION)
DEFAULT_MATERIAL = "3mf_default"
VCOL_MATERIAL = "3mf_vertexcolor"
IDENTITY = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0)
MAX_DEPTH = 64


def registerNoesisTypes():
    handle = noesis.register("3D Manufacturing Format", ".3mf")
    noesis.setHandlerTypeCheck(handle, tmfCheckType)
    noesis.setHandlerLoadModel(handle, tmfLoadModel)
    noesis.setHandlerWriteModel(handle, tmfWriteModel)
    noesis.addOption(handle, "-3mfmm", "convert to millimetres on reading (default: the model's unit as stored).", 0)
    noesis.addOption(handle, "-3mfunit", "<unit> the unit written (micron, millimeter, centimeter, inch, foot, meter; "
                     "values are not scaled).", noesis.OPTFLAG_WANTARG)
    # the package holds its own textures: no texture files next to it
    noesis.setTypeExportOptions(handle, "-notex_internal")
    return 1


# ---------------------------------------------------------------------------------- package

def _localName(tag):
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _partName(target, source=""):
    """A relationship target as a part name without the leading '/' (relative targets resolve
    against the source part's folder)."""
    target = unquote(target.replace("\\", "/"))
    if not target.startswith("/"):
        target = posixpath.join("/" + posixpath.dirname(source), target)
    return posixpath.normpath(target).lstrip("/")


class Package:
    """The OPC zip: parts by name (case-insensitive, as OPC part names are)."""

    def __init__(self, data):
        self.zip = zipfile.ZipFile(io.BytesIO(bytes(data)))
        self.names = dict((n.lower(), n) for n in self.zip.namelist())

    def entry(self, part):
        return self.names.get(_partName(part).lower())

    def read(self, part):
        e = self.entry(part)
        return self.zip.read(e) if e is not None else None

    def relationships(self, part=""):
        """[(type, target part name)] of the package ("") or of a part."""
        if part:
            rels = posixpath.join(posixpath.dirname(part), "_rels", posixpath.basename(part) + ".rels")
        else:
            rels = "_rels/.rels"
        data = self.read(rels)
        out = []
        if data:
            try:
                root = ET.fromstring(data)
            except ET.ParseError:
                return out
            for el in root:
                if _localName(el.tag) == "Relationship" and el.get("Target"):
                    out.append((el.get("Type") or "", _partName(el.get("Target"), part)))
        return out

    def startPart(self):
        """The root model part's name, or None."""
        for kind, target in self.relationships():
            if kind == REL_MODEL and self.entry(target) is not None:
                return target
        if self.entry(MODEL_PART) is not None:
            return self.entry(MODEL_PART)
        return None


# ---------------------------------------------------------------------------------- reading

def tmfCheckType(data):
    if bytes(data[:4]) != b"PK\x03\x04":
        return 0
    try:
        return 1 if Package(data).startPart() else 0
    except Exception:
        return 0


def _floatAttr(el, name, default=0.0):
    try:
        return float(el.get(name))
    except (TypeError, ValueError):
        return default


def _intAttr(el, name):
    try:
        return int(el.get(name))
    except (TypeError, ValueError):
        return None


def _pathAttr(el):
    """The production extension's p:path (any namespace's 'path' attribute)."""
    for key, value in el.attrib.items():
        if _localName(key) == "path" and key != "path":
            return value
    return None


def _matrix(text):
    if not text:
        return IDENTITY
    try:
        m = tuple(float(x) for x in text.split())
    except ValueError:
        return IDENTITY
    return m if len(m) == 12 else IDENTITY


def _mul(a, b):
    """The 4x3 transform a, then b (points are row vectors: p * a * b)."""
    out = []
    for r in range(4):
        x, y, z = a[r * 3], a[r * 3 + 1], a[r * 3 + 2]
        for c in range(3):
            v = x * b[c] + y * b[3 + c] + z * b[6 + c]
            if r == 3:
                v += b[9 + c]
            out.append(v)
    return tuple(out)


def _scale(s):
    return (s, 0.0, 0.0, 0.0, s, 0.0, 0.0, 0.0, s, 0.0, 0.0, 0.0)


def _det(m):
    return (m[0] * (m[4] * m[8] - m[5] * m[7]) - m[1] * (m[3] * m[8] - m[5] * m[6]) +
            m[2] * (m[3] * m[7] - m[4] * m[6]))


def _color(text):
    """#RRGGBB or #RRGGBBAA as 4 floats (white if unreadable)."""
    text = (text or "").strip().lstrip("#")
    try:
        if len(text) == 6:
            text += "FF"
        if len(text) == 8:
            return tuple(int(text[i:i + 2], 16) / 255.0 for i in (0, 2, 4, 6))
    except ValueError:
        pass
    return (1.0, 1.0, 1.0, 1.0)


class ModelPart:
    """One model part: its unit, objects, property groups and build items."""

    def __init__(self, name, data):
        self.name = name
        root = ET.fromstring(data)
        self.unit = (root.get("unit") or "millimeter").strip().lower()
        prefixes = dict((p.decode("utf-8", "replace"), ns.decode("utf-8", "replace"))
                        for p, ns in re.findall(b'xmlns:([\\w.-]+)\\s*=\\s*["\']([^"\']*)["\']', data[:8192]))
        self.unknownRequired = [prefixes.get(p, p) for p in (root.get("requiredextensions") or "").split()
                                if prefixes.get(p, p) not in KNOWN_EXTENSIONS]
        self.objects = {}
        self.groups = {}
        self.order = []  # object ids in file order
        self.build = []  # (objectid, path, transform)
        for child in root:
            tag = _localName(child.tag)
            if tag == "resources":
                for res in child:
                    self.resource(res)
            elif tag == "build":
                for item in child:
                    if _localName(item.tag) == "item" and _intAttr(item, "objectid") is not None:
                        self.build.append((_intAttr(item, "objectid"), _pathAttr(item), _matrix(item.get("transform"))))

    def resource(self, el):
        tag = _localName(el.tag)
        rid = _intAttr(el, "id")
        if rid is None:
            return
        kids = list(el)
        if tag == "object":
            self.object(el, rid)
        elif tag == "basematerials":
            self.groups[rid] = ("base", [((b.get("name") or "").strip(), _color(b.get("displaycolor")))
                                         for b in kids if _localName(b.tag) == "base"])
        elif tag == "colorgroup":
            self.groups[rid] = ("color", [_color(c.get("color")) for c in kids if _localName(c.tag) == "color"])
        elif tag == "texture2d":
            self.groups[rid] = ("texture2d", (el.get("path") or "", el.get("contenttype") or ""))
        elif tag == "texture2dgroup":
            self.groups[rid] = ("tex", (_intAttr(el, "texid"),
                                        [(_floatAttr(c, "u"), _floatAttr(c, "v")) for c in kids
                                         if _localName(c.tag) == "tex2coord"]))
        elif tag == "compositematerials":
            indices = [int(x) for x in (el.get("matindices") or "").split() if x.lstrip("-").isdigit()]
            comps = []
            for c in kids:
                if _localName(c.tag) == "composite":
                    try:
                        comps.append([float(x) for x in (c.get("values") or "").split()])
                    except ValueError:
                        comps.append([])
            self.groups[rid] = ("composite", (_intAttr(el, "matid"), indices, comps))
        elif tag == "multiproperties":
            pids = [int(x) for x in (el.get("pids") or "").split() if x.isdigit()]
            blends = (el.get("blendmethods") or "").split()
            multis = []
            for m in kids:
                if _localName(m.tag) == "multi":
                    multis.append([int(x) for x in (m.get("pindices") or "").split() if x.isdigit()])
            self.groups[rid] = ("multi", (pids, blends, multis))

    def object(self, el, rid):
        obj = {"id": rid, "name": el.get("name") or "", "pid": _intAttr(el, "pid"), "pindex": _intAttr(el, "pindex"),
               "vertices": None, "triangles": None, "components": []}
        for child in el:
            tag = _localName(child.tag)
            if tag == "mesh":
                for part in child:
                    ptag = _localName(part.tag)
                    if ptag == "vertices":
                        obj["vertices"] = [(float(v.get("x")), float(v.get("y")), float(v.get("z")))
                                           for v in part if _localName(v.tag) == "vertex"]
                    elif ptag == "triangles":
                        tris = []
                        for t in part:
                            if _localName(t.tag) != "triangle":
                                continue
                            get = t.get
                            p1, pid = get("p1"), get("pid")
                            tris.append((int(get("v1")), int(get("v2")), int(get("v3")),
                                         int(pid) if pid is not None else None,
                                         int(p1) if p1 is not None else None,
                                         _intAttr(t, "p2"), _intAttr(t, "p3")))
                        obj["triangles"] = tris
            elif tag == "components":
                for c in child:
                    if _localName(c.tag) == "component" and _intAttr(c, "objectid") is not None:
                        obj["components"].append((_intAttr(c, "objectid"), _pathAttr(c), _matrix(c.get("transform"))))
        self.objects[rid] = obj
        self.order.append(rid)


class _Bucket:
    """Triangle corners of one material and vertex layout."""

    def __init__(self):
        self.pos = array("f")
        self.col = array("f")
        self.uv = array("f")


class TmfLoader:
    def __init__(self, data):
        self.pkg = Package(data)
        self.parts = {}
        self.matList = []
        self.texList = []
        self.materials = {}  # key -> material name
        self.textures = {}  # (part, texture2d id) -> NoeTexture or None
        self.usedNames = {"mat": set(), "tex": set()}
        self.resolved = {}  # (part, pid, index) -> (material, colour, uv)
        self.toMm = noesis.optWasInvoked("-3mfmm")

    def part(self, name):
        key = _partName(name).lower()
        if key not in self.parts:
            data = self.pkg.read(name)
            if data is None:
                noesis.logOutput("3mf: model part %s not found.\n" % name)
                self.parts[key] = None
            else:
                try:
                    p = ModelPart(_partName(name), data)
                except (ET.ParseError, ValueError, TypeError) as e:
                    noesis.logOutput("3mf: model part %s is unreadable: %s\n" % (name, e))
                    self.parts[key] = None
                    return None
                for ns in p.unknownRequired:
                    noesis.logOutput("3mf: %s requires the unsupported extension %s; loading what the core and "
                                     "materials extension describe.\n" % (p.name, ns))
                self.parts[key] = p
        return self.parts[key]

    def uniqueName(self, name, kind="mat"):
        used = self.usedNames[kind]
        base, n = name, 1
        while name.lower() in used:
            n += 1
            name = "%s_%d" % (base, n)
        used.add(name.lower())
        return name

    # materials

    def material(self, key, make):
        name = self.materials.get(key)
        if name is None:
            mat = make()
            mat.name = self.uniqueName(mat.name)
            self.matList.append(mat)
            name = self.materials[key] = mat.name
        return name

    def defaultMaterial(self):
        return self.material(DEFAULT_MATERIAL, lambda: NoeMaterial(DEFAULT_MATERIAL, ""))

    def vcolMaterial(self):
        return self.material(VCOL_MATERIAL, lambda: NoeMaterial(VCOL_MATERIAL, ""))

    def baseMaterial(self, part, gid, index):
        name, rgba = self.groupOf(part, gid)[1][index]

        def make():
            m = NoeMaterial(name or "material%d_%d" % (gid, index), "")
            m.setDiffuseColor(NoeVec4(list(rgba)))
            return m
        return self.material((part.name, gid, index), make)

    def texture(self, part, texid):
        key = (part.name, texid)
        if key in self.textures:
            return self.textures[key]
        tex = None
        group = part.groups.get(texid)
        if group is not None and group[0] == "texture2d":
            path, contentType = group[1]
            data = self.pkg.read(path)
            if data is None:
                noesis.logOutput("3mf: texture %s not found.\n" % path)
            else:
                ext = os.path.splitext(path)[1].lower()
                if "jpeg" in contentType or "jpg" in contentType:
                    ext = ".jpg"
                elif "png" in contentType or not ext:
                    ext = ".png"
                tex = rapi.loadTexByHandler(data, ext)
                if tex is None:
                    noesis.logOutput("3mf: texture %s could not be loaded.\n" % path)
                else:
                    tex.name = self.uniqueName(posixpath.basename(_partName(path)), "tex")
                    self.texList.append(tex)
        self.textures[key] = tex
        return tex

    def textureMaterial(self, part, texid):
        def make():
            tex = self.texture(part, texid)
            return NoeMaterial(tex.name if tex is not None else "texture%d" % texid, tex.name if tex is not None else "")
        return self.material(("tex", part.name, texid), make)

    # properties

    def groupOf(self, part, pid):
        return part.groups.get(pid) or (None, None)

    def resolve(self, part, pid, index):
        """(material name, rgba or None, (u, v) or None) of property `index` of group `pid`."""
        key = (part.name, pid, index)
        r = self.resolved.get(key)
        if r is None:
            r = self.resolved[key] = self._resolve(part, pid, index)
        return r

    def _resolve(self, part, pid, index):
        kind, data = self.groupOf(part, pid)
        if index is None or index < 0:
            kind = None
        try:
            if kind == "base":
                return (self.baseMaterial(part, pid, index), None, None)
            if kind == "color":
                return (self.vcolMaterial(), data[index], None)
            if kind == "tex":
                texid, coords = data
                u, v = coords[index]
                return (self.textureMaterial(part, texid), None, (u, 1.0 - v))
            if kind == "composite":
                return (self.vcolMaterial(), self.compositeColor(part, data, index), None)
            if kind == "multi":
                return self.multi(part, data, index)
        except (IndexError, TypeError):
            pass
        return (self.defaultMaterial(), None, None)

    def compositeColor(self, part, data, index):
        matid, indices, comps = data
        bases = self.groupOf(part, matid)[1] or []
        values = comps[index]
        total, acc = 0.0, [0.0, 0.0, 0.0, 0.0]
        for k, w in enumerate(values):
            if k < len(indices) and 0 <= indices[k] < len(bases) and w > 0:
                rgba = bases[indices[k]][1]
                acc = [a + c * w for a, c in zip(acc, rgba)]
                total += w
        return tuple(a / total for a in acc) if total > 0 else (1.0, 1.0, 1.0, 1.0)

    def multi(self, part, data, index):
        pids, blends, multis = data
        pindices = multis[index]
        mat, col, uv = None, None, None
        for layer, lpid in enumerate(pids):
            li = pindices[layer] if layer < len(pindices) else 0
            kind = self.groupOf(part, lpid)[0]
            m, c, u = self.resolve(part, lpid, li)
            if kind == "tex":
                mat, uv = m, u
            elif kind == "base":
                if mat is None:
                    mat = m
            elif c is not None:
                if col is None:
                    col = c
                elif layer - 1 < len(blends) and blends[layer - 1] == "multiply":
                    col = tuple(a * b for a, b in zip(col, c))
                else:
                    a = c[3]
                    col = tuple(p * (1.0 - a) + q * a for p, q in zip(col[:3], c[:3])) + (max(col[3], a),)
        return (mat or (self.vcolMaterial() if col is not None else self.defaultMaterial()), col, uv)

    # geometry

    def instances(self, part, objectid, xform, out, depth=0):
        """(part, object, transform) of every mesh object `objectid` places."""
        obj = part.objects.get(objectid) if part is not None else None
        if obj is None:
            noesis.logOutput("3mf: object %s not found.\n" % objectid)
            return
        if depth > MAX_DEPTH:
            noesis.logOutput("3mf: components nested too deep (object %d).\n" % objectid)
            return
        for cid, path, cx in obj["components"]:
            cpart = part
            local = cx
            if path:
                cpart = self.part(path)
                if cpart is not None and cpart.unit != part.unit and cpart.unit in UNITS and part.unit in UNITS:
                    local = _mul(_scale(UNITS[cpart.unit] / UNITS[part.unit]), cx)
            self.instances(cpart, cid, _mul(local, xform), out, depth + 1)
        if obj["vertices"] and obj["triangles"]:
            out.append((part, obj, xform))

    def emit(self, part, obj, xform):
        """Commits one placed mesh object's triangles."""
        m = xform
        verts = [(x * m[0] + y * m[3] + z * m[6] + m[9], x * m[1] + y * m[4] + z * m[7] + m[10],
                  x * m[2] + y * m[5] + z * m[8] + m[11]) for x, y, z in obj["vertices"]]
        mirrored = _det(m) < 0
        nv = len(verts)
        opid, oindex = obj["pid"], obj["pindex"]
        buckets = {}
        skipped = 0
        for v1, v2, v3, pid, p1, p2, p3 in obj["triangles"]:
            if not (0 <= v1 < nv and 0 <= v2 < nv and 0 <= v3 < nv):
                skipped += 1
                continue
            if pid is None:
                pid = opid
            if pid is None:
                props = None
            else:
                if p1 is None:
                    p1 = oindex if oindex is not None else 0
                    p2 = p3 = None
                if p2 is None or p3 is None:
                    p2 = p3 = p1
                props = (self.resolve(part, pid, p1), self.resolve(part, pid, p2), self.resolve(part, pid, p3))
            if props is None:
                props = ((self.defaultMaterial(), None, None),) * 3
            corners = [(v1, props[0]), (v2, props[1]), (v3, props[2])]
            if mirrored:
                corners = [corners[0], corners[2], corners[1]]
            first = props[0]
            hasCol, hasUv = first[1] is not None, first[2] is not None
            key = (first[0], hasCol, hasUv)
            b = buckets.get(key)
            if b is None:
                b = buckets[key] = _Bucket()
            for vi, prop in corners:
                b.pos.extend(verts[vi])
                if hasCol:
                    b.col.extend(prop[1] if prop[1] is not None else (1.0, 1.0, 1.0, 1.0))
                if hasUv:
                    b.uv.extend(prop[2] if prop[2] is not None else (0.0, 0.0))
        if skipped:
            noesis.logOutput("3mf: %d triangles of object %d have bad vertex indices, skipped.\n" % (skipped, obj["id"]))
        for (matName, hasCol, hasUv) in sorted(buckets):
            b = buckets[(matName, hasCol, hasUv)]
            count = len(b.pos) // 3
            if not count:
                continue
            rapi.rpgSetMaterial(matName)
            rapi.rpgBindPositionBuffer(b.pos.tobytes(), noesis.RPGEODATA_FLOAT, 12)
            if hasCol:
                rapi.rpgBindColorBuffer(b.col.tobytes(), noesis.RPGEODATA_FLOAT, 16, 4)
            if hasUv:
                rapi.rpgBindUV1Buffer(b.uv.tobytes(), noesis.RPGEODATA_FLOAT, 8)
            rapi.rpgCommitTriangles(array("i", range(count)).tobytes(), noesis.RPGEODATA_INT, count,
                                    noesis.RPGEO_TRIANGLE, 1)
            rapi.rpgClearBufferBinds()

    def load(self, mdlList):
        start = self.pkg.startPart()
        if start is None:
            noesis.logOutput("3mf: no 3D model part in the package.\n")
            return 0
        root = self.part(start)
        if root is None:
            return 0
        if root.unit not in UNITS:
            noesis.logOutput("3mf: unknown unit '%s', taken as millimeter.\n" % root.unit)
            root.unit = "millimeter"
        world = IDENTITY
        if self.toMm and root.unit != "millimeter":
            world = _scale(UNITS[root.unit])
            noesis.logOutput("3mf: unit %s, converted to millimetres.\n" % root.unit)
        elif root.unit != "millimeter":
            noesis.logOutput("3mf: unit %s; coordinates kept as stored (-3mfmm converts to millimetres).\n" % root.unit)
        build = root.build
        if not build:
            # no build items: show the objects no other object uses as a component
            used = set(c[0] for o in root.objects.values() for c in o["components"] if not c[1])
            build = [(oid, None, IDENTITY) for oid in root.order if oid not in used]
            noesis.logOutput("3mf: the model has no build items; showing its top-level objects.\n")
        rapi.rpgCreateContext()
        counts = {}
        emitted = 0
        for oid, path, xform in build:
            part = self.part(path) if path else root
            if part is None:
                continue
            obj = part.objects.get(oid)
            local = xform
            if part is not root and part.unit != root.unit and part.unit in UNITS:
                local = _mul(_scale(UNITS[part.unit] / UNITS[root.unit]), xform)
            placed = []
            self.instances(part, oid, _mul(local, world), placed)
            if not placed:
                continue
            name = (obj["name"] if obj and obj["name"] else "object%d" % oid)
            counts[name] = counts.get(name, 0) + 1
            rapi.rpgSetName(name if counts[name] == 1 else "%s_%d" % (name, counts[name]))
            for p, o, x in placed:
                self.emit(p, o, x)
                emitted += 1
        if not emitted:
            noesis.logOutput("3mf: nothing to show (no mesh in the build).\n")
            return 0
        rapi.rpgFlatNormals()
        rapi.rpgOptimize()
        mdl = rapi.rpgConstructModel()
        if mdl is None:
            return 0
        mdl.setModelMaterials(NoeModelMaterials(self.texList, self.matList))
        mdlList.append(mdl)
        # Z up: the preview shows the model upright with its front (-Y) towards the camera
        rapi.setPreviewOption("setAngOfs", "0 270 0")
        # the lights in front and behind (Y: (2 + 2) % 3), not above and below (Z)
        rapi.setPreviewOption("lightAxis", "2")
        return 1


def tmfLoadModel(data, mdlList):
    try:
        loader = TmfLoader(data)
    except (zipfile.BadZipfile, ET.ParseError) as e:
        noesis.logOutput("3mf: unreadable package: %s\n" % e)
        return 0
    return loader.load(mdlList)


# ---------------------------------------------------------------------------------- writing

def _reportLosses(mdl):
    """What the 3MF package can't hold: openoesis' export loss report, else a log line."""
    if _oo is not None:
        _oo.reportLosses(mdl, set(["texture", "vertexColours"]))
        return
    mats = list(mdl.modelMats.matList or []) if mdl.modelMats is not None else []
    lost = []
    for label, attr in (("normal maps", "nrmTexName"), ("specular maps", "specTexName"),
                        ("environment maps", "envTexName"), ("bump maps", "bumpTexName"),
                        ("opacity maps", "opacTexName"), ("occlusion maps", "occlTexName")):
        n = sum(1 for m in mats if getattr(m, attr, None))
        if n:
            lost.append("%s (%d materials)" % (label, n))
    n = sum(1 for m in mats if getattr(m, "blendSrc", 0) or getattr(m, "blendDst", 0))
    if n:
        lost.append("blend modes (%d materials)" % n)
    n = sum(1 for m in mdl.meshes if getattr(m, "lmUVs", None))
    if n:
        lost.append("second UV sets (%d meshes)" % n)
    n = sum(1 for m in mdl.meshes if getattr(m, "morphList", None))
    if n:
        lost.append("morph targets (%d meshes)" % n)
    if mdl.bones:
        lost.append("skeleton (%d bones)" % len(mdl.bones))
    if mdl.anims:
        lost.append("animations (%d)" % len(mdl.anims))
    if lost:
        noesis.logOutput("3mf: not representable: %s\n" % ", ".join(lost))


def _meshData(mesh):
    """(positions [(x, y, z)], triangle indices, uvs [(u, v)] or None, colours [(r, g, b, a)] or None)."""
    if _oo is not None:
        a = _oo.meshArrays(mesh)
        pos = a["positions"].tolist() if a["positions"] is not None else []
        tri = a["triangles"].tolist() if a["triangles"] is not None else []
        uvs = a["uvs"].tolist() if a["uvs"] is not None else None
        cols = a["colors"].tolist() if a["colors"] is not None else None
    else:
        pos = [(p[0], p[1], p[2]) for p in mesh.positions]
        tri = list(mesh.indices)
        uvs = [(u[0], u[1]) for u in mesh.uvs] if mesh.uvs else None
        cols = [(c[0], c[1], c[2], c[3]) for c in mesh.colors] if mesh.colors else None
    n = len(pos)
    if uvs is not None and len(uvs) != n:
        uvs = None
    if cols is not None and len(cols) != n:
        cols = None
    return pos, tri[:len(tri) // 3 * 3], uvs, cols


def _num(x):
    s = "%.9g" % x
    return "0" if s == "-0" else s


def _hexColor(c):
    def b(x):
        return max(0, min(255, int(round(float(x) * 255.0))))
    rgb = "#%02X%02X%02X" % (b(c[0]), b(c[1]), b(c[2]))
    a = b(c[3]) if len(c) > 3 else 255
    return rgb if a == 255 else rgb + "%02X" % a


def _sameTexture(a, b):
    a, b = a.replace("\\", "/").lower(), b.replace("\\", "/").lower()
    return a == b or os.path.splitext(a)[0] == os.path.splitext(b)[0] or os.path.basename(a) == os.path.basename(b)


def _texPartName(name, used):
    stem = os.path.splitext(os.path.basename(name.replace("\\", "/")))[0]
    stem = re.sub(r"[^A-Za-z0-9._-]", "_", stem) or "texture"
    part, n = "3D/Textures/%s.png" % stem, 1
    while part.lower() in used:
        n += 1
        part = "3D/Textures/%s_%d.png" % (stem, n)
    used.add(part.lower())
    return part


def _encodePNG(width, height, rgba):
    rows = b"".join(b"\x00" + bytes(rgba[y * width * 4:(y + 1) * width * 4]) for y in range(height))

    def chunk(kind, payload):
        return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)) +
            chunk(b"IDAT", zlib.compress(rows, 9)) + chunk(b"IEND", b""))


class TmfWriter:
    def __init__(self, mdl):
        self.mdl = mdl
        mm = mdl.modelMats
        self.mats = list(mm.matList or []) if mm is not None else []
        self.texList = list(mm.texList or []) if mm is not None else []
        self.noTex = noesis.optWasInvoked("-notex")
        self.nextId = 2  # 1 is the basematerials group
        self.bases = []  # (name, colour)
        self.baseIndex = {}
        self.resources = []  # XML of the resources after the basematerials, in order
        self.objects = []  # object ids
        self.textures = {}  # id(NoeTexture) -> texture2d id
        self.files = []  # (part name, bytes)
        self.texRels = []
        self.usedParts = set()
        self.dropped = 0

    def newId(self):
        rid = self.nextId
        self.nextId += 1
        return rid

    def material(self, name):
        for m in self.mats:
            if m.name == name:
                return m
        return None

    def base(self, mat, name):
        key = name or ""
        if key not in self.baseIndex:
            colour = (1.0, 1.0, 1.0, 1.0)
            if mat is not None and getattr(mat, "diffuseColor", None) is not None:
                try:
                    colour = tuple(float(mat.diffuseColor[i]) for i in range(4))
                except (TypeError, IndexError, ValueError):
                    pass
            self.baseIndex[key] = len(self.bases)
            self.bases.append((name or DEFAULT_MATERIAL, colour))
        return self.baseIndex[key]

    def texture2d(self, mat):
        """The texture2d id of the material's diffuse texture, written once, or None."""
        if self.noTex or mat is None or not isinstance(getattr(mat, "texName", None), str) or not mat.texName:
            return None
        tex = None
        for t in self.texList:
            if t.name and _sameTexture(t.name, mat.texName):
                tex = t
                break
        if tex is None:
            return None
        if id(tex) not in self.textures:
            rgba = rapi.imageGetTexRGBA(tex)
            if rgba is None:
                self.textures[id(tex)] = None
                return None
            part = _texPartName(tex.name, self.usedParts)
            self.files.append((part, _encodePNG(tex.width, tex.height, rgba)))
            self.texRels.append("/" + part)
            rid = self.newId()
            self.resources.append('  <m:texture2d id="%d" path=%s contenttype="image/png" />' % (rid, quoteattr("/" + part)))
            self.textures[id(tex)] = rid
        return self.textures[id(tex)]

    def mesh(self, mesh):
        pos, tri, uvs, cols = _meshData(mesh)
        if len(tri) < 3 or not pos:
            return
        weld, verts, remap = {}, [], []
        for p in pos:
            key = (p[0], p[1], p[2])
            k = weld.get(key)
            if k is None:
                k = weld[key] = len(verts)
                verts.append(key)
            remap.append(k)
        faces = []
        n = len(pos)
        for t in range(0, len(tri), 3):
            a, b, c = tri[t], tri[t + 1], tri[t + 2]
            if not (a < n and b < n and c < n):
                self.dropped += 1
                continue
            if remap[a] == remap[b] or remap[b] == remap[c] or remap[a] == remap[c]:
                self.dropped += 1
                continue
            faces.append((a, b, c))
        if not faces:
            return
        mat = self.material(mesh.matName)
        pindex = self.base(mat, mesh.matName)
        texid = self.texture2d(mat) if uvs is not None else None

        out = []
        corner = None  # corner index -> property index in the triangles' group
        pid = None
        if texid is not None:
            gid = self.newId()
            index, coords = {}, []
            uvAt = []
            for u, v in uvs:
                key = (_num(u), _num(1.0 - v))  # back to 3MF's bottom-up v
                k = index.get(key)
                if k is None:
                    k = index[key] = len(coords)
                    coords.append(key)
                uvAt.append(k)
            out.append('  <m:texture2dgroup id="%d" texid="%d">' % (gid, texid))
            out += ['   <m:tex2coord u="%s" v="%s" />' % c for c in coords]
            out.append("  </m:texture2dgroup>")
            corner, pid = uvAt, gid
        if cols is not None:
            gid = self.newId()
            index, colours, colAt = {}, [], []
            for c in cols:
                key = _hexColor(c)
                k = index.get(key)
                if k is None:
                    k = index[key] = len(colours)
                    colours.append(key)
                colAt.append(k)
            out.append('  <m:colorgroup id="%d">' % gid)
            out += ['   <m:color color="%s" />' % c for c in colours]
            out.append("  </m:colorgroup>")
            if corner is None:
                corner, pid = colAt, gid
            else:
                # texture and colours: one multiproperties layer each, the colours multiplied
                mid = self.newId()
                index, multis, multiAt = {}, [], []
                for k in range(n):
                    key = (corner[k], colAt[k])
                    j = index.get(key)
                    if j is None:
                        j = index[key] = len(multis)
                        multis.append(key)
                    multiAt.append(j)
                out.append('  <m:multiproperties id="%d" pids="%d %d" blendmethods="multiply">' % (mid, pid, gid))
                out += ['   <m:multi pindices="%d %d" />' % m for m in multis]
                out.append("  </m:multiproperties>")
                corner, pid = multiAt, mid

        oid = self.newId()
        name = mesh.name or "object%d" % oid
        out.append('  <object id="%d" type="model" name=%s pid="1" pindex="%d">' % (oid, quoteattr(name), pindex))
        out.append("   <mesh>")
        out.append("    <vertices>")
        out += ['     <vertex x="%s" y="%s" z="%s" />' % (_num(x), _num(y), _num(z)) for x, y, z in verts]
        out.append("    </vertices>")
        out.append("    <triangles>")
        if corner is None:
            out += ['     <triangle v1="%d" v2="%d" v3="%d" />' % (remap[a], remap[b], remap[c]) for a, b, c in faces]
        else:
            out += ['     <triangle v1="%d" v2="%d" v3="%d" pid="%d" p1="%d" p2="%d" p3="%d" />' %
                    (remap[a], remap[b], remap[c], pid, corner[a], corner[b], corner[c]) for a, b, c in faces]
        out.append("    </triangles>")
        out.append("   </mesh>")
        out.append("  </object>")
        self.resources += out
        self.objects.append(oid)

    def modelXml(self, unit):
        out = ['<?xml version="1.0" encoding="UTF-8"?>',
               '<model unit="%s" xml:lang="en-US" xmlns="%s" xmlns:m="%s">' % (unit, NS_CORE, NS_MATERIAL),
               ' <metadata name="Application">Noesis 3MF plugin (fmt_3mf.py)</metadata>',
               " <resources>",
               '  <basematerials id="1">']
        out += ['   <base name=%s displaycolor="%s" />' % (quoteattr(name), _hexColor(c)) for name, c in self.bases]
        out.append("  </basematerials>")
        out += self.resources
        out.append(" </resources>")
        out.append(" <build>")
        out += ['  <item objectid="%d" />' % oid for oid in self.objects]
        out.append(" </build>")
        out.append("</model>")
        return ("\n".join(out) + "\n").encode("utf-8")

    def package(self, unit):
        out = io.BytesIO()
        z = zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED)
        types = ['<?xml version="1.0" encoding="UTF-8"?>', '<Types xmlns="%s">' % NS_TYPES,
                 ' <Default Extension="rels" ContentType="%s" />' % CT_RELS,
                 ' <Default Extension="model" ContentType="%s" />' % CT_MODEL,
                 ' <Default Extension="png" ContentType="image/png" />', "</Types>"]
        z.writestr("[Content_Types].xml", ("\n".join(types) + "\n").encode("utf-8"))
        z.writestr("_rels/.rels", self.relsXml([("/" + MODEL_PART, REL_MODEL)]))
        z.writestr(MODEL_PART, self.modelXml(unit))
        if self.texRels:
            z.writestr("3D/_rels/3dmodel.model.rels", self.relsXml([(t, REL_TEXTURE) for t in self.texRels]))
        for part, data in self.files:
            z.writestr(part, data)
        z.close()
        return out.getvalue()

    def relsXml(self, rels):
        out = ['<?xml version="1.0" encoding="UTF-8"?>', '<Relationships xmlns="%s">' % NS_RELS]
        out += [' <Relationship Target=%s Id="rel%d" Type="%s" />' % (quoteattr(target), i, kind)
                for i, (target, kind) in enumerate(rels)]
        out.append("</Relationships>")
        return ("\n".join(out) + "\n").encode("utf-8")


def tmfWriteModel(mdl, bs):
    _reportLosses(mdl)
    unit = "millimeter"
    if noesis.optWasInvoked("-3mfunit"):
        arg = (noesis.optGetArg("-3mfunit") or "").strip().lower()
        if arg in UNITS:
            unit = arg
        else:
            noesis.logOutput("3mf: unknown unit '%s' (micron, millimeter, centimeter, inch, foot, meter); "
                             "writing millimeter.\n" % arg)
    w = TmfWriter(mdl)
    for mesh in mdl.meshes:
        w.mesh(mesh)
    if not w.objects:
        noesis.logOutput("ERROR: No triangles to export!\n")
        return 0
    if w.dropped:
        noesis.logOutput("3mf: %d degenerate triangles left out.\n" % w.dropped)
    noesis.logOutput("Exporting %d objects.\n" % len(w.objects))
    bs.writeBytes(w.package(unit))
    return 1
