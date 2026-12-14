"""Exercise every registered chart from the JS reader through the Python chat API."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from netcheck.agent.chart_assessment import Metric, evaluate
from netcheck.agent.interpreter import ChartRequest, interpret
from netcheck.agent.llm import MODEL, Narrator


@pytest.fixture(scope="module")
def charts():
    node = shutil.which("node")
    if not node:
        pytest.skip("Chart reader integration tests need Node")
    return json.loads(subprocess.check_output([node, str(Path(__file__).with_name("chart-fixtures.js"))]))


def ask(data, q, previous=None, *, narrator=None):
    history = [] if previous is None else [dict(question="Tell me about that", sources=previous)]
    return interpret(ChartRequest(**data, question=q, history=history), narrator or Narrator())


def test_all_chart_readers_have_grounded_assessments(charts):
    isolated = {k: v for k, v in charts.items() if k not in {"live", "home", "reliability"}}
    assert len(isolated) >= 47
    assert "Private" not in json.dumps(charts)
    for key, data in isolated.items():
        assert data["facts"], key
        for i, note in enumerate(data["notes"]):
            result = ask(data, "So how good is this?", [i])
            assert result.get("assessment") and result.get("answer"), (key, note, result)
            assert result["sources"] == [i], (key, note, result)
        for q in ("", "Is this good?", "What does that mean?", "What should I check next?"):
            result = ask(data, q, [0])
            assert result.get("answer") or result.get("excerpt"), (key, q, result)


@pytest.mark.parametrize("chart,q,expected", [
    ("live", "How is my router ping?", ["Router"]),
    ("live", "What about loss?", ["Peak loss"]),
    ("live", "Compare router and internet ping", ["Internet", "Router"]),
    ("live", "Was traffic high at the same time as my ping spike?", ["At the same time", "PC download"]),
    ("live", "And upload?", ["PC upload"]),
    ("home", "Which device uses the most?", ["Rank 1"]),
    ("home", "How is my jitter?", ["Jitter"]),
    ("home", "How many devices are online?", ["Devices online"]),
    ("home", "And download?", ["Data down"]),
    ("mobNow", "How good is my 5G?", ["5G"]),
    ("mobNow", "Is my pairing good?", ["5G paired · 24 h"]),
    ("mobNow", "Compare 4G and 5G", ["4G", "5G"]),
    ("fcChart", "Is the forecast accurate?", ["Forecast"]),
    ("relDays", "Which day was busiest?", ["Busiest day"]),
    ("audSecKpi", "How many missed?", ["Missed"]),
])
def test_selects_relevant_readings(charts, chart, q, expected):
    data = charts[chart]
    result = ask(data, q)
    assert [data["notes"][i]["metric"]["name"] for i in result["sources"]] == expected
    assert result.get("answer")


def test_context_switches_and_ranked_followups(charts):
    live = charts["live"]
    upload = ask(live, "What about upload?")["sources"]
    for q in ("Is that bad?", "Why?", "What does that mean?", "What next?", "When was that?"):
        assert ask(live, q, upload)["sources"] == upload
    assert "median" in ask(live, "Compare it with download", upload)["answer"].lower()
    assert ask(charts["tfTopDev"], "And the second?", [0])["sources"] == [1]
    assert ask(charts["tfTopDev"], "And the third?", [1])["reason"] == "outside"
    assert "below" in ask(charts["stHero"], "How good is my speed?")["answer"]
    assert "above" in ask(charts["scatter"], "Is ping different when busy?")["answer"]
    assert "overlap" in ask(charts["relTiles"], "Compare my uptime")["answer"]


@pytest.mark.parametrize("chart,name,value,grade", [
    ("hmHero", "Ping", 80, "good"), ("hmHero", "Ping", 81, "fair"),
    ("hmHero", "Wi-Fi to router", 101, "poor"), ("hmHero", "Jitter", 60, "fair"),
    ("hmHero", "Packet loss", 10.1, "poor"), ("mobNow", "5G", 20, "excellent"),
    ("mobNow", "4G", 0, "fair"), ("mobNow", "5G paired · 24 h", 80, "good"),
])
def test_dashboard_boundaries(chart, name, value, grade):
    assert evaluate(Metric(id=chart, name=name, value=value)).grade == grade


def test_followup_time_and_missing_metrics(charts):
    live = charts["live"]
    upload = ask(live, "How about upload?")["sources"]
    response = ask(live, "When was that?", upload)
    assert response["answer"] == live["facts"][upload[0]]
    # A signal from the chart title alone does not constitute an observation.
    data = charts["cnChart"]
    no_loss = {"facts": data["facts"][:2], "notes": data["notes"][:2]}
    assert ask(no_loss, "How is my packet loss?")["reason"] == "outside"
    assert ask(charts["stHero"], "Compare them", [0])["sources"] == [0, 1]


def test_contradictions_and_invented_figures_use_the_actual_measurement(charts):
    n = Narrator()
    n.status = lambda: {"enabled": True, "state": "ready"}

    def chat(source, model, **kw):
        assert model == MODEL
        assert "median internet ping was good" in source
        return "Your median internet ping was poor at 800 ms."

    n._chat = chat
    result = ask(charts["lmLat"], "Is this bad?", narrator=n)
    assert result["source"] == "measurements" and result["reason"] == "unverified"
    assert "good" in result["answer"] and "800" not in result["answer"]
    assert "80 ms" in result["basis"]
    assert "overall loss rate" in ask(charts["lmLat"], "Packet loss?")["answer"]
    assert not evaluate(Metric(id="lmLat", name="Internet", value=8, median=8, count=1)).grade
