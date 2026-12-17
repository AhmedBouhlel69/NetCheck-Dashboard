"""A bounded, resumable investigation engine for recorded incidents.

The engine reads measurement tables only. It never runs router commands,
changes those measurements or calls the analyst. The optional local planner
can order checks. Only the rules evaluate evidence and determine confidence.

    python -m netcheck.agent.engine --incident 32
"""
from __future__ import annotations

import argparse
import json
import math
import statistics
import sqlite3
import sys
import threading
import time
import uuid
from pathlib import Path

from . import memory, planner
from .evidence import MAX_WINDOW_S, open_readonly, read_evidence
from .label import DB
from .storage import ensure_tables, load_state, save_state

MAX_CHECKS = 6
DEFAULT_BUDGET = 6
STATE_FILE = DB

# Keep saved step names stable across upgrades. The planner uses more explicit
# action names for the restart history and the PC-to-router link.
STEP_NAMES = {"restarts": "restart", "wifi_path": "local_path"}
ACTIONS = {STEP_NAMES.get(action, action): action for action in planner.CHECKS}


# Keep a small, typed set of observations for follow-up questions. The chat
# reads these saved values, never a fresh slice of a changing database.
_WINDOW_METRICS = {
    "internet_rtt": "Internet ping", "router_rtt": "Router ping", "packet_loss": "Packet loss",
    "jitter": "Jitter", "wan_down": "Download", "wan_up": "Upload",
    "lte_sinr": "4G signal quality", "nr_sinr": "5G signal quality",
}


def _window_readings(evidence):
    readings = []
    for metric, name in _WINDOW_METRICS.items():
        rows = [r for r in evidence.records if r.metric == metric
                and isinstance(r.value, (float, int)) and math.isfinite(r.value)]
        if not rows:
            continue
        values = [r.value for r in rows]
        readings.append({"name": name, "unit": rows[0].unit, "count": len(values),
                         "median": statistics.median(values), "min": min(values), "max": max(values)})
    return readings


class StateStore:
    """Store investigation JSON in the dedicated SQLite tables."""

    _lock = threading.RLock()

    def __init__(self, path: str | Path = STATE_FILE):
        self.path = Path(path)
        if not self.path.exists():
            raise FileNotFoundError(f"No Theta history at {self.path}")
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
                 row_cap: int = 500, narrator=None):
        self.db_path = Path(db_path)
        self.store = StateStore(state_path) if state_path is not None else None
        self.row_cap = row_cap
        self.narrator = narrator

    def _connection(self) -> sqlite3.Connection:
        if not self.db_path.exists():
            raise FileNotFoundError(f"No Theta history at {self.db_path}")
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
                  cancel_event: threading.Event | None = None, finalize: bool = True) -> dict:
        """Run or continue an already-created investigation state."""
        return self._continue(state, persist=persist, cancel_event=cancel_event, finalize=finalize)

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
                  cancel_event: threading.Event | None = None, finalize: bool = True) -> dict:
        if cancel_event and cancel_event.is_set():
            return self._finish_cancelled(state, persist)
        prior = None
        connection = self._connection()
        try:
            w = state["window"]
            evidence = read_evidence(connection, w["start"], w["end"], self.row_cap)
            inc = state["incident"]
            baseline_end = float(inc["start"]) - 300
            baseline_start = baseline_end - MAX_WINDOW_S
            baseline = read_evidence(connection, baseline_start, baseline_end, self.row_cap)
            rows = {name: planner.check_rows(evidence, name) for name in planner.CHECKS}
            if not state["steps"] and self.narrator is not None and self.narrator.enabled():
                try:
                    prior = memory.recall(connection, state, [name for name in planner.FIXED_ORDER if rows[name]])
                except (sqlite3.Error, ValueError, TypeError):
                    # Optional history must never prevent an ordinary investigation.
                    prior = None
        finally:
            connection.close()

        state["status"] = "running"
        steps = state["steps"]
        budget_limit = min(MAX_CHECKS, int(state["budget"]["limit"]))
        state["budget"]["used"] = len(steps)
        read = [ACTIONS[s["check"]] for s in steps if s["check"] in ACTIONS]
        outside_done = any(s["check"] == "outside_path" for s in steps)
        rows = {name: planner.check_rows(evidence, name) for name in planner.CHECKS}
        plan = state.setdefault("planner", {"model": None})
        # A failed request must not cause a fresh timeout at every subsequent step.
        offline = False
        while True:
            visible, evaluated, usual, verdict = planner.assess(inc, evidence, baseline, read)
            state.update(evidence_ids=visible.ids, hypotheses=[h.to_dict() for h in evaluated],
                         usual=usual, verdict=verdict, updated_at=time.time())
            if steps:
                last = steps[-1]
                relevant = set(last["evidence_ids"])
                # A finding must use this step's evidence, not another family's.
                last["supported"] = [h.cause for h in evaluated if h.cause in last["causes_considered"]
                                     and h.score > 0 and relevant.intersection(h.supporting)]
            remaining = [name for name in planner.FIXED_ORDER if name not in read]
            if cancel_event and cancel_event.is_set():
                return self._finish_cancelled(state, persist)
            if plan.get("finished_early") or (not remaining and (outside_done or verdict["confidence"] == "high")):
                state["status"] = "complete"
                break
            if len(steps) >= budget_limit:
                state["status"] = "budget_exhausted"
                break
            if persist and self.store:
                self.store.put(state)

            if remaining:
                # Do not let a model stop while there is still evidence capable
                # of changing the verdict. Prefer checks with actual readings.
                available = [name for name in remaining if rows[name]]
                choices = available or remaining
                if offline:
                    action, by, reason = choices[0], "fallback", "unavailable"
                else:
                    action, by, reason = planner.choose_live(
                        self.narrator, inc, evaluated, read, choices, budget_limit - len(steps),
                        can_finish=bool(read) and not available, prior=prior if not read else None)
                if cancel_event and cancel_event.is_set():
                    return self._finish_cancelled(state, persist)
                if by == "model":
                    plan["model"] = planner.DEFAULT_MODEL
                    if not read and prior:
                        plan["memory"] = {**prior, "first": action}
                if reason == "unavailable":
                    offline = True
                if action == "finish":
                    plan["finished_early"] = True
                    state["status"] = "complete"
                    break
                read.append(action)
                check = STEP_NAMES.get(action, action)
                relevant = rows[action]
                considered = planner.CHECKS[action]["causes"]
            else:
                # The residual finding is a rule-only review of existing facts.
                check, by, reason = "outside_path", "rules", "final_review"
                considered = ("not_explained",)
                relevant = [row for row in visible.records if row.source_table in ("quality", "router_health", "radio")]
                outside_done = True

            steps.append({
                "number": len(steps) + 1, "check": check, "by": by, "reason": reason,
                "causes_considered": list(considered), "evidence_ids": [row.id for row in relevant],
                "summary": self._step_summary(check, relevant), "at": time.time(),
            })
            state["budget"]["used"] = len(steps)

        if "matched_incident" in state:
            state["window_readings"] = _window_readings(visible)

        # The background service still has narration and live checks to do.
        if finalize and persist and self.store:
            self.store.put(state)
        return state

    def _finish_cancelled(self, state: dict, persist: bool) -> dict:
        state["status"] = "cancelled"
        state["updated_at"] = time.time()
        if persist and self.store:
            self.store.put(state)
        return state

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
