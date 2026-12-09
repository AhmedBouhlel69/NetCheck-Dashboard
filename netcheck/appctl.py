"""NetCheck as an app: start at logon (a scheduled task you create with a button), quit, and phone-view firewall rule.

On Linux, "start at logon" is a systemd user service (~/.config/systemd/user/netcheck.service) and NetCheck doesn't
touch the firewall (most desktops don't block the LAN; with ufw you open port 8766 yourself, see the README).
"""
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

from .lan import LAN_PORT, RULE_NAME
from .scanner import IS_WIN, NO_WINDOW, powershell_json, run

ROOT = Path(__file__).resolve().parent.parent
TASK_NAME = "NetCheck"
SERVICE = ROOT / "netcheck_service.pyw"
UNIT = "netcheck.service"
UNIT_FILE = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "systemd" / "user" / UNIT
_STATUS_TTL_S = 60.0
_status_lock = threading.Lock()
_status_cache: tuple[float, dict] | None = None


def _q(s) -> str:
    from .optimize import _ps_str  # one quoting rule for every PowerShell string (see there)
    return _ps_str(s)


def invalidate_cache():
    global _status_cache
    with _status_lock:
        _status_cache = None


def system_status(force: bool = False) -> dict:
    """Task, firewall rule and network category in ONE PowerShell call, cached for 60 s."""
    global _status_cache
    with _status_lock:
        if _status_cache and not force and time.time() - _status_cache[0] < _STATUS_TTL_S:
            return _status_cache[1]
    if not IS_WIN:
        res = {"task": _unit_status(), "firewall": True, "network_category": None}
        with _status_lock:
            _status_cache = (time.time(), res)
        return res
    ps = f"""
$t = Get-ScheduledTask -TaskName {_q(TASK_NAME)} -ErrorAction SilentlyContinue
$fw = @(Get-NetFirewallRule -Name {_q(RULE_NAME)} -ErrorAction SilentlyContinue).Count
$cat = (Get-NetConnectionProfile -ErrorAction SilentlyContinue | Select-Object -First 1).NetworkCategory
[pscustomobject]@{{
  installed = [bool]$t
  state = if ($t) {{ [string]$t.State }} else {{ $null }}
  args = if ($t -and $t.Actions.Count -gt 0) {{ [string]$t.Actions[0].Arguments }} else {{ $null }}
  firewall = $fw -gt 0
  network_category = if ($null -ne $cat) {{ [string]$cat }} else {{ $null }}
}}
"""
    d = powershell_json(ps) or {}
    task = ({"installed": True, "state": d.get("state"),
             "ours": str(SERVICE).lower() in str(d.get("args") or "").lower()}
            if d.get("installed") else {"installed": False})
    res = {"task": task, "firewall": bool(d.get("firewall")), "network_category": d.get("network_category")}
    with _status_lock:
        _status_cache = (time.time(), res)
    return res


# ---- Linux: systemd user service ----
def _systemctl(*args: str) -> tuple[bool, str]:
    try:
        p = subprocess.run(["systemctl", "--user", *args], capture_output=True, timeout=20)
    except Exception as e:
        return False, f"{type(e).__name__}: {e}"
    return p.returncode == 0, (p.stdout + p.stderr).decode("utf-8", "replace").strip()


def _unit_status() -> dict:
    if not UNIT_FILE.exists():
        return {"installed": False}
    ok, out = _systemctl("is-enabled", UNIT)
    return {"installed": ok, "state": out.splitlines()[0] if out else None, "ours": str(SERVICE) in UNIT_FILE.read_text("utf-8")}


def _install_unit() -> dict:
    UNIT_FILE.parent.mkdir(parents=True, exist_ok=True)
    UNIT_FILE.write_text(f"""[Unit]
Description=NetCheck: local dashboard for your internet connection and Wi-Fi devices
After=network-online.target graphical-session.target

[Service]
Type=simple
WorkingDirectory={ROOT}
ExecStartPre=/bin/sleep 30
ExecStart="{sys.executable}" "{SERVICE}"
Restart=on-failure
RestartSec=60

[Install]
WantedBy=default.target
""", "utf-8")
    ok, out = _systemctl("daemon-reload")
    if ok:
        ok, out = _systemctl("enable", UNIT)
    invalidate_cache()
    return {"ok": ok, "output": "Done. NetCheck starts 30 s after you log in." if ok else (out[-300:] or "systemctl failed")}


def _remove_unit() -> dict:
    _systemctl("disable", UNIT)
    UNIT_FILE.unlink(missing_ok=True)
    _systemctl("daemon-reload")
    invalidate_cache()
    return {"ok": True, "output": "Removed."}


def task_status() -> dict:
    if not IS_WIN:
        return _unit_status()
    t = powershell_json(f"Get-ScheduledTask -TaskName {_q(TASK_NAME)} -ErrorAction SilentlyContinue | "
                        "Select-Object @{n='state';e={[string]$_.State}}, @{n='args';e={$_.Actions[0].Arguments}}")
    if not t:
        return {"installed": False}
    return {"installed": True, "state": t.get("state"), "ours": str(SERVICE).lower() in str(t.get("args") or "").lower()}


def install_task() -> dict:
    """Start NetCheck hidden 30 s after you log in. Runs as you, without admin rights."""
    if not IS_WIN:
        return _install_unit()
    pyw = Path(sys.executable).with_name("pythonw.exe")
    if not pyw.exists():
        return {"ok": False, "output": f"pythonw.exe not found next to {sys.executable}"}
    ps = f"""
$ErrorActionPreference = 'Stop'
$me = "$env:USERDOMAIN\\$env:USERNAME"
$a = New-ScheduledTaskAction -Execute {_q(pyw)} -Argument {_q('"' + str(SERVICE) + '"')} -WorkingDirectory {_q(ROOT)}
$t = New-ScheduledTaskTrigger -AtLogOn -User $me
$t.Delay = 'PT30S'
$s = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable `
     -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew
$p = New-ScheduledTaskPrincipal -UserId $me -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName {_q(TASK_NAME)} -Description 'Starts NetCheck in the background when you log in (created from the NetCheck page).' `
    -Action $a -Trigger $t -Settings $s -Principal $p -Force | Out-Null
'OK'
"""
    out = run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], timeout=40).strip()
    invalidate_cache()
    return {"ok": out.endswith("OK"), "output": "Done." if out.endswith("OK") else (out[-300:] or "Windows refused to create the task")}


def remove_task() -> dict:
    if not IS_WIN:
        return _remove_unit()
    out = run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
               f"Unregister-ScheduledTask -TaskName {_q(TASK_NAME)} -Confirm:$false -ErrorAction Stop; 'OK'"], timeout=30).strip()
    invalidate_cache()
    return {"ok": out.endswith("OK"), "output": "Removed." if out.endswith("OK") else out[-300:]}


def quit_soon():
    threading.Timer(0.6, lambda: os._exit(0)).start()  # every write is already committed to SQLite


def restart_soon(port: int = 8765):
    """Spawn a detached helper that waits for this process to exit and free its port, then starts NetCheck again."""
    port = int(port) if 1 <= int(port) <= 65535 else 8765
    mode = os.environ.get("NETCHECK_MODE", "console")
    flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | NO_WINDOW
    subprocess.Popen(
        [sys.executable, "-m", "netcheck.appctl", "--restart", str(os.getpid()), str(port), mode],
        cwd=str(ROOT), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        close_fds=True, creationflags=flags, start_new_session=not IS_WIN,
    )
    threading.Timer(0.7, lambda: os._exit(0)).start()


def _port_free(port: int) -> bool:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1", port))
        return True
    except OSError:
        return False
    finally:
        s.close()


def _restart_helper(old_pid: int, port: int, mode: str):
    import psutil
    try:
        deadline = time.time() + 15.0
        while time.time() < deadline and psutil.pid_exists(old_pid):
            time.sleep(0.15)
        deadline = time.time() + 5.0
        while time.time() < deadline and not _port_free(port):
            time.sleep(0.15)
        time.sleep(0.15)
        pyw = Path(sys.executable).with_name("pythonw.exe")
        py = Path(sys.executable).with_name("python.exe")
        if mode == "background" and port == 8765 and (pyw.exists() or not IS_WIN):
            cmd = [str(pyw) if IS_WIN else sys.executable, str(SERVICE)]
            flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | NO_WINDOW
        elif mode == "background":
            cmd = [sys.executable, "-m", "uvicorn", "netcheck.server:app", "--host", "127.0.0.1", "--port", str(port),
                   "--log-level", "warning", "--no-access-log"]
            flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | NO_WINDOW
        else:
            exe = str(py) if py.exists() else sys.executable
            cmd = [exe, "-m", "uvicorn", "netcheck.server:app", "--host", "127.0.0.1", "--port", str(port)]
            flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        if not IS_WIN and mode != "background":  # no new console window to open on Linux: keep the output in the log
            log_dir = Path(os.environ.get("NETCHECK_DATA") or ROOT / "data")
            log_dir.mkdir(parents=True, exist_ok=True)
            out = open(log_dir / "netcheck.log", "a", encoding="utf-8")
        else:
            out = subprocess.DEVNULL
        subprocess.Popen(cmd, cwd=str(ROOT), stdin=subprocess.DEVNULL, stdout=out, stderr=out,
                         close_fds=True, creationflags=flags, start_new_session=not IS_WIN)
    except Exception as e:
        try:
            log_dir = Path(os.environ.get("NETCHECK_DATA") or ROOT / "data")
            log_dir.mkdir(parents=True, exist_ok=True)
            with open(log_dir / "netcheck.log", "a", encoding="utf-8") as f:
                f.write(f"restart helper error: {type(e).__name__}: {e}\n")
        except Exception:
            pass


# ---- phone view firewall rule (admin: Windows shows its prompt) ----
def firewall_rule_exists() -> bool:
    if not IS_WIN:
        return True  # not managed on Linux
    return bool(powershell_json(f"@(Get-NetFirewallRule -Name {_q(RULE_NAME)} -ErrorAction SilentlyContinue).Count"))


def add_firewall_rule() -> dict:
    from .optimize import _elevated
    res = _elevated(f"Remove-NetFirewallRule -Name {_q(RULE_NAME)} -ErrorAction SilentlyContinue; "
                    f"New-NetFirewallRule -Name {_q(RULE_NAME)} -DisplayName 'NetCheck phone view' "
                    f"-Description 'Lets phones on your home Wi-Fi open NetCheck (PIN protected). Added from the NetCheck page.' "
                    f"-Direction Inbound -Protocol TCP -LocalPort {LAN_PORT} -RemoteAddress LocalSubnet -Action Allow -Profile Any | Out-Null")
    invalidate_cache()
    return res


def remove_firewall_rule() -> dict:
    if not IS_WIN:
        return {"ok": True, "output": "No firewall rule to remove on Linux."}
    from .optimize import _elevated
    res = _elevated(f"Remove-NetFirewallRule -Name {_q(RULE_NAME)} -ErrorAction SilentlyContinue")
    invalidate_cache()
    return res


def network_category() -> str | None:
    if not IS_WIN:
        return None
    return powershell_json("(Get-NetConnectionProfile | Select-Object -First 1).NetworkCategory.ToString()")


if __name__ == "__main__":
    if len(sys.argv) >= 5 and sys.argv[1] == "--restart":
        _restart_helper(int(sys.argv[2]), int(sys.argv[3]), sys.argv[4])
