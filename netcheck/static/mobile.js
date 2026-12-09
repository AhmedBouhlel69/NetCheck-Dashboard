// NetCheck mobile link (5G NSA): live 4G anchor + 5G leg readings, SINR timeline, link events,
// latency/loss by radio state, and placement mode. Uses helpers from index.html and timeChart from insights.js.
(() => {
const pad2 = n => String(n).padStart(2, "0");
const parseT = s => { const [d, t] = s.split(" "); const [y, m, dd] = d.split("-").map(Number); const [hh, mi] = t.split(":").map(Number); return new Date(y, m - 1, dd, hh, mi); };
const hm = d => `${pad2(d.getHours())}:${pad2(d.getMinutes())}`;
const SCALE = {rsrp: [-125, -70], rsrq: [-25, -5], sinr: [-10, 30]};
const UNIT = {rsrp: "dBm", rsrq: "dB", sinr: "dB"};
const fmtV = v => v == null ? "–" : (Math.round(v * 10) / 10).toString();
let D = null, placing = false, placeTimer = null, placeStart = 0, trail = [];

function meter(metric, v, g) {
  const [lo, hi] = SCALE[metric], p = v == null ? 0 : Math.max(3, Math.min(100, 100 * (v - lo) / (hi - lo)));
  const col = g === "poor" ? "var(--critical)" : g === "fair" ? "var(--warning)" : "var(--good)";
  return `<div class="meter-row"><span class="sub">${metric.toUpperCase()}</span><span class="num">${fmtV(v)} ${UNIT[metric]}</span>
    <div class="meter"><i style="width:${p}%;background:${col}"></i></div><span class="g-${g || ""}" style="font-size:12px" data-tip="${esc(XAI.gradeTip(D?.scale, metric, UNIT[metric], g))}">${g || "–"}</span></div>`;
}

function gradeTable() {  // the thresholds behind every grade on this page (radio.py)
  const S = D?.scale; if (!S) return "";
  const rows = [["sinr", "Signal vs. interference. The number that matters most: it sets the modulation and how often data is resent."],
    ["rsrp", "Received signal strength. Low RSRP with decent SINR is still usable."], ["rsrq", "Signal quality including load from other users of the cell."]];
  return XAI.why("grades", "How are these graded?", `<table class="xchecks"><tbody>${rows.map(([m, what]) =>
    `<tr><td><b>${m.toUpperCase()}</b><div class="sub">${what}</div></td>${XAI.gradeRanges(S, m, UNIT[m]).map(([g, r]) => `<td class="g-${g}" style="white-space:nowrap">${g}<div class="sub">${esc(r)}</div></td>`).join("")}</tr>`).join("")}</tbody></table>
    <p class="sub" style="margin:8px 0 0">The same scale is used for the 4G anchor and the 5G leg, as most operators and modem tools do.</p>`);
}

function legBox(title, leg, detail) {
  if (!leg) return `<div class="leg"><div class="leg-h"><b>${title}</b></div><p class="sub" style="margin:10px 0">Not connected right now.</p></div>`;
  const g = leg.grades || {};
  return `<div class="leg"><div class="leg-h"><b>${title}</b><span class="sub">${esc(detail)}</span></div>
    <div class="leg-big"><span class="big g-${g.sinr || ""}">${fmtV(leg.sinr)} dB</span><span class="sub" data-tip="${esc(XAI.gradeTip(D?.scale, "sinr", "dB", g.sinr))}">SINR (signal vs. interference) · ${g.sinr || "–"}</span></div>
    ${meter("sinr", leg.sinr, g.sinr)}${meter("rsrp", leg.rsrp, g.rsrp)}${meter("rsrq", leg.rsrq, g.rsrq)}</div>`;
}

// no PCI: this router's PCI fields rotate between readings of the same cell, so showing them would mislead
const lteDetail = l => [l.band && `B${l.band}`, l.mhz && `${Math.round(l.mhz)} MHz`, l.cell && `cell ${l.cell}`].filter(Boolean).join(" · ");
const nrDetail = n => [n.band, n.mhz && `${Math.round(n.mhz)} MHz`].filter(Boolean).join(" · ");

function renderNow() {
  const r = D?.now;
  if (!r) {
    $("#mobNow").innerHTML = `<p class="sub" style="margin:0">${liveState?.router?.logged_in ? (D?.error ? `Couldn't read the radio status: ${esc(D.error)}` : "Waiting for the first reading…")
      : `Log in to the router (<a href="#connection/router">Router login</a>) to see the 4G/5G signal.`}</p>`;
    return;
  }
  const st = D.stats || {};
  $("#mobMeta").textContent = `${r.operator || ""} · ${r.mode || ""} · updated ${ago(r.at)}`;
  const chips = [
    `<span class="chip"><span class="dot ${r.endc ? "good" : "warning"}"></span>${r.endc ? "5G paired with 4G (EN-DC)" : "4G only: no 5G leg right now"}</span>`,
    r.ca && `<span class="chip" data-tip="Carriers in use (4G anchor / 5G leg)">${esc(r.ca)}${r.bandwidth ? ` · ${esc(r.bandwidth.replace("-", " + "))} MHz` : ""}</span>`,
    r.cqi != null && `<span class="chip" data-tip="Channel quality the modem reports (0–15). Higher lets the tower use faster modulation.">CQI ${r.cqi} / 15</span>`,
    r.mod_dl && `<span class="chip" data-tip="Modulation in use. QPSK is the slowest and most robust, 256QAM the fastest.">↓ ${esc(r.mod_dl)} · ↑ ${esc(r.mod_ul || "–")}</span>`,
  ].filter(Boolean).join("");
  const sline = st.readings ? `Last 24 h: 5G paired <b>${st.paired_pct}%</b> of the time · <b>${st.drops}</b> 5G drop${st.drops === 1 ? "" : "s"} · <b>${st.handovers}</b> cell change${st.handovers === 1 ? "" : "s"} · median SINR 4G ${fmtV(st.lte_sinr)} dB / 5G ${fmtV(st.nr_sinr)} dB` : "";
  const weak = [r.lte?.grades?.sinr, r.nr?.grades?.sinr].includes("poor");
  $("#mobNow").innerHTML = `<div class="chips">${chips}</div>
    <div class="legs">${legBox("4G anchor (LTE)", r.lte, lteDetail(r.lte || {}))}${legBox("5G leg (NR)", r.nr, r.nr ? nrDetail(r.nr) : "")}</div>
    ${sline ? `<p class="sub" style="margin:0 0 8px">${sline}</p>` : ""}
    <div style="margin:-4px 0 10px">${gradeTable()}</div>
    ${weak ? `<p class="note warn" style="margin:0 0 10px">SINR below 0 dB means interference is as strong as the signal: the tower falls back to slow modulation and resends data, which shows up as lag and packet loss.
      Moving the router often helps more than anything else. Try <b>Placement mode</b> and aim for SINR above 5 dB on both legs.</p>` : ""}`;
}

function renderChart() {
  const el = $("#mobChart"); if (!el || !window.timeChart || !D) return;
  const ser = (D.series || []).map(r => ({...r, t: parseT(r.t)}));
  const shade = []; let start = null;
  ser.forEach((r, i) => { const off = r.endc != null && r.endc < 0.5;
    if (off && !start) start = r.t; if ((!off || i === ser.length - 1) && start) { shade.push({from: start, to: off ? new Date(r.t.getTime() + 120e3) : r.t}); start = null; } });
  // Cluster nearby markers (within 15 min) so dense handover bursts don't merge into a smear
  const rawEv = (D.events || []).filter(e => e.kind !== "5g_back").sort((a, b) => a.t - b.t);
  const groups = [];
  for (const e of rawEv) {
    const g = groups[groups.length - 1];
    if (g && e.t - g.last <= 900) { g.items.push(e); g.last = e.t; }
    else groups.push({first: e.t, last: e.t, items: [e]});
  }
  const ev = groups.map(g => {
    const t0 = new Date(g.first * 1000), t1 = new Date(g.last * 1000);
    const tip = g.items.length === 1
      ? `<b>${hm(t0)}</b><br>${esc(g.items[0].text)}`
      : `<b>${g.items.length} events · ${hm(t0)}–${hm(t1)}</b><br>` + g.items.slice(0, 5).map(e => `${hm(new Date(e.t * 1000))} ${esc(e.text)}`).join("<br>") + (g.items.length > 5 ? `<br>+ ${g.items.length - 5} more` : "");
    return {t: t0, tip};
  });
  $("#mobLegend").innerHTML = `<span class="legend"><span><i style="background:var(--down)"></i>4G anchor</span><span><i style="background:var(--up)"></i>5G leg</span>
    <span><i style="background:color-mix(in srgb, var(--warning) 35%, transparent)"></i>4G only</span><span><i style="background:var(--critical)"></i>Event</span></span>`;
  timeChart(el, {
    x: ser.map(r => r.t), step: 120e3, height: 200, label: "SINR of the 4G anchor and 5G leg over the last 24 hours",
    series: [{type: "line", color: "var(--down)", values: ser.map(r => r.lte_sinr)}, {type: "line", color: "var(--up)", values: ser.map(r => r.nr_sinr)}],
    refLine: {v: 0, label: "0 dB: below is poor"}, shade, markers: ev,
    yFmt: v => `${Math.round(v)} dB`, xFmt: hm,
    tip: i => { const r = ser[i]; return `<b>${hm(r.t)}</b><br>4G SINR ${fmtV(r.lte_sinr)} dB · RSRP ${fmtV(r.lte_rsrp)} dBm<br>5G SINR ${fmtV(r.nr_sinr)} dB · RSRP ${fmtV(r.nr_rsrp)} dBm` +
      (r.endc != null && r.endc < 1 ? `<br>5G paired ${Math.round(r.endc * 100)}% of these 2 min` : ""); },
    empty: "Readings arrive every 15 s while NetCheck is logged in to the router.",
  });
}

const RADIO = ["5G paired", "4G signal (SINR)", "5G signal (SINR)"];
function radioShap() {  // the latency drivers model's view (Insights): how much of the lag goes with the radio
  const dr = NC.data.insights?.latency?.drivers; if (!dr?.shares) return "";
  const share = dr.shares.filter(s => RADIO.includes(s.f)).reduce((a, s) => a + s.share, 0);
  const now = (dr.now?.parts || []).filter(p => RADIO.includes(p.f)), nowMs = now.reduce((a, p) => a + p.ms, 0);
  if (!dr.shares.some(s => RADIO.includes(s.f))) return `<p class="sub" style="margin:8px 0 0">The latency model has no radio inputs yet (it needs radio readings for at least 20% of samples).</p>`;
  return `<p class="xline" style="margin:10px 0 0">Model view ${XAI.tag()}: the radio (5G pairing and 4G/5G SINR) accounts for <b>${XAI.pct(share)}</b> of what moves your latency`
    + (now.length ? `, and right now it ${nowMs >= 0 ? "adds" : "removes"} about <b>${Math.abs(nowMs).toFixed(0)} ms</b>` : "") +
    `. <a href="#insights/lag">What's behind your lag</a></p>`;
}

function renderCompare() {
  const c = D?.compare || [];
  const mm = (label, txt, g) => `<div class="mm"><span class="sub">${label}</span><b>${txt}</b>${NC.gauge(g, false)}</div>`;
  const RANK = {good: 0, warning: 1, critical: 2};
  $("#mobCompare").innerHTML = (c.length ? `<div class="mc-grid">` +
    c.map(r => { const gp = NC.zoneOf(r.median, 80, 200), gl = NC.zoneOf(r.loss, 1, 10),
        tn = [gp.level, gl.level].filter(Boolean).map(NC.toneOf).sort((x, y) => (RANK[y] ?? 0) - (RANK[x] ?? 0))[0] || "good";
      return `<div class="fc mc" data-tone="${tn}"><div class="hd"><span class="lb">${esc(r.label)}</span><span class="st">${NC.LV_WORD[tn]}</span></div>
        <div class="mc-time"><div class="du" role="img" aria-label="${r.share}% of the time"><i style="width:${Math.max(2, Math.min(100, r.share))}%;background:var(--accent)"></i><i style="flex:1;background:var(--line)"></i></div><span class="sub">${r.share}% of the time</span></div>
        <div class="mc-m">${mm("Median ping", r.median == null ? "–" : Math.round(r.median) + " ms", r.median == null ? null : gp)}${mm("Packet loss", r.loss.toFixed(1) + "%", gl)}${mm("90% under", r.p90 == null ? "–" : Math.round(r.p90) + " ms", null)}</div></div>`; }).join("") + "</div>" +
    `<p class="sub" style="margin:8px 0 0">Each 30-s latency sample is matched to the radio reading taken just before it. A state shows up after 10+ minutes in it.</p>`
    : `<p class="sub" style="margin:8px 0">Compares latency and packet loss between radio states (5G paired vs. 4G only, weak vs. decent SINR) once there are 10+ minutes of each.</p>`) + radioShap();
}
NC.on(k => { if (k === "insights" && D) renderCompare(); });  // the model view arrives with the insights data

function renderEvents() {
  const ev = (D?.events || []).slice().reverse().slice(0, 12);
  const dot = {"5g_lost": "warning", "5g_back": "good", cell: ""};
  $("#mobEvents").innerHTML = ev.length ? `<ul class="anoms">${ev.map(e => `<li data-tone="${dot[e.kind] ?? ""}"><span class="dot ${dot[e.kind] ?? ""}"></span><div>${esc(e.text)} <span class="sub">${esc(hm(new Date(e.t * 1000)))}</span></div></li>`).join("")}</ul>`
    : `<p class="sub" style="margin:8px 0">No 5G drops or cell changes recorded in the last 24 h.</p>`;
}

// ---------------- placement mode ----------------
const SPOTS_KEY = "netcheck.spots";
const spots = () => { try { return JSON.parse(localStorage.getItem(SPOTS_KEY) || "[]"); } catch { return []; } };
const score = s => ((s.lte_sinr ?? -20) + (s.nr_sinr ?? (s.lte_sinr ?? -20) - 10)) / 2;  // both legs matter in NSA

function spark(key, color) {
  const pts = trail.filter(p => p[key] != null); if (pts.length < 2) return "";
  const W = 300, H = 60, vals = pts.map(p => p[key]), lo = Math.min(...vals, -5) - 1, hi = Math.max(...vals, 10) + 1, t0 = pts[0].at, t1 = pts[pts.length - 1].at;
  const xy = pts.map(p => `${(W * (p.at - t0) / Math.max(t1 - t0, 1)).toFixed(1)},${(H - H * (p[key] - lo) / (hi - lo)).toFixed(1)}`).join(" ");
  const y0 = H - H * (0 - lo) / (hi - lo);
  return `<svg viewBox="0 0 ${W} ${H}" width="100%" height="${H}" preserveAspectRatio="none"><line x1="0" x2="${W}" y1="${y0}" y2="${y0}" stroke="var(--line)" stroke-dasharray="4 3"/>
    <polyline points="${xy}" fill="none" stroke="${color}" stroke-width="2" vector-effect="non-scaling-stroke"/></svg>`;
}

function renderPlace(r, err) {
  const el = $("#mobPlace"), lte = r?.lte || {}, nr = r?.nr || {}, best = spots().slice().sort((a, b) => score(b) - score(a))[0];
  const big = (label, v, g, rsrp) => `<div><div class="sub">${label}</div><div class="huge g-${g || ""}">${fmtV(v)}<span style="font-size:18px;font-weight:500"> dB</span></div>
    <div class="sub">SINR ${g || "–"} · RSRP ${fmtV(rsrp)} dBm</div></div>`;
  const list = spots().sort((a, b) => score(b) - score(a));
  el.innerHTML = `<div style="display:flex;align-items:center;gap:10px;margin-bottom:10px;flex-wrap:wrap"><b>Placement mode</b>
      <span class="chip"><span class="dot ${r?.endc ? "good" : "warning"}"></span>${r ? (r.endc ? "5G paired" : "4G only") : "…"}</span>
      <span class="sub">${err ? `<span class="err">${esc(err)}</span>` : r ? `live, every 2 s · ${trail.length} readings` : "starting…"}</span>
      <span style="margin-left:auto;display:flex;gap:8px"><button id="btnSpot" class="primary" ${r ? "" : "disabled"}>Save this spot</button><button id="btnPlaceStop">Stop</button></span></div>
    <div class="place-legs">${big("4G anchor (LTE)", lte.sinr, lte.grades?.sinr, lte.rsrp)}${big("5G leg (NR)", nr.sinr, nr.grades?.sinr, nr.rsrp)}
      <div><div class="sub">Last minutes <span class="legend" style="display:inline-flex;margin-left:6px"><span><i style="background:var(--down)"></i>4G</span><span><i style="background:var(--up)"></i>5G</span></span></div>
        ${spark("lte_sinr", "var(--down)")}${spark("nr_sinr", "var(--up)")}</div></div>
    <p class="sub" style="margin:10px 0 0">Move the router slowly and wait about 10 s at each spot: the modem averages over a few seconds.
      SINR matters more than RSRP. Try window sills, higher shelves and the side of the house facing the tower; keep it away from metal, mirrors and the microwave.
      ${best ? `Best spot so far: <b>${esc(best.name)}</b> (4G ${fmtV(best.lte_sinr)} dB, 5G ${fmtV(best.nr_sinr)} dB).` : ""}</p>
    ${list.length ? `<table style="margin-top:10px"><thead><tr><th>Spot</th><th class="num">4G SINR</th><th class="num">5G SINR</th><th class="num">4G RSRP</th><th class="num">5G RSRP</th><th class="num">5G paired</th><th></th></tr></thead><tbody>` +
      list.map((s, i) => `<tr><td>${i === 0 ? "★ " : ""}<b>${esc(s.name)}</b> <span class="sub">${esc(new Date(s.at).toLocaleString([], {day: "numeric", month: "short", hour: "2-digit", minute: "2-digit"}))}</span></td>
        <td class="num">${fmtV(s.lte_sinr)} dB</td><td class="num">${fmtV(s.nr_sinr)} dB</td><td class="num">${fmtV(s.lte_rsrp)}</td><td class="num">${fmtV(s.nr_rsrp)}</td>
        <td class="num">${Math.round(100 * s.endc)}%</td><td class="num"><button data-delspot="${s.at}" style="padding:1px 8px">✕</button></td></tr>`).join("") + "</tbody></table>" : ""}`;
  $("#btnPlaceStop").onclick = stopPlace;
  if ($("#btnSpot")) $("#btnSpot").onclick = saveSpot;
  document.querySelectorAll("[data-delspot]").forEach(b => b.onclick = () => {
    localStorage.setItem(SPOTS_KEY, JSON.stringify(spots().filter(s => String(s.at) !== b.dataset.delspot))); renderPlace(r); });
}

async function saveSpot() {
  const recent = trail.slice(-5); if (!recent.length) return;
  const name = await NC.prompt({
    title: "Save router spot",
    sub: "Placement mode",
    body: "Give this location a clear name so you can compare SINR across spots.",
    label: "Spot name",
    value: `Spot ${spots().length + 1}`,
    placeholder: "e.g. Living room window",
    okLabel: "Save spot",
  });
  if (name === null) return;
  const avg = k => { const v = recent.map(p => p[k]).filter(x => x != null); return v.length ? v.reduce((a, b) => a + b, 0) / v.length : null; };
  const s = {name: name.trim() || `Spot ${spots().length + 1}`, at: Date.now(), lte_sinr: avg("lte_sinr"), nr_sinr: avg("nr_sinr"),
    lte_rsrp: avg("lte_rsrp"), nr_rsrp: avg("nr_rsrp"), endc: recent.filter(p => p.endc).length / recent.length};
  localStorage.setItem(SPOTS_KEY, JSON.stringify(spots().concat([s]).slice(-30)));
  NC.toast(`Saved spot “${s.name}”`);
  renderPlace(trail.length ? lastLive : null);
}

let lastLive = null;
async function tickPlace() {
  if (!placing) return;
  if (Date.now() - placeStart > 15 * 60e3) { stopPlace(); return; }  // don't keep polling if it was forgotten open
  try {
    const r = await api("/api/radio/live"); lastLive = r;
    if (!trail.length || trail[trail.length - 1].at !== r.at)
      trail.push({at: r.at, lte_sinr: r.lte?.sinr, nr_sinr: r.nr?.sinr, lte_rsrp: r.lte?.rsrp, nr_rsrp: r.nr?.rsrp, endc: r.endc});
    trail = trail.filter(p => p.at >= r.at - 300);
    renderPlace(r);
  } catch (e) { renderPlace(lastLive, e.message); }
  placeTimer = setTimeout(tickPlace, 2000);
}
function startPlace() {
  placing = true; placeStart = Date.now(); trail = [];
  $("#mobPlace").style.display = ""; $("#btnPlace").textContent = "Stop placement mode";
  renderPlace(null); tickPlace(); NC.publish("placing", true);
}
function stopPlace() {
  placing = false; clearTimeout(placeTimer);
  $("#mobPlace").style.display = "none"; $("#btnPlace").textContent = "Placement mode";
  NC.publish("placing", false);
}
$("#btnPlace").onclick = () => placing ? stopPlace() : startPlace();

// ---------------- load ----------------
async function load() {
  try { D = await api("/api/radio"); renderNow(); renderChart(); renderCompare(); renderEvents(); NC.publish("radio", D); }
  catch (e) { $("#mobMeta").textContent = "couldn't load: " + e.message; }
}
NC.onWidth(document.querySelectorAll('.module[data-mod="mobile"] > [data-v]'), renderChart);
load();
addEventListener("nc:show", e => { if (e.detail === "mobile") load(); });
setTimeout(load, 8000);
setInterval(() => { if (!document.hidden) load(); }, 30000);
})();
