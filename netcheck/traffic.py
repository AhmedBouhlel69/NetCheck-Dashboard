"""Where the traffic goes: a daily rollup of per-device, per-service bytes, with a category for each service.

`dest_hourly` (behavior.py) keeps hour-by-hour detail for 35 days; `traffic_daily` keeps one row per day, device and
service for 400 days, so 30-day views, audits and month-to-month comparisons stay fast and outlive the detail.
`usage_daily` does the same for the per-device download/upload totals in `usage_hourly` (mac 'WAN' = the whole link).

Bytes per service come from the router's connection table. About 90% of traffic is hardware-offloaded after a
connection starts, so per-service numbers are a share of what the WAN counters show, not an exact match.
"""
import time
from datetime import date, datetime, timedelta

KEEP_DAYS = 400

# service name (behavior.SERVICES) -> category
SERVICE_CATEGORY = {
    "YouTube": "Video & music", "Netflix": "Video & music", "TikTok": "Video & music", "Spotify": "Video & music",
    "Instagram": "Social", "Facebook": "Social", "Meta": "Social", "Snapchat": "Social", "X (Twitter)": "Social",
    # Older hourly rows only identify the group. Preserve their categories during rollups.
    "Meta (Facebook, Instagram, WhatsApp)": "Social", "Google (incl. YouTube)": "Google, Apple & Microsoft",
    "WhatsApp": "Messaging & calls", "Telegram": "Messaging & calls", "Discord": "Messaging & calls",
    "Steam": "Gaming", "PlayStation": "Gaming", "Xbox": "Gaming", "Epic Games": "Gaming", "Riot Games": "Gaming",
    "Google": "Google, Apple & Microsoft", "Apple": "Google, Apple & Microsoft",
    "Microsoft": "Google, Apple & Microsoft", "Samsung": "Phone makers' clouds", "Xiaomi": "Phone makers' clouds",
    "Huawei / Honor": "Phone makers' clouds", "Amazon": "Shopping & Amazon",
    "Amazon CloudFront (CDN, many apps)": "Content networks (many apps)", "Amazon Web Services (many apps)": "Content networks (many apps)",
    "Akamai (CDN, many apps)": "Content networks (many apps)", "Fastly (CDN, many apps)": "Content networks (many apps)",
    "Edgio (CDN, many apps)": "Content networks (many apps)", "Cloudflare": "Content networks (many apps)",
    "VPN provider": "VPN & privacy", "iCloud Private Relay": "VPN & privacy", "Tuya (smart home)": "Smart home",
}
# port kind (behavior.PORTS) -> category, for traffic without a known service name
KIND_CATEGORY = {
    "voice / video calls": "Messaging & calls", "voice / video calls (Google)": "Messaging & calls", "Zoom": "Messaging & calls",
    "chat (XMPP / WhatsApp)": "Messaging & calls", "Google push messages": "Phone & system services",
    "Apple push messages": "Phone & system services", "live streaming (RTMP)": "Video & music",
    "Steam games": "Gaming", "Xbox Live": "Gaming", "PlayStation Network": "Gaming",
    "VPN (OpenVPN)": "VPN & privacy", "VPN (WireGuard)": "VPN & privacy", "VPN (IPsec)": "VPN & privacy",
    "VPN (PPTP)": "VPN & privacy", "VPN (L2TP)": "VPN & privacy", "Tor": "VPN & privacy", "encrypted DNS": "VPN & privacy",
    "BitTorrent": "File sharing", "DNS lookups": "Network basics", "clock sync (NTP)": "Network basics", "ping (ICMP)": "Network basics",
    "IoT messaging (MQTT)": "Smart home",
}
CATEGORIES = ["Video & music", "Social", "Messaging & calls", "Gaming", "Google, Apple & Microsoft", "Phone makers' clouds",
              "Shopping & Amazon", "Content networks (many apps)", "Other websites & apps", "VPN & privacy", "Smart home",
              "Phone & system services", "File sharing", "E-mail", "Remote access", "Network basics", "Other"]


def category_of(service: str, kind: str) -> str:
    if service in SERVICE_CATEGORY:
        return SERVICE_CATEGORY[service]
    if kind in KIND_CATEGORY:
        return KIND_CATEGORY[kind]
    if "e-mail" in kind:
        return "E-mail"
    if kind.startswith("remote") or "SSH" in kind or "RDP" in kind or "SMB" in kind or "Telnet" in kind:
        return "Remote access"
    if kind.startswith("web") or not service.startswith("unnamed servers"):
        return "Other websites & apps"  # a named site that isn't in the service list, or unnamed web traffic
    return "Other"


class Traffic:
    def __init__(self, db, lock):
        self.db, self.lock = db, lock   # behavior.py's connection: it owns dest_hourly
        with self.lock:
            self.db.executescript("""
            CREATE TABLE IF NOT EXISTS traffic_daily (day TEXT, mac TEXT, service TEXT, kind TEXT, category TEXT,
                bytes INTEGER, conns INTEGER, PRIMARY KEY (day, mac, service, kind));
            CREATE INDEX IF NOT EXISTS idx_traffic_day ON traffic_daily(day);
            CREATE TABLE IF NOT EXISTS usage_daily (day TEXT, mac TEXT, down INTEGER, up INTEGER, PRIMARY KEY (day, mac));
            CREATE INDEX IF NOT EXISTS idx_usage_day ON usage_daily(day);
            """)
            self.db.commit()

    def rollup(self, full: bool = False) -> int:
        """Rebuild the daily rows from the hourly tables: everything on the first run, then yesterday and today."""
        with self.lock:
            have = self.db.execute("SELECT MAX(day) FROM traffic_daily").fetchone()[0]
            first = self.db.execute("SELECT MIN(hour) FROM dest_hourly").fetchone()[0]
        if full or not have:
            start = (first or datetime.now().strftime("%Y-%m-%d %H"))[:10]
        else:
            start = (date.fromisoformat(have) - timedelta(days=1)).isoformat()
        with self.lock:
            rows = self.db.execute("SELECT substr(hour, 1, 10) d, mac, service, kind, SUM(bytes), SUM(conns) FROM dest_hourly "
                                   "WHERE hour >= ? GROUP BY d, mac, service, kind", (start + " 00",)).fetchall()
            self.db.execute("DELETE FROM traffic_daily WHERE day >= ?", (start,))
            self.db.executemany("INSERT INTO traffic_daily VALUES (?,?,?,?,?,?,?)",
                                [(d, mac, svc, kind, category_of(svc, kind), b or 0, c or 0) for d, mac, svc, kind, b, c in rows])
            ustart = start if have else "0000"
            self.db.execute("DELETE FROM usage_daily WHERE day >= ?", (ustart,))
            self.db.execute("INSERT INTO usage_daily SELECT substr(hour, 1, 10) d, mac, SUM(down), SUM(up) FROM usage_hourly "
                            "WHERE hour >= ? GROUP BY d, mac", (ustart + " 00",))
            cut = (date.today() - timedelta(days=KEEP_DAYS)).isoformat()
            self.db.execute("DELETE FROM traffic_daily WHERE day < ?", (cut,))
            self.db.execute("DELETE FROM usage_daily WHERE day < ?", (cut,))
            self.db.commit()
        return len(rows)

    def report(self, days: int = 30, names: dict | None = None, mac: str | None = None) -> dict:
        """Totals by category, service and device, and a daily series by category, for the last `days` days."""
        names = names or {}
        d0 = (date.today() - timedelta(days=days - 1)).isoformat()
        prev0 = (date.today() - timedelta(days=2 * days - 1)).isoformat()
        f, args = ("AND mac = ?", [mac]) if mac else ("", [])
        with self.lock:
            rows = self.db.execute(f"SELECT day, mac, service, category, bytes FROM traffic_daily WHERE day >= ? {f}", [prev0, *args]).fetchall()
            wan = self.db.execute("SELECT day, down, up FROM usage_daily WHERE mac = 'WAN' AND day >= ? ORDER BY day", (d0,)).fetchall()
            first = self.db.execute("SELECT MIN(day) FROM traffic_daily").fetchone()[0]
        cur = [r for r in rows if r[0] >= d0]
        prev = [r for r in rows if r[0] < d0]

        def group(rs, idx):
            out = {}
            for r in rs:
                out[r[idx]] = out.get(r[idx], 0) + (r[4] or 0)
            return out
        total = sum(r[4] or 0 for r in cur) or 1
        prev_ok = bool(first) and first <= prev0  # the previous period was fully recorded
        pc, ps, pd = group(prev, 3), group(prev, 2), group(prev, 1)

        def ranked(g, pg, key, label=lambda k: k, n=None):
            items = sorted(g.items(), key=lambda kv: -kv[1])[:n]
            return [{key: k, "label": label(k), "bytes": b, "share": b / total,
                     "prev_bytes": pg.get(k, 0) if prev_ok else None} for k, b in items]
        svc_cat = {}
        for r in cur:
            svc_cat.setdefault(r[2], r[3])
        by_service = ranked(group(cur, 2), ps, "service", n=40)
        for s in by_service:
            s["category"] = svc_cat.get(s["service"])
        daily = {}
        for r in cur:
            dd = daily.setdefault(r[0], {"day": r[0], "total": 0, "by_category": {}})
            dd["total"] += r[4] or 0
            dd["by_category"][r[3]] = dd["by_category"].get(r[3], 0) + (r[4] or 0)
        wan_by = {d: (dn or 0) + (up or 0) for d, dn, up in wan}
        series = []
        for i in range(days):
            day = (date.today() - timedelta(days=days - 1 - i)).isoformat()
            dd = daily.get(day, {"day": day, "total": 0, "by_category": {}})
            dd["wan_bytes"] = wan_by.get(day)
            series.append(dd)
        wan_total = sum(v for v in wan_by.values())
        # coverage only over days that have both: per-service tracking may have started later than the WAN counters
        both = [d for d in series if d["total"] and d["wan_bytes"]]
        covered = (sum(d["total"] for d in both) / sum(d["wan_bytes"] for d in both)) if both else None
        pairs = {}
        for r in cur:  # service x device, for the flow view
            pairs[(r[2], r[1])] = pairs.get((r[2], r[1]), 0) + (r[4] or 0)
        since_ts = datetime.combine(date.fromisoformat(d0), datetime.min.time()).timestamp()
        with self.lock:
            fresh = self.db.execute(f"SELECT mac, service, first FROM svc_seen WHERE first >= ? {f} ORDER BY first DESC LIMIT 60",
                                    [since_ts, *args]).fetchall()
            oldest = self.db.execute("SELECT MIN(first) FROM svc_seen").fetchone()[0]
        # services seen in the first day of tracking are "new" only because tracking started: leave them out
        fresh = [r for r in fresh if not r[1].startswith("unnamed") and (oldest is None or r[2] > oldest + 86400)]
        return {
            "days": days, "from": d0, "to": date.today().isoformat(), "generated": time.time(),
            "total_bytes": sum(r[4] or 0 for r in cur), "wan_bytes": wan_total,
            "coverage": covered,
            "prev_total_bytes": sum(r[4] or 0 for r in prev) if prev_ok else None,
            "by_category": ranked(group(cur, 3), pc, "category"),
            "by_service": by_service,
            "by_device": ranked(group(cur, 1), pd, "mac", label=lambda m: names.get(m) or m, n=40),
            "daily": series,
            "pairs": [{"service": s, "mac": m, "bytes": b} for (s, m), b in sorted(pairs.items(), key=lambda kv: -kv[1])[:200]],
            "new_services": [{"mac": m, "label": names.get(m) or m, "service": s, "first": t} for m, s, t in fresh],
            "history_from": first,
        }
