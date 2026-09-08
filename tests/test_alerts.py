"""Duplicate suppression, source merging, and forwarding."""

import json

import pytest

from sidecar_alerts.alerts import Alert, AlertSink


@pytest.fixture
def sent():
    return []


@pytest.fixture
def sink(sent):
    return AlertSink(
        webhook_url="https://example.test/alerts",
        transport=lambda url, payload: sent.append((url, payload)),
    )


def rec(sink, name="Acme", at=1.0, source="local", matched=None, leg="remote-caller"):
    return sink.record(
        name=name, matched=matched or name, leg=leg, at=at, source=source
    )


def test_first_mention_is_recorded(sink):
    alert = rec(sink)
    assert alert.name == "Acme"
    assert sink.alerts == [alert]


def test_both_paths_collapse_into_one_alert(sink):
    first = rec(sink, source="swaig", at=3.0)
    second = rec(sink, source="local", at=3.4)
    assert first is second
    assert len(sink.alerts) == 1
    assert sorted(first.sources) == ["local", "swaig"]


def test_same_source_twice_does_not_duplicate_the_source(sink):
    rec(sink, source="local", at=3.0)
    alert = rec(sink, source="local", at=3.2)
    assert alert.sources == ["local"]


def test_a_later_mention_is_a_new_alert(sink):
    rec(sink, at=1.0)
    rec(sink, at=30.0)
    assert len(sink.alerts) == 2


def test_different_competitors_never_merge(sink):
    rec(sink, name="Acme", at=1.0)
    rec(sink, name="Northwind", at=1.1)
    assert len(sink.alerts) == 2


def test_dedupe_window_is_configurable():
    sink = AlertSink(dedupe_seconds=0.5, transport=lambda u, p: None)
    sink.record(name="Acme", matched="Acme", leg="a", at=1.0, source="local")
    sink.record(name="Acme", matched="Acme", leg="a", at=2.0, source="local")
    assert len(sink.alerts) == 2


def test_forwarding_sends_the_alert_once(sink, sent):
    rec(sink, source="swaig", at=1.0)
    rec(sink, source="local", at=1.2)   # merged, must not send again
    assert len(sent) == 1
    url, payload = sent[0]
    assert url == "https://example.test/alerts"
    assert payload["name"] == "Acme"


def test_no_webhook_means_no_transport_call(sent):
    sink = AlertSink(transport=lambda url, payload: sent.append((url, payload)))
    sink.record(name="Acme", matched="Acme", leg="a", at=1.0, source="local")
    assert sent == []


def test_a_failing_webhook_does_not_raise():
    def boom(url, payload):
        raise RuntimeError("endpoint down")

    sink = AlertSink(webhook_url="https://example.test/x", transport=boom)
    alert = sink.record(name="Acme", matched="Acme", leg="a", at=1.0, source="local")
    assert alert in sink.alerts   # the call must survive a dead endpoint


def test_as_json_round_trips(sink):
    rec(sink)
    assert json.loads(sink.as_json())[0]["name"] == "Acme"
