"""The manager's page.

**The direction: back of house, not front of house.** "Coffee shop themed" pulls hard
towards cream, a high-contrast serif and a terracotta accent — which is both the default
answer to this brief and one of the looks every AI-designed page currently converges on.
It is also wrong for the user. This manager is not a customer enjoying a flat white; they
are behind the counter at 8am on graduation Saturday looking at a POS terminal and a
ticket rail. So the page is built from *that* world: dark terminal ground, receipt paper,
monospace, and a stamp.

**The signature element** is the ticket. Every time the agent runs something — a sandbox
command, a spreadsheet read — a receipt prints into the conversation showing what it did.
The approval moment is a docket on the same paper, and approving it lands a stamp. That
is the one place the design spends any boldness; everything else stays quiet.

The docket is not built by parsing the agent's prose. It is rendered from the arguments
of the actual `propose_todo_tasks` call, so what the manager approves is literally what
the tool recorded.

Rendering is `marked` + `DOMPurify`. Sheet contents reach this page as agent text, so
markdown goes through a sanitizer before it goes anywhere near innerHTML.
"""

from __future__ import annotations

from .config import get_settings
from .sandbox import sandbox_available

_PAGE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Back of House — graduation weekend</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Archivo:wght@500;600;700&family=IBM+Plex+Mono:wght@400;500;600&display=swap" rel="stylesheet">
<style>
  :root {
    --ground:  #12161A;
    --raised:  #1A2026;
    --paper:   #F2EFE9;
    --amber:   #E8A33D;
    --stamp:   #C0392B;
    --muted:   #8A9199;
    --ink:     #12161A;
    --rule:    #262E36;
    --sans: "Archivo", system-ui, -apple-system, sans-serif;
    --mono: "IBM Plex Mono", ui-monospace, "SF Mono", Menlo, monospace;
    color-scheme: dark;
  }
  * { box-sizing: border-box; }
  html, body { height: 100%; }
  body {
    margin: 0; display: flex; background: var(--ground); color: #E6E9EC;
    font-family: var(--sans); font-size: 15px; line-height: 1.55;
  }

  /* --- rail --------------------------------------------------------------- */
  .rail {
    width: 264px; flex: none; border-right: 1px solid var(--rule);
    padding: 22px 20px; display: flex; flex-direction: column; gap: 26px;
    background: var(--raised);
  }
  .mark { font-weight: 700; font-size: 15px; letter-spacing: .14em; text-transform: uppercase; }
  .mark span { color: var(--amber); }
  .tagline { color: var(--muted); font-size: 13px; margin-top: 6px; }
  .facts { margin: 0; font-family: var(--mono); font-size: 12px; }
  .facts dt { color: var(--muted); text-transform: uppercase; letter-spacing: .1em; font-size: 10px; }
  .facts dd { margin: 2px 0 12px; word-break: break-all; }
  .runtime { display: inline-flex; align-items: center; gap: 6px; }
  .dot { width: 7px; height: 7px; border-radius: 50%; background: var(--amber); }
  .dot.local { background: var(--stamp); }
  .hint { font-size: 13px; color: var(--muted); border-top: 1px solid var(--rule); padding-top: 18px; }
  .hint b { color: #E6E9EC; font-weight: 600; display: block; margin-bottom: 6px; }

  /* --- conversation ------------------------------------------------------- */
  main { flex: 1; display: flex; flex-direction: column; min-width: 0; }
  header {
    padding: 18px 28px; border-bottom: 1px solid var(--rule);
    display: flex; align-items: baseline; gap: 14px;
  }
  header h1 { margin: 0; font-size: 17px; font-weight: 600; letter-spacing: -.01em; }
  header .when { color: var(--muted); font-family: var(--mono); font-size: 12px; }
  #log { flex: 1; overflow-y: auto; padding: 26px 28px 12px; }
  .turn { max-width: 760px; margin: 0 auto 20px; }
  .who {
    font-family: var(--mono); font-size: 10px; letter-spacing: .16em;
    text-transform: uppercase; color: var(--muted); margin-bottom: 7px;
  }
  .said.me { color: #E6E9EC; }
  .said.agent :is(p, ul, ol) { margin: 0 0 .7em; }
  .said.agent :is(ul, ol) { padding-left: 1.15em; }
  .said.agent strong { color: var(--amber); font-weight: 600; }
  .said.agent code {
    font-family: var(--mono); font-size: .9em; background: #0D1114;
    padding: 1px 5px; border-radius: 3px;
  }
  .empty { color: var(--muted); max-width: 760px; margin: 0 auto; }
  .empty p { margin: 0 0 .6em; }

  /* --- the ticket: the signature element ---------------------------------- */
  .ticket {
    background: var(--paper); color: var(--ink); font-family: var(--mono);
    font-size: 12px; line-height: 1.5; max-width: 760px; margin: 0 auto 20px;
    padding: 13px 16px 18px; position: relative;
    /* torn-off bottom edge, the way a receipt leaves the printer */
    -webkit-mask: linear-gradient(#000 0 0) top/100% calc(100% - 7px) no-repeat,
      repeating-linear-gradient(-45deg, #000 0 6px, transparent 6px 12px) bottom/100% 7px repeat-x;
    mask: linear-gradient(#000 0 0) top/100% calc(100% - 7px) no-repeat,
      repeating-linear-gradient(-45deg, #000 0 6px, transparent 6px 12px) bottom/100% 7px repeat-x;
    animation: feed .34s cubic-bezier(.2, .7, .3, 1) both;
  }
  @keyframes feed { from { opacity: 0; transform: translateY(-9px); } }
  .ticket .head {
    display: flex; justify-content: space-between; gap: 12px;
    border-bottom: 1px dashed #C3BDB1; padding-bottom: 7px; margin-bottom: 9px;
    text-transform: uppercase; letter-spacing: .1em; font-size: 10px; color: #6B655C;
  }
  .ticket pre {
    margin: 0; white-space: pre-wrap; word-break: break-word;
    font-family: var(--mono); font-size: 12px;
  }
  .ticket .status { font-weight: 600; }
  .ticket .status.err { color: var(--stamp); }

  /* --- the docket: the approval moment ------------------------------------ */
  .docket { padding-bottom: 16px; }
  .docket h2 {
    font-family: var(--mono); font-size: 11px; letter-spacing: .16em;
    text-transform: uppercase; margin: 0 0 10px; color: #6B655C;
  }
  .docket ol { margin: 0 0 14px; padding-left: 1.3em; }
  .docket li { margin-bottom: 8px; }
  .docket .cat {
    display: inline-block; border: 1px solid #C3BDB1; padding: 0 5px;
    font-size: 10px; letter-spacing: .08em; text-transform: uppercase; margin-right: 6px;
  }
  .docket .ref { display: block; margin-top: 3px; color: #6B655C; font-size: 11px; }
  .ticket details { margin-top: 7px; }
  .ticket summary {
    cursor: pointer; font-size: 10px; letter-spacing: .1em; text-transform: uppercase;
    color: #6B655C; user-select: none;
  }
  .ticket summary:focus-visible { outline: 2px solid var(--amber); outline-offset: 2px; }
  .ticket details pre {
    margin-top: 7px; padding-top: 7px; border-top: 1px dashed #C3BDB1;
    max-height: 320px; overflow: auto;
  }
  .docket .acts { display: flex; gap: 10px; align-items: center; }
  .btn {
    font-family: var(--mono); font-size: 12px; letter-spacing: .08em;
    text-transform: uppercase; padding: 8px 16px; border: 1px solid var(--ink);
    background: transparent; color: var(--ink); cursor: pointer;
  }
  .btn.go { background: var(--stamp); border-color: var(--stamp); color: var(--paper); font-weight: 600; }
  .btn:hover { opacity: .82; }
  .btn:focus-visible { outline: 2px solid var(--amber); outline-offset: 2px; }
  .docket.done .acts { display: none; }
  .stamped {
    display: none; border: 2px solid var(--stamp); color: var(--stamp);
    font-weight: 700; letter-spacing: .18em; text-transform: uppercase;
    padding: 5px 12px; transform: rotate(-4deg); width: fit-content; font-size: 12px;
  }
  .docket.done .stamped { display: block; }

  /* --- composer ----------------------------------------------------------- */
  form {
    border-top: 1px solid var(--rule); padding: 16px 28px 20px;
    display: flex; gap: 12px; max-width: 816px; width: 100%; margin: 0 auto;
  }
  textarea {
    flex: 1; resize: none; background: var(--raised); border: 1px solid var(--rule);
    color: inherit; font: inherit; padding: 11px 13px; min-height: 46px; max-height: 190px;
  }
  textarea:focus-visible { outline: 2px solid var(--amber); outline-offset: -1px; border-color: transparent; }
  form .btn { background: var(--amber); border-color: var(--amber); color: var(--ink); font-weight: 600; align-self: flex-end; }
  form .btn[disabled] { opacity: .4; cursor: not-allowed; }
  .status-line {
    max-width: 816px; margin: 0 auto; padding: 0 28px 10px;
    font-family: var(--mono); font-size: 11px; color: var(--muted); min-height: 16px;
  }
  .status-line.warn { color: var(--stamp); }

  @media (max-width: 720px) {
    body { flex-direction: column; }
    .rail { width: auto; flex-direction: row; flex-wrap: wrap; gap: 18px; padding: 14px 18px; }
    .rail .hint { display: none; }
    #log, header, form, .status-line { padding-left: 18px; padding-right: 18px; }
  }
  @media (prefers-reduced-motion: reduce) { .ticket { animation: none; } }
</style>
</head>
<body>
<aside class="rail">
  <div>
    <div class="mark">Back of <span>House</span></div>
    <div class="tagline">Graduation weekend prep</div>
  </div>
  <dl class="facts">
    <dt>Sheet</dt><dd>__SHEET__</dd>
    <dt>Reading</dt><dd>__POS_TAB__</dd>
    <dt>Writing</dt><dd>__TODO_TAB__</dd>
    <dt>Code runs in</dt>
    <dd class="runtime"><span class="dot __RUNTIME_CLASS__"></span>__RUNTIME__</dd>
  </dl>
  <div class="hint">
    <b>Try this</b>
    Paste the ceremony schedule and ask me to compare it with last year's takings.
  </div>
</aside>

<main>
  <header>
    <h1>Graduation weekend</h1>
    <span class="when">Sat 13 – Sun 14 June</span>
  </header>

  <div id="log">
    <div class="empty" id="empty">
      <p>Last year's hourly sales are in <b>__POS_TAB__</b>. Give me this year's ceremony
      times and I'll work out where the queues will build and what to do about them.</p>
      <p>I'll show you the tasks before anything goes in your sheet.</p>
    </div>
  </div>

  <div class="status-line" id="status"></div>

  <form id="composer">
    <textarea id="input" rows="1" placeholder="Paste the ceremony schedule, or ask what last year looked like…" autofocus></textarea>
    <button class="btn" id="send" type="submit">Send</button>
  </form>
</main>

<script src="https://cdn.jsdelivr.net/npm/marked@12.0.2/marked.min.js"></script>
<script src="https://cdn.jsdelivr.net/npm/dompurify@3.1.6/dist/purify.min.js"></script>
<script>
const log = document.getElementById('log');
const statusLine = document.getElementById('status');
const input = document.getElementById('input');
const sendBtn = document.getElementById('send');
const form = document.getElementById('composer');

let socket, agentTurn = null, busy = false;

function setStatus(text, warn) {
  statusLine.textContent = text || '';
  statusLine.classList.toggle('warn', !!warn);
}
function scroll() { log.scrollTop = log.scrollHeight; }
function clearEmpty() { const e = document.getElementById('empty'); if (e) e.remove(); }

function addTurn(who, cls) {
  clearEmpty();
  const wrap = document.createElement('div');
  wrap.className = 'turn';
  wrap.innerHTML = '<div class="who"></div><div class="said ' + cls + '"></div>';
  wrap.querySelector('.who').textContent = who;
  log.appendChild(wrap);
  scroll();
  return wrap.querySelector('.said');
}

// Human-readable names. The manager should never read a function identifier.
const TOOL_LABEL = {
  execute_sandbox_command: 'Ran code in the sandbox',
  read_spreadsheet_values: 'Read the spreadsheet',
  propose_todo_tasks: 'Drafted tasks',
  approve_pending_tasks: 'Recorded your approval',
  decline_pending_tasks: 'Discarded the draft',
  create_spreadsheet_tab: 'Checked the TODO tab',
  update_spreadsheet_values: 'Updated cells',
  append_approved_tasks: 'Wrote the tasks'
};

// A receipt, not a code listing. The manager wants to know work happened, not to read
// fifty lines of generated Python -- the persona says never show them code unless they
// ask, and a ticket that dumps the whole command asks on their behalf.
function summarise(name, args) {
  if (name === 'execute_sandbox_command') {
    const cmd = args.command || '';
    const lines = cmd.split(String.fromCharCode(10)).length;
    // indexOf, not a regex. A backslash escape here was silently turned into a
    // literal backspace byte in transit. That is still valid regex, so it parsed,
    // every syntax check passed, and every Python analysis was labelled 'shell'.
    // No escapes in this expression means nothing left to corrupt.
    const lang = cmd.indexOf('python') >= 0 ? 'Python' : 'shell';
    const unit = lines === 1 ? ' line' : ' lines';
    return {short: lang + ' · ' + lines + unit, full: cmd};
  }
  return {short: args.range_name || args.tab_name || '', full: ''};
}

function addTicket(name, args) {
  clearEmpty();
  const el = document.createElement('div');
  el.className = 'ticket';
  el.innerHTML = '<div class="head"><span></span><span></span></div>';
  el.querySelector('.head span:first-child').textContent = TOOL_LABEL[name] || name;
  el.querySelector('.head span:last-child').textContent =
    new Date().toLocaleTimeString([], {hour: '2-digit', minute: '2-digit'});

  const {short, full} = summarise(name, args);
  if (short) {
    const line = document.createElement('pre');
    line.textContent = short;
    el.appendChild(line);
  }
  if (full) {
    const box = document.createElement('details');
    const sum = document.createElement('summary');
    sum.textContent = 'Show the code';
    const pre = document.createElement('pre');
    pre.textContent = full.length > 4000 ? full.slice(0, 4000) + ' …' : full;
    box.appendChild(sum);
    box.appendChild(pre);
    el.appendChild(box);
  }
  log.appendChild(el);
  scroll();
  return el;
}

function addDocket(tasks) {
  clearEmpty();
  const el = document.createElement('div');
  el.className = 'ticket docket';
  const items = tasks.map(t => {
    const li = document.createElement('li');
    const cat = document.createElement('span');
    cat.className = 'cat';
    cat.textContent = t.category || 'Task';
    li.appendChild(cat);
    li.appendChild(document.createTextNode(t.task || ''));
    // Ceremony is one of the four columns about to be written. Approving three of four
    // fields sight-unseen would undercut the point of showing the list at all.
    if (t.ceremony) {
      const ref = document.createElement('span');
      ref.className = 'ref';
      ref.textContent = t.ceremony;
      li.appendChild(ref);
    }
    return li.outerHTML;
  }).join('');
  el.innerHTML =
    '<div class="head"><span>Proposed tasks</span><span>Awaiting approval</span></div>' +
    '<h2>Add to __TODO_TAB__?</h2><ol>' + items + '</ol>' +
    '<div class="acts"><button class="btn go" type="button">Approve</button>' +
    '<button class="btn" type="button">Not yet</button></div>' +
    '<div class="stamped">Approved</div>';
  const [yes, no] = el.querySelectorAll('button');
  yes.onclick = () => { el.classList.add('done'); send('Yes, please add them.'); };
  no.onclick = () => {
    el.classList.add('done');
    el.querySelector('.stamped').textContent = 'Declined';
    el.querySelector('.stamped').style.display = 'block';
    send('No, don\'t add them.');
  };
  log.appendChild(el);
  scroll();
}

function connect() {
  socket = new WebSocket((location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + '/ws');
  socket.onopen = () => setStatus('');
  socket.onclose = () => { setStatus('Connection dropped. Reconnecting…', true); setTimeout(connect, 1500); };
  socket.onmessage = (ev) => {
    const msg = JSON.parse(ev.data);
    if (msg.type === 'tool_call') {
      if (msg.name === 'propose_todo_tasks') addDocket(msg.args.tasks || []);
      else addTicket(msg.name, msg.args || {});
      setStatus(TOOL_LABEL[msg.name] || msg.name);
    } else if (msg.type === 'text' || msg.type === 'error') {
      if (!agentTurn) agentTurn = addTurn('Assistant', 'agent');
      agentTurn.dataset.raw = (agentTurn.dataset.raw || '') + msg.text;
      agentTurn.innerHTML = DOMPurify.sanitize(marked.parse(agentTurn.dataset.raw));
      scroll();
    } else if (msg.type === 'done') {
      agentTurn = null; busy = false; sendBtn.disabled = false; setStatus('');
    }
  };
}

function send(text) {
  if (!text.trim() || busy || !socket || socket.readyState !== 1) return;
  addTurn('You', 'me').textContent = text;
  socket.send(JSON.stringify({message: text}));
  busy = true; sendBtn.disabled = true; setStatus('Working…');
}

form.onsubmit = (e) => { e.preventDefault(); const v = input.value; input.value = ''; input.style.height = 'auto'; send(v); };
input.oninput = () => { input.style.height = 'auto'; input.style.height = Math.min(input.scrollHeight, 190) + 'px'; };
input.onkeydown = (e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); form.requestSubmit(); } };
connect();
</script>
</body>
</html>
"""


def render_page() -> str:
    """The chat page, with the shop's actual configuration filled in.

    Substitution is by token rather than `str.format`, because the page is mostly CSS and
    JavaScript and doubling every brace to satisfy the formatter would make it unreadable.
    """
    settings = get_settings()
    sheet = settings.spreadsheet_id or "not configured"
    if len(sheet) > 22:
        sheet = sheet[:10] + "…" + sheet[-8:]

    in_sandbox = sandbox_available()
    replacements = {
        "__SHEET__": sheet,
        "__POS_TAB__": settings.pos_tab,
        "__TODO_TAB__": settings.todo_tab,
        "__RUNTIME__": "Cloud Run sandbox" if in_sandbox else "This host (no sandbox)",
        "__RUNTIME_CLASS__": "" if in_sandbox else "local",
    }
    page = _PAGE
    for token, value in replacements.items():
        page = page.replace(token, value)
    return page
