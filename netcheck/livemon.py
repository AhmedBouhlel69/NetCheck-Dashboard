"""Live monitor: the connection a few times a second, while someone is watching it.

Every 250 ms it pings the router and 1.1.1.1 side by side and reads this PC's adapter byte counters; every 2 s it
times a DNS lookup and every 5 s an HTTPS request. Pings are sent in-process (icmp.py), so a slow or lost reply never
holds up the next one: several can be in flight, and each sample goes out to the page (server-sent events) the moment
both replies are in. Without in-process ICMP it falls back to the ping program once a second.

It runs only while the page asks for it: the first request starts it and it stops by itself 30 seconds after the last
reader left. Nothing is stored on disk; the last 10 minutes stay in memory.

Data: 4 pings a second to 1.1.1.1 are about 0.5 KB/s, DNS and the empty generate_204 page add a little, so an hour of
watching uses about 2 MB of mobile data (pings to the router stay on the Wi-Fi).
"""
import asyncio
import math
import statistics
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import psutil
import requests

from . import icmp
from .dnsmini import timed_query
from .scanner import local_network, ping_cmd, ping_times, run

FAST_TICK_S = 0.25       # with in-process ICMP
SLOW_TICK_S = 1.0        # falling back to the ping program
DNS_EVERY_S = 2.0
HTTPS_EVERY_S = 5.0
IDLE_STOP_S = 30.0
KEEP_S = 600             # the last 10 minutes stay in memory
WINDOW_S = 60.0          # the summary covers the last minute
TARGET = "1.1.1.1"
NO_REPLY_MS = 1000       # a ping that doesn't come back within this counts as lost


def _pct(vals: list[float], p: float) -> float | None:
    if not vals:
        return None
    s = sorted(vals)
    k = (len(s) - 1) * p / 100
    lo, hi = math.floor(k), math.ceil(k)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def mos(rtt: float | None, jitter: float | None, loss: float | None) -> float | None:
    """Estimated call quality (MOS, 1 to 4.5) from latency, jitter and loss: the simplified ITU-T G.107 E-model
    that VoIP monitors use. 4.3+ is excellent, 4.0 good, 3.6 fair, 3.1 poor, below that bad."""
    if rtt is None or loss is None:
        return None
    eff = rtt + 2 * (jitter or 0) + 10   # round trip plus a jitter buffer and codec delay (the usual monitoring formula)
    r = 93.2 - eff / 40 if eff < 160 else 93.2 - (eff - 120) / 10
    r = max(0.0, min(100.0, r - 2.5 * loss))
    return round(1 + 0.035 * r + 7e-6 * r * (r - 60) * (100 - r), 2)


def _level(v: float | None, good: float, fair: float) -> str | None:
    if v is None:
        return None
    return "good" if v <= good else "warning" if v <= fair else "serious"


# what each activity needs: (latency ms, jitter ms, loss %) for "good", then for "fair"
USES = [
    ("gaming", "Online games", (50, 10, 0.5), (100, 25, 2)),
    ("calls", "Video calls", (100, 20, 1), (200, 40, 3)),
    ("streaming", "Streaming video", (150, 50, 2), (300, 100, 5)),
    ("browsing", "Web browsing", (150, 60, 3), (400, 150, 10)),
]
LEVEL_RANK = {"good": 0, "warning": 1, "serious": 2, "critical": 3}


class LiveMonitor:
    def __init__(self, wan_rate=None):
        self._wan_rate = wan_rate or (lambda: {})   # the router's line rate (B/s), when NetCheck is logged in to it
        self._lock = threading.Lock()
        self._buf: list[dict] = []                  # ordered by send time (replies can come back out of order)
        self._seq = 0
        self._last_touch = 0.0
        # each loop owns its slot while it runs and clears it under the lock when it decides to stop (_still_wanted), so
        # touch() never mistakes a loop that is about to end for a running one, nor starts a second copy of a busy one
        self._thread: threading.Thread | None = None
        self._slow_thread: threading.Thread | None = None
        self._slow: dict = {}                       # latest DNS / HTTPS timing not yet attached to a sample
        self._io_prev = None
        self._net: dict = {}
        self._subs: list[tuple[asyncio.AbstractEventLoop, asyncio.Queue]] = []
        # every lost ping holds a worker for NO_REPLY_MS: room for a second of total loss on both targets
        self._pool = ThreadPoolExecutor(max_workers=24, thread_name_prefix="livemon")
        self.fast = icmp.available()
        self.tick_s = FAST_TICK_S if self.fast else SLOW_TICK_S
        self.started_at: float | None = None

    # ---- lifecycle ----
    def touch(self):
        """Someone is watching: start the sampler if it isn't running."""
        with self._lock:
            self._last_touch = time.time()
            if self._thread is None or not self._thread.is_alive():  # (not alive: it died some other way)
                self.started_at = time.time()
                self._io_prev = None
                self._thread = threading.Thread(target=self._loop, daemon=True, name="livemon")
                self._thread.start()
            if self._slow_thread is None or not self._slow_thread.is_alive():  # busy with an earlier check? It carries on
                self._slow_thread = threading.Thread(target=self._slow_loop, daemon=True, name="livemon-slow")
                self._slow_thread.start()

    def _still_wanted(self, slot: str) -> bool:
        """Checked by each loop before every round. When nobody is watching, the loop gives up its slot under the lock."""
        with self._lock:
            if self._idle():
                setattr(self, slot, None)
                return False
            return True

    def stop(self):
        with self._lock:
            self._last_touch = 0.0

    @property
    def running(self) -> bool:
        return bool(self._thread and not self._idle())

    def _idle(self) -> bool:
        return not self._subs and time.time() - self._last_touch >= IDLE_STOP_S

    # ---- push: one asyncio queue per open stream ----
    def subscribe(self, loop: asyncio.AbstractEventLoop) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=200)
        with self._lock:
            self._subs.append((loop, q))
        self.touch()
        return q

    def unsubscribe(self, q: asyncio.Queue):
        with self._lock:
            self._subs = [s for s in self._subs if s[1] is not q]
            self._last_touch = time.time()   # the 30 s grace starts when the last reader leaves

    @staticmethod
    def _offer(q: asyncio.Queue, item):
        if q.full():          # a reader that fell far behind loses its oldest samples, never blocks the sampler
            try:
                q.get_nowait()
            except asyncio.QueueEmpty:
                pass
        q.put_nowait(item)

    # ---- sampling ----
    def _echo(self, host: str) -> float | None:
        if self.fast:
            try:
                return icmp.echo(host, NO_REPLY_MS)
            except OSError:
                return None
        t = ping_times(run(ping_cmd(host, 1, NO_REPLY_MS), timeout=NO_REPLY_MS / 1000 + 3))
        return t[0] if t else None

    def _adapter_rate(self, now: float, alias: str | None) -> tuple[float | None, float | None]:
        io = psutil.net_io_counters(pernic=True).get(alias) if alias else None
        if not io:
            return None, None
        prev, self._io_prev = self._io_prev, (now, io.bytes_recv, io.bytes_sent)
        if not prev or now <= prev[0] or io.bytes_recv < prev[1]:
            return None, None
        dt = now - prev[0]
        return max(0.0, (io.bytes_recv - prev[1]) / dt), max(0.0, (io.bytes_sent - prev[2]) / dt)

    def _tick(self):
        """Send both pings and read the counters now; the sample is finished by whichever reply comes back last."""
        net = self._net or local_network()
        gw = net.get("gateway") or "192.168.1.1"
        now = time.time()
        down, up = self._adapter_rate(now, net.get("alias"))
        w = self._wan_rate() or {}
        s = {"t": round(now, 3), "rtt": None, "rtt_gw": None, "down": down, "up": up,
             "wan_down": w.get("down_bps"), "wan_up": w.get("up_bps")}
        left = [2]
        done_lock = threading.Lock()

        def done(key, fut):
            try:
                s[key] = fut.result()
            except Exception:
                s[key] = None
            with done_lock:
                left[0] -= 1
                last = left[0] == 0
            if last:
                self._emit(s)

        self._pool.submit(self._echo, gw).add_done_callback(lambda f: done("rtt_gw", f))
        self._pool.submit(self._echo, TARGET).add_done_callback(lambda f: done("rtt", f))

    def _emit(self, s: dict):
        with self._lock:
            if self._slow:
                s.update(self._slow)
                self._slow = {}
            self._seq += 1
            s["seq"] = self._seq
            # keep the buffer in send order: a lost ping finishes up to a second after the ones sent behind it
            i = len(self._buf)
            while i and self._buf[i - 1]["t"] > s["t"]:
                i -= 1
            self._buf.insert(i, s)
            cut, lim = 0, self._buf[-1]["t"] - KEEP_S
            while self._buf[cut]["t"] < lim:
                cut += 1
            if cut:
                del self._buf[:cut]
            subs = list(self._subs)
            summary = summarize(self._buf) if subs else None
        for loop, q in subs:
            try:
                loop.call_soon_threadsafe(self._offer, q, {"s": s, "sum": summary})
            except RuntimeError:   # that stream's event loop is gone
                pass

    def _loop(self):
        nxt = time.perf_counter()
        while self._still_wanted("_thread"):
            try:
                self._tick()
            except Exception as e:
                print("live monitor error:", e)
            nxt += self.tick_s
            delay = nxt - time.perf_counter()
            if delay < 0:            # fell behind (the PC slept): start a fresh schedule instead of bursting
                nxt, delay = time.perf_counter(), 0
            time.sleep(delay)

    def _slow_loop(self):
        last_https = 0.0
        while self._still_wanted("_slow_thread"):
            t0 = time.time()
            try:
                self._net = local_network()   # refreshing it can take seconds (PowerShell): never in the fast loop
                dns_srv = (self._net.get("dns") or [None])[0] or "1.1.1.1"
                d = timed_query(dns_srv, timeout=2.0)
                res = {"dns": d.get("ms") if d.get("ok") else None, "dns_server": dns_srv, "dns_ok": bool(d.get("ok"))}
                if t0 - last_https >= HTTPS_EVERY_S:
                    last_https = t0
                    h0 = time.perf_counter()
                    try:
                        ok = requests.get("https://www.google.com/generate_204", timeout=4).status_code == 204
                    except requests.RequestException:
                        ok = False
                    res.update(https=round((time.perf_counter() - h0) * 1000) if ok else None, https_ok=ok)
                with self._lock:
                    self._slow.update(res)
            except Exception as e:
                print("live monitor (dns/https) error:", e)
            time.sleep(max(0.2, DNS_EVERY_S - (time.time() - t0)))

    # ---- reading ----
    def snapshot(self, after: int = 0) -> dict:
        with self._lock:
            buf = list(self._buf)
        return {"running": self.running, "started_at": self.started_at, "seq": self._seq, "tick_s": self.tick_s,
                "fast": self.fast, "samples": [s for s in buf if s["seq"] > after], "summary": summarize(buf)}


def summarize(buf: list[dict], window: float = WINDOW_S) -> dict | None:
    """The last minute in numbers, with a verdict for each kind of use and where trouble comes from."""
    if not buf:
        return None
    end = buf[-1]["t"]
    w = [s for s in buf if s["t"] >= end - window]
    sent, span = len(w), end - w[0]["t"]
    rtts = [s["rtt"] for s in w if s["rtt"] is not None]
    gws = [s["rtt_gw"] for s in w if s["rtt_gw"] is not None]
    seq_rtts = [s["rtt"] for s in w]
    diffs = [abs(a - b) for a, b in zip(seq_rtts, seq_rtts[1:]) if a is not None and b is not None]
    loss = round(100 * (sent - len(rtts)) / sent, 1) if sent else None
    gw_loss = round(100 * (sent - len(gws)) / sent, 1) if sent else None
    med = statistics.median(rtts) if rtts else None
    jitter = round(statistics.mean(diffs), 1) if diffs else None
    spikes = sum(1 for v in rtts if med is not None and v > max(2 * med, med + 50))
    dns = [s["dns"] for s in w if s.get("dns") is not None]
    https = [s["https"] for s in w if s.get("https") is not None]
    dns_tries = [s for s in w if "dns_ok" in s]
    https_tries = [s for s in w if "https_ok" in s]
    downs = [s["down"] for s in w if s.get("down") is not None]
    ups = [s["up"] for s in w if s.get("up") is not None]
    out = {
        "window_s": round(end - w[0]["t"]) + 1, "samples": sent,
        "rtt": {"now": w[-1]["rtt"], "median": med, "avg": round(statistics.mean(rtts), 1) if rtts else None,
                "min": min(rtts) if rtts else None, "max": max(rtts) if rtts else None,
                "p95": round(_pct(rtts, 95), 1) if rtts else None},
        "gw": {"now": w[-1]["rtt_gw"], "median": statistics.median(gws) if gws else None,
               "p95": round(_pct(gws, 95), 1) if gws else None, "loss": gw_loss},
        "jitter": jitter, "loss": loss, "spikes": spikes,
        "dns": {"median": statistics.median(dns) if dns else None, "fails": sum(1 for s in dns_tries if not s["dns_ok"]),
                "tries": len(dns_tries)},
        "https": {"median": statistics.median(https) if https else None, "fails": sum(1 for s in https_tries if not s["https_ok"]),
                  "tries": len(https_tries)},
        "pc": {"down_now": w[-1].get("down"), "up_now": w[-1].get("up"), "down_peak": max(downs) if downs else None,
               "up_peak": max(ups) if ups else None, "down_avg": statistics.mean(downs) if downs else None,
               "up_avg": statistics.mean(ups) if ups else None},
        "mos": mos(med, jitter, loss),
    }
    # ---- verdicts: for each use, the worst of latency / jitter / loss against its limits
    uses = []
    for key, label, good, fair in USES:
        if med is None:
            lv, why = "critical", "no replies from the internet"
        else:
            parts = [("latency", med, "ms"), ("jitter", jitter or 0, "ms"), ("loss", loss or 0, "%")]
            lv, why = "good", ""
            for (name, v, unit), g, f in zip(parts, good, fair):
                l = "good" if v <= g else "warning" if v <= f else "serious"
                if LEVEL_RANK[l] > LEVEL_RANK[lv]:
                    lv, why = l, f"{name} {v:.0f}{unit}" if unit == "ms" else f"{name} {v:.1f}{unit}"
        uses.append({"key": key, "label": label, "level": lv, "why": why})
    out["uses"] = uses
    # ---- where the trouble is: the Wi-Fi hop (PC to router) or beyond the router
    gw_med = out["gw"]["median"]
    if not gws and span >= 2:
        where = ("critical", "The router isn't answering: the problem is the Wi-Fi link or the router itself.")
    elif not rtts and span >= 2:
        where = ("critical", "The router answers but the internet doesn't: the mobile network or the provider is down.")
    elif (gw_loss or 0) >= 5 or (gw_med or 0) > 30:
        where = ("warning", f"The Wi-Fi hop is weak ({gw_med:.0f} ms, {gw_loss:.0f}% loss to the router): move closer or use 5 GHz."
                 if gw_med is not None else "The Wi-Fi hop drops packets.")
    elif (loss or 0) >= 2 or (med or 0) > 150 or (jitter or 0) > 30:
        where = ("warning", "The Wi-Fi hop is fine; the delay or loss comes from beyond the router (mobile network or provider).")
    elif spikes >= 3:
        where = ("warning", f"Mostly steady, but {spikes} pings in the last minute took over twice the usual time (lag spikes).")
    else:
        where = ("good", "Steady: the Wi-Fi hop and the internet are both answering quickly.")
    out["diagnosis"] = {"level": where[0], "text": where[1]}
    out["level"] = max((u["level"] for u in uses if u["key"] in ("calls", "browsing")), key=lambda l: LEVEL_RANK[l])
    if LEVEL_RANK[where[0]] > LEVEL_RANK[out["level"]]:
        out["level"] = where[0]
    return out
