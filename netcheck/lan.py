"""Phone view: NetCheck on your phone over the home Wi-Fi, behind a PIN.

Safety model:
- Off by default. The main server only listens on 127.0.0.1; phone view adds a second listener on port 8766.
- That listener runs only while this PC is connected to the router it was enabled on (checked by the gateway's
  hardware address), so it closes on any other network, even if Windows calls both "Public".
- Windows' firewall rule (added with your approval at the admin prompt) only allows devices on the local subnet.
- Encrypted (HTTPS, with a certificate NetCheck makes for itself on first use), so another device on the Wi-Fi can't
  read the PIN or a phone's login cookie off the air. Phones warn once that they don't know the certificate: the
  dashboard shows its fingerprint to compare.
- Every phone needs the 6-digit PIN once; it gets a 30-day cookie. 5 wrong PINs lock that device out for 10 minutes,
  twice as long each time after that (up to a day). Other devices aren't affected, so one device guessing can't keep
  you from pairing your phone; 10 wrong PINs in an hour from any devices tell you, and a new PIN wipes the guesses.
- Phones can look at everything and run the connection check. Anything that changes settings, the router or
  Windows (Optimize, router login, notifications, data plan, renaming...) only works on the PC itself.
"""
import datetime
import hashlib
import hmac
import ipaddress
import json
import os
import secrets
import socket
import threading
import time

from .identify import DATA_DIR

LAN_PORT = 8766
RULE_NAME = "NetCheck-PhoneView"
TOKEN_DAYS = 30
LOCAL_HOSTS = {"127.0.0.1", "::1"}
TLS_CERT, TLS_KEY = DATA_DIR / "phone_tls_cert.pem", DATA_DIR / "phone_tls_key.pem"
TLS_DAYS = 396  # with the day of slack before, 397 days in all: under the 398 that iPhones accept
FAIL_WINDOW_S = 600      # 5 wrong PINs within this lock the device out
LOCK_S, LOCK_MAX_S = 600, 86400
ALERT_FAILS = 10         # wrong PINs within an hour, from any devices, that make NetCheck tell you
# what a logged-in phone may do besides GET
PHONE_POSTS = {"/api/test", "/api/lan/logout", "/api/analyst/ask"}
PHONE_GET_BLOCKED = ("/api/router/raw", "/api/app", "/api/lan/status", "/api/agent/narrator")


def _h(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _cert_fingerprint(pem: bytes) -> str:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes
    return x509.load_pem_x509_certificate(pem).fingerprint(hashes.SHA256()).hex().upper()


def ensure_cert(ip: str | None = None) -> str:
    """phone view's own HTTPS certificate (made once, renewed a month before it runs out); returns its SHA-256
    fingerprint. Self-signed: no public authority can vouch for an address inside your home, so phones ask once."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID
    now = datetime.datetime.now(datetime.timezone.utc)
    try:
        pem = TLS_CERT.read_bytes()
        cert = x509.load_pem_x509_certificate(pem)
        if TLS_KEY.exists() and cert.not_valid_after_utc - now > datetime.timedelta(days=30):
            return _cert_fingerprint(pem)
    except (OSError, ValueError):
        pass
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "NetCheck phone view")])
    alt: list = [x509.DNSName(socket.gethostname().lower())]
    try:
        if ip:
            alt.append(x509.IPAddress(ipaddress.ip_address(ip)))
    except ValueError:
        pass
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1)).not_valid_after(now + datetime.timedelta(days=TLS_DAYS))
            .add_extension(x509.SubjectAlternativeName(alt), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .sign(key, hashes.SHA256()))
    key_pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    TLS_KEY.unlink(missing_ok=True)  # created fresh, readable by this account only
    fd = os.open(TLS_KEY, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(key_pem)
    pem = cert.public_bytes(serialization.Encoding.PEM)
    TLS_CERT.write_bytes(pem)
    return _cert_fingerprint(pem)


class Lan:
    def __init__(self, hist, alert=None):
        self.hist = hist
        self.alert = alert          # alert(title, body, key): tells you someone keeps guessing the PIN
        self.lock = threading.Lock()
        self.server = None
        self.thread = None
        self.paused = None          # why the listener is closed while enabled
        self.fingerprint = None     # SHA-256 of the HTTPS certificate in use
        self.fails: dict[str, list[float]] = {}       # wrong PINs per device address
        self.locked_until: dict[str, float] = {}
        self.lockouts: dict[str, int] = {}            # how often each address was locked out (each lock lasts twice as long)
        self.wrong: list[tuple[float, str]] = []     # every wrong PIN in the last hour: (when, address)

    # ---- settings ----
    def enabled(self) -> bool:
        return self.hist.get("lan_enabled") == "1"

    def pin(self) -> str:
        p = self.hist.get("lan_pin")
        if not p:
            p = f"{secrets.randbelow(10 ** 6):06d}"
            self.hist.put("lan_pin", p)
        return p

    def new_pin(self) -> str:
        with self.lock:
            p = f"{secrets.randbelow(10 ** 6):06d}"
            self.hist.put("lan_pin", p)
            self.hist.put("lan_tokens", "{}")
            self.fails, self.locked_until, self.lockouts, self.wrong = {}, {}, {}, []  # guesses at the old PIN are worthless
            return p

    def _tokens(self) -> dict:
        try:
            t = json.loads(self.hist.get("lan_tokens") or "{}")
        except ValueError:
            t = {}
        now = time.time()
        return {k: v for k, v in t.items() if v > now}

    def revoke_all(self):
        with self.lock:
            self.hist.put("lan_tokens", "{}")

    # ---- PIN login ----
    def login(self, ip: str, pin: str) -> tuple[str | None, str | None]:
        """(token, error)."""
        now = time.time()
        alert = None
        with self.lock:
            if self.locked_until.get(ip, 0) > now:
                left = self.locked_until[ip] - now
                return None, f"Too many wrong PINs. Try again in {int(left // 60) + 1} min."
            if hmac.compare_digest(str(pin).strip(), self.pin()):
                self.fails.pop(ip, None)
                self.lockouts.pop(ip, None)
                token = secrets.token_hex(32)
                t = self._tokens()
                t[_h(token)] = now + TOKEN_DAYS * 86400
                self.hist.put("lan_tokens", json.dumps(t))
                return token, None
            # only this device is held back: a lock for everyone would let one device keep your phone out for good
            self.fails = {a: v for a, v in self.fails.items() if v and now - v[-1] < FAIL_WINDOW_S}
            f = [x for x in self.fails.get(ip, []) if now - x < FAIL_WINDOW_S] + [now]
            self.fails[ip] = f
            if len(f) >= 5:
                n = self.lockouts.get(ip, 0)
                self.locked_until[ip] = now + min(LOCK_S * 2 ** n, LOCK_MAX_S)
                self.lockouts[ip] = n + 1
                self.fails[ip] = []
            self.locked_until = {a: u for a, u in self.locked_until.items() if u > now}
            # guessing from many addresses is still slow (each gets 5 tries, then waits longer and longer), and you hear of it
            self.wrong = [(t, a) for t, a in self.wrong if now - t < 3600] + [(now, ip)]
            if len(self.wrong) >= ALERT_FAILS and self.alert:
                alert = (len(self.wrong), len({a for _, a in self.wrong}))
        if alert:
            n, devs = alert
            try:
                self.alert("Someone keeps entering wrong phone-view PINs",
                           f"{n} wrong PINs from {devs} device{'s' if devs != 1 else ''} in the last hour. If it wasn't you, "
                           "choose New PIN in Settings → Phone view: the guesses so far are then worthless.",
                           f"phone-pin-{int(now // 3600)}")
            except Exception as e:
                print("phone view alert failed:", e)
        return None, "Wrong PIN."

    def token_ok(self, token: str | None) -> bool:
        return bool(token) and _h(token) in self._tokens()

    def logout(self, token: str | None):
        if token:
            with self.lock:
                t = self._tokens()
                t.pop(_h(token), None)
                self.hist.put("lan_tokens", json.dumps(t))

    # ---- request rules ----
    def gate(self, client: str, method: str, path: str, token: str | None) -> str | None:
        """None = allow. Otherwise: "pin" (show the PIN page), "auth" (401) or "pc_only" / "off" (403)."""
        if client in LOCAL_HOSTS:
            return None
        if path.startswith("/api/investigations"):
            return "pc_only"
        if not self.enabled():
            return "off"
        if path.startswith("/static/") or (method == "POST" and path == "/api/lan/login"):
            return None
        if not self.token_ok(token):
            return "pin" if method == "GET" and path in ("/", "/m") else "auth"
        if method == "GET":
            return "pc_only" if path.startswith(PHONE_GET_BLOCKED) else None
        return None if method == "POST" and path in PHONE_POSTS else "pc_only"

    # ---- listener ----
    def running(self) -> bool:
        return bool(self.server and self.thread and self.thread.is_alive() and not self.server.should_exit)

    def start(self, app, ip: str | None = None):
        import uvicorn
        with self.lock:
            if self.running():
                return
            self.fingerprint = ensure_cert(ip)
            if self.hist.get("lan_tls") != "1":
                # phones paired before phone view was encrypted sent their cookie in the clear: they log in again once
                self.hist.put("lan_tokens", "{}")
                self.hist.put("lan_tls", "1")
            # lifespan off: the background jobs already run in the main server
            cfg = uvicorn.Config(app, host="0.0.0.0", port=LAN_PORT, lifespan="off", log_level="warning", access_log=False,
                                 ssl_certfile=str(TLS_CERT), ssl_keyfile=str(TLS_KEY))
            self.server = uvicorn.Server(cfg)
            self.thread = threading.Thread(target=self.server.run, daemon=True, name="phone-view")
            self.thread.start()

    def stop(self):
        with self.lock:
            srv, th = self.server, self.thread
            if srv:
                srv.should_exit = True
            self.server, self.thread = None, None
        if th and th.is_alive() and th is not threading.current_thread():
            th.join(timeout=3)

    def watch(self, app, gateway_mac, local_ip=lambda: None):
        """Keep the listener open only while enabled AND on the router it was enabled on."""
        while True:
            try:
                if not self.enabled():
                    self.paused = None
                    if self.server:
                        self.stop()
                else:
                    want, now_mac = self.hist.get("lan_gw_mac"), gateway_mac()
                    if want and now_mac and now_mac != want:
                        self.paused = "This PC is on a different network, so phone view is closed until you're home."
                        self.stop()
                    elif now_mac:
                        self.paused = None
                        self.start(app, local_ip())
            except Exception as e:
                print("phone view watch error:", e)
            time.sleep(20)

    def status(self, ip: str | None) -> dict:
        return {"enabled": self.enabled(), "running": self.running(), "paused": self.paused, "port": LAN_PORT,
                "url": f"https://{ip}:{LAN_PORT}/m" if ip else None, "pin": self.pin() if self.enabled() else None,
                "phones": len(self._tokens()), "fingerprint": self.fingerprint if self.running() else None,
                "wrong_pins_hour": len([1 for t, _ in self.wrong if time.time() - t < 3600])}
