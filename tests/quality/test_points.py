"""Per-point rewording: Qwen words each code-written point alone; a sentence that makes any other claim is dropped for the
code's own, and an answer is shown as Qwen's only when at least one sentence was really reworded and the whole checks out."""
import json
from dataclasses import replace
from types import SimpleNamespace

import pytest

from netcheck.agent import chart_dialog as cd
from netcheck.agent.llm import Narrator

POINTS = ["Mostly yes for gaming, with a catch.",
          "Your typical ping of 38.5 ms is quick enough for gaming. The spike to 182.4 ms at 17 Dec 21:40 would have felt like lag.",
          "Packet loss reached 3% at its worst, which can cause stutters during gaming."]


def ask(sentences, points=POINTS, intent="use"):
    n = Narrator()
    n.status = lambda: {"enabled": True, "state": "ready"}
    n.calls = []
    n._chat = lambda source, **kw: (n.calls.append(kw), json.dumps({"sentences": sentences}))[1]
    slot = SimpleNamespace(acquire=lambda timeout=None: True, release=lambda: None)
    # As the `use` planner types them: the spike is a peak of the ping reading, which the sentence alone does not say.
    claims = [replace(c, reading="ping") if c.role == "peak" and c.reading is None else c for c in cd.gather(points)]
    plan = cd.Plan(intent, list(points), [0], claims=claims)
    old = cd.POINTS_PLANNERS
    cd.POINTS_PLANNERS = frozenset({intent})
    try:
        return cd.reply(SimpleNamespace(question="is this good enough for gaming?", history=[]), plan, n, slot), n
    finally:
        cd.POINTS_PLANNERS = old


def test_mode_is_points_only_for_listed_planners_with_several_points(monkeypatch):
    assert cd.POINTS_PLANNERS == {"overview", "problems", "use"}
    plan = cd.Plan("use", POINTS, [], claims=cd.gather(POINTS))
    assert cd.mode_for(plan) == "points"
    assert cd.mode_for(cd.Plan("use", POINTS[:1], [], claims=cd.gather(POINTS[:1]))) != "points"
    assert cd.mode_for(cd.Plan("use", POINTS, [], claims=cd.gather(POINTS), missing=True)) == "frame"
    assert cd.mode_for(cd.Plan("compare", POINTS, [], claims=cd.gather(POINTS))) == "frame"
    monkeypatch.setattr(cd, "POINTS_PLANNERS", frozenset())
    assert cd.mode_for(plan) == "frame"


def test_faithful_sentences_are_shown_and_joined_in_order():
    out, n = ask(["Mostly yes for gaming, with a catch.",
                  "Your usual ping of 38.5 ms is quick enough for gaming, but the spike to 182.4 ms at 17 Dec 21:40 would have felt like lag.",
                  "Also, packet loss reached 3% at its worst, which can cause stutters during gaming."])
    assert out["source"] == "ollama" and out["wording"] == "points" and len(n.calls) == 1
    assert out["answer"].index("usual ping") < out["answer"].index("Also, packet loss")


@pytest.mark.parametrize("bad, index", [
    ("Your usual ping of 38.5 ms is quick enough for gaming, and it is excellent.", 1),
    ("Your typical ping of 183.4 ms is quick enough for gaming. The spike to 38.5 ms at 17 Dec 21:40 would have felt like lag.", 1),
    ("Your typical ping of 38.5 ms is quick enough for gaming. The spike to 182.4 ms at 09:15 would have felt like lag.", 1),
    ("Packet loss reached 3% at its worst, which causes game crashes.", 2),
    ("Packet loss reached 3% at its worst, which could cause stutters during gaming.", 2),
    ("Packet loss reached 5% at its worst, which can cause stutters during gaming.", 2),
    ("Your typical ping of 38.5 ms is quick enough for gaming. The router spiked to 182.4 ms at 17 Dec 21:40 and would have felt like lag.", 1),
    ("Your typical router ping of 38.5 ms is quick enough for gaming. The spike to 182.4 ms at 17 Dec 21:40 would have felt like lag.", 1),
    ("Probably not great for gaming.", 0),
    ("Yes, these readings look good for gaming.", 0),
])
def test_a_sentence_with_a_wrong_claim_is_replaced_by_the_codes(bad, index):
    sentences = [POINTS[0], "Your usual ping of 38.5 ms is quick enough for gaming. The spike to 182.4 ms at 17 Dec 21:40 would have felt like lag.",
                 "Packet loss reached 3% at its worst, which can cause stutters during gaming, to be exact."]
    sentences[2] = "Packet loss hit 3% at its worst, which can cause stutters during gaming."
    sentences[index] = bad
    out, _ = ask(sentences)
    assert bad not in out["answer"], out["answer"]
    assert POINTS[index] in out["answer"] or out["source"] == "measurements"


def test_unchanged_or_wrong_answers_are_not_shown_as_the_models():
    out, _ = ask(list(POINTS))
    assert out["source"] == "measurements" and out["rejected"] == "points_unchanged"
    out, _ = ask(["Probably not great for gaming.", "Your ping is 7 ms.", "Nothing was lost."])
    assert out["source"] == "measurements" and "rejected" in out


def test_a_wrong_number_of_sentences_is_rejected():
    out, _ = ask(["Mostly yes for gaming, with a catch."])
    assert out["source"] == "measurements" and out["rejected"] == "points_format"


def test_a_reworded_pair_cannot_repeat_the_previous_answer_word_for_word():
    from netcheck.agent import investigation_state as inv
    spike = "Your internet ping spiked to 148 ms at 17 Dec 21:40, against a typical 24 ms."
    points = [spike, "The chart shows when it happened, not why."]
    n = Narrator()
    n.status = lambda: {"enabled": True, "state": "ready"}
    n._chat = lambda source, **kw: "Your median internet ping was 24 ms, while it peaked at 148 ms."
    slot = SimpleNamespace(acquire=lambda timeout=None: True, release=lambda: None)
    plan = cd.Plan("problems", points, [0], claims=cd.gather(points))
    assert cd.mode_for(plan) == "full"
    first = cd.reply(SimpleNamespace(question="why", history=[]), plan, n, slot)
    assert first["source"] == "ollama" and first["answer"].endswith("not why.")
    turn = SimpleNamespace(answer=inv.memory(first["answer"]), sources=[], intent="problems", question="")
    again = cd.reply(SimpleNamespace(question="why", history=[turn]), plan, n, slot)
    assert again["source"] == "measurements" and again["rejected"] == "repeat" and again["answer"] != first["answer"]
