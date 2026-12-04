"""The live path: real sidecar event shapes in, live events out."""

import asyncio
import json
import os
import time

import pytest

os.environ.setdefault("PUBLIC_URL", "https://demo.example.com")

from app import CompetitorSidecar  # noqa: E402
from sidecar_alerts.live import LiveHub, mask_number, sse_stream  # noqa: E402

CALL = {"call_id": "c-1"}
CHANNEL = {"caller_id_number": "+15551234567"}


def utterance(role, content, uid):
    # The shape a real call delivers, captured from the platform.
    return {
        "call_info": CALL,
        "channel_data": CHANNEL,
        "confidence": 0.99,
        "utterance": {"role": role, "content": content, "utterance_id": uid,
                      "timestamp": int(time.time() * 1_000_000), "confidence": 0.99},
    }


def loop_event(**ev):
    return {"call_info": CALL, "sidecar_event": ev}


@pytest.fixture
def service():
    return CompetitorSidecar(public_url="https://demo.example.com")


def kinds(service):
    call = service.live.snapshot()["calls"][-1]
    return [e["kind"] for e in call["events"]]


def test_verb_lists_flag_competitor_for_the_sidecar_llm(service):
    """Without an explicit functions list the LLM is offered only sidecar_skip."""
    fns = service.sidecar_config()["SWAIG"]["functions"]
    flag = next(f for f in fns if f["function"] == "flag_competitor")
    assert flag["parameters"]["type"] == "object"
    assert "competitor" in flag["parameters"]["properties"]


def test_routing_callback_takes_body_first(service):
    """The SDK calls (body, headers). Reversed, every real event is dropped."""
    service.on_sidecar_event(utterance("remote-caller", "we run Acme Cloud today", "u1"),
                             {"user-agent": "x"})
    assert [a.name for a in service.sink.alerts] == ["Acme Cloud"]


def test_utterances_become_live_transcript(service):
    service.on_sidecar_event(utterance("local-caller", "What do you use today?", "u1"))
    service.on_sidecar_event(utterance("remote-caller", "Hi.", "u2"))
    call = service.live.snapshot()["calls"][-1]
    assert call["caller"] == "•••• 4567"
    lines = [(e["role"], e["text"]) for e in call["events"] if e["kind"] == "utterance"]
    assert lines == [("local-caller", "What do you use today?"), ("remote-caller", "Hi.")]


def test_rep_naming_a_competitor_is_not_an_alert(service):
    service.on_sidecar_event(utterance("local-caller", "How do you like Acme Cloud?", "u1"))
    assert service.sink.alerts == []


def test_loop_events_become_thinking_and_decisions(service):
    service.on_sidecar_event(loop_event(type="start", model="gpt-4o-mini", tools=["sidecar_skip"]))
    service.on_sidecar_event(loop_event(type="request", tick_id="1"))
    service.on_sidecar_event(loop_event(type="skip", reason="customer just greeted", tick_id="1"))
    service.on_sidecar_event(loop_event(type="tool_call", name="flag_competitor",
                                        arguments='{"competitor":"Northwind"}', tick_id="2"))
    service.on_sidecar_event(loop_event(type="stop", stop_reason="transcribe_close"))
    assert kinds(service) == ["call_started", "sidecar_attached", "thinking",
                              "decision", "decision", "call_ended"]
    tool = [e for e in service.live.snapshot()["calls"][-1]["events"]
            if e["kind"] == "decision" and e["action"] == "tool"][0]
    assert tool["arguments"] == {"competitor": "Northwind"}


def test_summary_event(service):
    service.on_sidecar_event(utterance("remote-caller", "Hi.", "u1"))
    service.on_sidecar_event({"call_info": CALL, "conversation_summary": "They use Acme.",
                              "metrics": {"customer_turns": 6}})
    ev = service.live.snapshot()["calls"][-1]["events"][-1]
    assert ev["kind"] == "summary" and ev["metrics"]["customer_turns"] == 6


def test_swaig_flag_and_keyword_match_are_one_alert(service):
    service.on_sidecar_event(utterance("remote-caller", "we also look at Northwind", "u1"))
    service._on_flag({"competitor": "northwind"}, {"call_id": "c-1"})
    assert len(service.sink.alerts) == 1
    assert sorted(service.sink.alerts[0].sources) == ["local", "swaig"]
    alerts = [e for e in service.live.snapshot()["calls"][-1]["events"] if e["kind"] == "alert"]
    assert [a["new"] for a in alerts] == [True, False]


def test_mask_number():
    assert mask_number("+15551234567") == "•••• 4567"
    assert mask_number("") == "unknown caller"


def test_hub_keeps_only_recent_calls():
    hub = LiveHub(keep_calls=2)
    for i in range(3):
        hub.publish("call_started", f"c{i}")
    assert [c["call_id"] for c in hub.snapshot()["calls"]] == ["c1", "c2"]


def test_stream_sends_snapshot_then_events():
    async def run():
        hub = LiveHub()
        hub.publish("call_started", "c1", caller="•••• 1111")
        gen = sse_stream(hub, keepalive=0.05)
        first = await gen.__anext__()
        assert first.startswith("event: snapshot")
        assert json.loads(first.split("data: ", 1)[1])["calls"][0]["caller"] == "•••• 1111"
        hub.publish("utterance", "c1", role="remote-caller", text="hello")
        nxt = await gen.__anext__()
        assert json.loads(nxt[len("data: "):])["text"] == "hello"
        assert (await gen.__anext__()).startswith(": keepalive")
        await gen.aclose()
        assert hub.subscriber_count == 0

    asyncio.run(run())


def test_simulate_shows_up_live():
    from fastapi.testclient import TestClient

    from app import app, service

    TestClient(app).post("/simulate", json={"text": "we run Contoso Voice", "final": True})
    sim = [c for c in service.live.snapshot()["calls"] if c["call_id"] == "simulated"][0]
    assert sim["simulated"] is True
    assert any(e["kind"] == "alert" and e["name"] == "Contoso Voice" for e in sim["events"])


def test_live_routes_exist():
    from fastapi.testclient import TestClient

    from app import app

    assert TestClient(app).get("/live/state").json()["calls"] is not None


def test_caller_filled_in_when_start_event_had_none(service):
    service.on_sidecar_event(loop_event(type="start", model="m", tools=[]))
    assert service.live.snapshot()["calls"][-1]["caller"] == "unknown caller"
    service.on_sidecar_event(utterance("local-caller", "Hi there.", "u1"))
    assert service.live.snapshot()["calls"][-1]["caller"] == "•••• 4567"


def test_call_ends_once(service):
    service.on_sidecar_event(loop_event(type="stop", stop_reason="transcribe_close"))
    service.on_sidecar_event(loop_event(type="final", summary="done", stop_reason="transcribe_close"))
    assert kinds(service).count("call_ended") == 1


def test_run_together_summaries_keep_the_first():
    from app import _first_summary

    assert _first_summary("Ended politely.The team has 50.") == "Ended politely."
    assert _first_summary("One. Two.") == "One. Two."


def test_ai_model_reaches_sidecar_and_rep(monkeypatch):
    import config
    from sidecar_alerts.rep import SalesRep

    monkeypatch.setattr(config, "AI_MODEL", "gpt-6-luna")
    assert CompetitorSidecar(public_url="https://x.example.com").sidecar_config()["model"] == "gpt-6-luna"
    doc = json.loads(SalesRep()._render_swml())
    ai = next(v["ai"] for v in doc["sections"]["main"] if "ai" in v)
    assert ai["params"]["ai_model"] == "gpt-6-luna"


def test_no_model_key_when_unset(monkeypatch):
    import config

    monkeypatch.setattr(config, "AI_MODEL", "")
    assert "model" not in CompetitorSidecar(public_url="https://x.example.com").sidecar_config()
