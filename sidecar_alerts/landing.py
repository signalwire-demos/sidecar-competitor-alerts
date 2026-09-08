"""The page at /.

An app whose root returns 404 tells a visitor nothing about whether it works.
This lays out every route, what it is for, and how to exercise it, using the
service's live configuration rather than a static copy that can drift.
"""

from __future__ import annotations

import html
import json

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
]

CSS = """
:root{color-scheme:light dark;--line:rgba(128,128,140,.28);--mono:ui-monospace,'SF Mono',Menlo,monospace}
body{font:15px/1.65 system-ui,sans-serif;margin:0;padding:32px 24px 64px;max-width:860px}
h1{font-size:1.35rem;margin:0 0 6px}h2{font-size:1rem;margin:32px 0 10px}
p{margin:0 0 12px;max-width:68ch}.muted{opacity:.7;font-size:13.5px}
table{border-collapse:collapse;width:100%;font-size:14px;margin-bottom:8px}
th{text-align:left;font-size:11px;letter-spacing:.09em;text-transform:uppercase;opacity:.6;
   padding:0 12px 8px 0;border-bottom:1px solid var(--line)}
td{padding:9px 12px 9px 0;border-bottom:1px solid var(--line);vertical-align:top}
td:first-child{font-family:var(--mono);font-size:12.5px;white-space:nowrap}
code,pre{font-family:var(--mono);font-size:12.5px}
pre{background:rgba(128,128,140,.10);border:1px solid var(--line);border-radius:8px;
    padding:12px 14px;overflow-x:auto;margin:0 0 12px}
.tag{font-family:var(--mono);font-size:11px;border:1px solid var(--line);border-radius:20px;
     padding:1px 8px;opacity:.75;white-space:nowrap}
ul{margin:0 0 12px;padding-left:20px}li{margin-bottom:5px}
a{color:inherit}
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

    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Competitor alerts</title><style>{CSS}</style></head><body>

<h1>Competitor alerts</h1>
<p class="muted">
An AI listener rides along on a call already in progress, notices when a
competitor is named, and posts that out over HTTP. It never speaks into the
call. This is the <code>ai_sidecar</code> SWML verb.
</p>

<h2>Try it without a call</h2>
<p>Feed a line of speech in and watch an alert come back:</p>
<pre>curl -s -X POST {base}/simulate \\
  -H 'Content-Type: application/json' \\
  -d '{{"text":"we already run Acme Cloud for the desk","final":true}}'</pre>
<p>Then look at <a href="/alerts">/alerts</a> and <a href="/timeline">/timeline</a>.
The timeline is the interesting one: it shows how many words of the sentence
were still to come when the alert fired.</p>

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
</body></html>"""
