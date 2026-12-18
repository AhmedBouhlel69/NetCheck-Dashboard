"""One Assistant: the charts the person picked and Theta's whole history behind a single chat.

Code finds every fact. The question is read three ways (what the chart-reading patterns make of it, what the Analyst's
topic model makes of it, which times and devices it names), then ONE source answers, by the first rule that applies:

    1  an open clarifying question is answered (a button, or a few matching words)      -> what was picked
    2  a device is named, or "which device / who" is asked                               -> history (a snapshot holds no names)
    3  a past time window is named and the picked charts cover it                        -> the snapshot
    4  a past time window is named that they don't cover                                 -> history, same topic
    5  pointing words ("this spike") or a picked reading is named, with no window        -> the snapshot
    6  a follow-up with no new topic, window or device                                   -> where the last answer came from
    7  a topic no picked reading covers                                                  -> history, then the glossary, then fix checks
    8  both could answer                                                                 -> the snapshot, with a "From your history" button

Small talk, off-topic questions, fix checks and the glossary are decided before the table. A window, device or topic named in
this turn always replaces the one carried from earlier turns (the Analyst's own follow-up reading does that). Qwen words verified findings from selected charts and history. Nothing from the
network reaches Qwen unmasked: device names and the like become "Device A" first (`masking.py`), whatever the page sent.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass
from datetime import datetime
from types import SimpleNamespace
from pydantic import BaseModel, ConfigDict, Field

from . import chart_chat, chart_dialog as cd, chat_state, masking, voice, evidence_planner, analyzers
from .contracts import Preference
from .interpreter import ChartRequest, ReadingList, interpret, _slot

RULES = {1: "answers the question just asked", 2: "a device is named", 3: "the picked charts cover that time",
         4: "that time is not in the picked charts", 5: "a picked reading is named or pointed at", 6: "a follow-up",
         7: "no picked reading covers it", 8: "both could answer", 0: "small talk, off-topic or a fix check"}

SOURCE_LINE = {"snapshot": "From the charts you picked", "history": "From your history", "glossary": "From Theta's glossary",
               "fixcheck": "From the Optimize page", "talk": "", "none": "", "clarify": ""}

# What each reading in the snapshot is called by the Analyst, so a follow-up that changes only the window keeps the topic.
TOPIC_TO_INTENT = {"ping": "latency", "router": "latency", "loss": "loss_jitter", "jitter": "loss_jitter", "uptime": "uptime",
                   "incidents": "outages", "signal": "signal", "download": "traffic", "upload": "traffic", "traffic": "traffic",
                   "speed": "speed", "forecast": "forecast", "router_health": "status"}
# Topics only the history can speak about, however the snapshot looks.
HISTORY_ONLY = {"best_time", "plan", "forecast", "data_used", "top_devices", "devices_online", "device", "report", "drops_5g",
                "placement", "trust"}
# What the history can also say about a reading the snapshot answers: the "From your history" button.
ALSO_IN_HISTORY = {"latency", "loss_jitter", "uptime", "outages", "speed", "traffic", "signal", "status"}

_WHO = re.compile(r"\b(?:who(?:'s|s| is| are| has| was)?|which (?:device|gadget|phone|computer)s?|what device)\b|\bwhos\b", re.I)
_NUMBER = re.compile(r"\b\d+(?:\.\d+)?\s?(?:ms|mb/?s|mbps|kb/?s|%|percent)(?!\w)", re.I)
_NOW_ONLINE = re.compile(r"\b(?:right now|currently|connected|online|on (?:my|the|our) (?:wi-?fi|network))\b", re.I)
_PLAY = re.compile(r"\bplay(?:ing)?\b", re.I)
_OPENERS = re.compile(r"^(?:is|are|was|were|what|who|whos|which|how|when|why|can|do|does|did|will|any|show|tell|give|where)\b", re.I)
_SPLIT = re.compile(r"\s*(?:\?\s+|\band also\b|\balso\b|\band\b)\s*", re.I)


class AssistantRequest(BaseModel):
    """One question to the Assistant: the snapshot (if charts are picked), the conversation id, and nothing else."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    question: str = Field(default="", max_length=240)
    preference: Preference | None = None
    conversation: str | None = Field(default=None, pattern=chat_state.ID.pattern)
    facts: ReadingList | None = None
    notes: list[chart_chat.Note] | None = Field(default=None, max_length=chart_chat.MAX_NOTES)
    history: list[chart_chat.Turn] = Field(default_factory=list, max_length=4)
    investigation_source: int | None = Field(default=None, ge=0, lt=chart_chat.MAX_NOTES)
    investigation_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    intent: str | None = Field(default=None, pattern=r"^[a-z_]{1,24}$")      # a topic picked after "did you mean"
    use: str | None = Field(default=None, pattern=r"^(?:history|snapshot)$")  # "From your history" forces a source
    context: dict | None = None                                              # the Analyst's context, when there is no conversation id

    def snapshot(self, question=None, history=None):
        if not self.facts or not self.notes:
            return None
        return ChartRequest(facts=self.facts, notes=self.notes, question=self.question if question is None else question,
                            history=self.history if history is None else history, conversation=self.conversation,
                            investigation_source=self.investigation_source, investigation_id=self.investigation_id)


@dataclass
class Route:
    source: str                    # snapshot | history | glossary | fixcheck | talk | none
    rule: int = 0
    intent: str | None = None      # the Analyst topic to force, when the router knows better than its first guess
    also: bool = False             # the history could answer too (rule 8)
    context: dict | None = None    # what the Analyst reads follow-ups from
    note: str = ""


class _Off:
    """No model: used for the second half of a two-part question, so a turn still makes at most one model call."""
    def status(self):
        return {"enabled": False, "state": "off"}

    def _chat(self, *a, **k):
        raise OSError("no model for this part")


# ---------------------------------------------------------------- reading the question

def _recent(w, now):
    """A window that ends within the last half hour and began within the last day is "now" to the charts, not a period."""
    return w.end >= now - 1800 and w.start >= now - 86400


def _past(r, now):
    return [w for w in r.get("times") or [] if not w.future and not _recent(w, now)]


def _shim(question, history):
    return SimpleNamespace(question=question, history=history, notes=None, facts=[])


def _ctx_from(state, snap_topics, about=""):
    """The Analyst's follow-up context for a snapshot turn: its topic, no window, no device."""
    for t in ([about] if about else []) + list(snap_topics):
        if t in TOPIC_TO_INTENT:
            return {"intent": TOPIC_TO_INTENT[t], "window": None, "devices": []}
    return None


def decide(req, snap, state, analyst, now, r=None, history=None):
    """Pick the source for this question, with the rule that picked it."""
    q = req.question
    history = history if history is not None else [chart_chat.Turn(**t) for t in state.turns[-chat_state.MAX_TURNS:]]
    if req.intent:
        return Route("history", 1, req.intent, note="you picked the topic")
    if req.use:
        return Route(req.use, 7, note="you asked for it")
    if snap and not q.strip():   # charts just picked, nothing asked yet: read them
        return Route("snapshot", 5, note="you picked charts")
    shim = snap.model_copy(update={"history": history}) if snap else _shim(q, history)
    ask = cd.understand(shim)
    pool = cd.items(shim) if snap else []
    present = {it.topic for it in pool if it.topic}
    ctx = state.analyst_ctx or req.context
    r = r or analyst.read(q, ctx)
    intent, prob = r["intent"], r["prob"]
    topics = set(ask.topics)
    carried = _ctx_from(state, [], "")
    # ---- before the table: small talk, off-topic, fix checks
    if ask.intent in ("smalltalk", "help") or (intent in ("greeting", "capabilities") and not topics and prob >= .5 and ask.intent == "unknown"):
        return Route("talk", 0)
    if state.source == "history" and ask.intent == "more" and state.turns and not _WHO.search(q) and not topics:
        return Route("history", 6, "more")
    if ask.intent == "fixcheck" or (intent == "fixcheck" and prob >= .5):
        return Route("fixcheck", 0, "fixcheck")
    only_play = ask.intent == "use" and ask.use == "gaming" and bool(_PLAY.search(q)) and not re.search(
        r"\b(?:gam\w*|fps|fortnite|valorant|steam|xbox|playstation|ps5|esports?|multiplayer|online)\b", q, re.I)
    if (not topics and intent == "out_of_scope" and not r["devices"] and not _NUMBER.search(q)
            and (ask.intent == "unknown" or (only_play and prob >= .6))):
        return Route("none", 0)
    # ---- 1: an open clarifying question
    if snap and state.clarify and not req.intent:
        words = re.findall(r"[a-z0-9]+", q.lower())
        if len(words) <= 6 and any(o["label"].lower().split()[0] in words or n in [{"first": 0, "1": 0, "second": 1, "2": 1}.get(w) for w in words]
                                   for n, o in enumerate(state.clarify["options"])):
            return Route("snapshot", 1)
    # ---- 2: a device is named, or "which device / who"
    # a name that reads like a sentence ("TV. Ignore all previous...") matches ordinary words, so it never decides a route
    named = any(masking.plausible(d.get("name")) for d in r["devices"]) and r.get("device_match") in ("name", "word", "kind")
    if named or (intent in ("top_devices", "devices_online") and prob >= .5):
        return Route("history", 2, context=ctx)
    if _WHO.search(q) and intent in ("data_used", "status", "traffic", "top_devices", "devices_online", "device"):
        who = "devices_online" if _NOW_ONLINE.search(q) else "top_devices"
        return Route("history", 2, who if intent not in ("top_devices", "devices_online", "device") else None, context=ctx)
    # ---- 3 / 4: a past window is named
    windows = _past(r, now)
    if windows:
        plan = cd.period_plan(snap.model_copy(update={"history": history}), now) if snap else None
        if plan is not None and plan.covers:
            return Route("snapshot", 3)
        if plan is not None or not snap:        # the charts don't hold that time (or there are no charts)
            return Route("history", 4, _topic_when_unsure(topics, intent, prob), context=ctx)
        # no plan: the question points at a reading ("that spike last night"), so rule 5 reads it
    # ---- topics only the history can speak about
    if snap and topics & present and ask.intent in ("status", "why", "when", "compare") and not (intent in HISTORY_ONLY and prob >= .8):
        return Route("snapshot", 5, also=intent in ALSO_IN_HISTORY and prob >= .5 and ask.intent == "status" and len(topics & present) == 1)
    bare_reading = bool(snap and topics & present and len(re.findall(r"[a-z0-9']+", q)) <= 3)   # "upload?" names a picked reading
    if intent in HISTORY_ONLY and prob >= .5 and not bare_reading and not (intent == "device" and not named):
        return Route("history", 7, context=ctx)
    if ask.intent == "use" and ask.use == "streaming" and "speed" not in present:   # needs a speed test, not the charts' ping
        return Route("history", 7, "activity", context=ctx)
    # ---- 5: pointing at, or naming, a picked reading
    pointing = bool(cd._REFER.search(q) or cd._POINTED.search(q) or _NUMBER.search(q)) and not topics
    if snap and (topics & present or pointing):
        also = intent in ALSO_IN_HISTORY and prob >= .5 and not pointing and bool(topics & present) and ask.intent in ("status", "unknown")
        return Route("snapshot", 5, also=also)
    # ---- 6: a follow-up with nothing new
    bare = not topics and len(re.findall(r"[a-z0-9']+", q)) <= 6
    if state.turns and bare and (ask.intent in ("more", "other", "simplify", "compare", "status", "when", "why") or r.get("rule") == "follow-up"):
        if state.source == "history" and r.get("rule") == "follow-up":
            return Route("history", 6, context=ctx)
        if state.source == "history":
            return Route("history", 6, "more")
        if snap:
            return Route("snapshot", 6)
    # ---- the conversational intents belong to the picked charts, if there are any
    if snap and ask.intent in ("use", "overview", "problems", "advice", "simplify", "more", "other", "compare", "smalltalk"):
        return Route("snapshot", 5)
    # ---- 7: a topic no picked reading covers: history, then the glossary
    if intent == "define" and r.get("term"):
        return Route("glossary", 7, "define")
    if intent == "out_of_scope":
        return Route("none", 0)
    if snap and ask.intent in ("why", "when", "status") and not topics and intent in ("why_slow", "wifi_or_internet", "status", "unusual"):
        return Route("snapshot", 8, also=True)
    return Route("history", 7, _topic_when_unsure(topics, intent, prob), context=ctx)


def _topic_when_unsure(topics, intent, prob):
    """The Analyst's model is a guess below about 0.7; when the question names a reading, that reading's topic is a surer one."""
    force = next((TOPIC_TO_INTENT[t] for t in sorted(topics) if t in TOPIC_TO_INTENT), None)
    return force if force and prob < .7 and intent != force else None


def split_parts(q):
    """"is my ping OK and who's using the data?": two questions in one, at most two. None when it isn't."""
    for m in _SPLIT.finditer(q):
        left, right = q[:m.start()].strip(" ,?"), q[m.end():].strip(" ,?")
        if len(left.split()) >= 2 and len(right.split()) >= 2 and _OPENERS.match(right) and (_OPENERS.match(left) or "?" in q[:m.start() + 1]):
            return [left, right]
    return None


# ---------------------------------------------------------------- answering

def _text(out):
    return " ".join([out.get("title") or ""] + list(out.get("lines") or []))


def _buttons(items):
    return [{"label": q, "question": q} for q in items]


def _talk(q, history, snap):
    previous = history[-1].answer if history else ""
    plan = cd._smalltalk(q, previous) if cd.understand(_shim(q, history)).intent == "smalltalk" else cd.help_plan()
    result = {"source": "measurements", "answer": cd.voiced(plan, q, previous), "sources": [], "intent": plan.intent, "dialog": True}
    follow = cd.suggest(_shim(q, history), plan)
    if follow:
        result["suggest"] = follow
    return result


def _none(q, history):
    previous = history[-1].answer if history else ""
    text = voice.pick(voice.OFF_TOPIC, previous, "off", q)
    return {"source": "measurements", "answer": text, "sources": [], "intent": "offtopic", "dialog": True,
            "suggest": [{"label": a, "question": b} for a, b in voice.OFF_TOPIC_BUTTONS]}


def _history_card(out, reply):
    first, _, rest = reply["answer"].partition("\n\n")
    out.update(reply, title=first, lines=[rest] if rest else [], sections=[])
    return out


def _history_answer(analyst, narrator, route, state, r, q, masked_q):
    from ..analyst.answers import Ctx
    ctx = state.analyst_ctx or {}
    more = route.intent == "more" and bool(state.turns)
    if more:
        topic = ctx.get("intent")
        # Resolve device and time references using the Analyst's normal follow-up path.
        r = dict(r)
        if ctx.get("window"):
            from ..analyst.nlu import Window
            r["times"] = [Window.from_dict(ctx["window"])]
        if ctx.get("devices"):
            r["devices"] = [d for d in analyst.data.devices() if d.get("mac") in ctx["devices"]]
        out = analyst.ask(q, ctx, topic, r=r)
    else:
        out = analyst.ask(q, route.context if route.context is not None else ctx, route.intent, r=r)
    intent = (out.get("understood") or {}).get("intent")
    details = r.get("details") or {}
    scope, period = None, "now"
    if more and intent in ("why_slow", "activity", "latency", "loss_jitter", "status", "wifi_or_internet"):
        scope = "followup"
        period = {"why_slow": "half", "activity": "day24"}.get(intent, "now")
    elif more:
        # Expand an existing card with its provenance or a related calculation.
        if intent in ("top_devices", "data_used", "device"):
            other = analyst.ask(q, ctx, "data_used" if intent == "device" else "top_devices", r=dict(r))
            out["lines"] += [other["title"], *other["lines"][:2]]
        elif out.get("facts"):
            out["lines"] += [fact["how"] for fact in out["facts"][:2] if fact.get("how")]
        elif out.get("basis"):
            out["lines"].append(out["basis"])
        out["followups"] = out.get("followups") or ["Anything unusual today?", "How is my connection?"]
    elif intent == "status" and out.get("facts") and not (analyst.data.src.reliability() or {}).get("current"):
        scope = "status"
    elif intent == "why_slow":
        scope, period = "diagnosis", "half"
    elif intent == "activity" and re.search(r"\b(gam\w*|play\w*|fps)\b", q, re.I):
        scope, period = "gaming", "day24"
    elif intent == "latency" and not (details.get("threshold") or details.get("agg") in ("min", "max")):
        if details.get("vs_usual") and len(r["times"]) <= 1:
            scope = "comparison"
        elif all(t.key == "now" for t in r["times"]) and re.search(r"\b(now|current\w*|latest)\b", q, re.I):
            scope = "simple_measurement"
    if intent == "define" and re.fullmatch(r"what is jitter[? ]*", q, re.I):
        return _history_card(out, analyzers.respond(evidence_planner.collect("definition", {}, "guide"),
                                                       _shim(masked_q, []), narrator, _slot, state.preference))
    if scope:
        window = Ctx(q, r, analyst.data, []).window(period)
        bundle = evidence_planner.history(scope, analyst.data, window)
        if more or bundle.items or not out.get("facts") or scope == "simple_measurement":
            reply = analyzers.respond(bundle, _shim(masked_q, []), narrator, _slot, state.preference)
            if more or not reply["missing"] or not out.get("facts") or scope == "simple_measurement":
                _history_card(out, reply)
                if out.get("context") is not None:
                    out["context"]["window"] = window.to_dict()
    return out


def _finish(result, route, masker, now, analyst_out=None):
    """Put the one answer shape on every source: where it came from, and what to ask next."""
    origin = route.source
    if analyst_out is not None:
        intent = (analyst_out.get("understood") or {}).get("intent")
        origin = {"define": "glossary", "fixcheck": "fixcheck", "greeting": "talk", "capabilities": "talk",
                  "out_of_scope": "none", None: "clarify"}.get(intent, "history")
        result["answer"] = analyst_out.get("answer") or _text(analyst_out)
        result["sources"] = []
        result["suggest"] = _buttons(analyst_out.get("followups") or [])
    else:
        intent = result.get("intent")
        if intent in ("smalltalk", "help", "offtopic"):
            origin = "none" if intent == "offtopic" else "talk"
        elif intent == "fixcheck":
            origin = "fixcheck"
        elif intent == "clarify":
            origin = "clarify"
        elif result.get("reason") in ("outside", "no_job") and not result.get("answer"):
            origin = "none"
    result["origin"] = origin
    line = SOURCE_LINE.get(origin, "")
    if origin == "history":
        line += f", as of {datetime.fromtimestamp(now):%H:%M}"
    result["source_line"] = line
    result["rule"] = route.rule
    result["rule_why"] = route.note or RULES.get(route.rule, "")
    if route.also and origin == "snapshot" and not result.get("clarify"):
        keep = [s for s in result.get("suggest", []) if s.get("use") != "history"][:2]
        result["suggest"] = [{"label": "From your history", "question": result.get("_q", ""), "use": "history"}] + keep
    result.pop("_q", None)
    return result


def interpret_masked(req: ChartRequest, narrator, analyst, investigation=None, now: float | None = None) -> dict:
    """The older chart-only endpoint: the same masking in front of the same Interpreter."""
    masker = masking.Masker(analyst.data.devices())
    token = masking.GUARD.set(masker.mask)
    try:
        facts = req.facts if isinstance(req.facts, str) else masker.mask_all(list(req.facts))
        notes = req.notes and [chart_chat.Note(**masker.mask_all(n.model_dump())) for n in req.notes]
        history = [chart_chat.Turn(**masker.mask_all(t.model_dump())) for t in req.history]
        masked = req.model_copy(update={"question": masker.mask(req.question), "facts": masker.mask_all(facts) if isinstance(facts, str) else facts,
                                        "notes": notes, "history": history})
        return masker.unmask_all(interpret(masked, narrator, investigation, now))
    finally:
        masking.GUARD.reset(token)


def ask(req: AssistantRequest, narrator, analyst, investigation=None, now: float | None = None) -> dict:
    """Answer one question. `analyst` is the Analyst (history, devices, glossary); `narrator` words verified findings."""
    now = now if now is not None else time.time()
    devices = analyst.data.devices()
    masker = masking.Masker(devices)
    token = masking.GUARD.set(masker.mask)
    try:
        out = _turn(req, narrator, analyst, investigation, now, masker)
    finally:
        masking.GUARD.reset(token)
    # Names are masked for Qwen only. The person sees them, except a name that reads like a sentence, which stays a label.
    return masker.unmask_all(masker.mask_all(out))


def _turn(req, narrator, analyst, investigation, now, masker):
    q = (req.question or "").strip()
    state = chat_state.get(req.conversation) or chat_state.State("")
    if req.preference:
        state.preference = req.preference
    if not state.analyst_ctx and req.context:
        state.analyst_ctx = req.context
    parts = None if req.intent or req.use else split_parts(q)
    if parts:
        done = []
        for n, half in enumerate(parts):
            res = _one(req.model_copy(update={"question": half}), narrator if n == 0 else _Off(), analyst, investigation, now, masker,
                       state, together=True)
            if res.get("origin") in ("none", "clarify") or not (res.get("answer") or res.get("excerpt")):
                done = None
                break
            done.append(res)
        if done:
            merged = {"origin": "parts", "parts": done, "answer": "\n\n".join(p.get("answer") or p.get("excerpt") or "" for p in done),
                      "source_line": "", "sources": [], "source": "measurements", "rule": 0, "rule_why": "two questions in one"}
            return merged
    return _one(req, narrator, analyst, investigation, now, masker, state)


def _one(req, narrator, analyst, investigation, now, masker, state, together=False):
    q = (req.question or "").strip()
    q = cd.correct(q) if q else q
    masked_q = masker.mask(q)
    turns = [chart_chat.Turn(**t) for t in state.turns[-chat_state.MAX_TURNS:]] or list(req.history)
    if together:   # one half of a two-part question: don't stop to ask which ping
        turns = turns + [chart_chat.Turn(question="", sources=[], answer="", intent="clarify")]
    snap = req.snapshot(question=masked_q, history=[])
    if snap is not None:   # the conversation keeps up to MAX_TURNS turns, more than a request is allowed to carry
        snap = snap.model_copy(update={"history": [t for t in turns if all(i < len(snap.facts) for i in t.sources)]})
    if snap is not None:   # whatever the page sent, no name reaches the planner or the model
        snap = snap.model_copy(update={"facts": masker.mask_all(list(snap.facts)),
                                       "notes": [chart_chat.Note(**masker.mask_all(n.model_dump())) for n in snap.notes]})
    current_ping = re.search(r"\b(?:current|now|latest)\b", q, re.I) and re.search(r"\b(?:ping|latency)\b", q, re.I)
    # Device labels in a suggestion resolve locally. Only the masked question enters a prompt.
    lookup = masker.unmask(q)
    r = analyst.read(lookup, None if current_ping else state.analyst_ctx or req.context)
    route = decide(req.model_copy(update={"question": masked_q}), snap, state, analyst, now, r, turns)
    if current_ping and snap and route.source == "snapshot" and not req.use and not re.search(
            r"\b(router|gateway|peak|median|worst|best)\b", q, re.I) and not any(
            note.metric and note.metric.id == "hmHero" and note.metric.name.lower() in ("ping", "internet ping")
            for note in snap.notes):
        route = Route("history", 7, "latency", note="the selected chart has no current ping")
    if route.source == "snapshot" and snap is None:   # no charts picked: the history answers
        route = Route("history", 7, context=state.analyst_ctx)
    if route.source == "snapshot":
        result = interpret(snap, narrator, investigation, now)
        result["_q"] = q
        shown = [it.topic for it in cd.items(snap) if it.index in (result.get("sources") or [])]
        ctx = _ctx_from(state, shown, "ping" if result.get("clarify") else "")
        if ctx:
            state.analyst_ctx = ctx
        return _finish(result, route, masker, now)
    if route.source in ("history", "glossary", "fixcheck"):
        out = _history_answer(analyst, narrator, route, state, r, q, masked_q)
        # Names come back at the boundary in `ask`; the conversation's memory keeps only masked text.
        chat_state.remember_history(state, masked_q, masker.mask(_text(out)), out.get("context") or state.analyst_ctx, "history", out.get("claim_ids", ()))
        return _finish({"source": "measurements", **out}, route, masker, now, analyst_out=out)
    result = _talk(masked_q, turns, snap) if route.source == "talk" else _none(masked_q, turns)
    if route.source == "talk" and not turns and re.fullmatch(r"(hello|hi|hey)[!. ]*", q, re.I):
        result.update(analyzers.respond(evidence_planner.collect("greeting", {}, "guide"),
                                      _shim(masked_q, []), narrator, _slot))
    chat_state.remember_history(state, masked_q, result["answer"], state.analyst_ctx, state.source or "snapshot")
    return _finish(result, route, masker, now)
