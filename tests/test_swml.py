"""The SWML document, checked against the real SDK.

These assert the shape of the ai_sidecar verb we emit. If the platform changes
the verb, this is where it should fail first, loudly, rather than at 3am on a
call.
"""

import os

import pytest

os.environ.setdefault("PUBLIC_URL", "https://demo.example.com")

from app import CompetitorSidecar  # noqa: E402


@pytest.fixture(scope="module")
def service():
    return CompetitorSidecar(public_url="https://demo.example.com")


@pytest.fixture(scope="module")
def sidecar(service):
    return service.sidecar_config()


def test_document_contains_the_sidecar_verb(service):
    doc = service.get_document()
    verbs = doc["sections"]["main"]
    assert any("ai_sidecar" in v for v in verbs)


def test_call_is_answered_before_the_sidecar_attaches(service):
    names = [next(iter(v)) for v in service.get_document()["sections"]["main"]]
    assert names.index("answer") < names.index("ai_sidecar")


def test_listens_to_both_legs(sidecar):
    # One leg is half a conversation, and the documented way to get confused.
    assert sorted(sidecar["direction"]) == ["local-caller", "remote-caller"]


def test_customer_side_is_named(sidecar):
    assert sidecar["customer_role"] == "remote-caller"


def test_competitor_names_are_passed_as_hints(sidecar):
    assert "Acme Cloud" in sidecar["hints"]
    assert "Northwind" in sidecar["hints"]


def test_event_sink_and_swaig_urls_are_absolute(sidecar):
    assert sidecar["url"].startswith("https://demo.example.com")
    assert sidecar["SWAIG"]["defaults"]["web_hook_url"].startswith("https://")


def test_prompt_names_every_competitor(sidecar, service):
    for name in service.competitors:
        assert name in sidecar["prompt"]


def test_prompt_says_it_never_speaks(sidecar):
    assert "never speak" in sidecar["prompt"].lower()


def test_document_renders_as_json(service):
    import json

    assert json.loads(service.render_document())


# ── the tool the sidecar's LLM calls ─────────────────────────────────

def test_flag_competitor_records_a_known_name(service):
    service.sink.alerts.clear()
    service._on_flag({"competitor": "Northwind"}, {"ts": 4.0})
    assert [a.name for a in service.sink.alerts] == ["Northwind"]
    assert service.sink.alerts[0].sources == ["swaig"]


def test_flag_competitor_is_case_insensitive(service):
    service.sink.alerts.clear()
    service._on_flag({"competitor": "northwind"}, {"ts": 4.0})
    assert [a.name for a in service.sink.alerts] == ["Northwind"]


def test_flag_competitor_ignores_a_company_not_on_the_list(service):
    service.sink.alerts.clear()
    reply = service._on_flag({"competitor": "Initech"}, {"ts": 4.0})
    assert service.sink.alerts == []
    assert "not on the competitor list" in reply["response"]


# ── the transcription events ─────────────────────────────────────────

def test_transcription_event_drives_the_detector(service):
    service.sink.alerts.clear()
    service.on_sidecar_event(None, {
        "type": "transcription",
        "text": "we evaluated Northwind",
        "ts": 7.0,
        "utterance_id": "t1",
        "final": True,
    })
    assert [a.name for a in service.sink.alerts] == ["Northwind"]
    assert service.sink.alerts[0].sources == ["local"]


def test_non_transcription_events_are_ignored(service):
    service.sink.alerts.clear()
    service.on_sidecar_event(None, {"type": "call_started"})
    assert service.sink.alerts == []


def test_empty_event_body_is_survivable(service):
    service.on_sidecar_event(None, None)
    service.on_sidecar_event(None, {})


# ── the host app ─────────────────────────────────────────────────────

def test_health_route_exists():
    """Dokku's CHECKS file asks for /health.

    SWMLService registers no health route of its own, so without the host app
    below the container starts happily and the deploy still fails on a 404.
    """
    from fastapi.testclient import TestClient

    from app import app

    response = TestClient(app).get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_sidecar_routes_are_mounted_where_the_verb_points():
    """The verb advertises absolute URLs. The routes have to be there.

    An included router does not expose flat paths, so this asks the app
    instead of reading its route table.
    """
    from fastapi.testclient import TestClient

    from app import app, service

    client = TestClient(app)
    config = service.sidecar_config()

    assert config["url"].endswith("/sidecar/events")
    assert config["SWAIG"]["defaults"]["web_hook_url"].endswith("/sidecar/swaig")

    # Rejection is fine, absence is not.
    assert client.get("/sidecar/").status_code != 404
    assert client.post("/sidecar/events", json={"type": "call_started"}).status_code != 404


# ── the landing page and its testing routes ──────────────────────────

@pytest.fixture(scope="module")
def client():
    from fastapi.testclient import TestClient

    from app import app

    return TestClient(app)


def test_root_is_not_a_404(client):
    """An app whose / returns 404 tells a visitor nothing about whether it works."""
    response = client.get("/")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]


def test_root_lists_every_route_it_documents(client):
    body = client.get("/").text
    for path in ("/health", "/config", "/alerts", "/timeline", "/simulate", "/sidecar/"):
        assert path in body


def test_root_shows_the_live_competitor_list(client):
    from app import service

    body = client.get("/").text
    for name in service.competitors:
        assert name in body


def test_config_route_returns_the_verb(client):
    verb = client.get("/config").json()
    assert verb["customer_role"] == "remote-caller"
    assert "hints" in verb


def test_simulate_produces_an_alert(client):
    response = client.post("/simulate", json={"text": "we run Northwind", "final": True})
    assert response.status_code == 200
    assert [a["name"] for a in response.json()["new_alerts"]] == ["Northwind"]


def test_simulate_without_text_explains_itself(client):
    body = client.post("/simulate", json={}).json()
    assert "example" in body


def test_alerts_route_accumulates(client):
    before = client.get("/alerts").json()["count"]
    client.post("/simulate", json={"text": "and Globex too", "final": True})
    assert client.get("/alerts").json()["count"] == before + 1


def test_timeline_says_so_when_empty():
    # A fresh service, so the timeline has nothing in it yet.
    from fastapi.testclient import TestClient

    from app import CompetitorSidecar

    fresh = CompetitorSidecar(public_url="https://x.example.com")
    from fastapi import FastAPI
    from fastapi.responses import PlainTextResponse

    probe = FastAPI()

    @probe.get("/timeline", response_class=PlainTextResponse)
    async def timeline():
        return fresh.timeline.render()

    assert "TRANSCRIPT" in TestClient(probe).get("/timeline").text


# ── brand ────────────────────────────────────────────────────────────

def test_landing_page_is_on_brand(client):
    from brandcheck import assert_headings_are_neutral, assert_on_brand, assert_themes, assert_typography

    body = client.get("/").text
    assert_on_brand(body)
    assert_typography(body)
    assert_themes(body)
    assert_headings_are_neutral(body)


# ── the bridge and the webhook credentials ───────────────────────────

def _main(service):
    import json

    return json.loads(service.render_document())["sections"]["main"]


def test_document_webhooks_carry_basic_auth(service):
    user, password = service.get_basic_auth_credentials()
    verb = next(v["ai_sidecar"] for v in _main(service) if "ai_sidecar" in v)
    assert verb["url"].startswith(f"https://{user}:")
    assert password in verb["url"]
    assert password in verb["SWAIG"]["defaults"]["web_hook_url"]


def test_public_config_has_no_credentials(service, sidecar):
    _, password = service.get_basic_auth_credentials()
    assert password not in sidecar["url"]
    assert password not in sidecar["SWAIG"]["defaults"]["web_hook_url"]


def test_bridges_to_to_number_after_the_sidecar_attaches(monkeypatch):
    import config

    monkeypatch.setattr(config, "TO_NUMBER", "+15555550199")
    monkeypatch.setattr(config, "FROM_NUMBER", "+15555550100")
    main = _main(CompetitorSidecar(public_url="https://demo.example.com"))
    names = [next(iter(v)) for v in main]
    assert names.index("ai_sidecar") < names.index("connect") < names.index("hangup")
    connect = main[names.index("connect")]["connect"]
    assert connect["to"] == "+15555550199"
    assert connect["from"] == "+15555550100"


def test_no_bridge_without_to_number(monkeypatch):
    import config

    monkeypatch.setattr(config, "TO_NUMBER", "")
    names = [next(iter(v)) for v in _main(CompetitorSidecar(public_url="https://demo.example.com"))]
    assert "connect" not in names


# ── the AI rep and the public number ─────────────────────────────────

def test_rep_serves_an_ai_document():
    import json

    from fastapi.testclient import TestClient

    from app import app, rep

    client = TestClient(app)
    assert client.get("/rep/").status_code == 401
    user, password = rep.get_basic_auth_credentials()
    doc = json.loads(client.get("/rep/", auth=(user, password)).text)
    assert any("ai" in v for v in doc["sections"]["main"])


def test_landing_shows_the_demo_number(monkeypatch):
    from types import SimpleNamespace

    from sidecar_alerts import landing

    svc = SimpleNamespace(competitors=["Acme"], demo_number="+12013619825",
                          sidecar_config=lambda: {})
    body = landing.render(service=svc, base_url="https://x.example.com")
    assert "+1 (201) 361-9825" in body
    assert 'href="tel:+12013619825"' in body


def test_landing_hides_the_phone_panel_without_a_number():
    from types import SimpleNamespace

    from sidecar_alerts import landing

    svc = SimpleNamespace(competitors=["Acme"], demo_number="", sidecar_config=lambda: {})
    assert "Try it from a phone" not in landing.render(service=svc, base_url="")
