"""Run the same synthetic evidence through the offline and checked model routes."""
from threading import BoundedSemaphore
from types import SimpleNamespace

import pytest

from netcheck.agent import analyzers, evidence_planner
from netcheck.agent.chat_eval import MockNarrator
from netcheck.agent.llm import Narrator
from .golden import CASES, check


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.question)
@pytest.mark.parametrize("model", ["offline", "faithful", "adversary"])
def test_evidence(case, model):
    narrator = Narrator(enabled=lambda: False) if model == "offline" else MockNarrator(model)
    req = SimpleNamespace(question=case.question, history=[])
    bundle = evidence_planner.collect(case.intent, case.metrics, case.expected_evidence_sources[0])
    out = analyzers.respond(bundle, req, narrator, BoundedSemaphore(1))
    if model == "adversary":
        assert out["source"] == "measurements"
    check(case, out)
