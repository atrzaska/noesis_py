"""Noesis' built-in command-line options noesis_py applies (as openoesis'
python/openoesis/builtin_options.py; openoesis' docs/noesis_options.json lists them all).

Each module that applies some has OPTIONS ({option: whether it takes an argument, or how many
argument tokens: -brot takes 4}), may have NOTES ({option: how openoesis applies it, for the
table}) and REPEAT (options Noesis keeps every use of, e.g. -brem; app.parseOptions gives them a
list of values). This gathers them for the command line (NoesisApplication.optionArgs), so a
new module only has to be listed in MODULES.
"""
import importlib

# modules of the openoesis package (lib/openoesis); a missing one is skipped
MODULES = ("texexport", "exportpass", "imageopts", "fmtopts", "rpgopts", "sessionopts", "previewopts")
# the note of every option of a module without its own
DEFAULT_NOTES = {"texexport": "on export", "exportpass": "on export"}


def modules():
    out = []
    for name in MODULES:
        try:
            out.append(importlib.import_module("openoesis." + name))
        except ModuleNotFoundError as e:
            if e.name != "openoesis." + name:
                raise
    return out


def options():
    """{option: takes an argument (bool) or how many argument tokens (int)} of every built-in
    option openoesis applies."""
    out = {}
    for m in modules():
        out.update(m.OPTIONS)
    return out


def repeatable():
    """The options whose every use is kept (a list of values in noesis.this.invokedOptions)."""
    out = set()
    for m in modules():
        out.update(getattr(m, "REPEAT", ()))
    return out


def notes():
    """{option: how openoesis applies it}."""
    out = {}
    for m in modules():
        default = DEFAULT_NOTES.get(m.__name__.rsplit(".", 1)[1], "applied")
        own = getattr(m, "NOTES", {})
        out.update({o: own.get(o, default) for o in m.OPTIONS})
    return out
