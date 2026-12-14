// Adaptive dock, movable window and full-page view for the same chart snapshot.
(() => {
const icons = {
  chart:"M3 20h18M3 14l5-6 5 5 7-9m-6 0h6v6",
  dock:"M4 4h16v16H4zM14 4v16", float:"M14 4h6v6m0-6-9 9M10 4H4v16h16v-6",
  expand:"M9 4H4v5m11-5h5v5M4 15v5h5m11-5v5h-5",
  restore:"M4 9h5V4m6 0v5h5M4 15h5v5m6 0v-5h5",
  close:"m6 6 12 12M6 18 18 6", send:"M12 20V4m-7 7 7-7 7 7",
  refresh:"M4 11a8 8 0 1 1 1.6 6M4 5v6h6", locate:"M12 2v5m0 10v5M2 12h5m10 0h5M12 5a7 7 0 1 0 .01 0",
  back:"m10 5-7 7 7 7M3 12h18", tick:"m5 12 4 4L19 6",
  spark:"M10 3c1 6 2 7 8 8-6 1-7 2-8 8-1-6-2-7-8-8 6-1 7-2 8-8ZM19 2v5m-2.5-2.5h5M19 16v6m-3-3h6"
};
const icon = k => '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="' + icons[k] + '"/></svg>';
const tool = (id,label,k=id) => '<button type="button" data-ip="' + id + '" aria-label="' + label + '" title="' + label + '">' + icon(k) + '</button>';
const win = document.createElement("aside");
win.id = "ipWindow"; win.hidden = true;
win.setAttribute("aria-label","Chart Interpreter");
win.innerHTML = `
  <div class="ip-head">
    <i>${icon("chart")}</i><div><strong tabindex="-1">Interpreter</strong><small>Qwen 2.5 1.5B · Local</small></div>
    <div class="ip-tools">${tool("dock","Dock panel")}${tool("float","Float panel")}${tool("expand","Full screen")}${tool("close","Close Interpreter")}</div>
  </div>
  <button type="button" class="ip-resume" data-ip="resume">${icon("chart")} Back to Interpreter</button>
  <div class="ip-body"></div>
  <div class="ip-foot"></div>
  <div class="ip-resize" aria-hidden="true" title="Drag to resize"></div>`;
document.body.append(win);
const find = sel => win.querySelector(sel);
const main = find(".ip-body"), foot = find(".ip-foot");
const fab = document.querySelector(".an-fab");
const stateKey = "netcheck.interpreter";
const narrow = () => innerWidth < 1050;
const phone = () => innerWidth <= 700;
const clamp = (v,a,b) => Math.min(Math.max(v,a),b);
let mode = "dock", full = false, box, page = false, snapshot = null, request, timer;
let selected = new Set(), cards = [], signature = "", marked = [];
try {
  const s = JSON.parse(localStorage.getItem(stateKey));
  if (s?.mode === "float") mode = "float";
  if (s?.box && ["x","y","w","h"].every(k => Number.isFinite(s.box[k]))) box = s.box;
} catch {}
function save() {
  try { localStorage.setItem(stateKey,JSON.stringify({mode,box})); } catch {}
}
function layout() {
  const active = full ? "full" : phone() ? "sheet" : narrow() ? "float" : mode;
  win.dataset.layout = active;
  document.body.classList.toggle("ip-docked", active === "dock" && !win.hidden);
  document.body.classList.toggle("ip-expanded", full && !win.hidden);
  const bg = document.querySelector(".shell");
  if (bg) bg.inert = full && !win.hidden;
  for (const k of ["dock","float"]) {
    const b = find('[data-ip="' + k + '"]');
    b.hidden = narrow();
    b.setAttribute("aria-pressed",String(k === active));
  }
  const expand = find('[data-ip="expand"]');
  expand.innerHTML = icon(full ? "restore" : "expand");
  expand.title = full ? "Restore panel" : "Full screen";
  expand.setAttribute("aria-label",expand.title);
  if (active === "float") {
    const g = box || {x:innerWidth - 416,y:80,w:400,h:Math.min(690,innerHeight - 100)};
    const w = clamp(g.w,340,innerWidth-16), h = clamp(g.h,360,innerHeight-16);
    const x = clamp(g.x,8,innerWidth-w-8), y = clamp(g.y,8,innerHeight-h-8);
    Object.assign(win.style,{left:x+"px",top:y+"px",width:w+"px",height:h+"px"});
  } else win.removeAttribute("style");
  paintMarks();
}
function drag(handle, resize) {
  handle.addEventListener("pointerdown",e => {
    if (win.dataset.layout !== "float" || e.button !== 0 || e.target.closest("button")) return;
    e.preventDefault();
    const start = win.getBoundingClientRect();
    handle.setPointerCapture(e.pointerId);
    handle.onpointermove = t => {
      const dx = t.clientX-e.clientX, dy = t.clientY-e.clientY;
      box = resize ? {x:start.x,y:start.y,w:clamp(start.width+dx,340,innerWidth-start.x-8),h:clamp(start.height+dy,360,innerHeight-start.y-8)}
        : {x:clamp(start.x+dx,8,innerWidth-start.width-8),y:clamp(start.y+dy,8,innerHeight-start.height-8),w:start.width,h:start.height};
      layout();
    };
    handle.onlostpointercapture = () => { handle.onpointermove = null; save(); };
  });
}
drag(find(".ip-head"), false); drag(find(".ip-resize"), true);
addEventListener("resize", () => { if (!win.hidden) layout(); });
function clearMarks() {
  for (const el of marked) {
    el.classList.remove("ip-target","ip-picked","ip-peak");
    el.removeAttribute("data-pin"); el.style.removeProperty("--ip-peak");
    el.querySelectorAll(".ip-spot").forEach(x => x.classList.remove("ip-spot"));
  }
  marked = [];
}
function paintMarks() {
  clearMarks();
  if (win.hidden || full) return;
  const chosen = snapshot?.cards || cards.filter(c => c.rows && (page || selected.has(c.id)));
  for (const c of cards) {
    const el = c.el, i = chosen.findIndex(v => v.id === c.id);
    if (!el.isConnected || (!c.rows && i < 0) || (snapshot && i < 0)) continue;
    marked.push(el);
    el.classList.add("ip-target");
    if (i >= 0) el.classList.add("ip-picked");
    el.dataset.pin = i < 0 ? "+" : i+1;
    if (!snapshot || i < 0) continue;
    const {day,cell} = chosen[i], p = el.ncPlot;
    const focus = snapshot.focus;
    const mark = focus?.paired ? focus.mark : focus?.card === chosen[i] ? focus.row?.mark ?? chosen[i].mark : chosen[i].mark;
    if (mark != null && p && p.times.some(t => +t === mark)) {
      const step = p.step || 0, from = +p.times[0], to = +p.times.at(-1) + step;
      if (to > from) {
        const frac = (mark + step/2 - from) / (to-from);
        el.style.setProperty("--ip-peak","calc(" + frac*100 + "% + " + (p.left - frac*(p.left+p.right)) + "px)");
        el.classList.add("ip-peak");
      }
    }
    if (day) el.querySelector('[data-day="' + day + '"]')?.classList.add("ip-spot");
    if (cell != null) el.querySelectorAll(".hm-c")[cell]?.classList.add("ip-spot");
  }
}
function scan(force=false) {
  if (win.hidden || snapshot) return;
  const fresh = NC.chartReader.list();
  const sig = fresh.map(c => c.id + (c.rows ? "+" : "-")).join();
  const changed = cards.some((c,i) => fresh[i]?.el !== c.el);
  cards = fresh;
  if (force || sig !== signature || changed) {
    signature = sig;
    selected = new Set([...selected].filter(id => cards.some(c => c.id === id && c.rows)));
    picker();
  }
}
function picker() {
  const ready = cards.filter(c => c.rows);
  const count = page ? ready.length : selected.size;
  const label = page ? "Interpret page" : count > 1 ? "Compare " + count + " charts" : "Interpret chart";
  const oldFocus = document.activeElement?.dataset.pick;
  main.innerHTML = `<div class="ip-pick">
    <div class="ip-scope"><button data-ip="chosen" aria-pressed="${!page}">Select charts</button><button data-ip="page" aria-pressed="${page}">Entire page</button></div>
    ${cards.length ? `<h3>${page ? "Read this page" : "What should I read?"}</h3>
      <p>${!ready.length ? "Waiting for chart readings on this page." : page ? "Includes all charts with readings on the current tab, even below the fold." : "Pick charts here or on the page. Select several to compare them."}</p>
      <div class="ip-row"><b>${count} selected</b>${!page && count ? '<button data-ip="clear">Clear</button>' : ""}</div>
      <div class="ip-options">${cards.map(c => {
        const on = !!c.rows && (page || selected.has(c.id));
        return `<button data-pick="${c.id}" aria-pressed="${on}" ${!c.rows ? "disabled" : ""}>
          <i>${on ? icon("tick") : ""}</i><span>${esc(c.title)}</span>${c.rows ? "" : "<small>No data</small>"}</button>`;
      }).join("")}</div>`
      : `<div class="ip-blank">${icon("chart")}<h3>No charts on this tab</h3><p>Try a page with measurements, or ask the Analyst about your network.</p>
      <a href="#insights/lag">Latency & throughput</a><a href="#reliability">Reliability</a><button data-ip="analyst">Ask the Analyst</button></div>`}
    </div>`;
  foot.hidden = !cards.length;
  foot.innerHTML = `<button class="ip-go" data-ip="run" ${count ? "" : "disabled"}>${icon("spark")}${label}</button>
    <small>Chart summaries and questions stay on this PC.</small>`;
  if (oldFocus) find('[data-pick="' + oldFocus + '"]')?.focus({preventScroll:true});
  paintMarks();
}
function pick(id) {
  if (snapshot || !cards.some(c => c.id === id && c.rows)) return;
  if (page) { selected = new Set(cards.filter(c => c.rows).map(c => c.id)); page = false; }
  if (selected.has(id)) selected.delete(id); else selected.add(id);
  picker();
}
document.addEventListener("click", e => {
  if (win.hidden || snapshot || full || e.target.closest("a,button,input,select,summary,textarea")) return;
  const el = e.target.closest(".ip-target");
  if (el) { e.preventDefault(); e.stopPropagation(); pick(el.id); }
},true);
function cancel() { request?.abort(); request = null; }
function reset() {
  win.classList.remove("ip-peek");
  cancel(); snapshot = null; selected.clear(); page = false; clearMarks();
  if (!win.hidden) { scan(true); main.scrollTop = 0; }
}
function close() {
  if (win.hidden) return;
  clearInterval(timer); win.hidden = true; full = false; reset(); layout();
  fab.classList.remove("is-away"); fab.inert = false;
  (fab.offsetWidth ? fab : document.getElementById("navMore"))?.focus({preventScroll:true});
}
addEventListener("nc:interpreter-close",close);
addEventListener("nc:interpreter",() => {
  win.hidden = false;
  fab.classList.add("is-away"); fab.inert = true;
  layout(); reset();
  find("strong").focus({preventScroll:true});
  clearInterval(timer);
  timer = setInterval(() => {
    if (win.hidden || document.hidden || full && snapshot) return;
    if (!snapshot) scan();
    else {
      // Redraws replace chart contents while an answer is open.
      cards = cards.map(c => ({...c, el:document.getElementById(c.id) || c.el}));
      paintMarks();
    }
  }, 1500);
});
addEventListener("nc:view",() => { if (!win.hidden) reset(); });
document.addEventListener("keydown",e => {
  if (win.hidden) return;
  if (e.key === "Escape") {
    if (win.classList.contains("ip-peek")) { win.classList.remove("ip-peek"); return; }
    if (full) { full = false; layout(); } else close();
  }
  if (full && e.key === "Tab") {
    const seq = [...win.querySelectorAll("button:not(:disabled),input,a")].filter(el => el.offsetWidth);
    if (e.shiftKey && document.activeElement === seq[0]) { e.preventDefault(); seq.at(-1)?.focus(); }
    if (!e.shiftKey && document.activeElement === seq.at(-1)) { e.preventDefault(); seq[0]?.focus(); }
  }
});

function sparkline(values) {
  if (!values?.length) return "";
  const seen = values.filter(Number.isFinite);
  if (seen.length < 2) return "";
  const lo = Math.min(...seen), hi = Math.max(...seen);
  let pen = false, d = "";
  values.forEach((v,i) => {
    if (!Number.isFinite(v)) { pen = false; return; }
    d += (pen ? "L" : "M") + (i*100/(values.length-1)).toFixed(1) + " " + (hi === lo ? 12 : 22-20*(v-lo)/(hi-lo)).toFixed(1);
    pen = true;
  });
  return '<svg aria-hidden="true" class="ip-spark" viewBox="-1 0 102 24" preserveAspectRatio="none"><path vector-effect="non-scaling-stroke" d="' + d + '"/></svg>';
}
function evidence(c,i) {
  return `<section class="ip-card">
    <button data-show="${c.id}" title="Show on page"><i>${i+1}</i>${esc(c.title)}${icon("locate")}</button>
    ${sparkline(c.trace)}
    ${c.rows.map(r => `<div class="ip-measure"><span>${esc(r.label)}</span><b>${esc(r.value)}</b>${r.detail ? "<small>" + esc(r.detail) + "</small>" : ""}</div>`).join("")}
    <details><summary>What to check</summary><p>${esc(c.check)}</p></details></section>`;
}
function run() {
  cancel();
  const chosen = NC.chartReader.list().filter(c => c.rows && (page || selected.has(c.id)));
  if (!chosen.length) { reset(); return; }
  const readings = NC.chartReader.observations(chosen);
  snapshot = {cards:chosen, readings, previous:""};
  const stamp = new Date().toLocaleTimeString([], {hour:"2-digit",minute:"2-digit",second:"2-digit"});
  main.innerHTML = `<div class="ip-row ip-snap"><button data-ip="edit">${icon("back")} Change charts</button><small>${stamp}</small>${tool("refresh","Refresh snapshot")}</div>
    <div class="ip-results"><div><div class="ip-answer" aria-live="polite"></div>
    <div class="ip-compare" hidden></div>
    <div class="ip-next"><b>Next check</b><p>${esc(chosen[0].check)}</p></div></div>
    <div class="ip-evidence"><h3>Evidence <span>· ${chosen.length}</span></h3>${chosen.map(evidence).join("")}</div></div>`;
  foot.hidden = false;
  foot.innerHTML = `<form><input required maxlength="240" aria-label="Ask about this snapshot" placeholder="Ask about these readings…" autocomplete="off"><button aria-label="Ask Interpreter">${icon("send")}</button></form>
    <small>Follow-ups use the snapshot from ${stamp}.</small>`;
  foot.querySelector("form").onsubmit = e => {
    e.preventDefault();
    const input = foot.querySelector("input"), q = input.value.trim();
    if (q && !request) { input.value = ""; ask(q); }
  };
  main.scrollTop = 0; paintMarks(); ask("");
}
const reasons = {
  disabled:"Local AI is off in Settings.",
  loading:"Qwen is starting. Try again in a moment.",
  busy:"Qwen is finishing another answer.",
  offline:"Ollama or Qwen is unavailable on this PC.",
  unverified:"The reply didn’t pass the measurement checks.",
  rejected:"NetCheck couldn’t read this chart snapshot. Refresh the page and select the charts again.",
  blocked:"NetCheck denied this request. Open the dashboard on the monitoring PC.",
  unavailable:"This NetCheck service doesn’t have the Interpreter endpoint. Reload the dashboard after updating NetCheck.",
  timeout:"The local Interpreter took too long to respond.",
  server:"NetCheck had an error while interpreting the snapshot.",
  failed:"Couldn’t connect to the NetCheck service on this PC."
};
async function ask(q) {
  if (!snapshot || request) return;
  const ctl = new AbortController();
  request = ctl;
  const target = find(".ip-answer"), submit = foot.querySelector("button");
  const question = q ? '<div class="ip-q">' + esc(q) + '</div>' : "";
  const title = '<b>' + icon("spark") + ' Selected by Qwen 2.5 1.5B</b>';
  target.innerHTML = question + '<p class="ip-reading">Reading the snapshot…</p>';
  main.scrollTop = 0; submit.disabled = true;
  const timeout = setTimeout(() => ctl.abort(),14000);
  const {readings, previous} = snapshot;
  const candidates = NC.chartReader.candidates(readings,q);
  const body = JSON.stringify({facts:candidates.map(r => r.fact),question:q,previous_question:previous});
  let data;
  try {
    for (let attempt=0; attempt<5 && !ctl.signal.aborted; attempt++) {
      const res = await fetch("/api/agent/interpret", {method:"POST", signal:ctl.signal, headers:{"Content-Type":"application/json"},body});
      if (!res.ok) {
        const reason = {400:"rejected", 403:"blocked", 404:"unavailable", 413:"rejected", 422:"rejected"}[res.status];
        data = {reason:reason || "server"};
        break;
      }
      data = await res.json();
      if (!["loading","busy"].includes(data.reason) || attempt === 4) break;
      await new Promise(resolve => setTimeout(resolve, 500 + 400 * attempt));
    }
    if (ctl.signal.aborted) data = {reason:"timeout"};
  } catch (error) {
    data = {reason:ctl.signal.aborted ? "timeout" : error instanceof SyntaxError ? "server" : "failed"};
  } finally { clearTimeout(timeout); }
  if (request !== ctl) return;
  request = null; submit.disabled = false;
  const model = data.source === "ollama";
  const picked = model ? candidates[data.index] : candidates[0];
  const extra = find(".ip-compare");
  const related = readings[0].paired && picked !== readings[0] && !q ? readings[0] : null;
  const context = !q && picked?.context;
  const detail = related?.text || context || picked?.meaning;
  extra.hidden = !detail;
  if (detail) extra.innerHTML = "<b>" + (related?.heading || (context ? "Internet ping" : "What it means")) +
    "</b><p>" + esc(detail) + "</p>";
  find(".ip-next p").textContent = (picked || readings[0]).card.check;
  if (model) {
    target.innerHTML = question + title + "<p>" + esc(picked?.text || "These charts don’t contain the answer. Try asking about a peak, median or time.") + "</p>";
    snapshot.previous = picked ? q : "";
  } else {
    snapshot.retry = q;
    const summary = picked.text;
    target.innerHTML = question + '<b>Measurements only</b><p>' + esc(summary) + '</p><small>' + esc(reasons[data.reason] || reasons.server) +
      '</small> <button data-ip="retry">Try again</button>';
  }
  snapshot.focus = picked;
  find(".ip-evidence").querySelectorAll(".ip-card").forEach((el,i) => {
    const focus = picked?.card === snapshot.cards[i];
    el.classList.toggle("ip-focus", focus);
    const trace = focus && picked.row?.trace || snapshot.cards[i].trace;
    const old = el.querySelector(".ip-spark");
    if (old && trace) old.outerHTML = sparkline(trace);
    el.querySelectorAll(".ip-measure").forEach((m,j) => m.classList.toggle("ip-emphasis",picked?.row === snapshot.cards[i].rows[j]));
  });
  paintMarks();
}
win.addEventListener("click",e => {
  const b = e.target.closest("button"); if (!b) return;
  if (b.dataset.pick) { pick(b.dataset.pick); return; }
  if (b.dataset.show) {
    full = false; layout();
    const el = document.getElementById(b.dataset.show);
    if (win.dataset.layout !== "dock") {
      win.classList.add("ip-peek");
      find(".ip-resume").focus({preventScroll:true});
    }
    el?.scrollIntoView({block:"center",behavior:"instant"});
    if (el && !matchMedia("(prefers-reduced-motion:reduce)").matches)
      el.animate([{boxShadow:"0 0 0 5px var(--ai)"},{boxShadow:"0 0 0 10px transparent"}],{duration:950});
    return;
  }
  switch (b.dataset.ip) {
    case "resume": win.classList.remove("ip-peek"); find("strong").focus({preventScroll:true}); break;
    case "close": close(); break;
    case "dock": case "float": mode = b.dataset.ip; full = false; layout(); save(); break;
    case "expand": full = !full; layout(); break;
    case "analyst": window.dispatchEvent(new Event("nc:analyst")); break;
    case "clear": selected.clear(); picker(); break;
    case "page": case "chosen": page = b.dataset.ip === "page"; picker(); find('[data-ip="' + b.dataset.ip + '"]').focus(); break;
    case "run": case "refresh": run(); break;
    case "edit": cancel(); snapshot = null; scan(true); main.scrollTop = 0; break;
    case "retry": ask(snapshot.retry || ""); break;
  }
});
})();
