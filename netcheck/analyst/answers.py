"""Answers: one function per topic, written from the live figures.

Each handler reads the measurements for the window the question asked about, compares them with what's usual for
that window, judges them with the same limits as the rest of NetCheck, and writes a few plain sentences, the key
figures (with how each was computed), an optional small chart, links and follow-up questions. Nothing is invented:
when NetCheck has no data for something, the answer says so.
"""
import re
import time
from datetime import datetime, timedelta

import numpy as np

from . import words as W
from .data import Data, dev_name
from .intents import TOPICS
from .nlu import Window
from .words import Answer, dur, fb, fmbps, fms, fpct, join, plural, vs, when

HANDLERS = {}


def handler(name):
    def deco(fn):
        HANDLERS[name] = fn
        return fn
    return deco


class Ctx:
    def __init__(self, question: str, r: dict, data: Data, glossary: list[dict], noticed=None):
        self.q, self.r, self.data, self.glossary, self.noticed = question, r, data, glossary, noticed
        self.now = datetime.now()
        self.det = r.get("details") or {}

    def past(self) -> list[Window]:
        """The question's windows that have already happened; an evening that hasn't started yet means yesterday's."""
        out = []
        for t in self.r.get("times") or []:
            if not t.future:
                out.append(t)
            elif t.key in ("morning", "afternoon", "evening", "night") and t.start - 86400 < time.time():
                out.append(Window(t.start - 86400, min(t.end - 86400, time.time()), "yesterday " + t.key, t.key))
        return out

    def window(self, default: str) -> Window:
        ts = self.past()
        if self.r.get("times") and self.r["times"][0].future and self.r["intent"] == "forecast":
            return self.r["times"][0]
        if ts:
            return self.main_and_other(default)[0]
        return deflt(default, self.now)

    def main_and_other(self, default: str) -> tuple[Window, Window | None]:
        """For comparisons: the window asked about and the one to compare with (None = 'usual')."""
        ts = self.past()
        cmp = self.det.get("compare")
        if len(ts) >= 2:
            return ts[0], (ts[1] if cmp else None)
        if len(ts) == 1 and cmp and not self.det.get("vs_usual"):
            pair = {"yesterday": "today", "lastweek": "thisweek", "lastmonth": "thismonth"}.get(ts[0].key)
            if pair:  # "ping compared to yesterday" = today vs yesterday
                return deflt(pair, self.now), ts[0]
        return (ts[0] if ts else deflt(default, self.now)), None


def deflt(kind: str, now: datetime) -> Window:
    t = now.timestamp()
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    mon = today - timedelta(days=today.weekday())
    return {"now": Window(t - 900, t, "right now (the last 15 minutes)", "now"),
            "half": Window(t - 1800, t, "the last 30 minutes", "half"),
            "hour": Window(t - 3600, t, "the last hour", "hour"),
            "today": Window(today.timestamp(), t, "today", "today"),
            "thisweek": Window(mon.timestamp(), t, f"this week (since {mon:%a %d %b})".replace(" 0", " "), "thisweek"),
            "thismonth": Window(today.replace(day=1).timestamp(), t, "this month", "thismonth"),
            "day24": Window(t - 86400, t, "the last 24 hours", "day24"),
            "week7": Window(t - 7 * 86400, t, "the past 7 days", "week7"),
            "month30": Window(t - 30 * 86400, t, "the past 30 days", "month30")}[kind]


def lat_line(st: dict, usual: float | None, label: str) -> tuple[str, str]:
    word, lvl = W.lat_word(st["median"])
    verb = "is" if label.startswith("right now") else "was"
    return f"latency {label} {verb} {fms(st['median'])} ({word}){', ' + vs(st['median'], usual) if usual else ''}.", lvl


def is_now(w: Window) -> bool:
    return w.end >= time.time() - 120 and w.hours <= 1


def lat_chart(a: Answer, data: Data, w: Window, usual: float | None):
    df = data.quality(w)
    if len(df) < 4:
        return
    step = 300 if w.hours > 2 else 60 if w.hours > 0.4 else 30
    g = df.dropna(subset=["rtt"]).groupby((df["ts"] // step) * step)["rtt"].median()
    a.chart("line", f"Latency, {w.label}", [[float(k), round(float(v), 1)] for k, v in g.items()], "ms", usual, "your usual")


# ---------------------------------------------------------------- right now
@handler("status")
def status(c: Ctx) -> Answer:
    d, now = c.data, time.time()
    rel = d.src.reliability() or {}
    cur = rel.get("current")
    st = d.qstats(d.quality(deflt("now", c.now)))
    usual = d.usual_q(deflt("hour", c.now), "median")
    radio = d.src.radio_now()
    if cur:
        a = Answer(f"{cur['label'].split(' (')[0]} right now", "critical")
        a.say(f"It started {when(cur['start'])} and has lasted {dur(cur['duration_s'])} so far.")
    elif not st:
        a = Answer("No recent measurements", "warning").say("NetCheck hasn't measured in the last 15 minutes. Is it running, and is this PC on the Wi-Fi?")
    else:
        line, lvl = lat_line(st, usual, "right now")
        lw, ll = W.loss_word(st["loss"])
        slow = usual and st["median"] and st["median"] > max(1.3 * usual, usual + 15)
        a = Answer("Slower than usual right now" if slow else "Working normally right now" if lvl == "good" and ll == "good" else "Working, with some problems", W.worst(lvl, ll))
        a.say(line, f"{lw.capitalize()}" + (f" ({fpct(st['loss'], 1)} of pings lost)." if st["loss"] else "."))
        a.fact("Latency now", fms(st["median"]), "Median of the 30-s samples in the last 15 minutes (each the median of 4 pings to 1.1.1.1).")
        a.fact("Packet loss", fpct(st["loss"], 1), "Share of pings to 1.1.1.1 that got no reply, last 15 minutes.")
    if radio:
        nr, lte = radio.get("nr") or {}, radio.get("lte") or {}
        if radio.get("endc"):
            g = (nr.get("grades") or {}).get("sinr")
            a.say(f"The router is on 5G paired with 4G; the 5G signal is {g or 'unknown'} (SINR {nr.get('sinr', '–')} dB).")
            a.level("warning" if g == "poor" else "")
        else:
            a.say(f"The router is on 4G only right now (no 5G leg), with a {((lte.get('grades') or {}).get('sinr')) or 'unknown'} 4G signal.").level("warning")
    u = d.usage(deflt("today", c.now))
    if u["bytes"]:
        uu = d.usual_usage(deflt("today", c.now))
        a.say(f"Today the network has used {fb(u['bytes'])}" + (f", {vs(u['bytes'], uu, 'B', higher_is_worse=False)} by this time of day" if uu else "") + ".")
        a.fact("Data today", fb(u["bytes"]), "Whole network since midnight, from the router's internet counters.")
    on = [x for x in d.devices() if x.get("online")]
    if on:
        a.fact("Devices online", str(len(on)), "Answered the last network scan or have internet connections right now.")
    if c.noticed:
        top = [n for n in c.noticed if n["level"] in ("warning", "serious", "critical")][:2]
        if top:
            a.say("Worth knowing: " + "; ".join(n["text"].rstrip(".") for n in top) + ".")
    a.link("#overview", "Overview")
    return a.follow("Why is it slow?" if a.d["level"] not in ("good", "") else "Anything unusual today?",
                    "How much data did we use today?", "Is my 5G signal good?").basis(d.coverage(deflt("now", c.now)))


@handler("why_slow")
def why_slow(c: Ctx) -> Answer:
    d = c.data
    w = c.window("half")
    df = d.quality(w)
    st = d.qstats(df)
    if not st or st["median"] is None:
        return Answer(f"No latency measurements for {w.label}", "").say("NetCheck needs to be running to measure. Try a wider time, like “why was it slow today?”.")
    usual = d.usual_q(w, "median")
    elevated = (usual and st["median"] > max(1.3 * usual, usual + 15)) or st["median"] > 150 or (st["loss"] or 0) > 1 or (st["jitter"] or 0) > 30
    causes = []  # (ms or None, sentence, (href, link text))
    dr = (d.insights().get("latency") or {}).get("drivers") or {}
    if dr.get("shares") and not dr.get("unreliable"):
        if is_now(w) and dr.get("now"):
            parts = {p["f"]: (p["ms"], p.get("value")) for p in dr["now"]["parts"]}
        else:  # average extra latency per cause over the hours of the window
            hs = [h for h in dr.get("hours", []) if w.start <= datetime.strptime(h["t"], "%Y-%m-%d %H").timestamp() < w.end]
            parts = {g: (float(np.mean([h["extra"].get(g, 0) for h in hs])), None) for g in dr.get("groups", [])} if hs else {}
        for g, (ms, val) in sorted(parts.items(), key=lambda kv: -kv[1][0]):
            if ms >= 3:
                causes.append((ms, f"{g.lower()}{f' ({val})' if val else ''} added about {ms:.0f} ms", _advice(g)))
    if (st["gw"] or 0) > 20 or (st["gw_noreply"] or 0) > 5:
        causes.append((None, f"the Wi-Fi between this PC and the router is slow ({fms(st['gw'])}, normally a few ms)", ("#optimize", "Optimize: Wi-Fi")))
    if (st["loss"] or 0) > 1:
        causes.append((None, f"{fpct(st['loss'], 1)} of packets were lost, which forces resends", ("#mobile", "Mobile signal")))
    rs = d.radio_stats(w)
    if rs and rs["paired"] is not None and rs["paired"] < 80:
        causes.append((None, f"the router was on 4G only {100 - rs['paired']:.0f}% of the time", ("#mobile", "Mobile signal")))
    if st["mbps"] and st["mbps"] > 3:
        top = d.usage_by_device(w)[:1]
        causes.append((None, f"the network was busy ({fmbps(st['mbps'])} on average{', mostly ' + top[0]['name'] if top else ''})", ("#devices", "Devices")))
    incs = d.incidents(w)
    line, lvl = lat_line(st, usual, w.label)
    if not elevated:
        a = Answer(f"Latency {'is' if is_now(w) else 'was'} normal {W.during(w)}", "good").say(line)
        a.say("Nothing on the network side explains a slowdown. If something still feels slow, it may be that website or app, "
              "or that device's own Wi-Fi: NetCheck measures from this PC.")
        if causes:
            a.say("Small effects: " + join([x[1] for x in causes[:2]]) + ".")
    else:
        a = Answer(f"Slower than usual {W.during(w)}" if usual and st["median"] > usual * 1.3 else f"The connection {'is' if is_now(w) else 'was'} struggling {W.during(w)}", W.worst(lvl, "warning"))
        a.say(line)
        if causes:
            shap = [x for x in causes if x[0] is not None]
            if shap:
                a.say("According to the latency model (SHAP), the biggest factors were: " + join([x[1] for x in shap[:3]]) + ".")
            other = [x for x in causes if x[0] is None]
            if other:
                a.say("Also: " + join([x[1] for x in other[:3]]) + ".")
        else:
            a.say("None of the things NetCheck measures (traffic, Wi-Fi, 5G signal) explain it, so it's likely the mobile network itself: a busy cell or the operator.")
        if incs:
            a.say(f"There {'was' if len(incs) == 1 else 'were'} {plural(len(incs), 'incident')} in this period: " + join([f"{i['label'].split(' (')[0].lower()} {when(i['start'])}" for i in incs[:3]]) + ".")
        for _, _, (href, txt) in causes[:3]:
            a.link(href, txt)
    a.fact("Latency", fms(st["median"]), f"Median of {st['n']} 30-s samples in {W.during(w)}.")
    if usual:
        a.fact("Usual", fms(usual), "Median latency for the same time of day over the previous 7 days.")
    a.fact("Wi-Fi hop", fms(st["gw"]), "Median ping from this PC to the router.")
    a.fact("Packet loss", fpct(st["loss"], 1), "Share of pings to 1.1.1.1 that got no reply.")
    lat_chart(a, d, w if w.hours >= 0.5 else deflt("hour", c.now), usual)
    b = d.coverage(w)
    if dr.get("fit") and not dr.get("unreliable"):
        b += f" Causes come from the latency drivers model, which predicts {dr['fit']['skill'] * 100:.0f}% better than guessing your usual latency."
    return a.basis(b).follow("Is it my Wi-Fi or the internet?", "Is my 5G signal good?", "Who uses the most data?", "When is the best time for calls?")


def _advice(group: str) -> tuple[str, str]:
    return {"5G signal (SINR)": ("#mobile", "Placement mode"), "4G signal (SINR)": ("#mobile", "Placement mode"),
            "5G paired": ("#mobile", "Mobile signal"), "Network traffic": ("#devices", "Who uses the data"),
            "Wi-Fi hop to router": ("#optimize", "Optimize: Wi-Fi"), "Time of day": ("#insights", "Best time to go online"),
            "Devices online": ("#devices", "Devices")}.get(group, ("#insights", "Insights"))


@handler("wifi_or_internet")
def wifi_or_internet(c: Ctx) -> Answer:
    d = c.data
    w = c.window("half")
    st = d.qstats(d.quality(w))
    if not st:
        return Answer(f"No measurements for {w.label}").say("NetCheck needs to be running to compare the Wi-Fi with the internet.")
    usual = d.usual_q(w, "median")
    wifi_bad = (st["gw"] or 0) > 20 or (st["gw_p90"] or 0) > 60 or (st["gw_noreply"] or 0) > 5
    inet_bad = (st["median"] or 999) > 150 or (st["loss"] or 0) > 1 or bool(usual and st["median"] and st["median"] > max(1.3 * usual, usual + 15))
    hop = f"this PC reaches the router in {fms(st['gw'])}" + (f" (no reply {fpct(st['gw_noreply'])} of the time)" if st["gw_noreply"] else "")
    inet = f"the internet answers in {fms(st['median'])}" + (f" with {fpct(st['loss'], 1)} loss" if st["loss"] else "")
    if wifi_bad and inet_bad:
        a = Answer("Both: the Wi-Fi and the internet", "serious").say(f"{W.cap(hop)}, which is slow for Wi-Fi, and {inet}.")
    elif wifi_bad:
        a = Answer("It's the Wi-Fi in your home", "warning").say(f"{W.cap(hop)}, which is slow (it's normally a few ms), while {inet}.",
                                                              "Try moving closer to the router, or the 5 GHz band.")
        a.link("#optimize", "Optimize: Wi-Fi")
    elif inet_bad:
        a = Answer("It's the internet side, not your Wi-Fi", "warning").say(f"{W.cap(hop)}, so the Wi-Fi is fine, but {inet}" + (f", {vs(st['median'], usual)}" if usual else "") + ".",
                                                                         "That points at the mobile link or the operator.")
        a.link("#mobile", "Mobile signal")
    else:
        a = Answer("Neither: both look fine", "good").say(f"{W.cap(hop)} and {inet}" + (f", {vs(st['median'], usual)}" if usual else "") + ".")
    a.say("This is measured from this PC; another device's Wi-Fi can be weaker.")
    a.fact("Wi-Fi hop", fms(st["gw"]), "Median ping from this PC to the router.").fact("Internet", fms(st["median"]), "Median ping to 1.1.1.1.")
    return a.basis(d.coverage(w)).follow("Why is it slow?", "Is my 5G signal good?", "What should I fix?")


# ---------------------------------------------------------------- measures over time
@handler("latency")
def latency(c: Ctx) -> Answer:
    d = c.data
    w, other = c.main_and_other("now")
    df = d.quality(w)
    st = d.qstats(df)
    if not st or st["median"] is None:
        return Answer(f"No latency measurements for {w.label}").say("NetCheck wasn't running then, or this PC was off the Wi-Fi.")
    usual = d.usual_q(w, "median")
    agg, th = c.det.get("agg"), c.det.get("threshold")
    word, lvl = W.lat_word(st["median"])
    if th and (th.get("unit") in (None, "ms")):
        ab = d.above(df, "rtt", th["value"])
        a = Answer(f"Latency above {th['value']:.0f} ms {W.during(w)}: {fpct(ab['share'], 1)} of the time", "warning" if ab["share"] and ab["share"] > 5 else "good")
        a.say(f"About {dur(ab['minutes'] * 60)} in total ({plural(ab['n'], 'sample')})" +
              (f", between {when(ab['first'])} and {when(ab['last'])}" if ab["n"] else "") + ".")
    elif agg == "max":
        a = Answer(f"Worst latency {W.during(w)}: {fms(st['max'])}", W.lat_word(st["max"])[1]).say(f"The worst moment was {when(st['max_at'])}, at {fms(st['max'])}; the median was {fms(st['median'])}.")
    elif agg == "min":
        a = Answer(f"Best latency {W.during(w)}: {fms(st['min'])}", "good").say(f"The best moment was {when(st['min_at'])}, at {fms(st['min'])}; the median was {fms(st['median'])}.")
    else:
        a = Answer(f"Latency {w.label}: {fms(st['median'])} ({word})", lvl).say(lat_line(st, usual, w.label)[0])
        a.say(f"9 out of 10 measurements were under {fms(st['p90'])}" + (f"; the worst was {fms(st['max'])} {when(st['max_at'])}" if st["max"] and st["max"] > 2 * st["median"] else "") + ".")
    if other:
        so = d.qstats(d.quality(other))
        if so and so["median"]:
            a.d["title"] = f"Latency {w.label} vs {other.label}: {fms(st['median'])} vs {fms(so['median'])}"
            a.say(f"{W.cap(w.label)}: {fms(st['median'])}; {other.label}: {fms(so['median'])}. So {W.during(w)} is {W.vs_other(st['median'], so['median'], other.label)}.")
    if st["noreply"]:
        a.say(f"{plural(st['noreply'], 'sample')} got no reply at all (counted as loss, not in the latency figures).")
    a.fact("Median", fms(st["median"]), "Middle value of the 30-s samples (each the median of 4 pings to 1.1.1.1).")
    a.fact("90th percentile", fms(st["p90"]), "9 out of 10 samples were at or below this.")
    a.fact("Worst", fms(st["max"]), f"Highest sample, {when(st['max_at'])}." if st["max_at"] else "Highest sample.")
    if usual:
        a.fact("Usual", fms(usual), "Median for the same time of day over the previous 7 days.")
    lat_chart(a, d, w, usual)
    a.link("#insights", "Latency chart")
    return a.basis(d.coverage(w)).follow("Why is it slow?", "What was it yesterday?" if w.key != "yesterday" else "And today?", "When is the best time for calls?")


@handler("loss_jitter")
def loss_jitter(c: Ctx) -> Answer:
    d = c.data
    w, other = c.main_and_other("hour")
    st = d.qstats(d.quality(w))
    if not st:
        return Answer(f"No measurements for {w.label}").say("NetCheck wasn't running then, or this PC was off the Wi-Fi.")
    lw, ll = W.loss_word(st["loss"])
    jw, jl = W.jitter_word(st["jitter"])
    a = Answer(f"{lw.capitalize()}, {jw} timing {W.during(w)}", W.worst(ll, jl))
    a.say(f"On average {fpct(st['loss'], 1)} of pings were lost {W.during(w)}; {fpct(st['loss_share'])} of measurements had some loss" +
          (f", the worst {fpct(st['loss_max'])}" if st["loss_max"] else "") + ".")
    a.say(f"Jitter (how much latency jumps around) was {fms(st['jitter'])} typically, up to {fms(st['jitter_max'])}. Under 30 ms is fine for calls and games.")
    ul = d.usual_q(w, "loss")
    if ul is not None and st["loss"] is not None:
        a.say(f"Usual loss for this time of day: {fpct(ul, 1)}.")
    if other:
        so = d.qstats(d.quality(other))
        if so:
            a.say(f"{other.label.capitalize()}: {fpct(so['loss'], 1)} loss, jitter {fms(so['jitter'])}.")
    if (st["loss"] or 0) > 1:
        a.say("Loss on a mobile line usually comes from a weak or noisy signal.").link("#mobile", "Mobile signal")
    a.fact("Packet loss", fpct(st["loss"], 1), "Average share of pings to 1.1.1.1 without a reply.").fact("Jitter", fms(st["jitter"]), "Median change between consecutive pings.")
    return a.basis(d.coverage(w)).follow("Is my 5G signal good?", "Why is it slow?", "Was the internet down this week?")


@handler("speed")
def speed(c: Ctx) -> Answer:
    d = c.data
    w, other = c.main_and_other("month30")
    sp = d.speeds(w)
    if not sp:
        last = d.src.hist.speeds(1)
        a = Answer(f"No speed tests in {W.during(w)}").say("Speed tests only run when you start one (Connection page) or on a schedule you set (Reliability page). Each uses real mobile data.")
        if last:
            s = last[0]
            a.say(f"The last one was {when(s['at'])}: {s['down_mbps']} Mb/s down, {s['up_mbps']} Mb/s up.")
        return a.link("#connection", "Run a speed test")
    s0 = sp[0]
    downs, ups = [s["down_mbps"] for s in sp if s["down_mbps"]], [s["up_mbps"] for s in sp if s["up_mbps"]]
    a = Answer(f"Latest speed: {s0['down_mbps']} Mb/s down, {s0['up_mbps']} Mb/s up", "good" if (s0["down_mbps"] or 0) >= 10 else "warning")
    r = s0.get("radio") or {}
    a.say(f"Measured {when(s0['at'])}" + (f", while the link was {'5G paired' if r.get('endc') else '4G only'}" if r else "") + ".")
    if len(sp) > 1 and downs:
        best, worst_ = max(sp, key=lambda s: s["down_mbps"] or 0), min(sp, key=lambda s: s["down_mbps"] or 0)
        up_txt = f" and {np.median(ups):.1f} up" if ups else ""
        a.say(f"Over {plural(len(sp), 'test')} in {W.during(w)}: typically {np.median(downs):.1f} Mb/s down{up_txt}; "
              f"best {best['down_mbps']} ({when(best['at'])}), slowest {worst_['down_mbps']} ({when(worst_['at'])}).")
    if other:
        so = [s for s in d.speeds(other) if s.get("down_mbps") is not None]
        if so:
            a.say(f"{other.label.capitalize()}: typically {np.median([s['down_mbps'] for s in so]):.1f} Mb/s down over {plural(len(so), 'test')}.")
    if any(s.get("auto") for s in sp):
        a.say("Scheduled tests are small, so they under-read fast 5G speeds: use them to compare times of day, not as exact numbers.")
    a.say("For reference: a video call needs about 2–4 Mb/s, HD video 5–8 Mb/s.")
    a.chart("bars", "Download speed per test (Mb/s)", [[when(s["at"]), s["down_mbps"]] for s in reversed(sp[:10])], "Mb/s")
    a.fact("Typical download", fmbps(float(np.median(downs))) if downs else "–", "Median of the speed tests in this period.")
    return a.link("#reliability", "Speed test history").follow("Is my 5G signal good?", "Why is it slow?", "When is the internet fastest?")


@handler("traffic")
def traffic(c: Ctx) -> Answer:
    d = c.data
    w = c.window("now")
    st = d.qstats(d.quality(w))
    live = (d.src.live() or {}).get("wan_rate") or {}
    if is_now(w) and live.get("down_bps") is not None:
        tot = (live.get("down_bps") or 0) + (live.get("up_bps") or 0)
        mb = tot * 8 / 1e6
        a = Answer(f"The network is moving {fmbps(mb)} right now", "good")
        a.say(f"{W.frate(live.get('down_bps'))} coming in and {W.frate(live.get('up_bps'))} going out, all devices together.",
              "That's light." if mb < 2 else "That's a busy line: calls and games may feel it." if mb > 8 else "That's moderate use.")
        top = [x for x in d.devices() if (x.get("live") or {}).get("down_bps")]
        top = sorted(top, key=lambda x: -((x["live"].get("down_bps") or 0) + (x["live"].get("up_bps") or 0)))[:3]
        if top:
            a.say("Busiest now: " + join([f"{x['name']} ({W.frate((x['live'].get('down_bps') or 0) + (x['live'].get('up_bps') or 0))})" for x in top]) + ".")
        return a.link("#devices", "Devices").follow("Who uses the most data?", "Why is it slow?")
    if not st or st["mbps"] is None:
        return Answer(f"No traffic measurements for {w.label}").say("Whole-network traffic needs the router login.")
    a = Answer(f"Traffic {W.during(w)}: typically {fmbps(st['mbps'])}, peak {fmbps(st['mbps_peak'])}", "good")
    a.say(f"The busiest moment was {when(st['mbps_peak_at'])}, at {fmbps(st['mbps_peak'])} for all devices together.")
    if st["mbps_peak_at"]:
        h0 = datetime.fromtimestamp(st["mbps_peak_at"]).replace(minute=0, second=0)
        top = d.usage_by_device(Window(h0.timestamp(), h0.timestamp() + 3600, ""))[:2]
        if top:
            a.say("That hour, most data went to " + join([f"{x['name']} ({fb(x['bytes'])})" for x in top]) + ".")
    df = d.quality(w)
    g = ((df["down"] + df["up"].fillna(0)) * 8 / 1e6).groupby((df["ts"] // 300) * 300).mean().dropna()
    a.chart("line", f"Traffic, {w.label}", [[float(k), round(float(v), 2)] for k, v in g.items()], "Mb/s")
    return a.basis(d.coverage(w)).link("#insights", "Throughput chart").follow("Who uses the most data?", "How much data did we use today?")


@handler("data_used")
def data_used(c: Ctx) -> Answer:
    d = c.data
    w, other = c.main_and_other("today")
    u = d.usage(w)
    kind = re.search(r"\b(tv|camera|console|laptop|tablet|printer|phone|watch|speaker)s?\b", c.q.lower())
    if not u["bytes"]:
        a = Answer(f"No data use recorded for {w.label}").say("Data use is recorded from the router while NetCheck runs and is logged in to it.")
        return a.link("#connection", "Router login")
    a = Answer(f"{fb(u['bytes'])} used {W.during(w)}", "good")
    usual = d.usual_usage(w)
    a.say(f"The whole network used {fb(u['bytes'])} {W.during(w)}: {fb(u['down'])} downloaded and {fb(u['up'])} uploaded" +
          (f", {vs(u['bytes'], usual, 'B', higher_is_worse=False)}" if usual and not other else "") + ".")
    if other:
        uo = d.usage(other)
        a.d["title"] = f"{fb(u['bytes'])} {W.during(w)} vs {fb(uo['bytes'])} {other.label}"
        a.say(f"{W.cap(other.label)}: {fb(uo['bytes'])}. So {W.during(w)} is {W.vs_other(u['bytes'], uo['bytes'], other.label)}.")
    top = d.usage_by_device(w)[:3]
    if top:
        a.say("Most of it went to " + join([f"{x['name']} ({fb(x['bytes'])}, {100 * x['bytes'] / u['bytes']:.0f}%)" for x in top]) + ".")
    if kind and not c.r.get("devices"):
        a.say(f"I couldn't find a {kind.group(1)} among your devices, so this is the whole network.")
    if w.hours > 26:
        per = u["bytes"] / max(1.0, w.hours / 24)
        a.say(f"That's about {fb(per)} a day.")
    hrs = u["hours"]
    if 3 <= len(hrs) <= 48:
        a.chart("bars", f"Data per hour, {w.label}", [[h[-2:] + "h", round(v / 1e6, 1)] for h, v in hrs], "MB")
    elif len(hrs) > 48:
        days: dict[str, float] = {}
        for h, v in hrs:
            days[h[:10]] = days.get(h[:10], 0) + v
        a.chart("bars", f"Data per day, {w.label}", [[datetime.strptime(k, "%Y-%m-%d").strftime("%a %d"), round(v / 1e9, 2)] for k, v in days.items()], "GB")
    a.fact("Total", fb(u["bytes"]), "Whole network, from the router's internet counters as NetCheck recorded them, by hour.")
    if usual:
        a.fact("Usual", fb(usual), "Median for the same window on the previous 7 days (or the period before).")
    return a.link("#insights", "Usage chart").basis("Counted per hour while NetCheck was running and logged in to the router.").follow(
        "Who uses the most data?", "Will my data last the month?", "How much will we use in the next 24 hours?")


@handler("plan")
def plan(c: Ctx) -> Answer:
    mo = c.data.insights().get("month")
    if not mo:
        return Answer("No data plan figures yet").say("NetCheck needs some usage history first.").link("#insights", "Insights")
    if not mo.get("quota_gb"):
        a = Answer(f"{fb(mo['used'])} used since {mo['period_start']}").say(
            f"At the current pace that's about {fb(mo['projected'])} by {mo['period_end']}.",
            "Set your data plan (GB per month and billing day) on the Insights page and I can tell you whether it will last.")
        return a.link("#insights", "Set the data plan").fact("Projected", fb(mo["projected"]), "Used so far + the forecast's daily rate × days left.")
    left = max(mo.get("quota_left") or 0, 0)
    pct = 100 * mo["used"] / (mo["quota_gb"] * 1e9)
    lasts = not mo.get("quota_date")
    a = Answer("Your data should last until the next period" if lasts else f"At this pace the data runs out {mo['quota_date']}", "good" if lasts else "serious" if pct > 90 else "warning")
    a.say(f"You've used {fb(mo['used'])} of {mo['quota_gb']:g} GB ({pct:.0f}%) since {mo['period_start']}; {fb(left)} are left for {plural(max(1, round(mo['days_left'])), 'day')}.")
    a.say(f"The forecast expects about {fb(mo['daily_rate'])} a day, so about {fb(mo['projected'])} by {mo['period_end']}.")
    if mo.get("safe_daily"):
        a.say(f"To make it last, stay under about {fb(mo['safe_daily'])} a day.")
    a.fact("Left", fb(left), f"{mo['quota_gb']:g} GB plan − {fb(mo['used'])} used.").fact("Safe pace", f"{fb(mo.get('safe_daily'))}/day", "Data left ÷ days left.")
    return a.link("#insights", "Data plan").follow("Who uses the most data?", "How much will we use in the next 24 hours?")


@handler("forecast")
def forecast(c: Ctx) -> Answer:
    fc = c.data.insights().get("forecast") or {}
    pts = fc.get("forecast") or []
    if not pts:
        return Answer("No forecast yet").say("The forecast needs the router login and some usage history.")
    ts = [t for t in c.r.get("times") or []]
    if ts:
        w = ts[0]
    else:
        n = c.now.timestamp()
        w = Window(n, n + 86400, "the next 24 hours", "next", True)
    inside = [p for p in pts if w.start - 3600 < datetime.strptime(p["t"], "%Y-%m-%d %H").timestamp() < w.end]
    if not inside:
        return Answer(f"The forecast doesn't reach {W.during(w)}").say("It covers the next 24 hours only.")
    v, lo, hi = sum(p["v"] for p in inside), sum(p["lo"] for p in inside), sum(p["hi"] for p in inside)
    a = Answer(f"About {fb(v)} expected {W.during(w)}", "good")
    a.say(f"The forecast expects about {fb(v)} for {w.label}, most likely between {fb(lo)} and {fb(hi)}.")
    if w.end > datetime.strptime(pts[-1]["t"], "%Y-%m-%d %H").timestamp() + 3600:
        a.say("The forecast only reaches 24 hours ahead, so the end of this period isn't included.")
    peak = max(inside, key=lambda p: p["v"])
    a.say(f"The busiest hour should be {peak['t'][-2:]}:00 (about {fb(peak['v'])}).")
    ex = fc.get("explain") or {}
    if ex.get("importance"):
        a.say("It's based mostly on " + join([s["f"].lower() for s in ex["importance"][:2]]) + " (SHAP).")
    elif ex.get("method") == "formula":
        a.say(f"There's no trained model yet ({ex.get('measured_hours')} of the 48 hours it needs), so this is an average.")
    a.chart("bars", "Forecast per hour (MB)", [[p["t"][-2:] + "h", round(p["v"] / 1e6, 1)] for p in inside], "MB")
    a.fact("Expected", fb(v), "Sum of the hourly forecast (median model) for this window.").fact("Range", f"{fb(lo)} – {fb(hi)}", "Sums of the 10% and 90% models: 8 times out of 10 inside.")
    return a.link("#insights", "Why this forecast?").follow("How accurate is the forecast?", "Will my data last the month?")


# ---------------------------------------------------------------- devices
@handler("top_devices")
def top_devices(c: Ctx) -> Answer:
    d = c.data
    w = c.window("today")
    top = d.usage_by_device(w)
    if not top:
        return Answer(f"No per-device data for {w.label}").say("Per-device use needs the router login.").link("#connection", "Router login")
    tot = sum(x["bytes"] for x in top)
    a = Answer(f"{top[0]['name']} used the most {W.during(w)}", "good")
    a.say(f"{top[0]['name']} used {fb(top[0]['bytes'])} {W.during(w)}, {100 * top[0]['bytes'] / tot:.0f}% of what devices used.")
    if len(top) > 1:
        a.say("Next: " + join([f"{x['name']} ({fb(x['bytes'])})" for x in top[1:4]]) + ".")
    a.chart("bars", f"Data per device, {w.label}", [[x["name"][:16], round(x["bytes"] / 1e6, 1)] for x in top[:6]], "MB")
    a.fact("Top device", f"{top[0]['name']}: {fb(top[0]['bytes'])}", "From the router's connection table, summed per device every 5 s.")
    return a.link("#devices", "Devices").follow(f"How much did {top[0]['name']} use this week?", "Anything unusual today?")


@handler("device")
def device(c: Ctx) -> Answer:
    d = c.data
    devs = c.r.get("devices") or []
    if not devs:
        names = [x["name"] for x in d.devices()][:8]
        return Answer("Which device?").say("I couldn't tell which device you mean. Your devices: " + join(names) + ".").follow(*[f"How much did {n} use today?" for n in names[:3]])
    w = c.window("today")
    ins = (d.insights().get("devices") or {})
    first = None
    for x in devs[:3]:
        x = next((y for y in d.devices() if y["mac"] == x["mac"]), x)
        u = d.usage(w, x["mac"])
        usual = d.usual_usage(w, x["mac"])
        state = "online" if x.get("online") else "offline"
        if first is None:
            first = Answer(f"{x['name']}: {fb(u['bytes'])} {W.during(w)}" if len(devs) == 1 else f"{len(devs)} devices match", "good")
        a = first
        kind = x.get("type") if x.get("type") and x.get("type") != "Unknown" else "type unknown"
        why = f", because {x['type_why']}" if x.get("type_why") and kind != "type unknown" else ""
        a.say(f"{x['name']} ({kind}{why}) is {state}" +
              (f" at {x['ip']}" if x.get("ip") and x.get("online") else "") + ".")
        a.say(f"It used {fb(u['bytes'])} {W.during(w)}" + (f", {vs(u['bytes'], usual, 'B', higher_is_worse=False)}" if usual else "") + ".")
        lv = x.get("live") or {}
        if x.get("online") and lv.get("down_bps"):
            a.say(f"Right now it's moving {W.frate((lv.get('down_bps') or 0) + (lv.get('up_bps') or 0))}.")
        cl = next((k for k in ins.get("clusters", []) if k["mac"] == x["mac"]), None)
        if cl and cl.get("why"):
            a.say(f"Its behaviour group is “{cl['label']}”: " + join([f"{wy['dir']} {wy['f'].lower()}" for wy in cl["why"]]) + ".")
        for an in [k for k in ins.get("anomalies", []) if k["mac"] == x["mac"]][:1]:
            a.say(f"Unusual: {fb(an['bytes'])} on {an['t']}, against a typical {fb(an['typical'])}.").level("warning")
        if len(devs) == 1 and u["hours"] and len(u["hours"]) >= 3:
            a.chart("bars", f"{x['name']}, data per hour", [[h[-2:] + "h", round(v / 1e6, 1)] for h, v in u["hours"][-24:]], "MB")
    return first.link("#devices", "Devices").follow("Who uses the most data?", "Anything unusual today?")


@handler("devices_online")
def devices_online(c: Ctx) -> Answer:
    d = c.data
    devs = d.devices()
    on, off = [x for x in devs if x.get("online")], [x for x in devs if not x.get("online")]
    a = Answer(f"{len(on)} devices online, {len(off)} offline", "good")
    a.say("Online: " + join([x["name"] for x in on[:10]]) + (f" and {len(on) - 10} more" if len(on) > 10 else "") + ".")
    day = time.time() - 86400
    new = [x for x in devs if (x.get("first_seen") or 0) > day]
    if new:
        a.say("New in the last 24 hours: " + join([f"{x['name']} ({x.get('vendor') or 'unknown maker'})" for x in new]) + ".").level("warning")
    else:
        a.say("No new devices joined in the last 24 hours.")
    priv = [x for x in on if x.get("random_mac")]
    if priv:
        a.say(f"{plural(len(priv), 'device')} use a private (randomized) MAC address, typical of phones and laptops, so their maker can't be looked up.")
    return a.link("#devices", "Devices").follow("Who uses the most data?", "Any new devices?")


# ---------------------------------------------------------------- events
@handler("unusual")
def unusual(c: Ctx) -> Answer:
    d = c.data
    w = c.window("day24")
    items = [n for n in (c.noticed or []) if n.get("ts") is None or w.start <= n["ts"] <= w.end]
    lat = (d.insights().get("latency") or {}).get("events") or []
    ev = [e for e in lat if w.start <= e["start"] <= w.end]
    if not items and not ev:
        return Answer(f"Nothing unusual {W.during(w)}", "good").say("Latency, data use, the signal and the devices all looked normal for your network.").follow("How is my internet right now?")
    head = join([plural(len(items), "finding") if items else "", plural(len(ev), "latency incident") if ev else ""])
    a = Answer(f"{head} {W.during(w)}", W.worst(*[n["level"] for n in items], "warning" if ev else ""))
    for n in items[:4]:
        a.say(n["text"])
        if n.get("href"):
            a.link(n["href"], n.get("link") or "Open")
    if ev:
        e = max(ev, key=lambda e: e.get("severity", 0))
        why = (" It stood out because of " + join([f"{x['f'].lower()} ({x['share'] * 100:.0f}%)" for x in e["why"][:2]]) + " (SHAP).") if e.get("why") else ""
        a.say(f"The anomaly detector flagged {plural(len(ev), 'latency incident')}; the biggest: {e['kind'].lower()} {when(e['start'])}.{why}")
        a.link("#insights", "Unusual activity")
    return a.follow("Why is it slow?", "Was the internet down this week?")


@handler("outages")
def outages(c: Ctx) -> Answer:
    d = c.data
    w, other = c.main_and_other("week7")
    rel = d.src.reliability() or {}
    incs = d.incidents(w)
    downs = [i for i in incs if i["kind"] == "down"]
    cur = rel.get("current")
    if not incs and not cur:
        return Answer(f"No outages {W.during(w)}", "good").say("The internet didn't go down, and there were no long stretches of bad connection.").link("#reliability", "Outage log").follow("How reliable was my internet this week?")
    now = time.time()
    total = sum(min(i["end"] or now, w.end) - max(i["start"], w.start) for i in downs)
    others = len(incs) - len(downs)
    title = (f"{plural(len(downs), 'outage')} {W.during(w)}" if downs else
             f"No outages {W.during(w)}, but {plural(others, 'period')} of bad connection" if others else f"No outages {W.during(w)}")
    a = Answer(title + (" (one right now)" if cur else ""), "critical" if cur else "serious" if downs else "warning")
    if downs:
        longest = max(downs, key=lambda i: (i["end"] or now) - i["start"])
        a.say(f"The internet was down {plural(len(downs), 'time')} {W.during(w)}, {dur(total)} in total. The longest was {when(longest['start'])}, for {dur((longest['end'] or now) - longest['start'])}.")
        a.say("“Down” means 1.1.1.1, 8.8.8.8 and an HTTPS check all failed while the router answered: the mobile network wasn't working.")
    for kind, txt in (("wifi", "this PC couldn't reach the router"), ("degraded", "the connection was very bad (heavy loss or 400+ ms)")):
        k = [i for i in incs if i["kind"] == kind]
        if k:
            a.say(f"Also {plural(len(k), 'time')} {txt}, last {when(k[0]['start'])}.")
    if other:
        a.say(f"{other.label.capitalize()}: {plural(sum(1 for i in d.incidents(other) if i['kind'] == 'down'), 'outage')}.")
    a.chart("bars", "Minutes down per incident", [[when(i["start"]), round(((i["end"] or now) - i["start"]) / 60, 1)] for i in reversed(incs[:10])], "min")
    a.fact("Down time", dur(total), "Overlap of the “Internet down” incidents with this period.")
    return a.link("#reliability", "Outage log (CSV export for your provider)").follow("How reliable was my internet this week?", "Write me a report for this week")


@handler("uptime")
def uptime(c: Ctx) -> Answer:
    d = c.data
    w, other = c.main_and_other("week7")
    u = d.uptime(w)
    if u["pct"] is None:
        return Answer(f"Not enough data for uptime {W.during(w)}").say("NetCheck needs at least 10 minutes of measurements.")
    p = u["pct"]
    a = Answer(f"Internet uptime {W.during(w)}: {p:.2f}%".replace(".00%", "%"), "good" if p >= 99.5 else "warning" if p >= 98 else "serious")
    a.say(f"The internet worked {p:.2f}% of the watched time {W.during(w)}, down for {dur(u['down_s'])} across {plural(u['outages'], 'outage')}.")
    a.say(f"For scale: 99.9% means about 1.5 minutes down a day; {100 - p:.2f}% of a day is {dur((100 - p) / 100 * 86400)}.")
    if other:
        uo = d.uptime(other)
        if uo["pct"] is not None:
            a.say(f"{other.label.capitalize()}: {uo['pct']:.2f}%.")
    a.fact("Uptime", f"{p:.2f}%", "Time the internet wasn't down ÷ time watched. Time NetCheck wasn't running, and time this PC was off the Wi-Fi, don't count.")
    return a.link("#reliability", "Reliability").basis(f"Watched for {dur(u['seen_s'])} of this period.").follow("Was the internet down this week?")


# ---------------------------------------------------------------- mobile signal
@handler("signal")
def signal(c: Ctx) -> Answer:
    d = c.data
    r = d.src.radio_now()
    rs = d.radio_stats(deflt("day24", c.now))
    if not r and not rs:
        return Answer("No signal readings").say("The 4G/5G signal is read from the router: log in to it on the Connection page.").link("#connection", "Router login")
    a = Answer("Mobile signal", "")
    if r:
        lte, nr = r.get("lte") or {}, r.get("nr") or {}
        gl, gn = (lte.get("grades") or {}).get("sinr"), (nr.get("grades") or {}).get("sinr")
        a.d["title"] = f"5G paired, 5G signal {gn or 'unknown'}" if r.get("endc") else f"4G only, 4G signal {gl or 'unknown'}"
        a.level({"poor": "serious", "fair": "warning"}.get(gn if r.get("endc") else gl, "good"))
        a.say(f"4G anchor: SINR {W.num(lte.get('sinr'))} dB ({gl or '–'}: {W.SINR_MEANING.get(gl, '')}), strength (RSRP) {W.num(lte.get('rsrp'))} dBm.")
        if r.get("endc") and nr:
            a.say(f"5G leg: SINR {W.num(nr.get('sinr'))} dB ({gn or '–'}: {W.SINR_MEANING.get(gn, '')}), strength {W.num(nr.get('rsrp'))} dBm.")
        elif not r.get("endc"):
            a.say("The 5G leg isn't connected right now, which is usually slower.")
        a.fact("4G SINR", f"{lte.get('sinr', '–')} dB", "Signal vs. noise on the 4G anchor; 13 dB or more is good.")
        if nr:
            a.fact("5G SINR", f"{nr.get('sinr', '–')} dB", "Signal vs. noise on the 5G leg; 13 dB or more is good.")
    if rs:
        drops = plural(len(rs["drops"]), "5G drop") if rs["drops"] else "no 5G drops"
        a.say(f"Over the last 24 hours, 5G was paired {rs['paired']:.0f}% of the time, with {drops}; "
              f"typical SINR {W.num(rs['lte_sinr'])} dB on 4G and {W.num(rs['nr_sinr'])} dB on 5G.")
        pts = [[float(x[0]), x[2]] for x in rs["series"] if x[2] is not None][::4]
        a.chart("line", "5G SINR, last 24 h (dB)", pts, "dB", 0, "0 dB: below is poor")
    if a.d["level"] in ("warning", "serious"):
        a.say("SINR is the number to improve: moving the router often helps more than anything else.").link("#mobile", "Placement mode")
    return a.link("#mobile", "Mobile signal").follow("Why does 5G keep dropping?", "Where should I put the router?", "Why is it slow?")


@handler("drops_5g")
def drops_5g(c: Ctx) -> Answer:
    d = c.data
    w = c.window("day24")
    rs = d.radio_stats(w)
    if not rs:
        return Answer(f"No signal readings for {w.label}").say("The radio is read from the router while NetCheck is logged in to it.")
    n = len(rs["drops"])
    a = Answer(f"5G dropped {plural(n, 'time')} {W.during(w)}" if n else f"5G didn't drop {W.during(w)}", "good" if n <= 3 else "warning" if n <= 15 else "serious")
    a.say(f"The router was on 4G only for about {dur(rs['off_min'] * 60)} {W.during(w)}; 5G was paired {rs['paired']:.0f}% of the time.")
    if n:
        a.say("Recent drops: " + join([when(t) for t in rs["drops"][-3:]]) + ".")
    if rs["before_drop"] is not None and rs["nr_sinr"] is not None:
        weaker = rs["before_drop"] < rs["nr_sinr"] - 2
        a.say(f"Just before a drop, the 5G SINR was typically {rs['before_drop']:.0f} dB, against {rs['nr_sinr']:.0f} dB usually" +
              (": drops follow a weak 5G signal, so a better spot for the router should help." if weaker else ": the signal wasn't clearly weaker, so the cell or operator may be switching 5G off."))
    if rs["cells"]:
        a.say(f"The 4G anchor also changed cell {plural(len(rs['cells']), 'time')}, which can cause short hiccups.")
    return a.link("#mobile", "Mobile signal").follow("Where should I put the router?", "Is my 5G signal good?")


@handler("placement")
def placement(c: Ctx) -> Answer:
    r = c.data.src.radio_now()
    a = Answer("Where to put the router", "")
    if r:
        lte, nr = r.get("lte") or {}, r.get("nr") or {}
        g = [(lte.get("grades") or {}).get("sinr"), (nr.get("grades") or {}).get("sinr")]
        good = all(x in ("good", "excellent") for x in g if x)
        a.say(f"Right now the 4G signal is {g[0] or '–'} (SINR {lte.get('sinr', '–')} dB)" + (f" and the 5G signal is {g[1] or '–'} (SINR {nr.get('sinr', '–')} dB)" if nr else "") + ".")
        a.say("That's already a good spot." if good else "There's room to improve: aim for SINR 13 dB or more on both, and at least 5 dB.")
        a.level("good" if good else "warning")
    a.say("Open Placement mode on the Mobile signal page: it reads the signal every 2 seconds while you move the router.",
          "Move slowly and wait about 10 seconds at each spot. Try window sills, higher shelves and the side of the house facing the tower; "
          "keep it away from metal, mirrors and the microwave.", "Save each spot: they're ranked by SINR, so the best one is on top.")
    return a.link("#mobile", "Placement mode").follow("Is my 5G signal good?", "Why does 5G keep dropping?")


# ---------------------------------------------------------------- advice
@handler("best_time")
def best_time(c: Ctx) -> Answer:
    L = c.data.insights().get("latency") or {}
    hours = {h["hour"]: h for h in L.get("hours") or []}
    if not L.get("best"):
        return Answer("Not enough history yet").say("It needs at least 6 hours of the day with 10 minutes of measurements each.").link("#insights", "Best time to game or call")
    a = Answer(f"Best: {join([W.hour(h) for h in L['best']])}", "good")

    def bad(h):  # latency in the hour's bad moments (90th percentile)
        return fms(hours[h].get("p90"))
    a.say("For calls and games, the steadiest hours are " + join([f"{W.hour(h)} ({bad(h)} in bad moments)" for h in L["best"]]) + ".")
    a.say("The worst are " + join([f"{W.hour(h)} ({bad(h)})" for h in L["worst"]]) + ".")
    hm = (c.data.insights().get("devices") or {}).get("heatmap")
    if hm:
        cols = [[r[i] for r in hm["grid"] if r[i] is not None] for i in range(24)]
        avg = {i: float(np.mean(v)) for i, v in enumerate(cols) if v}
        if avg:
            quiet = sorted(avg, key=avg.get)[:3]
            a.say(f"For big downloads, the network is quietest around {join([W.hour(h) for h in sorted(quiet)])}.")
    a.say("Ranked by each hour's 90th-percentile latency plus 20 ms for every 1% of packet loss.")
    pts = [[W.hour(h)[:2] + "h", round(hours[h]["p90"], 0)] for h in sorted(hours) if hours[h].get("p90") is not None]
    a.chart("bars", "Bad-moment latency by hour (90th percentile, ms)", pts, "ms")
    return a.link("#insights", "Best time to game or call").follow("Why is it slow?", "When is the network quietest?")


@handler("optimize")
def optimize_(c: Ctx) -> Answer:
    o = c.data.src.optimize() or {}
    f = o.get("findings") or []
    todo = [x for x in f if x["status"] in ("serious", "warning")]
    rank = {"serious": 0, "warning": 1}
    if not f:
        a = Answer("Run Analyze on the Optimize page first", "").say("It checks the mobile link, latency under load, DNS, Windows and Wi-Fi settings and the router, then offers one-click fixes you can undo.")
    elif not todo:
        a = Answer("Nothing to fix: every check looks good", "good").say(f"The last analysis ({when(o['at'])}) found nothing to improve.")
    else:
        todo.sort(key=lambda x: rank[x["status"]])
        a = Answer(f"{plural(len(todo), 'thing')} to improve", "serious" if todo[0]["status"] == "serious" else "warning")
        for x in todo[:4]:
            a.say(f"{x['title']}: {x['summary']}")
    dr = (c.data.insights().get("latency") or {}).get("drivers") or {}
    if dr.get("shares") and not dr.get("unreliable"):
        top = dr["shares"][0]
        a.say(f"From your history: {top['f'].lower()} moves your latency the most (SHAP), so that's where a fix pays off most.")
        a.link(*_advice(top["f"]))
    return a.link("#optimize", "Optimize").follow("Why is it slow?", "Where should I put the router?")


_USES = {  # (label, (comfortable, workable) latency ms, jitter ms, loss %) : the same limits the Interpreter's use planner holds
    "gaming": ("online gaming", (50, 100), (15, 30), (0.5, 2)),
    "calls": ("video calls", (100, 200), (30, 50), (1, 3)),
    "work": ("working from home", (100, 200), (30, 50), (1, 3)),
}
_USE_PATTERNS = {"gaming": r"\b(?:gam\w*|play\w*|fortnite|valorant|fps|xbox|playstation|steam|lag\w*)\b",
                 "streaming": r"\b(?:stream\w*|netflix|youtube|twitch|4k|watch\w*|buffer\w*|disney)\b",
                 "work": r"\b(?:work\w*|wfh|remote\w*|vpn)\b"}


@handler("activity")
def activity(c: Ctx) -> Answer:
    """Is the connection good enough for gaming, calls or streaming? Judged from the same measurements as everything else."""
    d = c.data
    w = c.window("day24")
    use = next((k for k, p in _USE_PATTERNS.items() if re.search(p, c.q, re.I)), "calls")
    if use == "streaming":
        sp = d.speeds(w) or d.speeds(deflt("month30", c.now))
        a = Answer("Streaming mostly needs speed, not a low ping", "good")
        a.say("Video players load ahead, so ping and brief loss barely matter; what counts is steady speed.")
        if sp and sp[0].get("down_mbps"):
            a.say(f"The last speed test ({when(sp[0]['at'])}) measured {sp[0]['down_mbps']} Mb/s down.")
        return a.link("#reliability", "Speed tests").basis(d.coverage(w)).follow("How fast is my internet?", "Was the internet down this week?")
    label, ping, jit, loss = _USES[use]
    st = d.qstats(d.quality(w))
    if not st or st["median"] is None:
        return Answer(f"No measurements for {w.label}").say("NetCheck wasn't running then, or this PC was off the Wi-Fi.")

    def grade(v, lim):
        return "good" if v is None or v <= lim[0] else "warning" if v <= lim[1] else "serious"
    rows = [("latency", st["median"], ping, fms), ("jitter", st["jitter"], jit, fms), ("packet loss", st["loss"], loss, lambda x: fpct(x, 1))]
    worst_ = W.worst(*[grade(v, lim) for _, v, lim, _ in rows])
    verdict = {"good": "fine", "warning": "workable, with some trouble", "serious": "not good"}[worst_ or "good"]
    a = Answer(f"{W.cap(w.label)}, your connection was {verdict} for {label}", worst_ or "good")
    for name, v, lim, f in rows:
        g = grade(v, lim)
        a.say(f"{W.cap(name)} {W.during(w)} was {f(v)}, " + ("comfortably inside" if g == "good" else "past the comfortable limit of" if g == "warning" else "well past the limit of") + f" {f(lim[0]) if g == 'good' else f(lim[1] if g == 'serious' else lim[0])} for {label}.")
        a.fact(W.cap(name), f(v), f"Median over {w.label}; comfortable up to {f(lim[0])}, workable up to {f(lim[1])}.")
    return a.link("#insights", "Latency chart").basis(d.coverage(w)).follow("Why is it slow?", "How was the packet loss?", "When is the best time for calls?")


@handler("fixcheck")
def fixcheck_(c: Ctx) -> Answer:
    return (Answer("Each fix has its own “Did it help?” check", "")
            .say("When you apply a fix on the Optimize page, NetCheck notes the time and later compares the three days before with the three days after.")
            .say("Open Optimize to read it: it says whether latency, loss and the router's response got better, stayed the same or got worse.")
            .link("#optimize", "Optimize").follow("What should I fix?", "Why is it slow?"))


@handler("trust")
def trust(c: Ctx) -> Answer:
    ins = c.data.insights()
    ms = ins.get("models") or []
    if not ms:
        return Answer("The models haven't run yet").say("They train every 5 minutes once there's some history.")
    a = Answer("How much to trust each model", "")
    for m in ms:
        if m["status"] == "active":
            acc = f", {m['accuracy']}% on its accuracy test" if m.get("accuracy") is not None else ""
            a.say(f"{m['name']}: working{acc}. {(m.get('card') or {}).get('accuracy', '')}".rstrip(". ") + ".")
        elif m.get("note"):
            a.say(f"{m['name']}: {m['note']}.")
        else:
            a.say(f"{m['name']}: {'using a simpler method' if m['status'] == 'fallback' else 'still learning'} ({m.get('data_points', 0)} of {m.get('needed')} {m.get('unit') or 'samples'}).")
    dr = (ins.get("latency") or {}).get("drivers") or {}
    if dr.get("fit"):
        f = dr["fit"]
        a.say(f"The “what's behind your lag” model is off by about {f['mae']:.0f} ms on samples it didn't train on, against {f['naive_mae']:.0f} ms for always guessing your usual latency"
              + (" — not reliable yet, so it shows no causes." if dr.get("unreliable") else "."))
    a.say("Explanations (SHAP) show what each model relied on; they're only as good as the model, which is why each one reports its own accuracy.")
    return a.link("#insights", "Models and model cards").follow("Why is the forecast high?", "Why is it slow?")


@handler("define")
def define(c: Ctx) -> Answer:
    t = c.r.get("term")
    if not t:
        return Answer("Which word?").say("Ask about any word you see in NetCheck, like “what is SINR?”. The Help page lists them all.").link("#help", "Help")
    a = Answer(f"{t['k']}" + (f" ({t['full']})" if t.get("full") else ""), "")
    a.say(t["plain"])
    if t.get("good"):
        a.say(f"Good: {t['good']}.")
    page = {"mobile": ("#mobile", "Mobile signal"), "quality": ("#connection", "Connection"), "home": ("#devices", "Devices"),
            "windows": ("#optimize", "Optimize"), "stats": ("#insights", "Insights"), "money": ("#insights", "Insights")}.get(t.get("g"))
    if page:
        a.link(*page)
    return a.link("#help", "All words (Help)").follow(*{"SINR": ["Is my 5G signal good?"], "Latency": ["What's my ping?"], "Jitter": ["How bad is the jitter?"],
                                                         "Packet loss": ["Was there packet loss today?"]}.get(t["k"], ["How is my internet right now?"]))


# ---------------------------------------------------------------- the rest
@handler("capabilities")
def capabilities(c: Ctx) -> Answer:
    a = Answer("I explain your NetCheck figures", "")
    a.say("I read the same measurements as the pages (latency, data use, devices, the 4G/5G signal, outages, the models) and explain them in plain English. "
          "I work offline and only about your network: I'm not a chatbot.")
    a.say("You can name a time (“yesterday evening”, “at 9pm”, “last week”), a device (“the TV”), ask for the worst or average, "
          "or compare (“vs yesterday”, “than usual”). Every chart and card also has an Explain button.")
    a.say("If I misunderstand, tap “Not what you meant?” and pick the right topic: I'll remember that phrasing on this PC.")
    return a.follow(*[v[1] for k, v in TOPICS.items() if v[1] and k in ("why_slow", "data_used", "plan", "signal", "report", "best_time")])


@handler("greeting")
def greeting(c: Ctx) -> Answer:
    thanks = re.search(r"thank|thx|great|cool|nice", c.q.lower())
    return Answer("You're welcome" if thanks else "Hello", "").say(
        "Ask me anything about your connection, data or devices." if not thanks else "Ask again any time.").follow("How is my internet right now?", "Anything unusual today?")


@handler("out_of_scope")
def out_of_scope(c: Ctx) -> Answer:
    return Answer("I only explain your NetCheck figures", "").say(
        "I'm not a general assistant: I read NetCheck's own measurements (connection, data, devices, signal, outages) and explain them. "
        "For anything else, I can't help.").follow("How is my internet right now?", "What can I ask you?")
