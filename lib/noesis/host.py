"""noesis module functions of the host: registration, logging, command-line options, tools,
prompts, paths, module instances and the Windows-UI fallbacks (ported from openoesis'
api/noesis_impl.py; handles, return types and error messages follow NoesisPython.dll)."""
import os
import struct
import sys

from noesis.Handler import Handler, Tool


def _noesis():
    return sys.modules["noesis"]


def _state():
    return _noesis().this


# logging

def logOutput(text):
    sys.stdout.write(text)


def logError(text):
    sys.stderr.write(text)


def logFlush():
    sys.stdout.flush()
    sys.stderr.flush()


def logPopup():
    pass  # Noesis opens its log window; output already goes to the terminal


def doException(text):
    raise RuntimeError(text)


# handlers

def register(name, ext):
    plugins = _state().plugins
    handler = Handler(name, ext, len(plugins))
    plugins.append(handler)
    return handler.handle


def handler(handle):
    """The Handler for a register() handle (Handler objects are accepted too)."""
    plugins = _state().plugins
    if isinstance(handle, Handler):
        return handle
    if isinstance(handle, bool) or not isinstance(handle, int) or not 0 <= handle < len(plugins):
        doException("Invalid handle.")
    return plugins[handle]


def handlersFor(path):
    """Registered handlers claiming the file's extension, in registration order."""
    return [h for h in _state().plugins if h.claims(path)]


def setHandlerTypeCheck(handle, function):
    handler(handle).checkType = function


def setHandlerLoadModel(handle, function):
    handler(handle).loadModel = function


def setHandlerWriteModel(handle, function):
    handler(handle).writeModel = function


def setHandlerWriteAnim(handle, function):
    handler(handle).writeAnim = function


def setHandlerLoadRGBA(handle, function):
    handler(handle).loadRGBA = function


def setHandlerWriteRGBA(handle, function):
    handler(handle).writeRGBA = function


def setHandlerExtractArc(handle, function):
    handler(handle).extractArc = function


def setTypeExportOptions(handle, options):
    handler(handle).exportOptions = options


def setTypeSharedModelFlags(handle, flags):
    handler(handle).sharedModelFlags = flags


def disableFormatByDescription(description):
    _state().plugins[:] = [h for h in _state().plugins if h.name != description]


def getFormatExtensionFlags(ext):
    noesis = _noesis()
    flags = 0
    for h in handlersFor("x" + ext):
        if h.extractArc:
            flags |= noesis.NFORMATFLAG_ARCREAD
        if h.loadRGBA:
            flags |= noesis.NFORMATFLAG_IMGREAD
        if h.writeRGBA:
            flags |= noesis.NFORMATFLAG_IMGWRITE
        if h.loadModel:
            flags |= noesis.NFORMATFLAG_MODELREAD
        if h.writeModel:
            flags |= noesis.NFORMATFLAG_MODELWRITE
        if h.writeAnim:
            flags |= noesis.NFORMATFLAG_ANIMWRITE
    return flags


def isSupportedFileExtension(path):
    return bool(handlersFor(path))


def fileIsLoadable(path):
    if not os.path.isfile(path):
        return False
    with open(path, "rb") as f:
        data = f.read()
    for h in handlersFor(path):
        if (h.loadModel or h.loadRGBA) and (h.checkType is None or h.checkType(data)):
            return True
    return False


# options (given on the command line as -name [arg]); Noesis keys options by their lowercased
# name and lowercases the name it looks up

def addOption(handle, name, description, flags):
    handler(handle).addOption(name, description, flags)
    # returns None, like Noesis


def options():
    """Every registered option as (name, takes an argument)."""
    noesis = _noesis()
    return [(o.name, bool(o.flags & noesis.OPTFLAG_WANTARG)) for h in _state().plugins for o in h.options]


def _option(name):
    lower = name.lower()
    return next((o for o, _ in options() if o.lower() == lower), None)


def _invocation(name):
    """(True, argument) if the option was given, else (False, None)."""
    lower = name.lower()
    for invoked, arg in _state().invokedOptions.items():
        if invoked.lower() == lower:
            return True, arg
    return False, None


def optWasInvoked(name):
    return 1 if _invocation(name)[0] else 0


def optGetArg(name):
    """The option's argument string ("" when it has none or was not given)."""
    if _option(name) is None:
        doException("Option does not exist.")
    arg = _invocation(name)[1]
    return "" if arg is None else arg


# tools

def registerTool(name, method, helpText=None):
    tools = _state().tools
    tool = Tool(len(tools), name, method, helpText)
    tools.append(tool)
    return tool.handle


def _tool(handle):
    tools = _state().tools
    if isinstance(handle, bool) or not isinstance(handle, int) or not 0 <= handle < len(tools):
        doException("Invalid tool handle.")
    return tools[handle]


def checkToolMenuItem(handle, checked):
    _tool(handle).checked = checked


def setToolFlags(handle, flags):
    _tool(handle).flags = flags


def getToolFlags(handle):
    return _tool(handle).flags


def setToolSubMenuName(handle, name):
    _tool(handle).subMenuName = name


def setToolVisibleCallback(handle, callback):
    _tool(handle).visibleCallback = callback


def registerCleanupFunction(function):
    functions = _state().cleanupFunctions
    functions.append(function)
    return len(functions) - 1


# environment

def _lastChecked():
    import rapi
    return rapi.this.lastCheckedName


def getMainPath():
    return os.path.abspath(sys.argv[0])


def getOpenPreviewFile():
    return _lastChecked() or None


def getSelectedFile():
    return _state().selectedFile or _lastChecked() or None


def getSelectedDirectory():
    selected = getSelectedFile()
    if selected and os.path.isdir(selected):
        return selected
    return os.path.dirname(selected) if selected else None


def setSelectedDirectory(path):
    _state().selectedFile = path


def _libDir():
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def getScenesPath():
    return os.path.join(_libDir(), "scenes") + os.sep


def getPluginsPath():
    return os.path.join(_libDir(), "plugins") + os.sep


def getAPIVersion():
    return _noesis().NOESIS_PLUGINAPI_VERSION


def getWindowHandle():
    return None  # no native main window


def userPrompt(valueType, title="", prompt="", defaultValue=None, validationHandler=None):
    """Console stand-in for Noesis' prompt dialog. Returns None on cancel (EOF); answers with
    the default when stdin is not interactive."""
    noesis = _noesis()
    if not 1 <= valueType <= 15:
        doException("noesis.userPrompt called with invalid data type")
    if not sys.stdin or not sys.stdin.isatty():
        answer = defaultValue
    else:
        while True:
            try:
                answer = input("%s: %s [%s] " % (title, prompt, "" if defaultValue is None else defaultValue))
            except EOFError:
                return None
            if answer == "":
                answer = defaultValue
            if validationHandler is not None and answer is not None:
                error = validationHandler(answer)
                if error:
                    print(error)
                    continue
            break
    if answer is None:
        return None
    try:
        if valueType == noesis.NOEUSERVAL_INT:
            return int(answer)
        if valueType == noesis.NOEUSERVAL_FLOAT:
            # the dialog hands back a C float
            return struct.unpack("f", struct.pack("f", float(answer)))[0]
        if valueType == noesis.NOEUSERVAL_BOOL:
            return str(answer).lower() in ("1", "true", "yes", "y")
    except ValueError:
        return None
    if valueType > noesis.NOEUSERVAL_SAVEFILEPATH:
        doException("noesis.userPrompt called with unsupported value type.")
    return answer


def messagePrompt(message):
    print(message)


def pumpModalStatus(message, duration):
    sys.stderr.write(message + "\n")


def clearModalStatus():
    pass


def openFile(path):
    """Loads the file with the registered plugins (into the application's model list when one
    is running)."""
    app = _state().application
    if app is not None:
        return bool(app.loadFile(path))
    return False


def openAndRemoveTempFile(path):
    try:
        return openFile(path)
    finally:
        if os.path.isfile(path):
            os.remove(path)


# images

def loadImageRGBA(path):
    from util import textures
    return textures.loadFile(path)


def saveImageRGBA(path, texture):
    from util import textures
    return textures.saveTexture(path, texture)


def saveImageFromTexture(path, texture, options=None):
    """As openoesis: saveImageRGBA (the options string is not used)."""
    return saveImageRGBA(path, texture)


# no-ops: things that only make sense in Noesis' Windows UI

def nativeYield():
    pass


def getResourceHandle(index):
    return None


def isPreviewModuleRAPIValid():
    return 0


def setPreviewModuleRAPI():
    doException("There is no active preview module.")


def openDataViewer():
    return False


def closeDataViewer():
    pass


def getDataViewerSetting(name):
    return None


def setDataViewerSetting(name, value):
    return False
