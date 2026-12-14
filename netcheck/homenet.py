"""Which network this PC is on: the home router, or somewhere else (a café, a phone hotspot, work).

NetCheck watches one home network. On any other network its pings measure someone else's link, its scans find
someone else's devices, and a lost connection there isn't an outage of the home internet. So every quality sample
records the gateway it went through, and samples taken away from home are kept apart: no incidents, no new-device
alerts, and they don't count towards baselines, audits or reliability.

The home router is known by its hardware (MAC) address, the same check phone view uses (lan.py):
- `home_gw_mac`: set once NetCheck has read the router it's logged in to through the current gateway on 3 checks in a
  row, each after a fresh read (the login and the pinned certificate prove it's the home router; 3 fresh reads rule
  out a read made just before the PC changed networks), so a replaced router is picked up by itself;
- until then, `lan_gw_mac`: the router phone view was enabled on.
With neither known, everything counts as home, as before this check existed.

When the gateway's address can't be read (it stopped answering, the Wi-Fi dropped), the last verdict stands while the
gateway IP is the same, so a dropped hotspot isn't a home outage and a dropped home Wi-Fi still is.
"""
import threading
import time

from . import scanner

HOME_MAC, HOME_IP = "home_gw_mac", "home_gw_ip"


class HomeNet:
    def __init__(self, hist):
        self.hist = hist                   # History: settings table (and the last sample, to pick up where it left off)
        self.lock = threading.Lock()
        self.router_read = lambda gw_ip: None  # server: when the logged-in router was last read through gw_ip (or None)
        self._cand: tuple[str, int, float] | None = None  # (gateway MAC, fresh router reads in a row, time of the last)
        self.last: dict | None = None      # last verdict made from a real gateway MAC
        self.now: dict = {"away": None, "gw_ip": None, "gw_mac": None, "home_mac": None, "at": None}

    def home_mac(self) -> str | None:
        return self.hist.get(HOME_MAC) or self.hist.get("lan_gw_mac")

    def seed(self, gw_ip: str | None, gw_mac: str | None, away: int | None):
        """The newest recorded sample with a gateway MAC: where NetCheck was when it last knew."""
        if gw_mac and self.last is None:
            self.last = {"gw_ip": gw_ip, "gw_mac": gw_mac, "away": bool(away)}

    @staticmethod
    def gateway(force: bool = False) -> tuple[str | None, str | None]:
        net = scanner.local_network(force=force)
        ip, gw = net.get("ip"), net.get("gateway")
        return gw, (scanner.arp_table(ip).get(gw) if ip and gw else None)

    def verdict(self, gw_ip: str | None, gw_mac: str | None) -> bool | None:
        """True = on another network, False = home, None = unknown (no home router known yet: treated as home)."""
        home = self.home_mac()
        if not home:
            return None
        if gw_mac:
            return gw_mac != home
        last = self.last
        if last and (gw_ip is None or gw_ip == last["gw_ip"]):
            return last["away"]  # gateway silent or no network at all: still wherever it was last seen
        home_ip = self.hist.get(HOME_IP)
        if gw_ip and home_ip:
            return gw_ip != home_ip
        return None

    def check(self) -> dict:
        gw_ip, gw_mac = self.gateway()
        if gw_ip and not gw_mac:
            gw_ip, gw_mac = self.gateway(force=True)  # the adapter's info is cached for a minute: the network may have just changed
        with self.lock:
            if gw_ip and gw_mac:
                self._confirm(gw_ip, gw_mac)
            away = self.verdict(gw_ip, gw_mac)
            if gw_mac and away is not None:
                self.last = {"gw_ip": gw_ip, "gw_mac": gw_mac, "away": away}
            self.now = {"away": away, "gw_ip": gw_ip, "gw_mac": gw_mac, "home_mac": self.home_mac(), "at": time.time()}
            return dict(self.now)

    def _confirm(self, gw_ip: str, gw_mac: str):
        try:
            read = self.router_read(gw_ip)
        except Exception:
            read = None
        c = self._cand
        if not read or time.time() - read > 60:
            self._cand = None
            return
        if c and c[0] == gw_mac:
            if read <= c[2]:
                return  # no new read of the router since the last check: neither for nor against
            c = (gw_mac, c[1] + 1, read)
        else:
            c = (gw_mac, 1, read)
        self._cand = c
        if c[1] >= 3 and (self.hist.get(HOME_MAC) != gw_mac or self.hist.get(HOME_IP) != gw_ip):
            self.hist.put(HOME_MAC, gw_mac)
            self.hist.put(HOME_IP, gw_ip)

    def away(self) -> bool:
        return bool(self.now.get("away"))
