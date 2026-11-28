"""Statistics and ML models over NetCheck's recorded history.

Models (each reports its own status, data used, accuracy and how its output is explained - see explain.py -
so nothing pretends to know more than it does):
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

from . import explain
from .history import History
from .usage import UsageTracker

MB = 1e6


def _fmtb(b: float) -> str:
    for u in ("B", "KB", "MB", "GB"):
        if abs(b) < 1000 or u == "GB":
            return f"{b:.0f} {u}" if u == "B" or abs(b) >= 100 else f"{b:.1f} {u}"
        b /= 1000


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
            rows_f, shown = [], []  # inputs of each future hour, kept for the SHAP explanation

            def lag(ts, col):  # what an input was, for display: measured, an earlier forecast, or the average fill
                v = known.get(ts)
                if v is None:
                    return {"bytes": float(np.expm1(fill[col])), "src": "average"}
                return {"bytes": float(np.expm1(v)), "src": "forecast" if ts >= cur_hour else "measured"}
            for t in future:
                prev6 = [known.get(t - k * H) for k in range(1, 7)]
                prev6 = [v for v in prev6 if v is not None]
                row = {"hs": np.sin(2 * np.pi * t.hour / 24), "hc": np.cos(2 * np.pi * t.hour / 24),
                       "dow": t.dayofweek, "wkend": int(t.dayofweek >= 5),
                       "lag1": known.get(t - H), "lag2": known.get(t - 2 * H), "lag24": known.get(t - 24 * H),
                       "roll6": np.mean(prev6) if len(prev6) >= 2 else None}
                f = pd.DataFrame([row], columns=X.columns).astype(float).fillna(fill)
                n_fc = sum(1 for k in range(1, 7) if t - k * H >= cur_hour)
                shown.append({"Hour of day": {"text": f"{t.hour:02d}:00"},
                              "Day of week": {"text": t.strftime("%A") + (" (weekend)" if t.dayofweek >= 5 else "")},
                              "Usage 1 h before": lag(t - H, "lag1"), "Usage 2 h before": lag(t - 2 * H, "lag2"),
                              "Same hour yesterday": lag(t - 24 * H, "lag24"),
                              "Average of the 6 h before": {"bytes": float(np.expm1(f["roll6"].iloc[0])),
                                                            "src": "average" if row["roll6"] is None else
                                                            "measured" if not n_fc else "forecast" if n_fc == 6 else "partly forecast"}})
                rows_f.append(f)
                for q, mdl in models.items():
                    preds[q].append(float(np.expm1(mdl.predict(f)[0])))
                known[t] = np.log1p(preds[0.5][-1])  # recursive: today's prediction feeds the next hour's lags
            yhat, lo, hi = preds[0.5], preds[0.1], preds[0.9]
            method = "trained model"
            model["status"] = "active"
            try:
                xai = explain.forecast(models[0.5], X[mask].fillna(fill), pd.concat(rows_f), shown)
            except Exception as e:  # an explanation must never break the forecast itself
                print("forecast explanation failed:", e)
                xai = None
            model["explain"] = "SHAP (TreeExplainer)" if xai else None
        else:
            # fallback: router's long-run average rate, shaped by any hour-of-day pattern already seen
            base = prior_rate or (observed.mean() if n else None)
            if base is None:
                return {"method": "none", "history": [], "forecast": []}, dict(model, status="learning")
            prior = base
            w = n / 48 if n >= 6 else 0.0  # trust what NetCheck measured more as it measures more
            if w:
                base = w * observed.mean() + (1 - w) * base
            yhat = [base] * 24
            lo, hi = [base * 0.4] * 24, [base * 1.8] * 24
            method = "router average since boot" + (" blended with measured hours" if n >= 6 else "")
            model["status"] = "fallback"
            # no trained model to explain yet: the forecast is a formula, so show the formula with its numbers
            xai = {"method": "formula", "per_hour": float(base), "prior": float(prior), "prior_src": "router" if prior_rate else "measured",
                   "measured": float(observed.mean()) if n else None, "weight": round(w, 3), "measured_hours": n}
            model["explain"] = "formula shown"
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
            "explain": xai,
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
        iso = X = None
        med_rtt = float(feat["rtt"].median())
        out["typical"] = {"rtt": med_rtt, "jitter": float(feat["jitter"].median()), "loss": float(df["loss"].mean()),
                          "rtt_gw": float(feat["rtt_gw"].median())}  # 7-day normal, for "450 ms (normally 60 ms)"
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
            df["anom"] = (feat["rtt"] > 3 * med_rtt) | (df["loss"] >= 50)
            m["status"] = "learning"
            out["anomaly_rule"] = f"latency over 3× the median ({med_rtt:.0f} ms) or at least 50% packet loss"
            m["explain"] = "rule shown"
        models.append(m)
        # group anomalous samples into events
        events, cur = [], None
        for r in df[df["anom"]].itertuples():
            rtt = 2000.0 if pd.isna(r.rtt) else r.rtt
            gw = 0.0 if pd.isna(r.rtt_gw) else r.rtt_gw
            jit = 0.0 if pd.isna(r.jitter) else r.jitter
            if cur and r.ts - cur["end"] <= 90:
                cur["end"] = r.ts
                cur["n"] += 1
                cur["worst"] = max(cur["worst"], rtt)
                cur["loss"] = max(cur["loss"], r.loss)
                cur["gw"] = max(cur["gw"], gw)
                cur["jit"] = max(cur["jit"], jit)
                cur["rows"].append(r.Index)
            else:
                cur = {"start": r.ts, "end": r.ts, "n": 1, "worst": rtt, "loss": r.loss, "gw": gw, "jit": jit, "rows": [r.Index]}
                events.append(cur)
        for e in events:
            e["kind"] = ("Internet outage" if e["loss"] >= 100 else "Wi-Fi hop spike (PC ↔ router)" if e["gw"] > 50
                         else "Packet loss burst" if e["loss"] > 0 else "Mobile network latency spike")
        recent = [e for e in events if e["start"] >= time.time() - 86400]
        for e in recent:
            e["severity"] = (1000 if e["loss"] >= 100 else 0) + e["loss"] * 5 + e["worst"] / 10 + e["n"] * 5
        out["events"] = sorted(sorted(recent, key=lambda e: -e["severity"])[:15], key=lambda e: e["start"])
        # SHAP: which measurements made each incident stand out, and what drives anomalies overall (7 days)
        if iso is not None and df["anom"].any():
            try:
                anom = np.flatnonzero(df["anom"].values)
                # every sample of the incidents shown, plus a uniform sample of all anomalies for the overall drivers
                sample = np.random.RandomState(0).choice(anom, min(len(anom), 300), replace=False)
                rows = np.union1d(sample, [r for e in out["events"] for r in e["rows"]]).astype(int)
                push = explain.anomaly_pushes(iso, X[rows])
                if push is not None:
                    at = {r: i for i, r in enumerate(rows)}
                    for e in out["events"]:
                        e["why"] = [s for s in explain.shares(push[[at[r] for r in e["rows"]]]) if s["share"] >= 0.05][:3]
                    out["anomaly_drivers"] = {"shares": explain.shares(push[[at[r] for r in sample]]), "samples": int(len(sample)),
                                              "of": int(len(anom)), "method": "SHAP · TreeExplainer (exact)"}
                    m["explain"] = "SHAP (TreeExplainer)"
            except Exception as ex:
                print("anomaly explanation failed:", ex)
        for e in events:
            e.pop("rows", None)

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
            # a one-input linear model explains itself exactly: latency = idle baseline + slope x traffic
            m.update(status="active", accuracy=round(max(r2, 0) * 100), explain="exact: baseline + slope × traffic")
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
            p90, loss = (float(r.quantile(0.9)) if len(r) else None), float(grp["loss"].mean())
            hours.append({"hour": int(h), "n": int(len(grp)), "median": float(r.median()) if len(r) else None,
                          "p90": p90, "loss": loss, "score": p90 + 20 * loss if p90 is not None else None})
        out["hours"] = hours
        good_hours = [h for h in hours if h["n"] >= 20 and h["p90"] is not None]
        m = {"name": "Best hours", "kind": "per-hour latency distribution", "data_points": len(good_hours),
             "needed": 6, "unit": "hours of day covered", "explain": "ranking score shown per hour"}
        if len(good_hours) >= 6:
            best = sorted(good_hours, key=lambda h: h["score"])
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
             "data_points": int(df.groupby("mac").size().max()) if not df.empty else 0, "unit": "hours per device",
             "explain": "z-score arithmetic shown per alert"}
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
                                      "typical": float(med), "z": round(float(z), 1), "spread": float(mad), "n_base": int(len(base)),
                                      "baseline": "same hour on other days" if len(same) >= 3 else "all hours",
                                      "night": t.hour < 6})
        res["anomalies"] = sorted(anoms, key=lambda a: -a["z"])[:10]
        m["status"] = "active" if m["data_points"] >= 24 else "learning"
        models.append(m)

        # --- 6. behaviour clustering
        m = {"name": "Device behavior clusters", "kind": "KMeans on usage-pattern features", "needed": 4,
             "unit": "devices with 3+ hours of data", "explain": "distance-margin attribution per device"}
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
            Xs = StandardScaler().fit_transform(X)
            km = KMeans(n_clusters=k, n_init=20, random_state=0).fit(Xs)
            F["c"] = km.labels_
            # name clusters from their members' real averages (and say which rule gave the name)
            prof = F.groupby("c")[["total", "active_frac", "night_share", "peakiness"]].mean()
            med_total = F["total"].median()

            def name(p):
                if p.night_share > 0.15 and p.peakiness < 0.08:
                    return ("Always-on background (cameras / IoT)", f"the group uses {p.night_share:.0%} of its data at night "
                            f"(over 15%) and its busiest hour holds only {p.peakiness:.0%} of a day (under 8%)")
                if p.peakiness > 0.2:
                    return "Bursty (big sessions at set times)", f"the group's busiest hour holds {p.peakiness:.0%} of a day's data (over 20%)"
                return (("Heavy daily users", f"the group averages {_fmtb(p.total)}, at or above the median device ({_fmtb(med_total)})")
                        if p.total >= med_total else
                        ("Light / occasional", f"the group averages {_fmtb(p.total)}, below the median device ({_fmtb(med_total)})"))
            named = {c: name(p) for c, p in prof.iterrows()}
            F["label"] = F["c"].map(lambda c: named[c][0])
            F["label_why"] = F["c"].map(lambda c: named[c][1])
            # why each device landed in its group: per-feature share of the distance margin (see explain.kmeans_margins)
            feat_names = ["Total data", "Hours active", "Night share", "Busiest-hour share", "Data per active hour"]
            raw = F[["total", "active_frac", "night_share", "peakiness", "per_active_h"]].values
            whys, alts = [], []
            for i, (c2, share) in enumerate(explain.kmeans_margins(Xs, km.cluster_centers_, km.labels_)):
                top = [j for j in np.argsort(-share) if share[j] >= 0.1][:2]
                whys.append([{"f": feat_names[j], "share": float(share[j]), "value": float(raw[i, j]),
                              "dir": "high" if Xs[i, j] > 0 else "low"} for j in top])
                alts.append(named[c2][0])
            F["why"], F["alt"] = whys, alts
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
               "models": [m_fc] + m_lat + m_dev, "xai": {"shap": explain.available()},
               "at": time.time(), "took_s": round(time.time() - t0, 2)}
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
