"""-logfile and -nopause (lib/openoesis/sessionopts.py, as openoesis' tests/test_sessionopts.py;
noesis_py applies the options once, in NoesisApplication.run, where openoesis' host.applyOptions
is used here)."""
import sys

from NoesisApplication import parseOptions
from openoesis import sessionopts


def applyOptions(state, tokens):
    """As openoesis' host.applyOptions: the options replace the invoked ones, then -logfile
    starts (NoesisApplication.run's order)."""
    options, errors = parseOptions(list(tokens))
    state.invokedOptions.clear()
    state.invokedOptions.update(options)
    sessionopts.start()
    return errors


def test_logfile_copies_the_output(clean_state, tmp_path, capsys):
    log = tmp_path / "log.txt"
    log.write_text("old")
    try:
        assert applyOptions(clean_state, ["-logfile", str(log), "-nopause"]) == []
        print("Writing 'x.png'.")
        sys.stdout.write("more\n")
        # the options replaced without -logfile: the file is closed
        assert applyOptions(clean_state, []) == []
        print("not logged")
    finally:
        sessionopts.stop()
    assert log.read_text() == "Writing 'x.png'.\nmore\n"
    assert "not logged" in capsys.readouterr().out


def test_unwritable_logfile_is_ignored(clean_state, tmp_path):
    try:
        assert applyOptions(clean_state, ["-logfile", str(tmp_path / "missing" / "log.txt")]) == []
        print("still printed")
    finally:
        sessionopts.stop()
    assert parseOptions(["-logfile"])[1] == ["option -logfile needs an argument"]
