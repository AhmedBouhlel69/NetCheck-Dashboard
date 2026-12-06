"""Local discovery of devices on the Wi-Fi LAN (works without router login)."""
import asyncio
import ipaddress
import json
import os
import re
import socket
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from .dnsmini import mdns_reverse
from .identify import classify, clean_name, is_random_mac, norm_mac, vendor_for

IS_WIN = os.name == "nt"
NO_WINDOW = 0x08000000 if IS_WIN else 0  # CREATE_NO_WINDOW (Windows only; 0 = no flag elsewhere)
PROBE_PORTS = [22, 53, 80, 135, 139, 443, 445, 515, 548, 554, 631, 3389, 5555, 8008, 8009, 9100, 62078]
_pool = ThreadPoolExecutor(max_workers=32)


def run(cmd: list[str], timeout: float = 15) -> str:
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=timeout, creationflags=NO_WINDOW)
        return p.stdout.decode("utf-8", "replace") if p.stdout else ""
    except Exception:
        return ""


# ---- ping, the same way on Windows and Linux ----
def ping_cmd(host: str, count: int = 1, timeout_ms: int = 1000) -> list[str]:
    """Windows: -n count -w ms. Linux/macOS (iputils/BSD): -c count -W seconds, 0.2 s between pings."""
    if IS_WIN:
        return ["ping", "-n", str(count), "-w", str(timeout_ms), host]
    return ["ping", "-n", "-c", str(count), "-W", str(max(1, round(timeout_ms / 1000))), "-i", "0.2", host]


_PING_TIME = re.compile(r"ttl=[^\n]*?time[=<]\s*([\d.]+)\s*ms|time[=<]\s*([\d.]+)\s*ms[^\n]*ttl=", re.I)


def ping_times(out: str) -> list[float]:
    """Round-trip times (ms) of the replies in ping output. Windows prints "time=12ms TTL=57" (or "time<1ms"),
    Linux "ttl=57 time=12.3 ms"."""
    return [float(m.group(1) or m.group(2)) for m in _PING_TIME.finditer(out)]


def powershell_json(script: str, timeout: float = 20):
    if not IS_WIN:
        return None  # Windows-only data: callers treat None as "not available"
    out = run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
               script.strip() + " | ConvertTo-Json -Depth 4 -Compress"], timeout)
    try:
        return json.loads(out) if out.strip() else None
    except json.JSONDecodeError:
        return None


_net_cache: dict = {}
_net_lock = threading.Lock()


def local_network(force: bool = False) -> dict:
    """The adapter that carries the default route: IP, prefix, gateway, MAC, link speed."""
    global _net_cache
    cur = _net_cache
    if cur and not force and time.time() - cur.get("_t", 0) < 60:
        return cur
    with _net_lock:
        cur = _net_cache
        if cur and not force and time.time() - cur.get("_t", 0) < 60:
            return cur
        info = (powershell_json(r"""
$r = Get-NetRoute -DestinationPrefix 0.0.0.0/0 -ErrorAction SilentlyContinue | Sort-Object RouteMetric,InterfaceMetric | Select-Object -First 1
$a = Get-NetAdapter -InterfaceIndex $r.ifIndex
$ip = Get-NetIPAddress -InterfaceIndex $r.ifIndex -AddressFamily IPv4 | Select-Object -First 1
$dns = (Get-DnsClientServerAddress -InterfaceIndex $r.ifIndex -AddressFamily IPv4).ServerAddresses
[pscustomobject]@{ alias=$a.Name; desc=$a.InterfaceDescription; mac=$a.MacAddress; speed=$a.LinkSpeed;
  ip=$ip.IPAddress; prefix=$ip.PrefixLength; gateway=$r.NextHop; dns=@($dns) }
""") if IS_WIN else _linux_network()) or {}
        fresh = {**info, "_t": time.time()}
        _net_cache = fresh
        return fresh


def _read(path: str) -> str:
    try:
        with open(path, encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def _linux_network() -> dict:
    """Same fields as the Windows version, from `ip -j` (iproute2), /sys and /etc/resolv.conf."""
    try:
        route = next((r for r in json.loads(run(["ip", "-j", "-4", "route", "show", "default"]) or "[]") if r.get("dev")), None)
    except json.JSONDecodeError:
        route = None
    if not route:
        return {}
    dev = route["dev"]
    try:
        addrs = json.loads(run(["ip", "-j", "-4", "addr", "show", "dev", dev]) or "[]")
    except json.JSONDecodeError:
        addrs = []
    a = next((i for x in addrs for i in x.get("addr_info", []) if i.get("family") == "inet"), {})
    dns = re.findall(r"^\s*nameserver\s+(\d+\.\d+\.\d+\.\d+)", _read("/etc/resolv.conf"), re.M)
    speed = _read(f"/sys/class/net/{dev}/speed")
    wireless = os.path.isdir(f"/sys/class/net/{dev}/wireless")
    return {"alias": dev, "desc": "Wi-Fi" if wireless else "Ethernet", "mac": _read(f"/sys/class/net/{dev}/address").upper(),
            "speed": f"{speed} Mbps" if speed.isdigit() and int(speed) > 0 else None,
            "ip": a.get("local"), "prefix": a.get("prefixlen"), "gateway": route.get("gateway"),
            # systemd-resolved's stub (127.0.0.53) says nothing useful: ask resolvectl for the real servers
            "dns": [d for d in dns if not d.startswith("127.")] or _resolvectl_dns(dev)}


def _resolvectl_dns(dev: str) -> list[str]:
    return re.findall(r"\b(\d+\.\d+\.\d+\.\d+)\b", run(["resolvectl", "dns", dev], timeout=5))


def _linux_wifi() -> dict:
    """SSID and signal from NetworkManager (`nmcli`), when it's installed."""
    out = run(["nmcli", "-t", "-e", "no", "-f", "ACTIVE,SSID,BSSID,SIGNAL,CHAN,FREQ,RATE,SECURITY", "dev", "wifi"], timeout=8)
    for line in out.splitlines():
        # BSSID contains ':' and -e no keeps them, so split from both ends
        parts = line.split(":")
        if len(parts) < 13 or parts[0] != "yes":
            continue
        ssid, bssid = parts[1], ":".join(parts[2:8])
        sig, chan, freq, rate, sec = parts[8], parts[9], parts[10], parts[11], ":".join(parts[12:])
        f = int(re.sub(r"\D", "", freq) or 0)
        return {"ssid": ssid or None, "bssid": bssid.lower(), "state": "connected",
                "signal_pct": int(sig) if sig.isdigit() else None, "rssi": None, "radio": None,
                "band": "5 GHz" if f >= 4900 else "2.4 GHz" if f else None, "channel": chan or None,
                "rx_mbps": re.sub(r"[^\d.]", "", rate) or None, "tx_mbps": None, "auth": sec or None, "cipher": None}
    return {"error": "unavailable", "hint": "Wi-Fi details need NetworkManager (nmcli)."}


def wifi_link() -> dict:
    """SSID, signal, channel, rates from `netsh wlan` (needs Windows Location permission) or nmcli on Linux."""
    if not IS_WIN:
        return _linux_wifi()
    out = run(["netsh", "wlan", "show", "interfaces"])
    if "location permission" in out.lower() or "Location services" in out:
        return {"error": "location", "hint": "Turn on Settings > Privacy & security > Location (and 'Let desktop apps access your location') to see SSID and signal."}
    fields = {}
    for line in out.splitlines():
        m = re.match(r"\s{2,}([^:]+?)\s+:\s(.*)$", line)
        if m:
            fields.setdefault(m.group(1).strip().lower(), m.group(2).strip())
    if not fields:
        return {"error": "unavailable"}
    pick = lambda *ks: next((fields[k] for k in ks if k in fields), None)
    sig = pick("signal")
    return {
        "ssid": pick("ssid"), "bssid": pick("ap bssid", "bssid"), "state": pick("state"),
        "signal_pct": int(sig.rstrip("%")) if sig and sig.rstrip("%").isdigit() else None,
        "rssi": pick("rssi"), "radio": pick("radio type"), "band": pick("band"), "channel": pick("channel"),
        "rx_mbps": pick("receive rate (mbps)"), "tx_mbps": pick("transmit rate (mbps)"),
        "auth": pick("authentication"), "cipher": pick("cipher"),
    }


def arp_table(iface_ip: str) -> dict[str, str]:
    """ip -> MAC for unicast entries on our interface."""
    if not IS_WIN:
        return _linux_arp()
    out = run(["arp", "-a", "-N", iface_ip])
    table = {}
    for m in re.finditer(r"(\d+\.\d+\.\d+\.\d+)\s+([0-9a-fA-F]{2}(?:-[0-9a-fA-F]{2}){5})", out):
        ip, mac = m.group(1), norm_mac(m.group(2))
        first = int(mac[:2], 16)
        if mac == "FF:FF:FF:FF:FF:FF" or first & 0x01 or ip.endswith(".255"):
            continue  # broadcast / multicast
        table[ip] = mac
    return table


def _linux_arp() -> dict[str, str]:
    """/proc/net/arp: IP, HW type, flags, MAC, mask, device. Flags 0x0 = incomplete (no reply)."""
    dev = local_network().get("alias")
    table = {}
    for line in _read("/proc/net/arp").splitlines()[1:]:
        f = line.split()
        if len(f) < 6 or f[2] == "0x0" or (dev and f[5] != dev):
            continue
        mac = norm_mac(f[3])
        if mac == "00:00:00:00:00:00" or mac == "FF:FF:FF:FF:FF:FF" or int(mac[:2], 16) & 0x01:
            continue
        table[f[0]] = mac
    return table


def _poke(hosts: list[str]):
    """Send a tiny UDP datagram to every host: forces Windows to ARP them (phones often ignore ping)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    for h in hosts:
        try:
            s.sendto(b"\x00", (h, 9))
        except OSError:
            pass
    s.close()


def ping_once(ip: str, timeout_ms: int = 600) -> float | None:
    t = ping_times(run(ping_cmd(ip, 1, timeout_ms), timeout=3))
    return t[0] if t else None


def reverse_dns(ip: str) -> str | None:
    try:
        name = socket.gethostbyaddr(ip)[0]
        return None if name == ip else name.split(".")[0] if name.endswith((".lan", ".home", ".local")) else name
    except OSError:
        return None


def netbios_name(ip: str) -> str | None:
    if not IS_WIN:
        return None
    out = run(["nbtstat", "-A", ip], timeout=6)
    m = re.search(r"^\s*([^\s<]+)\s+<00>\s+UNIQUE", out, re.M)
    return m.group(1) if m else None


async def _open_ports(ip: str, ports=PROBE_PORTS, timeout: float = 0.5) -> list[int]:
    async def probe(p):
        try:
            _, w = await asyncio.wait_for(asyncio.open_connection(ip, p), timeout)
            w.close()
            return p
        except Exception:
            return None
    return [p for p in await asyncio.gather(*(probe(p) for p in ports)) if p]


async def scan() -> dict:
    """Full LAN sweep. ~10-20 s for a /24."""
    t0 = time.time()
    net = local_network(force=True)
    my_ip, gw = net.get("ip"), net.get("gateway")
    if not my_ip:
        return {"error": "No active network connection found", "devices": []}
    subnet = ipaddress.ip_network(f"{my_ip}/{net.get('prefix', 24)}", strict=False)
    if subnet.num_addresses > 1024:  # don't sweep huge networks; stick to our /24
        subnet = ipaddress.ip_network(f"{my_ip}/24", strict=False)
    hosts = [str(h) for h in subnet.hosts() if str(h) != my_ip]

    loop = asyncio.get_running_loop()
    for _ in range(2):
        await loop.run_in_executor(_pool, _poke, hosts)
        await asyncio.sleep(1.2)
    # ping sweep too, catches devices whose ARP reply was slow
    await asyncio.gather(*(loop.run_in_executor(_pool, ping_once, h, 400) for h in hosts))
    table = await loop.run_in_executor(_pool, arp_table, my_ip)
    table = {ip: mac for ip, mac in table.items() if ipaddress.ip_address(ip) in subnet}
    table[my_ip] = norm_mac(net.get("mac", ""))

    async def enrich(ip: str, mac: str) -> dict:
        rtt, rdns, mdns, ports = await asyncio.gather(
            loop.run_in_executor(_pool, ping_once, ip),
            loop.run_in_executor(_pool, reverse_dns, ip),
            loop.run_in_executor(_pool, mdns_reverse, ip),
            _open_ports(ip) if ip != my_ip else asyncio.sleep(0, []),
        )
        rdns, mdns = clean_name(rdns), clean_name(mdns)  # devices choose these names themselves
        nb = None
        if not (rdns or mdns) and any(p in ports for p in (135, 139, 445)):
            nb = clean_name(await loop.run_in_executor(_pool, netbios_name, ip))
        vendor = await loop.run_in_executor(_pool, vendor_for, mac)
        name = mdns or rdns or nb
        if ip == my_ip:
            name = name or socket.gethostname()
        kind, why = classify(hostname=name, vendor=vendor, ports=ports or [], random_mac=is_random_mac(mac),
                             is_self=ip == my_ip, is_gateway=ip == gw)
        return {
            "ip": ip, "mac": mac, "hostname": name,
            "names": {"dns": rdns, "mdns": mdns, "netbios": nb},
            "vendor": vendor, "random_mac": is_random_mac(mac),
            "ports": ports or [], "ping_ms": rtt,
            "type": kind, "type_why": why,
            "is_self": ip == my_ip, "is_gateway": ip == gw,
            "seen": time.time(),
        }

    devices = await asyncio.gather(*(enrich(ip, mac) for ip, mac in table.items()))
    devices.sort(key=lambda d: tuple(int(x) for x in d["ip"].split(".")))
    return {"subnet": str(subnet), "gateway": gw, "self_ip": my_ip, "devices": devices,
            "took_s": round(time.time() - t0, 1), "at": time.time()}
