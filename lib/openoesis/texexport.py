"""The textures Noesis writes when it exports a model (noex64/noesis.dll).

The model export (180123aa0) writes each model's texture list once, before the models are
written, with 18010f1d0 (texture list, count, model index):
- nothing with -notex, or -notex_internal (writers that store their own textures pass it with
  noesis.setTypeExportOptions, e.g. glTF); with -texexsel only the selected model's textures;
- textures -texexidx .. -texexidx + -texexcnt (default all);
- duplicate names are made unique first (180107460): "Texture name conflict, renaming
  textures.", a later texture with an earlier one's name becomes
  "<name without extension>_noesisdupname_<index %03i>";
- textures without pixel data or a name are skipped; NTEXFLAG_PREVIEWLOAD ones (loaded only
  for the preview) too unless -exportprvtex ("Ignoring texture with NTEXFLAG_PREVIEWLOAD.");
- the file name is the texture's name, without its folder unless -fulltexpath, in the output
  file's folder unless the name already contains that folder (180107150), or in
  -forcedeppath <path> (180107040); the second and later models' textures get "_mdl<i>.png"
  appended; -imgoutex <ext> replaces a .dds/.png/.tga extension (else is appended); *, ?, ",
  < and > become _, as does a : after a folder separator (1800f8970);
- the file is written by the image writer of its extension; without one ".png" is appended
  (replacing ".dds") and it is written as PNG (180024a10). "Writing '<path>'." is logged.

Unlike Noesis, noesis_py (as openoesis) then points the materials' texture names at the files written, when
they differ (a name without an extension that got ".png", a renamed duplicate, a dropped
folder): Noesis leaves them, so an OBJ/FBX/COLLADA exported from a plugin that names its
textures without extensions refers to files that don't exist.
"""
import os

import noesis

#: Noesis' built-in texture export options: name -> whether it takes an argument
OPTIONS = {
    "-notex": False,
    "-notex_internal": False,
    "-texexsel": False,
    "-exportprvtex": False,
    "-fulltexpath": False,
    "-texexidx": True,
    "-texexcnt": True,
    "-imgoutex": True,
    "-forcedeppath": True,
}

NTEXFLAG_PREVIEWLOAD = 128
_DXT_EXTS = (".dds", ".png", ".tga")


def _options(handler):
    """The options in effect for an export with `handler`: the invoked ones plus the
    handler's type export options (noesis.setTypeExportOptions)."""
    opts = dict(noesis.this.invokedOptions)
    tokens = (getattr(handler, "exportOptions", None) or "").split()
    i = 0
    while i < len(tokens):
        name = tokens[i]
        i += 1
        if name not in OPTIONS:
            continue
        if OPTIONS[name]:
            if i < len(tokens):
                opts[name] = tokens[i]
                i += 1
        else:
            opts[name] = None
    return opts


def _int(opts, name, default):
    try:
        return int(opts[name]) if name in opts else default
    except (TypeError, ValueError):
        return default


def _baseName(name):
    """Without its folder (18003a620)."""
    cut = max(name.rfind("/"), name.rfind("\\"))
    return name[cut + 1:]


def _withoutExtension(name):
    """Cut at the last '.' (18003a6a0)."""
    dot = name.rfind(".")
    return name[:dot] if dot > 0 else name


def _outputStem(outPath):
    """The output path without its extension (a '.' after the last folder separator)."""
    for i in range(len(outPath) - 1, -1, -1):
        if outPath[i] == ".":
            return outPath[:i]
        if outPath[i] in "\\/":
            break
    return outPath


def renameDuplicates(textures, outPath):
    """180107460: later textures with an earlier one's name (case-insensitive) are renamed."""
    seen, marked = set(), []
    for i, t in enumerate(textures):
        if not t.name or t.pixelData is None:
            continue
        key = t.name.lower()
        if key in seen:
            marked.append(i)
        seen.add(key)
    if not marked:
        return
    print("Texture name conflict, renaming textures.")
    for i in marked:
        t = textures[i]
        if t.name:
            t.name = "%s_noesisdupname_%03i" % (_withoutExtension(t.name), i)
        else:
            t.name = "%s_%03i" % (_outputStem(outPath), i)


def _folderPrefix(outPath, name):
    """180107150: the output file's folder and a separator, unless the name already contains
    that folder (compared case-insensitively) or the output has no folder."""
    folder = os.path.dirname(outPath)
    if not folder or folder.lower() in name.lower():
        return ""
    return folder + os.sep


def _sanitize(path):
    """1800f8970: characters Windows doesn't allow in file names become '_'."""
    out, sawSlash = [], False
    for c in path[:0xFF0]:
        if c in '*?"<>':
            c = "_"
        elif c in "\\/":
            sawSlash = True
        elif c == ":" and sawSlash:
            c = "_"
        out.append(c)
    if len(path) > 0xFF0:
        print("WARNING: Filename way too long, truncating.")
    return "".join(out)


def _hasImageWriter(path):
    from util import textures as tex

    return tex.hasWriter(path)


def _writeTexture(texture, path):
    """180024a10: with the image writer of the file's extension, else as PNG."""
    from util import textures as tex

    if not _hasImageWriter(path):
        if not path.lower().endswith(".png"):
            if path.lower().endswith(".dds"):
                path = path[:-4]
            path += ".png"
    print("Writing '%s'." % path)
    if not tex.saveTexture(path, texture):
        print("ERROR: Could not write to '%s'." % path)
    return path


def writeTextures(textures, modelIndex, outPath, opts, files=None):
    """18010f1d0: one model's texture list. Returns the paths written; `files` (a dict) gets
    {texture name before any renaming: path written}."""
    if "-notex" in opts or "-notex_internal" in opts:
        return []
    count = len(textures)
    start, end = 0, count
    if count > 0:
        index = _int(opts, "-texexidx", -1)
        if index >= 0:
            start = min(index, count - 1)
        limit = _int(opts, "-texexcnt", 0)
        if limit > 0:
            end = min(limit + start, count)
    original = dict((id(t), t.name) for t in textures)
    renameDuplicates(textures, outPath)
    written = []
    depPath = opts.get("-forcedeppath")
    outEx = opts.get("-imgoutex")
    for t in textures[start:end]:
        if t.pixelData is None or not t.name:
            continue
        if (getattr(t, "flags", 0) or 0) & NTEXFLAG_PREVIEWLOAD and "-exportprvtex" not in opts:
            print("Ignoring texture with NTEXFLAG_PREVIEWLOAD.")
            continue
        name = t.name if "-fulltexpath" in opts else _baseName(t.name)
        if depPath is None:
            path = _folderPrefix(outPath, name) + name
        else:
            path = depPath + _baseName(name)
        if modelIndex > 0 and (depPath is None or depPath != ""):
            path += "_mdl%i.png" % modelIndex
        if outEx:
            if path.lower().endswith(_DXT_EXTS):
                path = path[:-4]
            path += outEx
        file = _writeTexture(t, _sanitize(path))
        written.append(file)
        if files is not None:
            files.setdefault(original[id(t)], file)
    return written


#: NoeMaterial attributes holding texture names
TEX_ATTRS = ("texName", "nrmTexName", "specTexName", "envTexName", "occlTexName", "bumpTexName", "opacTexName")


def retargetMaterials(models, files, outPath, changes=None):
    """Point the models' material texture names at the written files ({texture name: path}),
    as paths relative to the output's folder with '/' separators. `changes` (a list) gets
    (material, attribute, old value) per change, to undo them after the export."""
    outDir = os.path.dirname(os.path.abspath(outPath))
    rels = [(name, os.path.relpath(os.path.abspath(path), outDir).replace(os.sep, "/")) for name, path in files.items()]
    # exact names first, then without folder, then without extension
    byName = {}
    for key in (lambda n: n, lambda n: _baseName(n.replace("\\", "/")), lambda n: _withoutExtension(_baseName(n.replace("\\", "/")))):
        for name, rel in rels:
            byName.setdefault(key(name).lower(), rel)
    for mdl in models:
        mats = getattr(mdl, "modelMats", None)
        for mat in (getattr(mats, "matList", None) or []) if mats is not None else []:
            for attr in TEX_ATTRS:
                value = getattr(mat, attr, None)
                if not isinstance(value, str) or not value:
                    continue
                rel = byName.get(value.lower()) or byName.get(_baseName(value.replace("\\", "/")).lower())
                if rel is not None and rel != value:
                    if changes is not None:
                        changes.append((mat, attr, value))
                    setattr(mat, attr, rel)


def exportModelTextures(models, outPath, handler, changes=None):
    """180123aa0's texture step: every model's texture list, once each, before the models are
    written. Returns the paths written; `changes` as in retargetMaterials."""
    opts = _options(handler)
    if "-notex" in opts or "-notex_internal" in opts:
        return []
    written, done = [], set()
    for i, mdl in enumerate(models):
        # -texexsel: the selected model only (the first; openoesis has no model selection)
        if "-texexsel" in opts and i != 0:
            continue
        mats = getattr(mdl, "modelMats", None)
        texs = getattr(mats, "texList", None) if mats is not None else None
        if not texs or id(texs) in done:
            continue
        done.add(id(texs))
        files = {}
        written += writeTextures(texs, i, outPath, opts, files)
        retargetMaterials([mdl], files, outPath, changes)
    return written
