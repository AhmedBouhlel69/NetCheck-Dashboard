"""Claims: what a sentence says about which reading, in which role, with which value, time, rating and polarity.

Theta's code plans the facts of an answer as claims. Qwen's wording is read back into claims by `read`, and the
answer is shown only when every claim in it matches a planned one. The old checks compared whole-answer sets (the
numbers somewhere in the text, the grades somewhere in the text), so swapping two numbers or two ratings passed. A
claim ties the parts together: this number, for this reading, in this role, at this time, with this polarity.
"""
import re
from dataclasses import dataclass, replace
from collections import Counter

# Roles a number or rating can have. None means the sentence did not say.
ROLES = ("median", "peak", "current", "latest", "total", "count", "period", "limit", "verdict")
# Rating words and verdict classes share one scale so "looks good" and "was good" can be compared.
_LEVEL = {"good": "ok", "excellent": "ok", "fair": "mostly", "poor": "bad", "ok": "ok", "mostly": "mostly", "bad": "bad"}
_FLIP = {"ok": "bad", "bad": "ok", "mostly": "bad"}


@dataclass(frozen=True)
class Claim:
    reading: str | None = None     # ping, router, loss, jitter, download, upload, uptime, ...; or an activity/"overall"
    role: str | None = None
    value: float | None = None
    unit: str | None = None
    time: str | None = None
    rating: str | None = None      # good, fair, poor, excellent, or a verdict class (ok, mostly, bad)
    negated: bool = False
    loose: bool = False            # one of several readings a single rating or verdict was spread over

    impact: str | None = None

    @property
    def level(self):
        """ok / mostly / bad for a rating or verdict, with negation applied; None for other claims."""
        base = _LEVEL.get(self.rating or "")
        return _FLIP.get(base, base) if self.negated and base else base


def verdict(scope, cls):
    return Claim(scope, "verdict", rating=cls)


def rating(reading, grade, role=None):
    return Claim(reading, role, rating=grade)


# ---------------------------------------------------------------- vocabulary

_MONTHS = "Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec"
_TIME = rf"\b\d{{1,2}} (?-i:{_MONTHS})(?: \d{{1,2}}:\d{{2}})?(?!\w)|\b\d{{1,2}}:\d{{2}}\b"
_TIMEWORD = (r"\b(?:yesterday(?: (?:morning|afternoon|evening|night))?|last night|this morning|tonight|today|"
             r"last (?:week|month)|this (?:week|month)|(?:on )?(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday))\b")

_OK = (r"\blooks? (?:good|great|fine|healthy|okay|ok|stable|all right)\b|\b(?:is|are|was|were) (?:fine|healthy|all fine)\b|"
       r"\ball fine\b|\beverything (?:in this snapshot )?looks? (?:good|great|fine|healthy|okay|ok)\b|"
       r"\bnothing (?:in these readings )?(?:looks? worrying|stands out(?: as a problem)?|to worry about|is wrong)\b|"
       r"\bno (?:real )?(?:problems?|issues?)\b|\bnot a problem\b|\b(?:quick|good|fast) enough\b|\b(?:is )?enough for\b|"
       r"\b(?:good|great|fine) for\b")
_MOSTLY = (r"\bmostly(?: (?:fine|yes|good|healthy))?\b|\bwith a catch\b|\bnot seriously\b|"
           r"\b(?:a few|a couple of|one|some) (?:things?|issues?|problems?)(?: (?:stands? out|(?:is|are) worth (?:knowing|noting)))?\b|"
           r"\bworth (?:knowing|noting|a look)\b|\bworkable\b|\bnot ideal\b|\bhandles (?:hd )?video but not 4k\b|\bsomewhat\b|"
           r"\ba bit (?:high|slow|off)\b")
_BAD = (r"\breal problems?\b|\bdeserves? (?:some )?attention\b|\bprobably not(?: great)?\b|\bnot great\b|"
        r"\bnot (?:good|quick|fast) enough\b|\btoo (?:high|slow|much|laggy)\b|\bisn't (?:great|good|enough)\b|"
        r"\bnot (?:fine|healthy|okay|ok)\b|\bpoor for\b|\b(?:a|an|the) (?:real |serious )?(?:problem|issue)\b")
_VERDICT = f"{_BAD}|{_MOSTLY}|{_OK}"

_READINGS = (
    ("router_health", r"\brouter (?:health|memory|load|cpu)\b|\bcpu\b"),
    ("router", r"\brouter ping\b|\bping to (?:the |your )?router\b|\bwi-?fi ping(?: to (?:the )?router)?\b|"
               r"\bwi-?fi (?:link )?to (?:the |your )?router\b|\brouter (?:latency|response times?)\b|\brouter\b"),
    ("loss", r"\bpacket loss(?:es)?\b|\bloss(?:es)?\b|\blost packets?\b|\bunanswered(?: pings?)?\b|\bdropped packets?\b"),
    ("jitter", r"\bjitter\b"),
    ("ping", r"\b(?:internet )?(?:ping|latency|lag)\b|\bdelays?\b|\bresponse times?\b"),
    ("download", r"\bdownloads?\b"),
    ("upload", r"\buploads?\b"),
    ("uptime", r"\bup\s*time\b|\boutages?\b|\bdown\s*time\b|\boffline\b"),
    ("speed", r"\bspeed(?: tests?)?\b"),
    ("signal", r"\bsignal(?: quality)?\b|\breception\b"),
    ("traffic", r"\btraffic\b|\busage\b|\bbandwidth\b|\bthroughput\b|\bdata (?:use|usage)\b"),
    ("forecast", r"\bforecasts?\b"),
    ("incidents", r"\bincidents?\b"),
)
_ACTIVITIES = (
    ("gaming", r"\bgam(?:e|es|ing|er|ers)\b|\bfps\b"),
    ("calls", r"\b(?:video |voice )?calls?\b|\bzoom\b|\bmeetings?\b"),
    ("streaming", r"\bstream\w*|\bnetflix\b|\byoutube\b|\b(?:hd |4k )?video\b"),
    ("work", r"\bwork(?:ing)? from home\b"),
)
_ROLES = (
    ("peak", r"\b(?:spik(?:e|es|ed|ing)|peak(?:s|ed|ing)?|reach(?:ed|es)?|hit|hits|topped|at its worst|worst|highest(?: point)?|"
             r"high point|maximum|max|rose to|jumped to|climbed to|up to)\b"),
    ("median", r"\b(?:typical(?:ly)?|median|usual(?:ly)?|normal(?:ly)?|general(?:ly)?|common(?:ly)?|average|baseline)\b"),
    ("current", r"\b(?:current(?:ly)?|right now|at the moment)\b"),
    ("latest", r"\b(?:latest|most recent|last test)\b"),
    ("limit", r"\b(?:at most|at least|cut-?off|range|threshold|limit)\b"),
)
# "the good range for ping" names a cutoff; it rates nothing.
_RATING = r"\b(?:excellent|good|fair|poor)\b(?!\s+(?:range|cut-?off|threshold|limit|result|results)\b)"
_RATING_PHRASES = {"okay but not great": "fair", "in good shape": "good", "in excellent shape": "excellent"}
_NEG = r"\bno\b(?!,)|\b(?:not|never|cannot|nothing|none|neither|nor)\b|\b\w+n['’]t\b"
_ZERO = (r"\bno (?:internet )?(?:packet )?(?:loss(?:es)?|outages?|lost packets|down\s*time)\b|"
         r"\bnothing (?:was )?lost\b|\bwithout (?:any )?(?:packet )?loss\b")

_UNITS = {"ms": "ms", "%": "%", "mb/s": "mb/s", "mbps": "mb/s", "db": "db", "outage": "outages", "outages": "outages",
          "day": "days", "days": "days", "hour": "hours", "hours": "hours", "hr": "hours", "hrs": "hours",
          "week": "weeks", "weeks": "weeks", "minute": "minutes", "minutes": "minutes", "device": "devices",
          "devices": "devices", "times": "x"}
_NUM = (r"(?<![\w.])\d[\d,]*(?:\.\d+)?(?:\s*%|\s*(?:internet )?(?:ms|mb/s|mbps|db|outages?|days?|hours?|hrs?|weeks?|minutes?|devices?|times(?= (?:the|its|their|as)\b))\b)?"
        r"(?![\w%])")
_NUMWORD = r"\b(?:one|two|three|four|five|six|seven|eight|nine|ten) (?:outages?|days?|hours?|weeks?)\b"
_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}
_DURATION = r"\b\d+m \d+s\b|\b\d+s\b|\b\d+m\b(?!s)"

# Which readings a unit can belong to; a number whose unit doesn't fit the nearest reading is not tied to it.
_FITS = {"ms": {"ping", "router", "jitter", "router_health", "speed"}, "%": {"loss", "uptime", "signal", "traffic", "router_health", "speed"},
         "mb/s": {"download", "upload", "traffic", "speed"}, "db": {"signal"}}
# A reading the sentence names loosely stands for the specific ones.
_LOOSE = {"speed": {"speed", "download", "upload", "traffic"}, "traffic": {"traffic", "download", "upload", "speed"}}

_KINDS = (
    ("time", _TIME), ("timeword", _TIMEWORD), ("hard", r"[.!?](?=\s|$)|;|:(?!\d)"),
    ("soft", r"\b(?:but|while|whereas|although|though|however)\b|[—–]"),
    ("phrase", "|".join(_RATING_PHRASES)), ("zero", _ZERO), ("verdict", _VERDICT),
    ("duration", _DURATION), ("numword", _NUMWORD), ("num", _NUM), ("rating", _RATING),
    ("role", "|".join(p for _, p in _ROLES)), ("neg", _NEG),
    ("act", "|".join(p for _, p in _ACTIVITIES)), ("reading", "|".join(p for _, p in _READINGS)),
)
_MASTER = re.compile("|".join(f"(?P<{name}>{pattern})" for name, pattern in _KINDS), re.I)


def _which(text, table):
    return next((name for name, pattern in table if re.search(pattern, text, re.I)), None)


def _verdict_class(text):
    """The class of a matched verdict phrase: the phrase as a whole, not a smaller phrase inside it."""
    for cls, pattern in (("ok", _OK), ("mostly", _MOSTLY), ("bad", _BAD)):
        if re.fullmatch(f"(?:{pattern})", text, re.I):
            return cls
    return "ok"


def _number(text):
    """(value, unit) of a number token such as "182.4 ms" or "12%"."""
    m = re.match(r"(\d[\d,]*(?:\.\d+)?)\s*(.*)$", text.strip())
    return float(m[1].replace(",", "")), _UNITS.get(m[2].strip().lower().removeprefix("internet "))


amount = _number


def events(text):
    """The kinds of things a sentence mentions: used to prove a fact-free opener says nothing."""
    return {m.lastgroup for m in _MASTER.finditer(text or "")} - {"hard", "soft"}


def clean(text):
    return " ".join((text or "").split())




# ---------------------------------------------------------------- reading an answer

_SCOPES = {"overall", "gaming", "calls", "streaming", "work"}


class _Reader:
    """Walks the sentence's mentions left to right and ties each number, time, rating and verdict to a reading."""

    def __init__(self):
        self.out = []
        self.last_value = None
        self.value_end = -99
        self.target = []
        self.recent = []        # the readings the last numbers in this sentence were about
        self.clause_start = 0
        self.hard()

    def hard(self):
        """A sentence end: nothing carries over."""
        self.flush()
        self.soft()
        self.target = []
        self.recent = []
        self.last_value = None

    def soft(self, start=0):
        """"But", "while": a new clause. The readings the last verdict was about stay in view."""
        self.flush()
        self.clause_start = start
        self.group = []         # readings named since the last rating or verdict
        self.role = None
        self.role_end = -99
        self.reading_role = {}
        self.neg = -99
        self.time = None
        self.orphans = []       # numbers seen before the reading they describe ("12% packet loss")
        self.orphan_end = -99
        self.act = None
        self.unresolved = []    # verdicts with no reading in their clause; the activity named later settles them

    def flush(self):
        scope = getattr(self, "act", None) or "overall"
        for index in getattr(self, "unresolved", ()):
            if self.out[index].reading is None:
                self.out[index] = replace(self.out[index], reading=scope)
        self.unresolved = []

    def add(self, claim):
        self.out.append(claim)
        return len(self.out) - 1

    def level(self, grade, pos, is_verdict):
        negated = 0 <= pos - self.neg < 28 and self.neg >= 0
        self.neg = -99
        readings = list(self.group) or (list(self.target) if self.target and not self.act else [])
        role = "verdict" if is_verdict else None
        if readings:
            for i, r in enumerate(readings):
                # A rating spread over "ping, jitter and loss" is exact for the nearest reading and looser for the rest.
                self.add(Claim(r, role or self.reading_role.get(r) or self.role, rating=grade, negated=negated,
                               loose=i < len(readings) - 1))
            self.target = readings
        else:
            index = self.add(Claim(None, role or self.role, rating=grade, negated=negated))
            if is_verdict:
                self.unresolved.append(index)
        self.group, self.reading_role, self.role = [], {}, None

    def feed(self, m, text=""):
        self.text = text
        kind, token, pos = m.lastgroup, m.group(), m.start()
        if kind == "hard":
            self.hard()
        elif kind == "soft":
            self.soft(m.end())
        elif kind == "time":
            when = clean(token)
            index = self.last_value
            if index is not None and self.out[index].time is None and pos - self.value_end < 40 \
                    and self.out[index].role != "median":
                self.out[index] = replace(self.out[index], time=when)
            else:
                self.time = when
                self.add(Claim(time=when))
        elif kind == "timeword":
            self.add(Claim(time=clean(token).lower().removeprefix("on ")))
        elif kind in ("duration", "numword", "num"):
            self.number(kind, token, m.end())
        elif kind == "zero":
            low = token.lower()
            self.add(Claim("uptime", "count", 0.0, "outages") if "outage" in low or "down" in low
                     else Claim("loss", "peak", 0.0, "%"))
            self.neg = -99
        elif kind == "phrase":
            self.level(_RATING_PHRASES[token.lower()], pos, False)
        elif kind == "rating":
            self.level(token.lower(), pos, False)
        elif kind == "verdict":
            self.level(_verdict_class(token), pos, True)
        elif kind == "neg":
            self.neg = pos
        elif kind == "role":
            if re.fullmatch(r"at its worst|worst", token, re.I):
                # "reached 12% at its worst": the cue follows its number and belongs to it, not to the next one
                index = self.last_value
                if index is not None and self.out[index].role is None and pos - self.value_end < 4:
                    self.out[index] = replace(self.out[index], role="peak")
                return
            self.role, self.role_end = _which(token, _ROLES), m.end()
        elif kind == "act":
            self.act = _which(token, _ACTIVITIES)
        elif kind == "reading":
            name = _which(token, _READINGS)
            if self.role and pos - self.role_end <= 12:
                self.reading_role[name] = self.role
            if name not in self.group:
                self.group.append(name)
            for index in self.orphans:
                claim = self.out[index]
                if pos - self.orphan_end <= 25 and claim.reading is None and (claim.unit is None or name in _FITS.get(claim.unit, {name})):
                    self.out[index] = replace(claim, reading=name)
            self.orphans = []

    def number(self, kind, token, end):
        if kind == "duration":
            m = re.fullmatch(r"(?:(\d+)m )?(\d+)s|(\d+)m", token)
            seconds = (int(m[1] or 0) * 60 + int(m[2])) if m[2] else int(m[3]) * 60
            span = re.search(r"\b(?:last|past|over)\s+$", self.text[max(0, end - len(token) - 8):end - len(token)], re.I)
            claim = Claim("uptime", "period" if span else "total", float(seconds), "s")
        elif kind == "numword":
            count, unit = token.lower().split(" ", 1)
            claim = self.value(float(_WORDS[count]), _UNITS[unit], end - len(token))
        else:
            claim = self.value(*_number(token), end - len(token))
        if claim.role == "period" and re.match(r"\s*(?:in total|altogether|combined)\b", self.text[end:end + 14], re.I):
            claim = replace(claim, role="total")   # "24 hours in total" is a duration, not "the last 24 hours"
        if self.time and claim.time is None:
            claim, self.time = replace(claim, time=self.time), None
        index = self.add(claim)
        self.last_value, self.value_end = index, end
        if claim.reading is None and claim.role != "period":
            self.orphans.append(index)
            self.orphan_end = end
        self.role = None

    def value(self, value, unit, pos):
        cue = self.role if 0 <= pos - self.role_end < 18 else None
        before = self.text[max(0, pos - 9):pos]
        if unit in ("days", "hours", "weeks"):
            # "spiked to 7 days" is not a period: a cue for a peak or a typical value in front of it wins
            return Claim(None, cue or "period", value, unit)
        if re.search(r"\b(?:last|past)\s+$", before, re.I):
            return Claim(None, "period", value, unit)   # "the last 182.4 ms": a time span with a measurement's unit
        if unit == "x":
            return Claim(None, "ratio", value, unit)   # "22.9 times the median" compares two readings; it is not a peak
        if unit == "outages":
            return Claim("uptime", "count", value, unit)
        pool = self.group + [r for r in self.target if r not in self.group]
        reading = next((r for r in reversed(pool) if unit is None or r in _FITS.get(unit, {r})), None)
        if reading is None and unit and re.search(
                r"\b(?:it|they|(?:the|that|this|a) (?:spike|peak))\b", self.text[self.clause_start:pos], re.I):
            # "..., while it peaked at 182 ms" or "..., but the spike to 182 ms": the pronoun or the noun stands for
            # the reading the last number was about
            reading = next((r for r in reversed(self.recent) if r in _FITS.get(unit, {r})), None)
        if reading:
            self.recent.append(reading)
        if reading and cue is None:
            cue = self.reading_role.pop(reading, None)
        elif reading:
            self.reading_role.pop(reading, None)
        return Claim(reading, cue, value, unit)


IMPACT = {
    "loss": {"gaming": "lost packets make the game skip or rubber-band", "default": "lost packets make voices cut out"},
    "jitter": {"gaming": "uneven delays make movement jumpy", "default": "uneven delays make audio choppy"},
    "ping": {"default": "a high ping adds a delay to everything you do"},
    "uptime": {"default": "an outage drops you completely while it lasts"},
    "speed": {"default": "the line's speed decides the video quality you can get"},
}


# Effects are distinct from ratings. Only a code-backed effect licenses the same
# outcome, subject and modality. Unknown symptoms fail closed even without numbers.
_EFFECT = re.compile(
    r"\b(?:freez\w*|froze\w*|stutter\w*|buffer\w*|skip\w*|rubber.?band\w*|choppy|jumpy|"
    r"cut(?:s|ting)? out|dropouts?|disconnect\w*|interrupt\w*|disrupt\w*|laggy|sluggish|"
    r"break\w* up|unplayable|unusable|affect\w*|impact\w*|drop\w* (?:your |a )?calls?)\b", re.I)


def effects(text):
    residue = (text or "").lower()
    for reading, choices in IMPACT.items():
        for target, phrase in choices.items():
            for _ in range(residue.count(phrase)):
                yield Claim(reading, "impact", impact=target)
            residue = residue.replace(phrase, "")
    for match in re.finditer(r"\bcan cause stutters during (gaming|video calls|streaming)\b", residue):
        yield Claim("loss", "impact", impact="stutters during " + match[1])
    residue = re.sub(r"\bcan cause stutters during (gaming|video calls|streaming)\b", "", residue)
    if "each one would have interrupted you" in residue:
        yield Claim("uptime", "impact", impact="interruption")
        residue = residue.replace("each one would have interrupted you", "")
    for match in _EFFECT.finditer(residue):
        yield Claim(role="impact", impact=match[0])


def _unmatched(have, want, wild):
    """What is left of `want` and of `have` after pairing equal claims. With `wild`, a claim that names no reading also
    pairs with the same claim that names one: the sentence said nothing that contradicts it."""
    have, want = list(have), list(want)
    for a in list(want):
        if a in have:
            have.remove(a)
            want.remove(a)
    if wild:
        for a in list(want):
            same = next((b for b in have if (a.reading is None or b.reading is None) and replace(a, reading=None) == replace(b, reading=None)), None)
            if same is not None:
                have.remove(same)
                want.remove(a)
    return want, have


def covered_count(answer, required, wild=False):
    return len(required) - len(_unmatched(read(answer), required, wild)[0])


def coverage(answer, required, optional=(), wild=False):
    """Check both directions, including the role, unit, time, rating and scope.
    An optional claim may disappear, but cannot replace a required one.
    """
    actual = read(answer)
    missing, extra = _unmatched(actual, required, wild)
    if missing:
        return "missing_claim"
    if _unmatched(extra, optional, wild)[1]:
        return "extra_claim"
    return None


def read(text):
    """The claims an answer or a planned sentence makes, in order."""
    reader = _Reader()
    for m in _MASTER.finditer(text or ""):
        reader.feed(m, text)
    reader.flush()
    return reader.out + list(effects(text))


# ---------------------------------------------------------------- comparing

def _same_value(a, b):
    return abs(a.value - b.value) < 1e-9 and (a.unit is None or b.unit is None or a.unit == b.unit)


def _fits(asked, planned):
    """Whether a number or rating for `asked` may be one the plan gave to `planned` (a loose name covers the specific ones)."""
    return asked is None or planned is None or asked == planned or planned in _LOOSE.get(asked, ())


def hedged(text):
    return bool(re.search(_MOSTLY + r"|\bprobably\b|\blikely\b|\bpossibly\b|\bmaybe\b|\bperhaps\b|\bslightly\b", text or "", re.I))


def mismatch(answer, planned, planned_text=""):
    """Name the first way the answer's claims depart from the planned ones, or None when every claim matches."""
    got = read(answer)
    if any(a.impact and a not in planned for a in got):
        return "impact"
    values = [p for p in planned if p.value is not None]
    times = {p.time for p in planned if p.time}
    levels = {}
    for p in planned:
        if p.level:
            levels.setdefault(p.reading, set()).add(p.level)
    every = set().union(*levels.values()) if levels else set()
    scoped = set().union(*(v for k, v in levels.items() if k in _SCOPES)) if any(k in _SCOPES for k in levels) else set()
    for a in got:
        if a.loose and not any(p.level and _fits(a.reading, p.reading) for p in planned):
            continue
        if a.time and a.time not in times:
            return "time_moved"
        if a.value is not None:
            same = [p for p in values if _same_value(a, p)]
            if not same:
                return "number_moved"
            near = [p for p in same if _fits(a.reading, p.reading)]
            if not near:
                return "reading_moved"
            roled = [p for p in near if a.role is None or p.role is None or p.role == a.role]
            if not roled:
                return "role_moved"
            if a.time and not any(p.time in (None, a.time) for p in roled):
                return "time_moved"
        if a.level:
            reason = _verdict_reason(a, levels, scoped, every) if a.role == "verdict" else _rating_reason(a, planned, levels, every)
            if reason:
                return reason
    if hedged(planned_text) and not hedged(answer):
        return "hedge_dropped"
    return None


def _verdict_reason(a, levels, scoped, every):
    if a.reading in _SCOPES:
        allowed = levels.get(a.reading, set()) if a.reading != "overall" and a.reading in levels else (scoped or every)
    else:
        allowed = levels.get(a.reading, set()) | scoped
    if a.level in allowed:
        return None
    if a.negated:
        return "polarity"
    return "hedge_dropped" if a.level == "ok" and "mostly" in allowed else "verdict"


def _rating_reason(a, planned, levels, every):
    if a.reading is None:
        allowed = every
    else:
        allowed = set().union(*(v for k, v in levels.items() if k is not None and _fits(a.reading, k)), set())
    if a.level not in allowed:
        return "polarity" if a.negated else "rating_moved"
    own = [p for p in planned if p.level and p.reading is not None and _fits(a.reading, p.reading)]
    if a.rating in ("good", "excellent", "fair", "poor") and not a.negated:
        words = {p.rating for p in own if p.rating in ("good", "excellent", "fair", "poor") and p.level == a.level}
        if words and a.rating not in words:
            return "rating_moved"
    if a.role and a.role != "verdict" and own:
        roles = {p.role for p in own}
        if None not in roles and a.role not in roles:
            return "role_moved"
    return None
