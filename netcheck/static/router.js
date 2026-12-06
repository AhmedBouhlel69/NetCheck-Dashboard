// NetCheck router page: health score with its reasons, radios, 30-day memory / load / response charts, restarts.
// Data: /api/router/overview (views.py) and /api/router/health/full. Uses $, esc, api, fmtB, fmtDur, fmtRate and timeChart.
(() => {
const LV = {good: ["good", "Good"], fair: ["warning", "Fair"], poor: ["critical", "Poor"]};
const pad2 = n => String(n).padStart(2, "0");
const day = t => t.toLocaleDateString(undefined, {day: "numeric", month: "short"});
const when = ts => new Date(ts * 1000).toLocaleString([], {weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit"});
const WIFI_IC = `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M2.5 9a14 14 0 0 1 19 0M5.5 12.5a9.5 9.5 0 0 1 13 0M8.6 16a5 5 0 0 1 6.8 0"/><path d="M12 19.5h.01"/></svg>`;
let O = null, F = null, loaded = false;

function renderHealth() {
  const H = O.health || {}, S = O.system || {}, el = $("#rtHealth");
  if (!O.logged_in && !S.uptime_s) {
    el.innerHTML = `<p class="sub">Log in to the router on the <a href="#connection">Connection</a> page to see its health.</p>`;
    return;
  }
  const [dot, word] = LV[H.level] || ["", "–"];
  const boot = O.boot_ts ? `since ${when(O.boot_ts)}` : "";
  el.innerHTML = `<div class="rt-top">
      <div class="rt-score" data-tip="Average of the factors on the right: good counts 100, fair 60, poor 20. Overall it's poor if any factor is poor, and fair with two fair factors or a score under 85.">
        <div class="sub">Health score</div>
        <div class="big">${H.score ?? "–"}<span class="sub" style="font-size:15px;font-weight:500">/100</span></div>
        <div><span class="dot ${dot}" style="display:inline-block;margin-right:7px"></span><b>${word}</b></div>
        <div class="sub">Up for ${S.uptime_s != null ? esc(fmtDur(S.uptime_s)) : "–"} ${esc(boot)}</div>
        <div class="sub">${esc(S.model || "")}${S.firmware ? " · " + esc(S.firmware) : ""}</div>
      </div>
      <ul class="rt-factors">${(H.factors || []).map(f => `<li data-tip="${esc(`<b>${esc(f.label)}</b><br>${esc(f.why)}<br>Limits: ${esc(f.rule)}`)}">
          <span class="dot ${(LV[f.level] || [""])[0]}"></span><span>${esc(f.label)}<span class="sub" style="display:block;font-size:11.5px">${esc(f.rule)}</span></span>
          <span class="val">${esc(f.value)}</span></li>`).join("")}</ul>
    </div>`;
  $("#rtMeta").textContent = O.storage?.ts ? `storage checked ${ago(O.storage.ts)}` : "";
  NC.publish("router_health", O);
  const b = document.querySelector('[data-badge="router"]');
  if (b) { b.hidden = !(H.level === "fair" || H.level === "poor"); b.className = `nb dot-only ${H.level === "poor" ? "serious" : "warning"}`; b.textContent = ""; }
}

function renderRadios() {
  const R = O.radios || [];
  $("#rtRadioMeta").textContent = R.length ? "from the router's Wi-Fi settings and each radio's traffic counters" : "";
  $("#rtRadios").innerHTML = R.length ? `<div class="rt-radios">${R.map(r => `<div class="rt-radio">
      <div class="hd">${WIFI_IC}<span class="band">${esc(r.band || r.radio)}</span>
        <span class="sub">${esc(r.standard || "")}${r.enabled ? "" : " · off"}</span>
        <span class="sub" style="margin-left:auto">channel ${r.auto_channel ? "auto" : esc(r.channel)}</span></div>
      <div><span class="sub" style="margin-right:8px">Width</span><span class="wpills" aria-label="Channel width ${r.width_mhz || "unknown"} MHz">${r.widths.map(w =>
        `<span class="${w === r.width_mhz ? "on" : ""}">${w}</span>`).join("")}<span style="border:0">MHz</span></span></div>
      ${r.networks.map(n => `<div class="rt-net"><span>${esc(n.ssid || n.ifname)}${n.guest ? ' <span class="tag">guest</span>' : ""}${n.enabled ? "" : ' <span class="tag">off</span>'}</span>
        <span class="sub">${n.enabled && n.down_bps != null ? `<span class="rate-d">↓</span>${esc(fmtRate(n.down_bps))} <span class="rate-u">↑</span>${esc(fmtRate(n.up_bps))}` : n.enabled ? "measuring…" : ""}</span></div>`).join("")}
    </div>`).join("")}</div>
    <p class="note">This router's Wi-Fi driver doesn't report which band each device is on, or the channel it picked in <i>auto</i> mode,
      so the cards show the settings and each band's live traffic instead. 160 MHz on 5 GHz is fastest close by; 40 MHz on 2.4 GHz is crowded in busy areas.</p>`
    : `<p class="sub">${O.logged_in ? "Reading the Wi-Fi settings…" : "Log in to the router to see its radios."}</p>`;
}

function renderTrends() {
  if (!F || !window.timeChart) return;
  // a full 15-minute grid, so lines break where nothing was recorded (PC off or asleep) instead of bridging the gap
  const got = new Map((F.series || []).map(b => [b.t, b]));
  const ts = [...got.keys()].sort((a, b) => a - b), S = [];
  if (ts.length) for (let t = ts[0], end = Math.floor(Date.now() / 900e3) * 900; t <= end; t += 900) S.push(got.get(t) || {t, fail: 0});
  const xs = S.map(b => new Date(b.t * 1000));
  const reboots = (O?.reboots || []).map(e => ({t: new Date(e.ts * 1000), tip: `<b>Restart · ${esc(when(e.ts))}</b><br>${esc(e.detail)}`}));
  const markers = reboots.filter(m => xs.length && m.t >= xs[0]);
  const base = {x: xs, step: 900e3, height: 160, markers, xFmt: t => day(t), empty: "Fills in while NetCheck is logged in to the router (memory history started on 6 Dec)."};
  const memMB = S.map(b => b.mem_avail != null ? b.mem_avail / 2 ** 20 : null);
  timeChart($("#rtMem"), {...base, label: "Router free memory over 30 days", series: [{type: "line", color: "var(--down)", values: memMB}],
    yFmt: v => `${Math.round(v)} MB`, tip: i => `<b>${esc(day(xs[i]))} ${pad2(xs[i].getHours())}:${pad2(xs[i].getMinutes())}</b><br>Lowest free memory: ${memMB[i] == null ? "–" : Math.round(memMB[i]) + " MB"}`,
    empty: memMB.some(v => v != null) ? base.empty : "Memory is recorded from now on; the chart fills in over the coming days."});
  if (!memMB.some(v => v != null)) $("#rtMem").innerHTML = `<p class="sub empty">Memory is recorded from 6 Dec on; the chart fills in over the coming days.</p>`;
  const load = S.map(b => b.load);
  timeChart($("#rtLoad"), {...base, label: "Router load over 30 days", series: [{type: "line", color: "var(--down)", values: load}],
    yFmt: v => v.toFixed(0), tip: i => `<b>${esc(day(xs[i]))} ${pad2(xs[i].getHours())}:${pad2(xs[i].getMinutes())}</b><br>Highest load: ${load[i] == null ? "–" : load[i].toFixed(1)}`});
  const ms = S.map(b => b.ms);
  timeChart($("#rtMs"), {...base, label: "Router response time over 30 days", series: [{type: "line", color: "var(--down)", values: ms}],
    yFmt: v => v >= 1000 ? `${(v / 1000).toFixed(1)} s` : `${Math.round(v)} ms`,
    tip: i => `<b>${esc(day(xs[i]))} ${pad2(xs[i].getHours())}:${pad2(xs[i].getMinutes())}</b><br>Slowest read: ${ms[i] == null ? "–" : Math.round(ms[i]) + " ms"}${S[i].fail ? `<br>${S[i].fail} failed` : ""}`});
  const rb = O?.reboots || [];
  $("#rtReboots").innerHTML = rb.length ? `<table><thead><tr><th>When</th><th>Why</th></tr></thead><tbody>${rb.map(e => {
      const own = (e.data?.cause || "").startsWith("unexpected");
      return `<tr><td style="white-space:nowrap">${esc(when(e.ts))}</td><td><span class="dot ${own ? "serious" : ""}" style="display:inline-block;margin-right:6px"></span>${esc(e.detail)}</td></tr>`; }).join("")}</tbody></table>`
    : `<p class="sub">No restarts recorded in the last 30 days. Restarts are detected from the router's uptime, read every minute.</p>`;
}

async function load() {
  try { O = await api("/api/router/overview"); renderHealth(); renderRadios(); } catch (e) { $("#rtHealth").innerHTML = `<p class="err">Couldn't read the router: ${esc(e.message)}</p>`; }
  try { F = await api("/api/router/health/full?days=30"); renderTrends(); } catch {}
  clearTimeout(load.t);
  if (!$('.module[data-mod="router"]').hidden) load.t = setTimeout(load, 15000);
}
addEventListener("nc:show", e => { if (e.detail === "router") load(); });
if (location.hash === "#router") load();
let lastW = 0, rt;
new ResizeObserver(([e]) => { const w = Math.round(e.contentRect.width); if (w === lastW) return; lastW = w;
  clearTimeout(rt); rt = setTimeout(renderTrends, 120); }).observe($("#rtTrendCard"));
// a light background refresh so the sidebar badge stays current without opening the page
setTimeout(async function bg() { if ($('.module[data-mod="router"]').hidden) { try { O = await api("/api/router/overview"); renderHealth(); } catch {} }
  setTimeout(bg, 300000); }, 8000);
})();
