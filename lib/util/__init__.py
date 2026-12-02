import os

def logNotImplementedMethod(name, args):
    if os.getenv('DEBUG') == 'true':
        print("Not implemented method called: " + name, args)

def notImplemented(name, reason):
    """A stand-in for an official API function left out on purpose (openoesis' stubs from
    spec/unimplemented.json): `name` is the qualified name ("rapi.imageTileAMDR600"); calling
    it raises RuntimeError("<name> is not implemented in noesis_py (<reason>)")."""
    message = "%s is not implemented in noesis_py (%s)" % (name, reason)

    def stub(*args, **kwargs):
        raise RuntimeError(message)

    stub.__name__ = stub.__qualname__ = name.rsplit(".", 1)[-1]
    stub.__doc__ = "NOT IMPLEMENTED in noesis_py: %s." % reason
    stub.__noesis_stub__ = True
    return stub


def last(arr):
    return arr[-1] if len(arr) > 0 else None

def dump(path, data):
    handle = open(path, 'wb')
    handle.write(data)
    handle.close()

