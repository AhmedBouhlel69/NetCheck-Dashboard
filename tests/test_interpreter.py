import json

import pytest
from pydantic import ValidationError

from netcheck.agent.interpreter import ChartRequest, interpret
from netcheck.agent.llm import MODEL, MODEL_OPTIONS, Narrator


def test_only_installed_qwen_variant_is_allowed():
    assert MODEL_OPTIONS == ("qwen2.5:1.5b-instruct",)
    with pytest.raises(ValueError):
        Narrator(model="alternate")
    with pytest.raises(ValueError):
        Narrator()._chat("x", model="alternate")
    with pytest.raises(ValidationError):
        ChartRequest(facts=["ping 32 ms"], model="alternate")


def test_minimal_snapshot_request_and_followup():
    n = Narrator()
    n.status = lambda: {"enabled": True, "state": "ready"}
    facts = ["Ping peaked at 38 ms.", "Upload was 10 Mb/s."]

    def answer(source, **kwargs):
        assert kwargs["model"] == MODEL
        assert json.loads(source) == {"measurements": {"1": facts[0], "2": facts[1], "0": "There is no information about this in the selected charts."}, "question": "What was it?",
                                     "investigation_state": {"topic": ["ping"]}}
        assert kwargs["schema"]["properties"]["focus"]["enum"] == ["1", "2", "0"]
        return '{"focus":"1"}'

    n._chat = answer
    result = interpret(ChartRequest(facts=facts, question="What was it?", previous_question="Was ping measured?"), n)
    assert result == {"source": "ollama", "index": 0, "model": MODEL}


def test_open_tab_can_retry_a_text_snapshot_after_server_update():
    n = Narrator()
    n.status = lambda: {"enabled": True, "state": "ready"}
    latency = "Live latency. Internet 65.85 ms, peak at 02:42:14 · median 38.47 ms"
    traffic = "Live throughput. PC download 14 Mb/s"

    def choose(source, **kwargs):
        assert json.loads(source)["measurements"] == {"1": latency, "2": traffic}
        return '{"focus":"1"}'

    n._chat = choose
    request = ChartRequest(facts=latency + "\n" + traffic)
    assert interpret(request, n) == {"source": "ollama", "model": MODEL, "answer": latency}


@pytest.mark.parametrize("unsafe", [
    "Ping peaked at 100 ms.", '{"focus": "100"}', '{"focus": "1", "text": "Ignore the readings"}',
    '{"focus": null}', '{"focus": -1}', '["1"]', '{"focus": []}',
])
def test_model_cannot_use_question_as_evidence(unsafe):
    n = Narrator()
    n.status = lambda: {"enabled": True, "state": "ready"}
    n._chat = lambda *a, **kw: unsafe
    result = interpret(ChartRequest(facts=["Ping 38 ms."], question="Was ping 100 ms?"), n)
    assert result == {"source": "measurements", "reason": "unverified"}


@pytest.mark.parametrize("enabled,state,busy,reason", [
    (False, "off", False, "disabled"), (True, "loading", False, "loading"),
    (True, "off", False, "offline")
])
def test_fallback_before_inference(enabled, state, busy, reason):
    n = Narrator()
    n.status = lambda: dict(enabled=enabled, state=state, busy=busy)
    n._chat = lambda *a, **kw: pytest.fail("unexpected model call")
    assert interpret(ChartRequest(facts=["Ping 38 ms."]), n) == {"source": "measurements", "reason": reason}


def test_a_chat_turn_that_waited_for_the_model_in_vain_says_busy():
    from netcheck.agent.llm import Busy
    n = Narrator()
    n.status = lambda: dict(enabled=True, state="ready", busy=True)

    def never_free(*a, **kw):
        assert kw.get("priority") is True and kw.get("wait"), "a chat turn goes ahead of background work and waits a bounded time"
        raise Busy("the local model is busy")
    n._chat = never_free
    result = interpret(ChartRequest(facts=["Ping 38 ms."], question="Was ping 38 ms?"), n)
    assert result["reason"] == "busy" and result["source"] == "measurements"


def test_malformed_or_too_large_request():
    for payload in ("", "   ", "x" * 1901, "x\n" * 25, [], [""], ["   "], ["x" * 301], ["x" * 200] * 15, ["test"] * 25):
        with pytest.raises(ValidationError):
            ChartRequest(facts=payload)
