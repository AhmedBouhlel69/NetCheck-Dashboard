"""Code's own voice (Phase 3): openers, links, small talk and follow-up buttons never change what an answer claims."""
import itertools

import pytest

from netcheck.agent import chart_chat, chart_dialog, voice
from netcheck.agent import claims as cl
from netcheck.agent.interpreter import ChartRequest
from tests.test_chart_dialog import PING_TURN, QUESTIONS, SNAPSHOTS, chat

_FRAME_INTENTS = list(voice.OPENERS)


def _plans():
    for (name, (facts, notes)), question in itertools.product(SNAPSHOTS.items(), QUESTIONS):
        req = ChartRequest(facts=facts, notes=notes, question=question,
                           history=PING_TURN if name in ("busy", "quiet", "rated") and question in ("tell me more", "explain like I'm 5", "what about the other one") else [])
        try:
            plan = chart_dialog.period_plan(req) or chart_dialog.plan(req, chart_dialog.understand(req), chart_chat.retrieve(req))
        except Exception:
            continue
        if plan:
            yield name, question, req, plan


def test_every_variant_makes_exactly_the_claims_the_plain_points_make():
    checked, shapes, openers = 0, set(), set()
    for name, question, req, plan in _plans():
        act = next((chart_dialog._USE_LABEL[k] for k, p in chart_dialog._USE_RE.items() if p.search(question)), "") if plan.intent == "use" else ""
        plain = " ".join(plan.points)
        want = cl.read(plain)
        for opener, links in voice.candidates(plan.intent, question, "", plan.points, act):
            assert chart_dialog.frame_problem(opener, question) is None, (opener, question)
            for link in links:
                assert chart_dialog.frame_problem(link, question) is None, link
            text = voice.assemble(opener, links, plan.points)
            assert cl.read(text) == want, (name, question, opener, text)
            assert chart_dialog.claim_check(text, plan.points, plan.claims) is None, (name, question, text)
            checked += 1
            shapes.add(plan.intent)
            openers.add(opener)
    assert checked >= 200, checked
    assert {"overview", "problems", "use", "status", "more", "simplify", "other"} <= shapes, shapes
    assert len(openers) >= 20


def test_each_answer_shape_has_three_or_four_openers_and_the_links_are_varied():
    for shape, options in voice.OPENERS.items():
        assert 3 <= len(options) <= 4, shape
        assert len(set(options)) == len(options)
    assert len(voice.LINKS) >= 4
    for options in (voice.THANKS, voice.HELLO, voice.CHATTER):
        assert 3 <= len(options) <= 4


def test_openers_and_links_state_nothing():
    for options in (*voice.OPENERS.values(), voice.LINKS):
        for text in options:
            filled = text.format(act="gaming")
            assert chart_dialog.frame_problem(filled, "is it good for gaming?") is None, filled


def test_the_same_turn_always_gets_the_same_wording_and_two_turns_in_a_row_never_match():
    for question in ("is my connection ok", "anything weird?", "is this good enough for online gaming?", "hi", "thanks"):
        first = chat([question])[0]
        again = chat([question])[0]
        assert first[0] == again[0], "a replay of the same turn is repeatable"
        raw = [out["answer"] for _, out in chat([question, question])]
        assert raw[0] != raw[1], (question, raw)


def test_small_talk_has_variants_and_never_repeats_itself():
    seen = set()
    for q in ("thanks", "thank you!", "thx", "cheers", "ty so much"):
        seen.add(chat([q])[0][1]["answer"])
    assert len(seen) >= 3
    for q in ("thanks", "hi", "ok cool"):
        a, b = (out["answer"] for _, out in chat([q, q]))
        assert a != b, q


@pytest.mark.parametrize("question", ["is my connection ok", "anything weird?", "how's my internet ping", "is this good enough for online gaming?",
                                      "tell me more", "thanks", "hi", "what can you do"])
def test_every_suggested_follow_up_is_a_question_the_patterns_understand(question):
    (answer, out), = chat([question])
    assert out.get("suggest"), "an answer offers what is worth asking next"
    assert len(out["suggest"]) <= 3
    asked = {question.lower()}
    for item in out["suggest"]:
        assert item["label"] and item["question"].lower() not in asked
        ask = chart_dialog.understand(ChartRequest(facts=SNAPSHOTS["busy"][0], notes=SNAPSHOTS["busy"][1], question=item["question"],
                                                   history=PING_TURN))
        assert ask.intent != "unknown", item
        follow = chat([question, item["question"]])[1]
        assert follow[1].get("answer") and follow[1].get("reason") != "outside", (question, item)


def test_a_use_answer_offers_the_other_activities_not_the_one_just_asked():
    (answer, out), = chat(["is this good enough for online gaming?"])
    asked = [s["question"] for s in out["suggest"]]
    assert not any("gaming" in q for q in asked) and any("video calls" in q for q in asked)


def test_the_voice_falls_back_to_the_plain_points_when_a_variant_would_change_a_claim(monkeypatch):
    req = ChartRequest(facts=SNAPSHOTS["busy"][0], notes=SNAPSHOTS["busy"][1], question="is my connection ok")
    plan = chart_dialog.plan(req, chart_dialog.understand(req), chart_chat.retrieve(req))
    monkeypatch.setattr(voice, "OPENERS", {**voice.OPENERS, "overview": ["Your ping was great, at 9 ms."] * 4})
    assert chart_dialog.voiced(plan, req.question) == " ".join(plan.points)


def test_a_per_chart_answer_asked_twice_is_not_repeated_word_for_word():
    texts = [out["answer"] for _, out in chat(["how's my ping"] * 4)]
    assert all(a != b for a, b in zip(texts, texts[1:])), texts


def test_an_opener_is_not_repeated_when_the_conversation_keeps_only_fingerprints():
    from netcheck.agent import investigation_state as inv
    first = voice.candidates("overview", "how is it", "", ["Your ping was good."])[0][0]
    previous = inv.memory(first + " Your ping was good.")
    assert first not in previous and voice.said(first, previous)
    assert voice.candidates("overview", "how is it", previous, ["Your ping was good."])[0][0] != first
    assert voice.pick(["Hello.", "Hi there."], inv.memory("Hello."), "talk", "hi") == "Hi there."
