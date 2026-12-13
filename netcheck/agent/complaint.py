"""Complaint packs: what to send the mobile provider, prepared from NetCheck's own measurements and never sent.

A pack has four parts, all plain text built by code (no model):
    evidence summary        the period's key measurements, from the weekly audit's KPIs
    incident report         every incident, its measured cause, and whether it counts against the provider
    formal complaint        a letter to fill in and send yourself
    support message         a short version for a chat or a hotline form

Only incidents the measurements place outside the home count against the provider: the mobile link (4G fallback,
5G cell switching, weak 5G signal) and "not explained" while the router's own readings covered it. Wi-Fi, this PC,
router restarts, router overload and a busy network are listed as not claimed, with the reason. A complaint that
claims its own Wi-Fi drops is easy to dismiss.

NetCheck stores no contract: promised speeds, availability, tariff and customer number are left as [missing: ...]
for you to fill in. The audit's targets are NetCheck's own, not the contract's, and the pack says so.

    python -m netcheck.agent.complaint                    the last 14 days, printed
    python -m netcheck.agent.complaint --days 30 --out data/complaints
    python -m netcheck.agent.complaint --week 2026-W50
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
import threading
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Any

from .. import audit
from ..history import History
from ..identify import DATA_DIR
from .engine import Engine

DB = DATA_DIR / "netcheck.db"

# Which side of the line each cause falls on.
PROVIDER_CAUSES = {
    "lte_fallback": "the 5G connection dropped and the link fell back to 4G",
    "cell_switching": "the connection kept switching between 5G cells",
    "weak_signal": "the 5G signal was weak",
    "not_explained": "nothing measured in the home explains it (router, Wi-Fi and signal readings showed no cause)",
}
HOME_CAUSES = {
    "wifi_link": "the Wi-Fi link between this PC and the router",
    "pc_side": "this PC itself",
    "router_restart": "a router restart",
    "router_overload": "the router was overloaded",
    "busy_network": "the home connection was busy with its own traffic",
}
KIND_WORDS = {"down": "internet down", "degraded": "bad connection", "wifi": "PC lost the router"}
MISSING = "[missing: {}]"
CONTRACT_FIELDS = ("customer number", "tariff name", "promised download speed", "promised upload speed",
                   "promised availability", "address where the router is used")
SUMMARY_KPIS = ("availability", "outages", "mttr", "longest_outage", "degraded", "latency_p50", "latency_p95", "loss",
                "endc", "nr_sinr", "nr_drops", "coverage")


class _ReadOnlyHistory:
    """The slice of history.History the audit needs, over a read-only connection: building a pack writes nothing."""

    def __init__(self, path: Path):
        self.path = path
        self.db = sqlite3.connect(f"file:{Path(path).as_posix()}?mode=ro", uri=True, check_same_thread=False)
        self.lock = threading.Lock()

    # History's own readers, unchanged: they only need .db and .lock.
    get = History.get
    get_settings = History.get_settings

    def put(self, k: str, v) -> None:
        raise PermissionError("complaint packs never write settings")


def _audit(hist: _ReadOnlyHistory) -> audit.Audit:
    a = audit.Audit.__new__(audit.Audit)  # skip __init__: it creates a table
    a.h = hist
    return a


def _when(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%a %d %b %Y %H:%M")


def _dur(seconds: float) -> str:
    seconds = max(0, round(seconds))
    if seconds < 60:
        return f"{seconds} s"
    if seconds < 3600:
        return f"{seconds // 60} min {seconds % 60:02d} s"
    return f"{seconds // 3600} h {seconds % 3600 // 60:02d} min"


def _n(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


def _amounts(p: dict) -> str:
    """'X without internet and Y with a connection too poor to use', leaving out a zero part."""
    parts = [f"{_dur(p['claimed_down_s'])} without internet" if p["claimed_down_s"] else "",
             f"{_dur(p['claimed_degraded_s'])} with a connection too poor to use" if p["claimed_degraded_s"] else ""]
    return " and ".join(x for x in parts if x) or "no measurable time"


def classify(incident: dict, verdict: dict) -> tuple[bool, str]:
    """(claimed against the provider, why), from the incident kind and the rules' verdict."""
    cause, confidence = verdict.get("cause"), verdict.get("confidence")
    if incident.get("kind") == "wifi":
        return False, "this PC lost its link to the router; the internet itself was not measured as down"
    if cause in HOME_CAUSES:
        return False, f"measured cause in the home: {HOME_CAUSES[cause]}"
    if cause == "not_explained" and confidence == "undetermined":
        return False, "not enough router and signal readings to rule out the home side"
    if cause in PROVIDER_CAUSES:
        return True, PROVIDER_CAUSES[cause]
    return False, "no cause established"


def incidents_with_verdicts(db: Path, a: float, b: float, engine: Engine | None = None) -> list[dict]:
    """Every incident overlapping [a, b) with the rules' verdict (computed read-only, nothing saved)."""
    with closing(sqlite3.connect(f"file:{Path(db).as_posix()}?mode=ro", uri=True)) as c:
        rows = c.execute("SELECT id, start, end, kind, worst_rtt, max_loss FROM incidents "
                         "WHERE start < ? AND COALESCE(end, ?) > ? ORDER BY start", (b, time.time(), a)).fetchall()
    engine = engine or Engine(db, state_path=None)
    out = []
    for iid, start, end, kind, worst_rtt, max_loss in rows:
        state = engine.start(int(iid), persist=False)
        verdict = state.get("verdict") or {}
        inc = {"id": iid, "start": start, "end": end, "kind": kind, "worst_rtt": worst_rtt, "max_loss": max_loss,
               "duration_s": (end or time.time()) - start, "ongoing": end is None,
               "cause": verdict.get("cause"), "confidence": verdict.get("confidence"),
               "measured": (verdict.get("support_reasons") or [None])[0]}
        inc["claimed"], inc["why"] = classify(inc, verdict)
        out.append(inc)
    return out


def build(db: Path = DB, a: float | None = None, b: float | None = None, label: str | None = None,
          engine: Engine | None = None) -> dict[str, Any]:
    """Compute the pack's facts for [a, b). Everything numeric comes from the audit or the incident log."""
    b = b or time.time()
    a = a or b - 14 * 86400
    hist = _ReadOnlyHistory(db)
    try:
        aud = _audit(hist)
        report = audit.Audit._strip(aud.compute(a, b))
    finally:
        hist.db.close()
    incs = incidents_with_verdicts(db, a, b, engine)
    claimed = [i for i in incs if i["claimed"]]
    return {"label": label or f"{_when(a)} to {_when(min(b, time.time()))}", "start": a, "end": b,
            "generated": time.time(), "kpis": {k["key"]: k for k in report["kpis"]}, "info": report["info"],
            "incidents": incs, "claimed": claimed,
            "claimed_down_s": sum(i["duration_s"] for i in claimed if i["kind"] == "down"),
            "claimed_degraded_s": sum(i["duration_s"] for i in claimed if i["kind"] == "degraded")}


# ---------------------------------------------------------------- the four documents
def _kpi_line(k: dict) -> str:
    if k["value"] is None:
        return f"- {k['label']}: no data"
    value = audit.fmt(k["value"], k["unit"])
    status = {"pass": "meets", "warn": "just misses", "fail": "misses"}.get(k["status"], "")
    target = f"{audit.fmt(k['target'], k['unit'])}" if k["weight"] else ""
    return f"- {k['label']}: {value}" + (f" ({status} NetCheck's target of {target})" if status and target else "")


def evidence_summary(p: dict) -> str:
    k, info = p["kpis"], p["info"]
    lines = [f"EVIDENCE SUMMARY: {p['label']}", "",
             f"Measured by NetCheck on this PC every 30 seconds (pings to 1.1.1.1 and 8.8.8.8, an HTTPS check, and the "
             f"router's own 4G/5G radio and health readings). Monitoring covered "
             f"{audit.fmt(k['coverage']['value'], '%') if k['coverage']['value'] is not None else 'an unknown share'} "
             f"of the period.", "",
             "Key measurements:"]
    lines += [_kpi_line(k[key]) for key in SUMMARY_KPIS if key in k]
    if info.get("speedtests"):
        lines.append(f"- Speed tests: {info['speedtests']}, median {info['speed_down_p50']:.1f} Mb/s down, "
                     f"{info['speed_up_p50']:.1f} Mb/s up")
    lines += ["", "The targets above are NetCheck's own defaults, not the contract's. Contract values to compare with:"]
    lines += [f"- {field}: {MISSING.format(field)}" for field in CONTRACT_FIELDS if field.startswith("promised")]
    n_claimed = len(p["claimed"])
    lines += ["", f"Incidents: {len(p['incidents'])} recorded, {n_claimed} placed outside the home by the measurements "
                  f"({_amounts(p)}). "
                  f"The rest are listed in the incident report with the reason they are not claimed."]
    return "\n".join(lines)


def incident_report(p: dict) -> str:
    lines = [f"INCIDENT REPORT: {p['label']}", ""]
    if not p["incidents"]:
        return "\n".join(lines + ["No incidents were recorded in this period."])
    for i in p["incidents"]:
        mark = "CLAIMED" if i["claimed"] else "not claimed"
        extra = []
        if i["max_loss"]:
            extra.append(f"up to {i['max_loss']:.0f}% packet loss")
        if i["worst_rtt"]:
            extra.append(f"latency up to {i['worst_rtt']:.0f} ms")
        lines.append(f"#{i['id']}  {_when(i['start'])}, {_dur(i['duration_s'])}{' (still ongoing)' if i['ongoing'] else ''}, "
                     f"{KIND_WORDS.get(i['kind'], i['kind'])}{': ' + ', '.join(extra) if extra else ''}")
        lines.append(f"    {mark}: {i['why']}" + (f" (certainty: {i['confidence']})" if i["confidence"] else ""))
        if i["measured"]:
            lines.append(f"    measured: {i['measured']}")
    return "\n".join(lines)


def formal_complaint(p: dict) -> str:
    claimed = p["claimed"]
    k = p["kpis"]
    radio = sorted({i["cause"] for i in claimed} & {"lte_fallback", "cell_switching", "weak_signal"})
    lines = [MISSING.format("your name"), MISSING.format("address where the router is used"),
             f"Customer number: {MISSING.format('customer number')}", f"Tariff: {MISSING.format('tariff name')}", "",
             f"Date: {datetime.now():%d %B %Y}", "",
             f"Subject: Repeated connection failures, {p['label']}", "", "Dear Sir or Madam,", ""]
    if not claimed:
        lines += ["[NetCheck found no incident in this period that the measurements place outside the home. "
                  "A complaint is not supported by this data.]"]
        return "\n".join(lines)
    avail = k["availability"]["value"]
    lines += [f"I am writing about the mobile internet service at the address above. Between {_when(p['start'])} and "
              f"{_when(min(p['end'], p['generated']))} I recorded {_n(len(claimed), 'incident')} in which the "
              f"connection failed or degraded while my own equipment's readings showed no fault: in total "
              f"{_amounts(p)}.", ""]
    if avail is not None:
        lines += [f"Measured availability over the period was {audit.fmt(avail, '%')}, against "
                  f"{MISSING.format('promised availability')} in my contract. Median latency was "
                  f"{audit.fmt(k['latency_p50']['value'], 'ms')} and average packet loss "
                  f"{audit.fmt(k['loss']['value'], '%')}.", ""]
    if radio:
        what = {"lte_fallback": "the 5G connection repeatedly dropped back to 4G",
                "cell_switching": "the connection kept switching between 5G cells",
                "weak_signal": "the 5G signal quality was poor"}
        lines += ["The router's own radio readings show that " + "; ".join(what[c] for c in radio) + ".", ""]
        if k["endc"]["value"] is not None:
            lines += [f"The 5G connection was attached in {audit.fmt(k['endc']['value'], '%')} of readings.", ""]
    coverage = k["coverage"]["value"]
    lines += ["I measure the connection every 30 seconds with monitoring software on my computer"
              + (f", which was running for {audit.fmt(coverage, '%')} of this period; failures while it was off are "
                 "not counted" if coverage is not None and coverage < 95 else "") + ". "
              "For each incident I checked my Wi-Fi, computer and router readings: the attached incident report gives "
              "the time, length and measured cause of every one, including those I am not claiming because the cause "
              "was in my home.", "",
              "I ask you to:",
              "1. check the mobile network serving my address (cell load, coverage and the 5G layer), and tell me what "
              "you found;",
              "2. restore the service to the level in my contract; and",
              f"3. credit my bill for the time without a usable service, as my contract provides "
              f"{MISSING.format('credit or compensation clause')}.", "",
              "Please reply in writing within 14 days.", "", "Yours faithfully,", MISSING.format("your name"), "",
              "Attachments: evidence summary, incident report (prepared with NetCheck)."]
    return "\n".join(lines)


def support_message(p: dict) -> str:
    claimed = p["claimed"]
    if not claimed:
        return ("NetCheck found no incident in this period that points outside the home, so there is nothing to "
                "report to the provider.")
    radio = [i for i in claimed if i["cause"] in ("lte_fallback", "cell_switching", "weak_signal")]
    worst = max(claimed, key=lambda i: i["duration_s"])
    text = (f"Hello, my mobile internet ({MISSING.format('customer number')}) failed or degraded "
            f"{_n(len(claimed), 'time')} between {datetime.fromtimestamp(p['start']):%d %b} and "
            f"{datetime.fromtimestamp(min(p['end'], p['generated'])):%d %b}: {_amounts(p)}"
            + (f" in total, the longest {_dur(worst['duration_s'])} of {KIND_WORDS.get(worst['kind'], worst['kind'])}"
               if len(claimed) > 1 else "") + f" on {_when(worst['start'])}. "
            f"My router, Wi-Fi and PC readings showed no fault {'each time' if len(claimed) > 1 else 'then'}")
    where = f"in {len(radio)} of them" if len(claimed) > 1 else "at the time"
    text += (f", and the router's radio readings show a 5G problem (drops, cell switching or a weak signal) {where}."
             if radio else ".")
    return text + " Could you check the network at my address? I have a detailed log if needed."


def documents(p: dict) -> dict[str, str]:
    return {"evidence_summary.txt": evidence_summary(p), "incident_report.txt": incident_report(p),
            "formal_complaint.txt": formal_complaint(p), "support_message.txt": support_message(p)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m netcheck.agent.complaint", description=__doc__.split("\n\n")[0])
    ap.add_argument("--days", type=float, default=14, help="the last N days (default 14)")
    ap.add_argument("--week", help="an ISO week instead, e.g. 2026-W50")
    ap.add_argument("--db", type=Path, default=DB)
    ap.add_argument("--out", type=Path, help="write the four documents into this folder instead of printing them")
    args = ap.parse_args(argv)
    if args.week:
        a, b, _ = audit.week_bounds(args.week)
        label = f"week {args.week}"
    else:
        b = time.time()
        a, label = b - args.days * 86400, None
    pack = build(args.db, a, b, label)
    docs = documents(pack)
    if args.out:
        folder = args.out / datetime.fromtimestamp(pack["generated"]).strftime("%Y-%m-%d_%H%M")
        folder.mkdir(parents=True, exist_ok=True)
        for name, text in docs.items():
            (folder / name).write_text(text + "\n", encoding="utf-8")
        print(f"Wrote {len(docs)} documents to {folder} (nothing was sent).")
    else:
        for name, text in docs.items():
            print(f"===== {name} =====\n{text}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
