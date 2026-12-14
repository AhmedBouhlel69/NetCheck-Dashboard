"""Small, read-only live checks for an incident that is still open.

The three check groups share a 20-second wall-clock budget. They make no
traffic load, router changes, or reboot requests.
"""
from __future__ import annotations

import concurrent.futures
import threading
import time
from typing import Callable

from .. import conn, dnsmini, scanner

MAX_LIVE_CHECKS = 3
MAX_LIVE_SECONDS = 20.0


def _pings(network: dict) -> dict:
    gateway = network.get("gateway")
    targets = {"router": gateway, "1.1.1.1": "1.1.1.1", "8.8.8.8": "8.8.8.8"}
    out = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=3, thread_name_prefix="investigation-ping") as pool:
        futures = {name: pool.submit(scanner.run, scanner.ping_cmd(host, 2, 500), 2.5)
                   for name, host in targets.items() if host}
        for name, future in futures.items():
            try:
                output = future.result(timeout=3)
                replies = scanner.ping_times(output)
                out[name] = {"sent": 2, "received": len(replies),
                             "avg_ms": round(sum(replies) / len(replies), 1) if replies else None}
            except Exception as exc:
                out[name] = {"error": type(exc).__name__}
    return {"name": "reachability", "at": time.time(), "results": out}


def _dns_https(network: dict) -> dict:
    servers = network.get("dns") or []
    server = next((str(item) for item in servers if item), "1.1.1.1")
    with concurrent.futures.ThreadPoolExecutor(max_workers=2, thread_name_prefix="investigation-net") as pool:
        dns = pool.submit(dnsmini.timed_query, server, "www.google.com", 3.0)
        https = pool.submit(conn.https_check, (3.0, 4.0))
        try:
            dns_result = dns.result(timeout=4) if dns else {"ok": False, "error": "no_dns_server"}
        except Exception as exc:
            dns_result = {"ok": False, "error": type(exc).__name__}
        try:
            https_result = https.result(timeout=5)
        except Exception as exc:
            https_result = {"ok": False, "error": type(exc).__name__}
    return {"name": "dns_https", "at": time.time(), "dns": dns_result, "https": https_result}


def run_live_checks(network_info: Callable[[], dict], router_snapshot: Callable[[], dict],
                    budget_s: float = MAX_LIVE_SECONDS,
                    cancel_event: threading.Event | None = None) -> dict:
    """Run three read-only check groups in parallel and return by the shared deadline."""
    started = time.monotonic()
    budget_s = max(0.1, min(float(budget_s), MAX_LIVE_SECONDS))
    deadline = started + budget_s
    if cancel_event and cancel_event.is_set():
        return {"started_at": time.time(), "duration_s": 0.0, "budget_s": budget_s,
                "checks": [{"name": "cancelled", "error": "cancel_requested"}] * MAX_LIVE_CHECKS}
    try:
        setup = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="investigation-net-info")
        net_future = setup.submit(network_info)
        network = net_future.result(timeout=min(2.5, max(0.1, deadline - time.monotonic()))) or {}
        setup.shutdown(wait=False, cancel_futures=True)
    except Exception:
        network = {}
        try:
            net_future.cancel()
            setup.shutdown(wait=False, cancel_futures=True)
        except Exception:
            pass
    if cancel_event and cancel_event.is_set():
        return {"started_at": time.time() - (time.monotonic() - started),
                "duration_s": round(time.monotonic() - started, 2), "budget_s": budget_s,
                "checks": [{"name": "cancelled", "error": "cancel_requested"}] * MAX_LIVE_CHECKS}
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=MAX_LIVE_CHECKS, thread_name_prefix="investigation-live")
    futures = [
        pool.submit(_pings, network),
        pool.submit(_dns_https, network),
        pool.submit(lambda: {"name": "router_snapshot", "at": time.time(), **(router_snapshot() or {})}),
    ]
    results = []
    for future in futures:
        if cancel_event and cancel_event.is_set():
            future.cancel()
            results.append({"name": "cancelled", "error": "cancel_requested"})
            continue
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            results.append({"name": "not_completed", "error": "time_budget"})
            continue
        try:
            while remaining > 0:
                try:
                    results.append(future.result(timeout=min(remaining, 0.25)))
                    break
                except concurrent.futures.TimeoutError:
                    if cancel_event and cancel_event.is_set():
                        future.cancel()
                        results.append({"name": "cancelled", "error": "cancel_requested"})
                        break
                    remaining = deadline - time.monotonic()
            else:
                results.append({"name": "not_completed", "error": "time_budget"})
        except Exception as exc:
            results.append({"name": "unavailable", "error": type(exc).__name__})
    pool.shutdown(wait=False, cancel_futures=True)
    return {"started_at": time.time() - (time.monotonic() - started),
            "duration_s": round(min(time.monotonic() - started, budget_s), 2),
            "budget_s": budget_s, "checks": results[:MAX_LIVE_CHECKS]}
