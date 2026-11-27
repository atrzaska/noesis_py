"""Metasequoia models (.mqo text, .mqoz zip, with the .mqx plug-in data): reading and writing.

Originally written by finale00 (noesis-plugins-official, finale00/fmt_Metasequoia_mqo.py: the
"Metasequoia" .mqo loader with tex() materials); rewritten for full reading and writing. Format:
https://metaseq.net/en/format.html; the .mqx bone and morph plug-in data as binzume/modelconv
(github.com/binzume/modelconv, mqo/bone_plugin.go, morph_plugin.go) reads and writes it.

Reading (Format Text Ver 1.0 .. 1.2):
- text in Shift-JIS, or UTF-8 with a BOM or "CodePage utf8"; unreadable bytes are replaced;
  BVertex (binary vertex) chunks are read too; unknown chunks are skipped by brace matching.
- Material: shader (1 = constant: unlit), vcol (vertex colours), dbls (double-sided), col, dif,
  amb, emi, spc, power, Metasequoia 4's amb_col / emi_col / spc_col, tex, aplane (alpha map:
  the opacity texture), bump (a height map: the bump texture; under the glTF shader the normal
  map, as binzume/modelconv's glTF conversion takes it). Noesis has no emission: the diffuse
  colour is col * min(dif + emi * max(emi_col), 1). Every parameter as read (reflect, refract,
  uid, ...) is
  kept on the NoeMaterial as `mqoParams` (name -> value text), so writing the model back as
  .mqo restores what has no Noesis equivalent.
- MaterialEx2 (Metasequoia 4; the syntax binzume/modelconv reads: per material shadertype,
  shadername, shaderparam <n> { Name type value }, shadermapping <n> { "Map" "path" },
  shadermappingparam "Map" <n> {...}): with the "glTF" shader, AlphaMode 1 is opaque (no default
  blend), 2 a mask (alpha test at AlphaCutOff / AlphaCutoff), 3 blended; Extensions.Unlit is
  unlit; Metallic / Roughness become Noesis' PBR metal and roughness (NMATFLAG_PBR_METAL when the
  material has a normal map); the Specular (else SpecularColor) mapping is the specular texture.
  Other shaders and parameters are kept as read and written back.
- Projection mapping (proj_type 1 flat, 2 cylindrical, 3 spherical with proj_pos, proj_scale,
  proj_angle): the faces of such materials get UVs from their positions. The flat projection
  matches what Metasequoia stores (proj_scale is the half size of the projected square); the
  cylindrical and spherical ones wrap u once around the projection's Y axis and are not checked
  against Metasequoia.
- Object: visible (hidden objects are skipped unless -mqohidden), shading / facet (flat, or
  normals smoothed across edges up to the facet angle), mirror / mirror_axis (applied: a mirrored
  copy for every combination of the mirror axes; -mqonomirror leaves it out), lathe / lathe_axis
  / lathe_seg (2-point lines revolved into quads), patch / segment (subdivision surfaces:
  Catmull-Clark, also for Metasequoia's spline types 1 and 2, which are approximated by it, with
  segment levels for Catmull-Clark / OpenSubdiv and log2(segment) levels for the splines, at most
  3 and about 250000 faces per object; UVs and colours are interpolated linearly per face, there
  are no creases; -mqonosubdiv loads the control mesh), vertex, BVertex, vertexattr uid (vertex
  IDs for the .mqx), face (any number of vertices, fan-triangulated; 1- and 2-point faces are
  skipped unless lathed), V, M (none or -1: a default material), UV, COL (vertex colours, used by
  vcol materials), N (Metasequoia 4's stored normals: a flag per corner, x y z for those with
  bit 2; they replace the computed ones, mirrored with mirror copies, dropped when subdivided).
  depth (the object tree) is not kept (objects become flat meshes), scale / rotation /
  translation are kept as they
  are: they are the object's local axes for editing, the vertices are stored in model space
  (an object with a translation is not moved by it).
- .mqx (IncludeXml, else <name>.mqx next to the file or in the .mqoz): bones (the Bone plug-in's
  BoneSet2, or the older BoneSet) with their parents, positions and per-vertex weights (by object
  uid and vertex uid, which default to their 1-based indices), and morphs (the Morph plug-in: a
  base object's targets are objects with its vertex count, which become morph frames of the base
  and are not drawn themselves). Mirrored and lathed copies take the source vertices' weights.
- Coordinates are used as they are (Y up, right-handed, as glTF and Noesis; binzume/modelconv
  converts MQO to glTF without an axis change), but Metasequoia's front faces wind clockwise:
  the faces are reversed. Units are kept. UVs are top-down, as in Noesis.
- Textures (tex, aplane, bump) are loaded into the model's texture list (from the .mqoz, else
  next to the file), so they show and are written by exports.
- The .mqx's material sidecar (SIDECAR_PLUGIN, written by this plugin in openoesis): every
  attribute the written NoeMaterials had (openoesis.plugin.applyMaterialSidecar: the same schema
  as glTF's OPENOESIS_material), over what the MQO material gave; the textures it names (cube
  maps as .dds) are loaded. Needs openoesis: real Noesis has no openoesis.plugin and ignores it.
  The env-map-only block (ENV_PLUGIN) of files written before is still read.

Writing: "Metasequoia Document", Format Text Ver 1.0 in Shift-JIS (Ver 1.2 with "CodePage utf8"
when a name can't be encoded in Shift-JIS), a Scene chunk, one material per Noesis material
(read ones with their parameters as read when their colour is unchanged, else col from the
diffuse colour and spc / power from the specular colour; dbls from NMATFLAG_TWOSIDED, vcol when
its meshes have vertex colours, tex / aplane / bump from texName / opacTexName / bumpTexName as
given: Noesis' texture export writes the model's textures next to the output and openoesis
points the names at them; texture files next to the source that the model doesn't hold, as a
PMX's, are copied, except with -notex; projections are written as their UVs), one object per mesh
(welded positions, triangles with UVs, COL and the normals as N() wound clockwise, identity local
axes, depth 0, no patch), MaterialEx2 (Ver 1.1, with Metasequoia 4 data): a material read with
one, unchanged, gets it back as read; one with a normal or specular map gets the glTF shader
(the normal map as bump, AlphaMode from Noesis' blending: 3 with a blend mode, 2 + AlphaCutOff
with an alpha test, 1 without the default blend, else 3; Metallic / Roughness for PBR materials;
the specular texture as the Specular mapping),
a hidden object per morph frame, Eof. With bones, morphs or (in openoesis) materials a .mqx is
written next to it (IncludeXml): BoneSet2 bones at their bind positions with their weights
(percent), the Morph plug-in's target lists, and in openoesis the material sidecar (SIDECAR_PLUGIN,
JSON: every NoeMaterial attribute, so environment maps, blend modes, rim lighting, passes... come
back; texture names as the written files). Environment cube maps are written next to the output as
.dds (all six faces; Noesis' texture export would write their first face as PNG). Metasequoia
ignores the sidecar. In real Noesis (no openoesis.plugin) there is no sidecar, and a log line names
the material features MQO can't hold; in openoesis the export's loss report does. .mqoz writes the
.mqo, .mqx and the textures as PNG (cube maps as .dds) into a zip.
"""
from inc_noesis import *
import noesis
import rapi
import io
import math
import os
import re
import shutil
import struct
import zipfile
import zlib
import xml.etree.ElementTree as ET
import json

try:
    # openoesis' extension API: the material sidecar (absent in real Noesis, where the .mqx gets
    # no sidecar and the materials only what MQO and MaterialEx2 hold)
    from openoesis import plugin as _oo
except ImportError:
    _oo = None

DEFAULT_MATERIAL = "mqo_default"
BONE_PLUGIN = "Plugin.56A31D20.71F282AB"
MORPH_PLUGIN = "Plugin.56A31D20.C452C6DB"
# openoesis' own .mqx plug-in data ("OPNO" "SID1"): the material sidecar (openoesis.plugin's
# materialSidecar: every NoeMaterial attribute) as JSON, which Metasequoia ignores
SIDECAR_PLUGIN = "Plugin.4F504E4F.53494431"
# the env-map-only block ("OPNO" "ENV1") an earlier version wrote: still read
ENV_PLUGIN = "Plugin.4F504E4F.454E5631"
NTEXFLAG_CUBEMAP = 256
MAX_SUBDIV_LEVELS = 3
MAX_SUBDIV_FACES = 250000


def registerNoesisTypes():
    handle = noesis.register("Metasequoia", ".mqo")
    noesis.setHandlerTypeCheck(handle, noepyCheckType)
    noesis.setHandlerLoadModel(handle, noepyLoadModel)
    noesis.setHandlerWriteModel(handle, noepyWriteModel)
    noesis.addOption(handle, "-mqohidden", "load hidden objects too.", 0)
    noesis.addOption(handle, "-mqonomirror", "don't apply objects' mirroring.", 0)
    noesis.addOption(handle, "-mqonosubdiv", "don't subdivide patch objects (the control mesh).", 0)
    zh = noesis.register("Metasequoia (zip)", ".mqoz")
    noesis.setHandlerTypeCheck(zh, noepyCheckTypeZip)
    noesis.setHandlerLoadModel(zh, noepyLoadModelZip)
    noesis.setHandlerWriteModel(zh, noepyWriteModelZip)
    # the zip holds its own textures: no texture files next to it
    noesis.setTypeExportOptions(zh, "-notex_internal")
    return 1


# ---------------------------------------------------------------------------------- reading

def noepyCheckType(data):
    head = bytes(data[:64])
    if head[:3] == b"\xef\xbb\xbf":
        head = head[3:]
    return 1 if head.startswith(b"Metasequoia Document") else 0


def noepyCheckTypeZip(data):
    if bytes(data[:4]) != b"PK\x03\x04":
        return 0
    try:
        return 1 if _zipModelName(zipfile.ZipFile(io.BytesIO(bytes(data)))) else 0
    except Exception:
        return 0


def noepyLoadModel(data, mdlList):
    return _load(bytes(data), None, None, mdlList)


def noepyLoadModelZip(data, mdlList):
    archive = zipfile.ZipFile(io.BytesIO(bytes(data)))
    name = _zipModelName(archive)
    if not name:
        noesis.doException("mqoz: no .mqo in the archive.")
    return _load(archive.read(name), archive, name, mdlList)


def _zipModelName(archive):
    for name in archive.namelist():
        if name.lower().endswith(".mqo"):
            return name
    return None


def _load(data, archive, zipName, mdlList):
    ctx = rapi.rpgCreateContext()
    doc = parseDocument(decodeText(expandBinaryVertices(data)))
    mqx = readMqx(_mqxData(doc["includeXml"], archive, zipName))
    loader = MqoLoader(doc, mqx, archive)
    loader.build()
    mdl = rapi.rpgConstructModel()
    mdl.setModelMaterials(NoeModelMaterials(loader.texList, loader.matList))
    if loader.bones:
        mdl.setBones(loader.bones)
    mdlList.append(mdl)
    return 1


def _mqxData(included, archive, zipName):
    """The .mqx's bytes: IncludeXml's file, else <name>.mqx, next to the .mqo (or in the zip)."""
    names = []
    if included:
        names.append(included.replace("\\", "/"))
    if archive is not None:
        base = os.path.splitext(zipName)[0]
        names.append(base + ".mqx")
        byLower = dict((n.lower(), n) for n in archive.namelist())
        folder = os.path.dirname(zipName)
        for n in names:
            for cand in (n, os.path.join(folder, n).replace("\\", "/")):
                if cand.lower() in byLower:
                    return archive.read(byLower[cand.lower()])
        return None
    inName = rapi.getInputName() or ""
    names.append(os.path.splitext(os.path.basename(inName))[0] + ".mqx")
    folder = os.path.dirname(inName)
    for n in names:
        path = os.path.join(folder, n)
        if os.path.isfile(path):
            with open(path, "rb") as f:
                return f.read()
    return None


def decodeText(data):
    """The document as text: UTF-8 with a BOM or a CodePage utf8 line, else Shift-JIS."""
    if data[:3] == b"\xef\xbb\xbf":
        return data[3:].decode("utf-8", "replace")
    if re.search(b"CodePage\\s+utf8", data[:1024], re.I):
        return data.decode("utf-8", "replace")
    return data.decode("cp932", "replace")


_BVERTEX = re.compile(b"BVertex\\s+(\\d+)\\s*\\{\\s*Vector\\s+(\\d+)\\s*\\[(\\d+)\\]\\r?\\n")


def expandBinaryVertices(data):
    """BVertex chunks hold their vertices as binary floats inside the text: rewrite them as
    ordinary vertex chunks before the text is decoded."""
    out = []
    pos = 0
    while True:
        m = _BVERTEX.search(data, pos)
        if not m:
            break
        count, size = int(m.group(2)), int(m.group(3))
        start = m.end()
        raw = data[start:start + size]
        floats = struct.unpack("<%df" % (len(raw) // 4), raw[:len(raw) // 4 * 4])
        lines = ["vertex %d {" % count]
        for i in range(min(count, len(floats) // 3)):
            lines.append("%f %f %f" % floats[i * 3:i * 3 + 3])
        out.append(data[pos:m.start()])
        out.append(("\n".join(lines) + "\n").encode("ascii"))
        pos = start + size
        # the chunk's closing brace stays and closes the vertex chunk
    out.append(data[pos:])
    return b"".join(out)


_FIELD = re.compile(r'(\w+)\(("(?:[^"]*)"|[^)]*)\)')


def _fields(text):
    """name(value) pairs of a material or face line, in order: [(name, value string)]."""
    return _FIELD.findall(text)


def _floats(value):
    return [float(x) for x in value.split()] if value else []


def _quoted(value):
    return value[1:-1] if len(value) >= 2 and value[0] == '"' and value[-1] == '"' else value


def _skipChunk(lines, i):
    depth = 1
    while i < len(lines) and depth > 0:
        line = re.sub(r'"[^"]*"', "", lines[i])
        depth += line.count("{") - line.count("}")
        i += 1
    return i


def parseDocument(text):
    """{"materials": [material dict], "objects": [object dict], "includeXml": name or None}."""
    lines = text.splitlines()
    materials, objects, include, ex2 = [], [], None, {}
    i = 0
    while i < len(lines):
        s = lines[i].strip()
        i += 1
        if not s:
            continue
        if s == "Eof":
            break
        m = re.match(r'IncludeXml\s+"(.*)"', s)
        if m:
            include = m.group(1)
        elif re.match(r"Material\s+\d+\s*\{", s):
            i = _parseMaterials(lines, i, materials)
        elif re.match(r"MaterialEx2\s+\d+\s*\{", s):
            i = _parseMaterialEx2(lines, i, ex2)
        elif s.startswith("Object") and s.endswith("{"):
            m = re.match(r'Object\s+"(.*)"\s*\{', s)
            obj, i = _parseObject(lines, i, m.group(1) if m else "object")
            objects.append(obj)
        elif s.endswith("{"):
            i = _skipChunk(lines, i)
    return {"materials": materials, "objects": objects, "includeXml": include, "ex2": ex2}


def _token(text):
    """(first token, rest): a quoted string or a word."""
    text = text.strip()
    if text.startswith('"'):
        end = text.find('"', 1)
        if end > 0:
            return text[1:end], text[end + 1:].strip()
    parts = text.split(None, 1)
    return (parts[0] if parts else ""), (parts[1] if len(parts) > 1 else "")


def _typedValue(text):
    """A shaderparam line: (name, type, value): int / float / bool / color (4 floats) / string."""
    name, rest = _token(text)
    kind, rest = _token(rest)
    if kind == "int":
        return name, kind, int(float(rest.split()[0])) if rest.split() else 0
    if kind == "float":
        return name, kind, float(rest.split()[0]) if rest.split() else 0.0
    if kind == "bool":
        v = (rest.split() or ["0"])[0].strip('"')
        return name, kind, v in ("1", "true")
    if kind == "color":
        return name, kind, tuple((_floats(rest) + [0.0] * 4)[:4])
    return name, kind, _token(rest)[0]


def _parseMaterialEx2(lines, i, ex2):
    """MaterialEx2 (Metasequoia 4, as binzume/modelconv reads it): per material index
    {"type", "name", "params": [(name, type, value)], "mapping": [(name, path)],
    "mappingParams": [(map name, [(name, type, value)])], "raw": the block's lines}."""
    while i < len(lines):
        s = lines[i].strip()
        i += 1
        if s.startswith("}"):
            break
        m = re.match(r"material\s+(\d+)\s*\{", s)
        if not m:
            if s.endswith("{"):
                i = _skipChunk(lines, i)
            continue
        start = i - 1
        ex = {"type": "", "name": "", "params": [], "mapping": [], "mappingParams": []}
        while i < len(lines):
            t = lines[i].strip()
            i += 1
            if t.startswith("}"):
                break
            key, rest = _token(t)
            if key in ("shadertype", "shadername"):
                ex["type" if key == "shadertype" else "name"] = _token(rest)[0]
            elif key in ("shaderparam", "shadermapping", "shadermappingparam") and t.endswith("{"):
                mapName = _token(rest)[0] if key == "shadermappingparam" else None
                entries = []
                while i < len(lines):
                    e = lines[i].strip()
                    i += 1
                    if e.startswith("}"):
                        break
                    if not e:
                        continue
                    if key == "shadermapping":
                        a, b = _token(e)
                        entries.append((a, _token(b)[0]))
                    else:
                        entries.append(_typedValue(e))
                if key == "shaderparam":
                    ex["params"] += entries
                elif key == "shadermapping":
                    ex["mapping"] += entries
                else:
                    ex["mappingParams"].append((mapName, entries))
            elif t.endswith("{"):
                i = _skipChunk(lines, i)
        ex["raw"] = [l.strip() for l in lines[start:i]]
        ex2[int(m.group(1))] = ex
    return i


def _parseMaterials(lines, i, materials):
    while i < len(lines):
        s = lines[i].strip()
        i += 1
        if s.startswith("}"):
            break
        m = re.match(r'"([^"]*)"\s*(.*)', s)
        if not m:
            continue
        materials.append({"name": m.group(1), "fields": _fields(m.group(2))})
    return i


def _parseObject(lines, i, name):
    obj = {"name": name, "params": {}, "vertices": [], "faces": [], "uids": None}
    while i < len(lines):
        s = lines[i].strip()
        i += 1
        if not s:
            continue
        if s.startswith("}"):
            break
        if s.endswith("{"):
            key = s.split()[0]
            if key == "vertex":
                while i < len(lines):
                    v = lines[i].strip()
                    i += 1
                    if v.startswith("}"):
                        break
                    xyz = v.split()
                    if len(xyz) >= 3:
                        obj["vertices"].append((float(xyz[0]), float(xyz[1]), float(xyz[2])))
            elif key == "face":
                while i < len(lines):
                    f = lines[i].strip()
                    i += 1
                    if f.startswith("}"):
                        break
                    m = re.match(r"(\d+)\s+(.*)", f)
                    if m:
                        obj["faces"].append(dict(_fields(m.group(2))))
            elif key == "vertexattr":
                # sub-chunks; uid holds the vertices' unique IDs (the .mqx refers to them)
                while i < len(lines):
                    a = lines[i].strip()
                    i += 1
                    if a.startswith("}"):
                        break
                    if a.endswith("{"):
                        if a.split()[0] == "uid":
                            uids = []
                            while i < len(lines):
                                u = lines[i].strip()
                                i += 1
                                if u.startswith("}"):
                                    break
                                if u:
                                    uids.append(int(u.split()[0]))
                            obj["uids"] = uids
                        else:
                            i = _skipChunk(lines, i)
            else:
                i = _skipChunk(lines, i)
            continue
        parts = s.split(None, 1)
        obj["params"][parts[0]] = parts[1] if len(parts) > 1 else ""
    return obj, i


def _localName(tag):
    return tag.split("}")[-1]


def readMqx(data):
    """{"bones": [{id, name, parent, pos, weights: {(object id, vertex id): percent}}],
    "morphs": [(base object name, [target object names])]} of a .mqx (empty without one)."""
    out = {"bones": [], "morphs": [], "env": [], "sidecar": None}
    if not data:
        return out
    try:
        root = ET.fromstring(data)
    except Exception as e:
        print("mqo: the .mqx could not be read (%s)" % e)
        return out
    for plugin in root:
        tag = _localName(plugin.tag)
        if tag == BONE_PLUGIN:
            for child in plugin:
                kind = _localName(child.tag)
                if kind == "BoneSet2":
                    for b in child:
                        if _localName(b.tag) != "Bone":
                            continue
                        pos = [float(x) for x in (b.get("pos") or "0,0,0").split(",")] + [0.0, 0.0, 0.0]
                        weights = {}
                        for w in b:
                            if _localName(w.tag) != "W":
                                continue
                            oid = int(w.get("obj", "0"))
                            for v in w:
                                if _localName(v.tag) == "V":
                                    weights[(oid, int(v.get("v", "0")))] = float(v.get("w", "0"))
                        out["bones"].append({"id": int(b.get("id", "0")), "name": b.get("name", ""),
                                             "parent": int(b.get("parent", "0") or 0),
                                             "pos": pos[:3], "weights": weights})
                elif kind == "BoneSet" and not any(_localName(c.tag) == "BoneSet2" and len(c) for c in plugin):
                    # Metasequoia 3's Keynote/Bone plug-in: root position rt, parent <P>, weights
                    # <W oi vi w>
                    for b in child:
                        if _localName(b.tag) != "Bone":
                            continue
                        parent = 0
                        weights = {}
                        for c in b:
                            t = _localName(c.tag)
                            if t == "P":
                                parent = int(c.get("id", "0"))
                            elif t == "W":
                                weights[(int(c.get("oi", "0")), int(c.get("vi", "0")))] = float(c.get("w", "0"))
                        pos = [float(b.get(k, "0")) for k in ("rtX", "rtY", "rtZ")]
                        out["bones"].append({"id": int(b.get("id", "0")), "name": b.get("name", ""),
                                             "parent": parent, "pos": pos, "weights": weights})
        elif tag == SIDECAR_PLUGIN:
            try:
                out["sidecar"] = json.loads(plugin.text or "")
            except ValueError as e:
                print("mqo: the .mqx's material sidecar could not be read (%s)" % e)
        elif tag == ENV_PLUGIN:
            for mat in plugin:
                if _localName(mat.tag) != "Material":
                    continue
                for env in mat:
                    if _localName(env.tag) != "Env":
                        continue
                    color = env.get("color")
                    out["env"].append({"index": int(mat.get("index", "-1")), "name": mat.get("name", ""),
                                       "tex": env.get("tex", ""),
                                       "color": [float(x) for x in color.split(",")] if color else None,
                                       "flags": int(env.get("flags", "0")), "flags2": int(env.get("flags2", "0"))})
        elif tag == MORPH_PLUGIN:
            for ms in plugin:
                if _localName(ms.tag) != "MorphSet":
                    continue
                for tl in ms:
                    if _localName(tl.tag) != "TargetList":
                        continue
                    targets = [t.get("name", "") for t in tl if _localName(t.tag) == "Target"]
                    out["morphs"].append((tl.get("base", ""), targets))
    return out


def _vsub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _normalize(v):
    n = math.sqrt(_dot(v, v))
    return (v[0] / n, v[1] / n, v[2] / n) if n > 0.0 else (0.0, 0.0, 1.0)


def _faceNormals(value, count):
    """A face's N(): count flags, then x y z for each corner whose flag has bit 2 (as
    binzume/modelconv reads it); [normal or None per corner], or None without one."""
    if not value:
        return None
    nums = value.split()
    if len(nums) < count:
        return None
    flags = [int(float(x)) for x in nums[:count]]
    rest = [float(x) for x in nums[count:]]
    out, k = [], 0
    for f in flags:
        if f & 2 and k + 3 <= len(rest):
            out.append((rest[k], rest[k + 1], rest[k + 2]))
            k += 3
        else:
            out.append(None)
    return out if any(n is not None for n in out) else None


def _colorFromCol(value):
    """COL's unsigned 32-bit RGBA (red in the low byte) as 0..1 floats."""
    c = int(value) & 0xFFFFFFFF
    return ((c & 255) / 255.0, ((c >> 8) & 255) / 255.0, ((c >> 16) & 255) / 255.0, ((c >> 24) & 255) / 255.0)


def _rotate(p, axis, angle):
    c, s = math.cos(angle), math.sin(angle)
    x, y, z = p
    if axis == 0:
        return (x, y * c - z * s, y * s + z * c)
    if axis == 1:
        return (x * c + z * s, y, -x * s + z * c)
    return (x * c - y * s, x * s + y * c, z)


# ------------------------------------------------------------------- projection and subdivision

def projectUV(p, proj):
    """The UV a projected material gives the model space point p."""
    kind, pos, scale, angle = proj
    d = _vsub(p, pos)
    # into the projection's axes: the inverse of heading (Y), pitch (X), bank (Z)
    d = _rotate(d, 1, -math.radians(angle[0]))
    d = _rotate(d, 0, -math.radians(angle[1]))
    d = _rotate(d, 2, -math.radians(angle[2]))
    sx, sy, sz = [s if s != 0.0 else 1.0 for s in scale]
    if kind == 1:
        return (0.5 + d[0] / (2.0 * sx), 0.5 - d[1] / (2.0 * sy))
    u = 0.5 + math.atan2(d[0], d[2]) / (2.0 * math.pi)
    if kind == 2:
        return (u, 0.5 - d[1] / (2.0 * sy))
    r = math.sqrt(_dot(d, d)) or 1.0
    return (u, math.acos(max(-1.0, min(1.0, d[1] / r))) / math.pi)


def _avg(vectors):
    n = float(len(vectors))
    return [sum(c) / n for c in zip(*vectors)]


def _lerpCorner(values):
    return tuple(sum(c) / float(len(values)) for c in zip(*values))


def catmullClark(polys, data):
    """One Catmull-Clark step. polys: [(vertex indices, uvs per corner or None, colours per
    corner or None, material)]; data: one float list per vertex (position first, then whatever
    else is interpolated like it: morph positions, weights). Corner values are interpolated
    linearly per face. Returns (polys, data)."""
    edgeFaces = {}
    vertFaces = [[] for _ in data]
    vertEdges = [set() for _ in data]
    for f, (v, _, _, _) in enumerate(polys):
        n = len(v)
        for k in range(n):
            a, b = v[k], v[(k + 1) % n]
            e = (a, b) if a < b else (b, a)
            edgeFaces.setdefault(e, []).append(f)
            vertFaces[a].append(f)
            vertEdges[a].add(e)
            vertEdges[b].add(e)
    facePt = [_avg([data[i] for i in v]) for v, _, _, _ in polys]
    out = list(data)
    edgeIndex = {}
    for e, faces in edgeFaces.items():
        mid = _avg([data[e[0]], data[e[1]]])
        if len(faces) == 2:
            pt = _avg([data[e[0]], data[e[1]], facePt[faces[0]], facePt[faces[1]]])
        else:
            pt = mid
        edgeIndex[e] = len(out)
        out.append(pt)
    faceIndex = []
    for pt in facePt:
        faceIndex.append(len(out))
        out.append(pt)
    # moved original vertices
    for i in range(len(data)):
        edges = vertEdges[i]
        if not edges:
            continue
        boundary = [e for e in edges if len(edgeFaces[e]) != 2]
        p = data[i]
        if boundary:
            if len(boundary) == 2:
                others = [data[e[0] if e[1] == i else e[1]] for e in boundary]
                out[i] = [(6.0 * p[c] + others[0][c] + others[1][c]) / 8.0 for c in range(len(p))]
            continue  # corners and non-manifold vertices stay
        n = float(len(edges))
        q = _avg([facePt[f] for f in vertFaces[i]])
        r = _avg([_avg([data[e[0]], data[e[1]]]) for e in edges])
        out[i] = [(q[c] + 2.0 * r[c] + (n - 3.0) * p[c]) / n for c in range(len(p))]
    newPolys = []
    for f, (v, uvs, cols, mat) in enumerate(polys):
        n = len(v)
        fuv = _lerpCorner(uvs) if uvs else None
        fcol = _lerpCorner(cols) if cols else None
        for k in range(n):
            prev, nxt = (k - 1) % n, (k + 1) % n
            a, b, c = v[prev], v[k], v[nxt]
            ep = edgeIndex[(a, b) if a < b else (b, a)]
            en = edgeIndex[(b, c) if b < c else (c, b)]
            quad = [b, en, faceIndex[f], ep]
            quv = qcol = None
            if uvs:
                quv = [uvs[k], _lerpCorner([uvs[k], uvs[nxt]]), fuv, _lerpCorner([uvs[prev], uvs[k]])]
            if cols:
                qcol = [cols[k], _lerpCorner([cols[k], cols[nxt]]), fcol, _lerpCorner([cols[prev], cols[k]])]
            newPolys.append((quad, quv, qcol, mat))
    return newPolys, out


def subdivisionLevels(params, faces):
    """The Catmull-Clark levels for an object's patch / segment (0: none), capped."""
    patch = int((params.get("patch", "0").split() or ["0"])[0])
    if patch <= 0:
        return 0
    segment = max(int((params.get("segment", "1").split() or ["1"])[0]), 1)
    if patch in (3, 4):
        levels = segment
    else:
        # spline types: segment divides each edge; Catmull-Clark levels double the divisions
        levels = max(1, int(math.ceil(math.log(segment, 2)))) if segment > 1 else 1
    want = levels
    levels = min(levels, MAX_SUBDIV_LEVELS)
    count = faces
    allowed = 0
    for _ in range(levels):
        count *= 4
        if count > MAX_SUBDIV_FACES:
            break
        allowed += 1
    if allowed < want:
        print("mqo: subdivision capped at %d level(s) (patch %d, segment %d)" % (allowed, patch, segment))
    return allowed


class MqoLoader(object):
    def __init__(self, doc, mqx, archive):
        self.archive = archive
        self.doc = doc
        self.matList = []
        self.texList = []
        self.texByName = {}
        self.vcol = []
        self.proj = []
        for k, mat in enumerate(doc["materials"]):
            self.matList.append(self.makeMaterial(mat, doc.get("ex2", {}).get(k)))
        self.applyEnvironment(mqx.get("env", []))
        self.applySidecar(mqx.get("sidecar"))
        self.defaultMat = None
        # bones: Noesis indices by .mqx bone id
        self.bones = []
        boneIndex = {}
        for b in mqx["bones"]:
            boneIndex[b["id"]] = len(boneIndex)
        for b in mqx["bones"]:
            mat = NoeMat43()
            mat[3] = NoeVec3((b["pos"][0], b["pos"][1], b["pos"][2]))
            parent = boneIndex.get(b["parent"], -1)
            self.bones.append(NoeBone(boneIndex[b["id"]], b["name"] or ("bone%d" % b["id"]), mat, None, parent))
        self.mqxBones = [(boneIndex[b["id"]], b["weights"]) for b in mqx["bones"]]
        # morphs: base object name -> target names; targets aren't drawn
        self.morphs = {}
        self.targets = set()
        for base, targets in mqx["morphs"]:
            self.morphs.setdefault(base, []).extend(targets)
            self.targets.update(targets)

    # materials and textures

    def loadTexture(self, name):
        """The model's texture called `name` (a path relative to the .mqo), loaded once."""
        key = name.lower()
        if key in self.texByName:
            return self.texByName[key]
        tex = None
        path = name.replace("\\", "/")
        if self.archive is not None:
            byLower = dict((n.lower(), n) for n in self.archive.namelist())
            for cand in (path, os.path.basename(path)):
                entry = byLower.get(cand.lower())
                if entry is None:
                    entry = next((n for l, n in byLower.items() if l.endswith("/" + cand.lower())), None)
                if entry is not None:
                    tex = rapi.loadTexByHandler(self.archive.read(entry), os.path.splitext(entry)[1])
                    break
        if tex is None:
            tex = rapi.loadExternalTex(path)
        if tex is None and os.path.basename(path) != path:
            tex = rapi.loadExternalTex(os.path.basename(path))
        if tex is None:
            print("mqo: texture %s not found" % name)
        else:
            tex.name = path
            self.texList.append(tex)
        self.texByName[key] = tex
        return tex

    def makeMaterial(self, mat, ex=None):
        name = mat["name"]
        fields = dict(mat["fields"])
        m = NoeMaterial(name, "")
        col = (_floats(fields.get("col")) + [1.0, 1.0, 1.0, 1.0])[:4]
        dif = float(fields.get("dif", "0.8") or 0.8)
        emi = float(fields.get("emi", "0.0") or 0.0)
        emiCol = _floats(fields.get("emi_col"))
        if len(emiCol) >= 3:
            # Metasequoia 4's emission colour: Noesis has no emission, it brightens the diffuse
            emi *= max(emiCol[0], emiCol[1], emiCol[2])
        bright = min(dif + emi, 1.0)
        diffuse = (col[0] * bright, col[1] * bright, col[2] * bright, col[3])
        m.setDiffuseColor(NoeVec4(diffuse))
        amb = float(fields.get("amb", "0.6") or 0.6)
        ambCol = _floats(fields.get("amb_col"))
        if len(ambCol) >= 3:
            m.setAmbientColor(NoeVec4((ambCol[0] * amb, ambCol[1] * amb, ambCol[2] * amb, 1.0)))
        else:
            m.setAmbientColor(NoeVec4((col[0] * amb, col[1] * amb, col[2] * amb, 1.0)))
        spc = float(fields.get("spc", "0.0") or 0.0)
        power = float(fields.get("power", "5.0") or 5.0)
        spcCol = (_floats(fields.get("spc_col")) + [1.0, 1.0, 1.0])[:3]
        m.setSpecularColor(NoeVec4((spcCol[0] * spc, spcCol[1] * spc, spcCol[2] * spc, max(power, 1.0))))
        if fields.get("shader", "").strip() == "1":
            m.disableLighting = True  # constant shading
        if fields.get("dbls", "0").strip() == "1":
            m.flags |= noesis.NMATFLAG_TWOSIDED
        gltf = ex is not None and ex["name"].lower() == "gltf"
        # bump: a height map, except under Metasequoia 4's glTF shader, which (as modelconv's glTF
        # conversion) takes it as the normal map
        bumpSetter = m.setNormalTexture if gltf else m.setBumpTexture
        for key, setter in (("tex", m.setTexture), ("aplane", m.setOpacityTexture), ("bump", bumpSetter)):
            tex = _quoted(fields.get(key, "")).strip()
            if tex:
                loaded = self.loadTexture(tex)
                setter(loaded.name if loaded is not None else tex.replace("\\", "/"))
        if gltf:
            self.applyGltfShader(m, ex)
        m.mqoEx2 = ex
        # everything as read, for writing .mqo back (the parameters without a Noesis equivalent)
        m.mqoParams = list(mat["fields"])
        m.mqoDiffuse = diffuse
        self.vcol.append(fields.get("vcol", "0").strip() == "1")
        kind = int((fields.get("proj_type", "0").split() or ["0"])[0])
        if kind in (1, 2, 3):
            self.proj.append((kind, tuple((_floats(fields.get("proj_pos")) + [0.0] * 3)[:3]),
                              tuple((_floats(fields.get("proj_scale")) + [1.0] * 3)[:3]),
                              tuple((_floats(fields.get("proj_angle")) + [0.0] * 3)[:3])))
        else:
            self.proj.append(None)
        return m

    def applySidecar(self, sidecar):
        """The .mqx's material sidecar (openoesis only): every attribute the written NoeMaterials
        had, over what the MQO material gave (the materials keep their MQO names, which the
        meshes use); the textures it names are loaded like the MQO's own."""
        if _oo is None or sidecar is None:
            return
        names = [m.name for m in self.matList]
        if not _oo.applyMaterialSidecar(sidecar, self.matList, self.texList):
            return
        attrs = ("texName", "nrmTexName", "specTexName", "envTexName", "occlTexName", "bumpTexName", "opacTexName")
        seen = set()
        todo = list(self.matList)
        while todo:
            m = todo.pop()
            if id(m) in seen:
                continue
            seen.add(id(m))
            for a in attrs:
                name = getattr(m, a, None)
                if isinstance(name, str) and name:
                    tex = self.loadTexture(name)
                    if tex is not None:
                        setattr(m, a, tex.name)
            nxt = getattr(m, "nextPass", None)
            if isinstance(nxt, NoeMaterial):
                todo.append(nxt)
        for m, name in zip(self.matList, names):
            m.name = name

    def applyEnvironment(self, envs):
        """The .mqx's environment maps (ENV_PLUGIN) on their materials: by name, else by index."""
        byName = dict((m.name, m) for m in self.matList)
        for e in envs:
            m = byName.get(e["name"])
            if m is None and 0 <= e["index"] < len(self.matList):
                m = self.matList[e["index"]]
            if m is None or not e["tex"]:
                continue
            loaded = self.loadTexture(e["tex"])
            m.setEnvTexture(loaded.name if loaded is not None else e["tex"].replace("\\", "/"))
            if e["color"] is not None and len(e["color"]) >= 4:
                m.setEnvColor(NoeVec4(e["color"][:4]))
            m.flags |= e["flags"] & noesis.NMATFLAG_ENV_FLIP
            m.flags2 |= e["flags2"] & noesis.NMATFLAG2_ENV_FLIP_Y

    def applyGltfShader(self, m, ex):
        """MaterialEx2's glTF shader: alpha mode / cutoff as blending and alpha test, metallic /
        roughness as Noesis' PBR values (with a normal map, where Noesis' PBR shader applies),
        unlit, the Specular mapping as the specular texture."""
        params = dict((n, v) for n, _, v in ex["params"])
        mode = params.get("AlphaMode")
        cutoff = params.get("AlphaCutOff", params.get("AlphaCutoff", 0.5))
        if mode == 1:
            m.setDefaultBlend(0)
        elif mode == 2:
            m.setDefaultBlend(0)
            m.setAlphaTest(float(cutoff))
        if params.get("Extensions.Unlit"):
            m.disableLighting = True
        if "Metallic" in params or "Roughness" in params:
            m.setMetal(float(params.get("Metallic", 0.0)), 0.0)
            m.setRoughness(float(params.get("Roughness", 1.0)), 0.0)
            if getattr(m, "nrmTexName", ""):
                m.flags |= noesis.NMATFLAG_PBR_METAL
        mapping = dict(ex["mapping"])
        spec = mapping.get("Specular") or mapping.get("SpecularColor")
        if spec:
            loaded = self.loadTexture(spec)
            m.setSpecularTexture(loaded.name if loaded is not None else spec.replace("\\", "/"))

    def material(self, index):
        if 0 <= index < len(self.matList) and index < len(self.vcol):
            return self.matList[index].name, self.vcol[index]
        if self.defaultMat is None:
            self.defaultMat = NoeMaterial(DEFAULT_MATERIAL, "")
            self.matList.append(self.defaultMat)
        return DEFAULT_MATERIAL, False

    # geometry

    def build(self):
        objects = self.doc["objects"]
        byName = {}
        for i, obj in enumerate(objects):
            uid = obj["params"].get("uid", "").split()
            obj["id"] = int(uid[0]) if uid else i + 1
            byName.setdefault(obj["name"], obj)
        for obj in objects:
            if obj["name"] in self.targets:
                continue  # a morph target: a frame of its base object
            targets = [byName[t] for t in self.morphs.get(obj["name"], []) if t in byName]
            targets = [t for t in targets if len(t["vertices"]) == len(obj["vertices"])]
            self.buildObject(obj, targets)

    def vertexWeights(self, obj):
        """{vertex index: [(bone, weight)]} of an object, from the .mqx."""
        if not self.mqxBones:
            return {}
        uids = obj["uids"]
        index = dict((u, i) for i, u in enumerate(uids)) if uids else None
        out = {}
        oid = obj["id"]
        for bone, weights in self.mqxBones:
            for (o, v), w in weights.items():
                if o != oid or w <= 0.0:
                    continue
                vi = index.get(v) if index is not None else v - 1
                if vi is not None and 0 <= vi < len(obj["vertices"]):
                    out.setdefault(vi, []).append((bone, w))
        return out

    def buildObject(self, obj, targets):
        params = obj["params"]
        visible = params.get("visible", "15").strip()
        if visible == "0" and not noesis.optWasInvoked("-mqohidden"):
            return
        verts = list(obj["vertices"])
        # per-vertex values interpolated like positions: morph targets' positions, weights
        weights = self.vertexWeights(obj)
        used = sorted(set(b for ws in weights.values() for b, _ in ws))
        slot = dict((b, k) for k, b in enumerate(used))
        data = []
        for i, p in enumerate(verts):
            d = list(p)
            for t in targets:
                d.extend(t["vertices"][i])
            w = [0.0] * len(used)
            for b, x in weights.get(i, []):
                w[slot[b]] += x
            d.extend(w)
            data.append(d)
        polys = []  # (vertex indices, uvs per corner, colours per corner, material index)
        faceNormals = []  # per poly: N() normals per corner (None where not given), or None
        lines = []
        for f in obj["faces"]:
            v = [int(x) for x in f.get("V", "").split()]
            if any(i < 0 or i >= len(verts) for i in v):
                continue
            mat = int(f["M"]) if f.get("M", "").strip() else -1
            uv = _floats(f.get("UV"))
            uvs = [(uv[k * 2], uv[k * 2 + 1]) for k in range(len(v))] if len(uv) >= len(v) * 2 else None
            col = f.get("COL", "").split()
            cols = [_colorFromCol(c) for c in col] if len(col) >= len(v) else None
            if len(v) >= 3:
                polys.append((v, uvs, cols, mat))
                faceNormals.append(_faceNormals(f.get("N"), len(v)))
            elif len(v) == 2:
                lines.append((v, mat))
        # lathe: 2-point lines revolved around an axis into quads
        lathe = params.get("lathe", "0").split()
        if lathe and lathe[0] != "0" and lines:
            axis = int(params.get("lathe_axis", "1").split()[0])
            seg = max(int(params.get("lathe_seg", "12").split()[0]), 3)
            for (a, b), mat in lines:
                ring = []
                for k in range(seg):
                    ang = 2.0 * math.pi * k / seg
                    for src in (a, b):
                        d = list(data[src])
                        for t in range(1 + len(targets)):
                            d[t * 3:t * 3 + 3] = _rotate(d[t * 3:t * 3 + 3], axis, ang)
                        data.append(d)
                    ring.append((len(data) - 2, len(data) - 1))
                for k in range(seg):
                    (a0, b0), (a1, b1) = ring[k], ring[(k + 1) % seg]
                    polys.append(([a0, b0, b1, a1], None, None, mat))
                    faceNormals.append(None)
        # mirror: a mirrored copy per combination of the mirror axes, winding reversed
        mirror = params.get("mirror", "0").split()
        if mirror and mirror[0] != "0" and not noesis.optWasInvoked("-mqonomirror"):
            axes = int(params.get("mirror_axis", "1").split()[0]) & 7
            base, baseN, count = list(polys), list(faceNormals), len(data)
            for mask in range(1, 8):
                if mask & ~axes:
                    continue
                offset = len(data)
                sign = (-1.0 if mask & 1 else 1.0, -1.0 if mask & 2 else 1.0, -1.0 if mask & 4 else 1.0)
                for d in data[:count]:
                    d = list(d)
                    for t in range(1 + len(targets)):
                        for c in range(3):
                            d[t * 3 + c] *= sign[c]
                    data.append(d)
                for (v, uvs, cols, mat), ns in zip(base, baseN):
                    polys.append(([i + offset for i in reversed(v)], list(reversed(uvs)) if uvs else None,
                                  list(reversed(cols)) if cols else None, mat))
                    faceNormals.append([None if n is None else (n[0] * sign[0], n[1] * sign[1], n[2] * sign[2])
                                        for n in reversed(ns)] if ns else None)
        if not polys:
            return
        # subdivision surfaces
        if not noesis.optWasInvoked("-mqonosubdiv"):
            for _ in range(subdivisionLevels(params, len(polys))):
                polys, data = catmullClark(polys, data)
                faceNormals = [None] * len(polys)  # the stored normals don't fit the new surface
        # projected materials: UVs from the (model space) positions
        if any(0 <= p[3] < len(self.proj) and self.proj[p[3]] for p in polys):
            projected = []
            for v, uvs, cols, mat in polys:
                proj = self.proj[mat] if 0 <= mat < len(self.proj) else None
                if proj:
                    uvs = [projectUV(data[i][0:3], proj) for i in v]
                projected.append((v, uvs, cols, mat))
            polys = projected
        # Metasequoia's axes are Noesis' (no change); its front faces wind the other way
        pos = [(d[0], d[1], d[2]) for d in data]
        frames = [[(d[t * 3], d[t * 3 + 1], d[t * 3 + 2]) for d in data] for t in range(1, 1 + len(targets))]
        wbase = 3 * (1 + len(targets))
        vweights = None
        if used:
            vweights = []
            for d in data:
                pairs = [(used[k], d[wbase + k]) for k in range(len(used)) if d[wbase + k] > 0.0]
                total = sum(x for _, x in pairs)
                vweights.append([(b, x / total) for b, x in pairs] if total > 0.0 else [])
        tris = []
        given = []  # per tri: the N() normals of its corners (None where not given)
        for (v, uvs, cols, mat), ns in zip(polys, faceNormals):
            for k in range(1, len(v) - 1):
                corners = (0, k + 1, k)  # reversed: Metasequoia's front faces are clockwise
                tris.append(([v[c] for c in corners], [uvs[c] for c in corners] if uvs else None,
                             [cols[c] for c in corners] if cols else None, mat))
                given.append([ns[c] for c in corners] if ns else None)
        normals = self.normals(pos, tris, params)
        # Metasequoia 4's stored normals (face N()) win over the computed ones
        for t, ns in enumerate(given):
            if ns:
                normals[t] = [_normalize(n) if n is not None else normals[t][c] for c, n in enumerate(ns)]
        rapi.rpgSetName(obj["name"])
        groups = {}
        for t, tri in enumerate(tris):
            groups.setdefault(tri[3], []).append(t)
        for matIndex in sorted(groups):
            matName, useVcol = self.material(matIndex)
            self.commit(pos, tris, normals, groups[matIndex], matName, useVcol, frames, vweights)

    def normals(self, pos, tris, params):
        """Per-corner normals: flat (shading 0), or smoothed across edges whose faces meet at
        up to the object's facet angle."""
        faceN = []
        for v, _, _, _ in tris:
            a, b, c = pos[v[0]], pos[v[1]], pos[v[2]]
            faceN.append(_cross(_vsub(b, a), _vsub(c, a)))
        unit = [_normalize(n) for n in faceN]
        smooth = params.get("shading", "1").strip() != "0"
        if not smooth:
            return [[u, u, u] for u in unit]
        facet = float((params.get("facet", "59.5").split() or ["59.5"])[0])
        limit = math.cos(math.radians(min(max(facet, 0.0), 180.0)))
        around = {}
        for t, tri in enumerate(tris):
            for i in tri[0]:
                around.setdefault(i, []).append(t)
        out = []
        for t, tri in enumerate(tris):
            corner = []
            for i in tri[0]:
                s = [0.0, 0.0, 0.0]
                for o in around[i]:
                    if o == t or _dot(unit[t], unit[o]) >= limit:
                        n = faceN[o]
                        s[0] += n[0]
                        s[1] += n[1]
                        s[2] += n[2]
                corner.append(_normalize(s))
            out.append(corner)
        return out

    def commit(self, pos, tris, normals, which, matName, useVcol, frames, vweights):
        index = {}
        order = []
        p, n, uv, col, idx = [], [], [], [], []
        withUV = any(tris[t][1] for t in which)
        withCol = useVcol and any(tris[t][2] for t in which)
        for t in which:
            v, uvs, cols, _ = tris[t]
            for c in range(3):
                nrm = normals[t][c]
                u = uvs[c] if uvs else (0.0, 0.0)
                cl = cols[c] if cols else (1.0, 1.0, 1.0, 1.0)
                key = (v[c], nrm, u if withUV else None, cl if withCol else None)
                k = index.get(key)
                if k is None:
                    k = index[key] = len(index)
                    order.append(v[c])
                    p.extend(pos[v[c]])
                    n.extend(nrm)
                    uv.extend(u)
                    col.extend(cl)
                idx.append(k)
        rapi.rpgSetMaterial(matName)
        rapi.rpgBindPositionBuffer(struct.pack("<%df" % len(p), *p), noesis.RPGEODATA_FLOAT, 12)
        rapi.rpgBindNormalBuffer(struct.pack("<%df" % len(n), *n), noesis.RPGEODATA_FLOAT, 12)
        if withUV:
            rapi.rpgBindUV1Buffer(struct.pack("<%df" % len(uv), *uv), noesis.RPGEODATA_FLOAT, 8)
        if withCol:
            rapi.rpgBindColorBuffer(struct.pack("<%df" % len(col), *col), noesis.RPGEODATA_FLOAT, 16, 4)
        if vweights is not None:
            count = max([len(vweights[i]) for i in order] + [1])
            bi, bw = [], []
            for i in order:
                ws = vweights[i] or [(0, 0.0)]
                ws = ws + [(0, 0.0)] * (count - len(ws))
                bi.extend(b for b, _ in ws)
                bw.extend(w for _, w in ws)
            rapi.rpgBindBoneIndexBuffer(struct.pack("<%di" % len(bi), *bi), noesis.RPGEODATA_INT, 4 * count, count)
            rapi.rpgBindBoneWeightBuffer(struct.pack("<%df" % len(bw), *bw), noesis.RPGEODATA_FLOAT, 4 * count, count)
        if frames:
            for frame in frames:
                fp = []
                for i in order:
                    fp.extend(frame[i])
                rapi.rpgFeedMorphTargetPositions(struct.pack("<%df" % len(fp), *fp), noesis.RPGEODATA_FLOAT, 12)
                rapi.rpgCommitMorphFrame(len(order))
            rapi.rpgCommitMorphFrameSet()
        rapi.rpgCommitTriangles(struct.pack("<%dI" % len(idx), *idx), noesis.RPGEODATA_UINT, len(idx),
                                noesis.RPGEO_TRIANGLE, 1)
        if frames:
            # the frame set stays current for every later commit until invalidated
            rapi.rpgSetMorphBase(-1)
        rapi.rpgClearBufferBinds()


# ---------------------------------------------------------------------------------- writing

def reportLosses(mdl):
    """What the .mqo/.mqx can't hold. In openoesis the sidecar keeps every material attribute:
    the export's loss report gets the rest; in real Noesis a log line names the material
    features MQO has no place for."""
    if _oo is not None:
        _oo.reportLosses(mdl, {"texture", "normal", "specular", "env", "bump", "opacity", "occlusion", "transparency",
                               "blend", "alphatest", "twosided", "unlit", "pbr", "rim", "passes", "vertexColours",
                               "morphs", "skeleton"})
        return
    mats = list(mdl.modelMats.matList) if mdl.modelMats else []
    lost = []
    for label, test in (("environment maps", lambda m: getattr(m, "envTexName", "")),
                        ("blend modes", lambda m: getattr(m, "blendSrc", 0) or getattr(m, "blendDst", 0)),
                        ("rim lighting", lambda m: getattr(m, "rimColor", None) is not None),
                        ("extra passes", lambda m: getattr(m, "nextPass", None) is not None)):
        n = sum(1 for m in mats if test(m))
        if n:
            lost.append("%s (%d materials)" % (label, n))
    if mdl.anims:
        lost.append("animations (%d)" % len(mdl.anims))
    if lost:
        noesis.logOutput("mqo: not representable: %s\n" % ", ".join(lost))


def noepyWriteModel(mdl, bs):
    reportLosses(mdl)
    outName = rapi.getOutputName() or "model.mqo"
    mqxName = os.path.splitext(os.path.basename(outName))[0] + ".mqx"
    text, encoding, mqx, cubes = documentText(mdl, None, mqxName)
    bs.writeBytes(text.encode(encoding, "replace"))
    outDir = os.path.dirname(os.path.abspath(outName))
    if mqx is not None:
        with open(os.path.join(outDir, mqxName), "wb") as f:
            f.write(mqx)
    if not noesis.optWasInvoked("-notex"):
        # environment cube maps as .dds: all six faces (the texture export writes a PNG of one)
        for file, tex in cubes:
            noesis.saveImageRGBA(os.path.join(outDir, file), tex)
        for name in _sourceOnlyTextures(mdl):
            src, dst = _sourceFile(name), os.path.join(outDir, name.replace("\\", "/"))
            if src and os.path.abspath(src) != os.path.abspath(dst):
                if not os.path.isdir(os.path.dirname(dst)):
                    os.makedirs(os.path.dirname(dst))
                shutil.copyfile(src, dst)
    return 1


def _sourceFile(name):
    """The texture file `name` next to the source model, if it is there."""
    inDir = os.path.dirname(rapi.getInputName() or "")
    path = os.path.join(inDir, name.replace("\\", "/")) if inDir else ""
    return path if path and os.path.isfile(path) else None


def _sourceOnlyTextures(mdl):
    """Texture names the materials use that aren't in the model's texture list."""
    held = [t.name for t in (mdl.modelMats.texList if mdl.modelMats else [])]
    names = []
    for m in (mdl.modelMats.matList if mdl.modelMats else []):
        for attr in ("texName", "opacTexName", "bumpTexName"):
            name = getattr(m, attr, None)
            if isinstance(name, str) and name and name not in names and not any(_sameTexture(h, name) for h in held):
                names.append(name)
    return names


def noepyWriteModelZip(mdl, bs):
    """A zip with <name>.mqo, its .mqx and the model's textures as PNG."""
    reportLosses(mdl)
    files = {}
    texList = mdl.modelMats.texList if mdl.modelMats else []
    for tex in texList:
        entry = _pngName(tex.name)
        if entry not in files:
            rgba = rapi.imageGetTexRGBA(tex)
            files[entry] = _encodePNG(tex.width, tex.height, rgba)
    # texture files next to the source that the model doesn't hold (a PMX's) go in as they are
    for name in _sourceOnlyTextures(mdl):
        src = _sourceFile(name)
        if src:
            with open(src, "rb") as f:
                files[name.replace("\\", "/")] = f.read()

    def texRef(name):
        for tex in texList:
            if _sameTexture(tex.name, name):
                return _pngName(tex.name)
        return name.replace("\\", "/")

    stem = os.path.splitext(os.path.basename(rapi.getOutputName() or "model.mqoz"))[0]
    text, encoding, mqx, cubes = documentText(mdl, texRef, stem + ".mqx")
    for file, tex in cubes:
        data = _ddsBytes(tex)
        if data is not None:
            files[file] = data
    out = io.BytesIO()
    archive = zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED)
    archive.writestr(stem + ".mqo", text.encode(encoding, "replace"))
    if mqx is not None:
        archive.writestr(stem + ".mqx", mqx)
    for entry in sorted(files):
        archive.writestr(entry, files[entry])
    archive.close()
    bs.writeBytes(out.getvalue())
    return 1


def _ddsBytes(tex):
    """A cube map as .dds file bytes, through the image writer (a temporary file)."""
    import tempfile
    handle, path = tempfile.mkstemp(suffix=".dds")
    os.close(handle)
    try:
        if not noesis.saveImageRGBA(path, tex):
            return None
        with open(path, "rb") as f:
            return f.read()
    finally:
        os.remove(path)


def _sameTexture(a, b):
    a, b = a.replace("\\", "/").lower(), b.replace("\\", "/").lower()
    return a == b or os.path.splitext(a)[0] == os.path.splitext(b)[0] or os.path.basename(a) == os.path.basename(b)


def _pngName(name):
    return os.path.splitext(os.path.basename(name.replace("\\", "/")))[0] + ".png"


def _encodePNG(width, height, rgba):
    rows = b"".join(b"\x00" + bytes(rgba[y * width * 4:(y + 1) * width * 4]) for y in range(height))

    def chunk(kind, payload):
        return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)) +
            chunk(b"IDAT", zlib.compress(rows, 9)) + chunk(b"IEND", b""))


def _q(name):
    return name.replace('"', "'")


def _vec(v, n, default):
    try:
        return [float(v[i]) for i in range(n)]
    except Exception:
        return list(default)


# parameters the writer sets itself; projections are written as their UVs
_WRITTEN = ("shader", "vcol", "dbls", "col", "dif", "amb", "emi", "spc", "power", "tex", "aplane", "bump",
            "proj_type", "proj_pos", "proj_scale", "proj_angle")


def _materialLine(m, vcol, ref):
    dif = _vec(getattr(m, "diffuseColor", None), 4, (1.0, 1.0, 1.0, 1.0))
    spc = _vec(getattr(m, "specularColor", None), 4, (0.0, 0.0, 0.0, 5.0))
    read = getattr(m, "mqoParams", None)
    same = read is not None and all(abs(a - b) < 1e-6 for a, b in zip(dif, getattr(m, "mqoDiffuse", (-1,) * 4)))
    fields = []
    if same:
        # as read: the colour parameters keep their meaning (dif / emi aren't baked into col)
        given = dict(read)
        shader = given.get("shader", "3")
        fields.append(("shader", shader))
        for key in ("col", "dif", "amb", "emi", "spc", "power"):
            if key in given:
                fields.append((key, given[key]))
    else:
        fields.append(("shader", "1" if getattr(m, "disableLighting", False) else "3"))
        fields += [("col", "%.3f %.3f %.3f %.3f" % tuple(dif)), ("dif", "1.000"), ("amb", "0.250"),
                   ("emi", "0.000"), ("spc", "%.3f" % max(spc[0], spc[1], spc[2])), ("power", "%.2f" % spc[3])]
    if vcol:
        fields.insert(1, ("vcol", "1"))
    if (getattr(m, "flags", 0) or 0) & noesis.NMATFLAG_TWOSIDED:
        fields.insert(1, ("dbls", "1"))
    # bump: the normal map when there is one (written with the glTF shader, which takes bump as
    # the normal map), else the height map
    bump = "nrmTexName" if _hasTex(m, "nrmTexName") else "bumpTexName"
    for key, attr in (("tex", "texName"), ("aplane", "opacTexName"), ("bump", bump)):
        name = getattr(m, attr, None)
        if isinstance(name, str) and name:
            fields.append((key, '"%s"' % _q(ref(name))))
    # the rest as read (reflect, refract, uid, ...); Metasequoia 4's colours only with the
    # parameters they go with
    for key, value in (read or []):
        if key in ("amb_col", "emi_col", "spc_col"):
            if same:
                fields.append((key, value))
        elif key not in _WRITTEN:
            fields.append((key, value))
    return '\t"%s" %s' % (_q(m.name), " ".join("%s(%s)" % kv for kv in fields))


def _hasTex(m, attr):
    name = getattr(m, attr, None)
    return isinstance(name, str) and bool(name)


def _materialEx2(m, index, ref, same):
    """MaterialEx2 lines for material `index`: the block as read (unchanged material), else a
    glTF shader one for a material with a normal map (bump is its normal map): AlphaMode
    (3 blend with a blend mode, 2 mask with an alpha test, 1 opaque without the default
    blend, else 3), AlphaCutOff (mask), Metallic / Roughness (Noesis PBR materials) and the
    specular texture as the Specular mapping. None when there is nothing to write."""
    read = getattr(m, "mqoEx2", None)
    if read is not None and same:
        lines = list(read["raw"])
        lines[0] = "material %d {" % index
        return ["\t" + ("\t" * _depth(lines, k)) + l for k, l in enumerate(lines)]
    if not (_hasTex(m, "nrmTexName") or _hasTex(m, "specTexName")):
        return None
    params = []
    alphaTest = float(getattr(m, "alphaTest", 0.0) or 0.0)
    if getattr(m, "blendSrc", None):
        mode = 3
    elif alphaTest > 0.0:
        mode = 2
    elif getattr(m, "defaultBlend", 1) == 0:
        mode = 1
    else:
        mode = 3
    params.append("AlphaMode int %d" % mode)
    if mode == 2:
        params.append("AlphaCutOff float %s" % _num(alphaTest))
    if (getattr(m, "flags", 0) or 0) & noesis.NMATFLAG_PBR_METAL:
        params.append("Metallic float %s" % _num(float(getattr(m, "metalScale", 0.0) or 0.0) + float(getattr(m, "metalBias", 0.0) or 0.0)))
        params.append("Roughness float %s" % _num(float(getattr(m, "roughnessScale", 1.0) or 0.0) + float(getattr(m, "roughnessBias", 0.0) or 0.0)))
    out = ["\tmaterial %d {" % index, '\t\tshadertype "hlsl"', '\t\tshadername "glTF"',
           "\t\tshaderparam %d {" % len(params)] + ["\t\t\t" + p for p in params] + ["\t\t}"]
    if _hasTex(m, "specTexName"):
        out += ["\t\tshadermapping 1 {", '\t\t\t"Specular" "%s"' % _q(ref(m.specTexName)), "\t\t}"]
    out.append("\t}")
    return out


def _depth(lines, k):
    """Brace depth of line k inside a block (for re-indenting a block as read)."""
    d = 0
    for l in lines[:k]:
        d += l.count("{") - l.count("}")
    if lines[k].startswith("}"):
        d -= 1
    return max(d, 0)


def _num(x):
    return ("%.6f" % x).rstrip("0").rstrip(".") if x == x else "0"


def _uniqueNames(names):
    seen, out = {}, []
    for n in names:
        base = n or "obj"
        name, k = base, 1
        while name in seen:
            k += 1
            name = "%s_%d" % (base, k)
        seen[name] = True
        out.append(name)
    return out


def environmentMaps(mdl, mats, ref):
    """([(material index, name, texture file, envColor or None, flags, flags2)], [(file, cube
    NoeTexture)]) of the materials with an environment map: cube maps are referenced as
    <name>.dds (written by the caller), other textures as `ref` gives them."""
    texList = list(mdl.modelMats.texList) if mdl.modelMats else []
    envs, cubes = [], {}
    for i, m in enumerate(mats):
        name = getattr(m, "envTexName", "")
        if not isinstance(name, str) or not name:
            continue
        tex = next((t for t in texList if t.name == name), None) or \
            next((t for t in texList if _sameTexture(t.name, name)), None)
        if tex is not None and (tex.flags or 0) & NTEXFLAG_CUBEMAP:
            file = os.path.splitext(os.path.basename(tex.name.replace("\\", "/")))[0] + ".dds"
            cubes.setdefault(file, tex)
        else:
            file = ref(name)
        color = getattr(m, "envColor", None)
        color = _vec(color, 4, (1.0, 1.0, 1.0, 1.0)) if color is not None else None
        envs.append((i, m.name, file, color, (m.flags or 0) & noesis.NMATFLAG_ENV_FLIP,
                     (getattr(m, "flags2", 0) or 0) & noesis.NMATFLAG2_ENV_FLIP_Y))
    return envs, sorted(cubes.items())


TEX_ATTRS = ("texName", "nrmTexName", "specTexName", "envTexName", "occlTexName", "bumpTexName", "opacTexName")


def materialSidecar(mdl, mats, ref, envs):
    """The material sidecar of the written materials (openoesis only, else None): texture names
    as the .mqo refers to the files (`ref`), environment cube maps as the .dds files written."""
    if _oo is None or not mats:
        return None
    texList = list(mdl.modelMats.texList) if mdl.modelMats else []
    sidecar = _oo.materialSidecar(mats, texList)
    envFile = dict((i, file) for i, _, file, _, _, _ in envs)
    for i, entry in enumerate(sidecar["materials"]):
        attrs = entry.get("attributes", {})
        for a in TEX_ATTRS:
            if isinstance(attrs.get(a), str) and attrs[a]:
                attrs[a] = ref(attrs[a])
        if i in envFile:
            attrs["envTexName"] = envFile[i]
    return sidecar


def documentText(mdl, texRef, mqxName):
    """(text, encoding, .mqx bytes or None, [(file, cube NoeTexture)] to write next to it) of the
    model as a Metasequoia document."""
    mats = list(mdl.modelMats.matList) if mdl.modelMats else []
    matIndex = dict((m.name, i) for i, m in enumerate(mats))
    meshes = [m for m in mdl.meshes if len(m.indices) >= 3 and len(m.positions)]
    vcolMats = set()
    for mesh in meshes:
        if mesh.matName not in matIndex:
            matIndex[mesh.matName] = len(mats)
            mats.append(NoeMaterial(mesh.matName or DEFAULT_MATERIAL, ""))
        if mesh.colors:
            vcolMats.add(matIndex[mesh.matName])
    ref = texRef or (lambda name: name)

    # objects: the meshes, then a hidden object per morph frame
    names = _uniqueNames([m.name for m in meshes] +
                         ["%s_morph%d" % (m.name or "obj", k) for m in meshes for k in range(len(m.morphList or []))])
    objects = []  # (name, mesh, vertices, remap, visible)
    morphLists = []
    nameAt = iter(names)
    for mesh in meshes:
        weld, vertex, remap = {}, [], []
        for p in mesh.positions:
            key = (p[0], p[1], p[2])  # Metasequoia's axes are Noesis'
            k = weld.get(key)
            if k is None:
                k = weld[key] = len(vertex)
                vertex.append(key)
            remap.append(k)
        objects.append([next(nameAt), mesh, vertex, remap, True])
    for o in list(objects):
        mesh, remap = o[1], o[3]
        targets = []
        for frame in (mesh.morphList or []):
            fv = [None] * len(o[2])
            for i, p in enumerate(frame.positions):
                if i < len(remap) and fv[remap[i]] is None:
                    fv[remap[i]] = (p[0], p[1], p[2])
            fv = [v if v is not None else o[2][k] for k, v in enumerate(fv)]
            name = next(nameAt)
            objects.append([name, mesh, fv, remap, False])
            targets.append(name)
        if targets:
            morphLists.append((o[0], targets))

    bones = list(mdl.bones or [])
    envs, cubes = environmentMaps(mdl, mats, ref)
    sidecar = materialSidecar(mdl, mats, ref, envs)
    out = ["Metasequoia Document", "Format Text Ver 1.0", ""]  # 1.1 below with Metasequoia 4 data
    if bones or morphLists or sidecar is not None:
        out += ['IncludeXml "%s"' % mqxName, ""]
    out += ["Scene {",
            "\tpos 0.0000 0.0000 1500.0000",
            "\tlookat 0.0000 0.0000 0.0000",
            "\thead -0.5236",
            "\tpich 0.5236",
            "\tortho 0",
            "\tzoom2 5.0000",
            "\tamb 0.250 0.250 0.250",
            "}"]
    out.append("Material %d {" % len(mats))
    ex2 = []
    for i, m in enumerate(mats):
        out.append(_materialLine(m, i in vcolMats, ref))
        dif = _vec(getattr(m, "diffuseColor", None), 4, (1.0, 1.0, 1.0, 1.0))
        same = getattr(m, "mqoParams", None) is not None and \
            all(abs(a - b) < 1e-6 for a, b in zip(dif, getattr(m, "mqoDiffuse", (-1,) * 4)))
        block = _materialEx2(m, i, ref, same)
        if block:
            ex2.append(block)
    out.append("}")
    if ex2:
        out.append("MaterialEx2 %d {" % len(ex2))
        for block in ex2:
            out += block
        out.append("}")

    for name, mesh, vertex, remap, visible in objects:
        uvs, colors, indices = mesh.uvs, mesh.colors, mesh.indices
        normals = mesh.normals if visible and len(mesh.normals or []) == len(mesh.positions) else None
        mi = matIndex[mesh.matName]
        out.append('Object "%s" {' % _q(name))
        out += ["\tdepth 0", "\tfolding 0", "\tscale 1.000000 1.000000 1.000000",
                "\trotation 0.000000 0.000000 0.000000", "\ttranslation 0.000000 0.000000 0.000000",
                "\tvisible %d" % (15 if visible else 0), "\tlocking 0", "\tshading 1", "\tfacet 59.5",
                "\tcolor 0.898 0.498 0.698", "\tcolor_type 0"]
        out.append("\tvertex %d {" % len(vertex))
        for v in vertex:
            out.append("\t\t%.6f %.6f %.6f" % v)
        out.append("\t}")
        faces = []
        for t in range(len(indices) // 3):
            # reversed: Metasequoia's front faces wind clockwise
            c = (indices[t * 3], indices[t * 3 + 2], indices[t * 3 + 1])
            line = "\t\t3 V(%d %d %d) M(%d)" % (remap[c[0]], remap[c[1]], remap[c[2]], mi)
            if uvs:
                line += " UV(%s)" % " ".join("%.6f %.6f" % (uvs[i][0], uvs[i][1]) for i in c)
            if colors:
                line += " COL(%s)" % " ".join(str(_colToInt(colors[i])) for i in c)
            if normals:
                # Metasequoia 4's stored normals: flag 2 per corner, then the vectors
                line += " N(2 2 2 %s)" % " ".join("%.6f %.6f %.6f" % (normals[i][0], normals[i][1], normals[i][2]) for i in c)
            faces.append(line)
        out.append("\tface %d {" % len(faces))
        out += faces
        out.append("\t}")
        out.append("}")
    out.append("Eof")
    text = "\r\n".join(out) + "\r\n"
    if ex2 or " N(" in text:
        # Metasequoia 4's additions (MaterialEx2, face normals): Ver 1.1
        text = text.replace("Format Text Ver 1.0\r\n", "Format Text Ver 1.1\r\n", 1)
    try:
        text.encode("cp932")
        encoding = "cp932"
    except UnicodeEncodeError:
        # names Shift-JIS can't hold: UTF-8 documents (Ver 1.2)
        text = re.sub("Format Text Ver 1\\.[01]\r\n", "Format Text Ver 1.2\r\nCodePage utf8\r\n", text, count=1)
        encoding = "utf-8"
    mqx = mqxText(objects, bones, morphLists, os.path.splitext(mqxName)[0] + ".mqo", sidecar) \
        if bones or morphLists or sidecar is not None else None
    return text, encoding, mqx, cubes


def mqxText(objects, bones, morphLists, mqoName, sidecar=None):
    """The .mqx: BoneSet2 (bind positions, weights in percent by object and vertex: their 1-based
    indices), the Morph plug-in's target lists and the material sidecar (SIDECAR_PLUGIN)."""
    def attr(s):
        return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;"))
    slot = dict((b.index, i) for i, b in enumerate(bones))
    perBone = [dict() for _ in bones]  # bone -> {object id: {vertex id: percent}}
    objIds = []
    for oi, (name, mesh, vertex, remap, visible) in enumerate(objects):
        if not visible or not mesh.weights:
            continue
        seen = set()
        for i, w in enumerate(mesh.weights):
            v = remap[i]
            if v in seen:
                continue
            seen.add(v)
            for b, x in zip(w.indices, w.weights):
                if x > 0.0 and b in slot:
                    perBone[slot[b]].setdefault(oi + 1, {})[v + 1] = x * 100.0
        objIds.append(oi + 1)
    lines = ['<?xml version="1.0" encoding="UTF-8" ?>', "<MetasequoiaDocument>",
             "    <IncludedBy>%s</IncludedBy>" % attr(mqoName)]
    if bones:
        lines.append('    <%s name="Bone">' % BONE_PLUGIN)
        lines.append('        <BoneSet2 limit="4">')
        for i, b in enumerate(bones):
            t = b.getMatrix()[3]
            parent = slot.get(b.parentIndex, -1) + 1 if b.parentIndex >= 0 else 0
            head = '            <Bone id="%d" name="%s" parent="%d" pos="%s,%s,%s"' % (
                i + 1, attr(b.name), parent, repr(t[0] + 0.0), repr(t[1] + 0.0), repr(t[2] + 0.0))
            if not perBone[i]:
                lines.append(head + " />")
                continue
            lines.append(head + ">")
            for oid in sorted(perBone[i]):
                lines.append('                <W obj="%d">' % oid)
                for vid, x in sorted(perBone[i][oid].items()):
                    lines.append('                    <V v="%d" w="%s" />' % (vid, repr(x)))
                lines.append("                </W>")
            lines.append("            </Bone>")
        lines.append("        </BoneSet2>")
        for oid in objIds:
            lines.append('        <Obj id="%d" />' % oid)
        lines.append("    </%s>" % BONE_PLUGIN)
    if morphLists:
        lines.append('    <%s name="Morph">' % MORPH_PLUGIN)
        lines.append("        <MorphSet>")
        for base, targets in morphLists:
            lines.append('            <TargetList base="%s">' % attr(base))
            for t in targets:
                lines.append('                <Target name="%s" param="0" />' % attr(t))
            lines.append("            </TargetList>")
        lines.append("        </MorphSet>")
        lines.append("    </%s>" % MORPH_PLUGIN)
    if sidecar is not None:
        data = json.dumps(sidecar, ensure_ascii=False, sort_keys=False)
        lines.append('    <%s name="openoesis material sidecar"><![CDATA[%s]]></%s>' % (
            SIDECAR_PLUGIN, data.replace("]]>", "]]]]><![CDATA[>"), SIDECAR_PLUGIN))
    lines.append("</MetasequoiaDocument>")
    return ("\r\n".join(lines) + "\r\n").encode("utf-8")


def _colToInt(c):
    def b(x):
        return max(0, min(255, int(round(float(x) * 255.0))))
    return b(c[0]) | (b(c[1]) << 8) | (b(c[2]) << 16) | (b(c[3]) << 24)
