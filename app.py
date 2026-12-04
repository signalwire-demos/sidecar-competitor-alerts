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
from urllib.parse import quote

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, PlainTextResponse
from signalwire.core.swml_service import SWMLService

import config
from sidecar_alerts import AlertSink, CompetitorDetector, Timeline, landing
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

        self._build_document()
        self._register_tools()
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

    def _on_flag(self, args, raw):
        name = (args or {}).get("competitor", "")
        at = float((raw or {}).get("ts") or 0.0)
        canonical = self._canonical(name)
        if canonical is None:
            # The model named something not on the list. Do not invent an alert.
            return {"response": f"{name} is not on the competitor list. Ignored."}

        self.sink.record(
            name=canonical, matched=name, leg="remote-caller", at=at, source="swaig"
        )
        return {"response": f"Logged {canonical}."}

    def _canonical(self, spoken: str) -> str | None:
        spoken = (spoken or "").strip().lower()
        for name in self.competitors:
            if name.lower() == spoken:
                return name
        return None

    # ── The transcription path in ────────────────────────────────────

    def on_sidecar_event(self, body, headers=None):
        """Sidecar lifecycle and transcription events arrive here as JSON.

        SWMLService calls routing callbacks as (body, headers). Getting that
        order backwards hands the headers in as the event, and every real
        event is silently dropped.
        """
        body = body or {}
        logger.info("sidecar raw event: %s", json.dumps(body, default=str)[:6000])
        if body.get("type") != "transcription":
            logger.info("sidecar event: %s", body.get("type", "<unknown>"))
            return

        text = body.get("text", "")
        if not text:
            return

        leg = body.get("direction") or body.get("role") or "remote-caller"
        ts = float(body.get("ts") or 0.0)
        utterance_id = str(body.get("utterance_id") or body.get("id") or "u")
        is_final = bool(body.get("final", body.get("is_final", False)))

        self.timeline.add_fragment(leg=leg, text=text, ts=ts, utterance_id=utterance_id)

        for mention in self.detector.feed(
            leg=leg, text=text, ts=ts, utterance_id=utterance_id, is_final=is_final
        ):
            self.sink.record(
                name=mention.name,
                matched=mention.matched,
                leg=mention.leg,
                at=mention.at,
                source="local",
            )
            self.timeline.add_alert(
                leg=mention.leg,
                name=mention.name,
                ts=mention.at,
                utterance_id=mention.utterance_id,
            )
        return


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
    service.on_sidecar_event({
        "type": "transcription",
        "text": text,
        "ts": float((body or {}).get("ts") or _next_ts()),
        "utterance_id": str((body or {}).get("utterance_id") or "sim"),
        "final": bool((body or {}).get("final", False)),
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
