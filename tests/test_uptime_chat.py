"""Regression coverage for the Reliability conversation and previous dashboard tabs."""
import json

import pytest

from netcheck.agent.interpreter import ChartRequest, interpret
from netcheck.agent.llm import MODEL, Narrator


FACTS = [
    "Uptime over 24 hours was 100.00%, with 0 outages.",
    "Uptime over one week (7 days) was 99.88%, with 1 outage lasting 3m 26s in total.",
    "Uptime over 30 days was 99.90%, with 9 outages lasting 5m 56s in total.",
]


def snapshot(question, prior=None, *, active=None):
    notes = [dict(chart="Internet uptime") for _ in FACTS]
    if active is not None:
        notes[active]["uptime"] = dict(period="7d", pct=99.88, outages=1, down_s=206, active=True)
    history = [] if prior is None else [dict(question="", sources=[prior])]
    return ChartRequest(facts=FACTS, notes=notes, question=question, history=history)


def ready(chat):
    n = Narrator()
    n.status = lambda: {"enabled": True, "state": "ready"}
    n._chat = chat
    return n


def test_actual_followup_passes_the_observed_grade_instead_of_a_definition():
    def chat(source, model, **kw):
        assert model == MODEL
        evidence = json.loads(source)["retrieved notes"][0]
        assert "best possible result" in evidence
        assert "share of monitored time" not in evidence
        return "Your internet uptime was excellent during the monitored time."

    reply = interpret(snapshot("so how good is my uptime", 0), ready(chat))
    assert reply["source"] == "ollama" and reply["sources"] == [0]
    assert "excellent" in reply["answer"]


@pytest.mark.parametrize("bad", [
    "Uptime is the share of monitored time online.",
    "Your uptime was poor.",
    "Your uptime was good with two outages.",
    "Your uptime was good for the entire week.",
    "Your uptime was good at 99.95%.",
])
def test_rejected_wording_still_answers_the_question(bad):
    reply = interpret(snapshot("so how good is my uptime", 0), ready(lambda *a, **k: bad))
    assert reply["source"] == "measurements" and reply["reason"] == "unverified"
    assert reply["assessment"] and "best possible" in reply["answer"]
    assert "share" not in reply["answer"] and reply["sources"] == [0]


def test_period_selection_comparison_and_offline_answers():
    n = Narrator()
    assert interpret(snapshot("", active=1), n)["sources"] == [1]
    assert interpret(snapshot("so how good is my uptime", 1), n)["sources"] == [1]
    assert "fair" in interpret(snapshot("and last week?", 0), n)["answer"]
    assert interpret(snapshot("and the last month?", 1), n)["sources"] == [2]
    assert interpret(snapshot("compare 24 hours and 7 days", 1), n)["sources"] == [0, 1]
    assert interpret(snapshot("compare my uptime across all periods"), n)["sources"] == [0, 1, 2]
    assert interpret(snapshot("uptime in the last 90 days?"), n)["reason"] == "outside"
    assert "1 internet outage" in interpret(snapshot("How many outages?", 1), n)["answer"]
    assert "3m 26s" in interpret(snapshot("How long was it down?", 1), n)["answer"]
    assert "share of monitored time" in interpret(snapshot("What is uptime?"), n)["answer"]


@pytest.mark.parametrize("pct,grade", [(100, "good"), (99.90, "good"), (99.89, "fair"),
                                       (99, "fair"), (98.99, "poor")])
def test_same_thresholds_as_reliability_and_rounded_hundred(pct, grade):
    req = ChartRequest(question="Is this good?", facts=[f"Uptime over 24 hours was {pct:.2f}%, with 1 outage."],
                       notes=[dict(chart="Internet uptime")])
    result = interpret(req, ready(lambda *a, **k: "Your uptime was excellent with no outages."))
    assert result["source"] == "measurements" and grade in result["answer"]
    assert "best possible" not in result["answer"] and "no outages" not in result["answer"]
