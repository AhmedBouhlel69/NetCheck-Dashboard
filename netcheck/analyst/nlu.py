"""Understanding a question about NetCheck's figures: topic (intent), times, devices, terms and other details.

- Intent: TF-IDF on words and letter fragments (typo-tolerant) + logistic regression, trained on intents.TRAIN and on
  corrections saved on this PC. Rules on top handle what a bag of words can't (a glossary question vs. a reading,
  a named device, follow-ups like "and yesterday?"). Low confidence never guesses: the analyst asks "did you mean".
- Times: plain-English expressions become concrete windows ("yesterday evening" = yesterday 18:00-24:00).
- Devices: names, distinctive words of names ("Sam" in "Phone Sam") and kinds ("the camera"), typo-tolerant.
Everything runs locally; nothing is sent anywhere.
"""
import json
import re
import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from difflib import SequenceMatcher
from pathlib import Path

from .intents import TOPICS, TRAIN

STOP = set("""a an the my our your me i we us you it its is are was were be been do does did to of in on at for from by
with and or but how what whats which who whom when where why can could should would will shall may might much many any
some this that these those there here about please tell show give get have has had so very just really right now
than then also as up down out over under again more most less few all each every not no yes if into onto""".split())
DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
WORDNUM = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
           "nine": 9, "ten": 10, "twelve": 12, "fourteen": 14, "thirty": 30, "few": 3, "couple of": 2}
PARTS = {"morning": (6, 12), "afternoon": (12, 18), "evening": (18, 24), "night": (18, 30)}  # night runs to 06:00


# ---------------------------------------------------------------- times
@dataclass
class Window:
    start: float
    end: float
    label: str
    key: str = ""
    future: bool = False

    @property
    def hours(self) -> float:
        return (self.end - self.start) / 3600

    def to_dict(self) -> dict:
        return {"start": self.start, "end": self.end, "label": self.label, "key": self.key, "future": self.future}

    @staticmethod
    def from_dict(d: dict) -> "Window":
        return Window(d["start"], d["end"], d["label"], d.get("key", ""), d.get("future", False))


def _num(s: str) -> int:
    return int(s) if s.isdigit() else WORDNUM.get(s, 1)


def _day(now: datetime, back: int) -> datetime:
    return (now - timedelta(days=back)).replace(hour=0, minute=0, second=0, microsecond=0)


def _dname(d: datetime) -> str:
    return d.strftime("%a %d %b").replace(" 0", " ")


def _part(day: datetime, part: str, now: datetime, label: str) -> Window:
    h0, h1 = PARTS[part]
    s, e = day + timedelta(hours=h0), day + timedelta(hours=h1)
    return Window(s.timestamp(), min(e, now).timestamp() if s < now else e.timestamp(), label, part, future=s > now)


def _clock(h: str, m: str | None, ap: str | None) -> float | None:
    h = int(h)
    if ap == "pm" and h < 12:
        h += 12
    elif ap == "am" and h == 12:
        h = 0
    return h + (int(m) / 60 if m else 0) if 0 <= h <= 24 else None


def parse_times(text: str, now: datetime | None = None, billing_day: int = 1) -> list[Window]:
    """Every time expression in the text, in order. Clock times ("at 9pm") attach to a named day if there is one."""
    now = now or datetime.now()
    t = text.lower()
    found: list[tuple[int, int, object]] = []  # (start, end, Window | ("clock", h0, h1))

    def add(m, w):
        found.append((m.start(), m.end(), w))
    today = _day(now, 0)
    for m in re.finditer(r"\b(?:in the |over the |during the )?(?:last|past|previous) (\d+|a|one|two|three|four|five|six|seven|ten|twelve|fourteen|thirty|few|couple of) (minutes?|mins?|hours?|hrs?|days?|weeks?)\b", t):
        n, u = _num(m.group(1)), m.group(2)
        sec = n * (60 if u.startswith("min") else 3600 if u.startswith(("hour", "hr")) else 86400 if u.startswith("day") else 7 * 86400)
        unit = "minute" if u.startswith("min") else "hour" if u.startswith(("hour", "hr")) else "day" if u.startswith("day") else "week"
        add(m, Window(now.timestamp() - sec, now.timestamp(), f"the last {n} {unit}{'s' if n != 1 else ''}", f"last{unit}"))
    for m in re.finditer(r"\b(?:the )?(last|past) (hour|day|24 hours|week|month)\b", t):
        which, u = m.groups()
        if u == "hour":
            add(m, Window(now.timestamp() - 3600, now.timestamp(), "the last hour", "hour"))
        elif u in ("day", "24 hours"):
            add(m, Window(now.timestamp() - 86400, now.timestamp(), "the last 24 hours", "day24"))
        elif u == "week" and which == "past":
            add(m, Window(now.timestamp() - 7 * 86400, now.timestamp(), "the past 7 days", "week7"))
        elif u == "week":
            mon = today - timedelta(days=today.weekday())
            s = mon - timedelta(days=7)
            add(m, Window(s.timestamp(), mon.timestamp(), f"last week ({_dname(s)} – {_dname(mon - timedelta(days=1))})", "lastweek"))
        elif which == "past":
            add(m, Window(now.timestamp() - 30 * 86400, now.timestamp(), "the past 30 days", "month30"))
        else:
            first = today.replace(day=1)
            s = (first - timedelta(days=1)).replace(day=1)
            add(m, Window(s.timestamp(), first.timestamp(), f"last month ({s.strftime('%B')})", "lastmonth"))
    for m in re.finditer(r"\b(?:the )?next (\d+|24|few|couple of)? ?(hours?|days?)\b", t):
        n = _num(m.group(1)) if m.group(1) else 1
        sec = n * (3600 if m.group(2).startswith("hour") else 86400)
        add(m, Window(now.timestamp(), now.timestamp() + sec, f"the next {n} {m.group(2).rstrip('s')}{'s' if n != 1 else ''}", "next", True))
    for m in re.finditer(r"\btomorrow(?: (morning|afternoon|evening|night))?\b", t):
        d = _day(now, -1)
        add(m, _part(d, m.group(1), now, f"tomorrow {m.group(1)}") if m.group(1)
            else Window(d.timestamp(), (d + timedelta(days=1)).timestamp(), "tomorrow", "tomorrow", True))
    for m in re.finditer(r"\b(?:right now|currently|at the moment|at present|now)\b", t):
        add(m, Window(now.timestamp() - 900, now.timestamp(), "right now (the last 15 minutes)", "now"))
    for m in re.finditer(r"\b(?:this|tonight's|today's) (morning|afternoon|evening)\b|\btonight\b", t):
        part = m.group(1) or "evening"
        add(m, _part(today, part, now, "tonight" if m.group(0) == "tonight" else f"this {part}"))  # future if not started yet
    for m in re.finditer(r"\b(?:last night|yesterday (morning|afternoon|evening|night))\b", t):
        part = m.group(1) or "night"
        add(m, _part(_day(now, 1), part, now, "last night" if part == "night" else f"yesterday {part}"))
    for m in re.finditer(r"\b(?:the )?day before yesterday\b", t):
        d = _day(now, 2)
        add(m, Window(d.timestamp(), (d + timedelta(days=1)).timestamp(), f"{_dname(d)} (the day before yesterday)", "day"))
    for m in re.finditer(r"\byesterday\b", t):
        d = _day(now, 1)
        add(m, Window(d.timestamp(), today.timestamp(), "yesterday", "yesterday"))
    for m in re.finditer(r"\b(?:today|so far today|this day)\b", t):
        add(m, Window(today.timestamp(), now.timestamp(), "today", "today"))
    for m in re.finditer(r"\bthis week\b", t):
        mon = today - timedelta(days=today.weekday())
        add(m, Window(mon.timestamp(), now.timestamp(), f"this week (since {_dname(mon)})", "thisweek"))
    for m in re.finditer(r"\bthis month\b", t):
        first = today.replace(day=1)
        add(m, Window(first.timestamp(), now.timestamp(), f"this month (since {_dname(first)})", "thismonth"))
    for m in re.finditer(r"\b(?:this |current )?billing (?:period|month|cycle)\b", t):
        s = today.replace(day=billing_day)
        if s > today:
            s = (s - timedelta(days=28)).replace(day=billing_day)
        add(m, Window(s.timestamp(), now.timestamp(), f"this billing period (since {_dname(s)})", "billing"))
    for m in re.finditer(r"\b(?:on |last )?(" + "|".join(DAYS) + r")s?(?: (morning|afternoon|evening|night))?\b", t):
        back = (now.weekday() - DAYS.index(m.group(1))) % 7
        d = _day(now, back)
        name = "today" if back == 0 else d.strftime("%A")
        add(m, _part(d, m.group(2), now, f"{name} {m.group(2)}") if m.group(2)
            else Window(d.timestamp(), min(d + timedelta(days=1), now).timestamp(), name, "day"))
    for m in re.finditer(r"\bbetween (\d{1,2})(?::(\d{2}))? ?(am|pm)? and (\d{1,2})(?::(\d{2}))? ?(am|pm)?\b", t):
        ap2 = m.group(6) or m.group(3)
        h0, h1 = _clock(m.group(1), m.group(2), m.group(3) or ap2), _clock(m.group(4), m.group(5), ap2)
        if h0 is not None and h1 is not None:
            add(m, ("clock", h0, h1 if h1 > h0 else h1 + 24))
    for m in re.finditer(r"\b(?:at|around|about|by) (\d{1,2})(?::(\d{2}))? ?(am|pm|h)?\b(?!\s*(?:ms|mb/s|mbps|mb|gb|kb|%|dbm?|devices?|minutes?|mins?|hours?|hrs?|days?|weeks?|times?|s\b))|\b(\d{1,2}) ?(am|pm)\b|\b(\d{1,2}):(\d{2})\b", t):
        if m.group(1):
            if not (m.group(2) or m.group(3)) and int(m.group(1)) > 24:
                continue
            h = _clock(m.group(1), m.group(2), m.group(3) if m.group(3) != "h" else None)
        elif m.group(4):
            h = _clock(m.group(4), None, m.group(5))
        else:
            h = _clock(m.group(6), m.group(7), None)
        if h is not None:
            add(m, ("clock", h, h + 1))
    # keep the longest expression where several overlap, in order of appearance
    found.sort(key=lambda f: (f[0], -(f[1] - f[0])))
    kept, pos = [], -1
    for s, e, w in found:
        if s >= pos:
            kept.append(w)
            pos = e
    days = [w for w in kept if isinstance(w, Window) and w.key in ("day", "yesterday", "today")]
    out = []
    for w in kept:
        if isinstance(w, Window):
            if w in days and any(isinstance(x, tuple) for x in kept):
                continue  # a named day that a clock time attaches to (below)
            out.append(w)
            continue
        _, h0, h1 = w
        base = datetime.fromtimestamp(days[0].start) if days else today
        s, e = base + timedelta(hours=h0), base + timedelta(hours=h1)
        if not days and s > now:  # "at 9pm" before 9pm means yesterday's
            s, e = s - timedelta(days=1), e - timedelta(days=1)
        day = days[0].label if days else ("today" if s.date() == now.date() else "yesterday")
        lab = f"{day} {s.strftime('%H:%M')}–{e.strftime('%H:%M')}"
        out.append(Window(s.timestamp(), min(e, now).timestamp() if s < now else e.timestamp(), lab, "clock", s > now))
    return out


# ---------------------------------------------------------------- other details
METRICS = [("loss", r"packet loss|\bloss\b|dropped packets|packets? (?:being )?(?:dropped|lost)|drop packets"),
           ("jitter", r"jitter|choppy|stab(?:le|ility)|unstable"),
           ("latency", r"\bping\b|latency|\blag\b|laggy|delay|response time|\bms\b"),
           ("speed", r"speed|mbps|mb/s|how fast|bandwidth|fastest|slowest"),
           ("traffic", r"traffic|throughput|busy|being used|bandwidth used|line full"),
           ("data", r"\bdata\b|\bgb\b|gigabytes?|usage|\bused\b|consumption|download(?:ed)?\b|upload(?:ed)?\b"),
           ("signal", r"signal|sinr|rsrp|rsrq|reception|bars")]
AGGS = [("max", r"worst|highest|max(?:imum)?|peak|most|biggest|longest"), ("min", r"best|lowest|min(?:imum)?|least|shortest"),
        ("count", r"how (?:often|many times)|number of times|count"), ("median", r"average|mean|typical|usual|median|normally"),
        ("sum", r"total|in total|altogether|how much")]


def details(text: str) -> dict:
    t = text.lower()
    d = {"metrics": [m for m, rx in METRICS if re.search(rx, t)],
         "agg": next((a for a, rx in AGGS if re.search(rx, t)), None),
         "compare": bool(re.search(r"compar|\bvs\.?\b|versus|than (?:usual|normal|before|yesterday|last|the)|differ", t)),
         "vs_usual": bool(re.search(r"usual|normal|typical(?:ly)?|than before", t)),
         "direction": "down" if re.search(r"download", t) else "up" if re.search(r"upload", t) else None}
    m = re.search(r"(?:above|over|more than|higher than|greater than|exceed(?:ing|ed)?|>) ?(\d+(?:\.\d+)?) ?(ms|%|mb/s|mbps|gb|mb)?", t)
    if m:
        d["threshold"] = {"value": float(m.group(1)), "unit": m.group(2)}
    m = re.search(r"(?:below|under|less than|lower than|<) ?(\d+(?:\.\d+)?) ?(ms|%|mb/s|mbps|gb|mb)?", t)
    if m:
        d["below"] = {"value": float(m.group(1)), "unit": m.group(2)}
    return d


def find_term(text: str, terms: list[dict]) -> dict | None:
    """The glossary term a question is about (longest match wins)."""
    t, best = " " + re.sub(r"[?!.,]", " ", text.lower()) + " ", None
    for e in terms:
        for w in [e["k"], e.get("full") or ""] + list(e.get("cs") or []) + list(e.get("ci") or []):
            w = w.lower().strip()
            for part in [w] + ([p.strip() for p in w.split(" / ")] if " / " in w else []):
                if len(part) >= 2 and re.search(r"(?<![\w])" + re.escape(part) + r"(?![\w])", t):
                    if not best or len(part) > best[0]:
                        best = (len(part), e)
    return best[1] if best else None


# ---------------------------------------------------------------- devices
TYPE_WORDS = {"tv": ["tv", "television", "chromecast"], "camera": ["camera", "cam", "cctv"], "phone": ["phone", "smartphone", "mobile"],
              "iphone": ["iphone"], "ipad": ["ipad", "tablet"], "computer": ["computer", "laptop", "desktop", "pc"],
              "console": ["console", "playstation", "xbox", "switch"], "printer": ["printer"], "watch": ["watch"],
              "speaker": ["speaker", "alexa", "echo"]}
NOT_DEVICE = STOP | {"device", "devices", "data", "internet", "network", "wifi", "wi-fi", "router", "signal", "usage", "speed",
                     "today", "yesterday", "week", "month", "night", "evening", "morning", "unknown", "private", "randomized",
                     "mac", "computer", "phone", "online", "offline", "used", "use", "using"}
# everyday words that also turn up in device names ("Work laptop", "Living room TV"): a single one of these is not
# enough to mean a device (the full name, or a distinctive word like "Sam", is)
COMMON = set("""work home office room living kitchen bed bedroom bath garden door front back main old new big small mini
max pro plus air light smart one two box hub cam game games play guest kids family house upstairs downstairs left
right top bottom side north south east west red blue black white green pink gold silver note book view link star""".split())


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9 ]+", " ", s.lower().replace("’", "'").replace("'s", "")).strip()


def find_devices(text: str, devices: list[dict]) -> tuple[list[dict], list[tuple[int, int]], str]:
    """Devices a question mentions, the spans to mask, and how strong the match is ("name", "word", "kind" or "")."""
    t = _norm(text)
    words = t.split()
    hits: dict[str, tuple[int, dict, tuple[int, int]]] = {}  # mac -> (strength, device, word span)
    for d in devices:
        name = _norm(d.get("name") or "")
        kind = _norm(d.get("type") or "")
        tokens = [w for w in name.split() if len(w) >= 3 and w not in NOT_DEVICE and w not in COMMON and not w.isdigit()]
        kinds = {k for k, ws in TYPE_WORDS.items() if any(w in kind.split() or w in name.split() for w in ws)}
        if d.get("is_self"):
            kinds.add("self")
        for n in (3, 2, 1):
            for i in range(len(words) - n + 1):
                g = " ".join(words[i:i + n])
                score = 0
                if name and len(name) >= 3 and (g == name or (n > 1 and SequenceMatcher(None, g, name).ratio() >= 0.86)):
                    score = 3
                elif n == 1 and any(g == tk or (len(tk) >= 5 and SequenceMatcher(None, g, tk).ratio() >= 0.85) for tk in tokens):
                    score = 2
                elif n == 1 and any(g in TYPE_WORDS[k] or g.rstrip("s") in TYPE_WORDS[k] for k in kinds if k != "self"):
                    score = 1
                elif n == 2 and "self" in kinds and g in ("this pc", "my pc", "this computer", "this laptop"):
                    score = 3
                if score and score > hits.get(d["mac"], (0,))[0]:
                    hits[d["mac"]] = (score, d, (i, i + n))
    if not hits:
        return [], [], ""
    top = max(h[0] for h in hits.values())
    chosen = [h for h in hits.values() if h[0] == top]
    return [h[1] for h in chosen], [h[2] for h in chosen], {3: "name", 2: "word", 1: "kind"}[top]


# ---------------------------------------------------------------- intent model
def _prep(text: str, spans: list[tuple[int, int]] | None = None) -> str:
    t = _norm(text.replace("what's", "what is").replace("how's", "how is").replace("mb/s", "mbps"))
    words = t.split()
    for s, e in sorted(spans or [], reverse=True):
        words[s:e] = ["devicename"]  # not "device": that word also appears in questions about all devices
    return " ".join(words)


@dataclass
class Intent:
    name: str
    prob: float
    alternatives: list[tuple[str, float]] = field(default_factory=list)
    rule: str = ""


class IntentModel:
    """Learns from intents.TRAIN plus corrections in data/analyst_learned.json; retrains in about a second."""

    def __init__(self, learned_path: Path):
        self.path = learned_path
        self.lock = threading.Lock()
        self.pipe = None
        self.vocab: set[str] = set()

    def learned(self) -> dict[str, str]:
        try:
            return json.loads(self.path.read_text("utf-8"))
        except Exception:
            return {}

    def learn(self, question: str, intent: str) -> None:
        if intent not in TRAIN:
            raise ValueError("unknown topic")
        data = self.learned()
        data[_prep(question)] = intent
        self.path.write_text(json.dumps(data, indent=1, ensure_ascii=False), "utf-8")
        self.fit()

    def fit(self) -> None:
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.linear_model import LogisticRegression
        from sklearn.pipeline import FeatureUnion, Pipeline
        X, y = [], []
        for intent, examples in TRAIN.items():
            for e in examples:
                X.append(_prep(e))
                y.append(intent)
        for q, intent in self.learned().items():  # this household's own phrasing, learned from corrections
            if intent in TRAIN:
                X += [q, q]  # counts double: a correction should win over similar textbook examples
                y += [intent, intent]
        pipe = Pipeline([("f", FeatureUnion([("w", TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True)),
                                             ("c", TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 5), sublinear_tf=True))])),
                         ("lr", LogisticRegression(C=12, max_iter=4000, class_weight="balanced"))])
        pipe.fit(X, y)
        vocab = {w for x, lab in zip(X, y) if lab != "out_of_scope" for w in x.split() if w not in STOP}
        vocab |= {w for ws in TYPE_WORDS.values() for w in ws}
        with self.lock:  # compared by their first 5 letters, so "improvements" counts as "improve"
            self.pipe, self.vocab = pipe, {w[:5] for w in vocab}

    def predict(self, text: str) -> list[tuple[str, float]]:
        if self.pipe is None:
            self.fit()
        with self.lock:
            pipe = self.pipe
        probs = pipe.predict_proba([text])[0]
        return sorted(zip(pipe.classes_, (float(p) for p in probs)), key=lambda x: -x[1])


FOLLOW = re.compile(r"^(and|what about|how about|same for|also|and for|and the|now for|ok and|then)\b")
DEFINE = re.compile(r"^(what( is|'s| are)( an?)?\b|what does\b|what do\b|define\b|explain( the word| the term)?\b|meaning of\b|what do you mean by\b|difference between\b)")
ASKS_MEANING = re.compile(r"\bmean|stand for|definition|define|meaning|difference between")
# words that make a question about the network even when the model isn't sure which topic it is
DOMAIN = re.compile(r"internet|wi-?fi|network|connect|router|modem|\bdata\b|signal|speed|\bping|latency|\blag|device|online|"
                    r"offline|outage|usage|\bplan\b|\b[45]g\b|mobile|\bline\b|\bisp\b|operator|provider|download|upload|stream|"
                    r"gaming|\bcall|zoom|buffer|slow|fast|mbps|\bgb\b|sinr|rsrp|jitter|packet|uptime|forecast|report|"
                    r"\bbusy|busiest|traffic|throughput|\bpeak")
MINE = re.compile(r"\b(my|our|current|now|today|yesterday|tonight|right now|this week|last|is it|was|value)\b")
GREET = re.compile(r"^(hi|hello|hey|thanks|thank you|thx|ok thanks|good (morning|evening|afternoon)|bye|great|cool|nice)\b")
METRIC_INTENT = {"latency": "latency", "loss": "loss_jitter", "jitter": "loss_jitter", "speed": "speed",
                 "traffic": "traffic", "data": "data_used", "signal": "signal"}


def classify(model: IntentModel, text: str, *, devices: list[dict], terms: list[dict], context: dict | None,
             now: datetime | None = None, billing_day: int = 1) -> dict:
    """Everything the analyst needs to answer: intent (with confidence and alternatives) and details."""
    now = now or datetime.now()
    devs, spans, dev_strength = find_devices(text, devices)
    prepped = _prep(text, spans if dev_strength in ("name", "word") else None)  # kinds ("the tv") stay as words
    ranked = model.predict(prepped)
    intent, prob = ranked[0]
    times = parse_times(text, now, billing_day)
    det = details(text)
    term = find_term(text, terms)
    low = text.lower().strip()
    rule = ""
    words = [w for w in prepped.split() if w not in STOP]
    dm = DEFINE.match(low)
    # "what is SINR?" asks what the word means; "what is the SINR?" / "what is my SINR?" ask for the reading
    asks_word = bool(term and dm and (ASKS_MEANING.search(low) or (term.get("auto") is not False
                     and not MINE.search(low) and not re.match(r"\s*(the|my|our|your)\b", low[dm.end():]))))
    # follow-ups ("and yesterday?", "what about the TV?", "and the jitter?") are checked first: on their own they'd
    # look off-topic, but with the previous question they're clear
    follow = bool(context and context.get("intent") and context["intent"] not in ("out_of_scope", "greeting", "define")
                  and not GREET.match(low) and not asks_word
                  and (FOLLOW.match(low) or (len(low.split()) <= 5 and prob < 0.55 and (times or devs or det["metrics"]))))
    if follow:
        new = METRIC_INTENT.get(det["metrics"][0]) if det["metrics"] and not (times or devs) else None
        intent = new or ("device" if devs and dev_strength in ("name", "word") else context["intent"])
        prob, rule = max(prob, 0.7), "follow-up"
        if not times and context.get("window"):
            times = [Window.from_dict(context["window"])]
        if not devs and context.get("devices") and intent == "device":
            devs = [d for d in devices if d["mac"] in context["devices"]]
    elif GREET.match(low) and len(low.split()) <= 4:
        intent, prob, rule = "greeting", 1.0, "greeting"
    elif asks_word:
        intent, prob, rule = "define", 1.0, "glossary question"
    elif devs and dev_strength in ("name", "word") and intent in ("data_used", "top_devices", "status", "devices_online", "unusual", "traffic", "speed"):
        intent, rule = "device", "names a device"
    elif devs and dev_strength == "kind" and intent in ("data_used", "status", "devices_online") and len(devs) <= 3:
        intent, rule = "device", "names a kind of device"
    elif words and not any(w[:5] in model.vocab for w in words) and not devs and not term:
        intent, prob, rule = "out_of_scope", max(prob, 0.9), "no NetCheck words"
    elif prob < 0.30 and not DOMAIN.search(low) and not devs and not term:
        intent, prob, rule = "out_of_scope", 0.9, "unsure, and nothing about the network"
    elif intent == "define" and not term:  # asks what a word means, but not one of NetCheck's words
        intent, prob, rule = "out_of_scope", 0.9, "not a NetCheck word"
    elif intent == "define":  # names a NetCheck word but asks for its reading ("what is the RSRP?"): next best topic
        intent, prob = next(((i, p) for i, p in ranked if i not in ("define", "out_of_scope")), (intent, prob))
        rule = "asks for a reading, not a definition"
    return {"intent": intent, "prob": prob, "rule": rule, "alternatives": [(i, p) for i, p in ranked if i != intent][:3],
            "times": times, "details": det, "devices": devs, "device_match": dev_strength, "term": term,
            "topic": TOPICS.get(intent, (intent,))[0]}
