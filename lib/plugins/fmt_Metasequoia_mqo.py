"""Metasequoia models (.mqo text, .mqoz zip): reading and writing.

Originally written by finale00 (noesis-plugins-official, finale00/fmt_Metasequoia_mqo.py: the
"Metasequoia" .mqo loader with tex() materials); rewritten for full reading and writing.

Reading (Format Text Ver 1.0 .. 1.2):
- text in Shift-JIS, or UTF-8 with a BOM or "CodePage utf8"; unreadable bytes are replaced;
  BVertex (binary vertex) chunks are read too; unknown chunks are skipped by brace matching.
- Material: shader (1 = constant: unlit), vcol (vertex colours), dbls (double-sided), col, dif,
  amb, emi, spc, power, Metasequoia 4's amb_col / emi_col / spc_col, tex, aplane (alpha map:
  the opacity texture), bump (height map: the bump texture). Noesis has no emission: the diffuse
  colour is col * min(dif + emi, 1). reflect / refract and projection mapping are not mapped.
- Object: visible (hidden objects are skipped unless -mqohidden), shading / facet (flat, or
  normals smoothed across edges up to the facet angle), mirror / mirror_axis (applied: a mirrored
  copy for every combination of the mirror axes; -mqonomirror leaves it out), lathe / lathe_axis
  / lathe_seg (2-point lines revolved into quads), vertex, BVertex, face (any number of
  vertices, fan-triangulated; 1- and 2-point faces are skipped unless lathed), V, M (none or -1:
  a default material), UV, COL (vertex colours, used by vcol materials).
  patch (subdivision surfaces) is not applied: the control mesh is loaded.
- Metasequoia is left-handed with models facing +Z: X is negated (the model keeps facing +Z and
  its left stays on the right of the screen), which also turns its front faces into Noesis'.
  Units are kept. UVs are top-down, as in Noesis.
- Textures (tex, aplane, bump) are loaded into the model's texture list (from the .mqoz, else
  next to the file), so they show and are written by exports.

Writing: "Metasequoia Document", Format Text Ver 1.0 in Shift-JIS (Ver 1.1 with "CodePage utf8"
when a name can't be encoded in Shift-JIS), a Scene chunk, one material per Noesis material
(col from the diffuse colour, spc / power from the specular colour, dbls from NMATFLAG_TWOSIDED,
vcol when its meshes have vertex colours, tex / aplane / bump from texName / opacTexName /
bumpTexName as given: Noesis' texture export writes the model's textures next to the output and
openoesis points the names at them; texture files next to the source that the model doesn't
hold, as a PMX's, are copied, except with -notex), one object per mesh (welded positions, triangles with UVs and COL,
X converted back), Eof. .mqoz writes the .mqo and its textures as PNG into a zip.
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

DEFAULT_MATERIAL = "mqo_default"


def registerNoesisTypes():
    handle = noesis.register("Metasequoia", ".mqo")
    noesis.setHandlerTypeCheck(handle, noepyCheckType)
    noesis.setHandlerLoadModel(handle, noepyLoadModel)
    noesis.setHandlerWriteModel(handle, noepyWriteModel)
    noesis.addOption(handle, "-mqohidden", "load hidden objects too.", 0)
    noesis.addOption(handle, "-mqonomirror", "don't apply objects' mirroring.", 0)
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
    return _load(bytes(data), None, mdlList)


def noepyLoadModelZip(data, mdlList):
    archive = zipfile.ZipFile(io.BytesIO(bytes(data)))
    name = _zipModelName(archive)
    if not name:
        noesis.doException("mqoz: no .mqo in the archive.")
    return _load(archive.read(name), archive, mdlList)


def _zipModelName(archive):
    for name in archive.namelist():
        if name.lower().endswith(".mqo"):
            return name
    return None


def _load(data, archive, mdlList):
    ctx = rapi.rpgCreateContext()
    materials, objects = parseDocument(decodeText(expandBinaryVertices(data)))
    loader = MqoLoader(materials, archive)
    for obj in objects:
        loader.buildObject(obj)
    mdl = rapi.rpgConstructModel()
    mdl.setModelMaterials(NoeModelMaterials(loader.texList, loader.matList))
    mdlList.append(mdl)
    return 1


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
    """name(value) pairs of a material or face line: {name: value string}."""
    out = {}
    for key, value in _FIELD.findall(text):
        out[key] = value
    return out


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
    """([material dict], [object dict]) of a document."""
    lines = text.splitlines()
    materials, objects = [], []
    i = 0
    while i < len(lines):
        s = lines[i].strip()
        i += 1
        if not s:
            continue
        if s == "Eof":
            break
        if re.match(r"Material\s+\d+\s*\{", s):
            i = _parseMaterials(lines, i, materials)
        elif s.startswith("Object") and s.endswith("{"):
            m = re.match(r'Object\s+"(.*)"\s*\{', s)
            obj, i = _parseObject(lines, i, m.group(1) if m else "object")
            objects.append(obj)
        elif s.endswith("{"):
            i = _skipChunk(lines, i)
    return materials, objects


def _parseMaterials(lines, i, materials):
    while i < len(lines):
        s = lines[i].strip()
        i += 1
        if s.startswith("}"):
            break
        m = re.match(r'"([^"]*)"\s*(.*)', s)
        if not m:
            continue
        mat = _fields(m.group(2))
        mat["name"] = m.group(1)
        materials.append(mat)
    return i


def _parseObject(lines, i, name):
    obj = {"name": name, "params": {}, "vertices": [], "faces": []}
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
                        fields = _fields(m.group(2))
                        obj["faces"].append(fields)
            else:
                i = _skipChunk(lines, i)
            continue
        parts = s.split(None, 1)
        obj["params"][parts[0]] = parts[1] if len(parts) > 1 else ""
    return obj, i


def _vsub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _normalize(v):
    n = math.sqrt(_dot(v, v))
    return (v[0] / n, v[1] / n, v[2] / n) if n > 0.0 else (0.0, 0.0, 1.0)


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


class MqoLoader(object):
    def __init__(self, materials, archive):
        self.archive = archive
        self.mqoMats = materials
        self.matList = []
        self.texList = []
        self.texByName = {}
        self.vcol = []
        for mat in materials:
            self.matList.append(self.makeMaterial(mat))
            self.vcol.append(mat.get("vcol", "0").strip() == "1")
        self.defaultMat = None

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

    def makeMaterial(self, mat):
        name = mat["name"]
        m = NoeMaterial(name, "")
        col = (_floats(mat.get("col")) + [1.0, 1.0, 1.0, 1.0])[:4]
        dif = float(mat.get("dif", "0.8") or 0.8)
        emi = float(mat.get("emi", "0.0") or 0.0)
        bright = min(dif + emi, 1.0)
        m.setDiffuseColor(NoeVec4((col[0] * bright, col[1] * bright, col[2] * bright, col[3])))
        amb = float(mat.get("amb", "0.6") or 0.6)
        ambCol = _floats(mat.get("amb_col"))
        if len(ambCol) >= 3:
            m.setAmbientColor(NoeVec4((ambCol[0] * amb, ambCol[1] * amb, ambCol[2] * amb, 1.0)))
        else:
            m.setAmbientColor(NoeVec4((col[0] * amb, col[1] * amb, col[2] * amb, 1.0)))
        spc = float(mat.get("spc", "0.0") or 0.0)
        power = float(mat.get("power", "5.0") or 5.0)
        spcCol = (_floats(mat.get("spc_col")) + [1.0, 1.0, 1.0])[:3]
        m.setSpecularColor(NoeVec4((spcCol[0] * spc, spcCol[1] * spc, spcCol[2] * spc, max(power, 1.0))))
        if mat.get("shader", "").strip() == "1":
            m.disableLighting = True  # constant shading
        if mat.get("dbls", "0").strip() == "1":
            m.flags |= noesis.NMATFLAG_TWOSIDED
        for key, setter in (("tex", m.setTexture), ("aplane", m.setOpacityTexture), ("bump", m.setBumpTexture)):
            tex = _quoted(mat.get(key, "")).strip()
            if tex:
                loaded = self.loadTexture(tex)
                setter(loaded.name if loaded is not None else tex.replace("\\", "/"))
        return m

    def material(self, index):
        if 0 <= index < len(self.matList):
            return self.matList[index].name, self.vcol[index]
        if self.defaultMat is None:
            self.defaultMat = NoeMaterial(DEFAULT_MATERIAL, "")
            self.matList.append(self.defaultMat)
        return DEFAULT_MATERIAL, False

    # geometry

    def buildObject(self, obj):
        params = obj["params"]
        visible = params.get("visible", "15").strip()
        if visible == "0" and not noesis.optWasInvoked("-mqohidden"):
            return
        verts = list(obj["vertices"])
        polys = []  # (vertex indices, uvs per corner, colours per corner, material index)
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
                    verts.append(_rotate(verts[a], axis, ang))
                    verts.append(_rotate(verts[b], axis, ang))
                    ring.append((len(verts) - 2, len(verts) - 1))
                for k in range(seg):
                    (a0, b0), (a1, b1) = ring[k], ring[(k + 1) % seg]
                    polys.append(([a0, b0, b1, a1], None, None, mat))
        # mirror: a mirrored copy per combination of the mirror axes, winding reversed
        mirror = params.get("mirror", "0").split()
        if mirror and mirror[0] != "0" and not noesis.optWasInvoked("-mqonomirror"):
            axes = int(params.get("mirror_axis", "1").split()[0]) & 7
            base, count = list(polys), len(verts)
            for mask in range(1, 8):
                if mask & ~axes:
                    continue
                offset = len(verts)
                sx = -1.0 if mask & 1 else 1.0
                sy = -1.0 if mask & 2 else 1.0
                sz = -1.0 if mask & 4 else 1.0
                for p in verts[:count]:
                    verts.append((p[0] * sx, p[1] * sy, p[2] * sz))
                for v, uvs, cols, mat in base:
                    polys.append(([i + offset for i in reversed(v)], list(reversed(uvs)) if uvs else None,
                                  list(reversed(cols)) if cols else None, mat))
        if not polys:
            return
        # Metasequoia is left-handed: negate X (the faces' order then fits Noesis' front side)
        pos = [(-p[0], p[1], p[2]) for p in verts]
        tris = []
        for v, uvs, cols, mat in polys:
            for k in range(1, len(v) - 1):
                corners = (0, k, k + 1)
                tris.append(([v[c] for c in corners], [uvs[c] for c in corners] if uvs else None,
                             [cols[c] for c in corners] if cols else None, mat))
        normals = self.normals(pos, tris, params)
        rapi.rpgSetName(obj["name"])
        groups = {}
        for t, tri in enumerate(tris):
            groups.setdefault(tri[3], []).append(t)
        for matIndex in sorted(groups):
            matName, useVcol = self.material(matIndex)
            self.commit(pos, tris, normals, groups[matIndex], matName, useVcol)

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

    def commit(self, pos, tris, normals, which, matName, useVcol):
        index = {}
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
        rapi.rpgCommitTriangles(struct.pack("<%dI" % len(idx), *idx), noesis.RPGEODATA_UINT, len(idx),
                                noesis.RPGEO_TRIANGLE, 1)
        rapi.rpgClearBufferBinds()


# ---------------------------------------------------------------------------------- writing

def noepyWriteModel(mdl, bs):
    text, encoding = documentText(mdl, None)
    bs.writeBytes(text.encode(encoding, "replace"))
    if not noesis.optWasInvoked("-notex"):
        outDir = os.path.dirname(os.path.abspath(rapi.getOutputName() or "model.mqo"))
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
    """A zip with <name>.mqo and the model's textures as PNG."""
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

    text, encoding = documentText(mdl, texRef)
    out = io.BytesIO()
    archive = zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED)
    stem = os.path.splitext(os.path.basename(rapi.getOutputName() or "model.mqoz"))[0]
    archive.writestr(stem + ".mqo", text.encode(encoding, "replace"))
    for entry in sorted(files):
        archive.writestr(entry, files[entry])
    archive.close()
    bs.writeBytes(out.getvalue())
    return 1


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


def documentText(mdl, texRef):
    """(text, encoding) of the model as a Metasequoia document."""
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

    out = ["Metasequoia Document", "Format Text Ver 1.0", "",
           "Scene {",
           "\tpos 0.0000 0.0000 1500.0000",
           "\tlookat 0.0000 0.0000 0.0000",
           "\thead -0.5236",
           "\tpich 0.5236",
           "\tortho 0",
           "\tzoom2 5.0000",
           "\tamb 0.250 0.250 0.250",
           "}"]
    out.append("Material %d {" % len(mats))
    for i, m in enumerate(mats):
        dif = _vec(getattr(m, "diffuseColor", None), 4, (1.0, 1.0, 1.0, 1.0))
        spc = _vec(getattr(m, "specularColor", None), 4, (0.0, 0.0, 0.0, 5.0))
        line = '\t"%s" shader(%d)' % (_q(m.name), 1 if getattr(m, "disableLighting", False) else 3)
        if i in vcolMats:
            line += " vcol(1)"
        if (getattr(m, "flags", 0) or 0) & noesis.NMATFLAG_TWOSIDED:
            line += " dbls(1)"
        line += " col(%.3f %.3f %.3f %.3f) dif(1.000) amb(0.250) emi(0.000) spc(%.3f) power(%.2f)" % (
            dif[0], dif[1], dif[2], dif[3], max(spc[0], spc[1], spc[2]), spc[3])
        for key, attr in (("tex", "texName"), ("aplane", "opacTexName"), ("bump", "bumpTexName")):
            name = getattr(m, attr, None)
            if isinstance(name, str) and name:
                line += ' %s("%s")' % (key, _q(ref(name)))
        out.append(line)
    out.append("}")

    for mesh in meshes:
        positions, uvs, colors, indices = mesh.positions, mesh.uvs, mesh.colors, mesh.indices
        weld, vertex, remap = {}, [], []
        for p in positions:
            key = (-p[0], p[1], p[2])  # back to Metasequoia's left-handed space
            k = weld.get(key)
            if k is None:
                k = weld[key] = len(vertex)
                vertex.append(key)
            remap.append(k)
        mi = matIndex[mesh.matName]
        out.append('Object "%s" {' % _q(mesh.name or "obj"))
        out += ["\tdepth 0", "\tfolding 0", "\tscale 1.000000 1.000000 1.000000",
                "\trotation 0.000000 0.000000 0.000000", "\ttranslation 0.000000 0.000000 0.000000",
                "\tvisible 15", "\tlocking 0", "\tshading 1", "\tfacet 59.5",
                "\tcolor 0.898 0.498 0.698", "\tcolor_type 0"]
        out.append("\tvertex %d {" % len(vertex))
        for v in vertex:
            out.append("\t\t%.6f %.6f %.6f" % v)
        out.append("\t}")
        faces = []
        for t in range(len(indices) // 3):
            c = (indices[t * 3], indices[t * 3 + 1], indices[t * 3 + 2])
            line = "\t\t3 V(%d %d %d) M(%d)" % (remap[c[0]], remap[c[1]], remap[c[2]], mi)
            if uvs:
                line += " UV(%s)" % " ".join("%.6f %.6f" % (uvs[i][0], uvs[i][1]) for i in c)
            if colors:
                line += " COL(%s)" % " ".join(str(_colToInt(colors[i])) for i in c)
            faces.append(line)
        out.append("\tface %d {" % len(faces))
        out += faces
        out.append("\t}")
        out.append("}")
    out.append("Eof")
    text = "\r\n".join(out) + "\r\n"
    try:
        text.encode("cp932")
        return text, "cp932"
    except UnicodeEncodeError:
        # names Shift-JIS can't hold: Metasequoia 4's UTF-8 documents
        text = text.replace("Format Text Ver 1.0\r\n", "Format Text Ver 1.1\r\nCodePage utf8\r\n", 1)
        return text, "utf-8"


def _colToInt(c):
    def b(x):
        return max(0, min(255, int(round(float(x) * 255.0))))
    return b(c[0]) | (b(c[1]) << 8) | (b(c[2]) << 16) | (b(c[3]) << 24)
