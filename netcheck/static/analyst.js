// NetCheck Analyst: a side panel that explains NetCheck's own figures in plain English (server: netcheck/analyst).
// Not a chatbot: it only reads this network's measurements, works offline, and never invents a number.
// - A briefing for the current page when it opens, with "things I noticed"
// - Questions (with suggestions, autocomplete and follow-ups like "and yesterday?")
// - An "Explain" button on every chart and card
// - "Not what you meant?": pick the right topic and it learns that phrasing on this PC
(() => {
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const get = url => fetch(url).then(r => r.ok ? r.json() : Promise.reject(new Error(r.statusText)));
const post = (url, body) => fetch(url, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)})
  .then(r => r.ok ? r.json() : r.json().then(j => Promise.reject(new Error(j.detail || r.statusText))));
const page = () => location.hash.slice(1) || "overview";
const ICON = `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 5h16v11H9l-5 4z"/><path d="M8 12v-2M12 12V8M16 12v-3"/></svg>`;

// ---------------------------------------------------------------- the panel
const fab = document.createElement("button");
fab.className = "an-fab"; fab.type = "button"; fab.innerHTML = `${ICON}<span>Analyst</span>`;
fab.setAttribute("aria-label", "Open NetCheck Analyst"); fab.title = "Explains your figures in plain English (press /)";
const panel = document.createElement("aside");
panel.id = "anPanel"; panel.className = "an-panel"; panel.hidden = true; panel.setAttribute("aria-label", "NetCheck Analyst");
panel.innerHTML = `<div class="an-head"><div class="an-t"><b>NetCheck Analyst</b><span class="sub">Explains your NetCheck figures in plain English. Offline, and only about your network.</span></div>
    <div class="an-actions"><button type="button" id="anReport" title="A plain-language report for the past 7 days">Report</button>
      <button type="button" id="anClear" title="Clear the conversation">Clear</button><button type="button" id="anClose" aria-label="Close the analyst">✕</button></div></div>
  <div class="an-log" id="anLog" aria-live="polite"></div>
  <div class="an-foot"><div class="an-chips" id="anChips"></div>
    <form class="an-ask" id="anForm" autocomplete="off"><input id="anQ" placeholder="Ask about your connection, data, devices…" aria-label="Ask about your NetCheck figures" maxlength="300">
      <button class="primary" aria-label="Ask">Ask</button><div class="an-complete" id="anComplete" role="listbox" hidden></div></form></div>`;
document.body.append(fab, panel);
const log = panel.querySelector("#anLog"), input = panel.querySelector("#anQ"), list = panel.querySelector("#anComplete");
let ctx = null, briefed = null, asked = [], topics = [];

function open() {
  panel.hidden = false; fab.hidden = true; document.body.classList.add("an-open");
  if (!log.children.length) brief(); else chips(page());  // later pages: a "Brief me" chip instead of a new briefing
  setTimeout(() => input.focus(), 50);
}
function close() { panel.hidden = true; fab.hidden = false; document.body.classList.remove("an-open"); fab.focus(); }
fab.onclick = open;
panel.querySelector("#anClose").onclick = close;
panel.querySelector("#anClear").onclick = () => { log.innerHTML = ""; ctx = null; briefed = null; brief(); };
panel.querySelector("#anReport").onclick = () => ask("Write me a report for the past 7 days");
panel.addEventListener("keydown", e => { if (e.key === "Escape") close(); });
document.addEventListener("keydown", e => {  // "/" opens the analyst from anywhere (not while typing)
  if (e.key === "/" && !e.target.closest("input, textarea, select, [contenteditable]")) { e.preventDefault(); panel.hidden ? open() : input.focus(); }
});
addEventListener("nc:show", () => { if (topics.length) injectExplain(); if (!panel.hidden) chips(page()); });

// ---------------------------------------------------------------- talking to the analyst
function bubble(text, cls = "") { const b = document.createElement("div"); b.className = "an-q " + cls; b.textContent = text; log.appendChild(b); return b; }
function waiting() { const w = document.createElement("div"); w.className = "acard an-wait"; w.innerHTML = `<span class="spin">Reading your figures</span>`; log.appendChild(w); scroll(); return w; }
function scroll() { log.scrollTop = log.scrollHeight; }

async function brief() {
  briefed = page();
  const w = waiting();
  chips(page());
  try { w.replaceWith(card(await get(`/api/analyst/brief?page=${encodeURIComponent(page())}`))); }
  catch (e) { w.replaceWith(fail(e)); }
  scroll();
}
async function ask(q, intent = null) {
  q = (q || "").trim(); if (!q) return;
  asked = [q, ...asked.filter(x => x !== q)].slice(0, 20);
  bubble(q);
  const w = waiting();
  try {
    const a = await post("/api/analyst/ask", {q, context: ctx, intent});
    if (a.context) ctx = a.context;
    w.replaceWith(card(a));
  } catch (e) { w.replaceWith(fail(e)); }
  scroll();
}
async function explain(fig, name) {
  if (panel.hidden) { panel.hidden = false; fab.hidden = true; document.body.classList.add("an-open"); briefed = page(); chips(page()); }
  bubble(`Explain: ${name}`, "an-sys");
  const w = waiting();
  try { w.replaceWith(card(await get(`/api/analyst/explain?figure=${encodeURIComponent(fig)}`))); }
  catch (e) { w.replaceWith(fail(e)); }
  scroll();
}
const fail = e => { const d = document.createElement("div"); d.className = "acard"; d.innerHTML = `<div class="ahead"><span class="dot warning"></span><b>Couldn't reach NetCheck</b></div><p>${esc(e.message)}. Is it still running?</p>`; return d; };

async function chips(pg) {
  try {
    const s = await get(`/api/analyst/suggest?page=${encodeURIComponent(pg)}`);
    topics = s.topics || topics;
    const name = document.querySelector(`#modnav a[data-mod="${pg}"] .nl`)?.textContent || "this page";
    panel.querySelector("#anChips").innerHTML = (briefed !== pg ? `<button type="button" class="an-chip an-brief" data-brief>Brief me on ${esc(name)}</button>` : "") +
      s.questions.map(q => `<button type="button" class="an-chip" data-ask="${esc(q)}">${esc(q)}</button>`).join("");
  } catch {}
}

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
  if (a.text) h += `<div class="alinks"><button type="button" data-copy>Copy report</button><button type="button" data-download>Download .txt</button></div>`;
  if (a.links?.length) h += `<div class="alinks">${a.links.map(l => `<a href="${esc(l.href)}">${esc(l.text)} →</a>`).join("")}</div>`;
  if (a.choices?.length) h += `<div class="achoices"><span class="sub">${a.understood?.intent ? "Or did you mean:" : "Did you mean:"}</span> ${a.choices.map(c => `<button type="button" class="an-chip" data-intent="${esc(c.intent)}">${esc(c.topic)}</button>`).join("")}</div>`;
  if (a.followups?.length) h += `<div class="afollow">${a.followups.map(q => `<button type="button" class="an-chip" data-ask="${esc(q)}">${esc(q)}</button>`).join("")}</div>`;
  const u = a.understood;
  const bits = u?.intent ? [u.topic, u.window, ...(u.devices || []), u.term].filter(Boolean) : [];
  if (bits.length || a.basis) h += `<div class="afoot">${bits.length ? `Understood as: ${esc(bits.join(" · "))}${u.prob < 1 ? ` · ${Math.round(u.prob * 100)}% sure` : ""}
      · <button type="button" class="an-link" data-fix>Not what you meant?</button>` : ""}${a.basis ? `<div>${esc(a.basis)}</div>` : ""}</div>`;
  d.innerHTML = h;
  d.dataset.q = u?.question || "";
  if (a.text) {
    d.querySelector("[data-copy]").onclick = e => navigator.clipboard.writeText(a.text).then(() => { e.target.textContent = "Copied"; }, () => { e.target.textContent = "Copy failed"; });
    d.querySelector("[data-download]").onclick = () => {
      const url = URL.createObjectURL(new Blob([a.text], {type: "text/plain"})), link = document.createElement("a");
      link.href = url; link.download = `netcheck-report-${new Date().toISOString().slice(0, 10)}.txt`; link.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
    };
  }
  return d;
}

// small charts: a line over time or bars, sized to the panel, coloured like the rest of NetCheck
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
    s += `<path d="${dpath}" fill="none" stroke="var(--down)" stroke-width="1.6" stroke-linejoin="round"/>`;
    const tl = t => new Date(t * 1000).toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"});
    s += `<text x="${pl}" y="${H - 3}" class="axis">${tl(t0)}</text><text x="${W - 6}" y="${H - 3}" text-anchor="end" class="axis">${tl(t1)}</text>`;
  } else {
    const n = P.length, slot = iw / n, bw = Math.max(1.5, slot - 2);
    P.forEach(([lab, v], i) => {
      if (v == null) return;
      const y = Y(Math.max(v, lo)), x = pl + i * slot + (slot - bw) / 2;
      s += `<rect x="${x.toFixed(1)}" y="${Math.min(y, Y(0)).toFixed(1)}" width="${bw.toFixed(1)}" height="${Math.max(1, Math.abs(Y(0) - y)).toFixed(1)}" rx="1.5" fill="var(--down)"><title>${esc(lab)}: ${fmt(v)} ${esc(c.unit)}</title></rect>`;
    });
    const every = Math.ceil(n / 6);
    P.forEach(([lab], i) => { if (i % every === 0) s += `<text x="${(pl + i * slot + slot / 2).toFixed(1)}" y="${H - 3}" text-anchor="middle" class="axis">${esc(String(lab).slice(0, 8))}</text>`; });
  }
  if (c.ref != null) s += `<line x1="${pl}" x2="${W - 6}" y1="${Y(c.ref)}" y2="${Y(c.ref)}" class="ref"/><text x="${W - 6}" y="${Y(c.ref) - 3}" text-anchor="end" class="axis">${esc(c.ref_label || "")}</text>`;
  return `<div class="achart-box"><div class="sub">${esc(c.title)}${c.unit ? ` (${esc(c.unit)})` : ""}</div>${s}</svg></div>`;
}

// ---------------------------------------------------------------- clicks inside the panel
panel.addEventListener("click", async e => {
  const b = e.target.closest("button, a"); if (!b) return;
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
    c.appendChild(box); scroll();
    return;
  }
  if (b.tagName === "A" && b.getAttribute("href")?.startsWith("#") && innerWidth < 700) close();  // phones: show the page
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
  }, 180);
});
list.addEventListener("mousedown", e => { const o = e.target.closest("[data-q]"); if (o) { e.preventDefault(); ask(o.dataset.q); input.value = ""; hideList(); } });
input.addEventListener("blur", () => setTimeout(hideList, 150));
function hideList() { list.hidden = true; list.innerHTML = ""; sel = -1; }

// ---------------------------------------------------------------- "Explain" on every chart and card
const FIGS = [["ov-net", "#ovNet"], ["ov-sig", "#ovSig"], ["ov-up", "#ovUp"], ["ov-data", "#ovData"], ["ov-dev", "#ovDev"], ["ov-opt", "#ovOpt"],
  ["ov-alerts", "#ovAlerts"], ["conn-check", "#vWhy"], ["conn-router", "#routerBody"], ["mob-now", "#mobNow"], ["mob-sinr", "#mobChart"],
  ["mob-compare", "#mobCompare"], ["mob-events", "#mobEvents"], ["dev-table", "#devTbl"], ["rel-uptime", "#relTiles"], ["rel-outages", "#relInc"],
  ["rel-speed", "#relSpeed"], ["rel-router", "#rhChart"], ["rel-alerts", "#relAlerts"], ["ins-tiles", "#insTiles"], ["ins-forecast", "#fcChart"],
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
    b.onclick = e => { e.stopPropagation(); explain(fig, name); };
    const right = h.querySelector(":scope > .right");
    right ? h.insertBefore(b, right) : h.appendChild(b);
  }
}
// show the button and the Explain buttons only once the server has the analyst (a NetCheck started before it
// was added serves this page but not the API until it restarts)
fab.hidden = true;
get("/api/analyst/suggest?page=overview").then(s => { topics = s.topics || []; fab.hidden = false; injectExplain(); }).catch(() => {});
})();
