"""Multi-turn conversations over a whole snapshot: overview, problems, activities and follow-ups."""
import json

import pytest

from netcheck.agent import chart_dialog
from netcheck.agent.interpreter import ChartRequest, interpret
from netcheck.agent.llm import MODEL, Narrator

FACTS = [
    "Internet ping peaked at 182.4 ms at 14 Dec 21:40, compared with a median of 38.5 ms.",
    "Router ping peaked at 14 ms at 14 Dec 21:41, compared with a median of 2 ms.",
    "Live latency · Peak loss 3%.",
    "PC download peaked at 412 Mb/s at 14 Dec 21:38, compared with a median of 18 Mb/s.",
    "Uptime over 24 hours was 99.62%, with 2 outages lasting 3m 10s in total.",
]
CHECK = "Compare the internet and router lines at the same time."
NOTES = [
    dict(chart="Live latency", meaning="NetCheck rates the median internet ping as good.", check=CHECK,
         metric=dict(id="lmLat", name="Internet", value=182.4, median=38.5, count=288)),
    dict(chart="Live latency", check=CHECK, metric=dict(id="lmLat", name="Router", value=14, median=2, count=288)),
    dict(chart="Live latency", check=CHECK, metric=dict(id="lmLat", name="Peak loss", value=3, count=288)),
    dict(chart="Live throughput", meaning="That peak was 22.9 times the median.",
         check="Traffic here measures usage, not the speed limit of the line.",
         metric=dict(id="lmTput", name="PC download", value=412, median=18, count=288)),
    dict(chart="Internet uptime", check="Check the incident log.",
         uptime=dict(period="24h", pct=99.62, outages=2, down_s=190, active=True)),
]
QUIET = [
    dict(chart="Live latency", check=CHECK, metric=dict(id="lmLat", name="Internet", value=45, median=30, count=288)),
    dict(chart="Live latency", check=CHECK, metric=dict(id="lmLat", name="Peak loss", value=0, count=288)),
]
QUIET_FACTS = ["Internet ping peaked at 45 ms at 14 Dec 21:40, compared with a median of 30 ms.", "Live latency · Peak loss 0%."]


def chat(questions, narrator=None, facts=FACTS, notes=NOTES):
    """Run a conversation the way the client does, carrying answers forward."""
    narrator = narrator or Narrator()
    history, answers = [], []
    for q in questions:
        out = interpret(ChartRequest(facts=facts, notes=notes, question=q, history=history[-4:]), narrator)
        answer = out.get("answer") or out.get("excerpt") or ""
        history.append(dict(question=q, sources=out.get("sources", [])[:3], answer=answer[:600], intent=out.get("intent", "")))
        answers.append((answer, out))
    return answers


def test_items_grade_and_flag_the_whole_snapshot():
    req = ChartRequest(facts=FACTS, notes=NOTES)
    found = {it.index: it for it in chart_dialog.items(req)}
    assert found[0].grade == "good" and found[0].spike and "182.4 ms at 14 Dec 21:40" in found[0].flag
    assert found[1].grade == "good" and not found[1].flag  # 14 ms on a 2 ms median is no router spike
    assert "3%" in found[2].flag and found[4].grade == "fair" and "2 internet outages" in found[4].flag
    assert found[3].usage and not found[3].flag


@pytest.mark.parametrize("question,intent", [
    ("is my connection ok", "overview"), ("anything weird?", "problems"), ("any drops?", "problems"),
    ("ok so should I be worried", "problems"), ("Is this good enough for online gaming?", "use"),
    ("will netflix buffer tonight?", "use"), ("can I do zoom calls on this", "use"), ("thanks!", "smalltalk"),
    ("hi", "smalltalk"), ("explain like I'm 5", "simplify"), ("tell me more", "more"),
    ("what about the other one", "other"), ("How good is my latency?", "status"), ("Is this bad?", "status"),
    ("Was traffic high at the same time as my ping spike?", "status"), ("When did it peak?", "when"),
])
def test_understands_loose_wording(question, intent):
    ask = chart_dialog.understand(ChartRequest(facts=FACTS, notes=NOTES, question=question))
    assert ask.intent == intent


def test_overall_questions_cover_every_problem_not_just_the_top_reading():
    (answer, out), = chat(["is my connection ok"])
    assert answer.startswith("Your connection looks mostly fine")
    assert "182.4 ms" in answer and "3%" in answer and "2 internet outages" in answer
    assert out["sources"] == [0, 2, 4] and out["dialog"]
    (answer, _), = chat(["ok so should I be worried"])
    assert answer.startswith("Not seriously")
    (answer, out), = chat(["any drops?"])
    assert "packet loss" in answer and "outages" in answer and out["sources"] == [2, 4]
    (answer, _), = chat(["anything weird?"], facts=QUIET_FACTS, notes=QUIET)
    assert answer.startswith("Nothing stands out") and "median internet ping was good" in answer


def test_spike_questions_name_the_spike_and_do_not_guess_a_cause():
    _, (answer, out) = chat(["How good is my latency?", "so whats with that spike last night"])
    assert answer.startswith("Your internet ping spiked to 182.4 ms") and "not why" in answer
    assert out["sources"] == [0]


def test_rating_answers_mention_a_spike_they_would_otherwise_hide():
    (answer, _), = chat(["How good is my latency?"])
    assert "median internet ping was good" in answer and "spiked to 182.4 ms" in answer


def test_activities_are_judged_on_what_matters_for_them():
    (gaming, _), = chat(["Is this good enough for online gaming?"])
    assert gaming.startswith("Mostly yes for gaming") and "38.5 ms" in gaming
    (stream, _), = chat(["will netflix buffer tonight?"])
    assert "speed test" in stream and "ping" not in stream
    *_, (calls, out) = chat(["How was uptime?", "and the loss?", "which one matters more for video calls?"])
    assert calls.startswith("For video calls, packet loss matters more") and "games" not in calls
    assert set(out["sources"]) == {2, 4}


def test_followups_add_something_new_instead_of_repeating():
    _, (normal, out) = chat(["Tell me about the download", "is that normal?"])
    assert normal.startswith("Short bursts like this are normal") and out["sources"] == [3]
    first, more, simple = chat(["how's my ping", "tell me more", "I don't get it"])
    assert first[1]["sources"] == [0]  # "how's" no longer matches the "s" in "Mb/s"
    assert more[0] != first[0] and "80 ms" in more[0]
    assert simple[0].startswith("Ping is how long")


def test_small_talk_missing_readings_and_off_topic():
    hello, thanks = chat(["hi", "thanks!"])
    assert hello[0].startswith("Hi!") and thanks[0].startswith("You're welcome") and thanks[1]["sources"] == []
    (signal, out), = chat(["what's my wifi signal strength?"])
    assert signal.startswith("This snapshot doesn't include any signal readings") and out["sources"] == [1]
    (_, out), = chat(["What is the capital of Italy?"])
    assert out["reason"] == "outside" and not out.get("answer")


def test_qwen_wording_is_used_only_when_every_claim_is_in_the_plan():
    points = ["Your connection looks mostly fine, but a few things stand out.",
              "Your internet ping spiked to 182.4 ms at 14 Dec 21:40, against a typical 38.5 ms.",
              "Some pings went unanswered: packet loss reached 3% at its worst."]
    good = ("Your connection looks mostly fine, but a few things stand out: your internet ping spiked to 182.4 ms "
            "at 14 Dec 21:40, against a typical 38.5 ms, and packet loss reached 3% at its worst.")
    assert chart_dialog.accepts(good, points)
    for bad in ("Your connection seems stable overall, but your ping spiked to 182.4 ms and packet loss hit 3%.",
                "The high ping and packet loss are the main issues.",
                "Your connection looks mostly fine, but packet loss reached 3% due to congestion.",
                "Your connection looks mostly fine. Restart the router to fix the 182.4 ms spike and 3% loss.",
                "Your connection looks mostly fine, but your internet ping spiked to 900 ms with 3% packet loss.",
                "Your connection looks mostly fine, with a few things to note about uptime, ping and packet loss."):
        assert not chart_dialog.accepts(bad, points), bad


def test_dialog_uses_qwen_wording_when_it_checks_out():
    n = Narrator()
    n.status = lambda: {"enabled": True, "state": "ready"}
    calls = []

    def fake(source, model, **kw):
        assert model == MODEL
        data = json.loads(source)
        calls.append(data)
        return ("Your connection looks mostly fine, but a few things stand out: your internet ping spiked to 182.4 ms "
                "at 14 Dec 21:40, against a typical 38.5 ms. Some pings went unanswered: packet loss reached 3% at "
                "its worst. NetCheck recorded 2 internet outages in the last 24 hours, 3m 10s in total.")

    n._chat = fake
    (answer, out), = chat(["is my connection ok"], n)
    assert out["source"] == "ollama" and "182.4 ms" in answer
    assert calls[0]["points"][0].startswith("Your connection looks mostly fine")
    n._chat = lambda *a, **kw: "Everything is perfect, nothing to worry about."
    (answer, out), = chat(["is my connection ok"], n)
    assert out["source"] == "measurements" and "182.4 ms" in answer


def test_qwen_classifies_only_what_the_patterns_miss_and_cannot_invent_readings():
    n = Narrator()
    n.status = lambda: {"enabled": True, "state": "ready"}
    asked = []

    def fake(source, model, schema=None, **kw):
        asked.append(json.loads(source)["question"])
        if schema:
            return json.dumps({"intent": "use", "topics": ["ping"], "use": "gaming"})
        raise OSError("compose skipped in this test")

    n._chat = fake
    (answer, out), = chat(["could I squad up with friends tonight without it being a nightmare"], n)
    assert out["intent"] == "use" and answer.startswith("Mostly yes for gaming")
    asked.clear()
    chat(["How good is my latency?"], n)
    # One wording call only: a clear question needs no classification call.
    assert len(asked) == 1 and asked[0].startswith("How good is my latency?")

    def invent(source, model, schema=None, **kw):
        if schema:
            return json.dumps({"intent": "status", "topics": ["signal"], "use": "none"})
        raise OSError

    n._chat = invent
    (_, out), = chat(["What is the capital of Italy?"], n)
    assert out["reason"] == "outside"
