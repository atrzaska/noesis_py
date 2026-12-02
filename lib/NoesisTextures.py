"""The preview's texture auto-load search (a port of openoesis' textures.py
findPreviewTexture): where Noesis' engine (noesis.dll 18002bc40 / 18002b190) finds a texture a
material names that the model's texList does not hold."""
import os

# extensions the engine's texture search strips before trying the image types' (18002b190)
STRIPPED = (".png", ".tga", ".dds", ".gim", ".bmp", ".jpg")
# what the built-in readers (util/textures.py) read
BUILTIN_EXTENSIONS = (".png", ".tga", ".bmp", ".jpg", ".jpeg", ".gif")


def imageExtensions(handlers=()):
    """The extensions the viewer can read textures from: the built-in readers', then those of
    the plugins' loadRGBA handlers (noesis.plugins), in registration order."""
    exts = list(BUILTIN_EXTENSIONS)
    for h in handlers:
        if getattr(h, "loadRGBA", None):
            for e in str(h.format).split(";"):
                e = e.strip().lower()
                if e and e not in exts:
                    exts.append(e)
    return exts


def previewAttempt(name, folder, directory, extensions):
    """One try of the engine's texture search: the name as given, then `folder` + the name
    (with folder None: the input file's folder + the name's file name), as is and with every
    image reader's extension in place of a .png/.tga/.dds/.gim/.bmp/.jpg one (or after the
    name, without one of those). The engine opens a relative name "as given" against its
    working directory; the viewer takes it against the input file's folder."""
    raw = name.replace("\\", "/")
    first = raw if os.path.isabs(raw) else os.path.join(directory, raw)
    if os.path.isfile(first):
        return first
    if folder is None:
        base = os.path.join(directory, raw.rsplit("/", 1)[-1])
    else:
        base = os.path.join(folder.replace("\\", "/"), raw.lstrip("/"))
    if os.path.isfile(base):
        return base
    stem = base[:-4] if base.lower().endswith(STRIPPED) else base
    for ext in extensions:
        if os.path.isfile(stem + ext):
            return stem + ext
    return None


def findPreviewTexture(name, directory, extensions=BUILTIN_EXTENSIONS, texturePath="", onlyRelative=False):
    """Where the preview's texture auto-load finds `name`, or None: with "Only relative preview
    textures" (`onlyRelative`) a try in the input file's folder with the whole (relative) name;
    then one in each folder of "Force texture path" (`texturePath`, ';'-separated); then,
    unless `onlyRelative`, the default try (the input file's folder and the name's file name)."""
    if not name:
        return None
    folders = ([directory] if onlyRelative else []) + [p for p in texturePath.split(";") if p]
    for folder in folders:
        path = previewAttempt(name, folder, directory, extensions)
        if path is not None:
            return path
    return None if onlyRelative else previewAttempt(name, None, directory, extensions)
