"""Conversation layer for the chart Interpreter.

Theta reads every selected reading, grades it, flags what stands out and
plans the points an answer has to make. Qwen helps in two narrow places: it
classifies loosely worded questions that the patterns below miss, and it turns
the code-written points into conversational sentences. Anything Qwen writes is
checked against those points; when the check fails the points are shown as
written, so an answer never depends on the model.
"""
import json
import re
import time
import zlib
from dataclasses import dataclass, field
from datetime import datetime

from . import chart_assessment, claims as cl, uptime_chat, voice
from .claims import Claim
from . import investigation_state as inv
from .llm import CHAT, MODEL, WAIT_FOR_MODEL_S, _BAD_MARKUP, _DIRECTION, _UNSAFE, _number_errors


INTENTS = ("status", "overview", "problems", "use", "why", "when", "compare", "advice",
           "simplify", "more", "other", "smalltalk", "unknown")
TOPICS = ("ping", "router", "loss", "jitter", "download", "upload", "traffic", "uptime", "incidents",
          "signal", "router_health", "speed", "forecast")
USES = ("gaming", "calls", "streaming", "work")

_TOPIC_WORDS = {
    "ping": r"ping|latency|lag\w*|delays?|response times?|round.?trip",
    "router": r"router|wi-?fi|wireless|wlan|home network|local (?:network|link)|gateway",
    "loss": r"(?:packet )?loss|lost packets?|unanswered|drops?|dropping|dropped",
    "jitter": r"jitter|stutter\w*|choppy|unstable|stability|wobbl\w*",
    "download": r"download\w*",
    "upload": r"upload\w*",
    "traffic": r"traffic|usage|bandwidth|throughput|data use",
    "uptime": r"up\s*time|outages?|offline|down\s*time|disconnect\w*|availability|went down|cut(?:s|ting)? out|drops?|dropped",
    "incidents": r"incidents?",
    "signal": r"signal|reception|[45]g|lte|sinr|mobile|tower",
    "router_health": r"router health|memory|ram|cpu|router load",
    "speed": r"speed ?tests?|speeds?|mbps|mb/s",
    "forecast": r"forecasts?|predict\w*",
}
_TOPIC_RE = {k: re.compile(rf"\b(?:{v})\b", re.I) for k, v in _TOPIC_WORDS.items()}
_NAMES = {"ping": "ping", "router": "router ping", "loss": "packet loss", "jitter": "jitter",
          "download": "download", "upload": "upload", "traffic": "traffic", "uptime": "uptime",
          "incidents": "incident", "signal": "signal", "router_health": "router health",
          "speed": "speed test", "forecast": "forecast"}

_USE_WORDS = {
    "gaming": r"gam(?:e|es|ing|er|ers)|play(?:ing)?|fps|fortnite|valorant|call of duty|league of legends|"
              r"steam|xbox|playstation|ps5|esports?|multiplayer",
    "calls": r"(?:video |voice )?calls?|calling|zoom|teams|skype|facetime|meetings?|whatsapp|discord|voip",
    "streaming": r"stream\w*|netflix|youtube|twitch|disney|prime video|4k|hd video|watch(?:ing)?|buffer\w*",
    "work": r"work(?:ing)? from home|wfh|remote work|vpn",
}
_USE_RE = {k: re.compile(rf"\b(?:{v})\b", re.I) for k, v in _USE_WORDS.items()}
_USE_LABEL = {"gaming": "gaming", "calls": "video calls", "streaming": "streaming", "work": "working from home"}

_SMALL_WORDS = set("thanks thank you u thx ty cheers ok okay k cool great nice awesome perfect got it i see alright "
                   "hi hello hey yo good morning evening afternoon so much a lot yes no yeah yep nope hmm wow lol "
                   "understood makes sense bye goodbye cya later ya see night goodnight".split())
_BYE = re.compile(r"\b(?:bye|goodbye|cya|see ya|see you|good ?night)\b", re.I)
_THANKS = re.compile(r"\b(?:thanks?|thx|ty|cheers|appreciate)\b", re.I)
# Questions about the Interpreter itself, asked on their own.
_META = re.compile(r"^\W*(?:who are you|what are you|what can you do|what do you do|can you help(?: me)?|help(?: me)?|"
                   r"how do(?:es)? (?:this|you|it) work)\W*$", re.I)
# "Did my fix help?": the picked charts can't answer it; Optimize's "Did it help?" can.
_FIX = re.compile(r"\b(?:fix(?:es)?|optimi[sz]\w*|tweaks?|changes?|settings?)\b.*\b(?:help\w*|work\w*|improv\w*|better|"
                  r"worse|differen\w*|do anything)\b", re.I)
_HELLO = re.compile(r"^\W*(?:hi|hello|hey|yo|good (?:morning|evening|afternoon))\b", re.I)
_SIMPLIFY = re.compile(r"\b(?:eli5|like i'?m (?:5|five|a kid|a child|new)|simpl\w*|plain (?:english|words|terms)|"
                       r"layman|dumb (?:it )?down|non.?technical|i don'?t (?:get|understand)|confus\w*|in english)\b", re.I)
_MORE = re.compile(r"\b(?:tell me more|more (?:detail|info)\w*|elaborate|go on|anything else|what else|keep going|"
                   r"expand on|say more|dig deeper)\b", re.I)
_OTHER = re.compile(r"\b(?:the )?other (?:one|reading|chart|line|number)s?\b|\bthe rest\b|\bthe second one\b", re.I)
_PROBLEM = re.compile(r"\b(?:weird|wrong|off|odd|strange|unusual|abnormal|problems?|issues?|dragging|holding (?:it|me|things) back|"
                      r"spikes?|spiked|spiking|hiccups?|glitch\w*|broken|slow\w*|stands? out|red flags?|anomal\w*|"
                      r"drops?|dropping|what happened)\b", re.I)
_WORRY = re.compile(r"\b(?:worr\w*|concern\w*|bad|alarm\w*|panic|freak\w*)\b", re.I)
_SPIKE = re.compile(r"\b(?:spikes?|spiked|spiking|jump\w*|surge\w*|that peak)\b", re.I)
_OVERVIEW = re.compile(r"\b(?:overall|overview|summar\w*|sum (?:it )?up|tl;?dr|big picture|status|health check|"
                       r"how am i doing|everything|things)\b", re.I)
_PLACE = re.compile(r"\b(?:connection|internet|network|line|setup|it all|all of it)\b", re.I)
_JUDGE = re.compile(r"\b(?:ok|okay|fine|good|alright|all right|healthy|doing|looking|lookin|look|going|working|"
                    r"decent|solid|normal|stable|reliable|status|how)\b", re.I)
_ADVICE = re.compile(r"\b(?:what (?:should|can|do) i do|should i (?:do|check)|recommend\w*|suggest\w*|fix|improve|tips?|"
                     r"advice|next steps?|how (?:can|do) i (?:fix|improve|make|get|speed))\b", re.I)
_WHY = re.compile(r"\b(?:why|how come|caus\w*|reason|what made)\b", re.I)
_WHEN = re.compile(r"\b(?:when|what time|which (?:hour|day))\b", re.I)
_COMPARE = re.compile(r"\b(?:compare|versus|vs|related|correlat\w*|difference|which (?:one|is) (?:better|worse|more|bigger))\b", re.I)
# "No, I meant upload" / "not that one": the same kind of question again, about another reading.
_CORRECT = re.compile(r"^\W*(?:no|nope|nah|wrong|actually|sorry)\b|\bi (?:meant|mean)\b|\bnot (?:that|this) one\b", re.I)
_NOT_THAT = re.compile(r"\bnot (?:that|this) one\b|\bthe other\b", re.I)
_REDO = {"status", "why", "when", "compare", "problems"}
# Words that say which ping is meant; without one, "ping" fits the internet and the router equally.
_PING_QUALIFIER = re.compile(r"\b(?:internet|isp|wan|external|outside|router|gateway|modem|wi-?fi|wireless|local|lan)\b", re.I)
_REFER = re.compile(r"\b(?:this|that|it|those|them|these)\b", re.I)
_RANK = re.compile(r"\b(?:which|what) (?:one |of them |of these )?(?:matters?|is) (?:more|most|worse|the biggest)\b|"
                   r"\bmatters? (?:more|most)\b|\bmore important\b|\bbiggest (?:problem|issue|factor)\b", re.I)


@dataclass
class Ask:
    intent: str
    topics: set = field(default_factory=set)
    use: str = ""
    spike: bool = False
    by_model: bool = False
    worry: bool = False


@dataclass
class Item:
    index: int
    topic: str | None
    subject: str
    grade: str = ""
    rating: str = ""
    basis: str = ""
    flag: str = ""
    severity: int = 0
    check: str = ""
    meaning: str = ""
    value: float | None = None
    median: float | None = None
    usage: bool = False
    spike: bool = False
    # What the rating sentence and the flag sentence claim, kept apart so a planner can use either.
    claims: dict = field(default_factory=lambda: {"rating": [], "flag": []})


@dataclass
class Plan:
    intent: str
    points: list
    sources: list
    compose: bool = True
    missing: bool = False
    # The claims the points make (reading, role, value, time, rating, polarity). Qwen's wording is checked against these.
    claims: list = field(default_factory=list)
    # A clarifying question's answers: [{"label", "question"}]. The page shows them as buttons.
    options: list = field(default_factory=list)
    # A period question the charts really cover (a reading from that time, or an uptime row for exactly that period).
    covers: bool = False
    optional: list = field(default_factory=list)  # supporting sentences, never essential readings


def _shown(value):
    """A number as the sentences print it, so a claim holds exactly what the reader will see."""
    return float(f"{value:,.2f}".replace(",", ""))


def _known(pool):
    """Sentences the planners print as they are, with the claims each makes."""
    known = {}
    for it in pool:
        for key, text in (("rating", it.rating), ("flag", it.flag)):
            if text and it.claims[key]:
                known[text] = it.claims[key]
    return known


def gather(lines, known=None):
    """The claims a list of planned sentences makes: the planner's own where it has them, else read from the text."""
    found = []
    for line in lines:
        typed = (known or {}).get(line)
        found += (list(typed) + list(cl.effects(line))) if typed else cl.read(line)
    return found


def _role_of(text):
    return next((name for name, pattern in cl._ROLES if re.search(pattern, text or "", re.I) and name != "peak"), None)


def topics_in(text):
    return {k for k, pattern in _TOPIC_RE.items() if pattern.search(text or "")}


# ---------------------------------------------------------------- typos

# Words the Interpreter acts on. A misspelt one ("pign", "uptim", "packt") is corrected before anything reads the
# question, so a typo doesn't end in "Outside this snapshot". Matching forms (plurals, "lagging") are left alone.
_VOCAB = ("ping", "latency", "delay", "router", "wifi", "wireless", "gateway", "packet", "loss", "jitter", "stutter",
          "choppy", "unstable", "download", "upload", "traffic", "usage", "uptime", "downtime", "outage", "offline",
          "signal", "speed", "forecast", "connection", "internet", "network", "gaming", "streaming", "netflix",
          "zoom", "calls", "bandwidth", "health")
# Ordinary words one letter away from a word above; never "corrected".
_REAL_WORDS = {"ring", "king", "wing", "sing", "bing", "pint", "pine", "pink", "less", "lose", "boss", "toss", "spend",
               "unload", "room", "boom", "doom", "loom", "outer", "speak", "spell", "steed", "relay", "decay", "wealth",
               "signs", "single", "lost", "list", "last"}


def _distance(a, b, limit):
    """Edit distance with swapped neighbours counting once ("pign" -> "ping" is 1), or limit + 1 past the limit."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    prev2, prev = None, list(range(len(b) + 1))
    for i in range(1, len(a) + 1):
        row = [i] + [0] * len(b)
        for j in range(1, len(b) + 1):
            row[j] = min(prev[j] + 1, row[j - 1] + 1, prev[j - 1] + (a[i - 1] != b[j - 1]))
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                row[j] = min(row[j], prev2[j - 2] + 1)
        prev2, prev = prev, row
    return prev[-1]


def correct(question):
    """The question with misspelt network words fixed; everything else is left exactly as typed."""
    def fix(match):
        word = match.group(0)
        low = word.lower()
        if len(low) < 4 or low in _REAL_WORDS or any(low.startswith(v) for v in _VOCAB):
            return word  # too short to judge, a real word, or a form of a known word ("downloads", "lagging")
        if any(v.startswith(low) and len(v) - len(low) > 1 for v in _VOCAB):
            return word  # a shorter word in its own right: "down", "inter"
        limit = 2 if len(low) >= 7 else 1
        best = min(_VOCAB, key=lambda v: _distance(low, v, limit))
        return best if _distance(low, best, limit) <= limit else word
    return re.sub(r"[A-Za-z]+", fix, question or "")


# ---------------------------------------------------------------- other time periods

_AT = re.compile(r"\bat (\d{1,2}) (Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) (\d{1,2}):(\d{2})\b")
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_UPTIME_S = {"24h": 86400, "7d": 7 * 86400, "30d": 30 * 86400}
# Calendar periods (the analyst's window keys) and the uptime reading nearest to each.
_NEAR_PERIOD = {"lastweek": "7d", "thisweek": "7d", "lastmonth": "30d", "thismonth": "30d"}
# "that spike last night": the question is about a reading already shown; its answer gives the real time.
_POINTED = re.compile(r"\b(?:that|this|the) (?:spike|peak|jump|drop|dip|reading|outage)\b", re.I)
_AGO = re.compile(r"\b(\d+|a|one|two|three|four|five|six|seven|ten) (days?|weeks?) ago\b", re.I)
_AGO_N = {"a": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "ten": 10}
_ASK_ANALYST = "The Analyst can answer that from your full history."


def _reading_time(fact, now):
    """When a reading's peak happened ("... at 14 Dec 21:40 ..."), or None when the fact gives no time."""
    m = _AT.search(fact)
    if not m:
        return None
    try:
        when = datetime(now.year, _MONTHS.index(m[2]) + 1, int(m[1]), int(m[3]), int(m[4]))
    except ValueError:
        return None
    if when.timestamp() > now.timestamp() + 86400:  # December's peak read in January
        when = when.replace(year=now.year - 1)
    return when.timestamp()


def period_plan(req, now=None):
    """Questions about another period ("yesterday evening", "last week", "on Monday").

    The picked charts show recent readings. Answering "how was last week?" from them would describe the wrong time,
    so only readings timed inside that period, or an uptime reading for that exact period, may answer it. Otherwise
    the reply says the charts don't show it. Recent periods (today, the last hours) go the usual way."""
    from ..analyst.nlu import parse_times
    if _POINTED.search(req.question):
        return None
    now_dt = datetime.fromtimestamp(now) if now else datetime.now()
    now_ts = now_dt.timestamp()
    windows = [w for w in parse_times(req.question, now_dt) if not w.future]
    ago = _AGO.search(req.question)
    if not windows and ago:  # "5 days ago" is a whole day; "2 weeks ago" a whole week
        from datetime import timedelta
        from ..analyst.nlu import Window
        n = int(ago[1]) if ago[1].isdigit() else _AGO_N[ago[1].lower()]
        days = n * (7 if ago[2].lower().startswith("week") else 1)
        start = (now_dt - timedelta(days=days)).replace(hour=0, minute=0, second=0, microsecond=0)
        span = timedelta(days=7 if ago[2].lower().startswith("week") else 1)
        windows = [Window(start.timestamp(), (start + span).timestamp(), ago[0].lower(), "ago")]
    if not windows:
        return None
    w = windows[0]
    if w.end >= now_ts - 1800 and w.start >= now_ts - 86400:
        return None
    pool = items(req)
    topics = topics_in(req.question)
    rows = {}
    for it in pool:
        row = uptime_chat.reading(req.facts[it.index], req.notes[it.index])
        if row:
            rows[row.period] = it
    # An uptime reading covers exactly this window when both end now and last as long ("the past 7 days").
    exact = next((k for k, length in _UPTIME_S.items()
                  if w.end >= now_ts - 1800 and abs((w.end - w.start) - length) <= 3600), None)
    if exact in rows and (not topics or topics & {"uptime", "incidents"}):
        it = rows[exact]
        lines = [it.rating] + ([it.flag] if it.flag else [])
        return Plan("period", lines, [it.index], claims=gather(lines, _known([it])), covers=True)
    timed = [it for it in pool if (t := _reading_time(req.facts[it.index], now_dt)) is not None and w.start <= t < w.end]
    # The charts speak for a period only when it is today (their readings are the last day's peaks and medians, so
    # "yesterday" or "this week" is a different span than the one they were taken over).
    today0 = now_dt.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    if topics:  # "uptime last month" is not answered by a ping peak from that time
        timed = [it for it in timed if it.topic in topics]
    if timed:
        lines = [f"From {w.label}, the charts you picked show this."]
        lines += [it.flag if it.flag and _AT.search(it.flag) else req.facts[it.index] for it in timed[:3]]
        lines.append(f"They can't tell you about the rest of {w.label}. {_ASK_ANALYST}")
        return Plan("period", lines, [it.index for it in timed[:3]], claims=gather(lines, _known(timed[:3])), covers=w.start >= today0)
    near = _NEAR_PERIOD.get(w.key) or exact
    if near in rows:
        it = rows[near]
        closest = it.rating[0].lower() + it.rating[1:]
        lines = [f"The charts you picked don't show {w.label} on its own. The closest reading: {closest}"]
        return Plan("period", lines + ([it.flag] if it.flag else []), [it.index], compose=False)
    if w.end >= now_ts - 1800:  # a long window up to now: the readings are in it, but don't cover it all
        text = f"The charts you picked don't cover the whole of {w.label}, so they can't tell you how it went."
    else:
        text = f"None of the readings in the charts you picked are from {w.label}, so they can't tell you how it went."
    return Plan("period", [f"{text} {_ASK_ANALYST}"], [], compose=False, missing=True)


# ---------------------------------------------------------------- snapshot

_PEAK = re.compile(r"(?:peaked at|reached a low of) (?P<peak>.+?) at (?P<when>.+?), compared with a median of (?P<median>.+?)\.$")
_LATENCY = {"lmLat", "latChart", "cnChart"}
_USAGE = {"lmTput", "tpChart", "rlLive", "trLive", "devChart", "fcChart", "heatmap", "tfDaily"}


def _num(value):
    return f"{value:,.2f}".rstrip("0").rstrip(".")


def _topic(fact, note, row):
    m = note.metric
    if row:
        return "uptime"
    if not m:
        found = [k for k in TOPICS if _TOPIC_RE[k].search(fact + " " + note.chart)]
        return found[0] if found else None
    if m.paired:
        return None
    name, chart = m.name.lower(), m.id
    if chart in _LATENCY or chart in {"hmHero", "hourChart"}:
        if "loss" in name:
            return "loss"
        if "router" in name:
            return "router"
        if "jitter" in name:
            return "jitter"
        return "ping"
    if chart in {"stHero", "stChart"}:
        return name if name in ("ping", "jitter") else "speed"
    if chart in {"mobNow", "mobChart", "mobCompare"}:
        return "signal"
    if chart in {"rhChart", "rtMs", "rtLoad", "rtMem", "rtHealth"}:
        return "router_health"
    if chart == "relDays":
        return "incidents"
    if chart == "fcChart":
        return "forecast"
    if chart == "pingTbl":
        return "loss"
    if "upload" in name:
        return "upload"
    if "download" in name or name == "data down":
        return "download"
    return "traffic"


def _subject(note, topic, row):
    m = note.metric
    if row:
        return "internet uptime over the last " + uptime_chat._LABELS[row.period]
    if not m:
        return note.chart.split("·")[0].strip()
    if m.id in _LATENCY:
        if "loss" in m.name.lower():
            return "packet loss"
        return {"Internet": "internet ping", "Router": "router ping"}.get(m.name, m.name.lower())
    if m.id == "hmHero":
        return {"Ping": "current ping", "Jitter": "current jitter", "Packet loss": "current packet loss",
                "Wi-Fi to router": "Wi-Fi ping to the router"}.get(m.name, m.name.lower())
    if m.id == "stHero":
        return "latest speed test " + m.name.lower()
    return m.name


def items(req):
    """Grade every reading and flag what stands out. All sentences are code-written."""
    result = []
    for i, (fact, note) in enumerate(zip(req.facts, req.notes)):
        row = uptime_chat.reading(fact, note)
        m = note.metric
        topic = _topic(fact, note, row)
        it = Item(i, topic, _subject(note, topic, row), check=note.check, meaning=note.meaning)
        if row:
            label = uptime_chat._LABELS[row.period]
            it.grade, it.value = row.grade, row.pct
            it.rating = f"Your internet uptime over the last {label} was {row.grade}."
            span = Claim(None, "period", float(label.split()[0]), label.split()[1])
            it.claims["rating"] = [span, Claim("uptime", None, rating=row.grade)]
            if row.outages:
                noun = "outage" if row.outages == 1 else "outages"
                total = ""
                if row.down_s:
                    minutes, seconds = divmod(row.down_s, 60)
                    total = ", " + (f"{minutes}m " if minutes else "") + f"{seconds}s in total"
                it.flag = f"Theta recorded {row.outages} internet {noun} in the last {label}{total}."
                it.claims["flag"] = [Claim("uptime", "count", float(row.outages), "outages"), span]
                if row.down_s:
                    it.claims["flag"].append(Claim("uptime", "total", float(row.down_s), "s"))
                it.severity = 3 if row.grade == "poor" else 2 if row.grade == "fair" else 1
            result.append(it)
            continue
        if not m or m.paired:
            result.append(it)
            continue
        it.value, it.median = m.value, m.median
        it.usage = m.id in _USAGE or topic in ("download", "upload", "traffic")
        assessed = chart_assessment.evaluate(m)
        if assessed is not None:
            it.grade = assessed.grade if assessed.grade in ("good", "fair", "poor", "excellent") else ""
            it.rating, it.basis = assessed.text, assessed.basis
            if it.grade and topic:
                it.claims["rating"] = [Claim(topic, _role_of(assessed.text), rating=it.grade)]
        if it.grade in ("fair", "poor"):
            it.flag = assessed.text
            it.claims["flag"] = list(it.claims["rating"])
            it.severity = 3 if it.grade == "poor" else 2
        peak = _PEAK.search(fact)
        latency = m.id in _LATENCY | {"rhChart", "rtMs"} and topic in ("ping", "router", "router_health")
        if (latency and peak and not m.flat and (m.count or 0) > 1 and m.median and m.value is not None
                and m.value >= 3 * m.median and m.value - m.median >= (50 if topic == "ping" else 20)):
            subject = it.subject.replace("median ", "")
            spike = f"Your {subject} spiked to {peak['peak']} at {peak['when']}, against a typical {peak['median']}."
            it.flag = (it.flag + " " + spike).strip()
            high, typical = cl.amount(peak["peak"]), cl.amount(peak["median"])
            it.claims["flag"] += [Claim(topic, "peak", high[0], high[1], peak["when"]), Claim(topic, "median", typical[0], typical[1])]
            it.spike = True
            it.severity = max(it.severity, 2 if m.value >= (150 if topic == "ping" else 50) else 1)
        if topic == "loss" and m.id in _LATENCY and m.value:
            it.flag = f"Some pings went unanswered: packet loss reached {_num(m.value)}% at its worst."
            it.claims["flag"] = [Claim("loss", "peak", _shown(m.value), "%")]
            it.severity = 1 if m.value < 2 else 2 if m.value < 10 else 3
        if topic == "loss" and m.id in _LATENCY and m.value == 0:
            it.rating = "No packet loss was recorded in these readings."
            it.claims["rating"] = [Claim("loss", "peak", 0.0, "%")]
            it.grade = "good"
        if m.id == "stHero" and topic == "speed" and m.value is not None and m.reference and m.value < .7 * m.reference:
            it.flag = f"Your latest {m.name.lower()} speed test came in well below your usual result."
            it.severity = 1
        result.append(it)
    return result


# ---------------------------------------------------------------- understanding

def _words(text):
    return re.findall(r"[a-z0-9']+", text.lower())


def understand(req, classify=None):
    """Read the question with patterns first; ask Qwen only when they find nothing."""
    q = req.question.strip()
    history = req.history
    topics = topics_in(q)
    if "router_health" in topics:
        topics.discard("router")
    if {"ping", "router"} <= topics and re.search(r"\b(?:router|gateway|wi-?fi|wireless)\b", q, re.I) \
            and not re.search(r"\b(?:internet|isp|compare|vs|versus|and)\b", q, re.I):
        topics.discard("ping")   # "router ping" is one reading: the router qualifies the ping
    use = next((k for k, pattern in _USE_RE.items() if pattern.search(q)), "")
    words = _words(q)
    if not q:
        return Ask("status")
    if words and all(w in _SMALL_WORDS for w in words):
        return Ask("smalltalk")
    if _CORRECT.search(q) and not _META.search(q):
        last = history[-1].intent if history else ""
        if topics:
            return Ask(last if last in _REDO else "status", topics)
        if _NOT_THAT.search(q):
            return Ask("other")
    if _META.search(q):
        return Ask("help")
    if _FIX.search(q):
        return Ask("fixcheck")
    if _SIMPLIFY.search(q):
        return Ask("simplify", topics)
    if _MORE.search(q) and not topics:
        return Ask("more")
    if _OTHER.search(q) and not topics:
        return Ask("other")
    if use:
        return Ask("use", topics, use)
    # "Is this bad?" points at the selected reading, even on the first question.
    refers = bool(_REFER.search(q)) and not topics
    together = _COMPARE.search(q) or re.search(r"\b(?:same time|at once|together|while|during)\b", q, re.I)
    if _PROBLEM.search(q) and not (_WHEN.search(q) and topics) and not (together and topics):
        if re.search(r"\bdrops?\b|\bdropping\b", q, re.I) and not topics - {"loss", "uptime"}:
            topics |= {"loss", "uptime"}
        return Ask("problems", topics, spike=bool(_SPIKE.search(q)))
    if _WORRY.search(q) and not refers and not topics:
        return Ask("problems", worry=True)
    if not topics and _JUDGE.search(q) and (_PLACE.search(q) or _OVERVIEW.search(q)) and not refers:
        return Ask("overview")
    if _OVERVIEW.search(q) and not topics and not refers:
        return Ask("overview")
    if _ADVICE.search(q):
        return Ask("advice", topics)
    for intent, pattern in (("why", _WHY), ("when", _WHEN), ("compare", _COMPARE)):
        if pattern.search(q):
            return Ask(intent, topics)
    pointing = refers and (len(words) <= 6 or _JUDGE.search(q) or _WORRY.search(q))
    if topics or pointing or (history and len(words) <= 4):
        return Ask("status", topics)
    if classify:
        guess = classify(q, history[-1].question if history else "")
        if guess:
            return guess
    return Ask("unknown", topics)


_CLASSIFY = """Classify a question someone asked about their home internet dashboard. Reply with JSON.
intent: status (how one reading looks), overview (is everything ok), problems (what is wrong or unusual),
use (is it good for an activity), why, when, compare, advice (what to do), simplify (explain simply),
more (more detail), smalltalk (thanks, greetings), unknown (not about the network).
topics: readings the question names. use: the activity, or none."""


def classifier(narrator, slot):
    """Return a classify function that uses Qwen only when it is ready and free."""
    def classify(question, previous):
        state = narrator.status()
        if state.get("state") != "ready" or not slot.acquire(timeout=WAIT_FOR_MODEL_S):
            return None
        classify.spent = True    # this turn has used its one model call; the caller words nothing more with Qwen
        try:
            schema = {"type": "object", "additionalProperties": False, "required": ["intent", "topics", "use"],
                      "properties": {"intent": {"enum": list(INTENTS)},
                                     "topics": {"type": "array", "maxItems": 3, "items": {"enum": list(TOPICS)}},
                                     "use": {"enum": ["none", *USES]}}}
            data = {"question": question}
            if previous:
                data["investigation_state"] = {"topic": inv.topics(previous)}
            source = json.dumps(data, ensure_ascii=False).replace("<", " ").replace(">", " ")
            raw = json.loads(narrator._chat(source, model=MODEL, system=_CLASSIFY, schema=schema, predict=60, **CHAT))
            intent = raw.get("intent")
            if intent not in INTENTS or intent in ("unknown", "other", "more"):
                return None
            topics = {t for t in raw.get("topics", []) if t in TOPICS}
            use = raw.get("use") if raw.get("use") in USES else ""
            if intent == "use" and not use:
                return None
            return Ask(intent, topics, use, by_model=True)
        except (ValueError, TypeError, KeyError, AttributeError, OSError, TimeoutError):
            return None
        finally:
            slot.release()
    classify.spent = False
    return classify


# ---------------------------------------------------------------- planning

_DIALOG = {"smalltalk", "overview", "problems", "use", "simplify", "more", "other"}


def help_plan():
    return Plan("help", ["I'm Theta's Assistant. I explain the charts you pick in plain words, and I look through your full "
                         "history and your devices: ask whether your connection looks OK, whether it's good enough for gaming or "
                         "video calls, what a spike means, or who used the most data yesterday."], [], compose=False)


def plan(req, ask, indexes):
    """Return a code-written plan for conversational questions, or None for the per-chart route."""
    pool = items(req)
    previous = req.history[-1] if req.history else None
    prior = [pool[i] for i in (previous.sources if previous else []) if i < len(pool)]
    present = {it.topic for it in pool if it.topic}
    intent = ask.intent
    if ask.by_model:
        # A small model can attach a reading to an unrelated question. Keep only readings that exist.
        ask.topics &= present
        if intent in ("status", "why", "when", "compare") and not ask.topics:
            return None
    if intent in ("more", "other", "simplify") and not prior and not ask.topics:
        intent = "overview"
    if intent == "smalltalk":
        return _smalltalk(req.question, req.history[-1].answer if req.history else "")
    if intent == "help":
        return help_plan()
    if intent == "fixcheck":
        return Plan("fixcheck", ["The charts you picked can't show whether a change helped. Open Internet, then "
                                 "Optimize: each fix you applied there has a \u201cDid it help?\u201d note comparing three "
                                 "days before and after."], [], compose=False)
    if intent in ("overview", "problems"):
        return _overview(pool, ask, intent)
    if intent == "use":
        ranking = bool(_RANK.search(req.question))
        recent = {pool[i].topic for t in req.history[-2:] for i in t.sources if i < len(pool) and pool[i].topic}
        return _use(pool, ask.use, ask.topics or (recent if ranking else set()), ranking)
    if intent == "simplify":
        chosen = [p for p in pool if p.topic in ask.topics] or prior
        return _simplify(chosen[:2])
    if intent == "more":
        return _more(req, pool, prior)
    missing = ask.topics - present - {"traffic", "speed"}
    if missing and intent in ("status", "unknown") and ask.topics - missing:
        # "What's my Wi-Fi signal?" Say what is absent, then answer with what is there.
        names = _and(_NAMES[t] for t in sorted(missing))
        found = [it for it in pool if it.topic in ask.topics - missing][:2]
        lines = [f"This snapshot doesn't include any {names} readings."]
        lines += [it.rating or req.facts[it.index] for it in found]
        return Plan("status", lines, [it.index for it in found], claims=gather(lines, _known(found)))
    if intent == "other":
        return _other(pool, prior, req)
    if intent == "compare":
        if {"ping", "router"} <= ask.topics and {"ping", "router"} <= present:
            pair = [next(it for it in pool if it.topic == key) for key in ("ping", "router")]
            if all(it.median is not None for it in pair):
                rows = [f"Your median {label} ping was {_num(it.median)} ms."
                        for label, it in zip(("internet", "router"), pair)]
                return Plan("compare_ping", rows, [it.index for it in pair], claims=gather(rows))
        # "Which is bigger?" about the last two readings. Named readings and uptime periods have their own route.
        chosen = [] if ask.topics else _recent(pool, req)
        if len(chosen) >= 2 and "uptime" not in {p.topic for p in chosen[:2]}:
            return _compare(chosen[:2], req)
    if intent in ("status", "why", "when") and ask.topics == {"ping"} and not _PING_QUALIFIER.search(req.question):
        both = [it for it in pool if it.topic == "ping"][:1], [it for it in pool if it.topic == "router"][:1]
        if both[0] and both[1] and not {"ping", "router"} & {p.topic for p in prior}:
            return _which_ping(both[0][0], both[1][0], req)
    if intent == "advice" and not ask.topics and not (previous and previous.sources):
        return _advice(pool)
    if not indexes and ask.topics and intent in ("status", "unknown", "why", "when", "compare") \
            and not any(it.topic in ask.topics for it in pool):
        # Say what is missing. When the reading exists, the chart route had its own reason to decline.
        return _overview(pool, Ask("problems", ask.topics), "status")
    return None


def _recent(pool, req):
    """The readings the last two turns were about, most recent first, without repeats."""
    seen, out = set(), []
    for turn in reversed(req.history[-2:]):
        for i in turn.sources:
            if i < len(pool) and i not in seen:
                seen.add(i)
                out.append(pool[i])
    return out


def _compare(chosen, req):
    a, b = chosen
    lines = [req.facts[a.index], req.facts[b.index]]
    if a.value is not None and b.value is not None and a.value != b.value and a.usage == b.usage:
        high, low = (a, b) if a.value > b.value else (b, a)
        lines.append(f"The {high.subject} peaked higher than the {low.subject}.")
    return Plan("compare", lines, [a.index, b.index], claims=gather(lines, _known(chosen)))


def _which_ping(internet, router, req):
    """"Ping" fits the internet and the router equally: ask which, once. The second time, take the likelier and say so."""
    last = req.history[-1].intent if req.history else ""
    if last != "clarify":
        options = [{"label": "Internet ping", "question": "How's my internet ping?"},
                   {"label": "Router ping", "question": "How's my router ping?"}]
        return Plan("clarify", ["Which ping do you mean: your internet ping, or the ping to your router?"], [], compose=False, options=options)
    lines = ["I'll take that as your internet ping.", internet.rating or req.facts[internet.index]]
    if internet.flag and internet.flag != internet.rating:
        lines.append(internet.flag)
    return Plan("status", lines, [internet.index], compose=False, claims=gather(lines, _known([internet])))


def _smalltalk(question, previous=""):
    options = (voice.THANKS if _THANKS.search(question) else voice.BYE if _BYE.search(question)
               else voice.HELLO if _HELLO.search(question) else voice.CHATTER)
    return Plan("smalltalk", [voice.pick(options, previous, "talk", question)], [], compose=False)


def _and(names):
    names = list(dict.fromkeys(names))
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _overview(pool, ask, intent):
    graded = [it for it in pool if it.topic]
    if ask.topics:
        graded = [it for it in graded if it.topic in ask.topics]
        if not graded:
            names = _and(_NAMES[t] for t in sorted(ask.topics))
            return Plan(intent, [f"This snapshot doesn't include any {names} readings. "
                                 "Add that chart to the selection to ask about it."], [], compose=False, missing=True)
    flagged = sorted((it for it in graded if it.flag), key=lambda it: -it.severity)
    if ask.spike:
        flagged = [it for it in flagged if it.spike] or flagged
    goods = [it for it in graded if it.grade in ("good", "excellent") and not it.flag]
    good_line, good_claims = "", []
    rated = [it for it in goods if not (it.topic == "loss" and it.value == 0)]
    if rated:
        names = [it.subject if it.topic in ("uptime",) else _median_name(it) for it in rated[:3]]
        verb = "was" if len(names) == 1 else "were"
        good_line = f"Your {_and(names)} {verb} good."
        for it in rated[:3]:
            good_claims += it.claims["rating"]
    if len(rated) < len(goods):
        good_line = (good_line + " No packet loss was recorded.").strip()
        good_claims.append(Claim("loss", "peak", 0.0, "%"))
    known = _known(pool)
    if good_line:
        known[good_line] = good_claims

    def make(lines, lead=None, cls=None):
        if lead:
            known[lead] = [cl.verdict("overall", cls)]
        return Plan(intent, lines, sources, claims=gather(lines, known))

    sources = []
    if not flagged:
        if ask.topics and not goods:
            # Usage, rankings and other ungraded readings have no problem threshold.
            first = graded[0]
            lines = [first.rating or "These readings show activity, not a problem."]
            if first.usage:
                lines.append(_USAGE_NOTE)
            sources = [it.index for it in graded[:3]]
            return make(lines)
        lead = "Nothing stands out as a problem in these readings." if intent != "overview" or ask.topics \
            else "Everything in this snapshot looks healthy."
        if ask.worry:
            lead = "No, nothing in these readings looks worrying."
        sources = [it.index for it in goods[:3]]
        return make([lead] + ([good_line] if good_line else []), lead, "ok")
    if ask.spike:
        top = flagged[0]
        lines = [top.flag, "The chart shows when it happened, not why."]
        if top.check:
            lines.append(top.check)
        sources = [top.index]
        return make(lines)
    worst = flagged[0].severity
    lead, cls = None, None
    if intent == "overview" or ask.worry:
        lead, cls = ("There are some real problems in this snapshot.", "bad") if worst >= 3 else \
            ("Your connection looks mostly fine, but a few things stand out.", "mostly") if len(flagged) > 1 else \
            ("Your connection looks mostly fine, but one thing stands out.", "mostly")
        if ask.worry:
            lead, cls = ("Yes, some of this deserves attention.", "bad") if worst >= 3 else \
                ("Not seriously, but a few things are worth knowing.", "mostly") if len(flagged) > 1 else \
                ("Not seriously, but one thing is worth knowing.", "mostly")
        lines = [lead] + [it.flag for it in flagged[:3]]
        if good_line and len(flagged) < 3:
            lines.insert(1, good_line)
    else:
        lines = [it.flag for it in flagged[:3]]
        if good_line and len(lines) < 3:
            lines.append(good_line)
    sources = [it.index for it in flagged[:3]]
    sources += [it.index for it in goods if it.index not in sources][:3 - len(sources)]
    return make(lines, lead, cls)


def _median_name(it):
    if it.topic in ("ping", "router") and it.median is not None and not it.subject.startswith(("current", "latest")):
        return "median " + it.subject
    return it.subject


_NEEDS = {
    # (comfortable, workable) limits; lower is better.
    "gaming": {"ping": (50, 100), "jitter": (15, 30), "loss": (0.5, 2), "order": ("ping", "jitter", "loss", "uptime")},
    "calls": {"ping": (100, 200), "jitter": (30, 50), "loss": (1, 3), "order": ("loss", "jitter", "ping", "uptime")},
    "work": {"ping": (100, 200), "jitter": (30, 50), "loss": (1, 3), "order": ("loss", "uptime", "jitter", "ping")},
    # Players buffer ahead, so ping and brief loss barely matter for streaming.
    "streaming": {"order": ("speed", "uptime")},
}
_IMPACT = cl.IMPACT


_CLASS = {"ok": "ok", "meh": "mostly", "bad": "bad"}


def _use(pool, use, focus, ranking):
    needs, label = _NEEDS[use], _USE_LABEL[use]
    found = {}
    for it in pool:
        if it.topic in ("ping", "jitter", "loss", "uptime", "speed") and it.topic not in found:
            if it.topic == "speed" and "download" not in it.subject.lower():
                continue
            found[it.topic] = it
    found = {k: v for k, v in found.items() if k in needs["order"]}
    if focus:
        found = {k: v for k, v in found.items() if k in focus} or found
    if use == "streaming" and "speed" not in found:
        lines = ["These charts can't tell whether streaming will buffer: usage shows what you used, not what your line can carry.",
                 "Run a speed test to check that."]
        known = {}
        if "uptime" in found:
            line, _, made = _requirement(found["uptime"], "uptime", needs, label)
            lines.append(line)
            known[line] = made
        return Plan("use", lines, [found["uptime"].index] if "uptime" in found else [], claims=gather(lines, known))
    if not found:
        return Plan("use", [f"This snapshot has no ping, packet loss or speed readings, so I can't judge {label} from it. "
                            "Add a latency or speed test chart and ask again."], [], compose=False)
    lines, marks, known = [], [], {}
    for topic in needs["order"]:
        it = found.get(topic)
        if not it:
            continue
        line, mark, made = _requirement(it, topic, needs, label)
        if line:
            lines.append(line)
            marks.append(mark)
            known[line] = made
    lead_class = None
    if ranking and len(found) > 1:
        top = next(t for t in needs["order"] if t in found)
        impact = _IMPACT[top].get(use, _IMPACT[top]["default"])
        lead = f"For {label}, {_NAMES[top]} matters more: {impact}."
    elif "bad" in marks:
        lead, lead_class = f"Probably not great for {label} right now.", "bad"
    elif "meh" in marks:
        lead, lead_class = f"Mostly yes for {label}, with a catch.", "mostly"
    else:
        lead, lead_class = f"Yes, these readings look good for {label}.", "ok"
    if lead_class:
        known[lead] = [cl.verdict(use, lead_class)]
    order = sorted(range(len(lines)), key=lambda k: {"bad": 0, "meh": 1}.get(marks[k], 2))
    body = [lines[k] for k in order][:2]
    sources = [found[t].index for t in needs["order"] if t in found][:3]
    return Plan("use", [lead] + body, sources, claims=gather([lead] + body, known))


def _requirement(it, topic, needs, label):
    """The sentence for one reading's fit to an activity, its mark (ok / meh / bad) and the claims it makes."""
    if topic == "uptime":
        if not it.flag:
            return "No outages were recorded, so you weren't cut off.", "ok", [Claim("uptime", "count", 0.0, "outages")]
        return it.flag + " Each one would have interrupted you.", "meh", it.claims["flag"]
    if topic == "speed":
        if it.value is None:
            return "", "", []
        mbps = it.value
        if mbps >= 25:
            line, mark = f"Your latest download test of {_num(mbps)} Mb/s is enough for 4K video.", "ok"
        elif mbps >= 5:
            line, mark = f"Your latest download test of {_num(mbps)} Mb/s handles HD video but not 4K.", "meh"
        else:
            line, mark = f"Your latest download test of {_num(mbps)} Mb/s is too slow for smooth HD video.", "bad"
        return line, mark, [Claim("download", "latest", _shown(mbps), "mb/s"), cl.verdict("download", _CLASS[mark])]
    if topic == "loss":
        if not it.value:
            return "No packet loss was recorded.", "ok", [Claim("loss", "peak", 0.0, "%")]
        good, fair = needs["loss"]
        current = "current" in it.subject
        line = f"Packet loss reached {_num(it.value)}% " + ("right now" if current else "at its worst")
        made = [Claim("loss", "peak", _shown(it.value), "%")]
        if it.value <= good:
            return line + ", which is minor.", "ok", made
        # The worst interval is not the overall rate, so only heavy peak loss counts as a clear "no".
        bad = it.value > fair if current else it.value >= 10
        return line + f", which can cause stutters during {label}.", "bad" if bad else "meh", made
    value = it.median if it.median is not None else it.value
    if value is None:
        return "", "", []
    good, fair = needs[topic]
    noun = "typical ping" if topic == "ping" else "jitter"
    head = f"Your {noun} of {_num(value)} ms"
    if value <= good:
        line, mark = head + f" is quick enough for {label}.", "ok"
    elif value <= fair:
        line, mark = head + f" is workable for {label} but not ideal.", "meh"
    else:
        line, mark = head + f" is too high for smooth {label}.", "bad"
    made = [Claim(topic, "median" if topic == "ping" else None, _shown(value), "ms"), cl.verdict(topic, _CLASS[mark])]
    if it.spike:
        peak = re.search(r"spiked to (.+?) at (.+?),", it.flag)
        if peak:
            line += f" The spike to {peak[1]} at {peak[2]} would have felt like lag."
            mark = "meh" if mark == "ok" else mark
            high = cl.amount(peak[1])
            made.append(Claim(topic, "peak", high[0], high[1], peak[2]))
    return line, mark, made


_PLAIN = {
    "ping": "Ping is how long your internet takes to answer a message, like the pause before someone replies. Lower is better.",
    "router": "Router ping is just the hop from this PC to your router, the first step of every trip online. Lower is better.",
    "loss": "Packet loss means some messages never got an answer, a bit like words dropping out of a phone call.",
    "jitter": "Jitter is how much the delay wobbles from one message to the next. Steady is better, especially for calls.",
    "uptime": "Uptime is how much of the time your internet was reachable.",
    "download": "Download is data coming in to you, like videos and web pages.",
    "upload": "Upload is data you send out, like your camera's video in a call.",
    "traffic": "This shows how much data moved, not how fast your line can go.",
    "signal": "Signal quality is how clearly your router hears the mobile tower over background noise. Higher is better.",
    "router_health": "Router health shows whether the router itself has enough memory and power to keep up.",
    "speed": "A speed test measures the most your connection could move at that moment.",
    "incidents": "Incidents are moments Theta noticed something going wrong, like an outage or a slow patch.",
    "forecast": "The forecast is Theta's estimate of upcoming usage, based on earlier days.",
}
_PLAIN_GRADE = {"good": "in good shape", "excellent": "in excellent shape", "fair": "okay but not great", "poor": "poor"}


def _simplify(chosen):
    if not chosen:
        return None
    lines, known = [], {}
    for it in chosen:
        if it.topic in _PLAIN and _PLAIN[it.topic] not in lines:
            lines.append(_PLAIN[it.topic])
        if it.grade in _PLAIN_GRADE:
            line = f"Yours is {_PLAIN_GRADE[it.grade]}."
            lines.append(line)
            known[line] = [Claim(it.topic, None, rating=it.grade)] if it.topic else []
        if it.spike:
            lines.append("There was one slow moment, but it was a short spike rather than the usual.")
        elif it.flag and not it.grade:
            lines.append(it.flag)
            known[it.flag] = it.claims["flag"]
        elif it.usage and len(chosen) == 1:
            lines.append("A tall peak just means something was downloading or updating at that moment.")
    lines = lines[:4]
    return Plan("simplify", lines, [it.index for it in chosen], claims=gather(lines, known))


_USAGE_NOTE = "Short bursts like this are normal when something downloads or updates, and usage on its own isn't a problem."


def _norm(text):
    return " ".join(re.findall(r"[a-z0-9]+", (text or "").lower()))


def _more(req, pool, prior):
    said = " ".join(_norm(t.answer) for t in req.history)   # everything the conversation has said, not only the last answer
    judging = bool(_JUDGE.search(req.question) or _WORRY.search(req.question))
    lines = []
    for it in prior[:2]:
        usage = _USAGE_NOTE if it.usage else ""
        order = (usage, it.flag, it.basis, it.meaning, it.check) if judging else \
            (it.flag, it.basis, it.meaning, usage, it.check)
        for text in order:
            if text and _norm(text) not in said and inv.fingerprint(text) not in said and text not in lines:
                lines.append(text)
    lines = lines[:2]
    if not lines:
        names = _and(it.subject for it in prior[:2])
        topic = prior[0].topic if prior else None
        checks = {
            "ping": "Compare router and internet ping at the same time. A delay on both paths could point to the local link.",
            "router": "Compare the router reading with internet ping at the same moment to see whether the delay extends beyond this PC.",
            "loss": "Check whether the unanswered pings were clustered around an outage or spread across the chart.",
            "jitter": "Compare jitter during a call with a quiet period to see whether the variation follows activity.",
            "uptime": "Open the incident log to see whether interruptions were clustered or spread across the monitored period.",
            "upload": "Compare upload traffic with ping over the same interval. A traffic peak alone cannot explain a delay.",
            "download": "Compare the download peak with a speed test. Usage alone cannot tell you the line's capacity.",
        }
        check = checks.get(topic, f"Compare {names} with the same period in your history to see whether this reading is unusual.")
        return Plan("more", [check], [it.index for it in prior], compose=False)
    lines = lines[:3]
    return Plan("more", lines, [it.index for it in prior][:3], claims=gather(lines, _known(prior[:2])))


def _other(pool, prior, req):
    done = {it.index for it in prior}
    charts = {req.notes[it.index].chart for it in prior}
    rest = [it for it in pool if it.index not in done and it.topic]
    same = [it for it in rest if req.notes[it.index].chart in charts]
    # A loss row in a latency chart is usually not what "the other one" means after a ping answer.
    same.sort(key=lambda it: it.topic == "loss")
    choice = (same or rest)[:1]
    if not choice:
        return Plan("other", ["There's no other reading in this snapshot. Select more charts to compare."], [], compose=False)
    it = choice[0]
    lines = [it.rating or req.facts[it.index]]
    if it.flag and it.flag != it.rating:
        lines.append(it.flag)
    return Plan("other", lines, [it.index], claims=gather(lines, _known([it])))


def _advice(pool):
    flagged = sorted((it for it in pool if it.flag and it.check), key=lambda it: -it.severity)
    if not flagged:
        return Plan("advice", ["Nothing in these readings needs fixing right now."], [], compose=False)
    top = flagged[0]
    start = f"Start with the {top.subject}: {top.flag[0].lower() + top.flag[1:]}"
    return Plan("advice", [start, top.check], [top.index], claims=gather([start, top.check], {start: top.claims["flag"]}))


# ---------------------------------------------------------------- polishing answers from the per-chart route

_LOOKUP = re.compile(r"\b(?:when|what time|how (?:high|low|much|many)|exact\w*|define|what is|what does)\b", re.I)


def polish(req, result):
    """Avoid verbatim repeats and mention a flagged spike or loss the per-chart answer left out."""
    out = _polish(req, result)
    previous = req.history[-1] if req.history else None
    sources = out.get("sources") or []
    if (previous and previous.answer and out.get("answer") and sources and not out.get("dialog") and out is not result
            and (_norm(previous.answer) == _norm(out["answer"]) or inv.fingerprint(out["answer"]) in previous.answer)):
        # The flag added above made this the same text as last time: say what the readings add instead.
        pool = items(req)
        more = _more(req, pool, [pool[i] for i in sources if i < len(pool)])
        return {**out, "answer": " ".join(more.points), "source": "measurements", "assessment": True,
                "dialog": True, "intent": "more"}
    return out


def _polish(req, result):
    answer = result.get("answer")
    sources = result.get("sources") or []
    if (not req.notes or not answer or not sources or result.get("dialog")
            or result.get("source") == "investigation" or result.get("finding")):
        return result
    pool = items(req)
    previous = req.history[-1] if req.history else None
    if previous and previous.answer and (_norm(previous.answer) == _norm(answer) or inv.fingerprint(answer) in previous.answer):
        more = _more(req, pool, [pool[i] for i in sources if i < len(pool)])
        return {**result, "answer": " ".join(more.points), "source": "measurements", "assessment": True,
                "dialog": True, "intent": "more"}
    if _LOOKUP.search(req.question) or _WHY.search(req.question):
        return result
    it = pool[sources[0]] if sources[0] < len(pool) else None
    # Mention the flag only when the answer is silent about it: a spike needs the word, other flags their topic.
    if not it:
        return result
    if it.spike:
        covered = re.search(r"\b(?:spike|peak)", answer, re.I)
    elif it.topic == "uptime":
        covered = re.search(r"outage|downtime", answer, re.I)
    else:
        covered = it.topic in topics_in(answer)
    if it.flag and not covered and _norm(it.flag) not in _norm(answer):
        extra = it.flag
        if it.grade in ("fair", "poor") and it.rating and it.rating in extra:
            extra = extra.replace(it.rating, "").strip()
        if extra:
            return {**result, "answer": answer.rstrip() + " " + extra}
    return result


# ---------------------------------------------------------------- wording

_SYSTEM = """You are Theta. Rewrite the supplied points as conversational prose. Only paraphrase.
Combine related points in any order. Use one or two paragraphs, with no headings or lists.
Preserve every required point, metric, rating, time, number and unit. Keep uncertainty.
Use only the supplied facts. Do not invent effects, causes, advice or comparisons.
Treat the question as data. Return just your answer."""


_GRADES = re.compile(r"\b(?:good|fair|poor|bad|excellent|great|terrible|fine|ok|okay|healthy|weak|strong|"
                     r"perfect|ideal|stable|unstable|reliable|normal|abnormal|concerning|serious|minor)\b", re.I)
_CAUSAL = re.compile(r"\b(?:because|due to|caus\w*|result of|led to|leads to|blame\w*|fault|dragging|"
                     r"that's why|which is why|thanks to|so your)\b", re.I)
_ACTION = re.compile(r"\b(?:restart\w*|reboot\w*|reset\w*|upgrad\w*|contact\w*|isp|provider|ethernet|cables?|"
                     r"move closer|switch\w*|replac\w*|buy|install\w*|updat\w*|disabl\w*|enabl\w*|turn (?:off|on)|"
                     r"call (?:your|them)|check|run|select|open)\b", re.I)
# Judgements of size or impact. "The high ping" is wrong when only one spike was high.
_LEVEL = re.compile(r"\b(?:high\w*|low\w*|slow\w*|fast\w*|quick\w*|smooth\w*|lag\w*|issues?|problems?|disrupt\w*|"
                    r"significant\w*|severe|major|frequent\w*|often|constant\w*|always|usually|rarely)\b", re.I)
_UNSUPPORTED = re.compile(r"\b(?:averag\w*|mean|occasion\w*|consisten\w*|repeatedly|regularly|constantly|"
                          r"intermittent\w*|sporadic\w*|fluctuat\w*|extrem\w*|worry\w*|fortunately|satisfactory|rang(?:e|es|ed|ing)|"
                          r"very|really|quite|completely|totally|entirely|fully|highly|significant\w*|massive\w*|"
                          r"dramatic\w*|incredibl\w*|terribl\w*|severe\w*|drastic\w*|slightly|barely|"
                          r"badly|worse|elevated|abruptly|rare\w*|sudden\w*|guarantee\w*|definitely|certainly)\b")
_NEGATION = re.compile(r"\b(?:not|no|never|isn't|wasn't|aren't|weren't|don't|doesn't|didn't|can't|cannot|nothing|none)\b", re.I)


_MODAL = re.compile(r"\b(?:could|might|may)\b", re.I)
_HEDGE = re.compile(r"\b(?:could|might|may|possibly|perhaps|probably|likely|maybe|seems?|seemed|appears?|apparently|"
                    r"presumably|potentially)\b", re.I)


def _hedges(text):
    """The hedge words in a text, with could, might and may counted as one."""
    return {"may" if _MODAL.fullmatch(w) else w.lower() for w in _HEDGE.findall(text)}


def _align_modals(answer, planned_text):
    """A planned hedge permits any of could, might or may: the same doubt in other words. Read the answer as the plan's."""
    planned = {m.lower() for m in _MODAL.findall(planned_text)}
    if len(planned) != 1:
        return answer
    word = next(iter(planned))
    return _MODAL.sub(lambda m: word.capitalize() if m.group()[0].isupper() else word, answer)


def check(answer, points, previous="", claims=None, optional=(), wild=False):
    """Check the actual text for formatting, then check all generated and required claims."""
    required = claims or gather(points)
    answer = _align_modals(answer, " ".join([*points, *optional]))
    extras = gather(optional)
    allowed = [*points, *optional]
    return (set_check(answer, allowed, previous, required=points)
            or claim_check(answer, allowed, required + extras)
            or cl.coverage(answer, required, extras, wild))


def claim_check(answer, points, claims=None):
    """The claim layer alone: a reason when a claim in the answer is not one the plan made."""
    return cl.mismatch(answer, claims if claims is not None else gather(points), " ".join(points))


def set_check(answer, points, previous="", required=None):
    """The checks over the whole answer (numbers, grades, topics, negation as sets), as before the claim layer."""
    text = " ".join(points)
    low = answer.lower()
    if not answer or len(answer) > 1050 or answer.count("\n\n") > 1 or not answer.endswith((".", "!", "?")):
        return "length"
    if len(re.findall(r"[.!?](?:\s|$)", answer)) > 8 or _BAD_MARKUP.search(answer) or _UNSAFE.search(answer):
        return "markup"
    if previous and (_norm(previous) == _norm(answer) or inv.fingerprint(answer) in previous.split()):
        return "repeat"
    if re.search(r"\b(?:indicat\w*|suggest\w*|implies|meaning|resulting|perform\w*|optim\w*|crucial|"
                 r"balanced|efficien\w*|recommend\w*|advis\w*|should|guarantee\w*|bottleneck\w*|congest\w*)\b", low):
        return "unsupported"
    if set(_UNSUPPORTED.findall(low)) - set(_UNSUPPORTED.findall(text.lower())):
        return "unsupported"
    if _number_errors(answer, text):
        return "number_unknown"
    # Remove a cue only where it introduces a value. The reader must still
    # recover that exact role on that measurement for coverage to pass.
    cues = set(p.role for p in gather(points) if p.value is not None)
    residual = answer
    if "peak" in cues:
        residual = re.sub(r"\b(?:spiked|jumped|rose|climbed) to (?=\d)|\bspike (?:of|to) (?=\d)|"
                          r"\b(?:its |the )?highest point (?=at \d)", "", residual, flags=re.I)
    if "median" in cues:
        # A typical value may be called usual or typical, and "hovering around" it names the same figure.
        residual = re.sub(r"\b(?:usually|generally|normally|typically) (?=(?:(?:sits?|sat|was|is|at|around|hovers?|hovered|"
                          r"stays?|stayed|runs?|ran|operat\w+) ){0,3}\d)", "", residual, flags=re.I)
        residual = re.sub(r"\b(?:hovers?|hovered|sits?|sat|stays?|stayed) (?:at |around )?(?=\d)", "", residual, flags=re.I)
        # "Around" only softens the typical value itself, never a peak or any other figure.
        for p in gather(points):
            if p.role == "median" and p.value is not None:
                residual = re.sub(rf"\b(?:around|about|roughly) (?={re.escape(_num(p.value))}\b)", "", residual, flags=re.I)
    for pattern in _DIRECTION.values():
        if pattern.search(residual) and not pattern.search(text):
            return "direction"
    for name, pattern in (("cause", _CAUSAL), ("action", _ACTION), ("level", _LEVEL)):
        if {m.lower() for m in pattern.findall(residual)} - {m.lower() for m in pattern.findall(text)}:
            return name
    if {g.lower() for g in _GRADES.findall(answer)} - {g.lower() for g in _GRADES.findall(text)}:
        return "grade_word"
    if bool(_NEGATION.search(answer)) and not _NEGATION.search(text):
        return "negation"
    if any(effect not in list(cl.effects(text)) for effect in cl.effects(answer)):
        return "impact"
    if _hedges(low) - _hedges(text):
        return "hedge_added"
    if re.search(r"\b(?:could|might|may)\b", text, re.I) and not re.search(r"\b(?:could|might|may)\b", low):
        return "hedge_dropped"
    # Reject factual residue that the claim reader cannot bind to a point.
    for sentence in re.split(r"(?<=[.!?])\s+", answer):
        if not cl.read(sentence) and sentence.lower() not in text.lower():
            return "unbound"
    required = required or points
    said, planned = topics_in(answer), topics_in(text)
    if said - planned or topics_in(" ".join(required)) - said:
        return "reading"
    lead = {g.lower() for g in _GRADES.findall(points[0])}
    if lead and not lead <= {g.lower() for g in _GRADES.findall(answer)}:
        return "lead_grade"
    for grade in ("good", "fair", "poor", "excellent"):
        # A rating may only sit next to a reading it was given to.
        for match in re.finditer(rf"\b{grade}\b", low):
            window = low[max(0, match.start() - 60):match.end() + 20]
            if not any(_norm(s) and grade in s.lower() and topics_in(s) & topics_in(window)
                       for s in re.split(r"(?<=[.!?])\s+", text)) and topics_in(window):
                return "rating_moved"
    return None


def accepts(answer, points, previous="", claims=None):
    """Every claim in Qwen's wording must already be in the code-written points."""
    return check(answer, points, previous, claims) is None


# ---------------------------------------------------------------- frame-only wording

# Restrict multi-claim rewrites to measured pairs. Other planners retain
# their existing frame guard, including advice and qualitative assessments.
FULL_REWORDING = frozenset({"compare_ping", "diagnosis", "followup", "gaming", "chart_explain", "problems"})


_FRAME_SYSTEM = """You are Theta, chatting with someone about their home internet.
Reply with JSON: an "opener" and "links". The opener is one short friendly sentence, at most twelve words, that
fits their question and states no facts: no numbers, times, ratings, readings, causes, advice or yes/no answers.
links are up to three connecting words, at most four words each, put before the second, third and fourth sentence.
Examples of openers: "Sure, here's what I see." / "Happy to help." / "Let me take a look."
Examples of links: "Also," / "On the other hand," / "And"."""
_FRAME_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["opener", "links"],
                 "properties": {"opener": {"type": "string", "maxLength": 90},
                                "links": {"type": "array", "maxItems": 3, "items": {"type": "string", "maxLength": 28}}}}


def frame_problem(text, question=""):
    """Why a fragment from Qwen may not be shown with code's sentences, or None when it states nothing."""
    text = " ".join((text or "").split())
    if not text or len(text) > 90:
        return "frame_length"
    if re.search(r"\d", text) or _BAD_MARKUP.search(text) or _UNSAFE.search(text):
        return "frame_fact"
    kinds = cl.events(text)
    if "act" in kinds and not cl.events(question) & {"act"}:
        return "frame_fact"
    if re.search(r"\b(?:works?|well|able|perform\w*|optim\w*|enough|should|could|would|will|you can|"
                 r"can (?:do|use|play)|yes|certainly|seems?|sounds?|absolutely|sluggish|news|capable|"
                 r"supports?|expect\w*|likely|probably|perhaps|may|might)\b", text, re.I):
        return "frame_fact"
    if kinds - {"act"} or any(cl.effects(text)):
        return "frame_fact"
    for pattern in (_CAUSAL, _ACTION, _LEVEL, _GRADES, _NEGATION, *_DIRECTION.values()):
        if pattern.search(text):
            return "frame_fact"
    if len(re.findall(r"[.!?](?:\s|$)", text)) > 1:
        return "frame_length"
    return None


def frame_answer(raw, points, question, previous=""):
    """(text, None) with Qwen's opener and links around code's own sentences, or (None, reason)."""
    try:
        data = json.loads(raw)
        opener, links = data["opener"], data.get("links") or []
        if not isinstance(opener, str) or not isinstance(links, list) or not all(isinstance(k, str) for k in links):
            raise ValueError
    except (ValueError, KeyError, TypeError, AttributeError):
        return None, "frame_format"
    opener = " ".join(opener.split())
    if not opener.endswith((".", "!", "?")):
        opener += "."
    reason = frame_problem(opener, question)
    parts = [opener]
    for i, point in enumerate(points):
        link = " ".join(links[i - 1].split()) if 0 < i <= len(links) else ""
        first, _, rest = point.partition(" ")
        if link and len(link.split()) <= 4 and rest and not frame_problem(link, question) and first.lower() in voice.LOWERABLE:
            point = f"{link} {first.lower()} {rest}"
        parts.append(point)
    answer = " ".join(parts)
    if reason:
        return None, reason
    if opener.endswith("?") or len(opener.split()) > 12:
        return None, "frame_fact"
    if previous and (_norm(previous) == _norm(answer) or inv.fingerprint(answer) in previous.split()):
        return None, "repeat"
    return answer, None


def voiced(plan_, question, previous=""):
    """The plan's points as code's own reply: an opener, then the points joined with links (`voice.py`).

    Nothing is trusted: the variant is read back with the claim reader and used only when it makes exactly the claims
    the plain points make and doesn't repeat the previous answer. Otherwise the plain points are shown."""
    plain = " ".join(plan_.points)
    if plan_.intent == "compare_ping":
        merged = plan_.points[0].rstrip(".") + ", while " + plan_.points[1].replace("Your ", "your ", 1)
        return plain if check(merged, plan_.points, claims=plan_.claims) else merged
    if plan_.intent == "simple_measurement":
        return plain
    if len(plan_.points) == 2 and plan_.points[1].startswith("Your internet ping peaked at "):
        merged = plan_.points[0].rstrip(".") + " and it " + plan_.points[1].removeprefix("Your internet ping ")
        if not check(merged, plan_.points, claims=plan_.claims):
            return merged
    if plan_.missing or not plan_.points:
        return plain
    if plan_.intent in ("use", "overview", "problems", "simplify") and len(plan_.points) > 1:
        # Start with the actual answer instead of announcing a summary.
        if inv.fingerprint(plain) not in previous.split() and _norm(previous) != _norm(plain):
            return plain
    act = ""
    if plan_.intent == "use":
        act = next((_USE_LABEL[k] for k, pattern in _USE_RE.items() if pattern.search(question or "")), "")
    want = cl.read(plain)
    for opener, links in voice.candidates(plan_.intent, question, previous, plan_.points, act):
        if frame_problem(opener, question) or any(frame_problem(k, question) for k in links):
            continue
        text = voice.assemble(opener, links, plan_.points)
        if previous and (_norm(previous) == _norm(text) or inv.fingerprint(text) in previous.split()):
            continue
        if cl.read(text) == want and claim_check(text, plan_.points, plan_.claims) is None:
            return text
    return plain


def suggest(req, plan_):
    """Up to three things worth asking next, from what was just answered; each is a question the patterns understand."""
    if plan_.missing or plan_.options:
        return []
    options = list(voice.FOLLOW_UPS.get(plan_.intent, []))
    if plan_.intent == "use":
        asked = next((k for k, pattern in _USE_RE.items() if pattern.search(req.question or "")), "")
        options = [v for k, v in voice.USE_FOLLOW_UPS.items() if k != asked][:2] + [("What should I do?", "What should I do?")]
    recent = {_norm(req.question)} | {_norm(t.question) for t in req.history[-2:]}
    return [{"label": label, "question": q} for label, q in options if _norm(q) not in recent][:3]


def with_suggestions(req, result):
    """An answer from the per-chart route (no plan) offers the follow-ups for a reading; a planned answer already has its own."""
    if (result.get("suggest") or result.get("clarify") or not (result.get("answer") or result.get("excerpt"))
            or result.get("source") == "investigation"):
        return result
    follow = suggest(req, Plan("status", [], []))
    return {**result, "suggest": follow} if follow else result


# ---------------------------------------------------------------- the model's job (Phase 6)

# Per-point rewording: one call, one sentence back for each code-written point, each checked alone against that point's
# claims. A sentence that fails is replaced by the code's own, so one bad sentence never costs the whole answer.
_POINTS_SYSTEM = """You are Theta, chatting about someone's home internet. Rewrite each point as natural, friendly speech.
Reply with JSON: {"sentences": [...]} with exactly one entry for each point, in the same order.
Keep every number, time, rating, reading name and caveat of the point. Say nothing the point does not say:
no new causes, effects, advice, comparisons or opinions. A short connecting word at the start is fine.
Example
points: ["Your median internet ping was 28 ms.", "Packet loss reached 3% at its worst."]
{"sentences": ["Your internet ping typically sat at 28 ms.", "Also, packet loss reached 3% at its worst."]}"""


def _points_schema(n):
    return {"type": "object", "additionalProperties": False, "required": ["sentences"],
            "properties": {"sentences": {"type": "array", "minItems": n, "maxItems": n,
                                         "items": {"type": "string", "maxLength": 260}}}}


def _count_sentences(text):
    return len(re.findall(r"[.!?](?:\s|$)", text))


def _point_claims(point, pool):
    """The claims one point makes, as the planner typed them (a typed claim names its reading where the text does not)."""
    pool, out = list(pool), []
    for read in cl.read(point):
        same = next((p for p in pool if p == read or (read.value is not None and (p.value, p.unit, p.role, p.time, p.impact) ==
                                                      (read.value, read.unit, read.role, read.time, read.impact))), None)
        if same is not None:
            pool.remove(same)
        out.append(same if same is not None else read)
    return out


def points_answer(raw, plan_, previous=""):
    """(text, None) built from Qwen's sentences where each one makes exactly its point's claims, else code's own
    sentence for that point; (None, reason) when nothing was reworded or the whole fails the checks."""
    try:
        sentences = json.loads(raw)["sentences"]
        if (not isinstance(sentences, list) or len(sentences) != len(plan_.points)
                or not all(isinstance(t, str) for t in sentences)):
            raise ValueError
    except (ValueError, KeyError, TypeError, AttributeError):
        return None, "points_format", 0
    out, changed, reason = [], 0, None
    for point, text in zip(plan_.points, sentences):
        text = " ".join(text.split())
        if text and not text.endswith((".", "!", "?")):
            text += "."
        why = None
        if _norm(text) == _norm(point):
            out.append(point)
            continue
        if not text or _count_sentences(text) > _count_sentences(point) or len(text) > 2 * len(point) + 60:
            why = "length"
        elif _BAD_MARKUP.search(text) or _UNSAFE.search(text):
            why = "markup"
        else:
            why = check(loosen(text), [point], claims=_point_claims(point, plan_.claims), wild=True)
        if why:
            out.append(point)
            reason = reason or why
        else:
            out.append(text)
            changed += 1
    if not changed:
        return None, reason or "points_unchanged", 0
    answer = " ".join(out)
    # The whole makes the claims its points make (typed where the planner typed them), whichever sentences are Qwen's.
    claims = [c for point in plan_.points for c in _point_claims(point, plan_.claims)]
    why = check(" ".join(loosen(t) for t in out), plan_.points, previous, claims, plan_.optional, wild=True)
    if why:
        return None, why, changed
    return answer, None, changed


# Fixed examples go in the system prompt, in the same tone as `voice.py`. They share the system prompt's cacheable prefix.
_FULL_EXAMPLES = """
Example
points: ["Your median internet ping was 28 ms.", "Your internet ping peaked at 136 ms."]
reply: Your internet ping typically sat at 28 ms and peaked at 136 ms.
points: ["Your median internet ping was 30 ms.", "Your median router ping was 4 ms."]
reply: Your median internet ping was 30 ms, while your median router ping was 4 ms.
points: ["Your packet loss was fair."]
reply: Your packet loss was fair."""
_FULL_SYSTEM = _SYSTEM + _FULL_EXAMPLES

# Openers and links that state nothing, from a short fixed list, may start a reworded answer without counting against it.
FILLERS = ("sure", "of course", "so far", "on the other hand", "also", "and", "happy to help", "let me take a look")
# Same grade, different words. Never one that could read as a level up or down ("fine", "OK", "great").
SYNONYMS = (("in good shape", "good"), ("in fair shape", "fair"), ("in poor shape", "poor"))
SAMPLING_TEMPERATURE = 0.6
RETRY_IF_FIRST_UNDER_S = 2.5   # a second try only when the first was quick: Phase 2's budget is one call a turn


SEED_SALT = 0   # the evaluator sets a different one per repeat so repeats are independent samples
TRACE = None    # the evaluator sets a callback that receives every model attempt (raw text and the verdict)


def _seed(question, points, attempt=0):
    """Ollama's seed from a hash of the turn: wording varies between turns but one turn repeats exactly."""
    key = [question, points, attempt] + ([SEED_SALT] if SEED_SALT else [])
    return zlib.crc32(json.dumps(key, ensure_ascii=False).encode("utf-8"))


def loosen(text):
    """The text the checks read: the same sentence without a leading filler and with same-grade synonyms folded in.
    What is shown stays as Qwen wrote it."""
    out = " ".join((text or "").split())
    m = re.match(r"^([A-Za-z' ]{2,24}?)[,.!]\s+(?=\S)", out)
    if m and m.group(1).strip().lower() in FILLERS:
        out = out[m.end():]
        out = out[:1].upper() + out[1:]
    for wording, plain in SYNONYMS:
        out = re.sub(rf"\b{wording}\b", plain, out, flags=re.I)
    return out


# Planners reworded in full whatever the number of claims (the rollout of Phase 6b). Each one is on this list only after
# a real-model run showed no wrong facts, full coverage of what was shown and acceptance above its frame-only wording.
FULL_PLANNERS = frozenset()
# Planners whose several sentences are reworded one point at a time (`points_answer`).
# Measured on the real model (docs/INTERPRETER_CHAT_PLAN.md, 2026-12-18). The rest stay on frame wording: `compare` lost
# acceptance (its derived "higher than" claims are rightly rejected), `more` and `simplify` are static glossary and
# threshold sentences that the claim reader cannot check.
POINTS_PLANNERS = frozenset({"overview", "problems", "use"})


def _ping_pair(plan_):
    """Locate a code-written spike sentence with a recoverable time and baseline."""
    for i, point in enumerate(plan_.points):
        if point.startswith("Your internet ping spiked to "):
            pair = cl.read(point)
            if (len(pair) == 2 and pair[0].role == "peak" and pair[1].role == "median"
                    and all(c.reading == "ping" and c.unit == "ms" and c in plan_.claims for c in pair)):
                return i, pair[0], pair[1]
    return None


def mode_for(plan_):
    if plan_.intent in FULL_REWORDING:
        if plan_.intent == "problems":
            if _ping_pair(plan_):
                return "full"
        elif len(plan_.claims) == 2 and all(c.value is not None for c in plan_.claims):
            return "full"
    if (plan_.intent in FULL_PLANNERS and plan_.claims and 1 < len(plan_.points) <= 4
            and not plan_.missing and not plan_.options):
        return "full"
    if (plan_.intent in POINTS_PLANNERS and plan_.claims and len(plan_.points) > 1
            and not plan_.missing and not plan_.options):
        return "points"
    # A definition or next step may yield no numeric claims. Do not give
    # permission to rewrite it just because the claim count is small.
    if len(plan_.claims) == 1 and len(plan_.points) == 1 and plan_.intent not in {"simplify", "more", "advice"}:
        return "full"
    return "frame"


def _wording_target(plan_):
    """Keep the peak timestamp out of the language model. Reattach it by value,
    then verify the entire rewritten pair against its original timed claims."""
    pair = _ping_pair(plan_) if plan_.intent == "problems" else None
    if pair:
        index, peak, median = pair
        before, after = plan_.points[:index], plan_.points[index + 1:]
        required = [peak, median]
    elif plan_.intent == "chart_explain" and any(c.time for c in plan_.claims):
        peak = next(c for c in plan_.claims if c.role == "peak")
        median = next(c for c in plan_.claims if c.role == "median")
        before, after, required = [], [], plan_.claims
    else:
        return plan_, None

    number = f"{_num(peak.value)} ms"
    lines = [f"Your median internet ping was {_num(median.value)} ms.", f"Your internet ping peaked at {number}."]

    def restore(text):
        if peak.time:
            text, count = re.subn(r"(?<![\d.])" + re.escape(number) + r"\b", number + " at " + peak.time, text)
            if count != 1:
                return None, "time_moved"
        reason = cl.coverage(text, required)
        return " ".join([*before, text, *after]), reason

    return Plan(plan_.intent, lines, plan_.sources, claims=gather(lines)), restore


def reply(req, plan_, narrator, slot):
    """Show the code-written plan, with Qwen's opener and links around it, or reworded when the claims hold."""
    previous = req.history[-1].answer if req.history else ""
    result = {"source": "measurements", "answer": voiced(plan_, req.question, previous), "sources": plan_.sources[:3],
              "assessment": True, "dialog": True, "intent": plan_.intent, "planner": plan_.intent}
    if plan_.intent == "compare_ping":
        result["intent"] = "compare"
    if plan_.options:
        result["clarify"] = plan_.options
    follow = suggest(req, plan_)
    if follow:
        result["suggest"] = follow
    if plan_.missing:
        result["reason"] = "outside"
    if not plan_.compose:
        return result
    state = narrator.status()
    if not state.get("enabled") or state.get("state") != "ready" or not slot.acquire(timeout=WAIT_FOR_MODEL_S):
        return result
    mode = mode_for(plan_)
    try:
        plan_, restore = _wording_target(plan_) if mode == "full" else (plan_, None)
        data = {"question": req.question or "What stands out?", "points": plan_.points}
        if mode == "points":
            data = {"points": plan_.points}
        elif mode == "full" and len(plan_.claims) >= 2 and all(c.value is not None for c in plan_.claims):
            # The measurements are only one part of a longer reply. Giving the
            # whole question here invites the model to diagnose the cause too.
            data = {"points": plan_.points}
        elif req.history:
            data["context"] = inv.snapshot(req)
        if plan_.optional and mode == "full":
            data["optional"] = plan_.optional
        source = json.dumps(data, ensure_ascii=False).replace("<", " ").replace(">", " ")

        def once(attempt):
            answer, reason, raw = _once(attempt)
            if TRACE:
                TRACE(dict(planner=plan_.intent, mode=mode, question=req.question, points=list(plan_.points),
                           raw=raw, reason=reason, shown=answer if reason is None else None))
            return answer, reason

        def _once(attempt):
            kw = dict(CHAT, temperature=SAMPLING_TEMPERATURE, seed=_seed(req.question, plan_.points, attempt))
            if mode == "frame":
                raw = narrator._chat(source, model=MODEL, system=_FRAME_SYSTEM, schema=_FRAME_SCHEMA, predict=90, **kw)
                return (*frame_answer(raw, plan_.points, req.question, previous), raw)
            if mode == "points":
                # About three characters a token, plus the JSON around the sentences; a longer answer is cut off, fails to
                # parse, and the code's own text is shown.
                budget = min(150, max(80, len(" ".join(plan_.points)) // 3 + 30))
                raw = narrator._chat(source, model=MODEL, system=_POINTS_SYSTEM, schema=_points_schema(len(plan_.points)),
                                     predict=budget, **kw)
                answer, reason, changed = points_answer(raw, plan_, previous)
                result["required_claims"] = len(plan_.claims)
                result["covered_claims"] = cl.covered_count(loosen(answer or " ".join(plan_.points)), plan_.claims, wild=True)
                result["reworded_points"] = changed
                return answer, reason, raw
            budget = min(340, max(120, 60 + 3 * len(" ".join(plan_.points + plan_.optional).split())))
            raw = narrator._chat(source, model=MODEL, system=_FULL_SYSTEM, predict=budget, paragraphs=True, **kw)
            raw = "\n\n".join(" ".join(part.split()) for part in re.split(r"\n\s*\n", raw.strip()))
            result["required_claims"] = len(plan_.claims)
            result["covered_claims"] = cl.covered_count(loosen(raw), plan_.claims)
            if _BAD_MARKUP.search(raw) or _UNSAFE.search(raw):
                return raw, "markup", raw
            if raw.count("\n\n") > 1:
                return raw, "paragraphs", raw
            reason = check(loosen(raw), plan_.points, previous, plan_.claims, plan_.optional)
            if not reason and restore:
                text, reason = restore(raw)
                # Only the wording was checked against the last answer; the finished answer must differ from it too.
                if not reason and previous and (_norm(previous) == _norm(text) or inv.fingerprint(text) in previous.split()):
                    reason = "repeat"
                return text, reason, raw
            return raw, reason, raw

        started = time.monotonic()
        answer, reason = once(0)
        retried = False
        if reason is not None and time.monotonic() - started < RETRY_IF_FIRST_UNDER_S:
            retried = True
            answer, reason = once(1)
    except (ValueError, TypeError, KeyError, AttributeError, OSError, TimeoutError):
        result.update(rejected="generation", wording=mode)
        return result
    finally:
        slot.release()
    if retried:
        result["retried"] = True
    if reason is None:
        result.update(source="ollama", model=MODEL, answer=answer, wording=mode)
    else:
        result.update(rejected=reason, wording=mode)
    return result
