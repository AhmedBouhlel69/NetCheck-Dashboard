"""MAC vendor lookup (cached) and device-type guessing."""
import json
import os
import re
import threading
import time
from pathlib import Path

import requests

DATA_DIR = Path(os.environ.get("NETCHECK_DATA") or Path(__file__).resolve().parent.parent / "data")
DATA_DIR.mkdir(exist_ok=True)
_CACHE_FILE = DATA_DIR / "vendors.json"
_lock = threading.Lock()
_last_call = 0.0

try:
    _cache: dict[str, str | None] = json.loads(_CACHE_FILE.read_text("utf-8"))
except Exception:
    _cache = {}


def norm_mac(mac: str) -> str:
    return mac.replace("-", ":").upper()


_UNSAFE_NAME = re.compile(r"[\x00-\x1f\x7f<>`]+")


def clean_name(name: str | None) -> str | None:
    """Device names come from the devices themselves (mDNS, DHCP, NetBIOS) and can contain anything:
    drop control characters and markup characters, squeeze spaces, and cap the length."""
    if not name:
        return None
    s = " ".join(_UNSAFE_NAME.sub(" ", str(name)).split())[:63].strip()
    return s or None


def is_random_mac(mac: str) -> bool:
    """Locally administered bit set -> privacy/randomized MAC (modern phones, laptops)."""
    try:
        return bool(int(norm_mac(mac)[0:2], 16) & 0x02)
    except ValueError:
        return False


def vendor_for(mac: str) -> str | None:
    """Look up the manufacturer from the MAC's first 3 bytes (only the prefix is sent)."""
    mac = norm_mac(mac)
    if is_random_mac(mac):
        return None
    prefix = mac[:8]
    if prefix in _cache:
        return _cache[prefix]
    global _last_call
    with _lock:
        if prefix in _cache:
            return _cache[prefix]
        wait = 1.1 - (time.time() - _last_call)  # free API: ~1 request/second
        if wait > 0:
            time.sleep(wait)
        _last_call = time.time()
        try:
            r = requests.get(f"https://api.macvendors.com/{prefix}", timeout=4)
            if r.status_code == 200:
                _cache[prefix] = r.text.strip()[:60]
            elif r.status_code == 404:
                _cache[prefix] = None
            else:  # rate-limited / error: don't cache, try again next scan
                return None
            _CACHE_FILE.write_text(json.dumps(_cache, indent=1), "utf-8")
        except requests.RequestException:
            return None
        return _cache[prefix]


_VENDOR_HINTS = [
    (("apple",), "Apple device"),
    (("samsung", "xiaomi", "huawei", "oppo", "vivo", "realme", "oneplus", "honor", "motorola",
      "tecno", "infinix", "itel", "transsion", "nokia", "google"), "Phone / tablet"),
    (("intel", "liteon", "lite-on", "azurewave", "hon hai", "foxconn", "realtek", "asustek",
      "dell", "hewlett", "lenovo", "micro-star", "gigabyte", "acer", "chicony", "qualcomm atheros",
      "mediatek", "rivet", "killer"), "Computer"),
    (("lg electronics", "sony", "tcl", "hisense", "roku", "vizio", "skyworth"), "TV / media"),
    (("espressif", "tuya", "shelly", "sonoff", "itead", "broadlink", "texas instruments"), "Smart-home / IoT"),
    (("amazon",), "Amazon device"),
    (("nintendo", "sony interactive"), "Game console"),
    (("canon", "epson", "brother", "kyocera", "xerox", "lexmark"), "Printer"),
    (("hikvision", "dahua", "huacheng", "ezviz", "imou", "reolink", "wyze"), "Camera"),
    (("tp-link", "tplink", "netgear", "d-link", "zte", "ubiquiti", "mikrotik", "tenda", "quectel"), "Network gear"),
]

_NAME_HINTS = [
    (("iphone",), "iPhone"), (("ipad",), "iPad"), (("macbook", "imac", "mac-"), "Mac"),
    (("ipc", "cam", "nvr", "dvr"), "Camera"),
    (("watch",), "Smartwatch"),
    (("android", "galaxy", "redmi", "poco", "pixel", "huawei", "oppo", "vivo", "realme",
      "honor", "phone", "infinix", "tecno"), "Phone / tablet"),
    (("desktop-", "laptop-", "windows", "thinkpad", "zenbook", "vivobook"), "Computer"),
    (("tv", "chromecast", "firetv", "roku", "bravia", "webos", "tizen"), "TV / media"),
    (("printer", "epson", "canon", "hp-", "brother"), "Printer"),
    (("playstation", "ps4", "ps5", "xbox", "switch"), "Game console"),
    (("esp", "tasmota", "shelly", "tuya"), "Smart-home / IoT"),
]

_PORT_HINTS = [
    (62078, "iPhone / iPad"),
    (8009, "TV / Chromecast"),
    (8008, "TV / Chromecast"),
    (9100, "Printer"), (631, "Printer"), (515, "Printer"),
    (554, "Camera"),
    (548, "Mac"),
    (445, "Computer (Windows)"), (135, "Computer (Windows)"), (139, "Computer (Windows)"),
    (3389, "Computer (Windows)"),
    (5555, "Android device"),
    (22, "Linux / server"),
]


_PORT_NAMES = {62078: "Apple device sync", 8009: "Google Cast", 8008: "Google Cast", 9100: "network printing",
               631: "IPP network printing", 515: "LPD network printing", 554: "RTSP video streaming",
               548: "Apple file sharing", 445: "Windows file sharing", 135: "Windows RPC", 139: "Windows NetBIOS",
               3389: "Remote Desktop", 5555: "Android debugging", 22: "SSH"}


def classify(*, hostname: str | None, vendor: str | None, ports: list[int], random_mac: bool,
             is_self: bool = False, is_gateway: bool = False) -> tuple[str, str]:
    """Device type and the rule that decided it. Rules are tried in this order, first match wins:
    the device's name, then an open port that only some kinds of device have, then the maker, then the MAC kind."""
    if is_self:
        return "This PC", "it's the computer running NetCheck"
    if is_gateway:
        return "Router", "it's this network's gateway"
    h = (hostname or "").lower()
    for keys, label in _NAME_HINTS:
        k = next((k for k in keys if k in h), None)
        if k:
            return label, f"its name “{hostname}” contains “{k}”"
    for port, label in _PORT_HINTS:
        if port in ports:
            return label, f"it has port {port} open ({_PORT_NAMES.get(port, 'a known service')})"
    v = (vendor or "").lower()
    for keys, label in _VENDOR_HINTS:
        if any(k in v for k in keys):
            return label, f"its maker is {vendor}"
    if random_mac:
        return "Phone / laptop (private MAC)", "it uses a private (randomized) MAC address, which phones and laptops do"
    return "Unknown", "no name, open port or maker matched a known kind of device"


def guess_type(**kw) -> str:
    return classify(**kw)[0]
