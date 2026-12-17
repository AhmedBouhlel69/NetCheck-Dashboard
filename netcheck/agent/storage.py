"""SQLite storage for investigation state and timeline links.

Only new tables are created. Existing Theta history tables are left intact,
and rows written here expire after 90 days.
"""
from __future__ import annotations

import json
import sqlite3
import time
from typing import Any

RETENTION_S = 90 * 24 * 60 * 60


def ensure_tables(connection: sqlite3.Connection, now: float | None = None) -> None:
    """Create Phase 2 tables if needed and remove expired records."""
    connection.executescript("""
        CREATE TABLE IF NOT EXISTS investigations (
            id TEXT PRIMARY KEY,
            kind TEXT NOT NULL DEFAULT 'investigation',
            incident_id INTEGER,
            subject_id TEXT,
            objective TEXT,
            window_start REAL,
            window_end REAL,
            state_json TEXT NOT NULL,
            status TEXT NOT NULL,
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL,
            expires_at REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_investigations_incident ON investigations(incident_id, updated_at);
        CREATE INDEX IF NOT EXISTS idx_investigations_expiry ON investigations(expires_at);
        CREATE TABLE IF NOT EXISTS incident_links (
            group_id TEXT NOT NULL,
            incident_id INTEGER NOT NULL,
            component TEXT NOT NULL,
            signature TEXT,
            linked_at REAL NOT NULL,
            expires_at REAL NOT NULL,
            PRIMARY KEY (group_id, incident_id)
        );
        CREATE INDEX IF NOT EXISTS idx_incident_links_incident ON incident_links(incident_id, linked_at);
        CREATE INDEX IF NOT EXISTS idx_incident_links_expiry ON incident_links(expires_at);
        CREATE TABLE IF NOT EXISTS narrator_feedback (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            investigation_id TEXT NOT NULL,
            text TEXT NOT NULL,
            facts_json TEXT NOT NULL,
            vote INTEGER NOT NULL CHECK (vote IN (-1, 1)),
            created_at REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_narrator_feedback_time ON narrator_feedback(created_at);
        CREATE TABLE IF NOT EXISTS investigation_reviews (
            incident_id INTEGER PRIMARY KEY,
            investigation_id TEXT NOT NULL UNIQUE,
            cause TEXT NOT NULL,
            reviewed_at REAL NOT NULL,
            expires_at REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_investigation_reviews_expiry ON investigation_reviews(expires_at);
    """)
    columns = {row[1] for row in connection.execute("PRAGMA table_info(investigations)")}
    if "subject_id" not in columns:
        connection.execute("ALTER TABLE investigations ADD COLUMN subject_id TEXT")
    connection.execute("CREATE INDEX IF NOT EXISTS idx_investigations_subject ON investigations(subject_id, updated_at)")
    now = time.time() if now is None else float(now)
    connection.execute("DELETE FROM investigations WHERE expires_at <= ?", (now,))
    connection.execute("DELETE FROM investigation_reviews WHERE expires_at <= ?", (now,))
    connection.execute("DELETE FROM incident_links WHERE expires_at <= ?", (now,))


def save_state(connection: sqlite3.Connection, state: dict[str, Any], kind: str = "investigation",
               now: float | None = None) -> None:
    now = time.time() if now is None else float(now)
    window = state.get("window") if isinstance(state.get("window"), dict) else {}
    incident_id = state.get("incident_id")
    try:
        incident_id = int(incident_id) if incident_id is not None else None
    except (TypeError, ValueError):
        incident_id = None
    created = float(state.get("created_at", now))
    updated = float(state.get("updated_at", now))
    subject_id = state.get("subject_id")
    if subject_id is None and incident_id is not None:
        subject_id = f"incident:{incident_id}"
    connection.execute("""
        INSERT INTO investigations
            (id, kind, incident_id, subject_id, objective, window_start, window_end, state_json, status,
             created_at, updated_at, expires_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            kind=excluded.kind, incident_id=excluded.incident_id, subject_id=excluded.subject_id, objective=excluded.objective,
            window_start=excluded.window_start, window_end=excluded.window_end,
            state_json=excluded.state_json, status=excluded.status,
            updated_at=excluded.updated_at, expires_at=excluded.expires_at
    """, (str(state["id"]), kind, incident_id, subject_id, str(state.get("objective", ""))[:300],
          window.get("start"), window.get("end"), json.dumps(state, ensure_ascii=False),
          str(state.get("status", "pending")), created, updated, now + RETENTION_S))


def load_state(connection: sqlite3.Connection, investigation_id: str) -> dict[str, Any] | None:
    row = connection.execute("SELECT state_json FROM investigations WHERE id = ? AND kind = ?",
                             (str(investigation_id), "investigation")).fetchone()
    if not row:
        return None
    try:
        value = json.loads(row[0])
    except (TypeError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def load_state_for_subject(connection: sqlite3.Connection, subject_id: str) -> dict[str, Any] | None:
    row = connection.execute("SELECT state_json FROM investigations WHERE kind = ? AND subject_id = ? ORDER BY updated_at DESC LIMIT 1",
                             ("investigation", str(subject_id))).fetchone()
    if not row:
        return None
    try:
        value = json.loads(row[0])
    except (TypeError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def investigation_states(connection: sqlite3.Connection, incident_ids: list[int]) -> list[dict[str, Any]]:
    if not incident_ids:
        return []
    marks = ",".join("?" for _ in incident_ids)
    rows = connection.execute(
        f"SELECT state_json FROM investigations WHERE kind = ? AND incident_id IN ({marks}) ORDER BY updated_at DESC",
        ("investigation", *[int(i) for i in incident_ids]),
    ).fetchall()
    out = []
    for row in rows:
        try:
            value = json.loads(row[0])
        except (TypeError, ValueError):
            continue
        if isinstance(value, dict):
            out.append(value)
    return out


def save_links(connection: sqlite3.Connection, group_id: str, incident_ids: list[int], component: str,
               signature: str | None = None, now: float | None = None) -> None:
    now = time.time() if now is None else float(now)
    expires = now + RETENTION_S
    connection.executemany("""
        INSERT INTO incident_links (group_id, incident_id, component, signature, linked_at, expires_at)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(group_id, incident_id) DO UPDATE SET
            component=excluded.component, signature=excluded.signature,
            linked_at=excluded.linked_at, expires_at=excluded.expires_at
    """, [(str(group_id), int(i), str(component), signature, now, expires) for i in incident_ids])

