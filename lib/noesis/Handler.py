class Handler:
    """A file type registered with noesis.register(name, ext); noesis.register returns its
    index in noesis.plugins (an int handle, as in Noesis)."""

    def __init__(self, name, format, handle=None):
        self.handle = handle
        self.name = name
        self.format = format
        # "ext" may hold several ';'-separated extensions, e.g. ".dds;.ddsx"
        self.extensions = [e.strip().lower() for e in format.split(";") if e.strip()]
        self.checkType = None
        self.loadModel = None
        self.extractArc = None
        self.loadRGBA = None
        self.writeModel = None
        self.writeRGBA = None
        self.writeAnim = None
        self.options = []
        self.exportOptions = None  # noesis.setTypeExportOptions
        self.sharedModelFlags = 0  # noesis.setTypeSharedModelFlags

    def addOption(self, option, description, flags):
        self.options.append(Option(self.handle, option, description, flags))

    @property
    def typeCheck(self):
        return self.checkType

    @typeCheck.setter
    def typeCheck(self, function):
        self.checkType = function

    def claims(self, path):
        lower = path.lower()
        return any(lower.endswith(ext) for ext in self.extensions)

    def __repr__(self):
        return self.name


class Option:
    """An option registered with noesis.addOption (given on the command line as -name [arg])."""

    def __init__(self, handle, name, description, flags):
        self.handle = handle
        self.name = name
        self.description = description
        self.flags = flags


class Tool:
    """A tool registered with noesis.registerTool."""

    def __init__(self, handle, name, method, helpText):
        self.handle = handle
        self.name = name
        self.method = method
        self.helpText = helpText
        self.flags = 0
        self.checked = 0
        self.subMenuName = None
        self.visibleCallback = None
