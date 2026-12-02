"""Serial ports behind noesis.com*: POSIX termios implementation (macOS, Linux). Windows has no
termios; there comGetPortPaths returns no ports and comOpenPort fails."""
import glob
import os
import sys

try:
    import termios
except ImportError:  # Windows
    termios = None

PATTERNS = ("/dev/cu.*", "/dev/ttyUSB*", "/dev/ttyACM*", "/dev/ttyS*")
_ports = {}
_next = 0

PARITY = {0: 0, 1: "odd", 2: "even"}  # Win32 NOPARITY/ODDPARITY/EVENPARITY


def portPaths():
    if termios is None:
        return []
    paths = sorted({p for pattern in PATTERNS for p in glob.glob(pattern)})
    return list(enumerate(paths))


def _baudConstant(rate):
    return getattr(termios, "B%d" % rate, None)


def open(index):
    global _next
    paths = dict(portPaths())
    if index not in paths:
        return -1
    try:
        fd = os.open(paths[index], os.O_RDWR | os.O_NOCTTY)
    except OSError:
        return -1
    attrs = termios.tcgetattr(fd)
    attrs[0] = 0  # iflag: raw
    attrs[1] = 0  # oflag
    attrs[3] = 0  # lflag
    attrs[2] |= termios.CREAD | termios.CLOCAL
    termios.tcsetattr(fd, termios.TCSANOW, attrs)
    handle = _next
    _next += 1
    _ports[handle] = {"fd": fd, "timeouts": (0, 0, 0, 0, 0)}
    return handle


def _port(handle):
    port = _ports.get(handle)
    if port is None:
        raise RuntimeError("Invalid port handle.")
    return port


def close(handle):
    port = _ports.pop(handle, None)
    if port:
        os.close(port["fd"])


def getInfo(handle):
    attrs = termios.tcgetattr(_port(handle)["fd"])
    speed = attrs[5]
    rate = next((int(n[1:]) for n in dir(termios) if n.startswith("B") and n[1:].isdigit()
                 and getattr(termios, n) == speed), 0)
    size = {termios.CS5: 5, termios.CS6: 6, termios.CS7: 7, termios.CS8: 8}[attrs[2] & termios.CSIZE]
    parity = 0 if not attrs[2] & termios.PARENB else (1 if attrs[2] & termios.PARODD else 2)
    stop = 2 if attrs[2] & termios.CSTOPB else 0  # Win32 ONESTOPBIT=0, TWOSTOPBITS=2
    return (rate, size, parity, stop)


def setInfo(handle, rate, size, parity, stop):
    fd = _port(handle)["fd"]
    attrs = termios.tcgetattr(fd)
    baud = _baudConstant(rate)
    if baud is not None:
        attrs[4] = attrs[5] = baud
    attrs[2] &= ~(termios.CSIZE | termios.PARENB | termios.PARODD | termios.CSTOPB)
    attrs[2] |= {5: termios.CS5, 6: termios.CS6, 7: termios.CS7}.get(size, termios.CS8)
    if parity in (1, 2):
        attrs[2] |= termios.PARENB | (termios.PARODD if parity == 1 else 0)
    if stop == 2:
        attrs[2] |= termios.CSTOPB
    termios.tcsetattr(fd, termios.TCSANOW, attrs)
    return True


def getTimeouts(handle):
    return _port(handle)["timeouts"]


def setTimeouts(handle, *timeouts):
    """Win32 COMMTIMEOUTS mapped onto VMIN/VTIME: the read total timeout (constant, in ms)
    becomes VTIME in tenths of a second."""
    port = _port(handle)
    port["timeouts"] = tuple(timeouts)
    attrs = termios.tcgetattr(port["fd"])
    attrs[6][termios.VMIN] = 0
    attrs[6][termios.VTIME] = min(255, max(0, timeouts[2] // 100))
    termios.tcsetattr(port["fd"], termios.TCSANOW, attrs)
    return True


def read(handle, size):
    try:
        return bytearray(os.read(_port(handle)["fd"], size))
    except BlockingIOError:
        return bytearray()


def write(handle, data):
    return os.write(_port(handle)["fd"], bytes(data))
