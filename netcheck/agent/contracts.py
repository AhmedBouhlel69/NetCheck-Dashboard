"""Immutable boundaries between measurements, analysis and wording."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

Preference = Literal["concise", "balanced", "detailed"]


@dataclass(frozen=True)
class EvidenceItem:
    metric: str
    value: float
    unit: str
    provenance: str
    timestamp: float | None = None

    def display(self):
        # Keep small positive readings visible instead of rounding them to zero.
        value = f"{self.value:.2f}".rstrip("0").rstrip(".")
        if value == "0" and self.value > 0:
            value = f"{self.value:.6f}".rstrip("0").rstrip(".")
        return value + (" " if self.unit == "ms" else "") + self.unit


@dataclass(frozen=True)
class EvidenceBundle:
    scope: str
    items: tuple[EvidenceItem, ...]
    source: str

    def values(self):
        return {item.metric: item.value for item in self.items}
