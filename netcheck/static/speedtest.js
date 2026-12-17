// NetCheck speed test page: a live dual-ring gauge fed by the server's byte counter (/api/speedtest/progress), the result with
// latency and latency under load, and the history of earlier tests (/api/speedtests). Uses $, esc, api, fmtB from index.html.
(() => {
const NS = "http://www.w3.org/2000/svg";
const CX = 190, CY = 190, R_DOWN = 158, R_UP = 128, SWEEP = 0.75;  // a 270° dial: two rings, download outside and upload inside
const NICE = [10, 25, 50, 100, 250, 500, 1000];
const f1 = v => v == null ? "–" : v >= 100 ? String(Math.round(v)) : (Math.round(v * 10) / 10).toFixed(1);
const ms0 = v => v == null ? "–" : String(Math.round(v));
const med = a => { const s = a.filter(v => v != null).sort((x, y) => x - y); return s.length ? (s.length % 2 ? s[(s.length - 1) / 2] : (s[s.length / 2 - 1] + s[s.length / 2]) / 2) : null; };
const when = ts => new Date(ts * 1000).toLocaleString([], {day: "numeric", month: "short", hour: "2-digit", minute: "2-digit"});
const radioTxt = r => !r ? "" : r.endc ? "5G paired" : "4G only";

let tests = [], last = null, scaleMax = 50, running = false, watching = false, busy = false;
let trace = [], live = {phase: "idle", rate: 0};
let prev = null, poll = null, t0run = null, doneDown = null, said = "";
// the live number changes every 300 ms, so screen readers are told only when the phase changes and when the result is in
const announce = t => { const el = $("#stStatus"); if (el && t !== said) { said = t; el.textContent = t; } };

const root = $("#stHero");
if (!root) return;

// ---------------------------------------------------------------- gauge
const scale = v => Math.pow(Math.max(0, Math.min(1, v / scaleMax)), 0.55);  // a power curve gives slow links room on the dial
const pt = (r, p) => { const a = (135 + 270 * p) * Math.PI / 180; return [CX + r * Math.cos(a), CY + r * Math.sin(a)]; };
function buildGauge() {
  const g = $("#stGauge");
  const ring = (cls, r) => `<circle class="st-ring ${cls}" cx="${CX}" cy="${CY}" r="${r}" pathLength="100" stroke-dasharray="${SWEEP * 100} 100" transform="rotate(135 ${CX} ${CY})"/>`;
  const val = (id, cls, r) => `<circle id="${id}" class="st-val ${cls}" cx="${CX}" cy="${CY}" r="${r}" pathLength="100" stroke-dasharray="0 100" transform="rotate(135 ${CX} ${CY})"/>`;
  const ticks = NICE.filter(v => v <= scaleMax).map(v => {
    const p = scale(v), [x1, y1] = pt(R_DOWN + 12, p), [x2, y2] = pt(R_DOWN + 19, p), [tx, ty] = pt(R_DOWN + 30, p);
    return `<line class="st-tick" x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}"/><text class="st-tl" x="${tx}" y="${ty}" text-anchor="middle" dominant-baseline="middle">${v}</text>`;
  }).join("");
  const notch = (id, r) => `<line id="${id}" class="st-notch" x1="0" y1="0" x2="0" y2="0" hidden/>`;
  g.innerHTML = ring("st-track", R_DOWN) + ring("st-track", R_UP) + `<text class="st-tl" x="${pt(R_DOWN + 30, 0)[0]}" y="${pt(R_DOWN + 30, 0)[1] + 4}" text-anchor="middle" dominant-baseline="middle">0</text>` + ticks +
    val("stArcD", "d", R_DOWN) + val("stArcU", "u", R_UP) + notch("stMedD") + notch("stMedU");
}
function setArc(id, v) {
  const el = $("#" + id); if (!el) return;
  el.setAttribute("stroke-dasharray", `${(v == null ? 0 : scale(v) * SWEEP * 100).toFixed(2)} 100`);
  el.style.opacity = v ? 1 : 0;  // a round cap would draw a dot even at zero length
}
function setNotch(id, r, v) {
  const el = $("#" + id); if (!el) return;
  if (v == null) { el.hidden = true; return; }
  const p = scale(v), [x1, y1] = pt(r - 11, p), [x2, y2] = pt(r + 11, p);
  Object.entries({x1, y1, x2, y2}).forEach(([k, n]) => el.setAttribute(k, n.toFixed(1))); el.hidden = false;
}
function niceMax(v) { return NICE.find(n => n >= v) || NICE.at(-1); }
function fitScale() {
  const best = Math.max(0, ...tests.map(t => Math.max(t.down_mbps || 0, t.up_mbps || 0)), last ? last.download.mbps : 0);
  const m = niceMax(Math.max(20, best * 1.15));
  if (m !== scaleMax) { scaleMax = m; buildGauge(); paintResult(); }
}

// ---------------------------------------------------------------- the centre readout and the tiles
function setCenter(phase, num, unit) {
  $("#stPhase").textContent = phase; $("#stNum").textContent = num; $("#stUnit").textContent = unit || "";
}
function delta(v, ref, better) {
  if (v == null || ref == null || !ref) return "";
  const p = (v / ref - 1) * 100; if (Math.abs(p) < 3) return `<span class="sub">about your median</span>`;
  const good = better === "high" ? p > 0 : p < 0;
  return `<span class="${good ? "st-up" : "st-down"}">${p > 0 ? "▲" : "▼"} ${Math.abs(p).toFixed(0)}%</span> <span class="sub">vs median</span>`;
}
// g = NC.zoneOf(...): adds the status word, a tint when it isn't good and the good/fair/poor gauge (same limits as the Connection page)
function tile(label, val, unit, extra, cls = "", g = null) {
  const tn = g && g.level ? NC.toneOf(g.level) : "";
  return `<div class="st-tile ${cls}"${tn ? ` data-tone="${tn}"` : ""}>${tn ? `<div class="st-lb2"><span class="sub">${label}</span><b>${NC.LV_WORD[tn]}</b></div>` : `<div class="sub">${label}</div>`}<div class="st-tv">${val}<small>${unit}</small></div><div class="st-td">${extra || "&nbsp;"}</div>${tn ? NC.gauge(g, false) : ""}</div>`;
}
function grade(add) { return add < 30 ? ["A", "good"] : add < 60 ? ["B", "good"] : add < 150 ? ["C", "warning"] : add < 300 ? ["D", "serious"] : ["F", "critical"]; }
const GRADE_TXT = {A: "Calls and games stay smooth even while the line is busy.", B: "Mostly smooth; a heavy download adds a small delay.",
  C: "Noticeable delay while someone downloads or uploads.", D: "Calls and games will lag whenever the line is busy.", F: "Calls and games will stutter whenever anyone downloads or uploads."};

function paintResult() {
  const r = last; if (!r) return;
  const d = r.download.mbps, u = r.upload.mbps, p = r.ping || {}, ld = r.loaded || {};
  const H = tests.filter(t => t.at !== r.at);  // the other tests
  const md = med(H.map(t => t.down_mbps)), mu = med(H.map(t => t.up_mbps)), mp = med(H.map(t => t.ping_ms ?? t.rtt));
  setArc("stArcD", d); setArc("stArcU", u);
  $("#stGauge").setAttribute("aria-label", `Speed test dial: download ${f1(d)} and upload ${f1(u)} megabits per second`);
  setNotch("stMedD", R_DOWN, md); setNotch("stMedU", R_UP, mu);
  if (!running) setCenter("Download", f1(d), "Mb/s");
  root.ncTest = r;
  $("#stWhen").textContent = `${when(r.at)} · used ${fmtB(r.download.bytes + r.upload.bytes)}`;
  $("#stTiles").innerHTML =
    tile("Download", f1(d), "Mb/s", delta(d, md, "high"), "d") + tile("Upload", f1(u), "Mb/s", delta(u, mu, "high"), "u") +
    tile("Ping", ms0(p.ms), "ms", delta(p.ms, mp, "low"), "", NC.zoneOf(p.ms, 80, 200)) + tile("Jitter", ms0(p.jitter), "ms", `<span class="sub">spread between pings</span>`, "", NC.zoneOf(p.jitter, 30, 60));
  const base = p.ms, worst = Math.max(ld.down_ms || 0, ld.up_ms || 0);
  if (base != null && worst) {
    const add = worst - base, [g, tone] = grade(add), top = Math.max(base, ld.down_ms || 0, ld.up_ms || 0);
    const bar = (label, v) => v == null ? "" : `<div class="st-lb"><span>${label}</span><span class="qbar"><i style="width:${Math.max(3, 100 * v / top).toFixed(1)}%;background:var(--${v > base * 1.5 + 20 ? (add >= 150 ? "critical" : "warning") : "good"})"></i></span><b>${ms0(v)} ms</b></div>`;
    $("#stLag").innerHTML = `<div class="st-lag-head"><span class="st-grade ${tone}">${g}</span><div><b>Lag under load</b> <span class="sub">+${ms0(add)} ms at worst</span><div class="sub">${GRADE_TXT[g]}</div></div></div>
      <div class="st-lbars">${bar("Idle", base)}${bar("While downloading", ld.down_ms)}${bar("While uploading", ld.up_ms)}</div>`;
  } else $("#stLag").innerHTML = "";
  paintCapacity();
}

// ---------------------------------------------------------------- the throughput trace of the run
function paintTrace() {
  const el = $("#stTrace"); if (!trace.length) { el.innerHTML = ""; el.parentElement.hidden = true; return; }
  el.parentElement.hidden = false;
  const W = Math.max(el.clientWidth || 0, 320), H = 92, pl = 4, pr = 4, pt_ = 6, pb = 16, iw = W - pl - pr, ih = H - pt_ - pb;
  const T = Math.max(1, trace.at(-1).t), mx = Math.max(1, ...trace.map(s => s.v)) * 1.1;
  const x = t => pl + iw * t / T, y = v => pt_ + ih * (1 - v / mx);
  const seg = ph => trace.filter(s => s.ph === ph);
  const area = (ph, col) => { const a = seg(ph); if (a.length < 2) return "";
    const d = a.map((s, i) => `${i ? "L" : "M"}${x(s.t).toFixed(1)} ${y(s.v).toFixed(1)}`).join(" ");
    return `<path d="${d} L${x(a.at(-1).t).toFixed(1)} ${y(0)} L${x(a[0].t).toFixed(1)} ${y(0)}Z" fill="${col}" opacity=".16"/><path d="${d}" fill="none" stroke="${col}" stroke-width="2" stroke-linejoin="round"/>`; };
  const dEnd = seg("download").at(-1);
  el.setAttribute("viewBox", `0 0 ${W} ${H}`); el.setAttribute("width", W);
  el.innerHTML = `<line x1="${pl}" x2="${W - pr}" y1="${y(0)}" y2="${y(0)}" stroke="var(--line)"/>` + area("download", "var(--down)") + area("upload", "var(--up)") +
    (dEnd ? `<line x1="${x(dEnd.t)}" x2="${x(dEnd.t)}" y1="${pt_}" y2="${y(0)}" stroke="var(--line-2)" stroke-dasharray="3 3"/>` : "") +
    `<text class="axis" x="${pl}" y="${H - 3}">download</text>` + (seg("upload").length ? `<text class="axis" x="${x(dEnd ? dEnd.t : 0) + 6}" y="${H - 3}">upload</text>` : "") +
    `<text class="axis" x="${W - pr}" y="${pt_ + 8}" text-anchor="end">peak ${f1(Math.max(...trace.map(s => s.v)))} Mb/s</text>`;
}

// ---------------------------------------------------------------- running a test
const PHASE_TXT = {ping: "Latency", download: "Download", upload: "Upload"};
function onProgress(p) {
  const now = p.now, ph = p.phase;
  if (ph === "idle") return false;
  live.phase = ph;
  if (t0run == null) t0run = now;
  if (!prev || prev.ph !== ph) { prev = {ph, hist: []}; announce(`Measuring ${ph === "ping" ? "latency" : ph}`); }
  prev.hist.push([now, p.bytes]);
  while (prev.hist.length > 2 && now - prev.hist[0][0] > 1.2) prev.hist.shift();
  const [t0, b0] = prev.hist[0], dt = now - t0;
  if (ph === "upload" && doneDown == null) doneDown = Math.max(0, ...trace.filter(s => s.ph === "download").slice(-6).map(s => s.v)) ? med(trace.filter(s => s.ph === "download").slice(-8).map(s => s.v)) : 0;
  const rate = dt > 0.25 ? (p.bytes - b0) * 8 / dt / 1e6 : live.rate;
  live.rate = live.rate ? live.rate * 0.4 + rate * 0.6 : rate;  // a little smoothing, the counter arrives in steps
  const root_ = root.classList; root_.add("is-running"); root_.toggle("is-ping", ph === "ping");
  if (ph === "ping") setCenter("Latency", p.ping_ms == null ? "…" : ms0(p.ping_ms), p.ping_ms == null ? "" : "ms");
  else {
    if (live.rate > scaleMax * 0.92) { scaleMax = niceMax(live.rate * 1.25); buildGauge(); }  // a faster link than any earlier test: widen the dial
    setCenter(PHASE_TXT[ph], f1(live.rate), "Mb/s");
    setArc(ph === "download" ? "stArcD" : "stArcU", live.rate);
    if (ph === "upload") setArc("stArcD", doneDown ?? 0);
    trace.push({ph, t: now - t0run, v: live.rate}); paintTrace();
  }
  return true;
}
async function tick() {
  try {
    const p = await api("/api/speedtest/progress");
    if (onProgress(p)) { if (!busy) { busy = true; setBtn(true); } return; }
  } catch {}
}
// the button follows the test's real state (a request in flight, or the backend's own progress poll); the speed test reports
// no overall fraction, so it shows an indeterminate fill, and the dial above it is the measurement
const pb = NC.motion.progress($("#btnSpeed"), {labels: {running: "Testing…", completed: "Done", failed: "Failed"}});
NC.motion.magnetic($("#btnSpeed"));
$("#btnSpeed .mo-in").insertAdjacentHTML("afterbegin", `<span class="icon-swap" aria-hidden="true">
  <svg data-glyph="idle" viewBox="0 0 24 24"><path d="m9 5 11 7-11 7z"/></svg>
  <svg data-glyph="active" viewBox="0 0 24 24"><path d="M3 12h4l3-6 4 12 3-6h4"/></svg>
</span>`);
function setBtn(on, outcome) {
  if (on) { if (pb.state !== "running") pb.set("running", {detail: "Measuring download, upload and ping. This uses mobile data."}); }
  else pb.set(outcome === "ok" ? "completed" : outcome === "fail" ? "failed" : "idle", {detail: outcome === "ok" ? "Speed test finished" : "The speed test failed"});
}
function startPolling() { stopPolling(); poll = setInterval(tick, 300); }
function stopPolling() { clearInterval(poll); poll = null; }
async function finish(res, failed) {
  running = false; busy = false; stopPolling(); prev = null; t0run = null; live = {phase: "idle", rate: 0};
  root.classList.remove("is-running", "is-ping"); setBtn(false, failed ? "fail" : res ? "ok" : null);
  if (res) last = res;
  await loadTests(); fitScale(); paintResult(); paintTrace();
  if (last) { const p = last.ping || {}; announce(`Speed test finished. Download ${f1(last.download.mbps)}, upload ${f1(last.upload.mbps)} megabits per second${p.ms != null ? `, ping ${ms0(p.ms)} milliseconds` : ""}.`); }
}
async function run() {
  if (running || busy) return;
  running = true; busy = true; trace = []; prev = null; t0run = null; doneDown = null; live = {phase: "idle", rate: 0};
  setBtn(true); root.classList.add("is-running"); setArc("stArcD", 0); setArc("stArcU", 0);
  setCenter("Starting", "…", ""); $("#stLag").innerHTML = ""; paintTrace();
  startPolling();
  const [d, u] = $("#speedCap").value.split(",").map(Number);
  try {
    const res = await api("/api/speedtest", {method: "POST", body: JSON.stringify({max_mb_down: d, max_mb_up: u})});
    await finish(res);
  } catch (e) {
    await finish(null, true); setCenter("Failed", "–", ""); NC.toast("Speed test failed: " + e.message, {tone: "error"});
  }
}
// a test started elsewhere (the scheduled one, another browser) shows up here too
async function watch() {
  if (running || document.hidden || $('.module[data-mod="connection"]').hidden) return;  // nothing to watch for a page nobody is looking at
  try {
    const p = await api("/api/speedtest/progress");
    if (p.phase !== "idle" && !poll) { busy = true; trace = []; prev = null; t0run = null; doneDown = null; setBtn(true); startPolling(); }
    else if (p.phase === "idle" && poll && !running) { await finish(null); }
  } catch {}
}

// ---------------------------------------------------------------- history
async function loadTests() {
  try { tests = (await api("/api/speedtests?limit=300")).tests || []; } catch { return; }
  const t = tests[0];
  if (!last && t) last = {download: {mbps: t.down_mbps, bytes: 0}, upload: {mbps: t.up_mbps, bytes: t.bytes},
    ping: t.ping_ms != null ? {ms: t.ping_ms, jitter: t.jitter_ms} : (t.rtt != null ? {ms: t.rtt, jitter: null} : {}),
    loaded: {down_ms: t.load_down_ms, up_ms: t.load_up_ms}, at: t.at};
  paintHistory(); paintCompare(); paintTable(); paintCapacity();
}
function paintHistory() {
  const el = $("#stChart"); if (!el) return;
  const month = Date.now() / 1000 - 30 * 86400, T = tests.filter(t => t.at >= month).slice().reverse();
  el.ncRows = T;
  $("#stHistMeta").textContent = T.length ? `${T.length} test${T.length === 1 ? "" : "s"}` : "";
  if (T.length < 1) { el.innerHTML = `<p class="sub" style="margin:8px 0">No tests in the last 30 days.</p>`; return; }
  const W = Math.max(el.clientWidth, 320), H = 230, pl = 44, pr = 12, pt_ = 12, pb = 26, iw = W - pl - pr, ih = H - pt_ - pb;
  const t0 = month, t1 = Date.now() / 1000, mx = niceMax(Math.max(10, ...T.map(t => Math.max(t.down_mbps, t.up_mbps))) * 1.1);
  const x = t => pl + iw * (t - t0) / (t1 - t0), y = v => pt_ + ih * (1 - v / mx);
  const grid = [0, 0.5, 1].map(f => { const v = mx * f; return `<line x1="${pl}" x2="${W - pr}" y1="${y(v)}" y2="${y(v)}" stroke="var(--line)"/><text class="axis" x="${pl - 6}" y="${y(v) + 4}" text-anchor="end">${f1(v)}</text>`; }).join("");
  const days = [0, 7, 14, 21, 28].map(k => { const t = t1 - k * 86400; return `<text class="axis" x="${x(t)}" y="${H - 6}" text-anchor="${k === 28 ? "start" : k === 0 ? "end" : "middle"}">${k === 0 ? "now" : new Date(t * 1000).toLocaleDateString([], {day: "numeric", month: "short"})}</text>`; }).join("");
  const series = (key, col) => { const pts = T.filter(t => t[key] != null);
    return (pts.length > 1 ? `<path d="${pts.map((t, i) => `${i ? "L" : "M"}${x(t.at).toFixed(1)} ${y(t[key]).toFixed(1)}`).join(" ")}" fill="none" stroke="${col}" stroke-width="2" opacity=".55"/>` : "") +
      pts.map(t => `<circle cx="${x(t.at).toFixed(1)}" cy="${y(t[key]).toFixed(1)}" r="4.5" fill="${t.radio && !t.radio.endc ? "var(--surface)" : col}" stroke="${col}" stroke-width="2"/>`).join(""); };
  const medl = (key, col, label) => { const m = med(T.map(t => t[key])); return m == null ? "" : `<line x1="${pl}" x2="${W - pr}" y1="${y(m)}" y2="${y(m)}" stroke="${col}" stroke-dasharray="4 4" opacity=".6"/><text class="axis" x="${W - pr}" y="${y(m) - 4}" text-anchor="end" fill="${col}">${label} median ${f1(m)}</text>`; };
  const hits = T.map(t => `<circle cx="${x(t.at).toFixed(1)}" cy="${Math.min(y(t.down_mbps), y(t.up_mbps)).toFixed(1)}" r="14" fill="transparent" data-tip="${esc(tipFor(t))}"/>`).join("");
  el.innerHTML = `<svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" role="img" aria-label="Download and upload speed of each test in the last 30 days. The same figures are in the recent tests table below.">${grid}${days}${medl("down_mbps", "var(--down)", "↓")}${medl("up_mbps", "var(--up)", "↑")}${series("up_mbps", "var(--up)")}${series("down_mbps", "var(--down)")}${hits}</svg>
    <div class="legend"><span><i style="background:var(--down)"></i>Download</span><span><i style="background:var(--up)"></i>Upload</span><span class="sub">Mb/s · filled dot = 5G attached, hollow = 4G only</span></div>`;
}
function tipFor(t) {
  const lag = Math.max(t.load_down_ms || 0, t.load_up_ms || 0);
  return `<b>${when(t.at)}</b>${t.auto ? " (scheduled)" : ""}<br>↓ ${f1(t.down_mbps)} · ↑ ${f1(t.up_mbps)} Mb/s<br>ping ${ms0(t.ping_ms ?? t.rtt)} ms${t.jitter_ms != null ? ` · jitter ${ms0(t.jitter_ms)} ms` : ""}` +
    (lag ? `<br>under load ${ms0(lag)} ms` : "") + (t.radio ? `<br>${radioTxt(t.radio)}${t.radio.lte_sinr != null ? ` · 4G SINR ${t.radio.lte_sinr} dB` : ""}${t.radio.nr_sinr != null && t.radio.endc ? ` · 5G ${t.radio.nr_sinr} dB` : ""}` : "");
}
function paintCompare() {
  const el = $("#stCompare"); if (!el) return;
  const month = Date.now() / 1000 - 30 * 86400, T = tests.filter(t => t.at >= month);
  if (!T.length) { el.innerHTML = `<p class="sub">Run a test to start your history.</p>`; return; }
  const row = (label, get, unit, better) => {
    const v = T.map(get).filter(x => x != null); if (!v.length) return "";
    const cur = get(T[0]), best = better === "high" ? Math.max(...v) : Math.min(...v), worst = better === "high" ? Math.min(...v) : Math.max(...v);
    return `<tr><td>${label}</td><td class="num"><b>${f1(cur)}</b></td><td class="num">${f1(med(v))}</td><td class="num">${f1(best)}</td><td class="num">${f1(worst)}</td></tr>`; };
  const g = k => T.filter(t => t.radio && (k === "5g" ? t.radio.endc : !t.radio.endc));
  const g5 = g("5g"), g4 = g("4g"), line = (name, a) => a.length ? `<div class="st-radio"><span>${name}</span><b>↓ ${f1(med(a.map(t => t.down_mbps)))}</b><span class="sub">median of ${a.length} test${a.length === 1 ? "" : "s"}</span></div>` : "";
  el.innerHTML = `<div class="table-wrap"><table><thead><tr><th></th><th class="num">Latest</th><th class="num">Median</th><th class="num">Best</th><th class="num">Worst</th></tr></thead><tbody>
    ${row("Download Mb/s", t => t.down_mbps, "", "high")}${row("Upload Mb/s", t => t.up_mbps, "", "high")}${row("Ping ms", t => t.ping_ms ?? t.rtt, "", "low")}
    ${row("Lag under load ms", t => { const l = Math.max(t.load_down_ms || 0, t.load_up_ms || 0); return l || null; }, "", "low")}</tbody></table></div>
    ${g5.length || g4.length ? `<h3 style="margin:14px 0 6px">Does 5G make the difference?</h3>${line("5G attached", g5)}${line("4G only", g4)}` : ""}`;
}
function paintTable() {
  const el = $("#stTable"); if (!el) return;
  const mx = Math.max(1, ...tests.slice(0, 12).map(t => t.down_mbps || 0));
  el.innerHTML = tests.length ? `<div class="table-wrap" tabindex="0" role="region" aria-label="Recent speed tests"><table><thead><tr><th>When</th><th>Download</th><th class="num">Upload</th><th class="num">Ping</th><th class="num">Jitter</th><th class="num">Under load</th><th>Link</th><th class="num">Data</th></tr></thead><tbody>${
    tests.slice(0, 12).map(t => { const lag = Math.max(t.load_down_ms || 0, t.load_up_ms || 0);
      return `<tr data-tip="${esc(tipFor(t))}"><td>${esc(when(t.at))}${t.auto ? ' <span class="tag">auto</span>' : ""}</td>
        <td><div class="st-bar"><span class="qbar"><i style="width:${(100 * (t.down_mbps || 0) / mx).toFixed(1)}%;background:var(--down)"></i></span><b>${f1(t.down_mbps)}</b></div></td>
        <td class="num">${f1(t.up_mbps)}</td><td class="num">${ms0(t.ping_ms ?? t.rtt)} ms</td><td class="num">${t.jitter_ms == null ? "–" : ms0(t.jitter_ms) + " ms"}</td>
        <td class="num">${lag ? ms0(lag) + " ms" : "–"}</td><td>${t.radio ? `<span class="tag">${radioTxt(t.radio)}</span>` : ""}</td><td class="num">${esc(fmtB(t.bytes))}</td></tr>`; }).join("")}</tbody></table></div>`
    : `<p class="sub" style="margin:8px 0">No tests yet. The first result appears here.</p>`;
}
// what the measured speed is good for: plain arithmetic on the last result, with the rule used shown
function paintCapacity() {
  const el = $("#stCap"); if (!el || !last) return;
  const d = last.download.mbps, u = last.upload.mbps;
  const dur = (gb, mbps) => { if (!mbps) return "–"; const s = gb * 8000 / mbps; return s >= 5400 ? `${(s / 3600).toFixed(1)} h` : s >= 90 ? `${Math.round(s / 60)} min` : `${Math.round(s)} s`; };
  const row = (k, v, rule) => `<div class="st-cap"><span>${k}<span class="sub">${rule}</span></span><b>${v}</b></div>`;
  const month = new Date(); month.setDate(1); month.setHours(0, 0, 0, 0);
  const T = tests.filter(t => t.at >= month.getTime() / 1000);
  el.innerHTML = row("HD streams at once", Math.floor(d / 5), "5 Mb/s each") + row("4K streams at once", Math.floor(d / 25), "25 Mb/s each") +
    row("HD video calls at once", Math.floor(u / 3), "3 Mb/s up each") + row("1 GB download", dur(1, d), `at ${f1(d)} Mb/s`) + row("1 GB upload", dur(1, u), `at ${f1(u)} Mb/s`) +
    `<p class="sub" style="margin:10px 0 0">${T.length} test${T.length === 1 ? "" : "s"} this month used ${esc(fmtB(T.reduce((a, t) => a + (t.bytes || 0), 0)))} of mobile data.</p>`;
}

// ---------------------------------------------------------------- start
buildGauge();
$("#btnSpeed").onclick = run;
addEventListener("nc:show", e => { if (e.detail === "connection") { loadTests().then(() => { fitScale(); paintResult(); }); } });
NC.onWidth(document.querySelectorAll('.module[data-mod="connection"] > [data-v="speed"]'), () => { paintHistory(); paintTrace(); });
loadTests().then(() => { fitScale(); paintResult(); if (!last) setCenter("Ready", "–", "Mb/s"); });
setInterval(watch, 3000);
})();
