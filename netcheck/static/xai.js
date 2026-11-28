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
  shareBars(items, color = "var(--critical)") {
    return `<div class="xbars">${items.map(d => `<div class="xbar-row"><span class="xl">${esc(d.f)}</span>
      <div class="xtrack"><i style="width:${Math.max(2, 100 * d.share)}%;background:${color}"></i></div><span class="num">${pct(d.share)}</span></div>`).join("")}</div>`;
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
    return `<table class="xchecks"><tbody>${list.map(c => `<tr class="${c.level !== "good" ? "hit" : ""}">
      <td><span class="dot ${c.level}" style="display:inline-block"></span></td><td><b>${esc(c.label)}</b>${c.note ? `<div class="sub">${esc(c.note)}</div>` : ""}</td>
      <td class="num">${esc(c.value)}</td><td class="sub">${esc(c.rule)}</td></tr>`).join("")}</tbody></table>`;
  },
  // the checks that weren't good, inline: "internet latency 118.5 ms · jitter 90.1 ms"
  checkText: list => (list || []).filter(c => c.level !== "good").map(c => `${esc(c.label.toLowerCase())} ${esc(c.value)}`).join(" · "),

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
