"""Device control through the router's firewall: block, pause, bedtime schedules, approval of new devices, watch.

How a block works: NetCheck keeps ONE firewall rule on the router, "NetCheck: blocked devices" (UCI section
firewall.netcheck_block), that refuses internet access (LAN -> WAN) to a list of MAC addresses. It decides
which devices belong on that list (blocked by you, paused, inside a bedtime schedule, or new and waiting for
approval) and rewrites the rule only when the list changes.

Safety:
- A firewall rule without MAC addresses would block EVERY device, so an empty list deletes the rule, and
  a foreign rule losing its last MAC is disabled instead of emptied.
- Changes are applied with the router's own rollback: if NetCheck can't confirm within 30 s, the router
  undoes the change by itself.
- This PC and the router itself can't be blocked.

Limits of this router (checked 2026-11-30): about 90% of traffic runs through the MediaTek hardware fast path,
which skips the firewall once a connection is set up. A block therefore refuses every NEW connection at once,
while a download or video that's already running can continue until it reconnects (usually within minutes).
There's no per-device speed limit: the router has no traffic shaping the admin account can drive.
Schedules and pauses are enforced by NetCheck: while this PC is off, the router keeps the last list it got.
"""
import json
import re
import sqlite3
import threading
import time
from datetime import datetime, timedelta

from .usage import DB, open_db

RULE = "netcheck_block"
RULE_NAME = "NetCheck: blocked devices"
VERIFY_EVERY_S = 600
_MAC = re.compile(r"^[0-9A-F]{2}(:[0-9A-F]{2}){5}$")
DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def valid_mac(mac: str) -> str | None:
    m = (mac or "").strip().upper().replace("-", ":")
    return m if _MAC.match(m) else None


def _hm(s: str) -> int:
    h, m = s.split(":")
    h, m = int(h), int(m)
    if not (0 <= h <= 24 and 0 <= m < 60) or h * 60 + m > 1440:
        raise ValueError(s)
    return h * 60 + m


def clean_schedules(raw) -> list[dict]:
    out = []
    for s in (raw or [])[:8]:
        days = sorted({int(d) for d in s.get("days", []) if 0 <= int(d) <= 6})
        a, b = _hm(s["start"]), _hm(s["end"])
        if not days or a == b:
            continue
        out.append({"days": days, "start": f"{a // 60:02d}:{a % 60:02d}", "end": f"{b // 60:02d}:{b % 60:02d}"})
    return out


def schedule_active(schedules: list[dict], now: datetime) -> dict | None:
    """The schedule blocking right now, if any. A window like 22:00-07:00 runs past midnight: it belongs to the
    day it starts on, so Friday 22:00-07:00 also blocks Saturday 00:00-07:00."""
    t, wd = now.hour * 60 + now.minute, now.weekday()
    for s in schedules:
        a, b = _hm(s["start"]), _hm(s["end"])
        if a < b:
            if wd in s["days"] and a <= t < b:
                return s
        else:
            if (wd in s["days"] and t >= a) or ((wd - 1) % 7 in s["days"] and t < b):
                return s
    return None


def schedule_text(s: dict) -> str:
    d = s["days"]
    days = "every day" if len(d) == 7 else "weekdays" if d == [0, 1, 2, 3, 4] else "weekends" if d == [5, 6] \
        else ", ".join(DAYS[i] for i in d)
    return f"{s['start']}–{s['end']} {days}"


class Control:
    def __init__(self, router, path=DB):
        self.router = router
        self.db = open_db(path)
        self.lock = threading.Lock()
        self.sync_lock = threading.Lock()
        with self.lock:
            self.db.executescript("""
            CREATE TABLE IF NOT EXISTS device_policy (mac TEXT PRIMARY KEY, blocked INTEGER DEFAULT 0, pause_until REAL,
                schedules TEXT, watch INTEGER DEFAULT 0, quarantined INTEGER DEFAULT 0, updated REAL);
            CREATE TABLE IF NOT EXISTS control_log (id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, mac TEXT, action TEXT,
                detail TEXT);
            CREATE TABLE IF NOT EXISTS control_settings (k TEXT PRIMARY KEY, v TEXT);
            """)
        self.applied: set[str] | None = None   # MACs in NetCheck's rule on the router (None = read it again)
        self.rule_exists = False
        self.active: set[str] | None = None     # MACs the firewall really refuses (from iptables), last verify
        self.router_blocks: dict[str, str] = {} # MACs refused by the router's OWN rules -> rule name
        self.last_sync = None
        self.last_verify = 0.0
        self.last_read = 0.0
        self.error = None
        self.on_log = None                      # callback(entry) for notifications

    # ---------- settings & policies ----------
    def setting(self, k: str, default=None):
        with self.lock:
            r = self.db.execute("SELECT v FROM control_settings WHERE k = ?", (k,)).fetchone()
        return r[0] if r else default

    def set_setting(self, k: str, v):
        with self.lock:
            self.db.execute("INSERT OR REPLACE INTO control_settings VALUES (?,?)", (k, str(v)))
            self.db.commit()

    @property
    def quarantine_new(self) -> bool:
        return self.setting("quarantine_new", "0") == "1"

    @staticmethod
    def _row_to_policy(row) -> dict:
        bl, pu, sc, w, q, up = row
        return {"blocked": bool(bl), "pause_until": pu, "schedules": json.loads(sc) if sc else [],
                "watch": bool(w), "quarantined": bool(q), "updated": up}

    @staticmethod
    def _default_policy() -> dict:
        return {"blocked": False, "pause_until": None, "schedules": [], "watch": False,
                "quarantined": False, "updated": None}

    def policies(self) -> dict[str, dict]:
        with self.lock:
            rows = self.db.execute("SELECT mac, blocked, pause_until, schedules, watch, quarantined, updated FROM device_policy").fetchall()
        return {r[0]: self._row_to_policy(r[1:]) for r in rows}

    def policy(self, mac: str) -> dict:
        with self.lock:
            r = self.db.execute("SELECT blocked, pause_until, schedules, watch, quarantined, updated FROM device_policy WHERE mac = ?",
                                (mac,)).fetchone()
        return self._row_to_policy(r) if r else self._default_policy()

    def _save(self, mac: str, p: dict):
        with self.lock:
            self.db.execute("INSERT OR REPLACE INTO device_policy VALUES (?,?,?,?,?,?,?)",
                            (mac, int(p["blocked"]), p.get("pause_until"), json.dumps(p.get("schedules") or []),
                             int(p["watch"]), int(p["quarantined"]), time.time()))
            self.db.commit()

    def log(self, mac: str | None, action: str, detail: str = ""):
        entry = {"ts": time.time(), "mac": mac, "action": action, "detail": detail}
        with self.lock:
            self.db.execute("INSERT INTO control_log (ts, mac, action, detail) VALUES (?,?,?,?)",
                            (entry["ts"], mac, action, detail))
            self.db.commit()
        if self.on_log:
            try:
                self.on_log(entry)
            except Exception as e:
                print("control log callback error:", e)

    def history(self, mac: str | None = None, limit: int = 40) -> list[dict]:
        q, args = "SELECT ts, mac, action, detail FROM control_log", []
        if mac:
            q += " WHERE mac = ?"
            args.append(mac)
        with self.lock:
            rows = self.db.execute(q + " ORDER BY id DESC LIMIT ?", (*args, limit)).fetchall()
        return [dict(zip(("ts", "mac", "action", "detail"), r)) for r in rows]

    # ---------- what should be blocked ----------
    def reasons(self, now: float | None = None, policies: dict[str, dict] | None = None) -> dict[str, str]:
        """mac -> why NetCheck wants it blocked right now."""
        now = now or time.time()
        dt = datetime.fromtimestamp(now)
        out = {}
        for mac, p in (self.policies() if policies is None else policies).items():
            if p["blocked"]:
                out[mac] = "blocked by you"
            elif p["pause_until"] and p["pause_until"] > now:
                out[mac] = "paused until " + datetime.fromtimestamp(p["pause_until"]).strftime("%H:%M" if p["pause_until"] - now < 86400 else "%a %H:%M")
            elif p["quarantined"]:
                out[mac] = "new device, waiting for your approval"
            elif (s := schedule_active(p["schedules"], dt)):
                out[mac] = "schedule " + schedule_text(s)
        return out

    def act(self, mac: str, action: str, minutes: float | None = None, schedules=None, protected: set[str] = frozenset(),
            label: str | None = None) -> dict:
        """Change one device's policy. Raises ValueError with a readable reason."""
        p = self.policy(mac)
        who = label or mac
        blocking = action in ("block", "pause") or (action == "schedule" and schedules)
        if blocking and mac in protected:
            raise ValueError("NetCheck won't block this PC or the router: you could lock yourself out.")
        if action == "block":
            p.update(blocked=True, pause_until=None)
            self.log(mac, "block", f"{who}: internet blocked")
        elif action == "unblock":
            was = p["blocked"] or (p["pause_until"] or 0) > time.time() or p["quarantined"]
            p.update(blocked=False, pause_until=None, quarantined=False)
            self.log(mac, "unblock", f"{who}: internet allowed again" + ("" if was else " (it wasn't blocked by NetCheck)"))
        elif action == "pause":
            m = max(1.0, min(float(minutes or 60), 7 * 24 * 60))
            p.update(pause_until=time.time() + m * 60)
            until = datetime.fromtimestamp(p["pause_until"]).strftime("%H:%M" if m < 1440 else "%a %d %b %H:%M")
            self.log(mac, "pause", f"{who}: paused until {until}")
        elif action == "resume":
            p.update(pause_until=None)
            self.log(mac, "resume", f"{who}: pause ended early")
        elif action == "schedule":
            p["schedules"] = clean_schedules(schedules)
            self.log(mac, "schedule", f"{who}: " + ("; ".join(schedule_text(s) for s in p["schedules"]) or "schedules removed"))
        elif action == "approve":
            p.update(quarantined=False)
            self.log(mac, "approve", f"{who}: approved, internet allowed")
        elif action in ("watch", "unwatch"):
            p["watch"] = action == "watch"
            self.log(mac, action, f"{who}: " + ("you'll be told when it comes online or goes offline" if p["watch"] else "no longer watched"))
        else:
            raise ValueError(f"Unknown action {action}")
        self._save(mac, p)
        return p

    def quarantine(self, mac: str, label: str):
        p = self.policy(mac)
        p["quarantined"] = True
        self._save(mac, p)
        self.log(mac, "quarantine", f"{label}: new device, blocked until you approve it")

    def unblock_all(self):
        n = 0
        for mac, p in self.policies().items():
            if p["blocked"] or p["pause_until"] or p["quarantined"]:
                p.update(blocked=False, pause_until=None, quarantined=False)
                self._save(mac, p)
                n += 1
        self.log(None, "unblock_all", f"Every NetCheck block lifted ({n} device{'s' if n != 1 else ''}); schedules stay")
        return n

    def expire(self, now: float):
        """Pauses that just ran out: clear them and log once."""
        for mac, p in self.policies().items():
            if p["pause_until"] and p["pause_until"] <= now:
                p["pause_until"] = None
                self._save(mac, p)
                self.log(mac, "pause_end", "pause over, internet allowed again")

    # ---------- router ----------
    def _read_rules(self) -> tuple[set[str] | None, dict[str, str], dict]:
        """(MACs in NetCheck's rule or None when it doesn't exist, MACs in the router's own block rules, all rules)."""
        vals = (self.router.call("uci", "get", {"config": "firewall"}) or {}).get("values", {})
        mine, theirs = None, {}
        for name, sec in vals.items():
            if sec.get(".type") != "rule":
                continue
            macs = sec.get("src_mac") or []
            macs = [macs] if isinstance(macs, str) else macs
            if name == RULE:
                if sec.get("enabled", "1") in ("0", "false", "no", "off"):
                    mine = set()  # rule exists on the router but was disabled -> treat as blocking nobody
                else:
                    mine = {m.upper() for m in macs}
                continue
            if sec.get("enabled", "1") in ("0", "false", "no", "off"):
                continue
            if macs and sec.get("target") in ("REJECT", "DROP") and sec.get("dest") in ("wan", "*"):
                for m in macs:
                    theirs[m.upper()] = sec.get("name") or f"router rule {sec.get('.index')}"
        return mine, theirs, vals

    def _revert_firewall(self):
        try:
            self.router.call("uci", "revert", {"config": "firewall"}, _timeout=10)
        except Exception:
            pass

    def _apply(self):
        """Commit this session's staged changes with the router's rollback safety net."""
        self.router.call("uci", "apply", {"rollback": True, "timeout": 30}, _timeout=20)
        time.sleep(1.5)
        self.router.call("uci", "confirm", {}, _timeout=15)

    def _write(self, want: set[str], exists: bool):
        with self.router.uci_lock:  # shared with ad blocking: same login session, same staged changes (router.py)
            try:
                if not want:
                    if exists:
                        self.router.call("uci", "delete", {"config": "firewall", "section": RULE})
                else:
                    values = {"name": RULE_NAME, "src": "lan", "dest": "wan", "proto": "all", "target": "REJECT",
                              "enabled": "1", "src_mac": sorted(want)}
                    if not exists:
                        self.router.call("uci", "add", {"config": "firewall", "type": "rule", "name": RULE, "values": values})
                    else:
                        self.router.call("uci", "set", {"config": "firewall", "section": RULE, "values": values})
                self._apply()
            except Exception:
                self._revert_firewall()
                raise

    def verify(self) -> set[str] | None:
        """Which MACs the firewall really refuses right now (iptables), whoever put them there."""
        try:
            out = (self.router.call("file", "exec", {"command": "/usr/sbin/iptables-save"}, _timeout=15) or {}).get("stdout", "")
        except Exception:
            return None
        act = set()
        for line in out.splitlines():
            m = re.search(r"--mac-source ([0-9A-Fa-f:]{17}).*-j (\S+)", line)
            if m and ("REJECT" in m.group(2) or "DROP" in m.group(2)):
                act.add(m.group(1).upper())
        self.active, self.last_verify = act, time.time()
        return act

    def sync(self, now: float | None = None, force: bool = False) -> dict:
        """Bring the router's NetCheck rule in line with the policies. Writes only when something changed."""
        now = now or time.time()
        if not (self.router.logged_in and self.router.expired_since is None):
            self.error = "Not logged in to the router: blocks can't be changed until NetCheck is logged in."
            return self.status()
        with self.sync_lock:
            self.expire(now)
            want = set(self.reasons(now))
            try:
                if self.applied is None or force or now - self.last_read > VERIFY_EVERY_S:
                    mine, self.router_blocks, _ = self._read_rules()
                    self.last_read = now
                    self.rule_exists, self.applied = mine is not None, mine or set()
                if want != self.applied:
                    before = set(self.applied)
                    self._write(want, self.rule_exists)
                    self.applied, self.rule_exists = set(want), bool(want)
                    self.last_sync = now
                    active = None
                    removed = (before - want) - set(self.router_blocks)
                    for _ in range(4):  # the firewall reloads in the background, usually within a few seconds
                        time.sleep(2)
                        active = self.verify()
                        if active is not None and want <= active and not (removed & active):
                            break
                    ok = active is not None and want <= active
                    self.log(None, "router", (f"Router firewall now refuses {len(want)} device{'s' if len(want) != 1 else ''}"
                                              if want else "Router firewall rule removed: NetCheck blocks nobody")
                             + ("" if not want else " (confirmed in the firewall)" if ok else " (not visible in the firewall yet; checking again)"))
                    if want and not ok:
                        self.last_verify = now - VERIFY_EVERY_S + 30
                elif now - self.last_verify > VERIFY_EVERY_S or force:
                    self.verify()
                self.error = None
            except Exception as e:
                err = f"Couldn't update the router's firewall: {type(e).__name__}: {e}"[:300]
                if err != self.error:
                    print("control:", err)
                    self.log(None, "router_error", err)
                self.error = err
                self.applied = None  # read the router again next time
        return self.status()

    def unblock_router_rule(self, mac: str):
        """Take a MAC off the router's OWN block rule(s). The last MAC disables the rule instead of emptying it,
        because a block rule without MACs blocks every device."""
        with self.sync_lock, self.router.uci_lock:
            _, _, vals = self._read_rules()
            changed = False
            try:
                for name, sec in vals.items():
                    if name == RULE or sec.get(".type") != "rule":
                        continue
                    macs = sec.get("src_mac") or []
                    macs = [macs] if isinstance(macs, str) else list(macs)
                    if mac not in {m.upper() for m in macs}:
                        continue
                    rest = [m for m in macs if m.upper() != mac]
                    if rest:
                        self.router.call("uci", "set", {"config": "firewall", "section": name, "values": {"src_mac": rest}})
                    else:
                        self.router.call("uci", "set", {"config": "firewall", "section": name, "values": {"enabled": "0"}})
                    changed = True
                if changed:
                    self._apply()
            except Exception:
                self._revert_firewall()
                raise
            if changed:
                time.sleep(2)
                self.applied = None
                self.router_blocks.pop(mac, None)
                self.verify()
            return changed

    def status(self) -> dict:
        return {"applied": sorted(self.applied or []), "active": sorted(self.active) if self.active is not None else None,
                "router_blocks": self.router_blocks, "last_sync": self.last_sync, "last_verify": self.last_verify or None,
                "error": self.error, "quarantine_new": self.quarantine_new}

    def device_state(self, mac: str, reasons: dict[str, str] | None = None, policies: dict[str, dict] | None = None) -> dict:
        reasons = self.reasons(policies=policies) if reasons is None else reasons
        p = self.policy(mac) if policies is None else (policies.get(mac) or self._default_policy())
        why = reasons.get(mac)
        router_rule = self.router_blocks.get(mac)
        return {**p, "schedules_text": [schedule_text(s) for s in p["schedules"]],
                "blocked_now": bool(why or router_rule), "reason": why or (f"router's own rule “{router_rule}”" if router_rule else None),
                "by_router": router_rule,
                "on_router": mac in (self.applied or set()) or bool(router_rule),
                "enforced": None if self.active is None else mac in self.active}
