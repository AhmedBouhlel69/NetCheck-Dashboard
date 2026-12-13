"""DNS blocking of ad, tracker and malware domains, done by the router itself (OpenWrt adblock 4.1 + dnsmasq).

The router already has the adblock package installed and enabled, but no block-list sources were set, so its list
was empty. NetCheck sets the sources through UCI (with the router's rollback safety net), restarts adblock through
LuCI, and then checks the result itself: the list file's size on the router and real DNS lookups from this PC.

What `admin` can't do on this router: read adblock's runtime status or source catalogue, or edit its allowlist file
(/etc/adblock/*). So there's no per-domain allowlist here; "pause" switches blocking off for a while instead.
Blocking works for every device that uses the router for DNS. Devices with encrypted DNS (Android Private DNS,
Chrome/iOS secure DNS, iCloud Private Relay) bypass it; "force router DNS" (adb_forcedns) only catches plain DNS.

The catalogue on the router is adblock 4.1.3's (OpenWrt 21.02): it is fixed, and several of its lists have since
moved or died (OISD answers 410 Gone, AdGuard's tracking list and the games list 404, energized.pro is gone, and
URLhaus was never in it). Naming them in adb_sources does nothing, so the presets below only use lists whose
download address still answered when this was written. StevenBlack, Energized and UT Capitole are "category" lists:
they download nothing until adb_stb_sources / adb_eng_sources / adb_utc_sources say which file to use.

Bigger is not better here: dnsmasq walks its whole domain list for every lookup it can't answer from its cache, so each
100,000 names add about 8 ms to every new lookup, on top of about 9 ms. Measured on this router: 473,000 names answered
in 47 ms and 857,000 names in 78 ms, against 2 ms for a name already in the cache. At 857,000 names the router also began
to swap (about 16 MB of memory per 100,000 names). The presets therefore stop where extra lists stop adding names people
actually visit: NoTracking (355,000 more names, mostly throwaway and spam domains) and StopForumSpam (84,000) are left out
on purpose. Counts come from the lists as downloaded on 2026-12-11, with subdomains of blocked parents dropped.
"""
import json
import re
import socket
import struct
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from .dnsmini import build_query, parse_answers
from .router import UbusError

LIST_FILE = "/tmp/dnsmasq.d/adb_list.overall"
BYTES_PER_DOMAIN = 30          # adblock's dnsmasq lines look like "local=/ads.example.com/": an estimate, not a count
CRON_TAG = "# NetCheck: refresh the ad-block lists"   # the line also ends with "daily" or "weekly"
CRON_TIMES = {"daily": "30 4 * * *", "weekly": "30 4 * * 0"}
DEAD_SOURCES = {"urlhaus", "oisd_basic", "oisd_full", "oisd_nsfw", "adguard_tracking", "games_tracking", "energized", "reg_kr"}
_STANDARD = ["adguard", "adaway", "disconnect", "yoyo", "phishing_army"]
_STRICT = _STANDARD + ["stevenblack", "android_tracking", "smarttv_tracking", "firetv_tracking", "winspy", "openphish", "spam404"]
_MAXIMUM = _STRICT + ["anti_ad", "andryou", "anudeep", "hblock", "wally3k", "whocares", "winhelp", "bitcoin", "reg_fr"]
DELAY_BASE_MS, DELAY_MS_PER_100K = 9, 8     # time a new DNS lookup waits for the list, fitted to two measurements (docstring)
PRESETS = {
    "standard": {"label": "Ads, trackers and malware", "sources": _STANDARD, "refresh": "daily", "download_mb": 9, "names": 343000,
                 "about": "AdGuard DNS filter, AdAway, Disconnect, Peter Lowe (yoyo) and Phishing Army."},
    "strict": {"label": "Strict: more lists", "sources": _STRICT, "refresh": "daily", "download_mb": 12, "names": 366000,
               "about": "The standard set plus StevenBlack's unified list, the Android, smart-TV and Fire TV tracking lists, "
                        "WindowsSpyBlocker, OpenPhish and Spam404. Blocks more, and breaks more sites and apps."},
    "maximum": {"label": "Maximum: widest useful set", "sources": _MAXIMUM, "refresh": "weekly", "download_mb": 31, "names": 473000,
                "need_total_mb": 512,
                "about": "The strict set plus every other curated list that still works: anti-AD, andryou, Anudeep, Dan Pollock's hosts, "
                         "MVPS, firebog's w3kbl, the no-coin list, EasyList France and hBlock. NoTracking and StopForumSpam are left "
                         "out on purpose: they would add 440,000 more names, mostly spam and throwaway domains, and slow every lookup."},
}
for _p in PRESETS.values():
    _p["delay_ms"] = round(DELAY_BASE_MS + _p["names"] / 100000 * DELAY_MS_PER_100K)
# Optional content lists on top of any preset: StevenBlack publishes his hosts file with these added.
EXTRAS = {"fakenews": "Fake news", "gambling": "Gambling", "porn": "Adult sites", "social": "Social media"}
_EXTRA_ORDER = ["fakenews", "gambling", "porn", "social"]


def stb_paths(extras) -> list[str]:
    """StevenBlack file for the extras chosen ("hosts" is the unified list without any)."""
    ex = [e for e in _EXTRA_ORDER if e in (extras or [])]
    return ["alternates/" + "-".join(ex) + "/hosts"] if ex else ["hosts"]


def parse_extras(stb) -> list[str]:
    out: set = set()
    for p in stb or []:
        m = re.fullmatch(r"alternates/([a-z-]+)/hosts", p)
        if m:
            out |= set(m.group(1).split("-")) & set(EXTRAS)
    return [e for e in _EXTRA_ORDER if e in out]


def effective_sources(sources, stb=(), eng=(), utc=()) -> set:
    """Lists that really load: adblock skips names missing from its catalogue and category lists with no category."""
    return {s for s in sources or [] if s not in DEAD_SOURCES and (s != "stevenblack" or stb) and (s != "energized" or eng)
            and (s != "utcapitole" or utc)}


def classify(cfg: dict) -> tuple[str, list[str]]:
    """Which preset (and extras) the router's current settings amount to; "custom" when none."""
    extras = parse_extras(cfg.get("stb"))
    eff = effective_sources(cfg.get("sources"), cfg.get("stb"), cfg.get("eng"), cfg.get("utc"))
    for key, p in PRESETS.items():
        want = set(p["sources"]) - DEAD_SOURCES
        if extras:
            want.add("stevenblack")
        if eff == want and bool(cfg.get("stb")) == ("stevenblack" in want):
            return key, extras
    return "custom", extras


SWAP_SLACK_MB = 4   # swap readings wobble by a few MB on their own


def lighter(a: str, a_extras, b: str, b_extras) -> bool:
    """True when set a is known to load no more than set b: no more names and no extra category it lacks, and not the same set."""
    if a not in PRESETS or b not in PRESETS:
        return False
    same = a == b and set(a_extras or []) == set(b_extras or [])
    return not same and PRESETS[a]["names"] <= PRESETS[b]["names"] and set(a_extras or []) <= set(b_extras or [])


def rollback_target(prev, prev_extras, target: str, target_extras, strain: bool) -> tuple[str, list[str]]:
    """Where the guard lands when a change fails. DNS breaking or everyday sites blocked: back to what worked before.
    The router straining (memory, swap, slow lookups): never to a bigger set than the one that strained it, so the
    previous set only when it's lighter, otherwise the smallest one."""
    if prev not in PRESETS:      # it was off or unrecognised before: the smallest set is the safe place to land
        return "standard", []
    if not strain or lighter(prev, prev_extras, target, target_extras):
        return prev, list(prev_extras or [])
    return "standard", []


# Well-known ad, tracker, telemetry and analytics domains, probed through the router's DNS to show what its lists catch.
# The router can't tell NetCheck what it blocked for whom (no query log for this account), so this is what we can see:
# live lookups. A domain that gets through isn't a fault: no single list covers everything.
CATALOGUE = {
    "ads": ("Advertising", ["doubleclick.net", "googleadservices.com", "pagead2.googlesyndication.com", "adservice.google.com",
                            "ads.yahoo.com", "ads.twitter.com", "ads.linkedin.com", "adnxs.com", "criteo.com", "taboola.com",
                            "outbrain.com", "rubiconproject.com", "pubmatic.com", "openx.net", "amazon-adsystem.com",
                            "adsrvr.org", "moatads.com", "casalemedia.com"]),
    "track": ("Trackers and analytics", ["google-analytics.com", "scorecardresearch.com", "quantserve.com", "hotjar.com",
                                         "mixpanel.com", "segment.io", "bat.bing.com", "stats.wp.com", "app-measurement.com",
                                         "appsflyer.com", "adjust.com", "branch.io", "flurry.com", "amplitude.com",
                                         "fullstory.com", "newrelic.com"]),
    "mining": ("Crypto-mining scripts", ["coinhive.com", "coin-hive.com", "authedmine.com", "crypto-loot.com", "minero.cc",
                                         "webminepool.com", "jsecoin.com", "coinimp.com"]),
    "device": ("Device and TV telemetry", ["vortex.data.microsoft.com", "watson.telemetry.microsoft.com", "data.mistat.xiaomi.com",
                                           "tracking.miui.com", "ad.xiaomi.com", "samsungads.com", "log-config.samsungacr.com",
                                           "metrics.icloud.com", "iot-eu-logs.coap.amazonaws.com", "logs.netflix.com",
                                           "ads.roku.com", "tvinteract.com"]),
}
# Everyday sites and services that must keep working. With no allowlist on this router, a list that blocks one of them
# can only be fixed by choosing a smaller preset, so every coverage check looks at them too.
CANARY = ["google.com", "www.google.com", "youtube.com", "gstatic.com", "googleapis.com", "googleusercontent.com", "play.google.com",
          "connectivitycheck.gstatic.com", "mtalk.google.com", "android.clients.google.com", "facebook.com", "fbcdn.net",
          "instagram.com", "whatsapp.com", "whatsapp.net", "messenger.com", "tiktok.com", "snapchat.com", "twitter.com", "x.com",
          "linkedin.com", "reddit.com", "wikipedia.org", "apple.com", "icloud.com", "captive.apple.com", "microsoft.com", "live.com",
          "office.com", "www.msftconnecttest.com", "update.microsoft.com", "download.windowsupdate.com", "github.com", "cloudflare.com",
          "amazon.com", "netflix.com", "spotify.com", "zoom.us", "discord.com", "telegram.org", "twitch.tv", "paypal.com",
          "steampowered.com", "openai.com", "anthropic.com", "bing.com", "yahoo.com", "mozilla.org", "ntp.org", "speedtest.net"]
KNOWN_RESOLVERS = {"1.1.1.1": "Cloudflare", "1.0.0.1": "Cloudflare", "8.8.8.8": "Google", "8.8.4.4": "Google", "9.9.9.9": "Quad9",
                   "149.112.112.112": "Quad9", "94.140.14.14": "AdGuard", "94.140.15.15": "AdGuard", "208.67.222.222": "OpenDNS",
                   "208.67.220.220": "OpenDNS"}
FLOW_KEEP_S = 6 * 3600
_NAME_OK = re.compile(r"^(?=.{1,253}$)([a-z0-9_]([a-z0-9_-]{0,61}[a-z0-9_])?\.)+[a-z]{2,63}$")
TEST_BLOCKED = ["doubleclick.net", "googleadservices.com", "pagead2.googlesyndication.com", "ads.yahoo.com", "adservice.google.com"]
TEST_ALLOWED = ["google.com", "youtube.com", "whatsapp.net", "wikipedia.org"]


def dns_query(server: str, name: str, timeout: float = 3) -> dict:
    """One A query straight to `server`: rcode (0 ok, 3 NXDOMAIN), the addresses, and the time it took."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(timeout)
    try:
        t0 = time.perf_counter()
        s.sendto(build_query(name, 1), (server, 53))
        data, _ = s.recvfrom(4096)
        rcode = struct.unpack("!H", data[2:4])[0] & 0xF
        addrs = [v for t, v in parse_answers(data) if t == 1]
        return {"name": name, "rcode": rcode, "addrs": addrs, "ms": round((time.perf_counter() - t0) * 1000)}
    except (OSError, ValueError, struct.error) as e:
        return {"name": name, "rcode": None, "addrs": [], "ms": None, "error": type(e).__name__}
    finally:
        s.close()


def is_blocked(r: dict) -> bool:
    return r.get("rcode") == 3 or (r.get("rcode") == 0 and (not r["addrs"] or all(a in ("0.0.0.0", "127.0.0.1") for a in r["addrs"])))


class DnsBlock:
    def __init__(self, router, hist):
        self.router, self.h = router, hist
        self.lock = threading.Lock()
        self.last_check: dict | None = None
        self.last_cov: dict | None = None
        self.flows: dict = {}          # (device key, kind, server) -> last time seen sending DNS around the router

    # ---------------- reading ----------------
    def config(self) -> dict:
        g = ((self.router.try_call("uci", "get", {"config": "adblock"}) or {}).get("values") or {}).get("global") or {}

        def items(key):
            v = g.get(key) or []
            return v.split() if isinstance(v, str) else list(v)
        return {"installed": bool(g), "enabled": g.get("adb_enabled") == "1", "sources": items("adb_sources"),
                "stb": items("adb_stb_sources"), "eng": items("adb_eng_sources"), "utc": items("adb_utc_sources"),
                "forcedns": g.get("adb_forcedns") == "1", "dns": g.get("adb_dns")}

    def mem(self) -> dict:
        """Router memory in MB: what's left for the DNS lists to grow into, and how much of it has spilled into swap."""
        info = self.router.try_call("system", "info") or {}
        m = info.get("memory") or {}
        avail = m.get("available")
        if avail is None and m.get("free") is not None:
            avail = m["free"] + (m.get("buffered") or 0) + (m.get("cached") or 0)
        mb = lambda v: round(v / 1048576) if v is not None else None
        sw = info.get("swap") or {}
        swap = sw["total"] - sw["free"] if sw.get("total") is not None and sw.get("free") is not None else None
        return {"avail_mb": mb(avail), "total_mb": mb(m.get("total")), "swap_mb": mb(swap)}

    def list_size(self) -> dict:
        st = self.router.try_call("file", "stat", {"path": LIST_FILE}) or {}
        size = st.get("size")
        return {"bytes": size, "domains_est": round(size / BYTES_PER_DOMAIN) if size else 0, "updated": st.get("mtime")}

    def check(self, server: str) -> dict:
        """Ask the router's DNS for known ad domains (should be blocked) and normal ones (should resolve)."""
        bad = [dns_query(server, d) for d in TEST_BLOCKED]
        good = [dns_query(server, d) for d in TEST_ALLOWED]
        res = {"at": time.time(), "server": server,
               "blocked": sum(1 for r in bad if is_blocked(r)), "of": len(bad),
               "resolving": sum(1 for r in good if r["rcode"] == 0 and r["addrs"]), "of_ok": len(good),
               "samples": [{**r, "expect": "blocked", "ok": is_blocked(r)} for r in bad] +
                          [{**r, "expect": "resolves", "ok": r["rcode"] == 0 and bool(r["addrs"])} for r in good]}
        res["working"] = res["blocked"] >= len(bad) - 1 and res["resolving"] == len(good)
        ms = sorted(r["ms"] for r in bad if is_blocked(r) and r.get("ms") is not None)
        res["lookup_ms"] = ms[len(ms) // 2] if ms else None  # one at a time, so this is the list lookup itself, not queueing
        self.last_check = res
        return res

    # ---------------- what the lists catch ----------------
    def coverage(self, server: str) -> dict:
        """Probe the catalogue through the router's DNS. Also keeps a short history so the page can say how often it worked."""
        jobs = [(cat, d) for cat, (_, doms) in CATALOGUE.items() for d in doms] + [("canary", d) for d in CANARY]
        with ThreadPoolExecutor(max_workers=8) as ex:
            res = list(ex.map(lambda j: dns_query(server, j[1], timeout=2), jobs))
        groups, ok_ms, bad_ms, lost, canary = {}, [], [], 0, {"blocked": [], "total": 0}
        for (cat, dom), r in zip(jobs, res):
            if cat == "canary":
                if r["rcode"] is not None:
                    canary["total"] += 1
                    if is_blocked(r):
                        canary["blocked"].append(dom)
                continue
            if r["rcode"] is None:
                lost += 1
                continue
            blocked = is_blocked(r)
            (bad_ms if blocked else ok_ms).append(r["ms"])
            groups.setdefault(cat, []).append({"name": dom, "blocked": blocked, "ms": r["ms"]})
        cats = [{"id": c, "label": CATALOGUE[c][0], "blocked": sum(1 for x in groups.get(c, []) if x["blocked"]),
                 "total": len(groups.get(c, [])), "domains": groups.get(c, [])} for c in CATALOGUE]
        n, b = sum(c["total"] for c in cats), sum(c["blocked"] for c in cats)
        med = lambda a: sorted(a)[len(a) // 2] if a else None
        out = {"at": time.time(), "server": server, "blocked": b, "total": n, "lost": lost, "cats": cats,
               "blocked_ms": med(bad_ms), "allowed_ms": med(ok_ms), "canary": canary}
        self.last_cov = out
        if n >= (len(jobs) - len(CANARY)) // 2:  # a mostly failed probe says nothing about the lists
            try:
                hist = json.loads(self.h.get("dnsblock_cov_hist") or "[]")
            except ValueError:
                hist = []
            hist.append([round(out["at"]), b, n])
            self.h.put("dnsblock_cov_hist", json.dumps(hist[-600:]))
        return out

    def cov_history(self, days: float = 1) -> dict:
        """Coverage checks of the last `days`: how many ran, how many found the lists working (most trackers blocked)."""
        try:
            hist = json.loads(self.h.get("dnsblock_cov_hist") or "[]")
        except ValueError:
            hist = []
        cut = time.time() - days * 86400
        pts = [p for p in hist if p[0] >= cut]
        return {"points": pts, "checks": len(pts), "working": sum(1 for _, b, n in pts if n and b / n >= 0.5)}

    def lookup(self, server: str, name: str) -> dict:
        """Is one domain blocked? Ask the router, and 1.1.1.1 for comparison: 'no such domain' from both means it doesn't exist."""
        name = name.strip().lower().rstrip(".")
        if not _NAME_OK.match(name):
            raise ValueError("That doesn't look like a domain name (for example ads.example.com).")
        with ThreadPoolExecutor(max_workers=2) as ex:
            fr, fx = ex.submit(dns_query, server, name), ex.submit(dns_query, "1.1.1.1", name)
            rt, ref = fr.result(), fx.result()
        blocked = is_blocked(rt)
        exists = ref["rcode"] == 0 and bool(ref["addrs"]) if ref["rcode"] is not None else None
        if rt["rcode"] is None:
            verdict, text = "unknown", "The router's DNS didn't answer."
        elif blocked and exists:
            verdict, text = "blocked", "The router refuses this name, but it exists on the internet."
        elif blocked and exists is None:
            verdict, text = "blocked", "The router refuses this name (the comparison lookup didn't answer)."
        elif blocked:
            verdict, text = "missing", "This domain doesn't exist (the router and the public DNS both say so)."
        else:
            verdict, text = "allowed", "The router resolves it normally."
        return {"name": name, "verdict": verdict, "text": text, "router": rt, "reference": ref}

    # ---------------- devices that go around the router's DNS ----------------
    def note_flows(self, ct: list[dict] | None, ip_to_mac: dict, lan_prefix: str, gateway: str | None, now: float):
        """From the router's connection table: LAN devices sending DNS straight to another server (plain on port 53,
        TLS on 853, or HTTPS to a known public resolver). Those lookups never reach the router's block list."""
        if not ct:
            return
        for e in ct:
            src, dst, dport = e.get("src") or "", e.get("dst") or "", str(e.get("dport"))
            if not src.startswith(lan_prefix) or dst.startswith(lan_prefix) or dst == gateway or dst.startswith(("224.", "239.")):
                continue
            if dport == "53":
                kind = "plain"
            elif dport == "853" and e.get("layer4") == "tcp":
                kind = "tls"
            elif dport == "443" and dst in KNOWN_RESOLVERS:
                kind = "doh"
            else:
                continue
            self.flows[(ip_to_mac.get(src) or src, kind, dst)] = now
        for k in [k for k, t in self.flows.items() if now - t > FLOW_KEEP_S]:
            del self.flows[k]

    def bypass(self, names: dict, forcedns: bool, now: float | None = None) -> list[dict]:
        now = now or time.time()
        by: dict = {}
        for (dev, kind, dst), t in self.flows.items():
            if kind == "plain" and forcedns:
                continue  # the router redirects these to itself, so they are filtered after all
            d = by.setdefault(dev, {"device": dev, "name": names.get(dev) or dev, "last": 0, "via": []})
            d["last"] = max(d["last"], t)
            d["via"].append({"kind": kind, "server": dst, "label": KNOWN_RESOLVERS.get(dst), "last": t})
        for d in by.values():
            d["via"].sort(key=lambda v: -v["last"])
            d["active"] = now - d["last"] < 600
        return sorted(by.values(), key=lambda d: -d["last"])

    def status(self, server: str | None, check: bool = False) -> dict:
        cfg = self.config()
        preset, extras = classify(cfg) if cfg["sources"] else (self.h.get("dnsblock_preset"), [])
        pause = float(self.h.get("dnsblock_pause_until", 0) or 0)
        mode = self.refresh_mode()
        out = {**cfg, "list": self.list_size() if cfg["installed"] else None, "preset": preset, "extras": extras,
               "paused_until": pause if pause > time.time() else None, "presets": PRESETS, "extras_all": EXTRAS,
               "cron": mode is not None, "refresh": mode, "check": self.last_check, "mem": self.mem(),
               "guard": self._guard(), "last_apply": self._json("dnsblock_last_apply")}
        if check and server:
            out["check"] = self.check(server)
        return out

    def _json(self, key):
        try:
            return json.loads(self.h.get(key) or "null")
        except ValueError:
            return None

    # ---------------- changing ----------------
    def _apply(self):
        """Commit the staged change with the router's rollback safety net (as for NetCheck's firewall rule)."""
        self.router.call("uci", "apply", {"rollback": True, "timeout": 30}, _timeout=20)
        time.sleep(1.5)
        self.router.call("uci", "confirm", {}, _timeout=15)

    def _restart(self):
        self.router.call("luci", "setInitAction", {"name": "adblock", "action": "restart"}, _timeout=30)

    def _write_config(self, on: bool, sources=(), stb=(), eng=(), utc=(), forcedns: bool | None = None):
        values = {"adb_enabled": "1" if on else "0"}
        if on:
            values["adb_sources"] = list(sources)
            values["adb_dns"] = "dnsmasq"
            for opt, val in (("adb_stb_sources", stb), ("adb_eng_sources", eng), ("adb_utc_sources", utc)):
                if val:
                    values[opt] = list(val)
        if forcedns is not None:
            values["adb_forcedns"] = "1" if forcedns else "0"
        with self.router.uci_lock:  # shared with device control: same login session, same staged changes (router.py)
            try:
                self.router.call("uci", "set", {"config": "adblock", "section": "global", "values": values})
                if on:
                    for opt, val in (("adb_stb_sources", stb), ("adb_eng_sources", eng), ("adb_utc_sources", utc)):
                        if not val:  # a smaller preset must not keep an earlier one's category files
                            self.router.try_call("uci", "delete", {"config": "adblock", "section": "global", "option": opt})
                self._apply()
            except Exception:
                # a failed change must not stay staged: the next firewall change in this session would commit it
                self.router.try_call("uci", "revert", {"config": "adblock"})
                raise
        self._restart()  # downloads the lists and reloads dnsmasq: a minute or three

    def set_blocking(self, on: bool, preset: str = "standard", forcedns: bool | None = None, extras=None,
                     guard: bool = True) -> dict:
        if preset not in PRESETS:
            raise ValueError("Unknown preset")
        if any(e not in EXTRAS for e in (extras or [])):
            raise ValueError("Unknown category")
        extras = [e for e in _EXTRA_ORDER if e in (extras or [])]
        p = PRESETS[preset]
        with self.lock:
            cur = self.config()
            if not cur["installed"]:
                raise RuntimeError("The router's adblock package isn't installed")
            note = "Blocking is off; the router reloads its DNS in a few seconds."
            if on:
                mem0 = self.mem()
                need, have = p.get("need_total_mb"), mem0["total_mb"]  # the lists keep roughly 17 MB of memory busy per 100,000 names
                if need and have is not None and have < need:
                    raise RuntimeError(f"The router has {have} MB of memory and the {p['label']} lists need a router with at least "
                                       f"{need} MB. Choose a smaller set.")
                sources = list(p["sources"]) + (["stevenblack"] if extras and "stevenblack" not in p["sources"] else [])
                stb = stb_paths(extras) if "stevenblack" in sources else []
                before = classify(cur) if cur["enabled"] and cur["sources"] else (None, [])
                mtime0 = self.list_size().get("updated") or 0   # the router's clock, so "loaded" means a newer file than this
                self._write_config(True, sources, stb, (), (), forcedns)
                self.h.put("dnsblock_preset", preset)
                self.h.put("dnsblock_extras", json.dumps(extras))
                self.h.put("dnsblock_pause_until", "")
                if guard and (preset != "standard" or extras):
                    self.h.put("dnsblock_guard", json.dumps({"started": time.time(), "list_mtime": mtime0, "target": preset, "extras": extras,
                                                              "prev": before[0], "prev_extras": before[1], "swap0_mb": mem0["swap_mb"],
                                                              "min_avail_mb": 120, "max_swap_mb": 64, "max_lookup_ms": 65}))
                else:
                    self.h.put("dnsblock_guard", "")
                mb = p.get("download_mb")
                note = ("The router is downloading the lists" + (f" (about {mb} MB)" if mb else "") +
                        "; blocking starts in a minute or three. NetCheck checks the result and goes back to the previous "
                        "setting by itself if DNS stops working or the router runs short of memory.")
            else:
                self._write_config(False, forcedns=forcedns)
                self.h.put("dnsblock_guard", "")
            return {"ok": True, "enabled": on, "preset": preset if on else None, "extras": extras if on else [], "note": note}

    # ---------------- safety check after a bigger set was switched on ----------------
    def _guard(self):
        g = self._json("dnsblock_guard")
        return g if isinstance(g, dict) else None

    def guard_tick(self, server: str | None) -> dict | None:
        """Called every minute. Once the new lists are loaded, confirm DNS works, nothing everyday is blocked and the router
        kept enough memory; if that hasn't happened within 15 minutes, put the previous setting back."""
        g = self._guard()
        if not g or not server:
            return None
        age = time.time() - g["started"]
        if age < 90:
            return None
        lst = self.list_size()
        loaded = bool(lst.get("bytes")) and (lst.get("updated") or 0) > (g.get("list_mtime") or 0)
        why, strain = "the lists did not finish loading", False
        if loaded:
            chk, mem, cov = self.check(server), self.mem(), self.coverage(server)
            bad = cov["canary"]["blocked"]
            swap, swap0 = mem.get("swap_mb"), g.get("swap0_mb")
            if not chk["working"]:
                why = "DNS stopped answering normally"
            elif mem["avail_mb"] is not None and mem["avail_mb"] < g.get("min_avail_mb", 120):
                why, strain = f"the router has only {mem['avail_mb']} MB of memory left", True
            # Swap empties only as the router touches those pages again, so what was already there before the change says
            # nothing about the new lists: only swap that grew since then counts.
            elif swap is not None and swap >= g.get("max_swap_mb", 64) and (swap0 is None or swap > swap0 + SWAP_SLACK_MB):
                why, strain = f"the router started swapping memory to storage ({swap} MB)", True
            elif chk.get("lookup_ms") is not None and chk["lookup_ms"] > g.get("max_lookup_ms", 65):
                why, strain = f"every new DNS lookup takes {chk['lookup_ms']} ms", True
            elif len(bad) > 3:
                why = f"{len(bad)} everyday sites were blocked ({', '.join(bad[:4])}…)"
            else:
                self.h.put("dnsblock_guard", "")
                self.h.put("dnsblock_last_apply", json.dumps({
                    "at": time.time(), "preset": g["target"], "extras": g.get("extras") or [], "domains_est": lst.get("domains_est"),
                    "list_bytes": lst["bytes"], "mem_avail_mb": mem["avail_mb"], "mem_total_mb": mem["total_mb"],
                    "swap_mb": mem.get("swap_mb"), "lookup_ms": chk.get("lookup_ms"), "canary_blocked": bad, "minutes": round(age / 60, 1)}))
                return {"state": "ok", "preset": g["target"]}
        if age > 900:
            self.h.put("dnsblock_guard", "")
            to, to_extras = rollback_target(g.get("prev"), g.get("prev_extras") or [], g["target"], g.get("extras") or [], strain)
            self.set_blocking(True, to, extras=to_extras, guard=False)
            return {"state": "rolled_back", "why": why, "to": to, "extras": to_extras}
        return None

    def pause(self, minutes: int) -> dict:
        minutes = max(5, min(int(minutes), 24 * 60))
        res = self.set_blocking(False, self.h.get("dnsblock_preset") or "standard")
        self.h.put("dnsblock_pause_until", time.time() + minutes * 60)
        return {**res, "paused_until": time.time() + minutes * 60}

    def resume_if_due(self) -> bool:
        """Called every minute: switch blocking back on when a pause ends (also after NetCheck was off meanwhile)."""
        until = float(self.h.get("dnsblock_pause_until", 0) or 0)
        if not until or time.time() < until:
            return False
        self.h.put("dnsblock_pause_until", "")
        self.set_blocking(True, self.h.get("dnsblock_preset") or "standard", extras=self._json("dnsblock_extras") or [], guard=False)
        return True

    # ---------------- refresh in the router's own cron ----------------
    def _crontab(self) -> str:
        """The router's root crontab. Raises unless it's readable or simply doesn't exist yet: writing it back after a
        failed read would wipe the router's other scheduled jobs."""
        try:
            return (self.router.call("file", "read", {"path": "/etc/crontabs/root"}, _timeout=10) or {}).get("data") or ""
        except UbusError as e:
            if "not found" in str(e).lower():
                return ""
            raise

    def refresh_mode(self) -> str | None:
        """"daily", "weekly", or None when NetCheck's line isn't in the router's crontab."""
        try:
            for line in self._crontab().splitlines():
                if CRON_TAG in line:
                    return "weekly" if line.rstrip().endswith("weekly") else "daily"
        except Exception:
            pass
        return None

    def _cron_has(self) -> bool:
        return self.refresh_mode() is not None

    def set_refresh(self, mode: str | None) -> str | None:
        """Add, change or remove NetCheck's one tagged line in the router's crontab; every other line stays as it was."""
        if mode not in (None, "off", "daily", "weekly"):
            raise ValueError("Unknown update schedule")
        cur = self._crontab()
        lines = [l for l in cur.splitlines() if CRON_TAG not in l]
        if mode in CRON_TIMES:
            lines.append(f"{CRON_TIMES[mode]} /etc/init.d/adblock reload {CRON_TAG} {mode}")
        text = "\n".join(lines).strip("\n") + "\n" if lines else ""
        if text != cur:
            self.router.call("file", "write", {"path": "/etc/crontabs/root", "data": text}, _timeout=10)
            self.router.call("luci", "setInitAction", {"name": "cron", "action": "restart"}, _timeout=20)  # busybox crond re-reads it
        return mode if mode in CRON_TIMES else None

    def set_daily_refresh(self, on: bool) -> bool:
        return self.set_refresh("daily" if on else None) is not None
