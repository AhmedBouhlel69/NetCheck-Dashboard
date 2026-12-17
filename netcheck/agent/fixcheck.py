"""Optimize evidence: what history backs each finding, and whether an applied fix helped.

Two read-only questions, answered from NetCheck's history with numbers Python computes:

    evidence for a finding   the measurements and investigated incidents behind an Optimize finding over recent days
                             (the "router" finding links to incidents the rules blamed on the router, and so on)
    before and after a fix   the metrics that fix should move, in a window before it was applied and one after,
                             with a verdict per metric: better, worse, no clear change, or not enough data

A before/after comparison is not an experiment: the mobile network's load changes by hour and day too. So a change
only counts when it is larger than both a relative and an absolute threshold, each side needs enough watched time,
and the result names other fixes applied inside the window, since they blur which change did what.

    python -m netcheck.agent.fixcheck                       every applied fix in data/optimizations.json
    python -m netcheck.agent.fixcheck --finding wifi        the evidence behind one Optimize finding
    python -m netcheck.agent.fixcheck --action wifi --at "2026-12-06 12:00"   a what-if, for any time
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import statistics
import sys
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from ..identify import DATA_DIR

DB = DATA_DIR / "netcheck.db"
APPLIED_FILE = DATA_DIR / "optimizations.json"
WINDOW_S = 72 * 3600        # compare up to three days on each side
SETTLE_S = 10 * 60          # skip the first minutes after a fix (adapter restarts, DNS caches, reconnects)
MIN_WATCHED_S = 2 * 3600    # each side needs this much time with NetCheck sampling
SAMPLE_S = 30
MIN_EVENTS = 3              # incident rates: the busier side needs at least this many, or the change is noise
BUSY_BPS = 2_000_000 / 8    # "the link was busy": download above 2 Mb/s in that 30 s sample

# key: (label, unit, better, relative change that counts, absolute change that counts, minimum samples)
METRICS = {
    "latency_p50": ("Latency, median", "ms", "low", 0.15, 5, 60),
    "latency_p95": ("Latency, 95th percentile", "ms", "low", 0.15, 15, 60),
    "jitter": ("Jitter, average", "ms", "low", 0.20, 3, 60),
    "loss": ("Packet loss, average", "%", "low", 0.30, 0.5, 60),
    "wifi_p95": ("Wi-Fi hop to the router, 95th percentile", "ms", "low", 0.20, 3, 60),
    "busy_latency_p95": ("Latency while the link was busy, 95th percentile", "ms", "low", 0.15, 20, 20),
    "wifi_incidents_per_day": ("PC lost the router, per watched day", "/day", "low", 0.30, 0.5, 0),
    "outages_per_day": ("Internet down, per watched day", "/day", "low", 0.30, 0.5, 0),
    "speed_down": ("Speed test download, median", "Mb/s", "high", 0.15, 1.0, 2),
    "speed_up": ("Speed test upload, median", "Mb/s", "high", 0.15, 0.5, 2),
    "load_down_ms": ("Ping during a download test, median", "ms", "low", 0.20, 20, 2),
    "load_up_ms": ("Ping during an upload test, median", "ms", "low", 0.20, 20, 2),
    "router_api_p95": ("Router response time, 95th percentile", "ms", "low", 0.25, 50, 30),
    "router_fail": ("Failed router reads", "%", "low", 0.30, 1.0, 30),
    "wan_mb_per_day": ("Mobile data used, per day", "MB/day", "low", 0.20, 50, 0),
    "endc": ("5G leg attached", "%", "high", 0.05, 5, 60),
    "nr_sinr": ("5G signal quality (SINR), median", "dB", "high", 0.0, 2, 60),
}

# Optimize's fixes (action ids from optimize.apply) and the metrics each should move.
ACTION_METRICS = {
    "metered": ["wan_mb_per_day"],
    "dns": [],
    "mtu": ["loss", "speed_down", "speed_up", "latency_p50"],
    "tcp": ["speed_down", "speed_up"],
    "wifi": ["wifi_p95", "wifi_incidents_per_day", "jitter"],
    "do_cap": ["busy_latency_p95", "wan_mb_per_day"],
    "upload_cap": ["load_up_ms", "busy_latency_p95", "speed_up"],
    "reboot": ["router_api_p95", "router_fail", "latency_p50", "loss"],
}
ACTION_NOTES = {
    "dns": "NetCheck's history keeps no DNS lookup times, so this fix can't be checked from history: run "
           "Optimize's DNS check again to compare the lookup times it measures.",
    "reboot": "A restart helps for a while at most: compare again after a few days to see whether it lasted.",
}

# Optimize's findings (ids from optimize.analyze), the metrics behind them, and the incident causes they relate to.
FINDING_LINKS = {
    "link": (["endc", "nr_sinr", "latency_p50", "loss"], ["lte_fallback", "cell_switching", "weak_signal"]),
    "wifi": (["wifi_p95", "wifi_incidents_per_day"], ["wifi_link"]),
    "channels": (["wifi_p95", "wifi_incidents_per_day"], ["wifi_link"]),
    "router": (["router_api_p95", "router_fail"], ["router_overload", "router_restart"]),
    "hogs": (["busy_latency_p95", "wan_mb_per_day"], ["busy_network", "router_overload"]),
    "bufferbloat": (["load_down_ms", "load_up_ms", "busy_latency_p95"], ["busy_network"]),
    "upload_cap": (["load_up_ms", "speed_up"], ["busy_network"]),
    "downloads": (["busy_latency_p95", "wan_mb_per_day"], ["busy_network"]),
    "metered": (["wan_mb_per_day"], []),
    "dns": (["latency_p50"], []),
    "mtu": (["loss", "speed_down"], []),
    "tcp": (["speed_down", "speed_up"], []),
    "nat": ([], []),
    "apps": (["wan_mb_per_day"], ["busy_network"]),
}


def _ro(db: Path) -> closing[sqlite3.Connection]:
    """A read-only connection that is closed on leaving the with block (sqlite3's own only commits)."""
    return closing(sqlite3.connect(f"file:{Path(db).as_posix()}?mode=ro", uri=True))


def _pct(values: list[float], q: float) -> float | None:
    if not values:
        return None
    s = sorted(values)
    return s[min(len(s) - 1, int(round((len(s) - 1) * q)))]


def measure(c: sqlite3.Connection, a: float, b: float) -> dict[str, Any]:
    """Every metric over [a, b), with its sample count, plus the watched time (NetCheck sampling, home network)."""
    # Samples taken on another network say nothing about the home link (older databases have no "away" column).
    home_only = " AND away IS NOT 1" if any(r[1] == "away" for r in c.execute("PRAGMA table_info(quality)")) else ""
    q = c.execute("SELECT ts, rtt_gw, rtt, jitter, loss, down_bps FROM quality WHERE ts >= ? AND ts < ?"
                  + home_only + " ORDER BY ts", (a, b)).fetchall()
    watched = 0.0
    for (t0, *_), (t1, *_) in zip(q, q[1:]):
        watched += min(t1 - t0, 60)
    days = watched / 86400
    rtt = [r[2] for r in q if r[2] is not None]
    busy = [r[2] for r in q if r[2] is not None and (r[5] or 0) >= BUSY_BPS]
    gw = [r[1] for r in q if r[1] is not None]
    jit = [r[3] for r in q if r[3] is not None]
    loss = [r[4] for r in q if r[4] is not None]
    # Incidents a router restart explains (NetCheck's Reboot button among them) say nothing about a fix.
    inc = dict(c.execute(
        "SELECT kind, COUNT(*) FROM incidents i WHERE start >= ? AND start < ? AND NOT EXISTS (SELECT 1 FROM "
        "stability_events s WHERE s.kind = 'reboot' AND s.ts BETWEEN i.start - 300 AND COALESCE(i.end, i.start) + 30) "
        "GROUP BY kind", (a, b)).fetchall())
    sp = c.execute("SELECT down_mbps, up_mbps, load_down_ms, load_up_ms FROM speedtests WHERE ts >= ? AND ts < ?",
                   (a, b)).fetchall()
    rh = c.execute("SELECT ct_ms, ct_ok, ct_fail FROM router_health WHERE ts >= ? AND ts < ?", (a, b)).fetchall()
    ok = sum(r[1] or 0 for r in rh)
    fail = sum(r[2] or 0 for r in rh)
    radio = c.execute("SELECT endc, nr_sinr FROM radio WHERE ts >= ? AND ts < ?", (a, b)).fetchall()
    endc = [r[0] for r in radio if r[0] is not None]
    sinr = [r[1] for r in radio if r[1] is not None]
    h0, h1 = datetime.fromtimestamp(a).strftime("%Y-%m-%d %H"), datetime.fromtimestamp(b).strftime("%Y-%m-%d %H")
    usage = c.execute("SELECT down, up FROM usage_hourly WHERE mac = 'WAN' AND hour >= ? AND hour < ?", (h0, h1)).fetchall()
    usage_hours = len(usage)

    def med(rows, i):
        vals = [r[i] for r in rows if r[i] is not None]
        return (statistics.median(vals) if vals else None), len(vals)

    m: dict[str, tuple[float | None, int]] = {
        "latency_p50": (_pct(rtt, 0.5), len(rtt)), "latency_p95": (_pct(rtt, 0.95), len(rtt)),
        "jitter": (statistics.fmean(jit) if jit else None, len(jit)),
        "loss": (statistics.fmean(loss) if loss else None, len(loss)),
        "wifi_p95": (_pct(gw, 0.95), len(gw)), "busy_latency_p95": (_pct(busy, 0.95), len(busy)),
        "wifi_incidents_per_day": (inc.get("wifi", 0) / days if days >= 1 else None, inc.get("wifi", 0)),
        "outages_per_day": (inc.get("down", 0) / days if days >= 1 else None, inc.get("down", 0)),
        "speed_down": med(sp, 0), "speed_up": med(sp, 1), "load_down_ms": med(sp, 2), "load_up_ms": med(sp, 3),
        "router_api_p95": (_pct([r[0] for r in rh if r[0] is not None and not r[2]], 0.95), len(rh)),
        "router_fail": (100 * fail / (ok + fail) if ok + fail else None, len(rh)),
        "wan_mb_per_day": (sum((r[0] or 0) + (r[1] or 0) for r in usage) / 1e6 / (usage_hours / 24)
                           if usage_hours >= 6 else None, usage_hours),
        "endc": (100 * sum(1 for e in endc if e) / len(endc) if endc else None, len(endc)),
        "nr_sinr": (statistics.median(sinr) if sinr else None, len(sinr)),
    }
    return {"watched_s": watched, "from": a, "to": b,
            "metrics": {k: {"value": v, "samples": n} for k, (v, n) in m.items()}}


def compare(key: str, before: dict, after: dict) -> dict[str, Any]:
    label, unit, better, rel, absolute, min_n = METRICS[key]
    b, a = before["metrics"][key], after["metrics"][key]
    out = {"key": key, "label": label, "unit": unit, "before": b["value"], "after": a["value"]}
    if b["value"] is None or a["value"] is None or b["samples"] < min_n or a["samples"] < min_n:
        return out | {"result": "not enough data"}
    if key.endswith("_per_day") and max(b["samples"], a["samples"]) < MIN_EVENTS:
        return out | {"result": "too few incidents to tell"}
    change = a["value"] - b["value"]
    out["change"] = change
    big = abs(change) >= absolute and (b["value"] == 0 or abs(change) / abs(b["value"]) >= rel)
    if not big:
        return out | {"result": "no clear change"}
    improved = change < 0 if better == "low" else change > 0
    return out | {"result": "better" if improved else "worse"}


def _overall(rows: list[dict]) -> str:
    results = {r["result"] for r in rows}
    if not rows or results <= {"not enough data", "too few incidents to tell"}:
        return "not enough data yet"
    if "better" in results and "worse" not in results:
        return "helped"
    if "worse" in results and "better" not in results:
        return "made things worse"
    if "better" in results and "worse" in results:
        return "mixed: some measurements better, some worse"
    return "no clear change"


def applied_fixes(path: Path = APPLIED_FILE) -> dict[str, dict]:
    try:
        return json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return {}


def before_after(db: Path, action: str, at: float, now: float | None = None,
                 others: dict[str, dict] | None = None) -> dict[str, Any]:
    """Compare the metrics a fix should move, before it and after it settled."""
    now = now or time.time()
    keys = ACTION_METRICS.get(action)
    if keys is None:
        return {"action": action, "at": at, "overall": "unknown fix", "rows": []}
    with _ro(db) as c:
        before = measure(c, at - WINDOW_S, at)
        after = measure(c, at + SETTLE_S, min(now, at + SETTLE_S + WINDOW_S))
    rows = [compare(k, before, after) for k in keys]
    notes = [ACTION_NOTES[action]] if action in ACTION_NOTES else []
    for side, data in (("before", before), ("after", after)):
        if data["watched_s"] < MIN_WATCHED_S:
            rows = [r | {"result": "not enough data"} for r in rows]
            notes.append(f"NetCheck watched only {data['watched_s'] / 3600:.1f} h {side} the fix; it needs "
                         f"{MIN_WATCHED_S / 3600:.0f} h on each side.")
    blur = [k for k, v in (others or {}).items() if k != action and v.get("at")
            and at - WINDOW_S <= v["at"] <= at + SETTLE_S + WINDOW_S]
    if blur:
        notes.append("Also applied inside these windows: " + ", ".join(sorted(blur)) + ". Their effects are mixed in.")
    return {"action": action, "at": at, "before_watched_s": before["watched_s"], "after_watched_s": after["watched_s"],
            "rows": rows, "overall": _overall(rows) if keys else "can't be checked from history", "notes": notes,
            "others_in_window": sorted(blur)}


# ---------------------------------------------------------------- plain words ("Did it help?" on the Optimize page)
# What each fix is called in a sentence, and each metric in everyday words. The local model sees only these words and
# the numbers code formats; never ids, units it could misread, device names or router text. Words that name an incident
# cause ("busy network", "Wi-Fi connection", "weak signal", "mobile network") are avoided: the narrator's guard rejects
# any answer that names one, so facts that invite it would only waste the model call.
ACTION_NAMES = {
    "metered": "marking the Wi-Fi as a metered connection",
    "dns": "switching DNS servers",
    "mtu": "changing the packet size",
    "tcp": "tuning the Windows download settings",
    "wifi": "changing the Wi-Fi adapter settings",
    "do_cap": "capping Windows Update downloads",
    "upload_cap": "capping this PC's uploads",
    "reboot": "restarting the router",
}
PLAIN_METRICS = {
    "latency_p50": "the usual delay to the internet",
    "latency_p95": "the slowest delays to the internet",
    "jitter": "how much the delay jumped around",
    "loss": "data lost on the way",
    "wifi_p95": "the slowest delays between this PC and the router",
    "busy_latency_p95": "delays while downloads were running",
    "wifi_incidents_per_day": "times this PC lost the router each day",
    "outages_per_day": "internet outages each day",
    "speed_down": "download speed",
    "speed_up": "upload speed",
    "load_down_ms": "delay during download tests",
    "load_up_ms": "delay during upload tests",
    "router_api_p95": "the router's slowest responses",
    "router_fail": "router readings that failed",
    "wan_mb_per_day": "mobile data used each day",
    "endc": "time with 5G connected",
    "nr_sinr": "5G signal quality",
}
_PLAIN_UNITS = {"ms": " ms", "%": "%", "/day": "", "Mb/s": " Mb/s", "MB/day": " MB", "dB": " dB"}
NARRATED = ("helped", "made things worse", "mixed: some measurements better, some worse", "no clear change")
TIME_OF_DAY_NOTE = "how the internet is used and how fast it is also change with the time of day and the day of the week"
MIXED_IN_NOTE = "another change was made in the same days, so its effect is mixed in"
RESTART_NOTE = "a restart helps for a while at most"


def _plain_value(v: float, unit: str) -> str:
    """A number as people read it: 28 ms, 1.5%, 0.7 (a count per day), 410 MB, 20.9 GB."""
    if unit == "MB/day" and abs(v) >= 1000:
        return f"{v / 1000:.1f} GB"
    text = f"{v:.0f}" if abs(v) >= 10 else f"{v:.1f}".removesuffix(".0")
    return text + _PLAIN_UNITS.get(unit, " " + unit)


def _change_sentence(row: dict) -> str:
    verb = "fell" if row["after"] < row["before"] else "rose"
    return (f"{PLAIN_METRICS[row['key']]} {verb} from {_plain_value(row['before'], row['unit'])} to "
            f"{_plain_value(row['after'], row['unit'])}, which is {row['result']}")


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


def effect_text(r: dict) -> dict[str, Any]:
    """The code-written words for one before/after result.

    headline   the verdict, written by code ("Things improved after changing the Wi-Fi adapter settings.")
    fixed      headline plus every change and caveat in plain sentences: the standard text
    facts      what the local model may explain after the headline, or None when there is nothing to explain
    """
    name = ACTION_NAMES.get(r["action"], "this change")
    overall = r.get("overall", "")
    headline = {
        "helped": f"Things improved after {name}.",
        "made things worse": f"Things got worse after {name}.",
        "mixed: some measurements better, some worse": f"Some things improved and some got worse after {name}.",
        "no clear change": f"Nothing changed clearly after {name}.",
        "not enough data yet": f"It's too early to tell whether {name} helped.",
    }.get(overall, f"NetCheck can't check {name} from its history.")
    changed = [_change_sentence(row) for row in r.get("rows", []) if row.get("result") in ("better", "worse")]
    same = [PLAIN_METRICS[row["key"]] for row in r.get("rows", []) if row.get("result") == "no clear change"]
    caution = []
    if r.get("others_in_window"):
        caution.append(MIXED_IN_NOTE)
    if r.get("action") == "reboot":
        caution.append(RESTART_NOTE)
    if changed:
        caution.append(TIME_OF_DAY_NOTE)

    lines = [headline] + [_cap(s) + "." for s in changed]
    if same:
        lines.append(_cap(" and ".join(same[:3]) if len(same) <= 2 else ", ".join(same[:-1]) + " and " + same[-1])
                     + " stayed about the same.")
    if r.get("others_in_window"):
        others = [ACTION_NAMES.get(k, k) for k in r["others_in_window"]]
        lines.append(f"{_cap(' and '.join(others))} also happened in the same days, so their effects are mixed in.")
    if changed:
        lines.append(_cap(TIME_OF_DAY_NOTE) + ", so a before and after comparison is a hint, not proof.")
    if overall not in NARRATED:
        # Code-written reasons only (watched hours, the DNS note); the mixed-in note is written above with names.
        lines += [n for n in r.get("notes", []) if not n.startswith("Also applied inside")]
    elif r.get("action") in ACTION_NOTES:
        lines.append(ACTION_NOTES[r["action"]])

    facts = None
    if overall in NARRATED and (changed or same):
        facts = {key: value for key, value in (("changed", changed), ("stayed_about_the_same", same),
                                               ("keep_in_mind", caution)) if value}
    return {"headline": headline, "fixed": " ".join(lines), "facts": facts}


def finding_evidence(db: Path, finding_id: str, days: float = 7, now: float | None = None,
                     verdicts: Callable[[Path, float, float], list[dict]] | None = None) -> dict[str, Any]:
    """The history behind one Optimize finding: its metrics over the last days and the incidents the rules tied to it."""
    now = now or time.time()
    keys, causes = FINDING_LINKS.get(finding_id, ([], []))
    with _ro(db) as c:
        m = measure(c, now - days * 86400, now)
    metrics = [{"key": k, "label": METRICS[k][0], "unit": METRICS[k][1], **m["metrics"][k]} for k in keys]
    incidents = []
    if causes:
        if verdicts is None:
            from .complaint import incidents_with_verdicts as verdicts
        incidents = [{"id": i["id"], "start": i["start"], "kind": i["kind"], "cause": i["cause"],
                      "confidence": i["confidence"], "measured": i["measured"]}
                     for i in verdicts(db, now - days * 86400, now) if i["cause"] in causes
                     and "restarted from NetCheck" not in (i["measured"] or "")]  # your own Reboot click is no fault
    return {"finding": finding_id, "days": days, "watched_s": m["watched_s"], "metrics": metrics,
            "incidents": incidents}


# ---------------------------------------------------------------- text output
def _fmt(v: float | None, unit: str) -> str:
    if v is None:
        return "n/a"
    return f"{v:.0f} {unit}" if abs(v) >= 100 else f"{v:.1f} {unit}"


def to_text_effect(r: dict) -> str:
    lines = [f"Fix '{r['action']}' applied {datetime.fromtimestamp(r['at']):%a %d %b %Y %H:%M}: {r['overall']}"]
    if r.get("before_watched_s") is not None:
        lines.append(f"  watched {r['before_watched_s'] / 3600:.1f} h before, {r['after_watched_s'] / 3600:.1f} h after")
    for row in r["rows"]:
        lines.append(f"  {row['label']}: {_fmt(row['before'], row['unit'])} -> {_fmt(row['after'], row['unit'])}  "
                     f"[{row['result']}]")
    lines += [f"  note: {n}" for n in r.get("notes", [])]
    return "\n".join(lines)


def to_text_evidence(e: dict) -> str:
    lines = [f"Evidence for Optimize finding '{e['finding']}', last {e['days']:g} days "
             f"({e['watched_s'] / 3600:.0f} h watched):"]
    lines += [f"  {m['label']}: {_fmt(m['value'], m['unit'])} ({m['samples']} samples)" for m in e["metrics"]]
    if e["incidents"]:
        lines.append(f"  incidents the rules tied to it: {len(e['incidents'])}")
        lines += [f"    #{i['id']} {datetime.fromtimestamp(i['start']):%a %d %b %H:%M} {i['cause']} ({i['confidence']}): "
                  f"{i['measured'] or ''}" for i in e["incidents"]]
    elif FINDING_LINKS.get(e["finding"], ([], []))[1]:
        lines.append("  no incident in this period was tied to it")
    return "\n".join(lines)


def selftest() -> bool:
    """On the simulator: a Wi-Fi problem that a fix removes must read "helped"; an unrelated fix "no clear change"."""
    import tempfile
    from . import sim
    with tempfile.TemporaryDirectory(prefix="netcheck-fixcheck-") as d:
        db = Path(d) / "netcheck.db"
        sim.build(db, seed=7)
        with closing(sqlite3.connect(db)) as c:
            start = c.execute("SELECT MIN(ts) FROM quality").fetchone()[0]
            fix_at, now = start + 86400, start + 2 * 86400  # day 1 before, day 2 after; the scenarios are on day 3
            c.execute("UPDATE quality SET rtt_gw = rtt_gw + 25 WHERE ts < ? AND rtt_gw IS NOT NULL", (fix_at,))
            c.commit()
        cases = [("wifi", "helped", {"wifi_p95": "better"}),
                 ("reboot", "no clear change", {"router_api_p95": "no clear change"})]
        ok = True
        for action, want, rows in cases:
            r = before_after(db, action, fix_at, now=now)
            got = {row["key"]: row["result"] for row in r["rows"]}
            passed = r["overall"] == want and all(got.get(k) == v for k, v in rows.items())
            ok &= passed
            print(f"{'PASS' if passed else 'FAIL'}  {action}: expected '{want}', got '{r['overall']}' {got}")
        return ok


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m netcheck.agent.fixcheck", description=__doc__.split("\n\n")[0])
    ap.add_argument("--db", type=Path, default=DB)
    ap.add_argument("--finding", help="show the evidence behind this Optimize finding id")
    ap.add_argument("--days", type=float, default=7)
    ap.add_argument("--action", help="what-if: check this fix as if applied at --at")
    ap.add_argument("--at", help='with --action: "YYYY-MM-DD HH:MM"')
    ap.add_argument("--selftest", action="store_true", help="check the before/after logic on the simulator")
    args = ap.parse_args(argv)
    if args.selftest:
        return 0 if selftest() else 1
    if args.finding:
        print(to_text_evidence(finding_evidence(args.db, args.finding, args.days)))
        return 0
    if args.action:
        at = datetime.strptime(args.at, "%Y-%m-%d %H:%M").timestamp() if args.at else time.time() - WINDOW_S
        print(to_text_effect(before_after(args.db, args.action, at)))
        return 0
    fixes = applied_fixes()
    if not fixes:
        print("No Optimize fix has been applied on this PC (data/optimizations.json is empty or missing).")
        return 0
    for action, info in fixes.items():
        if info.get("at"):
            print(to_text_effect(before_after(args.db, action, float(info["at"]), others=fixes)) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
