// NetCheck Assistant: the floating button, the "/" key, an "Explain" button on every chart and card, and the pieces the
// panel (interpreter.js) draws history answers with. There is one panel: this file no longer has a window of its own.
// Everything it explains is NetCheck's own figures, in plain English, and works offline.
(() => {
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const get = url => fetch(url).then(r => r.ok ? r.json() : Promise.reject(new Error(r.statusText)));
const post = (url, body) => fetch(url, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)})
  .then(r => r.ok ? r.json() : r.json().then(j => Promise.reject(new Error(j.detail || r.statusText))));
const ICON = `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 5h16v11H9l-5 4z"/><path d="M8 12v-2M12 12V8M16 12v-3"/></svg>`;

// ---------------------------------------------------------------- the button
const fab = document.createElement("button");
const spark = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M10 3c.9 6 2 7 8 8-6 1-7.1 2-8 8-1-6-2-7-8-8 6-1 7-2 8-8ZM19 2v5m-2.5-2.5h5M19 16v6m-3-3h6"/></svg>';
fab.className = "an-fab"; fab.type = "button"; fab.innerHTML = spark + "<span>Assistant</span>";
fab.setAttribute("aria-label", "Assistant");
fab.title = "Ask about your network or read charts (/)";
document.body.append(fab);
fab.onclick = () => window.dispatchEvent(new Event("nc:assistant"));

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
  if (a.investigation) h += `<div class="alinks an-investigation"><button type="button" class="an-chip" data-an-investigate>Investigate these measurements</button></div>`;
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
    b.onclick = e => {
      e.stopPropagation();
      if (box) { box.classList.remove("an-focus"); void box.offsetWidth; box.classList.add("an-focus"); setTimeout(() => box.classList.remove("an-focus"), 1800); }
      window.dispatchEvent(new CustomEvent("nc:explain", {detail: {fig, name, from: b}}));
    };
    const right = h.querySelector(":scope > .right");
    right ? h.insertBefore(b, right) : h.appendChild(b);
  }
}
let topics = [];
addEventListener("nc:show", () => { if (topics.length) injectExplain(); });
// The Assistant is always available. Explain buttons appear once the Analyst answers.
get("/api/analyst/suggest?page=overview").then(s => { topics = s.topics || []; injectExplain(); }).catch(() => {});

(window.NC = window.NC || {}).assistant = {esc, get, post, ICON, card, chart, fab};
})();
