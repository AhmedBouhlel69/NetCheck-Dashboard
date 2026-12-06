"""Minimal DNS packet helpers: timed A-record queries and mDNS reverse (PTR) lookups.

Talking to the DNS server directly (instead of the Windows resolver) means the
measured time is the real round trip, not a cache hit.
"""
import os
import socket
import struct
import time


def _encode_name(name: str) -> bytes:
    out = b""
    for label in name.strip(".").split("."):
        b = label.encode("idna") if label else b""
        out += bytes([len(b)]) + b
    return out + b"\x00"


def build_query(name: str, qtype: int, qid: int | None = None, unicast_response: bool = False) -> bytes:
    qid = qid if qid is not None else struct.unpack("!H", os.urandom(2))[0]
    flags = 0x0100  # recursion desired
    header = struct.pack("!HHHHHH", qid, flags, 1, 0, 0, 0)
    qclass = 0x8001 if unicast_response else 0x0001
    return header + _encode_name(name) + struct.pack("!HH", qtype, qclass)


def _read_name(data: bytes, off: int, depth: int = 0) -> tuple[str, int]:
    labels = []
    jumped_end = None
    while True:
        if off >= len(data) or depth > 20:
            raise ValueError("bad name")
        n = data[off]
        if n == 0:
            off += 1
            break
        if n & 0xC0 == 0xC0:
            ptr = struct.unpack("!H", data[off:off + 2])[0] & 0x3FFF
            if jumped_end is None:
                jumped_end = off + 2
            off = ptr
            depth += 1
            continue
        labels.append(data[off + 1:off + 1 + n].decode("utf-8", "replace"))
        off += 1 + n
    return ".".join(labels), (jumped_end if jumped_end is not None else off)


def parse_answers(data: bytes) -> list[tuple[int, str]]:
    """Return [(rtype, value)] for A and PTR answers."""
    qd, an = struct.unpack("!HH", data[4:8])
    off = 12
    for _ in range(qd):
        _, off = _read_name(data, off)
        off += 4
    out = []
    for _ in range(an):
        _, off = _read_name(data, off)
        rtype, _rclass, _ttl, rdlen = struct.unpack("!HHIH", data[off:off + 10])
        off += 10
        rdata_off = off
        if rtype == 1 and rdlen == 4:
            out.append((1, socket.inet_ntoa(data[rdata_off:rdata_off + 4])))
        elif rtype == 12:
            name, _ = _read_name(data, rdata_off)
            out.append((12, name))
        off = rdata_off + rdlen
    return out


def timed_query(server: str, name: str = "www.google.com", timeout: float = 2.0) -> dict:
    """Send one A query straight to `server`; return {'ms', 'ok', 'answer'}."""
    # random prefix-free name keeps upstream caches honest only partly; we want
    # "how fast does this resolver answer a normal lookup", so use the real name.
    q = build_query(name, 1)
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(timeout)
    try:
        t0 = time.perf_counter()
        s.sendto(q, (server, 53))
        while True:
            data, _ = s.recvfrom(4096)
            if data[:2] == q[:2]:
                break
        ms = (time.perf_counter() - t0) * 1000
        answers = [v for t, v in parse_answers(data) if t == 1]
        return {"server": server, "ok": bool(answers), "ms": round(ms, 1), "answer": answers[:1]}
    except Exception as e:  # timeout, refused, parse error
        return {"server": server, "ok": False, "ms": None, "error": type(e).__name__}
    finally:
        s.close()


def mdns_reverse(ip: str, timeout: float = 1.0) -> str | None:
    """Ask the device itself (unicast to port 5353) for its .local name.

    Apple devices, most Androids, Linux (avahi) and Windows 10+ answer this.
    """
    rev = ".".join(reversed(ip.split("."))) + ".in-addr.arpa"
    q = build_query(rev, 12, qid=0, unicast_response=True)
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    deadline = time.monotonic() + timeout
    try:
        s.sendto(q, (ip, 5353))
        while (left := deadline - time.monotonic()) > 0:
            s.settimeout(left)
            data, addr = s.recvfrom(4096)
            if addr[0] != ip:
                continue  # only the device we asked may name itself
            for t, v in parse_answers(data):
                if t == 12 and v:
                    return v[:-6] if v.endswith(".local") else v
            return None
    except Exception:
        return None
    finally:
        s.close()
    return None
