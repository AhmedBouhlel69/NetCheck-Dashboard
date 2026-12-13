// NetCheck live monitor (Internet > Live monitor): a server-sent event stream (/api/livemon/stream) delivers each sample
// (4 a second) the moment its pings come back. The stream is open only while this tab is shown and the browser tab is
// visible; the server stops sampling 30 s after the last reader leaves. Uses $, esc, api, fmtRate from index.html and
// NC.chart / NC.legend from fill.js.
(() => {
const root = $("#lmHero");
if (!root) return;
const KEEP_S = 600, MAX_POINTS = 300;  // charts draw at most this many points: longer ranges are averaged into buckets
const f0 = v => v == null ? "–" : String(Math.round(v));
const f1 = v => v == null ? "–" : (Math.round(v * 10) / 10).toFixed(1);
const pad2 = n => String(n).padStart(2, "0");
const mmss = t => { const d = new Date(t); return `${pad2(d.getHours())}:${pad2(d.getMinutes())}:${pad2(d.getSeconds())}`; };
const Z = NC.zoneOf;

let buf = [], sum = null, tickS = 0.25, active = false, paused = false, es = null, rangeS = 60, said = "";
let frame = 0, lastCharts = 0, chartTimer = null;

// ---------------------------------------------------------------- the stream
function add(s) {
  // replies come back out of order when a ping is lost (it finishes a second later): keep the buffer in send order
  let i = buf.length;
  while (i && buf[i - 1].t > s.t) i--;
  buf.splice(i, 0, s);
  const lim = buf.at(-1).t - KEEP_S; let cut = 0;
  while (cut < buf.length && buf[cut].t < lim) cut++;
  if (cut) buf.splice(0, cut);
}
function start() {
  if (es) return;
  setState(false, "Connecting…");
  es = new EventSource("/api/livemon/stream");
  es.addEventListener("init", e => {
    const r = JSON.parse(e.data);
    buf = r.samples || []; sum = r.summary; tickS = r.tick_s || tickS;
    schedule();
  });
  es.onmessage = e => { const r = JSON.parse(e.data); add(r.s); if (r.sum) sum = r.sum; schedule(); };
  es.onopen = () => setState(true, liveText());
  es.onerror = () => setState(false, "Reconnecting…");  // EventSource retries by itself (every 2 s, set by the server)
}
function stop() { if (es) { es.close(); es = null; } cancelAnimationFrame(frame); frame = 0; }
const liveText = () => tickS < 1 ? `Live · ${Math.round(1 / tickS)} samples a second` : "Live · every second";
// several samples can arrive within one frame: draw once per frame, and the charts at most 4 times a second
function schedule() {
  if (frame) return;
  frame = requestAnimationFrame(() => { frame = 0; render(); });
}

function setState(on, text) {
  const el = $("#lmState"); if (!el) return;
  el.toggleAttribute("data-on", !!on);
  el.querySelector("span").textContent = text;
}

// ---------------------------------------------------------------- tiles
const MOS_WORD = m => m == null ? "" : m >= 4.3 ? "excellent for calls" : m >= 4.0 ? "good for calls" : m >= 3.6 ? "fair for calls" : m >= 3.1 ? "poor for calls" : "calls will break up";
function tile(label, val, sub, unit = "", g = null) {
  const tn = g && g.level ? NC.toneOf(g.level) : "";
  return `<div class="tile"${tn ? ` data-tone="${tn}"` : ""}>${tn ? `<div class="st"><span class="sub">${label}</span><b>${NC.LV_WORD[tn]}</b></div>` : `<div class="sub">${label}</div>`}<div class="big">${val}${unit ? `<small>${unit}</small>` : ""}</div><div class="sub">${sub || "&nbsp;"}</div>${tn ? NC.gauge(g, false) : ""}</div>`;
}
function tiles() {
  const S = sum; if (!S) return;
  const lost = Math.round((S.loss || 0) * S.samples / 100), pc = S.pc || {};
  $("#lmTiles").innerHTML =
    tile("Ping now", S.rtt.now == null ? "lost" : f0(S.rtt.now), `median ${f0(S.rtt.median)} · 95% under ${f0(S.rtt.p95)} ms`, S.rtt.now == null ? "" : "ms", Z(S.rtt.median, 80, 200)) +
    tile("Wi-Fi hop", S.gw.now == null ? "lost" : f1(S.gw.now), `PC to router, median ${f1(S.gw.median)} ms`, S.gw.now == null ? "" : "ms", Z(S.gw.median, 20, 100)) +
    tile("Jitter", f1(S.jitter), "average change between pings", "ms", Z(S.jitter, 30, 60)) +
    tile("Packet loss", f1(S.loss), `${lost} of ${S.samples} pings lost`, "%", Z(S.loss, 1, 10)) +
    tile("Call quality", S.mos == null ? "–" : S.mos.toFixed(1), `MOS out of 4.5, ${MOS_WORD(S.mos)}`, "", Z(S.mos, 4.0, 3.6, true, 4.5)) +
    tile("DNS lookup", f0(S.dns.median), S.dns.fails ? `${S.dns.fails} of ${S.dns.tries} failed` : "median, every 2 s", "ms", S.dns.fails ? {level: "serious", pos: .9} : Z(S.dns.median, 50, 150)) +
    tile("HTTPS response", f0(S.https.median), S.https.fails ? `${S.https.fails} of ${S.https.tries} failed` : "new connection, every 5 s", "ms", S.https.fails ? {level: "serious", pos: .9} : Z(S.https.median, 500, 1500)) +
    tile("This PC now", fmtRate(pc.down_now).replace(/ .*/, ""), `↓ ${esc(fmtRate(pc.down_now))} · ↑ ${esc(fmtRate(pc.up_now))}`, fmtRate(pc.down_now).replace(/^\S+ /, ""));
}

// ---------------------------------------------------------------- charts
// more samples than points: average each bucket, and show the share of lost pings in it as the red bar
const mean = a => { const v = a.filter(x => x != null); return v.length ? v.reduce((p, x) => p + x, 0) / v.length : null; };
function bucket(W) {
  const k = Math.ceil(W.length / MAX_POINTS); if (k <= 1) return W.map(s => ({...s, lost: s.rtt == null ? 1 : 0}));
  const out = [];
  for (let i = 0; i < W.length; i += k) {
    const B = W.slice(i, i + k), pick = key => mean(B.map(s => s[key]));
    out.push({t: B[0].t, rtt: pick("rtt"), rtt_gw: pick("rtt_gw"), down: pick("down"), up: pick("up"), wan_down: pick("wan_down"), wan_up: pick("wan_up"),
      lost: B.filter(s => s.rtt == null).length / B.length});
  }
  return out;
}
function charts() {
  lastCharts = performance.now();
  const end = buf.length ? buf.at(-1).t : 0, W = bucket(buf.filter(s => s.t >= end - rangeS)), one = W.length < 2 ? 1 : (W.at(-1).t - W[0].t) / (W.length - 1);
  const x = W.map(s => s.t * 1000), ticks = rangeS <= 60 ? 6 : 5, gap = Math.max(3000, one * 4000);  // a pause or a sleeping PC breaks the line
  const lat = $("#lmLat");
  if (lat && lat.offsetParent) {
    $("#lmLatLegend").innerHTML = `<span class="legend">${NC.legend([["var(--accent)", "Internet (1.1.1.1)"], ["var(--muted)", "Router (Wi-Fi hop)"], ["var(--critical)", "Lost ping"]])}</span>`;
    NC.chart(lat, {x, lines: [{v: W.map(s => s.rtt), color: "var(--accent)", name: "internet", fill: true}, {v: W.map(s => s.rtt_gw), color: "var(--muted)", name: "router"}],
      bars: {v: W.map(s => s.lost), color: "var(--critical)", name: "lost", fmt: v => one > tickS * 1.5 ? `${f0(100 * v)}% of pings` : v ? "yes" : "no"},
      yFmt: v => `${f1(v)} ms`, xFmt: mmss, gap, ticks, h: 220, label: "Ping to the internet and to the router, live", empty: "Taking the first readings…"});
  }
  const tp = $("#lmTput");
  if (tp && tp.offsetParent) {
    const hasWan = W.some(s => s.wan_down != null), last = W.at(-1) || {};
    const lines = [{v: W.map(s => s.down), color: "var(--down)", name: "this PC ↓", fill: true}, {v: W.map(s => s.up), color: "var(--up)", name: "this PC ↑"}];
    if (hasWan) lines.push({v: W.map(s => s.wan_down), color: "var(--muted)", name: "whole network ↓", dash: true});
    $("#lmTputMeta").textContent = hasWan && last.wan_down != null ? `whole network ↓ ${fmtRate(last.wan_down)} · ↑ ${fmtRate(last.wan_up)}` : "this PC's adapter";
    NC.chart(tp, {x, lines, yFmt: v => fmtRate(v), xFmt: mmss, gap, ticks, h: 200, label: "This PC's download and upload, live", empty: "Taking the first readings…"});
  }
}

// ---------------------------------------------------------------- the side panels
function side() {
  const S = sum; if (!S) return;
  $("#lmUses").innerHTML = `<div class="lm-uses">${S.uses.map(u => { const tn = NC.toneOf(u.level) || "good";
    return `<div><span class="dot ${u.level}"></span><span class="nm">${esc(u.label)}${u.why ? `<br><span class="why">${esc(u.why)}</span>` : ""}</span><b style="color:var(--${tn === "good" ? "good" : tn === "warning" ? "warning-text" : "critical"})">${NC.LV_WORD[tn]}</b></div>`; }).join("")}</div>
    <p class="sub" style="margin:10px 0 0">Each use has its own limits for latency, jitter and loss; the worst of the three decides.</p>`;
  const r = S.rtt, pc = S.pc || {};
  $("#lmDetail").innerHTML = `<div class="kvl">
    <div><span>Internet ping, min / median / max</span><b>${f0(r.min)} / ${f0(r.median)} / ${f0(r.max)} ms</b></div>
    <div><span>95th percentile</span><b>${f0(r.p95)} ms</b></div>
    <div><span>Lag spikes <span class="sub">(over twice the median)</span></span><b>${S.spikes}</b></div>
    <div><span>Router, median / 95%</span><b>${f1(S.gw.median)} / ${f1(S.gw.p95)} ms</b></div>
    <div><span>Router packet loss</span><b>${f1(S.gw.loss)}%</b></div>
    <div><span>Peak download / upload</span><b>${esc(fmtRate(pc.down_peak))} / ${esc(fmtRate(pc.up_peak))}</b></div>
    <div><span>Average download / upload</span><b>${esc(fmtRate(pc.down_avg))} / ${esc(fmtRate(pc.up_avg))}</b></div>
    <div><span>Samples</span><b>${S.samples} in ${S.window_s} s</b></div></div>`;
}

function render() {
  if (document.hidden) return;
  if (sum) {
    const d = sum.diagnosis;
    $("#lmDot").className = "dot " + d.level;
    $("#lmVerdict").textContent = d.text;
    // screen readers hear the verdict when it changes, not the numbers every second
    if (d.text !== said) { said = d.text; const st = $("#lmStatus"); if (st) st.textContent = d.text; }
  }
  tiles(); side();
  const wait = 250 - (performance.now() - lastCharts);
  if (wait <= 0) charts();
  else if (!chartTimer) chartTimer = setTimeout(() => { chartTimer = null; charts(); }, wait);
}

// ---------------------------------------------------------------- controls
root.insertAdjacentHTML("afterbegin", `<div id="lmStatus" class="visually-hidden" role="status"></div>`);
root.querySelectorAll("[data-lmw]").forEach(b => b.addEventListener("click", () => {
  rangeS = +b.dataset.lmw;
  root.querySelectorAll("[data-lmw]").forEach(x => x.classList.toggle("on", x === b));
  charts();
}));
$("#lmToggle").addEventListener("click", () => {
  paused = !paused;
  $("#lmToggle").textContent = paused ? "Resume" : "Pause";
  if (paused) { stop(); setState(false, "Paused"); api("/api/livemon/stop", {method: "POST"}).catch(() => {}); }
  else start();
});
NC.onWidth([$("#lmLat"), $("#lmTput")], charts);

// only while the Live monitor tab is open and the browser tab is visible
addEventListener("nc:view", e => {
  active = e.detail.mod === "connection" && e.detail.view === "live";
  if (active) { if (!paused) start(); } else stop();
});
document.addEventListener("visibilitychange", () => { if (document.hidden) stop(); else if (active && !paused) start(); });
// the page opened straight on this tab: nav.js announced the view before this script loaded
try { if (decodeURIComponent(location.hash.slice(1)) === "connection/live") { active = true; start(); } } catch {}
})();
