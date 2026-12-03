"""docs/options.md (tools/option_status.py) matches the options noesis_py applies: applying
another one means regenerating it."""
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_options_doc_is_up_to_date():
    r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "option_status.py"), "--check"],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr + "\nrun: python3 tools/option_status.py"


def test_every_applied_option_is_one_of_noesis():
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    import option_status
    from openoesis import builtin_options

    names = {o["name"] for o in json.load(open(os.path.join(ROOT, "docs", "noesis_options.json")))}
    applied = set(builtin_options.options())
    assert applied - names <= set(option_status.UNDOCUMENTED), applied - names
