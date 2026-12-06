"""'Explain' for every chart and card, briefings for each page, and question suggestions.

An explanation starts with what the figure shows in one plain sentence, then reads it: the current values, what stands
out (highs, lows, trend, unusual points), what that means and what to do. Where a topic answer already reads the same
numbers, it's reused, so a chart and a question about it always agree.
"""
import time
from datetime import datetime

import numpy as np

from .answers import HANDLERS, Ctx, deflt
from .words import Answer, dur, fb, fms, fpct, join, plural, vs, when


def run(intent: str, c: Ctx, window=None, details=None) -> Answer:
    r = dict(c.r, intent=intent, times=[window] if window else [], details=details or {}, devices=[], term=None)
    return HANDLERS[intent](Ctx(c.q, r, c.data, c.glossary, c.noticed))


# ---------------------------------------------------------------- figures with their own reading
def conn_check(c: Ctx) -> Answer:
    t = c.data.src.test()
    if not t or not t.get("verdict"):
        return Answer("No connection check yet").say("Press “Run check” on the Connection page: it takes about 15 seconds.")
    v = t["verdict"]
    a = Answer(f"Last check: {v['text']}", v["level"])
    a.say(f"Run {when(t['at'])}: 10 pings each to the router, 1.1.1.1 and 8.8.8.8, DNS lookups and loading an HTTPS page.")
    bad = [x for x in v.get("checks") or [] if x["level"] != "good"]
    a.say(("What set the verdict: " + join([f"{x['label'].lower()} {x['value']} ({x['rule']})" for x in bad]) + ".") if bad else "Every check passed.")
    dns = [x for x in t.get("dns") or [] if x.get("ok")]
    if dns:
        slow = max(dns, key=lambda x: x["ms"])
        a.say(f"DNS (turning names into addresses) took {min(x['ms'] for x in dns):.0f}–{slow['ms']:.0f} ms" +
              (f"; {slow['server']} is slow, Optimize can compare DNS servers." if slow["ms"] > 200 else "."))
    return a.link("#connection", "Connection")


def conn_router(c: Ctx) -> Answer:
    L = c.data.src.live() or {}
    R = L.get("router") or {}
    if not R.get("logged_in"):
        return Answer("Not logged in to the router", "warning").say("Without the login NetCheck can't see per-device data, the 4G/5G signal or the router's counters.")
    wu, w, s, cov = L.get("wan_usage") or {}, L.get("wan") or {}, L.get("router_system") or {}, L.get("coverage") or {}
    a = Answer("Router: connected", "good")
    a.say(f"Today the whole network used {fb((wu.get('today_down') or 0) + (wu.get('today_up') or 0))}; since the router last started ({dur(s.get('uptime_s'))} ago) "
          f"{fb((w.get('rx_bytes') or 0) + (w.get('tx_bytes') or 0))}.")
    if s.get("load"):
        a.say(f"Router load {s['load'][0]} with {s.get('mem_used_pct')}% of its memory in use.")
    if cov.get("wan", 0) > 2e6:
        a.say(f"Per-device numbers cover {min(100, 100 * cov['attributed'] / cov['wan']):.0f}% of the internet traffic; the rest is the router itself "
              "and traffic its hardware accelerator handles without counting.")
    P = L.get("polling") or {}
    if P.get("ct_interval"):
        a.say(f"NetCheck reads the router's connection table every {P['ct_interval']:.0f} s" + (" (slowed down because the router answers slowly)." if P["ct_interval"] > 10 else "."))
    return a.link("#connection", "Connection")


def mob_sinr(c: Ctx) -> Answer:
    rs = c.data.radio_stats(deflt("day24", datetime.now()))
    if not rs:
        return Answer("No signal readings in the last 24 hours").say("The radio is read from the router every 15 s while NetCheck is logged in to it.")
    ser = np.array([[x[0], np.nan if x[1] is None else x[1], np.nan if x[2] is None else x[2]] for x in rs["series"]], dtype=float)
    a = Answer(f"Typical SINR: {rs['lte_sinr']:.0f} dB on 4G, {rs['nr_sinr']:.0f} dB on 5G"
               if rs["lte_sinr"] is not None and rs["nr_sinr"] is not None else "Signal over the last 24 hours", "")
    for i, leg in ((1, "4G anchor"), (2, "5G leg")):
        v = ser[:, i]
        ok = ~np.isnan(v)
        if ok.any():
            lo = int(np.nanargmin(v))
            a.say(f"{leg}: below 0 dB (poor) {100 * np.mean(v[ok] < 0):.0f}% of the time; lowest {np.nanmin(v):.0f} dB {when(ser[lo, 0])}.")
    a.say(f"Shaded stretches are times on 4G only ({dur(rs['off_min'] * 60)} in total, {plural(len(rs['drops']), 'drop')}). Triangles mark events.")
    a.level("warning" if (rs["nr_sinr"] or 0) < 5 else "good")
    return a.link("#mobile", "Placement mode")


def mob_compare(c: Ctx) -> Answer:
    from .. import radio
    rows = radio.report(c.data.src.hist).get("compare") or []
    if not rows:
        return Answer("Not enough data yet").say("It needs 10+ minutes in each radio state to compare them.")
    by = {r["label"]: r for r in rows}
    a = Answer("Latency by radio state", "")
    pairs = [("5G paired (EN-DC)", "4G only", "on 4G only"), ("5G leg SINR 0 dB or better", "5G leg SINR below 0 dB", "with a poor 5G signal"),
             ("4G anchor SINR 0 dB or better", "4G anchor SINR below 0 dB", "with a poor 4G signal")]
    for good, bad, what in pairs:
        g, b = by.get(good), by.get(bad)
        if g and b and g.get("median") and b.get("median"):
            d = b["median"] - g["median"]
            a.say(f"{what.capitalize()}, median latency was {fms(b['median'])} against {fms(g['median'])} otherwise ({'+' if d >= 0 else '−'}{abs(d):.0f} ms), loss {b['loss']:.1f}% vs {g['loss']:.1f}%.")
    a.say("Each 30-second latency sample is matched to the radio reading just before it. A big difference means the radio explains part of your lag.")
    return a.link("#mobile", "Mobile signal")


def rel_router(c: Ctx) -> Answer:
    H = c.data.src.health() or {}
    s = H.get("series") or []
    if not s:
        return Answer("No router readings yet").say("Fills in while NetCheck is logged in to the router.")
    fails = sum(b["fail"] for b in s)
    worst = max((b for b in s if b.get("ms") is not None), key=lambda b: b["ms"], default=None)
    a = Answer("Router responsiveness, last 24 hours", "warning" if fails > 10 else "good")
    a.say(f"This chart shows how long the router takes to answer NetCheck's heaviest question (its list of connections).")
    if worst:
        a.say(f"The slowest answer was {fms(worst['ms'])} {when(worst['t'])}; {plural(fails, 'read')} failed in 24 hours.")
    if H.get("relogins"):
        a.say(f"The router forgot NetCheck's login {plural(H['relogins'], 'time')}; NetCheck logged in again by itself.")
    return a.say("When the router is slow, NetCheck asks less often (up to every 60 s) so it doesn't make things worse.").link("#reliability", "Reliability")


def rel_alerts(c: Ctx) -> Answer:
    al = (c.data.src.reliability() or {}).get("alerts") or []
    if not al:
        return Answer("No alerts yet", "good").say("Alerts appear here (and as Windows notifications if switched on in Settings).")
    week = [x for x in al if x["ts"] > time.time() - 7 * 86400]
    kinds = {}
    for x in week:
        kinds[x["category"]] = kinds.get(x["category"], 0) + 1
    names = {"outage": "outage", "quota": "data plan", "new_device": "new device", "usage_spike": "usage spike", "degraded": "bad connection"}
    a = Answer(f"{plural(len(week), 'alert')} in the last 7 days", "")
    if kinds:
        a.say("By kind: " + join([f"{plural(n, names.get(k, k) + ' alert')}" for k, n in kinds.items()]) + ".")
    a.say(f"The latest: “{al[0]['title']}” {when(al[0]['ts'])}. {al[0]['body']}")
    return a.link("#settings", "Notification settings")


def ins_tiles(c: Ctx) -> Answer:
    ins = c.data.insights()
    fc, mo, st = ins.get("forecast") or {}, ins.get("month") or {}, ((ins.get("latency") or {}).get("stats") or {})
    a = Answer("The headline numbers", "")
    if fc.get("today_so_far") is not None:
        a.say(f"Today so far {fb(fc['today_so_far'])}; the forecast for the whole day is {fb(fc.get('today_predicted'))}.")
    if mo:
        a.say(f"This billing period {fb(mo['used'])}, projected {fb(mo['projected'])} by {mo['period_end']}" + (f"; {fb(max(mo.get('quota_left') or 0, 0))} of the plan left." if mo.get("quota_gb") else "."))
    if st.get("median") is not None:
        a.say(f"Latency over 24 hours: median {fms(st['median'])}, 95% of the time under {fms(st.get('p95'))}; online {fpct(st.get('availability'), 1)} of samples.")
    ld = (ins.get("latency") or {}).get("load") or {}
    if ld.get("slope") is not None:
        a.say(f"Each Mb/s of traffic adds about {ld['slope']:.1f} ms of latency" + (", so traffic barely matters on your line." if ld["slope"] < 0.5 else "."))
    return a.say("The “i” on each tile shows its exact formula with your numbers.").link("#insights", "Insights")


def ins_fcwhy(c: Ctx) -> Answer:
    ex = ((c.data.insights().get("forecast") or {}).get("explain")) or {}
    if ex.get("method") == "formula":
        return Answer("The forecast is an average for now").say(f"The model trains after 48 hours of history ({ex.get('measured_hours')} so far); until then it's the router's average, shown as a formula.")
    if not ex.get("hours"):
        return Answer("No forecast explanation yet").say("It appears once the forecaster has trained.")
    h = ex["hours"][0]
    a = Answer(f"Next hour: about {fb(h['pred'])}", "")
    a.say(f"A typical hour is {fb(ex['base'])}. For the next hour, " + join([f"{p['f'].lower()} {'raises' if p['factor'] >= 1 else 'lowers'} it ×{p['factor']:.2f}" for p in h["parts"][:3]]) + " (SHAP).")
    a.say("Overall the forecast relies most on " + join([f"{s['f'].lower()} ({s['share'] * 100:.0f}%)" for s in ex["importance"][:3]]) + ".")
    dep = ex.get("dependence") or {}
    if dep.get("hour"):
        hi, lo = max(dep["hour"], key=lambda d: d["factor"]), min(dep["hour"], key=lambda d: d["factor"])
        a.say(f"The busiest hour of the day is around {hi['v']:02d}:00 (×{hi['factor']:.2f}), the quietest around {lo['v']:02d}:00 (×{lo['factor']:.2f}).")
    return a.link("#insights", "Why this forecast?")


def ins_drivers(c: Ctx) -> Answer:
    dr = ((c.data.insights().get("latency") or {}).get("drivers")) or {}
    if not dr:
        return Answer("Still learning").say("It needs 2 hours of latency samples.")
    f = dr.get("fit") or {}
    if dr.get("unreliable"):
        return Answer("Not reliable yet", "").say(f"On samples it didn't train on, it was off by {f.get('mae', 0):.0f} ms against {f.get('naive_mae', 0):.0f} ms for always guessing your usual latency, so it shows no causes yet.")
    if not dr.get("shares"):
        return Answer("Explanations unavailable", "").say("Install the shap Python package to see each condition's share of your latency.")
    a = Answer(f"{dr['shares'][0]['f']} moves your latency most", "")
    a.say("What moves your latency (SHAP): " + join([f"{s['f'].lower()} {s['share'] * 100:.0f}%" for s in dr["shares"][:4]]) + ".")
    if dr.get("now"):
        up = [p for p in dr["now"]["parts"] if p["ms"] >= 2]
        a.say(("Right now " + join([f"{p['f'].lower()} adds {p['ms']:.0f} ms" for p in up[:3]]) + ".") if up else "Right now nothing adds much latency.")
    a.say(f"Trust: {f.get('skill', 0) * 100:.0f}% better than always guessing your usual latency, on samples it didn't train on. It shows association, not proof of cause.")
    return a.link("#insights", "What's behind your lag")


def ins_heatmap(c: Ctx) -> Answer:
    hm = ((c.data.insights().get("devices") or {}).get("heatmap")) or {}
    g = hm.get("grid") or []
    cells = [(v, d, h) for d, row in enumerate(g) for h, v in enumerate(row) if v is not None]
    if not cells:
        return Answer("No usage recorded yet").say("Needs the router login.")
    v, d, h = max(cells)
    a = Answer(f"Busiest hour: {hm['days'][d]} {h:02d}:00 ({fb(v)})", "")
    cols = {i: np.mean([row[i] for row in g if row[i] is not None]) for i in range(24) if any(row[i] is not None for row in g)}
    quiet = sorted(cols, key=cols.get)[:3]
    a.say("Each square is one hour of whole-network data use: darker means more.",
          f"The network is usually quietest around {join([f'{x:02d}:00' for x in sorted(quiet)])}: a good time for big downloads.")
    miss = sum(1 for row in g for x in row if x is None)
    if miss:
        a.say(f"{plural(miss, 'hatched square')}: NetCheck wasn't running then.")
    return a.link("#insights", "Insights")


def ins_scatter(c: Ctx) -> Answer:
    ld = ((c.data.insights().get("latency") or {}).get("load")) or {}
    if ld.get("slope") is None:
        return Answer("Still learning").say("It needs moments with more than 1 Mb/s of traffic to learn how traffic affects latency.")
    a = Answer(f"Each Mb/s of traffic adds {ld['slope']:.1f} ms", "")
    a.say("Each dot is a 30-second moment: how busy the network was (across) and the latency (up). The line is the fitted trend.",
          f"With an idle line, latency is about {fms(ld['intercept'])}; at 10 Mb/s about {fms(ld['at'].get('10') or ld['at'].get(10))}.",
          f"The fit explains {max(ld['r2'], 0) * 100:.0f}% of the ups and downs (R²), so " + ("traffic is a big part of your lag." if ld["r2"] > 0.3 else "most of your lag comes from elsewhere (the mobile network)."))
    return a.link("#insights", "Insights")


def ins_andrivers(c: Ctx) -> Answer:
    L = c.data.insights().get("latency") or {}
    drv = L.get("anomaly_drivers")
    if not drv:
        return Answer("Nothing to explain yet").say(L.get("anomaly_rule") and f"The detector is still learning; incidents come from a rule: {L['anomaly_rule']}." or "It needs some unusual moments first.")
    t = L.get("typical") or {}
    a = Answer(f"Unusual moments are mostly about {drv['shares'][0]['f'].lower()}", "")
    a.say("Across " + plural(drv["of"], "unusual 30-s sample") + " in 7 days, what made them stand out (SHAP): " + join([f"{s['f'].lower()} {s['share'] * 100:.0f}%" for s in drv["shares"][:4]]) + ".")
    if t:
        a.say(f"Normal for your line: latency {fms(t.get('rtt'))}, jitter {fms(t.get('jitter'))}, loss {fpct(t.get('loss'), 1)}, Wi-Fi hop {fms(t.get('rtt_gw'))}.")
    return a.link("#insights", "Unusual activity")


def ins_clusters(c: Ctx) -> Answer:
    cl = ((c.data.insights().get("devices") or {}).get("clusters")) or []
    if not cl:
        return Answer("Not enough devices yet").say("Groups appear once 4 devices have 3+ hours of data.")
    groups = {}
    for x in cl:
        groups.setdefault(x["label"], []).append(x["name"])
    a = Answer(f"{plural(len(groups), 'behaviour group')}", "")
    for lab, members in groups.items():
        why = next((x.get("label_why") for x in cl if x["label"] == lab), "")
        a.say(f"{lab}: {join(members[:4])}{' and more' if len(members) > 4 else ''}" + (f" — named so because {why}." if why else "."))
    return a.say("Devices are grouped by when and how much they use the internet (KMeans).").link("#insights", "Device groups")


FIGS = {
    "ov-net": ("Internet card", "The newest 30-second measurement (latency to the internet, the Wi-Fi hop to the router, packet loss) and the verdict of the last full check.", lambda c: run("wifi_or_internet", c)),
    "ov-sig": ("Mobile signal card", "How well the router hears the mobile tower on its 4G and 5G connections.", lambda c: run("signal", c)),
    "ov-up": ("Uptime card", "The share of time the internet worked, over 24 hours, 7 days and 30 days.", lambda c: run("uptime", c, deflt("day24", datetime.now()))),
    "ov-data": ("Data use card", "How much data the whole network used today and this billing period.", lambda c: run("plan" if (c.data.insights().get("month") or {}).get("quota_gb") else "data_used", c)),
    "ov-dev": ("Devices card", "How many devices are online, and which used the most data today.", lambda c: run("top_devices", c)),
    "ov-opt": ("Optimize card", "What the last Optimize analysis found to improve.", lambda c: run("optimize", c)),
    "ov-alerts": ("Recent alerts", "The latest alerts NetCheck raised.", rel_alerts),
    "conn-check": ("Connection check", "A full test of the connection: pings to the router and two internet servers, DNS and a web page.", conn_check),
    "conn-router": ("Router card", "The router's own counters and how NetCheck reads them.", conn_router),
    "mob-now": ("Mobile link", "The live readings of the 4G anchor and the 5G leg.", lambda c: run("signal", c)),
    "mob-sinr": ("SINR chart", "Signal quality (SINR) of both connections over the last 24 hours; higher is better, below the red line is poor.", mob_sinr),
    "mob-compare": ("Radio vs. lag", "Whether latency and loss are worse in some radio states (4G only, weak signal).", mob_compare),
    "mob-events": ("Link events", "When the 5G leg dropped or came back, and when the 4G anchor changed cell.", lambda c: run("drops_5g", c)),
    "dev-table": ("Devices table", "Every device on your Wi-Fi with its data use.", lambda c: run("devices_online", c)),
    "rel-uptime": ("Uptime tiles", "The share of time the internet worked over 24 hours, 7 days and 30 days.", lambda c: run("uptime", c)),
    "rel-outages": ("Outage log", "Every time the internet went down, or the connection was very bad, in the last 30 days.", lambda c: run("outages", c, deflt("month30", datetime.now()))),
    "rel-speed": ("Speed test history", "The results of your speed tests.", lambda c: run("speed", c)),
    "rel-router": ("Router responsiveness", "How quickly the router answers NetCheck.", rel_router),
    "rel-alerts": ("Recent alerts", "The latest alerts NetCheck raised.", rel_alerts),
    "ins-tiles": ("Headline numbers", "Today's data, the billing period, latency and the effect of traffic.", ins_tiles),
    "ins-forecast": ("Usage forecast chart", "Data used per hour over the last 48 hours (bars) and the forecast for the next 24 (dashed line, with its range).", lambda c: run("forecast", c)),
    "ins-fcwhy": ("Why this forecast?", "How much each input raised or lowered the forecast (SHAP).", ins_fcwhy),
    "ins-drivers": ("What's behind your lag", "Which conditions go with higher latency, from a model explained with SHAP.", ins_drivers),
    "ins-latency": ("Latency chart", "Latency to the internet and to the router over 24 hours; triangles mark incidents.", lambda c: run("latency", c, deflt("day24", datetime.now()))),
    "ins-throughput": ("Throughput chart", "How much data the whole network moved, over 24 hours.", lambda c: run("traffic", c, deflt("day24", datetime.now()))),
    "ins-heatmap": ("Usage heatmap", "Whole-network data use by day and hour over the last 7 days.", ins_heatmap),
    "ins-hours": ("Best time to game or call", "Latency by hour of the day: the median, and the bad moments.", lambda c: run("best_time", c)),
    "ins-scatter": ("Traffic vs. ping", "How much latency rises when the network is busy.", ins_scatter),
    "ins-share": ("Who uses the data", "Each device's share of the data.", lambda c: run("top_devices", c, deflt("day24", datetime.now()))),
    "ins-anoms": ("Unusual activity", "Incidents and usage spikes the models found.", lambda c: run("unusual", c)),
    "ins-andrivers": ("What makes latency unusual", "Which measurements make moments stand out to the anomaly detector (SHAP).", ins_andrivers),
    "ins-clusters": ("Device behaviour groups", "Devices grouped by how they use the network.", ins_clusters),
    "ins-models": ("Models", "Every model, its status, accuracy and how it's explained.", lambda c: run("trust", c)),
    "opt": ("Optimize", "Checks of your connection and settings, with one-click fixes.", lambda c: run("optimize", c)),
}


def explain(fig: str, c: Ctx) -> dict:
    name, what, fn = FIGS[fig]
    a = fn(c)
    a.d["kind"] = "explain"
    a.d["lines"].insert(0, f"What it shows: {what}")
    a.d["about"] = name
    return a.out()


PAGES = {"overview": "status", "connection": "wifi_or_internet", "mobile": "signal", "devices": "devices_online",
         "reliability": "uptime", "insights": "data_used", "optimize": "optimize", "settings": "status", "help": "capabilities"}

SUGGEST = {
    "overview": ["Why is it slow?", "Anything unusual today?", "How much data did we use today?", "Write me a report for this week"],
    "connection": ["Is it my Wi-Fi or the internet?", "How fast is my internet?", "What was the worst ping today?", "Why is it slow?"],
    "mobile": ["Is my 5G signal good?", "Why does 5G keep dropping?", "Where should I put the router?", "Why is it slow?"],
    "devices": ["Who uses the most data?", "Any new devices?", "Which devices are connected right now?", "How much data did we use today?"],
    "reliability": ["Was the internet down this week?", "How reliable was my internet this week?", "How fast is my internet?", "Write me a report for this week"],
    "insights": ["Will my data last the month?", "How much will we use in the next 24 hours?", "When is the best time for video calls?", "How accurate is the forecast?"],
    "optimize": ["What should I fix?", "Why is it slow?", "Is it my Wi-Fi or the internet?", "Where should I put the router?"],
    "settings": ["What can I ask you?", "How is my internet right now?", "Anything unusual today?"],
    "help": ["What is SINR?", "What is jitter?", "What's the difference between MB and Mb/s?", "What can I ask you?"],
}


def brief(page: str, c: Ctx) -> dict:
    intent = PAGES.get(page, "status")
    if intent == "data_used" and (c.data.insights().get("month") or {}).get("quota_gb"):
        intent = "plan"
    a = run(intent, c, deflt("week7", datetime.now()) if intent == "uptime" else None)
    a.d["kind"] = "brief"
    out = a.out()
    out["noticed"] = [{k: n[k] for k in ("level", "text", "href", "link", "ask")} for n in (c.noticed or [])[:5]]
    return out
