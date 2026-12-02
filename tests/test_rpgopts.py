"""-rpgswaphand / -rpgsanweight (lib/openoesis/rpgopts.py, as openoesis' tests/test_rpgopts.py;
noesis.dll 180007a70): every rpgeo context starts with RPGOPT_SWAPHANDEDNESS /
RPGOPT_SANITIZEWEIGHTS on."""
import struct

import noesis
import rapi
from NoesisApplication import parseOptions
from openoesis import model


def test_options_force_the_flags_on_new_and_reset_contexts(clean_state):
    rapi.rpgCreateContext()
    assert rapi.rpgGetOption(noesis.RPGOPT_SWAPHANDEDNESS) == 0
    assert rapi.rpgGetOption(noesis.RPGOPT_SANITIZEWEIGHTS) == 0
    options, errors = parseOptions(["-rpgswaphand", "-rpgsanweight"])
    assert not errors
    clean_state.invokedOptions.update(options)
    rapi.rpgCreateContext()
    assert rapi.rpgGetOption(noesis.RPGOPT_SWAPHANDEDNESS) == 1
    assert rapi.rpgGetOption(noesis.RPGOPT_SANITIZEWEIGHTS) == 1
    # a plugin may clear them; rpgReset sets them again
    rapi.rpgSetOption(noesis.RPGOPT_SWAPHANDEDNESS, 0)
    assert rapi.rpgGetOption(noesis.RPGOPT_SWAPHANDEDNESS) == 0
    rapi.rpgReset()
    assert rapi.rpgGetOption(noesis.RPGOPT_SWAPHANDEDNESS) == 1
    del clean_state.invokedOptions["-rpgsanweight"]
    rapi.rpgReset()
    assert rapi.rpgGetOption(noesis.RPGOPT_SANITIZEWEIGHTS) == 0
    assert rapi.rpgGetOption(noesis.RPGOPT_SWAPHANDEDNESS) == 1


def test_swap_handedness_reaches_the_model(clean_state):
    clean_state.invokedOptions["-rpgswaphand"] = None
    rapi.rpgCreateContext()
    rapi.rpgBindPositionBuffer(struct.pack("9f", 1, 0, 0, 2, 0, 0, 0, 3, 0), noesis.RPGEODATA_FLOAT, 12)
    rapi.rpgCommitTriangles(None, noesis.RPGEODATA_INT, 3, noesis.RPGEO_TRIANGLE, 1)
    mdl = rapi.rpgConstructModel()
    a = model.meshArrays(mdl.meshes[0])
    assert sorted(a["positions"][:, 0].tolist()) == [-2.0, -1.0, 0.0]
