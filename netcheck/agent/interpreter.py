"""Snapshot chat with a compatible extractive route for earlier dashboard tabs."""
import json
import re
import threading
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import chart_assessment, chart_chat, chart_dialog, chat_state, uptime_chat
from .llm import CHAT, MODEL, WAIT_FOR_MODEL_S, Busy, Narrator


Reading = Annotated[str, Field(min_length=1, max_length=300)]
ReadingList = Annotated[list[Reading], Field(min_length=1, max_length=chart_chat.MAX_NOTES)]
# Tabs opened before the chart picker update send one line per chart and
# display the selected line directly. Keep those snapshots usable on retry.
LegacySummary = Annotated[str, Field(min_length=1, max_length=1900)]


class ChartRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    facts: ReadingList | LegacySummary
    question: str = Field(default="", max_length=240)
    previous_question: str = Field(default="", max_length=240)
    notes: list[chart_chat.Note] | None = Field(default=None, min_length=1, max_length=chart_chat.MAX_NOTES)
    history: list[chart_chat.Turn] = Field(default_factory=list, max_length=4)
    investigation_source: int | None = Field(default=None, ge=0, lt=chart_chat.MAX_NOTES)
    investigation_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    # The page's conversation id: the server remembers the readings in focus, what was said and any open question
    # under it (`chat_state.py`), so the page needn't resend them. Without one, `history` is used as before.
    conversation: str | None = Field(default=None, pattern=chat_state.ID.pattern)

    @model_validator(mode="after")
    def match_snapshot(self):
        if self.notes is not None:
            if isinstance(self.facts, str) or len(self.notes) != len(self.facts):
                raise ValueError("one note per chart observation is required")
            if self.investigation_source is not None and self.investigation_source >= len(self.facts):
                raise ValueError("investigation reference is outside this snapshot")
            if any(i >= len(self.facts) for t in self.history for i in t.sources):
                raise ValueError("prior reference is outside this snapshot")
        # Earlier clients send every reading to the model. With retrieval,
        # a full dashboard can be larger, but only the best few notes are sent.
        elif isinstance(self.facts, str):
            if len(self.facts.splitlines()) > 24:
                raise ValueError("too many chart summaries")
        elif len(self.facts) > 24 or sum(map(len, self.facts)) > 2600:
            raise ValueError("chart summary too long")
        return self


_SYSTEM = """You are the Theta chart interpreter. Pick the best observation to answer the user's question.
Study the chart readings and choose one ID. For an overview prefer a comparison or pattern.
Use the reading exactly as given. For a question about something else choose 0."""
_slot = threading.BoundedSemaphore(1)


_ORDINAL = {"first": 0, "1": 0, "second": 1, "2": 1}


def _answer_clarification(req: ChartRequest, state) -> ChartRequest:
    """A short reply to an open clarifying question ("the router one", "second") becomes that option's own question."""
    if not state.clarify or not req.question:
        return req
    words = re.findall(r"[a-z0-9]+", req.question.lower())
    if len(words) > 6:
        return req
    options = state.clarify["options"]
    for n, option in enumerate(options):
        if option["label"].lower().split()[0] in words:
            return req.model_copy(update={"question": option["question"]})
    for n, option in enumerate(options):
        if any(_ORDINAL.get(w) == n for w in words):
            return req.model_copy(update={"question": option["question"]})
    return req


def interpret(req: ChartRequest, narrator: Narrator, investigation=None, now: float | None = None) -> dict:
    state = chat_state.get(req.conversation) if req.notes else None
    asked = req.question
    if state is not None:
        if state.turns:
            turns = [chart_chat.Turn(**t) for t in state.turns[-chat_state.MAX_TURNS:] if all(i < len(req.facts) for i in t["sources"])]
            req = req.model_copy(update={"history": turns})
        req = _answer_clarification(req, state)
    result = _interpret_turn(req, narrator, investigation, now)
    if state is not None:
        chat_state.remember(state, req.question, result)
    return result


def _interpret_turn(req: ChartRequest, narrator: Narrator, investigation=None, now: float | None = None) -> dict:
    if req.notes and req.question:
        # Misspelt network words ("pign", "uptim") are fixed first, so a typo is answered like the word it meant.
        req = req.model_copy(update={"question": chart_dialog.correct(req.question)})
    result = _interpret(req, narrator, investigation, now)
    return chart_dialog.with_suggestions(req, chart_dialog.polish(req, result)) if req.notes else result


def _interpret(req: ChartRequest, narrator: Narrator, investigation=None, now: float | None = None) -> dict:
    context = {}
    assessment = None
    classify = None
    if req.notes:
        indexes = chart_chat.retrieve(req)
        finding = chart_chat.investigation_note(req, investigation, indexes)
        if not finding and req.question:
            # "How was last week?" must not be answered from readings of another time.
            plan = chart_dialog.period_plan(req, now)
            if plan:
                return chart_dialog.reply(req, plan, narrator, _slot)
        if not finding:
            # Conversational questions (overall status, problems, activities,
            # follow-ups and small talk) are planned across the whole snapshot.
            classify = chart_dialog.classifier(narrator, _slot)
            ask = chart_dialog.understand(req, classify)
            plan = chart_dialog.plan(req, ask, indexes)
            if plan:
                return chart_dialog.reply(req, plan, narrator, _slot)
        if finding and req.investigation_source is not None:
            indexes = [req.investigation_source]
        context = {"sources": indexes, "finding": finding.statement if finding else "",
                   "window_readings": finding.readings if finding else ""}
        if finding and finding.trace and indexes:
            # The exact sequence and authorship already exist in the saved log.
            return {"source": "investigation", **context}
        if not finding and chart_chat.asks_for_job(req.question):
            return {"source": "measurements", "reason": "no_job", **context, "sources": []}
        if not indexes:
            return {"source": "measurements", "reason": "outside", **context}

        if not finding:
            expanded = chart_chat.explain_metric(req, narrator, indexes, _slot)
            if expanded:
                return expanded
            assessment = uptime_chat.assess(req, indexes) or chart_assessment.assess(req, indexes)
            if assessment:
                context["assessment"] = True
                context["basis"] = assessment.basis
                context["lookup"] = bool(chart_assessment._LOOKUP.search(req.question))
                if assessment.direct:
                    return {"source": "measurements", "answer": assessment.text, **context}

    def fallback(reason, rejected=None):
        if rejected:
            context["rejected"] = rejected
        if assessment:
            context["answer"] = assessment.text
        elif req.notes:
            context["excerpt"] = chart_chat.excerpt(req, indexes, finding)
        return {"source": "measurements", "reason": reason, **context}

    state = narrator.status()
    if not state["enabled"]:
        return fallback("disabled")
    if state["state"] != "ready":
        return fallback("loading" if state["state"] == "loading" else "offline")
    if classify is not None and classify.spent:
        return fallback("skipped")   # at most one model call a turn: Qwen already read this question
    if not _slot.acquire(timeout=WAIT_FOR_MODEL_S):   # another chat turn is still being written
        return fallback("busy")
    try:
        if req.notes:
            answer, why = chart_chat.compose_why(req, narrator, indexes, finding, assessment)
            if not answer:
                return fallback("unverified", why)
            return {"source": "ollama", "model": MODEL, "answer": answer, **context}
        legacy = isinstance(req.facts, str)
        readings = [s.strip() for s in req.facts.splitlines() if s.strip()] if legacy else req.facts
        options = {str(i): fact for i, fact in enumerate(readings, 1)}
        if req.question:
            options["0"] = "There is no information about this in the selected charts."
        schema = {"type": "object", "properties": {"focus": {"enum": list(options)}},
                  "required": ["focus"], "additionalProperties": False}
        data = {"measurements": options, "question": req.question or "What stands out?"}
        if req.question and req.previous_question:
            data["investigation_state"] = {"topic": sorted(chart_dialog.topics_in(req.previous_question))}
        source = json.dumps(data, ensure_ascii=False).replace("<", " ").replace(">", " ")
        raw = narrator._chat(source, model=MODEL, system=_SYSTEM, schema=schema, predict=30, **CHAT)
        result = json.loads(raw)
        if not isinstance(result, dict) or set(result) != {"focus"} or result["focus"] not in list(options):
            return fallback("unverified")
        focus = result["focus"]
        if legacy:
            return {"source": "ollama", "model": MODEL, "answer": options[focus]}
        return {"source": "ollama", "model": MODEL, "index": int(focus) - 1}
    except (ValueError, TypeError, KeyError, AttributeError):
        return fallback("unverified")
    except Busy:   # the model was still writing something else after the wait
        return fallback("busy")
    except (OSError, TimeoutError):
        return fallback("offline")
    finally:
        _slot.release()
