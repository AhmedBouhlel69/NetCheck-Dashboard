// NetCheck explanations (XAI): shared pieces that show why a model or a rule produced a result.
// Server side: netcheck/explain.py (SHAP and exact decompositions) and conn._checks (verdict rules).
// Uses helpers from index.html at call time ($, esc, fmtB).
(() => {
const opened = new Set();  // "why" sections the viewer opened stay open when their card re-renders
document.addEventListener("toggle", e => {
  const k = e.target.dataset?.why; if (!k) return;
  e.target.open ? opened.add(k) : opened.delete(k);
}, true);

const pct = s => `${Math.round(100 * s)}%`;
const SRC = {measured: "", forecast: " (forecast)", "partly forecast": " (partly forecast)", average: " (not recorded, average used)"};

window.XAI = {
  pct,
  // a collapsible "Why …?" section; the key keeps it open across re-renders
  why(key, summary, body) {
    return `<details class="why" data-why="${esc(key)}" ${opened.has(key) ? "open" : ""}><summary>${summary}</summary><div class="why-body">${body}</div></details>`;
  },

  tag: (t = "SHAP") => `<span class="xtag" data-tip="${t === "SHAP" ? "SHapley Additive exPlanations: each input's fair share of the model's output (shap.TreeExplainer, exact for tree models)" : ""}">${t}</span>`,

  // shares that add up to 100%, as bars
  shareBars(items, color = "var(--critical)") {  // color: a CSS colour, or a function of the item
    return `<div class="xbars">${items.map(d => `<div class="xbar-row"><span class="xl">${esc(d.f)}</span>
      <div class="xtrack"><i style="width:${Math.max(2, 100 * d.share)}%;background:${typeof color === "function" ? color(d) : color}"></i></div><span class="num">${pct(d.share)}</span></div>`).join("")}</div>`;
  },
  // the same, inline: "packet loss 49% · internet latency 36%"
  shareText: (items, n = 3) => (items || []).slice(0, n).map(d => `${esc(d.f.toLowerCase())} ${pct(d.share)}`).join(" · "),

  // forecast SHAP (log scale) as a multiplicative waterfall: typical hour x factor x factor ... = forecast
  forecastWaterfall(h, base) {
    const mx = Math.max(...h.parts.map(p => Math.abs(p.phi)), 1e-9);
    let run = base;
    const rows = h.parts.map(p => {
      run = (run + 1) * p.factor - 1;
      const w = 50 * Math.abs(p.phi) / mx, up = p.phi >= 0, v = p.value || {};
      return `<span class="xl">${esc(p.f)}</span><span class="sub">${v.text ? esc(v.text) : v.bytes != null ? esc(fmtB(v.bytes) + (SRC[v.src] ?? "")) : ""}</span>
        <div class="xdiv xbarcol" data-tip="${up ? "Raises" : "Lowers"} the forecast ×${p.factor.toFixed(2)} (SHAP ${p.phi >= 0 ? "+" : ""}${p.phi.toFixed(2)} on the log scale)">
          <i style="${up ? "left:50%" : `left:${50 - w}%`};width:${Math.max(w, 0.8)}%;background:${up ? "var(--up)" : "var(--down)"}"></i></div>
        <span class="num ${up ? "xup" : "xdown"}">×${p.factor.toFixed(2)}</span><span class="num sub">${fmtB(run)}</span>`;
    }).join("");
    return `<div class="xwf"><span class="xl">Typical hour</span><span class="sub">model baseline</span><span class="xbarcol"></span><span></span><span class="num">${fmtB(base)}</span>
      ${rows}<span class="xl tot">Forecast</span><span class="tot"></span><span class="tot xbarcol"></span><span class="tot"></span><span class="num tot">${fmtB(h.pred)}</span></div>`;
  },

  // the rules behind a verdict, each with its measured value; the rows that set the verdict are highlighted
  checks(list) {
    const W = {good: "OK", warning: "Unstable", serious: "Poor", critical: "Failed"};
    return `<div class="fcards">${list.map(c => { const tn = NC.toneOf(c.level) || "good";
      return `<div class="fc" data-tone="${tn}"><div class="hd"><span class="lb">${esc(c.label)}</span><span class="st">${W[c.level] || ""}</span></div>
      <div class="val">${esc(c.value)}</div>${c.note ? `<div class="rule">${esc(c.note)}</div>` : ""}<div class="rule">${esc(c.rule)}</div></div>`; }).join("")}</div>`;
  },
  // the checks that weren't good, inline: "internet latency 118.5 ms · jitter 90.1 ms"
  checkText: list => (list || []).filter(c => c.level !== "good").map(c => `${esc(c.label.toLowerCase())} ${esc(c.value)}`).join(" · "),

  // "how is this measured?" marker for any number; text may contain simple HTML
  info: (text) => `<span class="xinfo" tabindex="0" data-tip="${esc(text)}" aria-label="${esc(String(text).replace(/<[^>]+>/g, " "))}">i</span>`,

  // latency drivers (ml._drivers): colours, and where to go to do something about each one
  DRV_COLOR: {"Network traffic": "var(--up)", "Wi-Fi hop to router": "#8b6fd6", "5G paired": "var(--warning)",
    "4G signal (SINR)": "var(--down)", "5G signal (SINR)": "#17a398", "Time of day": "var(--muted)", "Devices online": "#d1609c"},
  DRV_ADVICE: {"5G signal (SINR)": ["#mobile", "Placement mode: a better spot for the router raises SINR"],
    "4G signal (SINR)": ["#mobile", "Placement mode: a better spot for the router raises SINR"],
    "5G paired": ["#mobile", "Placement mode: a better spot can keep the 5G leg paired"],
    "Network traffic": ["#optimize", "Optimize: cap uploads and big downloads so traffic doesn't fill the line"],
    "Wi-Fi hop to router": ["#optimize", "Optimize: Wi-Fi band and signal, or move closer to the router"],
    "Time of day": ["#insights/usage", "Some hours are busier on the cell: see Best time to game or call"],
    "Devices online": ["#devices", "Devices: see which ones are active"]},
  // signed contributions in ms, as diverging bars: "5G signal (SINR) · 3 dB · +8 ms"
  msBars(parts) {
    const mx = Math.max(...parts.map(p => Math.abs(p.ms)), 1);
    return `<div class="xms">${parts.map(p => { const w = 50 * Math.abs(p.ms) / mx, up = p.ms >= 0;
      return `<span class="xl"><i class="sw" style="background:${XAI.DRV_COLOR[p.f] || "var(--muted)"}"></i>${esc(p.f)}</span><span class="sub">${esc(p.value ?? "")}</span>
        <div class="xdiv"><i style="${up ? "left:50%" : `left:${50 - w}%`};width:${Math.max(w, 0.8)}%;background:${up ? "var(--critical)" : "var(--good)"}"></i></div>
        <span class="num ${up ? "xworse" : "xbetter"}">${up ? "+" : "−"}${Math.abs(p.ms).toFixed(Math.abs(p.ms) < 10 ? 1 : 0)} ms</span>`; }).join("")}</div>`;
  },
  // small bars of multiplicative effects (SHAP dependence): above the line raises, below lowers
  factorBars(items, label, every = 1) {
    const mx = Math.max(...items.map(d => Math.abs(Math.log(d.factor))), 1e-6);
    return `<div class="xfac">${items.map(d => { const l = Math.log(d.factor), h = Math.max(1.5, 48 * Math.abs(l) / mx);
      return `<div data-tip="<b>${esc(label(d.v))}</b><br>×${d.factor.toFixed(2)} on average<br>${d.n} past hours"><i style="height:${h}%;${l >= 0 ? "bottom:50%" : "top:50%"};background:${l >= 0 ? "var(--up)" : "var(--down)"}"></i></div>`; }).join("")}</div>
      <div class="xfac-x">${items.map((d, i) => `<span>${i % every === 0 ? esc(label(d.v, true)) : ""}</span>`).join("")}</div>`;
  },
  // a model card (ml.CARDS): what it sees, how it's checked, where it falls short
  card: c => c ? `<div class="kv" style="font-size:12px">${[["Inputs", c.inputs], ["Trained on", c.data], ["Updated", c.refresh],
      ["Accuracy", c.accuracy], ["Limits", c.limits]].map(([k, v]) => `<span class="k">${k}</span><span class="v">${esc(v)}</span>`).join("")}</div>` : "",

  // signal grade thresholds (radio.py), e.g. "fair: 0 to 13 dB"
  gradeRanges(scale, metric, unit) {
    const t = scale?.[metric], n = scale?.names; if (!t || !n) return [];
    return n.map((g, i) => [g, i === 0 ? `${t[0]} ${unit} or more` : i < t.length ? `${t[i]} to ${t[i - 1]} ${unit}` : `below ${t[t.length - 1]} ${unit}`]);
  },
  gradeTip(scale, metric, unit, grade) {
    const r = XAI.gradeRanges(scale, metric, unit), i = r.findIndex(([g]) => g === grade);
    if (i < 0) return "";
    return `<b>${esc(grade)}</b>: ${esc(metric.toUpperCase())} ${esc(r[i][1])}` +
      (i > 0 ? `<br>${esc(scale.names[i - 1])} needs ${scale[metric][i - 1]} ${esc(unit)} or more` : "");
  },
};
})();
