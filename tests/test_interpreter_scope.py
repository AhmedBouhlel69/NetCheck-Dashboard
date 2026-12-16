"""What the Interpreter must not answer from the wrong readings: other periods, fixes, typos, questions about itself."""
from datetime import datetime

import pytest

from netcheck.agent import chart_dialog
from netcheck.agent.interpreter import ChartRequest, interpret
from netcheck.agent.llm import Narrator

from test_chart_dialog import FACTS, NOTES

# Wednesday 16 Dec 2026, noon. The snapshot's ping spike is on Monday 14 Dec at 21:40.
NOW = datetime(2026, 12, 16, 12, 0).timestamp()
WEEK = dict(chart="Internet uptime", check="Check the incident log.",
            uptime=dict(period="7d", pct=99.2, outages=5, down_s=900, active=False))
WEEK_FACT = "Uptime over 7 days was 99.2%, with 5 outages lasting 15m 0s in total."


def ask(question, facts=FACTS, notes=NOTES):
    return interpret(ChartRequest(facts=facts, notes=notes, question=question), Narrator(), now=NOW)


@pytest.mark.parametrize("question", ["how was my internet last week?", "what happened yesterday evening?",
                                      "any problems last night?", "how was it 5 days ago"])
def test_a_period_the_readings_dont_reach_is_not_answered_from_them(question):
    out = ask(question)
    assert out["intent"] == "period" and out["sources"] == []
    assert "can't tell you how it went" in out["answer"] and "Analyst" in out["answer"]
    assert "182.4" not in out["answer"]


def test_a_period_with_a_timed_reading_answers_from_that_reading_only():
    out = ask("what happened on Monday?")
    # The internet ping, router ping and download peaks were all on Monday; the 24-hour uptime is not timed.
    assert out["intent"] == "period" and out["sources"] == [0, 1, 3]
    assert out["answer"].startswith("From Monday, the charts you picked show this.")
    assert "182.4 ms at 14 Dec 21:40" in out["answer"] and "outages" not in out["answer"]
    assert "can't tell you about the rest of Monday" in out["answer"]


def test_an_uptime_reading_for_exactly_that_period_answers_it():
    out = ask("how was my uptime over the past 7 days?", FACTS + [WEEK_FACT], NOTES + [WEEK])
    assert out["intent"] == "period" and out["sources"] == [5]
    assert "uptime over the last 7 days" in out["answer"] and "5 internet outages" in out["answer"]


def test_calendar_last_week_says_the_7_day_reading_is_only_the_closest():
    out = ask("how was my internet last week?", FACTS + [WEEK_FACT], NOTES + [WEEK])
    assert out["answer"].startswith("The charts you picked don't show last week (Mon 7 Dec")
    assert "The closest reading: your internet uptime over the last 7 days" in out["answer"]


@pytest.mark.parametrize("question", ["is my connection ok", "will netflix buffer tonight?", "how is my ping today?",
                                      "any drops in the last hour?"])
def test_recent_and_future_questions_go_the_usual_way(question):
    assert ask(question).get("intent") != "period"


@pytest.mark.parametrize("typo,fixed", [("how is my pign", "how is my ping"), ("uptim today?", "uptime today?"),
                                        ("any packt loss", "any packet loss"), ("donwload speed", "download speed"),
                                        ("lantency ok?", "latency ok?"), ("rooter ok?", "router ok?")])
def test_misspelt_network_words_are_corrected(typo, fixed):
    assert chart_dialog.correct(typo) == fixed


@pytest.mark.parametrize("text", ["is the internet down", "I lost connection", "do I lose packets", "is it lagging",
                                  "my phone in the room", "less lag please", "the outages"])
def test_real_words_and_word_forms_are_left_alone(text):
    assert chart_dialog.correct(text) == text


def test_typo_questions_are_answered_like_the_word_they_meant():
    assert ask("how is my pign")["answer"] == ask("how is my ping")["answer"]
    assert "uptime" in ask("uptim today?")["answer"]


@pytest.mark.parametrize("question", ["did my last fix help?", "did the optimize changes make it better?"])
def test_fix_questions_point_to_optimize(question):
    out = ask(question)
    assert out["intent"] == "fixcheck" and out["sources"] == [] and "Optimize" in out["answer"]


@pytest.mark.parametrize("question", ["who are you?", "can you help me?", "what can you do", "help"])
def test_questions_about_the_interpreter_get_a_help_reply(question):
    out = ask(question)
    assert out["intent"] == "help" and out["answer"].startswith("I'm NetCheck's Interpreter.")


def test_help_words_inside_a_real_question_are_not_a_help_request():
    assert ask("can you help me understand my ping?").get("intent") != "help"


def test_pointing_at_a_shown_reading_answers_about_it_with_its_real_time():
    out = ask("so whats with that spike last night")
    assert out.get("intent") != "period" and "182.4 ms at 14 Dec 21:40" in out["answer"]


def test_a_long_window_up_to_now_is_not_fully_covered():
    out = ask("uptime in the last 90 days?")
    assert out["reason"] == "outside" and out["sources"] == []
    assert out["answer"].startswith("The charts you picked don't cover the whole of the last 90 days")
