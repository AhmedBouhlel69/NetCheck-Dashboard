"""The conversation's memory, kept by code (Phase 4)."""
import time

import pytest

from netcheck.agent import chart_dialog, chat_state
from netcheck.agent.interpreter import ChartRequest, interpret
from netcheck.agent.llm import Narrator
from tests.test_chart_dialog import FACTS, NOTES


@pytest.fixture(autouse=True)
def _clean():
    chat_state.clear()
    yield
    chat_state.clear()


def ask(cid, q, narrator=None):
    return interpret(ChartRequest(facts=FACTS, notes=NOTES, question=q, conversation=cid), narrator or Narrator())


def test_a_conversation_id_must_be_a_plain_token():
    assert chat_state.get(None) is None and chat_state.get("") is None
    assert chat_state.get("../../etc/passwd") is None and chat_state.get("x" * 80) is None
    assert chat_state.get("abc-123_DEF456").id == "abc-123_DEF456"
    with pytest.raises(ValueError):
        ChartRequest(facts=FACTS, notes=NOTES, conversation="not valid!!")


def test_state_ends_with_the_panel_and_after_30_minutes_idle(monkeypatch):
    state = chat_state.get("conv-aaaaaaaa")
    assert chat_state.count() == 1 and chat_state.end("conv-aaaaaaaa") is True and chat_state.count() == 0
    assert chat_state.end("conv-aaaaaaaa") is False
    chat_state.get("conv-bbbbbbbb")
    clock = time.monotonic()
    monkeypatch.setattr(time, "monotonic", lambda: clock + chat_state.IDLE_S + 1)
    chat_state.get("conv-cccccccc")
    assert chat_state.count() == 1, "the idle conversation was dropped when another began"
    assert state is not None


def test_the_server_remembers_the_turns_so_the_page_need_not_resend_them():
    cid = "conv-follow-up-1"
    first = ask(cid, "how's my internet ping")
    state = chat_state.get(cid)
    assert state.focus[:1] == first["sources"] and state.turns[-1]["question"] == "ping"
    assert first["answer"] not in str(state.turns)
    second = ask(cid, "tell me more")        # no history sent: "more" knows what the last answer was about
    assert second["intent"] == "more" and second["sources"] == first["sources"]
    assert second["answer"] != first["answer"]


def test_tell_me_more_keeps_giving_something_new_from_the_whole_conversation():
    cid = "conv-more-more-1"
    ask(cid, "how's my internet ping")
    seen = []
    for _ in range(3):
        out = ask(cid, "tell me more")
        seen.append(out["answer"])
    assert len(set(seen)) == len(seen), seen


def test_what_was_said_is_remembered_as_claims():
    cid = "conv-said-claims-1"
    ask(cid, "how's my internet ping")
    state = chat_state.get(cid)
    assert any(sig[3] == "ms" and sig[2] == 182.4 for sig in state.said)
    from netcheck.agent import claims as cl
    assert state.has_said(cl.read("Your internet ping spiked to 182.4 ms at 14 Dec 21:40."))
    assert not state.has_said(cl.read("Your jitter was 12 ms."))


def test_a_question_that_could_mean_two_pings_asks_which_with_both_as_buttons():
    cid = "conv-clarify-1"
    out = ask(cid, "how's my ping")
    assert out["intent"] == "clarify" and [o["label"] for o in out["clarify"]] == ["Internet ping", "Router ping"]
    assert out["sources"] == [] and "suggest" not in out
    assert chat_state.get(cid).clarify["options"] == out["clarify"]


@pytest.mark.parametrize("reply,reading", [("the router one", 1), ("router", 1), ("internet", 0), ("the first one", 0),
                                          ("second", 1), ("How's my internet ping?", 0), ("How's my router ping?", 1)])
def test_the_clarifying_question_is_answered_by_a_button_or_by_a_few_words(reply, reading):
    cid = "conv-clarify-2"
    ask(cid, "how's my ping")
    out = ask(cid, reply)
    assert out.get("intent") != "clarify" and out["sources"] == [reading], (reply, out)
    assert chat_state.get(cid).clarify is None


def test_it_asks_at_most_once_in_a_row_then_answers_the_likelier_one_and_says_so():
    cid = "conv-clarify-3"
    assert ask(cid, "how's my ping")["intent"] == "clarify"
    out = ask(cid, "and the ping?")
    assert out["intent"] == "status" and "I'll take that as your internet ping." in out["answer"]
    assert out["sources"] == [0]


def test_a_named_ping_or_a_ping_in_focus_is_not_asked_about():
    assert ask("conv-clarify-4", "how's my internet ping").get("intent") != "clarify"
    cid = "conv-clarify-5"
    ask(cid, "how's my router ping")
    assert ask(cid, "and the ping?").get("intent") != "clarify", "the last answer was about a ping: that is the one meant"


WORLD = None


def world_ask(cid, q):
    global WORLD
    from netcheck.agent import chat_eval
    WORLD = WORLD or chat_eval.World()
    return interpret(WORLD.request(q, [], cid), Narrator(), None, WORLD.now.timestamp())


def test_a_correction_asks_the_same_kind_of_question_about_the_other_reading():
    cid = "conv-correct-1"
    first = world_ask(cid, "tell me about the download")
    assert first["sources"] == [3]
    out = world_ask(cid, "no, I meant upload")
    assert out["sources"] == [4] and "upload" in out["answer"].lower()


def test_not_that_one_means_the_other_reading():
    cid = "conv-correct-2"
    world_ask(cid, "how's my internet ping")
    out = world_ask(cid, "not that one")
    assert out["intent"] == "other" and out["sources"] != [0]


def test_which_is_bigger_compares_the_last_two_readings():
    cid = "conv-compare-1"
    world_ask(cid, "tell me about the download")
    world_ask(cid, "upload?")
    out = world_ask(cid, "which is bigger")
    assert out["intent"] == "compare" and set(out["sources"]) == {3, 4}
    assert "peaked higher" in out["answer"] and out["answer"].index("download") < out["answer"].index("peaked higher")


def test_without_a_conversation_id_the_page_history_still_works():
    from netcheck.agent.chart_chat import Turn
    first = interpret(ChartRequest(facts=FACTS, notes=NOTES, question="how's my internet ping"), Narrator())
    history = [Turn(question="how's my internet ping", sources=first["sources"], answer=first["answer"], intent=first.get("intent", ""))]
    out = interpret(ChartRequest(facts=FACTS, notes=NOTES, question="tell me more", history=history), Narrator())
    assert out["intent"] == "more" and chat_state.count() == 0


def test_the_end_endpoint_forgets_a_conversation():
    from netcheck import server
    chat_state.get("conv-end-point-1")
    assert server.chat_end(server.ChatEndReq(id="conv-end-point-1")) == {"ended": True} and chat_state.count() == 0
    assert server.chat_end(server.ChatEndReq(id="conv-end-point-1")) == {"ended": False}
