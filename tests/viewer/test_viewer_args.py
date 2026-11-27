import NoesisApplication as app


def test_viewer_options_on_the_command_line():
    files, tokens = app.splitArgs(["m.pmx", "--screenshot", "out.png", "--background", "0.2,0.3,0.4",
                                   "--exposure", "1.5", "--shadows"])
    options, errors = app.parseOptions(tokens)
    assert files == ["m.pmx"] and errors == []
    assert app.viewerOptions(options) == {"screenshot": "out.png", "background": (0.2, 0.3, 0.4), "exposure": 1.5,
                                          "shadows": True}
    # taken out: they are not plugin options
    assert options == {}


def test_frame_option():
    import NoesisApplication as app
    files, tokens = app.splitArgs(["a.pmx", "--frame", "3000"])
    options, errors = app.parseOptions(tokens)
    assert files == ["a.pmx"] and not errors
    assert app.viewerOptions(options) == {"frame": 3000.0}
