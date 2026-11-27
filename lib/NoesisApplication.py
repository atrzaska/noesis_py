import glob
import os
import sys
from os.path import basename
from importlib import import_module

import noesis
import rapi

# Your own/third-party plugins (gitignored folder) first, so they win over
# bundled plugins claiming the same files, then the bundled ones. Like Noesis'
# plugins/python, both folders are on sys.path so plugins can import helper
# modules/packages that live next to them.
PLUGIN_DIRS = ["noesis_plugins", "plugins"]

USAGE = "Usage: noesis <file1> <file2> ... [-option [arg] ...]"


def optionArgs():
    """{option name: whether it takes an argument} of the options plugins registered with
    noesis.addOption. Needs the plugins loaded."""
    return dict(noesis.host.options())


def splitArgs(tokens):
    """Split command-line tokens into (files, option tokens), keeping their order: a token
    starting with '-' is an option, and the token after an option that takes an argument is
    its argument (even if it starts with '-'). Unknown options are kept (parseOptions reports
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
        if wantsArg.get(t) and i < len(tokens):
            options.append(tokens[i])
            i += 1
    return files, options


def parseOptions(tokens):
    """Option tokens (-name [arg] ...) as ({name: arg or None}, errors); unknown options and a
    missing argument are errors ("unknown option -x", "option -x needs an argument")."""
    wantsArg = optionArgs()
    options, errors, i = {}, [], 0
    while i < len(tokens):
        name = tokens[i]
        i += 1
        if name not in wantsArg:
            errors.append("unknown option " + name)
        elif not wantsArg[name]:
            options[name] = None
        elif i >= len(tokens):
            errors.append("option %s needs an argument" % name)
        else:
            options[name] = tokens[i]
            i += 1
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
        self.models = []

    def run(self, argv=None):
        argv = sys.argv[1:] if argv is None else argv
        noesis.this.application = self
        for plugin in self.plugins():
            plugin.registerNoesisTypes()

        files, optionTokens = splitArgs(argv)
        options, errors = parseOptions(optionTokens)
        for error in errors:
            print(error)
        if errors or not files:
            print(USAGE)
            self.printOptions()
            return 1
        noesis.this.invokedOptions.clear()
        noesis.this.invokedOptions.update(options)

        for file in files:
            self.loadFile(file)

        from NoesisViewer import NoesisViewer
        NoesisViewer(self.models).call()
        return 0

    def printOptions(self):
        opts = [(o.name, o.flags, o.description) for h in noesis.plugins for o in h.options]
        if opts:
            print("Plugin options:")
            for name, flags, description in opts:
                arg = " <arg>" if flags & noesis.OPTFLAG_WANTARG else ""
                print("  %s%s  %s" % (name, arg, description))

    def loadFile(self, file):
        """Loads a model file with the first registered handler that accepts it (like Noesis);
        the models go to self.models. A handler may hand the data to another one with
        rapi.deferToOtherHandler, from its type check or its load callback. Returns the
        handler, or None."""
        handlers = [h for h in noesis.host.handlersFor(file) if h.loadModel]
        if not handlers:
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
            models = []
            ok = handler.loadModel(current, models)
            target, deferredData = takeDeferral(handler, current)
            if target is not handler and target is not None and target.loadModel is not None:
                handler, ok = target, target.loadModel(deferredData, models)
            if not ok and not models:  # Noesis wants 1; tolerate plugins returning None
                continue
            self.models.extend(models)
            return handler

        print("No plugin accepted " + file)
        return None

    def plugins(self):
        here = os.path.dirname(os.path.abspath(__file__))
        modules = []
        for folder in PLUGIN_DIRS:
            path = os.path.join(here, folder)
            if not os.path.isdir(path):
                continue
            if path not in sys.path:
                sys.path.insert(0, path)
            for f in sorted(glob.glob(os.path.join(path, "fmt_*.py"))):
                name = basename(f)[:-3]
                if name not in modules:
                    modules.append(name)
        # modules are importable by bare name now that their folders are on sys.path
        return map(import_module, modules)


if __name__ == "__main__":
    sys.exit(NoesisApplication().run())
