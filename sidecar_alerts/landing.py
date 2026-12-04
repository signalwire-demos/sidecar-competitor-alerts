"""The page at /.

An app whose root returns 404 tells a visitor nothing about whether it works.
This lays out every route, what it is for, and how to exercise it, using the
service's live configuration rather than a static copy that can drift.
"""

from __future__ import annotations

import html
import json
import re

ROUTES = [
    ("GET", "/", "This page.", ""),
    ("GET", "/health", "Liveness, plus how many competitors are loaded.", ""),
    ("GET", "/config", "The ai_sidecar verb this service emits, as JSON.", ""),
    ("GET", "/alerts", "Competitor mentions recorded so far.", ""),
    ("GET", "/timeline", "Transcript and alerts on one clock, as text.", ""),
    ("POST", "/simulate", "Feed a line of speech in and watch it land.", ""),
    ("GET", "/sidecar/", "The SWML document the platform fetches.", "basic auth"),
    ("POST", "/sidecar/events", "Lifecycle and transcription events from the sidecar.", ""),
    ("POST", "/sidecar/swaig", "Tool calls from the sidecar's own LLM.", ""),
    ("GET", "/rep/", "The AI sales rep callers are connected to.", "basic auth"),
]

from . import theme  # noqa: E402


def _pretty(number: str) -> str:
    m = re.fullmatch(r"\+1(\d{3})(\d{3})(\d{4})", number)
    return f"+1 ({m[1]}) {m[2]}-{m[3]}" if m else number


def _phone_panel(number: str) -> str:
    if not number:
        return ""
    n = html.escape(number)
    return f"""<div class="panel">
<h2 style="margin-top:0">Try it from a phone</h2>
<p style="font-size:1.6rem;font-weight:600;margin:.2em 0"><a href="tel:{n}">{html.escape(_pretty(number))}</a></p>
<p>Call it and you reach Sam, an AI sales rep. Chat as a prospect and name a
competitor, for example: &ldquo;we run Acme Cloud for the support desk
today.&rdquo; Sam never hears about the alerts; the sidecar listening on the
call does. Watch them land on <a href="/alerts">/alerts</a> and
<a href="/timeline">/timeline</a> while you talk.</p>
</div>
"""


def render(*, service, base_url: str) -> str:
    rows = "\n".join(
        f"<tr><td>{html.escape(method)} {html.escape(path)}</td>"
        f"<td>{html.escape(purpose)}</td>"
        f"<td>{'<span class=tag>' + html.escape(note) + '</span>' if note else ''}</td></tr>"
        for method, path, purpose, note in ROUTES
    )
    competitors = "".join(f"<li>{html.escape(c)}</li>" for c in service.competitors)
    verb = html.escape(json.dumps(service.sidecar_config(), indent=2))
    base = html.escape(base_url or "")
    phone = _phone_panel(getattr(service, "demo_number", ""))

    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Competitor alerts</title>
{theme.FONTS}<style>{theme.CSS}</style></head><body><div class="wrap">

<div class="eyebrow">SignalWire &middot; ai_sidecar</div>
<h1>Competitor alerts</h1>
<p class="muted">
An AI listener rides along on a call already in progress, notices when a
competitor is named, and posts that out over HTTP. It never speaks into the
call. This is the <code>ai_sidecar</code> SWML verb.
</p>

{phone}<div class="panel">
<h2 style="margin-top:0">Try it without a call</h2>
<p>Feed a line of speech in and watch an alert come back:</p>
<pre>curl -s -X POST {base}/simulate \\
  -H 'Content-Type: application/json' \\
  -d '{{"text":"we already run Acme Cloud for the desk","final":true}}'</pre>
<p>Then look at <a href="/alerts">/alerts</a> and <a href="/timeline">/timeline</a>.
The timeline is the interesting one: it shows how many words of the sentence
were still to come when the alert fired.</p>
</div>

<h2>Routes</h2>
<table><thead><tr><th>Route</th><th>What it does</th><th></th></tr></thead>
<tbody>{rows}</tbody></table>

<h2>Competitors being listened for</h2>
<ul>{competitors}</ul>
<p class="muted">Passed to the verb as <code>hints</code>, because competitor
names are exactly the words a general speech model tends to mangle.</p>

<h2>The verb this service emits</h2>
<pre>{verb}</pre>

<h2>What this does not do</h2>
<ul>
<li>No whisper. Nothing it produces re-enters the call audio.</li>
<li>No widget, and no agent-facing UI.</li>
<li>No pricing, and no latency numbers.</li>
</ul>

<footer>Runs on the <code>ai_sidecar</code> SWML verb. Requires signalwire-sdk 3.4.1 or newer.</footer>
</div></body></html>"""
