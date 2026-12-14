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
  // Let the interpreter read the displayed buckets, including missing values.
  el.ncPlot = {times: cfg.x, series: cfg.series.map(s => s.values), step: cfg.step || 0, left: 56, right: 10};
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
  if (cfg.refLine) { const y = Y(cfg.refLine.v); s += `<line x1="${padL}" x2="${W - padR}" y1="${y}" y2="${y}" class="ref"/><text x="${W - padR - 2}" y="${y - 5}" text-anchor="end" class="axis" style="paint-order:stroke;stroke:var(--surface);stroke-width:3.5px;stroke-linejoin:round">${esc(cfg.refLine.label)}</text>`; }
  for (const mk of cfg.markers || []) { const x = X(mk.t.getTime());
    s += `<g data-tip="${esc(mk.tip)}"><line x1="${x}" x2="${x}" y1="${padT}" y2="${padT + ih}" class="incident"/><path d="M${x - 5},${padT} h10 l-5,7z" class="incident-mark"/></g>`; }
  // hover slices
  const sw = iw / n;
  xs.forEach((t, i) => { s += `<rect x="${padL + i * sw}" y="${padT}" width="${sw}" height="${ih}" fill="transparent" data-i="${i}" data-tip="${esc(cfg.tip(i))}"/>`; });
  s += `<line x1="${padL}" x2="${W - padR}" y1="${padT + ih}" y2="${padT + ih}" class="baseline"/></svg>`;
  el.innerHTML = s;
}

window.timeChart = timeChart;  // shared with reliability.js

// ---------------- render ----------------
let data = null, shareKey = "share24";
let fcSel = 0, fcXs = [];  // forecast hour shown in "Why this forecast?" (index into the 24 forecast hours); chart x values

// ---- explanations (see netcheck/explain.py) ----
const SINCE = {"Packet loss": (e, T) => `loss ${Math.round(e.loss)}% (normally ${T.loss.toFixed(1)}%)`,
  "Internet latency": (e, T) => `latency ${e.worst >= 2000 ? "no reply" : Math.round(e.worst) + " ms"} (normally ${Math.round(T.rtt)} ms)`,
  "Jitter": (e, T) => `jitter ${Math.round(e.jit)} ms (normally ${Math.round(T.jitter)} ms)`,
  "Wi-Fi hop to router": (e, T) => `Wi-Fi hop ${Math.round(e.gw)} ms (normally ${Math.round(T.rtt_gw)} ms)`,
  "Time of day": e => `at ${new Date(e.start * 1000).toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"})}, an hour when this is rarer`};
function eventWhy(e, L) {  // "stood out because of packet loss 49% · latency 36% (SHAP): loss 100% (normally 0.1%)…"
  if (!e.why?.length) return L.anomaly_rule ? `Flagged by rule: ${esc(L.anomaly_rule)}.` : "";
  const T = L.typical || {}, fixed = (e.cf?.fixed || []).map(f => f.toLowerCase()).join(" and ");
  return `Stood out because of ${XAI.shareText(e.why)} ${XAI.tag()}: ${e.why.slice(0, 2).map(w => SINCE[w.f]?.(e, T)).filter(Boolean).join(", ")}.` +
    (e.cf ? ` ${e.cf.normal ? `With ${esc(fixed)} at usual levels, it would have looked normal.`
      : `Even with ${esc(fixed)} at usual levels it would still stand out: several things were off at once.`}` : "");
}

// ---- what's behind your lag: latency drivers model (ml._drivers), SHAP in ms ----
const DOW = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
function renderDrivers() {
  const el = $("#drivers"), D = data?.latency?.drivers, mdl = (data?.models || []).find(m => m.name === "Latency drivers");
  $("#drvTag").innerHTML = D?.shares ? XAI.tag() : "";
  if (!D) { el.innerHTML = `<p class="sub empty">${mdl?.note ? `Still learning: ${esc(mdl.note)}.` : "Learns which conditions go with higher latency once there are 2 hours of samples."}</p>`; return; }
  if (D.unreliable) {
    const F = D.fit;
    el.innerHTML = `<p style="margin:0">Not reliable yet, so no breakdown is shown. The model learns which conditions (traffic, Wi-Fi hop, 5G pairing, 4G/5G SINR${D.groups.includes("Time of day") ? ", time of day" : ""}, devices online)
        go with higher latency, but on the newest ${F.n_test} samples, which it didn't train on, its typical error was ${F.mae.toFixed(0)} ms against ${F.naive_mae.toFixed(0)} ms
        for always guessing your usual latency. Explaining a model that doesn't beat that guess would mislead.</p>
      <p class="sub" style="margin:8px 0 0">It retrains every 5 minutes and shows its breakdown once it predicts at least 5% better. More history helps, especially a few days with different conditions.
        Time of day joins as an input once there are 2 days of samples.</p>`;
    return;
  }
  if (!D.shares) { el.innerHTML = `<p class="sub empty">SHAP explanations need the <code>shap</code> Python package.</p>`; return; }
  const F = D.fit, weak = F.skill < 0.1, now = D.now, col = d => XAI.DRV_COLOR[d.f] || "var(--muted)";
  // advice for what adds the most right now (or overall when nothing does)
  const top = (now ? now.parts.filter(p => p.ms >= 2).map(p => p.f) : []).concat(D.shares.map(s => s.f));
  const advice = [...new Set(top.map(f => XAI.DRV_ADVICE[f]).filter(Boolean).map(a => a.join("|")))].slice(0, 2).map(a => a.split("|"));
  el.innerHTML = `<div class="xgrid"><div>
      <h3>What moves your latency most</h3>${XAI.shareBars(D.shares, col)}
      <p class="sub" style="margin:8px 0 0">Average size of each condition's SHAP value over ${D.samples} samples from the last 7 days (biggest: ${esc(D.shares[0].f.toLowerCase())}, about ${D.shares[0].ms.toFixed(0)} ms).
        The model predicts median latency from traffic, the Wi-Fi hop, the radio and the time of day.</p>
      <p class="${weak ? "note warn" : "sub"}" style="margin:8px 0 0">How much to trust it: on the newest ${F.n_test} samples, which it didn't train on, its typical error is ${F.mae.toFixed(0)} ms
        against ${F.naive_mae.toFixed(0)} ms for always guessing your usual latency (${Math.round(100 * Math.max(F.skill, 0))}% better).
        ${weak ? "That's barely better than guessing, so read these as weak hints." : ""} It shows what goes with higher latency, which isn't proof of cause.</p></div>
    <div><h3>Right now <span class="sub">last 10 minutes</span></h3>
      ${now ? `<p class="sub" style="margin:0 0 8px">Typical ${fmtMs(D.base)} → the model expects ${fmtMs(now.pred)}; measured ${fmtMs(now.actual)}. Red adds latency, green removes it.</p>${XAI.msBars(now.parts)}`
        : `<p class="sub">No latency samples in the last 10 minutes.</p>`}
      ${advice.length ? `<ul class="xadvice">${advice.map(([href, text]) => `<li><a href="${href}">${esc(text)}</a></li>`).join("")}</ul>` : ""}</div></div>
    <h3 style="margin-top:16px">Extra latency by cause, last 24 h</h3>
    <div class="legend" style="flex-wrap:wrap;gap:4px 14px;margin:0 0 6px">${D.groups.map(g => `<span style="white-space:nowrap"><i class="sw" style="background:${XAI.DRV_COLOR[g]}"></i>${esc(g)}</span>`).join("")}</div>
    <div class="chart" id="drvChart"></div>
    <p class="sub" style="margin:6px 0 0">Each bar adds up how much each condition raised latency on average in that hour. Conditions that lowered it aren't stacked. Hover a bar for the numbers.</p>`;
  stackChart($("#drvChart"), D.hours, D.groups);
}
function stackChart(el, hours, groups) {
  if (!hours?.length) { el.innerHTML = `<p class="sub empty">No samples in the last 24 h.</p>`; return; }
  const W = Math.max(el.clientWidth, 320), H = 170, padL = 48, padR = 8, padT = 8, padB = 22, iw = W - padL - padR, ih = H - padT - padB;
  const tot = h => groups.reduce((a, g) => a + Math.max(h.extra[g] || 0, 0), 0);
  const max = niceMax(Math.max(1, ...hours.map(tot)) * 1.05), slot = iw / hours.length, bw = Math.max(2, Math.min(26, slot - 3));
  let s = `<svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" role="img" aria-label="Extra latency by cause per hour, last 24 hours">`;
  for (let i = 0; i <= 3; i++) { const v = max * i / 3, y = padT + ih - ih * v / max;
    s += `<line x1="${padL}" x2="${W - padR}" y1="${y}" y2="${y}" class="grid"/><text x="${padL - 6}" y="${y + 4}" text-anchor="end" class="axis">${Math.round(v)} ms</text>`; }
  hours.forEach((h, i) => {
    const t = parseT(h.t), x = padL + i * slot + (slot - bw) / 2;
    let y = padT + ih;
    for (const g of groups) { const v = h.extra[g] || 0; if (v <= 0) continue;
      const hh = ih * v / max; y -= hh; s += `<rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${bw.toFixed(1)}" height="${Math.max(hh, 0.5).toFixed(1)}" fill="${XAI.DRV_COLOR[g]}"/>`; }
    if (i % 3 === 0) s += `<text x="${x + bw / 2}" y="${H - 6}" text-anchor="middle" class="axis">${pad2(t.getHours())}h</text>`;
    const parts = groups.map(g => [g, h.extra[g] || 0]).filter(([, v]) => v >= 0.05).sort((a, b) => b[1] - a[1]);
    s += `<rect x="${padL + i * slot}" y="${padT}" width="${slot}" height="${ih}" fill="transparent" data-tip="${esc(`<b>${hourLbl(t.getHours())}–${hourLbl((t.getHours() + 1) % 24)}</b><br>Median latency ${fmtMs(h.rtt)}<br>` +
      (parts.length ? parts.map(([g, v]) => `${esc(g)}: +${v.toFixed(1)} ms`).join("<br>") : "nothing added latency") + `<br>${h.n} samples`)}"/>`;
  });
  el.innerHTML = s + `<line x1="${padL}" x2="${W - padR}" y1="${padT + ih}" y2="${padT + ih}" class="baseline"/></svg>`;
}
const loadParts = (ld, r) => {  // linear load model, exact: latency = idle baseline + slope x traffic (+ everything else)
  if (!ld || !(ld.slope > 0.5) || r.rtt == null || r.down == null) return null;
  const mbps = (r.down + (r.up || 0)) * 8 / 1e6, fromLoad = ld.slope * mbps;
  return {mbps, base: ld.intercept, load: fromLoad, rest: r.rtt - ld.intercept - fromLoad};
};

function renderFcWhy() {
  const el = $("#fcWhy"), fc = data?.forecast || {}, fx = fc.explain, fut = (fc.forecast || []).map(r => ({...r, t: parseT(r.t)}));
  $("#fcWhyTag").innerHTML = fx?.hours ? XAI.tag() : "";
  if (!fx) { el.innerHTML = `<p class="sub empty">${fut.length ? "No explanation for this forecast yet." : "No forecast yet."}</p>`; return; }
  if (fx.method === "formula") {
    const src = fx.prior_src === "router" ? "the router's average since it started" : "the measured average";
    el.innerHTML = `<p style="margin:0">There's no trained model to explain yet: the gradient-boosting forecaster needs 48 hours of history and NetCheck has ${fx.measured_hours}.
        Until then the forecast is a formula:</p>
      <div class="formula">per hour = ${fx.weight ? `${Math.round(100 * fx.weight)}% × measured average ${fmtB(fx.measured)} + ${Math.round(100 * (1 - fx.weight))}% × ${src} ${fmtB(fx.prior)}`
        : `${src}, ${fmtB(fx.prior)}`} = <b>${fmtB(fx.per_hour)}</b></div>
      <p class="sub" style="margin:0">The measured share grows by about 2% for every hour NetCheck records. The range shown is 0.4× to 1.8× that value.
        Once the model trains, this panel shows SHAP values: how much each input raised or lowered each hour's forecast.</p>`;
    return;
  }
  if (!fx.hours) { el.innerHTML = `<p class="sub empty">SHAP explanations need the <code>shap</code> Python package.</p>`; return; }
  fcSel = Math.min(fcSel, fx.hours.length - 1);
  const lbl = t => `${t.toLocaleDateString(undefined, {weekday: "short"})} ${hourLbl(t.getHours())}`;
  el.innerHTML = `<div class="xgrid"><div>
      <div class="xhead"><label class="sub">Hour <select id="fcSel">${fut.map((r, j) => `<option value="${j}" ${j === fcSel ? "selected" : ""}>${lbl(r.t)} · ${fmtB(r.v)}</option>`).join("")}</select></label>
        <span class="sub">or click a forecast hour on the chart</span></div>
      ${XAI.forecastWaterfall(fx.hours[fcSel], fx.base)}
      <p class="sub" style="margin:10px 0 0">Starting from a typical hour, each input multiplies the forecast up (orange) or down (blue); the right column is the running total.
        The model works on a log scale, so its SHAP values combine by multiplying. From the second hour on, “usage 1 h before” is itself a forecast.</p></div>
    <div><h3>What the forecaster relies on most</h3>${XAI.shareBars(fx.importance, "var(--down)")}
      <p class="sub" style="margin:8px 0 0">Average size of each input's SHAP value over ${fx.samples} past hours.</p>
      ${fx.dependence ? `<h3 style="margin-top:14px">How the hour of day moves it</h3>${XAI.factorBars(fx.dependence.hour, (v, short) => short ? pad2(v) + "h" : hourLbl(v), 6)}
        <h3 style="margin-top:12px">How the day of the week moves it</h3>${XAI.factorBars(fx.dependence.dow, (v, short) => short ? DOW[v].slice(0, 2) : DOW[v])}
        <p class="sub" style="margin:6px 0 0">Average SHAP effect of each value, as a factor on the forecast: orange raises it, blue lowers it. Hover for the numbers.</p>` : ""}</div></div>`;
  $("#fcSel").onchange = e => { fcSel = +e.target.value; renderFcWhy(); };
}

function legend(items) { return `<span class="legend">${items.map(([c, l, dash]) => `<span><i style="background:${c}${dash ? ";height:2px;vertical-align:3px" : ""}"></i>${esc(l)}</span>`).join("")}</span>`; }

function render() {
  const D = data; if (!D) return;
  const fc = D.forecast || {}, mo = D.month, L = D.latency || {}, st = L.stats || {}, dev = D.devices || {};
  const loadM = L.load && L.load.slope != null ? L.load : null;
  $("#insMeta").textContent = `models trained ${ago(D.at)} · ${D.models.filter(m => m.status === "active").length}/${D.models.length} active`;

  // KPI tiles
  // each tile says how it's computed (fourth item, shown on the "i" marker)
  const tiles = [
    ["Today so far", fmtB(fc.today_so_far), fc.today_predicted ? `forecast for the day: ${fmtB(fc.today_predicted)}` : "",
      "Whole-network data since midnight, from the router's internet counters as NetCheck recorded them.<br>Forecast for the day = today so far + the forecast for the rest of today's hours."],
    ["This billing period", mo ? fmtB(mo.used) : "–", mo ? `projected by ${mo.period_end}: ${fmtB(mo.projected)}` : "",
      mo ? `Data NetCheck measured since ${esc(mo.period_start)}.<br>Projected = ${fmtB(mo.used)} used + ${fmtB(mo.daily_rate)}/day (the forecast's daily rate) × ${mo.days_left} days left.` : "Data NetCheck measured since the billing day."],
    ["Latency (24 h)", fmtMs(st.median), st.p95 != null ? `95% of the time under ${fmtMs(st.p95)}` : "collecting samples",
      "Median of the last 24 h's 30-s samples; each sample is the median of 4 pings to 1.1.1.1. “95% of the time under” is the 95th percentile."],
    ["Online", st.availability != null ? `${st.availability.toFixed(1)}%` : "–", st.loss != null ? `avg packet loss ${st.loss.toFixed(1)}%` : "",
      "Share of the last 24 h's 30-s samples where at least one of 4 pings to 1.1.1.1 came back. Average packet loss is over the same samples."],
    ["Lag per Mb/s of traffic", loadM ? `+${loadM.slope.toFixed(1)} ms` : "learning", loadM ? `at 10 Mb/s: ~${fmtMs(loadM.at[10])}` : "needs busy moments to learn",
      loadM ? `Slope of the line in “How traffic slows your ping” (Huber regression).<br>At 10 Mb/s = ${fmtMs(loadM.intercept)} idle + 10 × ${loadM.slope.toFixed(1)} ms.` : "Learns from moments with more than 1 Mb/s of traffic."],
  ];
  if (mo && mo.quota_gb) tiles.splice(2, 0, ["Data plan left", fmtB(Math.max(mo.quota_left, 0)), mo.quota_date ? `runs out ${mo.quota_date} at this pace` : `safe pace: ${fmtB(mo.safe_daily)}/day`,
    `Left = ${mo.quota_gb} GB plan − ${fmtB(mo.used)} used.<br>Runs out = today + left ÷ ${fmtB(mo.daily_rate)}/day (the forecast's daily rate).<br>Safe pace = left ÷ ${mo.days_left} days left.`]);
  $("#insTiles").innerHTML = tiles.map(([k, v, sub, how]) => `<div class="tile"><div class="sub">${esc(k)}${how ? XAI.info(how) : ""}</div><div class="big">${esc(v)}</div><div class="sub">${esc(sub)}</div></div>`).join("");
  const s = D.settings || {};
  if (document.activeElement?.id !== "planGb") $("#planGb").value = s.quota_gb ?? "";
  if (document.activeElement?.id !== "planDay") $("#planDay").value = s.billing_day ?? 1;

  // forecast chart
  const hist = (fc.history || []).map(r => ({t: parseT(r.t), v: r.v})), fut = (fc.forecast || []).map(r => ({...r, t: parseT(r.t)}));
  const xs = hist.map(r => r.t).concat(fut.map(r => r.t));
  const lastHist = hist.length ? hist[hist.length - 1].t.getTime() : null;
  const xsU = []; const seen = new Set(); xs.forEach(t => { if (!seen.has(+t)) { seen.add(+t); xsU.push(t); } });
  const hv = new Map(hist.map(r => [+r.t, r.v])), fv = new Map(fut.map(r => [+r.t, r]));
  const fxH = fc.explain?.hours ? new Map(fut.map((r, i) => [+r.t, fc.explain.hours[i]])) : new Map();
  fcXs = xsU.map(t => fut.findIndex(r => +r.t === +t));  // chart slot -> forecast hour (-1 = measured)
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
      const x = fxH.get(+t);
      return `<b>${t.toLocaleDateString(undefined, {weekday: "short"})} ${hourLbl(t.getHours())}</b>` + (a != null ? `<br>Measured: ${fmtB(a)}` : "") + (f ? `<br>Forecast: ${fmtB(f.v)}<br>Range: ${fmtB(f.lo)} – ${fmtB(f.hi)}` : "") +
        (x ? `<br>Main drivers (SHAP): ${x.parts.slice(0, 2).map(p => `${esc(p.f.toLowerCase())} ×${p.factor.toFixed(2)}`).join(", ")}<br><i>click to see why</i>` : ""); },
    empty: liveState?.router?.logged_in ? "Waiting for the first router reading…" : "Log in to the router to start recording usage.",
  });
  renderFcWhy();
  renderDrivers();

  // latency + throughput timelines (same x axis, two charts: never two y-scales on one)
  const ser = (L.series || []).map(r => ({...r, k: r.t, t: parseT(r.t)})), drvS = L.drivers?.series || {};
  const ev = (L.events || []).map(e => ({t: new Date(e.start * 1000), tip: `<b>${esc(e.kind)}</b><br>${new Date(e.start * 1000).toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"})}, ~${Math.max(1, Math.round((e.end - e.start) / 60 + .5))} min<br>worst ${e.worst >= 2000 ? "no reply" : Math.round(e.worst) + " ms"}${e.loss ? `, loss ${Math.round(e.loss)}%` : ""}` +
    (e.why?.length ? `<br>Stood out because of (SHAP):<br>${XAI.shareText(e.why)}` : "")}));
  const ldM = L.load;
  $("#latLegend").innerHTML = legend([["var(--down)", "Internet (1.1.1.1)"], ["var(--up)", "Wi-Fi hop to router"], ["var(--critical)", "Incident (ML)"]]);
  timeChart($("#latChart"), {
    x: ser.map(r => r.t), step: 300e3, height: 180, label: "Latency over the last 24 hours",
    series: [{type: "line", color: "var(--down)", values: ser.map(r => r.rtt)}, {type: "line", color: "var(--up)", values: ser.map(r => r.rtt_gw)}],
    markers: ev, yFmt: v => `${Math.round(v)} ms`, xFmt: t => `${pad2(t.getHours())}:${pad2(t.getMinutes())}`,
    tip: i => { const r = ser[i], d = drvS[r.k], p = d ? null : loadParts(ldM, r);
      return `<b>${r.t.toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"})}</b><br>Internet: ${fmtMs(r.rtt)}<br>Wi-Fi hop: ${fmtMs(r.rtt_gw)}${r.loss ? `<br>Loss: ${r.loss.toFixed(0)}%` : ""}` +
        (d ? `<br>Biggest factors (SHAP):<br>${d.map(([g, ms]) => `· ${esc(g)} ${ms >= 0 ? "+" : "−"}${Math.abs(ms).toFixed(1)} ms`).join("<br>")}` : "") +
        (p ? `<br>Explained by the load model:<br>· idle baseline ${fmtMs(p.base)}<br>· traffic (${p.mbps.toFixed(1)} Mb/s) +${fmtMs(p.load)}<br>· other causes (mobile network, radio) ${p.rest >= 0 ? "+" : "−"}${fmtMs(Math.abs(p.rest))}` : ""); },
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
    ` <span data-tip="Each hour is ranked by its score: 90th-percentile latency in ms, plus 20 for every 1% of packet loss. Lower is better. Hours need 20+ samples (10 minutes) to be ranked.">· how it's ranked</span>` +
    legend([["var(--down)", "Median"], ["var(--muted)", "Bad moments (90th pct)", true]]);
  timeChart($("#hourChart"), {
    x: hx, step: 3600e3, height: 170, label: "Latency by hour of day",
    series: [{type: "bar", color: "var(--down)", values: hx.map((_, i) => byH.get(i)?.median ?? null)},
             {type: "line", color: "var(--muted)", dash: true, values: hx.map((_, i) => byH.get(i)?.p90 ?? null)}],
    yFmt: v => `${Math.round(v)} ms`, xFmt: t => `${pad2(t.getHours())}h`,
    tip: i => { const h = byH.get(i); return `<b>${hourLbl(i)}–${hourLbl((i + 1) % 24)}</b>` + (h ? `<br>Median ${fmtMs(h.median)}<br>90th pct ${fmtMs(h.p90)}<br>Loss ${h.loss.toFixed(1)}%<br>${h.n} samples` +
      (h.score != null ? `<br>Rank score ${Math.round(h.score)} = ${fmtMs(h.p90)} + 20 × ${h.loss.toFixed(1)}% loss` : "") +
      `${best.has(i) ? "<br>★ one of the best hours" : worst.has(i) ? "<br>one of the worst hours" : ""}` : "<br>no samples yet"); },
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
    if (ld.slope != null) {
      let xEnd = mxX, yEnd = ld.intercept + ld.slope * mxX;
      if (yEnd > mxY && ld.slope > 0) { xEnd = Math.max(0, Math.min(mxX, (mxY - ld.intercept) / ld.slope)); yEnd = mxY; }
      else if (yEnd < 0 && ld.slope < 0) { xEnd = Math.max(0, Math.min(mxX, -ld.intercept / ld.slope)); yEnd = 0; }
      s2 += `<line x1="${X(0)}" y1="${Y(Math.max(0, Math.min(mxY, ld.intercept)))}" x2="${X(xEnd)}" y2="${Y(yEnd)}" stroke="var(--up)" stroke-width="2"/>`;
    }
    sc.innerHTML = s2 + `<line x1="${pl}" x2="${W - pr}" y1="${pt + ih}" y2="${pt + ih}" class="baseline"/></svg>`;
  }
  $("#scMeta").innerHTML = (ld && ld.slope != null ? `Each extra Mb/s on the network adds <b>${ld.slope.toFixed(1)} ms</b> of lag (fit R² ${ld.r2.toFixed(2)}).` : "Fits a robust line once there are busy moments to learn from.") +
    legend([["var(--down)", "30-s sample"], ["var(--up)", "Model fit", true]]);

  // device share
  const sh = dev[shareKey] || [], tot = sh.reduce((a, d) => a + d.bytes, 0), mxS = Math.max(1, ...sh.map(d => d.bytes));
  $("#share").ncRows = sh;
  $("#share").innerHTML = sh.length ? sh.slice(0, 10).map(d => `<div class="share-row" data-tip="${esc(`<b>${esc(d.name)}</b><br>↓ ${fmtB(d.down)}<br>↑ ${fmtB(d.up)}`)}"><span class="nm">${esc(d.name)}</span>
      ${NC.bar(d.down, d.up, mxS)}
      <span class="num">${fmtB(d.bytes)} <span class="sub">${Math.round(100 * d.bytes / Math.max(tot, 1))}%</span></span></div>`).join("")
    : `<p class="sub empty">No per-device usage recorded in this period yet.</p>`;

  // anomalies & incidents
  const items = [];
  for (const a of dev.anomalies || []) items.push(`<li><span class="dot warning"></span><div><b>${esc(a.name)}</b> used ${fmtB(a.bytes)} on ${esc(a.t)}, about ${Math.max(2, Math.round(a.bytes / Math.max(a.typical, 1e6)))}× its usual ${fmtB(a.typical)} (${esc(a.baseline)})${a.night ? ", at night" : ""}.<div class="sub">usage anomaly · robust z = ${a.z}</div>
    ${a.spread != null ? XAI.why("ua" + a.mac + a.ts, "Why flagged?", `z = (used − typical) ÷ usual spread = (${fmtB(a.bytes)} − ${fmtB(a.typical)}) ÷ ${fmtB(a.spread)} = <b>${a.z}</b>.
      Typical is the median of ${a.n_base} hours (${esc(a.baseline)}); the spread is their median distance from it, plus 1 MB so quiet devices don't trigger on noise.
    An hour is flagged when z is over 4, and it's over 50 MB and over 3× typical.`) : ""}${a.id ? `<div class="an-mini"><button type="button" class="an-chip" data-investigate-anomaly="${esc(a.id)}">Investigate</button></div>` : ""}</div></li>`);
  for (const e of (L.events || []).slice().reverse()) items.push(`<li><span class="dot ${e.loss >= 100 ? "critical" : "serious"}"></span><div><b>${esc(e.kind)}</b> at ${new Date(e.start * 1000).toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"})}, about ${Math.max(1, Math.round((e.end - e.start) / 60 + .5))} min, worst ${e.worst >= 2000 ? "no reply" : Math.round(e.worst) + " ms"}.<div class="sub">latency anomaly · IsolationForest</div>
    <div class="xline">${eventWhy(e, L)}</div>${e.id ? `<div class="an-mini"><button type="button" class="an-chip" data-investigate-anomaly="${esc(e.id)}">Investigate</button></div>` : ""}</div></li>`);
  $("#anoms").innerHTML = items.length ? `<ul class="anoms">${items.slice(0, 8).join("")}</ul>${items.length > 8 ? `<p class="sub">+ ${items.length - 8} smaller events (markers on the latency chart)</p>` : ""}` : `<p class="sub empty">Nothing unusual detected in the last 24 h.</p>`;
  $("#anoms").onclick = async ev => {
    const btn = ev.target.closest("[data-investigate-anomaly]"); if (!btn || btn.disabled) return;
    btn.disabled = true; btn.textContent = "Starting…";
    try {
      const job = await api("/api/investigations", {method: "POST", body: JSON.stringify({anomaly_id: btn.dataset.investigateAnomaly})});
      btn.textContent = job.status === "complete" || job.status === "budget_exhausted" ? "Investigated" : "Investigation running";
      btn.dataset.investigationId = job.id;
      const status = document.createElement("span"); status.className = "sub an-investigation-status";
      btn.after(status); status.textContent = ` ${job.status}`;
      const showResult = current => {
        if (["complete", "budget_exhausted"].includes(current.status)) {
          status.textContent = "";
          btn.textContent = current.title ? current.title
            : current.verdict?.cause ? `Investigated: ${window.NCAI ? NCAI.causeName(current.verdict.cause) : current.verdict.cause.replaceAll("_", " ")}`
            : "Investigation complete";
          if (current.narrative) {
            status.nextElementSibling?.classList.contains("an-narrative") && status.nextElementSibling.remove();
            const explanation = window.NCAI ? NCAI.block(current.narrative, current.narrator) : document.createElement("span");
            explanation.classList.add("an-narrative");
            if (!window.NCAI) { explanation.className = "sub an-narrative"; explanation.textContent = current.narrative; }
            status.after(explanation);
          }
        } else if (["cancelled", "error"].includes(current.status)) {
          btn.textContent = current.status === "cancelled" ? "Investigation cancelled" : "Investigation failed";
        }
      };
      if (["complete", "budget_exhausted", "cancelled", "error"].includes(job.status)) showResult(job);
      for (let i = 0; i < 30 && !["complete", "budget_exhausted", "cancelled", "error"].includes(job.status); i++) {
        await new Promise(resolve => setTimeout(resolve, 1000));
        const current = await api(`/api/investigations/${encodeURIComponent(job.id)}`);
        job.status = current.status;
        status.textContent = ` ${current.status}`;
        showResult(current);
      }
    } catch (err) { btn.disabled = false; btn.textContent = "Investigate"; btn.title = err.message; }
  };

  // what makes latency samples anomalous, overall (SHAP)
  const drv = L.anomaly_drivers;
  $("#anDrvTag").innerHTML = drv ? XAI.tag() : "";
  $("#anDrivers").innerHTML = drv ? XAI.shareBars(drv.shares) + `<p class="sub" style="margin:8px 0 0">Each measurement's share of what made samples stand out to the IsolationForest,
      from SHAP values on ${drv.samples} of the ${drv.of} unusual 30-s samples in the last 7 days. Time of day is an input, so a slower evening that's normal for you doesn't count.
      Each incident in “Unusual activity” has its own breakdown.</p>`
    : L.anomaly_rule ? `<p class="sub empty">The detector is still learning (it needs 120 samples), so incidents come from a simple rule: ${esc(L.anomaly_rule)}.</p>`
    : `<p class="sub empty">Shows what drives unusual latency once the detector has found some.</p>`;

  // clusters, with why each device is in its group (distance-margin attribution, explain.kmeans_margins)
  const cl = dev.clusters || [];
  const clv = w => (w.f === "Total data" || w.f === "Data per active hour" ? fmtB : XAI.pct)(w.value);
  $("#clusters").innerHTML = cl.length ? `<table><thead><tr><th>Device</th><th>Behavior group</th><th>Why this group</th><th class="num">Total</th><th class="num">Active hours</th><th class="num">Night share</th></tr></thead><tbody>` +
    cl.map(c => `<tr><td>${esc(c.name)}</td><td><span class="tag" data-tip="${c.label_why ? esc(`<b>${esc(c.label)}</b><br>Named so because ${esc(c.label_why)}.`) : ""}">${esc(c.label)}</span></td>
      <td class="sub" data-tip="${c.why ? esc(`Each feature's share of the margin that keeps this device closer to its own group than to the next closest (${c.alt === c.label ? `another “${esc(c.alt)}” group` : esc(c.alt)}):<br>` +
        c.why.map(w => `${w.f}: ${Math.round(100 * w.share)}%`).join("<br>") + "<br>Shares above 100% mean other features point slightly the other way.") : ""}">${c.why ? c.why.map(w => `${w.dir} ${esc(w.f.toLowerCase())} (${clv(w)})`).join(" · ") || "near the group's centre" : "–"}</td>
      <td class="num">${fmtB(c.total)}</td><td class="num">${Math.round(100 * c.active_frac)}%</td><td class="num">${Math.round(100 * c.night_share)}%</td></tr>`).join("") + "</tbody></table>"
    : `<p class="sub empty">Groups devices by how they use the network once 4+ devices have 3+ hours of data.</p>`;

  // model status
  const lab = {active: ["good", "Active"], fallback: ["warning", "Fallback"], learning: ["", "Learning"]};
  $("#models").innerHTML = `<table><thead><tr><th>Model</th><th>Method</th><th>Status</th><th>Training data</th><th class="num">Accuracy</th><th>Explained by</th></tr></thead><tbody>` +
    D.models.map(m => { const [c, l] = lab[m.status] || lab.learning, p = Math.min(100, 100 * (m.data_points || 0) / m.needed);
      return `<tr><td><b>${esc(m.name)}</b>${m.card ? XAI.why("card-" + m.name, "Model card", XAI.card(m.card)) : ""}</td><td class="sub">${esc(m.kind)}</td><td class="nowrap"><span style="display:inline-flex;align-items:center;gap:6px"><span class="dot ${c}" style="box-shadow:none"></span><span>${l}</span></span></td>
        <td><div style="display:flex;align-items:center;gap:8px"><div class="bar-track" style="width:90px;flex:none"><div class="bar-fill" style="width:${p.toFixed(1)}%"><span class="d" style="flex:1"></span></div></div>
        <span class="sub nowrap">${m.data_points ?? 0} / ${m.needed} ${esc(m.unit || (m.name.includes("forecast") ? "hours" : "samples"))}</span></div>${m.note ? `<div class="sub">${esc(m.note)}</div>` : ""}</td>
        <td class="num">${m.accuracy != null ? m.accuracy + "%" : "–"}</td>
        <td class="sub">${m.explain ? (m.explain.startsWith("SHAP") ? XAI.tag() + " TreeExplainer" : esc(m.explain)) : "–"}</td></tr>`; }).join("") + "</tbody></table>" +
    (D.xai && !D.xai.shap ? `<p class="note warn">SHAP explanations are off: install the <code>shap</code> Python package and restart NetCheck.</p>` : "");
}

async function load(force) {
  const b = $("#btnIns"); if (force) { b.disabled = true; b.classList.add("spin"); }
  try { data = await api("/api/insights" + (force ? "?force=1" : "")); render(); NC.publish("insights", data); }
  catch (e) { $("#insMeta").textContent = "insights failed: " + e.message; }
  b.disabled = false; b.classList.remove("spin");
}
$("#btnIns").onclick = () => load(true);
document.querySelectorAll("[data-jump]").forEach(b => b.onclick = () => {
  document.querySelector(b.dataset.jump)?.scrollIntoView({behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "start"});
});
$("#fcChart").addEventListener("click", e => {  // click a forecast hour -> "Why this forecast?" shows it
  const r = e.target.closest("[data-i]"), j = r ? fcXs[+r.dataset.i] : -1;
  if (j >= 0) { fcSel = j; renderFcWhy(); $("#fcWhy").scrollIntoView({block: "nearest", behavior: "smooth"}); }
});
document.querySelectorAll("[data-share]").forEach(b => b.onclick = () => { shareKey = b.dataset.share;
  document.querySelectorAll("[data-share]").forEach(x => x.classList.toggle("on", x === b)); render(); });
$("#planForm").onsubmit = async e => {
  e.preventDefault();
  try {
    await api("/api/settings", {method: "POST", body: JSON.stringify({quota_gb: parseFloat($("#planGb").value) || null, billing_day: parseInt($("#planDay").value) || 1})});
    NC.toast("Data plan saved");
    load(true);
  } catch (err) { NC.toast("Couldn't save data plan: " + err.message, {tone: "error"}); }
};
// redraw at the real width whenever the section's size changes (window resize, panel open/close)
NC.onWidth(document.querySelectorAll('.module[data-mod="insights"] > [data-v]'), render);
load(false); setTimeout(() => load(false), 15000); setInterval(() => load(false), 60000);
})();
