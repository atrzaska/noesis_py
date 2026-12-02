"""-rpgswaphand, -rpgsanweight: force RPGOPT_SWAPHANDEDNESS / RPGOPT_SANITIZEWEIGHTS in rpgeo
(as openoesis' python/openoesis/rpgopts.py).

The engine's rpgeo context reset (noesis.dll 180007a70, run by rpgCreateContext through
18000f460 and by rpgReset through 180007da0) clears the context's options (+0x2ed) and then
sets RPGOPT_SANITIZEWEIGHTS (0x1000) with -rpgsanweight (0xe48) and ORs in
RPGOPT_SWAPHANDEDNESS (0x20) with -rpgswaphand (0xe49). So every model a plugin builds with
rpgeo starts with them on, for loads, the preview and exports alike, until the plugin clears them
with rpgSetOption.

noesis_py's rpgeo is Python: rapi.Context.rpgContext.reset (the engine's reset, run by both)
starts its options from forcedOptions(). (openoesis wraps its native rpgCreateContext /
rpgReset instead.)
"""
import noesis

OPTIONS = {"-rpgswaphand": False, "-rpgsanweight": False}
NOTES = {o: "on every rpgeo context (rpgCreateContext, rpgReset)" for o in OPTIONS}

RPGOPT_SWAPHANDEDNESS = 0x20
RPGOPT_SANITIZEWEIGHTS = 0x1000


def forcedOptions():
    """The RPGOPT_* bits the invoked options force on a fresh context."""
    invoked = noesis.this.invokedOptions
    out = 0
    if "-rpgsanweight" in invoked:
        out = RPGOPT_SANITIZEWEIGHTS
    if "-rpgswaphand" in invoked:
        out |= RPGOPT_SWAPHANDEDNESS
    return out
