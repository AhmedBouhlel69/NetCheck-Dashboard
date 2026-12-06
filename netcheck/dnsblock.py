"""DNS blocking of ad, tracker and malware domains, done by the router itself (OpenWrt adblock 4.1 + dnsmasq).

The router already has the adblock package installed and enabled, but no block-list sources were set, so its list
was empty. NetCheck sets the sources through UCI (with the router's rollback safety net), restarts adblock through
LuCI, and then checks the result itself: the list file's size on the router and real DNS lookups from this PC.

What `admin` can't do on this router: read adblock's runtime status or source catalogue, or edit its allowlist file
(/etc/adblock/*). So there's no per-domain allowlist here; "pause" switches blocking off for a while instead.
Blocking works for every device that uses the router for DNS. Devices with encrypted DNS (Android Private DNS,
Chrome/iOS secure DNS, iCloud Private Relay) bypass it; "force router DNS" (adb_forcedns) only catches plain DNS.
"""
import socket
import struct
import threading
import time

from .dnsmini import build_query, parse_answers
from .router import UbusError

LIST_FILE = "/tmp/dnsmasq.d/adb_list.overall"
BYTES_PER_DOMAIN = 30          # adblock's dnsmasq lines look like "local=/ads.example.com/": an estimate, not a count
CRON_TAG = "# NetCheck: refresh the ad-block lists daily"
CRON_LINE = "30 4 * * * /etc/init.d/adblock reload " + CRON_TAG
PRESETS = {
    "standard": {"label": "Ads, trackers and malware",
                 "about": "AdGuard DNS filter, AdAway, Disconnect, Peter Lowe (yoyo), URLhaus malware and Phishing Army.",
                 "sources": ["adguard", "adaway", "disconnect", "yoyo", "urlhaus", "phishing_army"]},
    "strict": {"label": "Strict: more lists",
               "about": "Everything in the standard set plus StevenBlack, OISD basic and the AdGuard, Android and smart-TV "
                        "tracking lists. Blocks more, and breaks more sites and apps.",
               "sources": ["adguard", "adaway", "disconnect", "yoyo", "urlhaus", "phishing_army", "stevenblack", "oisd_basic",
                           "adguard_tracking", "android_tracking", "smarttv_tracking"]},
}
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

    # ---------------- reading ----------------
    def config(self) -> dict:
        g = ((self.router.try_call("uci", "get", {"config": "adblock"}) or {}).get("values") or {}).get("global") or {}
        src = g.get("adb_sources") or []
        if isinstance(src, str):
            src = src.split()
        return {"installed": bool(g), "enabled": g.get("adb_enabled") == "1", "sources": src,
                "forcedns": g.get("adb_forcedns") == "1", "dns": g.get("adb_dns")}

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
        self.last_check = res
        return res

    def status(self, server: str | None, check: bool = False) -> dict:
        cfg = self.config()
        preset = self.h.get("dnsblock_preset")
        pause = float(self.h.get("dnsblock_pause_until", 0) or 0)
        out = {**cfg, "list": self.list_size() if cfg["installed"] else None, "preset": preset,
               "paused_until": pause if pause > time.time() else None, "presets": PRESETS,
               "cron": self._cron_has(), "check": self.last_check}
        if check and server:
            out["check"] = self.check(server)
        return out

    # ---------------- changing ----------------
    def _apply(self):
        """Commit the staged change with the router's rollback safety net (as for NetCheck's firewall rule)."""
        self.router.call("uci", "apply", {"rollback": True, "timeout": 30}, _timeout=20)
        time.sleep(1.5)
        self.router.call("uci", "confirm", {}, _timeout=15)

    def _restart(self):
        self.router.call("luci", "setInitAction", {"name": "adblock", "action": "restart"}, _timeout=30)

    def set_blocking(self, on: bool, preset: str = "standard", forcedns: bool | None = None) -> dict:
        if preset not in PRESETS:
            raise ValueError("Unknown preset")
        with self.lock:
            cur = self.config()
            if not cur["installed"]:
                raise RuntimeError("The router's adblock package isn't installed")
            values = {"adb_enabled": "1" if on else "0"}
            if on:
                values["adb_sources"] = PRESETS[preset]["sources"]
                values["adb_dns"] = "dnsmasq"
            if forcedns is not None:
                values["adb_forcedns"] = "1" if forcedns else "0"
            self.router.call("uci", "set", {"config": "adblock", "section": "global", "values": values})
            self._apply()
            self._restart()  # downloads the lists and reloads dnsmasq: about a minute
            if on:
                self.h.put("dnsblock_preset", preset)
                self.h.put("dnsblock_pause_until", "")
            return {"ok": True, "enabled": on, "preset": preset if on else None,
                    "note": "The router is downloading the lists; blocking starts in about a minute." if on else
                            "Blocking is off; the router reloads its DNS in a few seconds."}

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
        self.set_blocking(True, self.h.get("dnsblock_preset") or "standard")
        return True

    # ---------------- daily refresh in the router's own cron ----------------
    def _crontab(self) -> str:
        """The router's root crontab. Raises unless it's readable or simply doesn't exist yet: writing it back after a
        failed read would wipe the router's other scheduled jobs."""
        try:
            return (self.router.call("file", "read", {"path": "/etc/crontabs/root"}, _timeout=10) or {}).get("data") or ""
        except UbusError as e:
            if "not found" in str(e).lower():
                return ""
            raise

    def _cron_has(self) -> bool:
        try:
            return CRON_TAG in self._crontab()
        except Exception:
            return False

    def set_daily_refresh(self, on: bool) -> bool:
        """Add or remove one tagged line in the router's crontab; every other line stays as it was."""
        cur = self._crontab()
        lines = [l for l in cur.splitlines() if CRON_TAG not in l]
        if on:
            lines.append(CRON_LINE)
        text = "\n".join(lines).strip("\n") + "\n" if lines else ""
        if text == cur:
            return on
        self.router.call("file", "write", {"path": "/etc/crontabs/root", "data": text}, _timeout=10)
        self.router.call("luci", "setInitAction", {"name": "cron", "action": "restart"}, _timeout=20)  # busybox crond re-reads it
        return on
