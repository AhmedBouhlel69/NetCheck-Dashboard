"""Local, human-reviewed incident history for the planner's first choice.

Only a review of a closed incident can supply a label. A verdict, a vote on
the wording or a second investigation of the same chart cannot create one.
"""
from __future__ import annotations

import json
import sqlite3
import time

from .planner import CHECKS, FIXED_ORDER
from .storage import RETENTION_S

VERSION = 1
MAX_MATCHES = 5
CAUSES = tuple(dict.fromkeys(c for check in CHECKS.values() for c in check["causes"]))

# One canonical job per incident, including investigations saved before reviews existed.
_CLOSED = """
    FROM investigations j JOIN incidents i ON i.id = j.incident_id
    WHERE j.kind = 'investigation' AND j.subject_id = 'incident:' || i.id
      AND j.status IN ('complete', 'budget_exhausted') AND j.expires_at > ?
      AND i.end IS NOT NULL AND i.end > ? AND i.end <= ?
"""


def review(db: sqlite3.Connection, job_id: str, cause: str | None) -> dict:
    """Replace a review, or withdraw it with an explicit null. Never edit the verdict."""
    if cause is not None and cause not in CAUSES:
        raise ValueError("Choose a known incident cause or clear the review.")
    now = time.time()
    row = db.execute("SELECT i.id, i.end, j.expires_at " + _CLOSED + " AND j.id = ?",
                     (now, now - RETENTION_S, now, job_id)).fetchone()
    if not row:
        raise LookupError("No completed investigation for a recent closed incident.")
    iid, end, expiry = row
    if cause is None:
        db.execute("DELETE FROM investigation_reviews WHERE incident_id = ?", (iid,))
    else:
        db.execute("""
            INSERT INTO investigation_reviews (incident_id, investigation_id, cause, reviewed_at, expires_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(incident_id) DO UPDATE SET investigation_id=excluded.investigation_id,
                cause=excluded.cause, reviewed_at=excluded.reviewed_at, expires_at=excluded.expires_at
        """, (iid, job_id, cause, now, min(expiry, end + RETENTION_S)))
    return {"incident_id": iid, "cause": cause}


def _signature(start, end, loss):
    # Only alarm data available before choosing a check. No later findings or verdicts.
    duration = end - start
    return (duration >= 60, duration >= 300, loss > 0, loss >= 50, loss >= 100)


def recall(db: sqlite3.Connection, state: dict, available: list[str]) -> dict | None:
    """Return aggregate check counts for up to five earlier, similar incidents."""
    iid = state.get("incident_id") or state.get("matched_incident")
    if not iid or len(available) < 2:
        return None
    # Legacy histories and simulator databases predate gateway tracking.
    gateway = "gw_mac" if any(r[1] == "gw_mac" for r in db.execute("PRAGMA table_info(incidents)")) else "NULL"
    target = db.execute(f"SELECT start, end, kind, max_loss, {gateway} FROM incidents WHERE id = ?", (iid,)).fetchone()
    if not target:
        return None
    start, end, kind, loss, network = target
    if end is None or loss is None or end > state["created_at"]:
        return None
    signature = _signature(start, end, loss)
    now = time.time()
    rows = db.execute(f"""
        SELECT i.start, i.end, i.max_loss, r.cause
        FROM investigation_reviews r JOIN incidents i ON i.id = r.incident_id
        JOIN investigations j ON j.id = r.investigation_id AND j.incident_id = i.id
        WHERE i.id != ? AND i.kind = ? AND i.end <= ? AND {gateway} IS ?
          AND r.reviewed_at <= ? AND r.expires_at > ? AND j.expires_at > ?
          AND j.kind = 'investigation' AND j.status IN ('complete', 'budget_exhausted')
        ORDER BY i.end DESC, i.id DESC
    """, (iid, kind, start, network, state["created_at"], now, now))
    counts = {}
    cases = 0
    for past_start, past_end, past_loss, cause in rows:
        if past_loss is None or _signature(past_start, past_end, past_loss) != signature:
            continue
        relevant = [name for name in available if cause in CHECKS[name]["causes"]]
        if relevant:
            for name in relevant:
                counts[name] = counts.get(name, 0) + 1
            cases += 1
            if cases == MAX_MATCHES:
                break
    if not cases:
        return None
    return {"version": VERSION, "cases": cases, "checks": counts,
            "baseline": next(name for name in FIXED_ORDER if name in available)}


def overview(db: sqlite3.Connection, incident_ids: list[int]) -> dict:
    """Score first-check relevance on later reviews of the same jobs as the incident log."""
    items = {}
    result = {"items": items, "causes": CAUSES, "reviewed": 0, "scored": 0, "model_hits": 0, "baseline_hits": 0}
    if not incident_ids:
        return result
    now = time.time()
    marks = ",".join("?" for _ in incident_ids)
    rows = db.execute("""
        SELECT i.id, j.id, j.state_json,
            (SELECT cause FROM investigation_reviews WHERE investigation_id = j.id AND expires_at > ?)
        """ + _CLOSED + f" AND i.id IN ({marks}) ORDER BY j.updated_at DESC",
        (now, now, now - RETENTION_S, now, *incident_ids))
    for iid, job_id, raw, label in rows:
        if iid in items:
            continue
        try:
            state = json.loads(raw)
        except (TypeError, ValueError):
            continue
        if not isinstance(state, dict) or not state.get("verdict"):
            continue
        item = items[iid] = {"id": job_id, "suggested": state["verdict"].get("cause"), "cause": label}
        result["reviewed"] += int(label in CAUSES)
        history = (state.get("planner") or {}).get("memory") or {}
        first, baseline = history.get("first"), history.get("baseline")
        if history.get("version") != VERSION or first not in CHECKS or baseline not in CHECKS:
            continue
        item["memory"] = history
        if label in CAUSES:
            result["scored"] += 1
            result["model_hits"] += int(label in CHECKS[first]["causes"])
            result["baseline_hits"] += int(label in CHECKS[baseline]["causes"])
    return result
