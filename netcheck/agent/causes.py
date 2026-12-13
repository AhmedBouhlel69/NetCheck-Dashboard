"""Rule based cause checks for a bounded investigation window.

Confidence is assigned here, without a language model:

* high: one cause has direct, time-aligned evidence, nothing against it, and no rival with real support;
* medium: a likely cause has gaps, evidence is mixed, or two causes fit together;
* low: the best explanation is indirect;
* undetermined: no cause stands out or the required measurements are missing.

Evidence in the two minutes before onset and the first two minutes of an
incident is considered current. Earlier evidence in the five minute context
can help, but contributes less. Evidence that starts after the incident ends
is never treated as its cause.
"""
from __future__ import annotations

import json
import re
import statistics
from dataclasses import dataclass, field
from typing import Any

from .evidence import Evidence, EvidenceSet
from .label import CAUSES

MEM_LOW_MB = 50
CONN_SPIKE = 4.0
CT_SLOW_MS = 1000
GW_SLOW_MS = 20
SINR_DROP_DB = 5
BUSY_SPEED_SHARE = 0.70
AFTER_START_S = 120
RECENT_BEFORE_S = 120
OLD_EVIDENCE_WEIGHT = 0.25
RESTART_BEFORE_S = 300     # the minutes after a router restart belong to the restart (re-attaching to the mobile network)
RESTART_AT_ONSET_S = 30    # a restart this soon after the start is still the start of the outage
NETCHECK_RESTART_S = 120   # NetCheck's first pings after it starts are not a measurement of the network
STRONG_SCORE = 2.0         # below this, and without direct evidence, a cause is a hint and never the verdict
HIGH_RIVAL_SCORE = 1.0     # a rival cause with this much support keeps the verdict below high confidence
_REQUESTED = re.compile(r"restart(?:ed)? from netcheck|reboot router", re.I)


@dataclass
class Hypothesis:
    cause: str
    score: float = 0.0
    supporting: list[str] = field(default_factory=list)
    contradicting: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)
    support_reasons: list[str] = field(default_factory=list)  # code-written sentences only, for the narrator
    direct: bool = False
    _weights: dict[str, float] = field(default_factory=dict, repr=False)

    def support(self, evidence: Evidence | list[Evidence], reason: str, score: float,
                direct: bool = False) -> None:
        items = evidence if isinstance(evidence, list) else [evidence]
        self.supporting.extend(row.id for row in items if row.id not in self.supporting)
        self.score += score
        self.direct = self.direct or direct
        if reason and reason not in self.reasons:
            self.reasons.append(reason)
        if reason and reason not in self.support_reasons and score >= 1.0:
            # findings only (hints stay in reasons), strongest first, so the narrator and the template lead with the main finding
            self._weights[reason] = score
            self.support_reasons.append(reason)
            self.support_reasons.sort(key=lambda r: -self._weights.get(r, 0.0))

    def against(self, evidence: Evidence | list[Evidence], reason: str) -> None:
        items = evidence if isinstance(evidence, list) else [evidence]
        self.contradicting.extend(row.id for row in items if row.id not in self.contradicting)
        if reason and reason not in self.reasons:
            self.reasons.append(reason)

    def need(self, description: str) -> None:
        if description not in self.missing:
            self.missing.append(description)

    def to_dict(self) -> dict[str, Any]:
        return {"cause": self.cause, "score": round(self.score, 2), "direct": self.direct,
                "supporting_evidence": list(self.supporting), "contradicting_evidence": list(self.contradicting),
                "missing": list(self.missing), "reasons": list(self.reasons),
                "support_reasons": list(self.support_reasons)}


def _by_metric(data: EvidenceSet, source: str, metric: str) -> list[Evidence]:
    return data.metric(source, metric)


def _number(row: Evidence) -> float | None:
    try:
        return float(row.value) if row.value is not None else None
    except (TypeError, ValueError):
        return None


def _median(rows: list[Evidence]) -> float | None:
    values = [v for row in rows if (v := _number(row)) is not None]
    return statistics.median(values) if values else None


def _max(rows: list[Evidence]) -> float | None:
    values = [v for row in rows if (v := _number(row)) is not None]
    return max(values) if values else None


def _at(rows: list[Evidence], start: float, end: float) -> list[Evidence]:
    return [row for row in rows if start <= row.row_time <= end]


def _core(incident: dict, data: EvidenceSet) -> tuple[float, float, float]:
    start = float(incident["start"])
    end = incident.get("end")
    if end is None:
        end = data.end
    end = min(float(end), data.end)
    return start, end, min(end, start + AFTER_START_S)


def _effective_weight(row: Evidence, start: float) -> float:
    age = start - row.row_time
    if age <= RECENT_BEFORE_S:
        return 1.0
    if age <= 300:
        return OLD_EVIDENCE_WEIGHT
    return 0.0


def _usual(baseline: EvidenceSet) -> dict[str, float | None]:
    speeds = _by_metric(baseline, "speedtests", "download")
    traffic = _by_metric(baseline, "quality", "wan_down")
    connections = _by_metric(baseline, "router_health", "connection_count")
    free_memory = _by_metric(baseline, "router_health", "memory_available")
    sinr = _by_metric(baseline, "radio", "nr_sinr")
    gw = _by_metric(baseline, "quality", "router_rtt")
    # quality throughput is bytes/s; present baseline speeds as Mb/s.
    traffic_mbps = [v * 8 / 1_000_000 for row in traffic if (v := _number(row)) is not None]
    return {
        "download_mbps": _median(speeds),
        "download_p90_mbps": _percentile(traffic_mbps, 0.90),
        "connection_count": _median(connections),
        "memory_available_bytes": _median(free_memory),
        "nr_sinr_db": _median(sinr),
        "router_rtt_ms": _median(gw),
    }


def _percentile(values: list[float], quantile: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, int((len(ordered) - 1) * quantile)))]


def _event_data(row: Evidence | None) -> dict:
    if row is None:
        return {}
    try:
        value = json.loads(row.value) if isinstance(row.value, str) else row.value
    except (ValueError, TypeError):
        return {}
    return value if isinstance(value, dict) else {}


def evaluate(incident: dict, evidence: EvidenceSet, baseline: EvidenceSet) -> tuple[list[Hypothesis], dict]:
    """Return hypotheses, strongest first, plus the measured baseline levels."""
    start, end, first_two_end = _core(incident, evidence)
    usual = _usual(baseline)
    hypotheses = {cause: Hypothesis(cause) for cause in CAUSES if cause != "unknown"}
    h = hypotheses

    qgw = _by_metric(evidence, "quality", "router_rtt")
    qinternet = _by_metric(evidence, "quality", "internet_rtt")
    qloss = _by_metric(evidence, "quality", "packet_loss")
    qdown = _by_metric(evidence, "quality", "wan_down")
    health = _by_metric(evidence, "router_health", "memory_available")
    hconn = _by_metric(evidence, "router_health", "connection_count")
    hread = _by_metric(evidence, "router_health", "read_latency")
    hfail = _by_metric(evidence, "router_health", "read_failures")
    hload = _by_metric(evidence, "router_health", "load_1m")
    radio_5g = _by_metric(evidence, "radio", "5g_active")
    nr_cell = _by_metric(evidence, "radio", "nr_cell")
    nr_sinr = _by_metric(evidence, "radio", "nr_sinr")
    stability = evidence.source("stability_events")
    app_runs = evidence.source("app_runs")

    # A reboot at or shortly before the start is the outage itself, or the router re-attaching
    # after it: that outweighs everything else measured then, since those readings are its
    # consequences. A reboot later inside the incident ended it; the cause is what led to it.
    # A restart after recovery is an outcome, not the incident's cause.
    restart_candidates = []
    for row in stability:
        if row.metric != "kind" or row.value != "reboot" or row.row_time < start - RESTART_BEFORE_S:
            continue
        if row.row_time > end:
            continue
        same_row = row.id.rsplit(":", 1)[0]
        details = next((item.value for item in stability
                        if item.id.startswith(same_row + ":") and item.metric == "detail"), "")
        data_row = next((item for item in stability
                         if item.id.startswith(same_row + ":") and item.metric == "data"), None)
        data = _event_data(data_row)
        cause_tag = str(data.get("cause", "")).lower()
        requested = bool(_REQUESTED.search(str(details))) or "requested" in cause_tag
        automatic = "automatic recovery" in str(details).lower() or cause_tag == "auto_recovery"
        strain = cause_tag in ("unexpected_strain", "low_memory", "high_load") or "memory" in str(details).lower()
        restart_candidates.append((row, requested, automatic, strain, details))
    for row, requested, automatic, strain, details in restart_candidates:
        if row.row_time <= start + RESTART_AT_ONSET_S:
            why = ("the router was restarted from NetCheck at or just before the start" if requested else
                   "NetCheck's automatic recovery restarted the router at or just before the start" if automatic else
                   "the router restarted at or just before the start")
            h["router_restart"].support(row, why, 12.0, direct=True)
        else:
            h["router_restart"].support(row, "the router restarted during the incident, which ended it", 2.0)
            if strain and not requested:
                h["router_overload"].support(row, "the router ran out of resources (memory or load) and rebooted itself during the incident",
                                             5.0, direct=True)
        if details:
            h["router_restart"].reasons.append(str(details)[:240])
    if not restart_candidates:
        h["router_restart"].need("a router reboot record in or just before the incident")

    # Router overload requires a pre-onset warning or persistence. A short
    # connection burst that begins after the cut is treated as a reconnect
    # after-effect, not evidence that the router caused the cut.
    usable_health = [row for row in health + hconn + hread + hfail + hload
                     if start - 300 <= row.row_time <= first_two_end]
    mem_rows = _at(health, start - 300, start)
    low_mem = [row for row in mem_rows if _number(row) is not None and _number(row) < MEM_LOW_MB * 1_000_000]
    conn_base = usual["connection_count"]
    conn_rows = _at(hconn, start - 300, first_two_end)
    conn_high = [row for row in conn_rows if _number(row) is not None and conn_base is not None
                 and conn_base > 0 and _number(row) > CONN_SPIKE * conn_base]
    conn_before = [row for row in conn_high if row.row_time < start]
    conn_after = [row for row in conn_high if row.row_time >= start]
    conn_persistent = len(conn_high) >= 2 and max(row.row_time for row in conn_high) - min(row.row_time for row in conn_high) >= 60
    # Router reads go from this PC over Wi-Fi. A read that failed, or a slow read while this PC was
    # also losing its gateway pings, says the link was bad, not that the router was overloaded.
    failed_at = {row.row_time for row in hfail if (_number(row) or 0) > 0}
    lost_at = [row.row_time for row in qgw if row.value is None]
    read_slow = [row for row in _at(hread, start - 300, start)
                 if _number(row) is not None and _number(row) > CT_SLOW_MS and row.row_time not in failed_at
                 and not any(abs(row.row_time - ts) <= 30 for ts in lost_at)]
    load_high = [row for row in _at(hload, start - 300, start)
                 if _number(row) is not None and _number(row) >= 12]
    # Many connections alone are a hint (a download, a phone backing up), not an overload.
    overload_direct = bool(low_mem or (conn_before and read_slow) or (read_slow and load_high))
    if low_mem:
        h["router_overload"].support(low_mem, "router free memory fell below 50 MB before or at onset", 5.0, direct=True)
    if conn_before:
        h["router_overload"].support(conn_before, "router connections exceeded four times their usual level near onset",
                                      2.7 if read_slow else (1.2 if conn_persistent else 0.8), direct=overload_direct)
    if read_slow:
        h["router_overload"].support(read_slow, "router health reads became unusually slow near onset",
                                      1.6, direct=overload_direct)
    if load_high:
        h["router_overload"].support(load_high, "router load was very high near onset", 1.5, direct=overload_direct)
    if conn_after and not conn_before:
        h["router_overload"].against(conn_after, "the connection spike began on or after the outage")
        h["lte_fallback"].support(conn_after, "a short router connection burst followed the cut; consistent with reconnection",
                                  0.4, direct=False)
    normal_health = [row for row in usable_health if row.metric in ("memory_available", "connection_count", "read_latency")
                     and row.value is not None]
    if not low_mem and not conn_before and not read_slow and normal_health:
        h["router_overload"].against(normal_health, "router memory, connections and read latency showed no overload")
    if not (low_mem or conn_before or read_slow or load_high):
        h["router_overload"].need("router memory, connection counts, or slow health reads near onset")

    # If NetCheck cannot ping the gateway but router telemetry keeps arriving,
    # the mismatch points to this PC or its ping path. Without that mismatch,
    # repeated gateway failures support a Wi-Fi link issue.
    local_q = _at(qgw, start, first_two_end)
    gw_lost = [row for row in local_q if row.value is None]
    gw_slow = [row for row in local_q if _number(row) is not None and _number(row) > GW_SLOW_MS]
    # Wi-Fi drops come in bursts: losses in the two minutes before onset belong to the same episode.
    gw_lost_recent = [row for row in _at(qgw, start - RECENT_BEFORE_S, start) if row.value is None]
    # The router "kept answering" only if a read actually returned data, at a time this PC's pings were failing.
    health_during = _at(health + hconn, start, first_two_end)
    if gw_lost:
        lost_from, lost_to = min(r.row_time for r in gw_lost), max(r.row_time for r in gw_lost)
        telemetry_during = [row for row in health_during if row.value is not None and lost_from <= row.row_time <= lost_to
                            and row.row_time < end]
    else:
        telemetry_during = []
    wifi_kind = incident.get("kind") == "wifi"
    if len(gw_lost) >= 2 and telemetry_during:
        h["pc_side"].support(gw_lost + telemetry_during,
                             "gateway pings failed while router readings continued", 6.0, direct=True)
        h["wifi_link"].against(telemetry_during, "router telemetry continued while this PC's gateway pings failed")
    elif len(gw_lost) >= 2 or gw_slow or (gw_lost and gw_lost_recent):
        gw_lost = gw_lost + gw_lost_recent
        direct = wifi_kind and not restart_candidates
        h["wifi_link"].support(gw_lost + gw_slow, "this PC repeatedly lost or had a slow path to the router",
                               4.4 if direct else 2.3, direct=direct)
    elif local_q and all(_number(row) is not None and _number(row) <= GW_SLOW_MS for row in local_q):
        h["wifi_link"].against(local_q, "gateway response stayed within the normal range")
        h["pc_side"].against(local_q, "gateway response stayed within the normal range")
    else:
        h["wifi_link"].need("gateway ping samples covering the incident")
        h["pc_side"].need("gateway pings and simultaneous router telemetry")
    near_runs = [row for row in app_runs if abs(row.row_time - start) <= 180]
    nc_events = [row for row in stability if row.metric == "kind" and row.value in
                 ("killed", "crash", "thread_crash") and start - 180 <= row.row_time <= first_two_end]
    if near_runs and gw_lost and not telemetry_during:
        h["pc_side"].support(near_runs, "NetCheck started close to the incident while gateway pings failed", 1.7)
    if nc_events:
        # NetCheck dying just before the outage means this PC (sleep, shutdown, a crash) was the disturbance:
        # its own failed pings in the next minutes are not a measurement of the network.
        h["pc_side"].support(nc_events, "NetCheck stopped without closing properly just before the incident, so this "
                                        "PC was not measuring normally", 7.0, direct=True)

    # Only compare 5G cell identifiers across two consecutive 5G samples.
    # A missing NR cell during 4G fallback is not a cell change.
    active_rows = {row.row_time: row for row in radio_5g if row.value in (1, True)}
    cell_rows = {row.row_time: row for row in nr_cell if row.value is not None}
    radio_times = sorted(set(active_rows) | set(cell_rows))
    switches: list[tuple[Evidence, Evidence]] = []
    previous: tuple[float, Evidence] | None = None
    for ts in radio_times:
        cell = cell_rows.get(ts)
        if cell is None or ts not in active_rows or active_rows[ts].value not in (1, True):
            previous = None
            continue
        if not (start - 300 <= ts <= first_two_end):
            previous = (ts, cell)
            continue
        if previous and ts - previous[0] <= 45 and str(previous[1].value) != str(cell.value):
            switches.append((previous[1], cell))
        previous = (ts, cell)
    weighted_switches = sum(_effective_weight(second, start) for _, second in switches)
    switch_rows = [row for pair in switches for row in pair]
    if weighted_switches >= 3:
        switch_score = min(5.2, 2.4 + weighted_switches * 0.14)
        switch_direct = weighted_switches >= 3
        h["cell_switching"].support(switch_rows, f"{len(switches)} changes between consecutive 5G cells near the incident",
                                    switch_score, direct=switch_direct)
    else:
        if switch_rows:
            h["cell_switching"].support(switch_rows, "a small number of recent 5G cell changes",
                                        min(1.8, 0.4 + 0.5 * weighted_switches))
        h["cell_switching"].need("repeated changes between two valid 5G cell readings")
        if nr_cell:
            h["cell_switching"].against(nr_cell, "there was no repeated 5G cell switching")

    # The last radio reading before onset is the state the outage began in (readings stop while this PC
    # cannot reach the router), so it counts with the readings taken during the incident.
    before = [row for row in radio_5g if start - RECENT_BEFORE_S <= row.row_time < start]
    radio_from = before[-1].row_time if before else start
    radio_fallback = [row for row in radio_5g if row.value in (0, False) and radio_from <= row.row_time <= first_two_end]
    # Some older radio schemas omit endc; a missing NR cell then represents a
    # 4G-only sample, but only when there is an explicit radio row at that time.
    fallback_times = {row.row_time for row in radio_fallback}
    if not radio_5g:
        fallback_times = {row.row_time for row in nr_cell if row.value is None and start <= row.row_time <= first_two_end}
    radio_core = [row for row in radio_5g if radio_from <= row.row_time <= first_two_end]
    if radio_core:
        fallback_share = len(fallback_times) / len(radio_core)
        if fallback_share >= 0.30:
            fallback_rows = [row for row in radio_5g if row.row_time in fallback_times]
            h["lte_fallback"].support(fallback_rows, f"the 5G leg was absent in {fallback_share:.0%} of recent radio samples",
                                      4.8, direct=True)
        elif not fallback_times:
            h["lte_fallback"].against(radio_core, "5G remained active through the incident")
    else:
        fallback_share = None
        h["lte_fallback"].need("radio samples showing whether the 5G leg was active")

    sinr_recent = [row for row in nr_sinr if start - RECENT_BEFORE_S <= row.row_time <= first_two_end and _number(row) is not None]
    recent_sinr = _median(sinr_recent)
    usual_sinr = usual["nr_sinr_db"]
    weak_signal = recent_sinr is not None and (recent_sinr <= 0 or
                   (usual_sinr is not None and recent_sinr <= usual_sinr - SINR_DROP_DB))
    if weak_signal:
        # Say the direction in words, so a narrator has no comparison left to work out (and get wrong).
        sinr_why = (f"recent 5G SINR was {recent_sinr:.1f} dB, below its usual {usual_sinr:.1f} dB"
                    if usual_sinr is not None and recent_sinr < usual_sinr else
                    f"recent 5G SINR was {recent_sinr:.1f} dB, at or below 0 dB, which is very weak")
        h["weak_signal"].support(sinr_recent, sinr_why,
                                  5.7, direct=True)
        # Very poor SINR makes the switching a weaker primary explanation.
        h["cell_switching"].against(sinr_recent, "very weak 5G signal better explains unstable cell selection")
    elif sinr_recent is not None:
        h["weak_signal"].against(sinr_recent, "5G SINR was not far below its usual level")
    else:
        h["weak_signal"].need("5G SINR samples near the incident and a usual level")

    # Traffic is causal only when it is already high before or at the cut.
    # A burst first seen later may be a reconnect or a measurement after-effect.
    quality_core = [row for row in qdown if start - RECENT_BEFORE_S <= row.row_time <= min(first_two_end, start + 30)]
    mbps = [(row, (_number(row) or 0) * 8 / 1_000_000) for row in quality_core]
    recent_peak = max((value for _, value in mbps), default=None)
    normal_speed = usual["download_mbps"]
    if normal_speed is not None:
        busy_threshold = BUSY_SPEED_SHARE * normal_speed
    else:
        p90 = usual["download_p90_mbps"] or 0
        busy_threshold = max(8.0, p90 * 1.8)
    busy_rows = [row for row, value in mbps if value >= busy_threshold and value >= 8]
    if busy_rows:
        h["busy_network"].support(busy_rows, f"WAN download reached {recent_peak:.1f} Mb/s near onset, above the {busy_threshold:.1f} Mb/s that counts as busy here",
                                  4.6, direct=True)
    else:
        later_burst = [row for row in qdown if start + 30 < row.row_time <= first_two_end and
                       _number(row) is not None and (_number(row) or 0) * 8 / 1_000_000 >= busy_threshold]
        if later_burst:
            h["busy_network"].against(later_burst, "high throughput began after the cut")
        h["busy_network"].need("high WAN throughput already present before or at onset")

    # Hourly device usage is context, not proof by itself: the counter covers a
    # full hour and can include traffic after the incident.
    usage = evidence.source("usage_hourly")
    if usage:
        h["busy_network"].need("a time-aligned throughput sample; hourly totals alone do not establish causality")

    # The residual category is deliberately indirect. It describes an incident
    # with poor internet measurements but no measured local cause.
    q_rtt = _at(qinternet, start, first_two_end)
    q_loss = _at(qloss, start, first_two_end)
    poor_internet = any((_number(row) or 0) >= 250 for row in q_rtt) or any((_number(row) or 0) >= 50 for row in q_loss)
    any_local = any(_strong(hyp) for hyp in h.values())
    local_coverage = bool(health_during or _at(radio_5g, start, first_two_end))
    if poor_internet and not any_local and local_coverage:
        h["not_explained"].support(q_rtt + q_loss, "internet quality was poor while local router and radio evidence showed no cause", 1.8)
    elif poor_internet and not any_local:
        h["not_explained"].support(q_rtt + q_loss, "internet quality was poor and no local cause was measured", 1.2)
    elif not any_local:
        h["not_explained"].support(q_rtt + q_loss, "no measured local cause stands out", 1.0)
    if not qinternet and not qloss and not _at(qgw, start, first_two_end):
        h["not_explained"].need("quality samples for the incident")
    if not local_coverage:
        h["not_explained"].need("router or radio readings covering the incident")

    ranked = sorted(h.values(), key=lambda item: (-item.score, -int(item.direct), list(CAUSES).index(item.cause)))
    if not any_local:
        # Only hints were found: they stay listed, but the verdict is "not explained".
        ranked.remove(h["not_explained"])
        ranked.insert(0, h["not_explained"])
    return ranked, usual


def _strong(hyp: Hypothesis) -> bool:
    return hyp.cause != "not_explained" and (hyp.direct or hyp.score >= STRONG_SCORE)


def confidence(hypotheses: list[Hypothesis], evidence: EvidenceSet) -> str:
    """Return the rules-only confidence level for the leading hypothesis."""
    if not hypotheses:
        return "undetermined"
    top = hypotheses[0]
    if top.cause == "not_explained":
        has_coverage = all(evidence.source_counts.get(table, 0) > 0
                           for table in ("quality", "router_health", "radio"))
        return "low" if has_coverage else "undetermined"
    if top.score <= 0:
        return "undetermined"
    other_direct = [hyp for hyp in hypotheses[1:] if hyp.cause != "not_explained" and hyp.direct]
    rivals = [hyp for hyp in hypotheses[1:] if hyp.cause != "not_explained" and hyp.score >= HIGH_RIVAL_SCORE]
    if top.direct and not top.contradicting and not other_direct and not rivals:
        return "high"
    if top.direct or top.score >= 2.0 or other_direct:
        return "medium"
    return "low"


def verdict(hypotheses: list[Hypothesis], evidence: EvidenceSet) -> dict[str, Any]:
    """Shape the leading rule result without generating prose from a model."""
    if not hypotheses:
        return {"cause": "not_explained", "confidence": "undetermined", "supporting_evidence": [],
                "contradicting_evidence": [], "missing": ["no hypotheses were evaluated"], "reasons": [],
                "support_reasons": []}
    top = hypotheses[0]
    if top.score <= 0:
        top = next((hyp for hyp in hypotheses if hyp.cause == "not_explained"), top)
    return {"cause": top.cause, "confidence": confidence(hypotheses, evidence),
            "supporting_evidence": list(top.supporting), "contradicting_evidence": list(top.contradicting),
            "missing": list(top.missing), "reasons": list(top.reasons),
            "support_reasons": list(top.support_reasons)}
