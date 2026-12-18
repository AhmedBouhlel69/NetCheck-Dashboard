"""What a conversation remembers, kept by code on the server (not by Qwen, and not only by the page).

The page holds a conversation id for as long as the panel's snapshot lives and sends it with every question. The state
under that id is dropped when the panel closes, or after 30 minutes without a question. It holds:

- the readings in focus, most recent first (what "it", "that one" and "the other one" mean)
- the time window in play ("and yesterday?" keeps the topic and changes the window)
- the devices in play, by MAC and never by name ("and the TV?" keeps the topic and changes the device)
- the source in play (snapshot or history), so a follow-up stays where the last answer came from
- what has already been said, as claims, so "tell me more" gives something new
- an open clarifying question and its options

A window, device or topic named in a turn replaces the one carried from earlier turns; nothing here is ever sent to Qwen.
It is deliberately the same shape the Analyst's own `context` has (intent, window, devices), so the one router of Phase 5
reads and writes a single memory.
"""
from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass, field

from . import claims as cl, investigation_state as inv

IDLE_S = 1800.0
MAX_CONVERSATIONS = 200
MAX_TURNS = 8
MAX_SAID = 80
ID = re.compile(r"^[A-Za-z0-9_-]{8,64}$")


@dataclass
class State:
    id: str
    touched: float = field(default_factory=time.monotonic)
    turns: list = field(default_factory=list)       # topic tags, source indexes and phrase fingerprints
    focus: list = field(default_factory=list)       # reading indexes, most recent first
    window: str = ""                                # the time window in play, as a phrase ("yesterday"), or ""
    devices: list = field(default_factory=list)     # MAC addresses in play
    preference: str = "balanced"
    explained: list = field(default_factory=list)
    source: str = ""                                # "snapshot" or "history": where the last answer came from
    said: list = field(default_factory=list)        # claim signatures already stated
    clarify: dict | None = None                     # {"about": "ping", "options": [{"label","question","topic"}]}
    clarified: bool = False                         # the previous turn was a clarifying question
    intent: str = ""
    analyst_ctx: dict | None = None                 # what the Analyst's own follow-ups read: {"intent", "window", "devices"}

    def has_said(self, claims) -> bool:
        return bool(claims) and all(signature(c) in self.said for c in claims)


def signature(claim):
    return (claim.reading, claim.role, claim.value, claim.unit, claim.time, claim.level, claim.impact)


_lock = threading.Lock()
_states: dict[str, State] = {}


def _sweep(now):
    for key in [k for k, s in _states.items() if now - s.touched > IDLE_S]:
        del _states[key]
    while len(_states) > MAX_CONVERSATIONS:
        del _states[min(_states, key=lambda k: _states[k].touched)]


def get(cid: str | None) -> State | None:
    """The state for a conversation id, created on first use; None for no id or one that isn't a plain token."""
    if not cid or not ID.match(cid):
        return None
    now = time.monotonic()
    with _lock:
        _sweep(now)
        state = _states.get(cid)
        if state is None:
            state = _states[cid] = State(cid)
        state.touched = now
        return state


def end(cid: str | None) -> bool:
    """Forget a conversation now (the panel closed, or a new snapshot began)."""
    with _lock:
        return _states.pop(cid or "", None) is not None


def count() -> int:
    with _lock:
        return len(_states)


def clear() -> None:
    with _lock:
        _states.clear()


def remember_history(state: State, question: str, answer: str, context: dict | None, source: str = "history", claim_ids=()) -> None:
    """Fold a turn the Analyst answered from the history (or the glossary) into the state."""
    if state is None:
        return
    with _lock:
        state.touched = time.monotonic()
        state.turns.append({"question": inv.topics(question), "sources": [], "answer": inv.memory(answer), "intent": ""})
        del state.turns[:-MAX_TURNS]
        state.preference = inv.preference(question, state.preference)
        if context and context.get("intent") != (state.analyst_ctx or {}).get("intent"):
            state.explained.clear()
        state.explained = list(dict.fromkeys([*state.explained, *claim_ids]))[-16:]
        state.source = source
        state.clarify, state.clarified = None, False
        if context:
            state.analyst_ctx = context
            state.window = ((context.get("window") or {}).get("label") or "") if isinstance(context.get("window"), dict) else ""
            state.devices = list(context.get("devices") or [])


def remember(state: State, question: str, result: dict) -> None:
    """Fold one answered turn into the state."""
    if state is None or not isinstance(result, dict):
        return
    answer = str(result.get("answer") or result.get("excerpt") or "")
    sources = [int(i) for i in (result.get("sources") or [])][:3]
    with _lock:
        state.touched = time.monotonic()
        state.turns.append({"question": inv.topics(question), "sources": sources, "answer": inv.memory(answer),
                            "intent": str(result.get("intent") or "")[:20]})
        del state.turns[:-MAX_TURNS]
        state.preference = inv.preference(question, state.preference)
        state.explained = list(result.get("claim_ids", ()))[:16]
        if sources:
            state.focus = sources + [i for i in state.focus if i not in sources]
            del state.focus[6:]
        if result.get("intent"):
            state.intent = str(result["intent"])
        if answer:
            state.source = "snapshot" if result.get("source") in ("measurements", "ollama") else state.source
            for c in cl.read(answer):
                sig = signature(c)
                if sig not in state.said:
                    state.said.append(sig)
            del state.said[:-MAX_SAID]
        if result.get("window"):
            state.window = str(result["window"])
        state.clarified = bool(result.get("clarify"))
        state.clarify = {"about": result.get("clarify_about", ""), "options": result["clarify"]} if result.get("clarify") else None
