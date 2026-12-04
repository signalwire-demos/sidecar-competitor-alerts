# Competitor alerts from a live call

An AI listener rides along on a call that is already in progress, notices when
the customer names a competitor, and posts that out to your server. It never
speaks into the call.

This is the `ai_sidecar` SWML verb. The listener does not own the call, so the
host is `SWMLService`, not `AgentBase`.

**Live:** https://sidecar-demo.signalwire.me · call **+1 (201) 361-9825**

> There is also [signalwire-demos/sidecar](https://github.com/signalwire-demos/sidecar),
> a much larger demo of the same verb with a rep workspace, live monitor and
> CDR. This repo is the small one: the "build it in under an hour" version that
> goes with the quickstart.

## Install

Requires Python 3.11 or newer, and `signalwire-sdk` **3.4.1 or newer**. The
`ai_sidecar` verb does not exist in 3.0.2.

```bash
git clone https://github.com/signalwire-demos/sidecar-competitor-alerts.git
cd sidecar-competitor-alerts
python3 -m venv venv
./venv/bin/pip install -r requirements.txt
```

## Run it with no SignalWire account

```bash
./venv/bin/python run_demo.py
```

```
TRANSCRIPT                                     | ALERTS
-----------------------------------------------+-----------------------------
remote-caller: running Acme                    |
remote-caller: Cloud for most of the           |
                                               | Acme Cloud  (9 more words to come)
remote-caller: support desk, so I want to      |
```

That right-hand column is the point. The alert lands with nine words of the
sentence still to come, which is what "arrives while they are still talking"
looks like written down.

We count words rather than milliseconds deliberately. Position is an
observable fact about the transcript. A duration would be a performance claim,
and those need measurement, date and name attached before they go anywhere
public.

## Run the service

```bash
cp .env.example .env      # PUBLIC_URL is the only one that matters to start
./venv/bin/python app.py  # http://localhost:8080
```

Then drive it without a call:

```bash
curl -s -X POST http://localhost:8080/simulate \
  -H 'Content-Type: application/json' \
  -d '{"text":"we already run Acme Cloud for the desk","final":true}'

curl -s http://localhost:8080/alerts
curl -s http://localhost:8080/timeline
```

Open `http://localhost:8080/` for the index: every route, the competitor list,
and the live `ai_sidecar` verb this service emits.

## Routes

| Route | What it does |
|---|---|
| `GET /` | Index page |
| `GET /health` | Liveness, plus how many competitors are loaded |
| `GET /config` | The `ai_sidecar` verb this service emits |
| `GET /live/stream` | Live events, as Server-Sent Events |
| `GET /live/state` | Recent calls and their events, as JSON |
| `GET /alerts` | Competitor mentions recorded so far |
| `GET /timeline` | Transcript and alerts on one clock |
| `POST /simulate` | Feed a line of speech in, no call needed |
| `GET /sidecar/` | The SWML the platform fetches (basic auth) |
| `POST /sidecar/events` | Lifecycle and transcription events |
| `POST /sidecar/swaig` | Tool calls from the sidecar's own LLM |

## Environment

| Variable | Required | What it is |
|---|---|---|
| `PUBLIC_URL` | yes | Public base URL. The verb advertises `{PUBLIC_URL}/sidecar/events` and `/sidecar/swaig`, so it has to be reachable by the platform |
| `TO_NUMBER` | for a call | Where an inbound call is bridged: a number, SIP URI, or resource address. The live demo uses `/public/sidecar-demo-rep`, a SWML-webhook resource pointing at `/rep/`. Unset, the call is answered and hung up |
| `DEMO_NUMBER` | no | The number visitors dial. Display only: shown on the landing page |
| `FROM_NUMBER` | for a call | Caller ID on the bridged leg; a number in your space |
| `SWML_BASIC_AUTH_USER` / `SWML_BASIC_AUTH_PASSWORD` | yes, deployed | Protects `/sidecar/*`. The verb embeds them in its webhook URLs so the platform can authenticate; unset, the SDK invents a password per process |
| `ALERT_WEBHOOK_URL` | no | Where alerts are forwarded. Omit to log only |
| `COMPETITORS_FILE` | no | Defaults to `competitors.txt` |
| `CUSTOMER_LEGS` | no | Defaults to `a` |
| `PORT` | no | Defaults to 8080 |

No SignalWire credentials are needed. This service is called *by* the
platform; it does not call out.

## Deploy to Dokku

```bash
# on the Dokku host
dokku apps:create sidecar-demo

# from your machine
ssh dokku@your-dokku-host config:set --no-restart sidecar-demo \
  PUBLIC_URL=https://sidecar-demo.example.com

git remote add dokku dokku@your-dokku-host:sidecar-demo
git push dokku main
```

TLS, once DNS points at the host:

```bash
ssh dokku@your-dokku-host config:set --no-restart sidecar-demo \
  DOKKU_LETSENCRYPT_EMAIL=you@example.com
ssh dokku@your-dokku-host letsencrypt:enable sidecar-demo
```

`Procfile` runs gunicorn with a uvicorn worker. `CHECKS` asks for `/health`.

> **Why `/health` exists.** `SWMLService` returns a bare `APIRouter` and
> registers no health route of its own, unlike `AgentBase`. Without the
> FastAPI host app in `app.py` the container starts perfectly happily and the
> deploy still fails on six 404s. Mounting the router at `/sidecar` also keeps
> the paths matching the absolute URLs the verb advertises.

## Tests

```bash
./venv/bin/pip install -r requirements-dev.txt
./venv/bin/python -m pytest -q
```

67 tests. The detector gets most of them, including the one rule worth
knowing: when a configured name is a prefix of a longer one ("Acme" and "Acme
Cloud") it holds for a single token rather than firing the short name and being
wrong half the time. `tests/test_swml.py` asserts the emitted verb against the
installed SDK, so a platform change fails there first.

## Configuration notes

Competitors live in `competitors.txt`, one per line. They are passed to the
verb as `hints`, because competitor names are exactly the words a general
speech model tends to mangle.

`direction` is set to both legs and `customer_role` names the remote party.
Listening to one leg is the fastest way to get half a conversation and wonder
why nothing fires.

## Test it from a phone

1. Point a number's inbound call handler at `https://USER:PASS@your-host/sidecar/`.
2. Call it. You are bridged to `TO_NUMBER`; the sidecar hears both legs. On the
   live demo that is Sam, an AI sales rep served at `/rep/`, so nobody has to
   pick up: create a SWML-webhook resource whose URL is
   `https://USER:PASS@your-host/rep/` and set `TO_NUMBER=/public/<its-name>`.
3. As the caller, name a competitor: "we run Acme Cloud for the support desk".
4. Watch `GET /alerts` and `GET /timeline`.

## The live page

`/` is a live view of calls, fed by `/live/stream` (Server-Sent Events: a
snapshot of the last few calls, then every event as it happens):

- the transcript, both sides, as each line is spoken, competitor names marked
- alert cards, showing which paths agreed (sidecar AI, keyword match)
- the sidecar AI's own decisions: each `skip` with its reason, each tool call
- the end-of-call summary and metrics from the platform

Everything is in memory in one worker; a restart clears it. Calls are shown to
everyone on the page, with caller numbers masked to the last four digits.
Set `SIDECAR_DEBUG_RAW=1` to log every raw event the platform sends.

A real call delivers three event shapes to `/sidecar/events`:
`{"call_info", "utterance"}` per spoken line,
`{"call_info", "sidecar_event": {"type": ...}}` for the sidecar's LLM loop
(`start`, `turn`, `request`, `tool_call`, `skip`, `tool_result`, `stop`,
`final`), and `{"call_info", "conversation_summary", "metrics"}` at the end.

## Two paths to the same alert

The LLM path is the product: the sidecar hears a competitor and calls the
`flag_competitor` tool. The local path re-runs a deterministic matcher over the
transcription events. Both feed one sink, which collapses them into a single
alert and records which paths agreed.

Keeping both is deliberate. The LLM path is what a customer would build. The
local path runs offline, runs in CI, and tells you when the two disagree.

## What this does not do

- **No whisper.** Nothing it produces re-enters the call audio.
- **No widget**, and no agent-facing UI.
- **No pricing**, and no latency numbers.
