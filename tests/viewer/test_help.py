"""The help icon's controls list (lib/NoesisHelp.py)."""
import NoesisHelp


def test_help_lists_the_keys():
    text = NoesisHelp.helpText()
    for keys in ("Space", "Left / Right", ", / .", "F2", "F12, Cmd/Ctrl+Shift+S"):
        assert keys in text
    assert text.splitlines()[0] == "Controls:"


def test_icon_hover():
    icon = NoesisHelp.HelpIcon()
    x, y, s = icon.rect((1280, 720))
    assert (x, y, s) == (1280 - 22 - 10, 10, 22)
    assert icon.hovered((1280, 720), (x + s // 2, y + s // 2))
    assert not icon.hovered((1280, 720), (10, 10)) and not icon.hovered((1280, 720), None)
