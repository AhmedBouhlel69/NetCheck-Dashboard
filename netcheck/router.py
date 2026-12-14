"""Client for the router's OpenWrt ubus JSON-RPC API (https://<router>/ubus).

The router keeps per-client counters; this is the only place where *other*
devices' data consumption can be read without intercepting their traffic.
"""
import base64
import ctypes
import hashlib
import json
import os
import socket
import ssl
import threading
import time

import requests
import urllib3
from requests.adapters import HTTPAdapter

from .identify import DATA_DIR, clean_name

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)  # router uses a self-signed cert: pinned instead (below)
NULL_SESSION = "0" * 32
_CRED_FILE = DATA_DIR / "router.cred"
_TLS_FILE = DATA_DIR / "router_tls.json"   # {host: {"sha256": fingerprint, "at": first seen} or {"http": true, "at": when
                                            # you allowed plain HTTP}}: not secret
_NO_TLS_RETRY_S = 600                       # a router without working HTTPS: look again this often


class UbusError(Exception):
    pass


class WrongPassword(UbusError):
    pass


class RouterTimeout(UbusError):
    pass


class SessionExpired(UbusError):
    pass


class _AccessDenied(UbusError):
    """JSON-RPC -32002. uhttpd sends it both for an expired session and for a method the account's ACL denies."""


class CertChanged(UbusError):
    """The router answered HTTPS with a different certificate from the one NetCheck trusted the first time (or the secure
    connection to it failed). NetCheck then sends nothing, the password least of all, until you trust it again."""

    def __init__(self, host: str, old: str, new: str | None):
        self.host, self.old, self.new = host, old, new
        what = ("its HTTPS certificate isn't the one NetCheck saw before" if new and new != old
                else "the secure (HTTPS) connection to it failed")
        super().__init__(f"NetCheck stopped talking to the router at {host}: {what}. If you reset, updated or replaced the "
                         "router, log in again and trust the new certificate. Otherwise another device on your network may "
                         "be pretending to be the router.")


class NoHttps(UbusError):
    """The router doesn't answer HTTPS and you haven't said plain HTTP is fine for it: NetCheck sends nothing, the
    password least of all. A router that never had HTTPS needs your OK once; one that had it never falls back."""

    def __init__(self, host: str):
        self.host = host
        super().__init__(f"The router at {host} doesn't answer on HTTPS, so your password would cross the network "
                         "unencrypted. NetCheck waits for your OK before sending it.")


class _PinnedAdapter(HTTPAdapter):
    """HTTPS that accepts exactly one certificate, the router's, by its SHA-256 fingerprint. Routers sign their own
    certificate, so no authority can vouch for it: trusting the one seen the first time is the best check there is."""

    def __init__(self, fingerprint: str):
        self.fingerprint = fingerprint
        super().__init__()

    def init_poolmanager(self, *args, **kwargs):
        kwargs["assert_fingerprint"] = self.fingerprint
        super().init_poolmanager(*args, **kwargs)


def _host_port(host: str) -> tuple[str, int]:
    """'192.168.1.1' -> (.., 443), '192.168.1.1:8443' -> (.., 8443), '[fe80::1]:8443' -> ('fe80::1', 8443)."""
    if host.startswith("["):
        h, _, rest = host[1:].partition("]")
        return h, int(rest[1:]) if rest.startswith(":") and rest[1:].isdigit() else 443
    h, sep, p = host.rpartition(":")
    return (h, int(p)) if sep and host.count(":") == 1 and p.isdigit() else (host, 443)


def peer_fingerprint(host: str, timeout: float = 8) -> str:
    """SHA-256 of the certificate the router presents now (hex). Raises ssl.SSLError when it doesn't speak usable TLS."""
    pem = ssl.get_server_certificate(_host_port(host), timeout=timeout)
    return hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest()


def short_fp(fp: str | None) -> str | None:
    """'ab12cd...' -> 'AB:12:CD:...' (the first 8 bytes), the way browsers show a fingerprint."""
    return ":".join(fp[i:i + 2] for i in range(0, 16, 2)).upper() + "…" if fp else None


def _load_pins() -> dict:
    try:
        d = json.loads(_TLS_FILE.read_text("utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


_STATUS = {2: "invalid argument", 3: "method not found", 4: "not found", 5: "no data",
           6: "permission denied", 7: "timeout", 8: "not supported"}


class Router:
    def __init__(self):
        self.host = None
        self.username = None
        self._password = None
        self.session = None
        self.lock = threading.Lock()
        self._tls = threading.local()  # one requests.Session per thread (Session isn't thread-safe)
        self.last_error = None
        self.auth_failed = False      # router rejected the password: never retry with it
        self._login_fails = 0
        self._next_login_at = 0.0
        self._denied: set[tuple[str, str]] = set()  # methods this account's ACL refuses
        self.relogins = 0
        self.last_relogin = None
        self.expired_since = None     # session found dead and not yet replaced
        # LuCI web session (4G/5G signal) and wireless/conntrack state — per-instance
        self._web: requests.Session | None = None
        self._web_lock = threading.Lock()
        self._web_next = 0.0
        self._wifi_ifaces: list[str] | None = None
        self._assoc_checked = 0.0
        self._assoc_works = True
        self.last_ct: dict = {}
        # HTTPS: the router's certificate, pinned the first time it's seen (router_tls.json)
        self._pins = _load_pins()
        self._pin_lock = threading.Lock()
        self._no_tls_until = 0.0      # this router has no usable HTTPS (and never had): plain HTTP until then
        self.cert_changed = False     # the pinned certificate didn't match: nothing is sent until you trust it again
        self.needs_http_ok = False    # the router has no HTTPS and you haven't allowed plain HTTP for it yet: nothing is sent
        # UCI changes are staged per login session and `uci apply` commits everything staged in it. Device control and
        # ad blocking share this session, so each holds this lock from its first staged change until the apply is confirmed
        # (or reverted): otherwise one could commit, or undo, the other's half-finished change.
        self.uci_lock = threading.RLock()

    def _http(self) -> requests.Session:
        s = getattr(self._tls, "http", None)
        if s is None:
            s = requests.Session()
            s.verify = False  # self-signed: checked against the pinned fingerprint instead (_PinnedAdapter)
            self._tls.http = s
        return s

    # ---- HTTPS pinned to the router's certificate; plain HTTP only for a router that never had HTTPS, with your OK ----
    def _fingerprint(self) -> str | None:
        """The pinned fingerprint for this router, pinning it now if it's the first time (trust on first use).
        None: plain HTTP, only for a router you allowed it for that still has no working HTTPS (it's tried again every
        10 minutes, and pinned for good once it works). NoHttps: no HTTPS and no OK yet, so nothing is sent."""
        host = self.host
        pin = self._pins.get(host)
        if pin and pin.get("sha256"):
            return pin["sha256"]
        if pin and time.time() < self._no_tls_until:
            return None
        with self._pin_lock:
            pin = self._pins.get(host)
            if pin and pin.get("sha256"):
                return pin["sha256"]
            try:
                fp = peer_fingerprint(host)
            except (ssl.SSLError, ConnectionRefusedError):
                # nothing (or not TLS) on the HTTPS port. An attacker on the network can cause this too, so it's never
                # a reason by itself to send the password unencrypted: only your earlier OK for this router is.
                if pin and pin.get("http"):
                    self._no_tls_until = time.time() + _NO_TLS_RETRY_S
                    return None
                raise NoHttps(host) from None
            except socket.timeout as e:
                raise RouterTimeout("router didn't answer HTTPS within 8 s") from e
            except OSError as e:
                raise requests.exceptions.ConnectionError(f"Can't reach the router at {host}: {e}") from e
            pins = dict(self._pins, **{host: {"sha256": fp, "at": time.time()}})
            _TLS_FILE.write_text(json.dumps(pins, indent=1), "utf-8")
            self._pins = pins
            return fp

    def allow_http(self, host: str):
        """You said this router may be reached over plain HTTP (it has no HTTPS). Kept until it gets HTTPS."""
        with self._pin_lock:
            if not (self._pins.get(host) or {}).get("sha256"):
                self._pins = dict(self._pins, **{host: {"http": True, "at": time.time()}})
                _TLS_FILE.write_text(json.dumps(self._pins, indent=1), "utf-8")
            self._no_tls_until = 0.0

    def forget_pin(self, host: str):
        """Trust whatever certificate the router presents next (you chose to, after it changed)."""
        with self._pin_lock:
            if host in self._pins:
                self._pins = {h: p for h, p in self._pins.items() if h != host}
                _TLS_FILE.write_text(json.dumps(self._pins, indent=1), "utf-8")
            self._no_tls_until = 0.0

    def _cert_problem(self, fp: str) -> CertChanged:
        try:
            new = peer_fingerprint(self.host)
        except OSError:
            new = None
        err = CertChanged(self.host, fp, new)
        self.cert_changed, self.last_error = True, str(err)
        self.session, self.expired_since = None, None   # nothing more goes to it until you log in again and trust it
        return err

    def _request(self, sess: requests.Session, method: str, path: str, **kw) -> requests.Response:
        """One request to the router: HTTPS checked against the pinned certificate, never plain HTTP once HTTPS worked."""
        fp = self._fingerprint()
        if not fp:
            return sess.request(method, f"http://{self.host}{path}", **kw)
        if getattr(sess, "_nc_pin", None) != fp:
            old = sess.adapters.get("https://")
            sess.mount("https://", _PinnedAdapter(fp))
            sess._nc_pin = fp
            if old:
                old.close()
        try:
            return sess.request(method, f"https://{self.host}{path}", **kw)
        except requests.exceptions.SSLError as e:
            raise self._cert_problem(fp) from e

    @property
    def logged_in(self) -> bool:
        return self.session is not None

    @property
    def can_retry(self) -> bool:
        """Saved credentials exist, the router never rejected them, but there's no working session."""
        return (bool(self._password) and not self.auth_failed and not self.cert_changed and not self.needs_http_ok
                and (self.session is None or self.expired_since is not None))

    def status(self) -> dict:
        now = time.time()
        state = ("connected" if self.session and self.expired_since is None else
                 "reconnecting" if self.can_retry else "logged_out")
        return {"state": state, "relogins": self.relogins, "last_relogin": self.last_relogin, "cert_changed": self.cert_changed,
                "retry_in_s": max(0, round(self._next_login_at - now)) if state == "reconnecting" else None}

    def _rpc(self, method: str, params: list, timeout: float = 10):
        body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
        try:
            r = self._request(self._http(), "POST", "/ubus", json=body, timeout=timeout)
        except requests.exceptions.Timeout as e:
            raise RouterTimeout(f"router didn't answer within {timeout:.0f} s") from e
        d = r.json()
        if "error" in d:
            err = d["error"]
            if err.get("code") == -32002:
                raise _AccessDenied(err.get("message", "Access denied"))
            raise UbusError(err.get("message", str(err)))
        return d.get("result")

    def _login_rpc(self, username: str, password: str) -> dict:
        res = self._rpc("call", [NULL_SESSION, "session", "login", {"username": username, "password": password}])
        if not res or res[0] != 0:
            if res and res[0] == 6:
                raise WrongPassword("Wrong username or password")
            raise UbusError(f"Login failed ({res})")
        return res[1]

    def login(self, host: str, username: str, password: str, trust_cert: bool = False, allow_http: bool = False) -> dict:
        """Explicit login (form or saved credentials at startup). trust_cert: accept the router's current HTTPS
        certificate even though it differs from the pinned one (you said you reset, updated or replaced the router).
        allow_http: you said this router, which has no HTTPS, may get the password over plain HTTP."""
        host = host.strip().removeprefix("https://").removeprefix("http://").rstrip("/")
        if trust_cert:
            self.forget_pin(host)
        if allow_http:
            self.allow_http(host)
        with self._web_lock:
            self._web, self._web_next = None, 0.0
        self.host, self.username, self._password = host, username, password
        self.auth_failed, self._denied, self.cert_changed, self.needs_http_ok = False, set(), False, False
        self._wifi_ifaces, self._assoc_checked, self._assoc_works = None, 0.0, True
        try:
            info = self._login_rpc(username, password)
        except WrongPassword:
            self.session, self._password, self.auth_failed = None, None, True
            raise
        except CertChanged:
            raise  # no retries: it waits for you to log in and trust the new certificate
        except NoHttps as e:
            self.session, self.needs_http_ok, self.last_error = None, True, str(e)
            raise  # no retries either: it waits for your OK on the login form
        except Exception:
            self.session = None  # keep the password: the router may just be unreachable (retried with backoff)
            self._backoff()
            raise
        self.session = info["ubus_rpc_session"]
        self.last_error, self.expired_since, self._login_fails = None, None, 0
        return info

    # ---- LuCI web session: the vendor's status pages (4G/5G signal) live there, not in ubus ----
    def _web_login(self):
        if time.time() < self._web_next:
            raise UbusError("Router web login is backing off")
        web = requests.Session()
        web.verify = False  # pinned in _request
        try:
            r = self._request(web, "POST", "/cgi-bin/luci", allow_redirects=False, timeout=15,
                              data={"luci_username": self.username, "luci_password": self._password})
        except requests.exceptions.Timeout as e:
            self._web_next = time.time() + 30
            raise RouterTimeout("router web page didn't answer") from e
        if r.status_code != 302 or "sysauth" not in web.cookies:
            self._web_next = time.time() + 60
            raise UbusError(f"Router web login failed (HTTP {r.status_code})")
        self._web = web

    def web_get(self, path: str, params: dict | None = None, timeout: float = 10) -> dict:
        """GET a JSON endpoint of the router's web interface (same account as ubus). Logs in again when needed."""
        if not self._password or not self.host:
            raise UbusError("Not logged in to the router")
        for attempt in (0, 1):
            with self._web_lock:
                if self._web is None:
                    self._web_login()
                web = self._web
                try:
                    r = self._request(web, "GET", f"/cgi-bin/luci/{path}", params=params, timeout=timeout, allow_redirects=False)
                except requests.exceptions.Timeout as e:
                    raise RouterTimeout(f"{path}: router didn't answer within {timeout:.0f} s") from e
                if r.status_code == 200:
                    try:
                        return r.json()
                    except ValueError:
                        pass
                if attempt == 0 and r.status_code in (200, 302, 401, 403):  # login page instead of JSON: session ended
                    if self._web is web:
                        self._web = None
                    continue
                raise UbusError(f"{path}: HTTP {r.status_code}")
        raise UbusError(f"{path}: router web session keeps expiring")

    def logout(self):
        with self.lock:
            self.session = None
            self._password = None
            self.auth_failed, self.expired_since, self._login_fails, self._next_login_at = False, None, 0, 0.0
            self.last_error, self.cert_changed, self.needs_http_ok = None, False, False
            self._denied = set()
            self._wifi_ifaces, self._assoc_checked, self._assoc_works = None, 0.0, True
            self.last_ct = {}
        with self._web_lock:
            self._web = None
            self._web_next = 0.0
        forget_credentials()

    def _backoff(self):
        self._login_fails += 1
        self._next_login_at = time.time() + min(15 * 2 ** (self._login_fails - 1), 600)

    def retry_login(self) -> bool:
        """Background retry of the saved login (e.g. the PC started before Wi-Fi was up). Respects the backoff."""
        if not self.can_retry or time.time() < self._next_login_at:
            return False
        try:
            self._relogin(self.session)
            return True
        except Exception:
            return False

    def _relogin(self, dead_session):
        with self.lock:
            if not self._password or not self.host:
                raise SessionExpired("Logged out of the router")
            if self.session and self.session != dead_session:
                return  # another thread already replaced it
            now = time.time()
            if now < self._next_login_at:
                raise SessionExpired(f"Router session expired; logging in again in {int(self._next_login_at - now) + 1} s")
            try:
                info = self._login_rpc(self.username, self._password)
            except WrongPassword:
                self.session, self._password, self.auth_failed = None, None, True
                self.last_error = "The router rejected the saved password (was it changed?). Log in again."
                raise
            except CertChanged:
                raise  # last_error already says what happened; no retries until you trust it
            except NoHttps as e:
                self.session, self.needs_http_ok, self.last_error = None, True, str(e)
                raise  # its HTTPS went away: no plain-HTTP retries until you say so on the login form
            except Exception as e:
                self._backoff()
                self.last_error = f"Router session expired and logging in again failed ({type(e).__name__}); retrying"
                raise SessionExpired(self.last_error) from e
            self.session = info["ubus_rpc_session"]
            self.expired_since, self.last_error, self._login_fails = None, None, 0
            self.relogins += 1
            self.last_relogin = now

    def _session_alive(self, session) -> bool:
        try:
            self._rpc("call", [session, "session", "access", {"scope": "ubus", "object": "session", "function": "access"}], 8)
            return True
        except _AccessDenied:
            return False
        except Exception:
            return True  # can't tell (router slow): don't hammer it with logins

    def call(self, obj: str, method: str, params: dict | None = None, _retry: bool = True, _timeout: float = 10):
        sess = self.session
        if not sess:
            raise UbusError(self.last_error or "Not logged in to the router")
        if self.expired_since is not None:  # known dead: log in first (raises while the backoff runs, no wasted calls)
            self._relogin(sess)
            sess = self.session
        if (obj, method) in self._denied:
            raise UbusError(f"{obj}.{method}: not allowed for the '{self.username}' account")
        try:
            res = self._rpc("call", [sess, obj, method, params or {}], _timeout)
            code = res[0] if res else -1
        except _AccessDenied:
            code = "denied"
        if code in ("denied", 6):
            # Expired session or an ACL refusal look the same: ask the router whether the session still works.
            if self._session_alive(sess):
                if code == "denied":
                    self._denied.add((obj, method))
                raise UbusError(f"{obj}.{method}: {'not allowed for this account' if code == 'denied' else 'permission denied'}")
            self.expired_since = self.expired_since or time.time()
            if not _retry or not self._password:
                raise SessionExpired("Router session expired")
            self._relogin(sess)
            return self.call(obj, method, params, _retry=False, _timeout=_timeout)
        if code != 0:
            raise UbusError(f"{obj}.{method}: {_STATUS.get(code, code)}")
        return res[1] if len(res) > 1 else {}

    def try_call(self, obj, method, params=None, default=None):
        try:
            return self.call(obj, method, params)
        except Exception:
            return default

    # ---- high level ----
    def network_devices(self) -> dict:
        return self.try_call("luci-rpc", "getNetworkDevices") or {}

    def wireless_clients(self, netdevs: dict) -> list[dict]:
        """Per-station stats. Many vendor drivers (e.g. MediaTek mtkwifi) return empty lists here."""
        if self._wifi_ifaces is None:
            devs = (self.try_call("iwinfo", "devices") or {}).get("devices")
            self._wifi_ifaces = devs or [n for n, d in netdevs.items()
                                         if d.get("up") and n.startswith(("ra", "wlan", "phy", "ath"))
                                         and not n.startswith("apcli")]
        if not self._assoc_works and time.time() - self._assoc_checked < 300:
            return []
        self._assoc_checked = time.time()
        out = []
        for dev in self._wifi_ifaces:
            assoc = (self.try_call("iwinfo", "assoclist", {"device": dev}) or {}).get("results", [])
            if not assoc:
                continue
            info = self.try_call("iwinfo", "info", {"device": dev}) or {}
            for st in assoc:
                rx, tx = st.get("rx") or {}, st.get("tx") or {}
                out.append({
                    "mac": st.get("mac", "").upper(), "iface": dev, "ssid": info.get("ssid"),
                    "band": _band(info.get("frequency")), "signal": st.get("signal"), "noise": st.get("noise"),
                    "connected_s": st.get("connected_time"), "inactive_ms": st.get("inactive"),
                    # AP perspective: AP receives = device uploads; AP transmits = device downloads
                    "up_bytes": rx.get("bytes"), "down_bytes": tx.get("bytes"),
                    "up_packets": rx.get("packets"), "down_packets": tx.get("packets"),
                    "rate_down_kbps": tx.get("rate"), "rate_up_kbps": rx.get("rate"),
                })
        self._assoc_works = bool(out)
        return out

    def leases(self) -> dict[str, dict]:
        res = {}
        d = self.try_call("luci-rpc", "getDHCPLeases") or {}
        for l in d.get("dhcp_leases", []):
            mac = (l.get("macaddr") or "").upper()
            if mac:
                res[mac] = {"hostname": clean_name(l.get("hostname")), "ip": l.get("ipaddr"), "expires": l.get("expires")}
        hints = self.try_call("luci-rpc", "getHostHints") or {}
        for mac, h in hints.items():
            e = res.setdefault(mac.upper(), {})
            e.setdefault("hostname", clean_name(h.get("name")))
            if not e.get("hostname"):
                e["hostname"] = clean_name(h.get("name"))
            if not e.get("ip") and h.get("ipaddrs"):
                e["ip"] = h["ipaddrs"][0]
        return res

    def conntrack(self) -> list[dict] | None:
        """None when the call failed - callers must not treat that as 'no connections'.

        self.last_ct records how long the router took and why it failed, which drives the adaptive polling.
        """
        t0 = time.time()
        try:
            d = self.call("luci", "getConntrackList", _timeout=15)
        except RouterTimeout:
            self.last_ct = {"ok": False, "ms": round((time.time() - t0) * 1000), "error": "timeout", "at": t0}
            return None
        except SessionExpired as e:
            self.last_ct = {"ok": False, "ms": round((time.time() - t0) * 1000), "error": "session", "detail": str(e), "at": t0}
            return None
        except Exception as e:
            self.last_ct = {"ok": False, "ms": round((time.time() - t0) * 1000), "error": "other",
                            "detail": f"{type(e).__name__}: {e}"[:200], "at": t0}
            return None
        rows = d.get("result", []) if isinstance(d, dict) else d
        self.last_ct = {"ok": True, "ms": round((time.time() - t0) * 1000), "entries": len(rows), "at": t0}
        return rows

    def conntrack_count(self) -> tuple[int | None, int | None]:
        """Kernel connection count and limit: two tiny file reads, far cheaper than the full table."""
        def num(path):
            try:
                return int((self.call("file", "read", {"path": path}, _timeout=6) or {}).get("data", "").strip())
            except Exception:
                return None
        return num("/proc/sys/net/netfilter/nf_conntrack_count"), num("/proc/sys/net/netfilter/nf_conntrack_max")

    def wan(self, netdevs: dict) -> dict:
        dump = (self.try_call("network.interface", "dump") or {}).get("interface", [])
        wans = [i for i in dump if i.get("up") and any(r.get("target") == "0.0.0.0" for r in i.get("route", []))]
        wan = wans[0] if wans else next((i for i in dump if i.get("interface") == "wan"), {})
        dev = wan.get("l3_device") or wan.get("device")
        stats = (netdevs.get(dev) or {}).get("stats", {}) if dev else {}
        ipv4 = (wan.get("ipv4-address") or [{}])[0].get("address")
        wifi = {n: {"down": d.get("stats", {}).get("tx_bytes"), "up": d.get("stats", {}).get("rx_bytes")}
                for n, d in netdevs.items() if d.get("up") and n.startswith(("ra", "wlan")) and not n.startswith("apcli")}
        return {"interface": wan.get("interface"), "device": dev, "proto": wan.get("proto"),
                "up": wan.get("up"), "uptime_s": wan.get("uptime"), "ip": ipv4,
                "dns": wan.get("dns-server"), "rx_bytes": stats.get("rx_bytes"), "tx_bytes": stats.get("tx_bytes"),
                "wifi_ifaces": wifi, "ipv6": _wan6(dump)}

    def system(self) -> dict:
        b = self.try_call("system", "board") or {}
        i = self.try_call("system", "info") or {}
        mem = i.get("memory", {})
        avail = mem.get("available")
        if avail is None and mem.get("free") is not None:
            avail = mem["free"] + (mem.get("buffered") or 0) + (mem.get("cached") or 0)
        used_pct = round(100 * (1 - avail / mem["total"])) if mem.get("total") and avail is not None else None
        swap = i.get("swap") or {}
        return {"model": b.get("model"), "hostname": b.get("hostname"),
                "firmware": (b.get("release") or {}).get("description"), "uptime_s": i.get("uptime"),
                "load": [round(x / 65536, 2) for x in i.get("load", [])],
                "mem_used_pct": max(0, min(100, used_pct)) if used_pct is not None else None,
                "mem_total": mem.get("total"), "mem_avail": avail,
                "swap_used": (swap["total"] - swap["free"]) if swap.get("total") is not None and swap.get("free") is not None else None,
                "read_at": time.time() if i else None}


def _wan6(dump: list[dict]) -> dict:
    """Does the carrier give the router global IPv6? (the only way past carrier NAT for incoming connections)"""
    w6 = [i for i in dump if str(i.get("interface", "")).startswith("wan") and
          (i.get("ipv6-address") or i.get("ipv6-prefix") or str(i.get("interface")) == "wan6")]
    addrs = [a.get("address", "") for i in w6 for a in (i.get("ipv6-address") or []) + (i.get("ipv6-prefix") or [])]
    glob = [a for a in addrs if a[:1] in ("2", "3")]
    return {"interfaces": [i.get("interface") for i in w6], "up": any(i.get("up") for i in w6), "global": bool(glob),
            "prefix": any(i.get("ipv6-prefix") for i in w6)}


def _band(freq) -> str | None:
    if not freq:
        return None
    return "2.4 GHz" if freq < 3000 else "5 GHz" if freq < 5900 else "6 GHz"


# ---- optional "remember me" ----
# Windows: the password is encrypted with DPAPI, so only this Windows user can decrypt it.
# Linux/macOS: there's no DPAPI; the file is readable by your user only (mode 600), like ~/.netrc or an SSH key.
_crypt32 = getattr(getattr(ctypes, "windll", None), "crypt32", None)
_kernel32 = getattr(getattr(ctypes, "windll", None), "kernel32", None)
if _crypt32 and _kernel32:
    import ctypes.wintypes as wt

    class _BLOB(ctypes.Structure):
        _fields_ = [("cbData", wt.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    _PBLOB = ctypes.POINTER(_BLOB)
    _crypt32.CryptProtectData.argtypes = [_PBLOB, wt.LPCWSTR, _PBLOB, ctypes.c_void_p, ctypes.c_void_p, wt.DWORD, _PBLOB]
    _crypt32.CryptProtectData.restype = wt.BOOL
    _crypt32.CryptUnprotectData.argtypes = [_PBLOB, ctypes.c_void_p, _PBLOB, ctypes.c_void_p, ctypes.c_void_p, wt.DWORD, _PBLOB]
    _crypt32.CryptUnprotectData.restype = wt.BOOL
    _kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    _kernel32.LocalFree.restype = ctypes.c_void_p
CREDS_ENCRYPTED = bool(_crypt32 and _kernel32)


def _dpapi(data: bytes, protect: bool) -> bytes:
    buf = ctypes.create_string_buffer(data, len(data))
    inp, out = _BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), _BLOB()
    fn = _crypt32.CryptProtectData if protect else _crypt32.CryptUnprotectData
    if not fn(ctypes.byref(inp), None, None, None, None, 0, ctypes.byref(out)):
        raise OSError("DPAPI failed")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        _kernel32.LocalFree(out.pbData)


def save_credentials(host: str, username: str, password: str):
    if CREDS_ENCRYPTED:
        body = {"host": host, "username": username, "password": base64.b64encode(_dpapi(password.encode(), True)).decode()}
        _CRED_FILE.write_text(json.dumps(body), "utf-8")
        return
    body = {"host": host, "username": username, "protect": "file-600", "password": base64.b64encode(password.encode()).decode()}
    _CRED_FILE.unlink(missing_ok=True)  # created fresh with owner-only permissions, never widened afterwards
    fd = os.open(_CRED_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(json.dumps(body))


def load_credentials() -> tuple[str, str, str] | None:
    try:
        d = json.loads(_CRED_FILE.read_text("utf-8"))
        raw = base64.b64decode(d["password"])
        pw = raw.decode() if d.get("protect") == "file-600" else _dpapi(raw, False).decode()
        return d["host"], d["username"], pw
    except Exception:
        return None


def forget_credentials():
    _CRED_FILE.unlink(missing_ok=True)
