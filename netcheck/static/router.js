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
const pick = {preset: null, extras: null, refresh: null};   // what the page has selected but not applied yet; survives redraws
const fmtN = n => n >= 1e6 ? `${(n / 1e6).toFixed(1)} million` : n >= 1000 ? `${Math.round(n / 1000).toLocaleString()},000` : String(n);
const EXTRA_HINT = {fakenews: "Sites known for fabricated news.", gambling: "Betting and casino sites.",
  porn: "Adult sites.", social: "Facebook, Instagram, X, TikTok, Snapchat, Reddit and similar. Their apps stop loading too."};
function renderDns() {
  const el = $("#rtDns"); if (!el) return;
  if (!DB) return;
  if (!DB.installed) { el.innerHTML = `<p class="sub">The router doesn't have the adblock package, so it can't block domains.</p>`; return; }
  const on = DB.enabled && DB.sources.length, paused = DB.paused_until, C = DB.check, L = DB.list || {}, M = DB.mem || {}, G = DB.guard, LA = DB.last_apply;
  const live = DB.preset === "custom" ? "custom" : DB.presets[DB.preset] ? DB.preset : "standard";
  const pk = pick.preset || live, P = DB.presets[pk] || {};
  const extras = pick.extras || DB.extras || [], refresh = pick.refresh || (pk !== live ? P.refresh : DB.refresh) || P.refresh || "daily";
  const state = paused ? ["warning", `Paused until ${new Date(paused * 1000).toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"})}`]
    : on ? (C && !C.working ? ["warning", "On, but the test didn't pass"] : ["good", "On"]) : ["", "Off"];
  $("#rtDnsMeta").textContent = on && L.updated ? `lists updated ${ago(L.updated)}${DB.refresh ? ` · refreshed ${DB.refresh === "weekly" ? "weekly on Sunday" : "daily"} at 04:30` : ""}` : "";
  const liveLabel = live === "custom" ? "Custom lists" : (DB.presets[live] || {}).label || "";
  const tests = C ? `<div class="dns-tests">${C.samples.map(s => `<span class="tag" data-tip="${esc(`${esc(s.name)}: ${s.rcode === 3 ? "blocked (no such domain)" : s.addrs.length ? esc(s.addrs[0]) : "no answer"}${s.ms != null ? ` · ${s.ms} ms` : ""}`)}">
      ${s.ok ? "✓" : "✗"} ${esc(s.name)} ${s.expect === "blocked" ? "blocked" : "works"}</span>`).join("")}</div>
      <p class="sub" style="margin:6px 0 0">Tested ${esc(ago(C.at))} by asking the router's DNS from this PC: ${C.blocked}/${C.of} ad domains blocked, ${C.resolving}/${C.of_ok} normal sites working.</p>` : "";
  const guard = G ? `<p class="note" role="status">Checking the new lists (started ${esc(ago(G.started))}). NetCheck goes back to the previous setting by itself if DNS stops working,
      everyday sites get blocked or the router runs short of memory.</p>` : "";
  const applied = !G && LA && LA.at ? `<p class="sub" style="margin:6px 0 0">${esc((DB.presets[LA.preset] || {}).label || LA.preset)}${LA.extras && LA.extras.length ? ` + ${esc(LA.extras.map(e => (DB.extras_all[e] || e).toLowerCase()).join(", "))}` : ""}
      loaded ${esc(ago(LA.at))}: about ${esc(fmtN(Math.round(LA.domains_est / 1000) * 1000))} domains, ${esc(fmtB(LA.list_bytes))} on the router, ${LA.mem_avail_mb} of its ${LA.mem_total_mb} MB of memory left${LA.lookup_ms != null ? `, ${LA.lookup_ms} ms per new lookup` : ""}.</p>` : "";
  el.innerHTML = `<div class="dns-state"><span class="dot ${state[0]}"></span><span class="big">${esc(state[1])}</span>
      ${on && L.domains_est ? `<span class="sub" data-tip="Estimated from the size of the router's list file (${esc(fmtB(L.bytes))}); the router doesn't let NetCheck count the lines.">about ${esc(fmtN(Math.round(L.domains_est / 1000) * 1000))} domains blocked</span>` : ""}
      ${on ? `<span class="sub">${esc(liveLabel)}${DB.extras && DB.extras.length ? ` + ${esc(DB.extras.map(e => (DB.extras_all[e] || e).toLowerCase()).join(", "))}` : ""}</span>` : ""}
      ${on && C && C.lookup_ms != null ? `<span class="sub" data-tip="Whenever a device asks for a name the router doesn't remember, the router first checks it against the block list, and a longer list takes longer (about 8 ms for every 100,000 names). Names it already knows are answered in about 2 ms.">+${C.lookup_ms} ms per new lookup</span>` : ""}
      ${M.total_mb ? `<span class="sub" data-tip="The block list is loaded into the router's memory. Bigger sets use more, and when memory runs short the router starts swapping to storage, which is slow.">router memory ${M.avail_mb} MB free of ${M.total_mb} MB${M.swap_mb ? `, ${M.swap_mb} MB swapped` : ""}</span>` : ""}</div>
    ${guard}${tests}${applied}
    <div class="dns-actions">
      <label class="sub">Lists <select id="dnsPreset">${live === "custom" ? `<option value="custom" ${pk === "custom" ? "selected" : ""} disabled>Custom (set outside NetCheck)</option>` : ""}${Object.entries(DB.presets).map(([k, p]) => `<option value="${esc(k)}" ${k === pk ? "selected" : ""}>${esc(p.label)}</option>`).join("")}</select></label>
      <label class="sub" data-tip="Each update downloads every list again over the router's mobile connection. The bigger sets download more.">Update <select id="dnsRefreshSel"><option value="daily" ${refresh === "daily" ? "selected" : ""}>daily</option><option value="weekly" ${refresh === "weekly" ? "selected" : ""}>weekly</option></select></label>
      <label class="sub" data-tip="Sends DNS lookups from devices that use another server (for example 8.8.8.8) to the router, so they're filtered too. It doesn't catch encrypted DNS."><input type="checkbox" id="dnsForce" ${DB.forcedns ? "checked" : ""}> Force router DNS</label>
      ${on || paused ? `<button type="button" id="dnsApply">Apply</button>
        ${paused ? `<button type="button" class="primary" id="dnsResume">Resume now</button>` : `<button type="button" id="dnsPause30">Pause 30 min</button><button type="button" id="dnsPause120">Pause 2 h</button>`}
        <button type="button" id="dnsRefresh">Update lists now</button>
        <button type="button" class="danger" id="dnsOff">Turn off</button>`
      : `<button type="button" class="primary" id="dnsOn">Turn on</button>`}
    </div>
    <div class="dns-extras" role="group" aria-label="Also block"><span class="sub">Also block</span>${Object.entries(DB.extras_all || {}).map(([k, label]) =>
      `<label data-tip="${esc(EXTRA_HINT[k] || "")}"><input type="checkbox" data-extra="${esc(k)}" ${extras.includes(k) ? "checked" : ""}> ${esc(label)}</label>`).join("")}</div>
    <p class="sub" style="margin:8px 0 0">${esc(P.about || "")}${P.names ? ` About ${esc(fmtN(P.names))} names: every new website lookup waits roughly ${P.delay_ms} ms while the router checks them.` : ""}${P.download_mb ? ` Each update downloads up to ${P.download_mb} MB.` : ""}</p>
    <p class="note">Works for every device that uses the router for DNS, even while this PC is off. Devices with encrypted DNS
      (Android Private DNS, Chrome or iPhone secure DNS, iCloud Private Relay) get around it. The bigger the set, the more sites and apps it breaks, and
      this router doesn't let NetCheck edit an allowlist: if something breaks, pause blocking or choose a smaller set.</p>`;
  const send = async (body, msg, confirmOpts) => {
    if (dnsBusy) return;
    if (confirmOpts && !(await NC.confirm(confirmOpts))) return;
    dnsBusy = true; el.querySelectorAll("button, select, input").forEach(b => b.disabled = true);
    try { const r = await api("/api/dnsblock", {method: "POST", body: JSON.stringify(body)}); NC.toast(r.note || msg, {tone: "info"});
      pick.preset = pick.extras = pick.refresh = null;
      setTimeout(() => loadDns(true), body.action === "on" || body.action === "refresh" ? 70000 : 8000); }
    catch (e) { NC.toast("The router didn't accept the change: " + e.message, {tone: "error"}); }
    dnsBusy = false; loadDns(false);
  };
  const preset_ = () => $("#dnsPreset").value, force = () => $("#dnsForce").checked, refresh_ = () => $("#dnsRefreshSel").value;
  const extras_ = () => [...el.querySelectorAll("[data-extra]:checked")].map(i => i.dataset.extra);
  const onBody = () => ({action: "on", preset: preset_(), forcedns: force(), extras: extras_(), refresh: refresh_()});
  const bigger = () => {  // asked before anything that blocks a lot more than before
    const pr = DB.presets[preset_()] || {}, ex = extras_();
    if (preset_() !== "maximum" && !ex.length) return null;
    const names = ex.map(e => (DB.extras_all[e] || e).toLowerCase());
    return {title: `Block ${preset_() === "maximum" ? "the widest set" : "more"}?`, sub: "Every device on your Wi-Fi",
      body: `${preset_() === "maximum" ? `The router downloads up to ${pr.download_mb} MB of lists (${refresh_() === "weekly" ? "weekly" : "daily"} after that), holds about ${fmtN(pr.names)} names in memory and waits roughly ${pr.delay_ms} ms on every new website lookup while it checks them. ` : ""}${names.length ? `This also blocks ${names.join(", ")} for everyone. ` : ""}
        More sites and apps will break, and this router can't allowlist them. NetCheck checks the result and goes back by itself if DNS stops working or memory runs low; you can also pause or choose a smaller set here.`,
      okLabel: "Turn it on"};
  };
  $("#dnsPreset").onchange = () => { pick.preset = preset_(); pick.refresh = null; pick.extras = extras_(); renderDns(); };
  $("#dnsRefreshSel").onchange = () => { pick.preset = preset_(); pick.extras = extras_(); pick.refresh = refresh_(); renderDns(); };
  el.querySelectorAll("[data-extra]").forEach(i => i.onchange = () => { pick.preset = preset_(); pick.refresh = refresh_(); pick.extras = extras_(); });
  if ($("#dnsOn")) $("#dnsOn").onclick = () => send(onBody(), "Blocking is starting", bigger() || {
    title: "Turn on ad & malware blocking?", sub: "Every device on your Wi-Fi",
    body: "The router downloads the block lists (about a minute) and then refuses to look up ad, tracker and malware domains for every device. Some sites or apps may break; you can pause or turn it off here at any time.",
    okLabel: "Turn on"});
  if ($("#dnsApply")) $("#dnsApply").onclick = () => send(onBody(), "Settings applied", bigger());
  if ($("#dnsOff")) $("#dnsOff").onclick = () => send({action: "off"}, "Blocking is off", {title: "Turn off ad & malware blocking?",
    body: "Every device can reach ad, tracker and malware domains again. The scheduled list update is removed too.", okLabel: "Turn off", tone: "danger"});
  if ($("#dnsPause30")) $("#dnsPause30").onclick = () => send({action: "pause", minutes: 30}, "Paused for 30 minutes");
  if ($("#dnsPause120")) $("#dnsPause120").onclick = () => send({action: "pause", minutes: 120}, "Paused for 2 hours");
  if ($("#dnsResume")) $("#dnsResume").onclick = () => send(onBody(), "Blocking is back on");
  if ($("#dnsRefresh")) $("#dnsRefresh").onclick = () => send({action: "refresh"}, "Updating the lists");
}
async function loadDns(check) {
  try { DB = await api(`/api/dnsblock${check ? "?check=1" : ""}`); renderDns(); }
  catch (e) { $("#rtDns").innerHTML = `<p class="sub">${esc(e.message)}</p>`; }
}
$("#rtDnsTest").onclick = async e => { e.target.disabled = true; await loadDns(true); e.target.disabled = false; };

// ---------- what the lists block, how often it worked, devices that go around it ----------
let BK = null, bkAt = 0;
const KINDS = {plain: "plain DNS (port 53)", tls: "DNS over TLS (port 853)", doh: "DNS over HTTPS"};
function bkTile(label, val, sub, g, tone) {
  const tn = g && g.level ? NC.toneOf(g.level) : tone || "";
  return `<div class="tile"${tn ? ` data-tone="${tn}"` : ""}>${g && g.level ? `<div class="st"><span class="sub">${label}</span><b>${g.word || NC.LV_WORD[tn]}</b></div>` : `<div class="sub">${label}</div>`}
    <div class="big">${val}</div><div class="sub">${sub || "&nbsp;"}</div>${g && g.level ? NC.gauge(g, false) : ""}</div>`;
}
function renderBk() {
  if (!BK) return;
  const C = BK.coverage, H1 = BK.history, H7 = BK.history7, by = BK.bypass.filter(d => Date.now() / 1000 - d.last < 6 * 3600);
  const off = !BK.enabled;
  const pct = C && C.total ? Math.round(100 * C.blocked / C.total) : null;
  const avg7 = H7.points.length ? Math.round(H7.points.reduce((t, [, b, n]) => t + 100 * b / n, 0) / H7.points.length) : null;
  $("#bkKpis").innerHTML =
    bkTile("Known trackers blocked", pct == null ? "–" : `${pct}%`, C ? `${C.blocked} of ${C.total} well-known domains` : "no check yet", pct == null || off ? null : NC.zoneOf(pct, 90, 70, true, 100)) +
    bkTile("Checks that passed, 24 h", H1.checks ? `${H1.working}<small> of ${H1.checks}</small>` : "–", H1.checks ? "blocking worked when tested" : "a check runs every 30 minutes",
      H1.checks && !off ? NC.zoneOf(100 * H1.working / H1.checks, 95, 80, true, 100) : null) +
    bkTile("Coverage, 7-day average", avg7 == null ? "–" : `${avg7}%`, H7.checks ? `${H7.checks} check${H7.checks === 1 ? "" : "s"}` : "", avg7 == null || off ? null : NC.zoneOf(avg7, 90, 70, true, 100)) +
    bkTile("Devices going around it", by.length, by.length ? "sent DNS to another server in the last 6 h" : "none seen in the last 6 h", null, by.length ? "warning" : "good");
  $("#bkDomMeta").textContent = C ? `checked ${ago(C.at)}` : "";
  $("#bkDomains").innerHTML = !C ? `<p class="sub">No result yet.</p>` : off ? `<p class="sub">Blocking is off, so none of these are blocked. Turn it on above to see what the lists catch.</p>` :
    `<div class="bk-cats">${C.cats.map(c => `<div class="bk-cat"><h3>${esc(c.label)} <span class="sub">${c.blocked} of ${c.total} blocked</span></h3>
      <div class="bk-bar" aria-hidden="true"><i style="width:${c.total ? 100 * c.blocked / c.total : 0}%"></i></div>
      <div class="bk-chips">${[...c.domains].sort((x, y) => x.blocked - y.blocked || x.name.localeCompare(y.name)).map(d =>
        `<span class="bk-chip ${d.blocked ? "ok" : "bad"}" data-tip="${d.blocked ? "Blocked" : "Gets through"} · ${d.ms} ms">${esc(d.name)}</span>`).join("")}</div></div>`).join("")}</div>`;
  const cn = C && C.canary;
  $("#bkCanary").innerHTML = !cn || !cn.total || off ? "" : cn.blocked.length
    ? `<p class="sub" style="margin:12px 0 0"><b>Everyday sites the lists also block</b> (${cn.blocked.length} of ${cn.total} tested): <span class="bk-chips" style="display:inline-flex">${cn.blocked.map(d => `<span class="bk-chip bad">${esc(d)}</span>`).join("")}</span></p>
      <p class="sub" style="margin:4px 0 0">This router has no allowlist, so the fix is a smaller set of lists.</p>`
    : `<p class="sub" style="margin:12px 0 0">Everyday sites still working: ${cn.total} of ${cn.total} tested (Google, YouTube, Facebook, WhatsApp, Microsoft, Apple, Netflix and others).</p>`;
  $("#bkByMeta").textContent = by.length ? `${by.length} device${by.length === 1 ? "" : "s"}, last 6 hours` : "";
  $("#bkBypass").innerHTML = by.length ? `<table><thead><tr><th>Device</th><th>How</th><th>Sent to</th><th>Last seen</th></tr></thead><tbody>${by.map(d => d.via.map((v, i) => `<tr>
      <td>${i ? "" : `<b>${esc(d.name)}</b>`}</td><td>${esc(KINDS[v.kind])}</td><td>${esc(v.label ? `${v.label} (${v.server})` : v.server)}</td>
      <td style="white-space:nowrap">${esc(ago(v.last))}</td></tr>`).join("")).join("")}</tbody></table>
    <p class="note">These lookups never reach the router's block list, so ads and trackers get through on these devices. ${BK.forcedns ? "" : "Turn on <b>Force router DNS</b> above to catch plain DNS (port 53). "}Encrypted DNS (port 853 or HTTPS) can only be fixed on the device: turn off Private DNS or secure DNS in its settings.</p>`
    : `<p class="sub">No device has sent DNS straight to another server${BK.forcedns ? " (plain DNS is redirected to the router)" : ""} in the last 6 hours. NetCheck reads this from the router's connection table, so DNS over HTTPS to a server it doesn't know isn't detected.</p>`;
}
async function loadBk(refresh) {
  try { BK = await api(`/api/dnsblock/insights${refresh ? "?refresh=1" : ""}`); bkAt = Date.now(); renderBk(); }
  catch (e) { $("#bkDomains").innerHTML = `<p class="sub">${esc(e.message)}</p>`; $("#bkKpis").innerHTML = ""; }
}
$("#bkDomRun").onclick = async e => { e.target.disabled = true; await loadBk(true); e.target.disabled = false; };
$("#bkLookup").onsubmit = async e => {
  e.preventDefault();
  const name = $("#bkName").value.trim(), out = $("#bkLookupOut"), btn = $("#bkAsk"); if (!name) return;
  btn.disabled = true; out.textContent = "Asking the router…";
  try {
    const r = await api(`/api/dnsblock/lookup?name=${encodeURIComponent(name)}`);
    const w = {blocked: "Blocked", allowed: "Allowed", missing: "Doesn't exist", unknown: "No answer"}[r.verdict];
    out.innerHTML = `<b class="v-${esc(r.verdict)}">${esc(r.name)}: ${w}.</b> ${esc(r.text)}`;
  } catch (err) { out.textContent = err.message; }
  btn.disabled = false;
};

async function load() {
  if (!BK || Date.now() - bkAt > 60000) loadBk(false);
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
