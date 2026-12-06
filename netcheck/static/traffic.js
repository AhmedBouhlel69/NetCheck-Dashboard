// NetCheck traffic page: what's busiest right now, and where the data went over a period (categories -> apps -> devices),
// day by day, with tables. Data: /api/traffic/live (views.live_tops) and /api/traffic (traffic.py).
// Category colours are the validated categorical palette (--cat-1..7 in index.html); the slot follows the category,
// never its rank, and everything outside the seven named categories folds into a grey "Other".
(() => {
const CAT_SLOT = {"Video & music": 1, "Social": 2, "Messaging & calls": 3, "Gaming": 4, "Google, Apple & Microsoft": 5,
  "Content networks (many apps)": 6, "Other websites & apps": 7};
const STACK = Object.keys(CAT_SLOT).concat(["Other"]);
const catKey = c => CAT_SLOT[c] ? c : "Other";
const catColor = c => CAT_SLOT[c] ? `var(--cat-${CAT_SLOT[c]})` : "var(--cat-o)";
const pct = v => v == null ? "–" : `${(v * 100).toFixed(v < 0.1 ? 1 : 0)}%`;
const niceMax = v => { if (!(v > 0)) return 1; const p = Math.pow(10, Math.floor(Math.log10(v))); for (const m of [1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10]) if (m * p >= v) return m * p; return 10 * p; };
const svcName = s => String(s || "").replace(/^unnamed servers \((.*)\)$/, "unnamed ($1)");
const letter = s => (svcName(s).replace(/^unnamed.*/, "?").match(/[A-Za-z0-9]/) || ["?"])[0].toUpperCase();
const change = (b, p) => { if (p == null || !p) return ""; const r = b / p - 1;
  return Math.abs(r) < 0.05 ? `<span class="sub">about the same</span>` : `<span class="sub">${r > 0 ? "▲" : "▼"} ${Math.abs(r * 100).toFixed(0)}%</span>`; };
let days = 30, R = null, L = null, svcCat = {};
try { days = +(localStorage.getItem("nc_tf_days") || 30) || 30; } catch {}

// ---------- right now ----------
function renderLive() {
  if (!L) return;
  const devIcon = d => NC.deviceIcon(d.type);
  $("#tfTopDev").innerHTML = L.devices.length ? L.devices.map(d => `<div class="tf-tile" data-tip="${esc(`<b>${esc(d.name)}</b><br>↓ ${esc(fmtRate(d.down_bps))} · ↑ ${esc(fmtRate(d.up_bps))}${d.top_service ? `<br>Busiest app: ${esc(svcName(d.top_service))}` : ""}`)}">
      <div class="tf-ic" aria-hidden="true">${devIcon(d)}${d.top_service ? (NC.brandIcon(d.top_service, "badge") || `<span class="badge">${esc(letter(d.top_service))}</span>`) : ""}</div>
      <div class="v">${esc(fmtRate(d.down_bps))}</div><div class="n">${esc(d.name)}</div></div>`).join("")
    : `<p class="sub" style="grid-column:1/-1">Nothing is downloading right now${typeof liveState !== "undefined" && !liveState.router?.logged_in ? " (log in to the router to see per-device speeds)" : ""}.</p>`;
  $("#tfTopApps").innerHTML = L.apps.length ? L.apps.map(a => { const c = svcCat[a.service];
      return `<div class="tf-tile" data-tip="${esc(`<b>${esc(svcName(a.service))}</b><br>${a.devices} device${a.devices === 1 ? "" : "s"}: ${esc(a.device_names.join(", "))}<br>${a.conns} open connection${a.conns === 1 ? "" : "s"}`)}">
        ${NC.brandIcon(a.service) || `<div class="tf-ic letter" aria-hidden="true" style="${c ? `background:color-mix(in srgb, ${catColor(c)} 22%, var(--surface-2))` : ""}">${esc(letter(a.service))}</div>`}
        <div class="v">${a.devices} device${a.devices === 1 ? "" : "s"}</div><div class="n">${esc(svcName(a.service))}</div></div>`; }).join("")
    : `<p class="sub" style="grid-column:1/-1">No named app has open connections right now.</p>`;
}

// ---------- the period ----------
function renderTiles() {
  const top = R.by_category[0];
  const up = R.prev_total_bytes ? R.total_bytes / R.prev_total_bytes - 1 : null;
  $("#tfTiles").innerHTML = `
    <div class="tile"><div class="sub">Traffic NetCheck could follow</div><div class="big">${esc(fmtB(R.total_bytes))}</div>
      <div class="sub">${up == null ? "no full previous period to compare" : `${up >= 0 ? "▲" : "▼"} ${Math.abs(up * 100).toFixed(0)}% vs the period before`}</div></div>
    <div class="tile"><div class="sub">Whole internet link</div><div class="big">${R.wan_bytes ? esc(fmtB(R.wan_bytes)) : "–"}</div>
      <div class="sub">the router's own counters</div></div>
    <div class="tile"><div class="sub">Biggest category</div><div class="big" style="font-size:18px">${top ? `<span class="chip-cat" style="background:${catColor(top.category)}"></span>${esc(top.category)}` : "–"}</div>
      <div class="sub">${top ? `${pct(top.share)} · ${esc(fmtB(top.bytes))}` : ""}</div></div>
    <div class="tile" data-tip="Per-app numbers come from the router's connection table. About 90% of traffic is handed to the router's hardware accelerator once a connection starts, so the table sees most but not all of it."><div class="sub">Share with a known app</div>
      <div class="big">${pct(R.coverage)}</div><div class="sub">of the link's traffic on the same days</div></div>`;
  $("#tfMeta").textContent = `${R.from} – ${R.to}`;
  $("#tfLegend").innerHTML = `<span class="legend">${STACK.map(c => `<span><i style="background:${catColor(c)}"></i>${esc(c === "Other websites & apps" ? "Other websites" : c === "Content networks (many apps)" ? "Content networks" : c)}</span>`).join("")}</span>`;
}

function renderFlow() {
  const el = $("#tfFlow"), W = Math.max(el.clientWidth || 0, 640);
  if (!R.pairs.length) { el.innerHTML = `<p class="sub empty">No traffic recorded for this period yet.</p>`; return; }
  const TOP_S = 10, TOP_D = 8;
  const sTot = {}, dTot = {};
  R.pairs.forEach(p => { sTot[p.service] = (sTot[p.service] || 0) + p.bytes; dTot[p.mac] = (dTot[p.mac] || 0) + p.bytes; });
  const topS = Object.entries(sTot).sort((a, b) => b[1] - a[1]).slice(0, TOP_S).map(e => e[0]);
  const topD = Object.entries(dTot).sort((a, b) => b[1] - a[1]).slice(0, TOP_D).map(e => e[0]);
  const devName = m => (R.by_device.find(d => d.mac === m) || {}).label || m;
  const S = s => topS.includes(s) ? s : "__other_s", D = m => topD.includes(m) ? m : "__other_d";
  const l1 = {}, l2 = {};  // category->service, service->device
  R.pairs.forEach(p => { const c = catKey(svcCat[p.service] || "Other"), s = S(p.service), d = D(p.mac);
    const k1 = c + "\u0001" + s, k2 = s + "\u0001" + d; l1[k1] = (l1[k1] || 0) + p.bytes; l2[k2] = (l2[k2] || 0) + p.bytes; });
  const sumBy = (obj, idx) => { const o = {}; for (const [k, v] of Object.entries(obj)) { const key = k.split("\u0001")[idx]; o[key] = (o[key] || 0) + v; } return o; };
  const cols = [
    Object.entries(sumBy(l1, 0)).sort((a, b) => STACK.indexOf(a[0]) - STACK.indexOf(b[0])),
    Object.entries(sumBy(l1, 1)).sort((a, b) => (a[0].startsWith("__") ? 1 : 0) - (b[0].startsWith("__") ? 1 : 0) || b[1] - a[1]),
    Object.entries(sumBy(l2, 1)).sort((a, b) => (a[0].startsWith("__") ? 1 : 0) - (b[0].startsWith("__") ? 1 : 0) || b[1] - a[1]),
  ];
  const total = cols[0].reduce((a, e) => a + e[1], 0) || 1;
  const GAP = 8, NW = 10, labelW = Math.min(170, W * 0.2);
  const maxN = Math.max(...cols.map(c => c.length)), H = Math.max(260, maxN * 34), avail = H - GAP * (maxN - 1);
  const xs = [labelW, W / 2 - NW / 2, W - labelW - NW];
  const scale = avail / total;
  const pos = cols.map((c, ci) => { let y = (H - (c.reduce((a, e) => a + Math.max(3, e[1] * scale), 0) + GAP * (c.length - 1))) / 2;
    const m = {}; for (const [k, v] of c) { const h = Math.max(3, v * scale); m[k] = {x: xs[ci], y, h, v, inOff: 0, outOff: 0}; y += h + GAP; } return m; });
  const label = (ci, k) => k === "__other_s" ? "Other apps" : k === "__other_d" ? "Other devices" : ci === 2 ? devName(k) : ci === 1 ? svcName(k) : k;
  const nodeColor = (ci, k) => ci === 0 ? catColor(k) : ci === 1 ? catColor(svcCat[k] || "Other") : "var(--text-2)";
  let svg = `<svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" role="img" aria-label="Traffic from categories to apps to devices">`;
  const link = (a, b, v, color, tip) => { const w = Math.max(1, v * scale), y0 = a.y + a.outOff + w / 2, y1 = b.y + b.inOff + w / 2;
    a.outOff += w; b.inOff += w; const x0 = a.x + NW, x1 = b.x, mx = (x0 + x1) / 2;
    return `<path class="link" d="M${x0},${y0} C${mx},${y0} ${mx},${y1} ${x1},${y1}" stroke="${color}" stroke-width="${w}" data-tip="${esc(tip)}"/>`; };
  const ord = (obj, ia, ib) => Object.entries(obj).sort((p, q) => {
    const [a1, b1] = p[0].split("\u0001"), [a2, b2] = q[0].split("\u0001");
    return (pos[ia][a1].y - pos[ia][a2].y) || (pos[ib][b1].y - pos[ib][b2].y); });
  for (const [k, v] of ord(l1, 0, 1)) { const [c, s] = k.split("\u0001");
    svg += link(pos[0][c], pos[1][s], v, catColor(c), `<b>${esc(c)} → ${esc(label(1, s))}</b><br>${esc(fmtB(v))} · ${pct(v / total)}`); }
  for (const [k, v] of ord(l2, 1, 2)) { const [s, d] = k.split("\u0001");
    svg += link(pos[1][s], pos[2][d], v, catColor(svcCat[s] || "Other"), `<b>${esc(label(1, s))} → ${esc(label(2, d))}</b><br>${esc(fmtB(v))} · ${pct(v / total)}`); }
  pos.forEach((m, ci) => { for (const [k, n] of Object.entries(m)) {
    svg += `<rect class="node" x="${n.x}" y="${n.y}" width="${NW}" height="${n.h}" rx="3" fill="${nodeColor(ci, k)}" data-tip="${esc(`<b>${esc(label(ci, k))}</b><br>${esc(fmtB(n.v))} · ${pct(n.v / total)}`)}"/>`;
    const tx = ci === 0 ? n.x - 8 : ci === 2 ? n.x + NW + 8 : n.x + NW + 6, anchor = ci === 0 ? "end" : "start", ty = n.y + n.h / 2;
    const name = label(ci, k), short = name.length > 26 ? name.slice(0, 25) + "…" : name;
    svg += `<text class="lbl" x="${tx}" y="${ty - (n.h > 22 ? 2 : -4)}" text-anchor="${anchor}" style="paint-order:stroke;stroke:var(--surface);stroke-width:3px">${esc(short)}</text>`;
    if (n.h > 22) svg += `<text class="lbl2" x="${tx}" y="${ty + 12}" text-anchor="${anchor}">${esc(fmtB(n.v))}</text>`; } });
  el.innerHTML = svg + "</svg>";
}

function renderDaily() {
  const el = $("#tfDaily"), D = R.daily;
  if (!D.some(d => d.total)) { el.innerHTML = `<p class="sub empty">No traffic recorded for this period yet.</p>`; return; }
  const W = Math.max(el.clientWidth, 320), H = 200, padL = 56, padR = 10, padT = 10, padB = 24, iw = W - padL - padR, ih = H - padT - padB;
  const stack = D.map(d => { const by = {}; for (const [c, v] of Object.entries(d.by_category)) by[catKey(c)] = (by[catKey(c)] || 0) + v; return by; });
  const max = niceMax(Math.max(...D.map(d => d.total)) * 1.05), Y = v => padT + ih - ih * v / max, bw = Math.max(3, iw / D.length - 4);
  let s = `<svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" role="img" aria-label="Traffic per day by category">`;
  for (let i = 0; i <= 4; i++) { const v = max * i / 4, y = Y(v);
    s += `<line x1="${padL}" x2="${W - padR}" y1="${y}" y2="${y}" class="grid"/><text x="${padL - 6}" y="${y + 4}" text-anchor="end" class="axis">${esc(fmtB(v))}</text>`; }
  const every = Math.max(1, Math.ceil(D.length / 7));
  D.forEach((d, i) => {
    const x = padL + i * (iw / D.length) + 2, segs = STACK.filter(c => stack[i][c]);
    let acc = 0;
    segs.forEach((c, j) => { const v = stack[i][c], y = Y(acc + v), h = Y(acc) - y, last = j === segs.length - 1, r = last ? Math.min(4, bw / 2, h) : 0;
      // 2px surface gap between segments: the segment is drawn 2px shorter at its top
      const hh = Math.max(0, h - (last ? 0 : 2));
      s += r ? `<path d="M${x},${y + h} V${y + r} q0,-${r} ${r},-${r} h${bw - 2 * r} q${r},0 ${r},${r} V${y + h} Z" fill="${catColor(c)}"/>`
             : `<rect x="${x}" y="${y + (h - hh)}" width="${bw}" height="${hh}" fill="${catColor(c)}"/>`;
      acc += v; });
    if (i % every === 0) s += `<text x="${x + bw / 2}" y="${H - 6}" text-anchor="middle" class="axis">${esc(new Date(d.day + "T12:00").toLocaleDateString(undefined, {day: "numeric", month: "short"}))}</text>`;
    const tip = `<b>${esc(new Date(d.day + "T12:00").toLocaleDateString(undefined, {weekday: "short", day: "numeric", month: "short"}))}</b><br>` +
      (d.total ? segs.slice().reverse().map(c => `<span style="color:${catColor(c)}">■</span> ${esc(c)}: ${esc(fmtB(stack[i][c]))}`).join("<br>") +
        `<br>Total followed: ${esc(fmtB(d.total))}${d.wan_bytes ? `<br>Whole link: ${esc(fmtB(d.wan_bytes))}` : ""}` : "no data");
    s += `<rect x="${padL + i * (iw / D.length)}" y="${padT}" width="${iw / D.length}" height="${ih}" fill="transparent" data-tip="${esc(tip)}"/>`;
  });
  el.innerHTML = s + `<line x1="${padL}" x2="${W - padR}" y1="${padT + ih}" y2="${padT + ih}" class="baseline"/></svg>`;
}

function renderTables() {
  const row = (chip, name, b, share, prev, extra = "") => `<tr><td>${chip}${name}${extra}</td><td class="num">${esc(fmtB(b))}</td><td class="num">${pct(share)}</td><td class="num">${change(b, prev)}</td></tr>`;
  const head = `<thead><tr><th></th><th class="num">Data</th><th class="num">Share</th><th class="num">vs before</th></tr></thead>`;
  $("#tfCats").innerHTML = `<table>${head}<tbody>${R.by_category.map(c => row(`<span class="chip-cat" style="background:${catColor(c.category)}"></span>`, esc(c.category), c.bytes, c.share, c.prev_bytes)).join("")}</tbody></table>`;
  $("#tfDevs").innerHTML = `<table>${head}<tbody>${R.by_device.slice(0, 12).map(d => row("", esc(d.label), d.bytes, d.share, d.prev_bytes)).join("")}</tbody></table>`;
  $("#tfSvcs").innerHTML = `<div class="table-wrap"><table>${head}<tbody>${R.by_service.slice(0, 20).map(s => row(`<span class="chip-cat" style="background:${catColor(s.category)}"></span>`,
      esc(svcName(s.service)), s.bytes, s.share, s.prev_bytes, ` <span class="sub">${esc(s.category || "")}</span>`)).join("")}</tbody></table></div>`;
  const N = R.new_services || [];
  $("#tfNew").innerHTML = N.length ? `<table><thead><tr><th>When</th><th>Device</th><th>App or site</th></tr></thead><tbody>${N.slice(0, 15).map(n =>
      `<tr><td style="white-space:nowrap">${esc(new Date(n.first * 1000).toLocaleString([], {weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit"}))}</td><td>${esc(n.label)}</td><td>${esc(svcName(n.service))}</td></tr>`).join("")}</tbody></table>`
    : `<p class="sub">Nothing new in this period.</p>`;
  $("#tfNote").innerHTML = `Apps are named from the router's connection table, the names servers give themselves (reverse DNS) and known address blocks.
    “Content networks” carry many different apps, so they can't be split further. History starts ${esc(R.history_from || "today")}; it's kept for 400 days.`;
}

function render() { if (!R) return; renderTiles(); renderFlow(); renderDaily(); renderTables(); }

async function loadPeriod() {
  try {
    R = await api(`/api/traffic?days=${days}`);
    svcCat = Object.fromEntries((R.by_service || []).map(s => [s.service, s.category]));
    render(); renderLive();
  } catch (e) { $("#tfFlow").innerHTML = `<p class="err">Couldn't load traffic: ${esc(e.message)}</p>`; }
}
async function loadLive() {
  try { L = await api("/api/traffic/live"); renderLive(); } catch {}
  clearTimeout(loadLive.t);
  if (!$('.module[data-mod="traffic"]').hidden) loadLive.t = setTimeout(loadLive, 10000);
}
document.querySelectorAll("#tfRange [data-days]").forEach(b => {
  b.setAttribute("aria-pressed", String(+b.dataset.days === days));
  b.onclick = () => { days = +b.dataset.days; try { localStorage.setItem("nc_tf_days", String(days)); } catch {}
    document.querySelectorAll("#tfRange [data-days]").forEach(x => x.setAttribute("aria-pressed", String(x === b))); loadPeriod(); };
});
function open() { loadPeriod(); loadLive(); }
addEventListener("nc:show", e => { if (e.detail === "traffic") open(); });
if (location.hash === "#traffic") open();
let lastW = 0, rt;
new ResizeObserver(([e]) => { const w = Math.round(e.contentRect.width); if (w === lastW) return; lastW = w;
  clearTimeout(rt); rt = setTimeout(() => { if (R) { renderFlow(); renderDaily(); } }, 120); }).observe($("#tfCard"));
})();
