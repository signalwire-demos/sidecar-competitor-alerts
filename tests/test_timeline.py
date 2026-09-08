"""Alignment: did the alert land while the speaker was still talking?"""

import pytest

from sidecar_alerts.timeline import Timeline


@pytest.fixture
def timeline():
    t = Timeline()
    t.add_fragment(leg="remote-caller", text="we run Acme", ts=1.0, utterance_id="u1")
    t.add_fragment(leg="remote-caller", text="Cloud for the desk", ts=1.5, utterance_id="u1")
    t.add_fragment(leg="remote-caller", text="and it is fine", ts=2.0, utterance_id="u1")
    return t


def test_words_after_counts_the_rest_of_the_utterance(timeline):
    # Alert fires at 1.5; "and it is fine" is still to come.
    assert timeline.words_after(utterance_id="u1", ts=1.5) == 4


def test_words_after_is_zero_at_the_end(timeline):
    assert timeline.words_after(utterance_id="u1", ts=2.0) == 0


def test_words_after_ignores_other_utterances(timeline):
    timeline.add_fragment(leg="remote-caller", text="a whole other thing", ts=9.0, utterance_id="u2")
    assert timeline.words_after(utterance_id="u1", ts=1.5) == 4


def test_alert_row_carries_words_after(timeline):
    timeline.add_alert(leg="remote-caller", name="Acme Cloud", ts=1.5, utterance_id="u1")
    alert_rows = [r for r in timeline.rows() if r.kind == "alert"]
    assert len(alert_rows) == 1
    assert alert_rows[0].words_after == 4


def test_rows_are_ordered_by_time(timeline):
    timeline.add_alert(leg="remote-caller", name="Acme Cloud", ts=1.5, utterance_id="u1")
    assert [r.ts for r in timeline.rows()] == [1.0, 1.5, 1.5, 2.0]


def test_alert_sorts_after_speech_at_the_same_timestamp(timeline):
    timeline.add_alert(leg="remote-caller", name="Acme Cloud", ts=1.5, utterance_id="u1")
    kinds = [r.kind for r in timeline.rows()]
    assert kinds == ["speech", "speech", "alert", "speech"]


def test_render_shows_the_mid_sentence_claim(timeline):
    timeline.add_alert(leg="remote-caller", name="Acme Cloud", ts=1.5, utterance_id="u1")
    out = timeline.render()
    assert "Acme Cloud" in out
    assert "4 more words to come" in out


def test_render_marks_an_end_of_utterance_alert(timeline):
    timeline.add_alert(leg="remote-caller", name="Acme Cloud", ts=2.0, utterance_id="u1")
    assert "at end of utterance" in timeline.render()


def test_empty_timeline_renders_headers_only():
    assert len(Timeline().render().splitlines()) == 2
