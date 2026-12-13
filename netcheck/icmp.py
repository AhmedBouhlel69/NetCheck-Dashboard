"""One ICMP echo in-process, without starting a ping program, so the live monitor can probe several times a second.

Windows: IcmpSendEcho from iphlpapi.dll (no admin rights needed). Linux/macOS: an unprivileged ICMP "ping socket"
(Linux allows it when net.ipv4.ping_group_range covers the user, which most desktops do). If neither works,
available() is False and callers fall back to the ping program.
"""
import ctypes
import itertools
import os
import socket
import struct
import sys
import threading
import time

PAYLOAD = b"netcheck-live-mon-0123456789abcd"   # 32 bytes, like Windows ping
_seq = itertools.count(1)
_local = threading.local()

if sys.platform == "win32":
    _iphlp = ctypes.WinDLL("iphlpapi.dll", use_last_error=True)
    _iphlp.IcmpCreateFile.restype = ctypes.c_void_p
    _iphlp.IcmpCloseHandle.argtypes = [ctypes.c_void_p]
    _iphlp.IcmpSendEcho.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint16,
                                    ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32]
    _iphlp.IcmpSendEcho.restype = ctypes.c_uint32
    _REPLY_SIZE = 64 + len(PAYLOAD) + 8 + 32   # ICMP_ECHO_REPLY (up to 40 bytes on 64-bit) + data + room for an ICMP error

    def _handle():
        h = getattr(_local, "h", None)   # one handle per thread: echoes from several threads never share one
        if h is None:
            h = _iphlp.IcmpCreateFile()
            if not h or h == ctypes.c_void_p(-1).value:
                raise OSError("IcmpCreateFile failed")
            _local.h = h
        return h

    def echo(ip: str, timeout_ms: int = 1000) -> float | None:
        """Round-trip time in ms, or None when no reply came back in time."""
        addr = struct.unpack("<I", socket.inet_aton(ip))[0]   # IPAddr: the address bytes in network order
        buf = ctypes.create_string_buffer(_REPLY_SIZE)
        data = ctypes.create_string_buffer(PAYLOAD, len(PAYLOAD))
        t0 = time.perf_counter()
        n = _iphlp.IcmpSendEcho(_handle(), addr, data, len(PAYLOAD), None, buf, _REPLY_SIZE, timeout_ms)
        dt = (time.perf_counter() - t0) * 1000
        if not n:
            return None
        status = struct.unpack_from("<I", buf, 4)[0]          # ICMP_ECHO_REPLY: Address, Status, RoundTripTime...
        return round(dt, 2) if status == 0 else None          # 0 = IP_SUCCESS (unreachable / TTL expired are failures)

    def _probe() -> bool:
        try:
            _handle()
            return True
        except OSError:
            return False
else:
    def _checksum(b: bytes) -> int:
        if len(b) % 2:
            b += b"\0"
        s = sum(struct.unpack(f"!{len(b) // 2}H", b))
        s = (s >> 16) + (s & 0xFFFF)
        s += s >> 16
        return ~s & 0xFFFF

    def echo(ip: str, timeout_ms: int = 1000) -> float | None:
        seq = next(_seq) & 0xFFFF
        hdr = struct.pack("!BBHHH", 8, 0, 0, os.getpid() & 0xFFFF, seq)
        pkt = struct.pack("!BBHHH", 8, 0, _checksum(hdr + PAYLOAD), os.getpid() & 0xFFFF, seq) + PAYLOAD
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_ICMP)
        try:
            deadline = time.perf_counter() + timeout_ms / 1000
            t0 = time.perf_counter()
            s.sendto(pkt, (ip, 0))
            while True:
                left = deadline - time.perf_counter()
                if left <= 0:
                    return None
                s.settimeout(left)
                try:
                    data, _ = s.recvfrom(1024)
                except (socket.timeout, OSError):
                    return None
                if len(data) >= 20 and data[0] >> 4 == 4:   # macOS hands over the IP header too
                    data = data[(data[0] & 0x0F) * 4:]
                if len(data) >= 8 and data[0] == 0 and struct.unpack("!H", data[6:8])[0] == seq:
                    return round((time.perf_counter() - t0) * 1000, 2)
        finally:
            s.close()

    def _probe() -> bool:
        try:
            socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_ICMP).close()
            return True
        except OSError:
            return False

_available: bool | None = None


def available() -> bool:
    global _available
    if _available is None:
        _available = _probe()
    return _available
