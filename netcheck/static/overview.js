// NetCheck overview: one card per module with its headline numbers, a banner for what needs attention,
// and the nav badges. Reads what the other modules publish on NC (index.html, insights.js, reliability.js,
// mobile.js, app.js) plus /api/summary for the live 30-s latency sample.
(() => {
const D = NC.data;
let audit = null;  // latest saved weekly audit (loadAudit)
const fmtV = v => v == null ? "–" : (Math.round(v * 10) / 10).toString();
const pct = p => p == null ? "–" : (p >= 99.95 && p < 100 ? p.toFixed(2) : p.toFixed(1)) + "%";
const durTxt = s => s == null ? "–" : s < 90 ? `${Math.round(s)} s` : fmtDur(s);
const ms = v => v == null ? "–" : Math.round(v);
const plural = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;
const KIND_DOT = {down: "critical", wifi: "serious", degraded: "warning"};
const CAT_DOT = {outage: "critical", degraded: "warning", quota: "warning", new_device: "", usage_spike: "serious", behavior: "serious", device_watch: "good", audit: ""};
const LOADING = NC.skel(3);
const num = (label, value, unit, sub, cls = "") =>
  `<div class="ov-num"><div class="sub">${label}</div><div class="big ${cls}">${value}${unit ? `<small> ${unit}</small>` : ""}</div>${sub ? `<div class="sub">${sub}</div>` : ""}</div>`;
const loginLink = `<a href="#connection">Log in to the router</a>`;

function routerState() {
  const R = D.live?.router; if (!R) return null;
  return R.logged_in ? "in" : R.state === "reconnecting" ? "reconnecting" : "out";
}

function banner() {
  const cur = D.reliability?.current, rs = routerState(), el = $("#ovBanner");
  const row = (dot, title, text, action, cls = "") =>
    `<div class="banner ${cls}"><span class="dot ${dot}"></span><div><div class="t">${title}</div><div class="sub">${text}</div></div>${action}</div>`;
  let h = "";
  if (cur) h += row(KIND_DOT[cur.kind] || "critical", esc(cur.label),
    `For ${durTxt(cur.duration_s)} so far, since ${new Date(cur.start * 1000).toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"})}.`,
    `<a class="btnlink" href="#reliability">Outage log</a>`, cur.kind === "degraded" ? "warn" : "crit");
  if (rs === "out") h += row("warning", "Not logged in to the router",
    "Per-device data use, the 4G/5G signal and router stats are paused until NetCheck logs in.",
    `<a class="btnlink primary" href="#connection">Log in</a>`, "warn");
  else if (rs === "reconnecting") h += row("warning", "Reconnecting to the router",
    "Using the saved login. Per-device data use and the 4G/5G signal resume once it's back.",
    `<a class="btnlink" href="#connection">Router</a>`, "warn");
  el.innerHTML = h; el.hidden = !h;
}

function net() {
  const t = D.test, q = D.summary?.quality, el = $("#ovNet"), testing = D.testing || D.live?.testing;
  const fresh = q && Date.now() / 1000 - q.at < 180;  // the 30-s background sample, if recent
  const inet = t?.internet?.[0] || {}, gw = t?.gateway || {};
  if (!t?.gateway && !fresh) {
    el.innerHTML = `<p class="sub">${testing ? "Running the first connection check…" : "No connection check yet."}</p>
      <div class="ov-foot"><span></span><button data-ov="test" class="primary" ${testing ? "disabled" : ""}>Run check</button></div>`;
    return;
  }
  const rtt = fresh ? q.rtt : inet.avg, rttGw = fresh ? q.rtt_gw : gw.avg, loss = fresh ? q.loss : inet.loss_pct;
  const src = fresh ? "the latest 30-s background sample" : "the last full connection check";
  // what adds latency right now, from the latency drivers model (SHAP, last 10 minutes)
  const lagNow = (D.insights?.latency?.drivers?.now?.parts || []).filter(p => p.ms >= 2).slice(0, 2);
  const why = XAI.checkText(t?.verdict?.checks);  // the checks that set the verdict (conn._checks)
  el.innerHTML = (t?.verdict ? `<div class="verdict" style="${why ? "margin-bottom:6px" : ""}"><span class="dot ${t.verdict.level}"></span><span>${esc(t.verdict.text)}</span>${t.at ? `<span class="sub" style="margin-left:auto;font-weight:400;font-size:11px;white-space:nowrap">check ${ago(t.at)}</span>` : ""}</div>` : "") +
    (why ? `<div class="xline" style="margin:0 0 12px">Why: ${why}. <a href="#connection" data-tip="Every check with its limits is under “Why this verdict?” on the Connection page">See all checks</a></div>` : "") +
    `<div class="ov-nums">${num((fresh ? "Ping now" : "Internet ping") + XAI.info(`Median of 4 pings to 1.1.1.1, from ${src}.`), rtt == null ? "no reply" : ms(rtt), rtt == null ? "" : "ms")}
      ${num("Wi-Fi hop" + XAI.info(`A ping from this PC to the router, from ${src}. High values point at Wi-Fi, not the mobile network.`), rttGw == null ? "–" : ms(rttGw), rttGw == null ? "" : "ms")}
      ${num("Packet loss" + XAI.info(`Share of the pings to 1.1.1.1 that got no reply, from ${src}.`), loss == null ? "–" : Math.round(loss), "%")}</div>` +
    (lagNow.length ? `<div class="xline" style="margin:-2px 0 8px">Lag now: ${lagNow.map(p => `${esc(p.f.toLowerCase())} +${Math.round(p.ms)} ms`).join(" · ")} <span class="xgroup">${XAI.tag()}
      <a href="#insights" data-tip="“What's behind your lag” on the Insights page">why?</a></span></div>` : "") +
    `<div class="ov-foot"><span class="sub">${testing ? "checking…" : fresh ? "live 30-s sample" : t?.at ? `full check ${ago(t.at)}` : ""}${t?.public?.isp ? ` · ${esc(t.public.isp)}` : ""}</span>
      <button data-ov="test" ${testing ? "disabled" : ""} class="${testing ? "spin" : ""}">Run check</button></div>`;
}

function sig() {
  const R = D.radio, r = R?.now, st = R?.stats || {}, el = $("#ovSig");
  if (!R) { el.innerHTML = LOADING; return; }
  if (!r) {
    el.innerHTML = `<p class="sub">${routerState() === "in" ? (R.error ? `Couldn't read the radio status: ${esc(R.error)}` : "Waiting for the first reading…")
      : `${loginLink} to see the 4G/5G signal.`}</p>`;
    return;
  }
  const leg = (label, l) => { const g = l?.grades?.sinr, tip = XAI.gradeTip(R.scale, "sinr", "dB", g);
    return num(label, l ? fmtV(l.sinr) : "–", l ? "dB" : "", l ? `SINR · <span class="g-${g || ""}" data-tip="${esc(tip)}">${g || "–"}</span>` : "not connected", `g-${g || ""}`); };
  el.innerHTML = `<div class="chips"><span class="chip"><span class="dot ${r.endc ? "good" : "warning"}"></span>${r.endc ? "5G paired with 4G" : "4G only right now"}</span>
      ${D.placing ? `<span class="chip"><span class="dot good"></span>placement mode on</span>` : ""}</div>
    <div class="ov-nums">${leg("4G anchor", r.lte)}${leg("5G leg", r.nr)}</div>
    <div class="ov-foot"><span class="sub">${st.readings ? `Last 24 h: 5G paired ${st.paired_pct}% · ${plural(st.drops, "drop")}` : `updated ${ago(r.at)}`}</span>
      <button data-ov="place">${D.placing ? "Open placement mode" : "Placement mode"}</button></div>`;
}

function up() {
  const R = D.reliability, el = $("#ovUp");
  if (!R) { el.innerHTML = LOADING; return; }
  const U = R.uptime || {}, d = U["24h"] || {}, cur = R.current, last = (R.incidents || []).find(i => !i.ongoing);
  el.innerHTML = (cur ? `<div class="verdict"><span class="dot ${KIND_DOT[cur.kind] || "critical"}"></span><span>${esc(cur.label)} now, for ${durTxt(cur.duration_s)}</span></div>` : "") +
    `<div class="ov-nums">${num("Uptime, 24 h" + XAI.info("Share of the watched time when the internet wasn't down. Time NetCheck wasn't running, and time this PC was off the Wi-Fi, don't count."),
        pct(d.pct), "", d.pct == null ? "not enough data yet" : `${plural(d.outages, "outage")} · down ${durTxt(d.down_s)}`)}
      ${num("7 days", pct(U["7d"]?.pct), "", "", "mid")}${num("30 days", pct(U["30d"]?.pct), "", "", "mid")}</div>
    <div class="ov-foot"><span class="sub">${last ? `Last problem: ${esc(last.label)} ${ago(last.start)}, lasted ${durTxt(last.duration_s)}` : "No outages recorded in the last 30 days."}</span></div>` +
    (audit ? `<div class="sub" style="margin-top:6px"><a href="#audit">Last week's audit: grade ${esc(audit.grade)} (${Math.round(audit.score)}/100), ${audit.sla_met ? "SLA met" : "SLA not met"} →</a></div>` : "");
}
// the latest saved weekly audit, for one line on the Uptime card (refreshed hourly)
async function loadAudit() {
  try { audit = (await api("/api/audit/weeks")).weeks.find(w => w.saved && w.score != null) || null; up(); } catch {}
  setTimeout(loadAudit, 3600e3);
}
loadAudit();

function usage() {
  const L = D.live, I = D.insights, el = $("#ovData");
  if (!L) { el.innerHTML = LOADING; return; }
  const wu = L.wan_usage, mo = I?.month, fc = I?.forecast || {};
  if (!wu && !mo) { el.innerHTML = `<p class="sub">${routerState() === "in" ? "Waiting for the first router reading…" : `${loginLink} to track how much data the network uses.`}</p>`; return; }
  const today = wu ? (wu.today_down || 0) + (wu.today_up || 0) : fc.today_so_far;
  let h = `<div class="ov-nums">${num("Today, whole network" + XAI.info("The router's internet byte counters since midnight, as NetCheck recorded them. The day's forecast adds the forecast for the remaining hours."),
      fmtB(today), "", fc.today_predicted ? `forecast for the day: ${fmtB(fc.today_predicted)}` : wu ? `↓ ${fmtB(wu.today_down || 0)} · ↑ ${fmtB(wu.today_up || 0)}` : "")}
    ${mo ? num("This billing period" + XAI.info(`Data NetCheck measured since ${esc(mo.period_start || "the billing day")}. Projected = used + the forecast's daily rate × ${mo.days_left ?? "the"} days left.`),
      fmtB(mo.used), "", mo.projected ? `projected ${fmtB(mo.projected)} by ${esc(mo.period_end)}` : "") : ""}</div>`;
  if (mo?.quota_gb) {
    const left = Math.max(mo.quota_left || 0, 0), frac = mo.used / Math.max(mo.used + left, 1);
    const col = frac >= .95 ? "var(--critical)" : frac >= .8 ? "var(--warning)" : "var(--down)";
    h += `<div class="qbar" data-tip="${Math.round(100 * frac)}% of your ${esc(mo.quota_gb)} GB plan used"><i style="width:${Math.min(100, 100 * frac)}%;background:${col}"></i></div>
      <div class="sub">${fmtB(left)} left of ${esc(mo.quota_gb)} GB${mo.quota_date ? ` · runs out ${esc(mo.quota_date)} at this pace` : ""}</div>`;
  } else if (I) h += `<div class="sub"><a href="#insights">Set your data plan</a> to see how long it lasts.</div>`;
  const fx = fc.explain;  // what the forecast rests on: SHAP importance, or the fallback formula
  if (fx?.importance) h += `<div class="xline" style="margin-top:8px">Forecast driven mostly by ${XAI.shareText(fx.importance, 2)} ${XAI.tag()}</div>`;
  else if (fx?.method === "formula") h += `<div class="xline" style="margin-top:8px">Forecast is an average for now: the model trains after 48 h of history (${fx.measured_hours} h so far).</div>`;
  el.innerHTML = h;
}

function devs() {
  const V = D.devices, el = $("#ovDev");
  if (!V) { el.innerHTML = LOADING; return; }
  const all = V.devices || [], on = all.filter(d => d.online).length;
  const top = all.map(d => ({d, dn: d.usage?.today_down || 0, up: d.usage?.today_up || 0})).map(x => ({...x, b: x.dn + x.up}))
    .filter(x => x.b > 0).sort((a, b) => b.b - a.b).slice(0, 4);
  const mx = top[0]?.b || 1;
  el.innerHTML = `<div class="ov-nums">${num("Online now" + XAI.info("Devices that answered the last network scan (ARP and ping), or that have internet connections in the router's table right now. Sleeping phones can miss a scan."),
      on, `of ${all.length}`, `scanned ${ago(V.scan_at)}`)}</div>` +
    (top.length ? `<div class="sub" style="margin:0 0 4px">Most data today</div>` + top.map(x => `<div class="ov-row" data-tip="${esc(`<b>${esc(devName(x.d))}</b> today<br>↓ ${fmtB(x.dn)}<br>↑ ${fmtB(x.up)}`)}">
        <span class="nm">${esc(devName(x.d))}</span>${NC.bar(x.dn, x.up, mx)}
        <span class="num">${fmtB(x.b)}</span></div>`).join("")
      : `<p class="sub" style="margin:0">${V.router_logged_in ? "No per-device usage recorded today yet." : `Per-device data use needs the router login.`}</p>`);
}

function opt() {
  const O = D.optimize, el = $("#ovOpt");
  if (!O?.findings) {
    el.innerHTML = `<p class="sub" style="margin:0">Not analyzed yet. Analyze checks the mobile link, DNS, Windows and Wi-Fi settings and the router, then offers one-click fixes you can undo.</p>
      <div class="ov-foot"><span></span><button data-ov="analyze" class="primary">Analyze</button></div>`;
    return;
  }
  const rank = {serious: 0, warning: 1};
  const todo = O.findings.filter(f => f.status in rank).sort((a, b) => rank[a.status] - rank[b.status]);
  el.innerHTML = `<div class="ov-nums">${num("To improve" + XAI.info("Findings rated “Problem” or “Can improve” in the last Analyze run. Each one on the Optimize page lists the measurements behind it."),
      todo.length, "", `of ${plural(O.findings.length, "check")} · ${ago(O.at)}`)}</div>` +
    (todo.length ? `<ul class="anoms">${todo.slice(0, 4).map(f => `<li><span class="dot ${f.status === "serious" ? "critical" : "warning"}"></span><div>${esc(f.title)}</div></li>`).join("")}</ul>
      ${todo.length > 4 ? `<p class="sub" style="margin:6px 0 0">+ ${todo.length - 4} more</p>` : ""}`
      : `<p class="sub" style="margin:0">Everything it checked looks good.</p>`);
}

function alerts() {
  const al = D.reliability?.alerts, el = $("#ovAlerts");
  if (!al) { el.innerHTML = LOADING; return; }
  el.innerHTML = al.length ? `<ul class="alerts">${al.slice(0, 5).map(a => `<li><span class="dot ${CAT_DOT[a.category] ?? ""}"></span>
      <div><b>${esc(a.title)}</b> <span class="sub">${esc(ago(a.ts))}</span><div class="sub">${esc(a.body)}</div></div></li>`).join("")}</ul>`
    : `<p class="sub" style="margin:0">No alerts yet. Internet outages, data-plan warnings and new devices show up here.</p>`;
}

function badges() {
  const rs = routerState(), lvl = D.test?.verdict?.level;
  if (rs === "out") NC.badge("connection", "", "warning", "Not logged in to the router");
  else NC.badge("connection", "", lvl && lvl !== "good" ? lvl : "", D.test?.verdict?.text);

  const r = D.radio?.now, grades = r ? [r.lte?.grades?.sinr, r.nr?.grades?.sinr] : [];
  if (D.placing) NC.badge("mobile", "live", "accent", "Placement mode is on");
  else NC.badge("mobile", "", grades.includes("poor") ? "critical" : grades.includes("fair") ? "warning" : "",
    grades.includes("poor") ? "SINR is poor on at least one leg" : grades.includes("fair") ? "SINR is fair" : "");

  const dv = D.devices?.devices;
  NC.badge("devices", dv ? String(dv.filter(d => d.online).length) : "", "", "Devices online");

  const cur = D.reliability?.current;
  NC.badge("reliability", cur ? "down" : "", cur ? KIND_DOT[cur.kind] || "critical" : "", cur?.label);

  const f = D.optimize?.findings || [], todo = f.filter(x => x.status === "serious" || x.status === "warning").length;
  NC.badge("optimize", todo ? String(todo) : "", todo ? (f.some(x => x.status === "serious") ? "serious" : "warning") : "", "Things to improve");

  const lan = D.app?.lan;
  NC.badge("settings", "", lan?.enabled && !lan.firewall ? "warning" : "", "Phone view's firewall rule is missing");
}

function render() {
  for (const f of [banner, net, sig, up, usage, devs, opt, alerts, badges]) { try { f(); } catch (e) { console.error(e); } }
  $("#ovMeta").textContent = D.live ? `updated ${new Date().toLocaleTimeString([], {hour: "2-digit", minute: "2-digit", second: "2-digit"})}` : "";
}

let pending = null;
NC.on(() => { if (!pending) pending = setTimeout(() => { pending = null; render(); }, 60); });

// whole card opens its module; buttons inside do their own thing (mouse + keyboard Enter/Space)
document.querySelectorAll(".ov[data-go]").forEach(c => {
  c.addEventListener("click", e => {
    if (!e.target.closest("button, a, input, select, details, .xinfo")) location.hash = c.dataset.go;
  });
  c.addEventListener("keydown", e => {
    if (e.target !== c) return;
    if (e.key === "Enter") { e.preventDefault(); location.hash = c.dataset.go; }
    else if (e.key === " ") { e.preventDefault(); }
  });
  c.addEventListener("keyup", e => {
    if (e.target === c && e.key === " ") { location.hash = c.dataset.go; }
  });
});
$("#modOverview").addEventListener("click", e => {
  const b = e.target.closest("[data-ov]"); if (!b) return;
  if (b.dataset.ov === "test") { runTest(); }
  else if (b.dataset.ov === "place") { location.hash = "mobile"; if (!D.placing) $("#btnPlace").click(); }
  else if (b.dataset.ov === "analyze") { location.hash = "optimize"; $("#btnOpt").click(); }
});

async function loadSummary() { try { NC.publish("summary", await api("/api/summary")); } catch {} }
render(); loadSummary(); setInterval(loadSummary, 15000);
})();
