import os

def logNotImplementedMethod(name, args):
    if os.getenv('DEBUG') == 'true':
        print("Not implemented method called: " + name, args)

def unimplemented(qualified, reason=None):
    """An API function left out on purpose (openoesis' spec/unimplemented.json): the name
    exists, so plugins import and register fine, but calling it raises RuntimeError with
    openoesis' message (modules.makeStub) instead of returning a wrong result."""
    message = "%s is not implemented in openoesis" % qualified + (" (%s)" % reason if reason else "")

    def stub(*args, **kwargs):
        raise RuntimeError(message)

    stub.__name__ = stub.__qualname__ = qualified.split(".")[-1]
    stub.__doc__ = "NOT IMPLEMENTED%s." % (": " + reason if reason else "")
    stub.__noesis_stub__ = True
    return stub

def last(arr):
    return arr[-1] if len(arr) > 0 else None

def dump(path, data):
    handle = open(path, 'wb')
    handle.write(data)
    handle.close()
