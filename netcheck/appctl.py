"""NetCheck as an app: start at logon (a scheduled task you create with a button), quit, and phone-view firewall rule."""
import os
import sys
import threading
from pathlib import Path

from .lan import LAN_PORT, RULE_NAME
from .scanner import powershell_json, run

ROOT = Path(__file__).resolve().parent.parent
TASK_NAME = "NetCheck"
SERVICE = ROOT / "netcheck_service.pyw"


def _q(s) -> str:
    return "'" + str(s).replace("'", "''") + "'"


def task_status() -> dict:
    t = powershell_json(f"Get-ScheduledTask -TaskName {_q(TASK_NAME)} -ErrorAction SilentlyContinue | "
                        "Select-Object @{n='state';e={[string]$_.State}}, @{n='args';e={$_.Actions[0].Arguments}}")
    if not t:
        return {"installed": False}
    return {"installed": True, "state": t.get("state"), "ours": str(SERVICE).lower() in str(t.get("args") or "").lower()}


def install_task() -> dict:
    """Start NetCheck hidden 30 s after you log in. Runs as you, without admin rights."""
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
    return {"ok": out.endswith("OK"), "output": "Done." if out.endswith("OK") else (out[-300:] or "Windows refused to create the task")}


def remove_task() -> dict:
    out = run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
               f"Unregister-ScheduledTask -TaskName {_q(TASK_NAME)} -Confirm:$false -ErrorAction Stop; 'OK'"], timeout=30).strip()
    return {"ok": out.endswith("OK"), "output": "Removed." if out.endswith("OK") else out[-300:]}


def quit_soon():
    threading.Timer(0.6, lambda: os._exit(0)).start()  # every write is already committed to SQLite


# ---- phone view firewall rule (admin: Windows shows its prompt) ----
def firewall_rule_exists() -> bool:
    return bool(powershell_json(f"@(Get-NetFirewallRule -Name {_q(RULE_NAME)} -ErrorAction SilentlyContinue).Count"))


def add_firewall_rule() -> dict:
    from .optimize import _elevated
    return _elevated(f"Remove-NetFirewallRule -Name {_q(RULE_NAME)} -ErrorAction SilentlyContinue; "
                     f"New-NetFirewallRule -Name {_q(RULE_NAME)} -DisplayName 'NetCheck phone view' "
                     f"-Description 'Lets phones on your home Wi-Fi open NetCheck (PIN protected). Added from the NetCheck page.' "
                     f"-Direction Inbound -Protocol TCP -LocalPort {LAN_PORT} -RemoteAddress LocalSubnet -Action Allow -Profile Any | Out-Null")


def remove_firewall_rule() -> dict:
    from .optimize import _elevated
    return _elevated(f"Remove-NetFirewallRule -Name {_q(RULE_NAME)} -ErrorAction SilentlyContinue")


def network_category() -> str | None:
    return powershell_json("(Get-NetConnectionProfile | Select-Object -First 1).NetworkCategory.ToString()")
