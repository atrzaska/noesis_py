"""The preview's overlays' logic (lib/NoesisOverlay.py): the recent log lines, the flash."""
import io
from types import SimpleNamespace

import pytest

import NoesisOverlay as ov


def test_log_splits_lines_and_continues_open_ones():
    log = ov.RecentLog()
    log.push("Loading a.pmx", at=0.0)
    log.push(" with 'PMX'\nsecond\n", at=1.0)
    log.push("third", at=2.0)
    assert [(t, e, at) for t, e, at in log.lines] == [("Loading a.pmx with 'PMX'", False, 1.0),
                                                      ("second", False, 1.0), ("third", False, 2.0)]
    # an error doesn't continue an open output line
    log.push("oops\n", error=True, at=3.0)
    assert log.lines[-1] == ("oops", True, 3.0)
    assert log.lines[-2] == ("third", False, 2.0)
    # print() writes the text and the newline separately
    log.push("x", at=4.0)
    log.push("\n", at=4.0)
    log.push("y\n", at=4.0)
    assert [t for t, _, _ in log.lines[-2:]] == ["x", "y"]


def test_log_keeps_a_limited_number_of_lines():
    log = ov.RecentLog()
    for i in range(log.LIMIT + 10):
        log.push("%d\n" % i, at=0.0)
    assert len(log.lines) == log.LIMIT and log.lines[0][0] == "10"


def test_log_lines_show_for_5_seconds_fading_over_the_last():
    log = ov.RecentLog()
    log.push("old\n", at=0.0)
    log.push("new\n", error=True, at=3.0)
    assert log.visible(3.0) == [("old", False, 1.0), ("new", True, 1.0)]
    # newest at the bottom; the old line fades over its last second
    vis = log.visible(4.5)
    assert [t for t, _, _ in vis] == ["old", "new"] and vis[0][2] == pytest.approx(0.5)
    assert log.visible(5.0) == [("new", True, 1.0)]
    assert log.visible(8.0) == []


def test_log_shows_the_newest_8_lines():
    log = ov.RecentLog()
    for i in range(12):
        log.push("line %d\n" % i, at=0.0)
    assert [t for t, _, _ in log.visible(1.0)] == ["line %d" % i for i in range(4, 12)]


def test_an_expired_line_hides_the_older_ones():
    log = ov.RecentLog()
    log.push("a\n", at=10.0)  # not in time order (renewed) - the walk stops at the first expired
    log.push("b\n", at=0.0)
    log.push("c\n", at=9.0)
    assert [t for t, _, _ in log.visible(9.5)] == ["c"]


def test_renew_shows_the_load_messages_from_the_first_frame():
    log = ov.RecentLog()
    log.push("Loading a.pmx\nTexture not found: b.png\n", at=0.0)
    assert log.visible(100.0) == []
    log.renew(100.0)
    assert [t for t, _, _ in log.visible(101.0)] == ["Loading a.pmx", "Texture not found: b.png"]


def test_flash_shows_2_seconds_fading_over_the_last_half():
    f = ov.Flash()
    assert f.current(0.0) is None
    f.set("exposure 1.00", at=10.0)
    assert f.current(10.0) == ("exposure 1.00", 1.0)
    assert f.current(11.5) == ("exposure 1.00", 1.0)
    text, alpha = f.current(11.75)
    assert alpha == pytest.approx(0.5)
    assert f.current(12.0) is None
    assert f.text is None
    # a new message replaces the old one and starts over
    f.set("skeleton on", at=20.0)
    f.set("skeleton off", at=21.0)
    assert f.current(22.5) == ("skeleton off", 1.0)


def test_wrap_line():
    assert ov.wrapLine("short", 10) == ["short"]
    assert ov.wrapLine("Texture not found: abc", 10) == ["Texture", "not found:", "abc"]
    assert ov.wrapLine("abcdefghijkl", 5) == ["abcde", "fghij", "kl"]
    assert ov.wrapLine("a\tb\rc\x00", 20) == ["a    bc"]


def test_tee_prints_and_logs():
    log = ov.RecentLog()
    out = io.StringIO()
    tee = ov.Tee(out, log, True)
    tee.write("hello\n")
    tee.flush()
    assert out.getvalue() == "hello\n"
    assert log.lines[0][:2] == ("hello", True)
    assert tee.getvalue() == "hello\n"  # the stream's other attributes


def test_playback_labels():
    anim = SimpleNamespace(numFrames=11520, name="dance")
    a = SimpleNamespace(frame=1988.6, anim=anim, current=1, anims=[None, anim, None])
    assert ov.frameLabel(a) == "frame 1988 / 11520"
    assert ov.animationLabel(a) == "animation 2 / 3: dance"


def test_window_title():
    assert ov.windowTitle(["/x/y/model.pmx"]) == "Noesis-Py - model.pmx"
    assert ov.windowTitle(["a.pmx", "b/c.vmd"]) == "Noesis-Py - a.pmx, c.vmd"
    assert ov.windowTitle([]) == "Noesis-Py"
