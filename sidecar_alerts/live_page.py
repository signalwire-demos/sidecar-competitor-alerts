"""The live part of the landing page: markup, styles and the script.

The script connects to /live/stream (Server-Sent Events). It gets a snapshot
of the recent calls first, replays their events, then applies each new event
as it arrives. All state on the page is derived from that one event stream.
Text from calls is inserted with textContent, never as HTML.
"""

import html
import json

CSS = """
.wrap.wide{max-width:1180px}
.live-head{display:flex;align-items:center;justify-content:space-between;gap:16px;
  flex-wrap:wrap;margin-bottom:14px}
.status{display:flex;align-items:center;gap:10px;font-family:var(--font-code);font-size:13px;
  color:var(--fg-muted)}
.dot{width:10px;height:10px;border-radius:50%;background:var(--fg-muted);flex:none}
.dot.live{background:var(--sw-fuchsia);animation:pulse 1.4s ease-in-out infinite}
.dot.ok{background:var(--sw-turquoise)}
@keyframes pulse{0%,100%{opacity:1}50%{opacity:.35}}
.dial{font-family:var(--font-heading);font-size:1.5rem;font-weight:700;text-decoration:none}
.grid{display:grid;grid-template-columns:minmax(0,1.5fr) minmax(0,1fr);gap:18px}
@media (max-width:860px){.grid{grid-template-columns:1fr}}
.col h3{font-size:12px;font-family:var(--font-code);text-transform:uppercase;letter-spacing:.12em;
  color:var(--fg-muted);margin:0 0 10px;font-weight:700}
.transcript{height:440px;overflow-y:auto;display:flex;flex-direction:column;gap:10px;
  padding-right:6px;scroll-behavior:smooth}
.empty{color:var(--fg-muted);font-size:14px;margin:auto;text-align:center;max-width:36ch}
.bubble{max-width:82%;padding:10px 14px;border-radius:12px;font-size:15px;line-height:1.5;
  background:var(--bg-raised);border:1px solid var(--border-faint);animation:rise .25s ease-out}
.bubble .who{display:block;font-family:var(--font-code);font-size:10.5px;letter-spacing:.1em;
  text-transform:uppercase;color:var(--fg-muted);margin-bottom:3px}
.bubble.customer{align-self:flex-start;border-left:3px solid var(--sw-turquoise)}
.bubble.rep{align-self:flex-end;border-right:3px solid var(--sw-blue)}
.bubble .conf{font-family:var(--font-code);font-size:10.5px;color:var(--fg-muted);margin-left:6px}
mark.hit{background:transparent;color:var(--sw-fuchsia);font-weight:600;
  border-bottom:2px solid var(--sw-fuchsia)}
@keyframes rise{from{opacity:0;transform:translateY(6px)}to{opacity:1;transform:none}}
.alerts{display:flex;flex-direction:column;gap:10px;margin-bottom:18px;min-height:60px}
.alert{background:var(--bg-raised);border:1px solid var(--sw-fuchsia);border-radius:10px;
  padding:12px 14px;animation:flash 1.2s ease-out}
.alert .name{font-family:var(--font-heading);font-weight:700;font-size:1.1rem}
.alert .meta{font-size:12.5px;color:var(--fg-muted);margin-top:2px}
.alert q{display:block;font-size:13.5px;color:var(--fg-secondary);margin-top:6px}
@keyframes flash{0%{box-shadow:0 0 0 0 rgba(247,42,114,.7)}100%{box-shadow:0 0 0 14px rgba(247,42,114,0)}}
.badge{font-family:var(--font-code);font-size:10.5px;border:1px solid var(--border-default);
  border-radius:100px;padding:1px 8px;margin-right:4px;color:var(--fg-secondary)}
.badge.on{border-color:var(--sw-turquoise);color:var(--sw-turquoise)}
.feed{height:210px;overflow-y:auto;font-family:var(--font-code);font-size:12px;line-height:1.6;
  background:var(--cb-bg);color:var(--cb-fg);border-radius:8px;padding:10px 12px}
.feed div{animation:rise .2s ease-out}
.feed .skip{color:var(--cb-comment)}
.feed .tool{color:var(--sw-gold)}
.feed .err{color:var(--sw-fuchsia)}
.thinking{color:var(--sw-turquoise)}
.summary{margin-top:18px;display:none}
.summary.show{display:block}
.chips{display:flex;flex-wrap:wrap;gap:8px;margin-top:10px}
.chip{font-family:var(--font-code);font-size:12px;background:var(--bg-raised);
  border:1px solid var(--border-faint);border-radius:6px;padding:4px 10px;color:var(--fg-secondary)}
.calls{display:flex;gap:8px;flex-wrap:wrap;margin:6px 0 14px}
.calls button{font-family:var(--font-code);font-size:12px;background:transparent;
  color:var(--fg-secondary);border:1px solid var(--border-default);border-radius:100px;
  padding:4px 12px;cursor:pointer}
.calls button.sel{border-color:var(--sw-blue);color:var(--fg-default);background:var(--bg-raised)}
.try{display:flex;gap:8px;margin-top:12px;flex-wrap:wrap}
.try input{flex:1;min-width:220px}
"""


def markup(*, demo_number: str, pretty_number: str) -> str:
    if demo_number:
        n = html.escape(demo_number)
        dial = (f'<span class="muted">Call</span> '
                f'<a class="dial" href="tel:{n}">{html.escape(pretty_number)}</a>')
        hint = ("Call the number and you reach Sam, an AI sales rep. Talk like a "
                "prospect and name a competitor (&ldquo;we run Acme Cloud for our "
                "support desk&rdquo;). The sidecar listens to both sides and everything "
                "it hears and decides shows up here as it happens.")
    else:
        dial, hint = "", "No dial-in number is configured. Use the box below to try it."
    return f"""
<div class="panel">
  <div class="live-head">
    <div>{dial}</div>
    <div class="status"><span class="dot" id="dot"></span><span id="status">connecting&hellip;</span></div>
  </div>
  <p class="muted" style="margin-bottom:6px">{hint}</p>
  <p class="muted" style="font-size:12.5px">Calls to this number are shown live to everyone
  viewing this page. Caller numbers are masked to the last four digits.</p>
  <div class="calls" id="calls"></div>
  <div class="grid">
    <div class="col">
      <h3>Live transcript</h3>
      <div class="transcript" id="transcript"><div class="empty" id="empty">Waiting for a call.
        Dial the number above, or type a line below.</div></div>
      <div class="try">
        <input id="say" maxlength="300" placeholder="Or type what a caller might say&hellip;"
               aria-label="Simulated caller line">
        <button class="btn btn-secondary" id="sayBtn">Say it</button>
      </div>
    </div>
    <div class="col">
      <h3>Competitor alerts</h3>
      <div class="alerts" id="alerts"><div class="muted" id="noAlerts">None yet.</div></div>
      <h3>Sidecar AI, thinking</h3>
      <div class="feed" id="feed"></div>
    </div>
  </div>
  <div class="summary" id="summary">
    <h3 style="font-size:12px;font-family:var(--font-code);text-transform:uppercase;
      letter-spacing:.12em;color:var(--fg-muted);margin:0 0 8px">After the call</h3>
    <p id="summaryText"></p>
    <div class="chips" id="chips"></div>
  </div>
</div>
"""


def script(competitors: list[str]) -> str:
    names = json.dumps(sorted(competitors, key=len, reverse=True))
    return """<script>
(() => {
const NAMES = %s;
const esc = s => s.replace(/[.*+?^${}()|[\\]\\\\]/g, "\\\\$&");
const HIT = NAMES.length ? new RegExp("\\\\b(" + NAMES.map(esc).join("|") + ")\\\\b", "gi") : null;
const $ = id => document.getElementById(id);
const calls = new Map();      // call_id -> {meta, events[]}
let selected = null;          // call_id on screen
let follow = true;            // jump to a new call when one starts

function callFor(ev) {
  let c = calls.get(ev.call_id);
  if (!c) { c = {call_id: ev.call_id, caller: "", simulated: false, started_at: ev.at,
                 ended_at: null, events: []}; calls.set(ev.call_id, c); }
  return c;
}

function apply(ev, live) {
  const c = callFor(ev);
  c.events.push(ev);
  let switched = false;
  if (ev.kind === "call_started") { c.caller = ev.caller || c.caller; c.simulated = !!ev.simulated;
    if (live && follow && !ev.simulated && selected !== ev.call_id) { select(ev.call_id); switched = true; } }
  if (ev.kind === "call_ended") c.ended_at = ev.at;
  if (!switched) {
    if (live && selected === null) select(ev.call_id);
    else if (live && ev.call_id === selected) draw(ev, true);
  }
  renderCalls(); renderStatus();
}

function select(id) { selected = id; redraw(); }

function redraw() {
  $("transcript").innerHTML = ""; $("feed").innerHTML = "";
  $("alerts").innerHTML = '<div class="muted" id="noAlerts">None yet.</div>';
  $("summary").classList.remove("show"); $("chips").innerHTML = "";
  const c = calls.get(selected);
  if (!c || !c.events.some(e => e.kind === "utterance"))
    $("transcript").innerHTML = '<div class="empty" id="empty">Waiting for a call. ' +
      'Dial the number above, or type a line below.</div>';
  if (c) c.events.forEach(e => draw(e, false));
  renderCalls(); renderStatus();
}

function highlight(el, text) {
  if (!HIT) { el.textContent = text; return; }
  let last = 0; HIT.lastIndex = 0; let m;
  while ((m = HIT.exec(text))) {
    el.append(text.slice(last, m.index));
    const mk = document.createElement("mark"); mk.className = "hit"; mk.textContent = m[0];
    el.append(mk); last = m.index + m[0].length;
  }
  el.append(text.slice(last));
}

function line(cls, text) {
  const d = document.createElement("div"); d.className = cls; d.textContent = text;
  const f = $("feed"); f.querySelectorAll(".thinking").forEach(x => x.remove());
  f.append(d); f.scrollTop = f.scrollHeight; return d;
}

function clock(c, at) {
  const s = Math.max(0, Math.round(at - c.started_at));
  return Math.floor(s / 60) + ":" + String(s %% 60).padStart(2, "0");
}

function draw(ev, animate) {
  const c = calls.get(ev.call_id);
  if (ev.kind === "utterance") {
    const empty = $("empty"); if (empty) empty.remove();
    const b = document.createElement("div");
    const customer = ev.role === "remote-caller";
    b.className = "bubble " + (customer ? "customer" : "rep");
    const who = document.createElement("span"); who.className = "who";
    who.textContent = (customer ? "Caller" : "Sam · AI rep") + " · " + clock(c, ev.at);
    if (typeof ev.confidence === "number" && ev.confidence < 0.9) {
      const cf = document.createElement("span"); cf.className = "conf";
      cf.textContent = Math.round(ev.confidence * 100) + "%% sure"; who.append(cf);
    }
    const t = document.createElement("span"); highlight(t, ev.text);
    b.append(who, t);
    const tr = $("transcript"); tr.append(b); tr.scrollTop = tr.scrollHeight;
  } else if (ev.kind === "sidecar_attached") {
    line("", "▸ sidecar attached · " + (ev.model || "model") +
         " · tools: " + ((ev.tools || []).join(", ") || "none"));
  } else if (ev.kind === "thinking") {
    if (animate) line("thinking", "… considering the last turn");
  } else if (ev.kind === "decision") {
    if (ev.action === "skip") line("skip", "· skip — " + (ev.reason || ""));
    else if (ev.action === "tool") line("tool", "⚑ " + ev.tool + "(" + JSON.stringify(ev.arguments || {}) + ")");
    else if (ev.action === "error") line("err", "! " + ev.reason);
    else line("", "› " + (ev.reason || ev.action));
  } else if (ev.kind === "alert") {
    drawAlert(ev, c);
  } else if (ev.kind === "summary" || ev.kind === "sidecar_summary") {
    if (ev.kind === "summary" || !$("summaryText").textContent) {
      $("summaryText").textContent = ev.summary || "";
      $("summary").classList.add("show");
    }
    if (ev.metrics) chips(ev.metrics, c);
  } else if (ev.kind === "call_ended") {
    line("", "■ call ended" + (ev.reason ? " (" + ev.reason + ")" : ""));
  }
}

function drawAlert(ev, c) {
  const box = $("alerts"); const none = $("noAlerts"); if (none) none.remove();
  let card = box.querySelector('[data-name="' + CSS.escape(ev.name) + '"]');
  if (!card) {
    card = document.createElement("div"); card.className = "alert"; card.dataset.name = ev.name;
    const n = document.createElement("div"); n.className = "name"; n.textContent = ev.name;
    const m = document.createElement("div"); m.className = "meta";
    m.textContent = "named by the caller at " + clock(c, ev.at);
    const b = document.createElement("div"); b.className = "srcs"; b.style.marginTop = "6px";
    card.append(n, m, b);
    if (ev.quote) { const q = document.createElement("q"); q.textContent = ev.quote; card.append(q); }
    box.prepend(card);
  } else { card.style.animation = "none"; card.offsetHeight; card.style.animation = ""; }
  const srcs = card.querySelector(".srcs"); srcs.innerHTML = "";
  [["swaig", "sidecar AI"], ["local", "keyword match"]].forEach(([k, label]) => {
    const s = document.createElement("span");
    s.className = "badge" + ((ev.sources || []).includes(k) ? " on" : ""); s.textContent = label;
    srcs.append(s);
  });
}

function chips(m, c) {
  const el = $("chips"); el.innerHTML = "";
  const add = t => { const s = document.createElement("span"); s.className = "chip"; s.textContent = t; el.append(s); };
  if (m.first_utterance_ts && m.last_utterance_ts)
    add(Math.round((m.last_utterance_ts - m.first_utterance_ts) / 1e6) + "s of talk");
  if (m.customer_turns != null) add(m.customer_turns + " caller turns");
  if (m.agent_turns != null) add(m.agent_turns + " rep turns");
  if (m.customer_words != null) add(m.customer_words + " caller words");
  if (m.customer_avg_confidence != null)
    add(Math.round(m.customer_avg_confidence * 100) + "%% caller transcription confidence");
}

function renderCalls() {
  const el = $("calls"); el.innerHTML = "";
  const list = [...calls.values()].sort((a, b) => b.started_at - a.started_at);
  if (list.length < 2) return;
  list.forEach(c => {
    const b = document.createElement("button");
    b.className = c.call_id === selected ? "sel" : "";
    const when = new Date(c.started_at * 1000).toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"});
    b.textContent = (c.ended_at || c.simulated ? "" : "● ") + (c.simulated ? "typed lines" : c.caller || "call") + " · " + when;
    b.onclick = () => { follow = false; select(c.call_id); };
    el.append(b);
  });
}

let connected = false;
function renderStatus() {
  const c = calls.get(selected);
  const live = c && !c.ended_at && !c.simulated;
  $("dot").className = "dot " + (live ? "live" : connected ? "ok" : "");
  $("status").textContent = !connected ? "reconnecting…" :
    live ? "LIVE · " + (c.caller || "caller") + " · " + clock(c, Date.now() / 1000) :
    "listening for calls";
}
setInterval(renderStatus, 1000);

function connect() {
  const es = new EventSource("/live/stream");
  es.addEventListener("snapshot", e => {
    connected = true; calls.clear();
    const snap = JSON.parse(e.data);
    snap.calls.forEach(c => {
      calls.set(c.call_id, {call_id: c.call_id, caller: c.caller, simulated: c.simulated,
        started_at: c.started_at, ended_at: c.ended_at, events: c.events});
    });
    const latest = [...calls.values()].sort((a, b) => b.started_at - a.started_at)[0];
    selected = latest ? latest.call_id : null; redraw();
  });
  es.onmessage = e => apply(JSON.parse(e.data), true);
  es.onopen = () => { connected = true; renderStatus(); };
  es.onerror = () => { connected = false; renderStatus(); };
}
connect();

async function say() {
  const text = $("say").value.trim(); if (!text) return;
  $("sayBtn").disabled = true; follow = true;
  if (selected !== "simulated") select("simulated");
  try {
    await fetch("/simulate", {method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({text, final: true})});
    $("say").value = "";
  } finally { $("sayBtn").disabled = false; }
}
$("sayBtn").onclick = say;
$("say").addEventListener("keydown", e => { if (e.key === "Enter") say(); });
})();
</script>""" % names
