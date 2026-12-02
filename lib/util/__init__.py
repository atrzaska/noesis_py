import os

def logNotImplementedMethod(name, args):
    if os.getenv('DEBUG') == 'true':
        print("Not implemented method called: " + name, args)

def last(arr):
    return arr[-1] if len(arr) > 0 else None

def dump(path, data):
    handle = open(path, 'wb')
    handle.write(data)
    handle.close()

def notImplemented(name, reason):
    """A stub for an official function left out on purpose (openoesis' spec/unimplemented.json):
    raises RuntimeError("<module.name> is not implemented in noesis_py (<reason>)") for any
    arguments, as openoesis' modules.makeStub does."""
    message = "%s is not implemented in noesis_py (%s)" % (name, reason)

    def stub(*args, **kwargs):
        raise RuntimeError(message)

    stub.__name__ = stub.__qualname__ = name.rsplit(".", 1)[-1]
    stub.__doc__ = "NOT IMPLEMENTED in noesis_py: " + reason
    stub.__noesis_stub__ = True
    return stub
