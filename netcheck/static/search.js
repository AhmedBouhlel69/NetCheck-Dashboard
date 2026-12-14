// Search in the top bar (Ctrl K): jump to any page, or to a device by name, address or maker. Pages come from nav.js (NC.pages),
// devices from NC.data.devices. Arrow keys move, Enter goes, Esc closes.
(() => {
const input = document.getElementById("hdrSearch"), list = document.getElementById("hdrSearchList");
if (!input || !list) return;
const D = NC.data;
// words people use for a page that its name doesn't have
const ALIAS = {
  connection: "ping latency jitter loss dns check public ip", "connection/speed": "speedtest bandwidth download upload mbps lag bufferbloat", "connection/router": "login password sign in",
  mobile: "5g 4g sinr rsrp signal tower placement", "mobile/history": "radio drops handover", reliability: "uptime downtime incidents alerts notifications", "reliability/stability": "restarts reboot crash",
  optimize: "fix tune improve analyze", devices: "clients phones computers who is online", "devices/control": "block pause schedule parental approve",
  traffic: "live now busiest apps", "traffic/where": "flow categories days", "traffic/breakdown": "tables services new apps", router: "health score radios wi-fi memory",
  "router/blocking": "ads adblock malware dns", "router/history": "memory load restarts 30 days", audit: "sla report weekly pdf grade", "audit/kpis": "targets kpi", "audit/weeks": "history trend",
  insights: "forecast data plan quota billing prediction", "insights/lag": "latency drivers shap", "insights/usage": "heatmap hours best time game call", "insights/models": "anomaly clusters ml",
  help: "guide", "help/signs": "colours colors badges signs", "help/words": "glossary dictionary meaning abbreviations", settings: "start login phone qr restart quit general explanations model ollama", "settings/notifications": "alerts toast recovery",
  "settings/appearance": "theme dark light",
};
const esc2 = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
let items = [], active = -1;

const score = (q, ...fields) => {  // word starts beat substrings; every word of the query has to match somewhere
  const words = q.split(/\s+/).filter(Boolean); let total = 0;
  for (const w of words) {
    let best = 0;
    fields.forEach((f, i) => { const t = String(f || "").toLowerCase(), at = t.indexOf(w);
      if (at < 0) return; const start = at === 0 || /[\s\-/·.:]/.test(t[at - 1]); best = Math.max(best, (start ? 3 : 1) * (i === 0 ? 3 : 1)); });
    if (!best) return 0; total += best;
  }
  return total;
};
const devName = d => d.custom_name || d.hostname || d.names?.dhcp || d.names?.mdns || d.names?.dns || d.mac;

function build(q) {
  q = q.trim().toLowerCase();
  const pages = NC.pages().map(p => ({kind: "page", p, s: q ? score(q, p.label, p.group, ALIAS[p.id], p.id.replace("/", " ")) : (p.first ? 1 : 0)})).filter(x => x.s).sort((a, b) => b.s - a.s).slice(0, q ? 8 : 8);
  const devs = q ? (D.devices?.devices || []).map(d => ({kind: "dev", d, s: score(q, devName(d), d.ip, d.mac, d.vendor, d.type)})).filter(x => x.s).sort((a, b) => b.s - a.s).slice(0, 6) : [];
  return [...pages, ...devs];
}
function render() {
  const q = input.value;
  items = build(q); active = items.length ? 0 : -1;
  if (!items.length) { list.innerHTML = `<div class="hs-empty">Nothing matches “${esc2(q.trim())}”.</div>`; return; }
  let html = "", last = "";
  items.forEach((it, i) => {
    const group = it.kind === "page" ? (q.trim() ? "Pages" : "Go to") : "Devices";
    if (group !== last) { html += `<div class="hs-group" role="presentation">${group}</div>`; last = group; }
    if (it.kind === "page") html += `<div class="hs-item" role="option" id="hs${i}" data-i="${i}"><span class="hs-t">${esc2(it.p.label)}</span><span class="hs-s">${esc2(it.p.group)}</span></div>`;
    else html += `<div class="hs-item" role="option" id="hs${i}" data-i="${i}">${NC.deviceTile(it.d, "hs-ic")}<span class="hs-t">${esc2(devName(it.d))}</span><span class="hs-s">${esc2(it.d.ip || it.d.mac)}${it.d.online ? "" : " · offline"}</span></div>`;
  });
  list.innerHTML = html; mark();
}
function mark() {
  list.querySelectorAll(".hs-item").forEach(el => { const on = +el.dataset.i === active; el.classList.toggle("on", on); el.setAttribute("aria-selected", String(on)); if (on) el.scrollIntoView({block: "nearest"}); });
  input.setAttribute("aria-activedescendant", active >= 0 ? "hs" + active : "");
}
function open() { if (!list.hidden) return; list.hidden = false; input.setAttribute("aria-expanded", "true"); render(); }
function close() { list.hidden = true; input.setAttribute("aria-expanded", "false"); input.removeAttribute("aria-activedescendant"); }
function go(it) {
  if (!it) return;
  close(); input.value = ""; input.blur();
  if (it.kind === "page") { location.hash = it.p.id; return; }
  location.hash = "devices";
  setTimeout(() => { const s = document.getElementById("devSearch"); if (s) { s.value = it.d.ip || it.d.mac; s.dispatchEvent(new Event("input", {bubbles: true})); } }, 260);
}

input.addEventListener("focus", open);
input.addEventListener("input", () => { open(); render(); });
input.addEventListener("keydown", e => {
  if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); open(); if (items.length) { active = (active + (e.key === "ArrowDown" ? 1 : -1) + items.length) % items.length; mark(); } }
  else if (e.key === "Enter") { e.preventDefault(); go(items[active]); }
  else if (e.key === "Escape") { if (input.value) { input.value = ""; render(); } else { close(); input.blur(); } }
});
list.addEventListener("mousedown", e => { const el = e.target.closest(".hs-item"); if (el) { e.preventDefault(); go(items[+el.dataset.i]); } });
list.addEventListener("mousemove", e => { const el = e.target.closest(".hs-item"); if (el && +el.dataset.i !== active) { active = +el.dataset.i; mark(); } });
document.addEventListener("mousedown", e => { if (!e.target.closest(".hdr-search")) close(); });
document.addEventListener("keydown", e => {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); input.focus(); input.select(); }
});
NC.on(k => { if (k === "devices" && !list.hidden && input.value) render(); });
})();
