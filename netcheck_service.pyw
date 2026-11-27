"""Run NetCheck in the background: no console window, output goes to data/netcheck.log.

Double-click it, or let the "NetCheck" scheduled task start it at logon (button on the NetCheck page).
If NetCheck is already running it just exits.
"""
import os
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PORT = 8765


def already_running() -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/app", timeout=2) as r:
            return r.status == 200
    except Exception:
        return False


def main():
    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT))
    if already_running():
        return
    data = Path(os.environ.get("NETCHECK_DATA") or ROOT / "data")
    data.mkdir(parents=True, exist_ok=True)
    log_path = data / "netcheck.log"
    if log_path.exists() and log_path.stat().st_size > 5_000_000:  # keep the log small
        log_path.replace(data / "netcheck.old.log")
    log = open(log_path, "a", buffering=1, encoding="utf-8", errors="replace")
    sys.stdout = sys.stderr = log
    os.environ["NETCHECK_MODE"] = "background"
    import uvicorn
    uvicorn.run("netcheck.server:app", host="127.0.0.1", port=PORT, log_level="warning", access_log=False)


if __name__ == "__main__":
    main()
