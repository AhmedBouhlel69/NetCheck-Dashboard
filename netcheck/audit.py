"""Weekly audit of the router and internet link: KPIs against SLA / QoS targets, scored and graded.

A week runs Monday 00:00 to Monday 00:00 local time (ISO week, e.g. "2026-W49"). Everything comes from what Theta
already records: the 30-second quality samples, the outage log, the router-health rows, the 4G/5G radio readings,
hourly data use and speed tests. Nothing is measured just for the report.

Each KPI has a target (meets the SLA) and a warning threshold (misses it, but not by much). The score weighs every KPI
that had data: pass = full weight, warning = half, fail = none. "SLA met" needs all KPIs marked `sla` to pass.

Finished weeks are frozen into `audit_reports` the first time they're generated, so a report stays the same later on
even after the raw radio and router-health rows (kept 30 days) are gone, and even if the targets change afterwards.
"""
import base64
import html
from pathlib import Path
import json
import re
import statistics
import time
from datetime import date, datetime, timedelta

import numpy as np

OUTAGE_MIN_S = 60          # an interruption shorter than this is a "brief interruption", not a counted outage
GAP_CAP_S = 60             # a gap between quality samples longer than this means Theta wasn't watching
QOS_RTT_MS, QOS_JITTER_MS = 150, 30   # one sample "meets the QoS class" at or under these, with no packet lost

# key: (group, label, unit, better, target, warn, weight, sla, what it means / how it's measured)
KPIS = {
    "availability": ("sla", "Internet availability", "%", "high", 99.5, 99.0, 3, True,
                     "Share of watched time the internet wasn't down. Down = 1.1.1.1, 8.8.8.8 and an HTTPS check all failed while the router answered. Time this PC was off the Wi-Fi doesn't count."),
    "outages": ("sla", "Outages (60 s or longer)", "", "low", 3, 6, 1, False,
                "Number of “Internet down” incidents that lasted at least 60 seconds."),
    "mttr": ("sla", "Mean time to restore (MTTR)", "min", "low", 5, 15, 1, True,
             "Average length of the counted outages. With no outage this passes."),
    "longest_outage": ("sla", "Longest outage", "min", "low", 15, 60, 1, False,
                       "The single longest “Internet down” incident in the week."),
    "mtbf": ("sla", "Mean time between failures (MTBF)", "h", "high", 48, 24, 1, False,
             "Hours of working internet per counted outage. With no outage it's all the watched time."),
    "degraded": ("sla", "Time with a bad connection", "%", "low", 1, 3, 1, False,
                 "Share of watched time inside a “Bad connection” incident: 90 s or more of ≥50% packet loss or ≥400 ms latency."),
    "latency_p50": ("qos", "Latency, median", "ms", "low", 80, 120, 2, True,
                    "Median round-trip time to 1.1.1.1 (4 pings every 30 s)."),
    "latency_p95": ("qos", "Latency, 95th percentile", "ms", "low", 200, 300, 1, False,
                    "19 out of 20 samples were at or under this round-trip time."),
    "jitter": ("qos", "Jitter, average", "ms", "low", 30, 50, 1, False,
               "Average change in round-trip time between consecutive pings. High jitter breaks calls and games."),
    "loss": ("qos", "Packet loss, average", "%", "low", 1, 2.5, 2, True,
             "Average share of pings to 1.1.1.1 that got no reply."),
    "qos_compliance": ("qos", "Samples meeting the QoS class", "%", "high", 95, 85, 2, False,
                       f"Share of samples with latency ≤ {QOS_RTT_MS} ms, jitter ≤ {QOS_JITTER_MS} ms and no packet lost (good enough for video calls and games)."),
    "mos": ("qos", "Voice-call quality (MOS)", "", "high", 3.6, 3.1, 1, False,
            "Mean Opinion Score estimated with the ITU-T G.107 E-model from latency, jitter and loss: 4.3 is excellent, 3.6 good, below 3.1 many callers complain."),
    "wifi_p95": ("router", "Wi-Fi hop to the router, 95th percentile", "ms", "low", 10, 30, 1, False,
                 "Ping from this PC to the router. Separates Wi-Fi problems from mobile-network problems."),
    "router_api_p95": ("router", "Router response time, 95th percentile", "ms", "low", 2000, 5000, 1, False,
                       "How long the router took to return its connection table. Slow answers mean the router is overloaded."),
    "router_fail": ("router", "Failed router reads", "%", "low", 2, 5, 1, False,
                    "Share of connection-table reads that timed out or failed."),
    "conntrack_peak": ("router", "Connection table, peak use", "%", "low", 70, 90, 1, False,
                       "Highest number of tracked connections as a share of the router's limit. Near 100% new connections get dropped."),
    "endc": ("radio", "5G leg attached (EN-DC)", "%", "high", 80, 60, 1, False,
             "Share of radio readings with the 5G leg paired to the 4G anchor."),
    "lte_sinr": ("radio", "4G anchor signal quality (SINR), median", "dB", "high", 5, 0, 1, False,
                 "Signal-to-interference-plus-noise ratio of the 4G anchor. 13 dB or more is good, below 0 dB poor."),
    "nr_sinr": ("radio", "5G leg signal quality (SINR), median", "dB", "high", 5, 0, 1, False,
                "SINR of the 5G leg while it's attached."),
    "nr_drops": ("radio", "5G drops per day", "/day", "low", 5, 15, 1, False,
                 "Times per day the 5G leg detached and the link fell back to 4G only."),
    "router_restarts": ("router", "Unexpected router restarts", "", "low", 0, 1, 1, False,
                        "Restarts the router did on its own (not from Theta's Reboot button or automatic recovery), "
                        "detected from its uptime. Each one cuts the internet for every device for about 2 minutes."),
    "plan_on_track": ("capacity", "Data plan on track", "%", "low", 100, 110, 1, False,
                      "Projected data use by the end of the billing period, as a share of the plan set on Insights "
                      "(used so far + the average day × days left). Only scored when a plan is set."),
    "coverage": ("audit", "Monitoring coverage", "%", "high", 90, 70, 0, False,
                 "Share of the week Theta was running and sampling. Not scored: it says how much to trust the rest."),
}
GROUPS = {"sla": "Service level (availability)", "qos": "Quality of service", "router": "Router & Wi-Fi health",
          "radio": "Mobile radio (5G NSA)", "capacity": "Traffic & capacity", "audit": "Audit validity"}
GRADES = ((90, "A"), (80, "B"), (70, "C"), (60, "D"), (0, "F"))


# ---------------- small helpers ----------------
def week_id(d: date) -> str:
    y, w, _ = d.isocalendar()
    return f"{y}-W{w:02d}"


def week_bounds(wid: str) -> tuple[float, float, date]:
    m = re.fullmatch(r"(\d{4})-W(\d{1,2})", wid or "")
    try:
        monday = date.fromisocalendar(int(m[1]), int(m[2]), 1)
    except (TypeError, ValueError):
        raise ValueError("A week looks like 2026-W49") from None
    start = datetime.combine(monday, datetime.min.time()).timestamp()
    end = datetime.combine(monday + timedelta(days=7), datetime.min.time()).timestamp()
    return start, end, monday


def _pct(a, p):
    return float(np.percentile(a, p)) if len(a) else None


def _mean(a):
    return float(np.mean(a)) if len(a) else None


def mos_of(rtt, jitter, loss):
    """ITU-T G.107 E-model, the usual simplified form for a data path (vectorised)."""
    eff = rtt + 2 * jitter + 10
    r = np.where(eff < 160, 93.2 - eff / 40, 93.2 - (eff - 120) / 10) - 2.5 * loss
    r = np.clip(r, 0, 100)
    return 1 + 0.035 * r + 7e-6 * r * (r - 60) * (100 - r)


def observed_seconds(ts) -> float:
    return float(sum(min(b - a, GAP_CAP_S) for a, b in zip(ts, ts[1:])))


def _overlap(incs, a, b, kind):
    return sum(max(0.0, min(i["end"], b) - max(i["start"], a)) for i in incs if i["kind"] == kind)


def status_of(key: str, value, targets: dict) -> str:
    if value is None:
        return "nodata"
    t = targets[key]
    hi = KPIS[key][3] == "high"
    if (value >= t["target"]) if hi else (value <= t["target"]):
        return "pass"
    if (value >= t["warn"]) if hi else (value <= t["warn"]):
        return "warn"
    return "fail"


def grade_of(score):
    return next(g for lim, g in GRADES if score is not None and score >= lim) if score is not None else "–"


class Audit:
    def __init__(self, hist):
        self.h = hist
        with self.h.lock:
            self.h.db.execute("CREATE TABLE IF NOT EXISTS audit_reports (week TEXT PRIMARY KEY, start REAL, end REAL, "
                              "generated REAL, json TEXT)")
            self.h.db.commit()

    # ---------------- targets ----------------
    def targets(self) -> dict:
        try:
            saved = json.loads(self.h.get("audit_targets", "{}") or "{}")
        except ValueError:
            saved = {}
        out = {}
        for k, spec in KPIS.items():
            s = saved.get(k) or {}
            out[k] = {"target": float(s.get("target", spec[4])), "warn": float(s.get("warn", spec[5]))}
        return out

    def set_targets(self, new: dict) -> dict:
        cur = self.targets()
        for k, v in (new or {}).items():
            if k not in KPIS or not isinstance(v, dict):
                continue
            t, w = float(v.get("target", cur[k]["target"])), float(v.get("warn", cur[k]["warn"]))
            hi = KPIS[k][3] == "high"
            if (hi and w > t) or (not hi and w < t):
                raise ValueError(f"{KPIS[k][1]}: the warning threshold must be {'below' if hi else 'above'} the target")
            cur[k] = {"target": t, "warn": w}
        defaults = {k: {"target": float(s[4]), "warn": float(s[5])} for k, s in KPIS.items()}
        self.h.put("audit_targets", json.dumps({k: v for k, v in cur.items() if v != defaults[k]}))
        return cur

    def reset_targets(self) -> dict:
        self.h.put("audit_targets", "")
        return self.targets()

    # ---------------- data ----------------
    def _q(self, sql, args):
        with self.h.lock:
            return self.h.db.execute(sql, args).fetchall()

    def first_ts(self) -> float | None:
        r = self._q("SELECT MIN(ts) FROM quality", ())
        return r[0][0] if r and r[0][0] else None

    def _incidents(self, a, b, now):
        rows = self._q("SELECT id, start, end, kind, worst_rtt, max_loss FROM incidents WHERE start < ? AND COALESCE(end, ?) > ? "
                       "ORDER BY start", (b, now, a))
        return [{"id": r[0], "start": r[1], "end": r[2] if r[2] is not None else now, "ongoing": r[2] is None, "kind": r[3],
                 "worst_rtt": r[4], "max_loss": r[5]} for r in rows]

    def _usage(self, a, b):
        """Bytes through the mobile link per local hour bucket ("YYYY-MM-DD HH")."""
        h0, h1 = datetime.fromtimestamp(a).strftime("%Y-%m-%d %H"), datetime.fromtimestamp(b).strftime("%Y-%m-%d %H")
        return self._q("SELECT hour, down, up FROM usage_hourly WHERE mac = 'WAN' AND hour >= ? AND hour < ? ORDER BY hour", (h0, h1))

    # ---------------- the KPIs for one window ----------------
    def compute(self, a: float, b: float, targets: dict | None = None) -> dict:
        targets = targets or self.targets()
        now = time.time()
        b_eff = min(b, now)
        span = max(1.0, b_eff - a)
        # samples taken on another network (away = 1) say nothing about the home link: that time counts as unobserved
        q = np.array(self._q("SELECT ts, rtt_gw, rtt, jitter, loss, down_bps, up_bps, devices FROM quality "
                             "WHERE ts >= ? AND ts < ? AND away IS NOT 1 ORDER BY ts", (a, b)), dtype=float).reshape(-1, 8)
        incs = self._incidents(a, b, now)
        health = np.array(self._q("SELECT ts, ct_ms, ct_ok, ct_fail, load1, conn_count, conn_max FROM router_health "
                                  "WHERE ts >= ? AND ts < ? ORDER BY ts", (a, b)), dtype=float).reshape(-1, 7)
        radio = np.array(self._q("SELECT ts, endc, lte_sinr, nr_sinr, cell FROM radio WHERE ts >= ? AND ts < ? ORDER BY ts",
                                 (a, b)), dtype=object).reshape(-1, 5)
        speeds = self._q("SELECT ts, down_mbps, up_mbps FROM speedtests WHERE ts >= ? AND ts < ? ORDER BY ts", (a, b))
        usage = self._usage(a, b)

        v: dict = {}
        ts = q[:, 0]
        seen = observed_seconds(ts)
        v["coverage"] = 100 * seen / span if len(ts) else 0.0
        down_s, wifi_s, degr_s = (_overlap(incs, a, b_eff, k) for k in ("down", "wifi", "degraded"))
        base = seen - wifi_s
        v["availability"] = max(0.0, min(100.0, 100 * (1 - down_s / base))) if base > 600 else None
        v["degraded"] = 100 * degr_s / base if base > 600 else None
        downs = [i for i in incs if i["kind"] == "down"]
        for i in downs:
            i["dur"] = min(i["end"], b_eff) - max(i["start"], a)
        counted = [i for i in downs if i["dur"] >= OUTAGE_MIN_S]
        has_q = base > 600
        v["outages"] = float(len(counted)) if has_q else None
        v["mttr"] = statistics.mean(i["dur"] for i in counted) / 60 if counted else None
        v["longest_outage"] = (max((i["dur"] for i in downs), default=0.0) / 60) if has_q else None
        v["mtbf"] = (base - down_s) / 3600 / len(counted) if counted else None
        no_outage = has_q and not counted   # MTTR and MTBF have nothing to measure: they pass

        rtt, jit, loss, gw = q[:, 2], q[:, 3], q[:, 4], q[:, 1]
        ok = ~np.isnan(rtt) & ~np.isnan(jit)
        r_ok = rtt[~np.isnan(rtt)]
        v["latency_p50"], v["latency_p95"] = _pct(r_ok, 50), _pct(r_ok, 95)
        v["jitter"] = _mean(jit[~np.isnan(jit)])
        v["loss"] = _mean(loss[~np.isnan(loss)])
        v["qos_compliance"] = 100 * float(np.mean((rtt[ok] <= QOS_RTT_MS) & (jit[ok] <= QOS_JITTER_MS) & (loss[ok] == 0))) if ok.any() else None
        mos = mos_of(rtt[ok], jit[ok], loss[ok]) if ok.any() else np.array([])
        v["mos"] = _mean(mos)
        v["wifi_p95"] = _pct(gw[~np.isnan(gw)], 95)

        ct = health[:, 1][~np.isnan(health[:, 1])]
        v["router_api_p95"] = _pct(ct, 95)
        tot = np.nansum(health[:, 2]) + np.nansum(health[:, 3])
        v["router_fail"] = 100 * float(np.nansum(health[:, 3]) / tot) if tot else None
        cm = health[:, 5] / np.where(health[:, 6] > 0, health[:, 6], np.nan) if len(health) else np.array([])
        cm = cm[~np.isnan(cm)]
        v["conntrack_peak"] = 100 * float(cm.max()) if len(cm) else None

        endc = np.array([int(x) for x in radio[:, 1]]) if len(radio) else np.array([])
        lte = np.array([x for x in radio[:, 2] if x is not None], dtype=float) if len(radio) else np.array([])
        nr = np.array([x for e, x in zip(radio[:, 1], radio[:, 3]) if e and x is not None], dtype=float) if len(radio) else np.array([])
        drops = int(((endc[:-1] == 1) & (endc[1:] == 0)).sum()) if len(endc) > 1 else 0
        cells = [c for c in radio[:, 4]] if len(radio) else []
        cell_changes = sum(1 for x, y in zip(cells, cells[1:]) if x and y and x != y)
        v["endc"] = 100 * float(endc.mean()) if len(endc) else None
        v["lte_sinr"] = _pct(lte, 50)
        v["nr_sinr"] = _pct(nr, 50)
        rspan = (float(radio[-1, 0]) - float(radio[0, 0])) / 86400 if len(radio) > 1 else 0
        v["nr_drops"] = drops / max(rspan, 1 / 24) if len(endc) > 1 else None

        v["router_restarts"] = self._router_restarts(a, b_eff)
        plan = self._plan(b_eff)
        v["plan_on_track"] = plan["projected_pct"] if plan else None

        kpis = []
        for k, (grp, label, unit, better, *_rest) in KPIS.items():
            st = status_of(k, v.get(k), targets)
            note = None
            if k in ("mttr", "mtbf") and no_outage:
                st, note = "pass", "no outages"
            kpis.append({"note": note, "key": k, "group": grp, "label": label, "unit": unit, "better": better, "value": v.get(k),
                         "target": targets[k]["target"], "warn": targets[k]["warn"], "weight": KPIS[k][6],
                         "sla": KPIS[k][7], "status": st, "what": KPIS[k][8]})
        scored = [x for x in kpis if x["weight"] and x["status"] != "nodata"]
        wsum = sum(x["weight"] for x in scored)
        score = 100 * sum(x["weight"] * {"pass": 1, "warn": 0.5}.get(x["status"], 0) for x in scored) / wsum if wsum else None
        sla_k = [x for x in kpis if x["sla"]]
        sla_known = all(x["status"] != "nodata" for x in sla_k)
        sla_met = all(x["status"] == "pass" for x in sla_k) if sla_known else None

        # ---- extra context (not scored) ----
        tot_down = sum(r[1] or 0 for r in usage)
        tot_up = sum(r[2] or 0 for r in usage)
        dn = q[:, 5][~np.isnan(q[:, 5])]
        info = {
            "data_bytes": tot_down + tot_up, "data_down": tot_down, "data_up": tot_up,
            "peak_hour": max(usage, key=lambda r: (r[1] or 0) + (r[2] or 0))[0] if usage else None,
            "peak_hour_bytes": max(((r[1] or 0) + (r[2] or 0) for r in usage), default=0),
            "peak_down_mbps": float(np.percentile(dn, 99)) * 8 / 1e6 if len(dn) else None,
            "devices_peak": int(np.nanmax(q[:, 7])) if len(q) and not np.isnan(q[:, 7]).all() else None,
            "router_load_p50": _pct(health[:, 4][~np.isnan(health[:, 4])], 50),
            "speedtests": len(speeds),
            "speed_down_p50": statistics.median(s[1] for s in speeds) if speeds else None,
            "speed_up_p50": statistics.median(s[2] for s in speeds) if speeds else None,
            "brief_interruptions": len(downs) - len(counted),
            "wifi_incidents": sum(1 for i in incs if i["kind"] == "wifi"),
            "wifi_s": wifi_s, "down_s": down_s, "degraded_s": degr_s, "observed_s": seen,
            "samples": int(len(ts)), "nr_drops_total": drops, "cell_changes": cell_changes,
            "plan": plan,
        }
        return {"kpis": kpis, "score": score, "grade": grade_of(score), "sla_met": sla_met, "info": info,
                "_q": q, "_incs": incs, "_radio": radio, "_mos": mos, "_usage": usage}

    # ---------------- full weekly report ----------------
    def generate(self, wid: str) -> dict:
        a, b, monday = week_bounds(wid)
        now = time.time()
        targets = self.targets()
        cur = self.compute(a, b, targets)
        pa, pb, _ = week_bounds(week_id(monday - timedelta(days=7)))
        prev_saved = self._saved(week_id(monday - timedelta(days=7)))
        prev = prev_saved or (self._strip(self.compute(pa, pb, targets)) if self.first_ts() and pb > self.first_ts() else None)
        pv = {k["key"]: k for k in prev["kpis"]} if prev else {}
        for k in cur["kpis"]:
            p = pv.get(k["key"])
            k["prev"] = p["value"] if p else None
            k["prev_status"] = p["status"] if p else None
            if k["value"] is not None and k["prev"] is not None:
                d = k["value"] - k["prev"]
                k["delta"] = d
                better = d > 0 if k["better"] == "high" else d < 0
                k["trend"] = "same" if abs(d) < 1e-9 else ("better" if better else "worse")
        rep = {
            "week": wid, "start": a, "end": b, "complete": b <= now, "generated": now,
            "label": f"{monday:%a %d %b} – {(monday + timedelta(days=6)):%a %d %b %Y}",
            "score": cur["score"], "grade": cur["grade"], "sla_met": cur["sla_met"], "kpis": cur["kpis"],
            "info": cur["info"], "groups": GROUPS,
            "prev": {"week": week_id(monday - timedelta(days=7)), "score": prev["score"], "grade": prev["grade"],
                     "sla_met": prev["sla_met"]} if prev else None,
            "daily": self._daily(a, b, cur), "hours": self._hourly(cur), "radio_split": self._radio_split(cur),
            "incidents": [{"start": i["start"], "end": i["end"], "ongoing": i["ongoing"], "kind": i["kind"],
                           "duration_s": min(i["end"], min(b, now)) - max(i["start"], a), "worst_rtt": i["worst_rtt"],
                           "max_loss": i["max_loss"]} for i in cur["_incs"]],
            "traffic": self._traffic(a, b, now), "stability": self._stability(a, min(b, now)),
            "method": {"outage_min_s": OUTAGE_MIN_S, "qos_rtt_ms": QOS_RTT_MS, "qos_jitter_ms": QOS_JITTER_MS,
                       "sample_s": 30, "weights": "pass = full weight, warning = half, fail = 0",
                       "grades": "A ≥ 90, B ≥ 80, C ≥ 70, D ≥ 60, F below"},
        }
        rep["findings"], rep["actions"] = self._findings(rep)
        rep["summary"] = self._summary(rep)
        return rep

    # ---------------- traffic, capacity and stability (sections added 2026-12-06) ----------------
    def _table(self, name: str) -> bool:
        return bool(self._q("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)))

    def _tracking_start(self) -> float | None:
        if not self._table("app_runs"):
            return None
        r = self._q("SELECT MIN(start) FROM app_runs", ())
        return r[0][0] if r and r[0][0] else None

    def _router_restarts(self, a: float, b: float) -> float | None:
        t0 = self._tracking_start()
        if t0 is None or b <= t0 or not self._table("stability_events"):
            return None  # restarts weren't tracked yet in that week
        rows = self._q("SELECT data FROM stability_events WHERE source = 'router' AND kind = 'reboot' AND ts >= ? AND ts < ?", (a, b))
        return float(sum(1 for (d,) in rows if json.loads(d or "{}").get("cause", "").startswith("unexpected")))

    def _plan(self, ref: float) -> dict | None:
        """Where the data plan stands at `ref`: used since the billing day, projected to the period's end."""
        st = self.h.get_settings()
        if not st.get("quota_gb") or not self._table("usage_daily"):
            return None
        d = date.fromtimestamp(ref)
        bd = st["billing_day"]
        start = d.replace(day=bd) if d.day >= bd else (d.replace(day=1) - timedelta(days=1)).replace(day=bd)
        end = (start.replace(day=1) + timedelta(days=32)).replace(day=bd)
        rows = self._q("SELECT SUM(down) + SUM(up) FROM usage_daily WHERE mac = 'WAN' AND day >= ? AND day <= ?",
                       (start.isoformat(), d.isoformat()))
        used = (rows[0][0] or 0) if rows else 0
        elapsed = max(1, (d - start).days + 1)
        left = max(0, (end - d).days - 1)
        projected = used + used / elapsed * left
        quota = st["quota_gb"] * 1e9
        return {"quota_gb": st["quota_gb"], "period_start": start.isoformat(), "period_end": end.isoformat(),
                "used": used, "projected": projected, "projected_pct": 100 * projected / quota, "used_pct": 100 * used / quota}

    def _names(self) -> dict:
        names = {}
        if self._table("seen"):
            names.update({m: h for m, h in self._q("SELECT mac, COALESCE(hostname, type) FROM seen", ()) if h})
        if self._table("names"):
            names.update(dict(self._q("SELECT mac, name FROM names", ())))
        return names

    def _traffic(self, a: float, b: float, now: float) -> dict | None:
        if not self._table("usage_daily") or not self._table("traffic_daily"):
            return None
        d0, d1 = date.fromtimestamp(a), date.fromtimestamp(b - 1)
        wk = lambda x, y: self._q("SELECT SUM(down) + SUM(up) FROM usage_daily WHERE mac = 'WAN' AND day >= ? AND day <= ?",
                                  (x.isoformat(), y.isoformat()))[0][0]
        week = wk(d0, d1) or 0
        # compare only with weeks the WAN counters recorded from their first day (history began part-way through a week)
        first_wan = self._q("SELECT MIN(day) FROM usage_daily WHERE mac = 'WAN'", ())[0][0]
        full = lambda i: bool(first_wan) and (d0 - timedelta(days=7 * i)).isoformat() >= first_wan
        prev = wk(d0 - timedelta(days=7), d1 - timedelta(days=7)) if full(1) else None
        avg4 = [wk(d0 - timedelta(days=7 * i), d1 - timedelta(days=7 * i)) for i in range(1, 5) if full(i)]
        avg4 = [x for x in avg4 if x]
        series = dict(self._q("SELECT day, down + up FROM usage_daily WHERE mac = 'WAN' AND day > ? AND day <= ?",
                              ((d1 - timedelta(days=30)).isoformat(), d1.isoformat())))
        daily30 = [{"day": (d1 - timedelta(days=29 - i)).isoformat(), "bytes": series.get((d1 - timedelta(days=29 - i)).isoformat()),
                    "in_week": d0 <= d1 - timedelta(days=29 - i) <= d1} for i in range(30)]
        names = self._names()

        def top(col, prev_rows):
            cur = self._q(f"SELECT {col}, SUM(bytes) FROM traffic_daily WHERE day >= ? AND day <= ? GROUP BY {col} ORDER BY 2 DESC LIMIT 5",
                          (d0.isoformat(), d1.isoformat()))
            pv = dict(self._q(f"SELECT {col}, SUM(bytes) FROM traffic_daily WHERE day >= ? AND day <= ? GROUP BY {col}",
                              ((d0 - timedelta(days=7)).isoformat(), (d1 - timedelta(days=7)).isoformat()))) if prev_rows else {}
            tot = self._q("SELECT SUM(bytes) FROM traffic_daily WHERE day >= ? AND day <= ?", (d0.isoformat(), d1.isoformat()))[0][0] or 1
            return [{"key": k, "label": names.get(k, k) if col == "mac" else k, "bytes": v, "share": v / tot, "prev": pv.get(k)} for k, v in cur]
        first = self._q("SELECT MIN(day) FROM traffic_daily", ())[0][0]
        prev_ok = bool(first) and first <= (d0 - timedelta(days=7)).isoformat()
        new = []
        if self._table("svc_seen"):
            oldest = self._q("SELECT MIN(first) FROM svc_seen", ())[0][0] or 0
            new = [{"mac": m, "label": names.get(m, m), "service": sv, "first": t}
                   for m, sv, t in self._q("SELECT mac, service, first FROM svc_seen WHERE first >= ? AND first < ? ORDER BY first", (a, b))
                   if t > oldest + 86400 and not sv.startswith("unnamed")][:20]
        spikes = [{"ts": t, "title": ti, "body": bo} for t, ti, bo in
                  self._q("SELECT ts, title, body FROM alerts WHERE category = 'usage_spike' AND ts >= ? AND ts < ? ORDER BY ts", (a, b))] \
            if self._table("alerts") else []
        return {"week_bytes": week, "prev_week_bytes": prev, "avg4_bytes": sum(avg4) / len(avg4) if avg4 else None,
                "daily30": daily30, "top_devices": top("mac", prev_ok), "top_services": top("service", prev_ok),
                "top_categories": top("category", prev_ok), "new_services": new, "spikes": spikes[:10],
                "history_from": first}

    def _stability(self, a: float, b: float) -> dict | None:
        t0 = self._tracking_start()
        out = {"tracked_from": t0, "router_restarts": [], "netcheck_crashes": 0, "pc_crashes": [], "gap_seconds": {},
               "failed_reads": None}
        if self._table("stability_events"):
            for ts, kind, detail, data in self._q("SELECT ts, kind, detail, data FROM stability_events WHERE source = 'router' AND ts >= ? AND ts < ? "
                                                  "ORDER BY ts", (a, b)):
                if kind == "reboot":
                    out["router_restarts"].append({"ts": ts, "detail": detail, "cause": json.loads(data or "{}").get("cause")})
            out["netcheck_crashes"] = self._q("SELECT COUNT(*) FROM stability_events WHERE source = 'netcheck' AND ts >= ? AND ts < ?",
                                              (a, b))[0][0]
        r = self._q("SELECT SUM(ct_fail) FROM router_health WHERE ts >= ? AND ts < ?", (a, b))
        out["failed_reads"] = r[0][0] if r else None
        st = getattr(self, "stability", None)
        if st is not None:
            try:
                out["pc_crashes"] = [{"ts": e["ts"], "why": e.get("why"), "bugcheck": e.get("bugcheck")}
                                     for e in st.pc_events(a, b) if e["kind"] == "unexpected_shutdown" and "bugcheck" in e]
                for g in st.gaps(a):
                    if g["start"] < b:
                        out["gap_seconds"][g["label"]] = out["gap_seconds"].get(g["label"], 0) + min(g["end"], b) - g["start"]
            except Exception as e:
                out["error"] = f"{type(e).__name__}: {e}"
        return out

    @staticmethod
    def _strip(c: dict) -> dict:
        return {k: v for k, v in c.items() if not k.startswith("_")}

    def _daily(self, a, b, cur):
        q, incs, usage = cur["_q"], cur["_incs"], cur["_usage"]
        by_day = {}
        for h, d, u in usage:
            by_day[h[:10]] = by_day.get(h[:10], 0) + (d or 0) + (u or 0)
        out, now = [], time.time()
        day0 = datetime.fromtimestamp(a)
        for n in range(7):
            ds = (day0 + timedelta(days=n))
            d0 = datetime(ds.year, ds.month, ds.day).timestamp()
            d1 = datetime.combine(ds.date() + timedelta(days=1), datetime.min.time()).timestamp()
            if d0 >= now:
                break
            m = (q[:, 0] >= d0) & (q[:, 0] < d1)
            qq = q[m]
            seen = observed_seconds(qq[:, 0])
            de = min(d1, now)
            down, wifi, degr = (_overlap(incs, d0, de, k) for k in ("down", "wifi", "degraded"))
            base = seen - wifi
            rtt, jit, loss = qq[:, 2], qq[:, 3], qq[:, 4]
            ok = ~np.isnan(rtt) & ~np.isnan(jit)
            out.append({
                "date": ds.strftime("%Y-%m-%d"), "label": ds.strftime("%a %d %b"),
                "coverage": 100 * seen / max(1, de - d0),
                "availability": max(0.0, 100 * (1 - down / base)) if base > 600 else None,
                "latency_p50": _pct(rtt[~np.isnan(rtt)], 50), "loss": _mean(loss[~np.isnan(loss)]),
                "jitter": _mean(jit[~np.isnan(jit)]),
                "qos_compliance": 100 * float(np.mean((rtt[ok] <= QOS_RTT_MS) & (jit[ok] <= QOS_JITTER_MS) & (loss[ok] == 0))) if ok.any() else None,
                "outages": sum(1 for i in incs if i["kind"] == "down" and d0 <= i["start"] < d1 and i["end"] - i["start"] >= OUTAGE_MIN_S),
                "degraded_min": degr / 60, "data_bytes": by_day.get(ds.strftime("%Y-%m-%d"), 0),
            })
        return out

    @staticmethod
    def _hourly(cur):
        q = cur["_q"]
        if not len(q):
            return []
        hrs = np.array([datetime.fromtimestamp(t).hour for t in q[:, 0]])
        out = []
        for h in range(24):
            m = hrs == h
            r = q[m, 2][~np.isnan(q[m, 2])]
            l = q[m, 4][~np.isnan(q[m, 4])]
            out.append({"hour": h, "latency_p50": _pct(r, 50), "loss": _mean(l), "samples": int(m.sum())})
        return out

    @staticmethod
    def _radio_split(cur):
        """Latency and loss with the 5G leg attached vs 4G only, matching each sample to the radio reading before it."""
        q, radio = cur["_q"], cur["_radio"]
        if not len(q) or len(radio) < 2:
            return None
        rts = radio[:, 0].astype(float)
        idx = np.searchsorted(rts, q[:, 0], side="right") - 1
        valid = (idx >= 0) & (q[:, 0] - rts[np.clip(idx, 0, None)] <= 120) & ~np.isnan(q[:, 2])
        endc = np.array([int(x) for x in radio[:, 1]])[np.clip(idx, 0, None)]
        out = {}
        for name, flag in (("paired", 1), ("lte_only", 0)):
            m = valid & (endc == flag)
            out[name] = {"samples": int(m.sum()), "latency_p50": _pct(q[m, 2], 50),
                         "loss": _mean(q[m, 4][~np.isnan(q[m, 4])])}
        return out

    # ---------------- plain-language findings and actions ----------------
    def _findings(self, rep):
        k = {x["key"]: x for x in rep["kpis"]}
        st = lambda key: k[key]["status"]
        val = lambda key: k[key]["value"]
        f, acts = [], []
        info = rep["info"]
        if val("coverage") is not None and val("coverage") < KPIS["coverage"][5]:
            f.append(("warning", f"Theta only watched {val('coverage'):.0f}% of the week, so these figures cover part of it."))
            acts.append("Turn on “Start with Windows” (Settings → Theta app) so the next audit covers the whole week.")
        stab, trf = rep.get("stability") or {}, rep.get("traffic") or {}
        pcc = stab.get("pc_crashes") or []
        if pcc:
            bsod = [c for c in pcc if c.get("bugcheck")]
            f.append(("critical", f"This PC froze, crashed or lost power {len(pcc)} time(s) this week"
                      + (f", {len(bsod)} with a blue screen" if bsod else "") + ". That's when Theta stops recording, and it isn't the router."))
            acts.append("For the PC crashes: install Windows and driver updates (chipset, Wi-Fi, graphics), check sleep settings, "
                        "run Windows Memory Diagnostic (mdsched) and check the power supply or battery.")
        own = [r for r in stab.get("router_restarts") or [] if (r.get("cause") or "").startswith("unexpected")]
        if own:
            f.append(("warning", f"The router restarted on its own {len(own)} time(s): " + "; ".join(r["detail"] for r in own[:2])))
            acts.append("If the router keeps restarting on its own, note the times (Router page) and check its power adapter and placement (heat).")
        if trf.get("week_bytes") and trf.get("avg4_bytes"):
            ratio = trf["week_bytes"] / trf["avg4_bytes"]
            if ratio >= 1.5 or ratio <= 0.5:
                f.append(("info", f"Data use was {trf['week_bytes'] / 1e9:.1f} GB, {'up' if ratio > 1 else 'down'} "
                                  f"{abs(ratio - 1) * 100:.0f}% on the 4-week average ({trf['avg4_bytes'] / 1e9:.1f} GB)."))
        plan = (rep.get("info") or {}).get("plan")
        if plan and st("plan_on_track") in ("warn", "fail"):
            f.append(("warning" if st("plan_on_track") == "warn" else "critical",
                      f"At this pace the data plan reaches {plan['projected_pct']:.0f}% of {plan['quota_gb']:g} GB by {plan['period_end']}."))
            acts.append("Pause or limit the biggest users on the Traffic and Devices pages, or schedule big downloads after the billing day.")
        if st("availability") in ("warn", "fail"):
            f.append(("critical" if st("availability") == "fail" else "warning",
                      f"Availability was {val('availability'):.2f}%, under the {k['availability']['target']:g}% target: "
                      f"the internet was down for {_dur(info['down_s'])} in {int(val('outages') or 0)} counted outage(s) "
                      f"and {info['brief_interruptions']} brief interruption(s)."))
            acts.append("Send the outage list (CSV on the Reliability page) to your provider with this report; it shows the router stayed reachable, so the fault is on the mobile network side.")
            acts.append("Consider automatic router recovery (Reliability page) so long outages end without you.")
        elif val("availability") is not None:
            f.append(("good", f"Availability {val('availability'):.2f}% met the {k['availability']['target']:g}% target."))
        if st("longest_outage") == "fail":
            f.append(("critical", f"The longest outage lasted {val('longest_outage'):.0f} min."))
        if st("degraded") in ("warn", "fail"):
            f.append(("warning", f"The connection was very bad (heavy loss or 400+ ms) for {_dur(info['degraded_s'])}, {val('degraded'):.1f}% of the time."))
        hrs = [h for h in rep["hours"] if h["latency_p50"] is not None and h["samples"] >= 20]
        if len(hrs) >= 12:
            worst = sorted(hrs, key=lambda h: -h["latency_p50"])[:3]
            best = min(hrs, key=lambda h: h["latency_p50"])
            if worst[0]["latency_p50"] > 1.5 * best["latency_p50"]:
                f.append(("warning", "Latency depends on the time of day: worst around " +
                          ", ".join(f"{h['hour']:02d}:00 ({h['latency_p50']:.0f} ms)" for h in worst) +
                          f", best around {best['hour']:02d}:00 ({best['latency_p50']:.0f} ms). That pattern points to a busy mobile cell, not your router."))
                acts.append(f"Schedule big downloads and updates for the quiet hours (around {best['hour']:02d}:00).")
        if any(st(x) in ("warn", "fail") for x in ("latency_p50", "latency_p95", "jitter", "qos_compliance", "mos")):
            short = {"latency_p50": "median latency", "latency_p95": "latency spikes", "jitter": "jitter",
                     "qos_compliance": "QoS compliance", "mos": "call quality"}
            bad = [short[x] for x in short if st(x) in ("warn", "fail")]
            f.append(("warning", f"Quality of service missed its targets ({', '.join(bad)}): only {val('qos_compliance') or 0:.0f}% of samples were good enough for video calls and games."))
        if st("loss") in ("warn", "fail"):
            wifi_ok = st("wifi_p95") == "pass"
            f.append(("critical" if st("loss") == "fail" else "warning",
                      f"Packet loss averaged {val('loss'):.2f}% (target {k['loss']['target']:g}%)" +
                      (", while the Wi-Fi hop to the router stayed fast: the loss is on the mobile side." if wifi_ok else ".")))
            acts.append("Use Placement mode (Mobile signal page) to find a spot with better SINR; a window facing the mast usually helps most.")
        rs = rep["radio_split"]
        if rs and rs["lte_only"]["samples"] >= 20 and rs["paired"]["samples"] >= 20 and rs["lte_only"]["latency_p50"] and rs["paired"]["latency_p50"]:
            lo, pa = rs["lte_only"], rs["paired"]
            if lo["latency_p50"] > 1.2 * pa["latency_p50"] or (lo["loss"] or 0) > 2 * (pa["loss"] or 0) + 0.5:
                f.append(("info", f"With 5G dropped to 4G only, median latency was {lo['latency_p50']:.0f} ms and loss {lo['loss'] or 0:.1f}% "
                                  f"vs {pa['latency_p50']:.0f} ms and {pa['loss'] or 0:.1f}% with 5G attached."))
        if st("endc") in ("warn", "fail") or st("nr_drops") in ("warn", "fail") or st("nr_sinr") in ("warn", "fail"):
            f.append(("warning", f"The 5G leg was attached {val('endc') or 0:.0f}% of the time, dropped {info['nr_drops_total']} time(s)"
                                 + (f", median 5G SINR {val('nr_sinr'):.0f} dB" if val("nr_sinr") is not None else "") + "."))
            acts.append("Re-run Placement mode for the 5G leg (n3): it needs a cleaner line of sight than the 4G anchor.")
        if st("lte_sinr") in ("warn", "fail"):
            f.append(("warning", f"The 4G anchor's median SINR was {val('lte_sinr'):.0f} dB, weak for a fixed router."))
        if st("wifi_p95") in ("warn", "fail"):
            f.append(("warning", f"The Wi-Fi hop to the router was slow (95th percentile {val('wifi_p95'):.0f} ms): part of the lag is inside your home."))
            acts.append("Move this PC closer to the router or use 5 GHz Wi-Fi / a cable; see Optimize → Wi-Fi bands.")
        if st("router_api_p95") in ("warn", "fail") or st("router_fail") in ("warn", "fail"):
            f.append(("warning", "The router answered slowly or failed reads: it was overloaded at times."))
            acts.append("Restart the router at a quiet hour and check Devices for anything opening many connections.")
        if st("conntrack_peak") in ("warn", "fail"):
            f.append(("warning", f"The connection table peaked at {val('conntrack_peak'):.0f}% of its limit."))
        worse = [x for x in rep["kpis"] if x.get("trend") == "worse" and x["weight"] and x["status"] != x.get("prev_status")]
        if rep["prev"]:
            if worse:
                f.append(("info", "Worse than the week before: " + ", ".join(x["label"] for x in worse[:4]) + "."))
            fixed = [x for x in rep["kpis"] if x["status"] == "pass" and x.get("prev_status") in ("warn", "fail")]
            if fixed:
                f.append(("good", "Back on target this week: " + ", ".join(x["label"] for x in fixed[:4]) + "."))
        if not acts:
            acts.append("Nothing to fix this week. Keep Theta running so next week's audit has full coverage.")
        return [{"level": lv, "text": t} for lv, t in f], list(dict.fromkeys(acts))

    @staticmethod
    def _summary(rep):
        k = {x["key"]: x for x in rep["kpis"]}
        n = {s: sum(1 for x in rep["kpis"] if x["weight"] and x["status"] == s) for s in ("pass", "warn", "fail")}
        if rep["score"] is None:
            return "Not enough measurements this week for an audit."
        sla = {True: "met the SLA", False: "did not meet the SLA", None: "can't be judged against the SLA yet"}[rep["sla_met"]]
        s = (f"{'This week so far' if not rep['complete'] else 'This week'} the connection scored {rep['score']:.0f}/100 (grade {rep['grade']}) and {sla}. "
             f"{n['pass']} KPIs on target, {n['warn']} close, {n['fail']} missed. ")
        if k["availability"]["value"] is not None:
            s += f"Availability {k['availability']['value']:.2f}%, median latency {k['latency_p50']['value'] or 0:.0f} ms, packet loss {k['loss']['value'] or 0:.2f}%."
        if rep["prev"] and rep["prev"]["score"] is not None:
            d = rep["score"] - rep["prev"]["score"]
            s += f" {'Up' if d > 0 else 'Down'} {abs(d):.0f} points on the week before." if abs(d) >= 1 else " About the same as the week before."
        return s

    # ---------------- storage ----------------
    def _saved(self, wid: str) -> dict | None:
        r = self._q("SELECT json FROM audit_reports WHERE week = ?", (wid,))
        return json.loads(r[0][0]) if r else None

    def report(self, wid: str | None = None, refresh: bool = False) -> dict:
        wid = wid or week_id(date.today())
        week_bounds(wid)  # validates
        if not refresh:
            saved = self._saved(wid)
            if saved:
                return dict(saved, frozen=True)
        rep = _clean(self.generate(wid))
        if rep["complete"] and rep["score"] is not None:
            with self.h.lock:
                self.h.db.execute("INSERT OR REPLACE INTO audit_reports VALUES (?,?,?,?,?)",
                                  (wid, rep["start"], rep["end"], rep["generated"], json.dumps(rep)))
                self.h.db.commit()
            rep["frozen"] = True
        return rep

    def weeks(self) -> list[dict]:
        first = self.first_ts()
        if not first:
            return []
        saved = {r[0]: json.loads(r[1]) for r in self._q("SELECT week, json FROM audit_reports", ())}
        d, today, out = date.fromtimestamp(first), date.today(), []
        d -= timedelta(days=d.weekday())
        while d <= today:
            wid = week_id(d)
            s = saved.get(wid)
            out.append({"week": wid, "label": f"{d:%d %b} – {(d + timedelta(days=6)):%d %b %Y}", "complete": d + timedelta(days=7) <= today,
                        "saved": s is not None, "score": s["score"] if s else None, "grade": s["grade"] if s else None,
                        "sla_met": s["sla_met"] if s else None})
            d += timedelta(days=7)
        return out[::-1]

    def freeze_finished(self) -> list[dict]:
        """Generate and store every finished week that isn't stored yet. Returns the new reports."""
        new = []
        for w in self.weeks():
            if w["complete"] and not w["saved"]:
                rep = self.report(w["week"])
                if rep.get("frozen"):
                    new.append(rep)
        return new


def _clean(o):
    if isinstance(o, dict):
        return {str(k): _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, (np.floating, float)):
        f = float(o)
        return None if f != f or f in (float("inf"), float("-inf")) else f
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.bool_):
        return bool(o)
    return o


def _dur(s: float) -> str:
    s = int(s or 0)
    if s < 90:
        return f"{s} s"
    h, m = divmod(s // 60, 60)
    return f"{h} h {m} min" if h else f"{m} min"


# ---------------- exports ----------------
def fmt(v, unit: str) -> str:
    if v is None:
        return "–"
    if unit == "%":
        return f"{v:.2f}%" if 99 <= v < 100 else f"{v:.1f}%" if v < 100 else "100%"
    if unit in ("ms", "min"):
        return f"{v:.0f} {unit}" if v >= 10 or unit == "ms" or v == int(v) else f"{v:.1f} {unit}"
    if unit == "h":
        return f"{v:.0f} h"
    if unit == "dB":
        return f"{v:.0f} dB"
    if unit == "/day":
        return f"{v:.1f}/day"
    return f"{v:.2f}" if v < 10 and v != int(v) else f"{v:.0f}"


def fmt_target(k: dict) -> str:
    return ("≥ " if k["better"] == "high" else "≤ ") + fmt(k["target"], k["unit"])


def _fb(b: float) -> str:
    for u in ("B", "KB", "MB", "GB", "TB"):
        if b < 1000:
            return f"{b:.0f} {u}" if u in ("B", "KB") else f"{b:.1f} {u}"
        b /= 1000
    return f"{b:.1f} PB"


def to_csv_rows(rep: dict) -> tuple[list[str], list[list]]:
    head = ["week", "group", "kpi", "unit", "value", "target", "warning_threshold", "status", "previous_week", "trend", "sla_kpi", "weight"]
    rows = [[rep["week"], GROUPS[k["group"]], k["label"], k["unit"], "" if k["value"] is None else round(k["value"], 3),
             fmt_target(k), k["warn"], k["status"], "" if k.get("prev") is None else round(k["prev"], 3), k.get("trend", ""),
             "yes" if k["sla"] else "no", k["weight"]] for k in rep["kpis"]]
    rows.append([rep["week"], "Overall", "Score", "/100", "" if rep["score"] is None else round(rep["score"], 1), "", "", rep["grade"],
                 "" if not rep.get("prev") or rep["prev"]["score"] is None else round(rep["prev"]["score"], 1), "", "", ""])
    rows.append([rep["week"], "Overall", "SLA met", "", {True: "yes", False: "no", None: "unknown"}[rep["sla_met"]], "", "", "", "", "", "", ""])
    return head, rows


STATUS_TXT = {"pass": "Met", "warn": "Close", "fail": "Missed", "nodata": "No data"}


def to_html(rep: dict, pdf: bool = False) -> str:
    """A standalone, printable report. `pdf`: the copy Edge prints to a PDF file (light colours, no buttons)."""
    e = html.escape
    ts = lambda t: datetime.fromtimestamp(t).strftime("%a %d %b %H:%M")
    rows = []
    for g, gname in GROUPS.items():
        ks = [k for k in rep["kpis"] if k["group"] == g]
        rows.append(f'<tr class="grp"><th colspan="6">{e(gname)}</th></tr>')
        for k in ks:
            tr = {"better": "▲ better", "worse": "▼ worse", "same": "= same"}.get(k.get("trend"), "")
            rows.append(f'<tr><td>{e(k["label"])}{" <span class=sla>SLA</span>" if k["sla"] else ""}<div class=what>{e(k["what"])}</div></td>'
                        f'<td class=num><b>{e(k.get("note") or fmt(k["value"], k["unit"]))}</b></td><td class=num>{e(fmt_target(k))}</td>'
                        f'<td><span class="st {k["status"]}">{STATUS_TXT[k["status"]]}</span></td>'
                        f'<td class=num>{e(fmt(k.get("prev"), k["unit"]))}</td><td class="tr {k.get("trend", "")}">{tr}</td></tr>')
    daily = "".join(
        f'<tr><td>{e(d["label"])}</td><td class=num>{fmt(d["coverage"], "%")}</td><td class=num>{fmt(d["availability"], "%")}</td>'
        f'<td class=num>{fmt(d["latency_p50"], "ms")}</td><td class=num>{fmt(d["jitter"], "ms")}</td><td class=num>{fmt(d["loss"], "%")}</td>'
        f'<td class=num>{fmt(d["qos_compliance"], "%")}</td><td class=num>{d["outages"]}</td><td class=num>{d["degraded_min"]:.0f} min</td>'
        f'<td class=num>{_fb(d["data_bytes"])}</td></tr>' for d in rep["daily"])
    kind = {"down": "Internet down", "wifi": "Wi-Fi link lost", "degraded": "Bad connection"}
    incs = "".join(
        f'<tr><td>{ts(i["start"])}</td><td>{kind.get(i["kind"], i["kind"])}{" (ongoing)" if i["ongoing"] else ""}</td>'
        f'<td class=num>{_dur(i["duration_s"])}</td><td class=num>{"no reply" if (i["worst_rtt"] or 0) >= 2000 else fmt(i["worst_rtt"], "ms")}</td>'
        f'<td class=num>{fmt(i["max_loss"], "%")}</td></tr>' for i in rep["incidents"]) or '<tr><td colspan=5 class=muted>No incidents this week.</td></tr>'
    finds = "".join(f'<li class="{f["level"]}">{e(f["text"])}</li>' for f in rep["findings"]) or "<li class=good>No issues found.</li>"
    acts = "".join(f"<li>{e(a)}</li>" for a in rep["actions"])
    info = rep["info"]
    sla = {True: ("SLA met", "pass"), False: ("SLA not met", "fail"), None: ("SLA: not enough data", "nodata")}[rep["sla_met"]]
    hrs = [h for h in rep["hours"] if h["latency_p50"] is not None]
    hmax = max((h["latency_p50"] for h in hrs), default=1) or 1
    bars = "".join((f'<div class=hb title="{h["hour"]:02d}:00 · median {h["latency_p50"]:.0f} ms"><i style="height:{max(3, 100 * h["latency_p50"] / hmax):.0f}%"></i>'
                    if h["latency_p50"] is not None else f'<div class=hb title="{h["hour"]:02d}:00 · no data"><i style="height:0"></i>') +
                   f'<span>{h["hour"]:02d}</span></div>' for h in rep["hours"]) if hrs else ""
    rs = rep.get("radio_split")
    rs_html = (f'<p>5G attached: median latency {fmt(rs["paired"]["latency_p50"], "ms")}, loss {fmt(rs["paired"]["loss"], "%")} ({rs["paired"]["samples"]} samples) · '
               f'4G only: {fmt(rs["lte_only"]["latency_p50"], "ms")}, loss {fmt(rs["lte_only"]["loss"], "%")} ({rs["lte_only"]["samples"]} samples).</p>') if rs else ""
    m = rep["method"]
    wk = e(rep["week"])
    buttons = "" if pdf else (f'<div class=btns><a class=btn href="/api/audit/report.pdf?week={wk}" download>Download PDF</a>'
                              '<button onclick="print()">Print</button></div>')
    # Edge prints a temporary file without access to the dashboard's /static route.
    logo = Path(__file__).with_name("static") / "brand" / "5-theta-lockup-light.png"
    lockup = base64.b64encode(logo.read_bytes()).decode("ascii")
    return f"""<!doctype html><html lang=en{" class=print" if pdf else ""}><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>Router audit {e(rep["week"])}</title><style>
:root{{--bg:#fff;--fg:#121211;--mut:#66655f;--line:rgb(45 42 32 / .14);--soft:#f0efe9;--good:#0b6b23;--warn:#815400;--bad:#b02020;--acc:#1f66c4;--on-acc:#fff;--control:#77766e;--radius-card:12px;--radius-control:8px}}
@media screen and (prefers-color-scheme:dark){{:root:not(.print){{color-scheme:dark;--bg:#191917;--fg:#f2f1ed;--mut:#a6a59c;--line:rgb(241 240 231 / .145);--soft:#232321;--good:#2fc45a;--warn:#f4b732;--bad:#ff7676;--acc:#4c96f2;--on-acc:#08182b;--control:#797a70}}}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--fg);font:14px/1.5 "Segoe UI",system-ui,sans-serif}}
main{{max-width:1000px;margin:0 auto;padding:28px 16px 60px}}h1{{font-size:24px;margin:0}}h2{{font-size:16px;margin:28px 0 10px;padding-bottom:6px;border-bottom:1px solid var(--line)}}
.muted,.what{{color:var(--mut)}}.what{{font-size:12px;margin-top:2px}}
.head{{display:flex;justify-content:space-between;gap:16px;flex-wrap:wrap;align-items:flex-start}}
.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px;margin-top:18px}}
.card{{background:var(--soft);border:1px solid var(--line);border-radius:var(--radius-card);padding:12px 14px}}.card .v{{font-size:24px;font-weight:600}}.card .l{{font-size:12px;color:var(--mut)}}
.grade{{font-size:40px;font-weight:700;line-height:1}}.A,.B{{color:var(--good)}}.C,.D{{color:var(--warn)}}.F{{color:var(--bad)}}
table{{width:100%;border-collapse:collapse;font-size:13px}}th,td{{text-align:left;padding:7px 8px;border-bottom:1px solid var(--line);vertical-align:top}}
th{{font-size:12px;color:var(--mut);font-weight:600}}.num{{text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums}}
tr.grp th{{background:var(--soft);color:var(--fg);font-size:13px}}.wrap{{overflow-x:auto}}
.st{{display:inline-block;padding:1px 9px;border-radius:99px;font-size:12px;font-weight:600;white-space:nowrap}}
.st.pass{{background:color-mix(in srgb,var(--good) 16%,transparent);color:var(--good)}}.st.warn{{background:color-mix(in srgb,var(--warn) 18%,transparent);color:var(--warn)}}
.st.fail{{background:color-mix(in srgb,var(--bad) 15%,transparent);color:var(--bad)}}.st.nodata{{background:var(--soft);color:var(--mut)}}
.sla{{font-size:10px;font-weight:700;color:var(--acc);border:1px solid var(--acc);border-radius:4px;padding:0 4px;margin-left:4px}}
.tr.better{{color:var(--good)}}.tr.worse{{color:var(--bad)}}.tr{{font-size:12px;white-space:nowrap}}
ul.f{{padding:0;list-style:none}}ul.f li{{padding:8px 12px;margin:6px 0;border-radius:8px;background:var(--soft);border-left:3px solid var(--mut)}}
ul.f li.critical{{border-color:var(--bad)}}ul.f li.warning{{border-color:var(--warn)}}ul.f li.good{{border-color:var(--good)}}ul.f li.info{{border-color:var(--acc)}}
.hours{{display:flex;gap:3px;align-items:flex-end;height:110px;padding-top:6px}}.hb{{flex:1;display:flex;flex-direction:column;align-items:center;height:100%;justify-content:flex-end}}
.hb i{{display:block;width:100%;background:var(--acc);border-radius:3px 3px 0 0;opacity:.8}}.hb span{{font-size:9px;color:var(--mut)}}
button,.btn{{font:inherit;padding:7px 14px;border-radius:var(--radius-control);border:1px solid var(--control);background:var(--soft);color:var(--fg);cursor:pointer;text-decoration:none;display:inline-block}}
button:focus-visible,.btn:focus-visible{{outline:2px solid var(--acc);outline-offset:2px}}
.btn{{background:var(--acc);border-color:var(--acc);color:var(--on-acc);font-weight:600}}.btns{{display:flex;gap:8px;flex-wrap:wrap}}
@page{{size:A4;margin:14mm 12mm}}
html{{-webkit-print-color-adjust:exact;print-color-adjust:exact}}
@media print{{.btns{{display:none}}main{{padding:0;max-width:none}}h2{{break-after:avoid}}tr,.card,ul.f li{{break-inside:avoid}}body{{font-size:12px}}.wrap{{overflow:visible}}}}
.audit-logo{{display:block;width:40mm;height:auto;margin:0 0 4mm;break-after:avoid}}
</style></head><body><main>
<img class="audit-logo" alt="Theta" src="data:image/png;base64,{lockup}">
<div class=head><div><div class=muted>Theta · weekly router performance audit</div><h1>Week {e(rep["week"])}: {e(rep["label"])}</h1>
<div class=muted>Generated {ts(rep["generated"])}{"" if rep["complete"] else " · week in progress, figures so far"}{" · frozen snapshot" if rep.get("frozen") else ""}</div></div>
{buttons}</div>
<div class=cards>
<div class=card><div class=l>Overall score</div><div class="grade {e(rep["grade"])}">{e(rep["grade"])}</div><div class=l>{"–" if rep["score"] is None else f"{rep['score']:.0f}/100"}{"" if not rep.get("prev") or rep["prev"]["score"] is None else f" · last week {rep['prev']['score']:.0f}"}</div></div>
<div class=card><div class=l>SLA verdict</div><div class=v><span class="st {sla[1]}" style="font-size:15px">{sla[0]}</span></div></div>
{"".join(f'<div class=card><div class=l>{e(k["label"])}</div><div class=v>{e(fmt(k["value"], k["unit"]))}</div><div class=l><span class="st {k["status"]}">{STATUS_TXT[k["status"]]}</span> target {e(fmt_target(k))}</div></div>' for k in rep["kpis"] if k["key"] in ("availability", "latency_p50", "loss", "qos_compliance"))}
</div>
<h2>Executive summary</h2><p>{e(rep["summary"])}</p>
<h2>Findings</h2><ul class=f>{finds}</ul>
<h2>Recommended actions</h2><ol>{acts}</ol>
<h2>KPI scorecard</h2><div class=wrap><table><thead><tr><th>KPI</th><th class=num>This week</th><th class=num>Target</th><th>Status</th><th class=num>Last week</th><th>Trend</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div>
<h2>Day by day</h2><div class=wrap><table><thead><tr><th>Day</th><th class=num>Watched</th><th class=num>Availability</th><th class=num>Latency p50</th><th class=num>Jitter</th><th class=num>Loss</th><th class=num>QoS ok</th><th class=num>Outages</th><th class=num>Bad conn.</th><th class=num>Data</th></tr></thead><tbody>{daily}</tbody></table></div>
<h2>Latency by hour of day (median)</h2><div class=hours>{bars or '<span class=muted>No data.</span>'}</div>{rs_html}
<h2>Incident log</h2><div class=wrap><table><thead><tr><th>Start</th><th>Type</th><th class=num>Duration</th><th class=num>Worst latency</th><th class=num>Max loss</th></tr></thead><tbody>{incs}</tbody></table></div>
<h2>Traffic & capacity</h2><table><tbody>
<tr><td>Data through the mobile link</td><td class=num>{_fb(info["data_bytes"])} ({_fb(info["data_down"])} down, {_fb(info["data_up"])} up)</td></tr>
<tr><td>Busiest hour</td><td class=num>{e(info["peak_hour"] or "–")}{f" · {_fb(info['peak_hour_bytes'])}" if info["peak_hour"] else ""}</td></tr>
<tr><td>Peak download rate (99th percentile of 30 s samples)</td><td class=num>{fmt(info["peak_down_mbps"], "")} Mb/s</td></tr>
<tr><td>Speed tests</td><td class=num>{info["speedtests"]}{f" · median ↓ {info['speed_down_p50']:.1f} / ↑ {info['speed_up_p50']:.1f} Mb/s" if info["speedtests"] else ""}</td></tr>
<tr><td>Devices online at peak</td><td class=num>{info["devices_peak"] if info["devices_peak"] is not None else "–"}</td></tr>
<tr><td>Router load (median, 1-min average)</td><td class=num>{fmt(info["router_load_p50"], "")}</td></tr>
<tr><td>4G anchor cell changes · 5G drops</td><td class=num>{info["cell_changes"]} · {info["nr_drops_total"]}</td></tr>
<tr><td>Brief interruptions (&lt; {m["outage_min_s"]} s) · PC-side Wi-Fi incidents</td><td class=num>{info["brief_interruptions"]} · {info["wifi_incidents"]}</td></tr>
</tbody></table>
{_traffic_html(rep, e, ts)}{_stability_html(rep, e, ts)}
<h2>Method</h2><p class=muted>Quality samples every {m["sample_s"]} s (4 pings to 1.1.1.1 plus 1 to the router); outages confirmed with 8.8.8.8 and an HTTPS check.
Outages shorter than {m["outage_min_s"]} s count toward availability but not toward the outage count or MTTR. QoS class: latency ≤ {m["qos_rtt_ms"]} ms,
jitter ≤ {m["qos_jitter_ms"]} ms, no loss. Score: {e(m["weights"])}, weighted by KPI importance; grades {e(m["grades"])}. “SLA met” requires every KPI tagged SLA to be met.
Time Theta wasn't running is left out rather than counted as up or down; monitoring coverage shows how much of the week was watched.</p>
<p class=muted style="margin-top:24px;font-size:11px">Theta weekly audit · {wk} · generated {ts(rep["generated"])} on this PC from Theta's own measurements.</p>
</main></body></html>"""


def _traffic_html(rep: dict, e, ts) -> str:
    t = rep.get("traffic")
    if not t:
        return ""
    d30 = t.get("daily30") or []
    mx = max([d["bytes"] or 0 for d in d30] + [1])
    bars = "".join(f'<div class=hb title="{d["day"]}: {_fb(d["bytes"] or 0)}"><i style="height:{(100 * (d["bytes"] or 0) / mx):.0f}%;'
                   f'{"" if d["in_week"] else "opacity:.35"}"></i><span>{d["day"][8:] if d["in_week"] else ""}</span></div>' for d in d30)

    def change(r):
        if not r.get("prev"):
            return ""
        arrow = "▲" if r["bytes"] >= r["prev"] else "▼"
        return f"{arrow} {abs(r['bytes'] / r['prev'] - 1) * 100:.0f}%"

    def table(rows, head):
        if not rows:
            return ""
        body = "".join(f'<tr><td>{e(str(r["label"]))}</td><td class=num>{_fb(r["bytes"] or 0)}</td>'
                       f'<td class=num>{r["share"] * 100:.0f}%</td><td class=num>{change(r)}</td></tr>' for r in rows)
        return f'<table><thead><tr><th>{head}</th><th class=num>Data</th><th class=num>Share</th><th class=num>vs last week</th></tr></thead><tbody>{body}</tbody></table>'
    plan = (rep.get("info") or {}).get("plan")
    line = f'This week {_fb(t["week_bytes"] or 0)}' + (f' · last week {_fb(t["prev_week_bytes"])}' if t.get("prev_week_bytes") else "") +         (f' · 4-week average {_fb(t["avg4_bytes"])}' if t.get("avg4_bytes") else "")
    plan_html = (f'<p>Data plan: {_fb(plan["used"])} of {plan["quota_gb"]:g} GB used since {plan["period_start"]}; projected '
                 f'{plan["projected_pct"]:.0f}% by {plan["period_end"]}.</p>') if plan else ""
    new = ", ".join(f'{e(n["service"])} ({e(str(n["label"]))})' for n in (t.get("new_services") or [])[:10])
    return (f'<h2>Traffic this week (30-day view)</h2><p>{line}</p><div class=hours>{bars}</div>{plan_html}'
            f'<div class=wrap>{table(t.get("top_devices"), "Top devices")}</div><div class=wrap style="margin-top:10px">{table(t.get("top_services"), "Top apps and services")}</div>'
            + (f'<p class=muted>New this week: {new}.</p>' if new else ""))


def _stability_html(rep: dict, e, ts) -> str:
    s = rep.get("stability")
    if not s:
        return ""
    lbl = {"pc_crash": "PC froze or crashed", "pc_off": "PC off", "pc_sleep": "PC asleep", "netcheck_stopped": "Theta closed",
           "netcheck_crash": "Theta stopped unexpectedly", "not_running": "Theta not running", "unknown": "unknown"}
    gaps = " · ".join(f"{lbl.get(k, k)} {_dur(v)}" for k, v in sorted((s.get("gap_seconds") or {}).items(), key=lambda kv: -kv[1])) or "none"
    rr = "<br>".join(f'{ts(r["ts"])}: {e(r["detail"])}' for r in s.get("router_restarts") or []) or ("none" if s.get("tracked_from") else "not tracked yet")
    pc = "<br>".join(f'{ts(c["ts"])}: {e(c.get("why") or "")}' for c in s.get("pc_crashes") or []) or "never"
    return (f'<h2>Stability</h2><table><tbody><tr><td>Router restarts</td><td>{rr}</td></tr><tr><td>This PC froze or crashed</td><td>{pc}</td></tr>'
            f'<tr><td>Theta crashes</td><td>{s.get("netcheck_crashes") if s.get("tracked_from") else "not tracked yet"}</td></tr>'
            f'<tr><td>Time not recorded</td><td>{gaps}</td></tr><tr><td>Failed router reads</td><td>{s.get("failed_reads") if s.get("failed_reads") is not None else "–"}</td></tr>'
            f'</tbody></table>')


def _browser() -> str | None:
    """Edge ships with Windows; Chrome or Chromium elsewhere. All print HTML to PDF headless."""
    import os
    import shutil
    for p in (r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe", r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe",
              r"%ProgramFiles%\Google\Chrome\Application\chrome.exe", r"%LocalAppData%\Google\Chrome\Application\chrome.exe"):
        p = os.path.expandvars(p)
        if os.path.isfile(p):
            return p
    for name in ("msedge", "chrome", "microsoft-edge", "google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
        if shutil.which(name):
            return shutil.which(name)
    return None


def to_pdf(rep: dict) -> bytes:
    """Render the report with headless Edge/Chrome into an A4 PDF. Raises RuntimeError when that isn't possible."""
    import shutil
    import subprocess
    import tempfile

    from .scanner import NO_WINDOW
    exe = _browser()
    if not exe:
        raise RuntimeError("Microsoft Edge, Google Chrome or Chromium is needed to make the PDF. Open the report and use Print → Save as PDF instead.")
    tmp = Path(tempfile.mkdtemp(prefix="netcheck-pdf-"))
    try:
        src, out = tmp / "report.html", tmp / "report.pdf"
        src.write_text(to_html(rep, pdf=True), encoding="utf-8")
        # its own profile folder, so it never hands the job to an Edge window you have open
        subprocess.run([exe, "--headless=new", "--disable-gpu", "--no-first-run", "--disable-extensions", "--no-pdf-header-footer",
                        f"--user-data-dir={tmp / 'profile'}", f"--print-to-pdf={out}", src.as_uri()],
                       capture_output=True, timeout=90, creationflags=NO_WINDOW)
        if not out.is_file() or out.stat().st_size < 1000:
            raise RuntimeError("The browser didn't produce a PDF. Open the report and use Print → Save as PDF instead.")
        return out.read_bytes()
    except subprocess.TimeoutExpired:
        raise RuntimeError("Making the PDF took too long. Open the report and use Print → Save as PDF instead.") from None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
