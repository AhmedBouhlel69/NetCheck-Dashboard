"""NetCheck Analyst: explains NetCheck's own figures in plain English. It is not a chatbot.

It only talks about this network's measurements, runs entirely on this PC, and never invents a number: every figure
in an answer is read from the same data the dashboard shows, and can show how it was computed.

    nlu.py       understanding a question: topic (a small intent model trained here), times, devices, details
    intents.py   the topics and the example phrasings the model learns from
    data.py      reading the measurements for any time window, and what's usual for it
    words.py     numbers into plain English, and the shape of an answer
    answers.py   one answer per topic          figures.py   "Explain" for each chart, page briefings
    noticed.py   things worth knowing, unasked  report.py    a plain-language report for a period
    eval.py      how well it understands:  python -m netcheck.analyst.eval
"""
import json
import threading
import time
import traceback
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path

from . import figures, nlu, report  # noqa: F401  (report registers its answer)
from .answers import HANDLERS, Ctx
from .data import Data, Sources
from .intents import TOPICS
from .noticed import noticed
from .words import Answer

UNSURE, CHECK = 0.30, 0.55  # below UNSURE: ask what was meant; below CHECK: answer, and offer the alternatives

__all__ = ["Analyst", "Sources"]


class Analyst:
    def __init__(self, sources: Sources, data_dir: Path, glossary_path: Path):
        self.data = Data(sources)
        self.model = nlu.IntentModel(Path(data_dir) / "analyst_learned.json")
        try:
            self.terms = json.loads(Path(glossary_path).read_text("utf-8"))["terms"]
        except Exception:
            self.terms = []
        self._noticed: tuple[float, list] = (0.0, [])
        threading.Thread(target=self.model.fit, daemon=True, name="analyst-train").start()  # ready before the first question

    # ---------------------------------------------------------------- helpers
    def noticed(self) -> list[dict]:
        if time.time() - self._noticed[0] > 60:
            try:
                self._noticed = (time.time(), noticed(self.data))
            except Exception:
                traceback.print_exc()
                self._noticed = (time.time(), [])
        return self._noticed[1]

    def _ctx(self, q: str, r: dict) -> Ctx:
        return Ctx(q, r, self.data, self.terms, self.noticed())

    def _billing_day(self) -> int:
        try:
            return int(self.data.src.hist.get_settings().get("billing_day") or 1)
        except Exception:
            return 1

    @staticmethod
    def _failed(e: Exception) -> dict:
        traceback.print_exc()
        return Answer("Something went wrong reading the data", "warning").say(f"({type(e).__name__}: {e}) The rest of NetCheck is unaffected; try again in a moment.").out()

    # ---------------------------------------------------------------- the API
    def read(self, q: str, context: dict | None = None) -> dict:
        """What the question is about (topic, confidence, times, devices), without answering it."""
        return nlu.classify(self.model, (q or "").strip()[:300], devices=self.data.devices(), terms=self.terms, context=context,
                            billing_day=self._billing_day())

    def ask(self, q: str, context: dict | None = None, force_intent: str | None = None, r: dict | None = None) -> dict:
        q = (q or "").strip()[:300]
        if not q:
            return Answer("Ask me about your connection", "").say("For example: “Why is it slow?” or “How much data did we use today?”").out()
        r = r or self.read(q, context)
        if force_intent in HANDLERS:
            r.update(intent=force_intent, prob=1.0, rule="you chose this topic", topic=TOPICS.get(force_intent, (force_intent,))[0])
        intent, prob = r["intent"], r["prob"]
        if prob < UNSURE and intent not in ("out_of_scope", "greeting", "define"):
            choices = [i for i in [intent] + [a for a, _ in r["alternatives"]] if i in HANDLERS and i != "out_of_scope"][:3]
            out = Answer("I'm not sure what you mean", "").say("Did you mean one of these? Tap the right one: I'll remember this phrasing on this PC.").out()
            out["choices"] = [{"intent": i, "topic": TOPICS[i][0]} for i in choices]
            out["understood"] = {"intent": None, "prob": prob, "question": q}
            return out
        try:
            out = HANDLERS[intent](self._ctx(q, r)).out()
        except Exception as e:
            out = self._failed(e)
        t0 = r["times"][0] if r["times"] else None
        out["understood"] = {"intent": intent, "topic": r["topic"], "prob": round(prob, 2), "rule": r["rule"], "question": q,
                             "window": t0.label if t0 else None, "devices": [d["name"] for d in r["devices"]][:3],
                             "term": r["term"]["k"] if r.get("term") and intent == "define" else None}
        out["context"] = {"intent": intent, "window": t0.to_dict() if t0 else None, "devices": [d["mac"] for d in r["devices"]]}
        if prob < CHECK and intent not in ("greeting", "out_of_scope"):
            out["choices"] = [{"intent": a, "topic": TOPICS[a][0]} for a, _ in r["alternatives"] if a in HANDLERS and a != "out_of_scope"][:2]
        return out

    def brief(self, page: str) -> dict:
        try:
            return figures.brief(page, self._ctx("", {"intent": "status", "times": [], "details": {}, "devices": []}))
        except Exception as e:
            return self._failed(e)

    def explain(self, fig: str) -> dict:
        if fig not in figures.FIGS:
            return Answer("Nothing to explain here", "").out()
        try:
            return figures.explain(fig, self._ctx("", {"intent": "explain", "times": [], "details": {}, "devices": []}))
        except Exception as e:
            return self._failed(e)

    def suggest(self, page: str) -> list[str]:
        out = list(figures.SUGGEST.get(page, figures.SUGGEST["overview"]))
        if page == "devices":
            top = self.data.usage_by_device(figures.deflt("today", datetime.now()))[:1]
            if top:
                out[-1] = f"How much did {top[0]['name']} use this week?"
        return out

    def complete(self, q: str, n: int = 5) -> list[str]:
        """Questions that start like (or look like) what's being typed: the suggestions, topic examples, and the
        same questions about this household's own devices."""
        q = q.strip().lower()
        if len(q) < 2:
            return []
        pool = {s for v in figures.SUGGEST.values() for s in v} | {v[1] for v in TOPICS.values() if v[1]}
        for d in self.data.devices()[:12]:
            pool |= {f"How much did {d['name']} use today?", f"Is {d['name']} online?"}
        pool |= {"What was the worst ping yesterday evening?", "How much data did we use this week?", "Compare today's latency with yesterday",
                 "How often was latency above 200 ms today?", "Was the internet down last night?", "How much data did we use last week?",
                 "What is the difference between MB and Mb/s?", "Why was it slow yesterday evening?"}

        def score(s: str) -> float:
            sl = s.lower()
            if sl.startswith(q):
                return 2 + len(q) / len(sl)
            words = [w for w in q.split() if len(w) > 2]
            hit = sum(1 for w in words if w in sl) / max(1, len(words))
            return hit + SequenceMatcher(None, q, sl[:len(q) + 8]).ratio() * 0.5
        ranked = sorted(pool, key=score, reverse=True)
        return [s for s in ranked if score(s) > 0.75][:n]

    def learn(self, q: str, intent: str) -> dict:
        self.model.learn(q, intent)
        return {"ok": True, "learned": len(self.model.learned())}

    @staticmethod
    def topics() -> list[dict]:
        return [{"intent": k, "topic": v[0], "example": v[1]} for k, v in TOPICS.items() if k not in ("out_of_scope", "greeting")]
