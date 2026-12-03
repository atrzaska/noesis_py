"""noesis_py's command line: --plugins folders and --help (lib/NoesisApplication.py)."""
import os

import NoesisApplication as app


def test_take_app_args():
    rest, folders, wantHelp = app.takeAppArgs(["a.pmx", "--plugins", "~/p1", "-pmxvmd", "m.vmd", "--plugins", "/p2", "-h"])
    assert rest == ["a.pmx", "-pmxvmd", "m.vmd"]
    assert folders == [os.path.expanduser("~/p1"), "/p2"] and wantHelp
    assert app.takeAppArgs(["--help"]) == ([], [], True)
    assert app.takeAppArgs(["x"]) == (["x"], [], False)


def test_plugin_folders_come_first(tmp_path):
    a = app.NoesisApplication()
    a.pluginFolders = [str(tmp_path), str(tmp_path / "missing")]
    dirs = a.pluginDirs()
    assert dirs[0] == str(tmp_path) and str(tmp_path / "missing") not in dirs
    assert [os.path.basename(d) for d in dirs[1:]] == [d for d in app.PLUGIN_DIRS if os.path.isdir(os.path.join(os.path.dirname(app.__file__), d))]


def test_help_lists_plugin_options(capsys):
    assert app.NoesisApplication().run(["--help"]) == 0
    out = capsys.readouterr().out
    assert "--plugins DIR" in out and "--help" in out


def test_help_lists_every_noesis_option(capsys):
    """--help lists every option of Noesis' help (docs/noesis_options.json), the ones noesis_py
    doesn't apply marked, and the applied ones its help leaves out."""
    import json
    from openoesis import builtin_options

    assert app.NoesisApplication().run(["--help"]) == 0
    out = capsys.readouterr().out
    rows = json.load(open(builtin_options.HELP_FILE, encoding="utf-8"))
    applied = builtin_options.options()
    for r in rows:
        line = "  " + r["help"] + ("" if r["name"] in applied else "  [not implemented]") + "\n"
        assert line in out, r["name"]
    assert out.count("[not implemented]") == sum(r["name"] not in applied for r in rows)
    for o in ("-notex_internal", "-imgoutex"):
        assert "  " + o + " " in out


def test_help_topics_cover_noesis_general_options():
    """Every option of Noesis' general list (and the applied ones its help leaves out) has a
    topic in --help, once, and every topic's option exists."""
    import json
    from openoesis import builtin_options

    rows = json.load(open(builtin_options.HELP_FILE, encoding="utf-8"))
    topical = [o for _, names in builtin_options.TOPICS for o in names]
    assert len(topical) == len(set(topical))
    known = {r["name"] for r in rows} | set(builtin_options.EXTRA_HELP)
    assert set(topical) <= known, set(topical) - known
    general = {r["name"] for r in rows if not r["module"]} | set(builtin_options.EXTRA_HELP)
    assert general <= set(topical), general - set(topical)
    assert "Other" not in [h for h, _ in builtin_options.helpLines()]
