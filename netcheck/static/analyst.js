// NetCheck Analyst: a floating window that explains NetCheck's own figures in plain English (server: netcheck/analyst).
// Not a chatbot: it only reads this network's measurements, works offline, and never invents a number.
// - A briefing for the current page when it opens, with "things I noticed"
// - Questions (with suggestions, autocomplete and follow-ups like "and yesterday?")
// - An "Explain" button on every chart and card
// - "Not what you meant?": pick the right topic and it learns that phrasing on this PC
// The window floats above the page: drag it by its header, resize it from the corner (it remembers both), and it
// grows out of whatever opened it. On a phone it's a bottom sheet you can swipe down.
(() => {
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const get = url => fetch(url).then(r => r.ok ? r.json() : Promise.reject(new Error(r.statusText)));
const post = (url, body) => fetch(url, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)})
  .then(r => r.ok ? r.json() : r.json().then(j => Promise.reject(new Error(j.detail || r.statusText))));
const page = () => location.hash.slice(1).split("/")[0] || "overview";  // "#insights/lag" is the insights page
const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
const sheet = () => matchMedia("(max-width: 600px)").matches;
const ICON = `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 5h16v11H9l-5 4z"/><path d="M8 12v-2M12 12V8M16 12v-3"/></svg>`;
const I = {
  report: `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 3h7l5 5v13H7z"/><path d="M14 3v5h5M10 13h6M10 17h6"/></svg>`,
  clear: `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 12a8 8 0 1 0 2.4-5.7L4 8.5"/><path d="M4 4v4.5h4.5"/></svg>`,
  close: `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18"/></svg>`,
  send: `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 19V5M6 11l6-6 6 6"/></svg>`,
  down: `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5v14M6 13l6 6 6-6"/></svg>`,
};

// ---------------------------------------------------------------- the window
const fab = document.createElement("button");
const spark = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M10 3c.9 6 2 7 8 8-6 1-7.1 2-8 8-1-6-2-7-8-8 6-1 7-2 8-8ZM19 2v5m-2.5-2.5h5M19 16v6m-3-3h6"/></svg>';
fab.className = "an-fab"; fab.type = "button"; fab.innerHTML = spark + "<span>Assistant</span>";
fab.setAttribute("aria-label", "Assistant");
fab.setAttribute("aria-controls", "assistantChoices");
fab.setAttribute("aria-expanded", "false");
const choices = document.createElement("div");
choices.id = "assistantChoices"; choices.hidden = true;
choices.setAttribute("role", "group"); choices.setAttribute("aria-label", "Choose an assistant");
// Two pills pop out of the Assistant button, matching its own pill shape and gradient split in two:
// the Analyst (blue, its half of the gradient) above it, the Interpreter (purple) to its left.
choices.innerHTML = `<button type="button" class="ac-pill ac-analyst" data-action="analyst" title="Ask about your network"><i>${ICON}</i><span>Analyst</span><kbd>/</kbd></button>
  <button type="button" class="ac-pill ac-interpreter" data-action="interpreter" title="Read and compare charts"><i><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 20h18M3 14l5-6 5 5 7-9m-6 0h6v6"/></svg></i><span>Interpreter</span></button>`;
function showChoices(show) {
  if (show) {  // anchor the pills to wherever the Assistant button is right now, regardless of their own width
    const r = fab.getBoundingClientRect(), gap = 14;
    choices.style.setProperty("--a-right", innerWidth - r.right + "px");
    choices.style.setProperty("--a-bottom", innerHeight - r.top + gap + "px");
    choices.style.setProperty("--i-right", innerWidth - r.left + gap + "px");
    choices.style.setProperty("--i-top", r.top + r.height / 2 - 23 + "px");
  }
  choices.hidden = !show;
  fab.setAttribute("aria-expanded", String(show));
  if (show) choices.firstElementChild.focus({preventScroll: true});
}
addEventListener("resize", () => { if (!choices.hidden) showChoices(false); });
const panel = document.createElement("section");
panel.id = "anPanel"; panel.className = "an-panel"; panel.hidden = true;
panel.setAttribute("role", "dialog"); panel.setAttribute("aria-label", "NetCheck Analyst");
panel.innerHTML = `<div class="an-grab" aria-hidden="true"><i></i></div>
  <div class="an-head" title="Drag to move · double-click to put it back">
    <span class="an-logo">${ICON}</span>
    <div class="an-t"><b>NetCheck Analyst</b><span class="sub">Your figures in plain English · offline</span></div>
    <div class="an-actions">
      <button type="button" class="an-ib" id="anReport" title="A plain-language report for the past 7 days" aria-label="Report for the past 7 days">${I.report}</button>
      <button type="button" class="an-ib" id="anClear" title="Start over" aria-label="Start over">${I.clear}</button>
      <button type="button" class="an-ib" id="anClose" title="Close (Esc)" aria-label="Close the analyst">${I.close}</button></div></div>
  <div class="an-body"><div class="an-log" id="anLog" aria-live="polite"></div>
    <button type="button" class="an-jump" id="anJump" hidden aria-label="Jump to the latest answer">${I.down}Latest</button></div>
  <div class="an-foot"><div class="an-chips" id="anChips"></div>
    <form class="an-ask" id="anForm" autocomplete="off"><input id="anQ" placeholder="Ask about your connection, data, devices…" aria-label="Ask about your NetCheck figures" maxlength="300">
      <button class="an-send" aria-label="Ask">${I.send}</button><div class="an-complete" id="anComplete" role="listbox" hidden></div></form></div>
  <div class="an-resize" aria-hidden="true" title="Drag to resize"></div>`;
document.body.append(fab, choices, panel);
const log = panel.querySelector("#anLog"), input = panel.querySelector("#anQ"), list = panel.querySelector("#anComplete");
const chipsEl = panel.querySelector("#anChips"), jump = panel.querySelector("#anJump");
let ctx = null, briefed = null, asked = [], topics = [];

// where the window sits and how big it is, remembered in this browser (a convenience: it works without)
const GEO = "netcheck.analyst.window";
let geo = null;
try { geo = JSON.parse(localStorage.getItem(GEO) || "null"); } catch {}
const saveGeo = () => { try { localStorage.setItem(GEO, JSON.stringify(geo)); } catch {} };
const defaultGeo = () => { const w = Math.min(420, innerWidth - 32), h = Math.min(640, innerHeight - 96); return {w, h, x: innerWidth - w - 20, y: innerHeight - h - 20}; };
function place() {
  if (sheet()) { ["left", "top", "width", "height"].forEach(k => panel.style.removeProperty(k)); return; }
  const g = geo || defaultGeo(), w = clamp(g.w, 320, innerWidth - 16), h = clamp(g.h, 360, innerHeight - 16);
  geo = {w, h, x: clamp(g.x, 8, innerWidth - w - 8), y: clamp(g.y, 8, innerHeight - h - 8)};
  Object.assign(panel.style, {left: geo.x + "px", top: geo.y + "px", width: w + "px", height: h + "px"});
}
addEventListener("resize", () => { if (!panel.hidden) place(); });

function open(from) {
  showChoices(false);
  window.dispatchEvent(new Event("nc:interpreter-close"));
  place();
  if (!sheet()) {  // grow out of whatever opened it: the floating button or an Explain button
    const s = (from || fab).getBoundingClientRect();
    panel.style.transformOrigin = `${clamp(s.left + s.width / 2 - geo.x, 0, geo.w)}px ${clamp(s.top + s.height / 2 - geo.y, 0, geo.h)}px`;
  }
  const was = !panel.hidden && panel.classList.contains("is-open");
  panel.hidden = false;
  requestAnimationFrame(() => requestAnimationFrame(() => panel.classList.add("is-open")));
  fab.classList.add("is-away");
  if (!was) {
    if (!log.children.length) brief(); else chips(page());  // later pages: a "Brief me" chip instead of a new briefing
    if (!from || from === fab) setTimeout(() => input.focus({preventScroll: true}), 120);
  }
}
function close() {
  panel.classList.remove("is-open");
  panel.style.removeProperty("--drag");
  fab.classList.remove("is-away");
  setTimeout(() => { if (!panel.classList.contains("is-open")) panel.hidden = true; }, 260);
  fab.focus({preventScroll: true});
}
fab.onclick = () => showChoices(choices.hidden);
choices.onclick = e => {
  const action = e.target.closest("button")?.dataset.action;
  if (action) window.dispatchEvent(new Event("nc:" + action));
};
addEventListener("nc:analyst", () => open(fab));
addEventListener("nc:interpreter", () => {
  showChoices(false);
  if (!panel.hidden) close();
});
document.addEventListener("pointerdown", e => {
  if (!choices.hidden && !choices.contains(e.target) && !fab.contains(e.target)) showChoices(false);
});
document.addEventListener("keydown", e => {
  if (choices.hidden) return;
  if (e.key === "Escape") { showChoices(false); fab.focus(); }
  // the arrows point at the circles: up is the Analyst, left is the Interpreter
  const to = {ArrowUp: choices.firstElementChild, ArrowLeft: choices.lastElementChild,
    ArrowDown: choices.lastElementChild, ArrowRight: choices.firstElementChild}[e.key];
  if (to) { e.preventDefault(); to.focus(); }
});
document.addEventListener("focusin", e => {
  if (!choices.hidden && !choices.contains(e.target) && e.target !== fab) showChoices(false);
});
panel.querySelector("#anClose").onclick = close;
panel.querySelector("#anClear").onclick = () => { log.innerHTML = ""; ctx = null; briefed = null; brief(); };
panel.querySelector("#anReport").onclick = () => ask("Write me a report for the past 7 days");
panel.addEventListener("keydown", e => { if (e.key === "Escape" && list.hidden) close(); });
document.addEventListener("keydown", e => {  // "/" opens the analyst from anywhere (not while typing)
  if (e.key === "/" && !e.target.closest("input, textarea, select, [contenteditable]")) {
    e.preventDefault(); panel.classList.contains("is-open") ? input.focus() : open(fab);
  }
});
addEventListener("nc:show", () => { if (topics.length) injectExplain(); if (panel.classList.contains("is-open")) chips(page()); });

// drag by the header (or, on a phone, swipe the sheet down to close) and resize from the corner
function drag(handle, onMove, onEnd) {
  handle.addEventListener("pointerdown", e => {
    if (e.button !== 0 || e.target.closest("button, input, a")) return;
    const x0 = e.clientX, y0 = e.clientY, g0 = {...geo};
    try { handle.setPointerCapture(e.pointerId); } catch {}
    panel.classList.add("is-dragging");
    const move = ev => onMove(ev.clientX - x0, ev.clientY - y0, g0);
    const up = ev => {
      try { handle.releasePointerCapture(e.pointerId); } catch {}
      handle.removeEventListener("pointermove", move); handle.removeEventListener("pointerup", up); handle.removeEventListener("pointercancel", up);
      panel.classList.remove("is-dragging");
      onEnd(ev.clientX - x0, ev.clientY - y0);
    };
    handle.addEventListener("pointermove", move); handle.addEventListener("pointerup", up); handle.addEventListener("pointercancel", up);
  });
}
const head = panel.querySelector(".an-head");
for (const h of [head, panel.querySelector(".an-grab")]) {
  drag(h, (dx, dy, g0) => {
    if (sheet()) { panel.style.setProperty("--drag", Math.max(0, dy) + "px"); return; }
    geo = {...g0, x: clamp(g0.x + dx, 8, innerWidth - g0.w - 8), y: clamp(g0.y + dy, 8, innerHeight - g0.h - 8)};
    panel.style.left = geo.x + "px"; panel.style.top = geo.y + "px";
  }, (dx, dy) => {
    if (sheet()) { dy > 110 ? close() : panel.style.removeProperty("--drag"); return; }
    saveGeo();
  });
}
head.addEventListener("dblclick", e => { if (e.target.closest("button") || sheet()) return; geo = defaultGeo(); place(); saveGeo(); });
drag(panel.querySelector(".an-resize"), (dx, dy, g0) => {
  geo = {...g0, w: clamp(g0.w + dx, 320, innerWidth - g0.x - 8), h: clamp(g0.h + dy, 360, innerHeight - g0.y - 8)};
  panel.style.width = geo.w + "px"; panel.style.height = geo.h + "px";
}, () => saveGeo());

// ---------------------------------------------------------------- the conversation
function bubble(text, cls = "") { const b = document.createElement("div"); b.className = "an-q " + cls; b.textContent = text; log.appendChild(b); return b; }
function waiting() {
  const w = document.createElement("div");
  w.className = "acard an-wait";
  w.innerHTML = `<span class="an-dots" aria-hidden="true"><i></i><i></i><i></i></span><span class="sub">Reading your figures…</span>`;
  log.appendChild(w); follow(w); return w;
}
const nearEnd = () => log.scrollHeight - log.scrollTop - log.clientHeight < 120;
function follow(el) {  // bring a new answer into view from its first line, so it reads top-down
  const top = el.offsetTop - 10;
  if (top > log.scrollTop + log.clientHeight - 60 || top < log.scrollTop) log.scrollTo({top, behavior: "smooth"});
}
function settle(w, el) {  // replace the "reading" dots with the answer, children rising in one after another
  [...el.children].forEach((c, i) => c.style.setProperty("--i", i));
  const was = nearEnd();
  w.replaceWith(el);
  if (was) follow(el); else jump.hidden = false;
}
log.addEventListener("scroll", () => { if (nearEnd()) jump.hidden = true; }, {passive: true});
jump.onclick = () => { log.scrollTo({top: log.scrollHeight, behavior: "smooth"}); jump.hidden = true; };

async function brief() {
  briefed = page();
  const w = waiting();
  chips(page());
  try { settle(w, card(await get(`/api/analyst/brief?page=${encodeURIComponent(page())}`))); }
  catch (e) { settle(w, fail(e)); }
}
async function ask(q, intent = null) {
  q = (q || "").trim(); if (!q) return;
  asked = [q, ...asked.filter(x => x !== q)].slice(0, 20);
  follow(bubble(q));
  const w = waiting();
  try {
    const a = await post("/api/analyst/ask", {q, context: ctx, intent});
    if (a.context) ctx = a.context;
    settle(w, card(a));
  } catch (e) { settle(w, fail(e)); }
}
async function explain(fig, name, btn) {
  const box = btn?.closest(".panel, .card");
  if (box) { box.classList.remove("an-focus"); void box.offsetWidth; box.classList.add("an-focus"); setTimeout(() => box.classList.remove("an-focus"), 1800); }
  if (!panel.classList.contains("is-open")) { if (!log.children.length) briefed = page(); open(btn); chips(page()); }
  follow(bubble(`Explain: ${name}`, "an-sys"));
  const w = waiting();
  try { settle(w, card(await get(`/api/analyst/explain?figure=${encodeURIComponent(fig)}`))); }
  catch (e) { settle(w, fail(e)); }
}
const fail = e => { const d = document.createElement("div"); d.className = "acard"; d.innerHTML = `<div class="ahead"><span class="dot warning"></span><b>Couldn't reach NetCheck</b></div><p>${esc(e.message)}. Is it still running?</p>`; return d; };

async function chips(pg) {
  try {
    const s = await get(`/api/analyst/suggest?page=${encodeURIComponent(pg)}`);
    topics = s.topics || topics;
    const name = document.querySelector(`#modnav a[data-mod="${pg}"] .nl`)?.textContent || "this page";
    chipsEl.innerHTML = (briefed !== pg ? `<button type="button" class="an-chip an-brief" data-brief>Brief me on ${esc(name)}</button>` : "") +
      s.questions.map(q => `<button type="button" class="an-chip" data-ask="${esc(q)}">${esc(q)}</button>`).join("");
    [...chipsEl.children].forEach((c, i) => c.style.setProperty("--i", i));
    chipsEl.scrollLeft = 0;
  } catch {}
}
chipsEl.addEventListener("wheel", e => {  // a mouse wheel scrolls the suggestions sideways
  if (Math.abs(e.deltaY) > Math.abs(e.deltaX) && chipsEl.scrollWidth > chipsEl.clientWidth) { chipsEl.scrollLeft += e.deltaY; e.preventDefault(); }
}, {passive: false});

// ---------------------------------------------------------------- an answer card
function card(a) {
  const d = document.createElement("div");
  d.className = "acard";
  const lvl = a.level || "";
  let h = `<div class="ahead">${lvl ? `<span class="dot ${lvl}"></span>` : ""}<b>${esc(a.title)}</b></div>`;
  h += (a.lines || []).map(l => `<p>${esc(l)}</p>`).join("");
  for (const s of a.sections || []) h += `<div class="asec"><h4>${esc(s.title)}</h4><ul>${s.lines.filter(Boolean).map(l => `<li>${esc(l)}</li>`).join("")}</ul></div>`;
  if (a.facts?.length) h += `<div class="afacts">${a.facts.map(f => `<span class="afact" tabindex="0" data-tip="${esc(`<b>${esc(f.label)}</b><br>${esc(f.how || "")}`)}">${esc(f.label)} <b>${esc(f.value)}</b></span>`).join("")}</div>`;
  if (a.chart) h += chart(a.chart);
  if (a.noticed?.length) h += `<div class="anoticed"><h4>Things I noticed</h4><ul>${a.noticed.map(n => `<li><span class="dot ${n.level}"></span><div>${esc(n.text)}
      <div class="an-mini">${n.ask ? `<button type="button" class="an-link" data-ask="${esc(n.ask)}">${esc(n.ask)}</button>` : ""}${n.href ? ` <a href="${esc(n.href)}">${esc(n.link || "Open")} →</a>` : ""}</div></div></li>`).join("")}</ul></div>`;
  else if (a.kind === "brief") h += `<p class="sub">Nothing unusual to point out right now.</p>`;
  if (a.text) h += `<div class="alinks"><button type="button" class="an-chip" data-copy>Copy report</button><button type="button" class="an-chip" data-download>Download .txt</button></div>`;
  if (a.links?.length) h += `<div class="alinks">${a.links.map(l => `<a href="${esc(l.href)}">${esc(l.text)} →</a>`).join("")}</div>`;
  if (a.choices?.length) h += `<div class="achoices"><span class="sub">${a.understood?.intent ? "Or did you mean:" : "Did you mean:"}</span> ${a.choices.map(c => `<button type="button" class="an-chip" data-intent="${esc(c.intent)}">${esc(c.topic)}</button>`).join("")}</div>`;
  if (a.investigation) h += `<div class="alinks an-investigation"><button type="button" class="an-chip" data-investigate>Investigate these measurements</button></div>`;
  if (a.followups?.length) h += `<div class="afollow">${a.followups.map(q => `<button type="button" class="an-chip" data-ask="${esc(q)}">${esc(q)}</button>`).join("")}</div>`;
  const u = a.understood;
  const bits = u?.intent ? [u.topic, u.window, ...(u.devices || []), u.term].filter(Boolean) : [];
  if (bits.length || a.basis) h += `<div class="afoot">${bits.length ? `<div>Understood as: ${esc(bits.join(" · "))}${u.prob < 1 ? ` · ${Math.round(u.prob * 100)}% sure` : ""}
      · <button type="button" class="an-link" data-fix>Not what you meant?</button></div>` : ""}${a.basis ? `<div>${esc(a.basis)}</div>` : ""}</div>`;
  d.innerHTML = h;
  d.dataset.q = u?.question || "";
  if (a.investigation) d.dataset.investigation = JSON.stringify(a.investigation);
  if (a.text) {
    d.querySelector("[data-copy]").onclick = e => navigator.clipboard.writeText(a.text).then(() => { e.target.textContent = "Copied ✓"; }, () => { e.target.textContent = "Copy failed"; });
    d.querySelector("[data-download]").onclick = () => {
      const url = URL.createObjectURL(new Blob([a.text], {type: "text/plain"})), link = document.createElement("a");
      link.href = url; link.download = `netcheck-report-${new Date().toISOString().slice(0, 10)}.txt`; link.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
    };
  }
  return d;
}

// small charts: a line over time or bars, sized to the window, coloured like the rest of NetCheck
function chart(c) {
  const W = 340, H = 92, pl = 34, pb = 16, pt = 6, iw = W - pl - 6, ih = H - pt - pb, P = c.points;
  const vals = P.map(p => p[1]).filter(v => v != null);
  if (!vals.length) return "";
  let lo = Math.min(0, ...vals, c.ref ?? 0), hi = Math.max(...vals, c.ref ?? -Infinity);
  if (hi === lo) hi = lo + 1;
  const Y = v => pt + ih - ih * (v - lo) / (hi - lo), fmt = v => Math.abs(v) >= 100 ? Math.round(v) : +v.toFixed(1);
  let s = `<svg class="achart" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(c.title)}"><text x="${pl - 4}" y="${pt + 8}" text-anchor="end" class="axis">${fmt(hi)}</text>
    <text x="${pl - 4}" y="${pt + ih}" text-anchor="end" class="axis">${fmt(lo)}</text><line x1="${pl}" x2="${W - 6}" y1="${Y(lo)}" y2="${Y(lo)}" class="baseline"/>`;
  if (c.kind === "line") {
    const t0 = P[0][0], t1 = P[P.length - 1][0] || t0 + 1, X = t => pl + iw * (t - t0) / Math.max(t1 - t0, 1);
    let dpath = "", pen = false;
    for (const [t, v] of P) { if (v == null) { pen = false; continue; } dpath += `${pen ? "L" : "M"}${X(t).toFixed(1)},${Y(v).toFixed(1)}`; pen = true; }
    s += `<path class="aline" d="${dpath}" pathLength="1" fill="none" stroke="var(--down)" stroke-width="1.6" stroke-linejoin="round"/>`;
    const tl = t => new Date(t * 1000).toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"});
    s += `<text x="${pl}" y="${H - 3}" class="axis">${tl(t0)}</text><text x="${W - 6}" y="${H - 3}" text-anchor="end" class="axis">${tl(t1)}</text>`;
  } else {
    const n = P.length, slot = iw / n, bw = Math.max(1.5, slot - 2);
    P.forEach(([lab, v], i) => {
      if (v == null) return;
      const y = Y(Math.max(v, lo)), x = pl + i * slot + (slot - bw) / 2;
      s += `<rect class="abar" style="--b:${i}" x="${x.toFixed(1)}" y="${Math.min(y, Y(0)).toFixed(1)}" width="${bw.toFixed(1)}" height="${Math.max(1, Math.abs(Y(0) - y)).toFixed(1)}" rx="1.5" fill="var(--down)"><title>${esc(lab)}: ${fmt(v)} ${esc(c.unit)}</title></rect>`;
    });
    const every = Math.ceil(n / 6);
    P.forEach(([lab], i) => { if (i % every === 0) s += `<text x="${(pl + i * slot + slot / 2).toFixed(1)}" y="${H - 3}" text-anchor="middle" class="axis">${esc(String(lab).slice(0, 8))}</text>`; });
  }
  if (c.ref != null) s += `<line x1="${pl}" x2="${W - 6}" y1="${Y(c.ref)}" y2="${Y(c.ref)}" class="ref"/><text x="${W - 6}" y="${Y(c.ref) - 3}" text-anchor="end" class="axis">${esc(c.ref_label || "")}</text>`;
  return `<div class="achart-box"><div class="sub">${esc(c.title)}${c.unit ? ` (${esc(c.unit)})` : ""}</div>${s}</svg></div>`;
}

// ---------------------------------------------------------------- clicks inside the window
panel.addEventListener("click", async e => {
  const b = e.target.closest("button, a"); if (!b) return;
  if (b.dataset.cancelInvestigation !== undefined) {
    b.disabled = true; b.textContent = "Cancelling…";
    try { await post(`/api/investigations/${encodeURIComponent(b.dataset.cancelInvestigation)}/cancel`, {}); }
    catch (err) { b.textContent = err.message; }
    return;
  }
  if (b.dataset.investigate !== undefined) {
    const answer = b.closest(".acard"), action = b.parentElement;
    let target;
    try { target = JSON.parse(answer.dataset.investigation || "{}"); }
    catch { b.textContent = "Investigation details unavailable"; b.disabled = true; return; }
    b.disabled = true; b.textContent = "Starting…";
    try {
      const job = await post("/api/investigations", target);
      const status = document.createElement("span"); status.className = "sub"; status.textContent = `Investigation ${job.status}`;
      action.appendChild(status);
      const cancel = document.createElement("button"); cancel.type = "button"; cancel.className = "an-link";
      cancel.dataset.cancelInvestigation = job.id; cancel.textContent = "Cancel"; action.appendChild(cancel);
      b.textContent = "Investigation started";
      for (let i = 0; i < 30; i++) {
        await new Promise(resolve => setTimeout(resolve, 1000));
        const current = await get(`/api/investigations/${encodeURIComponent(job.id)}`);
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
    return;
  }
  if (b.dataset.brief !== undefined) { brief(); return; }
  if (b.dataset.ask) { ask(b.dataset.ask); return; }
  if (b.dataset.intent) {  // "did you mean": answer that topic, and remember the phrasing
    const q = b.closest(".acard")?.dataset.q || asked[0];
    if (q) { post("/api/analyst/learn", {q, intent: b.dataset.intent}).catch(() => {}); ask(q, b.dataset.intent); }
    return;
  }
  if (b.dataset.fix !== undefined) {
    const c = b.closest(".acard");
    if (c.querySelector(".atopics")) return;
    if (!topics.length) try { topics = (await get("/api/analyst/suggest?page=help")).topics; } catch {}
    const box = document.createElement("div");
    box.className = "atopics";
    box.innerHTML = `<span class="sub">Which topic did you mean? I'll remember it for this phrasing.</span> ` +
      topics.map(t => `<button type="button" class="an-chip" data-intent="${esc(t.intent)}">${esc(t.topic)}</button>`).join("");
    c.appendChild(box); follow(box);
    return;
  }
  if (b.tagName === "A" && b.getAttribute("href")?.startsWith("#") && sheet()) close();  // phones: show the page
});

// ---------------------------------------------------------------- the question box: submit, history, autocomplete
let sel = -1, timer = null;
panel.querySelector("#anForm").onsubmit = e => {
  e.preventDefault();
  const pick = sel >= 0 ? list.children[sel]?.dataset.q : null;
  ask(pick || input.value); input.value = ""; hideList();
};
input.addEventListener("keydown", e => {
  const items = [...list.children];
  if (e.key === "ArrowUp" && !input.value && asked.length) { input.value = asked[0]; e.preventDefault(); return; }
  if (list.hidden || !items.length) return;
  if (e.key === "ArrowDown" || e.key === "ArrowUp") {
    e.preventDefault(); sel = (sel + (e.key === "ArrowDown" ? 1 : -1) + items.length) % items.length;
    items.forEach((x, i) => x.setAttribute("aria-selected", i === sel));
  } else if (e.key === "Escape") { hideList(); e.stopPropagation(); }
});
input.addEventListener("input", () => {
  clearTimeout(timer);
  const q = input.value.trim(); sel = -1;
  if (q.length < 2) return hideList();
  timer = setTimeout(async () => {
    try {
      const r = await get(`/api/analyst/complete?q=${encodeURIComponent(q)}`);
      if (input.value.trim() !== q || !r.questions.length) return hideList();
      list.innerHTML = r.questions.map(x => `<div role="option" data-q="${esc(x)}">${esc(x)}</div>`).join(""); list.hidden = false;
    } catch { hideList(); }
  }, 160);
});
list.addEventListener("mousedown", e => { const o = e.target.closest("[data-q]"); if (o) { e.preventDefault(); ask(o.dataset.q); input.value = ""; hideList(); } });
input.addEventListener("blur", () => setTimeout(hideList, 150));
function hideList() { list.hidden = true; list.innerHTML = ""; sel = -1; }

// ---------------------------------------------------------------- "Explain" on every chart and card
const FIGS = [["ov-net", "#ovNet"], ["ov-sig", "#ovSig"], ["ov-up", "#ovUp"], ["ov-data", "#ovData"], ["ov-dev", "#ovDev"], ["ov-opt", "#ovOpt"],
  ["ov-alerts", "#ovAlerts"], ["conn-check", "#vWhy"], ["conn-router", "#routerBody"], ["mob-now", "#mobNow"], ["mob-sinr", "#mobChart"],
  ["mob-compare", "#mobCompare"], ["mob-events", "#mobEvents"], ["dev-table", "#devTbl"], ["rel-uptime", "#relTiles"], ["rel-outages", "#relInc"],
  ["rel-speed", "#stChart"], ["rel-router", "#rhChart"], ["rel-alerts", "#relAlerts"], ["ins-tiles", "#insTiles"], ["ins-forecast", "#fcChart"],
  ["ins-fcwhy", "#fcWhy"], ["ins-drivers", "#drivers"], ["ins-latency", "#latChart"], ["ins-throughput", "#tpChart"], ["ins-heatmap", "#heatmap"],
  ["ins-hours", "#hourChart"], ["ins-scatter", "#scatter"], ["ins-share", "#share"], ["ins-anoms", "#anoms"], ["ins-andrivers", "#anDrivers"],
  ["ins-clusters", "#clusters"], ["ins-models", "#models"], ["opt", "#optBody"]];
function injectExplain() {
  for (const [fig, selr] of FIGS) {
    const el = document.querySelector(selr); if (!el) continue;
    const box = el.closest(".panel") || el.closest(".card");
    const h = box?.querySelector(":scope > h2, :scope > h3");
    if (!h || h.querySelector(`[data-explain="${fig}"]`)) continue;
    const name = (h.childNodes[0]?.textContent || h.textContent).trim() || "this";
    const b = document.createElement("button");
    b.type = "button"; b.className = "an-explain"; b.dataset.explain = fig; b.innerHTML = `${ICON}Explain`;
    b.setAttribute("aria-label", `Explain “${name}” in plain English`);
    b.onclick = e => { e.stopPropagation(); explain(fig, name, b); };
    const right = h.querySelector(":scope > .right");
    right ? h.insertBefore(b, right) : h.appendChild(b);
  }
}
// The Assistant is always available. Add Explain buttons when the Analyst is ready.
get("/api/analyst/suggest?page=overview").then(s => { topics = s.topics || []; injectExplain(); }).catch(() => {});
})();
