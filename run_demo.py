#!/usr/bin/env python3
"""Run the detection pipeline over a recorded call. No account needed.

    python run_demo.py

This is the offline half of the demo: the same detector, sink and timeline the
live service uses, driven from a transcript file instead of a call. It exists
so the repo does something useful within a minute of cloning, before anyone
has provisioned anything.
"""

import json
import sys
from pathlib import Path

import config
from sidecar_alerts import AlertSink, CompetitorDetector, Timeline

TRANSCRIPT = Path(__file__).parent / "transcripts" / "sample_call.jsonl"


def main(path=TRANSCRIPT):
    competitors = config.load_competitors()
    detector = CompetitorDetector(competitors)
    sink = AlertSink()
    timeline = Timeline()

    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        event = json.loads(line)
        timeline.add_fragment(
            leg=event["leg"],
            text=event["text"],
            ts=event["ts"],
            utterance_id=event["utterance_id"],
        )
        for mention in detector.feed(
            leg=event["leg"],
            text=event["text"],
            ts=event["ts"],
            utterance_id=event["utterance_id"],
            is_final=event.get("final", False),
        ):
            sink.record(
                name=mention.name,
                matched=mention.matched,
                leg=mention.leg,
                at=mention.at,
                source="local",
            )
            timeline.add_alert(
                leg=mention.leg,
                name=mention.name,
                ts=mention.at,
                utterance_id=mention.utterance_id,
            )

    print(timeline.render())
    print()
    print(f"{len(sink.alerts)} competitor mention(s):")
    for alert in sink.alerts:
        print(f"  {alert.name:<14} heard as {alert.matched!r} on {alert.leg}")
    return 0


if __name__ == "__main__":
    sys.exit(main(*(sys.argv[1:] or [])))
