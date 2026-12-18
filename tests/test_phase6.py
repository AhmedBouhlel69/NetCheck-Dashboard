"""Phase 6: the model's narrower, better-prompted job: fixed examples, varied but repeatable sampling, one quick retry,
and a short list of fillers and same-grade synonyms the checks look past."""
import json
from types import SimpleNamespace

from netcheck.agent import chart_dialog as cd
from netcheck.agent.chart_chat import Turn
from netcheck.agent.llm import Narrator

POINTS = ["Your packet loss was fair."]
GOOD = "Yes, your packet loss was fair."


def narrator(replies):
    n = Narrator()
    n.status = lambda: {"enabled": True, "state": "ready"}
    n.calls = []

    def fake(source, **kw):
        n.calls.append(kw)
        return replies[min(len(n.calls) - 1, len(replies) - 1)]

    n._chat = fake
    return n


def plan():
    return cd.Plan("status", list(POINTS), [0], claims=cd.gather(POINTS))


def run(n, question="is my loss ok?"):
    slot = SimpleNamespace(acquire=lambda timeout=None: True, release=lambda: None)
    return cd.reply(SimpleNamespace(question=question, history=[]), plan(), n, slot)


def test_the_prompt_has_fixed_examples_and_sampling_is_varied_but_repeatable():
    assert "Example" in cd._FULL_SYSTEM and cd._FULL_SYSTEM.startswith(cd._SYSTEM)
    n = narrator([GOOD])
    run(n)
    kw = n.calls[0]
    assert kw["temperature"] == cd.SAMPLING_TEMPERATURE == 0.6 and kw["system"] == cd._FULL_SYSTEM
    again = narrator([GOOD]); run(again)
    assert again.calls[0]["seed"] == kw["seed"], "the same turn repeats exactly"
    other = narrator([GOOD]); run(other, "how is the loss?")
    assert other.calls[0]["seed"] != kw["seed"], "another turn words it differently"


def test_a_good_first_reply_is_one_call():
    n = narrator([GOOD])
    out = run(n)
    assert out["source"] == "ollama" and len(n.calls) == 1 and "retried" not in out


def test_a_rejected_reply_gets_one_retry_with_a_new_seed():
    n = narrator(["Yes, your packet loss was poor.", GOOD])
    out = run(n)
    assert out["source"] == "ollama" and out["answer"] == GOOD and out["retried"] is True
    assert len(n.calls) == 2 and n.calls[0]["seed"] != n.calls[1]["seed"]


def test_two_bad_replies_show_code_text_and_stop_at_two_calls():
    n = narrator(["Your packet loss was poor.", "Your packet loss was fair at 12 ms."])
    out = run(n)
    assert out["source"] == "measurements" and out["rejected"] and len(n.calls) == 2
    assert "fair" in out["answer"] and "poor" not in out["answer"] and "12 ms" not in out["answer"]


def test_a_slow_first_call_is_not_retried(monkeypatch):
    ticks = iter(range(0, 1000, 5))
    monkeypatch.setattr(cd.time, "monotonic", lambda: float(next(ticks)))   # every reading of the clock jumps 5 s
    n = narrator(["Your packet loss was poor.", GOOD])
    out = run(n)
    assert out["source"] == "measurements" and len(n.calls) == 1 and "retried" not in out


def test_fillers_and_same_grade_synonyms_are_looked_past_but_a_changed_grade_is_not():
    assert cd.loosen("Sure, your ping was in good shape.") == "Your ping was good."
    assert cd.loosen("On the other hand, loss was in fair shape.") == "Loss was fair."
    assert cd.loosen("Fine, it is ok.") == "Fine, it is ok.", "words that could move a level are not on the list"
    n = narrator(["Sure, your packet loss was in fair shape."])
    assert run(n)["source"] == "ollama"
    n = narrator(["Sure, your packet loss was in poor shape."] * 2)
    out = run(n)
    assert out["source"] == "measurements" and out["rejected"]


def test_only_eligible_measurement_pairs_can_be_freely_reworded():
    points = ["Your median internet ping was 24 ms.", "Your internet ping peaked at 148 ms."]
    # Planners worded point by point are on the measured list; the rest (glossary, thresholds, derived comparisons) stay frame-only.
    for intent in ("more", "simplify", "compare", "advice"):
        assert cd.mode_for(cd.Plan(intent, points, [], claims=cd.gather(points))) == "frame"
    for intent in ("overview", "use", "problems"):
        assert cd.mode_for(cd.Plan(intent, points, [], claims=cd.gather(points))) == "points"
    assert cd.mode_for(cd.Plan("overview", points[:1], [], claims=cd.gather(points[:1]))) == "full"
    assert cd.mode_for(cd.Plan("diagnosis", points, [], claims=cd.gather(points))) == "full"
