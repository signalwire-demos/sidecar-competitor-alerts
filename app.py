#!/usr/bin/env python3
"""Competitor alerts from a live call, using the ai_sidecar SWML verb.

ai_sidecar attaches an AI listener to a call that is already in progress. It
does not own the call and it never speaks into it: everything it notices leaves
over HTTP, to the routes below. That is the whole shape of the feature, and it
is why the host here is SWMLService rather than AgentBase.

Two routes:

    POST /sidecar/swaig    the sidecar's LLM calls flag_competitor
    POST /sidecar/events   lifecycle and transcription events

Run:
    python app.py
"""

import json
import logging
import os
import re
import time
from urllib.parse import quote

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, StreamingResponse
from signalwire.core.swml_service import SWMLService

import config
from sidecar_alerts import AlertSink, CompetitorDetector, Timeline, landing
from sidecar_alerts.live import LiveHub, mask_number, sse_stream
from sidecar_alerts.rep import SalesRep

load_dotenv()
logging.basicConfig(level=logging.INFO, force=True)
logger = logging.getLogger(__name__)


class CompetitorSidecar(SWMLService):
    """Listens to a live call and reports competitor mentions out of band."""

    def __init__(self, public_url=None, host=None, port=None):
        super().__init__(
            name="competitor-alerts",
            route="/sidecar",
            host=host or config.HOST,
            port=port or config.PORT,
        )
        self.public_url = (public_url or os.environ.get("PUBLIC_URL", "")).rstrip("/")
        self.competitors = config.load_competitors()
        self.demo_number = config.DEMO_NUMBER

        self.detector = CompetitorDetector(self.competitors)
        self.sink = AlertSink(webhook_url=config.ALERT_WEBHOOK_URL)
        self.timeline = Timeline()
        self.live = LiveHub()

        self._register_tools()
        self._build_document()
        self.register_routing_callback(self.on_sidecar_event, path="/events")

    # ── SWML ─────────────────────────────────────────────────────────

    def _build_document(self):
        self.add_verb("answer", {})
        self.add_verb_to_section("main", "ai_sidecar", self.sidecar_config(with_auth=True))
        # ai_sidecar attaches and returns; it does not hold the call. Without a
        # second party there is no conversation to hear, and the hangup below
        # ends the call (and the sidecar with it) at once.
        if config.TO_NUMBER:
            connect = {"to": config.TO_NUMBER, "answer_on_bridge": True}
            if config.FROM_NUMBER:
                connect["from"] = config.FROM_NUMBER
            self.add_verb("connect", connect)
        self.add_verb("hangup", {})

    def _webhook_base(self, with_auth: bool) -> str:
        """PUBLIC_URL, with the basic-auth pair embedded when asked.

        The platform calls /sidecar/events and /sidecar/swaig, and both sit
        behind the service's basic auth. The only way to hand it credentials is
        in the URL. Public views (/config, the landing page) get the bare URL.
        """
        if not with_auth:
            return self.public_url
        user, password = self.get_basic_auth_credentials()
        scheme, sep, rest = self.public_url.partition("://")
        return f"{scheme}{sep}{quote(user, safe='')}:{quote(password, safe='')}@{rest}"

    def sidecar_config(self, with_auth: bool = False) -> dict:
        """The ai_sidecar verb. Kept separate so tests can assert on it.

        with_auth=False (the default) is the public view, with no credentials
        in the URLs. The document the platform fetches uses with_auth=True.
        """
        base = self._webhook_base(with_auth)
        names = ", ".join(self.competitors)
        return {
            "prompt": (
                "You are listening to a live sales call. You never speak. "
                "Whenever the customer names one of these competitors, call "
                f"flag_competitor once with the name: {names}. "
                "Do not call it for any other company."
            ),
            "lang": "en-US",
            **({"model": config.AI_MODEL} if config.AI_MODEL else {}),
            # Hear both sides, but treat the remote party as the customer.
            # Listening to only one leg is the fastest way to get half a
            # conversation and wonder why nothing fires.
            "direction": ["remote-caller", "local-caller"],
            "customer_role": "remote-caller",
            # Recognition hints. Competitor names are exactly the words a
            # general model is most likely to mangle.
            "hints": list(self.competitors),
            # Stream events while the call is live, not just at the end.
            "params": {
                "live_events": True,
                "verbose_utterances": True,
                "ai_summary": True,
                "final_summary": True,
            },
            "url": f"{base}/sidecar/events",
            "SWAIG": {
                # The functions have to be listed. With only defaults the
                # sidecar's LLM is offered nothing but its built-in
                # sidecar_skip, and it "skips" every competitor it hears.
                "functions": self._function_specs(),
                "defaults": {"web_hook_url": f"{base}/sidecar/swaig"}
            },
        }

    # ── The LLM's path in ────────────────────────────────────────────

    def _register_tools(self):
        self.define_tool(
            name="flag_competitor",
            description=(
                "Report that the customer named a competitor. Call this as soon "
                "as you hear the name, without waiting for the sentence to end."
            ),
            parameters={
                "competitor": {
                    "type": "string",
                    "description": "The competitor name exactly as heard.",
                }
            },
            handler=self._on_flag,
            secure=False,
        )

    def _function_specs(self) -> list[dict]:
        specs = []
        for fn in self._tool_registry.get_all_functions().values():
            props = fn.parameters or {}
            if "properties" not in props:
                props = {"type": "object", "properties": props, "required": list(props)}
            specs.append({"function": fn.name, "description": fn.description, "parameters": props})
        return specs

    def _on_flag(self, args, raw):
        name = (args or {}).get("competitor", "")
        raw = raw or {}
        at = float(raw.get("ts") or time.time())
        canonical = self._canonical(name)
        if canonical is None:
            # The model named something not on the list. Do not invent an alert.
            return {"response": f"{name} is not on the competitor list. Ignored."}

        self._record_alert(
            call_id=str(raw.get("call_id") or "unknown"),
            name=canonical, matched=name, leg="remote-caller", at=at, source="swaig",
        )
        return {"response": f"Logged {canonical}."}

    def _record_alert(self, *, call_id, name, matched, leg, at, source, quote=""):
        """Record in the sink, and tell the live pages: new, or newly confirmed."""
        before = len(self.sink.alerts)
        alert = self.sink.record(name=name, matched=matched, leg=leg, at=at, source=source)
        is_new = len(self.sink.alerts) > before
        self.live.publish(
            "alert", call_id, name=alert.name, matched=alert.matched,
            sources=list(alert.sources), new=is_new, via=source, quote=quote,
        )
        return alert

    def _canonical(self, spoken: str) -> str | None:
        spoken = (spoken or "").strip().lower()
        for name in self.competitors:
            if name.lower() == spoken:
                return name
        return None

    # ── The transcription path in ────────────────────────────────────

    def on_sidecar_event(self, body, headers=None):
        """Everything the sidecar POSTs to /sidecar/events arrives here.

        SWMLService calls routing callbacks as (body, headers). Getting that
        order backwards hands the headers in as the event, and every real
        event is silently dropped.

        Three shapes arrive on a real call:
          {"call_info", "sidecar_event": {"type": ...}}   the sidecar's LLM loop
          {"call_info", "utterance": {...}}               one line of speech
          {"call_info", "conversation_summary", ...}      the end-of-call summary
        The flat {"type": "transcription"} shape is kept for /simulate and tests.
        """
        body = body or {}
        if os.environ.get("SIDECAR_DEBUG_RAW"):
            logger.info("sidecar raw event: %s", json.dumps(body, default=str)[:6000])

        call_info = body.get("call_info") or {}
        call_id = str(call_info.get("call_id") or body.get("call_id") or "unknown")

        if isinstance(body.get("utterance"), dict):
            self._on_utterance(call_id, body)
        elif isinstance(body.get("sidecar_event"), dict):
            self._on_loop_event(call_id, body)
        elif body.get("conversation_summary") is not None:
            self.live.publish(
                "summary", call_id,
                summary=_first_summary(body.get("conversation_summary") or ""),
                metrics=body.get("metrics") or {},
            )
        elif body.get("type") == "transcription":
            self._on_transcription(call_id, body)
        else:
            logger.info("sidecar event: %s", body.get("type", "<unknown>"))
        return None

    def _ensure_call(self, call_id: str, body: dict) -> None:
        channel = body.get("channel_data") or {}
        if self.live.has_call(call_id):
            # The sidecar's start event carries no channel_data; utterances do.
            # Fill the caller in the first time it shows up.
            number = channel.get("caller_id_number")
            if number and self.live.caller_of(call_id) in ("", "unknown caller"):
                self.live.publish("call_started", call_id, caller=mask_number(number))
            return
        simulated = call_id == "simulated"
        self.live.publish(
            "call_started", call_id,
            caller="simulated" if simulated else mask_number(channel.get("caller_id_number")),
            simulated=simulated,
        )

    def _on_utterance(self, call_id: str, body: dict) -> None:
        self._ensure_call(call_id, body)
        u = body["utterance"]
        text = (u.get("content") or "").strip()
        if not text:
            return
        role = u.get("role") or "remote-caller"
        ts = float(u.get("timestamp") or 0) / 1_000_000 or time.time()
        utterance_id = str(u.get("utterance_id") or f"{call_id}-{ts}")
        self.live.publish(
            "utterance", call_id, role=role, text=text,
            confidence=u.get("confidence", body.get("confidence")),
            utterance_id=utterance_id,
        )
        self.timeline.add_fragment(leg=role, text=text, ts=ts, utterance_id=utterance_id)
        if role == "remote-caller":
            self._detect(call_id, role, text, ts, utterance_id, is_final=True)

    def _on_loop_event(self, call_id: str, body: dict) -> None:
        ev = body["sidecar_event"]
        kind = ev.get("type")
        if kind == "start":
            self._ensure_call(call_id, body)
            self.live.publish("sidecar_attached", call_id, model=ev.get("model"),
                              tools=ev.get("tools") or [])
        elif kind == "request":
            self.live.publish("thinking", call_id, tick=ev.get("tick_id"))
        elif kind == "skip":
            self.live.publish("decision", call_id, action="skip",
                              reason=ev.get("reason") or "", tick=ev.get("tick_id"))
        elif kind == "tool_call" and ev.get("name") != "sidecar_skip":
            args = ev.get("arguments")
            try:
                args = json.loads(args) if isinstance(args, str) else (args or {})
            except ValueError:
                args = {"raw": args}
            self.live.publish("decision", call_id, action="tool", tool=ev.get("name"),
                              arguments=args, tick=ev.get("tick_id"))
        elif kind == "insight":
            self.live.publish("decision", call_id, action="insight",
                              reason=ev.get("raw") or "", tick=ev.get("tick_id"))
        elif kind == "error":
            self.live.publish("decision", call_id, action="error",
                              reason=ev.get("error_reason") or ev.get("detail") or "error")
        elif kind in ("stop", "final"):
            if kind == "final" and ev.get("summary"):
                self.live.publish("sidecar_summary", call_id, summary=ev["summary"])
            # Both stop and final arrive; the call ends once.
            if not self.live.is_ended(call_id):
                self.live.publish("call_ended", call_id, reason=ev.get("stop_reason") or kind)

    def _on_transcription(self, call_id: str, body: dict) -> None:
        text = body.get("text", "")
        if not text:
            return
        leg = body.get("direction") or body.get("role") or "remote-caller"
        ts = float(body.get("ts") or 0.0)
        utterance_id = str(body.get("utterance_id") or body.get("id") or "u")
        is_final = bool(body.get("final", body.get("is_final", False)))
        self.timeline.add_fragment(leg=leg, text=text, ts=ts, utterance_id=utterance_id)
        self._detect(call_id, leg, text, ts, utterance_id, is_final)

    def _detect(self, call_id, leg, text, ts, utterance_id, is_final) -> None:
        for mention in self.detector.feed(
            leg=leg, text=text, ts=ts, utterance_id=utterance_id, is_final=is_final
        ):
            self._record_alert(
                call_id=call_id, name=mention.name, matched=mention.matched,
                leg=mention.leg, at=mention.at, source="local", quote=text,
            )
            self.timeline.add_alert(
                leg=mention.leg, name=mention.name, ts=mention.at,
                utterance_id=mention.utterance_id,
            )


def _first_summary(text: str) -> str:
    """The platform can send two summaries run together ("...politely.The
    support team..."). Keep the first: a sentence end with no space after it
    is where the second begins."""
    m = re.search(r"[.!?](?=[A-Z])", text)
    return text[: m.end()] if m else text


service = CompetitorSidecar()

# SWMLService hands back an APIRouter, so it needs a host app. That host is
# also where /health lives: SWMLService, unlike AgentBase, registers no health
# route of its own, and a platform health check against a missing route fails
# the deploy while the process itself is perfectly happy.
app = FastAPI(title="competitor-alerts")


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
async def index():
    return landing.render(service=service, base_url=service.public_url)


@app.get("/health")
async def health():
    return {"status": "ok", "competitors": len(service.competitors)}


@app.get("/config")
async def config_verb():
    """The ai_sidecar verb this service emits."""
    return service.sidecar_config()


@app.get("/live/stream", include_in_schema=False)
async def live_stream():
    """Server-Sent Events: a snapshot, then every event as it happens."""
    return StreamingResponse(
        sse_stream(service.live),
        media_type="text/event-stream",
        # nginx (Dokku's proxy) buffers responses unless told not to, which
        # turns a live stream into one that arrives all at once at the end.
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/live/state")
async def live_state():
    """The recent calls and their events, as the page would replay them."""
    return service.live.snapshot()


@app.get("/alerts")
async def alerts():
    return {"count": len(service.sink.alerts), "alerts": [a.as_dict() for a in service.sink.alerts]}


@app.get("/timeline", response_class=PlainTextResponse)
async def timeline():
    rendered = service.timeline.render()
    return rendered if service.timeline.fragments else rendered + "\n\n(nothing yet: POST /simulate)"


@app.post("/simulate")
async def simulate(body: dict):
    """Feed a line of speech in, as though the sidecar had heard it.

    The same path a real transcription event takes, so this exercises the
    detector, the sink and the timeline rather than a copy of them.
    """
    text = (body or {}).get("text", "")
    if not text:
        return {"error": "give me some text", "example": {"text": "we run Acme Cloud", "final": True}}

    before = len(service.sink.alerts)
    # The same shape a real call's utterance event has, on a call named
    # "simulated", so the live page shows it exactly as it would a phone call.
    _sim_clock[0] += 1
    service.on_sidecar_event({
        "call_info": {"call_id": "simulated"},
        "utterance": {
            "role": (body or {}).get("role") or "remote-caller",
            "content": text[:500],
            "utterance_id": f"sim-{_sim_clock[0]}",
            "timestamp": int(time.time() * 1_000_000),
            "confidence": 1.0,
        },
    })
    new = service.sink.alerts[before:]
    return {
        "heard": text,
        "new_alerts": [a.as_dict() for a in new],
        "total_alerts": len(service.sink.alerts),
    }


_sim_clock = [0.0]


def _next_ts() -> float:
    _sim_clock[0] += 1.0
    return _sim_clock[0]


# Mounted at /sidecar so the paths match the URLs advertised in the verb:
# {PUBLIC_URL}/sidecar/events and {PUBLIC_URL}/sidecar/swaig.
app.include_router(service.as_router(), prefix="/sidecar")

# A scripted prospect, for placing a test call without a human on either end:
# dial the demo number with url={PUBLIC_URL}/sample-caller and this side
# speaks the lines while Sam answers. Behind the same basic auth as /sidecar.
_SAMPLE_LINES = [
    (6000, "Hi. We are a support team of about fifty people."),
    (9000, "Right now we run Acme Cloud for the support desk, and we are also looking at Northwind."),
    (12000, "Mostly the price. Our renewal is in March."),
    (10000, "Thanks, goodbye."),
]


@app.api_route("/sample-caller", methods=["GET", "POST"], include_in_schema=False)
async def sample_caller(request: Request):
    import secrets

    from fastapi.responses import JSONResponse

    user, password = service.get_basic_auth_credentials()
    auth = request.headers.get("authorization", "")
    import base64

    ok = False
    if auth.lower().startswith("basic "):
        try:
            u, _, p = base64.b64decode(auth[6:]).decode().partition(":")
            ok = secrets.compare_digest(u, user) and secrets.compare_digest(p, password)
        except Exception:
            ok = False
    if not ok:
        return JSONResponse({"error": "unauthorized"}, status_code=401,
                            headers={"WWW-Authenticate": "Basic"})
    main = []
    for pause, line in _SAMPLE_LINES:
        main += [{"sleep": pause}, {"play": {"url": "say:" + line}}]
    main += [{"sleep": 2000}, {"hangup": {}}]
    return {"version": "1.0.0", "sections": {"main": main}}


# The AI rep callers are bridged to (TO_NUMBER points at a SignalWire resource
# whose SWML URL is {PUBLIC_URL}/rep/), so the demo works with nobody on call.
rep = SalesRep()
app.include_router(rep.as_router(), prefix="/rep")

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host=config.HOST, port=config.PORT)
