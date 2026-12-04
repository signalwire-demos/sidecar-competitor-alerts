"""Live fan-out: what is happening on calls, pushed to every open page.

The sidecar reports over HTTP, one POST per event. This module turns those
into a small, stable vocabulary the browser understands and pushes each one to
every connected page over Server-Sent Events:

  call_started   a call began (caller number masked to its last four digits)
  utterance      a line of speech: who said it, what, how confidently
  thinking       the sidecar's LLM was asked to consider the latest turn
  decision       what it decided: skip (with its reason) or a tool call
  alert          a competitor mention, new or confirmed by a second path
  summary        the end-of-call summary and metrics
  call_ended     the call is over

A page that connects mid-call gets a snapshot first (the recent calls and
their events), then the live stream, so a reload loses nothing.

Everything is in memory and the service runs one worker. That is the right
size for a demo; a restart clears the history.
"""

from __future__ import annotations

import asyncio
import json
import threading
import time
from collections import OrderedDict
from typing import Any

KEEP_CALLS = 6
MAX_EVENTS_PER_CALL = 400
# A call with no events for this long is shown as ended even if its stop
# event never arrived.
STALE_SECONDS = 180


def mask_number(number: str | None) -> str:
    """'+15551234567' -> '•••• 4567'. Visitors see each other's calls."""
    digits = "".join(ch for ch in (number or "") if ch.isdigit())
    return f"•••• {digits[-4:]}" if len(digits) >= 4 else "unknown caller"


class LiveHub:
    def __init__(self, keep_calls: int = KEEP_CALLS):
        self.keep_calls = keep_calls
        self._calls: "OrderedDict[str, dict]" = OrderedDict()
        self._subscribers: set[tuple[asyncio.AbstractEventLoop, asyncio.Queue]] = set()
        self._lock = threading.Lock()
        self._seq = 0

    # ── recording ────────────────────────────────────────────────────

    def publish(self, kind: str, call_id: str, **data: Any) -> dict:
        """Record one event against a call and push it to every page."""
        call_id = call_id or "unknown"
        with self._lock:
            self._seq += 1
            now = time.time()
            call = self._calls.get(call_id)
            if call is None:
                call = {
                    "call_id": call_id,
                    "caller": data.get("caller") or "",
                    "simulated": bool(data.get("simulated")),
                    "started_at": now,
                    "ended_at": None,
                    "last_at": now,
                    "events": [],
                }
                self._calls[call_id] = call
                while len(self._calls) > self.keep_calls:
                    self._calls.popitem(last=False)
            if kind == "call_started" and data.get("caller"):
                call["caller"] = data["caller"]
            if kind == "call_ended" and not call["ended_at"]:
                call["ended_at"] = now
            call["last_at"] = now

            event = {"seq": self._seq, "kind": kind, "call_id": call_id, "at": now, **data}
            call["events"].append(event)
            if len(call["events"]) > MAX_EVENTS_PER_CALL:
                del call["events"][: len(call["events"]) - MAX_EVENTS_PER_CALL]
            subscribers = list(self._subscribers)

        payload = json.dumps(event, default=str)
        for loop, queue in subscribers:
            try:
                loop.call_soon_threadsafe(queue.put_nowait, payload)
            except RuntimeError:
                # Loop closed: the page went away. unsubscribe() will tidy up.
                pass
        return event

    def has_call(self, call_id: str) -> bool:
        with self._lock:
            return call_id in self._calls

    def caller_of(self, call_id: str) -> str:
        with self._lock:
            call = self._calls.get(call_id)
            return call["caller"] if call else ""

    def is_ended(self, call_id: str) -> bool:
        with self._lock:
            call = self._calls.get(call_id)
            return bool(call and call["ended_at"])

    # ── reading ──────────────────────────────────────────────────────

    def snapshot(self) -> dict:
        now = time.time()
        with self._lock:
            calls = []
            for call in self._calls.values():
                ended = call["ended_at"] or (
                    call["last_at"] if now - call["last_at"] > STALE_SECONDS else None
                )
                calls.append({
                    "call_id": call["call_id"],
                    "caller": call["caller"],
                    "simulated": call["simulated"],
                    "started_at": call["started_at"],
                    "ended_at": ended,
                    "live": ended is None,
                    "events": list(call["events"]),
                })
            return {"seq": self._seq, "now": now, "calls": calls}

    # ── subscribers ──────────────────────────────────────────────────

    def subscribe(self) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=1000)
        with self._lock:
            self._subscribers.add((asyncio.get_running_loop(), queue))
        return queue

    def unsubscribe(self, queue: asyncio.Queue) -> None:
        with self._lock:
            self._subscribers = {s for s in self._subscribers if s[1] is not queue}

    @property
    def subscriber_count(self) -> int:
        with self._lock:
            return len(self._subscribers)


async def sse_stream(hub: LiveHub, keepalive: float = 15.0):
    """The body of GET /live/stream: a snapshot, then events as they happen."""
    queue = hub.subscribe()
    try:
        yield f"event: snapshot\ndata: {json.dumps(hub.snapshot(), default=str)}\n\n"
        while True:
            try:
                payload = await asyncio.wait_for(queue.get(), timeout=keepalive)
            except asyncio.TimeoutError:
                # A comment line. Keeps proxies from closing an idle stream.
                yield ": keepalive\n\n"
                continue
            yield f"data: {payload}\n\n"
    finally:
        hub.unsubscribe(queue)
