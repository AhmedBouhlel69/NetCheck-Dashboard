import json

import pytest
from pydantic import ValidationError

from netcheck.agent.chart_chat import retrieve
from netcheck.agent.interpreter import ChartRequest, interpret
from netcheck.agent.llm import MODEL, Narrator


def request(question="", **fields):
    return ChartRequest(question=question, facts=[
        "Internet ping peaked at 65.85 ms, median 38.47 ms.",
        "Router ping peaked at 3 ms, median 1 ms.",
        "Upload peaked at 99 Mb/s at 02:15.",
    ], notes=[{"chart": "Latency", "meaning": "NetCheck rates the median internet ping as good."},
              {"chart": "Latency"}, {"chart": "Throughput"}], **fields)


def test_ranking_and_context():
    assert retrieve(request("When was the upload peak?")) == [2]
    assert retrieve(request("What does that mean?", history=[dict(question="Upload?", sources=[2])])) == [2]
    assert retrieve(request("And the router ping?", history=[dict(question="Upload?", sources=[2])])) == [1]
    assert retrieve(request("What about signal?")) == []
    assert retrieve(request("Compare the charts")) == [0, 2]
    with pytest.raises(ValidationError):
        request(history=[dict(question="upload", sources=[4])])


def test_local_generation_and_linked_job():
    n = Narrator()
    n.status = lambda: {"enabled": True, "state": "ready"}

    def chat(source, model, **kw):
        assert model == MODEL
        data = json.loads(source)
        assert "could not establish" in data["retrieved notes"][-1]
        assert "private" not in source
        assert "99 Mb/s" not in source and "Upload" not in source
        return "The recorded measurements are inconclusive."

    n._chat = chat
    state = {"status": "complete", "subject_id": "window:chart:1:3", "objective": "private",
             "verdict": {"cause": "not_explained", "confidence": "low"}}
    result = interpret(request("Why did my internet ping peak?"), n, state)
    assert result["source"] == "ollama" and result["sources"] == [0]


@pytest.mark.parametrize("answer", ["The peak was 100 ms.", "The internet ping is bad.",
                                    "Restart the router.", "The cause is congestion.", "The peak indicates a persistent delay.", "<b>Great.</b>"])
def test_bad_prose_keeps_citations(answer):
    n = Narrator()
    n.status = lambda: {"enabled": True, "state": "ready"}
    n._chat = lambda *a, **kw: answer
    out = interpret(request("Internet ping"), n)
    assert out["reason"] == "unverified" and out["sources"] == [0] and "answer" not in out


def test_model_off_and_out_of_scope():
    n = Narrator()
    assert interpret(request("Upload"), n)["sources"] == [2]
    assert interpret(request("What is the capital of Italy?"), n)["reason"] == "outside"


def test_investigation_retrieves_only_relevant_window_values_and_tracks_followups():
    n = Narrator()
    state = {"status": "complete", "subject_id": "window:chart:1:3", "matched_incident": None,
             "steps": [dict(check="traffic", by="model"), dict(check="mobile_radio", by="rules")],
             "window_readings": [dict(name="Jitter", count=3, unit="ms", median=33, min=1, max=90),
                                 dict(name="Router ping", count=3, unit="ms", median=1, min=1, max=1)]}

    def ask(q, **kwargs):
        return interpret(request(q, investigation_source=0, **kwargs), n, state)

    answer = ask("How was jitter then?")
    assert answer["sources"] == [0]
    assert "No incident" in answer["finding"]
    assert "Jitter median 33.00 ms" in answer["window_readings"] and "Router" not in answer["window_readings"]
    assert "Jitter" in answer["excerpt"]
    follow = ask("What does that mean?", history=[dict(question="Jitter?", sources=[0], investigation=True)])
    assert follow["window_readings"] == answer["window_readings"]
    log = ask("What checks did Qwen choose?")
    assert log["source"] == "investigation" and log["finding"] == "Qwen selected traffic."
    assert not ask("When did upload peak?")["finding"]
    assert ask("What about signal?")["reason"] == "outside"
    state["subject_id"] = "incident:55"
    assert ask("Jitter?")["reason"] == "outside"
    with pytest.raises(ValidationError):
        request(investigation_source=5)


def test_rating_after_comparison_uses_the_graded_metric():
    req = ChartRequest(
        facts=["At the highest matched ping, download was recorded.", "Internet ping peaked at 310 ms.",
               "PC download peaked at 7 Mb/s."],
        notes=[{"chart": "Live latency"},
               {"chart": "Live latency", "meaning": "NetCheck rates the median internet ping as good."},
               {"chart": "Throughput"}],
        history=[dict(question="Compare these charts", sources=[0, 2])], question="Is this bad?")
    assert retrieve(req) == [1]


def test_full_page_retrieval_is_bounded_and_earlier_clients_keep_their_limits():
    facts = ["A chart reading."] * 30 + ["Upload peaked at 15 Mb/s."]
    req = ChartRequest(facts=facts, notes=[dict(chart=str(i)) for i in range(len(facts))],
                       question="How high was upload?")
    assert retrieve(req) == [30]
    assert interpret(request("Which checks did Qwen choose?"), Narrator())["reason"] == "no_job"
    with pytest.raises(ValidationError):
        ChartRequest(facts=facts)


def test_investigation_metric_replaces_unrelated_chart_in_model_context():
    n = Narrator()
    n.status = lambda: {"enabled": True, "state": "ready"}

    def chat(source, **kwargs):
        notes = " ".join(json.loads(source)["retrieved notes"])
        assert "Jitter" in notes and "median internet ping" not in notes
        return "Jitter measures how much the delay varies between pings."

    n._chat = chat
    state = {"status": "complete", "subject_id": "window:chart:1:3", "matched_incident": None,
             "window_readings": [dict(name="Jitter", count=1, unit="ms", median=33, min=33, max=33)]}
    assert interpret(request("Jitter?", investigation_source=0), n, state)["source"] == "ollama"



# ---- Phase 0: the one-reading wording (`compose`) is checked as claims too

def _compose_with(answer, question="Internet ping", **fields):
    n = Narrator()
    n.status = lambda: {"enabled": True, "state": "ready"}
    n._chat = lambda *a, **kw: answer
    return interpret(request(question, **fields), n)


@pytest.mark.parametrize("wrong", [
    "Your median internet ping was not good.",            # polarity
    "Your median internet ping was poor.",                # rating
    "Your median router ping was good.",                  # wrong reading
    "Your peak internet ping was good.",                  # a peak is not what is rated
    "Your median internet ping was good and so was your jitter.",   # a rating given to a reading the notes don't rate
    "Your median internet ping was good, about 40 ms.",   # a number the notes don't give
    "Your median internet ping was good, but a problem.", # a verdict the notes don't give
])
def test_compose_rejects_wrong_wording_for_one_reading(wrong):
    out = _compose_with(wrong)
    assert out["reason"] == "unverified" and "answer" not in out and out["sources"] == [0]


def test_compose_accepts_a_faithful_paraphrase_and_the_claim_layer_names_what_it_rejects():
    from netcheck.agent import claims as cl
    out = _compose_with("Your median internet ping was good, and a peak only shows the slowest reply.")
    assert out["source"] == "ollama"
    notes = ["NetCheck rates the median internet ping as good. A peak tells you about the slowest reply, not how often it happened."]
    claims = [c for n in notes for c in cl.read(n)]
    assert cl.mismatch("The median internet ping was good.", claims, notes[0]) is None
    assert cl.mismatch("The median internet ping was not good.", claims, notes[0]) == "polarity"
    assert cl.mismatch("The median router ping was good.", claims, notes[0]) == "rating_moved"
    assert cl.mismatch("The median internet ping was poor.", claims, notes[0]) == "rating_moved"
    # two readings in one passage: ratings swapped between them
    two = [c for n in ["The ping was good. The jitter was poor."] for c in cl.read(n)]
    assert cl.mismatch("The ping was poor. The jitter was good.", two) == "rating_moved"
