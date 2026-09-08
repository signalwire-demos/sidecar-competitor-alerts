"""Transcript and alerts on one clock.

The claim worth showing is that an alert lands while the speaker is still
talking. Proving that with a stopwatch would produce a latency number, and
published latency numbers need measurement, date and name attached. So this
measures position instead of duration: how many words of the same utterance
were still to come when the alert fired.

`words_after` greater than zero means the alert arrived mid-sentence. That is
an observable structural fact about the transcript, not a performance claim.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .detector import tokenize


@dataclass
class Row:
    kind: str          # "speech" or "alert"
    ts: float
    leg: str
    text: str
    utterance_id: str = ""
    words_after: int | None = None


@dataclass
class Timeline:
    """Speech fragments and alerts, merged in the order they happened."""

    fragments: list[dict] = field(default_factory=list)
    alerts: list[dict] = field(default_factory=list)

    def add_fragment(self, *, leg: str, text: str, ts: float, utterance_id: str) -> None:
        self.fragments.append(
            {"leg": leg, "text": text, "ts": ts, "utterance_id": utterance_id}
        )

    def add_alert(self, *, leg: str, name: str, ts: float, utterance_id: str) -> None:
        self.alerts.append(
            {"leg": leg, "name": name, "ts": ts, "utterance_id": utterance_id}
        )

    def words_after(self, *, utterance_id: str, ts: float) -> int:
        """Words spoken in this utterance after the given moment."""
        return sum(
            len(tokenize(f["text"]))
            for f in self.fragments
            if f["utterance_id"] == utterance_id and f["ts"] > ts
        )

    def rows(self) -> list[Row]:
        """All events on one clock. Alerts sort after speech at equal ts."""
        rows: list[Row] = [
            Row(
                kind="speech",
                ts=f["ts"],
                leg=f["leg"],
                text=f["text"],
                utterance_id=f["utterance_id"],
            )
            for f in self.fragments
        ]
        rows += [
            Row(
                kind="alert",
                ts=a["ts"],
                leg=a["leg"],
                text=a["name"],
                utterance_id=a["utterance_id"],
                words_after=self.words_after(
                    utterance_id=a["utterance_id"], ts=a["ts"]
                ),
            )
            for a in self.alerts
        ]
        rows.sort(key=lambda r: (r.ts, 0 if r.kind == "speech" else 1))
        return rows

    def render(self, width: int = 46) -> str:
        """Two columns: what was said, and what fired while it was said."""
        out = [f"{'TRANSCRIPT'.ljust(width)} | ALERTS", f"{'-' * width}-+-{'-' * 28}"]
        for row in self.rows():
            if row.kind == "speech":
                out.append(f"{(row.leg + ': ' + row.text)[:width].ljust(width)} |")
            else:
                tail = (
                    f"{row.words_after} more words to come"
                    if row.words_after
                    else "at end of utterance"
                )
                out.append(f"{''.ljust(width)} | {row.text}  ({tail})")
        return "\n".join(out)
