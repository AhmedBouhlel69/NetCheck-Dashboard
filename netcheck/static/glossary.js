// NetCheck in plain language, for people who aren't IT experts.
// - Technical words and abbreviations get a dotted underline (the first time they appear in each card or panel).
//   Hover, tap or tab to one to read what it means and, where it helps, what a good value is.
// - Coloured dots say what their colour means.
// - The Help page (#help on the dashboard) shows a quick guide, every colour and sign, and the whole glossary.
// Self-contained: works on the dashboard and on the phone page (which gets its own small tooltip from here).
(() => {
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));

// ---------------------------------------------------------------- the glossary
// The words and their explanations live in glossary.json, shared with the analyst (netcheck/analyst), so both
// always say the same thing. G: groups; T: terms (see the file's "about").
let G = {}, T = [];

// ---------------------------------------------------------------- matching
const rx = s => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
function matcher(flag) {  // one regex with one capture group per alternative, longest words first
  const alts = [];
  for (const e of T) {
    if (e.auto === false) continue;
    for (const w of (flag === "cs" ? e.cs : e.ci) || []) alts.push({src: rx(w), len: w.length, e});
    if (flag === "cs") for (const r of e.re || []) alts.push({src: r, len: 0, e});
  }
  alts.sort((a, b) => b.len - a.len);
  return {re: new RegExp(alts.map(a => `(?<![\\w])(${a.src})(?![\\w])`).join("|"), flag === "cs" ? "g" : "gi"), alts};
}
let M = [];  // built once glossary.json has loaded

const tipFor = (e, word) => `<b>${esc(word)}</b>${e.full && e.full.toLowerCase() !== word.toLowerCase() ? ` · ${esc(e.full)}` : ""}<br>${esc(e.plain)}` +
  (e.good ? `<br><span style="opacity:.8">Good: ${esc(e.good)}</span>` : "");
// not inside: form controls, links and buttons (a tap must still work), headings, live metrics, code, other tooltips
const SKIP = "script,style,svg,input,textarea,select,option,button,a,label,code,abbr,h1,h2,h3,.tip,.xinfo,.xtag,.nb,.modnav,.mod-title,.mod-head,.livebar,.hdr-status,.big,.num,.jump-bar,[data-tip],[data-noterm]";
const SCOPE = ".acard,.why-body,.panel,.tile,.banner,.card,header,section";  // .acard: each analyst answer

function annotate(root) {
  const nodes = [], w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
    acceptNode: n => n.nodeValue.trim().length < 2 || n.parentElement?.closest(SKIP) ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT});
  while (w.nextNode()) nodes.push(w.currentNode);
  for (const node of nodes) {
    const text = node.nodeValue, hits = [];
    for (const {re, alts} of M) {
      re.lastIndex = 0;
      for (let m; (m = re.exec(text));) {
        const i = m.findIndex((g, j) => j > 0 && g !== undefined);
        hits.push({at: m.index, end: m.index + m[0].length, e: alts[i - 1].e});
      }
    }
    if (!hits.length) continue;
    hits.sort((a, b) => a.at - b.at || b.end - a.end);
    const scope = node.parentElement.closest(SCOPE) || document.body, frag = document.createDocumentFragment();
    let pos = 0, changed = false;
    const here = new Set();  // explained in this text node (not in the page yet, so querySelector can't see them)
    for (const h of hits) {  // skip overlaps, and words already explained in this card or panel
      if (h.at < pos || here.has(h.e.id) || scope.querySelector(`abbr.term[data-term="${h.e.id}"]`)) continue;
      const word = text.slice(h.at, h.end), a = document.createElement("abbr");
      a.className = "term"; a.dataset.term = h.e.id; a.tabIndex = 0; a.textContent = word;
      a.dataset.tip = tipFor(h.e, word);
      a.setAttribute("aria-label", `${word}: ${h.e.full ? h.e.full + ". " : ""}${h.e.plain}`);
      frag.append(text.slice(pos, h.at), a); pos = h.end; changed = true; here.add(h.e.id);
    }
    if (!changed) continue;
    frag.append(text.slice(pos));
    // in a flex or grid box every new piece would become its own spaced-out item: keep them in one span
    if (/flex|grid/.test(getComputedStyle(node.parentElement).display)) {
      const s = document.createElement("span"); s.appendChild(frag); node.replaceWith(s);
    } else node.replaceWith(frag);
  }
}

// coloured dots say what their colour means
const DOT = {good: "Green: good, working normally", warning: "Amber: works, but could be better or is unstable",
  serious: "Orange: a problem worth fixing", critical: "Red: a serious problem, or not working"};
function dots(root) {
  root.querySelectorAll(".dot:not([data-tip])").forEach(d => {
    if (d.parentElement.closest("[data-tip],[data-noterm]")) return;
    const lvl = Object.keys(DOT).find(k => d.classList.contains(k));
    d.dataset.tip = lvl ? DOT[lvl] : "Grey: information only, no rating"; d.dataset.xdot = "1";
  });
}

// ---------------------------------------------------------------- on/off (Help page), observing re-renders
const KEY = "netcheck.explainWords";
let on = true;
try { on = localStorage.getItem(KEY) !== "0"; } catch {}
const dash = !!document.querySelector(".module");
const panel = () => document.getElementById("anPanel");  // the analyst side panel (analyst.js)
const roots = () => dash ? [document.querySelector("header"), document.querySelector(".module:not([hidden])"), panel()].filter(Boolean) : [document.body];
const watched = dash ? [document.querySelector("header"), document.querySelector("main"), panel()].filter(Boolean) : [document.body];
let pending = null;
const mo = new MutationObserver(() => { if (!pending) pending = setTimeout(run, 120); });
const watch = () => watched.forEach(r => mo.observe(r, {childList: true, subtree: true, characterData: true}));
function run() {
  pending = null;
  if (!M.length) return;  // terms not loaded yet
  mo.disconnect();  // our own changes mustn't trigger another pass
  try { if (on) for (const r of roots()) { annotate(r); dots(r); } } finally { watch(); }
}
function unwrapAll() {
  mo.disconnect();
  document.querySelectorAll("abbr.term").forEach(a => { const p = a.parentNode; a.replaceWith(a.textContent); p.normalize(); });
  document.querySelectorAll("[data-xdot]").forEach(d => { delete d.dataset.tip; delete d.dataset.xdot; });
  watch();
}
// ---------------------------------------------------------------- tooltip: a tooltip for pages without one (the phone page),
// and taps: a tapped word or dot keeps its explanation open (pinned) until the next tap elsewhere or a scroll,
// even when the card re-renders underneath (the phone page refreshes every 5 s, the Overview every 3 s)
if (!document.getElementById("tip")) {
  const t = document.createElement("div");
  t.id = "tip"; t.className = "tip"; document.body.appendChild(t);
  document.addEventListener("focusin", e => { const el = e.target.closest?.("[data-tip]"); if (el) showFor(el); });
  document.addEventListener("focusout", () => { if (!t.dataset.pinned) t.style.display = "none"; });
}
const tipEl = () => document.getElementById("tip");
function showFor(el) {
  const tip = tipEl(), r = el.getBoundingClientRect();
  tip.innerHTML = el.dataset.tip; tip.style.display = "block";
  tip.style.left = Math.max(8, Math.min(r.left, innerWidth - tip.offsetWidth - 8)) + "px";
  tip.style.top = (r.bottom + 6 + tip.offsetHeight > innerHeight ? Math.max(8, r.top - tip.offsetHeight - 6) : r.bottom + 6) + "px";
}
document.addEventListener("click", e => {
  const el = e.target.closest?.("abbr.term, .dot[data-xdot]"), tip = tipEl();
  if (el) { e.stopPropagation(); showFor(el); tip.dataset.pinned = "1"; return; }  // don't also open the card or row around it
  if (tip?.dataset.pinned) { delete tip.dataset.pinned; tip.style.display = "none"; }
}, true);
const css = document.createElement("style");
css.textContent = `abbr.term { text-decoration: underline dotted; text-decoration-color: color-mix(in srgb, var(--muted) 65%, transparent); text-decoration-thickness: 1px; text-underline-offset: 3px; cursor: help; border-radius: 2px; }
abbr.term:hover { text-decoration-color: var(--accent); }
abbr.term:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }
.tip { position: fixed; pointer-events: none; background: var(--surface); color: var(--text); border: 1px solid var(--line-2, var(--line)); border-radius: 8px;
  padding: 7px 10px; font-size: 12px; line-height: 1.45; box-shadow: 0 8px 24px rgba(0,0,0,.22); display: none; z-index: 40;
  white-space: normal; max-width: min(340px, calc(100vw - 16px)); }`;
document.head.appendChild(css);

// ---------------------------------------------------------------- the Help page
const GUIDE = [
  ["Overview", "Start here. Each card is one part of your connection. Green means fine; amber or red means have a look. Click a card to open its page."],
  ["Connection", "Tests your internet right now (“Run check”) and shows the router. The speed test uses real mobile data."],
  ["Mobile signal", "How well the router hears the mobile tower. If the grades say poor, use Placement mode and move the router to a better spot."],
  ["Devices", "Everything connected to your Wi-Fi, and how much data each one uses."],
  ["Reliability", "When the internet failed and for how long. You can export it for your provider."],
  ["Insights", "Predictions and patterns: how much data you'll use, when the connection is best, and what causes lag."],
  ["Optimize", "Finds settings that slow you down and fixes them with one click. Every change can be undone."],
  ["Settings", "Start NetCheck with Windows, see it on your phone, and choose which alerts you get."],
];
const sw = c => `<i style="display:inline-block;width:12px;height:12px;border-radius:2px;background:${c};vertical-align:-1px"></i>`;
const line = (style) => `<svg width="34" height="12" style="vertical-align:-1px"><line x1="1" x2="33" y1="6" y2="6" ${style}/></svg>`;
const SIGNS = [
  ["Colours", [
    [`<span class="dot good" style="display:inline-block"></span>`, "Green: good, working normally."],
    [`<span class="dot warning" style="display:inline-block"></span>`, "Amber: works, but could be better or is unstable."],
    [`<span class="dot serious" style="display:inline-block"></span>`, "Orange: a problem worth fixing."],
    [`<span class="dot critical" style="display:inline-block"></span>`, "Red: a serious problem, or not working at all."],
    [`<span class="dot" style="display:inline-block"></span>`, "Grey: information only, no rating."],
    [`<span class="g-excellent">excellent</span> · <span class="g-good">good</span> · <span class="g-fair">fair</span> · <span class="g-poor">poor</span>`, "Signal grades, from best to worst. Point at a grade to see its range."],
  ]],
  ["Arrows and units", [
    ["↓ ↑", "↓ download (data coming in) and ↑ upload (data going out)."],
    ["MB · GB", "Amounts of data (how much)."],
    ["Mb/s · kb/s", "Speed (how much per second). 8 Mb/s moves 1 MB each second."],
    ["ms", "Delay, in thousandths of a second. Lower is better."],
  ]],
  ["Sidebar badges", [
    [`<span class="nb warning dot-only" style="display:inline-block"></span>`, "A dot next to a page: something there needs a look (amber) or is wrong (red)."],
    [`<span class="nb" style="display:inline-block">6</span>`, "A number: how many (devices online, or things to improve on Optimize)."],
    [`<span class="nb critical" style="display:inline-block">down</span>`, "The internet is down right now."],
    [`<span class="nb accent" style="display:inline-block">live</span>`, "Placement mode is running."],
  ]],
  ["Tags", [
    [`<span class="tag">you</span>`, "This PC, the one running NetCheck."],
    [`<span class="tag">offline</span>`, "Not connected right now; seen earlier."],
    [`<span class="tag">5G</span><span class="tag" style="background:color-mix(in srgb, var(--warning) 25%, var(--surface-2))">4G only</span>`, "The mobile link at that time: 5G paired, or 4G only (usually slower)."],
    [`<span class="tag">auto</span>`, "A scheduled speed test, not one you started."],
    [`<span class="tag">now</span>`, "Still happening."],
    [`<span class="xtag">SHAP</span>`, "Explained with SHAP: the numbers show how much each factor pushed the result."],
  ]],
  ["Charts", [
    [sw("var(--down)"), "Blue: download, or measured values."],
    [sw("var(--up)"), "Orange: upload."],
    [line('stroke="var(--down)" stroke-width="2" stroke-dasharray="5 4"'), "Dashed line: a forecast, or the “bad moments” line (90th percentile)."],
    [sw("color-mix(in srgb, var(--down) 25%, transparent)"), "Shaded band: the forecast's range. The real value should land inside it 8 times out of 10."],
    [`<svg width="14" height="12" style="vertical-align:-1px"><path d="M2,1 h10 l-5,7z" fill="var(--critical)"/></svg>`, "Red triangle with a line: an incident (lag spike, packet loss or outage) found by the anomaly detector."],
    [line('stroke="var(--text-2)" stroke-dasharray="2 3"'), "Dotted line marked “now”: left of it is measured, right of it is forecast."],
    [sw("color-mix(in srgb, var(--warning) 35%, transparent)"), "Amber shading on the signal chart: times on 4G only."],
    [line('stroke="var(--critical)" stroke-width="1.5" stroke-dasharray="6 4"'), "Red dashed line: a limit, like 0 dB on the signal chart (below it the signal is poor)."],
    [`<i style="display:inline-block;width:18px;height:12px;border-radius:2px;background:repeating-linear-gradient(45deg, var(--surface-2) 0 3px, transparent 3px 6px);outline:1px solid var(--line)"></i>`, "Hatched square on the heatmap: NetCheck wasn't running, so there's no data."],
  ]],
  ["Explanations", [
    [`<abbr class="term">SINR</abbr>`, "Dotted underline: point at it, tap it or tab to it for a plain explanation."],
    [`<span class="xinfo">i</span>`, "How a number is measured or calculated."],
    [`<span style="color:var(--accent);font-size:12px">▸ Why …?</span>`, "Opens the reasons behind a verdict, a flag or a forecast."],
    [`${sw("var(--up)")} ${sw("var(--down)")}`, "In “Why this forecast?”: orange raises the forecast, blue lowers it."],
    [`${sw("var(--critical)")} ${sw("var(--good)")}`, "In “What's behind your lag”: red adds delay, green removes it."],
  ]],
  ["Statuses", [
    ["Good · Can improve · Problem · Info", "How Optimize rates each check."],
    ["Active · Fallback · Learning", "Model status: working; using a simpler method until it has enough history; still collecting data."],
  ]],
];

function renderHelp() {
  const g = document.getElementById("helpGuide"); if (!g) return;
  g.innerHTML = `<ol class="hguide">${GUIDE.map(([p, t]) => `<li><a href="#${p.toLowerCase().replace(" signal", "")}">${esc(p)}</a><span>${esc(t)}</span></li>`).join("")}</ol>
    <p class="sub" style="margin:10px 0 0">Anywhere in NetCheck, words with a dotted underline explain themselves when you point at them or tap them, and an “i” says how a number is measured. The <b>Analyst</b> button (bottom right, or press /) answers questions about your figures in plain English, and every chart has an <b>Explain</b> button.</p>`;
  document.getElementById("helpSigns").innerHTML = `<div class="hsigns">${SIGNS.map(([h, rows]) => `<div><h3>${esc(h)}</h3><table><tbody>${rows.map(([s, t]) =>
    `<tr><td class="hs">${s}</td><td>${esc(t)}</td></tr>`).join("")}</tbody></table></div>`).join("")}</div>`;
  const q = document.getElementById("helpSearch"), box = document.getElementById("helpTerms"), toggle = document.getElementById("helpUnderline");
  const draw = () => {
    const s = (q.value || "").trim().toLowerCase();
    const hit = e => !s || [e.k, e.full, e.plain, ...(e.cs || []), ...(e.ci || [])].some(x => x && x.toLowerCase().includes(s));
    const parts = Object.entries(G).map(([gid, gname]) => {
      const items = T.filter(e => e.g === gid && hit(e));
      return items.length ? `<h3>${esc(gname)}</h3><div class="hterms">${items.map(e => `<div class="hterm"><div><b>${esc(e.k)}</b>${e.full ? ` <span class="sub">${esc(e.full)}</span>` : ""}</div>
        <div>${esc(e.plain)}</div>${e.good ? `<div class="sub">Good: ${esc(e.good)}</div>` : ""}</div>`).join("")}</div>` : "";
    }).join("");
    box.innerHTML = parts || `<p class="sub">Nothing matches “${esc(q.value)}”.</p>`;
  };
  q.oninput = draw; draw();
  toggle.checked = on;
  toggle.onchange = () => { on = toggle.checked; try { localStorage.setItem(KEY, on ? "1" : "0"); } catch {} on ? run() : unwrapAll(); };
}

window.NCGlossary = {run, terms: () => T};
fetch("/static/glossary.json").then(r => r.json()).then(d => {
  G = d.groups; T = d.terms;
  T.forEach(e => { e.id = e.k.toLowerCase().replace(/[^a-z0-9²]+/g, "-"); });
  M = [matcher("cs"), matcher("ci")];
  renderHelp(); run();
}).catch(e => console.warn("glossary not loaded:", e));
// a tooltip must not outlive the word it belongs to: hide it on page switch and on scroll
const hideTip = () => { const t = tipEl(); if (t) { t.style.display = "none"; delete t.dataset.pinned; } };
addEventListener("nc:show", () => { hideTip(); run(); });
addEventListener("scroll", hideTip, {passive: true});
watch(); run();
})();
