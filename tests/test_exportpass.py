"""The export model pass (lib/openoesis/exportpass, as openoesis' tests/test_exportpass.py)."""
import types

import inc_noesis as N
from openoesis import builtin_options, exportpass


def test_steps_exist_in_order_and_options_are_registered():
    names = [m.__name__.rsplit(".", 1)[1] for m in exportpass.steps()]
    assert names == [s for s in exportpass.STEPS if s in names]
    assert "-smoothnorm" in exportpass.OPTIONS
    assert set(exportpass.OPTIONS) <= set(builtin_options.options())


def test_only_the_given_options_run(clean_state, monkeypatch):
    seen = []
    step = types.SimpleNamespace(OPTIONS={"-x": False}, apply=lambda ctx: seen.append(ctx.opts))
    monkeypatch.setattr(exportpass, "steps", lambda: [step])
    mdl = N.NoeModel([])
    assert exportpass.run([mdl]) == [mdl] and seen == []
    clean_state.invokedOptions["-x"] = None
    exportpass.run([mdl])
    assert seen == [{"-x": None}]


def test_a_step_may_replace_the_models(clean_state, monkeypatch):
    other = N.NoeModel([])
    step = types.SimpleNamespace(OPTIONS={"-y": False}, apply=lambda ctx: setattr(ctx, "models", [other]))
    monkeypatch.setattr(exportpass, "steps", lambda: [step])
    clean_state.invokedOptions["-y"] = None
    assert exportpass.run([N.NoeModel([])]) == [other]
