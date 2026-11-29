"""A plain-language report over a period (a week by default), to read or to send to the provider.

It reuses the same figures as the answers: connection quality against the previous period, outages with times,
data use and the biggest users, the mobile signal, and what to do about it. The plain-text version keeps every
number, so it can be pasted into an e-mail or a complaint form as is.
"""
import time
from datetime import datetime

import numpy as np

from .answers import HANDLERS, Ctx, deflt, handler
from .nlu import Window
from .words import Answer, dur, fb, fms, fpct, join, plural, vs, when


@handler("report")
def report(c: Ctx) -> Answer:
    d = c.data
    w = next((t for t in c.r.get("times") or [] if not t.future), None) or deflt("week7", c.now)
    prev = Window(w.start - (w.end - w.start), w.start, "the period before")
    a = Answer(f"NetCheck report: {w.label}", "", kind="report")
    # compare with the period before only where NetCheck measured all of it
    q_ok, u_ok = prev.start >= d.first_quality(), prev.start >= d.first_hour()
    st, sp = d.qstats(d.quality(w)), (d.qstats(d.quality(prev)) if q_ok else None)
    lines = []
    if st:
        lines.append(f"Median latency {fms(st['median'])}; 9 out of 10 measurements under {fms(st['p90'])}" +
                     (f" (the period before: {fms(sp['median'])})" if sp and sp["median"] else "") + ".")
        lines.append(f"Packet loss {fpct(st['loss'], 2)} on average; jitter {fms(st['jitter'])}. Wi-Fi hop from this PC to the router: {fms(st['gw'])}.")
    a.section("Connection quality", lines or ["No measurements in this period."])
    u, up = d.uptime(w), (d.uptime(prev) if q_ok else {"pct": None})
    incs = d.incidents(w)
    downs = [i for i in incs if i["kind"] == "down"]
    lines = [f"Internet uptime {u['pct']:.2f}% ({dur(u['down_s'])} down across {plural(len(downs), 'outage')})" + (f"; the period before: {up['pct']:.2f}%" if up["pct"] is not None else "") + "."] if u["pct"] is not None else ["Not enough measurements for uptime."]
    now = time.time()
    for i in sorted(downs, key=lambda i: -((i["end"] or now) - i["start"]))[:5]:
        lines.append(f"Down {datetime.fromtimestamp(i['start']):%a %d %b %H:%M} for {dur((i['end'] or now) - i['start'])}" + (f" (link: {'5G paired' if (i.get('radio') or {}).get('endc') else '4G only'})" if i.get("radio") else "") + ".")
    bad = [i for i in incs if i["kind"] == "degraded"]
    if bad:
        lines.append(f"{plural(len(bad), 'period')} of very bad connection (heavy loss or 400+ ms), {dur(sum((i['end'] or now) - i['start'] for i in bad))} in total.")
    lines.append("“Down” = 1.1.1.1, 8.8.8.8 and an HTTPS check all failed while the router answered (the mobile network wasn't working).")
    a.section("Reliability", lines)
    us = d.usage(w)
    lines = [f"{fb(us['bytes'])} used ({fb(us['down'])} down, {fb(us['up'])} up), about {fb(us['bytes'] / max(1.0, w.hours / 24))} a day" +
             (f"; the period before: {fb(d.usage(prev)['bytes'])}" if u_ok and d.usage(prev)["bytes"] else "") + "."]
    top = d.usage_by_device(w)[:4]
    if top:
        lines.append("Biggest users: " + join([f"{x['name']} ({fb(x['bytes'])})" for x in top]) + ".")
    mo = d.insights().get("month") or {}
    if mo.get("quota_gb"):
        lines.append(f"Data plan: {fb(mo['used'])} of {mo['quota_gb']:g} GB used since {mo['period_start']}" + (f"; at this pace it runs out {mo['quota_date']}." if mo.get("quota_date") else "; on track to last."))
    a.section("Data use", lines)
    rs = d.radio_stats(w)
    if rs:
        days = max(1.0, w.hours / 24)
        a.section("Mobile signal", [f"5G paired {rs['paired']:.0f}% of the time; 5G dropped {plural(len(rs['drops']), 'time')} (about {len(rs['drops']) / days:.0f} a day); "
                                    f"the 4G anchor changed cell {plural(len(rs['cells']), 'time')}.",
                                    f"Typical signal quality (SINR): {rs['lte_sinr']:.0f} dB on 4G, {rs['nr_sinr']:.0f} dB on 5G (13 dB or more is good, below 0 dB is poor)."
                                    if rs["lte_sinr"] is not None and rs["nr_sinr"] is not None else ""])
    recs = []
    dr = (d.insights().get("latency") or {}).get("drivers") or {}
    if dr.get("shares") and not dr.get("unreliable"):
        recs.append(f"What moves latency most here: {dr['shares'][0]['f'].lower()} (SHAP, {dr['shares'][0]['share'] * 100:.0f}%).")
    if rs and rs["nr_sinr"] is not None and rs["nr_sinr"] < 5:
        recs.append("The 5G signal is weak: try a better spot for the router with Placement mode.")
    if downs:
        recs.append("For the provider: the outage times above are when the mobile network didn't answer while the router itself worked. The CSV export on the Reliability page has the full list.")
    if recs:
        a.section("What to do", recs)
    a.say(f"Measured by NetCheck on this PC. {d.coverage(w)}")
    text = [a.d["title"], "=" * len(a.d["title"])]
    for s in a.d["sections"]:
        text += ["", s["title"]] + [f"- {l}" for l in s["lines"] if l]
    text += ["", a.d["lines"][0], f"Generated {datetime.now():%Y-%m-%d %H:%M}."]
    a.d["text"] = "\n".join(text)
    return a.link("#reliability", "Reliability (CSV exports)").follow("Was the internet down this week?", "Why is it slow?")
