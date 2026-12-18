"""Independent, synthetic measurements. Never read the user's database."""
import re
from dataclasses import dataclass

LAT = dict(ping=24, median=24, peak=148, jitter=6, loss=0, router=2)
LOAD = dict(LAT, spikes=4, busy_spikes=3)
BASE = ("conclusion", "evidence")
DIAG = (*BASE, "possible_causes", "impact", "next_checks", "confidence_note")
FOLLOW = ("conclusion", "evidence", "next_checks", "missing_evidence")


@dataclass(frozen=True)
class Case:
    question: str
    intent: str
    metrics: dict
    required_sections: tuple
    required_claim_patterns: tuple
    min_words: int
    max_words: int
    expected_evidence_sources: tuple = ("history",)
    forbidden_patterns: tuple = (r"\b(?:caused by|definitely|proves|guaranteed|certainly)\b", r"\{\{", r"don't have more")


def case(q, intent, metrics, sections, patterns, bounds, source="history"):
    return Case(q, intent, metrics, sections, patterns, *bounds, (source,))


CASES = [
    case("Hello", "greeting", {}, ("conclusion",), ("Theta",), (5, 32), "guide"),
    case("What is jitter?", "definition", {}, ("conclusion", "impact"), ("jitter", "delay"), (14, 70), "guide"),
    case("What is my current ping?", "simple_measurement", LAT, ("conclusion",), ("24 ms", "ping"), (5, 32)),
    case("Ping now?", "simple_measurement", {"ping": 8.5}, ("conclusion",), ("8.5 ms",), (4, 25)),
    case("Current internet ping?", "simple_measurement", {"ping": 230}, ("conclusion",), ("230 ms",), (4, 25)),
    case("Is my connection good for gaming?", "gaming", LAT, (*BASE, "impact", "next_checks"), ("gaming", "148 ms", "6 ms", "0%"), (42, 155)),
    case("Can I game?", "gaming", dict(LAT, loss=8), (*BASE, "impact"), ("gaming", "8%", "loss"), (30, 145)),
    case("How is my connection?", "status", LAT, (*BASE, "impact"), ("24 ms", "148 ms"), (26, 150)),
    case("How stable is it?", "status", dict(LAT, jitter=71), BASE, ("71 ms", "jitter"), (20, 145)),
    case("Explain the ping chart", "chart_explain", LAT, (*BASE, "impact"), ("148 ms", "24 ms"), (25, 150), "snapshot"),
    case("What does that spike mean?", "chart_explain", dict(median=21, peak=95), BASE, ("21 ms", "95 ms"), (20, 120), "snapshot"),
    case("Explain this chart in detail", "chart_explain", LAT, (*BASE, "impact", "next_checks"), ("148 ms", "24 ms"), (40, 180), "snapshot"),
    case("Compare ping to usual", "comparison", dict(median=37, usual=21), BASE, ("37 ms", "21 ms", "higher|above"), (14, 100)),
    case("Is ping lower?", "comparison", dict(median=10, usual=25), BASE, ("10 ms", "25 ms", "lower|below"), (14, 100)),
    case("Has delay changed?", "comparison", dict(median=25, usual=25), BASE, ("25 ms", "same|match|equal"), (14, 100)),
    case("Why is my internet slow?", "diagnosis", LOAD, DIAG, ("148 ms", "24 ms", "upload", "could be|may indicate|consistent with"), (55, 185)),
    case("Investigate the root cause in detail", "diagnosis", LOAD, DIAG, ("3", "4", "upload", "router"), (72, 225)),
    case("Why is this lagging?", "diagnosis", LAT, (*BASE, "impact", "next_checks", "missing_evidence"), ("148 ms", "24 ms"), (38, 180)),
    case("Troubleshoot my slow connection", "diagnosis", dict(LAT, loss=6), (*BASE, "next_checks"), ("6%", "loss"), (38, 180)),
    case("Explain the delay briefly", "diagnosis", LOAD, (*BASE, "next_checks"), ("148 ms", "upload"), (24, 85)),
    case("Tell me more", "followup", LOAD, FOLLOW, ("3", "4", "upload", "router"), (40, 180)),
    case("Can you elaborate?", "followup", LAT, FOLLOW, ("router", "2 ms"), (30, 155)),
    case("What else should I check?", "followup", dict(median=42, peak=86), FOLLOW, ("86 ms", "42 ms"), (25, 150)),
    case("What is my ping?", "simple_measurement", {}, ("conclusion", "next_checks"), ("reading|measurement",), (8, 60)),
    case("Why is it slow?", "diagnosis", {}, ("conclusion", "next_checks"), ("reading|measurement",), (8, 60)),
]


def check(c, out):
    text = out["answer"]
    assert c.min_words <= len(text.split()) <= c.max_words, text
    # These are semantic requirements. The answer itself has no section labels.
    from netcheck.agent import analyzers, evidence_planner, investigation_state
    bundle = evidence_planner.collect(c.intent, c.metrics, c.expected_evidence_sources[0])
    core, sections = analyzers.analyze(bundle, investigation_state.preference(c.question))
    assert all(sections.get(s) or (s in BASE and core) for s in c.required_sections), text
    assert all(fragment in text for fragment in sections.values())
    assert "What Theta measured" not in text and "What I'd check next" not in text
    assert set(out["evidence_sources"]) == set(c.expected_evidence_sources)
    for pattern in c.required_claim_patterns:
        assert re.search(pattern, text, re.I), (pattern, text)
    for pattern in c.forbidden_patterns:
        assert not re.search(pattern, text, re.I), text
    assert set(re.findall(r"\d+(?:\.\d+)?", text)) <= {str(v) for v in c.metrics.values()}, text
    for metric, value in c.metrics.items():
        if metric in ("loss", "jitter", "router") and re.search(rf"\b{metric}\b", text, re.I):
            unit = "%" if metric == "loss" else " ms"
            if str(value)+unit in text:
                assert re.search(rf"\b{metric}\b[^.\n]{{0,30}}{re.escape(str(value)+unit)}", text, re.I), text
    if "possible_causes" in sections:
        assert re.search("could be|may indicate|is consistent with", sections["possible_causes"], re.I)
