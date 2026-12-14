"""Read-only, bounded access to the measurements used by investigations.

Every query is limited to a window of at most 24 hours and a fixed number of
rows per source.  Table and column names are internal allow-listed constants;
all values from a caller are SQL parameters.  This module never creates or
updates tables.
"""
from __future__ import annotations

import math
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

MAX_WINDOW_S = 24 * 60 * 60
ROW_CAP = 500
MAX_ROW_CAP = 2000
AWAY_MATCH_S = 45


@dataclass(frozen=True, slots=True)
class Evidence:
    id: str
    source_table: str
    row_time: float
    metric: str
    value: Any
    unit: str


@dataclass(frozen=True, slots=True)
class EvidenceSet:
    start: float
    end: float
    records: tuple[Evidence, ...]
    source_counts: dict[str, int]
    missing_sources: tuple[str, ...] = ()
    truncated_sources: tuple[str, ...] = ()

    def source(self, name: str) -> list[Evidence]:
        return [row for row in self.records if row.source_table == name]

    def metric(self, source: str, name: str) -> list[Evidence]:
        return [row for row in self.records if row.source_table == source and row.metric == name]

    @property
    def ids(self) -> list[str]:
        return [row.id for row in self.records]


# Table names and columns are fixed in code. The per-source metric maps also
# make units explicit and keep the engine independent of SQLite row ordering.
_NUMERIC_FIELDS: dict[str, tuple[tuple[str, str, str], ...]] = {
    "quality": (
        ("rtt_gw", "router_rtt", "ms"), ("rtt", "internet_rtt", "ms"),
        ("jitter", "jitter", "ms"), ("loss", "packet_loss", "%"),
        ("down_bps", "wan_down", "bytes/s"), ("up_bps", "wan_up", "bytes/s"),
        ("devices", "device_count", "devices"),
    ),
    "radio": (
        ("endc", "5g_active", "bool"), ("lte_rsrp", "lte_rsrp", "dBm"),
        ("lte_rsrq", "lte_rsrq", "dB"), ("lte_sinr", "lte_sinr", "dB"),
        ("lte_pci", "lte_cell", "id"), ("lte_earfcn", "lte_channel", "id"),
        ("nr_rsrp", "nr_rsrp", "dBm"), ("nr_rsrq", "nr_rsrq", "dB"),
        ("nr_sinr", "nr_sinr", "dB"), ("nr_pci", "nr_cell", "id"),
        ("nr_arfcn", "nr_channel", "id"), ("cell", "lte_cell_name", "text"),
        ("cqi", "cqi", "index"),
    ),
    "router_health": (
        ("ct_ms", "read_latency", "ms"), ("ct_ok", "read_successes", "reads"),
        ("ct_fail", "read_failures", "reads"), ("ct_entries", "connection_entries", "connections"),
        ("ct_interval", "read_interval", "s"), ("load1", "load_1m", "load"),
        ("load5", "load_5m", "load"), ("load15", "load_15m", "load"),
        ("conn_count", "connection_count", "connections"), ("conn_max", "connection_limit", "connections"),
        ("mem_total", "memory_total", "bytes"), ("mem_avail", "memory_available", "bytes"),
        ("swap_used", "swap_used", "bytes"), ("uptime", "uptime", "s"),
    ),
    "speedtests": (
        ("down_mbps", "download", "Mb/s"), ("up_mbps", "upload", "Mb/s"),
        ("rtt", "rtt", "ms"), ("ping_ms", "ping", "ms"),
        ("jitter_ms", "jitter", "ms"), ("load_down_ms", "loaded_download_latency", "ms"),
        ("load_up_ms", "loaded_upload_latency", "ms"), ("bytes", "transferred", "bytes"),
        ("auto", "automatic", "bool"),
    ),
}


def open_readonly(path: str | Path, timeout: float = 10) -> sqlite3.Connection:
    """Open an existing database in SQLite read-only mode."""
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    connection = sqlite3.connect(uri, uri=True, timeout=timeout)
    connection.row_factory = sqlite3.Row
    return connection


def _window(start: float, end: float) -> tuple[float, float]:
    try:
        a, b = float(start), float(end)
    except (TypeError, ValueError) as exc:
        raise ValueError("window bounds must be timestamps") from exc
    if not math.isfinite(a) or not math.isfinite(b) or b <= a:
        raise ValueError("window end must be after its finite start")
    if b - a > MAX_WINDOW_S:
        raise ValueError("a single evidence read cannot exceed 24 hours")
    return a, b


def _tables(connection: sqlite3.Connection) -> set[str]:
    return {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type = ?", ("table",))}


def _columns(connection: sqlite3.Connection, table: str) -> set[str]:
    # `table` is always one of the private allow-listed names above.
    return {row[1] for row in connection.execute(f"PRAGMA table_info({table})")}


def _row_id(table: str, row: sqlite3.Row, time_col: str, row_key: str | None = None) -> str:
    key = row[row_key] if row_key and row_key in row.keys() else row[time_col]
    return f"{table}:{key}"


def _add_fields(out: list[Evidence], table: str, row: sqlite3.Row, row_id: str, ts: float) -> None:
    for column, metric, unit in _NUMERIC_FIELDS.get(table, ()):
        if column in row.keys():
            out.append(Evidence(f"{row_id}:{metric}", table, ts, metric, row[column], unit))


def _away_times(connection: sqlite3.Connection, tables: set[str], start: float, end: float, cap: int) -> list[float]:
    if "quality" not in tables or "away" not in _columns(connection, "quality"):
        return []
    rows = connection.execute(
        "SELECT ts FROM quality WHERE ts >= ? AND ts < ? AND away = ? ORDER BY ts LIMIT ?",
        (start, end, 1, cap),
    ).fetchall()
    return [float(row[0]) for row in rows]


def _is_away(ts: float, away_times: list[float]) -> bool:
    # radio and router_health predate network tagging. Exclude their rows when
    # a tagged-away quality sample places them in the same sampling interval.
    return any(abs(ts - away_ts) <= AWAY_MATCH_S for away_ts in away_times)


def _query_rows(connection: sqlite3.Connection, sql: str, params: tuple, cap: int) -> list:
    cursor = connection.execute(sql, (*params, cap))
    rows = cursor.fetchall()
    if rows and not hasattr(rows[0], "keys"):
        names = [column[0] for column in cursor.description]
        return [dict(zip(names, row)) for row in rows]
    return rows


def _read_source(connection: sqlite3.Connection, table: str, start: float, end: float,
                 cap: int, away_times: list[float]) -> tuple[list[Evidence], bool, bool]:
    out: list[Evidence] = []
    columns = _columns(connection, table)
    if table in ("quality", "radio", "router_health", "speedtests"):
        away_filter = " AND (away IS NULL OR away != 1)" if table == "quality" and "away" in columns else ""
        rows = _query_rows(connection,
                           f"SELECT * FROM {table} WHERE ts >= ? AND ts < ?{away_filter} ORDER BY ts LIMIT ?",
                           (start, end), cap)
        for row in rows:
            ts = float(row["ts"])
            row_id = _row_id(table, row, "ts")
            if table != "quality" and _is_away(ts, away_times):
                continue
            _add_fields(out, table, row, row_id, ts)
        return out, table in _tables(connection), len(rows) == cap

    if table == "stability_events":
        rows = _query_rows(connection,
                           "SELECT * FROM stability_events WHERE ts >= ? AND ts < ? ORDER BY ts LIMIT ?",
                           (start, end), cap)
        for row in rows:
            ts = float(row["ts"])
            row_id = _row_id(table, row, "ts", "id")
            for metric in ("source", "kind", "detail", "data"):
                if metric in columns:
                    out.append(Evidence(f"{row_id}:{metric}", table, ts, metric, row[metric], "text"))
        return out, True, len(rows) == cap

    if table == "app_runs":
        rows = _query_rows(connection,
                           "SELECT * FROM app_runs WHERE COALESCE(ended, last, start) >= ? AND start < ? ORDER BY start LIMIT ?",
                           (start, end), cap)
        for row in rows:
            ts = float(row["start"])
            row_id = _row_id(table, row, "start")
            for metric, unit in (("pid", "pid"), ("mode", "text"), ("last", "timestamp"),
                                 ("ended", "timestamp"), ("clean", "bool"), ("end_kind", "text")):
                if metric in columns:
                    out.append(Evidence(f"{row_id}:{metric}", table, ts, metric, row[metric], unit))
        return out, True, len(rows) == cap

    if table == "incidents":
        rows = _query_rows(connection,
                           "SELECT * FROM incidents WHERE COALESCE(end, ?) >= ? AND start < ? ORDER BY start LIMIT ?",
                           (end, start, end), cap)
        for row in rows:
            ts = float(row["start"])
            row_id = _row_id(table, row, "start", "id")
            for metric, unit in (("kind", "text"), ("end", "timestamp"), ("worst_rtt", "ms"),
                                 ("max_loss", "%"), ("samples", "samples")):
                if metric in columns:
                    out.append(Evidence(f"{row_id}:{metric}", table, ts, metric, row[metric], unit))
        return out, True, len(rows) == cap

    if table == "usage_hourly":
        a = datetime.fromtimestamp(start).strftime("%Y-%m-%d %H")
        b = datetime.fromtimestamp(end).strftime("%Y-%m-%d %H")
        rows = _query_rows(connection,
                           "SELECT * FROM usage_hourly WHERE hour >= ? AND hour <= ? ORDER BY hour, mac LIMIT ?",
                           (a, b), cap)
        for row in rows:
            try:
                ts = datetime.strptime(row["hour"], "%Y-%m-%d %H").timestamp()
            except (TypeError, ValueError):
                continue
            if not start <= ts < end:
                continue
            row_id = f"{table}:{row['mac']}:{row['hour']}"
            for metric, unit in (("down", "bytes/hour"), ("up", "bytes/hour")):
                if metric in columns:
                    out.append(Evidence(f"{row_id}:{metric}", table, ts, metric, row[metric], unit))
        return out, True, len(rows) == cap

    if table == "alerts":
        rows = _query_rows(connection,
                           "SELECT * FROM alerts WHERE ts >= ? AND ts < ? ORDER BY ts LIMIT ?",
                           (start, end), cap)
        for row in rows:
            ts = float(row["ts"])
            row_id = _row_id(table, row, "ts", "id")
            for metric in ("category", "title", "body", "toast", "error"):
                if metric in columns:
                    value = row[metric]
                    if isinstance(value, str):
                        value = value[:500]
                    out.append(Evidence(f"{row_id}:{metric}", table, ts, metric, value,
                                        "text" if metric in ("category", "title", "body", "error") else "bool"))
        return out, True, len(rows) == cap

    raise ValueError(f"unsupported evidence source: {table}")


SOURCE_TABLES = ("quality", "radio", "router_health", "stability_events", "app_runs", "incidents",
                 "usage_hourly", "speedtests", "alerts")


def read_evidence(connection: sqlite3.Connection, start: float, end: float,
                  row_cap: int = ROW_CAP, sources: Iterable[str] | None = None) -> EvidenceSet:
    """Read the allow-listed evidence sources within one bounded time window."""
    a, b = _window(start, end)
    if isinstance(row_cap, bool) or not isinstance(row_cap, int) or not 1 <= row_cap <= MAX_ROW_CAP:
        raise ValueError(f"row_cap must be between 1 and {MAX_ROW_CAP}")
    selected = tuple(sources) if sources is not None else SOURCE_TABLES
    if any(table not in SOURCE_TABLES for table in selected):
        raise ValueError("unknown evidence source")
    present = _tables(connection)
    away_times = _away_times(connection, present, a, b, row_cap)
    records: list[Evidence] = []
    counts: dict[str, int] = {}
    missing: list[str] = []
    truncated: list[str] = []
    for table in selected:
        if table not in present:
            missing.append(table)
            counts[table] = 0
            continue
        rows, exists, was_truncated = _read_source(connection, table, a, b, row_cap, away_times)
        if not exists:
            missing.append(table)
            counts[table] = 0
            continue
        records.extend(rows)
        counts[table] = len(rows)
        if was_truncated:
            truncated.append(table)
    records.sort(key=lambda row: (row.row_time, row.source_table, row.id))
    return EvidenceSet(a, b, tuple(records), counts, tuple(missing), tuple(truncated))


def read_quality(connection: sqlite3.Connection, start: float, end: float, row_cap: int = ROW_CAP) -> list[Evidence]:
    return read_evidence(connection, start, end, row_cap, ("quality",)).records


def read_radio(connection: sqlite3.Connection, start: float, end: float, row_cap: int = ROW_CAP) -> list[Evidence]:
    return read_evidence(connection, start, end, row_cap, ("radio",)).records


def read_router_health(connection: sqlite3.Connection, start: float, end: float, row_cap: int = ROW_CAP) -> list[Evidence]:
    return read_evidence(connection, start, end, row_cap, ("router_health",)).records


def read_stability_events(connection: sqlite3.Connection, start: float, end: float, row_cap: int = ROW_CAP) -> list[Evidence]:
    return read_evidence(connection, start, end, row_cap, ("stability_events",)).records


def read_app_runs(connection: sqlite3.Connection, start: float, end: float, row_cap: int = ROW_CAP) -> list[Evidence]:
    return read_evidence(connection, start, end, row_cap, ("app_runs",)).records


def read_incidents(connection: sqlite3.Connection, start: float, end: float, row_cap: int = ROW_CAP) -> list[Evidence]:
    return read_evidence(connection, start, end, row_cap, ("incidents",)).records


def read_usage_hourly(connection: sqlite3.Connection, start: float, end: float, row_cap: int = ROW_CAP) -> list[Evidence]:
    return read_evidence(connection, start, end, row_cap, ("usage_hourly",)).records


def read_speedtests(connection: sqlite3.Connection, start: float, end: float, row_cap: int = ROW_CAP) -> list[Evidence]:
    return read_evidence(connection, start, end, row_cap, ("speedtests",)).records


def read_alerts(connection: sqlite3.Connection, start: float, end: float, row_cap: int = ROW_CAP) -> list[Evidence]:
    return read_evidence(connection, start, end, row_cap, ("alerts",)).records
