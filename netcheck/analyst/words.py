"""Turning numbers into plain English, and the shape of an answer.

Every number in an answer goes through these helpers, so the same thing always reads the same way ("47 ms",
"1.2 GB", "about 2× your usual"). Wording ladders (excellent / good / noticeable lag ...) are written for people who
aren't IT experts and match the thresholds the rest of NetCheck uses.
"""
import math
from datetime import datetime


def fb(b) -> str:
    if b is None:
        return "–"
    b = float(b)
    for u in ("B", "KB", "MB", "GB", "TB"):
        if abs(b) < 1000 or u == "TB":
            return f"{b:.0f} {u}" if u == "B" or abs(b) >= 100 else f"{b:.1f} {u}"
        b /= 1000


def fms(v) -> str:
    return "no reply" if v is None or (isinstance(v, float) and math.isnan(v)) else f"{v:.0f} ms"


def fpct(v, digits: int = 0) -> str:
    return "–" if v is None else f"{v:.{digits}f}%"


def fmbps(v) -> str:
    if v is None:
        return "–"
    return f"{v:.1f} Mb/s" if v >= 1 else f"{v * 1000:.0f} kb/s"


def frate(bytes_per_s) -> str:
    return fmbps(None if bytes_per_s is None else bytes_per_s * 8 / 1e6)


def dur(sec) -> str:
    sec = max(0, int(sec or 0))
    d, h, m = sec // 86400, sec % 86400 // 3600, sec % 3600 // 60
    if d:
        return f"{d} day{'s' if d != 1 else ''}" + (f" {h} h" if h else "")
    if h:
        return f"{h} h" + (f" {m} min" if m else "")
    return f"{m} min" if m else f"{sec} s"


def when(ts, now: datetime | None = None) -> str:
    now, d = now or datetime.now(), datetime.fromtimestamp(ts)
    if d.date() == now.date():
        return f"today {d:%H:%M}"
    if (now.date() - d.date()).days == 1:
        return f"yesterday {d:%H:%M}"
    return d.strftime("%a %d %b %H:%M").replace(" 0", " ")


def hour(h: int) -> str:
    return f"{h % 24:02d}:00"


def plural(n, word: str, pl: str | None = None) -> str:
    n = int(round(n))
    return f"{n} {word if n == 1 else (pl or word + 's')}"


def join(items) -> str:
    items = [i for i in items if i]
    return "" if not items else items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def cap(s: str) -> str:
    return s[:1].upper() + s[1:] if s else s


# ---------------------------------------------------------------- judging numbers (same limits as the rest of NetCheck)
def lat_word(ms) -> tuple[str, str]:
    if ms is None:
        return "no reply", "critical"
    if ms < 40:
        return "excellent", "good"
    if ms < 80:
        return "good", "good"
    if ms < 150:
        return "noticeable lag", "warning"
    if ms < 300:
        return "poor", "serious"
    return "very poor", "critical"


def loss_word(pct) -> tuple[str, str]:
    if pct is None:
        return "unknown", ""
    if pct == 0:
        return "no loss", "good"
    if pct < 1:
        return "almost no loss", "good"
    if pct < 5:
        return "some loss", "warning"
    if pct < 20:
        return "heavy loss", "serious"
    return "very heavy loss", "critical"


def jitter_word(ms) -> tuple[str, str]:
    if ms is None:
        return "unknown", ""
    return ("steady", "good") if ms <= 10 else ("a little uneven", "good") if ms <= 30 else ("uneven", "warning") if ms <= 60 else ("very uneven", "serious")


SINR_MEANING = {"excellent": "a very clean signal", "good": "a clean signal", "fair": "usable, but noise costs speed",
                "poor": "noise as loud as the signal: expect lag and resent data"}

LEVELS = ["good", "", "warning", "serious", "critical"]


def worst(*levels) -> str:
    ls = [l for l in levels if l and l in LEVELS]  # "" = no opinion, never worse than good
    return max(ls, key=LEVELS.index) if ls else ""


def vs(now_v, usual_v, unit: str = "ms", fmt=None, higher_is_worse: bool = True) -> str:
    """'about 2× your usual 47 ms', '30% below your usual 47 ms', 'about the same as usual (47 ms)'."""
    fmt = fmt or (fms if unit == "ms" else fb if unit == "B" else fmbps if unit == "Mb/s" else (lambda v: f"{v:.1f}{unit}"))
    if now_v is None or usual_v is None or usual_v <= 0:
        return ""
    r = now_v / usual_v
    if 0.85 <= r <= 1.18:
        return f"about the same as usual ({fmt(usual_v)})"
    if r >= 1.8:
        return f"about {r:.1f}× your usual {fmt(usual_v)}".replace(".0×", "×")
    if r > 1:
        return f"{(r - 1) * 100:.0f}% {'higher' if higher_is_worse else 'more'} than your usual {fmt(usual_v)}"
    return f"{(1 - r) * 100:.0f}% {'lower' if higher_is_worse else 'less'} than your usual {fmt(usual_v)}"


def vs_other(now_v, other_v, other_label: str) -> str:
    """'about the same as yesterday', '40% higher than yesterday', 'about 2x yesterday's'."""
    if now_v is None or not other_v:
        return ""
    r = now_v / other_v
    if 0.9 <= r <= 1.1:
        return f"about the same as {other_label}"
    if r >= 1.8:
        return f"about {r:.1f}× {other_label}'s".replace(".0×", "×")
    return f"{abs(r - 1) * 100:.0f}% {'higher' if r > 1 else 'lower'} than {other_label}"


def during(w) -> str:
    """A window's label ready to follow a verb: 'in the last 24 hours', 'on Saturday', 'yesterday evening'."""
    lab = w.label if hasattr(w, "label") else str(w)
    if lab.startswith(("the last", "the past", "the next")):
        return "in " + lab
    if lab.split(" ")[0] in ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"):
        return "on " + lab
    return lab


def num(v, digits: int = 0) -> str:
    return "–" if v is None else f"{v:.{digits}f}".replace("-", "−")


def trend(values) -> str:
    """'rising', 'falling' or 'steady', from the first vs. last third (robust to single spikes)."""
    v = [x for x in values if x is not None and not (isinstance(x, float) and math.isnan(x))]
    if len(v) < 6:
        return ""
    k = len(v) // 3
    a, b = sorted(v[:k])[k // 2], sorted(v[-k:])[k // 2]
    if a <= 0:
        return ""
    r = b / a
    return "rising" if r > 1.25 else "falling" if r < 0.8 else "steady"


# ---------------------------------------------------------------- the shape of an answer
class Answer:
    """What the panel shows: a headline with a status dot, a few plain sentences, the key figures (each with how it was
    computed), an optional small chart, links to the right page, follow-up questions, and what it was based on."""

    def __init__(self, title: str, level: str = "", kind: str = "answer"):
        self.d = {"kind": kind, "title": title, "level": level, "lines": [], "facts": [], "chart": None, "links": [],
                  "followups": [], "basis": "", "sections": []}

    def say(self, *sentences):
        self.d["lines"] += [cap(s.strip()) for s in sentences if s and s.strip()]
        return self

    def fact(self, label: str, value: str, how: str = ""):
        self.d["facts"].append({"label": label, "value": value, "how": how})
        return self

    def level(self, *levels):
        self.d["level"] = worst(self.d["level"], *levels)
        return self

    def chart(self, kind: str, title: str, points: list, unit: str = "", ref: float | None = None, ref_label: str = ""):
        """kind 'line' (points: [[ts, value], ...]) or 'bars' (points: [[label, value], ...])."""
        if points:
            self.d["chart"] = {"kind": kind, "title": title, "points": points, "unit": unit, "ref": ref, "ref_label": ref_label}
        return self

    def link(self, href: str, text: str):
        if not any(l["href"] == href for l in self.d["links"]):
            self.d["links"].append({"href": href, "text": text})
        return self

    def follow(self, *questions):
        self.d["followups"] += [q for q in questions if q and q not in self.d["followups"]]
        return self

    def basis(self, text: str):
        self.d["basis"] = text
        return self

    def section(self, title: str, lines: list[str]):
        self.d["sections"].append({"title": title, "lines": [cap(l) for l in lines if l]})
        return self

    def out(self) -> dict:
        self.d["followups"] = self.d["followups"][:4]
        return self.d
