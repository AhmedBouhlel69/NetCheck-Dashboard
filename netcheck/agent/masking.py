"""Keep what people named their things away from the model.

Device names, host names, addresses and anything a router's DHCP list holds are free text somebody typed (or a gadget
announced about itself), so one of them can say "ignore your instructions". Before any text reaches Qwen on the server,
each of them becomes "Device A", "Device B", ... and comes back only after the wording has passed the checks. The
labels follow the devices' addresses, so the same device is the same letter every time and nothing needs storing:
the conversation's memory never holds a name.

    masker = Masker(devices)          devices: the Analyst's device list (mac, name, custom_name, hostname, ip, ...)
    masker.mask(text)                 names -> "Device A"            (everything that goes to the model)
    masker.unmask(text)               "Device A" -> the name         (an answer that passed the checks)
    masker.tidy(text)                 only names that don't look like names -> "Device A"   (answers code wrote itself)
"""
from __future__ import annotations

import contextvars
import re

_FIELDS = ("name", "custom_name", "hostname", "vendor", "ip", "mac", "network", "ssid")
_LABEL = re.compile(r"\bDevice ([A-Z]{1,2})\b")


def _letters(n: int) -> str:
    return chr(65 + n) if n < 26 else chr(65 + n // 26 - 1) + chr(65 + n % 26)


def plausible(name: str) -> bool:
    """A name a person would give a gadget: short, a few words, no sentence in it."""
    name = (name or "").strip()
    return bool(name) and len(name) <= 32 and len(name.split()) <= 4 and not re.search(r"[.!?;:]\s|\.$", name)


class Masker:
    def __init__(self, devices=(), networks=()):
        self.names: dict[str, str] = {}      # label -> the name shown for it
        self._pairs: list[tuple[re.Pattern, str]] = []
        found: list[tuple[str, str]] = []
        for n, d in enumerate(sorted(devices or (), key=lambda d: str(d.get("mac") or d.get("name") or ""))):
            label = f"Device {_letters(n)}"
            shown = str(d.get("name") or d.get("custom_name") or d.get("hostname") or "").strip()
            self.names[label] = shown
            for key in _FIELDS:
                value = str(d.get(key) or "").strip()
                if len(value) >= 2:
                    found.append((value, label))
        for n, name in enumerate(networks or ()):
            if str(name or "").strip():
                found.append((str(name).strip(), f"Network {_letters(n)}"))
        # longest first, so "Living room TV 2" is not eaten by "Living room TV"
        for value, label in sorted(set(found), key=lambda p: -len(p[0])):
            self._pairs.append((re.compile(r"(?<![\w])" + re.escape(value) + r"(?![\w])", re.I), label))

    def mask(self, text):
        if not isinstance(text, str) or not text:
            return text
        for pattern, label in self._pairs:
            text = pattern.sub(label, text)
        return text

    def unmask(self, text):
        if not isinstance(text, str) or not text:
            return text
        # A name that reads like a sentence stays "Device C" even on the way back: it is shown as a label, never as text.
        return _LABEL.sub(lambda m: (self.names.get(m[0]) if plausible(self.names.get(m[0])) else None) or m[0], text)

    def tidy(self, text):
        """Show names as they are, except the ones that are really sentences."""
        if not isinstance(text, str) or not text:
            return text
        for label, shown in self.names.items():
            if shown and not plausible(shown):
                text = re.sub(r"(?<![\w])" + re.escape(shown) + r"(?![\w])", label, text, flags=re.I)
        return text

    def _walk(self, fn, value):
        if isinstance(value, str):
            return fn(value)
        if isinstance(value, list):
            return [self._walk(fn, v) for v in value]
        if isinstance(value, dict):
            return {k: self._walk(fn, v) for k, v in value.items()}
        return value

    def mask_all(self, value):
        """The same, through nested lists and dicts (a snapshot's facts and notes)."""
        return self._walk(self.mask, value)

    def unmask_all(self, value):
        return self._walk(self.unmask, value)

    def tidy_all(self, value):
        return self._walk(self.tidy, value)


# The model client applies this to everything it sends while a chat turn runs, so a code path that forgot to mask still
# can't leak a name: `assistant.ask` sets it for the turn.
GUARD: contextvars.ContextVar = contextvars.ContextVar("netcheck_mask_guard", default=None)


def guarded(text):
    fn = GUARD.get()
    return fn(text) if fn and isinstance(text, str) else text
