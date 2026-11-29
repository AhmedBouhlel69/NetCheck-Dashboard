"""Local discovery of devices on the Wi-Fi LAN (works without router login)."""
import asyncio
import ipaddress
import json
import re
import socket
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor

from .dnsmini import mdns_reverse
from .identify import classify, is_random_mac, norm_mac, vendor_for

NO_WINDOW = 0x08000000  # CREATE_NO_WINDOW
PROBE_PORTS = [22, 53, 80, 135, 139, 443, 445, 515, 548, 554, 631, 3389, 5555, 8008, 8009, 9100, 62078]
_pool = ThreadPoolExecutor(max_workers=32)


def run(cmd: list[str], timeout: float = 15) -> str:
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=timeout, creationflags=NO_WINDOW)
        return p.stdout.decode("utf-8", "replace") if p.stdout else ""
    except Exception:
        return ""


def powershell_json(script: str, timeout: float = 20):
    out = run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
               script.strip() + " | ConvertTo-Json -Depth 4 -Compress"], timeout)
    try:
        return json.loads(out) if out.strip() else None
    except json.JSONDecodeError:
        return None


_net_cache: dict = {}


def local_network(force: bool = False) -> dict:
    """The adapter that carries the default route: IP, prefix, gateway, MAC, link speed."""
    if _net_cache and not force and time.time() - _net_cache["_t"] < 60:
        return _net_cache
    info = powershell_json(r"""
$r = Get-NetRoute -DestinationPrefix 0.0.0.0/0 -ErrorAction SilentlyContinue | Sort-Object RouteMetric,InterfaceMetric | Select-Object -First 1
$a = Get-NetAdapter -InterfaceIndex $r.ifIndex
$ip = Get-NetIPAddress -InterfaceIndex $r.ifIndex -AddressFamily IPv4 | Select-Object -First 1
$dns = (Get-DnsClientServerAddress -InterfaceIndex $r.ifIndex -AddressFamily IPv4).ServerAddresses
[pscustomobject]@{ alias=$a.Name; desc=$a.InterfaceDescription; mac=$a.MacAddress; speed=$a.LinkSpeed;
  ip=$ip.IPAddress; prefix=$ip.PrefixLength; gateway=$r.NextHop; dns=@($dns) }
""") or {}
    _net_cache.clear()
    _net_cache.update(info)
    _net_cache["_t"] = time.time()
    return _net_cache


def wifi_link() -> dict:
    """SSID, signal, channel, rates from `netsh wlan` (needs Windows Location permission)."""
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
    out = run(["arp", "-a", "-N", iface_ip])
    table = {}
    for m in re.finditer(r"(\d+\.\d+\.\d+\.\d+)\s+([0-9a-fA-F]{2}(?:-[0-9a-fA-F]{2}){5})", out):
        ip, mac = m.group(1), norm_mac(m.group(2))
        first = int(mac[:2], 16)
        if mac == "FF:FF:FF:FF:FF:FF" or first & 0x01 or ip.endswith(".255"):
            continue  # broadcast / multicast
        table[ip] = mac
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
    out = run(["ping", "-n", "1", "-w", str(timeout_ms), ip], timeout=3)
    for line in out.splitlines():
        if "ttl=" in line.lower():
            m = re.search(r"[=<]\s*(\d+)\s*ms", line)
            return float(m.group(1)) if m else 0.5
    return None


def reverse_dns(ip: str) -> str | None:
    try:
        name = socket.gethostbyaddr(ip)[0]
        return None if name == ip else name.split(".")[0] if name.endswith((".lan", ".home", ".local")) else name
    except OSError:
        return None


def netbios_name(ip: str) -> str | None:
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
        nb = None
        if not (rdns or mdns) and any(p in ports for p in (135, 139, 445)):
            nb = await loop.run_in_executor(_pool, netbios_name, ip)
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
