"""Build and group an incident timeline from NetCheck's stored measurements."""
from __future__ import annotations

import hashlib
import sqlite3
import statistics
import threading
import time
from collections import Counter, defaultdict
from datetime import datetime
from typing import Any

from .evidence import Evidence, EvidenceSet, MAX_WINDOW_S, open_readonly, read_evidence
from .storage import ensure_tables, investigation_states, save_links, save_state

GROUP_GAP_S = 10 * 60
QUIET_GAP_S = 30 * 60
INCIDENT_CONTEXT_S = 10 * 60
TIMELINE_ROW_CAP = 1000
CACHE_S = 60

_CACHE_LOCK = threading.Lock()
_CACHE: tuple[float, tuple, dict] | None = None


def _family(component: str) -> str:
    if component in ("provider", "mobile link"):
        return "external"
    if component in ("Wi-Fi", "this PC"):
        return "local"
    return "router"


def _event_id(category: str, component: str, metric: str, source_row: str) -> str:
    raw = "\x1f".join((category, component, metric, source_row))
    return hashlib.sha1(raw.encode("utf-8", "replace")).hexdigest()[:20]


def _event(ts: float, category: str, component: str, metric: str, severity: str, source_row: str,
           summary: str, incident_id: int | None = None) -> dict[str, Any]:
    return {"id": _event_id(category, component, metric, source_row), "time": float(ts),
            "category": category, "component": component, "metric": metric, "severity": severity,
            "source_row": source_row, "summary": summary[:300],
            "incident_ids": [int(incident_id)] if incident_id is not None else []}


def _row_key(row: Evidence) -> str:
    return row.id.rsplit(":", 1)[0]


def _row_maps(data: EvidenceSet, source: str) -> dict[str, dict[str, Evidence]]:
    rows: dict[str, dict[str, Evidence]] = defaultdict(dict)
    for item in data.source(source):
        rows[_row_key(item)][item.metric] = item
    return rows


def _val(row: dict[str, Evidence], name: str) -> Any:
    item = row.get(name)
    return item.value if item else None


def _num(value: Any) -> float | None:
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _metric_values(data: EvidenceSet, source: str, metric: str, start: float, end: float) -> list[Evidence]:
    return [row for row in data.metric(source, metric) if start <= row.row_time <= end]


def _make_context_events(incident: dict, data: EvidenceSet, baseline: EvidenceSet) -> tuple[list[dict], str]:
    iid = int(incident["id"])
    start = float(incident["start"])
    end = float(incident.get("end") or (start + float(incident.get("duration_s") or 0)))
    events: list[dict] = []
    stab = _row_maps(data, "stability_events")
    radio_rows = _row_maps(data, "radio")
    q_rows = _row_maps(data, "quality")
    health_rows = _row_maps(data, "router_health")

    # Router and NetCheck events are direct timeline anchors.
    for key, row in stab.items():
        ts = row.get("kind").row_time if row.get("kind") else next(iter(row.values())).row_time
        kind, source = _val(row, "kind"), _val(row, "source")
        detail = str(_val(row, "detail") or kind or "stability event")
        source_row = key
        if source == "router" and kind == "reboot":
            component, metric, severity = "router", "router_restart", "critical"
            summary = detail
        elif source == "netcheck":
            component, metric, severity = "this PC", f"netcheck_{kind or 'event'}", "warning"
            summary = detail
        else:
            continue
        events.append(_event(ts, "stability", component, metric, severity, source_row, summary, iid))

    # Pair only adjacent 5G samples. A 4G-only sample breaks the 5G pair, so a
    # fallback never appears as two fictitious cell changes.
    series = []
    for key, row in radio_rows.items():
        ts = next(iter(row.values())).row_time
        series.append((ts, key, row))
    series.sort(key=lambda item: item[0])
    previous = None
    for ts, key, row in series:
        active = _val(row, "5g_active") in (1, True)
        cell = _val(row, "nr_cell")
        current_is_5g = active and cell is not None
        previous_is_5g = previous is not None and previous[2] and previous[3] is not None
        if previous and ts - previous[0] <= 45:
            if previous[2] and not active:
                events.append(_event(ts, "radio", "mobile link", "5g_drop", "warning",
                                     f"{previous[1]}|{key}", "The router dropped its 5G leg.", iid))
            elif not previous[2] and active:
                events.append(_event(ts, "radio", "mobile link", "5g_return", "info",
                                     f"{previous[1]}|{key}", "The router's 5G leg returned.", iid))
            if previous_is_5g and current_is_5g and str(previous[3]) != str(cell):
                events.append(_event(ts, "radio", "mobile link", "5g_cell_change", "warning",
                                     f"{previous[1]}|{key}", "The router switched between 5G cells.", iid))
        previous = (ts, key, active, cell)

    # Router memory and connection spikes are normalized against the preceding
    # day. Hourly device totals are not treated as instantaneous traffic.
    usual_conns = [_num(row.value) for row in baseline.metric("router_health", "connection_count")]
    usual_conns = [value for value in usual_conns if value is not None]
    conn_median = statistics.median(usual_conns) if usual_conns else None
    for key, row in health_rows.items():
        ts = next(iter(row.values())).row_time
        memory = _num(_val(row, "memory_available"))
        if memory is not None and memory < 50_000_000:
            events.append(_event(ts, "router_health", "router", "memory_low", "critical", key,
                                 f"Router free memory fell to {memory / 1_000_000:.0f} MB.", iid))
        conns = _num(_val(row, "connection_count"))
        if conns is not None and conn_median and conn_median > 0 and conns > 4 * conn_median:
            events.append(_event(ts, "router_health", "router", "connection_spike", "warning", key,
                                 f"Router connections rose to {conns:.0f} (usual {conn_median:.0f}).", iid))

    # Quality rows are summarized in five-minute buckets to keep the timeline
    # readable while retaining the first point and its source row.
    q_buckets: dict[tuple[int, str], list[Evidence]] = defaultdict(list)
    for key, row in q_rows.items():
        ts_row = row.get("router_rtt") or row.get("internet_rtt")
        if not ts_row:
            continue
        ts = ts_row.row_time
        gw = _val(row, "router_rtt")
        rtt = _num(_val(row, "internet_rtt"))
        loss = _num(_val(row, "packet_loss"))
        component = "Wi-Fi" if gw is None else "provider"
        if gw is None or (rtt is not None and rtt >= 250) or (loss is not None and loss >= 50):
            q_buckets[(int(ts // 300), component)].extend(row.values())
    for (bucket, component), values in q_buckets.items():
        values.sort(key=lambda row: row.row_time)
        ts = values[0].row_time
        metric = "gateway_unreachable" if component == "Wi-Fi" else "poor_internet_quality"
        summary = "This PC could not reach the router." if component == "Wi-Fi" else "Latency or packet loss was high."
        events.append(_event(ts, "quality", component, metric, "warning", _row_key(values[0]), summary, iid))

    # A speed test is a useful point on the timeline, without claiming it
    # caused the incident.
    for key, row in _row_maps(data, "speedtests").items():
        ts = next(iter(row.values())).row_time
        down = _num(_val(row, "download"))
        if down is not None:
            events.append(_event(ts, "speed_test", "provider", "download_result", "info", key,
                                 f"Speed test measured {down:.1f} Mb/s download.", iid))

    # Alerts are displayed as stored records. UI rendering escapes the text.
    for key, row in _row_maps(data, "alerts").items():
        ts = next(iter(row.values())).row_time
        cat = str(_val(row, "category") or "alert")
        title = str(_val(row, "title") or cat)
        component = "provider" if cat in ("outage", "degraded") else "Wi-Fi"
        events.append(_event(ts, "alert", component, cat, "info", key, title, iid))

    # App starts are separate from outage samples and help explain local gaps.
    for key, row in _row_maps(data, "app_runs").items():
        ts = next(iter(row.values())).row_time
        if not data.start <= ts < data.end:
            continue
        mode = str(_val(row, "mode") or "NetCheck")
        events.append(_event(ts, "netcheck_run", "this PC", "netcheck_started", "info", key,
                             f"NetCheck started in {mode} mode.", iid))

    # Choose an incident's primary component from nearby direct context. This
    # lets a local symptom join its measured router/mobile-link event.
    nearby = [item for item in events if start - INCIDENT_CONTEXT_S <= item["time"] <= end + INCIDENT_CONTEXT_S]
    if any(item["metric"] == "router_restart" for item in nearby):
        component = "router"
    elif any(item["metric"] in ("5g_drop", "5g_cell_change") for item in nearby):
        component = "mobile link"
    elif incident.get("kind") == "wifi":
        gw_lost = [row for row in q_rows.values() if start <= next(iter(row.values())).row_time <= end
                   and _val(row, "router_rtt") is None]
        telemetry = [row for row in health_rows.values() if start <= next(iter(row.values())).row_time <= end]
        component = "this PC" if gw_lost and telemetry else "Wi-Fi"
    else:
        component = "provider"
    kind = str(incident.get("kind") or "incident")
    label = {"down": "Internet down", "wifi": "Wi-Fi link lost", "degraded": "Bad connection"}.get(kind, kind)
    duration = max(0.0, end - start)
    events.append(_event(start, "incident", component, f"incident:{kind}",
                         {"down": "critical", "wifi": "serious", "degraded": "warning"}.get(kind, "info"),
                         f"incidents:{iid}", f"{label} lasted {duration:.0f} seconds.", iid))
    return events, component


def _merge_events(events: list[dict]) -> list[dict]:
    merged: dict[str, dict] = {}
    for item in events:
        current = merged.get(item["id"])
        if current is None:
            merged[item["id"]] = item
            continue
        current["incident_ids"] = sorted(set(current["incident_ids"]) | set(item["incident_ids"]))
    return sorted(merged.values(), key=lambda item: (item["time"], item["id"]))


def _signature(events: list[dict], component_family: str) -> str:
    metrics = {item["metric"] for item in events}
    has_wifi = any(metric in ("incident:wifi", "gateway_unreachable") for metric in metrics)
    # A router restart drops 5G and cuts this PC off by itself: that group is a restart, not this repeat.
    if "5g_drop" in metrics and has_wifi and "router_restart" not in metrics:
        return "router_5g_drop+this_pc_loses_it"
    incidents = sorted(metric.split(":", 1)[1] for metric in metrics if metric.startswith("incident:"))
    notable = sorted(metric for metric in metrics if metric in
                     ("router_restart", "5g_drop", "5g_cell_change", "memory_low", "connection_spike"))
    return "+".join([component_family, *(incidents or ["event"]), *notable])[:180]


def _groups(events: list[dict]) -> list[dict]:
    if not events:
        return []
    # Connected components are formed only inside a shared component family.
    # Edges require a gap <=10 minutes, so an empty half-hour can never be
    # bridged by a timeline group.
    buckets: dict[str, list[int]] = defaultdict(list)
    for index, item in enumerate(events):
        buckets[_family(item["component"])].append(index)
    parents = list(range(len(events)))

    def find(index: int) -> int:
        while parents[index] != index:
            parents[index] = parents[parents[index]]
            index = parents[index]
        return index

    def union(left: int, right: int) -> None:
        a, b = find(left), find(right)
        if a != b:
            parents[b] = a

    for indices in buckets.values():
        indices.sort(key=lambda index: events[index]["time"])
        for pos, left in enumerate(indices):
            for right in indices[pos + 1:]:
                gap = events[right]["time"] - events[left]["time"]
                if gap > GROUP_GAP_S:
                    break
                if 0 <= gap <= QUIET_GAP_S:
                    union(left, right)

    # A single outage is itself a bridge between its direct symptom and a
    # nearby measured component (for example Wi-Fi loss beside a 5G drop).
    for left, one in enumerate(events):
        one_incidents = set(one["incident_ids"])
        if not one_incidents:
            continue
        for right in range(left + 1, len(events)):
            gap = events[right]["time"] - one["time"]
            if gap > GROUP_GAP_S:
                break
            if one_incidents.intersection(events[right]["incident_ids"]):
                union(left, right)

    by_root: dict[int, list[dict]] = defaultdict(list)
    for index, item in enumerate(events):
        by_root[find(index)].append(item)
    result = []
    for group_events in by_root.values():
        incident_ids = sorted({iid for item in group_events for iid in item["incident_ids"]})
        if not incident_ids:
            continue
        families = {_family(item["component"]) for item in group_events}
        family = next(iter(families)) if len(families) == 1 else "external"
        components = {item["component"] for item in group_events}
        display_component = ("router" if "router" in components else
                             "mobile link" if "mobile link" in components else
                             "provider" if "provider" in components else
                             "this PC" if "this PC" in components else "Wi-Fi")
        group_events.sort(key=lambda item: (item["time"], item["id"]))
        signature = _signature(group_events, family)
        start, end = group_events[0]["time"], group_events[-1]["time"]
        raw_id = f"{family}:{','.join(map(str, incident_ids))}"
        group_id = "tl-" + hashlib.sha1(raw_id.encode()).hexdigest()[:18]
        result.append({"id": group_id, "incident_ids": incident_ids, "component": display_component,
                       "component_family": family, "start": start, "end": end, "signature": signature,
                       "events": group_events, "repeat_count": 1, "repeats": []})

    counts = Counter(group["signature"] for group in result)
    matching: dict[str, list[str]] = defaultdict(list)
    for group in result:
        matching[group["signature"]].append(group["id"])
    for group in result:
        ids = matching[group["signature"]]
        if counts[group["signature"]] > 1:
            group["repeat_count"] = counts[group["signature"]]
            group["repeats"] = [group_id for group_id in ids if group_id != group["id"]]
    return sorted(result, key=lambda item: (-item["end"], item["id"]))


def summarize_period(groups: list[dict], days: int = 7, now: float | None = None) -> dict[str, Any]:
    """Build a deterministic weekly summary package from timeline incident details."""
    from .complaint import _amounts
    from .llm import SENTENCE_PHRASES
    days = max(1, min(int(days), 30))
    now = time.time() if now is None else float(now)
    start = now - days * 86400
    previous_start = start - days * 86400
    incidents: dict[int, dict] = {}
    for group in groups:
        for item in group.get("incident_facts", []):
            try:
                iid = int(item["id"])
                incident_start = float(item["start"])
            except (KeyError, TypeError, ValueError):
                continue
            if previous_start <= incident_start < now:
                incidents[iid] = item
    current = [item for item in incidents.values() if start <= float(item["start"]) < now]
    previous = [item for item in incidents.values() if previous_start <= float(item["start"]) < start]

    def facts_for(items: list[dict]) -> dict:
        causes = Counter(item.get("cause") for item in items if item.get("cause") in SENTENCE_PHRASES)
        hours = Counter()
        days_bad = Counter()
        down = degraded = 0
        for item in items:
            ts = float(item["start"])
            hour = datetime.fromtimestamp(ts).hour
            bucket = "night" if hour < 6 else "morning" if hour < 12 else "afternoon" if hour < 18 else "evening"
            hours[bucket] += 1
            day = datetime.fromtimestamp(ts).strftime("%Y-%m-%d")
            end = min(now, float(item.get("end") or now))
            duration = max(0, round(end - ts))
            days_bad[day] += duration
            if item.get("kind") == "down":
                down += duration
            elif item.get("kind") == "degraded":
                degraded += duration
        cause, cause_count = causes.most_common(1)[0] if causes else (None, 0)
        total = len(items)
        cause_counts = {SENTENCE_PHRASES[key]: count for key, count in causes.items()}
        return {"incident_count": total, "cause_counts": cause_counts,
                "most_common_cause": SENTENCE_PHRASES.get(cause), "most_common_cause_key": cause,
                "most_common_cause_count": cause_count,
                "most_common_cause_share_percent": round(100 * cause_count / total) if total else None,
                "time_of_day": dict(hours), "down_seconds": down, "degraded_seconds": degraded,
                "worst_day": max(days_bad, key=days_bad.get) if days_bad else None,
                "worst_day_seconds": max(days_bad.values(), default=0)}

    current_facts = facts_for(current)
    previous_facts = facts_for(previous)
    diff = current_facts["incident_count"] - previous_facts["incident_count"]
    cause = current_facts["most_common_cause_key"]
    bucket_counts = current_facts["time_of_day"]
    most_time = max(bucket_counts, key=bucket_counts.get) if bucket_counts else None
    if not current:
        fallback = f"No problems were recorded in the last {days} days."
    else:
        fallback = f"{len(current)} problems in the last {days} days"
        if cause:
            fallback += (f", {current_facts['most_common_cause_count']} involving "
                         f"{SENTENCE_PHRASES[cause]}")
        if most_time:
            fallback += f", mostly in the {most_time}."
        else:
            fallback += "."
        if previous:
            direction = "up" if diff > 0 else "down" if diff < 0 else "unchanged"
            fallback += f" The count was {direction} by {abs(diff)} compared with the previous {days} days."
    time_text = _amounts({"claimed_down_s": current_facts["down_seconds"],
                          "claimed_degraded_s": current_facts["degraded_seconds"]})
    facts = {"period_days": days, "current": current_facts, "previous": previous_facts,
             "change_incidents": diff, "change_direction": "up" if diff > 0 else "down" if diff < 0 else "unchanged",
             "time_without_internet_or_bad_connection": time_text}
    allowed_causes = {item.get("cause") for item in current + previous
                      if item.get("cause") in SENTENCE_PHRASES}
    if allowed_causes:
        facts["allowed_causes"] = [SENTENCE_PHRASES[key] for key in sorted(allowed_causes)]
    return {"facts": facts, "fallback": fallback, "allowed_causes": allowed_causes,
            "start": start, "end": now}


def summarize_group(group: dict) -> dict[str, Any] | None:
    """Return code facts and standard text for a multi-incident group."""
    from .llm import SENTENCE_PHRASES
    incidents = group.get("incident_facts") or []
    if len(incidents) < 2:
        return None
    causes = Counter(item.get("cause") for item in incidents if item.get("cause") in SENTENCE_PHRASES)
    cause, count = causes.most_common(1)[0] if causes else (None, 0)
    elapsed = max(0, float(group.get("end", 0)) - float(group.get("start", 0)))
    hours = max(1, round(elapsed / 3600))
    span = "an hour" if hours == 1 else f"{hours} hours"
    if cause and count == len(incidents):
        fallback = (f"{len(incidents)} problems within {span}, all involving "
                    f"{SENTENCE_PHRASES[cause]}.")
    elif cause:
        fallback = (f"{len(incidents)} problems within {span}; the most common explanation was "
                    f"{SENTENCE_PHRASES[cause]}.")
    else:
        fallback = f"{len(incidents)} problems were grouped within {span}; their causes were unclear."
    facts = {"incident_count": len(incidents), "duration_hours": hours,
             "cause_counts": {SENTENCE_PHRASES[k]: v for k, v in causes.items()},
             "incident_kinds": dict(Counter(item.get("kind", "incident") for item in incidents))}
    return {"facts": facts, "fallback": fallback, "allowed_causes": set(causes)}


def recent_timeline(history, days: int = 30) -> list[dict]:
    """Return recent event groups and persist their links/results for 90 days."""
    global _CACHE
    days = max(1, min(int(days), 30))
    now = time.time()
    incidents = history.incidents(now - days * 86400, include_radio=False)
    key = (days, tuple((int(item["id"]), float(item["start"]), item.get("end")) for item in incidents))
    with _CACHE_LOCK:
        if _CACHE and now - _CACHE[0] < CACHE_S and _CACHE[1] == key:
            return _CACHE[2]

    events: list[dict] = []
    read_conn = open_readonly(history.path)
    write_conn = sqlite3.connect(history.path, timeout=10)
    try:
        ensure_tables(write_conn, now)
        for incident in incidents[:50]:
            start = float(incident["start"])
            end = float(incident.get("end") or now)
            read_start = max(now - 90 * 86400, start - INCIDENT_CONTEXT_S)
            read_end = min(now, max(end, start + 1) + INCIDENT_CONTEXT_S)
            if read_end - read_start > MAX_WINDOW_S:
                read_end = read_start + MAX_WINDOW_S
            if read_end <= read_start:
                continue
            data = read_evidence(read_conn, read_start, read_end, TIMELINE_ROW_CAP)
            baseline_end = start - INCIDENT_CONTEXT_S
            baseline_start = baseline_end - MAX_WINDOW_S
            baseline = read_evidence(read_conn, baseline_start, baseline_end, 200, ("router_health",))
            rows, _component = _make_context_events(incident, data, baseline)
            events.extend(rows)

        groups = _groups(_merge_events(events))
        linked_ids = sorted({iid for group in groups for iid in group["incident_ids"]})
        states = investigation_states(write_conn, linked_ids)
        by_incident: dict[int, list[dict]] = defaultdict(list)
        for state in states:
            if state.get("incident_id") is not None:
                by_incident[int(state["incident_id"])].append(state)

        incident_by_id = {int(item["id"]): item for item in incidents}
        for group in groups:
            candidates = [state for iid in group["incident_ids"] for state in by_incident.get(iid, [])]
            candidates.sort(key=lambda item: float(item.get("updated_at", 0)), reverse=True)
            group["narrative"] = candidates[0].get("narrative") if candidates else None
            group["narrative_investigation_id"] = candidates[0].get("id") if candidates else None
            group["narrative_id"] = group["narrative_investigation_id"]
            group["narrative_source"] = ((candidates[0].get("narrator") or {}).get("source", "template")
                                         if candidates else "template")
            group["narrative_facts"] = ((candidates[0].get("narrator") or {}).get("facts") or {}) if candidates else {}
            if candidates and not group["narrative_facts"]:
                from .llm import _facts, _unsure_facts
                packed = _facts(candidates[0])
                group["narrative_facts"] = packed[0] if packed else _unsure_facts(candidates[0])
            states_by_id = {}
            for saved in candidates:
                if saved.get("incident_id") is not None:
                    states_by_id.setdefault(int(saved["incident_id"]), saved)
            group["incident_facts"] = []
            for iid in group["incident_ids"]:
                incident = incident_by_id.get(int(iid))
                if not incident:
                    continue
                state = states_by_id.get(int(iid), {})
                verdict = state.get("verdict") or {}
                group["incident_facts"].append({"id": int(iid), "start": float(incident["start"]),
                    "end": incident.get("end"), "kind": incident.get("kind"),
                    "cause": verdict.get("cause"), "confidence": verdict.get("confidence"),
                    "support_reasons": list(verdict.get("support_reasons") or [])[:3]})
            group_summary = summarize_group(group)
            if group_summary:
                group["narrative"] = group_summary["fallback"]
                group["group_summary_facts"] = group_summary["facts"]
                group["narrative_facts"] = group_summary["facts"]
                group["narrative_source"] = "template"
            if candidates and candidates[0].get("verdict"):
                verdict = candidates[0]["verdict"]
                uncertain = list(verdict.get("missing") or [])
                if verdict.get("confidence") in ("low", "undetermined") and not uncertain:
                    uncertain.append("The measurements do not isolate one cause yet.")
            else:
                verdict = {"cause": None, "confidence": "undetermined", "reasons": []}
                uncertain = ["No saved investigation is available for this group yet."]
            group["verdict"] = verdict
            group["uncertain"] = uncertain
            group["actions"] = [{"label": "Export outages (CSV)", "href": "/api/report/incidents.csv"}]
            group["updated_at"] = now
            save_links(write_conn, group["id"], group["incident_ids"], group["component"], group["signature"], now)
            state = {"id": group["id"], "incident_id": group["incident_ids"][0],
                     "objective": "Incident timeline group", "window": {"start": group["start"], "end": group["end"]},
                     "timeline": group, "status": "timeline", "created_at": now, "updated_at": now}
            save_state(write_conn, state, kind="timeline", now=now)
        write_conn.commit()
    finally:
        read_conn.close()
        write_conn.close()

    with _CACHE_LOCK:
        _CACHE = (now, key, groups)
    return groups

