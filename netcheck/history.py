"""Background recorder: connection-quality samples every 30 s (latency, loss, jitter, throughput), the outage log,
speed-test history and user settings.

Outages are decided deterministically (not by the ML models): a sample counts as "internet down" only when
1.1.1.1, 8.8.8.8 and an HTTPS check all fail while the router still answers. During an outage samples come
every ~10 s so the start and end times are accurate.

Each sample and incident records the network it was taken on (the gateway's IP and MAC, see homenet.py). Samples taken
while this PC was on another network are kept but marked away = 1: they open no incidents and the readers below
(quality, uptime) leave them out, so baselines, audits and reliability only describe the home network.
"""
import re
import sqlite3
import statistics
import threading
import time
from pathlib import Path

import requests

from .homenet import HomeNet
from .agent.storage import ensure_tables as ensure_investigation_tables
from .scanner import local_network, ping_cmd, ping_times, run
from .usage import DB, open_db

SAMPLE_EVERY_S = 30
OUTAGE_SAMPLE_S = 10
DEGRADED_AFTER = 3          # consecutive bad samples (~90 s) before a "degraded" incident opens
NOTIFY_DOWN_AFTER_S = 60    # short blips don't deserve a notification
NOTIFY_DEGRADED_AFTER_S = 300
KIND_LABEL = {"down": "Internet down (router fine, mobile network not answering)",
              "wifi": "This PC couldn't reach the router",
              "degraded": "Bad connection (heavy packet loss or very high latency)"}


class History:
    HEALTH_EXTRA = ("mem_total", "mem_avail", "swap_used", "uptime", "load5", "load15")

    def __init__(self, path=DB):
        self.path = Path(path)
        self.db = open_db(path)
        self.lock = threading.Lock()
        with self.lock:
            self.db.executescript("""
            CREATE TABLE IF NOT EXISTS quality (ts REAL PRIMARY KEY, rtt_gw REAL, rtt REAL, jitter REAL, loss REAL,
                down_bps REAL, up_bps REAL, devices INTEGER);
            CREATE TABLE IF NOT EXISTS settings (k TEXT PRIMARY KEY, v TEXT);
            CREATE TABLE IF NOT EXISTS router_health (ts REAL PRIMARY KEY, ct_ms REAL, ct_ok INTEGER, ct_fail INTEGER,
                ct_entries INTEGER, ct_interval REAL, load1 REAL, conn_count INTEGER, conn_max INTEGER);
            CREATE TABLE IF NOT EXISTS incidents (id INTEGER PRIMARY KEY AUTOINCREMENT, start REAL, end REAL, kind TEXT,
                worst_rtt REAL, max_loss REAL, samples INTEGER);
            CREATE TABLE IF NOT EXISTS speedtests (ts REAL PRIMARY KEY, down_mbps REAL, up_mbps REAL, bytes INTEGER,
                auto INTEGER, rtt REAL);
            CREATE TABLE IF NOT EXISTS radio (ts REAL PRIMARY KEY, endc INTEGER, mode TEXT, lte_rsrp REAL, lte_rsrq REAL,
                lte_sinr REAL, lte_pci INTEGER, lte_earfcn INTEGER, cell TEXT, nr_rsrp REAL, nr_rsrq REAL, nr_sinr REAL,
                nr_pci INTEGER, nr_arfcn INTEGER, cqi INTEGER);
            CREATE INDEX IF NOT EXISTS idx_incidents_start ON incidents(start);
            CREATE INDEX IF NOT EXISTS idx_incidents_end ON incidents(end);
            """)
            # router_health gained memory, swap, uptime and the 5/15-min load (2026-12-06): add missing columns
            have = {r[1] for r in self.db.execute("PRAGMA table_info(router_health)")}
            for col in self.HEALTH_EXTRA:
                if col not in have:
                    self.db.execute(f"ALTER TABLE router_health ADD COLUMN {col} REAL")
            # speed tests gained latency, jitter and latency under load (2026-12-07)
            have = {r[1] for r in self.db.execute("PRAGMA table_info(speedtests)")}
            for col in ("ping_ms", "jitter_ms", "load_down_ms", "load_up_ms"):
                if col not in have:
                    self.db.execute(f"ALTER TABLE speedtests ADD COLUMN {col} REAL")
            # an incident still open when NetCheck stopped ends at the last sample taken before the stop
            self.recovered_incident_ids = []
            for iid, start in self.db.execute("SELECT id, start FROM incidents WHERE end IS NULL").fetchall():
                last = self.db.execute("SELECT MAX(ts) FROM quality WHERE ts >= ?", (start,)).fetchone()[0]
                self.db.execute("UPDATE incidents SET end = ? WHERE id = ?", (last or start, iid))
                self.recovered_incident_ids.append(int(iid))
            # which network each sample and incident was taken on (2026-12-13): see homenet.py
            have = {r[1] for r in self.db.execute("PRAGMA table_info(quality)")}
            for col, typ in (("gw_ip", "TEXT"), ("gw_mac", "TEXT"), ("away", "INTEGER")):
                if col not in have:
                    self.db.execute(f"ALTER TABLE quality ADD COLUMN {col} {typ}")
            have = {r[1] for r in self.db.execute("PRAGMA table_info(incidents)")}
            for col in ("gw_ip", "gw_mac"):
                if col not in have:
                    self.db.execute(f"ALTER TABLE incidents ADD COLUMN {col} TEXT")
            last_net = self.db.execute("SELECT gw_ip, gw_mac, away FROM quality WHERE gw_mac IS NOT NULL "
                                       "ORDER BY ts DESC LIMIT 1").fetchone()
            ensure_investigation_tables(self.db)
            self.db.commit()
        self.net = HomeNet(self)
        if last_net:
            self.net.seed(*last_net)
        self._net: dict = {}
        self._wan_prev = None
        self._open: dict | None = None   # incident in progress
        self._bad_streak: list[float] = []
        self.last_rtt = None
        self.on_event = None             # callback(event, incident) for notifications: "notify" | "resolved"
        self.on_incident_closed = None   # callback(incident) after every incident row is committed

    # ---- incidents ----
    def _track(self, now: float, status: str, rtt: float | None, loss: float):
        cur = self._open
        if cur and status != cur["kind"]:  # the situation changed: close what was open
            self._close(cur, now)
            cur = None
        if status in ("down", "wifi"):
            self._bad_streak = []
            if cur is None:
                cur = self._start(status, now)
        elif status == "degraded":
            self._bad_streak.append(now)
            if cur is None and len(self._bad_streak) >= DEGRADED_AFTER:
                cur = self._start("degraded", self._bad_streak[0])
        else:
            self._bad_streak = []
        if cur:
            cur["samples"] += 1
            cur["worst"] = max(cur["worst"] or 0, rtt if rtt is not None else 2000)
            cur["max_loss"] = max(cur["max_loss"], loss)
            wait = NOTIFY_DEGRADED_AFTER_S if cur["kind"] == "degraded" else NOTIFY_DOWN_AFTER_S
            if not cur["notified"] and now - cur["start"] >= wait:
                cur["notified"] = True
                self._emit("notify", cur)

    def _start(self, kind: str, start: float) -> dict:
        with self.lock:
            iid = self.db.execute("INSERT INTO incidents (start, end, kind, worst_rtt, max_loss, samples, gw_ip, gw_mac) "
                                  "VALUES (?, NULL, ?, NULL, 0, 0, ?, ?)",
                                  (start, kind, self._net.get("gw_ip"), self._net.get("gw_mac"))).lastrowid
            self.db.commit()
        self._open = {"id": iid, "kind": kind, "start": start, "worst": None, "max_loss": 0.0, "samples": 0,
                      "notified": False}
        return self._open

    def _close(self, cur: dict, end: float):
        cur["end"] = end
        with self.lock:
            self.db.execute("UPDATE incidents SET end = ?, worst_rtt = ?, max_loss = ?, samples = ? WHERE id = ?",
                            (end, cur["worst"], cur["max_loss"], cur["samples"], cur["id"]))
            self.db.commit()
        self._open = None
        if cur["notified"]:
            self._emit("resolved", cur)
        if self.on_incident_closed:
            try:
                self.on_incident_closed(dict(cur, label=KIND_LABEL[cur["kind"]]))
            except Exception as e:
                print("incident investigation enqueue error:", e)

    def _emit(self, event: str, cur: dict):
        if self.on_event:
            try:
                self.on_event(event, dict(cur, label=KIND_LABEL[cur["kind"]]))
            except Exception as e:
                print("notify error:", e)

    def incidents(self, since: float, include_radio: bool = True) -> list[dict]:
        with self.lock:
            rows = self.db.execute("SELECT id, start, end, kind, worst_rtt, max_loss, samples FROM incidents "
                                   "WHERE COALESCE(end, ?) >= ? ORDER BY start DESC", (time.time(), since)).fetchall()
        out = [dict(zip(("id", "start", "end", "kind", "worst_rtt", "max_loss", "samples"), r)) for r in rows]
        for o in out:
            o["label"] = KIND_LABEL.get(o["kind"], o["kind"])
            o["ongoing"] = o["end"] is None
            o["duration_s"] = (o["end"] or time.time()) - o["start"]
            if include_radio:
                o["radio"] = self.radio_near(o["start"])
        return out

    def uptime(self) -> dict:
        """Internet availability per window. Time NetCheck wasn't running, time this PC was off the Wi-Fi, and time it
        was on another network, don't count."""
        now = time.time()
        with self.lock:
            ts = [r[0] for r in self.db.execute("SELECT ts FROM quality WHERE ts >= ? AND away IS NOT 1 ORDER BY ts",
                                                (now - 30 * 86400,))]
        incs = self.incidents(now - 30 * 86400, include_radio=False)
        out = {}
        for key, win in (("24h", 86400), ("7d", 7 * 86400), ("30d", 30 * 86400)):
            w0 = now - win
            seen = sum(min(b - a, 2 * SAMPLE_EVERY_S) for a, b in zip(ts, ts[1:]) if a >= w0)

            def overlap(kind):
                return sum(max(0.0, min(i["end"] or now, now) - max(i["start"], w0)) for i in incs if i["kind"] == kind)
            down, wifi, degr = overlap("down"), overlap("wifi"), overlap("degraded")
            base = seen - wifi
            pct = max(0.0, min(100.0, 100 * (1 - down / base))) if base > 600 else None
            out[key] = {"pct": round(pct, 2) if pct is not None else None,
                        "down_s": round(down), "degraded_s": round(degr), "observed_s": round(seen),
                        "outages": sum(1 for i in incs if i["kind"] == "down" and (i["end"] or now) >= w0)}
        return out

    def current_incident(self) -> dict | None:
        cur = self._open
        return dict(cur, label=KIND_LABEL[cur["kind"]], duration_s=time.time() - cur["start"]) if cur else None

    # ---- 4G/5G radio readings (every ~15 s) ----
    RADIO_COLS = ("ts", "endc", "mode", "lte_rsrp", "lte_rsrq", "lte_sinr", "lte_pci", "lte_earfcn", "cell",
                  "nr_rsrp", "nr_rsrq", "nr_sinr", "nr_pci", "nr_arfcn", "cqi")

    def add_radio(self, r: dict):
        lte, nr = r["lte"], r.get("nr") or {}
        row = (r["at"], int(r["endc"]), r.get("mode"), lte["rsrp"], lte["rsrq"], lte["sinr"], lte["pci"], lte["earfcn"],
               lte["cell"], nr.get("rsrp"), nr.get("rsrq"), nr.get("sinr"), nr.get("pci"), nr.get("arfcn"), r.get("cqi"))
        with self.lock:
            self.db.execute(f"INSERT OR REPLACE INTO radio VALUES ({','.join('?' * len(row))})", row)
            self.db.execute("DELETE FROM radio WHERE ts < ?", (r["at"] - 30 * 86400,))
            self.db.commit()

    def radio(self, since: float) -> list[dict]:
        with self.lock:
            rows = self.db.execute(f"SELECT {','.join(self.RADIO_COLS)} FROM radio WHERE ts >= ? ORDER BY ts", (since,)).fetchall()
        return [dict(zip(self.RADIO_COLS, r)) for r in rows]

    def radio_near(self, ts: float, window: float = 120) -> dict | None:
        """The radio reading taken just before ts (within window seconds), for tagging incidents and speed tests."""
        with self.lock:
            r = self.db.execute(f"SELECT {','.join(self.RADIO_COLS)} FROM radio WHERE ts <= ? AND ts >= ? ORDER BY ts DESC LIMIT 1",
                                (ts, ts - window)).fetchone()
        if not r:
            return None
        d = dict(zip(self.RADIO_COLS, r))
        return {"endc": bool(d["endc"]), "lte_sinr": d["lte_sinr"], "nr_sinr": d["nr_sinr"], "cell": d["cell"],
                "lte_pci": d["lte_pci"], "nr_pci": d["nr_pci"]}

    # ---- speed tests ----
    def add_speed(self, res: dict, auto: bool):
        with self.lock:
            ping, ld = res.get("ping") or {}, res.get("loaded") or {}
            self.db.execute("INSERT OR REPLACE INTO speedtests (ts, down_mbps, up_mbps, bytes, auto, rtt, ping_ms, jitter_ms, load_down_ms, load_up_ms) "
                            "VALUES (?,?,?,?,?,?,?,?,?,?)",
                            (res["at"], res["download"]["mbps"], res["upload"]["mbps"],
                             res["download"]["bytes"] + res["upload"]["bytes"], int(auto), self.last_rtt,
                             ping.get("ms"), ping.get("jitter"), ld.get("down_ms"), ld.get("up_ms")))
            self.db.commit()

    def speeds(self, limit: int = 50, include_radio: bool = True) -> list[dict]:
        with self.lock:
            rows = self.db.execute("SELECT ts, down_mbps, up_mbps, bytes, auto, rtt, ping_ms, jitter_ms, load_down_ms, load_up_ms "
                                   "FROM speedtests ORDER BY ts DESC LIMIT ?", (limit,)).fetchall()
        out = [dict(zip(("at", "down_mbps", "up_mbps", "bytes", "auto", "rtt", "ping_ms", "jitter_ms", "load_down_ms", "load_up_ms"), r)) for r in rows]
        if include_radio:
            for s in out:
                s["radio"] = self.radio_near(s["at"])
        return out

    # ---- router health (one row per ~30 s: slowest connection-table read, failures, load, connections) ----
    def add_health(self, row: tuple, extra: dict | None = None):
        """row: ts, ct_ms, ct_ok, ct_fail, ct_entries, ct_interval, load1, conn_count, conn_max; extra: HEALTH_EXTRA values."""
        cols = ("ts", "ct_ms", "ct_ok", "ct_fail", "ct_entries", "ct_interval", "load1", "conn_count", "conn_max") + self.HEALTH_EXTRA
        vals = tuple(row) + tuple((extra or {}).get(c) for c in self.HEALTH_EXTRA)
        with self.lock:
            self.db.execute(f"INSERT OR REPLACE INTO router_health ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", vals)
            self.db.execute("DELETE FROM router_health WHERE ts < ?", (row[0] - 30 * 86400,))
            self.db.commit()

    def health_full(self, since: float) -> list[dict]:
        cols = ("ts", "ct_ms", "ct_ok", "ct_fail", "ct_entries", "ct_interval", "load1", "conn_count", "conn_max") + self.HEALTH_EXTRA
        with self.lock:
            rows = self.db.execute(f"SELECT {','.join(cols)} FROM router_health WHERE ts >= ? ORDER BY ts", (since,)).fetchall()
        return [dict(zip(cols, r)) for r in rows]

    def health(self, since: float) -> list[tuple]:
        with self.lock:
            return self.db.execute("SELECT ts, ct_ms, ct_ok, ct_fail, ct_entries, ct_interval, load1, conn_count, conn_max "
                                   "FROM router_health WHERE ts >= ? ORDER BY ts", (since,)).fetchall()

    def get(self, k: str, default=None):
        with self.lock:
            r = self.db.execute("SELECT v FROM settings WHERE k = ?", (k,)).fetchone()
        return r[0] if r and r[0] != "" else default

    def put(self, k: str, v):
        with self.lock:
            self.db.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (k, "" if v is None else str(v)))
            self.db.commit()

    # ---- settings ----
    def get_settings(self) -> dict:
        with self.lock:
            d = dict(self.db.execute("SELECT k, v FROM settings"))
        return {"quota_gb": float(d["quota_gb"]) if d.get("quota_gb") else None,
                "billing_day": int(d.get("billing_day") or 1)}

    def set_settings(self, quota_gb: float | None, billing_day: int):
        with self.lock:
            self.db.execute("INSERT OR REPLACE INTO settings VALUES ('quota_gb', ?)", (str(quota_gb) if quota_gb else "",))
            self.db.execute("INSERT OR REPLACE INTO settings VALUES ('billing_day', ?)", (str(min(max(billing_day, 1), 28)),))
            self.db.commit()

    # ---- sampling ----
    def sample(self, state: dict):
        gw = local_network().get("gateway") or "192.168.1.1"
        times = ping_times(run(ping_cmd("1.1.1.1", 4, 1000), timeout=10))
        g = ping_times(run(ping_cmd(gw, 1, 1000), timeout=4))
        now = time.time()
        down = up = None
        wan = state.get("router_wan") or {}
        if wan.get("rx_bytes") is not None:
            if self._wan_prev and wan["rx_bytes"] >= self._wan_prev[1] and now > self._wan_prev[0]:
                dt = now - self._wan_prev[0]
                down = (wan["rx_bytes"] - self._wan_prev[1]) / dt
                up = (wan["tx_bytes"] - self._wan_prev[2]) / dt
            self._wan_prev = (now, wan["rx_bytes"], wan["tx_bytes"])
        diffs = [abs(a - b) for a, b in zip(times, times[1:])]
        online = sum(1 for d in (state.get("scan") or {}).get("devices", []))
        rtt, loss = (statistics.median(times) if times else None), 100 * (4 - len(times)) / 4
        net = self._net = self.net.check()  # after the pings, which refresh the gateway's ARP entry
        away = net["away"]
        row = (now, g[0] if g else None, rtt,
               statistics.mean(diffs) if diffs else None, loss, down, up, online,
               net["gw_ip"], net["gw_mac"], None if away is None else int(away))
        with self.lock:
            self.db.execute("INSERT OR REPLACE INTO quality (ts, rtt_gw, rtt, jitter, loss, down_bps, up_bps, devices, "
                            "gw_ip, gw_mac, away) VALUES (?,?,?,?,?,?,?,?,?,?,?)", row)
            self.db.execute("DELETE FROM quality WHERE ts < ?", (now - 90 * 86400,))
            self.db.commit()
        if away:  # someone else's network: nothing here is about the home internet
            if self._open:
                self._close(self._open, now)
            self._bad_streak = []
            return
        if rtt is not None:
            self.last_rtt = rtt
        gw_ok = bool(g)
        inet_ok = bool(times) or self._internet_reachable()
        status = ("wifi" if not gw_ok and not inet_ok else "down" if not inet_ok else
                  "degraded" if loss >= 50 or (rtt is not None and rtt >= 400) else "ok")
        self._track(now, status, rtt, loss)

    @staticmethod
    def _internet_reachable() -> bool:
        """1.1.1.1 didn't answer: double-check with another target and HTTPS before calling it an outage."""
        if ping_times(run(ping_cmd("8.8.8.8", 2, 1000), timeout=6)):
            return True
        try:
            return requests.get("https://www.google.com/generate_204", timeout=4).status_code == 204
        except requests.RequestException:
            return False

    def loop(self, state: dict):
        while True:
            t0 = time.time()
            try:
                self.sample(state)
            except Exception as e:
                print("quality sample error:", e)
            fast = self._open and self._open["kind"] in ("down", "wifi")
            time.sleep(max(1, (OUTAGE_SAMPLE_S if fast else SAMPLE_EVERY_S) - (time.time() - t0)))

    def quality(self, since: float, include_away: bool = False) -> list[tuple]:
        """Samples since `since`, oldest first. Only the home network's unless include_away."""
        with self.lock:
            return self.db.execute("SELECT ts, rtt_gw, rtt, jitter, loss, down_bps, up_bps, devices FROM quality "
                                   "WHERE ts >= ?" + ("" if include_away else " AND away IS NOT 1") + " ORDER BY ts",
                                   (since,)).fetchall()
