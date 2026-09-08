"""The detector is the part that has to be right, so it gets the most tests."""

import pytest

from sidecar_alerts.detector import CompetitorDetector, tokenize

NAMES = ["Acme Cloud", "Acme", "Northwind", "Contoso Voice"]


@pytest.fixture
def detector():
    return CompetitorDetector(NAMES)


def feed(detector, text, ts=1.0, leg="a", utterance_id="u1", final=False):
    return detector.feed(
        leg=leg, text=text, ts=ts, utterance_id=utterance_id, is_final=final
    )


# ── tokenizing ───────────────────────────────────────────────────────

def test_tokenize_lowercases_and_splits():
    assert tokenize("We use Acme Cloud.") == ["we", "use", "acme", "cloud"]


def test_tokenize_strips_possessive():
    assert tokenize("Acme's pricing") == ["acme", "pricing"]


def test_tokenize_ignores_punctuation():
    assert tokenize("Acme, Northwind; Globex!") == ["acme", "northwind", "globex"]


# ── basic matching ───────────────────────────────────────────────────

def test_single_word_name_fires_immediately(detector):
    found = feed(detector, "we looked at Northwind")
    assert [m.name for m in found] == ["Northwind"]


def test_match_is_case_insensitive(detector):
    assert [m.name for m in feed(detector, "NORTHWIND is cheaper")] == ["Northwind"]


def test_possessive_still_matches(detector):
    found = feed(detector, "Northwind's quote came in")
    assert [m.name for m in found] == ["Northwind"]
    assert found[0].matched == "Northwind's"


def test_unlisted_company_does_not_fire(detector):
    assert feed(detector, "we evaluated Initech last year") == []


def test_name_inside_a_longer_word_does_not_fire(detector):
    assert feed(detector, "the acmeter reading was fine") == []


# ── the prefix rule ──────────────────────────────────────────────────

def test_prefix_name_is_held_until_the_next_token(detector):
    # "Acme" is a prefix of "Acme Cloud", so firing now could be wrong.
    assert feed(detector, "we run Acme") == []


def test_prefix_resolves_to_the_longer_name(detector):
    assert feed(detector, "we run Acme") == []
    found = feed(detector, "Cloud in production", ts=1.4)
    assert [m.name for m in found] == ["Acme Cloud"]
    assert found[0].matched == "Acme Cloud"


def test_prefix_resolves_to_the_shorter_name(detector):
    assert feed(detector, "we run Acme") == []
    found = feed(detector, "and nothing else", ts=1.4)
    assert [m.name for m in found] == ["Acme"]


def test_held_prefix_is_flushed_when_the_utterance_ends(detector):
    assert feed(detector, "we run Acme") == []
    found = feed(detector, "", ts=1.4, final=True)
    assert [m.name for m in found] == ["Acme"]


def test_multi_word_name_split_across_three_fragments(detector):
    assert feed(detector, "we tried Contoso") == []
    found = feed(detector, "Voice", ts=1.2)
    assert [m.name for m in found] == ["Contoso Voice"]


# ── repeats and ordering ─────────────────────────────────────────────

def test_same_name_twice_fires_twice(detector):
    found = feed(detector, "Northwind and then Northwind again", final=True)
    assert [m.name for m in found] == ["Northwind", "Northwind"]


def test_two_different_names_in_one_fragment(detector):
    found = feed(detector, "Northwind or Contoso Voice", final=True)
    assert [m.name for m in found] == ["Northwind", "Contoso Voice"]


def test_token_index_points_at_the_first_matched_word(detector):
    found = feed(detector, "we looked at Northwind", final=True)
    assert found[0].token_index == 3


def test_timestamp_is_the_fragment_that_completed_the_match(detector):
    feed(detector, "we run Acme", ts=1.0)
    found = feed(detector, "Cloud today", ts=2.5)
    assert found[0].at == 2.5


# ── leg and utterance isolation ──────────────────────────────────────

def test_legs_do_not_bleed_into_each_other(detector):
    assert detector.feed(leg="a", text="Acme", ts=1.0, utterance_id="u1") == []
    # A different leg saying "Cloud" must not complete leg a's phrase.
    assert detector.feed(leg="b", text="Cloud", ts=1.1, utterance_id="u1") == []


def test_utterances_do_not_bleed_into_each_other(detector):
    assert feed(detector, "Acme", utterance_id="u1") == []
    assert feed(detector, "Cloud", utterance_id="u2") == []


def test_finalizing_frees_the_buffer(detector):
    feed(detector, "Northwind", final=True)
    assert detector._buffers == {}


# ── configuration ────────────────────────────────────────────────────

def test_blank_names_are_ignored():
    assert CompetitorDetector(["", "  ", "Globex"]).names == ["Globex"]


def test_empty_config_never_fires():
    d = CompetitorDetector([])
    assert d.feed(leg="a", text="Acme Cloud", ts=1.0, utterance_id="u", is_final=True) == []
