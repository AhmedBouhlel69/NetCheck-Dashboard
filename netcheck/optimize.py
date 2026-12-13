"""Network optimization: diagnose what slows or wastes your connection, apply fixes with one click, undo them.

Every change is reversible: the previous value is saved in data/optimizations.json before applying.
Windows changes that need admin rights go through one UAC prompt, which the user approves themselves.
"""
import json
import re
import shutil
import statistics
import subprocess
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

from .conn import ping_stats
from .dnsmini import timed_query
from .identify import DATA_DIR
from .radio import summary
from .scanner import IS_WIN, NO_WINDOW, local_network, ping_cmd, ping_times, powershell_json, run

_pool = ThreadPoolExecutor(max_workers=10)
_dns_pool = ThreadPoolExecutor(max_workers=6)  # separate from _pool so check_dns never starves/deadlocks analyze()
_STATE_FILE = DATA_DIR / "optimizations.json"
_lock = threading.Lock()


def _applied() -> dict:
    try:
        return json.loads(_STATE_FILE.read_text("utf-8"))
    except Exception:
        return {}


def _save_applied(d: dict):
    _STATE_FILE.write_text(json.dumps(d, indent=1), "utf-8")


# ======================= checks =======================
def finding(id, title, status, summary, details=None, action=None):
    """status: good | warning | serious | info.  action: {id, label, admin, note}"""
    return {"id": id, "title": title, "status": status, "summary": summary,
            "details": details or [], "action": action}


def check_link(test: dict | None, rad: dict | None = None) -> dict:
    if not test or not test.get("internet"):
        return finding("link", "Mobile link quality (5G NSA)", "info", "Run the connection check first.")
    inet = [x for x in test["internet"] if x.get("received")]
    if not inet:
        return finding("link", "Mobile link quality (5G NSA)", "serious", "No replies from the internet.")
    avg = min(x["avg"] for x in inet)
    jit = min(x.get("jitter", 0) for x in inet)
    loss = min(x["loss_pct"] for x in test["internet"])  # one target dropping pings = ICMP rate limiting, not real loss
    gw = test["gateway"]
    tips = []
    if gw.get("avg", 0) > 10 or gw.get("loss_pct", 0) > 0:
        tips.append("The Wi-Fi hop to the router itself is slow or lossy: move closer to the router or use the 5 GHz network.")
    weak = False
    if rad:  # the router's own radio readings (Mobile link card)
        lte, nr = rad["lte"], rad.get("nr") or {}
        tips.append("Radio now: " + summary(rad) + ".")
        weak = (lte["grades"].get("sinr") == "poor" or (nr.get("grades") or {}).get("sinr") == "poor")
        if weak:
            tips.append("SINR (signal vs. interference) is below 0 dB, which forces slow, robust modulation and causes "
                        "retransmissions: that is lag and packet loss you can often fix by moving the router. Use "
                        "Placement mode on the Mobile link card and aim for SINR above 5 dB on both the 4G anchor and the 5G leg.")
        if not rad.get("endc"):
            tips.append("The 5G leg isn't paired right now (4G only). In 5G NSA the 5G leg needs a good 4G anchor first.")
    if jit > 30 or avg > 80 or loss > 0:
        tips.append("Most of the delay is on the mobile side, not your Wi-Fi. Your line is 5G NSA: a 4G (LTE) anchor plus "
                    "a 5G (NR) leg, and the 5G leg drops whenever the 4G anchor gets weak, so both have to be good.")
    if jit > 30 or avg > 80 or loss > 0 or weak:
        tips += ["Put the router near a window, high up, away from metal and thick walls, facing the nearest tower. "
                 "Moving it 1-2 m can change SINR by several dB.",
                 "Peak hours (evenings) are slower on mobile networks; that part can't be fixed locally."]
    status = ("serious" if loss >= 5 or avg > 200 else
              "warning" if jit > 30 or avg > 80 or loss > 0 or weak else "good")
    return finding("link", "Mobile link quality (5G NSA)", status,
                   f"{avg:.0f} ms to the internet, jitter {jit:.0f} ms, {loss:.0f}% loss "
                   f"(router hop {gw.get('avg', '?')} ms)", tips)


def check_metered() -> dict:
    prof = powershell_json(r"""
[void][Windows.Networking.Connectivity.NetworkInformation,Windows.Networking.Connectivity,ContentType=WindowsRuntime]
$p=[Windows.Networking.Connectivity.NetworkInformation]::GetInternetConnectionProfile()
$do = Get-DeliveryOptimizationPerfSnapThisMonth -ErrorAction SilentlyContinue
[pscustomobject]@{ name=$p.ProfileName; wlan=$p.IsWlanConnectionProfile; cost=[string]$p.GetConnectionCost().NetworkCostType;
  bars=$p.GetSignalBars(); du=[double]$do.DownloadHttpBytes + [double]$do.DownloadInternetBytes; up=[double]$do.UploadInternetBytes }""") or {}
    name, cost = prof.get("name"), prof.get("cost")
    gb = (prof.get("du") or 0) / 1e9
    details = [f"Windows Update / Store downloaded {gb:.1f} GB on this PC this month."] if gb else []
    if not prof.get("wlan"):
        return finding("metered", "Metered connection (Windows)", "info", "Not on Wi-Fi, skipped.", details)
    if cost in ("Fixed", "Variable"):
        return finding("metered", "Metered connection (Windows)", "good",
                       f"“{name}” is set as metered: Windows postpones big updates and background sync.", details)
    details += ["Your internet is mobile data (5G NSA). Marking this Wi-Fi as metered makes Windows postpone large updates, "
                "stop Store auto-updates and OneDrive/background sync on it. You can still update manually.",
                "Do the same on the phones: Android Wi-Fi settings > this network > Metered; iPhone: Wi-Fi (i) > Low Data Mode."]
    return finding("metered", "Metered connection (Windows)", "serious" if gb > 2 else "warning",
                   f"“{name}” is treated as unlimited, so Windows downloads updates freely over your mobile data.", details,
                   {"id": "metered", "label": "Set as metered", "admin": True, "params": {"profile": name},
                    "note": "Instant, no disconnect."})


DNS_CANDIDATES = {"Cloudflare": "1.1.1.1", "Google": "8.8.8.8", "Quad9": "9.9.9.9", "AdGuard (blocks ads)": "94.140.14.14"}
DNS_DOMAINS = ["www.google.com", "www.youtube.com", "www.facebook.com", "www.instagram.com", "www.tiktok.com",
               "www.whatsapp.com", "www.ea.com", "www.microsoft.com"]


def check_dns(router_wan_dns: list | None) -> dict:
    net = local_network()
    current = net.get("dns") or []
    servers = {f"Current ({', '.join(current)})": current[0]} if current else {}
    for i, s in enumerate(router_wan_dns or []):
        if s not in current and s not in DNS_CANDIDATES.values():
            servers[f"Router's upstream ({s})"] = s
    servers.update(DNS_CANDIDATES)

    def bench(ip):
        times, fails = [], 0
        for _ in range(2):
            for d in DNS_DOMAINS:
                r = timed_query(ip, d, timeout=2)
                if r["ok"]:
                    times.append(r["ms"])
                else:
                    fails += 1
        return {"median": round(statistics.median(times), 1) if times else None,
                "fail_pct": round(100 * fails / (2 * len(DNS_DOMAINS)))}

    results = dict(zip(servers, _dns_pool.map(bench, servers.values())))
    rows = [f"{name}: {r['median']} ms median" + (f", {r['fail_pct']}% failed" if r["fail_pct"] else "")
            if r["median"] else f"{name}: no answer" for name, r in results.items()]
    ok = {n: r for n, r in results.items() if r["median"] and r["fail_pct"] <= 5}
    cur_name = next(iter(servers)) if current else None
    cur = results.get(cur_name, {}).get("median") if cur_name else None
    if not ok:
        return finding("dns", "DNS server", "serious", "No DNS server answered reliably.", rows)
    best_name = min(ok, key=lambda n: ok[n]["median"])
    best = ok[best_name]["median"]
    if cur is None or best_name == cur_name or cur - best < 15:
        why = (" Your router keeps a DNS cache, so repeat lookups are answered locally instead of over the mobile link: keep it."
               if current and current[0].startswith("192.168.") else "")
        return finding("dns", "DNS server", "good",
                       f"Your current DNS is the fastest ({cur} ms; best alternative {min(r['median'] for n, r in ok.items() if n != cur_name) if len(ok) > 1 else best} ms).{why}", rows)
    ip = servers[best_name]
    secondary = {"1.1.1.1": "1.0.0.1", "8.8.8.8": "8.8.4.4", "9.9.9.9": "149.112.112.112",
                 "94.140.14.14": "94.140.15.15"}.get(ip)
    return finding("dns", "DNS server", "warning",
                   f"{best_name} answers in {best} ms vs {cur} ms now: every new website opens faster.", rows,
                   {"id": "dns", "label": f"Use {best_name.split(' (')[0]}", "admin": True,
                    "params": {"servers": [ip] + ([secondary] if secondary else [])},
                    "note": "Only this PC; instant."})


def check_mtu() -> dict:
    def ok(size):
        out = run(["ping", "-n", "1", "-f", "-l", str(size), "-w", "2000", "1.1.1.1"], timeout=5)
        return "ttl=" in out.lower()
    if ok(1472):
        return finding("mtu", "Packet size (MTU)", "good", "Full-size 1500-byte packets pass without fragmentation.")
    lo, hi = 1200, 1472
    if not ok(lo):
        return finding("mtu", "Packet size (MTU)", "info", "Couldn't measure (pings blocked).")
    while hi - lo > 1:
        mid = (lo + hi) // 2
        lo, hi = (mid, hi) if ok(mid) else (lo, mid)
    mtu = lo + 28
    return finding("mtu", "Packet size (MTU)", "warning",
                   f"The path only carries {mtu}-byte packets; bigger ones get fragmented or dropped (stalls, slow uploads).",
                   [], {"id": "mtu", "label": f"Set MTU to {mtu}", "admin": True, "params": {"mtu": mtu},
                        "note": "Wi-Fi adapter only; instant."})


def check_tcp() -> dict:
    out = run(["netsh", "int", "tcp", "show", "global"])
    g = {m.group(1).strip().lower(): m.group(2).strip() for m in re.finditer(r"^(.+?)\s*:\s*(\S+)\s*$", out, re.M)}
    auto = g.get("receive window auto-tuning level")
    bad = []
    if auto and auto.lower() != "normal":
        bad.append(f"Receive window auto-tuning is “{auto}” (should be normal: anything else caps download speed).")
    if g.get("receive-side scaling state", "enabled").lower() != "enabled":
        bad.append("Receive-side scaling is disabled.")
    if not bad:
        return finding("tcp", "Windows TCP settings", "good", "Auto-tuning and the other TCP settings are at the recommended defaults.")
    return finding("tcp", "Windows TCP settings", "warning", "Some TCP settings were changed from the defaults.", bad,
                   {"id": "tcp", "label": "Restore defaults", "admin": True, "params": {"previous": auto},
                    "note": "Instant."})


def check_wifi_adapter() -> dict:
    net = local_network()
    alias = net.get("alias") or "Wi-Fi"
    props = powershell_json(f"Get-NetAdapterAdvancedProperty -Name {_ps_str(alias)} | Select-Object RegistryKeyword,DisplayValue") or []
    if isinstance(props, dict):
        props = [props]
    p = {x["RegistryKeyword"]: x["DisplayValue"] for x in props}
    if not p:
        return finding("wifi", "Wi-Fi adapter", "info", "Couldn't read adapter settings.")
    details, changes = [], {}
    band = p.get("PreferredBand")
    if band and "5" not in band:
        details.append(f"Preferred band is “{band}”: 5 GHz is faster and less crowded at home.")
        changes["PreferredBand"] = "3. Prefer 5GHz band"
    roam = p.get("RoamIndicateTh")
    if roam and roam not in ("2. Lowest", "1. Disabled"):
        details.append(f"Roaming aggressiveness is “{roam}”. With one router at home there is nothing better to roam to, "
                       "but the card still pauses to scan for one, which shows up as lag spikes in games and calls.")
        changes["RoamIndicateTh"] = "2. Lowest"
    tx = p.get("TxPowerLevel")
    if tx and "Highest" not in tx:
        details.append(f"Transmit power is “{tx}”.")
        changes["TxPowerLevel"] = "1. Highest"
    speed = net.get("speed")
    if not changes:
        return finding("wifi", "Wi-Fi adapter", "good",
                       f"Prefers 5 GHz, low roaming, full power. Link {speed}.")
    return finding("wifi", "Wi-Fi adapter", "warning", f"{len(changes)} setting(s) can reduce lag spikes. Link {speed}.",
                   details, {"id": "wifi", "label": "Apply Wi-Fi settings", "admin": True,
                             "params": {"alias": alias, "set": changes, "previous": {k: p[k] for k in changes}},
                             "note": "Wi-Fi reconnects (about 5 s of no internet)."})


def check_router(router, state) -> dict:
    if not router.logged_in:
        return finding("router", "Router health", "info", "Log in to the router to check it.")
    sysi = state.get("router_system") or {}
    cnt = router.try_call("file", "read", {"path": "/proc/sys/net/netfilter/nf_conntrack_count"}) or {}
    mx = router.try_call("file", "read", {"path": "/proc/sys/net/netfilter/nf_conntrack_max"}) or {}
    try:
        fill = int(cnt["data"]) / int(mx["data"])
    except (KeyError, ValueError, ZeroDivisionError):
        fill = None
    up_d = (sysi.get("uptime_s") or 0) / 86400
    mem = sysi.get("mem_used_pct")
    details = [f"Up {up_d:.1f} days, RAM {mem}% used" + (f", connection table {fill:.0%} full" if fill is not None else "")]
    problems = []
    if mem and mem > 85:
        problems.append("Router memory is almost full")
    if fill and fill > 0.8:
        problems.append("Connection table almost full: new connections may fail (often a device with P2P/torrent traffic)")
    if up_d > 14:
        problems.append("Running for over 2 weeks; mobile routers often get slower over time and a restart refreshes the cell connection")
    if not problems:
        return finding("router", "Router health", "good", "Memory, connection table and uptime are fine.", details)
    return finding("router", "Router health", "warning", "; ".join(problems) + ".", details,
                   {"id": "reboot", "label": "Restart router", "admin": False, "params": {},
                    "note": "Everyone loses internet for ~2 minutes."})


def check_hogs(tracker, router, state) -> dict:
    if not router.logged_in:
        return finding("hogs", "Biggest data users (24 h)", "info", "Log in to the router to see which devices use your data.")
    since = time.strftime("%Y-%m-%d %H", time.localtime(time.time() - 86400))
    with tracker.lock:
        rows = tracker.db.execute("""SELECT mac, SUM(down), SUM(up), COUNT(*) FROM usage_hourly
            WHERE hour >= ? AND mac != 'WAN' GROUP BY mac ORDER BY SUM(down)+SUM(up) DESC""", (since,)).fetchall()
        hours = tracker.db.execute("SELECT COUNT(DISTINCT hour) FROM usage_hourly WHERE hour >= ? AND mac='WAN'", (since,)).fetchone()[0]
    total = sum(d + u for _, d, u, _ in rows)
    if total < 20e6:
        return finding("hogs", "Biggest data users (24 h)", "info",
                       f"Not enough history yet ({total/1e6:.0f} MB over {hours} h). Keep NetCheck running.")
    names, seen = tracker.names(), tracker.seen()
    details, flags = [], []
    for mac, d, u, n in rows[:6]:
        s = seen.get(mac, {})
        lease = (state.get("router_leases") or {}).get(mac, {})
        nm = names.get(mac) or s.get("hostname") or (lease.get("hostname") if lease.get("hostname") != "*" else None)             or s.get("type") or mac
        share = (d + u) / total
        details.append(f"{nm}: {(d+u)/1e6:.0f} MB ({share:.0%})")
        if s.get("type") == "Camera" and n >= max(6, hours * 0.6):
            flags.append(f"{nm} sends data almost every hour: lower the camera's cloud-recording quality or use "
                         "motion-only recording in its app to save data.")
        elif share > 0.5 and (d + u) > 1e9:
            flags.append(f"{nm} uses most of your data: check auto-updates, video quality (set 720p on mobile) and backups on it.")
    return finding("hogs", "Biggest data users (24 h)", "warning" if flags else "info",
                   f"{total/1e9:.2f} GB used by devices in the last {hours} h.", details + flags)


def check_apps() -> dict:
    procs = powershell_json(r"""
Get-NetTCPConnection -State Established -ErrorAction SilentlyContinue |
  Where-Object { $_.RemoteAddress -notmatch '^(127\.|::1|192\.168\.|10\.|172\.(1[6-9]|2\d|3[01])\.|fe80)' } |
  Group-Object OwningProcess | Sort-Object Count -Descending | Select-Object -First 8 |
  ForEach-Object { [pscustomobject]@{ name=(Get-Process -Id $_.Name -ErrorAction SilentlyContinue).ProcessName; n=$_.Count } }""") or []
    if isinstance(procs, dict):
        procs = [procs]
    merged: dict[str, int] = {}
    for p in procs:
        merged[p.get("name") or "?"] = merged.get(p.get("name") or "?", 0) + p["n"]
    det = [f"{k}: {v} connections" for k, v in sorted(merged.items(), key=lambda x: -x[1])]
    return finding("apps", "Apps online on this PC", "info",
                   "Apps holding internet connections right now (close the ones you don't need while gaming).", det)


def _mbps(bps: float) -> str:
    return f"{bps * 8 / 1e6:.1f}"


def _pick_cap(ctx: dict) -> float:
    """Download cap (Mb/s) that keeps the extra lag around 30 ms, from the load->latency model or speed tests."""
    slope, down = ctx.get("slope"), ctx.get("down_median")
    if slope and slope > 0.2:
        cap = 30 / slope
        if down:
            cap = min(cap, 0.6 * down)
    elif down:
        cap = 0.5 * down
    else:
        cap = 5.0
    return float(max(1, min(50, round(cap))))


def _steam_throttle_kbps() -> int | None:
    """Steam's own download limit (0 = unlimited), None if Steam isn't installed."""
    import os
    for base in (os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"), os.environ.get("ProgramFiles", r"C:\Program Files")):
        p = Path(base) / "Steam" / "config" / "config.vdf"
        try:
            txt = p.read_text("utf-8", "replace")
        except OSError:
            continue
        m = re.search(r'"DownloadThrottleKbps"\s+"(\d+)"', txt)  # only this key is read: config.vdf also holds login tokens
        return int(m.group(1)) if m else 0
    return None


def check_downloads(ctx: dict) -> dict:
    cfg = powershell_json("Get-DOConfig | Select-Object DownBackLimitBps,DownloadForegroundLimitBps,DownBackLimitPct") or {}
    back, fore = int(cfg.get("DownBackLimitBps") or 0), int(cfg.get("DownloadForegroundLimitBps") or 0)
    steam = _steam_throttle_kbps()
    details, problems = [], 0
    if back:
        details.append(f"Windows Update and Store: background downloads capped at {_mbps(back)} Mb/s"
                       + (f", foreground at {_mbps(fore)} Mb/s." if fore else ", foreground not capped."))
        if back * 8 / 1e6 < 0.5:
            details.append("That cap is very low, so updates trickle in over days. It protects your ping; raise it for a while "
                           "in Settings > Windows Update > Advanced options > Delivery Optimization if you need an update quickly.")
    else:
        problems += 1
        details.append(f"Windows Update and Store: no fixed cap. Background downloads may take up to "
                       f"{cfg.get('DownBackLimitPct') or 45}% of the bandwidth Windows measures, which on a mobile link still makes games lag.")
    if steam == 0:
        problems += 1
        details.append("Steam: no download speed limit. In Steam > Settings > Downloads, set “Limit download speed” to about half "
                       "your speed and keep “Allow downloads during gameplay” off.")
    elif steam:
        details.append(f"Steam: downloads limited by Steam's own setting ({steam / 1000:.1f} Mb/s).")
    details.append("Windows can only slow uploads, not downloads, so download limits have to be set inside each app "
                   "(Windows Update, Steam, Epic, the EA app, game consoles).")
    action = None
    if not back:
        cap = _pick_cap(ctx)
        action = {"id": "do_cap", "label": f"Cap Windows Update at {cap:g} Mb/s", "admin": True,
                  "params": {"kBps": int(cap * 1e6 / 8 / 1000)},
                  "note": "Background update downloads only; chosen to keep the extra lag around 30 ms."}
    return finding("downloads", "Big downloads (Windows Update, Steam)", "warning" if problems else "good",
                   "Windows Update and Steam downloads are limited." if not problems else
                   f"{problems} download source{'s' if problems > 1 else ''} can fill your line and make games lag.",
                   details, action)


QOS_NAME = "NetCheck upload cap"
NO_RECORD_UNDO = {"upload_cap"}  # undone by name alone: removing NetCheck's own policy needs no saved previous value


def check_upload_cap(ctx: dict, loadtest: dict | None) -> dict:
    # New-NetQosPolicy takes -ThrottleRateActionBitsPerSecond, but the policy object reports it as ThrottleRateAction
    cur = powershell_json(f"Get-NetQosPolicy -Name {_ps_str(QOS_NAME)} -ErrorAction SilentlyContinue | "
                          "Select-Object Name, ThrottleRateAction")
    title = "Upload cap for this PC"
    if cur and cur.get("ThrottleRateAction"):
        f = finding("upload_cap", title, "good",
                    f"Uploads from this PC are capped at {cur['ThrottleRateAction'] / 1e6:.1f} Mb/s, so a big upload "
                    "from here can't fill your line.", ["Remove it with Undo if a large upload ever needs full speed."])
        f["on_pc"] = True  # Undo works from the policy's name, even without a saved record
        return f
    up = ctx.get("up_median")
    nums = (loadtest or {}).get("numbers") or {}
    bloat = (nums["up"] - nums["idle"]) if nums.get("up") is not None and nums.get("idle") is not None else None
    if not up:
        return finding("upload_cap", title, "info",
                       "Run a speed test first: NetCheck needs your upload speed to choose a safe cap for this PC's uploads.")
    cap = round(max(0.5, up * 0.8), 1)
    details = [f"Windows QoS can keep this PC's uploads below {cap} Mb/s (80% of your measured {up:.1f} Mb/s upload), so a big "
               "upload from here (cloud backup, sending a large file, game clips) can't fill the uplink and make everyone's ping jump.",
               "Only this PC. Phones need their own setting: Google Photos / iCloud backups only while charging, ideally at night.",
               "It also slows copies to other devices at home, and mobile upload speed changes with signal: re-apply it if your upload gets faster."]
    if bloat is not None:
        details.insert(0, f"The load test measured +{bloat:.0f} ms of lag while uploading.")
    return finding("upload_cap", title, "warning" if bloat is not None and bloat > 60 else "info",
                   "Uploads are the weak side of a mobile link: one full-speed upload makes every ping in the house jump.",
                   details, {"id": "upload_cap", "label": f"Cap uploads at {cap:g} Mb/s", "admin": True,
                             "params": {"bps": int(cap * 1e6)}, "note": "This PC only. Undo anytime."})


def check_wifi_channels(router, state) -> dict:
    from . import wifiscan
    title = "Wi-Fi bands and channels"
    details, problems = [], 0
    split = (state.get("router_wan") or {}).get("wifi_ifaces") or {}
    if split:
        label = lambda n: " (normally the 2.4 GHz radio)" if n == "ra0" else " (normally the 5 GHz radio)" if n.startswith(("rai", "rax")) else ""
        details.append("Sent to devices since the router started: " +
                       ", ".join(f"{n}{label(n)} {v['down'] / 1e9:.1f} GB" for n, v in split.items() if v.get("down") is not None) + ".")
        r24, r5 = (split.get("ra0") or {}).get("down") or 0, max(((v.get("down") or 0) for n, v in split.items() if n != "ra0"), default=0)
        if r24 > 2 * r5 > 0:
            problems += 1
            details.append("Most of your Wi-Fi traffic goes over 2.4 GHz, which is slower and more crowded. Put phones, laptops "
                           "and TVs that support it on the 5 GHz network (forget the 2.4 GHz one on them).")
    sc = wifiscan.scan()
    if sc["blocked"]:
        details.append("To scan nearby networks and pick the quietest channel, turn on Location: Settings > Privacy & security > "
                       "Location > Location services, and “Let desktop apps access your location”. Windows requires it for "
                       "Wi-Fi scans because nearby networks can reveal where you are.")
        return finding("channels", title, "warning" if problems else "info",
                       "Channel advice needs Windows Location turned on (Windows blocks Wi-Fi scans without it).", details)
    own = set()
    try:
        hp = router.web_get("admin/status/home_poll", {"status": 1}, timeout=8) if router.logged_in else {}
        own = {x for x in (hp.get("ssid24G"), hp.get("ssid5G")) if x}
    except Exception:
        pass
    if not own:
        ssid = wifiscan.connected().get("ssid")
        if ssid:
            own = {ssid}
    adv = wifiscan.advise(sc["networks"], own)
    b24, b5 = adv["bands"]["2.4 GHz"], adv["bands"]["5 GHz"]
    if b24["current"]:
        if b24["networks"] and b24["best"] != b24["current"] and b24["current_score"] - b24["scores"][b24["best"]] >= 40:
            problems += 1
            details.append(f"2.4 GHz: your router is on channel {b24['current']}, which overlaps {b24['networks']} other networks. "
                           f"Channel {b24['best']} is the quietest of 1, 6 and 11.")
        else:
            details.append(f"2.4 GHz: channel {b24['current']} is as quiet as it gets ({b24['networks']} other networks heard).")
    if b5["current"]:
        if b5["networks"] and b5["best"] and b5["best"] != b5["current_block"] and (b5["current_score"] or 0) - b5["scores"][b5["best"]] >= 40:
            problems += 1
            details.append(f"5 GHz: channel {b5['current']} shares its block with other networks. Channels {b5['best']} are quieter"
                           + (f" ({b5['best_note']})." if b5.get("best_note") else "."))
        else:
            details.append(f"5 GHz: channel {b5['current']} is fine ({b5['networks']} other networks heard)."
                           + (" It needs radar detection (DFS), so the router may switch channel on its own now and then." if b5["dfs"] else ""))
    if not own or not (b24["current"] or b5["current"]):
        details.append("Couldn't find your own network in the scan, so there's no channel comparison.")
    loud = sorted((n for n in sc["networks"] if n["ssid"] not in own), key=lambda n: -(n["signal"] or 0))[:5]
    if loud:
        details.append("Loudest neighbours: " + "; ".join(f"{n['ssid']} ({n['band']} ch {n['channel']}, {n['signal']}%)" for n in loud) + ".")
    if problems:
        details.append("Change the channel on the router's web page (Wi-Fi > Advanced). Every device reconnects, which takes a few seconds.")
    return finding("channels", title, "warning" if problems else "good",
                   f"{len(sc['networks'])} networks heard nearby." + (" Your channels can be quieter." if problems else ""), details)


def check_nat(state) -> dict:
    import ipaddress
    title = "Carrier NAT (incoming connections)"
    wan = state.get("router_wan") or {}
    ip, pub = wan.get("ip"), (((state.get("test") or {}).get("public")) or {}).get("ip")
    if not ip:
        return finding("nat", title, "info", "Log in to the router to check how your carrier connects you.")
    try:
        a = ipaddress.ip_address(ip)
        cgnat = a.is_private or a in ipaddress.ip_network("100.64.0.0/10")
    except ValueError:
        cgnat = False
    v6 = wan.get("ipv6") or {}
    pc_v6 = powershell_json("@(Get-NetIPAddress -AddressFamily IPv6 -ErrorAction SilentlyContinue | "
                            "Where-Object { $_.IPAddress -match '^[23]' -and $_.AddressState -eq 'Preferred' }).Count")
    has_v6 = bool(v6.get("global")) or bool(pc_v6)
    if not cgnat:
        return finding("nat", title, "good", f"The router has a public address ({ip}): port forwarding can work.")
    operator = ((state.get("radio") or {}).get("operator") or "your carrier").title()
    details = [f"The router's internet address is {ip}, a private address inside {operator}'s network. The internet sees you as "
               f"{pub or 'a shared public address'}, which other customers share.",
               "Nothing on the internet can start a connection to your home, so port forwarding and UPnP can't work, "
               "whatever the router settings say.",
               "Online games still work, but PCs and consoles may report NAT type Moderate or Strict: matchmaking can take "
               "longer, and hosting lobbies or voice chat with some players can fail.",
               "To reach your PC or cameras from outside, use something that connects outwards: Tailscale (free for personal "
               "use), ZeroTier or Cloudflare Tunnel.",
               ("Your connection has global IPv6, so devices can be reachable over IPv6 if the router's firewall allows it."
                if has_v6 else "Your carrier gives no IPv6 here (this PC only has local fd… addresses), so IPv6 can't get around "
                               "the NAT either."),
               f"A public IPv4 address is usually only on business plans: ask {operator} if you need one."]
    return finding("nat", title, "info", "You're behind carrier NAT: incoming connections and port forwarding can't work.", details)


WINDOWS_ONLY = ("metered", "mtu", "tcp", "wifi", "apps", "downloads", "upload_cap", "channels")


def analyze(router, tracker, state) -> dict:
    t0 = time.time()
    wan_dns = (state.get("router_wan") or {}).get("dns")
    jobs = {
        "link": lambda: check_link(state.get("test"), state.get("radio")),
        "bufferbloat": lambda: state.get("loadtest_finding") or finding(
            "bufferbloat", "Latency under load (bufferbloat)", "info",
            "Measures how much your ping rises when someone downloads or uploads, which is what makes games lag "
            "when another device is busy.", [],
            {"id": "loadtest", "label": "Run load test", "admin": False, "params": {},
             "note": "Uses about 40 MB of mobile data, ~30 s."}),
        "metered": check_metered, "dns": lambda: check_dns(wan_dns), "mtu": check_mtu, "tcp": check_tcp,
        "wifi": check_wifi_adapter, "router": lambda: check_router(router, state),
        "hogs": lambda: check_hogs(tracker, router, state), "apps": check_apps,
        "downloads": lambda: check_downloads(state.get("opt_ctx") or {}),
        "upload_cap": lambda: check_upload_cap(state.get("opt_ctx") or {}, state.get("loadtest_finding")),
        "channels": lambda: check_wifi_channels(router, state), "nat": lambda: check_nat(state),
    }
    out = []
    if not IS_WIN:  # these read or change Windows settings (netsh, PowerShell, Delivery Optimization, QoS policies)
        for k in WINDOWS_ONLY:
            jobs.pop(k, None)
        out.append(finding("windows_only", "PC tweaks are Windows-only", "info",
                           "On Linux, Optimize checks the mobile link, latency under load, DNS, the router, data hogs and "
                           "carrier NAT. The PC-side checks and one-click fixes (metered connection, MTU, TCP tuning, "
                           "Wi-Fi adapter, Windows Update and upload caps, Wi-Fi channel scan) use Windows tools.", []))
    futs = {k: _pool.submit(f) for k, f in jobs.items()}
    for k, f in futs.items():
        try:
            out.append(f.result(timeout=90))
        except Exception as e:
            out.append(finding(k, k, "info", f"Check failed: {type(e).__name__}: {e}"))
    if not IS_WIN:  # fixes that need the Windows admin prompt (e.g. switching this PC's DNS) can't run here
        for f in out:
            if (f.get("action") or {}).get("admin"):
                f["action"] = None
    applied = _applied()
    for f in out:
        f["applied"] = applied.get(f["action"]["id"] if f.get("action") else f["id"])
    # also surface applied changes whose finding is now "good" so they can be undone
    alias = {"downloads": "do_cap"}  # finding id -> action id, when they differ
    for f in out:
        key = f["id"] if f["id"] in applied else alias.get(f["id"])
        if not f["applied"] and key in applied:
            f["applied"], f["undo_id"] = applied[key], key
        elif not f["applied"] and f.pop("on_pc", False):  # NetCheck's own change found on the PC, with no record of when
            f["applied"], f["undo_id"] = {"at": None}, f["id"]
    order = {"serious": 0, "warning": 1, "info": 2, "good": 3}
    out.sort(key=lambda f: order[f["status"]])
    return {"findings": out, "at": time.time(), "took_s": round(time.time() - t0, 1)}


# ======================= load test (bufferbloat) =======================
def _ping_during(host: str, seconds: float, load_fn) -> list[float]:
    times = []
    stop = threading.Event()
    th = threading.Thread(target=load_fn, args=(stop,), daemon=True)
    th.start()
    time.sleep(1.0)  # let the load ramp up
    end = time.time() + seconds
    while time.time() < end:
        t = ping_times(run(ping_cmd(host, 1, 2000), timeout=4))
        times.append(t[0] if t else 2000.0)
        time.sleep(0.25)
    stop.set()
    th.join(15)
    return times


def _download_load(stop, cap=30_000_000):
    got = [0]

    def w():
        while not stop.is_set() and got[0] < cap:
            try:
                with requests.get("https://speed.cloudflare.com/__down?bytes=10000000", stream=True, timeout=10) as r:
                    for c in r.iter_content(65536):
                        got[0] += len(c)
                        if stop.is_set() or got[0] >= cap:
                            return
            except requests.RequestException:
                return
    ts = [threading.Thread(target=w, daemon=True) for _ in range(3)]
    [t.start() for t in ts]
    [t.join() for t in ts]


def _upload_load(stop, cap=8_000_000):
    sent, chunk = 0, b"0" * 1_000_000
    while not stop.is_set() and sent < cap:
        try:
            requests.post("https://speed.cloudflare.com/__up", data=chunk, timeout=15)
            sent += len(chunk)
        except requests.RequestException:
            return


def load_test() -> dict:
    host = "1.1.1.1"
    idle = ping_stats(host, 8)
    base = idle.get("min") or idle.get("avg") or 50
    base_med = idle.get("avg") or base
    down = _ping_during(host, 8, _download_load)
    up = _ping_during(host, 8, _upload_load)

    def summ(t):
        ok = [x for x in t if x < 2000]
        return {"median": round(statistics.median(ok)) if ok else None, "loss_pct": round(100 * (len(t) - len(ok)) / max(len(t), 1))}
    sd, su = summ(down), summ(up)
    worst = max((s["median"] or 2000) for s in (sd, su)) - base_med

    grade = "A+" if worst < 5 else "A" if worst < 30 else "B" if worst < 60 else "C" if worst < 200 else "D" if worst < 400 else "F"
    status = "good" if grade in ("A+", "A") else "warning" if grade in ("B", "C") else "serious"
    details = [f"Idle: {base_med:.0f} ms · while downloading: {sd['median']} ms · while uploading: {su['median']} ms",
               f"Grade {grade} (added latency {max(worst, 0):.0f} ms)."]
    if status != "good":
        details += ["Your router queues too much data when the line is busy, so pings and games lag whenever another "
                    "device downloads, uploads (camera clips, photo backups) or streams.",
                    "Your router's firmware has no SQM/QoS speed limiter. What helps: schedule big downloads and "
                    "phone backups for the night, limit download speed in Steam/EA/Windows Update "
                    "(Settings > Windows Update > Delivery Optimization > limit bandwidth), and set the cameras "
                    "to motion-only recording."]
    loaded = [x for x in (sd["median"], su["median"]) if x is not None]
    peak = f"{max(loaded)} ms" if loaded else "timeouts"
    f = finding("bufferbloat", "Latency under load (bufferbloat)", status,
                f"Grade {grade}: ping goes from {base_med:.0f} ms to {peak} when the line is busy.", details,
                {"id": "loadtest", "label": "Run again", "admin": False, "params": {}, "note": "Uses about 40 MB."})
    f["at"] = time.time()
    f["numbers"] = {"idle": base_med, "down": sd["median"], "up": su["median"]}
    return f


# ======================= apply / undo =======================
def _elevated(script: str, timeout: float = 90) -> dict:
    """Run a PowerShell script elevated (Windows shows the UAC prompt to the user). Returns {ok, output}."""
    if not IS_WIN:
        return {"ok": False, "output": "This change uses Windows tools, so it isn't available on Linux."}
    tmp = Path(tempfile.mkdtemp(prefix="netcheck_"))
    try:
        out = tmp / "out.txt"
        ps1 = tmp / "run.ps1"
        # Created here, before the admin prompt, so this process owns it. mkdtemp's folder (Python 3.13+) lets in only its
        # owner, SYSTEM and Administrators; a file the elevated script created would be owned by Administrators, and this
        # (non-elevated) process couldn't read the result back even though the change went through. Overwriting an existing
        # file keeps its owner.
        out.write_text("", "utf-8")
        ps1.write_text(f"$ErrorActionPreference='Stop'\n$ncOut = {_ps_str(out)}\ntry {{\n" + script +
                       "\n'OK' | Out-File -Encoding utf8 -LiteralPath $ncOut\n} catch { ('ERR ' + $_.Exception.Message) | Out-File -Encoding utf8 -LiteralPath $ncOut }\n",
                       "utf-8-sig")
        launcher = (f"$p = {_ps_str(ps1)}; "
                    "Start-Process powershell -Verb RunAs -WindowStyle Hidden -Wait "
                    "-ArgumentList '-NoProfile','-ExecutionPolicy','Bypass','-File',('\"' + $p + '\"')")
        p = subprocess.run(["powershell", "-NoProfile", "-Command", launcher], capture_output=True, timeout=timeout,
                           creationflags=NO_WINDOW)
        err = p.stderr.decode("utf-8", "replace")
        if p.returncode != 0:
            return {"ok": False, "output": "Cancelled at the Windows admin prompt" if "canceled" in err.lower()
                    or "cancelled" in err.lower() else (err.strip()[:300] or "Didn't run")}
        try:
            res = out.read_text("utf-8-sig").strip()
        except OSError as e:
            return {"ok": False, "output": f"Windows may have made the change, but NetCheck couldn't read the result ({type(e).__name__}). "
                                           "Run Analyze again to see the current state."}
        if not res:
            return {"ok": False, "output": err.strip()[:300] or "Didn't run"}
        return {"ok": res.startswith("OK"), "output": res}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


_PS_QUOTES = "'‘’‚‛"  # PowerShell treats all four as a single quote, not just the ASCII one


def _ps_str(s: str) -> str:
    """A PowerShell single-quoted literal. Every quote-like character is doubled, so a Wi-Fi or adapter name that
    contains one (for example a curly apostrophe) can't end the string and run as a command."""
    return "'" + "".join(c * 2 if c in _PS_QUOTES else c for c in str(s)) + "'"


def apply(action_id: str, params: dict, router=None) -> dict:
    with _lock:
        applied = _applied()
        net = local_network()
        alias = net.get("alias") or "Wi-Fi"
        if action_id == "metered":
            prof = params["profile"]
            r = _elevated(f"netsh wlan set profileparameter name={_ps_str(prof)} cost=Fixed | Out-Null; "
                          "if ($LASTEXITCODE) { throw 'netsh failed' }")
            undo = {"profile": prof, "previous": "Unrestricted"}
        elif action_id == "dns":
            cur = net.get("dns") or []
            dhcp = _dns_is_dhcp(alias)
            r = _elevated(f"Set-DnsClientServerAddress -InterfaceAlias {_ps_str(alias)} -ServerAddresses "
                          + ",".join(_ps_str(s) for s in params["servers"]) + "; Clear-DnsClientCache")
            undo = {"alias": alias, "previous": cur, "dhcp": dhcp}
        elif action_id == "mtu":
            r = _elevated(f"netsh interface ipv4 set subinterface {_ps_str(alias)} mtu={int(params['mtu'])} store=persistent | Out-Null")
            undo = {"alias": alias, "previous": 1500}
        elif action_id == "tcp":
            r = _elevated("netsh int tcp set global autotuninglevel=normal | Out-Null; netsh int tcp set global rss=enabled | Out-Null")
            undo = {"previous": params.get("previous") or "normal"}
        elif action_id == "wifi":
            cmds = "; ".join(f"Set-NetAdapterAdvancedProperty -Name {_ps_str(params['alias'])} -RegistryKeyword {_ps_str(k)} "
                             f"-DisplayValue {_ps_str(v)} -NoRestart" for k, v in params["set"].items())
            r = _elevated(cmds + f"; Restart-NetAdapter -Name {_ps_str(params['alias'])}")
            undo = {"alias": params["alias"], "previous": params["previous"]}
        elif action_id == "do_cap":
            prev = powershell_json("Get-DOConfig | Select-Object DownBackLimitBps") or {}
            r = _elevated(f"Set-DOMaxBackgroundBandwidth -MaxBackgroundBandwidth {int(params['kBps'])}")  # KB/s
            undo = {"previous_bps": int(prev.get("DownBackLimitBps") or 0)}
        elif action_id == "upload_cap":
            r = _elevated(f"Remove-NetQosPolicy -Name {_ps_str(QOS_NAME)} -Confirm:$false -ErrorAction SilentlyContinue; "
                          f"New-NetQosPolicy -Name {_ps_str(QOS_NAME)} -IPProtocolMatchCondition Both -NetworkProfile All "
                          f"-ThrottleRateActionBitsPerSecond {int(params['bps'])} | Out-Null")
            undo = {}
        elif action_id == "reboot":
            if not router or not router.logged_in:
                return {"ok": False, "output": "Not logged in to the router"}
            try:
                router.call("system", "reboot")
                return {"ok": True, "output": "Router is restarting; internet is back in about 2 minutes."}
            except Exception as e:
                return {"ok": False, "output": str(e)}
        else:
            return {"ok": False, "output": f"Unknown action {action_id}"}
        if r["ok"]:
            applied[action_id] = {"at": time.time(), "undo": undo, "params": params}
            _save_applied(applied)
            local_network(force=True)
        return r


def _dns_is_dhcp(alias: str) -> bool:
    out = powershell_json(f"""$i=(Get-NetAdapter -Name {_ps_str(alias)}).InterfaceGuid
(Get-ItemProperty "HKLM:\\SYSTEM\\CurrentControlSet\\Services\\Tcpip\\Parameters\\Interfaces\\$i").NameServer""")
    return not out


def undo(action_id: str) -> dict:
    with _lock:
        applied = _applied()
        a = applied.get(action_id)
        if not a and action_id in NO_RECORD_UNDO:
            a = {"undo": {}}
        if not a:
            return {"ok": False, "output": "Nothing to undo"}
        u = a["undo"]
        if action_id == "metered":
            cost = u.get("previous") if u.get("previous") in ("Unrestricted", "Fixed", "Variable") else "Unrestricted"
            r = _elevated(f"netsh wlan set profileparameter name={_ps_str(u['profile'])} cost={_ps_str(cost)} | Out-Null")
        elif action_id == "dns":
            if u["dhcp"] or not u["previous"]:
                r = _elevated(f"Set-DnsClientServerAddress -InterfaceAlias {_ps_str(u['alias'])} -ResetServerAddresses; Clear-DnsClientCache")
            else:
                r = _elevated(f"Set-DnsClientServerAddress -InterfaceAlias {_ps_str(u['alias'])} -ServerAddresses "
                              + ",".join(_ps_str(s) for s in u["previous"]) + "; Clear-DnsClientCache")
        elif action_id == "mtu":
            r = _elevated(f"netsh interface ipv4 set subinterface {_ps_str(u['alias'])} mtu={int(u['previous'])} store=persistent | Out-Null")
        elif action_id == "tcp":
            lvl = str(u.get("previous") or "normal").lower()
            if lvl not in ("disabled", "highlyrestricted", "restricted", "normal", "experimental"):
                lvl = "normal"
            r = _elevated(f"netsh int tcp set global autotuninglevel={_ps_str(lvl)} | Out-Null")
        elif action_id == "wifi":
            cmds = "; ".join(f"Set-NetAdapterAdvancedProperty -Name {_ps_str(u['alias'])} -RegistryKeyword {_ps_str(k)} "
                             f"-DisplayValue {_ps_str(v)} -NoRestart" for k, v in u["previous"].items())
            r = _elevated(cmds + f"; Restart-NetAdapter -Name {_ps_str(u['alias'])}")
        elif action_id == "do_cap":
            pb = int(u.get("previous_bps") or 0)
            r = _elevated("Set-DOMaxBackgroundBandwidth -Reset" if not pb else
                          f"Set-DOMaxBackgroundBandwidth -MaxBackgroundBandwidth {max(1, round(pb / 1000))}")
        elif action_id == "upload_cap":
            r = _elevated(f"Remove-NetQosPolicy -Name {_ps_str(QOS_NAME)} -Confirm:$false")
        else:
            return {"ok": False, "output": "Can't undo this"}
        if r["ok"]:
            applied.pop(action_id, None)
            _save_applied(applied)
            local_network(force=True)
        return r
