"""Chat answers are conversation, not a report: no section headings, labels or markup."""
import re
from threading import BoundedSemaphore
from types import SimpleNamespace

import pytest

from netcheck.agent import analyzers, evidence_planner
from netcheck.agent.chat_eval import MockNarrator
from netcheck.agent.llm import Narrator
from .golden import CASES

HEADING = re.compile(
    r"(?m)^\s*(?:#{1,6}\s|[*_]{1,2}\w|[-*•]\s|\d+[.)]\s)|"
    r"\b(?:What Theta measured|What I'd check next|How certain is this\??|Possible causes|Next checks|"
    r"Confidence|Missing evidence|Evidence|Conclusion|Impact)\s*:|\*\*|__|`")


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.question)
@pytest.mark.parametrize("model", ["offline", "faithful"])
def test_answers_have_no_headings(case, model):
    narrator = Narrator(enabled=lambda: False) if model == "offline" else MockNarrator(model)
    req = SimpleNamespace(question=case.question, history=[])
    bundle = evidence_planner.collect(case.intent, case.metrics, case.expected_evidence_sources[0])
    answer = analyzers.respond(bundle, req, narrator, BoundedSemaphore(1))["answer"]
    assert not HEADING.search(answer), answer
    assert answer.count("\n\n") <= 1
