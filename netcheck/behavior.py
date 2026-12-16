"""What each device does: when it's online, which internet services it talks to, and behavior worth a look.

Everything comes from what NetCheck already reads from the router:
- presence: a device counts as online while it has connections in the router's connection table (phones keep a
  push connection open even while asleep) or answered the last LAN scan. It goes offline after 10 quiet minutes.
- services: every connection in the table has a remote address. The router's own resolver turns those into
  names (reverse DNS), and the names are grouped into services (Google, Netflix, Meta...).
  NetCheck never sees what's inside a connection, only who it's with, the port and the bytes.
"""
import ipaddress
import re
import sqlite3
import threading
import time
from datetime import datetime

from .usage import DB, open_db

OFFLINE_AFTER_S = 600       # quiet this long = offline (one session ends)
RDNS_TTL_S = 7 * 86400
RDNS_FAIL_TTL_S = 86400
FLUSH_AFTER_S = 90          # wait this long for a name before filing bytes under the port's kind
KEEP_DAYS = 35

# reverse-DNS suffix -> service. First match wins, so specific names come before the CDNs they run on.
SERVICES = [
    (("googlevideo.com", "youtube.com", "ytimg.com", "youtu.be", "youtube-nocookie.com", "youtubekids.com",
      "youtubeeducation.com", "youtubecdn.com", "yt.be", "youtube.googleapis.com", "youtubei.googleapis.com",
      "youtube.l.google.com", "ytimg.l.google.com", "yt3.ggpht.com", "yt3.googleusercontent.com"), "YouTube"),
    (("1e100.net", "google.com", "googleusercontent.com", "gstatic.com", "googleapis.com", "dns.google"), "Google"),
    (("whatsapp.net", "whatsapp.com", "whatsapp.biz", "wa.me"), "WhatsApp"),
    (("cdninstagram.com", "instagram.com", "instagr.am", "ig.me"), "Instagram"),
    (("facebook.com", "facebook.net", "fb.com", "fb.me", "fbsbx.com"), "Facebook"),
    (("fbcdn.net", "tfbnw.net", "meta.com", "meta.net"), "Meta"),
    (("nflxvideo.net", "nflxso.net", "netflix.com", "nflximg.net"), "Netflix"),
    (("tiktokcdn.com", "tiktokv.com", "byteoversea.com", "ibytedtos.com", "bytedance.com", "tiktokcdn-us.com"), "TikTok"),
    (("snapchat.com", "sc-cdn.net", "snapads.com"), "Snapchat"),
    (("twimg.com", "twitter.com", "x.com"), "X (Twitter)"),
    (("spotify.com", "scdn.co", "spotifycdn.com"), "Spotify"),
    (("discord.gg", "discord.com", "discord.media"), "Discord"),
    (("telegram.org",), "Telegram"),
    (("steamcontent.com", "steamserver.net", "valve.net", "steampowered.com"), "Steam"),
    (("playstation.net", "playstation.com", "sonyentertainmentnetwork.com"), "PlayStation"),
    (("xboxlive.com", "xbox.com"), "Xbox"),
    (("epicgames.com", "fortnite.com"), "Epic Games"),
    (("riotgames.com",), "Riot Games"),
    (("mask.icloud.com", "mask-h2.icloud.com"), "iCloud Private Relay"),
    (("apple.com", "icloud.com", "aaplimg.com", "apple-dns.net", "mzstatic.com", "cdn-apple.com"), "Apple"),
    (("xiaomi.com", "mi.com", "miui.com", "xiaomi.net"), "Xiaomi"),
    (("samsung.com", "samsungcloud.com", "samsungosp.com", "samsungqbe.com"), "Samsung"),
    (("hicloud.com", "huawei.com", "dbankcloud.com", "hihonor.com"), "Huawei / Honor"),
    (("tuya.com", "tuyaeu.com", "tuyaus.com"), "Tuya (smart home)"),
    (("microsoft.com", "msedge.net", "windows.com", "windows.net", "live.com", "office.com", "office.net",
      "windowsupdate.com", "skype.com", "msn.com", "bing.com", "azureedge.net", "trafficmanager.net"), "Microsoft"),
    (("amazon.com", "a2z.com", "amazonvideo.com", "aiv-cdn.net", "media-amazon.com"), "Amazon"),
    (("cloudfront.net",), "Amazon CloudFront (CDN, many apps)"),
    (("amazonaws.com",), "Amazon Web Services (many apps)"),
    (("akamaitechnologies.com", "akamaiedge.net", "akamai.net", "akamaihd.net", "akamaized.net"), "Akamai (CDN, many apps)"),
    (("fastly.net", "fastlylb.net"), "Fastly (CDN, many apps)"),
    (("edgecastcdn.net", "edgio.net"), "Edgio (CDN, many apps)"),
    (("one.one.one.one", "cloudflare.com", "cloudflare.net", "cloudflare-dns.com"), "Cloudflare"),
    (("nordvpn.com", "expressvpn.com", "protonvpn.net", "surfshark.com", "privateinternetaccess.com", "mullvad.net"), "VPN provider"),
]
_SECOND_LEVEL = {"co", "com", "net", "org", "gov", "edu", "ac", "ne", "or"}

# (proto, port or (lo, hi)) -> kind of traffic. Checked in order.
PORTS = [
    ("tcp", 443, "web (HTTPS)"), ("udp", 443, "web (QUIC)"), ("tcp", 80, "web (plain HTTP)"),
    (None, 53, "DNS lookups"), ("tcp", 853, "encrypted DNS"), ("udp", 123, "clock sync (NTP)"),
    ("tcp", 5228, "Google push messages"), ("tcp", 5223, "Apple push messages"), ("tcp", 5222, "chat (XMPP / WhatsApp)"),
    ("udp", (3478, 3481), "voice / video calls"), ("udp", (19302, 19309), "voice / video calls (Google)"),
    (None, (8801, 8810), "Zoom"), ("tcp", 1935, "live streaming (RTMP)"),
    (None, (27000, 27050), "Steam games"), (None, 3074, "Xbox Live"), (None, (9293, 9308), "PlayStation Network"),
    ("udp", 1194, "VPN (OpenVPN)"), ("tcp", 1194, "VPN (OpenVPN)"), ("udp", 51820, "VPN (WireGuard)"),
    ("udp", 500, "VPN (IPsec)"), ("udp", 4500, "VPN (IPsec)"), ("tcp", 1723, "VPN (PPTP)"), ("udp", 1701, "VPN (L2TP)"),
    (None, (9001, 9001), "Tor"), (None, 9030, "Tor"), (None, 9050, "Tor"),
    (None, (6881, 6889), "BitTorrent"), ("tcp", 25, "sending e-mail (SMTP)"), ("tcp", 587, "sending e-mail"),
    ("tcp", 465, "sending e-mail"), ("tcp", 993, "e-mail (IMAP)"), ("tcp", 995, "e-mail (POP3)"),
    ("tcp", 22, "remote login (SSH)"), ("tcp", 23, "remote login (Telnet, unencrypted)"), ("tcp", 2323, "Telnet (IoT malware port)"),
    ("tcp", 3389, "remote desktop (RDP)"), ("tcp", 445, "Windows file sharing (SMB)"), ("tcp", 6667, "IRC chat"),
    ("tcp", 1883, "IoT messaging (MQTT)"), ("tcp", 8883, "IoT messaging (MQTT)"),
]
# kinds that deserve a flag, with the reason shown to you
RISKY = {
    "remote login (Telnet, unencrypted)": "Telnet to the internet is unencrypted and a classic sign of infected cameras and IoT gadgets.",
    "Telnet (IoT malware port)": "Port 2323 is used almost only by IoT malware that spreads over Telnet.",
    "Windows file sharing (SMB)": "Windows file sharing should never go to the internet; worms spread this way.",
    "IRC chat": "IRC is rare today and old botnets use it to take orders.",
    "sending e-mail (SMTP)": "Sending mail straight to port 25 is what spam bots do; normal mail apps use 587 or 465.",
    "Tor": "Tor hides where traffic goes. Fine if it's yours; worth knowing if it isn't.",
    "BitTorrent": "File sharing (torrents) can use a lot of data.",
}
VPN_KINDS = {"VPN (OpenVPN)", "VPN (WireGuard)", "VPN (IPsec)", "VPN (PPTP)", "VPN (L2TP)"}


def port_kind(proto: str | None, port) -> str:
    try:
        p = int(port)
    except (TypeError, ValueError):
        return {"icmp": "ping (ICMP)", "igmp": "multicast (IGMP)"}.get(proto or "", proto or "other")
    for pr, ps, kind in PORTS:
        if pr and pr != proto:
            continue
        if (isinstance(ps, tuple) and ps[0] <= p <= ps[1]) or ps == p:
            return kind
    return f"{proto or 'other'} port {p}"


# Some reverse names identify a product in the host label of a shared domain.
# Only inspect labels under the matching provider, never unrelated domains.
_META_PRODUCT = re.compile(r"(?:^|[.-])(whatsapp|wa|instagram|ig|facebook|fblite)(?=[.-]|$)")
_META_LABELS = {"whatsapp": "WhatsApp", "wa": "WhatsApp", "instagram": "Instagram", "ig": "Instagram",
                "facebook": "Facebook", "fblite": "Facebook"}
_YOUTUBE_PRODUCT = re.compile(r"(?:^|[.-])(?:youtubei?|googlevideo|ytimg)(?=[.-]|$)")


def service_for(name: str | None) -> str | None:
    """Reverse-DNS name -> service, or the name's own domain when it isn't a known one."""
    if not name:
        return None
    n = name.strip().lower().rstrip(".")
    if not n:
        return None
    for suffixes, svc in SERVICES:
        for suffix in suffixes:
            if n == suffix:
                return svc
            if not n.endswith("." + suffix):
                continue
            host = n[:-(len(suffix) + 1)]
            if svc == "Google" and _YOUTUBE_PRODUCT.search(host):
                return "YouTube"
            if svc in ("Facebook", "Meta"):
                product = _META_PRODUCT.search(host)
                if product:
                    return _META_LABELS[product[1]]
                if host.startswith(("edge-", "edgeray-")):
                    return "Meta"
            return svc
    parts = n.split(".")
    if len(parts) >= 3 and parts[-2] in _SECOND_LEVEL and len(parts[-1]) == 2:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:]) if len(parts) >= 2 else n


_IPV4 = re.compile(r"^\d+\.\d+\.\d+\.\d+$")

# Address blocks that belong to one company (published by them / in their routing announcements). Used when an
# address has no reverse-DNS name: Apple and Cloudflare, for example, publish almost none.
_RANGES = {
    "Apple": ["17.0.0.0/8"],
    "Google": ["142.250.0.0/15", "172.217.0.0/16", "216.58.192.0/19", "74.125.0.0/16", "173.194.0.0/16",
               "209.85.128.0/17", "108.177.0.0/17", "64.233.160.0/19", "34.64.0.0/10", "35.184.0.0/13"],
    "Meta": ["157.240.0.0/16", "31.13.24.0/21", "31.13.64.0/18", "179.60.192.0/22",
             "129.134.0.0/16", "185.60.216.0/22", "102.132.96.0/20", "163.70.128.0/17"],
    "Cloudflare": ["104.16.0.0/13", "104.24.0.0/14", "172.64.0.0/13", "162.158.0.0/15", "188.114.96.0/20",
                   "141.101.64.0/18", "108.162.192.0/18", "173.245.48.0/20", "198.41.128.0/17", "1.1.1.0/24", "1.0.0.0/24"],
    "Netflix": ["45.57.0.0/17", "198.38.96.0/19", "108.175.32.0/20", "23.246.0.0/18", "37.77.184.0/21",
                "64.120.128.0/17", "69.53.224.0/19", "192.173.64.0/18"],
    "Microsoft": ["13.64.0.0/11", "13.104.0.0/14", "20.0.0.0/8", "40.64.0.0/10", "52.96.0.0/12", "204.79.197.0/24"],
}
_NETS = [(ipaddress.ip_network(n), svc) for svc, nets in _RANGES.items() for n in nets]


def service_for_ip(ip: str) -> str | None:
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return None
    return next((svc for net, svc in _NETS if a.version == net.version and a in net), None)


def is_local_only(ip: str) -> bool:
    """Multicast and broadcast (mDNS, SSDP, IGMP...) never leave your home network."""
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return a.is_multicast or a.is_link_local or ip == "255.255.255.255"


def _hour(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H")


class Behavior:
    def __init__(self, path=DB):
        self.db = open_db(path)
        self.lock = threading.Lock()
        self._mem_lock = threading.Lock()
        with self.lock:
            self.db.executescript("""
            CREATE TABLE IF NOT EXISTS presence (mac TEXT, start REAL, last REAL, open INTEGER, PRIMARY KEY (mac, start));
            CREATE TABLE IF NOT EXISTS dest_hourly (mac TEXT, hour TEXT, service TEXT, kind TEXT, bytes INTEGER,
                conns INTEGER, PRIMARY KEY (mac, hour, service, kind));
            CREATE TABLE IF NOT EXISTS svc_seen (mac TEXT, service TEXT, first REAL, PRIMARY KEY (mac, service));
            CREATE TABLE IF NOT EXISTS rdns (ip TEXT PRIMARY KEY, name TEXT, at REAL);
            CREATE INDEX IF NOT EXISTS idx_presence_open ON presence(open);
            CREATE INDEX IF NOT EXISTS idx_presence_last ON presence(last);
            CREATE INDEX IF NOT EXISTS idx_dest_hour ON dest_hourly(hour);
            """)
            # Sessions still open when NetCheck stopped: a short restart continues them; after a longer stop they
            # end at the last time the device was seen.
            self.open: dict[str, dict] = {}     # mac -> {"start", "last", "saved"}
            now = time.time()
            for mac, start, last in self.db.execute("SELECT mac, start, last FROM presence WHERE open = 1").fetchall():
                if now - last < OFFLINE_AFTER_S and mac not in self.open:
                    self.open[mac] = {"start": start, "last": last, "saved": last}
                else:
                    self.db.execute("UPDATE presence SET open = 0 WHERE mac = ? AND start = ?", (mac, start))
            self.db.commit()
            self._names = {ip: (n, at) for ip, n, at in self.db.execute("SELECT ip, name, at FROM rdns")}
        self.on_change = None                    # callback(event "online"|"offline", mac, session)
        self.live: dict[str, list[dict]] = {}    # mac -> current connections (from the last table read)
        self.live_at = None
        self._seen_conn: dict[tuple, float] = {} # connection key -> first seen (counts new connections)
        self._pending: dict[tuple, list] = {}    # (mac, hour, ip, kind) -> [bytes, conns, first_at]
        self._want_names: set[str] = set()
        self.flags_cache: dict[str, list[dict]] = {}
        self._pruned = 0.0

    # ---------- presence ----------
    def update_presence(self, online: set[str], now: float):
        inserts, updates, events = [], [], []
        with self._mem_lock:
            for mac in online:
                s = self.open.get(mac)
                if s is None:
                    s = self.open[mac] = {"start": now, "last": now, "saved": now}
                    inserts.append((mac, now, now))
                    events.append(("online", mac, dict(s)))
                    continue
                s["last"] = now
                if now - s["saved"] > 60:
                    s["saved"] = now
                    updates.append((now, 1, mac, s["start"]))
            for mac, s in list(self.open.items()):
                if mac not in online and now - s["last"] >= OFFLINE_AFTER_S:
                    del self.open[mac]
                    updates.append((s["last"], 0, mac, s["start"]))
                    events.append(("offline", mac, dict(s)))
        if inserts or updates:
            with self.lock:
                if inserts:
                    self.db.executemany("INSERT OR REPLACE INTO presence VALUES (?,?,?,1)", inserts)
                if updates:
                    self.db.executemany("UPDATE presence SET last = ?, open = ? WHERE mac = ? AND start = ?", updates)
                self.db.commit()
        if self.on_change:
            for ev, mac, sess in events:
                self.on_change(ev, mac, sess)

    def online_since(self, mac: str) -> float | None:
        with self._mem_lock:
            s = self.open.get(mac)
            return s["start"] if s else None

    def last_seen(self) -> dict[str, float]:
        with self.lock:
            out = dict(self.db.execute("SELECT mac, MAX(last) FROM presence GROUP BY mac"))
        with self._mem_lock:
            out.update({m: s["last"] for m, s in self.open.items()})
        return out

    def sessions(self, mac: str, since: float) -> list[dict]:
        with self.lock:
            rows = self.db.execute("SELECT start, last, open FROM presence WHERE mac = ? AND last >= ? ORDER BY start",
                                   (mac, since)).fetchall()
        out = [{"start": a, "end": b, "open": bool(o)} for a, b, o in rows]
        with self._mem_lock:
            cur = self.open.get(mac)
            last = cur["last"] if cur else None
        if last is not None and out:
            out[-1].update(end=last, open=True)
        return out

    # ---------- names ----------
    def _name_of_locked(self, ip: str, now: float) -> str | None:
        hit = self._names.get(ip)
        if hit is None or now - hit[1] > (RDNS_TTL_S if hit[0] else RDNS_FAIL_TTL_S):
            if _IPV4.match(ip):
                self._want_names.add(ip)
            return (hit[0] or None) if hit else None
        return hit[0] or None

    def name_of(self, ip: str) -> str | None:
        with self._mem_lock:
            return self._name_of_locked(ip, time.time())

    def resolve_pending(self, router, batch: int = 40) -> int:
        """Ask the router's resolver for names of addresses seen recently (one call, a few seconds at most)."""
        with self._mem_lock:
            ips = list(self._want_names)[:batch]
        if not ips:
            return 0
        try:
            res = router.call("network.rrdns", "lookup", {"addrs": ips, "timeout": 2500, "limit": batch}, _timeout=8) or {}
        except Exception:
            return 0
        now = time.time()
        rows = [(ip, res.get(ip) or "", now) for ip in ips]
        with self._mem_lock:
            for ip, name, t in rows:
                self._names[ip] = (name, t)
                self._want_names.discard(ip)
        with self.lock:
            self.db.executemany("INSERT OR REPLACE INTO rdns VALUES (?,?,?)", rows)
            self.db.commit()
        return len(ips)

    # ---------- connections ----------
    def feed(self, entries: list[dict] | None, growth: dict[tuple, int], ip_to_mac: dict[str, str],
             lan_prefix: str, now: float):
        """One connection-table read. growth = bytes each connection carried since the last read (from UsageTracker)."""
        if entries is None:
            return
        live: dict[str, list[dict]] = {}
        seen_keys = set()
        hr = _hour(now)
        with self._mem_lock:
            for e in entries:
                src, dst = e.get("src", ""), e.get("dst", "")
                s_lan, d_lan = src.startswith(lan_prefix), dst.startswith(lan_prefix)
                if s_lan == d_lan:
                    continue
                lan_ip, remote = (src, dst) if s_lan else (dst, src)
                mac = ip_to_mac.get(lan_ip)
                if not mac or is_local_only(remote):
                    continue
                proto = e.get("layer4")
                port = e.get("dport") if s_lan else e.get("sport")
                key = (e.get("layer3"), proto, src, e.get("sport"), dst, e.get("dport"), e.get("id"))
                seen_keys.add(key)
                is_new = key not in self._seen_conn
                if is_new:
                    self._seen_conn[key] = now
                kind = port_kind(proto, port)
                b = growth.get(key, 0)
                name = self._name_of_locked(remote, now)
                live.setdefault(mac, []).append({"remote": remote, "name": name, "service": service_for(name) or service_for_ip(remote), "port": port,
                                                 "proto": proto, "kind": kind, "bytes": int(e.get("bytes") or 0),
                                                 "since": self._seen_conn[key], "outbound": s_lan})
                if b or is_new:
                    p = self._pending.setdefault((mac, hr, remote, kind), [0, 0, now])
                    p[0] += b
                    p[1] += int(is_new)
            self._seen_conn = {k: t for k, t in self._seen_conn.items() if k in seen_keys}
            for mac in live:
                live[mac].sort(key=lambda c: -c["bytes"])
            self.live, self.live_at = live, now
        self.flush(now)

    def flush(self, now: float, force: bool = False):
        """File pending bytes under their service once the address has a name (or after FLUSH_AFTER_S without one)."""
        rows, firsts = {}, {}
        with self._mem_lock:
            for k, (b, c, at) in list(self._pending.items()):
                mac, hour, ip, kind = k
                known = service_for(self._name_of_locked(ip, now)) or service_for_ip(ip)
                if not known and not force and now - at < FLUSH_AFTER_S and ip in self._want_names:
                    continue
                svc = known or f"unnamed servers ({kind})"
                r = rows.setdefault((mac, hour, svc, kind), [0, 0])
                r[0] += b
                r[1] += c
                if known:
                    firsts.setdefault((mac, svc), now)
                del self._pending[k]
        if not rows:
            return
        with self.lock:
            self.db.executemany(
                """INSERT INTO dest_hourly VALUES (?,?,?,?,?,?) ON CONFLICT(mac, hour, service, kind)
                   DO UPDATE SET bytes = bytes + excluded.bytes, conns = conns + excluded.conns""",
                [(mac, hour, svc, kind, b, c) for (mac, hour, svc, kind), (b, c) in rows.items()],
            )
            if firsts:
                self.db.executemany("INSERT OR IGNORE INTO svc_seen VALUES (?,?,?)",
                                    [(mac, svc, t) for (mac, svc), t in firsts.items()])
            if now - self._pruned > 3600:
                self._pruned = now
                cut = time.time() - KEEP_DAYS * 86400
                self.db.execute("DELETE FROM dest_hourly WHERE hour < ?", (_hour(cut),))
                self.db.execute("DELETE FROM presence WHERE last < ?", (cut,))
            self.db.commit()

    # ---------- reading ----------
    def services(self, mac: str, since: float, limit: int = 25) -> list[dict]:
        with self.lock:
            rows = self.db.execute("""SELECT service, kind, SUM(bytes), SUM(conns), MIN(hour), MAX(hour)
                FROM dest_hourly WHERE mac = ? AND hour >= ? GROUP BY service, kind""",
                                   (mac, _hour(since))).fetchall()
            first = dict(self.db.execute("SELECT service, first FROM svc_seen WHERE mac = ?", (mac,)))
            oldest = self.db.execute("SELECT MIN(first) FROM svc_seen WHERE mac = ?", (mac,)).fetchone()[0]
        grouped: dict[str, dict] = {}
        for s, k, b, c, h0, h1 in rows:
            g = grouped.get(s)
            if g is None:
                grouped[s] = {"service": s, "bytes": b or 0, "conns": c or 0, "kinds": {k} if k else set(),
                              "first_hour": h0, "last_hour": h1}
            else:
                g["bytes"] += b or 0
                g["conns"] += c or 0
                if k:
                    g["kinds"].add(k)
                if h0 < g["first_hour"]:
                    g["first_hour"] = h0
                if h1 > g["last_hour"]:
                    g["last_hour"] = h1
        today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        established = oldest is not None and oldest < today - 86400  # a day of history: "new" means something
        ranked = sorted(grouped.values(), key=lambda g: (-g["bytes"], -g["conns"]))[:limit]
        return [{**g, "kinds": sorted(g["kinds"]), "new": bool(established and first.get(g["service"], 0) >= today)}
                for g in ranked]

    def service_hours(self, mac: str, since: float) -> list[dict]:
        with self.lock:
            rows = self.db.execute("SELECT hour, service, SUM(bytes) FROM dest_hourly WHERE mac = ? AND hour >= ? "
                                   "GROUP BY hour, service", (mac, _hour(since))).fetchall()
        return [{"hour": h, "service": s, "bytes": b} for h, s, b in rows]

    def kinds_today(self, mac: str) -> dict[str, int]:
        today = datetime.now().strftime("%Y-%m-%d")
        with self.lock:
            return dict(self.db.execute("SELECT kind, SUM(conns) FROM dest_hourly WHERE mac = ? AND hour LIKE ? GROUP BY kind",
                                        (mac, today + "%")))

    def flags(self, mac: str, usage_rows: list[tuple] | None = None, dev_type: str | None = None) -> list[dict]:
        """Behavior worth a look, each with its reason. usage_rows = (hour, bytes) for the last 15 days."""
        out = []
        live = self.live.get(mac, [])
        kinds = {c["kind"] for c in live} | set(self.kinds_today(mac))
        for k in sorted(kinds):
            if k in RISKY:
                out.append({"id": "port:" + k, "level": "warning" if k not in ("BitTorrent", "Tor") else "info",
                            "label": k, "why": RISKY[k]})
        vpn = sorted(k for k in kinds if k in VPN_KINDS) + sorted({c["service"] for c in live if c["service"] in
                                                                   ("VPN provider", "iCloud Private Relay")})
        if vpn:
            out.append({"id": "vpn", "level": "info", "label": "Uses a VPN or relay",
                        "why": f"Seen: {', '.join(dict.fromkeys(vpn))}. NetCheck then only sees the VPN server, not the sites behind it."})
        remotes = {c["remote"] for c in live}
        iot = dev_type and any(w in dev_type for w in ("IoT", "Camera", "Printer", "TV", "Smart"))
        if len(remotes) > (40 if iot else 150):
            out.append({"id": "fanout", "level": "warning", "label": f"Talking to {len(remotes)} addresses at once",
                        "why": "Far more than normal" + (" for this kind of device" if iot else "") +
                               ": typical of peer-to-peer apps, and also of malware scanning the internet."})
        if usage_rows:
            by_day: dict[str, set[int]] = {}
            for hour, b in usage_rows:
                if (b or 0) > 1_000_000:
                    by_day.setdefault(hour[:10], set()).add(int(hour[11:13]))
            today = datetime.now().strftime("%Y-%m-%d")
            past = {d: hs for d, hs in by_day.items() if d < today}
            if len(past) >= 5:
                usual = set().union(*past.values())
                odd = sorted(h for h in by_day.get(today, set()) if h not in usual)
                if odd:
                    out.append({"id": "hours", "level": "info",
                                "label": "Active at an unusual hour" + ("s" if len(odd) > 1 else ""),
                                "why": f"Used data today at {', '.join(f'{h:02d}:00' for h in odd)}, an hour it was never "
                                       f"busy in the previous {len(past)} days with data."})
        new = [s["service"] for s in self.services(mac, time.time() - 86400, 60) if s["new"] and not s["service"].startswith("unnamed")]
        if new:
            out.append({"id": "new_services", "level": "info", "label": f"{len(new)} new service{'s' if len(new) > 1 else ''} today",
                        "why": "First time NetCheck saw it talk to: " + ", ".join(new[:8]) + ("…" if len(new) > 8 else "") + "."})
        self.flags_cache[mac] = out
        return out
