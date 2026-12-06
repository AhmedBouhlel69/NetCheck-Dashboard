"""Reading NetCheck's own measurements for any time window, and what's usual for that window.

The analyst reads exactly what the dashboard reads (the same database tables and the same live state), so its
numbers always match the pages. "Usual" means the same clock window on each of the previous 7 days (a Saturday
evening is compared with other evenings), or the previous period of the same length for windows longer than a day.
"""
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Callable

import numpy as np
import pandas as pd

from .nlu import Window


@dataclass
class Sources:
    hist: Any                                 # history.History: quality samples, incidents, radio, speed tests
    tracker: Any                              # usage.UsageTracker: data used per device per hour
    insights: Callable[[], dict | None]       # the models' latest output (ml.Insights cache)
    devices: Callable[[], dict]               # same as /api/devices
    radio_now: Callable[[], dict | None]      # the latest 4G/5G reading
    reliability: Callable[[], dict]           # same as /api/reliability
    live: Callable[[], dict]                  # same as /api/live
    test: Callable[[], dict | None]           # the last full connection check
    optimize: Callable[[], dict | None]       # the last Optimize analysis
    health: Callable[[], dict]                # router responsiveness (/api/router/health)


def dev_name(d: dict) -> str:  # same rule as the Devices page
    t = d.get("type") or ""
    return (d.get("custom_name") or d.get("hostname") or (t if t and t != "Unknown" and "private" not in t else None)
            or ((d.get("vendor") or "").split(" ")[0].split(",")[0] + " device" if d.get("vendor") else "Unknown device"))


def _f(v):
    try:
        v = float(v)
        return None if np.isnan(v) else v
    except (TypeError, ValueError):
        return None


class Data:
    _CACHE_MAX = 64

    def __init__(self, src: Sources):
        self.src = src
        self._lock = threading.Lock()
        self._c: dict[str, tuple[float, float, Any]] = {}  # key -> (stored_at, expires_at, value)

    def cached(self, key: str, ttl: float, fn):
        now = time.time()
        with self._lock:
            hit = self._c.get(key)
            if hit and now < hit[1]:
                return hit[2]
        v = fn()
        now = time.time()
        with self._lock:
            self._c[key] = (now, now + ttl, v)
            if len(self._c) > self._CACHE_MAX:
                expired = [k for k, (_, exp, _) in self._c.items() if now >= exp]
                for k in expired:
                    self._c.pop(k, None)
                while len(self._c) > self._CACHE_MAX:
                    oldest = min(self._c, key=lambda k: self._c[k][0])
                    self._c.pop(oldest, None)
        return v

    # ---------------------------------------------------------------- latency, loss, traffic (30-s samples)
    def quality(self, w: Window) -> pd.DataFrame:
        def load():  # one answer often reads the same window several times (stats, uptime, coverage): keep it 20 s
            rows = self.src.hist.quality(w.start)
            df = pd.DataFrame(rows, columns=["ts", "rtt_gw", "rtt", "jitter", "loss", "down", "up", "devices"])
            return df[df["ts"] < w.end].reset_index(drop=True) if len(df) else df
        return self.cached(f"q{w.start:.0f}-{w.end:.0f}", 20, load)

    @staticmethod
    def qstats(df: pd.DataFrame) -> dict | None:
        if df is None or df.empty:
            return None
        r = df["rtt"].dropna()
        mb = ((df["down"] + df["up"].fillna(0)) * 8 / 1e6).dropna()
        return {"n": int(len(df)), "median": _f(r.median()) if len(r) else None, "p90": _f(r.quantile(.9)) if len(r) else None,
                "max": _f(r.max()) if len(r) else None, "min": _f(r.min()) if len(r) else None,
                "max_at": _f(df.loc[r.idxmax(), "ts"]) if len(r) else None, "min_at": _f(df.loc[r.idxmin(), "ts"]) if len(r) else None,
                "loss": _f(df["loss"].mean()), "loss_share": _f((df["loss"] > 0).mean() * 100), "loss_max": _f(df["loss"].max()),
                "noreply": int(df["rtt"].isna().sum()), "jitter": _f(df["jitter"].median()), "jitter_max": _f(df["jitter"].max()),
                "gw": _f(df["rtt_gw"].median()), "gw_p90": _f(df["rtt_gw"].quantile(.9)), "gw_noreply": _f(df["rtt_gw"].isna().mean() * 100),
                "mbps": _f(mb.median()) if len(mb) else None, "mbps_peak": _f(mb.max()) if len(mb) else None,
                "mbps_peak_at": _f(df.loc[mb.idxmax(), "ts"]) if len(mb) else None}

    def above(self, df: pd.DataFrame, col: str, th: float) -> dict:
        """How often and how long a measurement was above a threshold (30-s samples)."""
        if df.empty:
            return {"share": None, "minutes": 0, "n": 0}
        s = df[col].fillna(1e9 if col == "rtt" else 0)
        hit = s > th
        return {"share": float(hit.mean() * 100), "minutes": float(hit.sum() * 0.5), "n": int(hit.sum()),
                "first": _f(df.loc[hit, "ts"].min()) if hit.any() else None, "last": _f(df.loc[hit, "ts"].max()) if hit.any() else None}

    def shifted(self, w: Window) -> list[Window]:
        """The windows 'usual' is computed from: the same clock window on the previous 7 days, or the previous period."""
        if w.hours <= 24:
            return [Window(w.start - k * 86400, w.end - k * 86400, f"{k} days earlier") for k in range(1, 8)]
        n = w.end - w.start
        return [Window(w.start - n, w.start, "the period before")]

    def usual_q(self, w: Window, key: str, min_n: int = 10) -> float | None:
        """The usual value of a quality statistic for this window (median over the earlier windows that have data)."""
        olds = self.shifted(w)
        df = self.quality(Window(min(o.start for o in olds), w.start, ""))
        vals = []
        for o in olds:
            sub = df[(df["ts"] >= o.start) & (df["ts"] < o.end)]
            if len(sub) >= min_n:
                st = self.qstats(sub)
                if st and st.get(key) is not None:
                    vals.append(st[key])
        return float(np.median(vals)) if vals else None

    # ---------------------------------------------------------------- data used (hourly, per device)
    @staticmethod
    def _hours(w: Window) -> tuple[str, str]:
        s = datetime.fromtimestamp(w.start).replace(minute=0, second=0, microsecond=0)
        return s.strftime("%Y-%m-%d %H"), datetime.fromtimestamp(w.end).strftime("%Y-%m-%d %H") + ("~" if datetime.fromtimestamp(w.end).minute else "")

    def usage(self, w: Window, mac: str = "WAN") -> dict:
        a, b = self._hours(w)
        with self.src.tracker.lock:
            rows = self.src.tracker.db.execute("SELECT hour, down, up FROM usage_hourly WHERE mac = ? AND hour >= ? AND hour < ? ORDER BY hour",
                                               (mac, a, b)).fetchall()
        down, up = sum(r[1] or 0 for r in rows), sum(r[2] or 0 for r in rows)
        return {"down": float(down), "up": float(up), "bytes": float(down + up), "hours": [(r[0], float((r[1] or 0) + (r[2] or 0))) for r in rows]}

    def usage_by_device(self, w: Window) -> list[dict]:
        a, b = self._hours(w)
        with self.src.tracker.lock:
            rows = self.src.tracker.db.execute("SELECT mac, SUM(down), SUM(up) FROM usage_hourly WHERE mac != 'WAN' AND hour >= ? AND hour < ? "
                                               "GROUP BY mac", (a, b)).fetchall()
        names = self.names()
        out = [{"mac": m, "name": names.get(m, m), "down": float(d or 0), "up": float(u or 0), "bytes": float((d or 0) + (u or 0))} for m, d, u in rows]
        return sorted((o for o in out if o["bytes"] > 0), key=lambda o: -o["bytes"])

    def first_quality(self) -> float:
        """When NetCheck's latency measurements start: comparisons with earlier periods would be half empty."""
        def q():
            with self.src.hist.lock:
                return self.src.hist.db.execute("SELECT MIN(ts) FROM quality").fetchone()[0] or time.time()
        return self.cached("firstq", 300, q)

    def first_hour(self, mac: str = "WAN") -> float:
        with self.src.tracker.lock:
            h = self.src.tracker.db.execute("SELECT MIN(hour) FROM usage_hourly WHERE mac = ?", (mac,)).fetchone()[0]
        return datetime.strptime(h, "%Y-%m-%d %H").timestamp() if h else time.time()

    def usual_usage(self, w: Window, mac: str = "WAN") -> float | None:
        first = self.first_hour(mac)  # a period starting before NetCheck recorded anything would look tiny
        vals = [self.usage(o, mac)["bytes"] for o in self.shifted(w) if o.start >= first]
        vals = [v for v in vals if v > 0]
        return float(np.median(vals)) if vals else None

    # ---------------------------------------------------------------- devices
    def devices(self) -> list[dict]:
        def load():
            ds = [dict(d, name=dev_name(d)) for d in (self.src.devices() or {}).get("devices", [])]
            seen: dict[str, int] = {}
            for d in ds:
                seen[d["name"]] = seen.get(d["name"], 0) + 1
            for d in ds:  # two "Unknown device"s: tell them apart by the end of their MAC address
                if seen[d["name"]] > 1:
                    d["name"] = f"{d['name']} (…{d['mac'][-5:]})"
            return ds
        return self.cached("devices", 5, load)

    def names(self) -> dict:
        return {d["mac"]: d["name"] for d in self.devices()}

    # ---------------------------------------------------------------- mobile radio
    def radio(self, w: Window) -> pd.DataFrame:
        df = pd.DataFrame(self.src.hist.radio(w.start))
        return df[df["ts"] < w.end].sort_values("ts").reset_index(drop=True) if len(df) else df

    def radio_stats(self, w: Window) -> dict | None:
        df = self.radio(w)
        if df.empty:
            return None
        # same rules as the Mobile signal page (radio.report): only readings less than 2 minutes apart count as a change
        ts, endc = df["ts"].to_numpy(float), df["endc"].fillna(0).to_numpy(float)
        cell = df["cell"].astype(object).where(df["cell"].notna(), None).to_numpy()
        dt = np.diff(ts)
        near, was, now_ = dt < 120, endc[:-1] > 0, endc[1:] > 0
        drops = ts[1:][near & was & ~now_].tolist()
        backs = ts[1:][near & ~was & now_].tolist()
        off_s = float(dt[near & ~was].sum())
        both = np.array([a is not None and b is not None for a, b in zip(cell[:-1], cell[1:])], dtype=bool)
        cells = ts[1:][near & both & (cell[:-1] != cell[1:])].tolist() if len(ts) > 1 else []
        nr = df["nr_sinr"].to_numpy(float)
        before = []  # 5G SINR in the 2 minutes before each drop: does a weak signal come before a drop?
        for t in drops:
            seg = nr[np.searchsorted(ts, t - 120):np.searchsorted(ts, t)]
            seg = seg[~np.isnan(seg)]
            if len(seg):
                before.append(float(np.median(seg)))
        return {"n": int(len(df)), "paired": _f(df["endc"].mean() * 100), "drops": drops, "backs": backs, "cells": cells,
                "off_min": off_s / 60, "lte_sinr": _f(df["lte_sinr"].median()), "nr_sinr": _f(df["nr_sinr"].median()),
                "lte_rsrp": _f(df["lte_rsrp"].median()), "nr_rsrp": _f(df["nr_rsrp"].median()),
                "nr_sinr_low": _f(df["nr_sinr"].quantile(.1)), "before_drop": _f(np.median(before)) if before else None,
                "series": df[["ts", "lte_sinr", "nr_sinr", "endc"]].values.tolist()}

    # ---------------------------------------------------------------- reliability
    def incidents(self, w: Window) -> list[dict]:
        now = time.time()
        return [i for i in self.src.hist.incidents(w.start) if (i["end"] or now) >= w.start and i["start"] < w.end]

    def speeds(self, w: Window) -> list[dict]:
        return [s for s in self.src.hist.speeds(500) if w.start <= s["at"] < w.end]

    def uptime(self, w: Window) -> dict:
        """Like History.uptime, for any window: time the internet wasn't down / time watched (off-Wi-Fi time excluded)."""
        df = self.quality(w)
        ts = df["ts"].tolist()
        seen = sum(min(b - a, 60) for a, b in zip(ts, ts[1:]))
        now = time.time()

        def overlap(kind):
            return sum(max(0.0, min(i["end"] or now, w.end) - max(i["start"], w.start)) for i in self.incidents(w) if i["kind"] == kind)
        down, wifi, bad = overlap("down"), overlap("wifi"), overlap("degraded")
        base = seen - wifi
        return {"pct": 100 * (1 - down / base) if base > 600 else None, "down_s": down, "wifi_s": wifi, "bad_s": bad, "seen_s": seen,
                "outages": sum(1 for i in self.incidents(w) if i["kind"] == "down")}

    # ---------------------------------------------------------------- the rest
    def insights(self) -> dict:
        return self.src.insights() or {}

    def coverage(self, w: Window) -> str:
        """What an answer about this window rests on: number of samples and how much of the window NetCheck missed."""
        df = self.quality(w)
        if df.empty:
            return "NetCheck has no measurements for this period."
        span = min(w.end, time.time()) - w.start
        ts = df["ts"].tolist()
        seen = sum(min(b - a, 60) for a, b in zip(ts, ts[1:]))
        missing = max(0.0, span - seen)
        from .words import dur
        return f"Based on {len(df):,} measurements (one every 30 s)" + (f"; NetCheck wasn't running for about {dur(missing)} of this period." if missing > 900 else ".")
