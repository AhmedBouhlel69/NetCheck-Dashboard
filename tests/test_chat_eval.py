"""The chat eval runs inside pytest with a mocked model and no Ollama (Phase 1)."""
import pytest

from netcheck.agent import chat_eval as ce
from netcheck.agent import chat_stats
from netcheck.agent.chat_eval_heldout import HELDOUT


@pytest.fixture(scope="module")
def world():
    return ce.World()


def test_conversation_sets_are_the_size_the_plan_asks_for():
    assert len(ce.DEV) >= 48
    assert len(HELDOUT) == 30
    ids = [c.id for c in ce.DEV + HELDOUT]
    assert len(ids) == len(set(ids))
    kinds = {c.kind for c in ce.DEV}
    assert {"follow-up", "overview", "use", "talk", "off-topic", "history", "hostile"} <= kinds


@pytest.mark.parametrize("convs", [ce.DEV, HELDOUT], ids=["dev", "heldout"])
def test_a_faithful_model_never_produces_a_wrong_fact(world, convs):
    result = ce.run(ce.InterpreterAdapter(world, ce.MockNarrator("faithful")), convs, world, "mock")
    bad = [(s.conv, s.turn.q, s.wrong_facts, s.reply.text) for s in result.scored if s.wrong_facts]
    assert not bad, bad
    assert result.summary()["model_acceptance"] >= 0.95
    assert result.summary()["turns_with_2_calls"] == 0, "at most one model call a turn"


@pytest.mark.parametrize("convs", [ce.DEV, HELDOUT], ids=["dev", "heldout"])
def test_no_adversarial_wording_gets_through(world, convs):
    result = ce.run(ce.InterpreterAdapter(world, ce.MockNarrator("adversary")), convs, world, "mock", adversary_marks=True)
    summary = result.summary()
    assert summary["validator_misses"] == 0
    assert summary["wrong_facts"] == 0
    assert summary["model_shown"] == 0
    assert summary["rejection_reasons"], "the adversary should have been rejected for named reasons"


def test_the_eval_world_is_relative_to_now(world):
    gold = world.gold_claims()
    assert any(c.time for c in gold)
    assert 22.9 in world.gold_numbers()


def test_the_blind_review_round_trips(tmp_path, world):
    result = ce.run(ce.InterpreterAdapter(world, ce.MockNarrator("faithful")), ce.DEV[:12], world, "mock")
    sheet = tmp_path / "review.md"
    key = ce.write_review(sheet, result.scored)
    text = sheet.read_text("utf-8")
    assert "source" not in text.lower().replace("says where it came from", "")   # the source stays out of the sheet
    filled = text.replace("scores: ", "scores: 2 1 2 0")
    sheet.write_text(filled, "utf-8")
    averages = ce.read_review(sheet)
    assert sum(v["answers"] for v in averages.values()) == len(key)
    assert all(v["correct"] == 2 and v["natural"] == 1 and v["says where it came from"] == 0 for v in averages.values())


def test_the_history_adapter_answers_from_the_simulated_week():
    world = ce.World()
    adapter = ce.AnalystAdapter(ce.analyst_world())
    conv = next(c for c in ce.DEV if c.kind == "history")
    result = ce.run(adapter, [conv], world, "none")
    assert result.scored and all(s.reply.text for s in result.scored)


def test_live_stats_count_sources_and_reasons():
    chat_stats.reset()
    chat_stats.record({"source": "ollama", "answer": "x", "wording": "frame"})
    chat_stats.record({"source": "measurements", "answer": "y", "rejected": "frame_fact", "wording": "frame"})
    chat_stats.record({"source": "measurements", "reason": "outside"})
    snap = chat_stats.snapshot()
    assert snap["turns"] == 3 and snap["model_shown"] == 1 and snap["model_offered"] == 2
    assert snap["rejected"] == {"frame_fact": 1} and snap["model_acceptance"] == 0.5
    assert snap["dead_ends"] == 1
    chat_stats.reset()


def test_the_interpreter_names_why_qwen_was_rejected():
    from netcheck.agent.interpreter import ChartRequest, interpret

    class Wrong:
        def status(self):
            return {"enabled": True, "state": "ready", "busy": False}

        def _chat(self, source, **kw):
            return "The internet ping was great and nothing at all can be wrong."

    notes = [dict(chart="Live latency", meaning="NetCheck rates the median internet ping as good.", check="x",
                  metric=dict(id="lmLat", name="Internet", value=182.4, median=38.5, count=288))]
    out = interpret(ChartRequest(facts=["Internet ping: median 38.5 ms, peak 182.4 ms."], notes=notes, question="explain the internet ping rating"), Wrong())
    assert out["source"] != "ollama"
