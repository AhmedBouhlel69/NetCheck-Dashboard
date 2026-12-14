import json
import sqlite3
import threading
import time

import pytest

from netcheck.agent import planner, sim
from netcheck.agent.engine import Engine
from netcheck.agent.llm import MODEL, Narrator
from netcheck.agent.service import InvestigationService


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    path = tmp_path_factory.mktemp("plan") / "netcheck.db"
    sim.build(path)
    with sqlite3.connect(path) as con:
        con.execute("ALTER TABLE quality ADD COLUMN away INTEGER")
    return path


def model(action):
    n = Narrator(enabled=lambda: True)
    n.wait_ready = lambda timeout=0: {"enabled": True, "state": "ready", "model": MODEL}
    n._chat = action
    return n


def test_step_is_chosen_before_reading_and_resume_skips_it(db):
    calls = []

    def choose(obs, model, schema, **kwargs):
        assert model == MODEL
        assert "private user input" not in obs
        choices = schema["properties"]["action"]["enum"]
        assert "finish" not in choices
        calls.append((obs, choices))
        return json.dumps({"action": "router_health" if len(calls) == 1 else choices[0]})

    engine = Engine(db, db, narrator=model(choose))
    state = engine.start(1, "private user input", budget=1)
    assert state["status"] == "budget_exhausted"
    assert state["steps"][0]["check"] == "router_health"
    assert state["steps"][0]["by"] == "model"
    assert not any(e.startswith("radio:") for e in state["evidence_ids"])
    assert state["usual"]["nr_sinr_db"] is None
    assert state["verdict"]["confidence"] != "high"
    state["status"] = "running"
    state["budget"]["limit"] = 6
    engine.store.put(state)
    resumed = engine.resume(state["id"])
    assert "router_health" not in calls[1][1]
    assert "router_health" in calls[1][0]
    checks = [s["check"] for s in resumed["steps"]]
    assert len(set(checks)) == len(checks) <= 6
    assert resumed["verdict"] == Engine(db, None).start(1)["verdict"]


@pytest.mark.parametrize("reply", ["bad", '{"action":"finish"}', '{"action":"unlisted"}',
                                   '{"action":"router_health","cause":"x"}', '{"action":[]}'])
def test_reject_untrusted_choices_and_finish_before_evidence(db, reply):
    engine = Engine(db, None, narrator=model(lambda *a, **kw: reply))
    step = engine.start(1, budget=1)["steps"][0]
    assert step["by"] == "fallback" and step["reason"] == "invalid_action"
    assert step["check"] == "restart"


def test_offline_disabled_and_cancellation(db):
    calls = []

    def timeout(*args, **kwargs):
        calls.append(True)
        raise TimeoutError

    rules = Engine(db, None, narrator=Narrator()).start(1)
    failed = Engine(db, None, narrator=model(timeout)).start(1)
    assert len(calls) == 1
    assert rules["verdict"] == failed["verdict"]
    assert all(s["by"] == "rules" for s in rules["steps"])
    event = threading.Event()

    def stop(*a, **kw):
        event.set()
        return '{"action":"router_health"}'

    engine = Engine(db, None, narrator=model(stop))
    stopped = engine.run_state(engine.prepare_incident(1), cancel_event=event)
    assert stopped["status"] == "cancelled" and not stopped["steps"]


def test_shared_model_guard():
    with pytest.raises(ValueError):
        planner.ollama_decider("another-model", {})


def test_chart_job_uses_own_window_with_existing_incident(db):
    n = model(lambda *a, **kw: '{"action":"router_health"}')
    n.explain = lambda state: ("Test result", {"source": "template"})
    service = InvestigationService(db, narrator=n)
    try:
        incident = service.engine.prepare_incident(1)["incident"]
        t = incident["start"]
        request = (t - 300, t + 60, "Chart", "chart")
        with pytest.raises(ValueError):
            service.start_window(*request, focus=t + 120)
        initial = service.start_window(*request, focus=t)
        assert service.start_window(*request, focus=t)["id"] == initial["id"]
        for _ in range(200):
            job = service.get(initial["id"])
            if job["status"] not in ("pending", "running"):
                break
            time.sleep(.025)
        assert job["status"] == "complete"
        assert job["planner"]["model"] == MODEL
        assert job["incident_id"] is None and job["matched_incident"] == 1
        assert job["window"]["end"] == t + 60
    finally:
        service.shutdown()


def test_chart_peak_with_no_incident_is_an_observation(db):
    service = InvestigationService(db, narrator=model(lambda *a, **kw: '{"action":"traffic"}'))
    try:
        incident = service.engine.prepare_incident(1)["incident"]
        t = incident["start"] - 60
        initial = service.start_window(t - 300, t + 30, "Check a peak", "chart", focus=t)
        for _ in range(200):
            state = service.get(initial["id"])
            if state["status"] not in ("pending", "running"):
                break
            time.sleep(.025)
        assert state["status"] == "complete"
        assert state["incident"]["kind"] == "observation" and not state["matched_incident"]
        assert state["verdict"]["confidence"] == "undetermined"
        assert state["narrator"]["reason"] == "observation"
        assert "No incident" in state["narrative"]
    finally:
        service.shutdown()
