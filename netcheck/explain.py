"""Explanations for NetCheck's models (explainable AI).

Tree models get SHAP values from shap.TreeExplainer, which is exact for tree ensembles (no sampling):
  - Usage forecaster (gradient boosting on log1p bytes): why each forecast hour is high or low, and which inputs
    matter most overall. SHAP values add up in log space, so each one is shown as a factor on the forecast:
    forecast + 1 B = (baseline + 1 B) x factor_1 x factor_2 x ...
  - Latency anomaly detector (IsolationForest): which measurements made each incident stand out. The explained
    output is the isolation path length (higher = more normal), so negative SHAP values push towards "anomaly".
  - Latency drivers (gradient boosting on median latency): how much each condition (traffic, Wi-Fi hop, 5G pairing,
    4G/5G SINR, time of day, devices online) adds to or removes from your latency, overall, per hour and right now.
    The model shows association, not proof of cause, and reports how well it fits so its explanations can be weighed.
  - Counterfactuals for incidents: would the sample have looked normal with its top driver at its usual value?
Models that are transparent already get an exact decomposition instead of SHAP:
  - Device behavior groups (KMeans): per-feature share of the margin between the squared distance to the
    next-nearest group's centre and to the device's own group's centre (the shares add up to 100%).
  - Load -> latency (linear), usage anomalies (z-score) and best hours (ranking score) carry their own numbers;
    the page shows the arithmetic.
shap is optional: without it these functions return None and the page simply shows no SHAP breakdown.
"""
import threading

import numpy as np

_shap, _shap_lock = None, threading.Lock()


def _lib():
    """Import shap on first use (it takes a few seconds), from the background training thread."""
    global _shap
    with _shap_lock:
        if _shap is None:
            try:
                import shap
                _shap = shap
            except Exception:  # missing or broken install: explanations off, models unaffected
                _shap = False
    return _shap or None


def available() -> bool:
    return _lib() is not None


def tree_shap(model, X) -> tuple[np.ndarray, float] | None:
    """SHAP values (rows x features) and the expected value, in the model's raw output units."""
    shap = _lib()
    if shap is None or len(X) == 0:
        return None
    ex = shap.TreeExplainer(model)
    sv = np.asarray(ex.shap_values(np.asarray(X, dtype=float)), dtype=float)
    return sv.reshape(len(X), -1), float(np.ravel(ex.expected_value)[0])


def _grouped(sv: np.ndarray, groups: dict[str, list[int]]) -> dict[str, np.ndarray]:
    # SHAP values are additive, so related columns (sin/cos of the hour) can be summed into one input
    return {g: sv[:, idx].sum(axis=1) for g, idx in groups.items()}


# ---------------------------------------------------------------- usage forecaster
FORECAST_GROUPS = {"Hour of day": ["hs", "hc"], "Day of week": ["dow", "wkend"], "Usage 1 h before": ["lag1"],
                   "Usage 2 h before": ["lag2"], "Same hour yesterday": ["lag24"], "Average of the 6 h before": ["roll6"]}


def forecast(model, X_train, X_future, values: list[dict]) -> dict | None:
    """model: the median (q=0.5) forecaster. values[i]: what each input was for future hour i, for display."""
    cols = list(X_train.columns)
    groups = {g: [cols.index(c) for c in cs] for g, cs in FORECAST_GROUPS.items()}
    bg = X_train.sample(min(len(X_train), 400), random_state=0)
    r_bg, r_f = tree_shap(model, bg), tree_shap(model, X_future)
    if r_bg is None or r_f is None:
        return None
    (sv_bg, base), (sv_f, _) = r_bg, r_f
    g_bg, g_f = _grouped(sv_bg, groups), _grouped(sv_f, groups)
    mean_abs = {g: float(np.abs(v).mean()) for g, v in g_bg.items()}
    tot = sum(mean_abs.values()) or 1.0
    importance = sorted(({"f": g, "share": v / tot, "factor": float(np.exp(v))} for g, v in mean_abs.items()),
                        key=lambda d: -d["share"])
    hours = []
    for i in range(len(X_future)):
        parts = [{"f": g, "phi": float(g_f[g][i]), "factor": float(np.exp(g_f[g][i])), "value": values[i].get(g)}
                 for g in groups]
        pred = base + sum(p["phi"] for p in parts)
        hours.append({"pred": float(np.expm1(pred)), "parts": sorted(parts, key=lambda p: -abs(p["phi"]))})
    check = float(np.abs(base + sv_f.sum(axis=1) - model.predict(X_future)).max())  # additivity, should be ~0
    # dependence: how the calendar inputs move the forecast on average (SHAP values grouped by the input's value)
    dep = {}
    for key, g, vals in (("hour", "Hour of day", bg.index.hour), ("dow", "Day of week", bg.index.dayofweek)):
        phi, v = g_bg[g], np.asarray(vals)
        dep[key] = [{"v": int(u), "factor": float(np.exp(phi[v == u].mean())), "n": int((v == u).sum())} for u in sorted(set(v))]
    return {"method": "SHAP · TreeExplainer (exact)", "base": float(np.expm1(base)), "importance": importance,
            "hours": hours, "dependence": dep, "additivity_error": check, "samples": len(bg)}


# ---------------------------------------------------------------- latency anomaly detector
ANOMALY_GROUPS = {"Internet latency": [0], "Jitter": [1], "Packet loss": [2], "Wi-Fi hop to router": [3],
                  "Time of day": [4, 5]}


def anomaly_pushes(iso, X: np.ndarray) -> np.ndarray | None:
    """Per row and input group: how much it pushed the sample towards 'anomaly' (>= 0), from SHAP."""
    r = tree_shap(iso, X)
    if r is None:
        return None
    g = _grouped(r[0], ANOMALY_GROUPS)
    return np.column_stack([np.clip(-g[k], 0, None) for k in ANOMALY_GROUPS])


def shares(push: np.ndarray) -> list[dict]:
    """Average pushes -> each input's share of what made the samples stand out (sums to 1)."""
    m = push.mean(axis=0) if push.ndim == 2 else push
    tot = float(m.sum()) or 1.0
    return sorted(({"f": f, "share": float(v / tot)} for f, v in zip(ANOMALY_GROUPS, m)), key=lambda d: -d["share"])


def counterfactual(iso, x: np.ndarray, why: list[dict], typical: np.ndarray) -> dict | None:
    """Would this sample have looked normal if its top drivers had been at their typical values?
    Resets the strongest driver, then the next one, until the IsolationForest calls it normal (max 2)."""
    x, fixed = x.copy(), []
    for w in why[:2]:
        for j in ANOMALY_GROUPS[w["f"]]:
            x[j] = typical[j]
        fixed.append(w["f"])
        if iso.predict(x[None])[0] == 1:
            return {"fixed": fixed, "normal": True}
    return {"fixed": fixed, "normal": False} if fixed else None


# ---------------------------------------------------------------- latency drivers (root cause)
DRIVER_GROUPS = {"Network traffic": ["mbps"], "Wi-Fi hop to router": ["rtt_gw"], "5G paired": ["endc"],
                 "4G signal (SINR)": ["lte_sinr"], "5G signal (SINR)": ["nr_sinr"], "Time of day": ["hs", "hc"],
                 "Devices online": ["devices"]}


def grouped_ms(model, X, groups: dict[str, list[str]]) -> tuple[np.ndarray, float] | None:
    """SHAP values of a latency model, summed per input group: rows x groups, in ms, plus the baseline (ms)."""
    r = tree_shap(model, X)
    if r is None:
        return None
    sv, base = r
    cols = list(X.columns)
    return np.column_stack([sv[:, [cols.index(c) for c in cs]].sum(axis=1) for cs in groups.values()]), base


# ---------------------------------------------------------------- device behavior groups (KMeans)
def kmeans_margins(Xs: np.ndarray, centers: np.ndarray, labels: np.ndarray) -> list[tuple[int, np.ndarray]]:
    """For each device: the next-nearest group and each feature's share of the margin that keeps it in its own.

    margin = |x - c_other|^2 - |x - c_own|^2 = sum_j [(x_j - c_other_j)^2 - (x_j - c_own_j)^2]  (exact, > 0)
    A positive share means the feature argues for the device's own group, a negative one for the other group.
    """
    out = []
    for x, c in zip(Xs, labels):
        d = ((centers - x) ** 2).sum(axis=1)
        d[c] = np.inf
        c2 = int(d.argmin())
        m = (x - centers[c2]) ** 2 - (x - centers[c]) ** 2
        out.append((c2, m / max(float(m.sum()), 1e-9)))
    return out
