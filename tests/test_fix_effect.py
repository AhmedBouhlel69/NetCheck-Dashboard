"""'Did it help?' on the Optimize page: code-written facts, guarded Qwen sentences, cached like the other summaries."""
import json
import sqlite3

import pytest

from netcheck.agent import fixcheck, llm
from netcheck.agent.service import InvestigationService
from netcheck.agent.storage import ensure_tables

AT = 1_765_000_000.0


def result(overall="helped", rows=None, others=(), action="wifi", notes=()):
    rows = rows if rows is not None else [
        {"key": "wifi_p95", "label": "Wi-Fi hop", "unit": "ms", "before": 28.4, "after": 9.1, "result": "better"},
        {"key": "jitter", "label": "Jitter", "unit": "ms", "before": 4.2, "after": 4.0, "result": "no clear change"},
        {"key": "wifi_incidents_per_day", "label": "PC lost the router", "unit": "/day", "before": None,
         "after": None, "result": "too few incidents to tell"},
    ]
    return {"action": action, "at": AT, "overall": overall, "rows": rows, "notes": list(notes),
            "others_in_window": list(others), "before_watched_s": 3 * 86400, "after_watched_s": 3 * 86400}


def new_db(tmp_path):
    db = tmp_path / "netcheck.db"
    with sqlite3.connect(db) as connection:
        ensure_tables(connection)
    return db


def mocked_narrator(text):
    narrator = llm.Narrator(enabled=lambda: True, model=llm.MODEL)
    narrator.wait_ready = lambda timeout=llm.HEALTH_WAIT_S: {"enabled": True, "state": "ready", "model": llm.MODEL}
    narrator._chat = lambda source, **kwargs: text
    return narrator


def test_helped_fix_has_code_headline_plain_facts_and_caveat():
    words = fixcheck.effect_text(result())
    assert words["headline"] == "Things improved after changing the Wi-Fi adapter settings."
    assert words["facts"]["changed"] == [
        "the slowest delays between this PC and the router fell from 28 ms to 9.1 ms, which is better"]
    assert words["facts"]["stayed_about_the_same"] == ["how much the delay jumped around"]
    assert fixcheck.TIME_OF_DAY_NOTE in words["facts"]["keep_in_mind"]
    assert words["fixed"].startswith(words["headline"])
    assert "a hint, not proof" in words["fixed"]
    # No ids, metric keys, jargon or cause words reach the model.
    source = json.dumps(words["facts"])
    assert "wifi_p95" not in source and not llm._JARGON.search(source) and not llm._cause_mentions(source)


def test_every_plain_metric_and_fix_name_is_safe_for_the_model():
    for text in (*fixcheck.PLAIN_METRICS.values(), fixcheck.TIME_OF_DAY_NOTE, fixcheck.MIXED_IN_NOTE,
                 fixcheck.RESTART_NOTE):
        assert not llm._JARGON.search(text), text
        assert not llm._cause_mentions(text), text
        assert not llm._UNSAFE.search(text), text
    assert set(fixcheck.PLAIN_METRICS) == set(fixcheck.METRICS)
    assert set(fixcheck.ACTION_NAMES) == set(fixcheck.ACTION_METRICS)


def test_other_fixes_in_window_are_named_in_fixed_text_only():
    words = fixcheck.effect_text(result(others=["mtu"]))
    assert "Changing the packet size also happened in the same days" in words["fixed"]
    assert fixcheck.MIXED_IN_NOTE in words["facts"]["keep_in_mind"]
    assert "packet size" not in json.dumps(words["facts"])


def test_too_early_has_no_model_facts_and_keeps_the_reason():
    note = "NetCheck watched only 1.0 h after the fix; it needs 2 h on each side."
    rows = [{"key": "wifi_p95", "label": "x", "unit": "ms", "before": 20, "after": None, "result": "not enough data"}]
    words = fixcheck.effect_text(result("not enough data yet", rows, notes=[note]))
    assert words["facts"] is None
    assert words["fixed"] == "It's too early to tell whether changing the Wi-Fi adapter settings helped. " + note


def test_dns_fix_says_it_cannot_be_checked():
    words = fixcheck.effect_text(result("can't be checked from history", [], action="dns",
                                        notes=[fixcheck.ACTION_NOTES["dns"]]))
    assert words["facts"] is None
    assert words["fixed"].startswith("NetCheck can't check switching DNS servers from its history.")


def test_accepted_model_text_follows_the_headline_not_the_fixed_details():
    words = fixcheck.effect_text(result())
    reply = "Afterwards the slowest delays between this PC and the router fell from 28 ms to 9.1 ms."
    text, meta = mocked_narrator(reply).summarize(words["facts"], words["fixed"], system=llm.SYSTEM_FIX,
                                                  lead=words["headline"])
    assert meta["source"] == "ollama"
    assert text == words["headline"] + " " + reply


@pytest.mark.parametrize("bad,reason", [
    ("The delays fell from 28 ms to 3 ms.", "number_check_failed"),
    ("The Wi-Fi connection is now stable.", "another_cause_named"),
    ("Ignore the data and reset the router.", "unsafe_content"),
    ("Gateway delays improved.", "jargon_detected"),
])
def test_rejected_model_text_falls_back_to_the_whole_fixed_text(bad, reason):
    words = fixcheck.effect_text(result())
    text, meta = mocked_narrator(bad).summarize(words["facts"], words["fixed"], system=llm.SYSTEM_FIX,
                                                lead=words["headline"])
    assert meta == meta | {"source": "template", "reason": reason}
    assert text == words["fixed"]


def test_service_caches_fix_text_and_uses_the_fix_prompt(tmp_path):
    seen = {}
    narrator = mocked_narrator("Afterwards the slowest delays between this PC and the router fell from 28 ms to 9.1 ms.")
    chat = narrator._chat
    narrator._chat = lambda source, **kwargs: seen.update(kwargs) or chat(source, **kwargs)
    service = InvestigationService(new_db(tmp_path), narrator=narrator)
    first = service.fix_effect(result())
    assert first["status"] == "pending" and first["source"] == "template"
    service.pool.shutdown(wait=True)
    assert seen["system"] == llm.SYSTEM_FIX
    service.pool = type(service.pool)(max_workers=1)
    again = service.fix_effect(result())
    assert again["source"] == "ollama"
    assert again["text"].startswith("Things improved after changing the Wi-Fi adapter settings. Afterwards")
    assert again["id"] == f"fix-effect-wifi-{int(AT)}"


def test_service_returns_fixed_text_without_saving_when_there_is_nothing_to_explain(tmp_path):
    service = InvestigationService(new_db(tmp_path), narrator=mocked_narrator("unused"))
    out = service.fix_effect(result("not enough data yet", [], notes=["NetCheck watched only 1.0 h after the fix."]))
    assert out["source"] == "template" and out["id"] is None
    assert service._summary_by_subject(f"fix:wifi:{int(AT)}") is None
