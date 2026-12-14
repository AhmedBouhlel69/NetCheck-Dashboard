"""Interpret typed chart observations. Values, comparisons and ratings come from NetCheck."""
import re
from dataclasses import dataclass, replace
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat


class Metric(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9]{0,31}$")
    name: str = Field(max_length=100)
    value: FiniteFloat | None = None
    median: FiniteFloat | None = None
    count: int | None = Field(default=None, ge=0)
    reference: FiniteFloat | None = None
    share: FiniteFloat | None = None
    flat: bool = False
    paired: bool = False
    level: Literal["good", "fair", "poor"] | None = None


@dataclass(frozen=True)
class Response:
    text: str
    grade: str = ""
    basis: str = ""
    direct: bool = False

    def accepts(self, answer, stated):
        if stated != ({self.grade} if self.grade else set()):
            return False
        if re.search(r"\b(?:ideal|perfect|stable|healthy|safe|abnormal|normal|dangerous|congested|unreliable|"
                     r"overloaded|broken|unusable|fine|acceptable|outages?|failure|guaranteed)\b", answer, re.I):
            return False
        if self.grade and re.search(r"\b(?:not|isn't|wasn't|aren't|isn’t|wasn’t)\b", answer, re.I):
            return False
        # Require the main subject and preserve all directional comparisons.
        lower = answer.lower()
        if len(answer) > 205 or "this app" in lower or "this system" in lower:
            return False
        # A numeric comparison cannot be expanded into a performance verdict.
        if not self.grade:
            if re.search(r"\b(?:better|worse|suggests?|congest\w*|both|only|without|no|cannot|none|didn't|failed|high|low|most|every|all)\b", lower):
                return False
            required = set(re.findall(r"[a-z]{4,}", self.text.lower())) - {"with", "what", "that", "this", "your", "from"}
            if len(required.intersection(re.findall(r"[a-z]{4,}", lower))) < .70 * len(required):
                return False
        for word in ("median", "jitter", "loss", "signal", "upload", "download", "forecast", "router", "ping"):
            if word in self.text.lower() and word not in lower:
                return False
        for word in ("above", "below", "higher", "lower"):
            if (word in self.text.lower()) != (word in lower):
                return False
        return True


def insight(text):
    # Exact comparisons, caveats and statements about missing data are already
    # complete. Do not let a paraphrase change their polarity or the numbers.
    literal = re.search(r"\d|\b(?:no|not|only|twice|half|grade|cannot|most|every|alone|doesn.t|can.t|untracked)\b", text, re.I)
    return Response(text, direct=bool(literal))


# Match the connection, live and mobile tiles. A peak is never graded as a median.
_LIMITS = {
    "ping": (80, 200, "ms"), "router ping": (20, 100, "ms"),
    "jitter": (30, 60, "ms"), "packet loss": (1, 10, "%"),
    "signal quality": (13, 0, "dB"), "5G pairing": (80, 50, "%"),
}


def rate(kind, value, label):
    if value is None:
        return insight("There is no usable reading for that metric in this snapshot.")
    good, fair, unit = _LIMITS[kind]
    high = good > fair
    if high:
        grade = "good" if value >= good else "fair" if value >= fair else "poor"
    else:
        grade = "good" if value <= good else "fair" if value <= fair else "poor"
    mark = f"{good}{'' if unit == '%' else ' '}{unit}"
    limit = "at least " if high else "at most "
    basis = f"The good range for {kind} is {limit}{mark}."
    if grade != "good":
        difference = round(abs(value - good), 2)
        if difference:
            gap = f"{difference:g} " + ("percentage points" if unit == "%" else unit)
            basis += f" This reading was {gap} {'below' if high else 'above'} that cutoff."
    return Response(f"Your {label} was {grade}.", grade, basis)


def relative(subject, value, typical, against="the median"):
    if typical is None or value is None:
        return insight(f"There’s no baseline here for judging {subject.lower()}.")
    relation = "above" if value > typical else "below" if value < typical else "equal to"
    return insight(f"{subject} was {relation} {against}.")


def series(m, subject, *, low=False, caution=""):
    if m.count == 1:
        return insight(f"There’s only one {subject} reading. It can’t establish a pattern.")
    if m.flat:
        return insight(f"The recorded {subject} stayed the same across the selected period.")
    if m.median is None or m.value is None:
        return insight(caution or f"There is no comparison reading for {subject} here.")
    end = "low" if low else "peak"
    if m.median == m.value:
        result = f"The {subject} {end} matched its median."
    elif m.median == 0:
        result = f"The median {subject} was zero, with activity in part of the period."
    elif not low and m.value >= 2 * m.median:
        result = f"The {subject} peak was at least twice the median."
    else:
        result = f"The {subject} {end} was {'below' if low else 'above'} the median."
    return insight(" ".join(filter(None, [result, caution])))


_LATENCY = {"lmLat", "latChart", "cnChart"}
_USAGE = {"lmTput", "tpChart", "rlLive", "trLive", "devChart"}
_SHARES = {"share", "rlShare", "tfDevs", "tfSvcs", "tfCats"}
_RANKS = {"tfTopDev", "hmDev", "tfTopApps", "hmApps"}
_ROUTER = {"rhChart", "rtMs", "rtLoad", "rtMem"}


def evaluate(m):
    """Return a grounded answer, or explain which comparison is missing."""
    chart, name, v = m.id, m.name.lower(), m.value
    if m.paired:
        if chart in _LATENCY:
            if m.count == 1:
                return insight("Only one ping and download reading matched. That's too little to establish a relationship.")
            relation = relative("Download at the highest matched ping", v, m.median, "its median").text
            return insight(relation + " The timing alone cannot explain the lag.")
        if chart == "relDays":
            return insight("Wi-Fi interruptions and slow periods can add to the incident count while internet uptime stays high.")
        if chart == "hmHero":
            return insight("The latest check is a snapshot. The uptime reading covers the monitored parts of the past day.")
        if chart == "tfDaily":
            return insight("The busiest day is part of the total shown for the selected period.")
        return insight("These router readings share a timestamp. Compare them with their own medians before attributing a slowdown.")
    if chart in _LATENCY:
        if "loss" in name:
            return insight("No packet loss was recorded in these readings." if v == 0 else
                          "At least one interval had unanswered pings. Peak loss alone can’t tell you the overall loss rate.")
        if m.count == 1:
            return insight("This is a single ping. More replies are needed to rate typical latency.")
        router = name == "router"
        return rate("router ping" if router else "ping", m.median,
                    "median router ping" if router else "median internet ping")
    if chart == "hmHero":
        kind = "router ping" if "router" in name else name
        if kind in _LIMITS:
            return rate(kind, v, "latest " + kind)
    if chart in _USAGE:
        return series(m, name.replace("pc ", "PC "), caution="This shows usage, so it can’t tell you the line’s speed limit.")
    if chart in {"mobNow", "mobChart"}:
        if "paired" in name:
            return rate("5G pairing", v, "5G pairing rate")
        band = "5G" if "5g" in name else "4G"
        if chart == "mobNow" and v is not None and v >= 20:
            return Response(f"Your current {band} signal quality was excellent.", "excellent",
                            "NetCheck gives the top signal rating at 20 dB and above.")
        label = ("median " if chart == "mobChart" and m.count != 1 else "observed ") + band + " signal quality"
        return rate("signal quality", m.median if chart == "mobChart" else v, label)
    if chart == "mobCompare":
        return rate("ping", m.median, "median ping in this radio state")
    if chart in _ROUTER:
        if chart == "rtMem":
            return series(m, "free memory", low=True, caution="A low point alone cannot establish memory pressure.")
        if chart == "rtLoad":
            return series(m, "router load", caution="Router load is a count of work. Compare it with response times.")
        return series(m, "router response time", caution="This measures how quickly the router answered NetCheck.")
    if chart == "rtHealth":
        if m.level:
            return Response(f"Your router health was {m.level}.", m.level,
                            "The router health rating accounts for weak individual checks as well as the overall score.")
        return insight("The check count shows how many tests passed. Inspect the remaining checks to see what needs attention.")
    if chart in {"hmRadios", "rtRadios"}:
        return insight("Channel width describes the space available to Wi-Fi. Judging the connection also needs signal and traffic readings.")
    if chart == "fcChart":
        forecast = name == "forecast"
        return series(m, "forecast usage" if forecast else "recorded hourly usage",
                      caution="The forecast is an estimate of future traffic." if forecast else "These are measured hours.")
    if chart == "hourChart":
        if "percentile" in name:
            return insight("This hour had the lowest upper-end delay. Check packet loss before choosing it for calls.")
        return rate("ping", v, "lowest hourly median ping")
    if chart == "hmToday":
        if "devices" in name:
            return insight("The online count tells you how many devices are connected. It cannot show which ones are busy.")
        return Response("This is usage since midnight. To judge whether it’s high, compare it with a typical day or your data allowance.", direct=True)
    if chart in _RANKS:
        if "app" in chart.lower():
            return insight("The ranking counts connected devices per app. A widely used app may still transfer little data.")
        return insight("These devices are ranked by current download rate. A high rate alone doesn’t show congestion.")
    if chart in _SHARES or chart == "tfFlow":
        if m.share is None:
            return insight("The total covers traffic NetCheck could attribute. Untracked traffic can make the router total larger.")
        if m.share > .5:
            return insight("This entry accounts for more than half of the tracked traffic. Its share alone doesn’t show a slowdown.")
        return insight("This entry accounts for half or less of the tracked traffic. Its share measures usage, not connection quality.")
    if chart in {"drivers", "anDrivers"}:
        return insight("This factor accounts for most of the estimate, but it cannot establish the cause." if m.share and m.share > .5 else
                      "The bar shows how much this factor contributed to the estimate. You need the underlying readings to establish a cause.")
    if chart == "scatter":
        if m.reference is None:
            return insight("There aren’t enough pairs at different traffic levels to compare busy and quiet periods.")
        return relative("Median ping during busy periods", v, m.reference, "the quiet-period median")
    if chart == "heatmap":
        if name == "recorded hours":
            return insight("Every hour has a reading." if v == m.count else "Some hours lack readings. Blank cells do not mean zero usage.")
        return series(m, "hourly usage", caution="A single busy hour does not establish a daily pattern.")
    if chart in {"tfDaily", "relDays"}:
        if "busiest" in name:
            return series(m, "daily incident count" if chart == "relDays" else "daily usage")
        if chart == "relDays":
            if v == 0:
                return insight("No incidents started on the recorded days.")
            if m.reference is not None and m.reference < v:
                return insight("Some days had multiple incidents. A count alone can’t tell you how long the interruptions lasted.")
            return insight("Incident counts include slow periods and Wi-Fi problems. They do not measure time offline.")
        return insight("This is the total for the recorded days. The busiest day shows how concentrated that usage was.")
    if chart == "stHero":
        if name in {"ping", "jitter"}:
            return rate(name, v, "speed test " + name)
        if m.reference is None:
            return insight("There are no earlier tests here to judge this speed against. Compare it with your plan’s advertised rate.")
        return relative("Your latest " + name + " speed", v, m.reference, "the median of your other tests")
    if chart == "stChart":
        return series(m, name + " speed", caution="The median represents typical test performance better than the fastest test.")
    if chart in {"audBody", "audTrend"}:
        if "incident" in name:
            return insight("This counts recorded incidents. Check their duration and how much of the week was monitored.")
        if v is not None:
            letter = next((g for lim, g in [(90, "A"), (80, "B"), (70, "C"), (60, "D")] if v >= lim), "F")
            subject = "The previous week" if "previous" in name else "The selected week"
            result = f"{subject} earned a grade of {letter}."
            if m.reference is not None:
                result += " " + relative("The score", v, m.reference, "the previous week’s score").text
            return insight(result)
    if chart == "audSecKpi":
        if name == "no data":
            return insight("Targets without readings cannot be counted as passed or failed.")
        if name == "met" and v == m.count:
            return insight("Every target was met this week.")
        return insight("Some targets were missed. Start with those results." if m.reference else
                      "No target was marked as missed. Check for close results or missing measurements.")
    if chart == "audSecHours":
        return rate("ping", m.median, name + " hourly ping")
    if chart == "audSecCap":
        return insight("Usage and peak demand describe how much you transferred. Rating them needs a data allowance or a tested speed limit.")
    if chart == "pingTbl":
        if v == 100:
            return insight("No replies came back from this destination during the test. Check the other destinations before judging the whole link.")
        return rate("packet loss", v, "packet loss to this destination")
    return None


_HELP = re.compile(r"\b(?:next|what (?:can|should) I do|should I check|recommend\w*|how (?:do|can) I|advice|tips?|fix)\b", re.I)
_REASON = re.compile(r"\b(?:why|how come|caus\w*|reason|what makes|based on)\b", re.I)
_LOOKUP = re.compile(r"\b(?:when|what time|how (?:high|low|much|many|fast)|which (?:hour|day|device|app)|who|exact\w*)\b", re.I)
_DEFINITION = re.compile(r"\b(?:define|what (?:is|does) (?:a |the )?(?:jitter|latency|ping|packet loss|throughput|median|forecast|load|signal quality)\b)", re.I)


def compare(a, b):
    """Compare like with like only. Unmatched peaks do not establish timing."""
    if a.id != b.id or a.paired or b.paired:
        return None
    if a.id in _LATENCY and "Peak loss" not in (a.name, b.name):
        if {a.name,b.name} == {"Internet","Router"}:
            return relative("Median internet ping", a.median if a.name == "Internet" else b.median,
                            b.median if a.name == "Internet" else a.median, "median router ping")
    if a.id in {"mobNow", "mobChart"} and {a.name, b.name} == {"4G", "5G"}:
        five, four = (a, b) if a.name == "5G" else (b, a)
        if a.id == "mobChart":
            return relative("Median 5G signal quality", five.median, four.median, "the 4G median")
        return relative("5G signal quality", five.value, four.value, "4G signal quality")
    if a.id in _RANKS | _SHARES | _USAGE | {"stChart", "fcChart", "devChart"}:
        if a.id == "fcChart":
            return relative("Forecast peak usage", a.value if a.name == "Forecast" else b.value,
                            b.value if a.name == "Forecast" else a.value, "the measured peak")
        if a.id in _RANKS | _SHARES:
            return relative("The first entry", a.value, b.value, "the second")
        labels = {"Download", "Upload", "PC download", "PC upload", "Network download"}
        if a.name in labels and b.name in labels:
            return relative(f"Median {a.name}", a.median, b.median, f"median {b.name}")
    if a.id == "stHero" and {a.name, b.name} == {"Download", "Upload"}:
        return relative("Download speed", a.value if a.name == "Download" else b.value,
                        b.value if a.name == "Download" else a.value, "upload speed")
    if a.id == "pingTbl":
        return relative("Packet loss at the first destination", a.value, b.value, "the second")
    return None


def assess(req, indexes):
    note = req.notes[indexes[0]]
    m = note.metric
    if not m or m.id == "relTiles":
        return None
    q = req.question
    if re.search(r"\b(?:when|what time)\b", q, re.I) and m.count and not m.paired and m.median is not None:
        if m.count == 1:
            return Response("There is just one reading, so there is no separate peak to time.", direct=True)
        if m.flat:
            return Response("The reading stayed the same, so there was no distinct peak time.", direct=True)
        if m.id in _LATENCY | _USAGE | _ROUTER | {"stChart", "fcChart", "hourChart", "mobChart"}:
            return Response(req.facts[indexes[0]], direct=True)
    if _HELP.search(q) and note.check:
        return Response(note.check, direct=True)
    if _DEFINITION.search(q):
        definitions = {
            "jitter": "Jitter is how much the delay changes between replies. Lower jitter helps calls sound smoother.",
            "packet loss": "Packet loss is the share of probes that got no reply.",
            "median": "The median is the middle reading when you sort the values. A single spike usually has little effect on it.",
            "throughput": "Throughput is the rate at which data actually moved during this reading.",
            "forecast": "A forecast estimates future usage from past data. Check it against measured usage after that hour passes.",
            "signal quality": "Signal quality compares the useful signal with interference and noise. A higher reading is clearer.",
            "load": "Router load counts work running or waiting on the router. Compare it with this router’s usual level.",
        }
        text = next((v for k,v in definitions.items() if k in q.lower()), "Ping measures the round-trip delay for a reply. Lower values mean less waiting.")
        return Response(text, direct=True)
    if m.id == "fcChart" and re.search(r"accur|trust|certain|reliab", q, re.I):
        return Response("The measured and forecast bars cover different hours. To judge accuracy, compare a past forecast with what happened in that same hour.", direct=True)
    result = evaluate(m)
    if not result:
        return None
    if re.search(r"\b(?:what does (?:that|this|it) mean|explain (?:that|this|it)|tell me more|in plain (?:english|words)|elaborate)\b", q, re.I):
        if result.grade:
            effects = {"jitter": "Uneven delays can make voice or video calls choppy.",
                       "signal": "A higher reading means the mobile signal is clearer relative to interference.",
                       "packet loss": "Unanswered packets can interrupt calls even when ping looks fine.",
                       "router ping": "This covers just the trip between your device and the router.",
                       "ping": "This measures the wait for a reply. The median describes a typical reply, while a peak is the longest delay."}
            effect = next((v for k,v in effects.items() if k in result.text.lower()), note.check)
            return Response(" ".join(filter(None, (effect, result.basis))), direct=True)
        return Response(note.check or result.text, direct=True)
    if _REASON.search(q):
        if result.basis and not re.search(r"\b(?:caus\w*|spike|drop|sudden\w*)\b", q, re.I):
            return Response(result.text + " " + result.basis, direct=True)
        if m.id in _LATENCY | _ROUTER | _USAGE | {"mobChart", "stChart", "relDays", "mobNow", "stHero"}:
            return Response("These readings alone can’t establish a cause. " + note.check, direct=True)
        return Response(result.text + " " + note.check, direct=True)
    if len(indexes) > 1 and not m.paired:
        other = req.notes[indexes[1]].metric
        if other:
            comparison = compare(m, other)
            if comparison:
                return comparison
            if not other.paired and (second := evaluate(other)) and result.text != second.text:
                return Response(result.text + " " + second.text, direct=True)
    # Keep the first turn brief. A follow-up can then explain the cutoff or
    # offer the relevant next check without repeating the entire evidence card.
    if not q:
        return replace(result, basis="")
    if req.history and indexes == req.history[-1].sources and not result.basis and note.check:
        if not _LOOKUP.search(q) and note.check not in result.text:
            return replace(result, basis=note.check)
    return result
