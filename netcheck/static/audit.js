// NetCheck weekly audit: KPIs against SLA / QoS targets for one week, findings, actions, targets editor.
// Uses helpers from index.html ($, esc, api, fmtB, fmtDur) and NC from nav.js. Data: /api/audit/* (netcheck/audit.py).
(() => {
const STATUS = {pass: "Met", warn: "Close", fail: "Missed", nodata: "No data"};
const KIND = {down: ["critical", "Internet down"], wifi: ["serious", "Wi-Fi link lost"], degraded: ["warning", "Bad connection"]};
let W = null, R = null, week = null, loaded = false;

const fmt = (v, u) => {
  if (v == null) return "–";
  if (u === "%") return v >= 100 ? "100%" : v >= 99 ? v.toFixed(2) + "%" : v.toFixed(1) + "%";
  if (u === "ms") return Math.round(v) + " ms";
  if (u === "min") return (v >= 10 || v === Math.round(v) ? Math.round(v) : v.toFixed(1)) + " min";
  if (u === "h") return Math.round(v) + " h";
  if (u === "dB") return Math.round(v) + " dB";
  if (u === "/day") return v.toFixed(1) + "/day";
  return v < 10 && v !== Math.round(v) ? v.toFixed(2) : String(Math.round(v));
};
const tgt = k => (k.better === "high" ? "≥ " : "≤ ") + fmt(k.target, k.unit);
const pill = s => `<span class="st-pill ${s}">${STATUS[s] || s}</span>`;
const durTxt = s => s == null ? "–" : s < 90 ? `${Math.round(s)} s` : fmtDur(s);
const when = ts => new Date(ts * 1000).toLocaleString([], {weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit"});
// the server still writes findings about this PC (crashes, freezes); this app is about the router, so they are not shown
const PC_TEXT = /\bPC\b.*(froze|crash|lost power)|For the PC crashes/i;
const slaTxt = v => v === true ? ["pass", "SLA met"] : v === false ? ["fail", "SLA not met"] : ["nodata", "Not judged"];

// ---- sections added 2026-12-06 (weeks saved earlier don't have them, so each one only shows when present) ----
const GB = b => b == null ? "–" : fmtB(b);
const vs = (b, p) => p ? `${b >= p ? "▲" : "▼"} ${Math.abs((b / p - 1) * 100).toFixed(0)}%` : "";
function trafficPanel(R) {
  const T = R.traffic; if (!T) return "";
  const D = T.daily30 || [], mx = Math.max(1, ...D.map(d => d.bytes || 0));
  const bars = `<div class="aud-hours" role="img" aria-label="Data per day over 30 days, this week highlighted">${D.map(d =>
    `<div data-tip="<b>${esc(new Date(d.day + "T12:00").toLocaleDateString(undefined, {weekday: "short", day: "numeric", month: "short"}))}</b><br>${esc(GB(d.bytes))}${d.in_week ? "<br>this week" : ""}">
      <i style="height:${d.bytes ? Math.max(3, 100 * d.bytes / mx) : 0}%;${d.in_week ? "" : "opacity:.35"}"></i><span>${d.in_week ? new Date(d.day + "T12:00").getDate() : ""}</span></div>`).join("")}</div>`;
  const list = (rows, label) => rows && rows.length ? `<table><thead><tr><th>${label}</th><th class="num">Data</th><th class="num">Share</th><th class="num">vs last week</th></tr></thead><tbody>${rows.map(r =>
    `<tr><td>${esc(String(r.label).replace(/^unnamed servers \((.*)\)$/, "unnamed ($1)"))}</td><td class="num">${esc(GB(r.bytes))}</td><td class="num">${(r.share * 100).toFixed(0)}%</td><td class="num sub">${vs(r.bytes, r.prev)}</td></tr>`).join("")}</tbody></table>` : "";
  const P = R.info?.plan;
  return `<h3>Traffic this week <span class="sub">${esc(GB(T.week_bytes))}${T.prev_week_bytes ? ` · last week ${esc(GB(T.prev_week_bytes))}` : ""}${T.avg4_bytes ? ` · 4-week average ${esc(GB(T.avg4_bytes))}` : ""}</span></h3>
    ${bars}
    ${P ? `<p class="sub" style="margin:8px 0 0">Data plan: ${esc(GB(P.used))} of ${P.quota_gb} GB used since ${esc(P.period_start)}; projected ${P.projected_pct.toFixed(0)}% by ${esc(P.period_end)}.</p>` : ""}
    <div class="ins-grid" style="margin-top:10px"><div>${list(T.top_devices, "Top devices")}</div><div>${list(T.top_services, "Top apps and services")}</div></div>
    ${(T.new_services || []).length ? `<p class="sub" style="margin:8px 0 0">New this week: ${T.new_services.slice(0, 8).map(n => `${esc(n.service)} (${esc(n.label)})`).join(", ")}.</p>` : ""}
    ${(T.spikes || []).length ? `<p class="sub" style="margin:4px 0 0">Usage spikes: ${T.spikes.slice(0, 4).map(s => esc(s.title)).join("; ")}.</p>` : ""}`;
}
function stabilityPanel(R) {
  const S = R.stability; if (!S) return "";
  const rr = S.router_restarts || [];
  return `<h3>Router stability <span class="sub">this week</span></h3><div class="kv">
      <span class="k">Router restarts</span><span class="v">${rr.length ? rr.map(r => `${esc(when(r.ts))}: ${esc(r.detail)}`).join("<br>") : S.tracked_from ? "none" : "not tracked yet"}</span>
      <span class="k">NetCheck crashes</span><span class="v">${S.tracked_from ? S.netcheck_crashes : "not tracked yet"}</span>
      <span class="k">Failed router reads</span><span class="v">${S.failed_reads ?? "–"}</span></div>`;
}

function render() {
  if (!R) return;
  $("#audCard").ncReport = R;
  const K = Object.fromEntries(R.kpis.map(k => [k.key, k]));
  const [slaC, slaL] = slaTxt(R.sla_met);
  $("#audMeta").textContent = `${R.label}${R.complete ? "" : " · in progress"}${R.frozen ? " · saved " + when(R.generated) : ""}`;
  $("#audOpen").href = `/api/audit/report.html?week=${encodeURIComponent(R.week)}`;
  $("#audCsv").href = `/api/audit/report.csv?week=${encodeURIComponent(R.week)}`;
  $("#audPdf").href = `/api/audit/report.pdf?week=${encodeURIComponent(R.week)}`;
  const tile = k => {
    const hib = k.better === "high", tn = NC.toneOf(k.status), g = k.value != null && !k.note && tn ? {level: k.status, pos: NC.zone(k.value, k.target, k.warn, hib, k.unit === "%" ? 100 : k.target * 1.5)} : null;
    return `<div class="tile"${tn ? ` data-tone="${tn}"` : ""} data-tip="${esc(`<b>${esc(k.label)}</b><br>${esc(k.what)}<br>Target ${esc(tgt(k))}, close ${esc((hib ? "≥ " : "≤ ") + fmt(k.warn, k.unit))}`)}">
      <div class="st"><span class="sub">${esc(k.label)}</span>${tn ? `<b>${esc(STATUS[k.status] || "")}</b>` : ""}</div><div class="big">${esc(k.note || fmt(k.value, k.unit))}</div><div class="sub">target ${esc(tgt(k))}</div>${NC.gauge(g, false)}</div>`;
  };
  const prev = R.prev && R.prev.score != null ? ` · last week ${Math.round(R.prev.score)} (${R.prev.grade})` : "";
  const gTone = {A: "good", B: "good", C: "warning", D: "warning", F: "critical"}[R.grade] || "";
  const grade = `<div class="tile aud-score"${gTone ? ` data-tone="${gTone}"` : ""} data-tip="Weighted share of KPIs on target: met = full weight, close = half, missed = 0.<br>Grades: A ≥ 90, B ≥ 80, C ≥ 70, D ≥ 60, F below.">
      <div class="sub">Overall score</div>
      <div class="aud-ring">${NC.ring(R.score == null ? null : Math.round(R.score), gTone, {size: 76, label: "", stroke: 11})}<div><div class="aud-grade ${esc(R.grade)}">${esc(R.grade)}</div>
        ${R.score == null ? '<div class="sub">not enough data</div>' : ""}</div></div>
      <div class="sub">${esc(prev.replace(/^ · /, "")) || "&nbsp;"}</div></div>`;
  const sla = `<div class="tile"${slaC === "pass" ? ' data-tone="good"' : slaC === "fail" ? ' data-tone="critical"' : ""} data-tip="Met only when every KPI tagged SLA is on target: ${esc(R.kpis.filter(k => k.sla).map(k => k.label).join(", "))}.">
      <div class="sub">SLA verdict</div><div class="big">${pill(slaC).replace(STATUS[slaC] || slaC, slaL)}</div>
      <div class="sub">${R.kpis.filter(k => k.sla && k.status === "pass").length} of ${R.kpis.filter(k => k.sla).length} SLA KPIs met</div></div>`;

  const rows = Object.entries(R.groups).map(([g, name]) => {
    const ks = R.kpis.filter(k => k.group === g);
    return `<tr class="grp"><th colspan="6" scope="colgroup">${esc(name)}</th></tr>` + ks.map(k => {
      const tr = {better: "▲ better", worse: "▼ worse", same: "= same"}[k.trend] || "";
      return `<tr><td>${esc(k.label)}${k.sla ? '<span class="sla-tag" data-tip="Part of the SLA verdict">SLA</span>' : ""}<span class="sub">${esc(k.what)}</span></td>
        <td class="num"><b>${esc(k.note || fmt(k.value, k.unit))}</b></td><td class="num">${esc(tgt(k))}</td><td>${pill(k.status)}</td>
        <td class="num">${esc(fmt(k.prev, k.unit))}</td><td class="trend ${k.trend || ""}">${tr}</td></tr>`;
    }).join("");
  }).join("");

  const daily = R.daily.map(d => `<tr><td>${esc(d.label)}</td><td class="num">${fmt(d.coverage, "%")}</td><td class="num">${fmt(d.availability, "%")}</td>
      <td class="num">${fmt(d.latency_p50, "ms")}</td><td class="num">${fmt(d.jitter, "ms")}</td><td class="num">${fmt(d.loss, "%")}</td>
      <td class="num">${fmt(d.qos_compliance, "%")}</td><td class="num">${d.outages}</td><td class="num">${Math.round(d.degraded_min)} min</td>
      <td class="num">${fmtB(d.data_bytes)}</td></tr>`).join("");

  const hrs = R.hours.filter(h => h.latency_p50 != null), hmax = Math.max(1, ...hrs.map(h => h.latency_p50));
  const lim = K.latency_p50 ? K.latency_p50.target : 80;
  const hh = h => String(h.hour).padStart(2, "0");
  const bars = hrs.length ? `<div class="aud-hours" role="img" aria-label="Median latency for each hour of the day">${R.hours.map(h => h.latency_p50 == null
      ? `<div data-tip="<b>${hh(h)}:00</b><br>no measurements"><i style="height:0"></i><span>${hh(h)}</span></div>`
      : `<div data-tip="<b>${hh(h)}:00</b><br>median ${Math.round(h.latency_p50)} ms<br>loss ${(h.loss || 0).toFixed(1)}%<br>${h.samples} samples">
        <i class="${h.latency_p50 > lim ? "hot" : ""}" style="height:${Math.max(3, 100 * h.latency_p50 / hmax)}%"></i><span>${hh(h)}</span></div>`).join("")}</div>
      <p class="sub" style="margin:6px 0 0">Orange hours are over the ${Math.round(lim)} ms median-latency target.</p>` : `<p class="sub">No samples yet.</p>`;
  const rs = R.radio_split;
  const rsTxt = rs && rs.lte_only.samples && rs.paired.samples ? `<p class="sub" style="margin:8px 0 0">5G attached: median ${fmt(rs.paired.latency_p50, "ms")}, loss ${fmt(rs.paired.loss, "%")} ·
      4G only: median ${fmt(rs.lte_only.latency_p50, "ms")}, loss ${fmt(rs.lte_only.loss, "%")} (${rs.lte_only.samples} samples).</p>` : "";

  const incs = R.incidents.length ? `<table><thead><tr><th>Start</th><th>What</th><th class="num">Lasted</th><th class="num">Worst</th></tr></thead><tbody>${
      R.incidents.slice().reverse().slice(0, 12).map(i => { const [c, l] = KIND[i.kind] || ["", i.kind];
        return `<tr><td>${esc(when(i.start))}</td><td><span class="dot ${c}" style="display:inline-block;margin-right:6px"></span>${esc(l)}${i.ongoing ? ' <span class="tag">now</span>' : ""}</td>
          <td class="num">${durTxt(i.duration_s)}</td><td class="num">${i.worst_rtt == null ? "–" : i.worst_rtt >= 2000 ? "no reply" : Math.round(i.worst_rtt) + " ms"}</td></tr>`; }).join("")}</tbody></table>
      ${R.incidents.length > 12 ? `<p class="sub">+ ${R.incidents.length - 12} more in the printable report</p>` : ""}` : `<p class="sub" style="margin:8px 0">No incidents this week.</p>`;

  const I = R.info;
  // the report is spread over tabs: the summary (tiles, notes) goes in #audBody and every panel in its own card
  const put = (id, html) => { const el = $("#" + id); el.innerHTML = html; el.classList.toggle("is-empty", !html); };
  $("#audBody").innerHTML = `
    <div class="tiles">${grade}${sla}${["availability", "latency_p50", "loss", "qos_compliance"].map(k => K[k] ? tile(K[k]) : "").join("")}</div>
    <p style="margin:0 0 6px;line-height:1.55">${esc(R.summary)}</p>
    ${K.coverage && K.coverage.status !== "pass" ? `<p class="note warn">NetCheck watched ${fmt(K.coverage.value, "%")} of this week${R.complete ? "" : " so far"}. Time it wasn't running is left out, not counted as up or down.</p>` : ""}
    ${R.frozen && W ? `<div style="margin:10px 0 0"><button type="button" id="audRegen">Recalculate with current targets</button>
      <span class="sub" style="margin-left:8px">This week is saved as generated; recalculating uses the raw data still on file (radio and router data are kept 30 days).</span></div>` : ""}`;
  put("audSecFind", `<h3>Findings</h3><ul class="aud-find">${R.findings.filter(f => !PC_TEXT.test(f.text)).map(f => `<li class="${esc(f.level)}">${esc(f.text)}</li>`).join("") || '<li class="good">No issues found.</li>'}</ul>`);
  put("audSecActs", `<h3>Recommended actions</h3><ol class="aud-acts">${R.actions.filter(a => !PC_TEXT.test(a)).map(a => `<li>${esc(a)}</li>`).join("")}</ol>`);
  put("audSecKpi", `<h3>KPI scorecard <span class="sub">${R.prev ? `compared with ${esc(R.prev.week)}` : "no earlier week to compare"}</span></h3>
    <div class="table-wrap" tabindex="0" role="region" aria-label="KPI scorecard"><table id="audKpi"><thead><tr><th scope="col">KPI</th><th scope="col" class="num">This week</th>
      <th scope="col" class="num">Target</th><th scope="col">Status</th><th scope="col" class="num">Last week</th><th scope="col">Trend</th></tr></thead><tbody>${rows}</tbody></table></div>`);
  put("audSecDays", `<h3>Day by day</h3><div class="table-wrap" tabindex="0" role="region" aria-label="Day by day"><table><thead><tr><th>Day</th>
    <th class="num">Watched</th><th class="num">Availability</th><th class="num">Latency p50</th><th class="num">Jitter</th><th class="num">Loss</th>
    <th class="num">QoS ok</th><th class="num">Outages</th><th class="num">Bad conn.</th><th class="num">Data</th></tr></thead><tbody>${daily}</tbody></table></div>`);
  put("audSecHours", `<h3>Latency by hour of day <span class="sub">median</span></h3>${bars}${rsTxt}`);
  put("audSecInc", `<h3>Incidents</h3>${incs}`);
  put("audSecCap", `<h3>Traffic &amp; capacity</h3><div class="kv">
    <span class="k">Data through the mobile link</span><span class="v">${fmtB(I.data_bytes)} <span class="sub">(${fmtB(I.data_down)} down, ${fmtB(I.data_up)} up)</span></span>
    <span class="k">Busiest hour</span><span class="v">${I.peak_hour ? `${esc(I.peak_hour)}:00 · ${fmtB(I.peak_hour_bytes)}` : "–"}</span>
    <span class="k">Peak download rate</span><span class="v">${I.peak_down_mbps == null ? "–" : I.peak_down_mbps.toFixed(1) + " Mb/s"} <span class="sub">99th percentile of 30 s samples</span></span>
    <span class="k">Speed tests</span><span class="v">${I.speedtests}${I.speedtests ? ` · median ↓ ${I.speed_down_p50.toFixed(1)} / ↑ ${I.speed_up_p50.toFixed(1)} Mb/s` : ""}</span>
    <span class="k">Devices online at peak</span><span class="v">${I.devices_peak ?? "–"}</span>
    <span class="k">Router load, median</span><span class="v">${I.router_load_p50 == null ? "–" : I.router_load_p50.toFixed(1)}</span>
    <span class="k">Cell changes · 5G drops</span><span class="v">${I.cell_changes} · ${I.nr_drops_total}</span>
    <span class="k">Brief interruptions (&lt; 60 s)</span><span class="v">${I.brief_interruptions}</span></div>`);
  put("audSecTraffic", trafficPanel(R));
  put("audSecStab", stabilityPanel(R));
  const rg = $("#audRegen");
  if (rg) rg.onclick = async () => {
    rg.disabled = true; rg.classList.add("spin");
    try { R = await api("/api/audit/regenerate", {method: "POST", body: JSON.stringify({week: R.week})}); render(); loadWeeks(); NC.toast("Audit recalculated"); }
    catch (e) { NC.toast("Couldn't recalculate: " + e.message, {tone: "error"}); rg.disabled = false; rg.classList.remove("spin"); }
  };
}

function renderWeeks() {
  const sel = $("#audWeek");
  sel.innerHTML = W.weeks.map(w => `<option value="${esc(w.week)}">${esc(w.week)} · ${esc(w.label)}${w.complete ? "" : " (this week)"}</option>`).join("");
  if (week) sel.value = week;
  $("#audHist").innerHTML = W.weeks.length ? `<table><thead><tr><th>Week</th><th>Dates</th><th class="num">Score</th><th>Grade</th><th>SLA</th><th></th></tr></thead><tbody>${
    W.weeks.map(w => { const [c, l] = slaTxt(w.sla_met);
      return `<tr><td>${esc(w.week)}</td><td>${esc(w.label)}</td><td class="num">${w.score == null ? "–" : Math.round(w.score)}</td>
        <td><span class="aud-grade ${esc(w.grade || "")}" style="font-size:15px">${esc(w.grade || "–")}</span></td>
        <td>${w.complete ? (w.saved ? pill(c).replace(STATUS[c] || c, l) : '<span class="sub">not generated yet</span>') : '<span class="sub">in progress</span>'}</td>
        <td><button type="button" data-audweek="${esc(w.week)}">View</button></td></tr>`; }).join("")}</tbody></table>
    <p class="sub" style="margin:8px 0 0">Each finished week is generated and saved automatically early on Monday (with a notification), so its report stays the same afterwards.</p>`
    : `<p class="sub">No measurements yet.</p>`;
  renderTrend();
  document.querySelectorAll("[data-audweek]").forEach(b => b.onclick = () => { week = b.dataset.audweek; $("#audWeek").value = week; loadReport(); location.hash = "audit"; });  // the report opens on its first tab
}

// the score of every judged week as bars, oldest to newest, coloured by grade
function renderTrend() {
  const el = $("#audTrend"); if (!el) return;
  const ws = W.weeks.filter(w => w.score != null).slice().reverse();
  el.ncRows = ws;
  $("#audTrendMeta").textContent = ws.length ? `${ws.length} week${ws.length === 1 ? "" : "s"}` : "";
  if (!ws.length) { el.innerHTML = `<p class="sub">Scores appear once a week has enough data.</p>`; return; }
  const col = g => g === "A" || g === "B" ? "var(--good)" : g === "C" || g === "D" ? "var(--warning)" : "var(--critical)";
  const avg = ws.reduce((a, w) => a + w.score, 0) / ws.length, best = ws.reduce((a, w) => w.score > a.score ? w : a), worst = ws.reduce((a, w) => w.score < a.score ? w : a);
  const met = ws.filter(w => w.sla_met === true).length, judged = ws.filter(w => w.sla_met != null).length;
  const stat = (k, v, s) => `<div class="tile"><div class="sub">${k}</div><div class="big">${v}</div><div class="sub">${s}</div></div>`;
  el.innerHTML = `<div class="tiles" style="margin-bottom:14px">${stat("Average score", Math.round(avg), "across these weeks")}${stat("Best week", Math.round(best.score), esc(best.week))}${stat("Weakest week", Math.round(worst.score), esc(worst.week))}${stat("SLA met", `${met}<small style="font-size:14px;color:var(--muted);font-weight:500"> of ${judged}</small>`, "weeks")}</div>
    <div class="week-bars" role="img" aria-label="Score of each week">${ws.map(w => `<a href="#audit" data-audweek="${esc(w.week)}" style="--c:${col(w.grade)}" data-tip="${esc(`<b>${esc(w.week)}</b><br>${esc(w.label)}<br>score ${Math.round(w.score)} · grade ${esc(w.grade || "–")}`)}">
      <i style="height:${Math.max(3, w.score)}%"></i><b>${Math.round(w.score)}</b><span>${esc(w.week.replace(/^\d+-/, ""))}</span></a>`).join("")}</div>`;
}

function renderTargets() {
  const box = $("#audTargets");
  const ks = W.kpis.filter(k => k.weight || k.key === "coverage");
  box.innerHTML = `<div class="aud-tgt"><div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap"><b>SLA &amp; QoS targets</b>
      <span class="sub">Met = at or better than the target; close = between the target and the warning limit; missed = worse than both.
      New targets apply to this week and to weeks not saved yet.</span></div>
    <div class="table-wrap"><table><thead><tr><th>KPI</th><th class="num">Target</th><th class="num">Warning limit</th><th class="num">Weight</th><th></th></tr></thead><tbody>${
      ks.map(k => { const t = W.targets[k.key];
        return `<tr><td>${esc(k.label)}${k.sla ? '<span class="sla-tag">SLA</span>' : ""}</td>
          <td class="num">${k.better === "high" ? "≥" : "≤"} <input type="number" step="any" data-tk="${k.key}" data-f="target" value="${t.target}" aria-label="${esc(k.label)} target"> <span class="sub">${esc(k.unit)}</span></td>
          <td class="num"><input type="number" step="any" data-tk="${k.key}" data-f="warn" value="${t.warn}" aria-label="${esc(k.label)} warning limit"></td>
          <td class="num">${k.weight || "not scored"}</td>
          <td class="sub">default ${k.default_target} / ${k.default_warn}</td></tr>`; }).join("")}</tbody></table></div>
    <div style="display:flex;gap:8px;flex-wrap:wrap"><button type="button" class="primary" id="audTSave">Save targets</button>
      <button type="button" id="audTReset">Reset to defaults</button></div></div>`;
  const send = async body => {
    try { const r = await api("/api/audit/targets", {method: "POST", body: JSON.stringify(body)}); W.targets = r.targets; renderTargets();
      NC.toast("Targets saved"); loadReport(); }
    catch (e) { NC.toast("Couldn't save targets: " + e.message, {tone: "error"}); }
  };
  $("#audTSave").onclick = () => {
    const t = {};
    box.querySelectorAll("[data-tk]").forEach(i => { (t[i.dataset.tk] ||= {})[i.dataset.f] = +i.value; });
    send({targets: t});
  };
  $("#audTReset").onclick = () => send({reset: true});
}

async function loadWeeks() {
  try { W = await api("/api/audit/weeks"); renderWeeks(); if (!$("#audTargets").hidden) renderTargets(); } catch {}
}
async function loadReport() {
  try {
    R = await api("/api/audit/report" + (week ? `?week=${encodeURIComponent(week)}` : ""));
    week = R.week; render();
  } catch (e) { $("#audBody").innerHTML = `<p class="err">Couldn't build the audit: ${esc(e.message)}</p>`; }
  clearTimeout(loadReport.t);
  if (R && !R.complete) loadReport.t = setTimeout(() => { if (!$('.module[data-mod="audit"]').hidden) loadReport(); }, 300000);
}
async function open() {
  if (loaded) return loadReport();
  loaded = true;
  await loadWeeks();
  await loadReport();
}

$("#audWeek").onchange = e => { week = e.target.value; loadReport(); };
$("#audTargetsBtn").onclick = e => {
  const box = $("#audTargets"), show = box.hidden;
  box.hidden = !show; e.target.setAttribute("aria-expanded", String(show));
  if (show && W) renderTargets();
};
addEventListener("nc:show", e => { if (e.detail === "audit") open(); });
if (/^#audit(\/|$)/.test(location.hash)) open();
})();
