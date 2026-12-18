"""Go through the real router, history statistics, chart picker and card adapter."""
import os
import time

import pandas as pd
import pytest

from netcheck.agent import assistant, chat_eval, chat_state
from netcheck.agent.llm import Narrator


@pytest.fixture(scope="module")
def analyst():
    return chat_eval.analyst_world()


@pytest.fixture
def readings(analyst, monkeypatch):
    now = time.time()
    # Four slow replies, three at the same time as uploads. Latest reply is typical.
    frame = pd.DataFrame([dict(ts=now - 900 + i * 30, rtt_gw=2., rtt=148. if 10 <= i < 14 else 24.,
                               jitter=6., loss=0., down=0., up=2e6 if 10 <= i < 13 else 0., devices=1)
                          for i in range(30)])
    monkeypatch.setattr(analyst.data, "quality", lambda window: frame)
    monkeypatch.setattr(analyst.data, "usual_q", lambda *args: 24.)
    return analyst


def test_audit_conversation(readings):
    n = Narrator(enabled=lambda: os.getenv("THETA_TEST_QWEN") == "1")
    cid = "quality-history"
    chat_state.end(cid)

    def ask(q):
        if n.enabled():
            assert n.wait_ready()["state"] == "ready"
        result = assistant.ask(assistant.AssistantRequest(question=q, conversation=cid), n, readings)
        assert result["origin"] == "history"
        assert result["source"] == ("ollama" if n.enabled() else "measurements"), result
        assert result["sections"] == []
        assert result["answer"] == "\n\n".join([result["title"], *result["lines"]])
        assert "Living room TV" not in str(result)
        return result["answer"]

    slow = ask("Why is my internet slow?")
    assert "148 ms" in slow and "24 ms" in slow and "3 of 4" in slow
    assert "consistent with" in slow and "upload" in slow.lower()
    more = ask("Tell me more")
    assert more != slow and "router" in more and "2 ms" in more
    assert "paired readings (4)" in more
    gaming = ask("Is my connection good for gaming?")
    assert "gaming" in gaming and "6 ms" in gaming and "0%" in gaming
    ping = ask("What is my current ping?")
    assert "24 ms" in ping and "148 ms" not in ping
    assert slow not in str(chat_state.get(cid))
    chat_state.end(cid)


def test_snapshot_explanation(analyst):
    w = chat_eval.World()
    req = assistant.AssistantRequest(question="Explain the internet ping chart in detail", facts=w.facts, notes=w.notes)
    result = assistant.ask(req, Narrator(), analyst)
    assert result["origin"] == "snapshot" and result["sources"] == [0]
    assert "182.4 ms" in result["answer"] and "38.5 ms" in result["answer"]
    assert "Compare router" in result["answer"] and w.peak_time in result["answer"]


def test_current_ping_does_not_use_a_chart_peak(readings):
    w = chat_eval.World()
    req = assistant.AssistantRequest(question="What is my current ping?", facts=w.facts, notes=w.notes)
    reply = assistant.ask(req, Narrator(), readings)
    assert reply["origin"] == "history"
    assert "24 ms" in reply["answer"] and "182.4 ms" not in reply["answer"]
