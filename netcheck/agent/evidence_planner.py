"""Read only the requested window. The model never sees samples, logs or names."""
from concurrent.futures import ThreadPoolExecutor, wait
import math

from .contracts import EvidenceBundle, EvidenceItem

_POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix="theta-evidence")
UNITS = dict(ping="ms", median="ms", peak="ms", usual="ms", router="ms", jitter="ms",
             loss="%", spikes="", busy_spikes="", paired="", spike_router="ms", spike_ping="ms")
SCOPE = {"simple_measurement": {"ping", "usual"}, "comparison": {"median", "usual"},
         "chart_explain": {"median", "peak"}, "definition": set(), "greeting": set()}


def collect(scope, metrics, source, timestamp=None):
    items = []
    for key, unit in UNITS.items():
        if key not in SCOPE.get(scope, UNITS):
            continue
        v = metrics.get(key)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0:
            continue
        if (key == "loss" and v > 100) or (not unit and not float(v).is_integer()):
            continue
        items.append(EvidenceItem(key, v, unit, source, timestamp))
    return EvidenceBundle(scope, tuple(items), source)


def parallel(readers, timeout=0.8):
    jobs = {key: _POOL.submit(fn) for key, fn in readers.items()}
    done, pending = wait(jobs.values(), timeout=timeout)
    for job in pending:
        job.cancel()
    return {k: job.result() for k, job in jobs.items() if job in done and not job.exception()}


def _window(data, window, scope):
    frame = data.quality(window)
    stats = data.qstats(frame)
    if not stats:
        return {}
    metrics = dict(median=stats["median"], peak=stats["max"], jitter=stats["jitter"],
                   router=stats["gw"], loss=stats["loss"])
    if scope == "simple_measurement":
        # Never substitute a period median for the latest sample.
        metrics["ping"] = frame.loc[frame.ts.idxmax(), "rtt"]
        if metrics["ping"] is not None:
            metrics["ping"] = float(metrics["ping"])
    if scope in ("followup", "diagnosis") and stats["median"] is not None:
        threshold = max(2 * stats["median"], stats["median"] + 50)
        # Each comparison has its own denominator. Never join independent peaks.
        matched = frame.loc[frame.rtt > threshold, ["rtt", "rtt_gw"]].dropna()
        matched = matched[matched.rtt_gw >= 0]
        if len(matched):
            metrics.update(paired=len(matched), spike_router=float(matched.rtt_gw.median()),
                           spike_ping=float(matched.rtt.median()))
        pairs = frame[["rtt", "up"]].dropna()
        pairs = pairs[pairs.up >= 0]
        if len(pairs) >= 10:
            spikes = pairs.rtt > threshold
            # Only count co-occurrences, never infer line capacity from traffic.
            busy = (pairs.up >= pairs.up.quantile(.9)) & (pairs.up > pairs.up.median()) & (pairs.up >= 125000)
            metrics.update(spikes=int(spikes.sum()), busy_spikes=int((spikes & busy).sum()))
    return metrics


def history(scope, data, window):
    reads = {"quality": lambda: _window(data, window, scope)}
    if scope in ("diagnosis", "simple_measurement", "comparison", "followup"):
        reads["usual"] = lambda: data.usual_q(window, "median")
    result = parallel(reads)
    return collect(scope, dict(result.get("quality", {}), usual=result.get("usual")), "history", window.end)
