// NetCheck device control & monitoring: block, pause, schedules, approval of new devices, watch,
// plus each device's activity (when it's online, which services it talks to, live connections, behavior flags).
// Uses helpers from index.html ($, esc, api, fmtB, fmtDur, ago, refreshDevices, devData, openMac).
(() => {
const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const pad2 = n => String(n).padStart(2, "0");
const hhmm = ts => new Date(ts * 1000).toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"});
const when = ts => { const d = new Date(ts * 1000), same = d.toDateString() === new Date().toDateString();
  return (same ? "today " : d.toLocaleDateString(undefined, {weekday: "short", day: "numeric", month: "short"}) + " ") + hhmm(ts); };
const hourKey = t => `${t.getFullYear()}-${pad2(t.getMonth() + 1)}-${pad2(t.getDate())} ${pad2(t.getHours())}`;
const ACT_ICON = {block: "⛔", unblock: "✅", pause: "⏸", resume: "▶", pause_end: "▶", schedule: "🕘", approve: "✅", quarantine: "🛑",
  watch: "👁", unwatch: "👁", unblock_all: "✅", unblock_router: "✅", setting: "⚙", router: "🛡", router_error: "⚠"};

let tab = "details", act = null, actMac = null, actAt = 0, svcRange = "today", liveAll = false, msg = {}, ctl = null;

// ---------- small pieces used by the devices table ----------
function tags(d) {
  const c = d.control || {}, out = [];
  if (c.blocked_now) out.push(`<span class="tag ctl-block" data-tip="${esc(`<b>No internet</b><br>${esc(c.reason || "")}`)}">${c.quarantined ? "waiting approval" : c.pause_until && c.pause_until > Date.now() / 1000 ? "paused" : "blocked"}</span>`);
  else if ((c.schedules || []).length) out.push(`<span class="tag" data-tip="${esc("Internet off during: " + esc(c.schedules_text.join("; ")))}">🕘 schedule</span>`);
  if (c.watch) out.push(`<span class="tag" data-tip="You'll get a notification when it comes online or goes offline">👁 watched</span>`);
  for (const f of (d.flags || []).filter(f => f.level === "warning"))
    out.push(`<span class="tag ctl-warn" data-tip="${esc(`<b>${esc(f.label)}</b><br>${esc(f.why)}`)}">⚠ ${esc(f.label)}</span>`);
  return out.join("");
}
function presence(d) {
  if (d.wifi?.connected_s != null) return fmtDur(d.wifi.connected_s);
  if (d.online && d.online_since) {
    const gap = d.online_since - (devData?.monitor_started || 0), atStart = gap >= 0 && gap < 120;  // already online when NetCheck started
    return `${atStart ? "≥ " : ""}${fmtDur(Date.now() / 1000 - d.online_since)}<div class="sub nowrap" ${atStart ? 'data-tip="It was already online when NetCheck started, so it may have been online longer."' : ""}>since ${hhmm(d.online_since)}${atStart ? " or earlier" : ""}</div>`;
  }
  if (!d.online && d.last_seen) return `<span class="sub nowrap">seen ${ago(d.last_seen)}</span>`;
  return "–";
}

// ---------- the detail row: tabs ----------
function detail(d, name, detailsHtml) {
  const t = (id, label) => `<button type="button" role="tab" aria-selected="${tab === id}" data-dtab="${id}" class="${tab === id ? "on" : ""}">${label}</button>`;
  const body = tab === "details" ? detailsHtml : `<div id="dcBody">${tab === "activity" ? activityHtml(d) : controlHtml(d, name)}</div>`;
  return `<tr class="details"><td colspan="8"><div class="dc-drawer"><div class="seg dtabs" role="tablist" aria-label="${esc(name)} views">${t("details", "Details")}${t("activity", "Activity &amp; services")}${t("control", "Control")}</div>
    ${body}</div></td></tr>`;
}

async function loadActivity(mac, force) {
  if (!force && act && actMac === mac && Date.now() - actAt < 15000) return;
  try { act = await api(`/api/devices/${encodeURIComponent(mac)}/activity`); actMac = mac; actAt = Date.now(); } catch (e) { return; }
  redraw();
}
function redraw() {
  const el = $("#dcBody"), d = devData?.devices.find(x => x.mac === openMac);
  if (!el || !d) return;
  el.innerHTML = tab === "activity" ? activityHtml(d) : controlHtml(d, devName(d));
  wire();
}

// after the table is drawn: hook up tabs and buttons, draw charts
function after() {
  document.querySelectorAll("[data-dtab]").forEach(b => b.onclick = e => {
    e.stopPropagation(); tab = b.dataset.dtab; renderDevices();
    if (tab === "details" && openMac) loadDevChart(openMac);
  });
  document.querySelectorAll("tr.details").forEach(tr => tr.onclick = e => e.stopPropagation());
  if (openMac && tab !== "details") { if (actMac !== openMac) act = null; loadActivity(openMac); wire(); }
}
// don't redraw the table while you're typing in the control form
function busy() { const a = document.activeElement; return !!(a && a.closest?.("tr.details") && /INPUT|SELECT|TEXTAREA/.test(a.tagName)); }

// ---------- Activity tab ----------
function activityHtml(d) {
  if (!act || act.mac !== d.mac) return NC.skel(3);
  const A = act;
  const fl = (A.flags || []).map(f => `<li><span class="dot ${f.level === "warning" ? "warning" : ""}"></span><div><b>${esc(f.label)}</b><div class="sub">${esc(f.why)}</div></div></li>`).join("");
  const svcs = svcRange === "today" ? A.services_today : A.services_week;
  const maxB = Math.max(1, ...svcs.map(s => s.bytes));
  const svcRows = svcs.map(s => `<tr><td>${esc(s.service)}${s.new ? ' <span class="tag ctl-new" data-tip="First time NetCheck saw this device talk to it">new today</span>' : ""}
      <div class="sub">${esc(s.kinds.filter(Boolean).join(" · "))}</div></td>
    <td style="width:42%"><div class="dev-bar-cell" style="min-width:120px">${NC.bar(s.bytes, 0, maxB)}
      <span class="num">${fmtB(s.bytes)}</span></div></td>
    <td class="num">${s.conns}</td></tr>`).join("");
  const live = A.live || [], shown = liveAll ? live : live.slice(0, 12);
  const liveRows = shown.map(c => `<tr><td>${esc(c.name || c.remote)}${c.name ? `<div class="sub">${esc(c.remote)}</div>` : ""}</td>
    <td>${esc(c.service || "–")}</td><td>${esc(c.kind)}<div class="sub">${esc(c.proto || "")}${c.port ? " " + esc(c.port) : ""}${c.outbound ? "" : " · incoming"}</div></td>
    <td class="num">${fmtB(c.bytes)}</td><td class="num">${c.since ? fmtDur(A.now - c.since) : "–"}</td></tr>`).join("");
  const onl = A.online_since ? `online for ${fmtDur(A.now - A.online_since)} (since ${when(A.online_since)})`
    : A.sessions.length ? `offline · last seen ${when(A.sessions[A.sessions.length - 1].end)}` : "not seen online yet";
  return `<div class="dc-act">
    <h3>Last ${A.days} days <span class="sub">· ${esc(onl)}</span>
      <span class="legend" style="margin-left:auto"><span><i style="background:var(--down)"></i>data used (darker = more)</span><span><i style="background:var(--good)"></i>online</span></span></h3>
    <div class="chart dc-timeline" id="dcTimeline"></div>
    ${fl ? `<h3 style="margin-top:14px">Behavior worth a look</h3><ul class="dc-flags">${fl}</ul>` : ""}
    <div class="grid2" style="margin-top:14px">
      <div><h3 style="display:flex;align-items:center">Talks to <span class="seg" style="margin-left:auto"><button data-svc="today" class="${svcRange === "today" ? "on" : ""}">Today</button><button data-svc="week" class="${svcRange === "week" ? "on" : ""}">7 days</button></span></h3>
        ${svcRows ? `<table class="dc-tbl"><thead><tr><th>Service</th><th>Data</th><th class="num">Connections</th></tr></thead><tbody>${svcRows}</tbody></table>`
          : `<p class="sub">Nothing recorded ${svcRange === "today" ? "today" : "this week"} yet. It fills in as NetCheck reads the router's connection table${devData?.router_logged_in ? "" : " (log in to the router first)"}.</p>`}
        <p class="note">Names come from the router's reverse-DNS lookup of each server's address, so you see the company running the server
          (“Akamai”, “Amazon Web Services”) rather than the exact app. NetCheck never sees what's inside a connection.</p></div>
      <div><h3>Connections right now <span class="sub">${live.length} open${A.live_at ? " · " + ago(A.live_at) : ""}</span></h3>
        ${liveRows ? `<table class="dc-tbl"><thead><tr><th>Server</th><th>Service</th><th>Kind</th><th class="num">Bytes</th><th class="num">Open for</th></tr></thead><tbody>${liveRows}</tbody></table>
          ${live.length > 12 ? `<button data-liveall style="margin-top:6px">${liveAll ? "Show fewer" : `Show all ${live.length}`}</button>` : ""}`
          : `<p class="sub">No internet connections open right now.</p>`}</div>
    </div></div>`;
}

function drawTimeline() {
  const el = $("#dcTimeline"); if (!el || !act) return;
  const A = act, days = A.days, W = Math.max(el.clientWidth, 360), rowH = 24, padL = 74, padT = 18, iw = W - padL - 6;
  const H = padT + days * rowH + 4, cw = iw / 24;
  const use = Object.fromEntries((A.usage || []).map(r => [r.hour, r.down + r.up]));
  const max = Math.max(1, ...Object.values(use));
  const mid = new Date(); mid.setHours(0, 0, 0, 0);
  let s = `<svg viewBox="0 0 ${W} ${H}" style="height:${H}px">`;
  for (const h of [0, 6, 12, 18, 24]) s += `<text class="axis" x="${padL + h * cw}" y="11" text-anchor="${h === 0 ? "start" : h === 24 ? "end" : "middle"}">${pad2(h % 24)}:00</text>`;
  for (let i = 0; i < days; i++) {
    const day = new Date(mid); day.setDate(mid.getDate() - i);
    const y = padT + i * rowH, d0 = day.getTime() / 1000;
    s += `<text class="axis" x="${padL - 8}" y="${y + 14}" text-anchor="end">${i === 0 ? "Today" : i === 1 ? "Yesterday" : day.toLocaleDateString(undefined, {weekday: "short", day: "numeric"})}</text>`;
    s += `<rect x="${padL}" y="${y + 2}" width="${iw}" height="${rowH - 9}" rx="3" fill="var(--track)"/>`;
    for (let h = 0; h < 24; h++) {
      const t = new Date(day); t.setHours(h); const b = use[hourKey(t)];
      if (!b) continue;
      const op = (0.18 + 0.82 * Math.sqrt(b / max)).toFixed(2);
      s += `<rect x="${padL + h * cw + 0.5}" y="${y + 2}" width="${Math.max(1, cw - 1)}" height="${rowH - 9}" rx="2" fill="var(--down)" opacity="${op}"
        data-tip="${esc(`${t.toLocaleDateString(undefined, {weekday: "short", day: "numeric", month: "short"})} ${pad2(h)}:00–${pad2(h + 1)}:00<br><b>${fmtB(b)}</b>`)}"/>`;
    }
    for (const se of A.sessions || []) {
      const a = Math.max(se.start, d0), z = Math.min(se.end, d0 + 86400);
      if (z <= a) continue;
      const x = padL + (a - d0) / 86400 * iw, w = Math.max(2, (z - a) / 86400 * iw);
      s += `<rect x="${x}" y="${y + rowH - 6}" width="${w}" height="3" rx="1.5" fill="var(--good)"
        data-tip="${esc(`Online ${when(se.start)} – ${se.open ? "now" : hhmm(se.end)}<br>${fmtDur(se.end - se.start)}`)}"/>`;
    }
  }
  if (!(A.sessions || []).length && !Object.keys(use).length) s += `<text class="axis" x="${padL + iw / 2}" y="${padT + 40}" text-anchor="middle">Nothing recorded yet: presence starts with this version of NetCheck.</text>`;
  el.innerHTML = s + "</svg>";
}

// ---------- Control tab ----------
function controlHtml(d, name) {
  const c = d.control || {}, prot = d.is_self || d.is_gateway, m = msg[d.mac];
  const now = Date.now() / 1000, paused = c.pause_until && c.pause_until > now;
  const permBlocked = !!c.blocked;
  const schedBlocked = c.blocked_now && !permBlocked && !paused && !c.quarantined;
  const logged = devData?.router_logged_in;
  const state = c.blocked_now
    ? `<span class="dot critical"></span><span><b>No internet</b> · ${esc(c.reason)}</span>`
    : `<span class="dot good"></span><span><b>Internet allowed</b>${(c.schedules || []).length ? ` · off during ${esc(c.schedules_text.join("; "))}` : ""}</span>`;
  const router = !logged ? `<span class="err">Not logged in to the router: blocks can't be applied.</span>`
    : c.blocked_now ? (c.enforced === true ? `<span class="ok-msg">✓ The router's firewall refuses this device (checked ${ago(ctl?.last_verify || devData?.control?.last_verify)}).</span>`
      : c.enforced === false ? `<span class="sub">Waiting for the router's firewall to pick it up…</span>` : `<span class="sub">Sent to the router.</span>`) : "";
  const tomorrow7 = (() => { const t = new Date(); t.setHours(7, 0, 0, 0); if (t <= new Date()) t.setDate(t.getDate() + 1); return Math.round((t - new Date()) / 60000); })();
  const scheds = (c.schedules || []).map((s, i) => `<li>${esc(c.schedules_text[i])} <button type="button" class="btn-xs" data-unsched="${i}">Remove</button></li>`).join("");
  const log = (act && act.mac === d.mac ? act.log : []).map(l => `<li><span>${ACT_ICON[l.action] || "•"}</span><div>${esc(l.detail)}<div class="sub">${when(l.ts)}</div></div></li>`).join("");
  if (prot) return `<p class="note">${d.is_self ? "This is the PC running NetCheck" : "This is the router"}: NetCheck won't block it, so you can't lock yourself out.
    You can still watch it.</p>${watchHtml(c)}`;
  return `<div class="grid2 dc-ctl">
    <div>
      <div class="verdict" style="margin:0 0 6px">${state}</div>
      <div style="min-height:18px">${router}</div>
      <h3 style="margin-top:12px">Internet access</h3>
      <div class="dc-btns">
        ${permBlocked ? `<button type="button" class="primary" data-ctl="unblock">Unblock</button>`
          : !c.blocked_now ? `<button type="button" class="danger" data-ctl="block">Block internet</button>`
          : schedBlocked ? `<button type="button" class="danger" data-ctl="block">Block permanently</button>` : ""}
        ${c.quarantined ? `<button type="button" class="primary" data-ctl="approve">Approve this device</button><button type="button" data-ctl="block">Keep blocked</button>` : ""}
        ${paused ? `<button type="button" class="primary" data-ctl="resume">End pause now</button>` : ""}
      </div>
      ${schedBlocked ? `<p class="sub" style="margin:6px 0 0">Blocked right now by an active schedule. Remove the schedule on the right to allow internet immediately.</p>` : ""}
      ${!c.blocked_now || paused ? `<h3 style="margin-top:12px">${paused ? "Extend the pause" : "Pause for a while"}</h3><div class="dc-btns">
        <button type="button" data-pause="15">15 min</button><button type="button" data-pause="60">1 hour</button><button type="button" data-pause="120">2 hours</button>
        <button type="button" data-pause="${tomorrow7}">Until 07:00</button></div>` : ""}
      ${m ? `<p class="${m.ok ? "ok-msg" : "err"}">${esc(m.text)}</p>` : ""}
      ${watchHtml(c)}
      <p class="note">A block refuses every <b>new</b> internet connection at once, through a rule in the router's firewall
        (“${esc("NetCheck: blocked devices")}”). Your router sends most traffic through a hardware fast path that skips the firewall once a
        connection is running, so a video or download already playing can go on for a few minutes until the app reconnects.
        Wi-Fi itself stays connected, and the device can still reach other devices at home.</p>
    </div>
    <div>
      <h3>Schedules <span class="sub">· internet off during these hours</span></h3>
      ${scheds ? `<ul class="dc-list">${scheds}</ul>` : `<p class="sub" style="margin:0 0 6px">No schedule. Add one for bedtime or homework hours.</p>`}
      <div class="dc-sched">
        <div class="dc-days">${DAYS.map((n, i) => `<label><input type="checkbox" data-day="${i}" ${i < 5 ? "checked" : ""}>${n}</label>`).join("")}</div>
        <label>From <input type="time" id="dcFrom" value="22:00"></label><label>to <input type="time" id="dcTo" value="07:00"></label>
        <button type="button" data-addsched>Add schedule</button>
      </div>
      <p class="sub" style="margin:6px 0 0">A window that passes midnight belongs to the day it starts: Fri 22:00–07:00 ends Saturday morning.
        NetCheck switches schedules on and off, so they only change while this PC runs NetCheck; when it's off the router keeps the last state.</p>
      <h3 style="margin-top:14px">History</h3>
      ${log ? `<ul class="dc-list dc-log">${log}</ul>` : `<p class="sub">No changes yet.</p>`}
    </div></div>`;
}
const watchHtml = c => `<label class="dc-watch"><input type="checkbox" data-watch ${c.watch ? "checked" : ""}> Notify me when it comes online or goes offline</label>`;

async function control(mac, body) {
  msg[mac] = {ok: true, text: "Updating the router…"}; redraw();
  try {
    const r = await api(`/api/devices/${encodeURIComponent(mac)}/control`, {method: "POST", body: JSON.stringify(body)});
    if (r.status?.error) {
      msg[mac] = {ok: false, text: r.status.error};
      NC.toast(r.status.error, {tone: "error"});
    } else {
      msg[mac] = {ok: true, text: "Done."};
    }
  } catch (e) {
    msg[mac] = {ok: false, text: e.message};
    NC.toast(e.message, {tone: "error"});
  }
  await refreshDevices(); await loadActivity(mac, true); loadCard();
  setTimeout(() => { delete msg[mac]; redraw(); }, 6000);
}

function wire() {
  const mac = openMac; if (!mac) return;
  if (tab === "activity") {
    drawTimeline();
    document.querySelectorAll("[data-svc]").forEach(b => b.onclick = () => { svcRange = b.dataset.svc; redraw(); });
    const la = document.querySelector("[data-liveall]"); if (la) la.onclick = () => { liveAll = !liveAll; redraw(); };
    return;
  }
  const d = devData.devices.find(x => x.mac === mac), name = d ? devName(d) : mac;
  document.querySelectorAll("[data-ctl]").forEach(b => b.onclick = async () => {
    if (b.dataset.ctl === "block") {
      const ok = await NC.confirm({
        title: `Block internet for ${name}?`,
        sub: mac,
        body: "It stays connected to your Wi-Fi, but the router's firewall will block all new internet connections until you unblock it.",
        okLabel: "Block internet",
        tone: "danger",
        hold: true,
      });
      if (!ok) return;
    }
    control(mac, {action: b.dataset.ctl});
  });
  document.querySelectorAll("[data-pause]").forEach(b => b.onclick = () => control(mac, {action: "pause", minutes: +b.dataset.pause}));
  const w = document.querySelector("[data-watch]"); if (w) w.onchange = () => control(mac, {action: w.checked ? "watch" : "unwatch"});
  const cur = (d?.control?.schedules || []).map(s => ({...s}));
  document.querySelectorAll("[data-unsched]").forEach(b => b.onclick = () => { cur.splice(+b.dataset.unsched, 1); control(mac, {action: "schedule", schedules: cur}); });
  const add = document.querySelector("[data-addsched]");
  if (add) add.onclick = () => {
    const days = [...document.querySelectorAll("[data-day]")].filter(x => x.checked).map(x => +x.dataset.day);
    const start = $("#dcFrom").value, end = $("#dcTo").value;
    if (!days.length || !start || !end || start === end) { msg[mac] = {ok: false, text: "Pick at least one day and two different times."}; redraw(); return; }
    control(mac, {action: "schedule", schedules: [...cur, {days, start, end}]});
  };
}

// ---------- the Control & monitoring card above the table ----------
async function loadCard() {
  try { ctl = await api("/api/control"); } catch { return; }
  renderCard();
}
function stripPrefix(mac, detail) {
  if (!mac) return detail;
  const idx = detail.indexOf(": ");
  return idx > 0 ? detail.slice(idx + 2) : detail;
}
function renderCard() {
  const el = $("#ctlBody"); if (!el || !ctl) return;
  const N = ctl.names || {}, P = ctl.policies || {};
  const nm = m => { const d = devData?.devices.find(x => x.mac === m); return d ? devName(d) : N[m] || m; };
  const blocked = Object.entries(P).filter(([, p]) => p.blocked_now);
  for (const [m, rule] of Object.entries(ctl.router_blocks || {})) if (!P[m]) blocked.push([m, {reason: `router's own rule “${rule}”`, routerOwned: true}]);
  const sched = Object.entries(P).filter(([, p]) => (p.schedules || []).length), watched = Object.entries(P).filter(([, p]) => p.watch);
  const chip = ([m, p]) => `<button type="button" class="chip" data-open="${esc(m)}" data-tip="${esc(esc(p.reason || (p.schedules_text || []).join("; ") || ""))}">${p.routerOwned ? '<span class="dot warning" style="width:6px;height:6px;box-shadow:none"></span>' : ""}${esc(nm(m))}</button>`;
  const logged = devData?.router_logged_in;
  const sync = !logged ? `<span class="err">Log in to the router (Connection page) to block devices.</span>`
    : ctl.error ? `<span class="err">${esc(ctl.error)}</span>`
    : `<span class="sub">Router firewall rule: ${ctl.applied.length ? `${ctl.applied.length} device${ctl.applied.length > 1 ? "s" : ""}` : "none needed"}
       · checked ${ago(ctl.last_verify)}</span>`;
  const log = (ctl.log || []).slice(0, 8).map(l => `<li><span>${ACT_ICON[l.action] || "•"}</span><div>${esc(l.mac ? nm(l.mac) + " · " : "")}${esc(stripPrefix(l.mac, l.detail))}<div class="sub">${when(l.ts)}</div></div></li>`).join("");
  el.innerHTML = `<div class="grid2">
    <div>
      <div class="dc-stats">
        <div><div class="k">No internet now</div><div class="v">${blocked.length}</div><div>${blocked.map(chip).join("")}</div></div>
        <div><div class="k">On a schedule</div><div class="v">${sched.length}</div><div>${sched.map(chip).join("")}</div></div>
        <div><div class="k">Watched</div><div class="v">${watched.length}</div><div>${watched.map(chip).join("")}</div></div>
      </div>
      <label class="dc-watch" style="margin-top:12px"><input type="checkbox" id="ctlQuar" ${ctl.quarantine_new ? "checked" : ""}>
        Block new devices until I approve them <span class="xinfo" tabindex="0" data-tip="When a device NetCheck has never seen joins your Wi-Fi, its internet is blocked and you get a notification. Approve it on its Control tab. Phones that use a private (randomized) MAC can look new when they change it.">i</span></label>
      <div style="display:flex;gap:10px;align-items:center;margin-top:10px;flex-wrap:wrap">
        <button type="button" id="ctlSync">Check router now</button>
        ${blocked.some(([m]) => P[m]) ? `<button type="button" id="ctlFree">Unblock everything</button>` : ""}
        ${sync}
      </div>
    </div>
    <div><h3>Recent changes</h3>${log ? `<ul class="dc-list dc-log">${log}</ul>` : `<p class="sub">Nothing yet. Open a device and use its Control tab.</p>`}</div>
  </div>`;
  el.querySelectorAll("[data-open]").forEach(b => b.onclick = () => {
    openMac = b.dataset.open; tab = "control";
    if (!devData?.devices.some(d => d.mac === openMac)) {
      NC.toast("This block is owned by the router itself and isn't in the current device list.", {tone: "info"});
      return;
    }
    renderDevices();
    document.querySelector(`tr.dev[data-mac="${CSS.escape(openMac)}"]`)?.scrollIntoView({block: "center", behavior: "smooth"});
  });
  $("#ctlQuar").onchange = async e => {
    try {
      await api("/api/control/settings", {method: "POST", body: JSON.stringify({quarantine_new: e.target.checked})});
      NC.toast(e.target.checked ? "New devices will wait for approval" : "New devices allowed automatically");
      loadCard();
    } catch (err) {
      e.target.checked = !e.target.checked;
      NC.toast("Couldn't save setting: " + err.message, {tone: "error"});
    }
  };
  $("#ctlSync").onclick = async e => {
    const b = e.target; b.disabled = true; b.classList.add("spin");
    try { await api("/api/control/sync", {method: "POST"}); NC.toast("Checked router firewall"); }
    catch (err) { NC.toast("Router check failed: " + err.message, {tone: "error"}); }
    b.disabled = false; b.classList.remove("spin"); await refreshDevices(); loadCard();
  };
  const f = $("#ctlFree"); if (f) f.onclick = async () => {
    const ok = await NC.confirm({
      title: "Unblock all NetCheck devices?",
      sub: "Control & monitoring",
      body: "Lifts every block, pause, and approval hold set in NetCheck. Schedules stay saved and will switch on again at their next window.",
      okLabel: "Unblock all",
      tone: "warning",
    });
    if (!ok) return;
    try {
      await api("/api/control/unblock_all", {method: "POST"});
      NC.toast("Unblocked all NetCheck-managed devices");
      await refreshDevices(); loadCard();
    } catch (err) {
      NC.toast("Couldn't unblock: " + err.message, {tone: "error"});
    }
  };
}

addEventListener("nc:show", e => { if (e.detail === "devices") loadCard(); });
setInterval(() => { if (!document.querySelector('.module[data-mod="devices"]')?.hidden) loadCard(); }, 15000);
setTimeout(loadCard, 800);

window.DC = {tags, presence, detail, after, busy};
})();
