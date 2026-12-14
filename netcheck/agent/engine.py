"""A bounded, resumable investigation engine for recorded incidents.

The engine reads measurement tables only. It never runs router commands,
changes those measurements, or calls the analyst or a language model. Its
state is saved in the dedicated investigations table.

    python -m netcheck.agent.engine --incident 32
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import threading
import time
import uuid
from pathlib import Path

from . import causes
from .evidence import MAX_WINDOW_S, open_readonly, read_evidence
from .label import DB
from .storage import ensure_tables, load_state, save_state

MAX_CHECKS = 6
DEFAULT_BUDGET = 6
STATE_FILE = DB

# Each check resolves one family of still-open causes. The final check gives
# the indirect provider / not-explained finding after measured local causes.
CHECKS = (
    {"name": "restart", "sources": ("stability_events", "app_runs"),
     "causes": ("router_restart", "pc_side")},
    {"name": "router_health", "sources": ("router_health",),
     "causes": ("router_overload", "router_restart")},
    {"name": "local_path", "sources": ("quality",),
     "causes": ("pc_side", "wifi_link")},
    {"name": "mobile_radio", "sources": ("radio",),
     "causes": ("lte_fallback", "cell_switching", "weak_signal")},
    {"name": "traffic", "sources": ("quality", "speedtests", "usage_hourly"),
     "causes": ("busy_network",)},
    {"name": "outside_path", "sources": ("quality", "router_health", "radio"),
     "causes": ("not_explained",)},
)


class StateStore:
    """Store investigation JSON in the dedicated SQLite tables."""

    _lock = threading.RLock()

    def __init__(self, path: str | Path = STATE_FILE):
        self.path = Path(path)
        if not self.path.exists():
            raise FileNotFoundError(f"No NetCheck history at {self.path}")
        with sqlite3.connect(self.path, timeout=10) as connection:
            ensure_tables(connection)

    def all(self) -> dict[str, dict]:
        with self._lock:
            with sqlite3.connect(self.path, timeout=10) as connection:
                rows = connection.execute("SELECT id, state_json FROM investigations WHERE kind = ?",
                                          ("investigation",)).fetchall()
        out = {}
        for investigation_id, raw in rows:
            try:
                value = json.loads(raw)
            except (TypeError, ValueError):
                continue
            if isinstance(value, dict):
                out[investigation_id] = value
        return out

    def get(self, investigation_id: str) -> dict | None:
        with self._lock, sqlite3.connect(self.path, timeout=10) as connection:
            return load_state(connection, str(investigation_id))

    def put(self, state: dict) -> None:
        with self._lock, sqlite3.connect(self.path, timeout=10) as connection:
            save_state(connection, state)


class Engine:
    def __init__(self, db_path: str | Path = DB, state_path: str | Path | None = STATE_FILE,
                 row_cap: int = 500):
        self.db_path = Path(db_path)
        self.store = StateStore(state_path) if state_path is not None else None
        self.row_cap = row_cap

    def _connection(self) -> sqlite3.Connection:
        if not self.db_path.exists():
            raise FileNotFoundError(f"No NetCheck history at {self.db_path}")
        return open_readonly(self.db_path)

    def start(self, incident_id: int, objective: str | None = None, budget: int = DEFAULT_BUDGET,
              window: tuple[float, float] | None = None, persist: bool = True) -> dict:
        """Create and run an investigation for one saved incident."""
        state = self.prepare_incident(incident_id, objective, budget, window)
        if persist and self.store:
            self.store.put(state)
        return self.run_state(state, persist=persist)

    def prepare_incident(self, incident_id: int, objective: str | None = None, budget: int = DEFAULT_BUDGET,
                         window: tuple[float, float] | None = None, subject_id: str | None = None,
                         investigation_id: str | None = None) -> dict:
        """Build a pending state without running checks, for background job services."""
        if isinstance(budget, bool) or not isinstance(budget, int) or not 1 <= budget <= MAX_CHECKS:
            raise ValueError(f"budget must be between 1 and {MAX_CHECKS}")
        connection = self._connection()
        try:
            row = connection.execute(
                "SELECT id, start, end, kind, worst_rtt, max_loss, samples FROM incidents WHERE id = ?",
                (int(incident_id),),
            ).fetchone()
            if row is None:
                raise LookupError(f"No incident {incident_id}")
            incident = dict(row)
        finally:
            connection.close()
        now = time.time()
        if window is None:
            start = float(incident["start"]) - 300
            natural_end = float(incident["end"]) if incident["end"] is not None else now
            end = min(now, max(natural_end, float(incident["start"]) + 120))
            if end <= start:
                end = min(now, start + 1)
            if end - start > MAX_WINDOW_S:
                end = start + MAX_WINDOW_S
        else:
            start, end = float(window[0]), float(window[1])
            if not start < end or end - start > MAX_WINDOW_S:
                raise ValueError("window must be positive and no longer than 24 hours")
        state = {
            "id": investigation_id or uuid.uuid4().hex,
            "objective": (objective or f"Investigate incident {incident_id}")[:300],
            "incident_id": int(incident_id),
            "subject_id": subject_id or f"incident:{int(incident_id)}",
            "incident": incident,
            "window": {"start": start, "end": end},
            "created_at": now,
            "updated_at": now,
            "steps": [],
            "evidence_ids": [],
            "hypotheses": [],
            "verdict": None,
            "status": "pending",
            "budget": {"limit": budget, "used": 0},
        }
        return state

    def prepare_window(self, start: float, end: float, objective: str, subject_id: str,
                       incident: dict | None = None, budget: int = DEFAULT_BUDGET,
                       investigation_id: str | None = None) -> dict:
        """Build a pending investigation from a time window or a validated anomaly."""
        if isinstance(budget, bool) or not isinstance(budget, int) or not 1 <= budget <= MAX_CHECKS:
            raise ValueError(f"budget must be between 1 and {MAX_CHECKS}")
        now = time.time()
        start, end = float(start), min(float(end), now)
        if not start < end or end - start > MAX_WINDOW_S:
            raise ValueError("window must be positive, in the past, and no longer than 24 hours")
        incident = dict(incident or {})
        anchor = float(incident.get("start", start))
        incident.setdefault("start", anchor)
        incident.setdefault("end", end)
        incident.setdefault("kind", "degraded")
        incident.setdefault("worst_rtt", None)
        incident.setdefault("max_loss", 0.0)
        incident.setdefault("samples", 0)
        incident.setdefault("id", None)
        return {
            "id": investigation_id or uuid.uuid4().hex,
            "objective": (objective or "Investigate measurements")[:300],
            "incident_id": int(incident["id"]) if incident.get("id") is not None else None,
            "subject_id": str(subject_id)[:200],
            "incident": incident,
            "window": {"start": start, "end": end},
            "created_at": now,
            "updated_at": now,
            "steps": [],
            "evidence_ids": [],
            "hypotheses": [],
            "verdict": None,
            "status": "pending",
            "budget": {"limit": budget, "used": 0},
        }

    def run_state(self, state: dict, persist: bool = True,
                  cancel_event: threading.Event | None = None) -> dict:
        """Run or continue an already-created investigation state."""
        return self._continue(state, persist=persist, cancel_event=cancel_event)

    def resume(self, investigation_id: str, persist: bool = True) -> dict:
        """Continue a saved investigation from its last completed check."""
        if self.store is None:
            raise ValueError("resume requires a state file")
        state = self.store.get(investigation_id)
        if not state:
            raise LookupError(f"No saved investigation {investigation_id}")
        if state.get("status") in ("complete", "budget_exhausted", "cancelled", "error"):
            return state
        return self._continue(state, persist=persist)

    def _continue(self, state: dict, persist: bool,
                  cancel_event: threading.Event | None = None) -> dict:
        if cancel_event and cancel_event.is_set():
            return self._finish_cancelled(state, persist)
        connection = self._connection()
        try:
            w = state["window"]
            evidence = read_evidence(connection, w["start"], w["end"], self.row_cap)
            inc = state["incident"]
            baseline_end = float(inc["start"]) - 300
            baseline_start = baseline_end - MAX_WINDOW_S
            baseline = read_evidence(connection, baseline_start, baseline_end, self.row_cap)
        finally:
            connection.close()

        state["status"] = "running"
        state["evidence_ids"] = evidence.ids
        evaluated, usual = causes.evaluate(inc, evidence, baseline)
        hypotheses = {item.cause: item for item in evaluated}
        checked = {step.get("check") for step in state.get("steps", [])}
        budget_limit = min(MAX_CHECKS, int(state["budget"]["limit"]))

        while int(state["budget"]["used"]) < budget_limit:
            if cancel_event and cancel_event.is_set():
                return self._finish_cancelled(state, persist)
            next_check = self._next_check(checked, hypotheses)
            if next_check is None:
                break
            source_names = set(next_check["sources"])
            relevant = [row for row in evidence.records if row.source_table in source_names]
            check_causes = next_check["causes"]
            checked.add(next_check["name"])
            state["steps"].append({
                "number": len(state["steps"]) + 1,
                "check": next_check["name"],
                "causes_considered": list(check_causes),
                "evidence_ids": [row.id for row in relevant],
                "summary": self._step_summary(next_check["name"], relevant),
                "at": time.time(),
            })
            state["budget"]["used"] = len(state["steps"])
            state["hypotheses"] = [item.to_dict() for item in evaluated]
            state["usual"] = usual
            current = causes.verdict(evaluated, evidence)
            state["verdict"] = current
            state["updated_at"] = time.time()
            if persist and self.store:
                self.store.put(state)

            # A unique direct cause is confirmed after all five measured local
            # families have been checked. The outside-path check is only needed
            # when no such cause has been confirmed.
            if current["confidence"] == "high" and {"restart", "router_health", "local_path", "mobile_radio", "traffic"} <= checked:
                state["status"] = "complete"
                break

        else:
            next_check = None

        if cancel_event and cancel_event.is_set():
            return self._finish_cancelled(state, persist)
        state["hypotheses"] = [item.to_dict() for item in evaluated]
        state["usual"] = usual
        state["verdict"] = causes.verdict(evaluated, evidence)
        state["updated_at"] = time.time()
        if state["status"] != "complete":
            remaining = self._next_check(checked, hypotheses)
            state["status"] = "budget_exhausted" if remaining is not None else "complete"
        if persist and self.store:
            self.store.put(state)
        return state

    def _finish_cancelled(self, state: dict, persist: bool) -> dict:
        state["status"] = "cancelled"
        state["updated_at"] = time.time()
        if persist and self.store:
            self.store.put(state)
        return state

    @staticmethod
    def _next_check(checked: set[str], hypotheses: dict[str, causes.Hypothesis]) -> dict | None:
        # The cause families are visited in a deliberate order: explicit
        # restart history, router strain, local path, mobile link, traffic,
        # then an indirect outside-path verdict. This leaves time for checks
        # that can contradict an early candidate before it is confirmed.
        open_causes = {name for name, item in hypotheses.items()
                       if item.score <= 0 or item.contradicting or not item.direct}
        for check in CHECKS:
            if check["name"] not in checked and open_causes.intersection(check["causes"]):
                return check
        # Some candidate families may all have direct findings already; still
        # inspect the remaining measured families before accepting a single
        # cause, provided there is budget for it.
        for check in CHECKS[:-1]:
            if check["name"] not in checked:
                return check
        if CHECKS[-1]["name"] not in checked:
            return CHECKS[-1]
        return None

    @staticmethod
    def _step_summary(name: str, rows: list) -> str:
        if not rows:
            return f"No stored rows were available for the {name.replace('_', ' ')} check."
        return f"Reviewed {len(rows)} evidence values for the {name.replace('_', ' ')} check."


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m netcheck.agent.engine", description=__doc__.split("\n\n")[0])
    parser.add_argument("--incident", type=int, help="recorded incident id")
    parser.add_argument("--objective", default=None, help="short investigation goal")
    parser.add_argument("--budget", type=int, default=DEFAULT_BUDGET, help=f"checks to run (1–{MAX_CHECKS})")
    parser.add_argument("--db", type=Path, default=DB, help="history database path")
    parser.add_argument("--state", type=Path, default=STATE_FILE, help="database used to save investigation state")
    parser.add_argument("--resume", metavar="ID", help="resume a saved investigation")
    args = parser.parse_args(argv)
    try:
        engine = Engine(args.db, args.state)
        if args.resume:
            result = engine.resume(args.resume)
        else:
            if args.incident is None:
                parser.error("--incident is required unless --resume is used")
            result = engine.start(args.incident, args.objective, args.budget)
    except (FileNotFoundError, LookupError, ValueError, sqlite3.Error) as exc:
        print(f"Investigation failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
