"""Local, extractive chart interpretation.

The browser computes complete observations from the plotted data. Qwen reads
them and chooses which answers the question. It cannot rewrite a number, an
axis, a date or a recommendation. No model-generated prose goes to the page.
"""
import json
import threading
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .llm import MODEL, Narrator


Reading = Annotated[str, Field(min_length=1, max_length=300)]
ReadingList = Annotated[list[Reading], Field(min_length=1, max_length=24)]
# Tabs opened before the chart picker update send one line per chart and
# display the selected line directly. Keep those snapshots usable on retry.
LegacySummary = Annotated[str, Field(min_length=1, max_length=1900)]


class ChartRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    facts: ReadingList | LegacySummary
    question: str = Field(default="", max_length=240)
    previous_question: str = Field(default="", max_length=240)

    @field_validator("facts")
    @classmethod
    def fit_context(cls, facts):
        if isinstance(facts, str):
            if len(facts.splitlines()) > 24:
                raise ValueError("too many chart summaries")
        elif sum(map(len, facts)) > 2600:
            raise ValueError("chart summary too long")
        return facts


_SYSTEM = """You are the NetCheck chart interpreter. Pick the best observation to answer the user's question.
Study the chart readings and choose one ID. For an overview prefer a comparison or pattern.
Use the reading exactly as given. For a question about something else choose 0."""
_slot = threading.BoundedSemaphore(1)


def interpret(req: ChartRequest, narrator: Narrator) -> dict:
    def fallback(reason):
        return {"source": "measurements", "reason": reason}

    state = narrator.status()
    if not state["enabled"]:
        return fallback("disabled")
    if state["state"] != "ready":
        return fallback("loading" if state["state"] == "loading" else "offline")
    if state.get("busy") or not _slot.acquire(blocking=False):
        return fallback("busy")
    try:
        legacy = isinstance(req.facts, str)
        readings = [s.strip() for s in req.facts.splitlines() if s.strip()] if legacy else req.facts
        options = {str(i): fact for i, fact in enumerate(readings, 1)}
        if req.question:
            options["0"] = "There is no information about this in the selected charts."
        schema = {"type": "object", "properties": {"focus": {"enum": list(options)}},
                  "required": ["focus"], "additionalProperties": False}
        data = {"measurements": options, "question": req.question or "What stands out?"}
        if req.question and req.previous_question:
            data["previous_question"] = req.previous_question
        source = json.dumps(data, ensure_ascii=False).replace("<", " ").replace(">", " ")
        raw = narrator._chat(source, model=MODEL, system=_SYSTEM, schema=schema)
        result = json.loads(raw)
        if not isinstance(result, dict) or set(result) != {"focus"} or result["focus"] not in list(options):
            return fallback("unverified")
        focus = result["focus"]
        if legacy:
            return {"source": "ollama", "model": MODEL, "answer": options[focus]}
        return {"source": "ollama", "model": MODEL, "index": int(focus) - 1}
    except ValueError:
        return fallback("unverified")
    except (OSError, TimeoutError):
        return fallback("offline")
    finally:
        _slot.release()
