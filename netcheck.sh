#!/usr/bin/env bash
# NetCheck on Linux: the counterpart of NetCheck.bat / netcheck_service.pyw.
#
#   ./netcheck.sh             start NetCheck in the background (if it isn't running) and open the page
#   ./netcheck.sh run         run in this terminal instead (Ctrl+C stops it)
#   ./netcheck.sh stop        stop NetCheck
#   ./netcheck.sh status      is it running?
#   ./netcheck.sh install     start NetCheck when you log in (systemd user service, no root)
#   ./netcheck.sh uninstall   stop starting it at login
#   ./netcheck.sh log         follow the background log
#
# The first start creates a virtual environment in .venv and installs requirements.txt into it.
set -euo pipefail

cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")"
PORT=8765
URL="http://127.0.0.1:${PORT}"
VENV=".venv"
PY="${VENV}/bin/python"
DATA="${NETCHECK_DATA:-data}"
LOG="${DATA}/netcheck.log"

say()  { printf '%s\n' "$*"; }
fail() { printf 'netcheck: %s\n' "$*" >&2; exit 1; }

find_python() {
  for p in python3.13 python3.12 python3.11 python3.10 python3; do
    if command -v "$p" >/dev/null 2>&1 && "$p" -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
      echo "$p"; return 0
    fi
  done
  return 1
}

setup() {
  if [ ! -x "$PY" ]; then
    local sys_py
    sys_py="$(find_python)" || fail "Python 3.10 or newer is needed (Debian/Ubuntu: sudo apt install python3 python3-venv)."
    say "Creating the Python environment in ${VENV} (first start only)…"
    "$sys_py" -m venv "$VENV" 2>/dev/null || fail "Couldn't create ${VENV}. On Debian/Ubuntu: sudo apt install python3-venv"
  fi
  # (re)install when requirements.txt changed since the last install
  if [ ! -f "${VENV}/.installed" ] || [ requirements.txt -nt "${VENV}/.installed" ]; then
    say "Installing NetCheck's Python packages…"
    "$PY" -m pip install --disable-pip-version-check -q --upgrade pip
    "$PY" -m pip install --disable-pip-version-check -q -r requirements.txt
    touch "${VENV}/.installed"
  fi
  mkdir -p "$DATA"
  for tool in ping ip; do
    command -v "$tool" >/dev/null 2>&1 || say "Warning: '$tool' not found. Install iputils-ping and iproute2, or NetCheck can't measure your connection."
  done
  command -v notify-send >/dev/null 2>&1 || say "Note: desktop notifications need notify-send (libnotify-bin). Alerts still show on the page."
}

# Is a NetCheck already answering on the port? (curl if present, else Python)
running() {
  if command -v curl >/dev/null 2>&1; then
    curl -fsS -m 2 "${URL}/api/app" >/dev/null 2>&1
  else
    python3 - "$URL" <<'PYEOF' >/dev/null 2>&1
import sys, urllib.request
urllib.request.urlopen(sys.argv[1] + "/api/app", timeout=2)
PYEOF
  fi
}

open_page() {
  if [ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ] && command -v xdg-open >/dev/null 2>&1; then
    xdg-open "$URL" >/dev/null 2>&1 &
    say "NetCheck is open at ${URL}"
  else
    say "NetCheck is running: open ${URL} in a browser on this computer."
  fi
}

wait_up() {
  for _ in $(seq 1 60); do
    running && return 0
    sleep 0.5
  done
  return 1
}

cmd="${1:-start}"
case "$cmd" in
  start)
    if running; then open_page; exit 0; fi
    setup
    say "Starting NetCheck in the background (log: ${LOG})…"
    nohup "$PY" netcheck_service.pyw >/dev/null 2>&1 &
    wait_up || fail "NetCheck didn't start within 30 s. See ${LOG}"
    open_page
    ;;
  run)
    if running; then say "NetCheck is already running in the background."; open_page; exit 0; fi
    setup
    ( wait_up && open_page ) &
    exec "$PY" -m uvicorn netcheck.server:app --host 127.0.0.1 --port "$PORT"
    ;;
  stop)
    if ! running; then say "NetCheck isn't running."; exit 0; fi
    if command -v curl >/dev/null 2>&1; then
      curl -fsS -m 5 -X POST "${URL}/api/app/quit" >/dev/null || true
    else
      pkill -f "netcheck_service.pyw|uvicorn netcheck.server:app" || true
    fi
    for _ in $(seq 1 20); do running || { say "NetCheck stopped."; exit 0; }; sleep 0.5; done
    fail "NetCheck is still answering on port ${PORT}."
    ;;
  status)
    if running; then say "NetCheck is running at ${URL}"; else say "NetCheck isn't running."; exit 1; fi
    ;;
  install|uninstall)
    setup
    fn=$([ "$cmd" = install ] && echo install_task || echo remove_task)
    "$PY" -c "from netcheck import appctl; r = appctl.${fn}(); print(r['output']); raise SystemExit(0 if r['ok'] else 1)"
    ;;
  log)
    touch "$LOG"; exec tail -f "$LOG"
    ;;
  -h|--help|help)
    sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'
    ;;
  *)
    fail "unknown command '$cmd' (try: start, run, stop, status, install, uninstall, log)"
    ;;
esac
