"""pytest setup: make the plugin-visible `noesis`/`rapi`/`inc_noesis` modules importable the
way bin/noesis does (lib/ on sys.path), so tests can `import noesis, rapi, inc_noesis` like a
plugin. Vendored dependencies (numpy, ...) come from ./pip via PYTHONPATH (bin/test sets it)."""
import os
import sys

import pytest

TESTS = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TESTS)
LIB = os.path.join(REPO, "lib")
PIP = os.path.join(REPO, "pip")

for path in (TESTS, LIB):
    if path not in sys.path:
        sys.path.insert(0, path)
if os.path.isdir(PIP) and PIP not in sys.path:
    sys.path.append(PIP)


@pytest.fixture
def rpg():
    """A fresh active rpgeo context."""
    import rapi

    return rapi.rpgCreateContext()
