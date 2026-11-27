"""The noetests cases (formerly the fmt_noetests.py plugin) as individual pytest cases.

`noetests_cases.loadModel` holds assertions whose expected values were captured from real
Noesis (constants and the math methods); `verificationCases` holds well-conditioned cases that
were later checked against the decompiled engine code. Corner-case probes only print and are
not collected.
"""
import pytest

import noetests_cases as cases

collected = []


def _record(section):
    def noeassert(name, result, expected):
        collected.append(pytest.param(result, expected, id="%s:%s" % (section, name)))

    return noeassert


cases.noeprobe = lambda name, fn: None
for section, run in (("noesis", lambda: cases.loadModel(None, [])),
                     ("verification", cases.verificationCases)):
    cases.noeassert = _record(section)
    run()


@pytest.mark.parametrize("result, expected", collected)
def test_case(result, expected):
    assert result.__class__.__name__ == expected.__class__.__name__, "type %s, expected %s" % (
        type(result).__name__, type(expected).__name__)
    assert cases.valuesClose(result, expected), "got %r, expected %r" % (result, expected)
