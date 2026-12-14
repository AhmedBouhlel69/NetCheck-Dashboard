"""Only your own account may use the dashboard on 127.0.0.1.

127.0.0.1 is shared by everyone signed in to this PC: another Windows (or Linux) account, or a service running as
someone else, could otherwise read the phone-view PIN, reboot the router or block devices through NetCheck. Each
connection to the dashboard is traced back to the program that opened it (the system's own connection table, the same
one `netstat -o` shows) and allowed only if that program runs as the same account as NetCheck. A program whose owner
can't be read (another account's, without admin rights) counts as someone else's.
"""
import threading
import time

import psutil

_TTL_S = 5.0        # a browser reuses its connections, so most requests skip the lookup
_cache: dict[tuple[str, int], tuple[float, bool]] = {}
_lock = threading.Lock()
_me: str | None = None


def _own_name() -> str:
    global _me
    if _me is None:
        _me = psutil.Process().username().lower()
    return _me


def _ip(a: str) -> str:
    a = a.lower()
    return a[7:] if a.startswith("::ffff:") else a  # IPv4 seen through an IPv6 socket


def _lookup(client_ip: str, client_port: int, server_port: int) -> bool:
    for c in psutil.net_connections(kind="tcp"):
        if (c.laddr and c.raddr and c.laddr.port == client_port and c.raddr.port == server_port
                and _ip(c.laddr.ip) == _ip(client_ip)):
            if not c.pid:
                return False  # the system hides the owner: another account's program
            try:
                return psutil.Process(c.pid).username().lower() == _own_name()
            except (psutil.AccessDenied, psutil.NoSuchProcess):
                return False
    return False  # not in the table: can't tell whose it is


def same_user(client_ip: str, client_port: int, server_port: int) -> bool:
    """Is the program on the other end of this loopback connection running as NetCheck's own account?"""
    key, now = (client_ip, client_port), time.monotonic()
    with _lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < _TTL_S:
            return hit[1]
    try:
        ok = _lookup(client_ip, client_port, server_port)
    except Exception:
        ok = False
    with _lock:
        if len(_cache) > 512:
            _cache.clear()
        _cache[key] = (now, ok)
    return ok
