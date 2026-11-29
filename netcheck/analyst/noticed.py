"""Things worth knowing, found without being asked, ranked by how much they matter.

Each finding compares a measurement with this network's own normal (the same time of day on previous days), so
"higher than usual" means unusual for you, not for some average household. Findings come with a link to the page
that shows them and a question to ask for more.
"""
import time
from datetime import datetime

import numpy as np

from .answers import deflt
from .data import Data
from .nlu import Window
from .words import dur, fb, fms, fpct, plural, vs, when


def noticed(data: Data) -> list[dict]:
    now, nowdt = time.time(), datetime.now()
    out: list[dict] = []

    def add(score, level, text, href=None, link=None, ask=None, ts=None):
        out.append({"score": score, "level": level, "text": text, "href": href, "link": link, "ask": ask, "ts": ts})

    rel = data.src.reliability() or {}
    cur = rel.get("current")
    if cur:
        add(100, "critical", f"{cur['label'].split(' (')[0]} right now, for {dur(cur['duration_s'])} so far.", "#reliability", "Reliability", "Was the internet down this week?", now)
    day = deflt("day24", nowdt)
    downs = [i for i in data.incidents(day) if i["kind"] == "down" and i.get("end")]
    if downs:
        tot = sum(i["end"] - i["start"] for i in downs)
        longest = max(downs, key=lambda i: i["end"] - i["start"])
        add(60 + min(30, tot / 60), "serious", f"The internet went down {plural(len(downs), 'time')} in the last 24 hours ({dur(tot)} in total); "
            f"the longest was {when(longest['start'])}, for {dur(longest['end'] - longest['start'])}.", "#reliability", "Outage log", "Was the internet down this week?", longest["start"])
    hour = deflt("hour", nowdt)
    st = data.qstats(data.quality(hour))
    if st and st["median"]:
        usual = data.usual_q(hour, "median")
        if usual and st["median"] > max(1.5 * usual, usual + 20):
            add(50 + min(30, st["median"] / usual * 5), "warning", f"Latency in the last hour is {fms(st['median'])}, {vs(st['median'], usual)}.",
                "#insights", "What's behind your lag", "Why is it slow?", now)
        if (st["loss"] or 0) >= 2:
            add(45 + min(30, st["loss"]), "warning" if st["loss"] < 10 else "serious", f"{fpct(st['loss'], 1)} of packets were lost in the last hour.",
                "#mobile", "Mobile signal", "Was there packet loss today?", now)
        if (st["gw"] or 0) > 25:
            add(40, "warning", f"The Wi-Fi between this PC and the router is slow ({fms(st['gw'])}, normally a few ms).", "#optimize", "Optimize", "Is it my Wi-Fi or the internet?", now)
    dr = (data.insights().get("latency") or {}).get("drivers") or {}
    if dr.get("now") and not dr.get("unreliable"):
        top = max(dr["now"]["parts"], key=lambda p: p["ms"])
        if top["ms"] >= 15:
            val = f" ({top['value']})" if top.get("value") else ""
            add(42, "warning", f"Right now {top['f'].lower()}{val} adds about {top['ms']:.0f} ms of lag (SHAP).",
                "#insights", "What's behind your lag", "Why is it slow?", now)
    rs = data.radio_stats(day)
    if rs:
        prev = [data.radio_stats(Window(day.start - k * 86400, day.end - k * 86400, "")) for k in range(1, 4)]
        usual_drops = np.median([len(p["drops"]) for p in prev if p]) if any(prev) else None
        n = len(rs["drops"])
        if n >= 5 and (usual_drops is None or n > 1.5 * max(usual_drops, 1)):
            add(35 + min(25, n), "warning", f"5G dropped {plural(n, 'time')} in the last 24 hours" + (f", more than usual ({usual_drops:.0f})" if usual_drops is not None else "") + ".",
                "#mobile", "Mobile signal", "Why does 5G keep dropping?", rs["drops"][-1])
    r = data.src.radio_now()
    if r:
        g = ((r.get("nr") or {}).get("grades") or {}).get("sinr") if r.get("endc") else ((r.get("lte") or {}).get("grades") or {}).get("sinr")
        if g == "poor":
            add(38, "warning", f"The {'5G' if r.get('endc') else '4G'} signal is poor right now: moving the router could help.", "#mobile", "Placement mode", "Where should I put the router?", now)
    today = deflt("today", nowdt)
    u = data.usage(today)["bytes"]
    uu = data.usual_usage(today)
    if u > 5e8 and uu and u > 1.6 * uu:
        add(30, "warning", f"The network has used {fb(u)} today, {vs(u, uu, 'B', higher_is_worse=False)} by this time of day.", "#insights", "Usage", "Who uses the most data?", now)
    mo = data.insights().get("month") or {}
    if mo.get("quota_gb") and mo.get("quota_date"):
        add(55, "serious" if mo["quota_date"] == "already used up" else "warning",
            f"At this pace the data plan runs out {mo['quota_date']}, before the period ends {mo['period_end']}.", "#insights", "Data plan", "Will my data last the month?", now)
    for a in ((data.insights().get("devices") or {}).get("anomalies") or [])[:2]:
        if a.get("ts") and now - a["ts"] < 86400:
            add(33, "warning", f"{a['name']} used {fb(a['bytes'])} on {a['t']}, about {max(2, round(a['bytes'] / max(a['typical'], 1e6)))}× its usual.",
                "#devices", "Devices", f"How much did {a['name']} use today?", a["ts"])
    new = [x for x in data.devices() if (x.get("first_seen") or 0) > now - 86400 and not x.get("is_self")]
    if new:
        add(28, "warning", f"New on the Wi-Fi in the last 24 hours: {', '.join(x['name'] for x in new[:3])}.", "#devices", "Devices", "Any new devices?", max(x["first_seen"] for x in new))
    sp = data.src.hist.speeds(10)
    if len(sp) >= 4 and sp[0]["down_mbps"] and now - sp[0]["at"] < 86400:
        med = float(np.median([s["down_mbps"] for s in sp[1:] if s["down_mbps"]]))
        if sp[0]["down_mbps"] < 0.6 * med:
            add(30, "warning", f"The last speed test ({sp[0]['down_mbps']} Mb/s) was well below your usual {med:.1f} Mb/s.", "#reliability", "Speed tests", "How fast is my internet?", sp[0]["at"])
    o = data.src.optimize() or {}
    probs = [f for f in o.get("findings") or [] if f["status"] == "serious"]
    if probs:
        add(25, "warning", f"Optimize found {plural(len(probs), 'problem')}: {probs[0]['title'].lower()}.", "#optimize", "Optimize", "What should I fix?")
    return sorted(out, key=lambda x: -x["score"])
