"""Stability: why things stop. Separates four causes that look the same from the outside (a gap in the history):

- NetCheck itself: a crash log (uncaught exceptions in any thread, hard crashes via faulthandler), a heartbeat every
  minute and a clean-shutdown marker. A run that ended without the marker crashed, was killed, or went down with the PC.
- The PC: sleep, resume, shutdown, boot and unexpected shutdowns (with the blue-screen code, if any), from the Windows
  System event log (Kernel-Power, Power-Troubleshooter, EventLog, User32) or, on Linux, journalctl.
- The router: its uptime (system.info) read every minute. When the boot time moves forward, the router restarted;
  the cause is labelled from what NetCheck knows (requested from NetCheck, automatic recovery, low memory / high load /
  API stalls just before, or no warning at all).
- The mobile link: already in the outage log and the radio table.

Events go to `stability_events`; NetCheck runs go to `app_runs`. Gaps in the 30-s quality samples are labelled on
demand by matching them against both.
"""
import faulthandler
import json
import os
import re
import sys
import threading
import time
import traceback
from datetime import datetime

from .identify import DATA_DIR
from .scanner import IS_WIN, powershell_json, run

CRASH_LOG = DATA_DIR / "crash.log"
BEAT_S = 60
GAP_MIN_S = 300                 # a pause in the 30-s samples shorter than this isn't worth explaining
REBOOT_TOLERANCE_S = 120        # boot time = now - uptime jitters by the poll's latency
REQUESTED_WINDOW_S = 900        # a restart this soon after NetCheck asked for one was the requested one
LOW_MEM_B = 60 * 2**20
HIGH_LOAD = 12.0

# Windows System log: (provider, id) -> kind
WIN_EVENTS = {("Microsoft-Windows-Kernel-Power", 42): "sleep", ("Microsoft-Windows-Kernel-Power", 506): "sleep",
              ("Microsoft-Windows-Kernel-Power", 107): "resume", ("Microsoft-Windows-Kernel-Power", 507): "resume",
              ("Microsoft-Windows-Power-Troubleshooter", 1): "resume",
              ("Microsoft-Windows-Kernel-Power", 41): "unexpected_shutdown", ("EventLog", 6008): "unexpected_shutdown",
              ("EventLog", 6006): "shutdown", ("User32", 1074): "shutdown", ("EventLog", 6005): "boot"}
BUGCHECKS = {0x50: "PAGE_FAULT_IN_NONPAGED_AREA (usually a driver or faulty RAM)",
             0x0A: "IRQL_NOT_LESS_OR_EQUAL (usually a driver)", 0xD1: "DRIVER_IRQL_NOT_LESS_OR_EQUAL (a driver)",
             0x1E: "KMODE_EXCEPTION_NOT_HANDLED (a driver)", 0x3B: "SYSTEM_SERVICE_EXCEPTION (a driver or system file)",
             0x7E: "SYSTEM_THREAD_EXCEPTION_NOT_HANDLED (a driver)", 0x9F: "DRIVER_POWER_STATE_FAILURE (a driver, during sleep or wake)",
             0x133: "DPC_WATCHDOG_VIOLATION (a driver or storage firmware)", 0x124: "WHEA_UNCORRECTABLE_ERROR (hardware: CPU, RAM, overheating)",
             0xEF: "CRITICAL_PROCESS_DIED", 0x1A: "MEMORY_MANAGEMENT (often faulty RAM)", 0xC2: "BAD_POOL_CALLER (a driver)",
             0x139: "KERNEL_SECURITY_CHECK_FAILURE (a driver or corrupted memory)"}

MINIDUMP_HINT = r"see the crash dump in C:\Windows\Minidump"
GAP_LABEL = {"pc_sleep": "PC asleep", "pc_off": "PC switched off or restarted", "pc_crash": "PC froze, crashed or lost power",
             "netcheck_stopped": "NetCheck was closed", "netcheck_crash": "NetCheck stopped unexpectedly",
             "not_running": "NetCheck wasn't running", "unknown": "No samples (cause unknown)"}


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%a %d %b %H:%M")


class Stability:
    def __init__(self, hist):
        self.h = hist                       # History: shared SQLite connection, lock and settings
        self.started = time.time()
        self.pid = os.getpid()
        self._crash_fh = None
        self._pc_cache: dict = {}
        with self.h.lock:
            self.h.db.executescript("""
            CREATE TABLE IF NOT EXISTS stability_events (id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, source TEXT,
                kind TEXT, detail TEXT, data TEXT);
            CREATE INDEX IF NOT EXISTS idx_stab_ts ON stability_events(ts);
            CREATE TABLE IF NOT EXISTS app_runs (start REAL PRIMARY KEY, pid INTEGER, mode TEXT, last REAL, ended REAL,
                clean INTEGER DEFAULT 0, end_kind TEXT);
            CREATE TABLE IF NOT EXISTS router_snap (ts REAL PRIMARY KEY, overlay_free INTEGER, overlay_size INTEGER,
                tmp_free INTEGER, procs TEXT);
            """)
            self.h.db.commit()

    # ---------------- crash log ----------------
    def install_crash_hooks(self):
        """Uncaught exceptions anywhere (main thread or a background loop) and hard crashes end up in data/crash.log."""
        CRASH_LOG.parent.mkdir(parents=True, exist_ok=True)
        if CRASH_LOG.exists() and CRASH_LOG.stat().st_size > 2_000_000:
            CRASH_LOG.replace(CRASH_LOG.with_suffix(".old.log"))
        try:
            self._crash_fh = open(CRASH_LOG, "a", encoding="utf-8", buffering=1)
            faulthandler.enable(self._crash_fh)          # segfaults, aborts: Python's own traceback dump
        except OSError:
            self._crash_fh = None
        prev_sys, prev_thread = sys.excepthook, threading.excepthook

        def on_sys(tp, val, tb):
            self._crash("main", tp, val, tb)
            prev_sys(tp, val, tb)

        def on_thread(args):
            if args.exc_type is not SystemExit:
                self._crash(args.thread.name if args.thread else "thread", args.exc_type, args.exc_value, args.exc_traceback)
            prev_thread(args)
        sys.excepthook, threading.excepthook = on_sys, on_thread

    def _crash(self, where: str, tp, val, tb):
        text = "".join(traceback.format_exception(tp, val, tb))
        if self._crash_fh:
            try:
                self._crash_fh.write(f"\n=== {datetime.now():%Y-%m-%d %H:%M:%S} pid {self.pid} in {where} ===\n{text}")
            except Exception:
                pass
        try:
            self.event("netcheck", "thread_crash" if where != "main" else "crash",
                       f"{where}: {tp.__name__}: {str(val)[:200]}", {"thread": where, "traceback": text[-2000:]})
        except Exception:
            pass

    def crash_log_tail(self, since: float | None = None, max_chars: int = 3000) -> str | None:
        try:
            if since and CRASH_LOG.stat().st_mtime < since:
                return None
            return CRASH_LOG.read_text("utf-8", errors="replace")[-max_chars:] or None
        except OSError:
            return None

    # ---------------- events ----------------
    def event(self, source: str, kind: str, detail: str, data: dict | None = None, ts: float | None = None) -> int:
        with self.h.lock:
            eid = self.h.db.execute("INSERT INTO stability_events (ts, source, kind, detail, data) VALUES (?,?,?,?,?)",
                                    (ts or time.time(), source, kind, detail, json.dumps(data or {}))).lastrowid
            self.h.db.execute("DELETE FROM stability_events WHERE ts < ?", (time.time() - 400 * 86400,))
            self.h.db.commit()
        return eid

    def events(self, since: float) -> list[dict]:
        with self.h.lock:
            rows = self.h.db.execute("SELECT id, ts, source, kind, detail, data FROM stability_events WHERE ts >= ? "
                                     "ORDER BY ts DESC", (since,)).fetchall()
        out = []
        for i, ts, src, kind, detail, data in rows:
            d = json.loads(data or "{}")
            d.pop("traceback", None)  # the full text stays in crash.log
            out.append({"id": i, "ts": ts, "source": src, "kind": kind, "detail": detail, "data": d})
        return out

    def _has_event(self, source: str, kind: str, ts: float, within: float) -> bool:
        with self.h.lock:
            return self.h.db.execute("SELECT 1 FROM stability_events WHERE source = ? AND kind = ? AND ts BETWEEN ? AND ?",
                                     (source, kind, ts - within, ts + within)).fetchone() is not None

    # ---------------- NetCheck runs: heartbeat and clean-shutdown marker ----------------
    def start_run(self):
        """Look at how the previous run ended, then open this one."""
        now = self.started
        with self.h.lock:
            prev = self.h.db.execute("SELECT start, pid, last, ended, clean FROM app_runs ORDER BY start DESC LIMIT 1").fetchone()
            self.h.db.execute("INSERT OR REPLACE INTO app_runs (start, pid, mode, last, ended, clean) VALUES (?,?,?,?,NULL,0)",
                              (now, self.pid, os.environ.get("NETCHECK_MODE", "console"), now))
            self.h.db.execute("DELETE FROM app_runs WHERE start < ?", (now - 400 * 86400,))
            self.h.db.commit()
        if prev and not prev[4]:  # reading the event log can take seconds: don't hold up startup
            threading.Thread(target=self._classify_end, args=(prev, now), daemon=True, name="stability-start").start()

    def _classify_end(self, prev, now: float):
        try:
            start, pid, last = prev[0], prev[1], prev[2] or prev[0]
            pc = self.pc_events(last - 60, now)
            kinds = {e["kind"] for e in pc}
            crash = self.crash_log_tail(since=last - 5)
            if "unexpected_shutdown" in kinds:
                end_kind, detail = "pc_crash", "NetCheck stopped because the PC froze, crashed or lost power."
            elif kinds & {"shutdown", "boot"}:
                end_kind, detail = "pc_off", "NetCheck stopped because the PC was shut down or restarted."
            elif crash:
                end_kind, detail = "crash", "NetCheck crashed (details in data/crash.log)."
            else:
                end_kind, detail = "killed", ("NetCheck stopped without closing properly: its window was closed, "
                                              "the process was ended, or Python itself crashed.")
            with self.h.lock:
                self.h.db.execute("UPDATE app_runs SET ended = ?, end_kind = ? WHERE start = ?", (last, end_kind, start))
                self.h.db.commit()
            if end_kind in ("crash", "killed"):
                self.event("netcheck", end_kind, detail, {"pid": pid, "ran_from": start, "crash_log": (crash or "")[-1500:]}, ts=last)
        except Exception as e:
            print("stability: couldn't classify the previous run:", e)

    def beat(self):
        with self.h.lock:
            self.h.db.execute("UPDATE app_runs SET last = ? WHERE start = ?", (time.time(), self.started))
            self.h.db.commit()

    def mark_clean(self, how: str = "quit"):
        """Called on Quit, Restart and a normal server shutdown (Ctrl+C)."""
        now = time.time()
        with self.h.lock:
            self.h.db.execute("UPDATE app_runs SET last = ?, ended = ?, clean = 1, end_kind = ? WHERE start = ?",
                              (now, now, how, self.started))
            self.h.db.commit()

    def runs(self, since: float) -> list[dict]:
        with self.h.lock:
            rows = self.h.db.execute("SELECT start, pid, mode, last, ended, clean, end_kind FROM app_runs "
                                     "WHERE COALESCE(ended, last) >= ? ORDER BY start", (since,)).fetchall()
        return [dict(zip(("start", "pid", "mode", "last", "ended", "clean", "end_kind"), r)) for r in rows]

    # ---------------- the PC: sleep, shutdown, crashes ----------------
    def pc_events(self, a: float, b: float) -> list[dict]:
        """Power events between a and b (epoch seconds), oldest first. Cached for a minute per window."""
        key = (int(a // 60), int(b // 60))
        hit = self._pc_cache.get(key)
        if hit and time.time() - hit[0] < 60:
            return hit[1]
        evs = self._win_events(a, b) if IS_WIN else self._linux_events(a, b)
        if len(self._pc_cache) > 64:
            self._pc_cache.clear()
        self._pc_cache[key] = (time.time(), evs)
        return evs

    @staticmethod
    def _win_events(a: float, b: float) -> list[dict]:
        ids = ",".join(str(i) for i in sorted({i for _, i in WIN_EVENTS}))
        rows = powershell_json(f"""
$a = [DateTimeOffset]::FromUnixTimeSeconds({int(a)}).LocalDateTime
$b = [DateTimeOffset]::FromUnixTimeSeconds({int(b) + 1}).LocalDateTime
@(Get-WinEvent -FilterHashtable @{{LogName='System'; StartTime=$a; EndTime=$b; Id=@({ids})}} -ErrorAction SilentlyContinue |
  Where-Object {{ $_.ProviderName -in 'Microsoft-Windows-Kernel-Power','Microsoft-Windows-Power-Troubleshooter','EventLog','User32' }} |
  ForEach-Object {{
    $bc = $null
    if ($_.Id -eq 41) {{ $x = [xml]$_.ToXml(); $bc = ($x.Event.EventData.Data | Where-Object Name -eq 'BugcheckCode').'#text' }}
    [pscustomobject]@{{ t = [DateTimeOffset]::new($_.TimeCreated).ToUnixTimeSeconds(); id = $_.Id; p = $_.ProviderName; bc = $bc }}
  }})
""", timeout=40) or []
        if isinstance(rows, dict):
            rows = [rows]
        out = []
        for r in rows:
            kind = WIN_EVENTS.get((r.get("p"), r.get("id")))
            if not kind:
                continue
            e = {"ts": float(r["t"]), "kind": kind, "source": f"{r['p'].replace('Microsoft-Windows-', '')} {r['id']}"}
            if r.get("id") == 41 and r.get("bc") not in (None, ""):
                code = int(r["bc"])
                e["bugcheck"] = code
                what = BUGCHECKS.get(code, MINIDUMP_HINT)
                e["why"] = (f"blue screen 0x{code:X}: {what}" if code
                            else "no blue screen: a freeze, a power cut, holding the power button, or a failed sleep/wake")
            out.append(e)
        out.sort(key=lambda e: e["ts"])
        return out

    @staticmethod
    def _linux_events(a: float, b: float) -> list[dict]:
        out = []
        for line in run(["journalctl", "--list-boots", "--no-pager"], timeout=10).splitlines():
            # " -1 <id> Sat 2026-12-05 09:12:01 CET—Sat 2026-12-05 23:59:58 CET"
            m = re.search(r"(\w{3} \d{4}-\d\d-\d\d \d\d:\d\d:\d\d)[^—\-]*[—\-]+\s*\w{3} (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)", line)
            if not m:
                continue
            try:
                t0 = datetime.strptime(m.group(1)[4:], "%Y-%m-%d %H:%M:%S").timestamp()
                t1 = datetime.strptime(m.group(2), "%Y-%m-%d %H:%M:%S").timestamp()
            except ValueError:
                continue
            if a <= t0 <= b:
                out.append({"ts": t0, "kind": "boot", "source": "journal"})
            if a <= t1 <= b and t1 < time.time() - 120:
                out.append({"ts": t1, "kind": "shutdown", "source": "journal (last entry of a boot)"})
        since, until = datetime.fromtimestamp(a).strftime("%Y-%m-%d %H:%M:%S"), datetime.fromtimestamp(b).strftime("%Y-%m-%d %H:%M:%S")
        for line in run(["journalctl", "-t", "systemd-sleep", "--since", since, "--until", until, "-o", "short-unix", "--no-pager"],
                        timeout=10).splitlines():
            m = re.match(r"(\d+(?:\.\d+)?)\s.*?(Entering sleep state|System returned from sleep|resumed)", line, re.I)
            if m:
                out.append({"ts": float(m.group(1)), "kind": "sleep" if "entering" in m.group(2).lower() else "resume",
                            "source": "systemd-sleep"})
        out.sort(key=lambda e: e["ts"])
        return out

    # ---------------- the router: restarts from its uptime ----------------
    def observe_router(self, uptime_s: float | None, now: float | None = None):
        """Called after every system.info read. Records a restart when the boot time moves forward."""
        if uptime_s is None:
            return None
        now = now or time.time()
        boot = now - float(uptime_s)
        prev = float(self.h.get("router_boot_ts", 0) or 0)
        if prev and abs(boot - prev) <= REBOOT_TOLERANCE_S:
            if boot < prev:  # keep the earliest estimate: less latency in it
                self.h.put("router_boot_ts", boot)
            return None
        self.h.put("router_boot_ts", boot)
        if prev and boot < prev:
            return None  # clock change on the PC, not a restart
        first_data = self._first_health_ts()
        if not prev and (first_data is None or boot < first_data):
            return None  # booted before NetCheck had any history: nothing to compare with
        if self._has_event("router", "reboot", boot, 600):
            return None
        kind, detail, ctx = self._router_cause(boot)
        self.event("router", "reboot", detail, {"cause": kind, "uptime_before_s": (boot - prev) if prev else None, **ctx}, ts=boot)
        return kind

    def _first_health_ts(self) -> float | None:
        with self.h.lock:
            r = self.h.db.execute("SELECT MIN(ts) FROM router_health").fetchone()
        return r[0] if r else None

    def _router_cause(self, boot: float) -> tuple[str, str, dict]:
        manual = float(self.h.get("last_manual_reboot", 0) or 0)
        auto = float(self.h.get("last_auto_restart", 0) or 0)
        if 0 < boot - manual <= REQUESTED_WINDOW_S:
            return "requested", f"Restarted from NetCheck (Reboot router) at {_iso(manual)}.", {"requested_at": manual}
        if 0 < boot - auto <= REQUESTED_WINDOW_S:
            return "auto_recovery", f"Restarted by automatic recovery at {_iso(auto)} after the internet was down.", {"requested_at": auto}
        with self.h.lock:
            rows = self.h.db.execute("SELECT ts, ct_fail, load1, mem_avail FROM router_health WHERE ts BETWEEN ? AND ? ORDER BY ts",
                                     (boot - 1800, boot)).fetchall()
        watched = bool(rows) and boot - rows[-1][0] < 600
        mems = [r[3] for r in rows if r[3] is not None]
        loads = [r[2] for r in rows if r[2] is not None]
        fails = sum(r[1] or 0 for r in rows)
        ctx = {"min_mem_avail": min(mems) if mems else None, "max_load": max(loads) if loads else None,
               "failed_reads_30min": fails, "watched": watched}
        signs = []
        if mems and min(mems) < LOW_MEM_B:
            signs.append(f"free memory had fallen to {min(mems) / 2**20:.0f} MB")
        if loads and max(loads) >= HIGH_LOAD:
            signs.append(f"load had reached {max(loads):.1f}")
        if fails >= 3:
            signs.append(f"{fails} router reads failed in the half hour before")
        if not watched:
            return "unexpected", "Restarted on its own while NetCheck wasn't watching, so the cause can't be narrowed down.", ctx
        if signs:
            return "unexpected_strain", "Restarted on its own; just before, " + "; ".join(signs) + ".", ctx
        return "unexpected", ("Restarted on its own with no warning: memory, load and response were normal. "
                              "That points to a power cut, the firmware's watchdog or the modem resetting."), ctx

    # ---------------- router snapshot every 10 minutes ----------------
    def router_snapshot(self, router) -> dict | None:
        # this firmware returns an empty process list to admin (like dmesg); kept for routers that do answer
        procs = (router.try_call("luci", "getProcessList") or {}).get("result") or []
        mounts = (router.try_call("luci", "getMountPoints") or {}).get("result") or []
        if not procs and not mounts:
            return None

        def num(v):
            try:
                return float(str(v).rstrip("%"))
            except (TypeError, ValueError):
                return None
        top = sorted(procs, key=lambda p: -(num(p.get("VSZ%")) or 0))[:6]
        slim = [{"pid": p.get("PID"), "cmd": (p.get("COMMAND") or "")[:80], "mem_pct": num(p.get("VSZ%")),
                 "cpu_pct": num(p.get("%CPU")), "vsz_kb": num(p.get("VSZ"))} for p in top]
        mnt = {m.get("mount"): m for m in mounts}
        ov, tmp = mnt.get("/overlay") or {}, mnt.get("/tmp") or {}
        snap = {"ts": time.time(), "overlay_free": ov.get("avail"), "overlay_size": ov.get("size"),
                "tmp_free": tmp.get("avail"), "procs": slim}
        with self.h.lock:
            self.h.db.execute("INSERT OR REPLACE INTO router_snap VALUES (?,?,?,?,?)",
                              (snap["ts"], snap["overlay_free"], snap["overlay_size"], snap["tmp_free"], json.dumps(slim)))
            self.h.db.execute("DELETE FROM router_snap WHERE ts < ?", (snap["ts"] - 30 * 86400,))
            self.h.db.commit()
        return snap

    def last_snapshot(self) -> dict | None:
        with self.h.lock:
            r = self.h.db.execute("SELECT ts, overlay_free, overlay_size, tmp_free, procs FROM router_snap ORDER BY ts DESC LIMIT 1").fetchone()
        return {"ts": r[0], "overlay_free": r[1], "overlay_size": r[2], "tmp_free": r[3], "procs": json.loads(r[4] or "[]")} if r else None

    # ---------------- gaps in the history, explained ----------------
    def gaps(self, since: float) -> list[dict]:
        with self.h.lock:
            ts = [r[0] for r in self.h.db.execute("SELECT ts FROM quality WHERE ts >= ? ORDER BY ts", (since,))]
        raw = [(a, b) for a, b in zip(ts, ts[1:]) if b - a > GAP_MIN_S]
        now = time.time()
        if ts and now - ts[-1] > GAP_MIN_S:
            raw.append((ts[-1], now))  # not sampling right now (e.g. outage of NetCheck's own loop)
        if not raw:
            return []
        pc = self.pc_events(raw[0][0] - 120, now)
        runs = self.runs(raw[0][0] - 86400)
        out = []
        for a, b in raw:
            inside = [e for e in pc if a - 90 <= e["ts"] <= b + 90]
            kinds = [e["kind"] for e in inside]
            crash = next((e for e in inside if e["kind"] == "unexpected_shutdown"), None)
            run_end = next((r for r in runs if r["ended"] and a - 120 <= r["ended"] <= b), None)
            if crash:
                label = "pc_crash"
            elif "boot" in kinds or "shutdown" in kinds:
                label = "pc_off"
            elif "sleep" in kinds or "resume" in kinds:
                label = "pc_sleep"
            elif run_end:
                label = "netcheck_stopped" if run_end["clean"] else "netcheck_crash"
            elif runs and any(r["start"] <= a and (r["ended"] or r["last"]) >= b for r in runs):
                label = "unknown"       # NetCheck was running but didn't sample: e.g. its loop was stuck
            else:
                label = "not_running"
            g = {"start": a, "end": b, "duration_s": b - a, "label": label, "text": GAP_LABEL[label],
                 "events": [{"ts": e["ts"], "kind": e["kind"], "source": e["source"], **({"why": e["why"]} if e.get("why") else {})}
                            for e in inside][:8]}
            out.append(g)
        return out

    # ---------------- everything for the page ----------------
    def summary(self, days: int = 30) -> dict:
        now = time.time()
        since = now - days * 86400
        evs = self.events(since)
        gaps = self.gaps(since)
        pc = [e for e in self.pc_events(since, now)]
        pc_crashes = [e for e in pc if e["kind"] == "unexpected_shutdown" and (e.get("source", "").startswith("Kernel-Power") or not IS_WIN)]
        reboots = [e for e in evs if e["source"] == "router" and e["kind"] == "reboot"]
        nc = [e for e in evs if e["source"] == "netcheck"]
        by = {}
        for g in gaps:
            by[g["label"]] = by.get(g["label"], 0) + g["duration_s"]
        return {
            "days": days, "at": now,
            "counts": {"router_reboots": len(reboots),
                       "router_unexpected": sum(1 for e in reboots if (e["data"].get("cause") or "").startswith("unexpected")),
                       "router_requested": sum(1 for e in reboots if e["data"].get("cause") in ("requested", "auto_recovery")),
                       "pc_crashes": len(pc_crashes), "pc_bluescreens": sum(1 for e in pc_crashes if e.get("bugcheck")),
                       "netcheck_crashes": sum(1 for e in nc if e["kind"] in ("crash", "thread_crash", "killed")),
                       "pc_sleep_gaps": sum(1 for g in gaps if g["label"] == "pc_sleep")},
            "gap_seconds": by, "gaps": gaps[::-1][:60],
            "events": evs[:100],
            "pc_crashes": [{"ts": e["ts"], "bugcheck": e.get("bugcheck"), "why": e.get("why")} for e in pc_crashes][::-1],
            "router_boot": float(self.h.get("router_boot_ts", 0) or 0) or None,
            "run": {"start": self.started, "pid": self.pid},
        }
