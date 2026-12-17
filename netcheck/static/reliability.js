// NetCheck reliability: uptime, outage log, speed-test history, notifications, router responsiveness.
// Uses helpers from index.html ($, esc, api, fmtB, fmtDur, ago) and timeChart from insights.js.
(() => {
const pad2 = n => String(n).padStart(2, "0");
const when = ts => { const d = new Date(ts * 1000), same = d.toDateString() === new Date().toDateString();
  return (same ? "today " : d.toLocaleDateString(undefined, {weekday: "short", day: "numeric", month: "short"}) + " ") +
    d.toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"}); };
// Show precise outage lengths even for short interruptions.
const durTxt = s => {
  if (s == null) return "–";
  if (s > 0 && s < 1) return "<1 s";
  const n = Math.round(s);
  return n < 60 ? `${n} s` : n < 3600 ? `${Math.floor(n / 60)}m${n % 60 ? " " + n % 60 + "s" : ""}` : fmtDur(n);
};
const KIND = {down: ["critical", "Internet down", "Internet"], wifi: ["serious", "Wi-Fi link lost", "Wi-Fi"], degraded: ["warning", "Bad connection", "Poor quality"]};
// Keep the explanations aligned with history.py sample/_track.
const KIND_WHY = {down: "The router answered, but both internet probes and an HTTPS check failed.",
  wifi: "This PC could reach neither the router nor the internet. The interruption could be on the Wi-Fi link or at the router.",
  degraded: "For three checks in a row (about 90 seconds), packet loss reached 50% or latency reached 400 ms."};
const CAT_DOT = {outage: "critical", degraded: "warning", quota: "warning", new_device: "", usage_spike: "serious", behavior: "serious", device_watch: "good", audit: ""};
const PATH = {
  wifi: "M3 3l18 18M2 8a15 15 0 0 1 4-2m4-1a15 15 0 0 1 12 3M5 12a11 11 0 0 1 5-2m5 0a11 11 0 0 1 4 2M8 16a6 6 0 0 1 7-1M12 20h.01",
  down: "M21 12a9 9 0 1 1-9-9m0 0c-5 5-5 13 0 18 2-2 3-4 3.5-6M3 12h14M16 3l5 5m0-5-5 5",
  degraded: "M2 12h5l3-8 4 16 3-8h5",
  back: "M15 6l-6 6 6 6", next: "M9 6l6 6-6 6",
  up: "M7 10v11H3V10zM7 10l4-4 1-4c3 0 3 2 2 7h5q3 0 2 4l-2 6q-.5 2-3 2H7",
  downVote: "M7 14V3H3v11zM7 14l4 4 1 4c3 0 3-2 2-7h5q3 0 2-4l-2-6q-.5-2-3-2H7"
};
const icon = name => `<svg class="rel-svg" viewBox="0 0 24 24" aria-hidden="true"><path d="${PATH[name] || PATH.degraded}"/></svg>`;
const make = (tag, cls, text) => {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text != null) node.textContent = String(text);
  return node;
};
const jumpTo = el => {
  el.focus({preventScroll: true});
  el.scrollIntoView({block: "start", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth"});
};
let R = null, H = null, notifyMsg = "";
let period = "30d", filter = "", selectedDay = null;
const periods = {"24h": "24 hours", "7d": "7 days", "30d": "30 days"};
const pages = {inc: 0, alert: 0, group: 0};
const perPage = {inc: 6, alert: 5, group: 6};

let lastUptime = "";
function renderUptime() {
  const U = R.uptime || {}, cur = R.current;
  const hasData = U["24h"]?.pct != null;
  $("#relMeta").innerHTML = cur ? "" : hasData ? '<span class="dot good"></span>No active incident' : "Collecting readings";
  $("#relNow").innerHTML = cur ? `<div class="verdict"><span class="dot ${KIND[cur.kind]?.[0] || "critical"}"></span>
    <span>${esc(cur.label)} · ${esc(durTxt(cur.duration_s))} so far · since ${esc(when(cur.start))}
      <span class="rel-why">${esc(KIND_WHY[cur.kind])}</span></span></div>` : "";

  const value = p => p == null ? "–" : p.toFixed(2) + "%";
  const tone = p => NC.zoneLevel(p, 99.9, 99, true) || "muted";
  const buttons = Object.entries(periods).map(([k, label]) => {
    const u = U[k] || {}, p = u.pct, level = tone(p);
    const sub = p == null ? "Waiting for readings" : `${u.outages} outage${u.outages === 1 ? "" : "s"} · ${durTxt(u.down_s)} down`;
    const tip = `<b>${label} · ${NC.LV_WORD[level] || "No rating"}</b><br>Watched for ${esc(fmtDur(u.observed_s))}, down for ${esc(durTxt(u.down_s))}` +
      (u.degraded_s ? `<br>Poor quality for ${esc(durTxt(u.degraded_s))} (counts as up)` : "") +
      "<br>Uptime excludes gaps in monitoring and time off Wi-Fi.";
    return `<button type="button" class="rel-period" data-period="${k}" style="--tone:var(--${level})"
      aria-pressed="${period === k}" data-tip="${esc(tip)}"><span>${label}</span><b>${value(p)}</b><small>${esc(sub)}</small></button>`;
  });
  const p = U[period]?.pct, level = tone(p);
  $("#relCard").style.setProperty("--uptime", `var(--${level})`);
  const tiles = $("#relTiles");
  const active = tiles.contains(document.activeElement) && document.activeElement.dataset.period;
  const html = `<div class="rel-dial" role="img" aria-label="${periods[period]} uptime, ${value(p)}, ${NC.LV_WORD[level] || "no rating"}">
    <svg viewBox="0 0 172 172" aria-hidden="true">
      <defs><mask id="relTicks"><circle cx="86" cy="86" r="74" pathLength="100" stroke="white" stroke-width="14" stroke-dasharray=".68 .32" fill="none"/></mask></defs>
      <circle cx="86" cy="86" r="62" stroke="var(--uptime)" stroke-opacity=".18"/>
      <g mask="url(#relTicks)" transform="rotate(-90 86 86)" stroke-width="11">
        <circle cx="86" cy="86" r="74" stroke="var(--line-2)"/>
        <circle cx="86" cy="86" r="74" stroke="var(--uptime)" pathLength="100" stroke-dasharray="${p ?? 0} 100"/>
      </g>
      <path d="M68 55h9l5-10 7 18 5-8h10" stroke="var(--uptime)" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/>
      <text x="86" y="97" class="rel-pct">${value(p)}</text><text x="86" y="117">${periods[period]}</text>
    </svg></div><div class="rel-periods" role="group" aria-label="Uptime period">${buttons.join("")}</div>`;
  if (lastUptime === html) return;
  lastUptime = html;
  tiles.innerHTML = html;
  if (active) tiles.querySelector('[data-period="' + active + '"]')?.focus({preventScroll: true});
}
$("#relTiles").onclick = e => {
  const button = e.target.closest("[data-period]");
  if (!button || button.dataset.period === period) return;
  period = button.dataset.period;
  renderUptime();
};

// Calendar days in the viewer's time zone. A blank day means no recorded starts, not guaranteed uptime.
const dayKey = ts => new Date(ts * 1000).setHours(0, 0, 0, 0);
const dateLabel = day => new Date(day).toLocaleDateString(undefined, {month: "short", day: "numeric"});
const kinds = Object.keys(KIND);
const barColor = k => k === "wifi" ? "accent" : KIND[k][0];
let lastChart = "";
function renderDays() {
  const now = new Date(), incidents = R.incidents || [];
  const days = Array.from({length: 30}, (_, j) => {
    const day = new Date(now.getFullYear(), now.getMonth(), now.getDate() + j - 29).getTime();
    const rows = incidents.filter(i => dayKey(i.start) === day);
    return {day, count: rows.length, counts: kinds.map(k => rows.filter(i => i.kind === k).length)};
  });
  $("#relDays").ncRows = days;
  const peak = Math.max(2, ...days.map(d => d.count));
  const legend = kinds.map(k => `<span><i style="background:var(--${barColor(k)})"></i>${KIND[k][2]}</span>`).join("");
  const bars = days.map(({day, count, counts}) => {
    const parts = counts.map((n, j) => n ? `${n} ${KIND[kinds[j]][2]}` : "").filter(Boolean);
    const title = `${dateLabel(day)} · ${parts.join(" · ") || "No recorded incidents"}`;
    const segments = counts.map((n, j) => n ? `<i style="height:${n * 100 / peak}%;--tone:var(--${barColor(kinds[j])})"></i>` : "").join("");
    return count ? `<button class="rel-day" type="button" data-day="${day}" data-tip="${esc(title)}" aria-label="Show incidents for ${esc(title)}" aria-pressed="${day === selectedDay}">${segments}</button>`
      : `<span class="rel-day" data-tip="${esc(title)}"></span>`;
  }).join("");
  const active = $("#relDays").contains(document.activeElement) && document.activeElement.dataset.day;
  const chart = `<div class="rel-day-key"><b>Incidents by day</b>${legend}</div>
    <div class="rel-plot"><div class="rel-scale" aria-hidden="true"><span>${peak}</span><span>0</span></div>
      <div class="rel-days">${bars}</div></div>
    <div class="rel-day-axis sub">${[0, 7, 14, 21].map(i => `<span style="grid-column:${i + 1}">${esc(dateLabel(days[i].day))}</span>`).join("")}<span>Today</span></div>
    ${incidents.length === 50 ? '<span class="sub">Based on the latest 50 incidents</span>' : ""}`;
  if (chart === lastChart) return;
  lastChart = chart;
  $("#relDays").innerHTML = chart;
  if (active) $("#relDays").querySelector('[data-day="' + active + '"]')?.focus({preventScroll: true});
}
function showLog(day = null) {
  if (!R) return;
  filter = "";
  selectedDay = day;
  pages.inc = 0;
  renderDays();
  renderIncidents();
  jumpTo($("#relLog"));
}
$("#relDays").onclick = e => {
  const bar = e.target.closest("button[data-day]");
  if (bar) showLog(+bar.dataset.day === selectedDay ? null : +bar.dataset.day);
};
$("#relAll").onclick = () => showLog();

// Keep the three lists independent, including their page and any open disclosures, while polling.
function pageOf(key, items, footer, label, redraw) {
  const size = perPage[key], last = Math.max(0, Math.ceil(items.length / size) - 1);
  const index = pages[key] = Math.min(pages[key], last);
  const first = index * size, slice = items.slice(first, first + size);
  if (!last) { footer.replaceChildren(); return slice; }
  if (!footer.childElementCount) {
    footer.innerHTML = `<span class="sub" aria-live="polite"></span>
      <button type="button" aria-label="Previous ${label}">${icon("back")}</button>
      <button type="button" aria-label="Next ${label}">${icon("next")}</button>`;
    const turn = delta => {
      pages[key] += delta;
      redraw();
      const card = footer.closest("section");
      if (card.getBoundingClientRect().top < 60) card.scrollIntoView({block: "start"});
    };
    footer.children[1].onclick = () => turn(-1);
    footer.children[2].onclick = () => turn(1);
  }
  footer.firstElementChild.textContent = `${first + 1}–${first + slice.length} of ${items.length} ${label}`;
  footer.children[1].disabled = !index;
  footer.children[2].disabled = index === last;
  return slice;
}
let lastEvents = "", lastFilters = "";
function renderIncidents() {
  const all = R.incidents || [], filters = $("#relFilters");
  const rows = selectedDay == null ? all : all.filter(i => dayKey(i.start) === selectedDay);
  const buttons = ["", ...kinds].map(k => {
    const n = k ? rows.filter(i => i.kind === k).length : rows.length;
    return `<button type="button" class="fpill" data-kind="${k}" aria-pressed="${k === filter}">${k ? KIND[k][2] : "All"} <span class="cnt">${n}</span></button>`;
  });
  if (selectedDay != null) buttons.unshift(`<button type="button" class="fpill" data-clear-day aria-label="Clear date filter">${esc(dateLabel(selectedDay))} ×</button>`);
  const markup = buttons.join("");
  if (lastFilters !== markup) {
    lastFilters = markup;
    const active = filters.contains(document.activeElement) ? document.activeElement.dataset.kind : null;
    filters.innerHTML = markup;
    if (active != null) filters.querySelector('[data-kind="' + active + '"]')?.focus({preventScroll: true});
  }
  const matches = filter ? rows.filter(i => i.kind === filter) : rows;
  const slice = pageOf("inc", matches, $("#relIncPages"), "incidents", renderIncidents);
  const eventKey = JSON.stringify([slice, all.length, R.timeline?.map(g => g.incident_ids), new Date().toDateString()]);
  if (lastEvents === eventKey) return;
  lastEvents = eventKey;
  const box = $("#relInc");
  const open = new Set([...box.querySelectorAll("details[open]")].map(d => d.dataset.id));
  const activeId = document.activeElement?.closest(".rel-event")?.dataset.id;
  box.innerHTML = slice.map(i => {
    const [tone, name] = KIND[i.kind] || ["muted", i.label];
    const group = (R.timeline || []).findIndex(g => g.incident_ids?.includes(i.id));
    const r = i.radio;
    const radio = r ? [r.endc ? "5G paired" : "4G only", r.lte_sinr != null ? `4G SINR ${r.lte_sinr} dB` : "",
      r.endc && r.nr_sinr != null ? `5G SINR ${r.nr_sinr} dB` : ""].filter(Boolean).join(" · ") : "";
    const latency = i.worst_rtt == null ? "No latency data" : i.worst_rtt >= 2000 ? "No reply" : `Peak ${Math.round(i.worst_rtt)} ms`;
    return `<details class="rel-event" data-id="${i.id}" ${open.has(String(i.id)) ? "open" : ""}>
      <summary data-noterm>
        <span class="rel-symbol" style="--tone:var(--${tone})">${icon(i.kind)}</span>
        <span class="rel-info"><b>${esc(name)} ${i.ongoing ? '<span class="tag">Ongoing</span>' : ""}</b>
          <span class="sub">${esc(when(i.start))}${r ? (r.endc ? " · 5G" : " · 4G only") : ""}</span></span>
        <span class="rel-measure"><b>${esc(durTxt(i.duration_s))}</b><span class="sub">${latency}${i.max_loss ? ` · ${Math.round(i.max_loss)}% loss` : ""}</span></span>
      </summary>
      <div class="rel-more"><p>${esc(KIND_WHY[i.kind] || i.label)}</p>${radio ? `<p>${esc(radio)}</p>` : ""}
        ${group < 0 ? "" : `<button type="button" class="an-link" data-group-index="${group}">View timeline →</button>`}</div>
    </details>`;
  }).join("") || `<p class="sub">${all.length ? "No incidents match this filter." : "No incidents recorded in the last 30 days."}</p>`;
  if (all.length === 50) box.insertAdjacentHTML("beforeend", '<p class="sub">Showing the latest 50 incidents. The outages CSV includes the full 30 days.</p>');
  if (activeId) box.querySelector(`[data-id="${activeId}"] summary`)?.focus({preventScroll: true});
}
$("#relFilters").onclick = e => {
  const btn = e.target.closest("button");
  if (!btn) return;
  if (btn.hasAttribute("data-clear-day")) return showLog();
  filter = btn.dataset.kind;
  pages.inc = 0;
  renderIncidents();
};
$("#relInc").onclick = e => {
  const button = e.target.closest("[data-group-index]");
  if (!button) return;
  const index = +button.dataset.groupIndex;
  pages.group = Math.floor(index / perPage.group);
  renderTimeline();
  const details = $("#relTimeline").children[index % perPage.group];
  details.open = true;
  jumpTo(details.querySelector("summary"));
};

function render() {
  if (!R) return;
  renderUptime();
  renderDays();
  renderIncidents();
  renderWeeklySummary();
  renderTimeline();

  // speed tests: the Speed test page shows the history (speedtest.js); the scheduled-test control stays here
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
  const focusId = document.activeElement?.id;   // the page is redrawn after every change: keep keyboard focus where it was
  const GROUPS = [["Internet", ["outage", "degraded"]], ["Devices", ["new_device", "device_watch", "usage_spike", "behavior"]],
    ["Data and reports", ["quota", "audit"]], ["Security", ["phone_pin"]]];
  const notes = R.notify || [], placed = new Set(GROUPS.flatMap(g => g[1]));
  const rest = notes.filter(n => !placed.has(n.id)).map(n => n.id);
  const row = n => `<div class="set-row"><div class="set-t"><label class="set-name" for="nt-${esc(n.id)}">${esc(n.label)}</label>
      ${n.rule ? `<p>${esc(n.rule)}</p>` : ""}</div>
    <div class="set-ctl"><input type="checkbox" class="sw" role="switch" id="nt-${esc(n.id)}" data-notify="${esc(n.id)}" ${n.on ? "checked" : ""}></div></div>`;
  const group = (title, ids) => {
    const rows = ids.map(id => notes.find(n => n.id === id)).filter(Boolean);
    return rows.length ? `<section class="set-group"><h3 class="set-h">${title}</h3><div class="set-list">${rows.map(row).join("")}</div></section>` : "";
  };
  $("#relNotify").innerHTML = `<section class="set-group"><h3 class="set-h">Windows notifications</h3><div class="set-list"><div class="set-row">
      <div class="set-t"><b class="set-name">Notifications show in Windows</b><p>They come while NetCheck runs, even with this page closed. Choose which events send one below.</p>
        <p class="set-msg" id="notifyMsg" aria-live="polite">${esc(notifyMsg)}</p></div>
      <div class="set-ctl"><button type="button" id="btnNotifyTest">Send a test</button></div></div></div></section>
    ${GROUPS.map(([title, ids]) => group(title, ids)).join("")}${group("Other", rest)}
    <section class="set-group"><h3 class="set-h">Automatic router recovery</h3><div class="set-list"><div class="set-row">
      <div class="set-t"><label class="set-name" for="arMin">Restart the router after the internet is down for</label>
        <p>Only when the router still answers but the mobile network doesn't (“Internet down”). At most once every 2 hours.
          Everyone loses internet for about 2 minutes while it restarts.${AR.last ? ` Last automatic restart: ${esc(when(AR.last))}.` : ""}</p></div>
      <div class="set-ctl"><select id="arMin">${[[0, "Never (off)"], [5, "5 min"], [10, "10 min"], [15, "15 min"], [30, "30 min"]].map(([v, l]) => `<option value="${v}" ${+AR.minutes === v ? "selected" : ""}>${l}</option>`).join("")}</select></div>
    </div></div></section>`;
  if (focusId && document.getElementById(focusId)) document.getElementById(focusId).focus();
  $("#arMin").onchange = async e => {
    try {
      await api("/api/autorecover", {method: "POST", body: JSON.stringify({minutes: +e.target.value})});
      NC.toast(+e.target.value ? `Auto-recovery set to ${e.target.value} min` : "Automatic recovery turned off");
      load();
    } catch (err) { NC.toast("Couldn't save recovery setting: " + err.message, {tone: "error"}); load(); }
  };
  document.querySelectorAll("[data-notify]").forEach(cb => cb.onchange = async () => {
    const id = cb.id;
    NC.motion.toggle.pending(cb);
    try {
      await api("/api/notify/settings", {method: "POST", body: JSON.stringify({id: cb.dataset.notify, on: cb.checked})});
      NC.toast("Notification preference saved");
      await load();  // redraws the list; the ring then goes on the new switch
      NC.motion.toggle.settle("#" + id, true);
    } catch (err) { cb.checked = !cb.checked; NC.toast("Couldn't save setting: " + err.message, {tone: "error"}); NC.motion.toggle.settle(cb, false); }
  });
  $("#btnNotifyTest").onclick = async e => { const b = e.target; b.disabled = true; b.classList.add("spin");
    try { await api("/api/notify/test", {method: "POST"}); notifyMsg = "Sent. Check the Windows notifications corner."; NC.toast("Test notification sent"); }
    catch (err) { notifyMsg = err.message; NC.toast("Notification failed: " + err.message, {tone: "error"}); }
    b.disabled = false; b.classList.remove("spin"); $("#notifyMsg").textContent = notifyMsg; $("#notifyMsg").classList.toggle("is-err", !notifyMsg.startsWith("Sent")); };

  renderAlerts();
}

// Each strip spans the actual group time range. Keep the most severe reading in each time slot.
function timelineStrip(group) {
  const track = make("span", "tl-track");
  const events = group.events || [], slots = new Map();
  const line = make("span", "tl-line");
  line.setAttribute("aria-hidden", "true");
  const palette = ["muted", "warning", "serious", "critical"];
  const duration = group.end - group.start;
  for (const event of events) {
    const pos = duration > 0 ? Math.max(0, Math.min(1, (event.time - group.start) / duration)) : .5;
    const slot = Math.round(pos * 32);
    const level = Math.max(0, palette.indexOf(event.severity));
    slots.set(slot, Math.max(slots.get(slot) || 0, level));
  }
  for (const [slot, level] of slots) {
    const mark = make("i");
    mark.style.left = (slot / 32 * 100) + "%";
    mark.style.height = (7 + 5 * level) + "px";
    mark.style.color = `var(--${palette[level]})`;
    mark.style.backgroundColor = "currentColor";
    line.append(mark);
  }
  track.append(line, make("span", "sub", `${events.length} event${events.length === 1 ? "" : "s"}`));
  return track;
}

const openGroups = new Set();
let lastTimeline = "";
function renderTimeline() {
  const el = $("#relTimeline");
  const groups = pageOf("group", R.timeline || [], $("#relGroupPages"), "timelines", renderTimeline);
  const signature = JSON.stringify(groups);
  if (signature === lastTimeline) return;
  lastTimeline = signature;
  el.replaceChildren();
  if (!groups.length) {
    el.append(make("p", "sub", "No related event groups yet."));
    return;
  }
  const causes = {router_overload: "Router overload", router_restart: "Router restart", wifi_link: "Wi-Fi link",
    lte_fallback: "5G fell back to 4G", cell_switching: "5G cell switching", weak_signal: "Weak 5G signal",
    busy_network: "Busy connection", pc_side: "This PC", not_explained: "No local cause found"};
  const tones = {critical: "critical", serious: "serious", warning: "warning", info: ""};
  groups.forEach(group => {
    const details = make("details", "tl-group");
    details.open = openGroups.has(group.id);
    details.ontoggle = () => {
      if (details.isConnected) details.open ? openGroups.add(group.id) : openGroups.delete(group.id);
    };
    const summary = make("summary", "");
    summary.append(make("span", "dot" + (group.component === "router" ? " serious" : "")));
    const title = make("span", "tl-title");
    const component = group.component || "Connection";
    const heading = make("b", "", component[0].toUpperCase() + component.slice(1));
    if (group.repeat_count > 1) heading.append(make("span", "tag", "Similar pattern ×" + Number(group.repeat_count)));
    title.append(heading);
    const ids = (group.incident_ids || []).map(id => "#" + id).join(", ");
    const sameDay = dayKey(group.start) === dayKey(group.end);
    const end = sameDay ? new Date(group.end * 1000).toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"}) : when(group.end);
    const range = when(group.start) + (group.end > group.start ? " – " + end : "");
    title.append(make("span", "tl-meta", range + (ids ? " · " + ids : "")));
    summary.append(title, timelineStrip(group));
    details.append(summary);

    const verdict = group.verdict || {};
    const verdictBox = make("div", "tl-verdict");
    const verdictLine = make("div", "");
    verdictLine.append(make("b", "", verdict.cause ? (causes[verdict.cause] || verdict.cause) : "No saved investigation yet"));
    verdictLine.append(make("span", "tag", verdict.confidence || "undetermined"));
    verdictBox.append(verdictLine);
    if (verdict.reasons && verdict.reasons.length) verdictBox.append(make("div", "tl-meta", verdict.reasons[0]));
    const uncertain = (group.uncertain || []).slice(0, 3);
    if (uncertain.length) {
      const note = make("div", "tl-uncertain");
      note.append(make("b", "", "Still uncertain · "));
      note.append(document.createTextNode(uncertain.join(" · ")));
      verdictBox.append(note);
    }
    if (group.narrative) {
      const aiWritten = group.narrative_source === "ollama";
      const meta = {source: group.narrative_source, reason: aiWritten ? "accepted" : "rules_only"};
      verdictBox.append(window.NCAI ? NCAI.block(group.narrative, meta)
        : make("div", `tl-meta tl-narrative${aiWritten ? " ai-written" : ""}`, group.narrative));
      const row = make("div", "tl-feedback");
      if (group.narrative_id) addNarratorFeedback(row, group.narrative_id, group.narrative,
        group.narrative_facts || group.group_summary_facts || {});
      verdictBox.append(row);
    }
    details.append(verdictBox);

    const list = make("ol", "tl-events");
    const allEvents = group.events || [];
    const appendEvent = event => {
      const item = make("li", "tl-event");
      const time = make("time", "", when(event.time));
      const severity = tones[event.severity] || "";
      item.append(time, make("span", "dot" + (severity ? " " + severity : "")));
      const text = make("span", "");
      text.append(make("span", "tag", (event.category || "event").replaceAll("_", " ")));
      text.append(document.createTextNode(" " + (event.summary || event.metric || "Event recorded")));
      item.append(text);
      list.append(item);
    };
    allEvents.slice(0, 12).forEach(appendEvent);
    details.append(list);
    if (allEvents.length > 12) {
      const more = make("button", "tl-more", `Show all ${allEvents.length} events`);
      more.type = "button";
      more.setAttribute("aria-expanded", "false");
      more.onclick = () => {
        const expand = list.childElementCount === 12;
        if (expand) allEvents.slice(12).forEach(appendEvent);
        else [...list.children].slice(12).forEach(item => item.remove());
        more.setAttribute("aria-expanded", String(expand));
        more.textContent = expand ? "Show fewer events" : `Show all ${allEvents.length} events`;
        if (!expand) jumpTo(summary);
      };
      details.append(more);
    }

    const actions = make("div", "tl-actions");
    (group.actions || []).forEach(action => {
      if (!action || typeof action.href !== "string" || !action.href.startsWith("/") || action.href.startsWith("//")) return;
      const link = make("a", "btnlink", action.label || "Open");
      link.href = action.href;
      actions.append(link);
    });
    details.append(actions);
    el.append(details);
  });
  el.onclick = e => submitNarratorFeedback(e);
}

let lastSummary = "";
function renderWeeklySummary() {
  const el = $("#relWeekSummary");
  const overview = NC.data.aiSummary;
  const summary = R?.summary?.text ? R.summary : overview;
  if (!summary?.text) { el.replaceChildren(); lastSummary = ""; return; }
  const meta = overview?.text === summary.text ? overview.narrator : null;
  const signature = JSON.stringify([summary, meta]);
  if (signature === lastSummary) return;
  lastSummary = signature;
  const expanded = el.querySelector("details")?.open;
  const lead = make("p", "rel-ai-lead", summary.text);
  if (summary.source === "ollama") lead.prepend(NCAI.badge(meta || summary));
  el.replaceChildren(lead);
  const tools = make("div", "rel-ai-tools");
  const facts = summary.facts || {}, current = facts.current || {};
  const reason = meta?.reason && NCAI.detail(meta);
  if (current.incident_count != null || reason) {
    const details = make("details");
    details.open = !!expanded;
    details.append(make("summary", "", "Weekly breakdown"));
    if (current.incident_count != null) {
      details.append(make("p", "sub", `${current.incident_count} incident${current.incident_count === 1 ? "" : "s"} in the last 7 days`));
      const list = make("ul");
      const strip = make("div", "rel-causes");
      const causes = Object.entries(current.cause_counts || {}).sort((a, b) => b[1] - a[1]);
      for (const [i, [cause, count]] of causes.entries()) {
        const color = `var(--cat-${[7, 1, 3, 4, 5, 2, 6][i] || "o"})`;
        const label = `${count} × ${cause.replaceAll("_", " ")}`;
        const segment = make("span");
        segment.style.flex = String(count);
        segment.style.backgroundColor = color;
        segment.dataset.tip = esc(label);
        const item = make("li", "", label);
        item.style.setProperty("--cause", color);
        list.append(item);
        strip.append(segment);
      }
      if (list.childElementCount) {
        strip.setAttribute("aria-hidden", "true");
        el.append(strip);
        details.append(list);
      }
      if (facts.time_without_internet_or_bad_connection) details.append(make("p", "sub", facts.time_without_internet_or_bad_connection));
    }
    if (reason) details.append(make("p", "sub", reason));
    tools.append(details);
  }
  if (summary.id) {
    const feedback = make("div", "tl-feedback");
    addNarratorFeedback(feedback, summary.id, summary.text, facts);
    tools.append(feedback);
  }
  if (tools.childElementCount) el.append(tools);
  el.onclick = submitNarratorFeedback;
}
NC.on(key => { if (key === "aiSummary") renderWeeklySummary(); });

const savedFeedback = new Map();
function addNarratorFeedback(row, id, text, facts) {
  if (savedFeedback.get(String(id)) === text) { row.append(make("span", "sub", "Feedback saved")); return; }
  row.append(make("span", "sub", "Helpful?"));
  for (const [vote, label, aria] of [[1, "up", "Helpful explanation"], [-1, "downVote", "Unhelpful explanation"]]) {
    const button = document.createElement("button");
    button.type = "button"; button.innerHTML = icon(label); button.title = aria; button.setAttribute("aria-label", aria);
    button.dataset.narratorFeedback = String(id); button.dataset.vote = String(vote);
    button.dataset.narratorText = String(text || ""); button.dataset.narratorFacts = JSON.stringify(facts || {});
    row.append(button);
  }
}

async function submitNarratorFeedback(event) {
  const button = event.target.closest("[data-narrator-feedback]");
  if (!button || button.disabled) return;
  const row = button.parentElement;
  const lock = disabled => row.querySelectorAll("button").forEach(b => { b.disabled = disabled; });
  lock(true);
  try {
    await api(`/api/investigations/${encodeURIComponent(button.dataset.narratorFeedback)}/narrator-feedback`, {
      method: "POST", body: JSON.stringify({vote: +button.dataset.vote,
        text: button.dataset.narratorText || "", facts: JSON.parse(button.dataset.narratorFacts || "{}")}),
    });
    savedFeedback.set(button.dataset.narratorFeedback, button.dataset.narratorText);
    row.replaceChildren(make("span", "sub", "Feedback saved"));
  } catch (error) {
    lock(false);
    NC.toast("Couldn't save feedback. " + error.message, {tone: "error"});
  }
}

function renderAlerts() {
  const al = pageOf("alert", R.alerts || [], $("#relAlertPages"), "alerts", renderAlerts);
  $("#relAlerts").innerHTML = al.map(a => `<div class="rel-alert"><span class="dot ${CAT_DOT[a.category] || ""}"></span>
      <div><b>${esc(a.title)}</b> <time class="sub" title="${esc(when(a.ts))}">${esc(ago(a.ts))}</time>
      <p>${esc(a.body)}</p>${a.error ? `<div class="err">Windows notification failed: ${esc(a.error)}</div>` : !a.toast ? '<div class="sub">Logged only. Notifications are off for this type.</div>' : ""}</div></div>`).join("")
    || '<p class="sub">No alerts yet.</p>';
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

// ---------- stability: router restarts and NetCheck crashes (PC crash, sleep and gap tracking is not shown: this app watches the router) ----------
function renderStab(S) {
  const el = $("#relStab"); if (!el) return;
  const C = S.counts;
  const chip = (label, val, sub, tone = "") => `<div class="tile"><div class="sub">${label}</div><div class="big" style="font-size:19px;${tone ? `color:var(--${tone})` : ""}">${val}</div><div class="sub">${sub}</div></div>`;
  const items = [
    ...(S.events || []).filter(e => e.source === "router" && e.kind === "reboot").map(e => ({ts: e.ts, dot: (e.data.cause || "").startsWith("unexpected") ? "serious" : "", text: `<b>Router restarted.</b> ${esc(e.detail)}`})),
    ...(S.events || []).filter(e => e.source === "netcheck").map(e => ({ts: e.ts, dot: "critical", text: `<b>NetCheck stopped unexpectedly.</b> ${esc(e.detail)}`})),
  ].sort((a, b) => b.ts - a.ts);
  el.innerHTML = `<div class="stab-chips">
      ${chip("Router restarts", C.router_reboots, `${C.router_requested} requested · ${C.router_unexpected} on its own`, C.router_unexpected ? "serious" : "")}
      ${chip("NetCheck crashes", C.netcheck_crashes, "tracked from now on", C.netcheck_crashes ? "critical" : "")}
    </div>
    ${items.length ? `<ul class="stab-list">${items.slice(0, 10).map(i => `<li><span class="dot ${i.dot}"></span><div>${i.text} <span class="sub">${esc(when(i.ts))}</span></div></li>`).join("")}</ul>`
      : `<p class="sub">No router restarts in the last 30 days.</p>`}
    <p class="note">Router restarts come from its uptime, read every minute; NetCheck crashes are written to <code>data/crash.log</code>.</p>`;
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
      : {level: "critical", text: c.kind === "wifi" ? "Wi-Fi link lost" : "Internet down"});
  } catch (e) { $("#relMeta").textContent = "couldn't load: " + e.message; }
  try { H = await api("/api/router/health"); renderHealth(); } catch {}
  clearTimeout(load.t); load.t = setTimeout(load, R && R.current ? 10000 : 30000);
}
NC.onWidth(document.querySelectorAll('.module[data-mod="reliability"] > [data-v]'), renderHealth);
load();
})();
