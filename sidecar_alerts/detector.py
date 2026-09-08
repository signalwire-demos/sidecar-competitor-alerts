"""Streaming competitor-name detection.

Text arrives a few words at a time while someone is still talking. The detector
has to fire as early as it honestly can, exactly once per mention, without
waiting for the sentence to end.

The one place it deliberately waits: when a configured name is a prefix of a
longer configured name ("Acme" and "Acme Cloud"), firing on the short one
immediately would be wrong half the time. In that case it holds for one more
token, then emits the longest name that actually matched. That is the only
delay in here, it applies only to ambiguous prefixes, and it is covered by
tests.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable

# Words, optionally with an apostrophe suffix so "Acme's" tokenizes as one word.
_WORD_RE = re.compile(r"[A-Za-z0-9]+(?:'[A-Za-z]+)?")


def _normalize(word: str) -> str:
    """Lowercase and drop a possessive suffix, so Acme's matches Acme."""
    word = word.lower()
    if word.endswith("'s"):
        word = word[:-2]
    return word


def tokenize(text: str) -> list[str]:
    """Split text into normalized comparison tokens."""
    return [_normalize(m.group(0)) for m in _WORD_RE.finditer(text)]


def _tokenize_with_raw(text: str) -> list[tuple[str, str]]:
    """Tokens paired with the original text, so alerts can quote what was said."""
    return [(_normalize(m.group(0)), m.group(0)) for m in _WORD_RE.finditer(text)]


@dataclass(frozen=True)
class Mention:
    """One competitor mention, located in the conversation."""

    name: str           # the configured name, in its configured casing
    matched: str        # the words as actually spoken
    leg: str            # which call leg said it
    utterance_id: str
    token_index: int    # position of the first matched word within the utterance
    at: float           # timestamp of the fragment that completed the match


@dataclass
class _Buffer:
    tokens: list[str] = field(default_factory=list)
    raw: list[str] = field(default_factory=list)
    stamps: list[float] = field(default_factory=list)
    cursor: int = 0


class CompetitorDetector:
    """Finds configured competitor names in a stream of speech fragments."""

    def __init__(self, names: Iterable[str]):
        self._names: dict[str, tuple[str, ...]] = {}
        for name in names:
            tokens = tuple(tokenize(name))
            if tokens:
                self._names[name] = tokens
        self._buffers: dict[tuple[str, str], _Buffer] = {}

    @property
    def names(self) -> list[str]:
        return list(self._names)

    def feed(
        self,
        *,
        leg: str,
        text: str,
        ts: float,
        utterance_id: str,
        is_final: bool = False,
    ) -> list[Mention]:
        """Add a fragment and return any mentions it completed.

        Call with is_final=True on the last fragment of an utterance so any
        held-back prefix match is flushed rather than lost.
        """
        key = (leg, utterance_id)
        buf = self._buffers.setdefault(key, _Buffer())

        for token, raw in _tokenize_with_raw(text):
            buf.tokens.append(token)
            buf.raw.append(raw)
            buf.stamps.append(ts)

        found = self._scan(buf, leg, utterance_id, is_final)

        if is_final:
            self._buffers.pop(key, None)
        return found

    def _scan(self, buf: _Buffer, leg: str, utterance_id: str, is_final: bool) -> list[Mention]:
        found: list[Mention] = []

        while buf.cursor < len(buf.tokens):
            start = buf.cursor
            head = buf.tokens[start]
            candidates = [(n, t) for n, t in self._names.items() if t[0] == head]

            if not candidates:
                buf.cursor += 1
                continue

            available = len(buf.tokens) - start
            window = tuple(buf.tokens[start:])

            complete = [
                (n, t)
                for n, t in candidates
                if len(t) <= available and tuple(buf.tokens[start : start + len(t)]) == t
            ]
            # A longer configured name that is still consistent with what we have.
            extendable = any(
                len(t) > available and t[:available] == window for _, t in candidates
            )

            if extendable and not is_final:
                break  # hold one more token rather than fire the shorter name

            if not complete:
                buf.cursor += 1
                continue

            name, tokens = max(complete, key=lambda pair: len(pair[1]))
            end = start + len(tokens)
            found.append(
                Mention(
                    name=name,
                    matched=" ".join(buf.raw[start:end]),
                    leg=leg,
                    utterance_id=utterance_id,
                    token_index=start,
                    at=buf.stamps[end - 1],
                )
            )
            buf.cursor = end

        return found
