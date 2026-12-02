"""noesis' hardware and UI functions, as openoesis' api/noesis_impl.py has them: serial ports
over POSIX termios (lib/openoesis/serialport.py; Windows has none: no ports, comOpenPort
fails), and for what noesis_py lacks (USB, desktop capture, the VR menu, the debugger) the
failure results Noesis documents."""
from noesis.host import doException


# serial ports (POSIX; see openoesis/serialport.py)

def comGetPortPaths():
    from openoesis import serialport

    return serialport.portPaths()


def comOpenPort(index):
    from openoesis import serialport

    return serialport.open(index)


# Like Noesis, an unknown or closed port handle is not an error: the getters and comRead return
# None, comWrite writes nothing and returns 0, the setters do nothing. The setters return None.

def _comOpen(handle):
    from openoesis import serialport

    return handle in serialport._ports


def comClosePort(handle):
    from openoesis import serialport

    serialport.close(handle)


def comGetInfo(handle):
    from openoesis import serialport

    return serialport.getInfo(handle) if _comOpen(handle) else None


def comSetInfo(handle, rate, size, parity, stop, flags=0):
    from openoesis import serialport

    if _comOpen(handle):
        serialport.setInfo(handle, rate, size, parity, stop)


def comGetTimeouts(handle):
    from openoesis import serialport

    return serialport.getTimeouts(handle) if _comOpen(handle) else None


def comSetTimeouts(handle, interval, multiplier, constant, writeMultiplier, writeConstant):
    from openoesis import serialport

    if _comOpen(handle):
        serialport.setTimeouts(handle, interval, multiplier, constant, writeMultiplier, writeConstant)


def comRead(handle, size):
    from openoesis import serialport

    return serialport.read(handle, size) if _comOpen(handle) else None


def comWrite(handle, data):
    from openoesis import serialport

    if not isinstance(data, (bytes, bytearray)):
        doException("Invalid data.")  # after "Invalid bytes/array type specified."
    return serialport.write(handle, data) if _comOpen(handle) else 0


# hardware and UI that noesis_py does not have: the documented failure results

def usbOpenDevice(interfaceGuid, classGuid):
    return -1  # no USB backend


def _noUsb(*args):
    doException("Invalid device handle.")  # no device can be open


usbCloseDevice = usbSetAltInterface = usbGetEndpointCount = usbGetEndpointInfo = _noUsb
usbWriteEndpoint = usbWriteEndpointId = usbReadEndpoint = usbReadEndpointId = _noUsb
usbControlTransfer = usbSetEndpointTimeout = usbSetEndpointTimeoutId = _noUsb


def desktopCapStart(mode, delay, quality, shift):
    return False


def desktopCapEnd():
    pass


def desktopCapGetOldestBuffer():
    return None


def desktopCapClearOldestBuffer():
    pass


def desktopCapClearOldestBufferIfAvailable(minimum):
    pass


def desktopCapAvailableBufferCount():
    return 0


_vrItems = []


def registerVrMenuItem(name, method):
    _vrItems.append((name, method))
    return len(_vrItems) - 1


def enterCustomVrMenuState(countMethod, nameMethod, usedMethod):
    pass


def setCustomVrMenuItem(index):
    pass


_debuggerCallbacks = []


def registerDebuggerDataHandler(title, method):
    _debuggerCallbacks.append((title, method))
    return len(_debuggerCallbacks) - 1


def registerDebuggerTickCallback(method):
    _debuggerCallbacks.append((None, method))
    return len(_debuggerCallbacks) - 1


def debuggerReadData(address, size):
    return None  # no debugger attached


def debuggerWriteData(address, data):
    return False
