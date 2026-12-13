"""Background execution and local job management for investigations."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import Callable

from .engine import DEFAULT_BUDGET, Engine, StateStore
from .evidence import MAX_WINDOW_S, open_readonly
from .live import run_live_checks

TERMINAL = {"complete", "budget_exhausted", "cancelled", "error"}


class InvestigationService:
    """Dedupe by subject, persist before scheduling, and keep measurement work off request threads."""

    def __init__(self, db_path: str | Path, network_info: Callable[[], dict] | None = None,
                 router_snapshot: Callable[[], dict] | None = None, workers: int = 2, narrator=None):
        self.db_path = Path(db_path)
        self.engine = Engine(self.db_path, self.db_path)
        self.store: StateStore = self.engine.store
        self.network_info = network_info or (lambda: {})
        self.router_snapshot = router_snapshot or (lambda: {})
        self.narrator = narrator
        self.pool = ThreadPoolExecutor(max_workers=max(1, min(int(workers), 2)),
                                       thread_name_prefix="investigation")
        self.lock = threading.RLock()
        self.active: dict[str, tuple[threading.Event, Future]] = {}

    def _by_subject(self, subject_id: str) -> dict | None:
        with sqlite3.connect(self.db_path, timeout=10) as connection:
            row = connection.execute(
                "SELECT state_json FROM investigations WHERE kind = ? AND subject_id = ? ORDER BY updated_at DESC LIMIT 1",
                ("investigation", subject_id),
            ).fetchone()
        if not row:
            return None
        try:
            state = json.loads(row[0])
        except (TypeError, ValueError):
            return None
        return state if isinstance(state, dict) else None

    def _schedule(self, state: dict) -> dict:
        subject = state.get("subject_id") or f"investigation:{state['id']}"
        with self.lock:
            existing = self._by_subject(subject)
            if existing:
                if existing.get("status") in ("pending", "running"):
                    active = self.active.get(subject)
                    if active:
                        return existing
                    # A prior process stopped while this saved job was running.
                    state = existing
                else:
                    return existing
            else:
                self.store.put(state)
            cancel_event = threading.Event()
            future = self.pool.submit(self._run, state, cancel_event)
            self.active[subject] = (cancel_event, future)
            future.add_done_callback(lambda _f, key=subject: self._finished(key))
            return state

    def _finished(self, subject: str) -> None:
        with self.lock:
            self.active.pop(subject, None)

    def _run(self, state: dict, cancel_event: threading.Event) -> dict:
        try:
            result = self.engine.run_state(state, cancel_event=cancel_event)
            final_status = result.get("status")
            if final_status in ("complete", "budget_exhausted"):
                # Keep status nonterminal until optional narration and incident
                # live checks have finished, so clients can fetch the final result.
                result["status"] = "running"
                result["updated_at"] = time.time()
                self.store.put(result)
                if self.narrator and not cancel_event.is_set() and not result.get("narration_attempted"):
                    from .llm import template
                    result["narration_attempted"] = True
                    result["narrative"], result["narrator"] = template(result, "narration_pending")
                    result["updated_at"] = time.time()
                    self.store.put(result)
                    try:
                        result["narrative"], result["narrator"] = self.narrator.explain(result)
                    except Exception:
                        # Narration is optional; a local model failure must not undo
                        # a completed rule-based investigation.
                        result["narrative"], result["narrator"] = template(result, "narrator_error")
                if (not cancel_event.is_set() and result.get("incident_id") is not None
                        and self._incident_open(result["incident_id"])):
                    result["live_checks"] = run_live_checks(self.network_info, self.router_snapshot,
                                                             cancel_event=cancel_event)
                result["status"] = "cancelled" if cancel_event.is_set() else final_status
                result["updated_at"] = time.time()
                self.store.put(result)
            return result
        except Exception as exc:
            state["status"] = "error"
            state["error"] = f"{type(exc).__name__}: {str(exc)[:240]}"
            state["updated_at"] = time.time()
            try:
                self.store.put(state)
            except Exception:
                pass
            return state

    def _incident_open(self, incident_id: int) -> bool:
        try:
            with sqlite3.connect(self.db_path, timeout=5) as connection:
                return connection.execute("SELECT 1 FROM incidents WHERE id = ? AND end IS NULL",
                                          (int(incident_id),)).fetchone() is not None
        except sqlite3.Error:
            return False

    def start_incident(self, incident_id: int, objective: str | None = None,
                       budget: int = DEFAULT_BUDGET) -> dict:
        subject = f"incident:{int(incident_id)}"
        with self.lock:
            existing = self._by_subject(subject)
            if existing:
                if existing.get("status") not in ("pending", "running") or subject in self.active:
                    return existing
                return self._schedule(existing)
            state = self.engine.prepare_incident(int(incident_id), objective, budget, subject_id=subject)
            return self._schedule(state)

    def start_window(self, start: float, end: float, objective: str, intent: str = "investigation",
                     budget: int = DEFAULT_BUDGET) -> dict:
        now = time.time()
        start, end = float(start), min(float(end), now)
        if not start < end:
            raise ValueError("window must end after it starts and cannot be in the future")
        if end - start > MAX_WINDOW_S:
            start = end - MAX_WINDOW_S
        connection = open_readonly(self.db_path)
        try:
            row = connection.execute(
                "SELECT id, start, end, kind, worst_rtt, max_loss, samples FROM incidents "
                "WHERE start < ? AND COALESCE(end, ?) >= ? ORDER BY start DESC LIMIT 1",
                (end, now, start),
            ).fetchone()
            sample = None
            if row is None:
                sample = connection.execute(
                    "SELECT ts, rtt_gw, rtt, jitter, loss FROM quality "
                    "WHERE ts >= ? AND ts < ? AND (away IS NULL OR away != 1) "
                    "ORDER BY (COALESCE(loss,0) * 20 + MIN(COALESCE(rtt,0),2000) / 100.0 + "
                    "MIN(COALESCE(rtt_gw,0),2000) / 100.0 + MIN(COALESCE(jitter,0),1000) / 50.0) DESC LIMIT 1",
                    (start, end),
                ).fetchone()
        finally:
            connection.close()
        if row:
            incident_id = int(row["id"])
            return self.start_incident(incident_id, objective, budget)
        subject = f"window:{intent}:{int(start)}:{int(end)}"
        incident = None
        if sample:
            gw, rtt, loss = sample["rtt_gw"], sample["rtt"], sample["loss"]
            kind = "wifi" if gw is not None and float(gw) > 50 else (
                "down" if gw is not None and float(gw) <= 50 and (rtt is None or float(rtt) >= 2000 or float(loss or 0) >= 100)
                else "degraded")
            incident = {"id": None, "start": float(sample["ts"]), "end": end, "kind": kind,
                        "worst_rtt": rtt, "max_loss": loss or 0, "samples": 1}
        state = self.engine.prepare_window(start, end, objective, subject, incident=incident, budget=budget)
        return self._schedule(state)

    def start_anomaly(self, anomaly_id: str, anomaly: dict, objective: str | None = None,
                      budget: int = DEFAULT_BUDGET) -> dict:
        if not anomaly_id or len(anomaly_id) > 160:
            raise ValueError("invalid anomaly id")
        start = float(anomaly.get("start", anomaly.get("ts", 0)))
        now = time.time()
        event_end = float(anomaly.get("end", start + 3600))
        start, event_end = max(0.0, start), min(now, max(start + 1, event_end))
        w_start = max(0.0, start - 300)
        w_end = min(now, max(event_end, start + 120))
        if w_end <= w_start:
            w_start = max(0.0, w_end - 60)
        kind_text = str(anomaly.get("kind") or "device usage anomaly")
        kind = "wifi" if "wi-fi hop" in kind_text.lower() else "down" if "outage" in kind_text.lower() else "degraded"
        incident = {"id": None, "start": start, "end": event_end, "kind": kind,
                    "worst_rtt": anomaly.get("worst"), "max_loss": anomaly.get("loss", 0),
                    "samples": anomaly.get("n", 0)}
        subject = f"anomaly:{anomaly_id}"
        state = self.engine.prepare_window(w_start, w_end, objective or f"Investigate {kind_text}", subject,
                                           incident=incident, budget=budget)
        return self._schedule(state)

    def resume_pending(self) -> int:
        """Resume jobs left pending/running by a prior process, without duplicating subjects."""
        resumed = 0
        with self.lock:
            for state in self.store.all().values():
                if state.get("status") == "cancelling":
                    state["status"] = "cancelled"
                    state["updated_at"] = time.time()
                    self.store.put(state)
                    continue
                if state.get("status") not in ("pending", "running"):
                    continue
                subject = state.get("subject_id") or f"investigation:{state['id']}"
                if subject in self.active:
                    continue
                cancel_event = threading.Event()
                future = self.pool.submit(self._run, state, cancel_event)
                self.active[subject] = (cancel_event, future)
                future.add_done_callback(lambda _f, key=subject: self._finished(key))
                resumed += 1
        return resumed

    def get(self, investigation_id: str) -> dict | None:
        return self.store.get(investigation_id)

    def history(self, limit: int = 50) -> list[dict]:
        limit = max(1, min(int(limit), 100))
        return sorted(self.store.all().values(), key=lambda item: float(item.get("updated_at", 0)), reverse=True)[:limit]

    def cancel(self, investigation_id: str) -> dict:
        if not self.store.get(investigation_id):
            raise LookupError(f"No investigation {investigation_id}")
        with self.lock:
            state = self.store.get(investigation_id)
            if not state:
                raise LookupError(f"No investigation {investigation_id}")
            if state.get("status") in TERMINAL:
                return state
            subject = state.get("subject_id") or f"investigation:{state['id']}"
            active = self.active.get(subject)
            if not active:
                state["status"] = "cancelled"
                state["updated_at"] = time.time()
                self.store.put(state)
                return state
            cancel_event, future = active
            cancel_event.set()
            state["status"] = "cancelling"
            state["updated_at"] = time.time()
            self.store.put(state)
            if future.cancel():
                state["status"] = "cancelled"
                state["updated_at"] = time.time()
                self.store.put(state)
            return state

    def shutdown(self) -> None:
        with self.lock:
            active = list(self.active.values())
            for cancel_event, future in active:
                cancel_event.set()
                future.cancel()
        self.pool.shutdown(wait=False, cancel_futures=True)


def summary(state: dict) -> dict:
    """Small response shape for the job list and start/cancel APIs."""
    return {key: state.get(key) for key in ("id", "subject_id", "incident_id", "objective", "window", "status",
                                            "created_at", "updated_at", "budget", "verdict", "live_checks", "error",
                                            "narrative", "narrator")}
