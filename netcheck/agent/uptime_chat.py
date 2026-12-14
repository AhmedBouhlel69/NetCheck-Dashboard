"""Interpret the availability periods in an Internet uptime chart snapshot."""
import re
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Uptime(BaseModel):
    model_config = ConfigDict(extra="forbid")
    period: Literal["24h", "7d", "30d"]
    pct: float = Field(ge=0, le=100)
    outages: int = Field(ge=0)
    down_s: int | None = Field(default=None, ge=0)
    active: bool = False

    @property
    def grade(self):
        # Same zone boundaries as the chart in reliability.js.
        return "good" if self.pct >= 99.9 else "fair" if self.pct >= 99 else "poor"


_PERIODS = {
    "24h": r"\b(?:24\s*(?:h|hr|hrs|hours?)|past day|last day|daily)\b",
    "7d": r"\b(?:7\s*(?:d|days?)|week|weekly)\b",
    "30d": r"\b(?:30\s*(?:d|days?)|month|monthly)\b",
}
_LABELS = {"24h": "24 hours", "7d": "7 days", "30d": "30 days"}
_METRIC = re.compile(r"\b(?:up\s*time|availability|outages?|down\s*time|offline)\b", re.I)
_DEFINITION = re.compile(r"\b(?:what is (?:internet )?uptime|define|definition|what does (?:internet )?uptime mean)\b", re.I)


def reading(fact, note):
    if note.uptime:
        return note.uptime
    # Open tabs from before the structured snapshot still send this exact sentence.
    match = re.fullmatch(
        r"Uptime over (24 hours|one week \(7 days\)|30 days) was (\d{1,3}\.\d\d)%, with "
        r"(\d{1,9}) outages?(?: lasting (?:(\d+)m )?(\d+)s in total)?\.", fact)
    if not match or float(match[2]) > 100:
        return None
    period = {"24 hours": "24h", "one week (7 days)": "7d", "30 days": "30d"}[match[1]]
    down_s = int(match[4] or 0) * 60 + int(match[5] or 0)
    return Uptime(period=period, pct=float(match[2]), outages=int(match[3]), down_s=down_s)


def select(req, indexes, compare):
    """Resolve period references before lexical overlap with unrelated numbers."""
    rows = {i: row for i, (fact, note) in enumerate(zip(req.facts, req.notes))
            if (row := reading(fact, note))}
    if not rows:
        return indexes
    q = req.question
    prior = req.history[-1].sources if req.history else []
    previous = next((i for i in prior if i in rows), None)
    periods = [k for k, pattern in _PERIODS.items() if re.search(pattern, q, re.I)]
    explicit = _METRIC.search(q)
    relevant = explicit or (previous is not None and periods) or (indexes and all(i in rows for i in indexes))
    if not relevant:
        return indexes
    if re.search(r"\b(?:ping|signal|speed|upload|download|jitter|incidents?|wi-fi|router)\b", q, re.I):
        return indexes
    # Don't quietly substitute a different range for a period we didn't capture.
    if re.search(r"\b\d+\s*(?:hours?|hrs?|days?|weeks?|months?)\b", q, re.I) and not periods:
        return []
    if periods:
        selected = [i for i, row in rows.items() if row.period in periods]
        if len(selected) != len(periods):
            return []
        if compare and len(selected) == 1 and previous is not None and previous not in selected:
            selected.insert(0, previous)
        return selected
    if compare:
        return list(rows)[:3]
    if previous is not None:
        return [previous]
    return [next((i for i, row in rows.items() if row.active), next(iter(rows)))]


@dataclass(frozen=True)
class Assessment:
    text: str
    row: Uptime | None = None

    basis = ""

    @property
    def direct(self):
        return self.row is None

    def accepts(self, answer, stated):
        row = self.row
        if not row or "uptime" not in answer.lower():
            return False
        allowed = {row.grade}
        if row.pct == 100 and not row.outages:
            allowed.add("excellent")
        if not stated or not stated <= allowed:
            return False
        if re.search(r"\b(?:not|isn't|wasn't|uninterrupted|perfect|guaranteed|reliable|entire|downtime|offline)\b", answer, re.I):
            return False
        if any(k != row.period and re.search(pattern, answer, re.I) for k, pattern in _PERIODS.items()):
            return False
        if re.search(r"\boutages?\b", answer, re.I):
            return not row.outages and row.pct == 100 and bool(re.search(r"\bno (?:internet )?outages\b", answer, re.I))
        return True


def assess(req, indexes):
    rows = [reading(req.facts[i], req.notes[i]) for i in indexes]
    if not rows or not all(rows):
        return None
    question = req.question
    if _DEFINITION.search(question):
        return Assessment("Uptime is the share of monitored time your internet was reachable. "
                          "Slow connections can still count as online.")
    if re.search(r"\b(?:why|how come)\b", question, re.I) and rows[0].outages == 0:
        return Assessment("NetCheck recorded no internet outages during the time it could monitor. "
                          "Slow periods and Wi-Fi interruptions are counted separately.")
    if re.search(r"\b(?:why|cause\w*|next|should I do|recommend\w*)\b", question, re.I):
        return None
    if len(rows) > 1:
        best = max(r.pct for r in rows)
        top = [_LABELS[r.period] for r in rows if r.pct == best]
        if len(top) == len(rows):
            return Assessment("Uptime was the same across the selected periods. These periods overlap.")
        return Assessment(f"Your highest measured uptime was {best:.2f}% over the last {' and '.join(top)}. "
                          "The periods overlap, so the outage counts should not be added together.")
    row = rows[0]
    if row.pct == 100 and row.outages == 0:
        detail = "NetCheck recorded no internet outages while monitoring."
    elif row.pct == 100:
        detail = "The percentage rounds to full uptime despite recorded interruptions."
    elif row.grade == "good":
        detail = "It met the Reliability page's top availability threshold."
    elif row.grade == "fair":
        detail = "It fell below the Reliability page's top availability threshold."
    else:
        detail = "It fell into the lowest availability range on the Reliability page."
    if re.search(r"\b(?:how many|outage count|any outages?)\b", question, re.I):
        noun = "outage" if row.outages == 1 else "outages"
        return Assessment(f"NetCheck recorded {row.outages} internet {noun} in the last {_LABELS[row.period]}.")
    if re.search(r"\b(?:down|downtime|offline)\b", question, re.I) and row.down_s is not None:
        minutes, seconds = divmod(row.down_s, 60)
        duration = (f"{minutes}m " if minutes else "") + f"{seconds}s"
        return Assessment(f"Recorded internet downtime totaled {duration} in the last {_LABELS[row.period]}.")
    if question and row.pct == 100 and not row.outages:
        detail = "That is the best possible result for the time NetCheck monitored."
    return Assessment(f"Your internet uptime was {row.grade}. {detail}", row)
