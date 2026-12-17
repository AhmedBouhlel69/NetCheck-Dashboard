"""Theta starts Ollama itself when Qwen is switched on and nothing answers. Nothing here launches a real process."""
import pytest

from netcheck.agent import llm

DOWN = (False, "Ollama is not reachable on this PC.")
READY = (True, "Ready")


@pytest.fixture
def launches(monkeypatch):
    """Count launches; the first one 'brings Ollama up' for the probe."""
    calls = []
    state = {"up": False}
    monkeypatch.setattr(llm, "start_ollama", lambda: calls.append(1) or state.update(up=True) or True)
    monkeypatch.setattr(llm.Narrator, "_probe", staticmethod(lambda model=llm.MODEL: READY if state["up"] else DOWN))
    monkeypatch.setattr(llm.Narrator, "_chat", lambda self, *a, **k: "ok")
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    return calls


def test_a_down_ollama_is_started_once_and_then_used(launches):
    narrator = llm.Narrator(enabled=lambda: True, autostart=True)
    assert narrator._warm(llm.MODEL) == READY
    assert launches == [1]


def test_nothing_starts_unless_the_server_asks_for_it(launches):
    narrator = llm.Narrator(enabled=lambda: True)   # the default, as in every test and tool
    assert narrator._warm(llm.MODEL) == DOWN
    assert launches == []


def test_a_failed_start_is_not_retried_every_health_check(monkeypatch):
    calls = []
    monkeypatch.setattr(llm, "start_ollama", lambda: calls.append(1) or False)
    monkeypatch.setattr(llm.Narrator, "_probe", staticmethod(lambda model=llm.MODEL: DOWN))
    narrator = llm.Narrator(enabled=lambda: True, autostart=True)
    for _ in range(5):
        assert narrator._warm(llm.MODEL) == DOWN
    assert calls == [1]
    narrator._started_at -= llm.START_RETRY_S   # after the wait it tries again
    narrator._warm(llm.MODEL)
    assert calls == [1, 1]


def test_a_running_ollama_is_left_alone(monkeypatch):
    calls = []
    monkeypatch.setattr(llm, "start_ollama", lambda: calls.append(1) or True)
    monkeypatch.setattr(llm.Narrator, "_probe", staticmethod(lambda model=llm.MODEL: READY))
    monkeypatch.setattr(llm.Narrator, "_chat", lambda self, *a, **k: "ok")
    assert llm.Narrator(enabled=lambda: True, autostart=True)._warm(llm.MODEL) == READY
    assert calls == []


def test_a_missing_model_does_not_start_anything(monkeypatch):
    calls = []
    monkeypatch.setattr(llm, "start_ollama", lambda: calls.append(1) or True)
    monkeypatch.setattr(llm.Narrator, "_probe", staticmethod(lambda model=llm.MODEL: (False, f"Install {model} in Ollama to use local explanations.")))
    narrator = llm.Narrator(enabled=lambda: True, autostart=True)
    assert narrator._warm(llm.MODEL)[0] is False
    assert calls == []


def test_no_ollama_installed_means_no_start(monkeypatch):
    monkeypatch.setattr(llm, "find_ollama", lambda: None)
    assert llm.start_ollama() is False
