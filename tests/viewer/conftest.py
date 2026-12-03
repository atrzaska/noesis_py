# The viewer's pure-logic tests: lib/ on sys.path as when the viewer runs from it (the
# vendored dependencies come from PYTHONPATH, ./pip via bin/test).
import os
import sys

LIB = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "lib"))
if LIB not in sys.path:
    sys.path.insert(0, LIB)
