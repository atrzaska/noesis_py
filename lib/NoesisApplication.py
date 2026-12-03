import glob
import os
import sys
from os.path import basename
from importlib import import_module

import noesis
import rapi
import NoesisPreviewOptions

# Your own/third-party plugins (gitignored folder) first, so they win over
# bundled plugins claiming the same files, then the bundled ones. Like Noesis'
# plugins/python, both folders are on sys.path so plugins can import helper
# modules/packages that live next to them.
PLUGIN_DIRS = ["noesis_plugins", "plugins"]

USAGE = """Usage: noesis <file1> <file2> ... [-option [arg] ...]
       noesis <file> -o <output> [-option [arg] ...]   (convert, no window)
  --plugins DIR         extra plugin folder, searched before lib/noesis_plugins and the
                        bundled lib/plugins (repeatable)
  --help, -h            this help, with the options the plugins registered
  --screenshot OUT.png  render one frame, save it and quit
  --background R,G,B    background colour (0..1 each; default black)
  --exposure X          brightness multiplier (default 1)
  --shadows             start with shadows on (the 2 key; not in Noesis)
  --frame N             start paused at animation frame N (--screenshot renders that frame)"""

# noesis_py's own options: name -> whether it takes an argument
OUTPUT_OPTIONS = {"-o": True, "--output": True}
# the viewer's options (not Noesis'): passed to NoesisViewer, not to plugins
VIEWER_OPTIONS = {"--screenshot": True, "--background": True, "--exposure": True, "--shadows": False, "--frame": True}


def viewerOptions(options):
    """Take the viewer's options out of parsed options, as NoesisViewer keyword arguments."""
    out = {}
    for name in VIEWER_OPTIONS:
        if name not in options:
            continue
        value = options.pop(name)
        if name == "--background":
            value = tuple(float(c) for c in value.split(","))[:3]
        elif name in ("--exposure", "--frame"):
            value = float(value)
        elif name == "--shadows":
            value = True
        out[name[2:]] = value
    return out


def optionArgs():
    """{option name: how many argument tokens it takes} of noesis_py's options, the Noesis
    built-in ones noesis_py applies (openoesis/builtin_options.py; -rotate takes 3) and the
    options plugins registered with noesis.addOption (0 or 1). Needs the plugins loaded."""
    from openoesis import builtin_options

    out = {o: int(n) for o, n in OUTPUT_OPTIONS.items()}
    out.update({o: int(n) for o, n in VIEWER_OPTIONS.items()})
    out.update({o: int(n) for o, n in builtin_options.options().items()})
    out.update({o: int(bool(n)) for o, n in noesis.host.options()})
    return out


def takeAppArgs(tokens):
    """Take the options handled before the plugins load out of the command line: --plugins DIR
    (repeatable) and --help / -h. Returns (the other tokens, plugin folders, help wanted)."""
    rest, folders, wantHelp, i = [], [], False, 0
    while i < len(tokens):
        t = tokens[i]
        i += 1
        if t == "--plugins" and i < len(tokens):
            folders.append(os.path.abspath(os.path.expanduser(tokens[i])))
            i += 1
        elif t in ("--help", "-h"):
            wantHelp = True
        else:
            rest.append(t)
    return rest, folders, wantHelp


def splitArgs(tokens):
    """Split command-line tokens into (files, option tokens), keeping their order: a token
    starting with '-' is an option, and the tokens after an option that takes arguments are
    its arguments (even if they start with '-'). Unknown options are kept (parseOptions reports
    them)."""
    wantsArg = optionArgs()
    files, options, i = [], [], 0
    while i < len(tokens):
        t = tokens[i]
        i += 1
        if len(t) < 2 or t[0] != "-":
            files.append(t)
            continue
        options.append(t)
        n = min(wantsArg.get(t, 0), len(tokens) - i)
        options += tokens[i:i + n]
        i += n
    return files, options


def parseOptions(tokens):
    """Option tokens (-name [arg ...] ...) as ({name: value}, errors); unknown options and
    missing arguments are errors ("unknown option -x", "option -x needs an argument"). The
    value is None without an argument, the argument, or a tuple of them for an option taking
    several (-rotate). Built-in options Noesis keeps every use of (builtin_options.repeatable(),
    e.g. -brem, -animfilter) get a list of the values in command-line order; any other option
    given twice keeps the last. As openoesis' app.parseOptions."""
    from openoesis import builtin_options

    wantsArg = optionArgs()
    repeat = builtin_options.repeatable()
    options, errors, i = {}, [], 0
    while i < len(tokens):
        name = tokens[i]
        i += 1
        if name not in wantsArg:
            errors.append("unknown option " + name)
            continue
        n = wantsArg[name]
        if i + n > len(tokens):
            errors.append("option %s needs %s" % (name, "an argument" if n == 1 else "%d arguments" % n))
            i = len(tokens)
            continue
        value = None if n == 0 else tokens[i] if n == 1 else tuple(tokens[i:i + n])
        i += n
        if name in repeat:
            options.setdefault(name, []).append(value)
        else:
            options[name] = value
    return options, errors


def takeDeferral(handler, data):
    """(handler, data) to continue with after a callback that may have called
    rapi.deferToOtherHandler."""
    deferred, rapi.this.deferral = rapi.this.deferral, None
    if deferred is None:
        return handler, data
    name, newData = deferred
    other = next((h for h in noesis.plugins if h.name == name), None)
    return other, (data if newData is None else newData)


class NoesisApplication:
    def __init__(self):
        self.pluginFolders = []  # --plugins folders, searched first
        self.models = []
        self.textures = []
        self.files = []  # NoesisPreviewOptions.PreviewFile per loaded file (the viewer's)

    def run(self, argv=None):
        argv = sys.argv[1:] if argv is None else argv
        argv, self.pluginFolders, wantHelp = takeAppArgs(argv)
        for folder in self.pluginFolders:
            if not os.path.isdir(folder):
                print("plugin folder not found: " + folder)
        noesis.this.application = self
        for plugin in self.plugins():
            plugin.registerNoesisTypes()
        if wantHelp:
            print(USAGE)
            self.printOptions()
            return 0

        files, optionTokens = splitArgs(argv)
        options, errors = parseOptions(optionTokens)
        for error in errors:
            print(error)
        if errors or not files:
            print(USAGE)
            self.printOptions()
            return 1
        output = options.pop("-o", None) or options.pop("--output", None)
        options.pop("--output", None)
        viewer = viewerOptions(options)
        noesis.this.invokedOptions.clear()
        noesis.this.invokedOptions.update(options)
        # -logfile: the output goes to the file too (openoesis.sessionopts)
        from openoesis import sessionopts
        sessionopts.start()

        if output is not None:
            return self.convert(files, output)

        # what plugins and the viewer print shows in the preview too (the log overlay)
        import NoesisOverlay
        NoesisOverlay.captureOutput()
        for file in files:
            self.loadFile(file)

        from NoesisViewer import NoesisViewer
        NoesisViewer(self.files, **viewer).call()
        return 0

    def convert(self, files, output):
        """Load each file and write it to `output` (Noesis' export); exit status 1 when a file
        could not be loaded or written. With several input files the output names get the
        input's index."""
        import exporter

        failed = False
        stem, ext = os.path.splitext(output)
        for i, file in enumerate(files):
            self.models, self.textures = [], []
            if not self.loadFile(file, images=True, preview=False):
                failed = True
                continue
            path = output if len(files) == 1 else "%s%d%s" % (stem, i, ext)
            message, ok = exporter.exportFile(self.models, self.textures, path)
            print(message)
            failed |= not ok
        return 1 if failed else 0

    def printOptions(self):
        from openoesis import builtin_options

        print("Noesis options (Noesis' help; docs/options.md says where each applies):")
        for heading, lines in builtin_options.helpLines():
            if heading:
                print(" %s:" % heading)
            for line, applied in lines:
                print("  " + line + ("" if applied else "  [not implemented]"))
        opts = [(o.name, o.flags, o.description) for h in noesis.plugins for o in h.options]
        if opts:
            print("Plugin options:")
            for name, flags, description in opts:
                arg = " <arg>" if flags & noesis.OPTFLAG_WANTARG else ""
                print("  %s%s  %s" % (name, arg, description))

    def loadFile(self, file, images=False, preview=True):
        """Loads a model file with the first registered handler that accepts it (like Noesis);
        the models go to self.models. A handler may hand the data to another one with
        rapi.deferToOtherHandler, from its type check or its load callback. With `images`, an
        image file no model handler takes is loaded into self.textures (image handlers, else
        the built-in readers). Returns the handler (True for a built-in image reader), or
        None. `preview`: a load for the viewer (False for a conversion)."""
        handlers = [h for h in noesis.host.handlersFor(file) if h.loadModel]
        if not handlers and not images:
            print("File format not supported")
            return None

        with open(file, "rb") as f:
            data = f.read()

        path = os.path.abspath(file)
        rapi.setLastCheckedName(path)
        rapi.this.inputName = path
        for handler in handlers:
            # Like Noesis, the first handler whose type check accepts the data wins.
            rapi.this.deferral = None
            accepted = handler.checkType is None or handler.checkType(data)
            handler, current = takeDeferral(handler, data)
            if handler is None or not accepted or handler.loadModel is None:
                continue
            print("Loading %s with '%s'" % (file, handler.name))
            # each file is its own preview load: the engine clears the per-load preview
            # options before the plugin runs and consumes the one-shots after it
            NoesisPreviewOptions.resetForPreview(rapi.previewOptions)
            models = []
            try:
                ok = handler.loadModel(current, models)
                target, deferredData = takeDeferral(handler, current)
                if target is not handler and target is not None and target.loadModel is not None:
                    handler, ok = target, target.loadModel(deferredData, models)
            finally:
                options = NoesisPreviewOptions.PreviewOptions.afterLoad(rapi.previewOptions)
            if not ok and not models:  # Noesis wants 1; tolerate plugins returning None
                continue
            if preview:
                # noesis_py: -smoothnorm smooths the preview too (Noesis smooths only exports,
                # in the model pass: exporter.exportModels / openoesis.exportpass)
                from openoesis import smoothnorm
                smoothnorm.apply(models, sys.stdout.write)
            self.models.extend(models)
            self.files.append(NoesisPreviewOptions.PreviewFile(file, models, options))
            return handler

        if images:
            from util import textures
            texture = textures.loadFile(file)
            if texture is not None:
                print("Loaded image %s (%dx%d)" % (file, texture.width, texture.height))
                self.textures.append(texture)
                return True
        print("No plugin accepted " + file)
        return None

    def pluginDirs(self):
        """The plugin folders in search order: --plugins folders, then lib/noesis_plugins, then
        the bundled lib/plugins (the existing ones)."""
        here = os.path.dirname(os.path.abspath(__file__))
        dirs = list(self.pluginFolders) + [os.path.join(here, folder) for folder in PLUGIN_DIRS]
        return [d for d in dirs if os.path.isdir(d)]

    def plugins(self):
        modules = []
        for i, path in enumerate(self.pluginDirs()):
            # earlier folders first on sys.path, so their modules win a name clash
            if path in sys.path:
                sys.path.remove(path)
            sys.path.insert(i, path)
            for f in sorted(glob.glob(os.path.join(path, "fmt_*.py"))):
                name = basename(f)[:-3]
                if name not in modules:
                    modules.append(name)
        # modules are importable by bare name now that their folders are on sys.path
        return map(import_module, modules)


if __name__ == "__main__":
    sys.exit(NoesisApplication().run())
