"""Internet connection checks: latency/jitter/loss, DNS, public IP/ISP, speed test, this PC's traffic."""
import re
import statistics
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import psutil
import requests

from .dnsmini import timed_query
from .scanner import local_network, ping_cmd, ping_times, run, wifi_link

_pool = ThreadPoolExecutor(max_workers=8)


def ping_stats(host: str, count: int = 10) -> dict:
    times = ping_times(run(ping_cmd(host, count, 1500), timeout=count * 2 + 5))
    res = {"host": host, "sent": count, "received": len(times),
           "loss_pct": round(100 * (count - len(times)) / count, 1)}
    if times:
        diffs = [abs(a - b) for a, b in zip(times, times[1:])]
        res.update(min=min(times), avg=round(statistics.mean(times), 1), max=max(times),
                   jitter=round(statistics.mean(diffs), 1) if diffs else 0.0)
    return res


def public_info() -> dict:
    try:
        d = requests.get("https://ipinfo.io/json", timeout=6).json()
        return {"ip": d.get("ip"), "isp": d.get("org"), "city": d.get("city"),
                "region": d.get("region"), "country": d.get("country"), "hostname": d.get("hostname")}
    except Exception as e:
        return {"error": type(e).__name__}


def https_check(timeout: tuple[float, float] = (3.0, 4.0)) -> dict:
    """One small HTTPS reachability check, without the larger connection test's ping suite."""
    started = time.perf_counter()
    try:
        response = requests.get("https://www.google.com/generate_204", timeout=timeout, allow_redirects=False)
        return {"ok": response.status_code == 204, "status": response.status_code,
                "ms": round((time.perf_counter() - started) * 1000, 1)}
    except requests.RequestException as exc:
        return {"ok": False, "error": type(exc).__name__}


def full_test() -> dict:
    net = local_network()
    gw = net.get("gateway") or "192.168.1.1"
    dns_servers = list(dict.fromkeys((net.get("dns") or []) + ["1.1.1.1", "8.8.8.8"]))[:4]
    f_gw = _pool.submit(ping_stats, gw, 10)
    f_cf = _pool.submit(ping_stats, "1.1.1.1", 10)
    f_gg = _pool.submit(ping_stats, "8.8.8.8", 10)
    f_pub = _pool.submit(public_info)
    f_dns = [_pool.submit(timed_query, s) for s in dns_servers]
    t0 = time.perf_counter()
    try:
        r = requests.get("https://www.google.com/generate_204", timeout=5)
        http_ok, http_ms = r.status_code == 204, round((time.perf_counter() - t0) * 1000)
    except requests.RequestException:
        http_ok, http_ms = False, None
    res = {
        "gateway": f_gw.result(), "internet": [f_cf.result(), f_gg.result()],
        "dns": [f.result() for f in f_dns], "public": f_pub.result(),
        "http": {"ok": http_ok, "ms": http_ms}, "wifi": wifi_link(), "adapter": _adapter(net),
        "at": time.time(),
    }
    res["verdict"] = _verdict(res)
    res["verdict"]["checks"] = _checks(res)
    return res


def _adapter(net: dict) -> dict:
    return {k: net.get(k) for k in ("alias", "desc", "mac", "speed", "ip", "prefix", "gateway", "dns")}


def _verdict(r: dict) -> dict:
    gw, inet = r["gateway"], [x for x in r["internet"] if x["received"]]
    if not gw["received"]:
        return {"level": "critical", "text": "Can't reach the router - Wi-Fi link problem"}
    if not inet and not r["http"]["ok"]:
        return {"level": "critical", "text": "Router reachable, but no internet behind it"}
    loss = min(x["loss_pct"] for x in r["internet"])  # one target dropping pings = ICMP rate limiting
    avg = min((x["avg"] for x in inet), default=999)
    jit = min((x.get("jitter", 0) for x in inet), default=0)
    if gw["loss_pct"] > 10:
        return {"level": "serious", "text": f"Wi-Fi drops packets to the router ({gw['loss_pct']}% loss)"}
    if loss >= 10 or avg > 200:
        return {"level": "serious", "text": f"Poor internet: {avg} ms latency, {loss}% loss"}
    if loss > 0 or avg > 80 or jit > 30:
        return {"level": "warning", "text": f"Usable but unstable: {avg} ms, jitter {jit} ms, {loss}% loss"}
    return {"level": "good", "text": f"Healthy: {avg} ms latency, jitter {jit} ms, no loss"}


def _checks(r: dict) -> list[dict]:
    """The rules behind _verdict, each with its measured value, limits and outcome, so the page can say why.
    The verdict's level is the worst level among these checks."""
    gw, inet = r["gateway"], [x for x in r["internet"] if x["received"]]
    reach = bool(inet) or r["http"]["ok"]
    out = [{"label": "Router answers", "value": f"{gw['received']} of {gw['sent']} pings",
            "rule": "any reply", "level": "good" if gw["received"] else "critical"},
           {"label": "Internet reachable", "value": ", ".join(
               [f"{x['host']} {'ok' if x['received'] else 'no reply'}" for x in r["internet"]] + [f"HTTPS {'ok' if r['http']['ok'] else 'failed'}"]),
            "rule": "1.1.1.1, 8.8.8.8 or HTTPS answers", "level": "good" if reach else "critical"}]
    if not gw["received"] or not reach:
        return out
    loss = min(x["loss_pct"] for x in r["internet"])
    avg = min((x["avg"] for x in inet), default=999)
    jit = min((x.get("jitter", 0) for x in inet), default=0)
    out += [{"label": "Wi-Fi loss to the router", "value": f"{gw['loss_pct']}%", "rule": "over 10% = problem",
             "level": "serious" if gw["loss_pct"] > 10 else "good"},
            {"label": "Internet packet loss", "value": f"{loss}%", "rule": "0% good · under 10% unstable · 10%+ poor",
             "level": "serious" if loss >= 10 else "warning" if loss > 0 else "good",
             "note": "lowest of the two targets (one target dropping pings is usually rate limiting)"},
            {"label": "Internet latency", "value": f"{avg} ms", "rule": "up to 80 ms good · up to 200 ms unstable · over 200 ms poor",
             "level": "serious" if avg > 200 else "warning" if avg > 80 else "good", "note": "best of the two targets"},
            {"label": "Jitter", "value": f"{jit} ms", "rule": "up to 30 ms good · over 30 ms unstable",
             "level": "warning" if jit > 30 else "good"}]
    return out


# ---------- speed test (Cloudflare) ----------
_speed_lock = threading.Lock()
SPEED_HOST = "https://speed.cloudflare.com"
# what the running test is doing right now, for the page's live gauge (GET /api/speedtest/progress): the page turns the
# byte counter into a rate by comparing two polls
SPEED = {"phase": "idle", "bytes": 0, "t0": 0.0, "run": 0, "ping_ms": None}


def speed_progress() -> dict:
    return dict(SPEED, now=time.perf_counter())


def _set_phase(phase: str):
    SPEED.update(phase=phase, bytes=0, t0=time.perf_counter())


def _latency_samples(session, n: int, gap: float, stop: threading.Event | None = None) -> list[float]:
    """Round trips (ms) of tiny requests on one kept-alive connection; the first one pays the TLS handshake and is dropped."""
    out = []
    for i in range(n + 1):
        if stop is not None and stop.is_set():
            break
        t = time.perf_counter()
        try:
            session.get(f"{SPEED_HOST}/__down?bytes=0", timeout=5)
        except requests.RequestException:
            continue
        out.append((time.perf_counter() - t) * 1000)
        time.sleep(gap)
    return out[1:]


def _ping() -> dict:
    sess = requests.Session()
    try:
        t = _latency_samples(sess, 8, 0.08)
    finally:
        sess.close()
    if not t:
        return {}
    d = [abs(a - b) for a, b in zip(t, t[1:])]
    return {"ms": round(statistics.median(t), 1), "jitter": round(statistics.mean(d), 1) if d else 0.0}


class _Loaded:
    """Latency measured while a transfer fills the line (bufferbloat): a side thread pings every 250 ms until stopped."""

    def __init__(self):
        self.stop, self.samples = threading.Event(), []
        self.t = threading.Thread(target=self._run, daemon=True)

    def _run(self):
        sess = requests.Session()
        try:
            while not self.stop.is_set():
                self.samples += _latency_samples(sess, 1, 0.2, self.stop)
        finally:
            sess.close()

    def __enter__(self):
        self.t.start()
        return self

    def __exit__(self, *a):
        self.stop.set()
        self.t.join(3)

    @property
    def ms(self):
        return round(statistics.median(self.samples), 1) if self.samples else None


def speed_test(max_mb_down: int = 40, max_mb_up: int = 10, seconds: float = 8.0) -> dict:
    """Latency, then parallel download and upload against speed.cloudflare.com (each stops at the time OR the data cap),
    with latency measured again under each load."""
    if not _speed_lock.acquire(blocking=False):
        return {"error": "A speed test is already running"}
    try:
        SPEED["run"] += 1
        _set_phase("ping")
        ping = _ping()
        SPEED["ping_ms"] = ping.get("ms")
        _set_phase("download")
        with _Loaded() as ld:
            down = _down(max_mb_down * 1_000_000, seconds)
        _set_phase("upload")
        with _Loaded() as lu:
            up = _up(max_mb_up * 1_000_000, seconds)
        return {"download": down, "upload": up, "ping": ping, "loaded": {"down_ms": ld.ms, "up_ms": lu.ms}, "at": time.time()}
    finally:
        SPEED["phase"] = "idle"
        _speed_lock.release()


def _transfer(cap: int, seconds: float, step) -> dict:
    """Run `step(stop, add)` in 4 threads until the data cap or the time limit; `add(n)` counts bytes and may end the test."""
    total, stop, lock = [0], threading.Event(), threading.Lock()
    t0 = time.perf_counter()

    def add(n):
        with lock:
            total[0] += n
            SPEED["bytes"] = total[0]
            if total[0] >= cap or time.perf_counter() - t0 > seconds:
                stop.set()

    ts = [threading.Thread(target=step, args=(stop, add), daemon=True) for _ in range(4)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(seconds + 12)
    el = time.perf_counter() - t0
    return {"mbps": round(total[0] * 8 / el / 1e6, 2) if el else 0, "bytes": total[0], "seconds": round(el, 1)}


def _down(cap: int, seconds: float) -> dict:
    def worker(stop, add):
        while not stop.is_set():
            try:
                with requests.get(f"{SPEED_HOST}/__down?bytes=25000000", stream=True, timeout=10) as r:
                    for chunk in r.iter_content(65536):
                        add(len(chunk))
                        if stop.is_set():
                            return
            except requests.RequestException:
                return
    return _transfer(cap, seconds, worker)


def _up(cap: int, seconds: float) -> dict:
    blob = b"0" * 400_000

    def worker(stop, add):
        sess = requests.Session()
        try:
            while not stop.is_set():
                try:
                    r = sess.post(f"{SPEED_HOST}/__up", data=blob, timeout=15)
                except requests.RequestException:
                    return
                if not r.ok:
                    return
                add(len(blob))
        finally:
            sess.close()
    return _transfer(cap, seconds, worker)


# ---------- this PC's own traffic ----------
_last_io: dict = {}


def pc_traffic() -> dict:
    alias = local_network().get("alias")
    io = psutil.net_io_counters(pernic=True).get(alias)
    if not io:
        return {}
    now = time.time()
    prev = _last_io.get(alias)
    _last_io[alias] = (now, io.bytes_recv, io.bytes_sent)
    res = {"adapter": alias, "recv_total": io.bytes_recv, "sent_total": io.bytes_sent,
           "since_boot": psutil.boot_time()}
    if prev and now > prev[0]:
        dt = now - prev[0]
        res["down_bps"] = max(0, (io.bytes_recv - prev[1]) / dt)
        res["up_bps"] = max(0, (io.bytes_sent - prev[2]) / dt)
    return res
