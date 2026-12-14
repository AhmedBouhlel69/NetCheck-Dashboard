// The top bar: the state of the internet in one pill (the Home verdict with ping and loss) and, beside the rates index.html
// writes, a sparkline of the router's download over the last few minutes. Also the "NetCheck stopped answering" state.
// Data: NC.data (home, live).
(() => {
const D = NC.data, el = document.getElementById("hdrStatus"), spark = document.getElementById("wanSpark");
let down = false, shown = "", rebooting = "";
const f0 = v => v == null ? "–" : String(Math.round(v));

// ---------------------------------------------------------------- the verdict
function paint(level, text, metrics, tip) {
  if (!el) return;
  const html = `<span class="dot ${level}"></span><b>${esc(text)}</b>${metrics ? `<span class="m">${esc(metrics)}</span>` : ""}`;
  el.dataset.level = level || "";
  el.dataset.tip = tip || "";
  el.setAttribute("aria-label", `${text}${metrics ? ", " + metrics : ""}`);
  if (html !== shown) { shown = html; el.innerHTML = html; }
}
// the figure beside the verdict: ping and loss while all is well; otherwise the one number behind the warning
// (loss, then jitter, then ping), so the pill stays small without hiding why it isn't green
function figure(S) {
  const ping = S.ping != null ? `${f0(S.ping)} ms` : "", loss = S.loss != null ? `${f0(S.loss)}% loss` : "";
  if (!S.level || S.level === "good") return [ping, loss].filter(Boolean).join(" · ");
  if (S.loss > 0) return loss;
  if (S.ping != null && S.jitter > 30) return `±${f0(S.jitter)} ms`;
  return ping || loss;
}
function verdict() {
  const L = D.live, S = D.home?.status, ad = L?.adapter || {};
  const link = [ad.alias, ad.ip].filter(Boolean).join(" · ");
  const tip = `${link ? esc(link) + ", this PC's link. " : ""}Click for the connection check.`;
  if (down) return paint("critical", "NetCheck isn't answering", "", "If it was closed, start it again with NetCheck.bat.");
  if (rebooting) return paint("warning", "Router restarting", `${rebooting} left`, "Devices reconnect by themselves once it's back.");
  if (L && !ad.ip) return paint("critical", "Offline", "not on a network", tip);
  if (S?.tag) return paint(S.level || "", S.tag, figure(S), tip);
  paint("", "Checking…", "", tip);
}
NC.hdrDown = v => { if (down !== v) { down = v; verdict(); } };
NC.hdrRebooting = t => { if (rebooting !== t) { rebooting = t; verdict(); } };  // index.html's reboot countdown, "m:ss" or ""

// ---------------------------------------------------------------- the router's download, last few minutes
const buf = [];
function drawSpark() {
  if (!spark) return;
  const W = 120, H = 24, n = buf.length;
  if (n < 3) { spark.innerHTML = `<line class="base" x1="0" x2="${W}" y1="${H - 2}" y2="${H - 2}"/>`; return; }
  const mx = Math.max(1, ...buf.map(b => b.d)) * 1.15;
  const X = i => (i / (n - 1)) * (W - 3), Y = v => H - 3 - (H - 6) * v / mx;
  const pts = buf.map((b, i) => `${X(i).toFixed(1)} ${Y(b.d).toFixed(1)}`);
  spark.innerHTML = `<line class="base" x1="0" x2="${W}" y1="${H - 2}" y2="${H - 2}"/><path class="area" d="M${pts.join("L")} L${X(n - 1).toFixed(1)} ${H - 2} L0 ${H - 2}Z"/>` +
    `<path class="line" d="M${pts.join("L")}"/><circle class="now" cx="${X(n - 1).toFixed(1)}" cy="${Y(buf[n - 1].d).toFixed(1)}" r="2.2"/>`;
}
function onLive(L) {
  if (L?.router?.logged_in && L.wan_hist?.length) { buf.length = 0; for (const [, d] of L.wan_hist) buf.push({d}); }  // the server keeps the last 10 minutes
  else if (L?.router?.logged_in && L.wan_rate?.down_bps != null) { buf.push({d: L.wan_rate.down_bps}); while (buf.length > 120) buf.shift(); }
  if (!document.hidden) drawSpark();
}

NC.on(k => {
  if (k === "live") { verdict(); onLive(D.live); }
  else if (k === "home") verdict();
});
verdict(); drawSpark();
})();
