"""Theta - local dashboard for your internet connection and the devices on your Wi-Fi."""
import asyncio
import collections
import ipaddress
import json
import socket
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import csv
import io
from datetime import date

import os
import re
import sys

from fastapi import Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

from . import appctl, conn, localuser, optimize, radio, scanner, views
from .audit import KPIS as AUDIT_KPIS, GROUPS as AUDIT_GROUPS, Audit, to_csv_rows as audit_csv, to_html as audit_html, to_pdf as audit_pdf
from .agent.timeline import recent_timeline
from .agent.service import InvestigationService, summary as investigation_summary
from .agent.llm import MODEL_OPTIONS, Narrator
from .agent import assistant, chat_state, chat_stats
from .agent.interpreter import ChartRequest, interpret
from .behavior import Behavior
from .control import Control, valid_mac
from .lan import LOCAL_HOSTS, Lan
from .livemon import LiveMonitor
from .history import History
from .ml import Insights
from .notify import Notifier, fmt_dur
from .stability import Stability
from .dnsblock import DnsBlock, PRESETS as DNS_PRESETS
from .traffic import Traffic
from .identify import classify, is_random_mac, norm_mac, vendor_for
from .router import (CREDS_ENCRYPTED, CertChanged, NoHttps, Router, RouterTimeout, UbusError, forget_credentials, load_credentials,
                     save_credentials, short_fp)
from .usage import UsageTracker

import requests

STATIC = Path(__file__).resolve().parent / "static"
ROUTER_POLL_S = 5            # whole-network counters: cheap, always every 5 s
CT_MIN_S, CT_MAX_S = 5, 60   # connection table (per-device usage): expensive, adaptive cadence
HEALTH_EVERY_S = 30
SCAN_EVERY_S = 180

router = Router()
tracker = UsageTracker()
qhist = History()
insights = Insights(tracker, qhist)
notifier = Notifier(qhist)
lan = Lan(qhist, alert=lambda title, body, key: notifier.send("phone_pin", title, body, key=key))
behavior = Behavior()
control = Control(router)
audit = Audit(qhist)
stability = Stability(qhist)
stability.install_crash_hooks()   # uncaught errors in any thread and hard crashes -> data/crash.log
stability.start_run()             # also works out how the previous run ended
traffic = Traffic(behavior.db, behavior.lock)
audit.stability = stability  # the audit's Stability section reads PC events and gaps through it
dnsblock = DnsBlock(router, qhist)
SNAPSHOT_EVERY_S = 600
ROLLUP_EVERY_S = 3600
STARTED = time.time()


def _investigation_router_snapshot() -> dict:
    """Use Theta's continuously refreshed, read-only router and radio snapshots."""
    now = time.time()
    system = state.get("router_system") or {}
    system_at = float(system.get("read_at") or state.get("system_at") or 0)
    current_radio = state.get("radio") or {}
    radio_at = float(current_radio.get("at") or 0)
    def signal_leg(leg: dict | None) -> dict | None:
        if not leg:
            return None
        return {key: leg.get(key) for key in ("band", "rsrp", "rsrq", "sinr", "grades")}
    return {
        "router": {"at": system_at or None, "age_s": round(now - system_at, 1) if system_at else None,
                   "fresh": bool(system_at and 0 <= now - system_at <= 60),
                   "load": system.get("load"), "memory_available": system.get("mem_avail"),
                   "health": {k: poll.get("health", {}).get(k) for k in ("max_ms", "ok", "fail", "entries")},
                   "error": state.get("router_error")},
        "radio": {"at": radio_at or None, "age_s": round(now - radio_at, 1) if radio_at else None,
                  "fresh": bool(radio_at and 0 <= now - radio_at <= 45),
                  "endc": current_radio.get("endc"), "mode": current_radio.get("mode"),
                  "lte": signal_leg(current_radio.get("lte")), "nr": signal_leg(current_radio.get("nr"))},
    }


narrator = Narrator(enabled=lambda: qhist.get("agent_llm_enabled", "0") == "1", autostart=True)
investigations = InvestigationService(qhist.path, network_info=scanner.local_network,
                                      router_snapshot=_investigation_router_snapshot, narrator=narrator)


def gateway_mac() -> str | None:
    net = scanner.local_network()
    return scanner.arp_table(net.get("ip") or "").get(net.get("gateway")) if net.get("ip") else None


def _router_read(gw_ip: str) -> float | None:
    """When the router Theta is logged in to was last read through this gateway: proof that it's the home network."""
    return state["router_polled"] if router.logged_in and router.host == gw_ip else None


def _fmt_bytes(b: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if b < 1000 or unit == "TB":
            return f"{b:.0f} {unit}" if unit == "B" or b >= 100 else f"{b:.1f} {unit}"
        b /= 1000


def on_incident(event: str, inc: dict):
    """Called by the quality sampler when an incident has lasted long enough, and when it ends."""
    mr = float(qhist.get("last_manual_reboot", 0) or 0)
    if mr and 0 <= inc["start"] - mr < MANUAL_REBOOT_QUIET_S:
        return  # the router restart you asked for: it's still in the outage log, just no notification
    kind, dur = inc["kind"], fmt_dur(time.time() - inc["start"] if event == "notify" else inc["end"] - inc["start"])
    cat = "degraded" if kind == "degraded" else "outage"
    if event == "notify":
        worst = "no reply" if (inc["worst"] or 0) >= 2000 else f"{inc['worst'] or 0:.0f} ms"
        title, body = {
            "down": ("Internet is down", f"The router is fine but the mobile network isn't answering ({dur} so far)."),
            "wifi": ("This PC can't reach the router", f"The Wi-Fi link or the router itself stopped answering ({dur} so far)."),
            "degraded": ("Connection is struggling", f"Up to {inc['max_loss']:.0f}% packet loss, worst {worst}, for {dur}."),
        }[kind]
        notifier.send(cat, title, body, key=f"inc-{inc['id']}")
    else:
        what = {"down": "Internet is back", "wifi": "This PC reached the router again", "degraded": "Connection recovered"}[kind]
        notifier.send(cat, what, f"{inc['label']} lasted {dur}.", key=f"inc-{inc['id']}-end")


qhist.on_event = on_incident


def _investigate_closed_incident(incident: dict):
    """Queue every closed incident, including short incidents that did not trigger a notification."""
    investigations.start_incident(int(incident["id"]), f"Automatic investigation for {incident['label']}")


qhist.on_incident_closed = _investigate_closed_incident


def _investigate_past_incidents(days: int = 30):
    """Once per start: give every closed incident of the last 30 days an investigation, so the timeline isn't
    full of "no saved investigation". Incidents that already have one are skipped (start_incident dedupes)."""
    try:
        with qhist.lock:
            ids = [r[0] for r in qhist.db.execute(
                "SELECT id FROM incidents WHERE end IS NOT NULL AND start > ? AND id NOT IN "
                "(SELECT incident_id FROM investigations WHERE kind = 'investigation' AND incident_id IS NOT NULL) "
                "ORDER BY start DESC", (time.time() - days * 86400,))]
    except Exception as e:  # the investigations table may not exist yet on a brand-new install
        print("past incident investigation lookup error:", e)
        return
    for incident_id in ids:
        try:
            investigations.start_incident(incident_id, "Investigation of an earlier incident")
        except Exception as e:
            print("past incident investigation enqueue error:", e)


def check_alerts(ins: dict):
    """Data-plan thresholds and per-device usage spikes, after each model rebuild."""
    mo = ins.get("month") or {}
    if mo.get("quota_gb"):
        pct = 100 * mo["used"] / (mo["quota_gb"] * 1e9)
        crossed = [t for t in (80, 95, 100) if pct >= t]
        if crossed:
            top = crossed[-1]
            notifier.send("quota", "Data plan used up" if top == 100 else f"Data plan {top}% used",
                          f"{_fmt_bytes(mo['used'])} of {mo['quota_gb']:g} GB since {mo['period_start']} (measured by Theta)."
                          + (f" At this pace it runs out {mo['quota_date']}." if mo.get("quota_date") and top < 100 else ""),
                          key=f"quota-{mo['period_start']}-{mo['quota_gb']}-{top}")
    for a in (ins.get("devices") or {}).get("anomalies", []):
        if a.get("ts") and time.time() - a["ts"] < 2 * 3600:
            ratio = max(2, round(a["bytes"] / max(a["typical"], 1e6)))
            notifier.send("usage_spike", f"{a['name']} is using a lot of data",
                          f"{_fmt_bytes(a['bytes'])} in the hour from {a['t']}, about {ratio}× its usual {_fmt_bytes(a['typical'])}.",
                          key=f"spike-{a['mac']}-{int(a['ts'])}")
WAN_HIST = collections.deque(maxlen=120)  # (time, download B/s, upload B/s) every ~5 s while the router is read
state = {"scan": None, "scanning": False, "test": None, "testing": False, "speed": None, "speeding": False,
         "router_clients": [], "router_leases": {}, "router_wan": {}, "router_system": {},
         "router_polled": None, "router_error": None, "wan_prev": None, "wan_rate": {},
         "coverage": {"wan": 0, "attributed": 0}}
qhist.net.router_read = _router_read
livemon = LiveMonitor(wan_rate=lambda: state["wan_rate"] if router.logged_in else {})
# connection-table cadence + the WAN byte total at the last successful table read (both must cover the same window)
poll = {"ct_interval": float(CT_MIN_S), "next_ct": 0.0, "ct_wan_ref": None, "ct_prev_at": None,
        "health": {"since": time.time(), "max_ms": 0, "ok": 0, "fail": 0, "entries": None}}
_poll_lock = threading.Lock()
_speed_guard = threading.Lock()
_radio_rep_lock = threading.Lock()
_radio_rep_cache: tuple[float, dict] | None = None


# ---------------- background jobs ----------------
def _adapt_ct(info: dict):
    """Slow down when the router answers slowly, speed back up when it's healthy again."""
    iv, ms = poll["ct_interval"], info.get("ms", 0)
    if (not info.get("ok") and info.get("error") == "timeout") or ms > 3000:
        iv = min(CT_MAX_S, max(iv * 2, 10))
    elif info.get("ok") and ms < 1000:
        iv = max(CT_MIN_S, iv * 0.8)
    poll["ct_interval"] = iv
    poll["next_ct"] = time.time() + iv


def _record_health(now: float):
    h = poll["health"]
    if now - h["since"] < HEALTH_EVERY_S:
        return
    count, mx = router.conntrack_count()
    sysinfo = state.get("router_system") or {}
    load = sysinfo.get("load") or [None]
    qhist.add_health((now, h["max_ms"] or None, h["ok"], h["fail"], h["entries"], poll["ct_interval"], load[0], count, mx),
                     {"mem_total": sysinfo.get("mem_total"), "mem_avail": sysinfo.get("mem_avail"), "swap_used": sysinfo.get("swap_used"),
                      "uptime": sysinfo.get("uptime_s"), "load5": load[1] if len(load) > 1 else None,
                      "load15": load[2] if len(load) > 2 else None})
    poll["health"] = {"since": now, "max_ms": 0, "ok": 0, "fail": 0, "entries": None}


def router_poll_once():
    with _poll_lock:
        if not router.logged_in or router.expired_since is not None:
            return
        _router_poll_once_locked()


def _router_poll_once_locked():
    now = time.time()
    do_ct = now >= poll["next_ct"]
    ct = router.conntrack() if do_ct else None
    netdevs = router.network_devices()  # right after the connection table so both cover the same window
    clients = router.wireless_clients(netdevs)
    if not state["router_leases"] or now - state.get("leases_at", 0) > 30:
        state["router_leases"], state["leases_at"] = router.leases(), now
    leases = state["router_leases"]
    covered = tracker.feed_wifi(clients, now)
    wan = router.wan(netdevs)
    # 1) whole-network rate + WAN usage: every tick
    prev = state["wan_prev"]
    if prev and wan.get("rx_bytes") is not None and prev[1] is not None:
        el = max(now - prev[0], 0.001)
        dd = wan["rx_bytes"] - prev[1] if wan["rx_bytes"] >= prev[1] else wan["rx_bytes"]
        du = wan["tx_bytes"] - prev[2] if wan["tx_bytes"] >= prev[2] else wan["tx_bytes"]
        state["wan_rate"] = {"down_bps": dd / el, "up_bps": du / el}
        if not WAN_HIST or now - WAN_HIST[-1][0] >= 4.5:  # one point every ~5 s: the last 10 minutes, for the top bar's line
            WAN_HIST.append((round(now, 1), round(dd / el), round(du / el)))
        tracker._add("WAN", dd, du, now)
    if wan.get("rx_bytes") is not None:
        state["wan_prev"] = (now, wan["rx_bytes"], wan["tx_bytes"])
    # per-band Wi-Fi throughput from each radio interface's counters (the driver doesn't say which device is on which band)
    wifi, wprev = wan.get("wifi_ifaces") or {}, state.get("wifi_prev")
    if wprev and wifi:
        el = max(now - wprev[0], 0.001)
        state["wifi_rate"] = {n: {"down_bps": max(0, v["down"] - wprev[1].get(n, v)["down"]) / el,
                                  "up_bps": max(0, v["up"] - wprev[1].get(n, v)["up"]) / el} for n, v in wifi.items()}
    if wifi:
        state["wifi_prev"] = (now, {n: dict(v) for n, v in wifi.items()})
    # 2) per-device usage: only when the connection table was due
    if do_ct:
        info = router.last_ct
        h = poll["health"]
        h["max_ms"] = max(h["max_ms"], info.get("ms", 0))
        h["ok" if info.get("ok") else "fail"] += 1
        if info.get("ok"):
            h["entries"] = info.get("entries")
        total = wan["rx_bytes"] + wan["tx_bytes"] if wan.get("rx_bytes") is not None else None
        ref = poll["ct_wan_ref"]
        wan_delta = (total - ref if total >= ref else total) if total is not None and ref is not None else None
        dt = now - poll["ct_prev_at"] if poll["ct_prev_at"] else poll["ct_interval"]
        lan_prefix = ".".join((scanner.local_network().get("ip") or "192.168.1.1").split(".")[:3]) + "."
        ip_to_mac = {l["ip"]: m for m, l in leases.items() if l.get("ip")}
        for d in (state["scan"] or {}).get("devices", []):
            ip_to_mac[d["ip"]] = d["mac"]  # live ARP beats possibly stale leases
        attributed = tracker.feed_conntrack(ct, ip_to_mac, lan_prefix, covered, now, dt, wan_delta)
        try:
            dnsblock.note_flows(ct, ip_to_mac, lan_prefix, scanner.local_network().get("gateway"), now)
        except Exception as e:
            print("dns bypass feed error:", e)
        try:
            behavior.feed(ct, tracker.last_growth, ip_to_mac, lan_prefix, now)
        except Exception as e:
            print("behavior feed error:", e)
        if ct is not None:  # a failed read keeps the old window open, so nothing is lost or double counted
            if wan_delta is not None:
                cov = state["coverage"]
                cov["wan"] += wan_delta
                cov["attributed"] += attributed + sum((tracker.live.get(m, {}).get("down_bps", 0) +
                                                       tracker.live.get(m, {}).get("up_bps", 0)) * dt for m in covered)
            poll["ct_wan_ref"], poll["ct_prev_at"] = total, now
        _adapt_ct(info)
        if info.get("ok"):
            state["router_error"] = None
        elif info.get("error") == "timeout":
            state["router_error"] = (f"Router is slow: the connection table didn't answer within 15 s. "
                                     f"Checking every {poll['ct_interval']:.0f} s until it recovers.")
        else:
            state["router_error"] = router.last_error or info.get("detail") or "Couldn't read the connection table"
    if not state["router_system"] or now - state.get("system_at", 0) > 60:
        state["router_system"], state["system_at"] = router.system(), now
        if state["router_system"].get("read_at"):
            try:
                stability.observe_router(state["router_system"].get("uptime_s"), state["router_system"]["read_at"])
            except Exception as e:
                print("stability (router) error:", e)
    _record_health(now)
    state.update(router_clients=clients, router_wan=wan, router_polled=now)


RADIO_EVERY_S = 15
_radio_lock = threading.Lock()


def read_radio(max_age: float = 0) -> dict | None:
    """Latest 4G/5G reading; asks the router again only when the cached one is older than max_age seconds."""
    cur = state.get("radio")
    if cur and time.time() - cur["at"] < max_age:
        return cur
    with _radio_lock:
        cur = state.get("radio")
        if cur and time.time() - cur["at"] < max_age:
            return cur
        try:
            r = radio.read(router)
        except Exception as e:
            state["radio_error"] = f"{type(e).__name__}: {e}"[:200]
            return cur
        state["radio"], state["radio_error"] = r, None
        return r


def radio_loop():
    while True:
        t0 = time.time()
        if router.logged_in and router.expired_since is None:
            r = read_radio(max_age=2)
            if r and r["at"] >= t0 - 3:
                try:
                    qhist.add_radio(r)
                except Exception as e:
                    print("radio store error:", e)
        time.sleep(max(1.0, RADIO_EVERY_S - (time.time() - t0)))


def router_loop():
    while True:
        t0 = time.time()
        if router.can_retry:
            router.retry_login()  # saved login failed earlier (router unreachable/slow): try again with backoff
        if router.logged_in and router.expired_since is None:
            try:
                router_poll_once()
            except Exception as e:
                state["router_error"] = router.last_error or str(e)
        elif router.last_error:
            state["router_error"] = router.last_error
        time.sleep(max(1.0, ROUTER_POLL_S - (time.time() - t0)))


async def do_scan():
    if state["scanning"]:
        return
    state["scanning"] = True
    try:
        res = await scanner.scan()
        gw_mac = next((d["mac"] for d in res.get("devices", []) if d.get("is_gateway")), None)
        if qhist.net.verdict(res.get("gateway"), gw_mac) if gw_mac else qhist.net.away():
            # another network: its devices aren't yours, so no alerts, no quarantine, nothing remembered.
            # The last home scan ages out, so home devices show as offline rather than mixed with strangers.
            state["scan_away"] = res.get("at")
            return
        state["scan"] = res
        known = tracker.seen()
        if known:  # never on the very first scan, when every device is "new"
            names = tracker.names()
            for d in res.get("devices", []):
                if d["mac"] in known or d.get("is_self") or d.get("is_gateway"):
                    continue
                nm = names.get(d["mac"]) or d.get("hostname") or (d.get("vendor") or "Unknown") + " device"
                held = control.quarantine_new
                if held:
                    control.quarantine(d["mac"], nm)
                    monitor_wake.set()
                notifier.send("new_device", "New device on your Wi-Fi",
                              f"{nm} at {d.get('ip')} ({d.get('vendor') or 'unknown maker'}, {d['mac']})."
                              + (" It uses a private (randomized) MAC, typical of phones and laptops." if d.get("random_mac") else "")
                              + (" Its internet is blocked until you approve it on the Devices page." if held else ""),
                              key=f"dev-{d['mac']}")
        tracker.remember(res.get("devices", []), time.time())
    finally:
        state["scanning"] = False


# ---------------- presence, behavior and control (every 20 s) ----------------
MONITOR_EVERY_S = 20
FLAGS_EVERY_S = 120
monitor_wake = threading.Event()


def online_macs(now: float) -> set[str]:
    """Online = connections in the router's table in the last 90 s, or answered the latest LAN scan."""
    on = {m for m, lv in tracker.live.items() if now - lv.get("last_active", 0) < 90}
    scan = state["scan"] or {}
    if scan.get("at") and now - scan["at"] < SCAN_EVERY_S + 60:
        on |= {d["mac"] for d in scan.get("devices", []) if d.get("mac")}
    on |= {c["mac"] for c in state["router_clients"] if c.get("mac")}
    on.discard("WAN")
    return on


def usage_rows(mac: str, days: int = 15) -> list[tuple]:
    since = time.strftime("%Y-%m-%d %H", time.localtime(time.time() - days * 86400))
    with tracker.lock:
        return tracker.db.execute("SELECT hour, down + up FROM usage_hourly WHERE mac = ? AND hour >= ? ORDER BY hour",
                                  (mac, since)).fetchall()


def protected_macs() -> set[str]:
    """This PC and the router: never blocked, or you could lock yourself out."""
    out = {d["mac"] for d in (state["scan"] or {}).get("devices", []) if d.get("is_self") or d.get("is_gateway")}
    self_mac = scanner.local_network().get("mac")
    if self_mac:
        out.add(norm_mac(self_mac))
    gm = gateway_mac()
    if gm:
        out.add(gm)
    return out


def on_presence(event: str, mac: str, sess: dict):
    if not control.policy(mac).get("watch"):
        return
    name = _device_names().get(mac, mac)
    if event == "online":
        notifier.send("device_watch", f"{name} is online",
                      f"It showed up at {time.strftime('%H:%M', time.localtime(sess['start']))}.",
                      key=f"watch-{mac}-on-{int(sess['start'])}")
    else:
        notifier.send("device_watch", f"{name} went offline",
                      f"Last seen {time.strftime('%H:%M', time.localtime(sess['last']))}, "
                      f"after {fmt_dur(sess['last'] - sess['start'])} online.",
                      key=f"watch-{mac}-off-{int(sess['start'])}")


behavior.on_change = on_presence


def check_behavior():
    seen, names = tracker.seen(), _device_names()
    for mac in set(behavior.live) | set(behavior.open):
        for f in behavior.flags(mac, usage_rows(mac), (seen.get(mac) or {}).get("type")):
            if f["level"] == "warning":
                notifier.send("behavior", f"{names.get(mac, mac)}: {f['label'][:1].lower() + f['label'][1:]}", f["why"],
                              key=f"beh-{mac}-{f['id']}-{time.strftime('%Y-%m-%d')}")


def stability_loop():
    """Heartbeat every minute; router processes and storage every 10 minutes; daily traffic rollup every hour."""
    last_snap = last_roll = last_stab = last_cov = 0.0
    while True:
        now = time.time()
        try:
            stability.beat()
        except Exception as e:
            print("heartbeat error:", e)
        if narrator.last_state != "ready":
            try:  # notices Ollama started after Theta; becoming ready retries the standard-text fallbacks
                narrator.status()
            except Exception as e:
                print("narrator status error:", e)
        if now - last_stab >= 240:  # keep the home page's stability summary warm (reading the event log takes seconds)
            last_stab = now
            try:
                _home_cache["stability"] = (time.time(), stability.summary(30))
            except Exception as e:
                print("stability summary error:", e)
        if router.logged_in and router.expired_since is None:
            try:
                if dnsblock.resume_if_due():
                    notifier.send("outage", "Ad blocking is back on", "The pause you set on the Router page has ended.",
                                  key=f"dnsblock-resume-{int(now // 60)}")
            except Exception as e:
                print("dns blocking resume error:", e)
            try:
                g = dnsblock.guard_tick(scanner.local_network().get("gateway"))
                if g and g["state"] == "rolled_back":
                    label = DNS_PRESETS.get(g["to"], {}).get("label", g["to"])
                    notifier.send("outage", "Ad blocking went back to a safer list",
                                  f"The new set was undone because {g['why']}. Now using: {label}.",
                                  key=f"dnsblock-rollback-{int(now // 60)}")
            except Exception as e:
                print("dns blocking check error:", e)
        if now - last_cov >= 1800 and router.logged_in and router.expired_since is None:
            last_cov = now
            try:
                gw = scanner.local_network().get("gateway")
                cfg = dnsblock.config()
                if gw and cfg["enabled"] and cfg["sources"] and not float(qhist.get("dnsblock_pause_until", 0) or 0) > now:
                    dnsblock.coverage(gw)
            except Exception as e:
                print("dns coverage check error:", e)
        if now - last_snap >= SNAPSHOT_EVERY_S and router.logged_in and router.expired_since is None:
            last_snap = now
            try:
                stability.router_snapshot(router)
            except Exception as e:
                print("router snapshot error:", e)
        if now - last_roll >= ROLLUP_EVERY_S:
            last_roll = now
            try:
                behavior.flush(now)
                traffic.rollup()
            except Exception as e:
                print("traffic rollup error:", e)
        time.sleep(60)


def monitor_loop():
    last_flags = 0.0
    while True:
        now = time.time()
        try:
            behavior.update_presence(online_macs(now), now)
            if router.logged_in and router.expired_since is None:
                behavior.resolve_pending(router)
                control.sync(now)
            behavior.flush(now)
            if now - last_flags > FLAGS_EVERY_S:
                last_flags = now
                check_behavior()
        except Exception as e:
            print("monitor error:", type(e).__name__, e)
        monitor_wake.wait(MONITOR_EVERY_S)
        monitor_wake.clear()


async def scan_loop():
    while True:
        try:
            await do_scan()
        except Exception as e:
            print("scan error:", e)
        await asyncio.sleep(SCAN_EVERY_S)


@asynccontextmanager
async def lifespan(app):
    if narrator.enabled():
        investigations.warm_narrator()
    creds = load_credentials()
    if creds:
        try:
            await asyncio.to_thread(router.login, *creds)
        except Exception as e:  # unreachable at startup (e.g. Wi-Fi not up yet): router_loop retries with backoff
            state["router_error"] = f"Saved login failed ({type(e).__name__}: {e}); retrying in the background"
    threading.Thread(target=router_loop, daemon=True).start()
    threading.Thread(target=qhist.loop, args=(state,), daemon=True).start()
    threading.Thread(target=insights_loop, daemon=True).start()
    threading.Thread(target=audit_loop, daemon=True, name="audit").start()
    threading.Thread(target=stability_loop, daemon=True, name="stability").start()
    threading.Thread(target=auto_speed_loop, daemon=True).start()
    threading.Thread(target=radio_loop, daemon=True).start()
    threading.Thread(target=auto_recover_loop, daemon=True).start()
    threading.Thread(target=monitor_loop, daemon=True, name="monitor").start()
    threading.Thread(target=lan.watch, args=(app, gateway_mac, lambda: scanner.local_network().get("ip")), daemon=True,
                     name="phone-view-watch").start()
    investigations.resume_pending()
    for incident_id in qhist.recovered_incident_ids:
        try:
            investigations.start_incident(incident_id, "Automatic investigation for an incident closed while Theta was stopped")
        except Exception as e:
            print("recovered incident investigation enqueue error:", e)
    threading.Thread(target=_investigate_past_incidents, daemon=True, name="investigation-backfill").start()
    task = asyncio.create_task(scan_loop())
    yield
    task.cancel()
    investigations.shutdown()
    stability.mark_clean("shutdown")  # Ctrl+C / a normal server stop
    lan.stop()
    try:
        behavior.flush(time.time(), force=True)
    except Exception:
        pass


app = FastAPI(title="Theta", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.middleware("http")
async def no_cache(request, call_next):
    resp = await call_next(request)
    resp.headers["Cache-Control"] = "no-cache"  # local app: always serve the latest page/script
    return resp


@app.middleware("http")
async def phone_gate(request: Request, call_next):
    """Requests that don't come from this PC arrived through phone view: PIN first, then read-only (see lan.py)."""
    client = request.client.host if request.client else ""
    if client in LOCAL_HOSTS:
        server_port = (request.scope.get("server") or ("", 0))[1]
        if not await asyncio.to_thread(localuser.same_user, client, request.client.port, server_port):
            return JSONResponse({"detail": "Only the account that runs Theta on this PC can use it"}, status_code=403)
    verdict = lan.gate(client, request.method, request.url.path, request.cookies.get("nc_lan"))
    if verdict is None:
        return await call_next(request)
    if verdict == "pin":
        return FileResponse(STATIC / "pin.html", headers={"Cache-Control": "no-cache"})
    return JSONResponse({"detail": {"auth": "Enter the PIN first", "off": "Phone view is off"}.get(
        verdict, "Only available on the PC running Theta")}, status_code=401 if verdict == "auth" else 403)


SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
_OWN_NAMES = {n for h in {socket.gethostname().lower()} for n in (h, h + ".local", h + ".lan", h + ".home")}


def _hostname(host: str) -> str:
    """'127.0.0.1:8765' -> '127.0.0.1', '[::1]:8765' -> '::1'."""
    host = host.strip().lower()
    if host.startswith("["):
        return host[1:host.find("]")] if "]" in host else host
    return host.rsplit(":", 1)[0] if host.count(":") == 1 else host


def _host_ok(host: str) -> bool:
    """Only addresses that can't be a website's name: an IP, localhost or this PC's own name. This stops DNS
    rebinding, where a website points its own domain at 127.0.0.1 to read Theta's pages as if it were Theta."""
    name = _hostname(host)
    if name == "localhost" or name in _OWN_NAMES:
        return True
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        return False


def request_guard(method: str, path: str, headers) -> str | None:
    """None = allow, else the reason for refusing. Other websites must not drive Theta through your browser:
    no changes (quit, phone view, router logout, load test...) and no API reads from a page that isn't Theta's own.
    Tools without a browser (Theta.bat, curl) send neither Origin nor Sec-Fetch-Site and are allowed."""
    host = headers.get("host", "")
    if not _host_ok(host):
        return "Unknown host name"
    site = headers.get("sec-fetch-site")
    if path.startswith("/api/") and site in ("cross-site", "same-site"):
        return "Requests from other websites aren't allowed"
    if method not in SAFE_METHODS:
        origin = headers.get("origin")
        if origin is not None and origin.lower() not in (f"http://{host.lower()}", f"https://{host.lower()}"):
            return "Requests from other websites aren't allowed"
    return None


@app.middleware("http")
async def site_guard(request: Request, call_next):
    """Runs first (added last): refuse other websites before anything else looks at the request."""
    why = request_guard(request.method, request.url.path, request.headers)
    if why:
        return JSONResponse({"detail": why}, status_code=403)
    return await call_next(request)


FRAME_HEADERS = {"X-Frame-Options": "DENY", "Content-Security-Policy": "frame-ancestors 'none'"}


@app.middleware("http")
async def frame_guard(request: Request, call_next):
    """Outermost (added last), so every answer carries it: the dashboard, the PIN page and the refusals above.
    No page of Theta may be shown inside another site's frame: a hidden frame over a decoy page could otherwise
    turn your clicks into blocking a device, rebooting the router or turning on phone view (clickjacking)."""
    resp = await call_next(request)
    resp.headers.update(FRAME_HEADERS)
    return resp


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/m")
def phone_page():
    return FileResponse(STATIC / "phone.html")


# ---------------- connection ----------------
@app.get("/api/live")
def live():
    net = scanner.local_network()
    return {"pc": conn.pc_traffic(), "adapter": {k: net.get(k) for k in ("alias", "ip", "gateway", "speed", "mac")},
            "wan": state["router_wan"], "wan_rate": state["wan_rate"], "wan_hist": list(WAN_HIST), "router_system": state["router_system"],
            "wan_usage": tracker.totals().get("WAN"), "coverage": state["coverage"],
            "platform": "windows" if scanner.IS_WIN else sys.platform, "creds_encrypted": CREDS_ENCRYPTED,
            "router": {"logged_in": router.logged_in, "host": router.host, "user": router.username,
                       "error": state["router_error"] or router.last_error, "polled": state["router_polled"],
                       **router.status()},
            "polling": {"ct_interval": round(poll["ct_interval"], 1), "last_ct": router.last_ct},
            "scanning": state["scanning"], "testing": state["testing"], "speeding": state["speeding"]}


@app.get("/api/livemon")
def livemon_read(after: int = 0):
    """Live monitor: one-second pings to the router and the internet, DNS / HTTPS timing and this PC's throughput.
    Reading it keeps the sampler running; it stops by itself 30 s after the last read. `after`: the last seq the page has."""
    livemon.touch()
    return livemon.snapshot(max(0, after))


@app.get("/api/livemon/stream")
async def livemon_stream(request: Request):
    """The live monitor as server-sent events: first everything in memory ("init"), then each sample the moment its
    pings come back, with the last minute's summary. Closing the page ends the stream; the sampler stops 30 s later."""
    loop = asyncio.get_running_loop()
    q = livemon.subscribe(loop)

    async def events():
        try:
            yield "retry: 2000\n\n"
            yield f"event: init\ndata: {json.dumps(livemon.snapshot(0), separators=(',', ':'))}\n\n"
            while True:
                try:
                    item = await asyncio.wait_for(q.get(), timeout=10)
                except asyncio.TimeoutError:
                    if await request.is_disconnected():
                        break
                    yield ": keep-alive\n\n"
                    continue
                yield f"data: {json.dumps(item, separators=(',', ':'))}\n\n"
        finally:
            livemon.unsubscribe(q)

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post("/api/livemon/stop")
def livemon_stop():
    livemon.stop()
    return {"running": False}


@app.post("/api/test")
async def run_test():
    if state["testing"]:
        raise HTTPException(409, "Test already running")
    state["testing"] = True
    try:
        state["test"] = await asyncio.to_thread(conn.full_test)
    finally:
        state["testing"] = False
    return state["test"]


@app.get("/api/test")
def last_test():
    return state["test"] or {}


class SpeedReq(BaseModel):
    max_mb_down: int = 40
    max_mb_up: int = 10


@app.post("/api/speedtest")
async def speedtest(req: SpeedReq):
    with _speed_guard:
        if state["speeding"] or state["loadtesting"]:
            raise HTTPException(409, "A speed or load test is already running")
        state["speeding"] = True
    try:
        down_mb = max(1, min(req.max_mb_down, 500))
        up_mb = max(1, min(req.max_mb_up, 100))
        res = await asyncio.to_thread(conn.speed_test, down_mb, up_mb)
    finally:
        with _speed_guard:
            state["speeding"] = False
    if "error" in res:
        raise HTTPException(409, res["error"])
    state["speed"] = res
    qhist.add_speed(res, auto=False)
    return res


@app.get("/api/speedtest/progress")
def speed_progress():
    return conn.speed_progress()


@app.get("/api/speedtests")
def speed_history(limit: int = 200):
    return {"tests": qhist.speeds(max(1, min(limit, 1000))), "running": state["speeding"]}


@app.get("/api/speedtest")
def last_speed():
    if not state["speed"]:
        last = qhist.speeds(1)
        if last:
            s = last[0]
            return {"at": s["at"], "download": {"mbps": s["down_mbps"], "bytes": 0}, "upload": {"mbps": s["up_mbps"], "bytes": s["bytes"]}}
    return state["speed"] or {}


AUTO_RESTART_COOLDOWN_S = 2 * 3600


def auto_recover_check(now: float, rtr=None, hist=None, ntf=None) -> str | None:
    """Opt-in: restart the router when the internet has been down for N minutes while the router still answers.

    Only the "down" kind counts (router reachable, mobile network not answering). At most once per incident and
    once every 2 hours. Returns what it did (for logging/tests): None | "cooldown" | "no_router" | "restarted" | "failed".
    """
    rtr, hist, ntf = rtr or router, hist or qhist, ntf or notifier
    mins = float(hist.get("autorestart_min", 0) or 0)
    cur = hist._open
    if mins <= 0 or not cur or cur["kind"] != "down" or cur.get("auto_restarted") or now - cur["start"] < mins * 60:
        return None
    if now - float(hist.get("last_auto_restart", 0) or 0) < AUTO_RESTART_COOLDOWN_S:
        return "cooldown"
    if not rtr.logged_in or rtr.expired_since is not None:
        return "no_router"
    cur["auto_restarted"] = True
    hist.put("last_auto_restart", now)
    down_for = fmt_dur(now - cur["start"])
    try:
        rtr.call("system", "reboot")
    except Exception as e:
        ntf.send("outage", "Automatic router restart failed", f"The internet had been down for {down_for}; the restart "
                 f"didn't go through ({type(e).__name__}).", key=f"autorestart-{cur['id']}")
        return "failed"
    ntf.send("outage", "Theta restarted the router", f"The internet had been down for {down_for} while the router still "
             "answered. It's back in about 2 minutes.", key=f"autorestart-{cur['id']}")
    return "restarted"


def auto_recover_loop():
    while True:
        try:
            res = auto_recover_check(time.time())
            if res:
                print("auto recover:", res)
        except Exception as e:
            print("auto recover error:", e)
        time.sleep(20)


def auto_speed_loop():
    """Optional small speed tests on a schedule (off by default: they use mobile data)."""
    time.sleep(60)
    while True:
        try:
            hours = float(qhist.get("auto_speed_hours", 0) or 0)
            mb = int(qhist.get("auto_speed_mb", 10) or 10)
            last_auto = next((s["at"] for s in qhist.speeds(200, include_radio=False) if s["auto"]), 0)
            mo = (insights._cache or {}).get("month") or {}
            plan_full = mo.get("quota_gb") and mo["used"] >= 0.9 * mo["quota_gb"] * 1e9
            run_it = False
            if hours > 0 and time.time() - last_auto >= hours * 3600 and not plan_full and qhist._open is None:
                with _speed_guard:
                    if not state["speeding"] and not state.get("loadtesting"):
                        state["speeding"] = True
                        run_it = True
            if run_it:
                try:
                    res = conn.speed_test(max(1, round(mb * 0.8)), max(1, round(mb * 0.2)), seconds=6)
                finally:
                    with _speed_guard:
                        state["speeding"] = False
                if "error" not in res:
                    state["speed"] = res
                    qhist.add_speed(res, auto=True)
        except Exception as e:
            print("auto speed test error:", e)
        time.sleep(60)


# ---------------- devices ----------------
@app.post("/api/scan")
async def scan_now():
    await do_scan()
    return {"ok": True}


@app.get("/api/devices")
def devices():
    now = time.time()
    scan = state["scan"] or {}
    names, totals, seen = tracker.names(), tracker.totals(), tracker.seen()
    policies = control.policies()
    reasons, last_seen = control.reasons(now, policies=policies), behavior.last_seen()
    leases = state["router_leases"]
    wifi = {c["mac"]: c for c in state["router_clients"]}
    by_mac: dict[str, dict] = {}

    for d in scan.get("devices", []):
        if d["mac"] in by_mac:  # same device answering on several IPs
            first = by_mac[d["mac"]]
            first.setdefault("other_ips", []).append(d["ip"])
            if d.get("hostname") and not first.get("hostname"):
                first.update(hostname=d["hostname"], names=d["names"], type=d["type"])
            continue
        by_mac[d["mac"]] = dict(d, online=True, via=["scan"])
    lan_prefix = ".".join((scan.get("self_ip") or "192.168.1.1").split(".")[:3]) + "."
    for mac in set(wifi) | set(leases):
        lease, w = leases.get(mac, {}), wifi.get(mac)
        if lease.get("ip") and not lease["ip"].startswith(lan_prefix) and mac not in by_mac:
            continue  # neighbour on the carrier side, not a device on your Wi-Fi
        d = by_mac.setdefault(mac, {"mac": mac, "ip": lease.get("ip"), "hostname": None, "ports": [],
                                    "random_mac": is_random_mac(mac), "via": []})
        if lease.get("hostname") and lease["hostname"] != "*":
            d["hostname"] = d.get("hostname") or lease["hostname"]
            d.setdefault("names", {})["dhcp"] = lease["hostname"]
        d["ip"] = d.get("ip") or lease.get("ip")
        if w:
            d["wifi"] = w
            d["online"] = True
            d["via"].append("router")
        elif mac in leases:
            d.setdefault("online", False)
            d["lease_expires"] = lease.get("expires")
    # devices seen in past scans but not now
    for mac, s in seen.items():
        if mac not in by_mac and mac in totals and mac != "WAN":
            by_mac[mac] = {"mac": mac, "ip": s["ip"], "hostname": s["hostname"], "vendor": s["vendor"],
                           "type": s["type"], "online": False, "via": ["history"], "ports": []}

    gw, self_ip = scan.get("gateway"), scan.get("self_ip")
    for mac, d in by_mac.items():
        if "vendor" not in d:
            d["vendor"] = vendor_for(mac) if not is_random_mac(mac) else None
        d["is_self"] = d.get("is_self") or d.get("ip") == self_ip
        d["is_gateway"] = d.get("is_gateway") or d.get("ip") == gw
        if not d.get("type_why"):  # devices not in this scan: say why, or that it came from an earlier scan
            kind, why = classify(hostname=d.get("hostname"), vendor=d.get("vendor"), ports=d.get("ports", []),
                                 random_mac=d.get("random_mac", is_random_mac(mac)), is_self=d["is_self"],
                                 is_gateway=d["is_gateway"])
            if not d.get("type") or d["type"] == "Unknown" or d["type"] == kind:
                d["type"], d["type_why"] = kind, why
            else:
                d["type_why"] = "identified in an earlier scan, while it was online (open ports are only checked then)"
        d["custom_name"] = names.get(mac)
        d["usage"] = totals.get(mac)
        d["control"] = control.device_state(mac, reasons, policies=policies)
        d["online_since"] = behavior.online_since(mac)
        d["last_seen"] = last_seen.get(mac)
        d["flags"] = behavior.flags_cache.get(mac) or []
        d["top_service"] = next((c["service"] for c in behavior.live.get(mac, []) if c.get("service")), None)
        lv = tracker.live.get(mac) or {}
        if now - lv.get("last_active", 0) < 30:
            d["online"] = True  # has internet connections right now (sleeping phones skip ARP scans)
        d["live"] = lv if d.get("online") else None
        if mac in seen:
            d["first_seen"] = seen[mac]["first"]
    devs = sorted(by_mac.values(), key=lambda d: (not d.get("online"), -((d.get("usage") or {}).get("today_down") or 0)
                                                   - ((d.get("usage") or {}).get("today_up") or 0)))
    return {"devices": devs, "scan_at": scan.get("at"), "scan_took": scan.get("took_s"), "subnet": scan.get("subnet"),
            "router_logged_in": router.logged_in,
            "byte_counters": any(c.get("down_bytes") is not None for c in state["router_clients"]), "now": now,
            "control": control.status(), "monitor_started": STARTED}


@app.get("/api/devices/{mac}/activity")
def device_activity(mac: str, days: int = 7):
    """One device's behavior: when it was online, hourly use, the services it talks to, live connections, flags."""
    m = valid_mac(mac)
    if not m:
        raise HTTPException(400, "Not a MAC address")
    days = max(1, min(days, 30))
    now = time.time()
    midnight = time.mktime(time.localtime(now)[:3] + (0, 0, 0, 0, 0, -1))
    seen = tracker.seen().get(m) or {}
    return {"mac": m, "now": now, "days": days,
            "sessions": behavior.sessions(m, now - days * 86400), "online_since": behavior.online_since(m),
            "usage": tracker.history(m, days * 24),
            "services_today": behavior.services(m, midnight), "services_week": behavior.services(m, now - 7 * 86400),
            "live": behavior.live.get(m, [])[:60], "live_at": behavior.live_at,
            "flags": behavior.flags(m, usage_rows(m), seen.get("type")),
            "control": control.device_state(m), "log": control.history(m, 30)}


class ControlReq(BaseModel):
    action: str
    minutes: float | None = None
    schedules: list[dict] | None = None


@app.post("/api/devices/{mac}/control")
async def device_control(mac: str, req: ControlReq):
    """block / unblock / pause (minutes) / resume / schedule (schedules) / approve / watch / unwatch."""
    m = valid_mac(mac)
    if not m:
        raise HTTPException(400, "Not a MAC address")
    if not router.logged_in and req.action not in ("watch", "unwatch"):
        raise HTTPException(409, "Log in to the router first (Connection page): blocks live in the router's firewall.")
    try:
        control.act(m, req.action, req.minutes, req.schedules, protected_macs(), _device_names().get(m))
    except (ValueError, KeyError, TypeError) as e:
        raise HTTPException(400, str(e) or "Invalid request")
    if req.action == "unblock" and m in control.router_blocks:
        try:
            await asyncio.to_thread(control.unblock_router_rule, m)
            control.log(m, "unblock_router", "taken off the router's own block rule")
        except Exception as e:
            raise HTTPException(502, f"Couldn't change the router's own rule: {type(e).__name__}: {e}")
    st = await asyncio.to_thread(control.sync)
    return {"device": control.device_state(m), "status": st}


@app.get("/api/control")
def control_info():
    names = _device_names()
    policies = control.policies()
    reasons = control.reasons(policies=policies)
    return {**control.status(), "log": control.history(None, 60), "names": names,
            "policies": {m: control.device_state(m, reasons, policies=policies) for m in policies}}


class ControlSettingsReq(BaseModel):
    quarantine_new: bool


@app.post("/api/control/settings")
def control_settings(req: ControlSettingsReq):
    control.set_setting("quarantine_new", "1" if req.quarantine_new else "0")
    control.log(None, "setting", "New devices are now blocked until you approve them" if req.quarantine_new
                else "New devices get internet straight away again")
    return control.status()


@app.post("/api/control/unblock_all")
async def control_unblock_all():
    control.unblock_all()
    return await asyncio.to_thread(control.sync, None, True)


@app.post("/api/control/sync")
async def control_sync():
    """Read the router's firewall again and check what it really refuses."""
    return await asyncio.to_thread(control.sync, None, True)


class NameReq(BaseModel):
    name: str


@app.post("/api/devices/{mac}/name")
def rename(mac: str, req: NameReq):
    m = valid_mac(mac)
    if not m:
        raise HTTPException(400, "Not a MAC address")
    tracker.set_name(m, req.name)
    return {"ok": True}


@app.get("/api/history")
def history(mac: str | None = None, hours: int = 24):
    return tracker.history(mac.upper() if mac else None, max(1, min(hours, 24 * 31)))


# ---------------- router ----------------
class LoginReq(BaseModel):
    host: str = "192.168.1.1"
    username: str = "root"
    password: str
    remember: bool = False
    trust_cert: bool = False  # accept the router's new HTTPS certificate (after "the certificate changed")
    allow_http: bool = False  # the router has no HTTPS: you agreed to send the password unencrypted (after "no_https")


def _clean_router_host(raw: str) -> str:
    h = (raw or "").strip().removeprefix("https://").removeprefix("http://").rstrip("/")
    if not h or any(c in h for c in " /\\?#@\t\r\n"):
        raise HTTPException(400, "Enter a router IP address or hostname (for example 192.168.1.1)")
    return h


@app.post("/api/router/login")
async def router_login(req: LoginReq):
    host = _clean_router_host(req.host)
    user = req.username.strip()
    try:
        await asyncio.to_thread(router.login, host, user, req.password, req.trust_cert, req.allow_http)
    except CertChanged as e:  # the page asks whether to trust the new certificate, then sends trust_cert
        raise HTTPException(409, {"code": "cert_changed", "message": str(e), "host": e.host,
                                  "old": short_fp(e.old), "new": short_fp(e.new)})
    except NoHttps as e:  # the page asks whether plain HTTP is OK for this router, then sends allow_http
        raise HTTPException(409, {"code": "no_https", "message": str(e), "host": e.host})
    except UbusError as e:
        raise HTTPException(401, str(e))
    except Exception as e:
        raise HTTPException(502, f"Can't reach the router at {host}: {type(e).__name__}")
    if req.remember:
        save_credentials(host, user, req.password)
    else:
        forget_credentials()
    try:
        await asyncio.to_thread(router_poll_once)
    except Exception as e:
        state["router_error"] = str(e)
    return {"ok": True}


MANUAL_REBOOT_QUIET_S = 300  # outages starting this soon after a restart you asked for don't notify


@app.post("/api/router/reboot")
async def router_reboot():
    """Restart the router (top bar button). Every device loses internet for about 2 minutes."""
    if not router.logged_in or router.expired_since is not None:
        raise HTTPException(409, "Log in to the router first (Connection page).")
    now = time.time()
    unconfirmed = False
    try:
        await asyncio.to_thread(router.call, "system", "reboot")
    except (RouterTimeout, requests.exceptions.ConnectionError):
        unconfirmed = True  # it went down before answering: almost always the restart itself
    except Exception as e:
        raise HTTPException(502, f"The router didn't accept the restart: {type(e).__name__}: {e}")
    qhist.put("last_manual_reboot", now)
    if qhist._open:
        qhist._open["auto_restarted"] = True  # automatic recovery mustn't restart it a second time
    print("router reboot requested from the dashboard" + (" (router stopped answering)" if unconfirmed else ""))
    return {"ok": True, "at": now, "expect_s": 120, "unconfirmed": unconfirmed}


@app.post("/api/router/logout")
def router_logout():
    with _poll_lock:
        router.logout()
        state.update(router_clients=[], router_leases={}, router_wan={}, router_system={}, router_polled=None,
                     router_error=None, wan_prev=None)
        poll.update(ct_interval=float(CT_MIN_S), next_ct=0.0, ct_wan_ref=None, ct_prev_at=None)
        tracker.ct_prev, tracker.ct_ready = {}, False  # the next login starts a fresh baseline
    return {"ok": True}


@app.get("/api/router/health")
def router_health(hours: int = 24):
    """Router responsiveness over time, in 5-minute buckets (worst read time, failures, load, connections)."""
    rows = qhist.health(time.time() - min(hours, 24 * 30) * 3600)
    buckets: dict[int, dict] = {}
    for ts, ms, ok, fail, entries, iv, load, cnt, mx in rows:
        b = buckets.setdefault(int(ts // 300) * 300, {"t": int(ts // 300) * 300, "ms": None, "ok": 0, "fail": 0,
                                                      "interval": iv, "load": load, "conns": cnt, "conn_max": mx})
        if ms is not None:
            b["ms"] = max(b["ms"] or 0, ms)
        b["ok"] += ok or 0
        b["fail"] += fail or 0
        b["interval"] = max(b["interval"] or 0, iv or 0)
        b["load"] = load if load is not None else b["load"]
        b["conns"] = cnt if cnt is not None else b["conns"]
    return {"series": list(buckets.values()), "relogins": router.relogins, "last_relogin": router.last_relogin}


@app.get("/api/router/health/full")
def router_health_full(days: int = 30):
    """Memory, swap, uptime and load next to the responsiveness figures, in 15-minute buckets, plus the latest
    process and storage snapshot."""
    rows = qhist.health_full(time.time() - max(1, min(days, 30)) * 86400)
    buckets: dict[int, dict] = {}
    for r in rows:
        t = int(r["ts"] // 900) * 900
        b = buckets.setdefault(t, {"t": t, "ms": None, "fail": 0, "load": None, "mem_avail": None, "mem_total": r["mem_total"],
                                   "swap_used": None, "conns": None, "conn_max": r["conn_max"], "uptime": None})
        if r["ct_ms"] is not None:
            b["ms"] = max(b["ms"] or 0, r["ct_ms"])
        b["fail"] += r["ct_fail"] or 0
        for k, src in (("load", "load1"), ("conns", "conn_count"), ("uptime", "uptime"), ("swap_used", "swap_used")):
            if r[src] is not None:
                b[k] = r[src] if b[k] is None else max(b[k], r[src])
        if r["mem_avail"] is not None:
            b["mem_avail"] = r["mem_avail"] if b["mem_avail"] is None else min(b["mem_avail"], r["mem_avail"])
        b["mem_total"] = r["mem_total"] or b["mem_total"]
    sysinfo = state.get("router_system") or {}
    return {"series": list(buckets.values()), "now": {k: sysinfo.get(k) for k in ("uptime_s", "load", "mem_total", "mem_avail",
                                                                               "mem_used_pct", "swap_used", "model", "firmware")},
            "snapshot": stability.last_snapshot(), "boot_ts": float(qhist.get("router_boot_ts", 0) or 0) or None}


_wireless_cache = {"at": 0.0, "v": None}


def _wireless_config() -> dict | None:
    """The router's Wi-Fi settings, re-read every 10 minutes. Only names, bands, widths and channels leave this
    function (views.radios): the Wi-Fi passwords in the same config never reach the page."""
    if time.time() - _wireless_cache["at"] > 600 and router.logged_in and router.expired_since is None:
        v = router.try_call("uci", "get", {"config": "wireless"})
        if v:
            _wireless_cache.update(at=time.time(), v=v)
    return _wireless_cache["v"]


@app.get("/api/router/overview")
def router_overview():
    """Router page: health score with its reasons, radios, restarts, uptime and memory now."""
    sysinfo = state.get("router_system") or {}
    rows = qhist.health_full(time.time() - 7 * 86400)
    reboots = [e for e in stability.events(time.time() - 30 * 86400) if e["source"] == "router" and e["kind"] == "reboot"]
    snap = stability.last_snapshot()
    wan = state.get("router_wan") or {}
    return {"logged_in": router.logged_in, "health": views.health(sysinfo, rows, snap, reboots),
            "radios": views.radios(_wireless_config(), wan.get("wifi_ifaces") or {}, state.get("wifi_rate") or {}),
            "reboots": reboots, "boot_ts": float(qhist.get("router_boot_ts", 0) or 0) or None,
            "system": {k: sysinfo.get(k) for k in ("model", "firmware", "uptime_s", "load", "mem_total", "mem_avail", "mem_used_pct", "swap_used")},
            "storage": snap, "at": time.time()}


@app.get("/api/traffic/live")
def traffic_live():
    """Top devices by download speed now, and the apps with the most devices connected right now."""
    return views.live_tops(devices().get("devices", []), behavior.live, _device_names())


@app.get("/api/dnsblock")
def dnsblock_status(check: bool = False):
    """The router's ad / malware DNS blocking: settings, list size and (with check=1) a live test from this PC."""
    if not router.logged_in:
        raise HTTPException(409, "Log in to the router first (Connection page).")
    gw = scanner.local_network().get("gateway")
    return dnsblock.status(gw, check=check)


@app.get("/api/dnsblock/insights")
async def dnsblock_insights(refresh: bool = False):
    """What the block lists catch (live lookups of well-known trackers), how often that worked, and which devices send
    their DNS around the router. The router keeps no per-query log for this account, so there is no 'blocked today' count."""
    if not router.logged_in:
        raise HTTPException(409, "Log in to the router first (Connection page).")
    gw = scanner.local_network().get("gateway")
    cov = dnsblock.last_cov
    if gw and (refresh or not cov or time.time() - cov["at"] > 600):
        cov = await asyncio.to_thread(dnsblock.coverage, gw)
    cfg = dnsblock.config()
    return {"coverage": cov, "history": dnsblock.cov_history(1), "history7": dnsblock.cov_history(7),
            "bypass": dnsblock.bypass(_device_names(), cfg["forcedns"]), "forcedns": cfg["forcedns"],
            "enabled": bool(cfg["enabled"] and cfg["sources"])}


@app.get("/api/dnsblock/lookup")
async def dnsblock_lookup(name: str):
    """Is one domain blocked by the router? Read-only: two DNS lookups."""
    if not router.logged_in:
        raise HTTPException(409, "Log in to the router first (Connection page).")
    gw = scanner.local_network().get("gateway")
    if not gw:
        raise HTTPException(409, "The router's address isn't known yet.")
    try:
        return await asyncio.to_thread(dnsblock.lookup, gw, name)
    except ValueError as e:
        raise HTTPException(400, str(e))


class DnsBlockReq(BaseModel):
    action: str                    # "on" | "off" | "pause" | "refresh"
    preset: str = "standard"
    forcedns: bool | None = None
    minutes: int = 30
    daily_refresh: bool | None = None
    refresh: str | None = None     # "daily" | "weekly" | "off": how often the router downloads the lists again
    extras: list[str] | None = None  # optional content lists: fakenews, gambling, porn, social


@app.post("/api/dnsblock")
async def dnsblock_set(req: DnsBlockReq):
    """Change the router's DNS blocking. Every device on the Wi-Fi is affected; each change is applied with the
    router's rollback safety net and can be undone the same way."""
    if not router.logged_in or router.expired_since is not None:
        raise HTTPException(409, "Log in to the router first (Connection page).")
    try:
        if req.action == "on":
            res = await asyncio.to_thread(dnsblock.set_blocking, True, req.preset, req.forcedns, req.extras)
            mode = req.refresh or ("off" if req.daily_refresh is False else DNS_PRESETS[req.preset]["refresh"])
            res["refresh"] = await asyncio.to_thread(dnsblock.set_refresh, mode)
        elif req.action == "off":
            res = await asyncio.to_thread(dnsblock.set_blocking, False, req.preset, req.forcedns)
            qhist.put("dnsblock_pause_until", "")
            res["refresh"] = await asyncio.to_thread(dnsblock.set_refresh, None)
        elif req.action == "pause":
            res = await asyncio.to_thread(dnsblock.pause, req.minutes)
        elif req.action == "refresh":
            await asyncio.to_thread(dnsblock._restart)
            res = {"ok": True, "note": "The router is downloading the lists again."}
        else:
            raise HTTPException(400, "Unknown action")
    except (ValueError, RuntimeError) as e:
        raise HTTPException(400, str(e))
    except (UbusError, RouterTimeout) as e:
        raise HTTPException(502, f"The router refused the change: {e}")
    print(f"dns blocking: {req.action} ({req.preset})")
    return res


_home_cache: dict = {}


def _cached(key: str, ttl: float, fn):
    """A slow piece of the home page (event log, router calls, the audit file) re-read at most every `ttl` seconds."""
    hit = _home_cache.get(key)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    try:
        v = fn()
    except Exception as e:
        print(f"home: {key} failed: {e}")
        v = hit[1] if hit else None
    _home_cache[key] = (time.time(), v)
    return v


def _home_audit() -> dict | None:
    w = next((w for w in audit.weeks() if w["saved"] and w["score"] is not None), None)
    if not w:
        return None
    rep = audit._saved(w["week"]) or {}
    misses = [k["label"] for k in rep.get("kpis", []) if k.get("sla") and k.get("status") in ("fail", "warn")]
    return {"week": w["week"], "grade": w["grade"], "score": w["score"], "sla_met": w["sla_met"], "misses": misses}


def _home_dns() -> dict | None:
    if not router.logged_in:
        return None
    st = dnsblock.status(scanner.local_network().get("gateway"), check=False)
    return {"enabled": bool(st["enabled"] and st["sources"]), "domains_est": (st.get("list") or {}).get("domains_est"),
            "paused_until": st.get("paused_until"), "working": (st.get("check") or {}).get("working")}


def _week_loss() -> float | None:
    rows = qhist.quality(time.time() - 7 * 86400)
    loss = [r[4] for r in rows if r[4] is not None]
    return sum(loss) / len(loss) if len(loss) >= 60 else None


@app.get("/api/home")
def home():
    """Everything the home page shows, in one request (the slow parts are cached server-side)."""
    now = time.time()
    q = qhist.quality(now - 180)
    last = q[-1] if q else None
    sample = {"at": last[0], "rtt_gw": last[1], "rtt": last[2], "jitter": last[3], "loss": last[4]} if last else None
    sysinfo = state.get("router_system") or {}
    rhealth = _cached("router_health", 60, lambda: views.health(
        sysinfo, qhist.health_full(now - 7 * 86400), stability.last_snapshot(),
        [e for e in stability.events(now - 30 * 86400) if e["source"] == "router" and e["kind"] == "reboot"]))
    cur = qhist.current_incident()
    away = qhist.net.now if qhist.net.away() else None
    if away:
        sample = None  # someone else's network: its pings say nothing about the home internet
    hs = views.home_status(sample, cur, state.get("radio"), (rhealth or {}).get("level") if router.logged_in else None, away=away)
    stab = _cached("stability", 300, lambda: stability.summary(30)) or {}
    dns = _cached("dns", 600, _home_dns)
    targets = audit.targets()
    wloss = _cached("week_loss", 300, _week_loss)
    mo = (insights._cache or {}).get("month") or {}
    attention = []
    if cur:
        attention.append({"level": "critical", "title": cur["label"], "text": f"For {fmt_dur(now - cur['start'])} so far.", "href": "#reliability", "action": "Outage log"})
    if not router.logged_in and not away:
        attention.append({"level": "warning", "title": "Not logged in to the router",
                          "text": "Per-device data, the 4G/5G signal and router health are paused until Theta logs in.", "href": "#connection", "action": "Log in"})
    crashes = [c for c in stab.get("pc_crashes") or [] if c["ts"] >= now - 7 * 86400]
    if crashes:
        attention.append({"level": "critical", "title": f"This PC froze or crashed {len(crashes)} time{'s' if len(crashes) != 1 else ''} this week.",
                          "text": "It isn't the router: it's why Theta stops recording.", "href": "#reliability", "action": "See why"})
    own = [e for e in stab.get("events") or [] if e["source"] == "router" and e["kind"] == "reboot"
           and (e["data"].get("cause") or "").startswith("unexpected") and e["ts"] >= now - 7 * 86400]
    if own:
        attention.append({"level": "warning", "title": f"The router restarted on its own {len(own)} time{'s' if len(own) != 1 else ''} this week.",
                          "text": own[0]["detail"], "href": "#router", "action": "Router"})
    if wloss is not None and wloss > targets["loss"]["target"]:
        wifi_ok = sample and sample["rtt_gw"] is not None and sample["rtt_gw"] <= 10
        attention.append({"level": "warning", "title": f"Packet loss is {wloss:.1f}% this week",
                          "text": f"(target {targets['loss']['target']:g}%)." + (" The Wi-Fi hop is fine, so the loss is on the mobile side." if wifi_ok else ""),
                          "href": "#audit", "action": "Audit"})
    if mo.get("quota_gb") and mo.get("projected") and mo["projected"] > mo["quota_gb"] * 1e9:
        attention.append({"level": "warning", "title": "The data plan won't last the month at this pace",
                          "text": f"Projected {mo['projected'] / 1e9:.0f} GB of {mo['quota_gb']:g} GB by {mo.get('period_end')}.", "href": "#insights", "action": "Insights"})
    if dns and dns.get("enabled") and dns.get("working") is False:
        attention.append({"level": "warning", "title": "Ad blocking is on, but the last test didn't pass", "text": "Open the Router page to test it again.",
                          "href": "#router", "action": "Router"})
    rank = {"critical": 0, "serious": 1, "warning": 2}
    attention.sort(key=lambda a: rank.get(a["level"], 3))
    devs = devices().get("devices", [])
    wan_today = tracker.totals().get("WAN") or {}
    if now - _uptime_cache["at"] > 60:
        _uptime_cache.update(at=now, v=qhist.uptime().get("24h"))
    alert = (notifier.recent(1) or [None])[0]
    wan = state.get("router_wan") or {}
    return _clean({
        "at": now, **hs, "attention": attention[:3], "wan_rate": state["wan_rate"], "router_logged_in": router.logged_in,
        "away": away,
        "today": {"down": wan_today.get("today_down"), "up": wan_today.get("today_up"),
                  "devices_online": sum(1 for d in devs if d.get("online")), "devices_known": len(devs),
                  "uptime": _uptime_cache["v"], "dns": dns},
        "tops": views.live_tops(devs, behavior.live, _device_names(), limit=8),
        "radios": views.radios(_wireless_config(), wan.get("wifi_ifaces") or {}, state.get("wifi_rate") or {}) if router.logged_in else [],
        "cards": {"audit": _cached("audit", 600, _home_audit),
                  "router": {"score": (rhealth or {}).get("score"), "level": (rhealth or {}).get("level"), "uptime_s": sysinfo.get("uptime_s"),
                             "mem_avail": sysinfo.get("mem_avail")} if router.logged_in else None,
                  "plan": {k: mo.get(k) for k in ("used", "quota_gb", "quota_left", "quota_date", "period_start", "period_end", "projected")} if mo else None,
                  "alert": alert},
    })


@app.get("/api/stability")
def stability_report(days: int = 30):
    """Why things stopped: Theta crashes and clean stops, PC sleep / shutdown / crashes, router restarts, and every
    gap in the history labelled with its cause."""
    days = max(1, min(days, 90))
    hit = _stab_cache.get(days)
    if hit and time.time() - hit[0] < 300:
        return hit[1]
    res = stability.summary(days)  # reads the Windows event log: ~3 s, so cached for 5 minutes
    _stab_cache[days] = (time.time(), res)
    return res


_stab_cache: dict = {}


@app.get("/api/traffic")
def traffic_report(days: int = 30, mac: str | None = None):
    """Where the traffic goes: by category, service and device, with a daily series (from the daily rollup)."""
    return traffic.report(max(1, min(days, 365)), _device_names(), norm_mac(mac) if mac else None)


# The router calls the exploration helper may make: read-only, and none that returns settings (the Wi-Fi password and
# the router's own passwords live there). An exact list, so a router whose account may read more still can't leak it.
RAW_CALLS = {
    "system": {"board", "info"},
    "network.interface": {"dump"},
    "network.device": {"status"},
    "iwinfo": {"devices", "info", "assoclist"},
    "dhcp": {"ipv4leases"},
    "luci": {"getRealtimeStats", "getConntrackList"},
    "luci-rpc": {"getBoardJSON", "getDHCPLeases", "getHostHints", "getNetworkDevices"},
    "session": {"access"},
}
RAW_SECRET = re.compile(r"key|pass|psk|secret|token|auth", re.I)


def _redact(v):
    """Belt and braces: any field whose name sounds like a secret is blanked, whatever the router chose to return."""
    if isinstance(v, dict):
        return {k: "(hidden)" if RAW_SECRET.search(str(k)) and not isinstance(v[k], (dict, list)) else _redact(v[k]) for k in v}
    if isinstance(v, list):
        return [_redact(x) for x in v]
    return v


@app.get("/api/router/raw")
def router_raw(obj: str, method: str, params: str = "{}"):
    """Read-only exploration helper (e.g. to find the modem's 4G/5G signal data), limited to RAW_CALLS."""
    import json as _json
    if not router.logged_in:
        raise HTTPException(401, "Not logged in")
    allowed = RAW_CALLS.get(obj) or ({"status"} if obj.startswith("network.interface.") else set())
    if method not in allowed:
        raise HTTPException(403, "Only these read-only router calls are allowed: " +
                            ", ".join(f"{o} {m}" for o in RAW_CALLS for m in sorted(RAW_CALLS[o])) + ", network.interface.<name> status")
    try:
        parsed = _json.loads(params)
    except ValueError as e:
        raise HTTPException(400, f"Invalid JSON params: {e}")
    try:
        return _redact(router.call(obj, method, parsed))
    except UbusError as e:
        raise HTTPException(400, str(e))


# ---------------- optimization ----------------
state.update(opt=None, optimizing=False, loadtesting=False)


@app.post("/api/optimize/analyze")
async def opt_analyze():
    if state["optimizing"]:
        raise HTTPException(409, "Analysis already running")
    state["optimizing"] = True
    # context for caps: lag per Mb/s (load->latency model) and recent speed-test medians
    sp = qhist.speeds(10)
    med = lambda xs: sorted(xs)[len(xs) // 2] if xs else None
    state["opt_ctx"] = {"slope": (((insights._cache or {}).get("latency") or {}).get("load") or {}).get("slope"),
                        "down_median": med([s["down_mbps"] for s in sp if s["down_mbps"]]),
                        "up_median": med([s["up_mbps"] for s in sp if s["up_mbps"]])}
    try:
        state["opt"] = await asyncio.to_thread(optimize.analyze, router, tracker, state)
    finally:
        state["optimizing"] = False
    return state["opt"]


@app.get("/api/optimize")
def opt_last():
    return state["opt"] or {}


@app.post("/api/optimize/loadtest")
async def opt_loadtest():
    with _speed_guard:
        if state["loadtesting"] or state["speeding"]:
            raise HTTPException(409, "A load or speed test is already running")
        state["loadtesting"] = True
    try:
        f = await asyncio.to_thread(optimize.load_test)
    finally:
        with _speed_guard:
            state["loadtesting"] = False
    state["loadtest_finding"] = f
    if state["opt"]:
        state["opt"]["findings"] = [f if x["id"] == "bufferbloat" else x for x in state["opt"]["findings"]]
    return f


class ActionReq(BaseModel):
    id: str
    params: dict = {}


@app.post("/api/optimize/apply")
async def opt_apply(req: ActionReq):
    # params come from our own analysis result, never trusted blindly from the page
    known = {f["action"]["id"]: f["action"]["params"] for f in (state["opt"] or {}).get("findings", []) if f.get("action")}
    if req.id not in known:
        raise HTTPException(400, "Run the analysis first")
    res = await asyncio.to_thread(optimize.apply, req.id, known[req.id], router)
    if res["ok"] and req.id == "reboot":
        qhist.put("last_manual_reboot", time.time())  # so the restart is recorded as requested, not unexpected
    if not res["ok"]:
        raise HTTPException(500, res["output"])
    return res


def _fix_effects() -> dict:
    """Before and after each applied fix, with its "Did it help?" text (Qwen's only when it is on and passes the checks)."""
    from .agent import fixcheck
    applied = fixcheck.applied_fixes()
    out = {}
    for action, info in applied.items():
        if not isinstance(info, dict) or not info.get("at"):
            continue
        try:
            result = fixcheck.before_after(investigations.db_path, action, float(info["at"]), others=applied)
            out[action] = investigations.fix_effect(result)
        except Exception as e:  # one unreadable fix must not hide the others
            print("fix effect error:", action, e)
    return out


@app.get("/api/optimize/effects")
async def opt_effects():
    return await asyncio.to_thread(_fix_effects)


@app.post("/api/optimize/undo")
async def opt_undo(req: ActionReq):
    res = await asyncio.to_thread(optimize.undo, req.id)
    if not res["ok"]:
        raise HTTPException(500, res["output"])
    return res


# ---------------- insights (stats + ML) ----------------
def _device_names() -> dict:
    names = {}
    leases = state.get("router_leases") or {}
    for mac, sn in tracker.seen().items():
        lease = leases.get(mac, {}).get("hostname")
        names[mac] = sn.get("hostname") or (lease if lease and lease != "*" else None) or sn.get("type") or mac
    for mac, l in leases.items():
        if mac not in names and l.get("hostname") and l["hostname"] != "*":
            names[mac] = l["hostname"]
    names.update(tracker.names())
    return names


def audit_loop():
    """Freeze each finished week's audit once (Monday after midnight) and say so; checks hourly."""
    time.sleep(60)
    while True:
        try:
            new = audit.freeze_finished()
            if new:
                r = max(new, key=lambda r: r["start"])  # after a long break, announce only the latest week
                sla = {True: "SLA met", False: "SLA not met", None: "SLA not judged"}[r["sla_met"]]
                notifier.send("audit", f"Weekly router audit: grade {r['grade']}",
                              f"Week {r['week']} scored {r['score']:.0f}/100, {sla}. Open Theta → Audit for the full report.",
                              key=f"audit-{r['week']}")
        except Exception as e:
            print("audit error:", e)
        time.sleep(3600)


def insights_loop():
    """Retrain every 5 minutes in the background so the dashboard never waits for the models."""
    time.sleep(20)  # let the first router poll and samples land
    while True:
        try:
            check_alerts(insights.build(state, _device_names(), force=True))
        except Exception as e:
            print("insights error:", e)
        time.sleep(300)


@app.get("/api/insights")
async def get_insights(force: bool = False):
    if force or not insights._cache or not insights._cache_at:
        return await asyncio.to_thread(insights.build, state, _device_names(), True)
    return insights._cache


class SettingsReq(BaseModel):
    quota_gb: float | None = None
    billing_day: int = 1


@app.post("/api/settings")
def save_settings(req: SettingsReq):
    qhist.set_settings(req.quota_gb if req.quota_gb and req.quota_gb > 0 else None, req.billing_day)
    insights._cache = None
    return qhist.get_settings()


# ---------------- mobile link (5G NSA radio) ----------------
def _radio_report_cached() -> dict:
    global _radio_rep_cache
    now = time.time()
    with _radio_rep_lock:
        if _radio_rep_cache and now - _radio_rep_cache[0] < 20:
            return _radio_rep_cache[1]
        rep = radio.report(qhist)
        _radio_rep_cache = (time.time(), rep)
        return rep


@app.get("/api/radio")
async def radio_report():
    rep = await asyncio.to_thread(_radio_report_cached)
    return {"now": state.get("radio"), "error": state.get("radio_error"), **rep}


@app.get("/api/radio/live")
async def radio_live():
    """Placement mode: a fresh reading at most every 2 s (the router answers this in ~0.2 s)."""
    if not router.logged_in:
        raise HTTPException(401, "Log in to the router first")
    r = await asyncio.to_thread(read_radio, 2)
    if not r:
        raise HTTPException(502, state.get("radio_error") or "No reading from the router")
    return r


# ---------------- reliability: outages, uptime, speed history, alerts ----------------
@app.get("/api/reliability")
def reliability(request: Request = None):
    try:
        timeline = recent_timeline(qhist, 30)
        investigations.queue_group_summaries(timeline)
    except Exception as e:
        print("incident timeline error:", e)
        timeline = []
    try:
        weekly = investigations.weekly_summary(timeline, 7)
    except Exception as e:
        print("weekly incident summary error:", e)
        weekly = {"text": "Theta couldn't prepare this week's summary.", "source": "template", "facts": {}}
    incidents = qhist.incidents(time.time() - 30 * 86400)[:50]
    reviews = None
    if request and request.client and request.client.host in LOCAL_HOSTS:
        try:
            reviews = investigations.review_overview([i["id"] for i in incidents if not i["ongoing"]])
        except Exception as e:
            print("incident review lookup error:", e)
    return {"uptime": qhist.uptime(), "current": qhist.current_incident(),
            "incidents": incidents, "reviews": reviews, "speeds": qhist.speeds(30),
            "timeline": timeline, "summary": weekly,
            "alerts": notifier.recent(30), "notify": notifier.settings(),
            "auto_speed": {"hours": float(qhist.get("auto_speed_hours", 0) or 0),
                           "mb": int(qhist.get("auto_speed_mb", 10) or 10)},
            "auto_recover": {"minutes": float(qhist.get("autorestart_min", 0) or 0),
                             "last": float(qhist.get("last_auto_restart", 0) or 0) or None}}


class AutoRecoverReq(BaseModel):
    minutes: float = 0


@app.post("/api/autorecover")
def auto_recover_settings(req: AutoRecoverReq):
    qhist.put("autorestart_min", 0 if req.minutes <= 0 else max(5.0, min(req.minutes, 120)))
    return reliability()["auto_recover"]


class NotifyReq(BaseModel):
    id: str
    on: bool


@app.post("/api/notify/settings")
def notify_settings(req: NotifyReq):
    notifier.set(req.id, req.on)
    return notifier.settings()


@app.post("/api/notify/test")
async def notify_test():
    from .notify import toast
    err = await asyncio.to_thread(toast, "Theta notifications work",
                                  "You'll get alerts like this for outages, your data plan and new devices.")
    if err:
        raise HTTPException(500, f"Windows didn't accept the notification: {err}")
    return {"ok": True}


class AutoSpeedReq(BaseModel):
    hours: float = 0
    mb: int = 10


@app.post("/api/autospeed")
def auto_speed(req: AutoSpeedReq):
    qhist.put("auto_speed_hours", max(0.0, min(req.hours, 168)))
    qhist.put("auto_speed_mb", max(2, min(req.mb, 100)))
    return reliability()["auto_speed"]


# ---------------- Theta as an app: start at logon, quit, phone view ----------------
@app.get("/api/app")
def app_info():
    """Cheap: also used by Theta.bat / netcheck_service.pyw to see whether Theta already runs."""
    return {"ok": True, "mode": os.environ.get("NETCHECK_MODE", "console"), "pid": os.getpid(), "started": STARTED,
            "platform": "windows" if scanner.IS_WIN else sys.platform}


@app.get("/api/app/status")
async def app_status(force: bool = False):
    sys_st = await asyncio.to_thread(appctl.system_status, force)
    mode = os.environ.get("NETCHECK_MODE", "console")
    return {**app_info(), "task": sys_st["task"], "log": str(qhist_log_path()) if mode == "background" else None,
            "lan": {**lan.status(scanner.local_network().get("ip")), "firewall": sys_st["firewall"],
                    "network_category": sys_st["network_category"]}}


def qhist_log_path():
    from .identify import DATA_DIR
    return DATA_DIR / "netcheck.log"


class OnReq(BaseModel):
    on: bool


@app.post("/api/app/autostart")
async def app_autostart(req: OnReq):
    res = await asyncio.to_thread(appctl.install_task if req.on else appctl.remove_task)
    if not res["ok"]:
        raise HTTPException(500, res["output"])
    return await app_status(force=True)


@app.post("/api/app/quit")
def app_quit():
    stability.mark_clean("quit")
    lan.stop()
    try:
        behavior.flush(time.time(), force=True)
    except Exception:
        pass
    appctl.quit_soon()
    return {"ok": True}


@app.post("/api/app/restart")
def app_restart(request: Request):
    stability.mark_clean("restart")
    lan.stop()
    try:
        behavior.flush(time.time(), force=True)
    except Exception:
        pass
    port = request.url.port or 8765
    appctl.restart_soon(port)
    return JSONResponse({"ok": True, "pid": os.getpid(), "started": STARTED}, headers={"Connection": "close"})


@app.post("/api/lan/enable")
async def lan_enable():
    mac = await asyncio.to_thread(gateway_mac)
    if not mac:
        raise HTTPException(409, "Can't see the router's hardware address yet. Make sure this PC is on your home Wi-Fi, then try again.")
    if not await asyncio.to_thread(appctl.firewall_rule_exists):
        res = await asyncio.to_thread(appctl.add_firewall_rule)
        if not res["ok"]:
            raise HTTPException(500, res["output"])
    qhist.put("lan_gw_mac", mac)
    lan.pin()
    qhist.put("lan_enabled", "1")
    await asyncio.to_thread(lan.start, app, scanner.local_network().get("ip"))
    return await app_status(force=True)


@app.post("/api/lan/disable")
async def lan_disable():
    qhist.put("lan_enabled", "0")
    lan.stop()
    lan.revoke_all()
    if await asyncio.to_thread(appctl.firewall_rule_exists):
        res = await asyncio.to_thread(appctl.remove_firewall_rule)
        if not res["ok"]:
            raise HTTPException(500, f"Phone view is off, but removing the firewall rule failed: {res['output']}")
    return await app_status(force=True)


@app.post("/api/lan/newpin")
async def lan_newpin():
    lan.new_pin()
    return await app_status()


class PinReq(BaseModel):
    pin: str


@app.post("/api/lan/login")
def lan_login(req: PinReq, request: Request):
    token, err = lan.login(request.client.host if request.client else "?", req.pin)
    if not token:
        raise HTTPException(401, err)
    resp = JSONResponse({"ok": True})
    resp.set_cookie("nc_lan", token, max_age=30 * 86400, httponly=True, samesite="strict", path="/",
                    secure=request.url.scheme == "https")
    return resp


@app.post("/api/lan/logout")
def lan_logout(request: Request):
    lan.logout(request.cookies.get("nc_lan"))
    resp = JSONResponse({"ok": True})
    resp.delete_cookie("nc_lan", path="/")
    return resp


_uptime_cache = {"at": 0.0, "v": None}


@app.get("/api/summary")
def summary():
    """Everything the phone page needs in one small response."""
    now = time.time()
    if now - _uptime_cache["at"] > 60:
        _uptime_cache.update(at=now, v=qhist.uptime().get("24h"))
    q = qhist.quality(now - 300)
    last = q[-1] if q else None
    mo = (insights._cache or {}).get("month") or {}
    online = sum(1 for d in (state.get("scan") or {}).get("devices", []))
    return {"at": now, "away": qhist.net.now if qhist.net.away() else None,
            "quality": {"at": last[0], "rtt_gw": last[1], "rtt": last[2], "jitter": last[3], "loss": last[4]} if last else None,
            "incident": qhist.current_incident(), "uptime24": _uptime_cache["v"], "wan_rate": state["wan_rate"],
            "today": tracker.totals().get("WAN"),
            "month": {k: mo.get(k) for k in ("used", "quota_gb", "quota_left", "quota_date", "period_end", "projected")} if mo else None,
            "radio": state.get("radio"), "devices_online": online, "alerts": notifier.recent(5),
            "router": {"logged_in": router.logged_in, **router.status()}}


def _csv(name: str, header: list[str], rows: list[list]) -> Response:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    w.writerows(rows)
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="theta-{name}-{date.today()}.csv"'})


def _local(ts: float | None) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts)) if ts else ""


@app.get("/api/report/incidents.csv")
def report_incidents(days: int = 30):
    incs = qhist.incidents(time.time() - max(1, min(days, 90)) * 86400, include_radio=False)
    return _csv("incidents", ["start", "end", "duration_min", "type", "worst_latency_ms", "max_packet_loss_pct"],
                [[_local(i["start"]), _local(i["end"]) or "ongoing", round(i["duration_s"] / 60, 1), i["label"],
                  "" if i["worst_rtt"] is None else ("no reply" if i["worst_rtt"] >= 2000 else round(i["worst_rtt"])),
                  i["max_loss"]] for i in reversed(incs)])


@app.get("/api/report/speedtests.csv")
def report_speedtests():
    return _csv("speedtests", ["time", "download_mbps", "upload_mbps", "data_used_mb", "idle_latency_ms", "scheduled"],
                [[_local(s["at"]), s["down_mbps"], s["up_mbps"], round((s["bytes"] or 0) / 1e6, 1),
                  "" if s["rtt"] is None else round(s["rtt"]), "yes" if s["auto"] else "no"]
                 for s in reversed(qhist.speeds(10000, include_radio=False))])


# ---------------- weekly audit: KPIs against SLA / QoS targets (netcheck/audit.py) ----------------
def _audit_report(week: str | None, refresh: bool = False) -> dict:
    try:
        return audit.report(week, refresh=refresh)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/audit/weeks")
def audit_weeks():
    return {"weeks": audit.weeks(), "targets": audit.targets(), "groups": AUDIT_GROUPS,
            "kpis": [{"key": k, "group": v[0], "label": v[1], "unit": v[2], "better": v[3], "default_target": v[4],
                      "default_warn": v[5], "weight": v[6], "sla": v[7], "what": v[8]} for k, v in AUDIT_KPIS.items()]}


@app.get("/api/audit/report")
def audit_report(week: str | None = None):
    return _audit_report(week)


class AuditWeekReq(BaseModel):
    week: str


@app.post("/api/audit/regenerate")
def audit_regenerate(req: AuditWeekReq):
    """Recompute a stored week from the raw data still on file, with the current targets."""
    return _audit_report(req.week, refresh=True)


@app.get("/api/audit/report.html")
def audit_report_html(week: str | None = None):
    return Response(audit_html(_audit_report(week)), media_type="text/html")


@app.get("/api/audit/report.pdf")
def audit_report_pdf(week: str | None = None):
    """A4 PDF of the printable report, rendered by headless Edge (takes a few seconds)."""
    rep = _audit_report(week)
    try:
        pdf = audit_pdf(rep)
    except RuntimeError as e:
        raise HTTPException(503, str(e))
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="theta-audit-{rep["week"]}.pdf"'})


@app.get("/api/audit/report.csv")
def audit_report_csv(week: str | None = None):
    rep = _audit_report(week)
    head, rows = audit_csv(rep)
    buf = io.StringIO("﻿")  # BOM: Excel then reads "≥" and "–" correctly
    buf.seek(0, io.SEEK_END)
    csv.writer(buf).writerows([head, *rows])
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="theta-audit-{rep["week"]}.csv"'})


class AuditTargetsReq(BaseModel):
    targets: dict | None = None
    reset: bool = False


@app.post("/api/audit/targets")
def audit_targets(req: AuditTargetsReq):
    try:
        return {"targets": audit.reset_targets() if req.reset else audit.set_targets(req.targets or {})}
    except (ValueError, TypeError) as e:
        raise HTTPException(400, str(e))


# ---------------- analyst: Theta's own figures explained in plain English (netcheck/analyst; not a chatbot) ----------------
from .analyst import Analyst, Sources as AnalystSources  # noqa: E402
from .identify import DATA_DIR  # noqa: E402
from .ml import _clean  # noqa: E402

analyst = Analyst(AnalystSources(hist=qhist, tracker=tracker, insights=lambda: insights._cache, devices=lambda: devices(),
                                 radio_now=lambda: state.get("radio"), reliability=lambda: reliability(), live=lambda: live(),
                                 test=lambda: state.get("test"), optimize=lambda: state.get("opt"), health=lambda: router_health(24)),
                  DATA_DIR, STATIC / "glossary.json")


class AskReq(BaseModel):
    q: str
    context: dict | None = None
    intent: str | None = None  # a topic the person picked after "did you mean"


class InvestigationStartReq(BaseModel):
    incident_id: int | None = None
    anomaly_id: str | None = None
    objective: str | None = None
    window: dict | None = None
    intent: str | None = None
    budget: int = 6


class NarratorSettingsReq(BaseModel):
    enabled: bool
    model: str | None = None


class NarratorFeedbackReq(BaseModel):
    vote: int
    text: str | None = None
    facts: dict | None = None


class CauseReviewReq(BaseModel):
    cause: str | None  # explicit null withdraws the review


class LearnReq(BaseModel):
    q: str
    intent: str


def _investigation_for(answer: dict, q: str) -> dict:
    """An answer about why it was slow, an outage or Wi-Fi vs internet can start an investigation of its time window."""
    intent = (answer.get("understood") or {}).get("intent")
    if intent in {"why_slow", "outages", "wifi_or_internet"}:
        now = time.time()
        requested = (answer.get("context") or {}).get("window") or {}
        try:
            start, end = float(requested["start"]), min(float(requested["end"]), now)
            if requested.get("future") or not start < end:
                raise ValueError
        except (KeyError, TypeError, ValueError):
            end = now
            start = end - (7 * 86400 if intent == "outages" else 1800)
        if end - start > 24 * 3600:
            start = end - 24 * 3600
        answer["investigation"] = {
            "intent": intent,
            "objective": f"Investigate analyst question: {q.strip()[:220]}",
            "window": {"start": start, "end": end},
        }
    return answer


@app.post("/api/analyst/ask")
def analyst_ask(req: AskReq):
    return _investigation_for(_clean(analyst.ask(req.q, req.context, req.intent)), req.q)


@app.post("/api/investigations")
def investigation_start(req: InvestigationStartReq):
    try:
        if req.incident_id is not None:
            job = investigations.start_incident(req.incident_id, req.objective, req.budget)
        elif req.anomaly_id:
            cached = insights._cache or {}
            latency = cached.get("latency") or {}
            anomaly = next((item for item in latency.get("events", []) if item.get("id") == req.anomaly_id), None)
            if anomaly is None:
                anomaly = next((item for item in (cached.get("devices") or {}).get("anomalies", [])
                                if item.get("id") == req.anomaly_id), None)
            if anomaly is None:
                raise LookupError("That anomaly is no longer available; refresh Insights and try again")
            job = investigations.start_anomaly(req.anomaly_id, anomaly, req.objective, req.budget)
        elif req.window:
            job = investigations.start_window(req.window.get("start"), req.window.get("end"),
                                              req.objective or "Investigate these measurements",
                                              req.intent or "analyst", req.budget, req.window.get("focus"))
        else:
            raise ValueError("provide an incident id, anomaly id, or time window")
    except LookupError as exc:
        raise HTTPException(404, str(exc))
    except (TypeError, ValueError) as exc:
        raise HTTPException(400, str(exc))
    return investigation_summary(job)


@app.get("/api/investigations")
def investigation_history(limit: int = 20):
    return {"investigations": [investigation_summary(item) for item in investigations.history(limit)]}


@app.get("/api/investigations/{investigation_id}")
def investigation_status(investigation_id: str):
    job = investigations.get(investigation_id)
    if not job:
        raise HTTPException(404, "No investigation with that id")
    return job


@app.post("/api/investigations/{investigation_id}/cancel")
def investigation_cancel(investigation_id: str):
    try:
        return investigation_summary(investigations.cancel(investigation_id))
    except LookupError as exc:
        raise HTTPException(404, str(exc))


@app.post("/api/investigations/{investigation_id}/review")
def investigation_review(investigation_id: str, req: CauseReviewReq):
    try:
        return investigations.review_cause(investigation_id, req.cause)
    except LookupError as exc:
        raise HTTPException(404, str(exc))
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.post("/api/investigations/{investigation_id}/narrator-feedback")
def narrator_feedback(investigation_id: str, req: NarratorFeedbackReq):
    try:
        return investigations.record_feedback(investigation_id, req.vote, req.text, req.facts)
    except LookupError as exc:
        raise HTTPException(404, str(exc))
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.post("/api/agent/interpret")
def interpret_charts(req: ChartRequest):
    job = investigations.get(req.investigation_id) if req.investigation_id and req.notes else None
    result = assistant.interpret_masked(req, narrator, analyst, job)
    chat_stats.record(result)
    return result


@app.post("/api/agent/assistant/ask")
def assistant_ask(req: assistant.AssistantRequest):
    """The one Assistant: the picked charts or the history, whichever the router picks (`netcheck/agent/assistant.py`)."""
    job = investigations.get(req.investigation_id) if req.investigation_id and req.notes else None
    result = assistant.ask(req, narrator, analyst, job)
    for part in result.get("parts") or [result]:
        if part.get("origin") == "history":
            _investigation_for(part, part.get("understood", {}).get("question") or req.question)
    chat_stats.record(result)
    return _clean(result)


class AssistantOpenReq(BaseModel):
    open: bool


@app.post("/api/agent/assistant")
def assistant_open(req: AssistantOpenReq):
    """The chat panel opened (or closed, or is still open): load the model and keep it loaded while it is."""
    narrator.hold(req.open)
    return {"open": req.open, "state": narrator.status().get("state")}


class ChatEndReq(BaseModel):
    id: str


@app.post("/api/agent/chat/end")
def chat_end(req: ChatEndReq):
    """The panel closed or began a new snapshot: forget the conversation's memory now."""
    return {"ended": chat_state.end(req.id)}


@app.post("/api/agent/interpret/stop")
def interpret_stop():
    """The Stop button: end the chat answer being written, which closes the model call."""
    return {"stopped": narrator.cancel()}


@app.get("/api/agent/narrator")
def narrator_status():
    return narrator.status()


@app.post("/api/agent/narrator")
def narrator_settings(req: NarratorSettingsReq):
    if req.model is not None and req.model not in MODEL_OPTIONS:
        raise HTTPException(400, f"model must be one of: {', '.join(MODEL_OPTIONS)}")
    qhist.put("agent_llm_enabled", "1" if req.enabled else "0")
    if req.enabled:
        investigations.warm_narrator()
    return narrator.status()


_ALERT_TONE = {"outage": "critical", "degraded": "warning", "quota": "warning", "usage_spike": "warning",
               "behavior": "warning", "new_device": "info", "device_watch": "info", "phone_pin": "info"}
_INCIDENT_TONE = {"down": "critical", "wifi": "serious", "degraded": "warning"}


@app.get("/api/notifications")
def notifications(days: int = 7):
    """The in-app notification feed: incidents with their explanation attached, other alerts, and data spikes."""
    days = max(1, min(int(days), 30))
    since = time.time() - days * 86400
    with qhist.lock:
        alerts = qhist.db.execute("SELECT id, ts, category, title, body, key FROM alerts WHERE ts >= ? ORDER BY ts DESC LIMIT 200",
                                  (since,)).fetchall()
    by_key = {row[5]: row for row in alerts if row[5]}
    explained: dict[int, dict] = {}
    spikes = []
    for state in investigations.store.all().values():
        if not state.get("narrative") or float(state.get("updated_at", 0)) < since:
            continue
        meta = state.get("narrator") or {}
        explanation = {"text": state["narrative"], "ai": meta.get("source") == "ollama", "duration_ms": meta.get("duration_ms"),
                       "reason": meta.get("reason"), "cause": (state.get("verdict") or {}).get("cause"),
                       "confidence": (state.get("verdict") or {}).get("confidence"), "updated_at": float(state.get("updated_at", 0))}
        if state.get("incident_id") is not None:
            old = explained.get(int(state["incident_id"]))
            if not old or explanation["updated_at"] > old["updated_at"]:
                explained[int(state["incident_id"])] = explanation
        elif state.get("usage"):
            start = float((state.get("window") or {}).get("start") or state.get("created_at") or 0)
            spikes.append({"id": f"spike-{state['id']}", "kind": "spike", "tone": "warning", "ts": start,
                           "title": state.get("title") or "Data spike", "body": None, "href": "#insights/models",
                           "explanation": explanation, "updated": max(start, explanation["updated_at"])})
    items = []
    for inc in qhist.incidents(since, include_radio=False):
        alert = by_key.get(f"inc-{inc['id']}")
        explanation = explained.get(int(inc["id"]))
        dur = fmt_dur(inc["duration_s"])
        body = f"Still going, {dur} so far." if inc["ongoing"] else f"Lasted {dur}."
        items.append({"id": f"inc-{inc['id']}", "kind": "incident", "tone": _INCIDENT_TONE.get(inc["kind"], "warning"),
                      "ts": float(inc["start"]), "title": alert[3] if alert else inc["label"], "body": body,
                      "ongoing": inc["ongoing"], "href": "#reliability", "explanation": explanation,
                      "updated": max(float(inc["end"] or inc["start"]), (explanation or {}).get("updated_at", 0))})
    joined: dict[str, list] = {}
    others = []
    for row in alerts:
        if row[5] and str(row[5]).startswith("inc-"):
            continue  # shown with its incident above
        if row[2] == "new_device":  # these come in bursts: one line per day
            joined.setdefault(time.strftime("%Y-%m-%d", time.localtime(row[1])), []).append(row)
            continue
        others.append({"id": f"alert-{row[0]}", "kind": "alert", "tone": _ALERT_TONE.get(row[2], "info"), "ts": float(row[1]),
                       "title": row[3], "body": row[4], "category": row[2], "href": None, "explanation": None,
                       "updated": float(row[1])})
    for day, rows in joined.items():
        latest = max(float(r[1]) for r in rows)
        names = [str(r[4] or "").split(" (")[0].split(" joined")[0][:40] for r in sorted(rows, key=lambda r: -r[1])[:3]]
        title = rows[0][3] if len(rows) == 1 else f"{len(rows)} new devices joined your Wi-Fi"
        others.append({"id": f"joined-{day}", "kind": "alert", "tone": "info", "ts": latest, "title": title,
                       "body": ", ".join(n for n in names if n) + (f" and {len(rows) - 3} more" if len(rows) > 3 else ""),
                       "category": "new_device", "href": "#devices", "explanation": None, "updated": latest})
    others.sort(key=lambda item: item["ts"], reverse=True)
    items += spikes + others[:40]   # every incident stays; other alerts are capped
    items.sort(key=lambda item: item["ts"], reverse=True)
    return {"days": days, "items": items}


@app.get("/api/agent/overview")
def agent_overview():
    """Everything the local model has written lately, for the Home card and Settings."""
    return {**investigations.ai_overview(narrator.status(), days=7), "chat": chat_stats.snapshot()}


@app.get("/api/analyst/brief")
def analyst_brief(page: str = "overview"):
    return _clean(analyst.brief(page))


@app.get("/api/analyst/explain")
def analyst_explain(figure: str):
    return _clean(analyst.explain(figure))


@app.get("/api/analyst/suggest")
def analyst_suggest(page: str = "overview"):
    return {"questions": analyst.suggest(page), "topics": analyst.topics()}


@app.get("/api/analyst/complete")
def analyst_complete(q: str = ""):
    return {"questions": analyst.complete(q)}


@app.post("/api/analyst/learn")
def analyst_learn(req: LearnReq):
    """'Not what you meant?' -> the right topic: saved on this PC (data/analyst_learned.json) and learned at once."""
    try:
        return analyst.learn(req.q, req.intent)
    except ValueError as e:
        raise HTTPException(400, str(e))
