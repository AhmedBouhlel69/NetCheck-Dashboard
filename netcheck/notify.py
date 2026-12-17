"""Windows notifications and the in-app alert log.

Every alert is logged (shown in the page). A Windows toast is shown only for categories that are switched on.
Toasts go through Windows PowerShell's WinRT API, so nothing extra has to be installed. Titles and bodies are
passed through environment variables and XML-escaped in PowerShell: device names come from DHCP and can contain
anything. On Linux the desktop notification goes through `notify-send` (libnotify) instead.
"""
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import threading
import time

from .scanner import IS_WIN, NO_WINDOW

CATEGORIES = {  # id: (label, on by default)
    "outage": ("Internet down, and back up", True),
    "quota": ("Data plan at 80%, 95% and 100%", True),
    "new_device": ("A new device joins your Wi-Fi", True),
    "usage_spike": ("A device uses far more data than usual", True),
    "degraded": ("5+ minutes of heavy packet loss or very high latency", False),
    "device_watch": ("A device you watch comes online or goes offline", True),
    "behavior": ("A device does something suspicious (risky ports, scanning)", True),
    "audit": ("The weekly router audit is ready", True),
    "phone_pin": ("Someone keeps entering wrong phone-view PINs", True),
}
# when each kind of alert fires (shown next to its toggle); keep in sync with history.py and server.py
RULES = {
    "outage": "When “Internet down” or “Wi-Fi link lost” lasts 60 s, and again when it's over. Internet down means "
              "1.1.1.1, 8.8.8.8 and an HTTPS check all failed while the router answered. Only on your home network.",
    "quota": "When the data NetCheck measured since your billing day passes 80%, 95% and 100% of the plan set on Insights. "
             "Checked every 5 minutes.",
    "new_device": "The first time a device's MAC address shows up in a scan (never on NetCheck's very first scan). "
                  "Only on your home network: devices on other networks this PC joins are ignored.",
    "usage_spike": "When a device's hour is more than 4 usual spreads above its typical use for that hour, over 50 MB "
                   "and over 3× typical. Checked every 5 minutes, for hours in the last 2 hours.",
    "degraded": "When a “Bad connection” (3 samples in a row with 50%+ loss or 400+ ms) lasts 5 minutes, and when it recovers.",
    "device_watch": "Only for devices you set to “Watch” on the Devices page: when one shows up (connections in the router's "
                    "table, or it answers a scan) and when it's been quiet for 10 minutes.",
    "behavior": "When a device talks to the internet on a port that's a classic sign of malware (Telnet, port 2323, SMB, IRC, "
                "direct SMTP) or to far more addresses at once than normal. Checked every 2 minutes, at most once a day per "
                "device and reason.",
    "audit": "Once a week, early on Monday: last week's audit (score, grade and SLA verdict) has been generated and "
             "saved. Only if NetCheck watched part of that week.",
    "phone_pin": "When phone view gets 10 or more wrong PINs within an hour, from any devices. At most once an hour. "
                 "If it wasn't you, choose New PIN in Settings: the guesses so far are then worthless.",
}
DASHBOARD_URL = "http://127.0.0.1:8765/"
# clicking a notification opens the page it's about
PAGE = {"outage": "reliability", "degraded": "reliability", "quota": "insights", "new_device": "devices",
        "usage_spike": "devices", "device_watch": "devices", "behavior": "devices", "audit": "audit",
        "phone_pin": "settings"}

_ICON = Path(__file__).resolve().parent / "static" / "brand" / "icon-192.png"

_PS = r"""
$ErrorActionPreference = 'Stop'
[void][Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]
[void][Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime]
$t = [System.Security.SecurityElement]::Escape($env:NC_TITLE)
$b = [System.Security.SecurityElement]::Escape($env:NC_BODY)
$u = [System.Security.SecurityElement]::Escape($env:NC_URL)
$icon = [System.Security.SecurityElement]::Escape($env:NC_ICON)
$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
$xml.LoadXml("<toast activationType='protocol' launch='$u'><visual><binding template='ToastGeneric'><image placement='appLogoOverride' src='$icon'/><text>$t</text><text>$b</text></binding></visual></toast>")
$app = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($app).Show([Windows.UI.Notifications.ToastNotification]::new($xml))
'OK'
"""


def toast(title: str, body: str, page: str | None = None) -> str | None:
    """Show a Windows toast; clicking it opens the dashboard at `page`. Returns None on success, else the error text."""
    if not IS_WIN:
        return _notify_send(title, body)
    env = dict(os.environ, NC_ICON=_ICON.as_uri(), NC_TITLE=title[:120], NC_BODY=body[:400], NC_URL=DASHBOARD_URL + (f"#{page}" if page else ""))
    try:
        p = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", _PS],
                           capture_output=True, timeout=25, env=env, creationflags=NO_WINDOW)
    except Exception as e:
        return f"{type(e).__name__}: {e}"
    out = p.stdout.decode("utf-8", "replace").strip()
    return None if out.endswith("OK") else (p.stderr.decode("utf-8", "replace").strip()[:300] or "toast failed")


def _notify_send(title: str, body: str) -> str | None:
    """Linux desktop notification. Arguments go straight to the program (no shell), so device names can't inject anything."""
    exe = shutil.which("notify-send")
    if not exe:
        return "notify-send not found (install libnotify-bin / libnotify)"
    try:
        p = subprocess.run([exe, "--app-name=Theta", "--icon", str(_ICON), "--", title[:120], body[:400]], capture_output=True, timeout=10)
    except Exception as e:
        return f"{type(e).__name__}: {e}"
    return None if p.returncode == 0 else (p.stderr.decode("utf-8", "replace").strip()[:300] or "notify-send failed")


class Notifier:
    def __init__(self, hist):
        self.hist = hist  # History: shares its SQLite connection, lock and settings table
        with hist.lock:
            hist.db.executescript("""
            CREATE TABLE IF NOT EXISTS alerts (id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, category TEXT, title TEXT,
                body TEXT, key TEXT UNIQUE, toast INTEGER, error TEXT);
            CREATE INDEX IF NOT EXISTS idx_alerts_ts ON alerts(ts);
            """)

    # ---- settings ----
    def enabled(self, cat: str) -> bool:
        v = self.hist.get("notify_" + cat)
        return CATEGORIES[cat][1] if v is None else v == "1"

    def settings(self) -> list[dict]:
        return [{"id": c, "label": lab, "on": self.enabled(c), "rule": RULES.get(c)} for c, (lab, _) in CATEGORIES.items()]

    def set(self, cat: str, on: bool):
        if cat in CATEGORIES:
            self.hist.put("notify_" + cat, "1" if on else "0")

    # ---- sending ----
    def seen(self, key: str) -> bool:
        with self.hist.lock:
            return self.hist.db.execute("SELECT 1 FROM alerts WHERE key = ?", (key,)).fetchone() is not None

    def send(self, cat: str, title: str, body: str, key: str | None = None, force_toast: bool = False) -> bool:
        """Log the alert (once per key) and show a toast if its category is on. False when it was a duplicate."""
        show = force_toast or self.enabled(cat)
        with self.hist.lock:
            try:
                aid = self.hist.db.execute("INSERT INTO alerts (ts, category, title, body, key, toast) VALUES (?,?,?,?,?,?)",
                                           (time.time(), cat, title, body, key, int(show))).lastrowid
                self.hist.db.commit()
            except sqlite3.IntegrityError:  # UNIQUE(key): already sent
                return False
        if show:
            threading.Thread(target=self._show, args=(aid, title, body, PAGE.get(cat)), daemon=True).start()
        return True

    def _show(self, aid: int, title: str, body: str, page: str | None = None):
        err = toast(title, body, page)
        if err:
            print("toast error:", err)
            with self.hist.lock:
                self.hist.db.execute("UPDATE alerts SET error = ? WHERE id = ?", (err, aid))
                self.hist.db.commit()

    def recent(self, limit: int = 30) -> list[dict]:
        with self.hist.lock:
            rows = self.hist.db.execute("SELECT id, ts, category, title, body, toast, error FROM alerts "
                                        "ORDER BY ts DESC LIMIT ?", (limit,)).fetchall()
        return [dict(zip(("id", "ts", "category", "title", "body", "toast", "error"), r)) for r in rows]


def fmt_dur(s: float) -> str:
    s = int(s)
    if s < 90:
        return f"{s} s"
    if s < 5400:
        return f"{round(s / 60)} min"
    return f"{s // 3600} h {s % 3600 // 60} min"
