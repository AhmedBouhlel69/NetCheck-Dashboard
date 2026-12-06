"""4G/5G (NSA) radio readings from the router's own status page.

The router's web interface (vendor LuCI endpoint admin/status/get_sim_detail) reports the serving 4G (LTE) anchor
cell, the 5G (NR) leg, whether the two are paired (EN-DC), CQI and modulation. ubus' `ril` object holds the same
data but the `admin` account isn't allowed to read it.

Only radio fields are kept: the endpoint also returns SIM and device identifiers (IMEI, ICCID), which are dropped.
"""
import json
import re
import time
from datetime import datetime

# LTE: (band, first EARFCN, last EARFCN, DL low MHz)
_LTE = [(1, 0, 599, 2110), (3, 1200, 1949, 1805), (7, 2750, 3449, 2620), (8, 3450, 3799, 925), (20, 6150, 6449, 791),
        (28, 9210, 9659, 758), (32, 9920, 10359, 1452), (38, 37750, 38249, 2570), (40, 38650, 39649, 2300),
        (41, 39650, 41589, 2496)]
# NR: (band, DL low MHz, DL high MHz); order matters where bands overlap (n78 before n77, n7 before n41)
_NR = [("n28", 758, 803), ("n20", 791, 821), ("n8", 925, 960), ("n3", 1805, 1880), ("n1", 2110, 2170),
       ("n40", 2300, 2400), ("n7", 2620, 2690), ("n41", 2496, 2690), ("n78", 3300, 3800), ("n77", 3300, 4200)]

# signal grades used by most operators and modem tools (same scale for the 4G anchor and the 5G leg)
_GRADES = {"rsrp": (-80, -90, -100), "rsrq": (-10, -15, -20), "sinr": (20, 13, 0)}
GRADE_NAMES = ("excellent", "good", "fair", "poor")


def grade(metric: str, v: float | None) -> str | None:
    if v is None:
        return None
    for name, limit in zip(GRADE_NAMES, _GRADES[metric]):
        if v >= limit:
            return name
    return "poor"


def lte_band(earfcn: int | None) -> tuple[int | None, float | None]:
    if earfcn is None:
        return None, None
    for band, lo, hi, f0 in _LTE:
        if lo <= earfcn <= hi:
            return band, round(f0 + 0.1 * (earfcn - lo), 1)
    return None, None


def nr_freq(arfcn: int | None) -> float | None:
    if arfcn is None:
        return None
    if arfcn < 600000:
        return round(0.005 * arfcn, 1)
    if arfcn < 2016667:
        return round(3000 + 0.015 * (arfcn - 600000), 1)
    return round(24250.08 + 0.06 * (arfcn - 2016667), 1)


def nr_band(arfcn: int | None) -> str | None:
    f = nr_freq(arfcn)
    return next((b for b, lo, hi in _NR if f is not None and lo <= f <= hi), None)


def _num(v) -> float | None:
    if v is None:
        return None
    m = re.fullmatch(r"\s*(-?\d+(?:\.\d+)?)\s*", str(v))
    return float(m.group(1)) if m else None


def _int(v) -> int | None:
    n = _num(v)
    return int(n) if n is not None else None


def parse(info: dict) -> dict:
    """internet_info (dict) -> normalized reading. Missing values stay None."""
    now = time.time()
    earfcn, arfcn = _int(info.get("arfcn4G") or info.get("lte_earfcn_nbr")), _int(info.get("arfcn5G") or info.get("nr_arfcn_nbr"))
    band4, mhz4 = lte_band(earfcn)
    lte = {"band": band4 or _int(info.get("band4G")), "mhz": mhz4, "earfcn": earfcn, "pci": _int(info.get("pci")),
           "cell": info.get("cid") or None, "enb": info.get("eNodeB") or None, "tac": info.get("tac") or None,
           "rsrp": _num(info.get("rsrp")), "rsrq": _num(info.get("rsrq")),
           "sinr": _num(info.get("sinr")) if _num(info.get("sinr")) is not None else _num(info.get("snr")),
           "rssi": _num(info.get("rssi"))}
    nr = {"band": nr_band(arfcn) or (f"n{info['band']}" if info.get("band") and str(info.get("endc")) == "1" else None),
          "mhz": nr_freq(arfcn), "arfcn": arfcn, "pci": _int(info.get("nr_pci_nbr")),
          "rsrp": _num(info.get("nr_rsrp_nbr")), "rsrq": _num(info.get("nr_rsrq_nbr")), "sinr": _num(info.get("nr_sinr_nbr"))}
    for leg in (lte, nr):
        leg["grades"] = {m: grade(m, leg[m]) for m in ("rsrp", "rsrq", "sinr")}
    has_nr = nr["rsrp"] is not None or nr["sinr"] is not None
    endc = str(info.get("endc")) == "1"
    return {"at": now, "mode": info.get("radiomode") or info.get("network_type"), "net": info.get("network_type"),
            "endc": endc, "operator": info.get("operator"), "cqi": _int(info.get("cqi")),
            "ca": info.get("caBand") or None, "bandwidth": info.get("caBandwidth") or info.get("bandwidth") or None,
            "mod_dl": info.get("caDL") or None, "mod_ul": info.get("caUL") or None,
            "lte": lte, "nr": nr if (has_nr or endc) else None}


def read(router) -> dict:
    d = router.web_get("admin/status/get_sim_detail", {"status": 1}, timeout=10)
    info = d.get("internet_info") or {}
    if isinstance(info, str):
        info = json.loads(info or "{}")
    return parse(info)


def report(hist, hours: int = 24) -> dict:
    """Timeline, link events and how latency/loss differ by radio state (quality samples matched to readings)."""
    import pandas as pd
    now = time.time()
    rad = pd.DataFrame(hist.radio(now - 7 * 86400))
    # scale: the grade thresholds, so the page can explain each grade ("fair: 0 to 13 dB")
    out = {"series": [], "events": [], "compare": [], "stats": {}, "scale": {"names": GRADE_NAMES, **_GRADES}}
    if rad.empty:
        return out
    rad = rad.sort_values("ts")
    day = rad[rad["ts"] >= now - hours * 3600].copy()
    if not day.empty:
        day["t"] = pd.to_datetime([datetime.fromtimestamp(x) for x in day["ts"]])  # local time, like the other charts
        b = day.set_index("t")[["lte_sinr", "nr_sinr", "lte_rsrp", "nr_rsrp", "endc"]].resample("2min").agg(
            {"lte_sinr": "median", "nr_sinr": "median", "lte_rsrp": "median", "nr_rsrp": "median", "endc": "mean"})
        out["series"] = [{"t": t.strftime("%Y-%m-%d %H:%M"), **{k: (None if pd.isna(v) else round(float(v), 2)) for k, v in r.items()}}
                         for t, r in b.iterrows()]
        out["stats"] = {"paired_pct": round(100 * day["endc"].mean(), 1), "readings": int(len(day)),
                        "lte_sinr": _med(day["lte_sinr"]), "nr_sinr": _med(day["nr_sinr"]),
                        "lte_rsrp": _med(day["lte_rsrp"]), "nr_rsrp": _med(day["nr_rsrp"])}
    # events: 5G leg lost/regained, 4G anchor cell changes (only gaps < 2 min count: NetCheck not running isn't an event)
    ev, prev = [], None
    for r in day.itertuples() if not day.empty else []:
        if prev is not None and r.ts - prev.ts < 120:
            if prev.endc and not r.endc:
                ev.append({"t": r.ts, "kind": "5g_lost", "text": "5G leg dropped: 4G only"})
            elif not prev.endc and r.endc:
                ev.append({"t": r.ts, "kind": "5g_back", "text": "5G leg paired again"})
            # cell ID only: this router's PCI fields rotate between readings of the same cell, so they can't mark handovers
            if prev.cell and r.cell and prev.cell != r.cell:
                ev.append({"t": r.ts, "kind": "cell", "text": f"4G anchor moved to another cell ({prev.cell} → {r.cell})"})
        prev = r
    out["events"] = ev[-60:]
    out["stats"].update(drops=sum(1 for e in ev if e["kind"] == "5g_lost"),
                        handovers=sum(1 for e in ev if e["kind"] == "cell"))
    # latency/loss per radio state: each 30-s quality sample gets the reading taken just before it
    q = pd.DataFrame(hist.quality(now - 7 * 86400), columns=["ts", "rtt_gw", "rtt", "jitter", "loss", "down", "up", "devices"])
    if q.empty:
        return out
    m = pd.merge_asof(q.sort_values("ts"), rad[["ts", "endc", "lte_sinr", "nr_sinr"]], on="ts",
                      direction="backward", tolerance=60).dropna(subset=["endc"])
    m = m[m["rtt_gw"].notna()]  # this PC reached the router: the Wi-Fi hop isn't the problem in these samples
    groups = [("5G paired (EN-DC)", m["endc"] == 1), ("4G only", m["endc"] == 0),
              ("5G leg SINR 0 dB or better", (m["endc"] == 1) & (m["nr_sinr"] >= 0)),
              ("5G leg SINR below 0 dB", (m["endc"] == 1) & (m["nr_sinr"] < 0)),
              ("4G anchor SINR 0 dB or better", m["lte_sinr"] >= 0), ("4G anchor SINR below 0 dB", m["lte_sinr"] < 0)]
    for label, mask in groups:
        g = m[mask]
        if len(g) < 20:  # under 10 minutes of samples says nothing
            continue
        r = g["rtt"].dropna()
        out["compare"].append({"label": label, "samples": int(len(g)), "share": round(100 * len(g) / len(m), 1),
                               "median": _med(r), "p90": round(float(r.quantile(0.9)), 1) if len(r) else None,
                               "loss": round(float(g["loss"].mean()), 2)})
    out["stats"]["matched"] = int(len(m))
    return out


def _med(s):
    s = s.dropna()
    return round(float(s.median()), 1) if len(s) else None


def summary(r: dict | None) -> str | None:
    """One line for findings and notifications."""
    if not r:
        return None
    lte, nr = r["lte"], r.get("nr") or {}
    s = f"4G anchor B{lte['band']}: RSRP {lte['rsrp']:.0f} dBm, SINR {lte['sinr']:.0f} dB ({lte['grades']['sinr']})" \
        if lte.get("rsrp") is not None and lte.get("sinr") is not None else "4G anchor: no reading"
    if nr.get("sinr") is not None:
        rsrp = f"RSRP {nr['rsrp']:.0f} dBm, " if nr.get("rsrp") is not None else ""
        s += f"; 5G leg {nr['band'] or ''}: {rsrp}SINR {nr['sinr']:.0f} dB ({nr['grades']['sinr']})"
    s += "; 5G paired" if r.get("endc") else "; 4G only (no 5G leg)"
    return s
