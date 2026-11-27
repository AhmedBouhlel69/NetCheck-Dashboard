"""Wi-Fi channel advisor from this PC's own scan (`netsh wlan show networks mode=bssid`).

The router can't be asked: on this MediaTek firmware `iwinfo.info`/`iwinfo.scan` stall the router's API for 10+ s.
Windows only allows the scan when Location is on (Settings > Privacy & security > Location).
"""
import re

from .scanner import run

BLOCKED_HINT = "location permission"
# 5 GHz 80 MHz blocks (channel -> block) and which channels need radar detection (DFS)
_BLOCKS_5 = [(36, 48), (52, 64), (100, 112), (116, 128), (132, 144), (149, 161), (165, 177)]
_DFS = set(range(52, 145))


def scan() -> dict:
    """{"blocked": bool, "networks": [{ssid, bssid, signal, band, channel, radio, util}]}"""
    out = run(["netsh", "wlan", "show", "networks", "mode=bssid"], timeout=15)
    if BLOCKED_HINT in out.lower():
        return {"blocked": True, "networks": []}
    return {"blocked": False, "networks": parse(out)}


def connected() -> dict:
    out = run(["netsh", "wlan", "show", "interfaces"], timeout=10)
    if BLOCKED_HINT in out.lower():
        return {}
    kv = {}
    for line in out.splitlines():
        m = re.match(r"\s*([^:]+?)\s*:\s*(.*)$", line)
        if m:
            kv.setdefault(m.group(1).strip().lower(), m.group(2).strip())
    return {"ssid": kv.get("ssid"), "bssid": (kv.get("bssid") or kv.get("ap bssid") or "").lower() or None,
            "band": kv.get("band"), "channel": _int(kv.get("channel")), "signal": _pct(kv.get("signal"))}


def _int(v):
    m = re.search(r"\d+", v or "")
    return int(m.group()) if m else None


def _pct(v):
    m = re.search(r"(\d+)\s*%", v or "")
    return int(m.group(1)) if m else None


def parse(text: str) -> list[dict]:
    nets, ssid, cur = [], None, None
    for line in text.splitlines():
        s = line.strip()
        m = re.match(r"SSID \d+\s*:\s*(.*)$", s)
        if m:
            ssid = m.group(1).strip()
            continue
        m = re.match(r"BSSID \d+\s*:\s*([0-9a-fA-F:]{17})", s)
        if m:
            cur = {"ssid": ssid or "(hidden)", "bssid": m.group(1).lower(), "signal": None, "band": None,
                   "channel": None, "radio": None, "util": None}
            nets.append(cur)
            continue
        if not cur or ":" not in s:
            continue
        k, v = [x.strip() for x in s.split(":", 1)]
        k = k.lower()
        if k == "signal":
            cur["signal"] = _pct(v)
        elif k == "band":
            cur["band"] = "2.4 GHz" if v.startswith("2.4") else "5 GHz" if v.startswith("5") else "6 GHz" if v.startswith("6") else v
        elif k == "channel":
            cur["channel"] = _int(v)
        elif k == "radio type":
            cur["radio"] = v
        elif k == "channel utilization":
            m2 = re.search(r"\((\d+)\s*%\)", v)
            cur["util"] = int(m2.group(1)) if m2 else None
    for n in nets:  # older Windows builds don't print "Band"
        if not n["band"] and n["channel"]:
            n["band"] = "2.4 GHz" if n["channel"] <= 14 else "5 GHz"
    return nets


def _block5(ch: int) -> tuple[int, int] | None:
    return next((b for b in _BLOCKS_5 if b[0] <= ch <= b[1]), None)


def advise(nets: list[dict], own_ssids: set[str]) -> dict:
    """Score channels by how loudly other networks overlap them. Lower score = quieter."""
    own = [n for n in nets if n["ssid"] in own_ssids]
    others = [n for n in nets if n["ssid"] not in own_ssids and n["channel"]]
    res = {"own": own, "others": len(others), "bands": {}}
    # 2.4 GHz: 20 MHz channels overlap up to 4 channels away; only 1, 6 and 11 don't overlap each other
    o24 = [n for n in others if n["band"] == "2.4 GHz"]
    score24 = {c: round(sum((n["signal"] or 0) * max(0.0, 1 - abs(n["channel"] - c) / 5) for n in o24))
               for c in (1, 6, 11)}
    cur24 = next((n["channel"] for n in own if n["band"] == "2.4 GHz"), None)
    res["bands"]["2.4 GHz"] = {"current": cur24, "scores": score24, "networks": len(o24),
                               "best": min(score24, key=score24.get) if o24 else None,
                               "current_score": round(sum((n["signal"] or 0) * max(0.0, 1 - abs(n["channel"] - cur24) / 5)
                                                          for n in o24)) if cur24 else None}
    # 5 GHz: count networks sharing the same 80 MHz block (that's what a Wi-Fi 6 router uses)
    o5 = [n for n in others if n["band"] == "5 GHz"]
    score5 = {}
    for lo, hi in _BLOCKS_5:
        score5[f"{lo}-{hi}"] = sum(n["signal"] or 0 for n in o5 if lo <= n["channel"] <= hi)
    cur5 = next((n["channel"] for n in own if n["band"] == "5 GHz"), None)
    cb = _block5(cur5) if cur5 else None
    # prefer 36-48 (allowed everywhere, no radar checks); DFS blocks can be forced off by radar;
    # 149+ isn't allowed in every country (the router only offers it where it is)
    penalty = {k: (15 if int(k.split("-")[0]) in _DFS else 10 if int(k.split("-")[0]) >= 149 else 0) for k in score5}
    best5 = min(score5, key=lambda k: score5[k] + penalty[k]) if o5 else None
    res["bands"]["5 GHz"] = {"current": cur5, "current_block": f"{cb[0]}-{cb[1]}" if cb else None,
                             "current_score": score5.get(f"{cb[0]}-{cb[1]}") if cb else None,
                             "scores": score5, "networks": len(o5), "best": best5,
                             "best_note": ("needs radar detection (DFS): the router may briefly switch away if it detects radar"
                                           if best5 and int(best5.split("-")[0]) in _DFS else
                                           "only if your router lists these channels (not allowed in every country)"
                                           if best5 and int(best5.split("-")[0]) >= 149 else None),
                             "dfs": bool(cur5 and cur5 in _DFS)}
    return res
