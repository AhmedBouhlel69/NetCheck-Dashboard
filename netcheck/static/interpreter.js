// Adaptive dock, movable window and full-page view for the same chart snapshot.
(() => {
const icons = {
  chart:"M3 20h18M3 14l5-6 5 5 7-9m-6 0h6v6",
  dock:"M4 4h16v16H4zM14 4v16", float:"M14 4h6v6m0-6-9 9M10 4H4v16h16v-6",
  expand:"M9 4H4v5m11-5h5v5M4 15v5h5m11-5v5h-5",
  restore:"M4 9h5V4m6 0v5h5M4 15h5v5m6 0v-5h5",
  close:"m6 6 12 12M6 18 18 6", send:"M12 20V4m-7 7 7-7 7 7",
  refresh:"M4 11a8 8 0 1 1 1.6 6M4 5v6h6", locate:"M12 2v5m0 10v5M2 12h5m10 0h5M12 5a7 7 0 1 0 .01 0",
  back:"m10 5-7 7 7 7M3 12h18", tick:"m5 12 4 4L19 6", stop:"M7 7h10v10H7z",
  spark:"M10 3c1 6 2 7 8 8-6 1-7 2-8 8-1-6-2-7-8-8 6-1 7-2 8-8ZM19 2v5m-2.5-2.5h5M19 16v6m-3-3h6",
  report:"M7 3h7l5 5v13H7zM14 3v5h5M10 13h6M10 17h6",
  down:"m6 9 6 6 6-6"
};
const icon = (k, state) => '<svg viewBox="0 0 24 24" aria-hidden="true"' +
  (state ? ` data-glyph="${state}"` : "") + '><path d="' + icons[k] + '"/></svg>';
const tool = (id,label,k=id) => '<button type="button" data-ip="' + id + '" aria-label="' + label + '" title="' + label + '">' + icon(k) + '</button>';
const win = document.createElement("aside");
win.id = "ipWindow"; win.hidden = true;
win.setAttribute("aria-label","Theta Assistant");
win.innerHTML = `
  <div class="ip-head">
    <i>${icon("spark")}</i><div class="ip-title"><strong tabindex="-1">Assistant</strong></div>
    <div class="ip-tools">${tool("report","Report for the past 7 days")}${tool("mode","Float panel","float")}<button type="button" data-ip="expand" data-icon-state="idle" aria-label="Full screen" title="Full screen">
        <span class="icon-swap" aria-hidden="true">${icon("expand", "idle")}${icon("restore", "active")}</span>
      </button>${tool("min","Minimize: keep this conversation going","down")}${tool("close","Close and end this conversation")}</div>
  </div>
  <button type="button" class="ip-resume" data-ip="resume">${icon("chart")} Back to the Assistant</button>
  <div class="ip-body"></div>
  <div class="ip-foot"></div>
  <div class="ip-resize" aria-hidden="true" title="Drag to resize"></div>`;
document.body.append(win);
const find = sel => win.querySelector(sel);
const main = find(".ip-body"), foot = find(".ip-foot");
const fab = document.querySelector(".an-fab");
const stateKey = "netcheck.interpreter";
const narrow = () => innerWidth < 1050;
const phone = () => innerWidth <= 700;
const clamp = (v,a,b) => Math.min(Math.max(v,a),b);
let mode = "dock", full = false, box, page = false, snapshot = null, request, timer;
let selected = new Set(), cards = [], signature = "", marked = [], parked = null, asked = [], kept = false;
const FAB_TITLE = fab.title;
try {
  const s = JSON.parse(localStorage.getItem(stateKey));
  if (s?.mode === "float") mode = "float";
  if (s?.box && ["x","y","w","h"].every(k => Number.isFinite(s.box[k]))) box = s.box;
} catch {}
function save() {
  try { localStorage.setItem(stateKey,JSON.stringify({mode,box})); } catch {}
}
function layout() {
  const active = full ? "full" : phone() ? "sheet" : narrow() ? "float" : mode;
  win.dataset.layout = active;
  document.body.classList.toggle("ip-docked", active === "dock" && !win.hidden);
  document.body.classList.toggle("ip-expanded", full && !win.hidden);
  const bg = document.querySelector(".shell");
  if (bg) bg.inert = full && !win.hidden;
  // One button for the two layouts: it always shows the one a click switches to.
  const switcher = find('[data-ip="mode"]');
  const toFloat = mode === "dock";
  switcher.hidden = narrow() || phone();
  switcher.innerHTML = icon(toFloat ? "float" : "dock");
  switcher.title = toFloat ? "Float panel" : "Dock panel";
  switcher.setAttribute("aria-label", switcher.title);
  const expand = find('[data-ip="expand"]');
  expand.dataset.iconState = full ? "active" : "idle";
  expand.title = full ? "Restore panel" : "Full screen";
  expand.setAttribute("aria-label",expand.title);
  if (active === "float") {
    const g = box || {x:innerWidth - 416,y:80,w:400,h:Math.min(690,innerHeight - 100)};
    const w = clamp(g.w,340,innerWidth-16), h = clamp(g.h,360,innerHeight-16);
    const x = clamp(g.x,8,innerWidth-w-8), y = clamp(g.y,8,innerHeight-h-8);
    Object.assign(win.style,{left:x+"px",top:y+"px",width:w+"px",height:h+"px"});
  } else win.removeAttribute("style");
  paintMarks();
}
const motion = () => window.NC?.assistantMotion;
function drag(handle, resize) {
  handle.addEventListener("pointerdown",e => {
    if (win.dataset.layout !== "float" || e.button !== 0 || e.target.closest("button")) return;
    e.preventDefault();
    const start = win.getBoundingClientRect();
    handle.setPointerCapture(e.pointerId);
    // Moving the window wobbles it like jelly (assistant-motion.js); resizing does not.
    const jelly = !resize && motion()?.wobble(win, e.clientX - start.x, e.clientY - start.y);
    handle.onpointermove = t => {
      const dx = t.clientX-e.clientX, dy = t.clientY-e.clientY;
      box = resize ? {x:start.x,y:start.y,w:clamp(start.width+dx,340,innerWidth-start.x-8),h:clamp(start.height+dy,360,innerHeight-start.y-8)}
        : {x:clamp(start.x+dx,8,innerWidth-start.width-8),y:clamp(start.y+dy,8,innerHeight-start.height-8),w:start.width,h:start.height};
      layout();
      jelly?.at(box.x, box.y);
    };
    handle.onlostpointercapture = () => { handle.onpointermove = null; jelly?.release(); save(); };
  });
}
drag(find(".ip-head"), false); drag(find(".ip-resize"), true);
addEventListener("resize", () => { if (!win.hidden) layout(); });
function clearMarks() {
  for (const el of marked) {
    el.classList.remove("ip-target","ip-picked","ip-peak");
    el.removeAttribute("data-pin"); el.style.removeProperty("--ip-peak");
    el.querySelectorAll(".ip-spot").forEach(x => x.classList.remove("ip-spot"));
  }
  marked = [];
}
function paintMarks() {
  clearMarks();
  if (win.hidden || full) return;
  const chosen = snapshot?.cards || cards.filter(c => c.rows && (page || selected.has(c.id)));
  for (const c of cards) {
    const el = c.el, i = chosen.findIndex(v => v.id === c.id);
    if (!el.isConnected || (!c.rows && i < 0) || (snapshot && i < 0)) continue;
    marked.push(el);
    el.classList.add("ip-target");
    if (i >= 0) el.classList.add("ip-picked");
    el.dataset.pin = i < 0 ? "+" : i+1;
    if (!snapshot || i < 0) continue;
    const {day,cell} = chosen[i], p = el.ncPlot;
    const focus = snapshot.focus;
    const mark = focus?.paired ? focus.mark : focus?.card === chosen[i] ? focus.row?.mark : chosen[i].mark;
    if (mark != null && p && p.times.some(t => +t === mark)) {
      const step = p.step || 0, from = +p.times[0], to = +p.times.at(-1) + step;
      if (to > from) {
        const frac = (mark + step/2 - from) / (to-from);
        el.style.setProperty("--ip-peak","calc(" + frac*100 + "% + " + (p.left - frac*(p.left+p.right)) + "px)");
        el.classList.add("ip-peak");
      }
    }
    if (day) el.querySelector('[data-day="' + day + '"]')?.classList.add("ip-spot");
    if (cell != null) el.querySelectorAll(".hm-c")[cell]?.classList.add("ip-spot");
  }
}
function scan(force=false) {
  if (win.hidden || snapshot) return;
  const fresh = NC.chartReader.list();
  const sig = fresh.map(c => c.id + (c.rows ? "+" : "-")).join();
  const changed = cards.some((c,i) => fresh[i]?.el !== c.el);
  cards = fresh;
  if (force || sig !== signature || changed) {
    signature = sig;
    selected = new Set([...selected].filter(id => cards.some(c => c.id === id && c.rows)));
    picker();
  }
}
function picker() {
  const ready = cards.filter(c => c.rows);
  const count = page ? ready.length : selected.size;
  const label = page ? "Interpret page" : count > 1 ? "Compare " + count + " charts" : "Interpret chart";
  const oldFocus = document.activeElement?.dataset.pick;
  main.innerHTML = `<div class="ip-pick">
    ${parked ? `<button data-ip="back" class="ip-backchat">${icon("back")} Back to chat</button>` : ""}
    <div class="ip-scope"><button data-ip="chosen" aria-pressed="${!page}">Select charts</button><button data-ip="page" aria-pressed="${page}">Entire page</button></div>
    ${cards.length ? `<h3>${page ? "Read this page" : "What should I read?"}</h3>
      <p>${!ready.length ? "Waiting for chart readings on this page." : page ? "Includes all charts with readings on the current tab, even below the fold." : "Pick charts here or on the page. Select several to compare them."}</p>
      <div class="ip-row"><b>${count} selected</b>${!page && count ? '<button data-ip="clear">Clear</button>' : ""}</div>
      <div class="ip-options">${cards.map(c => {
        const on = !!c.rows && (page || selected.has(c.id));
        return `<button data-pick="${c.id}" aria-pressed="${on}" ${!c.rows ? "disabled" : ""}>
          <i>${on ? icon("tick") : ""}</i><span>${esc(c.title)}</span>${c.rows ? "" : "<small>No data</small>"}</button>`;
      }).join("")}</div>`
      : `<div class="ip-blank">${icon("chart")}<h3>No charts on this tab</h3><p>Try a page with measurements, or ask about your network and your history.</p>
      <a href="#insights/lag">Latency & throughput</a><a href="#reliability">Reliability</a>${parked ? '<button data-ip="back">Back to chat</button>' : ""}</div>`}
    </div>`;
  foot.hidden = !cards.length;
  foot.innerHTML = `<button class="ip-go" data-ip="run" ${count ? "" : "disabled"}>${icon("spark")}${label}</button>
    <small>Chart summaries and questions stay on this PC. Names of devices are replaced by letters before the model sees them.</small>`;
  if (oldFocus) find('[data-pick="' + oldFocus + '"]')?.focus({preventScroll:true});
  paintMarks();
}
function pick(id) {
  if (snapshot || !cards.some(c => c.id === id && c.rows)) return;
  if (page) { selected = new Set(cards.filter(c => c.rows).map(c => c.id)); page = false; }
  if (selected.has(id)) selected.delete(id); else selected.add(id);
  picker();
}
document.addEventListener("click", e => {
  if (win.hidden || snapshot || full || e.target.closest("a,button,input,select,summary,textarea")) return;
  const el = e.target.closest(".ip-target");
  if (el) { e.preventDefault(); e.stopPropagation(); pick(el.id); }
},true);
function cancel() { request?.abort(); request = null; }
// The server remembers a conversation (readings in focus, what was said, an open question) under this id until the
// snapshot is left or the panel closes; it is a random token, never anything about the network.
const newId = () => (crypto.randomUUID?.() || (Math.random().toString(36).slice(2) + Date.now().toString(36))).replace(/[^A-Za-z0-9_-]/g, "").padEnd(12, "x");
function endConversation() {
  if (!snapshot?.conversation) return;
  const id = snapshot.conversation; snapshot.conversation = null;
  navigator.sendBeacon?.("/api/agent/chat/end", new Blob([JSON.stringify({id})], {type:"application/json"}));
}
// While the panel is open the model stays loaded; the heartbeat lets the server stop holding it if this tab goes away.
let holdTimer;
function hold(open) {
  clearInterval(holdTimer);
  const body = JSON.stringify({open});
  fetch("/api/agent/assistant", {method:"POST", headers:{"Content-Type":"application/json"}, body, keepalive:true}).catch(() => {});
  if (open) holdTimer = setInterval(() => { if (!win.hidden) hold(true); }, 240000);
}
addEventListener("pagehide", () => { if (!win.hidden) navigator.sendBeacon?.("/api/agent/assistant", new Blob([JSON.stringify({open:false})], {type:"application/json"})); });
function reset() {
  win.classList.remove("ip-peek");
  cancel(); endConversation(); endParked(); snapshot = null; parked = null; selected.clear(); page = false; clearMarks();
}
function endParked() {
  const id = parked?.snapshot?.conversation;
  if (id) navigator.sendBeacon?.("/api/agent/chat/end", new Blob([JSON.stringify({id})], {type:"application/json"}));
}
// The chat is the panel's home: with no charts picked it answers from Theta's history; picked charts join the same chat.
function startChat(quiet = false) {
  cancel();
  snapshot = {cards:[], readings:[], history:[], captured:Date.now(), job:null, conversation:newId(), empty:true};
  buildChat("");
  if (quiet) { snapshot.briefed = pageName(); prompts(); } else brief();
}
// What was said so far as HTML, without an answer that is still being written (it would never finish in a copy).
function threadHtml(nodes) {
  const box = nodes.map(n => n.querySelector?.(".ip-thread") || (n.matches?.(".ip-thread") ? n : null)).find(Boolean);
  if (!box) return "";
  const copy = box.cloneNode(true);
  copy.querySelectorAll(".ip-turn").forEach(t => { if (t.querySelector(".ip-reading")) t.remove(); });
  copy.querySelectorAll(".ip-old").forEach(o => o.removeAttribute("inert"));
  return copy.innerHTML;
}
function park() {
  if (!snapshot) return;
  cancel();
  parked = {snapshot, main:[...main.childNodes], foot:[...foot.childNodes], hidden:foot.hidden};
  snapshot = null; clearMarks();
  scan(true); main.scrollTop = 0;
}
function unpark() {
  if (!parked) return;
  snapshot = parked.snapshot;
  main.replaceChildren(...parked.main); foot.replaceChildren(...parked.foot); foot.hidden = parked.hidden;
  parked = null; clearMarks(); paintMarks();
  if (!find(".ip-prompts")?.childElementCount && !request) prompts();
  find(".ip-foot input")?.focus({preventScroll:true});
}
// Minimize hides the panel and keeps the conversation: the thread, the picked charts and the server's memory of it stay, and
// the Assistant button (with a dot) brings it back as it was. Close ends the conversation.
// Both ways of leaving play the Magic Lamp: the window is drawn into the button, and is hidden when that ends.
let leaving = 0, going = false;
function vanish(after) {
  const id = ++leaving;
  going = true;
  const done = () => { if (id !== leaving) return; going = false; after?.(); win.hidden = true; layout(); };
  const m = motion();
  if (!m) return done();
  m.genie(win, fab, "out").then(done);
}
function minimize() {
  if (win.hidden || going) return;
  clearInterval(timer); kept = true; hold(false); vanish();
  fab.classList.remove("is-away"); fab.inert = false;
  fab.classList.add("has-session");
  fab.title = "Back to your conversation (/)"; fab.setAttribute("aria-label", "Assistant: back to your conversation");
  (fab.offsetWidth ? fab : document.getElementById("navMore"))?.focus({preventScroll:true});
}
function keptOff() {
  kept = false; fab.classList.remove("has-session"); fab.title = FAB_TITLE; fab.setAttribute("aria-label", "Assistant");
}
function close() {
  if (going || win.hidden && !kept) return;
  keptOff();
  clearInterval(timer); reset(); hold(false);
  if (win.hidden) { full = false; layout(); } else vanish(() => { full = false; });
  fab.classList.remove("is-away"); fab.inert = false;
  (fab.offsetWidth ? fab : document.getElementById("navMore"))?.focus({preventScroll:true});
}
addEventListener("nc:interpreter-close",close);
// The Assistant button, "/", and the old entry points all open the same panel. Reading charts opens it on the chart picker.
function open(opts = {}) {
  const was = (!win.hidden && !going) || kept;   // a minimized conversation is still the one that is open
  const appearing = win.hidden || going;   // already open: no animation, just focus
  leaving++; going = false; motion()?.stop();
  win.hidden = false; hold(true); keptOff();
  fab.classList.add("is-away"); fab.inert = true;
  layout();
  if (appearing) motion()?.genie(win, fab, "in");
  if (!was) { reset(); startChat(opts.quiet || opts.charts); }
  else if (!snapshot && parked && !opts.charts) unpark();
  if (opts.charts) park();
  if (!opts.charts) (find(".ip-foot input") || find("strong")).focus({preventScroll:true});
  else find("strong").focus({preventScroll:true});
  const thread = find(".ip-thread"); if (thread) thread.scrollTop = thread.scrollHeight;
  clearInterval(timer);
  timer = setInterval(() => {
    if (win.hidden || document.hidden || full && snapshot) return;
    if (!snapshot) scan();
    else {
      // Redraws replace chart contents while an answer is open.
      cards = cards.map(c => ({...c, el:document.getElementById(c.id) || c.el}));
      paintMarks();
    }
  }, 1500);
}
addEventListener("nc:assistant", () => open());
addEventListener("nc:analyst", () => open());
addEventListener("nc:interpreter", () => open({charts:true}));
addEventListener("nc:view",() => {
  if (win.hidden && !kept) return;
  if (snapshot && !snapshot.empty) leaveCharts();
  else if (snapshot) prompts();   // another page: its own suggestions
});
document.addEventListener("keydown", e => {
  if (e.key === "/" && !e.ctrlKey && !e.metaKey && !e.altKey && !e.target.closest("input, textarea, select, [contenteditable]")) {
    e.preventDefault();
    if (win.hidden) open(); else (find(".ip-foot input") || find("strong")).focus({preventScroll:true});
  }
});
document.addEventListener("keydown",e => {
  if (win.hidden) return;
  if (e.key === "Escape") {
    if (win.classList.contains("ip-peek")) { win.classList.remove("ip-peek"); return; }
    if (full) { full = false; layout(); } else minimize();   // Escape never throws a conversation away
  }
  if (full && e.key === "Tab") {
    const seq = [...win.querySelectorAll("button:not(:disabled),input,a")].filter(el => el.offsetWidth);
    if (e.shiftKey && document.activeElement === seq[0]) { e.preventDefault(); seq.at(-1)?.focus(); }
    if (!e.shiftKey && document.activeElement === seq.at(-1)) { e.preventDefault(); seq[0]?.focus(); }
  }
});

function sparkline(values) {
  if (!values?.length) return "";
  const seen = values.filter(Number.isFinite);
  if (seen.length < 2) return "";
  const lo = Math.min(...seen), hi = Math.max(...seen);
  let pen = false, d = "";
  values.forEach((v,i) => {
    if (!Number.isFinite(v)) { pen = false; return; }
    d += (pen ? "L" : "M") + (i*100/(values.length-1)).toFixed(1) + " " + (hi === lo ? 12 : 22-20*(v-lo)/(hi-lo)).toFixed(1);
    pen = true;
  });
  return '<svg aria-hidden="true" class="ip-spark" viewBox="-1 0 102 24" preserveAspectRatio="none"><path vector-effect="non-scaling-stroke" d="' + d + '"/></svg>';
}
function evidence(c,i) {
  return `<section class="ip-card">
    <button data-show="${c.id}" title="Show on page"><i>${i+1}</i>${esc(c.title)}${icon("locate")}</button>
    ${sparkline(c.trace)}
    ${c.rows.map(r => `<div class="ip-measure"><span>${esc(r.label)}</span><b>${esc(r.value)}</b>${r.detail ? "<small>" + esc(r.detail) + "</small>" : ""}</div>`).join("")}
    <details><summary>What to check</summary><p>${esc(c.check)}</p></details></section>`;
}
const pageName = () => location.hash.slice(1).split("/")[0] || "overview";
// Picked charts join the chat that is already open: what was said stays above, and the new readings come below it.
function run() {
  cancel();
  const chosen = NC.chartReader.list().filter(c => c.rows && (page || selected.has(c.id)));
  if (!chosen.length) { if (parked) unpark(); return; }
  const readings = NC.chartReader.observations(chosen);
  const carry = parked ? threadHtml(parked.main) : "";
  endConversation(); endParked();
  parked = null;
  snapshot = {cards:chosen, readings, history:[], captured:Date.now(), job:null, conversation:newId()};
  buildChat(carry, `Now reading ${chosen.length} chart${chosen.length === 1 ? "" : "s"}`);
  main.scrollTop = 0; paintMarks(); ask("");
}
// Back to a plain chat, keeping what was said, when the charts that were picked are left behind.
function leaveCharts() {
  const carry = threadHtml([main]);
  cancel(); endConversation(); clearMarks();
  snapshot = {cards:[], readings:[], history:[], captured:Date.now(), job:null, conversation:newId(), empty:true};
  buildChat(carry, "Charts closed: the history answers now");
  prompts();
}
function buildChat(carry, note) {
  const n = snapshot.cards.length;
  const stamp = new Date(snapshot.captured).toLocaleTimeString([], {hour:"2-digit",minute:"2-digit",second:"2-digit"});
  main.innerHTML = `<div class="ip-row ip-snap"><button data-ip="edit">${icon("chart")} ${n ? "Charts" : "Add charts"}</button>
    <button data-ip="sources" aria-expanded="false" ${n ? "" : "hidden"}>Evidence · ${n}</button>
    <small>${n ? stamp : "Your history"}</small>${tool(n ? "refresh" : "newchat", n ? "New snapshot and chat" : "New chat", "refresh")}</div>
    <div class="ip-results"><div class="ip-thread" role="log" aria-label="Conversation" aria-live="polite"></div>
    <div class="ip-evidence"><h3>Evidence <span>· ${n}</span></h3>${snapshot.cards.map(evidence).join("")}</div></div>`;
  if (carry) find(".ip-thread").innerHTML = `<div class="ip-old" inert>${carry}</div>${note ? `<div class="ip-divider">${esc(note)}</div>` : ""}`;
  foot.hidden = false;
  foot.innerHTML = `<div class="ip-prompts"></div>
    <form><input required maxlength="240" aria-label="Ask the Assistant" placeholder="${n ? "Ask about these charts or your history…" : "Ask about your connection, data, devices…"}" autocomplete="off" role="combobox" aria-expanded="false" aria-controls="ipComplete">
    <button type="submit" aria-label="Ask the Assistant">${icon("send")}</button><div class="ip-complete" id="ipComplete" role="listbox" hidden></div></form>
    <small>Local chat · Device names stay on this PC. ${n ? "Refreshing starts a new snapshot." : "Add charts to read them here."}</small>`;
  foot.querySelector("form").onsubmit = e => {
    e.preventDefault();
    const input = foot.querySelector("input"), q = input.value.trim();
    hideComplete();
    if (q && !request) { input.value = ""; ask(q); }
  };
  foot.querySelector("form button").addEventListener("click", e => { if (request) { e.preventDefault(); stop(); } });
  wireComplete();
}
// Stop: end the request here and the model call on the server; the half-written answer is never shown.
function stop() {
  if (!request) return;
  request.userStop = true;
  request.abort();
  fetch("/api/agent/interpret/stop", {method:"POST", keepalive:true}).catch(() => {});
}
function asking(on) {
  const b = foot.querySelector("form button");
  if (!b) return;
  b.innerHTML = icon(on ? "stop" : "send");
  b.setAttribute("aria-label", on ? "Stop" : "Ask the Assistant");
  b.title = on ? "Stop" : "";
  b.classList.toggle("ip-stop", on);
}
// A checked answer is shown at reading speed; code's own text (Ollama off) is shown at once.
let revealing = null;
function finishReveal() { revealing?.(); revealing = null; }
function reveal(p) {
  finishReveal();
  if (!p || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  const words = p.textContent.split(/(\s+)/).filter(Boolean);
  if (words.length < 7) return;
  p.innerHTML = words.map(w => w.trim() ? '<span class="ip-w">' + esc(w) + '</span>' : w).join("");
  const spans = [...p.children], step = Math.min(40, 2400 / spans.length);
  let i = 0;
  const done = () => { clearInterval(tick); spans.forEach(w => w.classList.add("on")); revealing = null; };
  const tick = setInterval(() => { spans[i++]?.classList.add("on"); if (i >= spans.length) done(); }, step);
  revealing = done;
  p.addEventListener("click", done, {once:true});
}
function showEvidence(on) {
  const b = find('[data-ip="sources"]');
  b.setAttribute("aria-expanded", String(on));
  b.textContent = on ? "Back to chat" : "Evidence · " + snapshot.cards.length;
  if (!snapshot.cards.length) return;
  find(".ip-results").classList.toggle("ip-show-sources",on);
}
function appendTurn(q) {
  showEvidence(false);
  const thread = find(".ip-thread");
  const turn = document.createElement("div");
  turn.className = "ip-turn";
  turn.innerHTML = (q ? '<div class="ip-q">' + esc(q) + '</div>' : "") +
    '<div class="ip-answer"><p class="ip-reading">Reading your charts…</p></div>';
  thread.append(turn); thread.scrollTop = thread.scrollHeight;
  return turn.querySelector(".ip-answer");
}
function focusReading(picked) {
  snapshot.focus = picked;
  find(".ip-evidence").querySelectorAll(".ip-card").forEach((el,i) => {
    const focus = picked?.card === snapshot.cards[i];
    el.classList.toggle("ip-focus",focus);
    const trace = focus && picked.row?.trace || snapshot.cards[i].trace;
    const old = el.querySelector(".ip-spark");
    if (old && trace) old.outerHTML = sparkline(trace);
    el.querySelectorAll(".ip-measure").forEach((m,j) => m.classList.toggle("ip-emphasis",picked?.row === snapshot.cards[i].rows[j]));
  });
  paintMarks();
}
function prompts() {
  const list = find(".ip-prompts");
  if (!list || !snapshot) return;
  list.innerHTML = "";
  if (snapshot.job && !snapshot.investigating) {
    list.innerHTML = '<button data-ask="What did the investigation find?">Explain findings</button>' +
      '<button data-ask="Which checks did Qwen choose?">Check order</button>';
  }
  if (!snapshot.investigating) {
    const r = snapshot.focus;
    // Only time-based, measured network readings have a point to investigate.
    const t = r?.mark ?? r?.row?.mark;
    if (t > 0 && t !== snapshot.job?.ms && t <= snapshot.captured && !["fcChart","hourChart","devChart","stChart"].includes(r.card.id)) {
      const label = new Date(t).toLocaleTimeString([], {hour:"2-digit",minute:"2-digit"});
      list.innerHTML += `<button data-investigate="${t}" title="Check recorded network conditions around this time">${icon("locate")} Investigate ${esc(label)}</button>`;
    }
  }
  const current = snapshot.focus, last = snapshot.history.at(-1)?.question || "";
  const suggest = (label, question, use) => {
    if (last === question && !use || list.childElementCount >= 4) return;
    const b = document.createElement("button");
    b.textContent = label; b.dataset.ask = question;
    if (use) b.dataset.use = use;
    list.append(b);
  };
  if (snapshot.empty && !snapshot.suggested?.length) { pageChips(list, suggest); return; }
  // What's worth asking next comes from the answer the code just planned (`suggest` in the reply); the page's own
  // guesses below are only for answers that carry none.
  if (snapshot.suggested?.length && !snapshot.job) {
    for (const s of snapshot.suggested) suggest(s.label, s.question, s.use);
  } else {
    if (current && !snapshot.job) {
      if (current.row?.uptime && current.card.rows.length > 1) {
        suggest("Compare uptime", "Compare my uptime across all periods");
      } else if (!current.paired && /^(lmLat|latChart|cnChart|hmHero|mobNow|mobChart|pingTbl|rtHealth|stHero|audBody)$/.test(current.card.id)) {
        if (!last) suggest("Is this good?", "Is this good?");
        else suggest("Why?", "Why is that?");
      } else if (current.row?.mark && !/when/i.test(last)) {
        suggest("When?", "When was that?");
      }
      if (snapshot.cards.length > 1) suggest("Compare", "Compare these charts");
      else if (current.card.rows.length > 1 && !current.row?.uptime) suggest("Compare", "Compare these readings");
    }
    suggest("Next check", "What should I check next?");
    if (current && !list.childElementCount) suggest("Explain", "What does that mean?");
  }
}
// Questions worth asking on this page (the Analyst's suggestions), and a briefing for it, when nothing has been asked yet.
async function pageChips(list, suggest) {
  const pg = pageName();
  try {
    if (snapshot.chipsFor !== pg) {
      const s = await NC.assistant.get("/api/analyst/suggest?page=" + encodeURIComponent(pg));
      snapshot.chips = s.questions || []; snapshot.chipsFor = pg; NC.assistant.topics = s.topics || NC.assistant.topics;
    }
  } catch { snapshot.chips = snapshot.chips || []; }
  if (!list.isConnected || list.childElementCount) return;
  if (snapshot.briefed !== pg) {
    const name = document.querySelector('#modnav a[data-mod="' + pg + '"] .nl')?.textContent || "this page";
    const b = document.createElement("button");
    b.textContent = "Brief me on " + name; b.dataset.brief = "1"; list.append(b);
  }
  for (const q of snapshot.chips || []) suggest(q, q);
}
async function brief() {
  if (!snapshot) return;
  const ctx = snapshot, pg = pageName();
  ctx.briefed = pg;
  const target = appendTurn("");
  target.innerHTML = '<p class="ip-reading">Reading your figures<span class="ip-typing" aria-hidden="true"><i></i><i></i><i></i></span></p>';
  try {
    const a = await NC.assistant.get("/api/analyst/brief?page=" + encodeURIComponent(pg));
    if (snapshot === ctx || parked?.snapshot === ctx) paintHistory(target, {...a, origin:"history", source_line:"From your figures, as of " + clock()}, "Theta · Briefing");
  } catch { target.innerHTML = "<small>Couldn’t load the briefing. Is Theta still running?</small>"; }
  if (snapshot === ctx && !request) prompts();
}
const clock = () => new Date().toLocaleTimeString([], {hour:"2-digit", minute:"2-digit"});
// A history answer is the Analyst's own card (figures, chart, links, "did you mean"), with where it came from underneath.
function paintHistory(target, a, label) {
  target.replaceChildren();
  const b = document.createElement("b");
  b.innerHTML = icon("spark") + esc(label || (a.origin === "glossary" ? "Theta · Glossary" : a.origin === "fixcheck" ? "Theta · Fix check" : "Theta · History"));
  target.append(b, NC.assistant.card({...a, followups: []}));
  if (a.source_line) { const s = document.createElement("small"); s.className = "ip-source"; s.textContent = a.source_line; target.append(s); }
}
async function explain(fig, name) {
  if (win.hidden) open({quiet:true});
  else if (!snapshot) unpark();
  if (!snapshot || request) return;
  const ctx = snapshot, target = appendTurn("Explain: " + name);
  target.innerHTML = '<p class="ip-reading">Reading your figures<span class="ip-typing" aria-hidden="true"><i></i><i></i><i></i></span></p>';
  try {
    const a = await NC.assistant.get("/api/analyst/explain?figure=" + encodeURIComponent(fig));
    if (snapshot === ctx) paintHistory(target, {...a, origin:"history", source_line:"From your figures, as of " + clock()}, "Theta · Explain");
  } catch { target.innerHTML = "<small>Couldn’t explain that. Is Theta still running?</small>"; }
}
addEventListener("nc:explain", e => explain(e.detail.fig, e.detail.name));
// Typing a question: matching suggestions, and the arrow keys walk through earlier questions.
let completeTimer = null, picked = -1;
function hideComplete() {
  const list = find(".ip-complete"); if (!list) return;
  list.hidden = true; list.innerHTML = ""; picked = -1;
  find(".ip-foot input")?.setAttribute("aria-expanded", "false");
}
function wireComplete() {
  const input = foot.querySelector("input"), list = foot.querySelector(".ip-complete");
  input.addEventListener("keydown", e => {
    const items = [...list.children];
    if (e.key === "ArrowUp" && !input.value && asked.length) { input.value = asked[0]; e.preventDefault(); return; }
    if (list.hidden || !items.length) return;
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault(); picked = (picked + (e.key === "ArrowDown" ? 1 : -1) + items.length) % items.length;
      items.forEach((x, i) => x.setAttribute("aria-selected", i === picked));
    } else if (e.key === "Enter" && picked >= 0) {
      e.preventDefault(); const q = items[picked].dataset.q; hideComplete(); input.value = ""; if (!request) ask(q);
    } else if (e.key === "Escape") { hideComplete(); e.stopPropagation(); }
  });
  input.addEventListener("input", () => {
    clearTimeout(completeTimer);
    const q = input.value.trim(); picked = -1;
    if (q.length < 2) return hideComplete();
    completeTimer = setTimeout(async () => {
      try {
        const r = await NC.assistant.get("/api/analyst/complete?q=" + encodeURIComponent(q));
        if (input.value.trim() !== q || !r.questions.length) return hideComplete();
        list.innerHTML = r.questions.map(x => `<div role="option" data-q="${esc(x)}">${esc(x)}</div>`).join("");
        list.hidden = false; input.setAttribute("aria-expanded", "true");
      } catch { hideComplete(); }
    }, 160);
  });
  list.addEventListener("mousedown", e => {
    const o = e.target.closest("[data-q]");
    if (o) { e.preventDefault(); const q = o.dataset.q; input.value = ""; hideComplete(); if (!request) ask(q); }
  });
  input.addEventListener("blur", () => setTimeout(hideComplete, 150));
}
const reasons = {
  disabled:"Local AI is off in Settings.",
  loading:"Qwen is starting. Try again in a moment.",
  busy:"Qwen is finishing another answer.",
  offline:"Ollama or Qwen is unavailable on this PC.",
  skipped:"Showing the chart notes for this one.",
  unverified:"Showing chart notes because Qwen’s wording couldn’t be verified.",
  rejected:"Theta couldn’t read this chart snapshot. Refresh the page and select the charts again.",
  blocked:"Theta denied this request. Open the dashboard on the monitoring PC.",
  unavailable:"This Theta service doesn’t have the Interpreter endpoint. Reload the dashboard after updating Theta.",
  timeout:"The local Interpreter took too long to respond.",
  server:"Theta had an error while interpreting the snapshot.",
  failed:"Couldn’t connect to the Theta service on this PC."
};
async function ask(q, retryTarget=null, extra={}) {
  if (!snapshot || request) return;
  const ctl = new AbortController();
  request = ctl;
  if (q) asked = [q, ...asked.filter(x => x !== q)].slice(0, 20);
  const target = retryTarget || appendTurn(q);
  const submit = foot.querySelector("form button");
  finishReveal();
  const reading = '<p class="ip-reading">' + (snapshot.cards.length ? "Reading your charts" : "Looking through your history") +
    '<span class="ip-typing" aria-hidden="true"><i></i><i></i><i></i></span></p>';
  target.innerHTML = reading;
  asking(true);
  find(".ip-prompts").innerHTML = "";
  const timeout = setTimeout(() => ctl.abort(),16000);
  const {readings, history, job} = snapshot;
  // Charts go along only when some are picked; the server decides, rule by rule, which of them answers.
  const body = JSON.stringify({
    ...(readings.length ? {
      facts:readings.map(r => r.fact),
      notes:readings.map(r => ({chart:r.card.title, meaning:r.meaning || "", check:r.card.check, uptime:r.row?.uptime, metric:r.metric})),
      investigation_id:job?.id, investigation_source:job?.source} : {}),
    question:q, conversation:snapshot.conversation, ...extra
  });
  let data;
  try {
    for (let attempt=0; attempt<5 && !ctl.signal.aborted; attempt++) {
      const res = await fetch("/api/agent/assistant/ask", {method:"POST", signal:ctl.signal, headers:{"Content-Type":"application/json"},body});
      if (!res.ok) {
        const reason = {400:"rejected", 403:"blocked", 404:"unavailable", 413:"rejected", 422:"rejected"}[res.status];
        data = {reason:reason || "server"}; break;
      }
      data = await res.json();
      if (data.answer || data.title || !["loading","busy"].includes(data.reason) || attempt === 4) break;
      await new Promise(resolve => setTimeout(resolve, 500 + 400 * attempt));
    }
    if (ctl.signal.aborted) data = {reason:"timeout"};
  } catch (error) {
    data = {reason:ctl.signal.aborted ? "timeout" : error instanceof SyntaxError ? "server" : "failed"};
  } finally { clearTimeout(timeout); }
  if (request !== ctl) return;
  request = null; asking(false);
  // A clarifying question's answers are the buttons; otherwise the follow-ups the server planned.
  snapshot.suggested = data.clarify?.length ? data.clarify : data.suggest || null;
  if (ctl.userStop) {
    target.innerHTML = '<small>Stopped.</small>';
    const again = document.createElement("button"); again.textContent = "Ask again"; again.dataset.ip = "retry";
    again.onclick = () => ask(q, target, extra); target.append(again);
    prompts(); return;
  }
  if (data.origin === "parts") {
    target.replaceChildren();
    for (const part of data.parts) {
      const box = document.createElement("div"); box.className = "ip-part";
      target.append(box); paint(box, part, q, extra, true);
    }
    snapshot.suggested = data.parts.at(-1)?.suggest || null;
    history.push({question:q,sources:[],investigation:false,answer:(data.answer || "").slice(0,600),intent:""});
    prompts(); return;
  }
  const picked = paint(target, data, q, extra, false);
  if (!retryTarget) history.push({question:q,sources:(data.sources || []).slice(0,3),investigation:!!(data.finding && job),
    answer:(data.answer || data.excerpt || "").slice(0,600),intent:/^[a-z]*$/.test(data.intent || "") ? (data.intent || "") : ""});
  if (matchMedia("(pointer:fine)").matches && (document.activeElement === document.body || document.activeElement === submit))
    foot.querySelector("input").focus({preventScroll:true});
  if (picked) focusReading(picked);
  prompts();
  if (!retryTarget) {
    const thread = find(".ip-thread");
    thread.scrollTop = Math.min(thread.scrollHeight - thread.clientHeight, target.parentElement.offsetTop);
  }
}
// Draw one answer, whatever it came from. Returns the reading it cited (for the evidence panel), if any.
function paint(target, data, q, extra, part) {
  const {readings, job} = snapshot;
  const retry = () => ask(q, target, extra);
  if (data.title && !data.sources?.length && ["history","glossary","fixcheck"].includes(data.origin)) {   // the Analyst's own answer
    paintHistory(target, data); return null;
  }
  const model = data.source === "ollama";
  const indexes = data.sources || [];
  const picked = readings[indexes[0]];
  const tail = () => { if (data.source_line) { const s = document.createElement("small"); s.className = "ip-source"; s.textContent = data.source_line; target.append(s); } };
  if (!picked && (data.answer || data.excerpt)) {
    // Small talk, off-topic replies and questions about readings that are not in the snapshot.
    target.innerHTML = `<b>${icon("spark")}${model ? "Qwen 2.5 1.5B" : "Theta"}</b><p class="ip-text">${esc(data.answer || data.excerpt)}</p>`;
    if (model && !part) reveal(target.querySelector(".ip-text"));
    tail(); return null;
  }
  if (!picked && ["loading","busy","offline","failed","server","timeout","rejected","blocked","unavailable"].includes(data.reason) && !data.origin) {
    target.innerHTML = `<b>Couldn’t answer</b><small>${esc(reasons[data.reason] || reasons.server)}</small>`;
    const again = document.createElement("button"); again.textContent = "Try again"; again.dataset.ip = "retry";
    again.onclick = retry; target.append(again);
    return null;
  }
  if (!picked) {
    target.innerHTML = data.reason === "no_job"
      ? "<b>No linked investigation yet</b><p>Choose a measured peak and use Investigate to check nearby network history.</p>"
      : "<b>Not found</b><p>I couldn’t find that in the picked charts or your history. Try asking about a peak, a median, a device or a time.</p>";
    return null;
  }
  const cited = indexes.map(i => readings[i]);
  const direct = data.source === "measurements" && data.assessment;
  const link = (r,i) => {
    const num = snapshot.cards.indexOf(r.card) + 1;
    const showRow = r.row?.uptime || (r.row && cited.some(other => other !== r && other.card === r.card));
    const title = showRow ? r.card.title + " · " + r.row.publicLabel : r.card.title;
    return `<button data-cite="${indexes[i]}" title="View chart evidence"><i>${num}</i>${esc(title)}</button>`;
  };
  const proof = [...new Set(cited.map(r => r.text))].map(t => '<p>' + esc(t) + '</p>').join("");
  const next = /check next|what (can|should) i do|recommend/i.test(q);
  const explanation = data.answer || data.excerpt;
  let detail = data.dialog ? "" : next ? picked.card.check : picked.meaning || (!q && picked.context);
  if (detail && (explanation?.includes(detail) || (picked.row?.uptime && cited.length > 1))) detail = "";
  if ((model || direct) && !next && detail && detail.startsWith("Theta rates the median") && /median/i.test(explanation)) {
    detail = detail.slice(detail.indexOf(".") + 1).trim();
  }
  const basis = data.basis && !explanation?.includes(data.basis) ? data.basis : "";
  const timing = data.lookup && cited.length === 1 && /\b(?:when|what time)\b/i.test(q) && picked.row?.mark;
  if (timing) detail = "";
  const finding = data.finding && job ? `<button data-ip="finding" data-job="${esc(job.id)}">${icon("locate")} Investigation</button>` : "";
  const repeated = q && snapshot.history.at(-1)?.sources.join() === indexes.join() && !data.basis &&
    !/\b(?:when|how (?:high|low|much|many)|time|value|peak|median|uptime|coverage)\b/i.test(q);
  let evidence = `<div class="ip-proof">${proof}${detail ? "<p>" + esc(detail) + "</p>" : ""}</div>`;
  if (finding) {
    evidence = data.window_readings ? `<div class="ip-proof"><small>Stored readings near the selected point</small><p>${esc(data.window_readings)}</p></div>` : "";
  } else if (explanation && repeated && !data.lookup) {
    evidence = '<details class="ip-repeated"><summary>View readings</summary>' + evidence + '</details>';
  }
  const trace = data.source === "investigation";
  const heading = trace ? "Investigation log" : timing ? "Theta · Measurements" : model ? "Qwen 2.5 1.5B" :
    direct ? "Theta · Measurements" : explanation ? "Theta · Chart notes" : "Measurements only";
  target.innerHTML = `<b>${icon("spark")}${heading}</b>
    ${data.lookup && !finding ? evidence : ""}
    ${!timing && explanation && explanation !== data.finding ? '<p class="ip-text">' + esc(explanation) + '</p>' : ""}
    ${data.finding && !explanation?.includes(data.finding) ? '<p>' + esc(data.finding) + '</p>' : ""}
    ${basis && !timing ? '<small>' + esc(basis) + '</small>' : ""}
    ${data.lookup && !finding ? "" : evidence}
    <div class="ip-refs">${cited.map(link).join("")}${finding}</div>`;
  if (model && !part) reveal(target.querySelector(".ip-text"));
  if (!model && !trace && !direct) {
    target.insertAdjacentHTML("beforeend",'<small>' + esc(reasons[data.reason] || reasons.server) + '</small>');
    if (["loading","busy","offline","failed","server","timeout"].includes(data.reason)) {
      const again = document.createElement("button"); again.textContent = "Try again"; again.dataset.ip = "retry";
      again.onclick = retry; target.append(again);
    }
  }
  tail();
  return picked;
}

const checkNames = {restart:"Restart history",router_health:"Router health",local_path:"Wi-Fi link",
  mobile_radio:"Mobile signal",traffic:"Traffic",outside_path:"Final review"};
function paintJob(target, job) {
  const steps = job.steps || [], done = ["complete","cancelled","error","budget_exhausted"].includes(job.status);
  const title = ({complete:"Investigation complete",cancelled:"Investigation cancelled",error:"Investigation failed",
    budget_exhausted:"Check limit reached",cancelling:"Cancelling…"})[job.status] || "Checking network history…";
  const cause = key => window.NCAI?.causeName(key) || key.replaceAll("_"," ");
  const ordered = steps.some(s => s.by === "model");
  // the list is rebuilt on every poll: only checks the backend reported since the last paint are marked new (they draw in once),
  // and the check before them gets the rail that now links it to the next one
  const shown = +target.dataset.stepsShown || 0, grew = steps.length > shown;
  let html = `<b>${icon("locate")}${title}</b><small>${ordered ? "Qwen 2.5 1.5B + Theta" : steps.length ? "Theta rules" : "Read-only investigation"} · ${steps.length} checks</small>`;
  const plan = steps.map((s, i) => {
    const detail = job.matched_incident && s.supported?.length ? s.supported.map(cause).join(", ") : s.evidence_ids.length ? "Reviewed" : "No readings";
    const mark = i >= shown ? ' class="ip-new"' : grew && i === shown - 1 ? ' class="ip-link"' : "";
    return `<li${mark}><span>${esc(checkNames[s.check] || s.check)}<small>${esc(detail)}</small></span><em>${s.by === "model" ? "Qwen" : "Rules"}</em></li>`;
  }).join("");
  if (plan) html += '<ol class="ip-plan">' + plan + '</ol>';
  if (job.planner?.memory) html += `<small>${esc(NCAI.memoryNote(job.planner.memory))}</small>`;
  if (steps.some(s => s.by === "fallback")) html += '<small>Theta used its rules where Qwen couldn’t choose a check.</small>';
  if (job.planner?.finished_early) html += '<small>No further recorded evidence was available.</small>';
  if (job.window_readings?.length && done) {
    const fmt = v => v.toLocaleString(undefined,{maximumFractionDigits:2});
    const stamp = t => new Date(t * 1000).toLocaleTimeString();
    html += '<small>Stored readings · ' + esc(stamp(job.window.start)) + ' – ' + esc(stamp(job.window.end)) + '</small>';
    html += job.window_readings.map(r =>
      `<div class="ip-measure"><span>${esc(r.name)}</span><b>${esc(fmt(r.median))} ${esc(r.unit)}</b>
       <small>${r.count === 1 ? "One reading" : "Median of " + r.count + " · range " + esc(fmt(r.min)) + " – " + esc(fmt(r.max))}</small></div>`).join("");
  }
  target.querySelector(".ip-progress").innerHTML = html;
  target.dataset.stepsShown = steps.length;
  const stop = target.querySelector("[data-stop]");
  stop.hidden = done && !NC.motion;  // with motion.js the button stays a moment to show how it ended; investigate() hides it
  if (done) target.querySelector("details").open = false;
  return done;
}

// the job's status and its latest check, as the cancel button shows them; onStage hears each new stage once
function trackJob(pb, job, onStage) {
  if (!pb) return;
  const last = job.steps?.at(-1), stage = last ? `${checkNames[last.check] || last.check} · ${job.steps.length} check${job.steps.length === 1 ? "" : "s"}` : "";
  const end = {complete: "completed", budget_exhausted: "completed", cancelled: "cancelled", error: "failed"}[job.status];
  if (end) pb.set(end, {detail: ({completed: "Investigation complete", cancelled: "Investigation cancelled", failed: "The investigation could not finish"})[end]});
  else if (job.status === "cancelling") pb.set("queued", {detail: "Cancelling the investigation"});
  else if (pb.state !== "queued") { pb.set("running", {detail: stage || "Checking network history", announce: false}); if (stage) onStage(stage); }
}
async function investigate(ms) {
  if (!snapshot || snapshot.investigating || request || !Number.isFinite(ms) || ms > snapshot.captured) return;
  const context = snapshot, source = snapshot.readings.indexOf(snapshot.focus);
  context.investigating = true; prompts();
  const t = ms/1000, stamp = new Date(ms).toLocaleString();
  const target = appendTurn("Investigate " + stamp);
  target.innerHTML = '<details open><summary>Investigation steps</summary><div class="ip-progress"></div></details><div class="ip-outcome"></div><button data-stop hidden>Cancel investigation</button>';
  const stop = target.querySelector("[data-stop]");
  // the cancel button doubles as the investigation's progress: its state is the job's real status, its stage the check the
  // backend reports it is on (no total is known, so the fill is indeterminate)
  const pb = NC.motion?.progress(stop, {guard: ["queued"], labels: {idle: "Cancel investigation", running: "Cancel investigation", queued: "Cancelling…",
    completed: "Complete", failed: "Couldn’t finish", cancelled: "Cancelled"}, clearAfter: {completed: 0, failed: 0, cancelled: 0}});
  let stage = "";
  try {
    const response = await fetch("/api/investigations",{method:"POST",headers:{"Content-Type":"application/json"},
      body:JSON.stringify({intent:"chart",objective:"Investigate chart readings around " + stamp,
        window:{start:t-300,end:Math.min(context.captured/1000,t+120),focus:t}})});
    if (!response.ok) throw new Error();
    const {id} = await response.json();
    const path = "/api/investigations/" + encodeURIComponent(id);
    stop.onclick = async () => {
      if (pb.state !== "running") return;  // already cancelling or finished
      pb.set("queued", {detail: "Cancelling the investigation"});
      try { if (!(await fetch(path+"/cancel",{method:"POST"})).ok) throw new Error(); }
      catch { pb.set("running", {label: "Retry cancellation", announce: "The investigation could not be cancelled. Try again."}); }
    };
    while (snapshot === context) {
      const response = await fetch(path,{cache:"no-store"});
      if (!response.ok) throw new Error();
      const job = await response.json();
      if (snapshot !== context) return;
      trackJob(pb, job, s => { if (s !== stage) { stage = s; NC.motion.announce(s); } });
      const thread = find(".ip-thread"), near = thread.scrollHeight - thread.clientHeight - thread.scrollTop < 72;
      if (paintJob(target,job)) {
        const outcome = target.querySelector(".ip-outcome");
        if (["complete","budget_exhausted"].includes(job.status)) {
          context.job = {id:job.id, ms, source};
          target.id = "ipJob-" + job.id;
          const v = job.verdict;
          outcome.innerHTML = `<b>${icon("spark")}${job.planner?.model ? "Qwen + Theta" : "Theta rules"}</b>
            <p>${esc(job.narrative || "No clear finding in this window.")}</p>
            <small>${job.matched_incident ? esc(v.confidence) + " confidence · " : ""}${job.steps.length} checks</small>`;
        } else {
          outcome.textContent = job.status === "cancelled" ? "Investigation cancelled." : "The investigation couldn’t finish.";
          target.removeAttribute("id");
        }
        if (near) thread.scrollTop = thread.scrollHeight;
        if (pb) setTimeout(() => { stop.hidden = true; }, 1800);
        break;
      }
      if (near) thread.scrollTop = thread.scrollHeight;
      await new Promise(resolve => setTimeout(resolve,650));
    }
  } catch {
    target.removeAttribute("id");
    target.textContent = "Couldn’t read the investigation. Check that Theta is running.";
  } finally {
    context.investigating = false;
    if (context === snapshot && !request) prompts();
  }
}
// The Analyst's answer cards: "Investigate these measurements", "did you mean", "Not what you meant?"
async function analystInvestigate(b) {
  const answer = b.closest(".acard"), action = b.parentElement, A = NC.assistant;
  let target;
  try { target = JSON.parse(answer.dataset.investigation || "{}"); }
  catch { b.textContent = "Investigation details unavailable"; b.disabled = true; return; }
  b.disabled = true; b.textContent = "Starting…";
  try {
    const job = await A.post("/api/investigations", target);
    const status = document.createElement("span"); status.className = "sub"; status.textContent = `Investigation ${job.status}`;
    action.appendChild(status);
    const cancel = document.createElement("button"); cancel.type = "button"; cancel.className = "an-link";
    cancel.dataset.anCancel = job.id; cancel.textContent = "Cancel"; action.appendChild(cancel);
    b.textContent = "Investigation started";
    for (let i = 0; i < 30; i++) {
      await new Promise(resolve => setTimeout(resolve, 1000));
      const current = await A.get(`/api/investigations/${encodeURIComponent(job.id)}`);
      status.textContent = `Investigation ${current.status}`;
      if (["complete", "budget_exhausted", "cancelled", "error"].includes(current.status)) {
        cancel.remove();
        if (current.verdict?.cause) status.textContent += ` · ${window.NCAI ? NCAI.causeName(current.verdict.cause) : current.verdict.cause.replaceAll("_", " ")}`;
        if (current.narrative) {
          const explanation = window.NCAI ? NCAI.block(current.narrative, current.narrator) : document.createElement("div");
          if (!window.NCAI) { explanation.className = "sub an-narrative"; explanation.textContent = current.narrative; }
          action.appendChild(explanation);
        }
        break;
      }
    }
  } catch (err) { b.disabled = false; b.textContent = "Investigate these measurements"; b.title = err.message; }
}
async function analystClick(b) {
  const A = NC.assistant;
  if (b.dataset.anCancel !== undefined) {
    b.disabled = true; b.textContent = "Cancelling…";
    try { await A.post(`/api/investigations/${encodeURIComponent(b.dataset.anCancel)}/cancel`, {}); } catch (err) { b.textContent = err.message; }
    return true;
  }
  if (b.dataset.anInvestigate !== undefined) { analystInvestigate(b); return true; }
  if (b.dataset.brief !== undefined) { if (!request) brief(); return true; }
  if (b.dataset.intent) {   // "did you mean": answer that topic, and remember the phrasing on this PC
    const q = b.closest(".acard")?.dataset.q || asked[0];
    if (q && !request) { A.post("/api/analyst/learn", {q, intent: b.dataset.intent}).catch(() => {}); ask(q, null, {intent: b.dataset.intent}); }
    return true;
  }
  if (b.dataset.fix !== undefined) {
    const c = b.closest(".acard");
    if (c.querySelector(".atopics")) return true;
    if (!A.topics?.length) try { A.topics = (await A.get("/api/analyst/suggest?page=help")).topics; } catch {}
    const box = document.createElement("div");
    box.className = "atopics";
    box.innerHTML = `<span class="sub">Which topic did you mean? I'll remember it for this phrasing.</span> ` +
      (A.topics || []).map(t => `<button type="button" class="an-chip" data-intent="${esc(t.intent)}">${esc(t.topic)}</button>`).join("");
    c.appendChild(box);
    return true;
  }
  return false;
}
win.addEventListener("click",e => {
  const b = e.target.closest("button"); if (!b) return;
  if (b.closest(".acard") || b.dataset.brief !== undefined) { analystClick(b).then(done => { if (!done && b.dataset.ask && !request) ask(b.dataset.ask); }); return; }
  if (b.dataset.pick) { pick(b.dataset.pick); return; }
  if (b.dataset.ask) { if (!request) ask(b.dataset.ask, null, b.dataset.use ? {use:b.dataset.use} : {}); return; }
  if (b.dataset.investigate) { investigate(Number(b.dataset.investigate)); return; }
  if (b.dataset.cite !== undefined) {
    const r = snapshot.readings[Number(b.dataset.cite)];
    focusReading(r); showEvidence(true);
    if (!request) prompts();
    const card = find(".ip-card.ip-focus");
    card?.scrollIntoView({block:"nearest"});
    card?.querySelector("button")?.focus({preventScroll:true});
    return;
  }
  if (b.dataset.show) {
    full = false; layout();
    const el = document.getElementById(b.dataset.show);
    if (win.dataset.layout !== "dock") {
      win.classList.add("ip-peek");
      find(".ip-resume").focus({preventScroll:true});
    }
    el?.scrollIntoView({block:"center",behavior:"instant"});
    if (el && !matchMedia("(prefers-reduced-motion:reduce)").matches)
      el.animate([{boxShadow:"0 0 0 5px var(--ai)"},{boxShadow:"0 0 0 10px transparent"}],{duration:950});
    return;
  }
  switch (b.dataset.ip) {
    case "resume": win.classList.remove("ip-peek"); find("strong").focus({preventScroll:true}); break;
    case "min": minimize(); break;
    case "close": close(); break;
    case "mode": mode = mode === "dock" ? "float" : "dock"; full = false; layout(); save(); break;
    case "expand": full = !full; layout(); break;
    case "back": unpark(); break;
    case "report": if (!snapshot) unpark(); if (!request) ask("Write me a report for the past 7 days"); break;
    case "newchat": reset(); startChat(); break;
    case "clear": selected.clear(); picker(); break;
    case "page": case "chosen": page = b.dataset.ip === "page"; picker(); find('[data-ip="' + b.dataset.ip + '"]').focus(); break;
    case "run": case "refresh": run(); break;
    case "edit": park(); break;
    case "sources": showEvidence(b.getAttribute("aria-expanded") !== "true"); break;
    case "finding": {
      showEvidence(false);
      const target = document.getElementById("ipJob-" + b.dataset.job);
      if (target) {
        target.querySelector("details").open = true;
        target.scrollIntoView({block:"start"});
      }
      break;
    }
  }
});
})();
