# Competitor alerts from a live call

An AI listener rides along on a call that is already in progress, notices when
the customer names a competitor, and posts that out to your server. It never
speaks into the call.

This is the `ai_sidecar` SWML verb. The listener does not own the call, so the
host here is `SWMLService`, not `AgentBase`.

## See it work without an account

```bash
python -m venv venv && ./venv/bin/pip install -r requirements.txt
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
looks like when you write it down.

We count words rather than milliseconds on purpose. Position is an observable
fact about the transcript. A duration would be a performance claim, and those
need measurement, date and name attached before they go anywhere public.

## Run it against a real call

```bash
cp .env.example .env      # fill in PUBLIC_URL and your SignalWire credentials
./venv/bin/python app.py
```

Point a call at the service and it serves SWML that answers, attaches the
sidecar, and hangs up. Two routes take everything the sidecar produces:

| Route | What arrives |
|---|---|
| `POST /sidecar/swaig` | the sidecar's LLM calling `flag_competitor` |
| `POST /sidecar/events` | lifecycle and transcription events |

## Two paths to the same alert

The LLM path is the product: the sidecar hears a competitor and calls the tool.
The local path re-runs a deterministic matcher over the transcription events.
Both feed one sink, which collapses them into a single alert and records which
paths agreed.

Keeping both is deliberate. The LLM path is what a customer would build. The
local path runs offline, runs in CI, and tells you when the two disagree.

## Configuration

Competitors live in `competitors.txt`, one per line. They are passed to the
verb as `hints`, because competitor names are exactly the words a general
speech model is most likely to mangle.

`direction` is set to both legs and `customer_role` names the remote party.
Listening to one leg is the fastest way to get half a conversation and wonder
why nothing fires.

## Tests

```bash
./venv/bin/pip install -r requirements-dev.txt
./venv/bin/python -m pytest tests/ -q
```

56 tests. The detector gets most of them, including the one rule worth knowing:
when a configured name is a prefix of a longer one ("Acme" and "Acme Cloud"),
it holds for a single token rather than firing the short name and being wrong
half the time. `tests/test_swml.py` asserts the shape of the emitted verb
against the installed SDK, so a platform change fails there first.

## What this does not do

- **No whisper.** Nothing it produces re-enters the call audio. There is no
  path back in, by design.
- **No widget.** There is no agent-facing UI here, and none is planned in this
  demo.
- **No pricing.** Nothing in this repo says what the feature costs.
- **No latency numbers.** See above.

Requires `signalwire-sdk>=3.4.1`. Earlier versions do not carry the
`ai_sidecar` verb.
