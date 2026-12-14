"""Phone view: NetCheck on your phone over the home Wi-Fi, behind a PIN.

Safety model:
- Off by default. The main server only listens on 127.0.0.1; phone view adds a second listener on port 8766.
- That listener runs only while this PC is connected to the router it was enabled on (checked by the gateway's
  hardware address), so it closes on any other network, even if Windows calls both "Public".
- Windows' firewall rule (added with your approval at the admin prompt) only allows devices on the local subnet.
- Every phone needs the 6-digit PIN once; it gets a 30-day cookie. 5 wrong PINs lock that device out for 10 minutes.
- Phones can look at everything and run the connection check. Anything that changes settings, the router or
  Windows (Optimize, router login, notifications, data plan, renaming...) only works on the PC itself.
"""
import hashlib
import hmac
import json
import secrets
import threading
import time

LAN_PORT = 8766
RULE_NAME = "NetCheck-PhoneView"
TOKEN_DAYS = 30
LOCAL_HOSTS = {"127.0.0.1", "::1"}
# what a logged-in phone may do besides GET
PHONE_POSTS = {"/api/test", "/api/lan/logout", "/api/analyst/ask"}
PHONE_GET_BLOCKED = ("/api/router/raw", "/api/app", "/api/lan/status", "/api/agent/narrator")


def _h(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Lan:
    def __init__(self, hist):
        self.hist = hist
        self.lock = threading.Lock()
        self.server = None
        self.thread = None
        self.paused = None          # why the listener is closed while enabled
        self.fails: dict[str, list[float]] = {}
        self.locked_until: dict[str, float] = {}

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
        with self.lock:
            if self.locked_until.get(ip, 0) > now or self.locked_until.get("*", 0) > now:
                left = max(self.locked_until.get(ip, 0), self.locked_until.get("*", 0)) - now
                return None, f"Too many wrong PINs. Try again in {int(left // 60) + 1} min."
            if hmac.compare_digest(str(pin).strip(), self.pin()):
                self.fails.pop(ip, None)
                token = secrets.token_hex(32)
                t = self._tokens()
                t[_h(token)] = now + TOKEN_DAYS * 86400
                self.hist.put("lan_tokens", json.dumps(t))
                return token, None
            f = [x for x in self.fails.get(ip, []) if now - x < 600] + [now]
            self.fails[ip] = f
            if len(f) >= 5:
                self.locked_until[ip] = now + 600
            if sum(len([x for x in v if now - x < 600]) for v in self.fails.values()) >= 30:
                self.locked_until["*"] = now + 600  # someone is cycling devices/addresses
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

    def start(self, app):
        import uvicorn
        with self.lock:
            if self.running():
                return
            # lifespan off: the background jobs already run in the main server
            cfg = uvicorn.Config(app, host="0.0.0.0", port=LAN_PORT, lifespan="off", log_level="warning", access_log=False)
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

    def watch(self, app, gateway_mac):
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
                        self.start(app)
            except Exception as e:
                print("phone view watch error:", e)
            time.sleep(20)

    def status(self, ip: str | None) -> dict:
        return {"enabled": self.enabled(), "running": self.running(), "paused": self.paused, "port": LAN_PORT,
                "url": f"http://{ip}:{LAN_PORT}/m" if ip else None, "pin": self.pin() if self.enabled() else None,
                "phones": len(self._tokens())}
