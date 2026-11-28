// NetCheck Insights: stats tiles + charts + ML model output. Plain SVG, no libraries.
// Uses helpers from index.html: $, esc, api, fmtB, fmtRate, fmtDur, ago.
(() => {
const NS = "http://www.w3.org/2000/svg";
const pad2 = n => String(n).padStart(2, "0");
const hourLbl = h => `${pad2(h)}:00`;
const parseT = s => { const [d, t] = s.split(" "); const [y, m, dd] = d.split("-").map(Number); const [hh, mi] = (t.includes(":") ? t : t + ":00").split(":").map(Number); return new Date(y, m - 1, dd, hh, mi); };
const fmtMs = v => v == null ? "–" : `${Math.round(v)} ms`;
const niceMax = v => { if (!(v > 0)) return 1; const p = Math.pow(10, Math.floor(Math.log10(v))); for (const m of [1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10]) if (m * p >= v) return m * p; return 10 * p; };

// ---------------- generic time chart: bars and/or lines, optional band, hover slices ----------------
function timeChart(el, cfg) {
  const W = Math.max(el.clientWidth, 320), H = cfg.height || 200, padL = 56, padR = 10, padT = 10, padB = 24;
  const iw = W - padL - padR, ih = H - padT - padB;
  const xs = cfg.x; const n = xs.length; if (!n) { el.innerHTML = `<p class="sub empty">${esc(cfg.empty || "No data yet.")}</p>`; return; }
  const t0 = xs[0].getTime(), t1 = xs[n - 1].getTime() + (cfg.step || 0);
  const X = t => padL + iw * (t - t0) / Math.max(t1 - t0, 1);
  let max = 0, min = 0;
  for (const s of cfg.series) for (const v of s.values) if (v != null) { max = Math.max(max, v); min = Math.min(min, v); }
  if (cfg.band) for (const b of cfg.band.hi) if (b != null) max = Math.max(max, b);
  if (cfg.refLine) max = Math.max(max, cfg.refLine.v);
  if (min < 0) {  // negative values (e.g. SINR in dB): 4 round steps that span the data, grid lines on multiples of the step
    const lo0 = min, hi0 = max;
    const niceStep = v => { const p = Math.pow(10, Math.floor(Math.log10(v))); for (const m of [1, 2, 5, 10]) if (m * p >= v - 1e-9) return m * p; };
    let step = niceStep((hi0 - lo0) * 1.05 / 4);  // 1/2/5 steps keep the axis labels whole numbers
    for (let k = 0; k < 8; k++) { const lo = Math.floor(lo0 / step) * step;
      if (lo + 4 * step >= hi0) { min = lo; max = lo + 4 * step; break; } step = niceStep(step * 1.5); }
  } else max = niceMax(max * 1.05);
  const Y = v => padT + ih - ih * (v - min) / (max - min);
  let s = `<svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(cfg.label || "")}">`;
  for (let i = 0; i <= 4; i++) { const v = min + (max - min) * i / 4, y = Y(v);
    s += `<line x1="${padL}" x2="${W - padR}" y1="${y}" y2="${y}" class="grid"/><text x="${padL - 6}" y="${y + 4}" text-anchor="end" class="axis">${cfg.yFmt(v)}</text>`; }
  for (const sh of cfg.shade || []) { const x0 = X(sh.from.getTime()), x1 = X(sh.to.getTime());
    s += `<rect x="${x0}" y="${padT}" width="${Math.max(1, x1 - x0)}" height="${ih}" fill="${sh.color || "var(--warning)"}" opacity=".16"/>`; }
  // x labels: about 6
  const every = Math.max(1, Math.ceil(n / 6));
  xs.forEach((t, i) => { if (i % every === 0) s += `<text x="${X(t.getTime()) + (cfg.step ? X(t0 + cfg.step) - X(t0) : 0) / 2}" y="${H - 6}" text-anchor="middle" class="axis">${cfg.xFmt(t)}</text>`; });
  if (cfg.divider) { const x = X(cfg.divider.getTime()); s += `<line x1="${x}" x2="${x}" y1="${padT}" y2="${padT + ih}" class="divider"/><text x="${x + 4}" y="${padT + 10}" class="axis">now</text>`; }
  if (cfg.band) { // forecast range
    const pts = cfg.band.x.map((t, i) => [X(t.getTime() + (cfg.step || 0) / 2), Y(cfg.band.hi[i])]);
    const low = cfg.band.x.map((t, i) => [X(t.getTime() + (cfg.step || 0) / 2), Y(cfg.band.lo[i])]).reverse();
    s += `<path d="M${pts.concat(low).map(p => p.join(",")).join("L")}Z" fill="${cfg.band.color}" opacity=".18"/>`; }
  for (const se of cfg.series) {
    if (se.type === "bar") {
      const bw = Math.max(2, (X(t0 + cfg.step) - X(t0)) - 2);
      se.values.forEach((v, i) => { if (!v) return; const x = X(xs[i].getTime()) + 1, y = Y(v), h = padT + ih - y, r = Math.min(4, bw / 2, h);
        s += `<path d="M${x},${padT + ih} V${y + r} q0,-${r} ${r},-${r} h${bw - 2 * r} q${r},0 ${r},${r} V${padT + ih} Z" fill="${se.color}"/>`; });
    } else {
      const off = cfg.step ? (X(t0 + cfg.step) - X(t0)) / 2 : 0;
      let d = "", pen = false;
      (se.x || xs).forEach((t, i) => { const v = se.values[i]; if (v == null) { pen = false; return; }
        d += (pen ? "L" : "M") + (X(t.getTime()) + off).toFixed(1) + "," + Y(v).toFixed(1); pen = true; });
      s += `<path d="${d}" fill="none" stroke="${se.color}" stroke-width="2" stroke-linejoin="round" ${se.dash ? 'stroke-dasharray="5 4"' : ""}/>`;
    }
  }
  if (cfg.refLine) { const y = Y(cfg.refLine.v); s += `<line x1="${padL}" x2="${W - padR}" y1="${y}" y2="${y}" class="ref"/><text x="${W - padR}" y="${y - 4}" text-anchor="end" class="axis">${esc(cfg.refLine.label)}</text>`; }
  for (const mk of cfg.markers || []) { const x = X(mk.t.getTime());
    s += `<g data-tip="${esc(mk.tip)}"><line x1="${x}" x2="${x}" y1="${padT}" y2="${padT + ih}" class="incident"/><path d="M${x - 5},${padT} h10 l-5,7z" class="incident-mark"/></g>`; }
  // hover slices
  const sw = iw / n;
  xs.forEach((t, i) => { s += `<rect x="${padL + i * sw}" y="${padT}" width="${sw}" height="${ih}" fill="transparent" data-tip="${esc(cfg.tip(i))}"/>`; });
  s += `<line x1="${padL}" x2="${W - padR}" y1="${padT + ih}" y2="${padT + ih}" class="baseline"/></svg>`;
  el.innerHTML = s;
}

window.timeChart = timeChart;  // shared with reliability.js

// ---------------- render ----------------
let data = null, shareKey = "share24";

function legend(items) { return `<span class="legend">${items.map(([c, l, dash]) => `<span><i style="background:${c}${dash ? ";height:2px;vertical-align:3px" : ""}"></i>${esc(l)}</span>`).join("")}</span>`; }

function render() {
  const D = data; if (!D) return;
  const fc = D.forecast || {}, mo = D.month, L = D.latency || {}, st = L.stats || {}, dev = D.devices || {};
  const loadM = L.load && L.load.slope != null ? L.load : null;
  $("#insMeta").textContent = `models trained ${ago(D.at)} · ${D.models.filter(m => m.status === "active").length}/${D.models.length} active`;

  // KPI tiles
  const tiles = [
    ["Today so far", fmtB(fc.today_so_far), fc.today_predicted ? `forecast for the day: ${fmtB(fc.today_predicted)}` : ""],
    ["This billing period", mo ? fmtB(mo.used) : "–", mo ? `projected by ${mo.period_end}: ${fmtB(mo.projected)}` : ""],
    ["Latency (24 h)", fmtMs(st.median), st.p95 != null ? `95% of the time under ${fmtMs(st.p95)}` : "collecting samples"],
    ["Online", st.availability != null ? `${st.availability.toFixed(1)}%` : "–", st.loss != null ? `avg packet loss ${st.loss.toFixed(1)}%` : ""],
    ["Lag per Mb/s of traffic", loadM ? `+${loadM.slope.toFixed(1)} ms` : "learning", loadM ? `at 10 Mb/s: ~${fmtMs(loadM.at[10])}` : "needs busy moments to learn"],
  ];
  if (mo && mo.quota_gb) tiles.splice(2, 0, ["Data plan left", fmtB(Math.max(mo.quota_left, 0)), mo.quota_date ? `runs out ${mo.quota_date} at this pace` : `safe pace: ${fmtB(mo.safe_daily)}/day`]);
  $("#insTiles").innerHTML = tiles.map(([k, v, sub]) => `<div class="tile"><div class="sub">${esc(k)}</div><div class="big">${esc(v)}</div><div class="sub">${esc(sub)}</div></div>`).join("");
  const s = D.settings || {};
  if (document.activeElement?.id !== "planGb") $("#planGb").value = s.quota_gb ?? "";
  if (document.activeElement?.id !== "planDay") $("#planDay").value = s.billing_day ?? 1;

  // forecast chart
  const hist = (fc.history || []).map(r => ({t: parseT(r.t), v: r.v})), fut = (fc.forecast || []).map(r => ({...r, t: parseT(r.t)}));
  const xs = hist.map(r => r.t).concat(fut.map(r => r.t));
  const lastHist = hist.length ? hist[hist.length - 1].t.getTime() : null;
  const xsU = []; const seen = new Set(); xs.forEach(t => { if (!seen.has(+t)) { seen.add(+t); xsU.push(t); } });
  const hv = new Map(hist.map(r => [+r.t, r.v])), fv = new Map(fut.map(r => [+r.t, r]));
  $("#fcMeta").innerHTML = `${esc(fc.method || "")}${D.models[0]?.accuracy != null ? ` · hourly accuracy ${D.models[0].accuracy}% on the last 24 h` : ""}` +
    legend([["var(--down)", "Measured"], ["var(--down)", "Forecast", true], ["color-mix(in srgb, var(--down) 25%, transparent)", "80% range"]]);
  timeChart($("#fcChart"), {
    x: xsU, step: 3600e3, height: 210, label: "Hourly internet usage, measured and forecast",
    series: [{type: "bar", color: "var(--down)", values: xsU.map(t => hv.get(+t) ?? null)},
             {type: "line", dash: true, color: "var(--down)", values: xsU.map(t => fv.get(+t)?.v ?? null)}],
    band: {x: fut.map(r => r.t), lo: fut.map(r => r.lo), hi: fut.map(r => r.hi), color: "var(--down)"},
    divider: fut.length ? fut[0].t : null, yFmt: fmtB,
    xFmt: t => t.getHours() === 0 ? t.toLocaleDateString(undefined, {weekday: "short"}) : `${pad2(t.getHours())}h`,
    tip: i => { const t = xsU[i], a = hv.get(+t), f = fv.get(+t);
      return `<b>${t.toLocaleDateString(undefined, {weekday: "short"})} ${hourLbl(t.getHours())}</b>` + (a != null ? `<br>Measured: ${fmtB(a)}` : "") + (f ? `<br>Forecast: ${fmtB(f.v)}<br>Range: ${fmtB(f.lo)} – ${fmtB(f.hi)}` : ""); },
    empty: liveState?.router?.logged_in ? "Waiting for the first router reading…" : "Log in to the router to start recording usage.",
  });

  // latency + throughput timelines (same x axis, two charts: never two y-scales on one)
  const ser = (L.series || []).map(r => ({...r, t: parseT(r.t)}));
  const ev = (L.events || []).map(e => ({t: new Date(e.start * 1000), tip: `<b>${esc(e.kind)}</b><br>${new Date(e.start * 1000).toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"})}, ~${Math.max(1, Math.round((e.end - e.start) / 60 + .5))} min<br>worst ${e.worst >= 2000 ? "no reply" : Math.round(e.worst) + " ms"}${e.loss ? `, loss ${Math.round(e.loss)}%` : ""}`}));
  $("#latLegend").innerHTML = legend([["var(--down)", "Internet (1.1.1.1)"], ["var(--up)", "Wi-Fi hop to router"], ["var(--critical)", "Incident (ML)"]]);
  timeChart($("#latChart"), {
    x: ser.map(r => r.t), step: 300e3, height: 180, label: "Latency over the last 24 hours",
    series: [{type: "line", color: "var(--down)", values: ser.map(r => r.rtt)}, {type: "line", color: "var(--up)", values: ser.map(r => r.rtt_gw)}],
    markers: ev, yFmt: v => `${Math.round(v)} ms`, xFmt: t => `${pad2(t.getHours())}:${pad2(t.getMinutes())}`,
    tip: i => { const r = ser[i]; return `<b>${r.t.toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"})}</b><br>Internet: ${fmtMs(r.rtt)}<br>Wi-Fi hop: ${fmtMs(r.rtt_gw)}${r.loss ? `<br>Loss: ${r.loss.toFixed(0)}%` : ""}`; },
    empty: "Latency samples arrive every 30 s; the chart fills in over the next minutes.",
  });
  $("#tpLegend").innerHTML = legend([["var(--down)", "Download"], ["var(--up)", "Upload"]]);
  timeChart($("#tpChart"), {
    x: ser.map(r => r.t), step: 300e3, height: 180, label: "Whole-network throughput over the last 24 hours",
    series: [{type: "line", color: "var(--down)", values: ser.map(r => r.down == null ? null : r.down * 8)}, {type: "line", color: "var(--up)", values: ser.map(r => r.up == null ? null : r.up * 8)}],
    yFmt: v => v >= 1e6 ? `${(v / 1e6).toFixed(v >= 1e7 ? 0 : 1)} Mb/s` : `${Math.round(v / 1e3)} kb/s`, xFmt: t => `${pad2(t.getHours())}:${pad2(t.getMinutes())}`,
    tip: i => { const r = ser[i]; return `<b>${r.t.toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"})}</b><br>Download: ${fmtRate(r.down)}<br>Upload: ${fmtRate(r.up)}`; },
    empty: "Needs the router login.",
  });

  // heatmap: day x hour
  const hm = dev.heatmap;
  if (hm) {
    const mx = Math.max(1, ...hm.grid.flat().filter(v => v != null));
    let h = `<div class="hm"><div></div>${Array.from({length: 24}, (_, i) => `<div class="hm-h">${i % 3 === 0 ? pad2(i) : ""}</div>`).join("")}`;
    hm.grid.forEach((row, di) => { h += `<div class="hm-d">${esc(hm.days[di])}</div>` + row.map((v, hi) => {
      const pct = v == null ? 0 : Math.round(8 + 92 * Math.sqrt(v / mx));
      return `<div class="hm-c ${v == null ? "na" : ""}" style="${v == null ? "" : `background:color-mix(in srgb, var(--down) ${pct}%, var(--surface))`}" data-tip="<b>${esc(hm.days[di])} ${hourLbl(hi)}</b><br>${v == null ? "not recorded" : fmtB(v)}"></div>`; }).join(""); });
    $("#heatmap").innerHTML = h + `</div><div class="hm-scale sub"><span>less</span><i></i><span>more</span> · hatched = NetCheck wasn't running</div>`;
  }

  // latency by hour of day
  const hours = L.hours || [];
  const byH = new Map(hours.map(h => [h.hour, h])), best = new Set(L.best || []), worst = new Set(L.worst || []);
  const hx = Array.from({length: 24}, (_, i) => new Date(2000, 0, 1, i));
  $("#hourMeta").innerHTML = (L.best ? `Best: <b>${L.best.map(hourLbl).join(", ")}</b> · worst: <b>${L.worst.map(hourLbl).join(", ")}</b>` : "learning which hours are best (needs 6+ hours of the day)") +
    legend([["var(--down)", "Median"], ["var(--muted)", "Bad moments (90th pct)", true]]);
  timeChart($("#hourChart"), {
    x: hx, step: 3600e3, height: 170, label: "Latency by hour of day",
    series: [{type: "bar", color: "var(--down)", values: hx.map((_, i) => byH.get(i)?.median ?? null)},
             {type: "line", color: "var(--muted)", dash: true, values: hx.map((_, i) => byH.get(i)?.p90 ?? null)}],
    yFmt: v => `${Math.round(v)} ms`, xFmt: t => `${pad2(t.getHours())}h`,
    tip: i => { const h = byH.get(i); return `<b>${hourLbl(i)}–${hourLbl((i + 1) % 24)}</b>` + (h ? `<br>Median ${fmtMs(h.median)}<br>90th pct ${fmtMs(h.p90)}<br>Loss ${h.loss.toFixed(1)}%<br>${h.n} samples${best.has(i) ? "<br>★ one of the best hours" : worst.has(i) ? "<br>one of the worst hours" : ""}` : "<br>no samples yet"); },
  });

  // load -> latency scatter + regression line
  const ld = L.load, sc = $("#scatter");
  if (!ld || !ld.points?.length) sc.innerHTML = `<p class="sub empty">Collecting (throughput, latency) pairs…</p>`;
  else {
    const W = Math.max(sc.clientWidth, 300), H = 200, pl = 50, pb = 26, pt = 10, pr = 10, iw = W - pl - pr, ih = H - pt - pb;
    const mxX = niceMax(Math.max(1, ...ld.points.map(p => p[0]))), mxY = niceMax(Math.max(...ld.points.map(p => p[1])) * 1.05);
    const X = v => pl + iw * v / mxX, Y = v => pt + ih - ih * v / mxY;
    let s2 = `<svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" role="img" aria-label="Latency versus network load">`;
    for (let i = 0; i <= 4; i++) { const y = Y(mxY * i / 4); s2 += `<line x1="${pl}" x2="${W - pr}" y1="${y}" y2="${y}" class="grid"/><text x="${pl - 6}" y="${y + 4}" text-anchor="end" class="axis">${Math.round(mxY * i / 4)} ms</text>`;
      const x = X(mxX * i / 4); s2 += `<text x="${x}" y="${H - 8}" text-anchor="middle" class="axis">${+(mxX * i / 4).toFixed(1)} Mb/s</text>`; }
    for (const [x, y] of ld.points) s2 += `<circle cx="${X(x).toFixed(1)}" cy="${Y(Math.min(y, mxY)).toFixed(1)}" r="3" fill="var(--down)" fill-opacity=".45" stroke="var(--surface)" stroke-width="1" data-tip="${x} Mb/s → ${Math.round(y)} ms"/>`;
    if (ld.slope != null) s2 += `<line x1="${X(0)}" y1="${Y(ld.intercept)}" x2="${X(mxX)}" y2="${Y(Math.min(mxY, ld.intercept + ld.slope * mxX))}" stroke="var(--up)" stroke-width="2"/>`;
    sc.innerHTML = s2 + `<line x1="${pl}" x2="${W - pr}" y1="${pt + ih}" y2="${pt + ih}" class="baseline"/></svg>`;
  }
  $("#scMeta").innerHTML = (ld && ld.slope != null ? `Each extra Mb/s on the network adds <b>${ld.slope.toFixed(1)} ms</b> of lag (fit R² ${ld.r2.toFixed(2)}).` : "Fits a robust line once there are busy moments to learn from.") +
    legend([["var(--down)", "30-s sample"], ["var(--up)", "Model fit", true]]);

  // device share
  const sh = dev[shareKey] || [], tot = sh.reduce((a, d) => a + d.bytes, 0), mxS = Math.max(1, ...sh.map(d => d.bytes));
  $("#share").innerHTML = sh.length ? sh.slice(0, 10).map(d => `<div class="share-row" data-tip="<b>${esc(d.name)}</b><br>↓ ${fmtB(d.down)}<br>↑ ${fmtB(d.up)}"><span class="nm">${esc(d.name)}</span>
      <div class="bar" style="width:${Math.max(3, 100 * d.bytes / mxS)}%"><span class="d" style="flex:${d.down}"></span><span class="u" style="flex:${d.up}"></span></div>
      <span class="num">${fmtB(d.bytes)} <span class="sub">${Math.round(100 * d.bytes / tot)}%</span></span></div>`).join("")
    : `<p class="sub empty">No per-device usage recorded in this period yet.</p>`;

  // anomalies & incidents
  const items = [];
  for (const a of dev.anomalies || []) items.push(`<li><span class="dot warning"></span><div><b>${esc(a.name)}</b> used ${fmtB(a.bytes)} on ${esc(a.t)}, about ${Math.max(2, Math.round(a.bytes / Math.max(a.typical, 1e6)))}× its usual ${fmtB(a.typical)} (${esc(a.baseline)})${a.night ? ", at night" : ""}.<div class="sub">usage anomaly · robust z = ${a.z}</div></div></li>`);
  for (const e of (L.events || []).slice().reverse()) items.push(`<li><span class="dot ${e.loss >= 100 ? "critical" : "serious"}"></span><div><b>${esc(e.kind)}</b> at ${new Date(e.start * 1000).toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"})}, about ${Math.max(1, Math.round((e.end - e.start) / 60 + .5))} min, worst ${e.worst >= 2000 ? "no reply" : Math.round(e.worst) + " ms"}.<div class="sub">latency anomaly · IsolationForest</div></div></li>`);
  $("#anoms").innerHTML = items.length ? `<ul class="anoms">${items.slice(0, 8).join("")}</ul>${items.length > 8 ? `<p class="sub">+ ${items.length - 8} smaller events (markers on the latency chart)</p>` : ""}` : `<p class="sub empty">Nothing unusual detected in the last 24 h.</p>`;

  // clusters
  const cl = dev.clusters || [];
  $("#clusters").innerHTML = cl.length ? `<table><thead><tr><th>Device</th><th>Behavior group</th><th class="num">Total</th><th class="num">Active hours</th><th class="num">Night share</th></tr></thead><tbody>` +
    cl.map(c => `<tr><td>${esc(c.name)}</td><td><span class="tag">${esc(c.label)}</span></td><td class="num">${fmtB(c.total)}</td><td class="num">${Math.round(100 * c.active_frac)}%</td><td class="num">${Math.round(100 * c.night_share)}%</td></tr>`).join("") + "</tbody></table>"
    : `<p class="sub empty">Groups devices by how they use the network once 4+ devices have 3+ hours of data.</p>`;

  // model status
  const lab = {active: ["good", "Active"], fallback: ["warning", "Fallback"], learning: ["", "Learning"]};
  $("#models").innerHTML = `<table><thead><tr><th>Model</th><th>Method</th><th>Status</th><th>Training data</th><th class="num">Accuracy</th></tr></thead><tbody>` +
    D.models.map(m => { const [c, l] = lab[m.status] || lab.learning, p = Math.min(100, 100 * (m.data_points || 0) / m.needed);
      return `<tr><td><b>${esc(m.name)}</b></td><td class="sub">${esc(m.kind)}</td><td><span class="dot ${c}" style="display:inline-block;margin-right:6px"></span>${l}</td>
        <td><div style="display:flex;align-items:center;gap:8px"><div class="bar" style="width:90px;min-width:90px"><span class="d" style="flex:${p};border-radius:4px"></span><span style="flex:${100 - p}"></span></div>
        <span class="sub">${m.data_points ?? 0} / ${m.needed} ${esc(m.unit || (m.name.includes("forecast") ? "hours" : "samples"))}</span></div>${m.note ? `<div class="sub">${esc(m.note)}</div>` : ""}</td>
        <td class="num">${m.accuracy != null ? m.accuracy + "%" : "–"}</td></tr>`; }).join("") + "</tbody></table>";
}

async function load(force) {
  const b = $("#btnIns"); if (force) { b.disabled = true; b.classList.add("spin"); }
  try { data = await api("/api/insights" + (force ? "?force=1" : "")); render(); NC.publish("insights", data); }
  catch (e) { $("#insMeta").textContent = "insights failed: " + e.message; }
  b.disabled = false; b.classList.remove("spin");
}
$("#btnIns").onclick = () => load(true);
document.querySelectorAll("[data-share]").forEach(b => b.onclick = () => { shareKey = b.dataset.share;
  document.querySelectorAll("[data-share]").forEach(x => x.classList.toggle("on", x === b)); render(); });
$("#planForm").onsubmit = async e => { e.preventDefault();
  await api("/api/settings", {method: "POST", body: JSON.stringify({quota_gb: parseFloat($("#planGb").value) || null, billing_day: parseInt($("#planDay").value) || 1})});
  load(true); };
// redraw at the real width whenever the section's size changes (window resize, panel open/close)
let rt, lastW = 0;
new ResizeObserver(([e]) => { const w = Math.round(e.contentRect.width); if (w === lastW) return; lastW = w;
  clearTimeout(rt); rt = setTimeout(render, 120); }).observe($("#insCard"));
load(false); setTimeout(() => load(false), 15000); setInterval(() => load(false), 60000);
})();
