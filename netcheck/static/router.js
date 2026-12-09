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
    el.innerHTML = `<p class="sub">Log in to the router on the <a href="#connection/router">Router login</a> tab to see its health.</p>`;
    return;
  }
  const [dot, word] = LV[H.level] || ["", "–"];
  const boot = O.boot_ts ? `since ${when(O.boot_ts)}` : "";
  const F = H.factors || [], cnt = lv => F.filter(f => f.level === lv).length;
  const sum = !F.length ? "" : cnt("good") === F.length ? `All ${F.length} checks look good`
    : `${cnt("good")} of ${F.length} checks good` + (cnt("fair") ? ` · ${cnt("fair")} fair` : "") + (cnt("poor") ? ` · ${cnt("poor")} poor` : "");
    const split = l => { const m = /^(.*?)\s*\((.*)\)$/.exec(l); return m ? [m[1], m[2]] : [l, ""]; };
  const valHtml = v => { const m = /^(.*?)\s*(\(.*\)|of .*|\(usual.*\)|of the limit)$/.exec(v); return m ? `${esc(m[1])} <small>${esc(m[2])}</small>` : esc(v); };
  el.innerHTML = `<div class="rt-top">
      <div class="rt-score" data-level="${esc(H.level || "")}" data-tip="Average of the factors on the right: good counts 100, fair 60, poor 20. Overall it's poor if any factor is poor, and fair with two fair factors or a score under 85.">
        ${NC.ring(H.score, H.level)}
        <span class="rt-pill"><i></i>${word}</span>
        <div class="rt-sum sub">${esc(sum)}</div>
        <div class="rt-meta sub">
          <span>Up for <b style="color:var(--text)">${S.uptime_s != null ? esc(fmtDur(S.uptime_s)) : "–"}</b> ${esc(boot)}</span>
          <span>${esc(S.model || "")}${S.firmware ? " · " + esc(S.firmware) : ""}</span>
        </div>
      </div>
      <ul class="rt-factors">${F.map(f => { const [name, qual] = split(f.label), lv = LV[f.level] ? f.level : "";
        return `<li data-level="${lv}" data-tip="${esc(`<b>${esc(f.label)}</b><br>${esc(f.why)}<br>Limits: ${esc(f.rule)}`)}">
          <div class="hd"><span class="lb">${esc(name)}${qual ? `<small>${esc(qual)}</small>` : ""}</span><span class="st">${lv ? LV[lv][1] : ""}</span></div>
          <div class="val">${valHtml(f.value)}</div>
          ${NC.gauge({level: f.level, pos: f.pos})}
        </li>`; }).join("")}</ul>
    </div>`;
  $("#rtMeta").textContent = O.storage?.ts ? `storage checked ${ago(O.storage.ts)}` : "";
  NC.publish("router_health", O);
  NC.badge("router", "", H.level === "poor" ? "serious" : H.level === "fair" ? "warning" : "", H.level && H.level !== "good" ? `Router health: ${H.level}` : "");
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

// ---------- ad & malware blocking (the router's adblock package, set up by NetCheck: dnsblock.py) ----------
let DB = null, dnsBusy = false;
const fmtN = n => n >= 1e6 ? `${(n / 1e6).toFixed(1)} million` : n >= 1000 ? `${Math.round(n / 1000).toLocaleString()},000` : String(n);
function renderDns() {
  const el = $("#rtDns"); if (!el) return;
  if (!DB) return;
  if (!DB.installed) { el.innerHTML = `<p class="sub">The router doesn't have the adblock package, so it can't block domains.</p>`; return; }
  const on = DB.enabled && DB.sources.length, paused = DB.paused_until, C = DB.check, L = DB.list || {};
  const preset = DB.preset || "standard";
  const state = paused ? ["warning", `Paused until ${new Date(paused * 1000).toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"})}`]
    : on ? (C && !C.working ? ["warning", "On, but the test didn't pass"] : ["good", "On"]) : ["", "Off"];
  $("#rtDnsMeta").textContent = on && L.updated ? `lists updated ${ago(L.updated)}${DB.cron ? " · refreshed daily at 04:30" : ""}` : "";
  const tests = C ? `<div class="dns-tests">${C.samples.map(s => `<span class="tag" data-tip="${esc(`${esc(s.name)}: ${s.rcode === 3 ? "blocked (no such domain)" : s.addrs.length ? esc(s.addrs[0]) : "no answer"}${s.ms != null ? ` · ${s.ms} ms` : ""}`)}">
      ${s.ok ? "✓" : "✗"} ${esc(s.name)} ${s.expect === "blocked" ? "blocked" : "works"}</span>`).join("")}</div>
      <p class="sub" style="margin:6px 0 0">Tested ${esc(ago(C.at))} by asking the router's DNS from this PC: ${C.blocked}/${C.of} ad domains blocked, ${C.resolving}/${C.of_ok} normal sites working.</p>` : "";
  el.innerHTML = `<div class="dns-state"><span class="dot ${state[0]}"></span><span class="big">${esc(state[1])}</span>
      ${on && L.domains_est ? `<span class="sub" data-tip="Estimated from the size of the router's list file (${esc(fmtB(L.bytes))}); the router doesn't let NetCheck count the lines.">about ${esc(fmtN(Math.round(L.domains_est / 1000) * 1000))} domains blocked</span>` : ""}
      ${on ? `<span class="sub">${esc((DB.presets[preset] || {}).label || "")}</span>` : ""}</div>
    ${tests}
    <div class="dns-actions">
      <label class="sub">Lists <select id="dnsPreset">${Object.entries(DB.presets).map(([k, p]) => `<option value="${esc(k)}" ${k === preset ? "selected" : ""}>${esc(p.label)}</option>`).join("")}</select></label>
      <label class="sub" data-tip="Sends DNS lookups from devices that use another server (for example 8.8.8.8) to the router, so they're filtered too. It doesn't catch encrypted DNS."><input type="checkbox" id="dnsForce" ${DB.forcedns ? "checked" : ""}> Force router DNS</label>
      ${on || paused ? `<button type="button" id="dnsApply">Apply</button>
        ${paused ? `<button type="button" class="primary" id="dnsResume">Resume now</button>` : `<button type="button" id="dnsPause30">Pause 30 min</button><button type="button" id="dnsPause120">Pause 2 h</button>`}
        <button type="button" id="dnsRefresh">Update lists now</button>
        <button type="button" class="danger" id="dnsOff">Turn off</button>`
      : `<button type="button" class="primary" id="dnsOn">Turn on</button>`}
    </div>
    <p class="sub" style="margin:8px 0 0">${esc((DB.presets[$("#dnsPreset")?.value || preset] || {}).about || "")}</p>
    <p class="note">Works for every device that uses the router for DNS, even while this PC is off. Devices with encrypted DNS
      (Android Private DNS, Chrome or iPhone secure DNS, iCloud Private Relay) get around it. If a site or app breaks, pause blocking:
      this router doesn't let NetCheck edit the allowlist.</p>`;
  const send = async (body, msg, confirmOpts) => {
    if (dnsBusy) return;
    if (confirmOpts && !(await NC.confirm(confirmOpts))) return;
    dnsBusy = true; el.querySelectorAll("button, select, input").forEach(b => b.disabled = true);
    try { const r = await api("/api/dnsblock", {method: "POST", body: JSON.stringify(body)}); NC.toast(r.note || msg, {tone: "info"});
      setTimeout(() => loadDns(true), body.action === "on" || body.action === "refresh" ? 70000 : 8000); }
    catch (e) { NC.toast("The router didn't accept the change: " + e.message, {tone: "error"}); }
    dnsBusy = false; loadDns(false);
  };
  const preset_ = () => $("#dnsPreset").value, force = () => $("#dnsForce").checked;
  $("#dnsPreset").onchange = () => renderDns();
  if ($("#dnsOn")) $("#dnsOn").onclick = () => send({action: "on", preset: preset_(), forcedns: force()}, "Blocking is starting", {
    title: "Turn on ad & malware blocking?", sub: "Every device on your Wi-Fi",
    body: "The router downloads the block lists (about a minute) and then refuses to look up ad, tracker and malware domains for every device. Some sites or apps may break; you can pause or turn it off here at any time.",
    okLabel: "Turn on"});
  if ($("#dnsApply")) $("#dnsApply").onclick = () => send({action: "on", preset: preset_(), forcedns: force()}, "Settings applied");
  if ($("#dnsOff")) $("#dnsOff").onclick = () => send({action: "off"}, "Blocking is off", {title: "Turn off ad & malware blocking?",
    body: "Every device can reach ad, tracker and malware domains again. The daily list update is removed too.", okLabel: "Turn off", tone: "danger"});
  if ($("#dnsPause30")) $("#dnsPause30").onclick = () => send({action: "pause", minutes: 30}, "Paused for 30 minutes");
  if ($("#dnsPause120")) $("#dnsPause120").onclick = () => send({action: "pause", minutes: 120}, "Paused for 2 hours");
  if ($("#dnsResume")) $("#dnsResume").onclick = () => send({action: "on", preset: preset_(), forcedns: force()}, "Blocking is back on");
  if ($("#dnsRefresh")) $("#dnsRefresh").onclick = () => send({action: "refresh"}, "Updating the lists");
}
async function loadDns(check) {
  try { DB = await api(`/api/dnsblock${check ? "?check=1" : ""}`); renderDns(); }
  catch (e) { $("#rtDns").innerHTML = `<p class="sub">${esc(e.message)}</p>`; }
}
$("#rtDnsTest").onclick = async e => { e.target.disabled = true; await loadDns(true); e.target.disabled = false; };

async function load() {
  if (!DB) loadDns(true);
  try { O = await api("/api/router/overview"); renderHealth(); renderRadios(); } catch (e) { $("#rtHealth").innerHTML = `<p class="err">Couldn't read the router: ${esc(e.message)}</p>`; }
  try { F = await api("/api/router/health/full?days=30"); renderTrends(); } catch {}
  clearTimeout(load.t);
  if (!$('.module[data-mod="router"]').hidden) load.t = setTimeout(load, 15000);
}
addEventListener("nc:show", e => { if (e.detail === "router") load(); });
if (/^#router(\/|$)/.test(location.hash)) load();
NC.onWidth(document.querySelectorAll('.module[data-mod="router"] > [data-v]'), renderTrends);
// a light background refresh so the sidebar badge stays current without opening the page
setTimeout(async function bg() { if ($('.module[data-mod="router"]').hidden) { try { O = await api("/api/router/overview"); renderHealth(); } catch {} }
  setTimeout(bg, 300000); }, 8000);
})();
