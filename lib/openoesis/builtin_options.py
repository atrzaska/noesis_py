"""Noesis' built-in command-line options noesis_py applies (as openoesis'
python/openoesis/builtin_options.py; openoesis' docs/noesis_options.json lists them all).

Each module that applies some has OPTIONS ({option: whether it takes an argument, or how many
argument tokens: -brot takes 4}), may have NOTES ({option: how openoesis applies it, for the
table}) and REPEAT (options Noesis keeps every use of, e.g. -brem; app.parseOptions gives them a
list of values). This gathers them for the command line (NoesisApplication.optionArgs), so a
new module only has to be listed in MODULES.
"""
import importlib
import json
import os

# modules of the openoesis package (lib/openoesis); a missing one is skipped
MODULES = ("texexport", "exportpass", "imageopts", "fmtopts", "rpgopts", "sessionopts", "previewopts")
# Noesis' help lines (noesis.dll 18003af40), from openoesis' docs/noesis_options.json
HELP_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "docs", "noesis_options.json")
# help lines of the options the engine registers but its help leaves out
EXTRA_HELP = {
    "-notex_internal": "-notex_internal - skip texture exports, except for formats that store their own.",
    "-imgoutex": "-imgoutex <ext> - extension of the exported textures (replaces .dds/.png/.tga).",
}
# what a heading of Noesis' help covers, where its name doesn't say (its help lists some
# formats' options after another format's heading, without their own)
HEADINGS = {
    "Various BSP": "Various BSP (Quake-engine maps: Quake 1-3, Half-Life)",
    "MDL/MD2/MD3": "MDL/MD2/MD3 (Quake 1-3 models; then FF7, FF8, MPO and GMO)",
    "DMC4/RE5/LP Model": "DMC4/RE5/LP Model (Capcom's MT Framework: Devil May Cry 4, Resident Evil 5, "
                         "Lost Planet; then ISO, RDM and 3DS)",
}
# --help's topics for the options of Noesis' general list (which has no headings; the format
# options keep the headings of its help), each in Noesis' order
TOPICS = (
    ("Geometry", ("-smoothnorm", "-stexc", "-posoffset", "-rotate", "-scale", "-recenter", "-forcetc",
                  "-vertclr", "-vertalpha", "-vertcull", "-flipuv", "-flipuvidx", "-flipuv1m", "-flipax",
                  "-combinemeshes", "-decim", "-killdupfaces", "-edgewelder", "-decalmesh", "-toonshell",
                  "-morphframe")),
    ("Index and vertex order", ("-idxopt", "-idxopt2", "-idxsort", "-stripper", "-stripper2", "-stripper3",
                                "-vorder")),
    ("Mesh splitting", ("-quadtree", "-nochop", "-maxbones", "-maxvertweights", "-maxverts", "-maxtris")),
    ("Skeleton", ("-transleg", "-renamebone", "-brot", "-brem", "-bmoda", "-bakeanimscale", "-bakeposescale",
                  "-removeskelscale", "-noskel", "-skinar", "-hiefrombones", "-bonecull", "-bonemap",
                  "-bonemapex", "-vertbones")),
    ("Animation", ("-matlerp", "-ignoreroot", "-animcomp", "-loadanim", "-loadanimsingle", "-loadanimscale",
                   "-animexall", "-animbonenamematch", "-animfilter")),
    ("What is exported", ("-noanims", "-nogeo", "-notex", "-notex_internal", "-modelindex", "-nofmtexopt")),
    ("Materials and textures", ("-forceskin", "-texpre", "-texexsel", "-texnorepfn", "-texexidx", "-texexcnt",
                                "-exportprvtex", "-fulltexpath", "-forcedeppath", "-forcedeppathrel",
                                "-prvdatapath", "-enablefslwr", "-convertlegacylm", "-imgoutex")),
    ("Images", ("-imgresz", "-imgcrop", "-imgcropio", "-imgcroplr", "-imgcroprect", "-imgbicubic", "-imgmcut",
                "-paltransindex", "-paltranscolor")),
    ("Loading", ("-rpgforcesort", "-rpgsanweight", "-rpgswaphand", "-nopreviewtex", "-arcnooverwrite")),
    ("Output and session", ("-align", "-nopause", "-showstats", "-listen", "-logfile")),
)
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


def helpLines():
    """[(heading, [(help line, applied)])]: every option of Noesis' help with whether noesis_py
    applies it. Its general list is grouped by TOPICS (with the applied options its help leaves
    out, EXTRA_HELP), then its format sections under its own headings, all in its order; an
    option of the general list without a topic goes under "Other"."""
    applied = options()
    try:
        with open(HELP_FILE, encoding="utf-8") as f:
            rows = json.load(f)
    except OSError:
        rows = []
    lines = {r["name"]: (r["help"], r["name"] in applied) for r in rows}
    lines.update({o: (h, o in applied) for o, h in EXTRA_HELP.items() if o in applied and o not in lines})
    out = [(topic, [lines[o] for o in names if o in lines]) for topic, names in TOPICS]
    topical = {o for _, names in TOPICS for o in names}
    general = [r["name"] for r in rows if not r["module"]] + [o for o in applied if o not in lines]
    out.append(("Other", [lines.get(o, (o, True)) for o in general if o not in topical]))
    for r in rows:
        if r["module"]:
            if out[-1][0] != heading(r["module"]):
                out.append((heading(r["module"]), []))
            out[-1][1].append(lines[r["name"]])
    return [(heading, group) for heading, group in out if group]


def heading(module):
    """A heading of Noesis' help as --help and the options table show it (HEADINGS)."""
    return HEADINGS.get(module, module)
