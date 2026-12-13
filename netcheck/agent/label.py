"""Labeling recorded incidents with their cause, so the investigation engine can be scored against real events.

For each incident in the history it gathers what NetCheck measured from 5 minutes before the start to the end
(Wi-Fi hop, router memory and connections, router restarts, 5G cell changes and signal, traffic, NetCheck's own
runs), compares it with this network's usual levels, and suggests a cause from simple fixed thresholds (below).

The suggestion is only a starting point. A label counts once you confirm or correct it (by = "you"), or once someone
reads the raw data and decides (by = "reviewer"). "unknown" is a fine answer: the engine is scored on the incidents
whose cause is known, and must not be judged against its own rules.

    python -m netcheck.agent.label                 refresh the evidence and list every incident
    python -m netcheck.agent.label --show 32       the evidence for one incident
    python -m netcheck.agent.label --accept 29 32  confirm the suggestion for these incidents (or: --accept all)
    python -m netcheck.agent.label --set 17 cell_switching --also weak_signal --note "was on a call"

Labels are kept in data/agent_labels.json (personal data, not committed). The database is only read.
"""
import argparse
import json
import sqlite3
import statistics
import sys
import time
from datetime import datetime

from ..identify import DATA_DIR

DB = DATA_DIR / "netcheck.db"
LABELS = DATA_DIR / "agent_labels.json"
BEFORE_S = 300  # look this far back before an incident starts

CAUSES = {  # in this order when two are equally strong: a memory collapse that ends in a restart is labeled by the collapse
    "router_overload": "The router ran short of memory or was flooded with connections",
    "router_restart": "The router restarted",
    "wifi_link": "This PC's Wi-Fi link to the router",
    "lte_fallback": "The router lost its 5G leg and ran on 4G only",
    "cell_switching": "The router kept switching between 5G cells",
    "weak_signal": "Weak 5G signal",
    "busy_network": "The connection was saturated by traffic",
    "pc_side": "This PC (asleep, waking up, or NetCheck restarting)",
    "not_explained": "Nothing measured locally explains it (likely the mobile network or provider)",
    "unknown": "Not sure",
}
# what a suggestion needs; strong = enough on its own, medium = worth a look
MEM_LOW_MB = 50            # router free memory below this is a collapse (usual is a few hundred MB)
CONN_SPIKE = 4.0           # connection count over 4x its usual median
CT_SLOW_MS = 1000          # router took over a second to answer NetCheck's reads
GW_SLOW_MS = 20            # median ping to the router; normally 1-3 ms on this network
CELL_CHANGES_MED, CELL_CHANGES_STRONG = 3, 6  # 5G cell changes in the 5 minutes before (usual is shown next to it)
LTE_ONLY_SHARE = 0.3       # share of radio readings without the 5G leg
SINR_DROP_DB = 5           # 5G SINR this far below its usual median
BUSY_SHARE = 0.7           # download rate at 70% of the median speed test
RUN_NEAR_S = 180           # NetCheck started this close to the incident


def _db() -> sqlite3.Connection:
    return sqlite3.connect(f"file:{DB.as_posix()}?mode=ro", uri=True, timeout=10)


def _med(xs):
    xs = [x for x in xs if x is not None]
    return statistics.median(xs) if xs else None


def _r(v, d=1):
    return None if v is None else round(v, d)


def usual(c: sqlite3.Connection) -> dict:
    """This network's normal levels, over everything recorded."""
    radio = c.execute("SELECT ts, nr_pci FROM radio ORDER BY ts").fetchall()
    changes = sum(1 for a, b in zip(radio, radio[1:]) if a[1] != b[1])
    hours = (radio[-1][0] - radio[0][0]) / 3600 if len(radio) > 1 else 0
    one = lambda q: c.execute(q).fetchone()[0]  # noqa: E731
    return {
        "gw_ms": _med([r[0] for r in c.execute("SELECT rtt_gw FROM quality")]),
        "cell_changes_5min": _r(changes / hours / 12, 2) if hours else None,
        "nr_sinr_db": _med([r[0] for r in c.execute("SELECT nr_sinr FROM radio")]),
        "conn_count": _med([r[0] for r in c.execute("SELECT conn_count FROM router_health")]),
        "mem_avail_mb": _r((_med([r[0] for r in c.execute("SELECT mem_avail FROM router_health")]) or 0) / 1e6, 0),
        "speedtest_down_mbps": _med([r[0] for r in c.execute("SELECT down_mbps FROM speedtests")]),
        "first_radio": one("SELECT min(ts) FROM radio"), "first_health": one("SELECT min(ts) FROM router_health"),
    }


def evidence(c: sqlite3.Connection, inc: dict, u: dict) -> dict:
    s, e = inc["start"], inc["end"] or time.time()
    a = s - BEFORE_S
    q = c.execute("SELECT ts, rtt_gw, rtt, loss, down_bps FROM quality WHERE ts BETWEEN ? AND ? ORDER BY ts", (a, e)).fetchall()
    pre = [r for r in q if r[0] < s]
    h = c.execute("SELECT ts, mem_avail, conn_count, ct_ms, ct_fail FROM router_health WHERE ts BETWEEN ? AND ? ORDER BY ts",
                  (a, e)).fetchall()
    rad = c.execute("SELECT ts, nr_pci, nr_sinr, endc FROM radio WHERE ts BETWEEN ? AND ? ORDER BY ts", (a, e)).fetchall()
    rpre = [r for r in rad if r[0] < s]
    reboots = c.execute("SELECT ts, detail FROM stability_events WHERE source='router' AND kind='reboot' AND ts BETWEEN ? AND ?",
                        (s - 60, e + 600)).fetchall()
    runs = c.execute("SELECT start FROM app_runs WHERE start BETWEEN ? AND ?", (s - RUN_NEAR_S, e + 60)).fetchall()
    hour = datetime.fromtimestamp(s).strftime("%Y-%m-%d %H")
    top = c.execute("SELECT u.mac, coalesce(n.name, u.mac), u.down FROM usage_hourly u LEFT JOIN names n ON n.mac = u.mac "
                    "WHERE u.hour = ? AND u.mac != 'WAN' ORDER BY u.down DESC LIMIT 1", (hour,)).fetchone() if _has_names(c) else None
    mems = [r[1] for r in h if r[1] is not None]
    conns = [r[2] for r in h if r[2] is not None]
    downs = [r[4] * 8 / 1e6 for r in pre if r[4] is not None]
    return {
        "samples": len(q), "coverage": {"router": bool(h), "radio": bool(rad)},
        "wifi": {"gw_ms_median": _r(_med([r[1] for r in q])), "gw_ms_max": _r(max([r[1] for r in q if r[1] is not None], default=None)),
                 "gw_noreply": sum(1 for r in q if r[1] is None)},
        "internet": {"rtt_ms_median_before": _r(_med([r[2] for r in pre])), "loss_max_pct": _r(max([r[3] for r in q if r[3] is not None], default=None))},
        "router": {"readings": len(h), "mem_avail_min_mb": _r(min(mems) / 1e6, 0) if mems else None,
                   "conn_max": max(conns) if conns else None, "ct_ms_max": _r(max([r[3] for r in h if r[3] is not None], default=None), 0),
                   "failed_reads": sum(r[4] or 0 for r in h),
                   "restarts": [{"at": _hm(t), "detail": d} for t, d in reboots]},
        "radio": {"readings": len(rad), "cell_changes_before": sum(1 for x, y in zip(rpre, rpre[1:]) if x[1] != y[1]),
                  "nr_sinr_median_before": _r(_med([r[2] for r in rpre])),
                  "lte_only_share": _r(sum(1 for r in rad if r[3] == 0) / len(rad), 2) if rad else None,
                  "no_5g_reading_share": _r(sum(1 for r in rad if r[2] is None) / len(rad), 2) if rad else None},
        "traffic": {"down_mbps_max_before": _r(max(downs, default=None)),
                    "top_device_that_hour": {"name": top[1], "down_mb": _r(top[2] / 1e6, 0)} if top else None},
        "netcheck_started_near": [_hm(r[0]) for r in runs],
    }


def _has_names(c) -> bool:
    cols = [r[1] for r in c.execute("PRAGMA table_info(names)")]
    return "mac" in cols and "name" in cols


def _hm(ts) -> str:
    return datetime.fromtimestamp(ts).strftime("%H:%M:%S")


def suggest(inc: dict, ev: dict, u: dict) -> list[tuple[str, str, str]]:
    """Candidate causes as (cause, strength, why), strongest first. Fixed thresholds, nothing learned."""
    out = []
    w, r, rd, t = ev["wifi"], ev["router"], ev["radio"], ev["traffic"]
    if r["restarts"]:
        out.append(("router_restart", "strong", f"router restart logged at {r['restarts'][0]['at']}"))
    mem_low = r["mem_avail_min_mb"] is not None and r["mem_avail_min_mb"] < MEM_LOW_MB
    conn_spike = r["conn_max"] and u["conn_count"] and r["conn_max"] > CONN_SPIKE * u["conn_count"]
    pc_cut_off = w["gw_noreply"] >= 2  # when this PC can't reach the router, NetCheck's router reads time out too: not a cause
    ct_slow = (r["ct_ms_max"] or 0) > CT_SLOW_MS and not pc_cut_off
    if mem_low or conn_spike or ct_slow:
        why = [f"free memory fell to {r['mem_avail_min_mb']:.0f} MB" if mem_low else "",
               f"{r['conn_max']} connections (usual {u['conn_count']:.0f})" if conn_spike else "",
               f"router answered in {r['ct_ms_max']:.0f} ms" if ct_slow else ""]
        out.append(("router_overload", "strong" if mem_low else "medium", ", ".join(x for x in why if x)))
    if (w["gw_ms_median"] or 0) > GW_SLOW_MS or pc_cut_off:
        strong = inc["kind"] == "wifi" and not r["restarts"]
        out.append(("wifi_link", "strong" if strong else "medium",
                    f"{w['gw_noreply']} samples with no reply from the router" + (f" (median {w['gw_ms_median']:.0f} ms when it replied)"
                                                                                  if w["gw_ms_median"] is not None else "")))
    if rd["lte_only_share"] is not None and rd["lte_only_share"] >= LTE_ONLY_SHARE:
        out.append(("lte_fallback", "medium", f"on 4G only in {rd['lte_only_share'] * 100:.0f}% of radio readings"))
    if rd["cell_changes_before"] >= CELL_CHANGES_MED:
        out.append(("cell_switching", "strong" if rd["cell_changes_before"] >= CELL_CHANGES_STRONG else "medium",
                    f"{rd['cell_changes_before']} 5G cell changes in the 5 min before (usual {u['cell_changes_5min']})"))
    if rd["nr_sinr_median_before"] is not None and u["nr_sinr_db"] is not None and \
            (rd["nr_sinr_median_before"] <= u["nr_sinr_db"] - SINR_DROP_DB or rd["nr_sinr_median_before"] <= 0):
        out.append(("weak_signal", "medium", f"5G SINR {rd['nr_sinr_median_before']} dB before (usual {u['nr_sinr_db']} dB)"))
    if t["down_mbps_max_before"] and u["speedtest_down_mbps"] and t["down_mbps_max_before"] >= BUSY_SHARE * u["speedtest_down_mbps"]:
        out.append(("busy_network", "medium", f"downloads reached {t['down_mbps_max_before']} Mb/s (speed tests: {u['speedtest_down_mbps']} Mb/s)"))
    if ev["netcheck_started_near"] or ev["samples"] < 2:
        out.append(("pc_side", "medium" if inc["kind"] == "wifi" else "weak",
                    f"NetCheck started at {', '.join(ev['netcheck_started_near'])}" if ev["netcheck_started_near"] else "almost no samples"))
    order = list(CAUSES)
    out.sort(key=lambda x: ({"strong": 0, "medium": 1, "weak": 2}[x[1]], order.index(x[0])))
    if not [x for x in out if x[1] != "weak"]:
        cov = "" if rd["readings"] and r["readings"] else " (no router or radio readings for this time)"
        out.insert(0, ("not_explained", "medium" if not cov else "weak", "Wi-Fi, router, 5G and traffic all looked normal" + cov))
    return out


def refresh() -> dict:
    old = load()
    with _db() as c:
        u = usual(c)
        incs = [dict(zip(("id", "start", "end", "kind", "worst_rtt", "max_loss", "samples"), r)) for r in
                c.execute("SELECT id, start, end, kind, worst_rtt, max_loss, samples FROM incidents ORDER BY start")]
        out = {"usual": u, "thresholds": {k: v for k, v in globals().items() if k.isupper() and isinstance(v, (int, float))},
               "incidents": {}}
        for inc in incs:
            ev = evidence(c, inc, u)
            sug = suggest(inc, ev, u)
            prev = old.get("incidents", {}).get(str(inc["id"]), {})
            out["incidents"][str(inc["id"])] = {
                "kind": inc["kind"], "start": inc["start"], "end": inc["end"],
                "when": datetime.fromtimestamp(inc["start"]).strftime("%a %d %b %H:%M"),
                "duration_s": round((inc["end"] or time.time()) - inc["start"]),
                "evidence": ev, "suggested": [{"cause": a, "strength": b, "why": w} for a, b, w in sug],
                "label": prev.get("label"), "also": prev.get("also", []), "note": prev.get("note", ""), "by": prev.get("by")}
    save(out)
    return out


def load() -> dict:
    try:
        return json.loads(LABELS.read_text("utf-8"))
    except (OSError, ValueError):
        return {}


def save(d: dict):
    tmp = LABELS.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, indent=1, ensure_ascii=False), "utf-8")
    tmp.replace(LABELS)


def table(d: dict):
    print(f"{'id':>3}  {'when':16} {'kind':8} {'dur':>6} {'data':5} {'suggested (strength)':34} {'label':16} why")
    for i, x in d["incidents"].items():
        top = x["suggested"][0]
        more = f" +{len(x['suggested']) - 1}" if len(x["suggested"]) > 1 else ""
        cv = x["evidence"]["coverage"]
        data = ("R" if cv["router"] else "-") + ("5G" if cv["radio"] else "--")
        print(f"{i:>3}  {x['when']:16} {x['kind']:8} {x['duration_s']:>5}s {data:5} {top['cause'] + ' (' + top['strength'] + ')' + more:34} "
              f"{x['label'] or '-':16} {top['why'][:70]}")
    done = sum(1 for x in d["incidents"].values() if x["label"])
    print("data: R = router readings, 5G = radio readings for that time; without them a router or 5G cause can't be seen")
    print(f"\n{done}/{len(d['incidents'])} labeled. Usual levels: {json.dumps({k: v for k, v in d['usual'].items() if not k.startswith('first')})}")


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m netcheck.agent.label", description=__doc__.split("\n\n")[0])
    p.add_argument("--show", type=int, help="print the evidence for one incident")
    p.add_argument("--accept", nargs="+", help="confirm the suggested cause for these incident ids, or 'all'")
    p.add_argument("--set", nargs=2, metavar=("ID", "CAUSE"), help=f"set the cause yourself: {', '.join(CAUSES)}")
    p.add_argument("--also", default="", help="with --set: other causes that contributed, comma-separated")
    p.add_argument("--note", default="", help="with --set or --accept: what you remember about it")
    p.add_argument("--by", default="you", choices=["you", "reviewer"],
                   help="with --set: who decided ('reviewer' = read from the data by someone else, not remembered)")
    p.add_argument("--clear", type=int, help="remove the label from one incident")
    a = p.parse_args(argv)
    if not DB.exists():
        print(f"No NetCheck history at {DB}")
        return 1
    d = refresh()
    incs = d["incidents"]
    if a.show is not None:
        x = incs.get(str(a.show))
        if not x:
            print(f"No incident {a.show}")
            return 1
        print(json.dumps(x, indent=1, ensure_ascii=False))
        return 0
    if a.accept:
        ids = list(incs) if a.accept == ["all"] else a.accept
        for i in ids:
            x = incs.get(str(i))
            if not x:
                print(f"No incident {i}")
                return 1
            if x["by"] in ("you", "reviewer") and a.accept == ["all"]:
                continue  # never overwrite a decided label with a suggestion
            x.update(label=x["suggested"][0]["cause"], also=[s["cause"] for s in x["suggested"][1:] if s["strength"] != "weak"],
                     by="accepted", note=a.note or x["note"])
    if a.set:
        i, cause = a.set
        also = [s.strip() for s in a.also.split(",") if s.strip()]
        bad = [k for k in [cause] + also if k not in CAUSES]
        if bad or str(i) not in incs:
            print(f"Unknown {'cause ' + ', '.join(bad) if bad else 'incident ' + str(i)}. Causes: {', '.join(CAUSES)}")
            return 1
        incs[str(i)].update(label=cause, also=also, by=a.by, note=a.note)
    if a.clear is not None and str(a.clear) in incs:
        incs[str(a.clear)].update(label=None, also=[], by=None, note="")
    save(d)
    table(d)
    return 0


if __name__ == "__main__":
    sys.exit(main())
