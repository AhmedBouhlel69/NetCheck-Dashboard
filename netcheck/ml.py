"""Statistics and ML models over NetCheck's recorded history.

Models (each reports its own status, data used and accuracy so nothing pretends to know more than it does):
  1. Usage forecaster      - gradient-boosting quantile regression on hourly internet usage (next 24 h + month end).
                             Until 48 h of history exist: router's own average since boot, shaped by observed hours.
  2. Latency anomalies     - IsolationForest on (latency, jitter, loss, Wi-Fi hop) samples, grouped into events.
  3. Load -> latency       - robust (Huber) regression: how many ms of lag each Mb/s of traffic adds (bufferbloat).
  4. Best hours            - latency distribution per hour of day.
  5. Usage anomalies       - robust z-score of each device's hourly usage against its own history.
  6. Device behavior       - KMeans clustering of devices by when and how much they use the network.
"""
import math
import time
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

from .history import History
from .usage import UsageTracker

MB = 1e6


def _hour_index(rows) -> pd.Series:
    if not rows:
        return pd.Series(dtype=float)
    s = pd.Series({pd.Timestamp(datetime.strptime(h, "%Y-%m-%d %H")): float(v) for h, v in rows})
    return s.sort_index()


def _features(idx: pd.DatetimeIndex, y: pd.Series) -> pd.DataFrame:
    """Calendar + lag features. y is log1p(bytes) on a complete hourly index (NaN = NetCheck wasn't running)."""
    f = pd.DataFrame(index=idx)
    h = idx.hour
    f["hs"], f["hc"] = np.sin(2 * np.pi * h / 24), np.cos(2 * np.pi * h / 24)
    f["dow"] = idx.dayofweek
    f["wkend"] = (idx.dayofweek >= 5).astype(int)
    f["lag1"] = y.shift(1).reindex(idx).values
    f["lag2"] = y.shift(2).reindex(idx).values
    f["lag24"] = y.shift(24).reindex(idx).values
    f["roll6"] = y.shift(1).rolling(6, min_periods=2).mean().reindex(idx).values
    return f


class Insights:
    def __init__(self, tracker: UsageTracker, history: History):
        self.tracker, self.history = tracker, history
        self._cache, self._cache_at = None, 0.0

    # ---------------------------------------------------------------- data
    def _usage(self, mac: str, since: datetime | None = None) -> pd.Series:
        q, args = "SELECT hour, down + up FROM usage_hourly WHERE mac = ?", [mac]
        if since:
            q += " AND hour >= ?"
            args.append(since.strftime("%Y-%m-%d %H"))
        with self.tracker.lock:
            return _hour_index(self.tracker.db.execute(q, args).fetchall())

    def _all_devices(self, since: datetime) -> pd.DataFrame:
        with self.tracker.lock:
            rows = self.tracker.db.execute(
                "SELECT mac, hour, down, up FROM usage_hourly WHERE mac != 'WAN' AND hour >= ?",
                (since.strftime("%Y-%m-%d %H"),)).fetchall()
        df = pd.DataFrame(rows, columns=["mac", "hour", "down", "up"])
        if not df.empty:
            df["hour"] = pd.to_datetime(df["hour"], format="%Y-%m-%d %H")
            df["bytes"] = df["down"] + df["up"]
        return df

    # ---------------------------------------------------------------- 1. forecaster
    def forecast(self, router_wan: dict, router_uptime_s: float | None) -> tuple[dict, dict]:
        now = datetime.now()
        cur_hour = now.replace(minute=0, second=0, microsecond=0)
        s = self._usage("WAN")
        observed = s[s.index < cur_hour]  # the current hour is still filling up
        n = len(observed)
        so_far_today = float(s[s.index >= now.replace(hour=0, minute=0, second=0, microsecond=0)].sum()) if len(s) else 0.0
        future = pd.date_range(cur_hour, periods=24, freq="h")

        prior_rate = None  # bytes/hour from the router's own counters since boot
        if router_wan.get("rx_bytes") and router_uptime_s:
            prior_rate = (router_wan["rx_bytes"] + router_wan["tx_bytes"]) / (router_uptime_s / 3600)

        model = {"name": "Usage forecaster", "kind": "gradient boosting, quantile loss (10/50/90%)",
                 "data_points": n, "needed": 48, "accuracy": None}
        if n >= 48:
            from sklearn.ensemble import GradientBoostingRegressor
            full_idx = pd.date_range(observed.index.min(), cur_hour - timedelta(hours=1), freq="h")
            y = np.log1p(observed.reindex(full_idx))
            X = _features(full_idx, y)
            mask = y.notna()

            fill = X[mask].mean()  # lags are missing where NetCheck wasn't running

            def fit(q, Xt, yt):
                return GradientBoostingRegressor(loss="quantile", alpha=q, n_estimators=150, learning_rate=0.06,
                                                 max_depth=3, min_samples_leaf=5, subsample=0.9,
                                                 random_state=0).fit(Xt.fillna(fill), yt)
            # backtest on the last 24 observed hours (one-step-ahead) -> honest accuracy figure
            if mask.sum() >= 96:
                cut = X[mask].index[-24]
                tr = mask & (X.index < cut)
                te = mask & (X.index >= cut)
                m = fit(0.5, X[tr], y[tr])
                pred, act = np.expm1(m.predict(X[te].fillna(fill))), np.expm1(y[te])
                wape = float(np.abs(pred - act).sum() / max(act.sum(), 1))
                model["accuracy"] = round(max(0.0, 1 - wape) * 100)
            models = {q: fit(q, X[mask], y[mask]) for q in (0.1, 0.5, 0.9)}
            # recursive 24 h forecast: each prediction becomes the next hour's lag
            known = {t: v for t, v in y.items() if not pd.isna(v)}  # log1p bytes by hour
            preds = {0.1: [], 0.5: [], 0.9: []}
            H = timedelta(hours=1)
            for t in future:
                prev6 = [known.get(t - k * H) for k in range(1, 7)]
                prev6 = [v for v in prev6 if v is not None]
                row = {"hs": np.sin(2 * np.pi * t.hour / 24), "hc": np.cos(2 * np.pi * t.hour / 24),
                       "dow": t.dayofweek, "wkend": int(t.dayofweek >= 5),
                       "lag1": known.get(t - H), "lag2": known.get(t - 2 * H), "lag24": known.get(t - 24 * H),
                       "roll6": np.mean(prev6) if len(prev6) >= 2 else None}
                f = pd.DataFrame([row], columns=X.columns).astype(float).fillna(fill)
                for q, mdl in models.items():
                    preds[q].append(float(np.expm1(mdl.predict(f)[0])))
                known[t] = np.log1p(preds[0.5][-1])  # recursive: today's prediction feeds the next hour's lags
            yhat, lo, hi = preds[0.5], preds[0.1], preds[0.9]
            method = "trained model"
            model["status"] = "active"
        else:
            # fallback: router's long-run average rate, shaped by any hour-of-day pattern already seen
            base = prior_rate or (observed.mean() if n else None)
            if base is None:
                return {"method": "none", "history": [], "forecast": []}, dict(model, status="learning")
            if n >= 6:
                w = n / 48  # trust what NetCheck measured more as it measures more
                base = w * observed.mean() + (1 - w) * base
            yhat = [base] * 24
            lo, hi = [base * 0.4] * 24, [base * 1.8] * 24
            method = "router average since boot" + (" blended with measured hours" if n >= 6 else "")
            model["status"] = "fallback"
        hist = s[s.index >= cur_hour - timedelta(hours=47)]
        remaining_today = sum(v for t, v in zip(future, yhat) if t.date() == now.date())
        cur_partial = float(s.get(cur_hour, 0.0))
        out = {
            "method": method,
            "history": [{"t": t.strftime("%Y-%m-%d %H"), "v": float(v)} for t, v in hist.items()],
            "forecast": [{"t": t.strftime("%Y-%m-%d %H"), "v": v, "lo": l, "hi": h} for t, v, l, h in zip(future, yhat, lo, hi)],
            "today_so_far": so_far_today,
            "today_predicted": so_far_today - cur_partial + remaining_today,
            "daily_rate": float(np.sum(yhat)),
            "prior_daily": prior_rate * 24 if prior_rate else None,
        }
        return out, model

    def month(self, daily_rate: float, settings: dict) -> dict:
        now = datetime.now()
        bd = settings["billing_day"]
        start = now.replace(day=bd, hour=0, minute=0, second=0, microsecond=0)
        if now.day < bd:
            start = (start - timedelta(days=1)).replace(day=bd)
        nm = (start.replace(day=28) + timedelta(days=4)).replace(day=bd)
        s = self._usage("WAN", start)
        used = float(s.sum())
        tracked_since = s.index.min().to_pydatetime() if len(s) else None
        days_left = (nm - now).total_seconds() / 86400
        projected = used + daily_rate * days_left
        q = settings.get("quota_gb")
        res = {"period_start": start.strftime("%d %b"), "period_end": nm.strftime("%d %b"), "used": used,
               "tracked_since": tracked_since.strftime("%d %b %H:00") if tracked_since else None,
               "projected": projected, "daily_rate": daily_rate, "days_left": round(days_left, 1), "quota_gb": q}
        if q:
            left = q * 1e9 - used
            res["quota_left"] = left
            if left <= 0:
                res["quota_date"] = "already used up"
            elif daily_rate > 0 and left / daily_rate < days_left:
                res["quota_date"] = (now + timedelta(days=left / daily_rate)).strftime("%a %d %b")
            res["safe_daily"] = max(left, 0) / max(days_left, 0.1)
        return res

    # ---------------------------------------------------------------- 2-4. latency models
    def latency(self) -> tuple[dict, list[dict]]:
        since = time.time() - 7 * 86400
        rows = self.history.quality(since)
        df = pd.DataFrame(rows, columns=["ts", "rtt_gw", "rtt", "jitter", "loss", "down", "up", "devices"])
        models = []
        out = {"series": [], "events": [], "hours": [], "load": None, "stats": {}}
        if df.empty:
            models += [{"name": n, "kind": k, "status": "learning", "data_points": 0, "needed": need}
                       for n, k, need in (("Latency anomaly detector", "IsolationForest", 120),
                                          ("Load → latency model", "Huber robust regression", 60),
                                          ("Best hours", "per-hour latency distribution", 6 * 20))]
            return out, models
        df["t"] = pd.to_datetime([datetime.fromtimestamp(x) for x in df["ts"]])  # local time
        last24 = df[df["ts"] >= time.time() - 86400]
        ok = last24["rtt"].dropna()
        out["stats"] = {
            "median": float(ok.median()) if len(ok) else None, "p95": float(ok.quantile(0.95)) if len(ok) else None,
            "jitter": float(last24["jitter"].median()) if last24["jitter"].notna().any() else None,
            "loss": float(last24["loss"].mean()) if len(last24) else None,
            "availability": float(100 * (last24["loss"] < 100).mean()) if len(last24) else None,
            "samples": int(len(last24)),
        }

        # --- 2. IsolationForest anomaly detection
        feat = df[["rtt", "jitter", "loss", "rtt_gw"]].copy()
        feat["rtt"] = feat["rtt"].fillna(2000)  # all 4 pings lost
        feat = feat.fillna(feat.median(numeric_only=True)).fillna(0)
        m = {"name": "Latency anomaly detector", "kind": "IsolationForest", "data_points": len(df), "needed": 120}
        df["anom"] = False
        if len(df) >= 120:
            from sklearn.ensemble import IsolationForest
            iso = IsolationForest(n_estimators=200, contamination=0.03, random_state=0)
            hr = df["t"].dt.hour + df["t"].dt.minute / 60  # hour of day: slower evenings are normal, not anomalies
            X = np.column_stack([np.log1p(feat["rtt"]), np.log1p(feat["jitter"]), feat["loss"] / 100,
                                 np.log1p(feat["rtt_gw"]), 0.5 * np.sin(2 * np.pi * hr / 24),
                                 0.5 * np.cos(2 * np.pi * hr / 24)])
            df["anom"] = iso.fit_predict(X) == -1
            # only clearly-worse-than-normal samples count (a calm minute isn't an incident)
            df.loc[df["anom"] & (feat["rtt"] < 1.5 * feat["rtt"].median()) & (df["loss"] == 0)
                   & (feat["rtt_gw"] < 50), "anom"] = False
            m["status"] = "active"
        else:
            med = feat["rtt"].median()
            df["anom"] = (feat["rtt"] > 3 * med) | (df["loss"] >= 50)
            m["status"] = "learning"
        models.append(m)
        # group anomalous samples into events
        events, cur = [], None
        for r in df[df["anom"]].itertuples():
            rtt = 2000.0 if pd.isna(r.rtt) else r.rtt
            gw = 0.0 if pd.isna(r.rtt_gw) else r.rtt_gw
            if cur and r.ts - cur["end"] <= 90:
                cur["end"] = r.ts
                cur["n"] += 1
                cur["worst"] = max(cur["worst"], rtt)
                cur["loss"] = max(cur["loss"], r.loss)
                cur["gw"] = max(cur["gw"], gw)
            else:
                cur = {"start": r.ts, "end": r.ts, "n": 1, "worst": rtt, "loss": r.loss, "gw": gw}
                events.append(cur)
        for e in events:
            e["kind"] = ("Internet outage" if e["loss"] >= 100 else "Wi-Fi hop spike (PC ↔ router)" if e["gw"] > 50
                         else "Packet loss burst" if e["loss"] > 0 else "Mobile network latency spike")
        recent = [e for e in events if e["start"] >= time.time() - 86400]
        for e in recent:
            e["severity"] = (1000 if e["loss"] >= 100 else 0) + e["loss"] * 5 + e["worst"] / 10 + e["n"] * 5
        out["events"] = sorted(sorted(recent, key=lambda e: -e["severity"])[:15], key=lambda e: e["start"])

        # --- 3. load -> latency regression (bufferbloat estimated continuously, no test traffic needed)
        L = df.dropna(subset=["rtt", "down"]).copy()
        L = L[L["loss"] < 100]
        L["mbps"] = (L["down"] + L["up"].fillna(0)) * 8 / 1e6
        m = {"name": "Load → latency model", "kind": "Huber robust regression", "data_points": len(L), "needed": 60}
        if len(L) >= 60 and (L["mbps"] > 1).sum() >= 8:
            from sklearn.linear_model import HuberRegressor
            hub = HuberRegressor(epsilon=1.5).fit(L[["mbps"]].values, L["rtt"].values)
            pred = hub.predict(L[["mbps"]].values)
            ss = ((L["rtt"] - L["rtt"].mean()) ** 2).sum()
            r2 = float(1 - ((L["rtt"] - pred) ** 2).sum() / ss) if ss else 0.0
            slope, icpt = float(hub.coef_[0]), float(hub.intercept_)
            out["load"] = {"slope": slope, "intercept": icpt, "r2": r2,
                           "at": {x: icpt + slope * x for x in (0, 5, 10, 20)},
                           "points": L.sample(min(len(L), 400), random_state=0)[["mbps", "rtt"]].round(2).values.tolist(),
                           "max_mbps": float(L["mbps"].quantile(0.99))}
            m.update(status="active", accuracy=round(max(r2, 0) * 100))
        else:
            m["status"] = "learning"
            m["note"] = "needs moments with real traffic (> 1 Mb/s) to learn from"
            if len(L):
                out["load"] = {"points": L.sample(min(len(L), 400), random_state=0)[["mbps", "rtt"]].round(2).values.tolist()}
        models.append(m)

        # --- 4. best hours
        df["hour"] = df["t"].dt.hour
        g = df.groupby("hour")
        hours = []
        for h, grp in g:
            r = grp["rtt"].dropna()
            hours.append({"hour": int(h), "n": int(len(grp)), "median": float(r.median()) if len(r) else None,
                          "p90": float(r.quantile(0.9)) if len(r) else None, "loss": float(grp["loss"].mean())})
        out["hours"] = hours
        good_hours = [h for h in hours if h["n"] >= 20 and h["p90"] is not None]
        m = {"name": "Best hours", "kind": "per-hour latency distribution", "data_points": len(good_hours),
             "needed": 6, "unit": "hours of day covered"}
        if len(good_hours) >= 6:
            best = sorted(good_hours, key=lambda h: (h["p90"] + 20 * h["loss"]))
            out["best"] = [h["hour"] for h in best[:3]]
            out["worst"] = [h["hour"] for h in best[-3:]][::-1]
            m["status"] = "active"
        else:
            m["status"] = "learning"
        models.append(m)

        # downsample series for the chart (1 point per 5 min over 24 h)
        s = last24.set_index("t")[["rtt", "rtt_gw", "loss", "down", "up"]].resample("5min").agg(
            {"rtt": "median", "rtt_gw": "median", "loss": "mean", "down": "mean", "up": "mean"})
        out["series"] = [{"t": t.strftime("%Y-%m-%d %H:%M"), **{k: (None if pd.isna(v) else float(v)) for k, v in r.items()}}
                         for t, r in s.iterrows()]
        return out, models

    # ---------------------------------------------------------------- 5-6. device models
    def devices(self, names: dict) -> tuple[dict, list[dict]]:
        now = datetime.now()
        df = self._all_devices(now - timedelta(days=30))
        models = []
        res = {"share24": [], "share7": [], "anomalies": [], "clusters": [], "heatmap": None}
        nm = lambda mac: names.get(mac) or mac

        for key, days in (("share24", 1), ("share7", 7)):
            d = df[df["hour"] >= now - timedelta(days=days)] if not df.empty else df
            if not d.empty:
                agg = d.groupby("mac")[["down", "up"]].sum()
                agg["bytes"] = agg["down"] + agg["up"]
                res[key] = [{"mac": m, "name": nm(m), "down": float(r.down), "up": float(r.up), "bytes": float(r.bytes)}
                            for m, r in agg.sort_values("bytes", ascending=False).iterrows() if r.bytes > 0]

        # heatmap: whole-network usage, day x hour, last 7 days
        w = self._usage("WAN", now - timedelta(days=6, hours=now.hour))
        days = [(now - timedelta(days=i)).date() for i in range(6, -1, -1)]
        grid = [[None] * 24 for _ in days]
        for t, v in w.items():
            if t.date() in days:
                grid[days.index(t.date())][t.hour] = float(v)
        res["heatmap"] = {"days": [d.strftime("%a %d") for d in days], "grid": grid}

        # --- 5. usage anomalies (robust z-score vs the device's own hours)
        m = {"name": "Usage anomaly detector", "kind": "robust z-score (median/MAD)", "needed": 24,
             "data_points": int(df.groupby("mac").size().max()) if not df.empty else 0, "unit": "hours per device"}
        anoms = []
        if not df.empty:
            for mac, grp in df.groupby("mac"):
                if len(grp) < 24:
                    continue
                x = grp.set_index("hour")["bytes"]
                recent = x[x.index >= now - timedelta(hours=24)]
                for t, v in recent.items():
                    # baseline = the same hour of day on other days (a TV streaming every evening is normal);
                    # until 3 such days exist, compare against all of the device's hours
                    same = x[(x.index.hour == t.hour) & (x.index != t)]
                    base = same if len(same) >= 3 else x.drop(t)
                    med = base.median()
                    mad = (base - med).abs().median() * 1.4826 + 1e6  # +1 MB keeps quiet devices from triggering on noise
                    z = (v - med) / mad
                    if z > 4 and v > 50 * MB and v > 3 * med:
                        anoms.append({"t": t.strftime("%a %H:00"), "ts": t.timestamp(), "mac": mac, "name": nm(mac), "bytes": float(v),
                                      "typical": float(med), "z": round(float(z), 1),
                                      "baseline": "same hour on other days" if len(same) >= 3 else "all hours",
                                      "night": t.hour < 6})
        res["anomalies"] = sorted(anoms, key=lambda a: -a["z"])[:10]
        m["status"] = "active" if m["data_points"] >= 24 else "learning"
        models.append(m)

        # --- 6. behaviour clustering
        m = {"name": "Device behavior clusters", "kind": "KMeans on usage-pattern features", "needed": 4,
             "unit": "devices with 3+ hours of data"}
        feats = []
        if not df.empty:
            span_h = max(1, (now - df["hour"].min()).total_seconds() / 3600)
            for mac, grp in df.groupby("mac"):
                if len(grp) < 3 or grp["bytes"].sum() < 0.5 * MB:
                    continue
                active = grp[grp["bytes"] > 1 * MB]
                by_h = grp.groupby(grp["hour"].dt.hour)["bytes"].median()  # typical hour, robust to one-off spikes
                feats.append({"mac": mac, "name": nm(mac),
                              "total": float(grp["bytes"].sum()),
                              "active_frac": min(1.0, len(active) / span_h),
                              "night_share": float(by_h[by_h.index < 6].sum() / max(by_h.sum(), 1)),
                              "peakiness": float(by_h.max() / max(by_h.sum(), 1)),
                              "per_active_h": float(active["bytes"].mean()) if len(active) else 0.0})
        m["data_points"] = len(feats)
        if len(feats) >= 4:
            from sklearn.cluster import KMeans
            from sklearn.preprocessing import StandardScaler
            F = pd.DataFrame(feats)
            X = np.column_stack([np.log10(F["total"] + 1), F["active_frac"], F["night_share"], F["peakiness"],
                                 np.log10(F["per_active_h"] + 1)])
            k = 3 if len(F) >= 6 else 2
            km = KMeans(n_clusters=k, n_init=20, random_state=0).fit(StandardScaler().fit_transform(X))
            F["c"] = km.labels_
            # name clusters from their members' real averages
            prof = F.groupby("c")[["total", "active_frac", "night_share", "peakiness"]].mean()
            med_total = F["total"].median()

            def name(p):
                if p.night_share > 0.15 and p.peakiness < 0.08:
                    return "Always-on background (cameras / IoT)"
                if p.peakiness > 0.2:
                    return "Bursty (big sessions at set times)"
                return "Heavy daily users" if p.total >= med_total else "Light / occasional"
            F["label"] = F["c"].map({c: name(p) for c, p in prof.iterrows()})
            res["clusters"] = F.drop(columns=["c"]).sort_values("total", ascending=False).to_dict("records")
            m["status"] = "active"
        else:
            m["status"] = "learning"
        models.append(m)
        return res, models

    # ---------------------------------------------------------------- all
    def build(self, state: dict, names: dict, force: bool = False) -> dict:
        if self._cache and not force and time.time() - self._cache_at < 60:
            return self._cache
        t0 = time.time()
        wan = state.get("router_wan") or {}
        up_s = (state.get("router_system") or {}).get("uptime_s")
        settings = self.history.get_settings()
        fc, m_fc = self.forecast(wan, up_s)
        lat, m_lat = self.latency()
        dev, m_dev = self.devices(names)
        month = self.month(fc.get("daily_rate") or 0, settings) if fc.get("forecast") else None
        out = {"forecast": fc, "month": month, "latency": lat, "devices": dev, "settings": settings,
               "models": [m_fc] + m_lat + m_dev, "at": time.time(), "took_s": round(time.time() - t0, 2)}
        out = _clean(out)
        # a build made before the first router reading is incomplete: don't keep it cached
        self._cache, self._cache_at = out, (time.time() if fc.get("method") != "none" else 0.0)
        return out


def _clean(o):
    """JSON-safe: numpy types -> python, NaN/inf -> None."""
    if isinstance(o, dict):
        return {str(k): _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, (np.floating, float)):
        f = float(o)
        return None if math.isnan(f) or math.isinf(f) else f
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.bool_):
        return bool(o)
    return o
