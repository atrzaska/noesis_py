"""Built-in options with several arguments (-brot <name> # # #) or kept every time they are
given (-brem, -animfilter, ...): NoesisApplication.splitArgs / parseOptions (openoesis'
tests/test_option_parsing.py; its token round trip is the GUI host's, which noesis_py has not)."""
import NoesisApplication as app


def test_parsing_keeps_several_arguments_and_every_use(clean_state):
    tokens = ["a.dae", "-brot", "mid", "-1", "2.5", "30", "-brem", "tip", "-renamebone", "a", "b",
              "-brem", "-x", "-renamebone", "c", "d", "-bmoda"]
    files, options = app.splitArgs(tokens)
    assert files == ["a.dae"]
    parsed, errors = app.parseOptions(options)
    assert errors == []
    assert parsed == {"-brot": [("mid", "-1", "2.5", "30")], "-brem": ["tip", "-x"],
                      "-renamebone": [("a", "b"), ("c", "d")], "-bmoda": None}
    assert app.parseOptions(["-brot", "mid", "1"])[1] == ["option -brot needs 4 arguments"]
