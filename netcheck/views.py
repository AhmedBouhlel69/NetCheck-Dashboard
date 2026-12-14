"""Read-only views built from data NetCheck already collects: the router's health score with its reasons, its radios,
and what's busiest right now (top devices by speed, top apps by number of devices)."""
import re
import statistics
import time

LEVEL_SCORE = {"good": 100, "fair": 60, "poor": 20}


def _lvl(value, good, fair, higher_is_better=False):
    if value is None:
        return None
    if higher_is_better:
        return "good" if value >= good else "fair" if value >= fair else "poor"
    return "good" if value <= good else "fair" if value <= fair else "poor"


def _pos(value, good, fair, higher_is_better=False, top=None):
    """Where a value sits on a three-zone bar (left good, middle fair, right poor), 0 to 1. Each zone is a third of the bar."""
    if value is None:
        return None
    if higher_is_better:
        top = top or good * 3
        if value >= good:
            z, t = 0, 1 - min(1, (value - good) / max(top - good, 1e-9))
        elif value >= fair:
            z, t = 1, (good - value) / max(good - fair, 1e-9)
        else:
            z, t = 2, min(1, (fair - value) / max(fair, 1e-9))
    elif value <= good:
        z, t = 0, (value / good if good else .5)
    elif value <= fair:
        z, t = 1, (value - good) / max(fair - good, 1e-9)
    else:
        z, t = 2, min(1, (value - fair) / max(fair, 1e-9))
    return round((z + min(max(t, 0), 1)) / 3, 3)


def _mb(b):
    return f"{b / 2**20:.0f} MB" if b is not None else "–"


def health(sysinfo: dict, rows: list[dict], snapshot: dict | None, reboots: list[dict]) -> dict:
    """A good / fair / poor score for the router, from factors that each say their value, their limits and why."""
    now = time.time()
    day = [r for r in rows if r["ts"] >= now - 86400]
    week = [r for r in rows if r["ts"] >= now - 7 * 86400]
    f = []
    total, avail = sysinfo.get("mem_total"), sysinfo.get("mem_avail")
    if total and avail is not None:
        pct = 100 * avail / total
        f.append({"key": "memory", "label": "Free memory", "value": f"{_mb(avail)} of {_mb(total)} ({pct:.0f}%)",
                  "rule": "25% or more good · 10–25% fair · under 10% poor", "level": _lvl(pct, 25, 10, True), "pos": _pos(pct, 25, 10, True, 100),
                  "why": "When memory runs out the router drops connections, slows down or restarts."})
    load = (sysinfo.get("load") or [None])[0]
    loads = [r["load1"] for r in week if r["load1"] is not None]
    if load is not None and len(loads) >= 30:
        typ = statistics.median(loads)
        ratio = load / typ if typ else 1
        f.append({"key": "load", "label": "Load", "value": f"{load:.1f} (usual {typ:.1f})",
                  "rule": "up to 1.3× its usual good · up to 1.8× fair · more poor", "level": _lvl(ratio, 1.3, 1.8), "pos": _pos(ratio, 1.3, 1.8),
                  "why": "Compared with this router's own usual level: on MediaTek modem routers a load around 8 is normal "
                         "because the modem's driver threads count as load."})
    ms = sorted(r["ct_ms"] for r in day if r["ct_ms"] is not None)
    if ms:
        p95 = ms[min(len(ms) - 1, int(0.95 * len(ms)))]
        f.append({"key": "response", "label": "Response time (95th percentile, 24 h)", "value": f"{p95:.0f} ms",
                  "rule": "up to 1 s good · up to 3 s fair · slower poor", "level": _lvl(p95, 1000, 3000), "pos": _pos(p95, 1000, 3000),
                  "why": "How long the router takes to answer NetCheck's biggest request. Slow answers mean it's overloaded."})
    if day:
        fails = sum(r["ct_fail"] or 0 for r in day)
        f.append({"key": "failures", "label": "Failed reads (24 h)", "value": str(fails),
                  "rule": "0–2 good · up to 10 fair · more poor", "level": _lvl(fails, 2, 10), "pos": _pos(fails, 2, 10),
                  "why": "Requests the router didn't answer within 15 s."})
        peaks = [r["conn_count"] / r["conn_max"] * 100 for r in day if r["conn_count"] is not None and r["conn_max"]]
        if peaks:
            pk = max(peaks)
            f.append({"key": "conntrack", "label": "Connection table peak (24 h)", "value": f"{pk:.0f}% of the limit",
                      "rule": "under 70% good · under 90% fair · more poor", "level": _lvl(pk, 70, 90), "pos": _pos(pk, 70, 90),
                      "why": "Every open connection takes a slot; when the table fills, new connections fail."})
    own = [e for e in reboots if (e.get("data") or {}).get("cause", "").startswith("unexpected") and e["ts"] >= now - 7 * 86400]
    f.append({"key": "restarts", "label": "Restarts on its own (7 days)", "value": str(len(own)),
              "rule": "0 good · 1 fair · 2 or more poor", "level": _lvl(len(own), 0, 1), "pos": _pos(len(own), 0, 1),
              "why": "Restarts NetCheck didn't ask for. Each one cuts the internet for every device for about 2 minutes."})
    swap = sysinfo.get("swap_used")
    if swap is not None:
        f.append({"key": "swap", "label": "Swap in use", "value": _mb(swap), "rule": "under 16 MB good · under 64 MB fair · more poor",
                  "level": _lvl(swap / 2**20, 16, 64), "pos": _pos(swap / 2**20, 16, 64), "why": "Swap is used when memory is short; it's much slower than memory."})
    if snapshot and snapshot.get("overlay_free") is not None:
        fr = snapshot["overlay_free"]
        f.append({"key": "storage", "label": "Free storage (settings partition)", "value": _mb(fr),
                  "rule": "5 MB or more good · 1–5 MB fair · less poor", "level": _lvl(fr / 2**20, 5, 1, True), "pos": _pos(fr / 2**20, 5, 1, True, 20),
                  "why": "Where the router keeps its settings and add-ons. When it's full, settings can't be saved."})
    known = [x for x in f if x["level"]]
    score = round(statistics.mean(LEVEL_SCORE[x["level"]] for x in known)) if known else None
    worst = min((x["level"] for x in known), key=lambda lv: LEVEL_SCORE[lv], default=None)
    fairs = sum(1 for x in known if x["level"] == "fair")
    overall = None if score is None else "poor" if worst == "poor" else "fair" if fairs >= 2 or score < 85 else "good"
    return {"score": score, "level": overall, "factors": f}


_HT = re.compile(r"^(HE|VHT|HT|EHT)(\d+)", re.I)
STANDARD = {"EHT": "Wi-Fi 7", "HE": "Wi-Fi 6", "VHT": "Wi-Fi 5", "HT": "Wi-Fi 4"}


def radios(wireless: dict | None, wifi_ifaces: dict, wifi_rate: dict) -> list[dict]:
    """One entry per radio from the router's Wi-Fi settings (never the passwords), with each interface's live traffic."""
    vals = (wireless or {}).get("values") or {}
    devs = {k: v for k, v in vals.items() if v.get(".type") == "wifi-device"}
    ifaces = [v for v in vals.values() if v.get(".type") == "wifi-iface"]
    out = []
    for name, d in devs.items():
        m = _HT.match(d.get("htmode") or "")
        band = d.get("band") or d.get("hwmode") or ""
        band = "5 GHz" if "5" in band else "6 GHz" if "6" in band else "2.4 GHz" if band else None
        nets = []
        for i in ifaces:
            if i.get("device") != name or str(i.get("mode", "ap")) not in ("ap", ""):
                continue
            ifname = i.get(".name")
            if ifname and ifname.startswith("apcli"):
                continue  # repeater client interface, not a network you broadcast
            rate = wifi_rate.get(ifname) or {}
            nets.append({"ssid": i.get("ssid"), "ifname": ifname, "enabled": str(i.get("disabled", "0")) != "1",
                         "guest": "guest" in (i.get("ssid") or "").lower(),
                         "down_bps": rate.get("down_bps"), "up_bps": rate.get("up_bps"),
                         "total_down": (wifi_ifaces.get(ifname) or {}).get("down"), "total_up": (wifi_ifaces.get(ifname) or {}).get("up")})
        out.append({"radio": name, "band": band, "standard": STANDARD.get(m.group(1).upper()) if m else None,
                    "width_mhz": int(m.group(2)) if m else None, "widths": [20, 40, 80, 160] if band != "2.4 GHz" else [20, 40],
                    "channel": d.get("channel"), "auto_channel": str(d.get("channel", "auto")) == "auto",
                    "enabled": str(d.get("disabled", "0")) != "1", "networks": nets})
    out.sort(key=lambda r: r["band"] or "", reverse=True)  # 5 GHz first, like the router's own pages
    return out


def live_tops(devices: list[dict], live: dict, names: dict, limit: int = 8) -> dict:
    """Top devices by download speed right now, and the apps with the most devices connected to them right now."""
    devs = []
    for d in devices:
        lv = d.get("live") or {}
        if not d.get("online") or not lv.get("down_bps"):
            continue
        devs.append({"mac": d["mac"], "name": d.get("custom_name") or d.get("hostname") or names.get(d["mac"]) or d.get("type") or d["mac"],
                     "type": d.get("type"), "vendor": d.get("vendor"), "down_bps": lv.get("down_bps"), "up_bps": lv.get("up_bps"),
                     "top_service": d.get("top_service"), "is_self": d.get("is_self")})
    devs.sort(key=lambda x: -x["down_bps"])
    apps: dict[str, dict] = {}
    for mac, conns in (live or {}).items():
        for c in conns:
            svc = c.get("service")
            if not svc:
                continue
            a = apps.setdefault(svc, {"service": svc, "macs": set(), "bytes": 0, "conns": 0})
            a["macs"].add(mac)
            a["bytes"] += c.get("bytes") or 0
            a["conns"] += 1
    top_apps = sorted(apps.values(), key=lambda a: (-len(a["macs"]), -a["bytes"]))[:limit]
    return {"devices": devs[:limit],
            "apps": [{"service": a["service"], "devices": len(a["macs"]), "conns": a["conns"], "bytes": a["bytes"],
                      "device_names": sorted(names.get(m) or m for m in a["macs"])[:6]} for a in top_apps]}


# ---------------- the home page's status sentence and health parts ----------------
def home_status(q: dict | None, incident: dict | None, radio: dict | None, router_level: str | None,
                away: dict | None = None) -> dict:
    """One plain sentence about the internet right now, plus Internet / Wi-Fi / mobile signal / router parts.
    away: this PC is on another network (homenet.py), so there is nothing to say about the home internet."""
    if away:
        st = {"level": "", "tag": "On another network", "title": "This PC isn't on your home network",
              "text": "NetCheck watches your home router. While this PC is on another network it records no outages and "
                      "no new devices, and these readings stay out of your history. It picks up again when you're home.",
              "ping": None, "jitter": None, "loss": None, "wifi_ms": None, "at": away.get("at"), "gateway": away.get("gw_ip")}
        return {"status": st, "parts": [{"key": k, "label": lab, "level": None} for k, lab in
                                        (("internet", "Internet"), ("wifi", "Wi-Fi"), ("signal", "Mobile signal"), ("router", "Router"))],
                "score": None}
    rtt, jit, loss, gw = (q or {}).get("rtt"), (q or {}).get("jitter"), (q or {}).get("loss"), (q or {}).get("rtt_gw")
    wifi_ok = gw is not None and gw <= 10
    where = ("The router and Wi-Fi are fine: the trouble is on the mobile network." if wifi_ok else
             f"The Wi-Fi hop to the router is slow too ({gw:.0f} ms): try moving closer to the router." if gw is not None else "")
    if incident and incident.get("kind") == "down":
        since = time.strftime("%H:%M", time.localtime(incident["start"]))
        st = {"level": "critical", "tag": "Internet down", "title": f"No internet since {since}",
              "text": "The router answers, but the mobile network doesn't. NetCheck checks every 10 seconds and tells you when it's back."}
    elif incident and incident.get("kind") == "wifi":
        st = {"level": "critical", "tag": "Not connected", "title": "This PC can't reach the router",
              "text": "Neither the router nor the internet answers this PC, so the Wi-Fi link or the router itself is the problem."}
    elif q is None:
        st = {"level": "", "tag": "Starting", "title": "Waiting for the first measurement",
              "text": "NetCheck pings the internet every 30 seconds; the first result appears in a moment."}
    elif (incident and incident.get("kind") == "degraded") or (loss or 0) >= 10 or (rtt or 0) >= 300:
        st = {"level": "serious", "tag": "Very slow", "title": "The internet is very slow right now",
              "text": f"{rtt:.0f} ms replies with {loss:.0f}% of pings lost, so pages stall and calls drop. {where}".strip() if rtt is not None
              else f"Most pings get no reply. {where}".strip()}
    elif (jit or 0) > 30 or (rtt or 0) > 120 or (loss or 0) > 0:
        if (jit or 0) > 30:
            title, tag = "Internet works, but it's jumpy right now", "Working, but jumpy"
            what = f"Pages load, but replies vary a lot ({jit:.0f} ms of jitter), so calls and games may stutter."
        elif (loss or 0) > 0:
            title, tag = "Internet works, but drops some packets", "Working, some loss"
            what = f"{loss:.0f}% of pings were lost in the last check, so video and calls may glitch."
        else:
            title, tag = "Internet works, but replies are slow", "Working, but slow"
            what = f"Replies take {rtt:.0f} ms, so pages start loading a little late."
        st = {"level": "warning", "tag": tag, "title": title, "text": f"{what} {where}".strip()}
    else:
        st = {"level": "good", "tag": "All good", "title": "Your internet is working well",
              "text": "Fast replies, steady timing and nothing lost in the last check." + (" The Wi-Fi hop to the router is quick too." if wifi_ok else "")}
    st.update(ping=rtt, jitter=jit, loss=loss, wifi_ms=gw, at=(q or {}).get("at"))
    inet = {"good": "good", "warning": "fair", "serious": "poor", "critical": "poor"}.get(st["level"])
    wifi = None if gw is None else "good" if gw <= 10 else "fair" if gw <= 30 else "poor"
    grades = [((radio or {}).get(leg) or {}).get("grades", {}).get("sinr") for leg in ("lte", "nr")] if radio else []
    grades = [g for g in grades if g]
    sig = None if not grades else "poor" if "poor" in grades else "fair" if "fair" in grades else "good"
    parts = [{"key": "internet", "label": "Internet", "level": inet},
             {"key": "wifi", "label": "Wi-Fi", "level": wifi},
             {"key": "signal", "label": "Mobile signal", "level": sig},
             {"key": "router", "label": "Router", "level": router_level}]
    known = [p["level"] for p in parts if p["level"]]
    score = round(statistics.mean(LEVEL_SCORE[x] for x in known)) if known else None
    return {"status": st, "parts": parts, "score": score}
