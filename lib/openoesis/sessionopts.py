"""-logfile <path>, -nopause: options of the command-line session.

-logfile (handler noesis.dll 180039e90 -> 1801442d0): opens <path> for writing ("w", closing a
log file opened before) and the engine's print (180144340) writes everything it prints there
too, until the options are cleared (18003d2d0 -> 180144310 closes it). noesis_py copies
sys.stdout to the file (start, when NoesisApplication applies the command line's options;
stop, when they are replaced). A file that can't be opened is ignored, as
in the engine.

-nopause ("no pause when done", setting 0x1be, read by nothing in noesis.dll): Noesis' console
waits for a key when a command-line run ends; noesis_py never does, so it is accepted and does
nothing.
"""
import sys

import noesis

OPTIONS = {"-logfile": True, "-nopause": False}
NOTES = {"-logfile": "copies the output to the file", "-nopause": "accepted; noesis_py never pauses"}


class _Tee:
    """sys.stdout that also writes to the log file."""

    def __init__(self, stream, file):
        self.stream, self.file = stream, file

    def write(self, text):
        n = self.stream.write(text)
        try:
            self.file.write(text)
            self.file.flush()
        except (OSError, ValueError):
            pass
        return n

    def flush(self):
        self.stream.flush()

    def __getattr__(self, name):
        return getattr(self.stream, name)


_tee = None


def stop():
    """Close the log file (180144310) and restore sys.stdout."""
    global _tee
    if _tee is None:
        return
    if sys.stdout is _tee:
        sys.stdout = _tee.stream
    try:
        _tee.file.close()
    except OSError:
        pass
    _tee = None


def start(opts=None):
    """After the options are applied: log to -logfile's path, if given (1801442d0)."""
    global _tee
    stop()
    opts = noesis.this.invokedOptions if opts is None else opts
    path = opts.get("-logfile")
    if not isinstance(path, str):
        return
    try:
        file = open(path, "w", encoding="utf-8", errors="replace")
    except OSError:
        return
    _tee = _Tee(sys.stdout, file)
    sys.stdout = _tee
