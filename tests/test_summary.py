import json
import sqlite3
from datetime import datetime, timedelta

from netcheck.agent.service import InvestigationService
from netcheck.agent.storage import ensure_tables
from netcheck.agent.timeline import summarize_period


def _local_ts(days_ago, hour, now):
    anchor = datetime.fromtimestamp(now).replace(hour=hour, minute=0, second=0, microsecond=0)
    return (anchor - timedelta(days=days_ago)).timestamp()


def test_period_summary_counts_buckets_causes_change_and_duration():
    now = datetime(2025, 1, 15, 12, 0).timestamp()
    incidents = [
        {"id": 1, "start": _local_ts(1, 20, now), "end": _local_ts(1, 20, now) + 600,
         "kind": "down", "cause": "lte_fallback"},
        {"id": 2, "start": _local_ts(2, 2, now), "end": _local_ts(2, 2, now) + 1200,
         "kind": "degraded", "cause": "lte_fallback"},
        {"id": 3, "start": _local_ts(8, 8, now), "end": _local_ts(8, 8, now) + 300,
         "kind": "down", "cause": "weak_signal"},
    ]
    result = summarize_period([{"incident_facts": incidents}], days=7, now=now)
    current, previous = result["facts"]["current"], result["facts"]["previous"]
    assert current["incident_count"] == 2
    assert current["cause_counts"] == {"the router dropping from 5G to 4G": 2}
    assert current["time_of_day"] == {"evening": 1, "night": 1}
    assert current["down_seconds"] == 600
    assert current["degraded_seconds"] == 1200
    assert current["most_common_cause_share_percent"] == 100
    assert previous["incident_count"] == 1
    assert result["facts"]["change_incidents"] == 1
    assert "10 min 00 s without internet" in result["facts"]["time_without_internet_or_bad_connection"]
    assert "20 min 00 s with a connection too poor to use" in result["facts"]["time_without_internet_or_bad_connection"]
    assert "the router dropping from 5G to 4G" in result["fallback"]


def test_empty_period_uses_fixed_fallback():
    now = datetime(2025, 1, 15, 12, 0).timestamp()
    result = summarize_period([], days=7, now=now)
    assert result["facts"]["current"]["incident_count"] == 0
    assert result["fallback"] == "No problems were recorded in the last 7 days."


def test_common_cause_share_uses_all_incidents():
    now = datetime(2025, 1, 15, 12, 0).timestamp()
    incidents = [
        {"id": 1, "start": _local_ts(1, 20, now), "end": _local_ts(1, 20, now) + 60,
         "kind": "down", "cause": "lte_fallback"},
        {"id": 2, "start": _local_ts(2, 2, now), "end": _local_ts(2, 2, now) + 60,
         "kind": "down", "cause": "lte_fallback"},
        {"id": 3, "start": _local_ts(3, 8, now), "end": _local_ts(3, 8, now) + 60,
         "kind": "down", "cause": None},
    ]
    result = summarize_period([{"incident_facts": incidents}], days=7, now=now)
    assert result["facts"]["current"]["most_common_cause_share_percent"] == 67


def test_feedback_saves_the_exact_displayed_summary_and_facts(tmp_path):
    db = tmp_path / "feedback.db"
    with sqlite3.connect(db) as connection:
        ensure_tables(connection)
    service = InvestigationService(db)
    try:
        now = datetime.now().timestamp()
        service._save_summary({"id": "weekly-summary-test", "subject_id": "week:2025-W03",
                               "status": "complete", "text": "Older cached text", "facts": {"old": True},
                               "created_at": now, "updated_at": now})
        shown_facts = {"current": {"incident_count": 2}}
        service.record_feedback("weekly-summary-test", -1, "The text that was displayed.", shown_facts)
        with sqlite3.connect(db) as connection:
            row = connection.execute("SELECT text, facts_json, vote FROM narrator_feedback").fetchone()
        assert row == ("The text that was displayed.", json.dumps(shown_facts), -1)
    finally:
        service.shutdown()
