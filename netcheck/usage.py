"""Turns the router's raw byte counters into per-device usage history (SQLite)."""
import sqlite3
import threading
import time
from datetime import datetime

from .identify import DATA_DIR

DB = DATA_DIR / "netcheck.db"


def open_db(path=DB) -> sqlite3.Connection:
    """Open SQLite in WAL mode with a generous busy timeout so our background threads never collide."""
    con = sqlite3.connect(path, check_same_thread=False, timeout=15)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA busy_timeout=15000")
    con.execute("PRAGMA synchronous=NORMAL")
    return con


class UsageTracker:
    def __init__(self, path=DB):
        self.db = open_db(path)
        self.lock = threading.Lock()
        with self.lock:
            self.db.executescript("""
            CREATE TABLE IF NOT EXISTS usage_hourly (mac TEXT, hour TEXT, down INTEGER, up INTEGER,
                PRIMARY KEY (mac, hour));
            CREATE TABLE IF NOT EXISTS names (mac TEXT PRIMARY KEY, name TEXT);
            CREATE TABLE IF NOT EXISTS seen (mac TEXT PRIMARY KEY, first REAL, last REAL, ip TEXT,
                hostname TEXT, vendor TEXT, type TEXT);
            CREATE INDEX IF NOT EXISTS idx_usage_hour ON usage_hourly(hour);
            """)
        self.counters: dict[str, tuple[float, int, int]] = {}  # mac -> (t, down, up) last raw counter
        self.ct_prev: dict[tuple, tuple[int, float]] = {}
        self.ct_ready = False
        self.live: dict[str, dict] = {}  # mac -> {down_bps, up_bps, source, active_conns}
        self.last_growth: dict[tuple, int] = {}

    # ---------- feeding ----------
    def _add(self, mac: str, down: int, up: int, now: float):
        self._add_many([(mac, down, up)], now)

    def _add_many(self, rows: list[tuple[str, int, int]], now: float):
        rows = [(m, int(d), int(u)) for m, d, u in rows if d > 0 or u > 0]
        if not rows:
            return
        hour = datetime.fromtimestamp(now).strftime("%Y-%m-%d %H")
        with self.lock:
            self.db.executemany("""INSERT INTO usage_hourly VALUES (?,?,?,?)
                ON CONFLICT(mac,hour) DO UPDATE SET down=down+excluded.down, up=up+excluded.up""",
                                [(m, hour, d, u) for m, d, u in rows])
            self.db.commit()

    def feed_wifi(self, clients: list[dict], now: float) -> set[str]:
        """Feed iwinfo station counters. Returns the MACs that had byte counters."""
        covered = set()
        batch: list[tuple[str, int, int]] = []
        for c in clients:
            mac, d, u = c["mac"], c.get("down_bytes"), c.get("up_bytes")
            if d is None or u is None:
                continue
            covered.add(mac)
            prev = self.counters.get(mac)
            self.counters[mac] = (now, d, u)
            if not prev:
                self.live[mac] = {"source": "router Wi-Fi counters"}
                continue
            dt = max(now - prev[0], 0.001)
            dd = d - prev[1] if d >= prev[1] else d  # counter reset = device reconnected
            du = u - prev[2] if u >= prev[2] else u
            batch.append((mac, dd, du))
            self.live[mac] = {"down_bps": dd / dt, "up_bps": du / dt, "source": "router Wi-Fi counters"}
        self._add_many(batch, now)
        return covered

    def feed_conntrack(self, entries: list[dict] | None, ip_to_mac: dict[str, str], lan_prefix: str,
                       skip_macs: set[str], now: float, dt: float, wan_delta: int | None = None) -> int:
        """Per-device usage from the router's connection table (sum of byte growth per LAN IP).

        Returns the bytes attributed this round. Connections are remembered for 10 minutes so an
        entry that briefly drops out of the router's list is never counted twice.
        """
        if entries is None:  # router didn't answer this round: keep the baseline, count nothing
            return 0
        per_ip: dict[str, int] = {}
        conns: dict[str, int] = {}
        seen_now: dict[tuple, int] = {}
        for e in entries:
            src, dst = e.get("src", ""), e.get("dst", "")
            s_lan, d_lan = src.startswith(lan_prefix), dst.startswith(lan_prefix)
            if s_lan == d_lan:
                continue  # LAN<->LAN or router-originated: not internet traffic of a device
            lan_ip = src if s_lan else dst
            key = (e.get("layer3"), e.get("layer4"), src, e.get("sport"), dst, e.get("dport"), e.get("id"))
            b = int(e.get("bytes") or 0)
            seen_now[key] = max(b, seen_now.get(key, 0))
            conns[lan_ip] = conns.get(lan_ip, 0) + 1
        lan_of = lambda k: k[2] if k[2].startswith(lan_prefix) else k[4]
        fresh = []
        known_growth = 0
        growth: dict[tuple, int] = {}  # bytes per connection this round (Behavior files them under services)
        for key, b in seen_now.items():
            prev = self.ct_prev.get(key)
            if prev is not None and b >= prev[0]:
                per_ip[lan_of(key)] = per_ip.get(lan_of(key), 0) + b - prev[0]
                known_growth += b - prev[0]
                if b > prev[0]:
                    growth[key] = b - prev[0]
            elif self.ct_ready:
                fresh.append((b, key))
            self.ct_prev[key] = (b, now)
        # The router's list is incomplete from one call to the next, so a long-lived connection can
        # show up "new" with its whole lifetime total. A connection that really started in this
        # window can't have carried more than the internet link did in the same window.
        budget = (max(0, wan_delta - known_growth) * 1.1 + 65536) if wan_delta is not None else 2_000_000 * dt
        for b, key in sorted(fresh):
            if b > budget:
                break  # treat as an old connection: baseline only
            per_ip[lan_of(key)] = per_ip.get(lan_of(key), 0) + b
            growth[key] = b
            budget -= b
        self.last_growth = growth
        self.ct_prev = {k: v for k, v in self.ct_prev.items() if now - v[1] < 600}
        self.ct_ready = True
        attributed = 0
        batch: list[tuple[str, int, int]] = []
        for mac in list(self.live):
            self.live[mac].pop("active_conns", None)
        for ip, n in conns.items():
            mac = ip_to_mac.get(ip)
            if not mac:
                continue
            lv = self.live.setdefault(mac, {})
            lv.update(active_conns=n, last_active=now)
            if mac in skip_macs:
                continue
            b = per_ip.get(ip, 0)
            attributed += b
            # conntrack bytes are both directions combined; ~90% of home traffic is download
            batch.append((mac, int(b * 0.9), int(b * 0.1)))
            lv.update(down_bps=b * 0.9 / dt, up_bps=b * 0.1 / dt, source="router connection table (estimate)")
        self._add_many(batch, now)
        for mac, lv in self.live.items():  # devices with no connections this round
            if "active_conns" not in lv and lv.get("source", "").startswith("router connection"):
                lv.update(down_bps=0.0, up_bps=0.0)
        return attributed

    # ---------- reading ----------
    def totals(self) -> dict[str, dict]:
        today = datetime.now().strftime("%Y-%m-%d") + "%"
        with self.lock:
            rows = self.db.execute(
                """SELECT mac, SUM(down), SUM(up),
                          SUM(CASE WHEN hour LIKE ? THEN down ELSE 0 END),
                          SUM(CASE WHEN hour LIKE ? THEN up ELSE 0 END)
                   FROM usage_hourly GROUP BY mac""",
                (today, today),
            ).fetchall()
        return {mac: {"total_down": d, "total_up": u, "today_down": td, "today_up": tu}
                for mac, d, u, td, tu in rows}

    def history(self, mac: str | None, hours: int = 24) -> list[dict]:
        since = datetime.fromtimestamp(time.time() - hours * 3600).strftime("%Y-%m-%d %H")
        q = "SELECT hour, SUM(down), SUM(up) FROM usage_hourly WHERE hour >= ?"
        args: list = [since]
        q += " AND mac = ?"
        args.append(mac or "WAN")
        with self.lock:
            rows = self.db.execute(q + " GROUP BY hour ORDER BY hour", args).fetchall()
        return [{"hour": h, "down": d, "up": u} for h, d, u in rows]

    def names(self) -> dict[str, str]:
        with self.lock:
            return dict(self.db.execute("SELECT mac, name FROM names"))

    def set_name(self, mac: str, name: str):
        with self.lock:
            if name.strip():
                self.db.execute("INSERT OR REPLACE INTO names VALUES (?,?)", (mac, name.strip()[:60]))
            else:
                self.db.execute("DELETE FROM names WHERE mac=?", (mac,))
            self.db.commit()

    def remember(self, devs: list[dict], now: float):
        with self.lock:
            for d in devs:
                self.db.execute("""INSERT INTO seen VALUES (?,?,?,?,?,?,?)
                    ON CONFLICT(mac) DO UPDATE SET last=excluded.last, ip=excluded.ip,
                    hostname=COALESCE(excluded.hostname, hostname), vendor=COALESCE(excluded.vendor, vendor),
                    type=excluded.type""",
                                (d["mac"], now, now, d.get("ip"), d.get("hostname"), d.get("vendor"), d.get("type")))
            self.db.commit()

    def seen(self) -> dict[str, dict]:
        with self.lock:
            rows = self.db.execute("SELECT mac, first, last, ip, hostname, vendor, type FROM seen").fetchall()
        return {r[0]: dict(zip(("mac", "first", "last", "ip", "hostname", "vendor", "type"), r)) for r in rows}
