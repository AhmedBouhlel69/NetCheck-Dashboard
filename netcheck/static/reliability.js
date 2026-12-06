// NetCheck reliability: uptime, outage log, speed-test history, notifications, router responsiveness.
// Uses helpers from index.html ($, esc, api, fmtB, fmtDur, ago) and timeChart from insights.js.
(() => {
const pad2 = n => String(n).padStart(2, "0");
const when = ts => { const d = new Date(ts * 1000), same = d.toDateString() === new Date().toDateString();
  return (same ? "today " : d.toLocaleDateString(undefined, {weekday: "short", day: "numeric", month: "short"}) + " ") +
    d.toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"}); };
const durTxt = s => s == null ? "–" : s < 90 ? `${Math.round(s)} s` : fmtDur(s);
const KIND = {down: ["critical", "Internet down"], wifi: ["serious", "PC lost the router"], degraded: ["warning", "Bad connection"]};
// why an incident got its kind: the detector's rules (history.py sample/_track)
const KIND_WHY = {down: "Why “Internet down”: the router answered, but 1.1.1.1, 8.8.8.8 and an HTTPS check all failed.",
  wifi: "Why “PC lost the router”: neither the router nor the internet answered this PC, so the Wi-Fi link (or the router itself) was the problem, not the mobile network.",
  degraded: "Why “Bad connection”: 3 samples in a row (about 90 s) had 50% or more packet loss or latency of 400 ms or more."};
const CAT_DOT = {outage: "critical", degraded: "warning", quota: "warning", new_device: "", usage_spike: "serious", behavior: "serious", device_watch: "good", audit: ""};
let R = null, H = null, notifyMsg = "";
const radioTag = r => r ? `<span class="tag" style="${r.endc ? "" : "background:color-mix(in srgb, var(--warning) 25%, var(--surface-2))"}">${r.endc ? "5G" : "4G only"}</span>` : "";
const radioTip = r => r ? `<br>Link at the time: ${r.endc ? "5G paired" : "4G only"}${r.lte_sinr != null ? `, 4G SINR ${r.lte_sinr} dB` : ""}${r.endc && r.nr_sinr != null ? `, 5G SINR ${r.nr_sinr} dB` : ""}` : "";

function render() {
  if (!R) return;
  const U = R.uptime || {}, cur = R.current;
  $("#relMeta").textContent = cur ? "outage in progress" : `${(U["30d"] || {}).outages ?? 0} outages in 30 days`;
  $("#relNow").innerHTML = cur ? `<div class="verdict"><span class="dot ${KIND[cur.kind]?.[0] || "critical"}"></span>
    <span>${esc(cur.label)}, for ${durTxt(cur.duration_s)} so far (since ${new Date(cur.start * 1000).toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"})})
      <span class="xline" style="display:block;font-weight:400">${esc(KIND_WHY[cur.kind] || "")}</span></span></div>` : "";

  const tile = (k, label) => { const u = U[k] || {}, p = u.pct;
    const val = p == null ? "–" : (p >= 99.95 && p < 100 ? p.toFixed(2) : p.toFixed(1)) + "%";
    const sub = p == null ? "not enough data yet" : `${u.outages} outage${u.outages === 1 ? "" : "s"} · down ${durTxt(u.down_s)}`;
    return `<div class="tile" data-tip="Uptime = time the internet wasn't down ÷ time watched<br>Watched for ${esc(fmtDur(u.observed_s))}, down for ${esc(durTxt(u.down_s))}${u.degraded_s ? `<br>Bad-connection time: ${esc(durTxt(u.degraded_s))} (counts as up)` : ""}<br>Time NetCheck wasn't running, and time this PC was off the Wi-Fi, don't count">
      <div class="sub">Internet uptime, ${label}</div><div class="big">${val}</div><div class="sub">${sub}</div></div>`; };
  $("#relTiles").innerHTML = tile("24h", "24 h") + tile("7d", "7 days") + tile("30d", "30 days");

  // outage log
  const inc = R.incidents || [];
  $("#relInc").innerHTML = inc.length ? `<table><thead><tr><th>When</th><th>What</th><th class="num">Lasted</th><th class="num">Worst</th></tr></thead><tbody>` +
    inc.slice(0, 10).map(i => { const [c, l] = KIND[i.kind] || ["", i.kind];
      return `<tr data-tip="${esc(`<b>${esc(i.label)}</b>` + radioTip(i.radio) + (KIND_WHY[i.kind] ? `<br>${KIND_WHY[i.kind]}` : ""))}"><td>${esc(when(i.start))}</td><td><span class="dot ${c}" style="display:inline-block;margin-right:6px"></span>${esc(l)}${i.ongoing ? ' <span class="tag">now</span>' : ""} ${radioTag(i.radio)}</td>
        <td class="num">${durTxt(i.duration_s)}</td><td class="num">${i.worst_rtt == null ? "–" : i.worst_rtt >= 2000 ? "no reply" : Math.round(i.worst_rtt) + " ms"}${i.max_loss ? `<div class="sub">${Math.round(i.max_loss)}% loss</div>` : ""}</td></tr>`; }).join("") +
    `</tbody></table>${inc.length > 10 ? `<p class="sub">+ ${inc.length - 10} more in the CSV export</p>` : ""}`
    : `<p class="sub" style="margin:8px 0">No outages recorded in the last 30 days.</p>`;
  $("#relInc").innerHTML += `<p class="note" style="margin-top:10px">“Internet down” is counted only when 1.1.1.1, 8.8.8.8 and an HTTPS check all fail while the router still answers.
    “Bad connection” means 90 s or more of ≥50% packet loss or latency over 400 ms.</p>`;

  // speed tests
  const sp = R.speeds || [], mx = Math.max(1, ...sp.map(s => s.down_mbps || 0));
  const f1 = v => v == null ? "–" : Number(v).toFixed(1);
  $("#relSpeed").innerHTML = sp.length ? sp.slice(0, 8).map(s => `<div class="spd-row" data-tip="<b>${esc(when(s.at))}</b><br>↓ ${f1(s.down_mbps)} Mb/s · ↑ ${f1(s.up_mbps)} Mb/s<br>idle ping ${s.rtt == null ? "–" : Math.round(s.rtt) + " ms"}<br>used ${esc(fmtB(s.bytes))}${s.auto ? "<br>scheduled test" : ""}${radioTip(s.radio)}">
      <span>${esc(when(s.at))}${s.auto ? ' <span class="tag">auto</span>' : ""} ${radioTag(s.radio)}</span>
      ${NC.bar(s.down_mbps || 0, 0, mx)}
      <span class="num"><span class="rate-d">↓</span><b>${f1(s.down_mbps)}</b> <span class="sub">Mb/s</span></span>
      <span class="num"><span class="rate-u">↑</span>${f1(s.up_mbps)} <span class="sub">Mb/s</span></span>
      <span class="num sub spd-bytes">${fmtB(s.bytes)}</span></div>`).join("")
    : `<p class="sub" style="margin:8px 0">No speed tests yet. Results are kept from now on (Speed test on the <a href="#connection">Connection</a> page).</p>`;
  const A = R.auto_speed || {hours: 0, mb: 10};
  if (!document.activeElement || !["asHours", "asMb"].includes(document.activeElement.id)) {
    const perMonth = A.hours > 0 ? (24 / A.hours) * A.mb * 1e6 * 30 : 0;
    $("#relAuto").innerHTML = `<div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;font-size:13px">Scheduled test
      <select id="asHours">${[[0, "off"], [3, "every 3 h"], [6, "every 6 h"], [12, "every 12 h"], [24, "once a day"]].map(([v, l]) => `<option value="${v}" ${+A.hours === v ? "selected" : ""}>${l}</option>`).join("")}</select>
      <select id="asMb" ${A.hours > 0 ? "" : "disabled"}>${[5, 10, 25].map(v => `<option value="${v}" ${A.mb === v ? "selected" : ""}>${v} MB each</option>`).join("")}</select>
      <span class="sub">${A.hours > 0 ? `≈ ${fmtB(perMonth)} of mobile data per month` : "uses mobile data, so it's off by default"}</span></div>
      ${A.hours > 0 ? `<p class="sub" style="margin:6px 0 0">Small tests under-read fast 5G speeds. Use them to spot slow times of day, not as exact numbers. Skipped during outages and when the data plan is 90% used.</p>` : ""}`;
    const save = async () => {
      try {
        await api("/api/autospeed", {method: "POST", body: JSON.stringify({hours: +$("#asHours").value, mb: +$("#asMb").value})});
        NC.toast(+$("#asHours").value ? "Scheduled speed test updated" : "Scheduled speed test turned off");
        load();
      } catch (err) { NC.toast("Couldn't save setting: " + err.message, {tone: "error"}); load(); }
    };
    $("#asHours").onchange = save; $("#asMb").onchange = save;
  }

  // notifications (+ automatic recovery); don't redraw while a dropdown is open
  if (document.activeElement?.id === "arMin") return renderAlerts();
  const AR = R.auto_recover || {minutes: 0};
  $("#relNotify").innerHTML = `<div class="toggles">${(R.notify || []).map(n => `<label><input type="checkbox" data-notify="${esc(n.id)}" ${n.on ? "checked" : ""}>${esc(n.label)}</label>
      ${n.rule ? `<div class="sub rule">Fires ${esc(n.rule.charAt(0).toLowerCase() + n.rule.slice(1))}</div>` : ""}`).join("")}</div>
    <div style="display:flex;gap:10px;align-items:center;margin-top:12px;flex-wrap:wrap"><button type="button" id="btnNotifyTest">Send a test notification</button><span class="sub" id="notifyMsg">${esc(notifyMsg)}</span></div>
    <p class="sub" style="margin:6px 0 0">Notifications come while NetCheck is running, even with this page closed.</p>
    <div class="recover-box">
      <h3><span class="dot ${AR.minutes > 0 ? "warning" : ""}" style="box-shadow:none"></span>Automatic router recovery</h3>
      <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;font-size:13px">Restart the router when the internet has been down for
        <select id="arMin">${[[0, "never (off)"], [5, "5 min"], [10, "10 min"], [15, "15 min"], [30, "30 min"]].map(([v, l]) => `<option value="${v}" ${+AR.minutes === v ? "selected" : ""}>${l}</option>`).join("")}</select></div>
      <p class="sub" style="margin:6px 0 0">Only when the router still answers but the mobile network doesn't (“Internet down”). At most once every 2 hours.
        Everyone loses internet for about 2 minutes while it restarts.${AR.last ? ` Last automatic restart: ${esc(when(AR.last))}.` : ""}</p>
    </div>`;
  $("#arMin").onchange = async e => {
    try {
      await api("/api/autorecover", {method: "POST", body: JSON.stringify({minutes: +e.target.value})});
      NC.toast(+e.target.value ? `Auto-recovery set to ${e.target.value} min` : "Automatic recovery turned off");
      load();
    } catch (err) { NC.toast("Couldn't save recovery setting: " + err.message, {tone: "error"}); load(); }
  };
  document.querySelectorAll("[data-notify]").forEach(cb => cb.onchange = async () => {
    try {
      await api("/api/notify/settings", {method: "POST", body: JSON.stringify({id: cb.dataset.notify, on: cb.checked})});
      NC.toast("Notification preference saved");
      load();
    } catch (err) { cb.checked = !cb.checked; NC.toast("Couldn't save setting: " + err.message, {tone: "error"}); }
  });
  $("#btnNotifyTest").onclick = async e => { const b = e.target; b.disabled = true; b.classList.add("spin");
    try { await api("/api/notify/test", {method: "POST"}); notifyMsg = "Sent — check Windows notifications."; NC.toast("Test notification sent"); }
    catch (err) { notifyMsg = err.message; NC.toast("Notification failed: " + err.message, {tone: "error"}); }
    b.disabled = false; b.classList.remove("spin"); $("#notifyMsg").textContent = notifyMsg; };

  renderAlerts();
}

function renderAlerts() {
  const al = R.alerts || [];
  $("#relAlerts").innerHTML = al.length ? `<ul class="alerts">${al.map(a => `<li><span class="dot ${CAT_DOT[a.category] ?? ""}"></span><div><b>${esc(a.title)}</b> <span class="sub">${esc(ago(a.ts))}</span>
      <div>${esc(a.body)}</div>${a.error ? `<div class="err">Windows notification failed: ${esc(a.error)}</div>` : !a.toast ? '<div class="sub">logged only (notification off for this type)</div>' : ""}</div></li>`).join("")}</ul>`
    : `<p class="sub" style="margin:8px 0">No alerts yet.</p>`;
}

function renderHealth() {
  const el = $("#rhChart"); if (!H || !el || !window.timeChart) return;
  const now = Math.floor(Date.now() / 1000 / 300) * 300, by = new Map((H.series || []).map(b => [b.t, b]));
  const xs = [], rows = [];
  for (let t = now - 287 * 300; t <= now; t += 300) { xs.push(new Date(t * 1000)); rows.push(by.get(t) || null); }
  const markers = rows.map((r, i) => r && r.fail ? {t: xs[i], tip: `<b>${pad2(xs[i].getHours())}:${pad2(xs[i].getMinutes())}</b><br>${r.fail} failed read${r.fail > 1 ? "s" : ""}`} : null).filter(Boolean);
  $("#rhLegend").innerHTML = `<span class="legend"><span><i style="background:var(--down)"></i>Slowest connection-table read</span><span><i style="background:var(--critical)"></i>Failed reads</span></span>`;
  timeChart(el, {
    x: xs, step: 300e3, height: 170, label: "Router response time over the last 24 hours",
    series: [{type: "line", color: "var(--down)", values: rows.map(r => r && r.ms != null ? r.ms : null)}],
    markers, yFmt: v => v >= 1000 ? `${(v / 1000).toFixed(1)} s` : `${Math.round(v)} ms`, xFmt: t => `${pad2(t.getHours())}:${pad2(t.getMinutes())}`,
    tip: i => { const r = rows[i], t = xs[i]; return `<b>${pad2(t.getHours())}:${pad2(t.getMinutes())}</b>` + (r ? `<br>Slowest read: ${r.ms == null ? "–" : Math.round(r.ms) + " ms"}<br>Reads ok / failed: ${r.ok} / ${r.fail}<br>Polling every ${Math.round(r.interval || 5)} s` +
      (r.load != null ? `<br>Router load: ${r.load}` : "") + (r.conns != null ? `<br>Connections: ${r.conns}${r.conn_max ? ` / ${r.conn_max}` : ""}` : "") : "<br>no data"); },
    empty: "Fills in while NetCheck is logged in to the router.",
  });
  const recent = (H.series || []).slice(-12), fails = recent.reduce((a, b) => a + b.fail, 0);
  $("#rhMeta").textContent = (H.series || []).length ? `Last hour: ${fails ? `${fails} failed reads` : "no failed reads"}. ` +
    `NetCheck slows its per-device polling (up to every 60 s) when the router answers slowly, and speeds back up when it recovers.` +
    (H.relogins ? ` Router session renewed automatically ${H.relogins}× since NetCheck started.` : "") : "";
}

// ---------- stability: router restarts, PC crashes and sleep, NetCheck crashes, and every gap labelled ----------
const hrs = s => s >= 3600 ? `${(s / 3600).toFixed(s >= 36000 ? 0 : 1)} h` : `${Math.round(s / 60)} min`;
const GAP_DOT = {pc_crash: "critical", netcheck_crash: "critical", pc_off: "", pc_sleep: "", netcheck_stopped: "", not_running: "", unknown: "warning"};
function renderStab(S) {
  const el = $("#relStab"); if (!el) return;
  const C = S.counts, G = S.gap_seconds || {};
  const chip = (label, val, sub, tone = "") => `<div class="tile"><div class="sub">${label}</div><div class="big" style="font-size:19px;${tone ? `color:var(--${tone})` : ""}">${val}</div><div class="sub">${sub}</div></div>`;
  const notRec = Object.entries(G).sort((a, b) => b[1] - a[1]);
  const LBL = {pc_crash: "PC froze or crashed", pc_off: "PC off", pc_sleep: "PC asleep", netcheck_stopped: "NetCheck closed",
    netcheck_crash: "NetCheck stopped unexpectedly", not_running: "NetCheck not running", unknown: "unknown"};
  const items = [
    ...(S.events || []).filter(e => e.source === "router" && e.kind === "reboot").map(e => ({ts: e.ts, dot: (e.data.cause || "").startsWith("unexpected") ? "serious" : "", text: `<b>Router restarted.</b> ${esc(e.detail)}`})),
    ...(S.pc_crashes || []).map(c => ({ts: c.ts, dot: "critical", text: `<b>This PC ${c.bugcheck ? "crashed (blue screen)" : "froze, crashed or lost power"}.</b> ${esc(c.why || "")}`})),
    ...(S.events || []).filter(e => e.source === "netcheck").map(e => ({ts: e.ts, dot: "critical", text: `<b>NetCheck stopped unexpectedly.</b> ${esc(e.detail)}`})),
  ].sort((a, b) => b.ts - a.ts);
  el.innerHTML = `<div class="stab-chips">
      ${chip("Router restarts", C.router_reboots, `${C.router_requested} requested · ${C.router_unexpected} on its own`, C.router_unexpected ? "serious" : "")}
      ${chip("PC crashes", C.pc_crashes, C.pc_bluescreens ? `${C.pc_bluescreens} with a blue screen` : "freezes or power loss", C.pc_crashes ? "critical" : "")}
      ${chip("NetCheck crashes", C.netcheck_crashes, "tracked from now on", C.netcheck_crashes ? "critical" : "")}
      ${chip("Not recorded", hrs(notRec.reduce((a, [, v]) => a + v, 0)), notRec.slice(0, 2).map(([k, v]) => `${LBL[k] || k} ${hrs(v)}`).join(" · ") || "nothing missing")}
    </div>
    ${items.length ? `<ul class="stab-list">${items.slice(0, 10).map(i => `<li><span class="dot ${i.dot}"></span><div>${i.text} <span class="sub">${esc(when(i.ts))}</span></div></li>`).join("")}</ul>`
      : `<p class="sub">No crashes or router restarts in the last 30 days.</p>`}
    ${(S.gaps || []).length ? `<details class="stab-gaps"><summary>Every gap in the history, explained (${S.gaps.length})</summary>
      <table style="margin-top:8px"><thead><tr><th>From</th><th class="num">Lasted</th><th>Why</th></tr></thead><tbody>${S.gaps.slice(0, 30).map(g =>
        `<tr><td>${esc(when(g.start))}</td><td class="num">${hrs(g.duration_s)}</td><td><span class="dot ${GAP_DOT[g.label] ?? ""}" style="display:inline-block;margin-right:6px"></span>${esc(g.text)}</td></tr>`).join("")}</tbody></table></details>` : ""}
    <p class="note">PC events come from the Windows event log (sleep, shutdown, unexpected shutdown with its blue-screen code). Router restarts come from its uptime,
      read every minute; NetCheck crashes are written to <code>data/crash.log</code>.</p>`;
}
async function loadStab() {
  try { renderStab(await api("/api/stability?days=30")); } catch (e) { $("#relStab").innerHTML = `<p class="sub">Couldn't read stability: ${esc(e.message)}</p>`; }
  clearTimeout(loadStab.t); loadStab.t = setTimeout(loadStab, 300000);
}
loadStab();

async function load() {
  try {
    R = await api("/api/reliability"); render(); NC.publish("reliability", R);
    const c = R.current;
    NC.setStatus("incident", !c ? null : c.kind === "degraded" ? {level: "warning", text: "Bad connection"}
      : {level: "critical", text: c.kind === "wifi" ? "PC lost the router" : "Internet down"});
  } catch (e) { $("#relMeta").textContent = "couldn't load: " + e.message; }
  try { H = await api("/api/router/health"); renderHealth(); } catch {}
  clearTimeout(load.t); load.t = setTimeout(load, R && R.current ? 10000 : 30000);
}
let lastW = 0, rt;
new ResizeObserver(([e]) => { const w = Math.round(e.contentRect.width); if (w === lastW) return; lastW = w;
  clearTimeout(rt); rt = setTimeout(renderHealth, 120); }).observe($("#relCard"));
load();
})();
