"""pytest setup: make the plugin-visible `noesis`/`rapi`/`inc_noesis` modules importable the
way bin/noesis does (lib/ on sys.path), so tests can `import noesis, rapi, inc_noesis` like a
plugin, and the bundled plugins (lib/plugins, e.g. `import fmt_stl`). Vendored dependencies
(numpy, ...) come from ./pip via PYTHONPATH (bin/test sets it)."""
import os
import sys

import pytest

TESTS = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TESTS)
LIB = os.path.join(REPO, "lib")
PLUGINS = os.path.join(LIB, "plugins")
PIP = os.path.join(REPO, "pip")

for path in (TESTS, LIB):
    if path not in sys.path:
        sys.path.insert(0, path)
if PLUGINS not in sys.path:
    sys.path.append(PLUGINS)
if os.path.isdir(PIP) and PIP not in sys.path:
    sys.path.append(PIP)


@pytest.fixture
def rpg():
    """A fresh active rpgeo context."""
    import rapi

    return rapi.rpgCreateContext()


@pytest.fixture
def clean_state():
    """Run with no registered handlers/tools and restore the global state afterwards."""
    import noesis
    import rapi

    state = noesis.this
    saved = (list(state.plugins), list(state.tools), dict(state.invokedOptions), rapi.this.outputName)
    state.plugins.clear()
    state.tools.clear()
    state.invokedOptions.clear()
    rapi.this.outputName = None
    yield state
    state.plugins[:], state.tools[:] = saved[0], saved[1]
    state.invokedOptions.clear()
    state.invokedOptions.update(saved[2])
    rapi.this.outputName = saved[3]


# the bundled plugins for image types Noesis reads and writes natively (the rest are built in:
# util/textures.py)
IMAGE_PLUGINS = ("fmt_dds",)


def registerImagePlugins():
    """Register the bundled image plugins, as start-up does after the user's plugins."""
    import importlib

    for name in IMAGE_PLUGINS:
        importlib.import_module(name).registerNoesisTypes()


@pytest.fixture
def image_plugins(clean_state):
    """clean_state with the bundled image plugins (DDS)."""
    registerImagePlugins()
    return clean_state
