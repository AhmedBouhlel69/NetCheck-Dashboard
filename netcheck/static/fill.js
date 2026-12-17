// Stat strips and charts for the pages that would otherwise be mostly empty: every number here comes from data the app already
// has (NC.data: insights, reliability, radio, router_health, live, devices, app) or from /api/dnsblock. Uses $, esc, api, fmtB,
// fmtRate, fmtDur, ago from index.html.
(() => {
const D = NC.data;
const f0 = v => v == null ? "–" : String(Math.round(v));
const f1 = v => v == null ? "–" : (Math.round(v * 10) / 10).toFixed(1);
// g = {level, pos} from NC.zoneOf(value, good, fair, higherIsBetter, top): the tile gets its status word, a tint when it isn't good, and a gauge
const tile = (label, val, sub = "", tone = "", unit = "", g = null) => {
  const tn = g && g.level ? NC.toneOf(g.level) : "";
  return `<div class="tile"${tn ? ` data-tone="${tn}"` : ""}>${tn ? `<div class="st"><span class="sub">${label}</span><b>${g.word || NC.LV_WORD[tn]}</b></div>` : `<div class="sub">${label}</div>`}<div class="big"${tone && !tn ? ` style="color:var(--${tone})"` : ""}>${val}${unit ? `<small>${unit}</small>` : ""}</div><div class="sub">${sub || "&nbsp;"}</div>${tn ? NC.gauge(g, false) : ""}</div>`;
};
const Z = NC.zoneOf;
// Internet and Traffic strips mark the figures that changed since the last update (NC.motion.changed). Rates that stream
// ("… now") change on every update, so a mark there would say nothing: they are left out.
const MARK_CHANGES = new Set(["cnStats", "mbStats", "opStats", "trNow"]);
const put = (id, html) => {
  const el = $("#" + id); if (!el) return;
  el.innerHTML = html;
  if (MARK_CHANGES.has(id)) NC.motion?.changed(el, {item: ".tile", key: ".sub", value: ".big", skip: / now$/i});
};
const med = a => { const s = a.filter(v => v != null).sort((x, y) => x - y); return s.length ? s[s.length >> 1] : null; };
const parseT = s => { const [d, t] = s.split(" "); const [y, m, dd] = d.split("-").map(Number); const [hh, mi] = t.split(":").map(Number); return new Date(y, m - 1, dd, hh, mi).getTime(); };
const pad2 = n => String(n).padStart(2, "0");
const hhmm = ms => { const d = new Date(ms); return `${pad2(d.getHours())}:${pad2(d.getMinutes())}`; };

// ---------------------------------------------------------------- a small line chart: lines, optional bars along the bottom
function chart(el, c) {
  if (!el) return;
  el.ncPlot = {times: c.x, series: c.lines.map(l => l.v), loss: c.bars?.v, left: 52, right: 12};
  const n = c.x.length; if (n < 2) { el.innerHTML = `<p class="sub" style="margin:8px 0">${esc(c.empty || "Collecting data…")}</p>`; return; }
  const W = Math.max(el.clientWidth, 300), H = c.h || 230, pl = 52, pr = 12, pt = 10, pb = 26, iw = W - pl - pr, ih = H - pt - pb;
  const t0 = c.x[0], t1 = c.x[n - 1], X = t => pl + iw * (t - t0) / Math.max(1, t1 - t0);
  let mx = Math.max(1e-9, ...c.lines.flatMap(l => l.v.filter(v => v != null))) * 1.1;
  const p10 = Math.pow(10, Math.floor(Math.log10(mx))); mx = [1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10].map(m => m * p10).find(v => v >= mx) || mx;
  const Y = v => pt + ih * (1 - v / mx);
  let s = "";
  for (let i = 0; i <= 4; i++) { const v = mx * i / 4; s += `<line x1="${pl}" x2="${W - pr}" y1="${Y(v)}" y2="${Y(v)}" stroke="var(--line)"/><text class="axis" x="${pl - 6}" y="${Y(v) + 4}" text-anchor="end">${c.yFmt(v)}</text>`; }
  const ticks = c.ticks || 6;
  for (let i = 0; i <= ticks; i++) { const t = t0 + (t1 - t0) * i / ticks; s += `<text class="axis" x="${X(t)}" y="${H - 6}" text-anchor="${i === 0 ? "start" : i === ticks ? "end" : "middle"}">${c.xFmt(t)}</text>`; }
  if (c.bars) { const bw = Math.max(2, iw / n - 1), bm = Math.max(1e-9, ...c.bars.v) ;
    c.bars.v.forEach((v, i) => { if (v > 0) { const h = Math.max(3, 0.28 * ih * v / bm); s += `<rect x="${(X(c.x[i]) - bw / 2).toFixed(1)}" y="${(pt + ih - h).toFixed(1)}" width="${bw.toFixed(1)}" height="${h.toFixed(1)}" rx="2" fill="${c.bars.color}" opacity=".8"/>`; } }); }
  for (const l of c.lines) {
    // a stretch with no samples (the PC was asleep, Theta was closed) is a break in the line, not a slope
    let d = "", pen = false, seg = [];
    const flush = () => { if (l.fill && seg.length > 1) s += `<path d="M${seg.map(p => p.join(" ")).join("L")} L${seg.at(-1)[0]} ${Y(0)} L${seg[0][0]} ${Y(0)}Z" fill="${l.color}" opacity=".14"/>`; seg = []; };
    c.x.forEach((t, i) => { const v = l.v[i];
      if (v == null || (i && c.gap && t - c.x[i - 1] > c.gap)) { pen = false; flush(); if (v == null) return; }
      d += `${pen ? "L" : "M"}${X(t).toFixed(1)} ${Y(v).toFixed(1)}`; pen = true; seg.push([X(t).toFixed(1), Y(v).toFixed(1)]); });
    flush();
    s += `<path d="${d}" fill="none" stroke="${l.color}" stroke-width="2" stroke-linejoin="round"${l.dash ? ' stroke-dasharray="5 4"' : ""}/>`;
  }
  // hover: one slice per sample with its values in the shared tooltip
  const sw = iw / n;
  c.x.forEach((t, i) => { const tip = `<b>${c.xFmt(t)}</b>` + c.lines.map(l => l.v[i] == null ? "" : `<br>${l.name}: ${c.yFmt(l.v[i], true)}`).join("") + (c.bars ? `<br>${c.bars.name}: ${c.bars.fmt(c.bars.v[i])}` : "");
    s += `<rect x="${(X(t) - sw / 2).toFixed(1)}" y="${pt}" width="${sw.toFixed(1)}" height="${ih}" fill="transparent" data-tip="${esc(tip)}"/>`; });
  // the values are in the pointer tooltip, so the label carries the range for everyone else
  const sum = c.lines.map(l => { const v = l.v.filter(x => x != null); return v.length ? `${l.name}: lowest ${c.yFmt(Math.min(...v), true)}, median ${c.yFmt(med(v), true)}, highest ${c.yFmt(Math.max(...v), true)}` : ""; }).filter(Boolean).join("; ");
  el.innerHTML = `<svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(c.label + (sum ? ". " + sum : ""))}">${s}</svg>`;
}
const legend = items => items.map(([col, t]) => `<span><i style="background:${col}"></i>${t}</span>`).join("");
NC.chart = chart; NC.legend = legend;  // shared with livemon.js

// ---------------------------------------------------------------- Connection: the last day in numbers, a latency chart, this month's data
function connection() {
  const I = D.insights, L = I?.latency, R = D.reliability;
  if (!L) return;
  const st = L.stats || {}, S = L.series || [], up = R?.uptime?.["24h"];
  const gw = med(S.map(p => p.rtt_gw));
  put("cnStats",
    tile("Median ping", f0(st.median), "last 24 hours", "", "ms", Z(st.median, 80, 200)) +
    tile("95th percentile", f0(st.p95), "1 reply in 20 is slower", "", "ms", Z(st.p95, 150, 300)) +
    tile("Jitter", f0(st.jitter), "average change between pings", "", "ms", Z(st.jitter, 30, 60)) +
    tile("Packet loss", f1(st.loss), "of pings unanswered", "", "%", Z(st.loss, 1, 10)) +
    tile("Availability", up?.pct != null ? (up.pct >= 99.95 && up.pct < 100 ? up.pct.toFixed(2) : up.pct.toFixed(1)) : f1(st.availability), up?.pct != null ? `${up.outages} outage${up.outages === 1 ? "" : "s"}, ${fmtDur(up.down_s)} down` : "", "", "%", Z(up?.pct != null ? up.pct : st.availability, 99.9, 99, true, 100)) +
    tile("Wi-Fi hop", f1(gw), "PC to router, median", "", "ms", Z(gw, 20, 100)));
  $("#cnLegend").innerHTML = `<span class="legend">${legend([["var(--accent)", "Internet ping"], ["var(--muted)", "Router (Wi-Fi hop)"], ["var(--critical)", "Packet loss"]])}</span>`;
  const wasOpen = $("#cnChart details")?.open;
  chart($("#cnChart"), {x: S.map(p => parseT(p.t)), lines: [{v: S.map(p => p.rtt), color: "var(--accent)", name: "ping", fill: true}, {v: S.map(p => p.rtt_gw), color: "var(--muted)", name: "router"}],
    bars: {v: S.map(p => p.loss || 0), color: "var(--critical)", name: "loss", fmt: v => `${f1(v)}%`}, yFmt: v => `${f0(v)} ms`, xFmt: hhmm, gap: 20 * 60000, label: "Ping and packet loss over the last 24 hours", empty: "No latency samples yet."});
  // the same data as a table, for keyboard and screen-reader users (the chart shows values on hover only)
  const byH = new Map();
  S.forEach(p => { const h = p.t.slice(0, 13); (byH.get(h) || byH.set(h, []).get(h)).push(p); });
  if (byH.size) $("#cnChart").insertAdjacentHTML("beforeend", `<details class="why"><summary>Show as a table</summary><div class="table-wrap" tabindex="0" role="region" aria-label="Ping and loss by hour"><table><thead><tr><th>Hour</th><th class="num">Median ping</th><th class="num">Worst loss</th></tr></thead><tbody>${[...byH].reverse().map(([h, a]) =>
    `<tr><td>${esc(h.slice(5).replace(" ", " · ") + ":00")}</td><td class="num">${f0(med(a.map(p => p.rtt)))} ms</td><td class="num">${f1(Math.max(...a.map(p => p.loss || 0)))}%</td></tr>`).join("")}</tbody></table></div></details>`);
  if (wasOpen) $("#cnChart details").open = true;
  const M = I.month;
  if (M) {
    const quota = M.quota_gb ? M.quota_gb * 1e9 : null, today = D.live?.wan_usage ? (D.live.wan_usage.today_down || 0) + (D.live.wan_usage.today_up || 0) : null;
    put("cnData", `<div style="display:flex;align-items:baseline;gap:8px"><span class="big">${esc(fmtB(M.used))}</span><span class="sub">since ${esc(M.period_start)}</span></div>
      ${quota ? `<div class="quota"><i style="width:${Math.min(100, 100 * M.used / quota).toFixed(1)}%;background:var(--${M.projected > quota ? "warning" : "down"})"></i></div><div class="sub">${f0(100 * M.used / quota)}% of ${M.quota_gb} GB</div>` : ""}
      <div class="kvl" style="margin-top:10px">
        ${today != null ? `<div><span>Today</span><b>${esc(fmtB(today))}</b></div>` : ""}
        <div><span>Daily average</span><b>${esc(fmtB(M.daily_rate))}</b></div>
        <div><span>Expected by ${esc(M.period_end)}</span><b style="${quota && M.projected > quota ? "color:var(--warning-text)" : ""}">${esc(fmtB(M.projected))}</b></div>
        <div><span>Days left</span><b>${f0(M.days_left)}</b></div></div>
      ${quota ? "" : `<p class="sub" style="margin:10px 0 0"><a href="#insights">Set your data plan</a> to see how much is left.</p>`}`);
  }
}

// ---------------------------------------------------------------- the router's line rate, live: a ring buffer filled from /api/live
const buf = [];
function onLive(L) {
  const w = L?.wan_rate; if (!w || w.down_bps == null) return;
  if (L.wan_hist?.length) { buf.length = 0; for (const [t, d, u] of L.wan_hist) buf.push({t: t * 1000, d, u}); }  // the server keeps the last 10 minutes
  else { buf.push({t: Date.now(), d: w.down_bps, u: w.up_bps}); while (buf.length > 150) buf.shift(); }
  renderLive();
}
function liveChart(id, metaId) {
  const el = $("#" + id); if (!el || !el.offsetParent) return;  // not drawn for a page that is not open: it redraws when it opens (NC.onWidth)
  const m = $("#" + metaId), last = buf.at(-1);
  if (m) m.textContent = last ? `now ↓ ${fmtRate(last.d)} · ↑ ${fmtRate(last.u)}` : "";
  chart(el, {x: buf.map(b => b.t), lines: [{v: buf.map(b => b.d), color: "var(--down)", name: "download", fill: true}, {v: buf.map(b => b.u), color: "var(--up)", name: "upload"}], h: 200,
    yFmt: (v, tip) => fmtRate(v), xFmt: t => `${pad2(new Date(t).getMinutes())}:${pad2(new Date(t).getSeconds())}`, ticks: 5, label: "Router internet traffic, live", empty: "Collecting the router's line rate… (a point every few seconds)"});
}
function renderLive() { if (document.hidden) return; liveChart("rlLive", "rlLiveMeta"); liveChart("trLive", "trLiveMeta"); trafficNow(); }
function trafficNow() {
  const L = D.live, w = L?.wan_rate, u = L?.wan_usage; if (!w) { put("trNow", ""); return; }
  const dev = (D.devices?.devices || []).filter(d => d.online).length, tot = u ? (u.today_down || 0) + (u.today_up || 0) : null;
  put("trNow", tile("Download now", fmtRate(w.down_bps).replace(/ .*/, ""), "", "", fmtRate(w.down_bps).replace(/^\S+ /, "")) + tile("Upload now", fmtRate(w.up_bps).replace(/ .*/, ""), "", "", fmtRate(w.up_bps).replace(/^\S+ /, "")) +
    tile("Today", tot == null ? "–" : esc(fmtB(tot)), u ? `↓ ${esc(fmtB(u.today_down))} · ↑ ${esc(fmtB(u.today_up))}` : "") +
    tile("Since the router started", u ? esc(fmtB(u.total_down + u.total_up)) : "–", u ? `↓ ${esc(fmtB(u.total_down))} · ↑ ${esc(fmtB(u.total_up))}` : "") + tile("Devices online", dev, `of ${(D.devices?.devices || []).length} known`));
}
function share() {
  const S = D.insights?.devices?.share24; if (!S) return;
  const top = S.slice(0, 8), mx = Math.max(1, ...top.map(d => d.bytes)), all = S.reduce((a, d) => a + d.bytes, 0);
  put("rlShare", top.length ? `<div class="rank">${top.map(d => `<div class="rank-row"><span class="nm" title="${esc(d.name)}">${esc(d.name)}</span><span class="qbar" style="margin:0"><i style="width:${(100 * d.bytes / mx).toFixed(1)}%;background:var(--down)"></i></span><span class="num">${esc(fmtB(d.bytes))}</span></div>`).join("")}</div>
    <p class="sub" style="margin:10px 0 0">${f0(100 * top.reduce((a, d) => a + d.bytes, 0) / Math.max(1, all))}% of ${esc(fmtB(all))} in the last 24 hours.</p>` : `<p class="sub">No per-device data yet.</p>`);
}

// ---------------------------------------------------------------- Mobile signal, Stability, Devices control, Settings
function mobile() {
  const S = D.radio?.stats; if (!S) return;
  put("mbStats", tile("On 5G", f1(S.paired_pct), "of the last 24 h", "", "%", Z(S.paired_pct, 80, 50, true, 100)) + tile("4G signal", f1(S.lte_sinr), "SINR, median", "", "dB", Z(S.lte_sinr, 13, 0, true, 30)) + tile("5G signal", f1(S.nr_sinr), "SINR, median", "", "dB", Z(S.nr_sinr, 13, 0, true, 30)) +
    tile("4G strength", f0(S.lte_rsrp), "RSRP, median", "", "dBm", Z(S.lte_rsrp, -90, -100, true, -70)) + tile("Cell handovers", S.handovers, "changes of tower", "") + tile("5G drops", S.drops, "lost the 5G leg", "", "", Z(S.drops, 0, 3)));
}
function stability() {
  const O = D.router_health; if (!O) return;
  const S = O.system || {}, rb = O.reboots || [], un = rb.filter(r => (r.cause || "").startsWith("unexpected")).length;
  put("stbStats", tile("Router uptime", S.uptime_s != null ? esc(fmtDur(S.uptime_s)) : "–", O.boot_ts ? `since ${new Date(O.boot_ts * 1000).toLocaleString([], {day: "numeric", month: "short", hour: "2-digit", minute: "2-digit"})}` : "") +
    tile("Restarts, 30 days", rb.length, `${un} on its own`, "", "", Z(un, 0, 1)) + tile("Load", S.load ? f1(S.load[0]) : "–", "1-minute average") +
    tile("Memory used", f0(S.mem_used_pct), "of " + (S.mem_total ? fmtB(S.mem_total) : "–"), "", "%", Z(S.mem_used_pct, 75, 90)) + tile("Swap in use", S.swap_used != null ? esc(fmtB(S.swap_used)) : "–", "memory spilling to storage", "", "", S.swap_used != null ? Z(S.swap_used / 2 ** 20, 16, 64) : null));
}
function control() {
  const V = D.devices, L = V?.devices; if (!L) return;
  const on = L.filter(d => d.online).length, bl = (V.control?.active || []).length, ws = L.filter(d => d.control?.watch).length, q = L.filter(d => d.control?.quarantined).length,
    sc = L.filter(d => (d.control?.schedules || []).length || d.control?.pause_until).length;
  const W = (level, word) => ({level, word, pos: null});
  put("ctStats", tile("Online now", on, `of ${L.length} known`) + tile("Offline", L.length - on, "seen before") + tile("Blocked", bl, "no internet", "", "", bl ? W("critical", "Active") : null) + tile("Paused or scheduled", sc, "limited by time", "", "", sc ? W("warning", "Active") : null) +
    tile("Watched", ws, "alert on join or leave") + tile("Waiting for approval", q, "new devices held", "", "", q ? W("warning", "Needs you") : null));
  // the Devices tab: who is on, how busy, how many have a weak Wi-Fi link or a warning
  const dn = L.filter(d => d.online), sig = dn.map(d => d.wifi?.signal).filter(v => v != null), weak = sig.filter(v => v < -75).length, fl = L.filter(d => (d.flags || []).some(f => f.level === "warning")).length;
  const ld = dn.reduce((a, d) => a + (d.live?.down_bps || 0), 0), lu = dn.reduce((a, d) => a + (d.live?.up_bps || 0), 0), td = L.reduce((a, d) => a + (d.usage?.today_down || 0) + (d.usage?.today_up || 0), 0);
  put("dvStats", tile("Online now", on, `of ${L.length} known`) + tile("Busy right now", fmtRate(ld + lu).replace(/ .*/, ""), `↓ ${fmtRate(ld)} · ↑ ${fmtRate(lu)}`, "", fmtRate(ld + lu).replace(/^\S+ /, "")) +
    tile("Used today", esc(fmtB(td)), "all devices together") +
    (sig.length ? tile("Wi-Fi signal", f0(Math.min(...sig)), weak ? `${weak} device${weak === 1 ? "" : "s"} weak · weakest shown` : "weakest device, dBm", "", "dBm", Z(Math.min(...sig), -67, -75, true, -40))
      : tile("Offline", L.length - on, "seen before")) +
    tile("Flagged", fl, fl ? "devices with a warning" : "nothing unusual", "", "", fl ? W("warning", "Check") : null));
}
// every device that has a rule on it: blocked, paused, on a schedule, watched or held for approval
function rules() {
  const L = D.devices?.devices; if (!L) return;
  const nm = d => d.custom_name || d.hostname || d.names?.dhcp || d.mac;
  const R = L.map(d => { const c = d.control || {}, tags = [];
    if (c.blocked) tags.push(["critical", "Blocked"]); if (c.quarantined) tags.push(["warning", "Waiting for approval"]);
    if (c.pause_until) tags.push(["warning", `Paused until ${new Date(c.pause_until * 1000).toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"})}`]);
    (c.schedules_text || []).forEach(t => tags.push(["", t])); if (c.watch) tags.push(["", "Watched"]);
    return {d, tags}; }).filter(r => r.tags.length);
  // devices the router holds back that haven't shown up in the scan (new MACs waiting for approval)
  const known = new Set(L.map(d => d.mac));
  (D.devices.control?.active || []).filter(m => !known.has(m)).forEach(m => R.push({d: {mac: m, ip: "", type: "Not seen on the network yet"}, tags: [["warning", "Blocked until approved"]]}));
  $("#ctRulesMeta").textContent = R.length ? `${R.length} device${R.length === 1 ? "" : "s"}` : "";
  const rank = {critical: 2, warning: 1, "": 0};
  put("ctRules", R.length ? `<div class="inc-list">${R.map(({d, tags}) => { const tn = tags.map(t => t[0]).sort((x, y) => rank[y] - rank[x])[0] || "";
    return `<div class="inc" data-tone="${tn}"><span class="dot ${tn || "good"}"></span>
      <div class="w"><b>${esc(nm(d))}</b><div class="sub">${esc(d.ip || "")}${d.ip && d.type ? " · " : ""}${esc(d.type || "")}</div>
        <div class="rule-tags">${tags.map(([t, l]) => `<span class="tag" ${t ? `style="background:color-mix(in srgb, var(--${t}) 22%, var(--surface-2))"` : ""}>${esc(l)}</span>`).join(" ")}</div></div>
      <div class="n"><b>${d.usage ? esc(fmtB((d.usage.today_down || 0) + (d.usage.today_up || 0))) : "–"}</b><div class="sub">${d.online ? "online · today" : "offline"}</div></div></div>`; }).join("")}</div>`
    : `<p class="sub" style="margin:4px 0">No device has a rule. Open a device on the Devices tab to pause it, block it or give it a schedule.</p>`);
}
// Optimize: what the analysis will look at, with the reading for each one right now
let lastSpeed = null;
async function loadLastSpeed() { try { lastSpeed = ((await api("/api/speedtests?limit=1")).tests || [])[0] || null; optimize(); } catch {} }
function optimize() {
  const R = D.radio?.now, H = D.router_health?.health, M = D.insights?.month, T = D.test, devs = (D.devices?.devices || []).slice();
  const rank = {poor: 0, fair: 1, good: 2}, tone = g => g === "poor" ? "critical" : g === "fair" ? "warning-text" : "good-text";
  const legs = [["4G", R?.lte], ["5G", R?.nr]].filter(([, l]) => l && l.grades);
  const worst = legs.slice().sort((a, b) => rank[a[1].grades.sinr] - rank[b[1].grades.sinr])[0];
  const lag = lastSpeed ? Math.max(lastSpeed.load_down_ms || 0, lastSpeed.load_up_ms || 0) : 0;
  const dns = T?.dns?.filter(d => d.ok).sort((a, b) => a.ms - b.ms);
  const top = devs.filter(d => d.usage).sort((a, b) => (b.usage.today_down + b.usage.today_up) - (a.usage.today_down + a.usage.today_up))[0];
  put("opStats", tile("Mobile link", worst ? worst[1].grades.sinr[0].toUpperCase() + worst[1].grades.sinr.slice(1) : "–", worst ? `${worst[0]} signal ${f0(worst[1].sinr)} dB SINR` : "log in to the router", "", "", worst ? Z(worst[1].sinr, 13, 0, true, 30) : null) +
    tile("Lag under load", lag ? f0(lag) : "–", lag ? `ms at worst, from the last speed test` : "run a speed test", "", lag ? "ms" : "", lag ? Z(lag, 60, 150) : null) +
    tile("Fastest DNS", dns?.length ? f0(dns[0].ms) : "–", dns?.length ? dns[0].server : "run the connection check", "", dns?.length ? "ms" : "") +
    tile("Router health", H ? f0(H.score) : "–", H ? `${H.level}` : "log in to the router", "", "", H ? {level: H.level, pos: null} : null) +
    tile("Busiest device today", top ? esc(fmtB(top.usage.today_down + top.usage.today_up)) : "–", top ? esc(top.custom_name || top.hostname || top.mac) : "") +
    tile("Data this month", M ? esc(fmtB(M.used)) : "–", M ? `expected ${esc(fmtB(M.projected))} by ${esc(M.period_end)}` : ""));
}
function app() {
  const A = D.app; if (!A) return;
  const up = A.started ? fmtDur(Date.now() / 1000 - A.started) : "–", lan = A.lan || {};
  put("appStats", tile("Theta running for", esc(up), A.mode === "background" ? "in the background" : "in a window") + tile("Starts at login", A.task?.installed ? "Yes" : "No", A.task?.installed ? esc(A.task.state || "") : "off") +
    tile("Phone view", lan.running ? "On" : "Off", lan.running ? `${lan.phones || 0} phone${lan.phones === 1 ? "" : "s"} signed in` : "") + tile("Platform", esc(A.platform || "–"), `process ${A.pid}`));
}

// ---------------------------------------------------------------- Router: ad blocking
let dnsT = null;
async function blocking() {
  if ($('.module[data-mod="router"]').hidden) return;
  try {
    const B = await api("/api/dnsblock"), L = B.list || {}, st = !B.installed ? "Not set up" : B.paused_until ? "Paused" : B.enabled ? "On" : "Off";
    put("bkStats", tile("Blocking", st, B.paused_until ? `until ${new Date(B.paused_until * 1000).toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"})}` : "at the router's DNS", B.enabled && !B.paused_until ? "good-text" : "warning-text") +
      tile("Domains blocked", L.domains_est ? Math.round(L.domains_est).toLocaleString() : "–", "estimated, all lists") + tile("Lists updated", L.updated ? esc(ago(L.updated)) : "–", B.cron ? "refreshed daily" : "") +
      tile("Force router DNS", B.forcedns ? "Yes" : "No", B.forcedns ? "devices can't bypass it" : "devices may use their own DNS"));
  } catch {}
}

// ---------------------------------------------------------------- wiring
const redraw = () => { connection(); renderLive(); };
NC.on(k => {
  if (k === "insights") { connection(); share(); optimize(); }
  else if (k === "test") optimize();
  else if (k === "reliability") connection();
  else if (k === "live") onLive(D.live);
  else if (k === "radio") { mobile(); optimize(); }
  else if (k === "router_health") { stability(); optimize(); }
  else if (k === "devices") { control(); rules(); trafficNow(); optimize(); }
  else if (k === "app") app();
});
addEventListener("nc:show", e => { if (e.detail === "router") blocking(); });
addEventListener("nc:view", e => { if (e.detail.mod === "router" && e.detail.view === "blocking") blocking(); });
setInterval(blocking, 60000); setInterval(app, 30000);
for (const mod of ["connection", "traffic"]) NC.onWidth(document.querySelectorAll(`.module[data-mod="${mod}"] > [data-v]`), redraw);
connection(); share(); mobile(); stability(); control(); rules(); app(); optimize(); loadLastSpeed(); if (D.live) onLive(D.live);
})();
