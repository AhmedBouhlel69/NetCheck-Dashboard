"""Human-reviewed incident history: reviews, recall of similar incidents and expiry."""
import json
import sqlite3
import time

import pytest

from netcheck.agent import memory, planner
from netcheck.agent.storage import RETENTION_S, ensure_tables

NOW = time.time()
CHECK = "router_health"
CAUSE = planner.CHECKS[CHECK]["causes"][0]
OTHER_CHECK = next(name for name in planner.FIXED_ORDER if CAUSE not in planner.CHECKS[name]["causes"])


@pytest.fixture
def db():
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE incidents (id INTEGER PRIMARY KEY, start REAL, end REAL, kind TEXT, worst_rtt REAL, "
                "max_loss REAL, samples INTEGER)")
    ensure_tables(con, NOW)
    return con


def add_incident(con, iid, end_ago, minutes=10, loss=100.0, kind="outage"):
    end = NOW - end_ago
    con.execute("INSERT INTO incidents (id, start, end, kind, max_loss) VALUES (?,?,?,?,?)",
                (iid, end - minutes * 60, end, kind, loss))
    con.execute("INSERT INTO investigations (id, kind, incident_id, subject_id, state_json, status, created_at, "
                "updated_at, expires_at) VALUES (?,?,?,?,?,?,?,?,?)",
                (f"job{iid}", "investigation", iid, f"incident:{iid}", json.dumps({"verdict": {"cause": CAUSE}}),
                 "complete", end, end, NOW + RETENTION_S))
    return f"job{iid}"


def test_review_rejects_unknown_cause_and_unknown_job(db):
    job = add_incident(db, 1, 3600)
    with pytest.raises(ValueError):
        memory.review(db, job, "not_a_cause")
    with pytest.raises(LookupError):
        memory.review(db, "missing", CAUSE)


def test_review_saves_replaces_and_withdraws(db):
    job = add_incident(db, 1, 3600)
    assert memory.review(db, job, CAUSE) == {"incident_id": 1, "cause": CAUSE}
    other = next(c for c in memory.CAUSES if c != CAUSE)
    memory.review(db, job, other)
    assert db.execute("SELECT cause FROM investigation_reviews").fetchall() == [(other,)]
    memory.review(db, job, None)
    assert db.execute("SELECT COUNT(*) FROM investigation_reviews").fetchone()[0] == 0


def test_an_ongoing_incident_cannot_be_reviewed(db):
    job = add_incident(db, 1, 3600)
    db.execute("UPDATE incidents SET end = NULL")
    with pytest.raises(LookupError):
        memory.review(db, job, CAUSE)


def state_for(iid):
    # created after the reviews were saved: a review made later must not leak into an earlier investigation
    return {"incident_id": iid, "created_at": time.time() + 1, "steps": []}


def test_recall_counts_only_similar_reviewed_incidents(db):
    for iid in (1, 2, 3):
        memory.review(db, add_incident(db, iid, 86400 * (10 - iid)), CAUSE)
    add_incident(db, 4, 86400 * 5, minutes=1, loss=10.0)     # unreviewed and not similar
    current = add_incident(db, 9, 60)
    recalled = memory.recall(db, state_for(9), list(planner.FIXED_ORDER))
    assert recalled["cases"] == 3
    assert recalled["checks"][CHECK] == 3
    assert recalled["baseline"] == planner.FIXED_ORDER[0]
    assert current == "job9"


def test_recall_ignores_dissimilar_unreviewed_and_withdrawn_cases(db):
    memory.review(db, add_incident(db, 1, 86400 * 5, minutes=1, loss=10.0), CAUSE)   # different signature
    add_incident(db, 2, 86400 * 4)                                                   # never reviewed
    withdrawn = add_incident(db, 3, 86400 * 3)
    memory.review(db, withdrawn, CAUSE)
    memory.review(db, withdrawn, None)
    add_incident(db, 9, 60)
    assert memory.recall(db, state_for(9), list(planner.FIXED_ORDER)) is None


def test_recall_needs_a_choice_and_a_finished_incident(db):
    memory.review(db, add_incident(db, 1, 86400), CAUSE)
    add_incident(db, 9, 60)
    assert memory.recall(db, state_for(9), [CHECK]) is None          # only one check available: nothing to prioritise
    assert memory.recall(db, {"created_at": NOW, "steps": []}, list(planner.FIXED_ORDER)) is None
    db.execute("UPDATE incidents SET end = NULL WHERE id = 9")
    assert memory.recall(db, state_for(9), list(planner.FIXED_ORDER)) is None


def test_a_review_saved_after_the_investigation_started_is_not_used(db):
    add_incident(db, 9, 60)
    state = {"incident_id": 9, "created_at": time.time() - 5, "steps": []}
    memory.review(db, add_incident(db, 1, 86400), CAUSE)
    assert memory.recall(db, state, list(planner.FIXED_ORDER)) is None


def test_recall_returns_at_most_five_cases(db):
    for iid in range(1, 9):
        memory.review(db, add_incident(db, iid, 86400 * (20 - iid)), CAUSE)
    add_incident(db, 20, 60)
    assert memory.recall(db, state_for(20), list(planner.FIXED_ORDER))["cases"] == memory.MAX_MATCHES


def test_expired_reviews_are_removed_and_not_recalled(db):
    memory.review(db, add_incident(db, 1, 86400), CAUSE)
    add_incident(db, 9, 60)
    db.execute("UPDATE investigation_reviews SET expires_at = ?", (NOW - 1,))
    assert memory.recall(db, state_for(9), list(planner.FIXED_ORDER)) is None
    ensure_tables(db, NOW)
    assert db.execute("SELECT COUNT(*) FROM investigation_reviews").fetchone()[0] == 0


def test_overview_scores_the_first_check_against_the_review(db):
    job = add_incident(db, 1, 3600)
    db.execute("UPDATE investigations SET state_json = ? WHERE id = ?", (json.dumps(
        {"verdict": {"cause": CAUSE},
         "planner": {"memory": {"version": memory.VERSION, "first": CHECK, "baseline": OTHER_CHECK, "cases": 2,
                                "checks": {CHECK: 2}}}}), job))
    assert memory.overview(db, [1])["reviewed"] == 0
    memory.review(db, job, CAUSE)
    result = memory.overview(db, [1])
    assert (result["reviewed"], result["scored"], result["model_hits"], result["baseline_hits"]) == (1, 1, 1, 0)
    assert result["items"][1]["cause"] == CAUSE
    assert memory.overview(db, [])["items"] == {}
