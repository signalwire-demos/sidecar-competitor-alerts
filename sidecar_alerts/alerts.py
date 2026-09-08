"""Where a competitor mention goes once it has been found.

Two paths reach this sink and they can both fire for the same mention:

  swaig  the sidecar's own LLM decided a competitor was named and called
         the flag_competitor tool
  local  our deterministic detector matched the same name in the
         transcription event stream

Keeping both is the point. The LLM path is what the product does; the local
path is a check on it that runs offline and in tests. Duplicate suppression
collapses them so a human sees one alert, while `sources` records which paths
agreed.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Callable

logger = logging.getLogger(__name__)

# Two reports of the same competitor within this window are one mention.
DEDUPE_SECONDS = 8.0


@dataclass
class Alert:
    name: str
    matched: str
    leg: str
    at: float
    sources: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "name": self.name,
            "matched": self.matched,
            "leg": self.leg,
            "at": self.at,
            "sources": list(self.sources),
        }


class AlertSink:
    """Collects alerts, collapses duplicates, optionally forwards them."""

    def __init__(
        self,
        webhook_url: str | None = None,
        transport: Callable[[str, dict], None] | None = None,
        dedupe_seconds: float = DEDUPE_SECONDS,
    ):
        self.webhook_url = webhook_url
        self.dedupe_seconds = dedupe_seconds
        self._transport = transport or self._post
        self.alerts: list[Alert] = []

    def record(self, *, name: str, matched: str, leg: str, at: float, source: str) -> Alert:
        """Add a mention. Returns the alert it belongs to, new or existing."""
        existing = self._recent(name, at)
        if existing is not None:
            if source not in existing.sources:
                existing.sources.append(source)
            return existing

        alert = Alert(name=name, matched=matched, leg=leg, at=at, sources=[source])
        self.alerts.append(alert)
        logger.info("competitor mentioned: %s (%s)", name, source)
        if self.webhook_url:
            self._forward(alert)
        return alert

    def _recent(self, name: str, at: float) -> Alert | None:
        for alert in reversed(self.alerts):
            if alert.name == name and abs(at - alert.at) <= self.dedupe_seconds:
                return alert
        return None

    def _forward(self, alert: Alert) -> None:
        try:
            self._transport(self.webhook_url, alert.as_dict())
        except Exception as exc:  # a dead endpoint must not end the call
            logger.warning("alert forward failed: %s", exc)

    @staticmethod
    def _post(url: str, payload: dict) -> None:
        import requests

        requests.post(url, json=payload, timeout=5)

    def as_json(self) -> str:
        return json.dumps([a.as_dict() for a in self.alerts], indent=2)
