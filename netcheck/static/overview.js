// NetCheck home: one plain status sentence with a health ring, what needs attention, today's numbers, what's busy right
// now, summary cards and quick actions, all from /api/home (server.py). Also keeps the sidebar badges current from what
// the other pages publish on NC (index.html, insights.js, reliability.js, mobile.js, app.js, router.js).
(() => {
const D = NC.data;
const KIND_DOT = {down: "critical", wifi: "serious", degraded: "warning"};
const LVL = {good: "good", fair: "warning", poor: "critical"};
const WORD = {good: "good", fair: "fair", poor: "poor"};
const HERO = {good: "var(--good)", warning: "var(--warning)", serious: "var(--serious)", critical: "var(--critical)", "": "var(--muted)"};
const CAT_SLOT = {"Video & music": 1, "Social": 2, "Messaging & calls": 3, "Gaming": 4, "Google, Apple & Microsoft": 5,
  "Content networks (many apps)": 6, "Other websites & apps": 7};
let H = null, svcCat = {};
const ms = v => v == null ? "–" : `${Math.round(v)} ms`;
const pct = v => v == null ? "–" : (v >= 99.95 && v < 100 ? v.toFixed(2) : v.toFixed(v >= 99 ? 2 : 1)) + "%";
const plural = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;
const svcName = s => String(s || "").replace(/^unnamed servers \((.*)\)$/, "unnamed ($1)").replace(/ \((CDN, )?many apps\)$/, "");
const letter = s => (svcName(s).match(/[A-Za-z0-9]/) || ["?"])[0].toUpperCase();

function routerState() {
  const R = D.live?.router; if (!R) return null;
  return R.logged_in ? "in" : R.state === "reconnecting" ? "reconnecting" : "out";
}

function hero() {
  const S = H.status, el = $("#hmHero"), col = HERO[S.level] || HERO[""];
  const C = 2 * Math.PI * 56, sc = H.score;
  el.innerHTML = `<div class="txt">
      <h3 class="hm-title"><span class="dot ${S.level}"></span><span class="visually-hidden">${esc(S.tag)}: </span>${esc(S.title)}</h3>
      <p class="hm-text">${esc(S.text)}</p>
      <div class="hm-nums">
        <div><span class="k">Ping</span><span class="v">${S.ping == null ? "–" : ms(S.ping)}</span></div>
        <div><span class="k">Jitter</span><span class="v">${ms(S.jitter)}</span></div>
        <div><span class="k">Packet loss</span><span class="v">${S.loss == null ? "–" : Math.round(S.loss) + "%"}</span></div>
        <div><span class="k">Wi-Fi to router</span><span class="v">${ms(S.wifi_ms)}</span></div>
      </div></div>
    <div class="hm-ring">
      <svg viewBox="0 0 140 140" role="img" aria-label="Overall health ${sc ?? "unknown"} out of 100" data-tip="Average of the four parts on the right: good counts 100, fair 60, poor 20.">
        <circle class="trk" cx="70" cy="70" r="56" fill="none" stroke-width="12"/>
        ${sc != null ? `<circle class="val" cx="70" cy="70" r="56" fill="none" stroke="${col}" stroke-width="12" stroke-linecap="round" stroke-dasharray="${(sc / 100 * C).toFixed(1)} ${C.toFixed(1)}" transform="rotate(-90 70 70)"/>` : ""}
        <text x="70" y="75" text-anchor="middle" font-size="32" font-weight="700">${sc ?? "–"}</text>
        <text x="70" y="96" text-anchor="middle" font-size="12" font-weight="500" style="fill:var(--muted)">health</text>
      </svg>
      <ul class="hm-parts">${H.parts.map(p => `<li><span class="dot ${p.level ? LVL[p.level] : ""}"></span><span class="n">${esc(p.label)}</span><span class="w">${p.level ? WORD[p.level] : "–"}</span></li>`).join("")}</ul>
    </div>`;
  $("#ovMeta").textContent = S.at ? `measured ${ago(S.at)}` : "";
  NC.motion?.changed(el, {item: ".hm-nums > div"});  // keyed on #hmHero: its inner markup is rebuilt on every render
}

function attention() {
  $("#hmAttn").innerHTML = (H.attention || []).filter(a => !/^This PC (froze|crashed)/.test(a.title)).map(a => `<div class="hm-banner ${esc(a.level)}"><span class="dot ${esc(a.level)}"></span>
      <div class="t"><b>${esc(a.title)}</b> <span class="sub">${esc(a.text)}</span></div>
      ${a.href ? `<a class="btnlink" href="${esc(a.href)}">${esc(a.action || "Open")}</a>` : ""}</div>`).join("");
}

function today() {
  const T = H.today, U = T.uptime || {}, dns = T.dns;
  const tile = (k, v, s, href, g) => `<a class="hm-stat" href="${href}"${g && g.level ? ` data-tone="${NC.toneOf(g.level)}"` : ""} style="text-decoration:none;color:inherit"><span class="k">${k}</span><span class="v">${v}</span><span class="s">${s}</span>${g ? NC.gauge(g, false) : ""}</a>`;
  $("#hmToday").innerHTML =
    tile("Data today", T.down != null ? esc(fmtB((T.down || 0) + (T.up || 0))) : "–", T.down != null ? `↓ ${esc(fmtB(T.down))} · ↑ ${esc(fmtB(T.up))}` : "log in to the router", "#traffic") +
    tile("Devices online", T.devices_online, `of ${T.devices_known} known`, "#devices") +
    tile("Uptime, 24 h", pct(U.pct), U.pct == null ? "not enough data yet" : `${plural(U.outages || 0, "outage")}${U.down_s ? ` · ${U.down_s < 90 ? Math.round(U.down_s) + " s" : fmtDur(U.down_s)}` : ""}`, "#reliability", U.pct == null ? null : NC.zoneOf(U.pct, 99.9, 99, true, 100)) +
    tile("Ad &amp; malware blocking", !dns ? "–" : dns.paused_until ? "Paused" : dns.enabled ? "On" : "Off",
      !dns ? "log in to the router" : dns.enabled && dns.domains_est ? `about ${Math.round(dns.domains_est / 1000).toLocaleString()},000 domains` : dns.enabled ? "lists loading" : "turn on in Router", "#router");
  NC.motion?.changed($("#hmToday"));
}

function tops() {
  const T = H.tops || {devices: [], apps: []};
  $("#hmDev").innerHTML = T.devices.length ? T.devices.slice(0, 4).map(d => `<div class="hm-devrow">
      ${NC.deviceTile(d, "dev-ic")}
      <span class="nm"><b>${esc(d.name)}${d.is_self ? ' <span class="sub" style="font-weight:400">(this PC)</span>' : ""}</b><span>${d.top_service ? "busiest: " + esc(svcName(d.top_service)) : esc(d.type || "")}</span></span>
      <span class="sp">${esc(fmtRate(d.down_bps))}</span></div>`).join("") +
      (T.devices.some(d => d.type === "Unknown" || /^[0-9A-F]{2}:/.test(d.name)) ? `<a href="#devices" style="font-size:12.5px;text-decoration:none;display:inline-block;padding-block:6px">Name the unknown device →</a>` : "")
    : `<p class="sub">${H.router_logged_in ? "Nothing is downloading right now." : "Log in to the router to see per-device speeds."}</p>`;
  $("#hmApps").innerHTML = T.apps.length ? `<div class="hm-appgrid">${T.apps.slice(0, 8).map(a => { const c = CAT_SLOT[svcCat[a.service]];
      return `<div class="tf-tile" data-tip="${esc(`<b>${esc(svcName(a.service))}</b><br>${esc(a.device_names.join(", "))}`)}">
        ${NC.brandIcon(a.service) || `<div class="tf-ic letter" aria-hidden="true" style="${c ? `background:color-mix(in srgb, var(--cat-${c}) 22%, var(--surface-2))` : ""}">${esc(letter(a.service))}</div>`}
        <div class="v">${plural(a.devices, "device")}</div><div class="n">${esc(svcName(a.service))}</div></div>`; }).join("")}</div>`
    : `<p class="sub">No named app has open connections right now.</p>`;
}

function radios() {
  const R = H.radios || [];
  $("#hmRadios").innerHTML = R.length ? R.map(r => { const n = (r.networks || []).find(x => x.enabled) || {};
      const guest = (r.networks || []).find(x => x.guest);
      return `<div class="hm-radio"><div class="b"><b>${esc(r.band || r.radio)}</b><span class="sub">${esc(r.standard || "")} · ${r.auto_channel ? "auto" : "ch " + esc(r.channel)}</span></div>
        <span class="wpills">${r.widths.map(w => `<span class="${w === r.width_mhz ? "on" : ""}">${w}</span>`).join("")}<span style="border:0">MHz</span></span>
        <span class="sub">${n.down_bps != null ? `↓ ${esc(fmtRate(n.down_bps))} now` : "measuring…"}${guest ? ` · guest network ${guest.enabled ? "on" : "off"}` : ""}</span></div>`; }).join("")
    : `<p class="sub">${H.router_logged_in ? "Reading the Wi-Fi settings…" : "Log in to the router to see its radios."}</p>`;
}

function cards() {
  const C = H.cards || {}, A = C.audit, R = C.router, P = C.plan, AL = C.alert;
  const gradeTone = g => ({A: "good", B: "good", C: "warning", D: "warning", F: "critical"})[g] || "";
  const gradeCol = g => g === "A" || g === "B" ? "var(--good-text)" : g === "C" || g === "D" ? "var(--warning-text)" : "var(--critical-text)";
  const card = (href, k, big, s, tip, tone) => `<a class="hm-card" href="${href}"${tone ? ` data-tone="${tone}"` : ""}${tip ? ` data-tip="${esc(tip)}"` : ""}><span class="k">${k}</span>${big}<span class="s">${s}</span></a>`;
  $("#hmCards").innerHTML =
    (A ? card("#audit", "Last week's audit", `<div class="hm-split">${NC.ring(Math.round(A.score), gradeTone(A.grade), {size: 66, label: "", stroke: 11})}<div><span class="big" style="color:${gradeCol(A.grade)}">${esc(A.grade)}</span><div class="sub">${Math.round(A.score)} out of 100</div></div></div>`,
        A.sla_met ? "SLA met" : `SLA not met${A.misses?.length ? ": " + esc([...new Set(A.misses.map(m => m.split(",")[0].replace(/ \(.*\)$/, "").toLowerCase()))].slice(0, 2).join(" and ")) : ""}`, "", gradeTone(A.grade))
       : card("#audit", "Weekly audit", `<span class="big">–</span>`, "The first audit is saved after a full week")) +
    (R ? card("#router", "Router health", `<div class="hm-split">${NC.ring(R.score, R.level, {size: 66, label: "", stroke: 11})}<div><b class="hm-lvl" style="color:${R.level === "good" ? "var(--good-text)" : R.level === "fair" ? "var(--warning-text)" : "var(--critical-text)"}">${R.level ? R.level[0].toUpperCase() + R.level.slice(1) : ""}</b><div class="sub">out of 100</div></div></div>`,
        `Up ${R.uptime_s != null ? esc(fmtDur(R.uptime_s)) : "–"}${R.mem_avail ? ` · ${Math.round(R.mem_avail / 2 ** 20)} MB memory free` : ""}`, "", NC.toneOf(R.level) === "good" ? "" : NC.toneOf(R.level))
       : card("#connection", "Router health", `<span class="big">–</span>`, "Log in to the router")) +
    (P ? card("#insights", "This billing period", `<div style="display:flex;gap:8px;align-items:baseline"><span class="big">${esc(fmtB(P.used).split(" ")[0])}</span><b>${esc(fmtB(P.used).split(" ")[1] || "")}</b></div>`,
        P.quota_gb ? `of ${P.quota_gb} GB${P.quota_date ? ` · runs out ${esc(P.quota_date)} at this pace` : " · on track"}` : `No plan set · <span style="color:var(--accent)">set one for a forecast</span>`)
       : card("#insights", "This billing period", `<span class="big">–</span>`, "Fills in after the first hours of data")) +
    (AL ? card("#reliability", `Latest alert · ${esc(ago(AL.ts))}`, `<b style="font-size:15px;line-height:1.35">${esc(AL.title)}</b>`, `${esc(AL.body)}`)
        : card("#reliability", "Alerts", `<b style="font-size:15px">No alerts yet</b>`, "Outages, data-plan warnings and new devices show up here"));
}

function render() {
  if (!H) return;
  for (const f of [hero, attention, today, tops, radios, cards]) { try { f(); } catch (e) { console.error(e); } }
  const d = new Date();
  $("#ovDate").textContent = d.toLocaleDateString(undefined, {weekday: "long", day: "numeric", month: "long"});
  const ads = $("#hmPauseAds");
  if (ads) ads.hidden = !(H.today?.dns?.enabled && !H.today.dns.paused_until);
}

async function load() {
  try { H = await api("/api/home"); render(); NC.publish("home", H); }
  catch (e) { if (!H) $("#hmHero").innerHTML = `<p class="err">Couldn't load the home page: ${esc(e.message)}</p>`; }
  clearTimeout(load.t);
  load.t = setTimeout(load, $('.module[data-mod="overview"]').hidden ? 60000 : 10000);
}
// app categories, for the tile tints (the Traffic page's data, read once a while)
async function loadCats() { try { const r = await api("/api/traffic?days=7"); svcCat = Object.fromEntries((r.by_service || []).map(s => [s.service, s.category])); if (H) tops(); } catch {} }

// ---------- quick actions ----------
$("#modOverview").addEventListener("click", async e => {
  const b = e.target.closest("[data-hm]"); if (!b) return;
  const a = b.dataset.hm;
  if (a === "speed") { location.hash = "connection/speed"; setTimeout(() => { const s = $("#btnSpeed"); s?.scrollIntoView({block: "center"}); s?.focus(); }, 250); }
  else if (a === "pause-dev") { location.hash = "devices"; NC.toast("Open a device's row, then Control → Pause", {tone: "info"}); }
  else if (a === "analyst") window.dispatchEvent(new Event("nc:analyst"));
  else if (a === "pause-ads") {
    const ok = await NC.confirm({title: "Pause ad & malware blocking for 30 minutes?", sub: "Every device on your Wi-Fi",
      body: "Handy when a site or app breaks. Blocking switches back on by itself after 30 minutes.", okLabel: "Pause 30 minutes"});
    if (!ok) return;
    b.disabled = true;
    try { await api("/api/dnsblock", {method: "POST", body: JSON.stringify({action: "pause", minutes: 30})}); NC.toast("Ad blocking paused for 30 minutes", {tone: "info"}); }
    catch (err) { NC.toast("Couldn't pause: " + err.message, {tone: "error"}); }
    b.disabled = false; load();
  }
});

// ---------- sidebar badges, from what the other pages publish ----------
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

  const att = D.home?.attention || [];
  NC.badge("overview", "", att.some(a => a.level === "critical") ? "critical" : att.length ? "warning" : "", att[0]?.title || "");
}
let pending = null;
NC.on(() => { if (!pending) pending = setTimeout(() => { pending = null; try { badges(); } catch (e) { console.error(e); } }, 60); });
addEventListener("nc:show", e => { if (e.detail === "overview") load(); });

load(); loadCats(); setInterval(loadCats, 600000);
})();
