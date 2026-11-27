"""The Noesis material sidecar: every attribute of a model's NoeMaterials (and the NoeTextures
they refer to) as JSON-able data, so a format whose own material model holds less (glTF, MQO,
...) can carry the rest and an openoesis round trip restores the materials as they were.

One schema for every format. glTF stores it as its OPENOESIS_material extension (format-specific
parts: binary data in bufferViews, cube faces as images, the lightmap per primitive), MQO in its
.mqx (texture pixels in the texture files the export writes next to the model). Plugins reach it
through openoesis.plugin (MaterialEncoder, MaterialDecoder, materialSidecar,
applyMaterialSidecar).

A sidecar dict: {"version": 1, "materials": [entry...], "textures": [entry...]}, entry =
{"attributes": {...}} (+ "notStored": {attribute: type name} for values that can't be stored).
"materials" are the model's materials in their order, then the ones only reachable from another
material's attributes (setNextPass), marked "passOnly": true. "textures" are the model's texture
list, then any texture an attribute refers to, marked "listed": false.

Attribute values: JSON null/true/false/numbers (floats exact, not float32)/strings/lists as
such, the rest as {"type": ...} objects:
  {"type": "float", "value": "inf" | "-inf" | "nan"}
  {"type": "tuple", "items": [...]}, {"type": "dict", "items": {...}} (string keys)
  {"type": "bytes" | "bytearray" | "ndarray" (+ "dtype", "shape"), <data reference>}: the data
    reference is the format's (glTF: "bufferView"); materialSidecar inlines it as "base64", or
    leaves texture pixel data out ("external": the texture is found by name when reading)
  {"type": "numpy", "dtype": "<f4", "value": x} (a numpy scalar)
  {"type": "material", "index": i}, {"type": "texture", "index": i} (into the lists above)
  {"type": "<inc_noesis class>", "attributes": {...}} (NoeVec4, NoeMat44, ...)
Values of other types (functions, modules, native objects, other classes, containers holding
themselves) are listed in "notStored" and left out.
"""
import base64
import math

import numpy as np

import inc_noesis as N

VERSION = 1
SKIP = object()  # a value that can't be stored


def incClass(v):
    """The inc_noesis class name of an object of exactly that class (NoeVec4, ...), else None."""
    name = type(v).__name__
    return name if getattr(N, name, None) is type(v) and hasattr(v, "__dict__") else None


def typeName(v):
    t = type(v)
    return t.__name__ if t.__module__ == "builtins" else "%s.%s" % (t.__module__, t.__name__)


class MaterialEncoder:
    """Encodes materials and textures as sidecar entries. Subclasses decide where binary data
    goes (data()) and add format-specific parts to texture entries (textureAdded())."""

    def __init__(self):
        self.matIndex = {}  # id(NoeMaterial) -> index
        self.allMats = []
        self.pending = []
        self.texIndex = {}  # id(NoeTexture) -> index
        self.texObjs = []
        self.textures = None  # texture entries, once addMaterials ran

    def addMaterials(self, matList, texList):
        """Indexes the materials (then those reachable from their attributes) and encodes the
        texture list. Returns the material entries, in self.allMats order."""
        for m in matList:
            if id(m) not in self.matIndex:
                self.matIndex[id(m)] = len(self.allMats)
                self.allMats.append(m)
                self.pending.append(m)
        mats = list(self.allMats)
        self.allMats = mats
        # materials reachable from attributes (nextPass and the like) get an index first
        k = 0
        while k < len(self.pending):
            self.collect(vars(self.pending[k]).values(), set())
            k += 1
        self.textures = []
        for t in texList:
            self.textureRef(t, True)
        return [self.object(m) for m in self.allMats]

    def collect(self, values, seen):
        for v in values:
            if id(v) in seen:
                continue
            if isinstance(v, N.NoeMaterial):
                if id(v) not in self.matIndex:
                    self.matIndex[id(v)] = len(self.allMats)
                    self.allMats.append(v)
                    self.pending.append(v)
            elif isinstance(v, (list, tuple)):
                seen.add(id(v))
                self.collect(v, seen)
            elif isinstance(v, dict):
                seen.add(id(v))
                self.collect(v.values(), seen)
            elif incClass(v) is not None and not isinstance(v, N.NoeTexture):
                seen.add(id(v))
                self.collect(vars(v).values(), seen)

    def textureRef(self, t, listed):
        i = self.texIndex.get(id(t))
        if i is None:
            i = len(self.textures)
            self.texIndex[id(t)] = i
            self.texObjs.append(t)
            entry = {}
            self.textures.append(entry)
            entry.update(self.object(t))  # after the index exists: a texture may refer to itself
            if not listed:
                entry["listed"] = False
            self.textureAdded(entry, i, t)
        return i

    def textureAdded(self, entry, index, texture):
        """Hook: a texture entry was made (format-specific parts go here)."""

    def object(self, obj):
        """{"attributes": {...}} of an object's instance attributes, plus "notStored"."""
        attrs, skipped = {}, {}
        for k, v in vars(obj).items():
            enc = self.value(v, set())
            if enc is SKIP:
                skipped[k] = typeName(v)
            else:
                attrs[k] = enc
        out = {"attributes": attrs}
        if skipped:
            out["notStored"] = skipped
        return out

    def data(self, kind, buf, extra=None):
        """A data reference for binary data: inline base64 here; formats with binary storage
        (glTF bufferViews) override it."""
        ref = {"type": kind}
        if extra:
            ref.update(extra)
        ref["base64"] = base64.b64encode(buf).decode("ascii")
        return ref

    def value(self, v, seen):
        if v is None or isinstance(v, bool) or (isinstance(v, int) and type(v) is int):
            return v
        if type(v) is float:
            if math.isfinite(v):
                return v
            return {"type": "float", "value": "nan" if v != v else ("inf" if v > 0 else "-inf")}
        if type(v) is str:
            return v
        if type(v) is bytes or type(v) is bytearray:
            return self.data(type(v).__name__, bytes(v))
        if isinstance(v, np.ndarray):
            if v.dtype.hasobject:
                return SKIP
            return self.data("ndarray", np.ascontiguousarray(v).tobytes(),
                             {"dtype": v.dtype.str, "shape": [int(n) for n in v.shape]})
        if isinstance(v, np.generic):
            if v.dtype.hasobject:
                return SKIP
            return {"type": "numpy", "dtype": v.dtype.str, "value": self.value(v.item(), seen)}
        if id(v) in seen:
            return SKIP  # a container holding itself
        if type(v) in (list, tuple, dict):
            seen = seen | {id(v)}
            if type(v) is dict:
                if not all(type(k) is str for k in v):
                    return SKIP
                items = {k: self.value(x, seen) for k, x in v.items()}
            else:
                items = [self.value(x, seen) for x in v]
            if any(x is SKIP for x in (items.values() if type(v) is dict else items)):
                return SKIP
            if type(v) is list:
                return items
            return {"type": type(v).__name__, "items": items}
        if type(v) is N.NoeMaterial:
            i = self.matIndex.get(id(v))
            return SKIP if i is None else {"type": "material", "index": i}
        if type(v) is N.NoeTexture:
            return {"type": "texture", "index": self.textureRef(v, False)}
        name = incClass(v)
        if name is not None:
            seen = seen | {id(v)}
            attrs = {}
            for k, x in vars(v).items():
                enc = self.value(x, seen)
                if enc is SKIP:
                    return SKIP
                attrs[k] = enc
            return {"type": name, "attributes": attrs}
        return SKIP


class _FileEncoder(MaterialEncoder):
    """materialSidecar's encoder: binary data inline, texture pixel data left to the format's
    texture files (the texture is matched by name when reading)."""

    PIXEL_ATTRS = ("pixelData", "mipList", "palette", "hdrData")

    def __init__(self, texturePixels):
        MaterialEncoder.__init__(self)
        self.texturePixels = texturePixels

    def object(self, obj):
        if self.texturePixels or not isinstance(obj, N.NoeTexture):
            return MaterialEncoder.object(self, obj)
        attrs, skipped, external = {}, {}, []
        for k, v in vars(obj).items():
            if k in self.PIXEL_ATTRS or isinstance(v, (bytes, bytearray, np.ndarray)):
                external.append(k)
                continue
            enc = self.value(v, set())
            if enc is SKIP:
                skipped[k] = typeName(v)
            else:
                attrs[k] = enc
        out = {"attributes": attrs}
        if skipped:
            out["notStored"] = skipped
        if external:
            out["external"] = external
        return out


def materialSidecar(matList, texList, texturePixels=False):
    """The sidecar dict of a model's materials and textures (see the module docstring), with
    binary data as base64; texture pixel data only with texturePixels (formats that write the
    textures as files next to the model leave it out)."""
    enc = _FileEncoder(texturePixels)
    mats = enc.addMaterials(list(matList or []), list(texList or []))
    for i, m in enumerate(mats):
        if i >= len(matList or []):
            m["passOnly"] = True
    return {"version": VERSION, "materials": mats, "textures": enc.textures}


class MaterialDecoder:
    """Rebuilds materials and textures from sidecar entries. `data(ref)` gives the bytes of a
    data reference (default: inline "base64")."""

    def __init__(self, texEntries, matEntries, data=None, findTexture=None):
        self.dataFn = data
        texEntries = [t if isinstance(t, dict) and isinstance(t.get("attributes"), dict) else None
                      for t in (texEntries or [])]
        matEntries = [m if isinstance(m, dict) and isinstance(m.get("attributes"), dict) else None
                      for m in (matEntries or [])]
        # textures whose pixels live in a file: the loaded texture of that name, if any
        self.textures = []
        for t in texEntries:
            obj = None
            if t is not None:
                if t.get("external") and findTexture is not None:
                    obj = findTexture(t["attributes"].get("name"))
                if obj is None:
                    obj = N.NoeTexture.__new__(N.NoeTexture)
                    obj._sidecarShell = True
            self.textures.append(obj)
        # shells first: attributes may refer to any material or texture
        self.materials = [N.NoeMaterial.__new__(N.NoeMaterial) if m is not None else None for m in matEntries]
        for obj, e in zip(self.textures, texEntries):
            if obj is not None and getattr(obj, "_sidecarShell", False):
                del obj._sidecarShell
                # (a texture stored without pixels and not found stays a shell: only material
                # attributes refer to it; it is never added to the model's texture list)
                for k, v in e["attributes"].items():
                    setattr(obj, k, self.value(v))
        for obj, e in zip(self.materials, matEntries):
            if obj is not None:
                for k, v in e["attributes"].items():
                    setattr(obj, k, self.value(v))
        self.texEntries, self.matEntries = texEntries, matEntries
        self.listed = [t is not None and t.get("listed", True) is not False for t in texEntries]
        self.passOnly = [m is not None and m.get("passOnly") is True for m in matEntries]

    def data(self, v):
        if self.dataFn is not None:
            return self.dataFn(v)
        try:
            return base64.b64decode(v.get("base64", ""))
        except (ValueError, TypeError):
            return b""

    def value(self, v):
        if isinstance(v, list):
            return [self.value(x) for x in v]
        if not isinstance(v, dict):
            return v
        kind = v.get("type")
        if kind == "float":
            return float(v.get("value"))
        if kind == "tuple":
            return tuple(self.value(x) for x in v.get("items", []))
        if kind == "dict":
            items = v.get("items")
            return {k: self.value(x) for k, x in items.items()} if isinstance(items, dict) else {}
        if kind == "bytes":
            return self.data(v)
        if kind == "bytearray":
            return bytearray(self.data(v))
        if kind == "ndarray":
            a = np.frombuffer(self.data(v), np.dtype(v.get("dtype", "u1"))).copy()
            return a.reshape([_int(n, 0) for n in v.get("shape", [len(a)])])
        if kind == "numpy":
            return np.dtype(v.get("dtype", "<f8")).type(self.value(v.get("value")))
        if kind in ("material", "texture"):
            objs = self.materials if kind == "material" else self.textures
            i = _int(v.get("index"), -1)
            return objs[i] if 0 <= i < len(objs) else None
        cls = getattr(N, kind, None) if isinstance(kind, str) else None
        if isinstance(cls, type) and isinstance(v.get("attributes"), dict):
            obj = cls.__new__(cls)
            for k, x in v["attributes"].items():
                setattr(obj, k, self.value(x))
            return obj
        return None


def _int(v, default):
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def applyMaterialSidecar(sidecar, matList, texList):
    """Applies a sidecar (materialSidecar's dict) to the materials a format's loader built:
    each loaded material whose name matches a sidecar material (by position when the names
    agree, else by name) gets every stored attribute, keeping its object identity; pass-only
    materials are rebuilt and referenced. Textures stored without pixels are matched by name in
    texList. Returns True if the sidecar was usable."""
    if not isinstance(sidecar, dict) or not isinstance(sidecar.get("materials"), list):
        return False
    byName = {}
    for t in texList or []:
        name = getattr(t, "name", None)
        if isinstance(name, str):
            byName.setdefault(name.lower(), t)
            byName.setdefault(name.replace("\\", "/").rsplit("/", 1)[-1].lower(), t)

    def findTexture(name):
        if not isinstance(name, str):
            return None
        return byName.get(name.lower()) or byName.get(name.replace("\\", "/").rsplit("/", 1)[-1].lower())

    dec = MaterialDecoder(sidecar.get("textures"), sidecar["materials"], findTexture=findTexture)
    loaded = list(matList or [])
    loadedByName = {}
    for m in loaded:
        loadedByName.setdefault(getattr(m, "name", None), m)
    # sidecar material -> the loaded object it becomes (identity kept, so meshes still use it)
    target = {}
    for i, (m, passOnly) in enumerate(zip(dec.materials, dec.passOnly)):
        if m is None or passOnly:
            continue
        name = getattr(m, "name", None)
        obj = loaded[i] if i < len(loaded) and getattr(loaded[i], "name", None) == name else loadedByName.get(name)
        if obj is not None:
            target[id(m)] = obj
    # references between sidecar materials point at the loaded objects
    def retarget(v, seen):
        if isinstance(v, N.NoeMaterial):
            return target.get(id(v), v)
        if isinstance(v, list) and id(v) not in seen:
            seen.add(id(v))
            return [retarget(x, seen) for x in v]
        if isinstance(v, tuple) and id(v) not in seen:
            seen.add(id(v))
            return tuple(retarget(x, seen) for x in v)
        if isinstance(v, dict) and id(v) not in seen:
            seen.add(id(v))
            return {k: retarget(x, seen) for k, x in v.items()}
        return v
    for m in dec.materials:
        if m is None:
            continue
        for k, v in list(vars(m).items()):
            setattr(m, k, retarget(v, set()))
    for m in dec.materials:
        obj = target.get(id(m)) if m is not None else None
        if obj is None:
            continue
        for k in list(vars(obj)):
            if k not in vars(m):
                delattr(obj, k)
        for k, v in vars(m).items():
            setattr(obj, k, v)
    return True
