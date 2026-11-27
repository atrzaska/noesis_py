import glob
import rapi
import os
import sys
from os.path import dirname, basename, isfile
from noesis import plugins
from importlib import import_module
from NoesisViewer import NoesisViewer, PreviewFile
import NoesisPreviewOptions

# Your own/third-party plugins (gitignored folder) first, so they win over
# bundled plugins claiming the same files, then the bundled ones. Like Noesis'
# plugins/python, both folders are on sys.path so plugins can import helper
# modules/packages that live next to them.
PLUGIN_DIRS = ["noesis_plugins", "plugins"]


USAGE = """Usage: noesis [options] <file1> <file2> ...
  --screenshot OUT.png  render one frame, save it and quit
  --background R,G,B    background colour (0..1 each; default black)
  --exposure X          brightness multiplier (default 1)"""


def parseArgs(args):
    """(files, viewer options) from the command line."""
    files, options = [], {}
    i = 0
    while i < len(args):
        arg = args[i]
        if arg in ("--screenshot", "--background", "--exposure") and i + 1 < len(args):
            value = args[i + 1]
            if arg == "--background":
                value = tuple(float(c) for c in value.split(","))[:3]
            elif arg == "--exposure":
                value = float(value)
            options[arg[2:]] = value
            i += 2
            continue
        files.append(arg)
        i += 1
    return files, options


class NoesisApplication:
    def __init__(self):
        self.models = []
        self.files = []  # PreviewFile per loaded file

    def run(self):
        for plugin in self.plugins():
            plugin.registerNoesisTypes()

        files, options = parseArgs(sys.argv[1:])
        if not files:
            print(USAGE)
            return

        for file in files:
            self.loadFile(file)

        NoesisViewer(self.files, **options).call()

    # private

    def loadFile(self, file):
        filename, file_extension = os.path.splitext(file)
        extension = file_extension.lower()
        handlers = [x for x in plugins if x.loadModel and extension in
                    [f.strip().lower() for f in x.format.split(";")]]

        if not handlers:
            print("File format not supported")
            return

        with open(file, "rb") as f:
            data = f.read()

        rapi.setLastCheckedName(file)
        for handler in handlers:
            # Like Noesis, the first handler whose type check accepts the data wins.
            if handler.checkType is None or handler.checkType(data):
                print("Loading %s with '%s'" % (file, handler.name))
                # each file is its own preview load: the engine clears the per-load preview
                # options before the plugin runs and consumes the one-shots after it
                NoesisPreviewOptions.resetForPreview(rapi.previewOptions)
                models = []
                try:
                    handler.loadModel(data, models)
                finally:
                    options = NoesisPreviewOptions.PreviewOptions.afterLoad(rapi.previewOptions)
                self.models.extend(models)
                self.files.append(PreviewFile(file, models, options))
                return

        print("No plugin accepted " + file)

    def plugins(self):
        here = dirname(os.path.abspath(__file__))
        modules = []
        for folder in PLUGIN_DIRS:
            path = os.path.join(here, folder)
            if not os.path.isdir(path):
                continue
            if path not in sys.path:
                sys.path.insert(0, path)
            for f in sorted(glob.glob(os.path.join(path, "fmt_*.py"))):
                modules.append(basename(f)[:-3])
        # modules are importable by bare name now that their folders are on sys.path
        return map(import_module, modules)


if __name__ == "__main__":
    NoesisApplication().run()
