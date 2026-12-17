"""Counts of how the chat answered since the app started: where answers came from and which check rejected Qwen's wording.

Shown next to the narrator's own rejected counts in `ai_overview`, so a prompt change that makes a check reject more can be
seen in the live app and not only in the eval. Nothing here is persisted or contains any question or answer text.
"""
from __future__ import annotations

import threading
import time

_lock = threading.Lock()
_since = time.time()
_counts = {"turns": 0, "model_shown": 0, "model_offered": 0, "dead_ends": 0}
_sources: dict[str, int] = {}
_rejected: dict[str, int] = {}
_wording: dict[str, int] = {}


def record(result: dict) -> None:
    """Count one answer from `interpret`. Safe to call from any request thread."""
    if not isinstance(result, dict):
        return
    source = str(result.get("source") or "none")
    reason = str(result.get("rejected") or "")
    shown = source == "ollama" and bool(result.get("answer"))
    offered = shown or bool(reason)
    with _lock:
        _counts["turns"] += 1
        _sources[source] = _sources.get(source, 0) + 1
        if offered:
            _counts["model_offered"] += 1
        if shown:
            _counts["model_shown"] += 1
        if reason:
            _rejected[reason] = _rejected.get(reason, 0) + 1
        if result.get("wording"):
            _wording[str(result["wording"])] = _wording.get(str(result["wording"]), 0) + 1
        if not result.get("answer") and not result.get("excerpt") and result.get("reason") == "outside":
            _counts["dead_ends"] += 1


def snapshot() -> dict:
    with _lock:
        offered = _counts["model_offered"]
        return {**_counts, "since": _since, "sources": dict(_sources), "rejected": dict(_rejected), "wording": dict(_wording),
                "model_acceptance": round(_counts["model_shown"] / offered, 3) if offered else None}


def reset() -> None:
    global _since
    with _lock:
        _since = time.time()
        for k in _counts:
            _counts[k] = 0
        _sources.clear()
        _rejected.clear()
        _wording.clear()
