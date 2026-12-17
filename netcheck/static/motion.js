// NetCheck motion primitives (NC.motion). Loaded right after nav.js; the styles are in motion.css, the guide in docs/MOTION.md.
//
//   scope()                       shared lifecycle: one AbortController, tracked frames/timers, cleanups; dispose() undoes all of it
//   toggle.pending/settle/save    state ring and revert for the .sw switch (the squash itself is CSS)
//   hold(btn, opts)               press-and-hold to confirm; NC.confirm({hold: true}) uses it on the dialog's OK button
//   magnetic(el, opts)            the label of a primary button leans toward the pointer (3-6 px), the button stays put
//   glide(container, opts)        a sliding selection indicator for tabs, pills and segmented controls
//   skeleton.watch/begin/end/…    skeleton shown after a threshold, handed off to the content, aria-busy, stale and error states
//   progress(btn, opts)           idle > pressed > queued > running > completed | failed | cancelled, from real state
//   menu.create/origin/enter      origin-aware, edge-flipping menu; origin and arrow keys for the panels that already exist
//   searchExpand(box, opts)       an icon that opens into a search box; debounce and stale-request cancellation built in
//   tilt.attach/detach            velocity tilt, one shared pointer listener (opt-in, not enabled anywhere)
//   liquid.mount                  a level that rises with --mo-p (opt-in, not enabled anywhere)
//
// Rules every primitive follows: transform and opacity only, nothing animated on telemetry, no listener without an owner scope,
// no frame or timer that outlives dispose(), and prefers-reduced-motion read live (not once at load).
(() => {
"use strict";
const NC = window.NC;
if (!NC || NC.motion) return;

const root = document.documentElement;
const rmq = matchMedia("(prefers-reduced-motion: reduce)");
const finePointer = matchMedia("(hover: hover) and (pointer: fine)");
const reduced = () => rmq.matches;
const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));
const $ = (s, r = document) => r.querySelector(s);

// ---------------------------------------------------------------- tokens, read from the CSS so JS and CSS never disagree
// (and so the reduced-motion values apply here as well: they change the custom properties)
const dur = name => { const v = parseFloat(getComputedStyle(root).getPropertyValue("--mo-" + name)); return Number.isFinite(v) ? v : 220; };
const ease = (name = "ease") => getComputedStyle(root).getPropertyValue("--mo-" + name).trim() || "cubic-bezier(.2,.8,.2,1)";
const dist = name => parseFloat(getComputedStyle(root).getPropertyValue("--mo-" + name)) || 0;

// ---------------------------------------------------------------- lifecycle
function scope() {
  const ac = new AbortController(), undo = [], frames = new Set(), timers = new Set();
  const s = {
    signal: ac.signal,
    get alive() { return !ac.signal.aborted; },
    on(target, type, fn, opts) { target.addEventListener(type, fn, {...(opts || {}), signal: ac.signal}); return s; },
    frame(fn) {
      if (!s.alive) return 0;
      const id = requestAnimationFrame(t => { frames.delete(id); if (s.alive) fn(t); });
      frames.add(id); return id;
    },
    cancelFrame(id) { cancelAnimationFrame(id); frames.delete(id); },
    timeout(fn, ms) {
      if (!s.alive) return 0;
      const id = setTimeout(() => { timers.delete(id); if (s.alive) fn(); }, ms);
      timers.add(id); return id;
    },
    clear(id) { clearTimeout(id); timers.delete(id); },
    cleanup(fn) { undo.push(fn); return s; },
    dispose() {
      if (!s.alive) return;
      ac.abort();
      frames.forEach(cancelAnimationFrame); timers.forEach(clearTimeout); frames.clear(); timers.clear();
      undo.splice(0).reverse().forEach(f => { try { f(); } catch {} });
    },
  };
  return s;
}
// one instance of a primitive per element: attaching twice returns the first (no duplicate listeners)
const registry = new WeakMap();
function once(el, kind, make) {
  let m = registry.get(el);
  if (!m) registry.set(el, m = new Map());
  if (!m.has(kind)) m.set(kind, make());
  return m.get(kind);
}
function forget(el, kind) { registry.get(el)?.delete(kind); }

function announce(text) {
  if (!text) return;
  if (typeof document.ariaNotify === "function") { try { document.ariaNotify(text); return; } catch {} }
  const el = document.getElementById("ncLive"); if (!el) return;
  el.textContent = ""; setTimeout(() => { el.textContent = text; }, 40);
}

// ---------------------------------------------------------------- 1. toggle squash
// The squash (press, travel, spring) is CSS on the native checkbox. This adds what CSS cannot know: that a save is in flight
// and how it ended. The checkbox itself is never intercepted: it flips on the click, whatever the save does afterwards.
const toggle = (() => {
  const timers = new WeakMap();
  const mark = (el, state, hold) => {
    if (!el) return;
    clearTimeout(timers.get(el));
    if (state) el.setAttribute("data-mo-sw", state); else el.removeAttribute("data-mo-sw");
    if (hold) timers.set(el, setTimeout(() => el.removeAttribute("data-mo-sw"), hold));
  };
  const resolve = t => typeof t === "string" ? $(t) : t;
  // keyboard and label clicks have no :active, so the squash is replayed from the change event
  document.addEventListener("change", e => {
    const el = e.target;
    if (!(el instanceof HTMLInputElement) || !el.classList.contains("sw")) return;
    el.removeAttribute("data-mo-pop"); void el.offsetWidth; el.setAttribute("data-mo-pop", "");
    setTimeout(() => el.removeAttribute("data-mo-pop"), dur("d4") + 60);
  }, true);
  return {
    pending: t => mark(resolve(t), "pending"),
    // a page that redraws after saving passes the new element's selector: "#swStart"
    settle(t, ok, message) { mark(resolve(t), ok ? "ok" : "fail", ok ? 1000 : 1700); if (!ok) announce(message || "That setting was not saved"); },
    // pending, run the save, then ok; on failure put the switch back and say so
    async save(el, fn) {
      const want = el.checked;
      mark(el, "pending");
      try { const r = await fn(want); mark(el, "ok", 1000); return r; }
      catch (err) { el.checked = !want; settle_fail(el); throw err; }
    },
  };
  function settle_fail(el) { mark(el, "fail", 1700); announce("That setting was not saved"); }
})();

// ---------------------------------------------------------------- 2. hold to confirm
// Pointer Events + performance.now(). The action runs once; letting go early, leaving the button, a cancelled pointer, the
// window losing focus or the dialog closing all cancel and rewind. A click that did not come from a pointer (Enter or Space on
// the focused button, a screen reader's "activate") confirms at once: that is the keyboard alternative, and it is as
// deliberate as the dialog it sits in (focus starts on Cancel). Backends check every action again; this only slows the hand.
function hold(btn, opts = {}) {
  const {duration = 1000, onComplete, onProgress, onStart, onCancel, keyboardClick = true, blockPointerClick = true} = opts;
  return once(btn, "hold", () => {
    const s = scope();
    let phase = "idle", t0 = 0, raf = 0, done = false;
    const paint = p => btn.style.setProperty("--mo-hold-p", p.toFixed(3));
    const frame = () => {
      const p = clamp((performance.now() - t0) / duration, 0, 1);
      paint(p); onProgress?.(p);
      if (p >= 1) return finish();
      raf = s.frame(frame);
    };
    const stop = () => { s.cancelFrame(raf); raf = 0; btn.classList.remove("is-holding"); };
    function start(e) {
      if (done || phase === "holding" || !e.isPrimary || (e.pointerType === "mouse" && e.button !== 0)) return;
      if (btn.disabled || btn.getAttribute("aria-disabled") === "true") return;
      phase = "holding"; t0 = performance.now();
      btn.classList.add("is-holding"); onStart?.();
      raf = s.frame(frame);
    }
    function cancel(reason) {
      if (phase !== "holding") return;
      phase = "idle"; stop(); paint(0); onCancel?.(reason);
    }
    function finish() {
      if (done) return;
      done = true; phase = "done"; stop(); paint(1);
      onComplete?.();
    }
    s.on(btn, "pointerdown", start);
    s.on(btn, "pointerup", () => cancel("release"));
    s.on(btn, "pointercancel", () => cancel("cancel"));
    s.on(btn, "pointerleave", () => cancel("leave"));
    s.on(btn, "pointermove", e => {  // touch keeps its pointer captured, so leaving is checked by position
      if (phase !== "holding") return;
      const r = btn.getBoundingClientRect();
      if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) cancel("leave");
    });
    s.on(btn, "contextmenu", e => { if (phase === "holding" || e.pointerType === "touch") e.preventDefault(); });
    s.on(window, "blur", () => cancel("blur"));
    s.on(document, "visibilitychange", () => { if (document.hidden) cancel("hidden"); });
    s.on(btn, "click", e => {
      if (e.detail > 0) { if (blockPointerClick && !done) { e.preventDefault(); e.stopImmediatePropagation(); } return; }  // a pointer click is not a confirmation
      if (keyboardClick && !done) finish();
    }, {capture: true});
    s.cleanup(() => { stop(); paint(0); btn.classList.remove("is-holding"); });
    return {
      get done() { return done; },
      dispose() { s.dispose(); forget(btn, "hold"); },
    };
  });
}

// NC.confirm({..., hold: true}) turns the dialog's OK button into a hold button. nav.js stays as it is: the wrapper runs
// after the dialog has been filled in, and takes the hold away again when it closes.
(() => {
  const orig = NC.confirm; if (typeof orig !== "function") return;
  const dlg = document.getElementById("ncModal");
  let current = null;
  const release = () => {
    if (!current) return;
    const {ctl, ok, hint} = current; current = null;
    ctl.dispose(); ok.classList.remove("mo-hold"); ok.removeAttribute("aria-describedby"); hint.hidden = true;
  };
  dlg?.addEventListener("close", release);
  NC.confirm = (opts = {}) => {
    release();
    const result = orig(opts);  // fills the dialog synchronously, then waits for the answer
    const ok = document.getElementById("ncmOk");
    if (opts.hold && ok && dlg) {
      let hint = document.getElementById("ncmHoldHint");
      if (!hint) { hint = document.createElement("p"); hint.id = "ncmHoldHint"; hint.className = "mo-hold-hint"; dlg.querySelector(".rst-foot").after(hint); }
      const ms = opts.holdMs || 1000, secs = ms >= 1000 ? `${+(ms / 1000).toFixed(1)} second${ms === 1000 ? "" : "s"}` : `${ms} ms`;
      hint.textContent = `Press and hold the button for ${secs}. With a keyboard, press Enter.`; hint.hidden = false;
      ok.classList.add("mo-hold"); ok.setAttribute("aria-describedby", "ncmHoldHint");
      const ctl = hold(ok, {duration: ms, onComplete: () => ok.click()});  // a script click has no pointer (detail 0), so it passes the guard
      current = {ctl, ok, hint};
    }
    return result;
  };
})();

// ---------------------------------------------------------------- 3. magnetic button
// The label (an inner wrapper) follows the pointer by `max` px at most; the element, which is the hit area, never moves.
// Off for touch and coarse pointers and under reduced motion. One rAF loop, running only while the label is moving.
function magnetic(el, {max = 4} = {}) {
  max = clamp(max, 3, 6);
  return once(el, "magnetic", () => {
    let inner = el.querySelector(":scope > .mo-in");
    if (!inner) {
      inner = document.createElement("span"); inner.className = "mo-in";
      while (el.firstChild) inner.append(el.firstChild);
      el.append(inner);
    }
    const s = scope();
    let tx = 0, ty = 0, cx = 0, cy = 0, raf = 0;
    const active = () => finePointer.matches && !reduced();
    const draw = () => {
      raf = 0;
      cx += (tx - cx) * .22; cy += (ty - cy) * .22;
      const rest = Math.abs(tx - cx) < .05 && Math.abs(ty - cy) < .05;
      if (rest) { cx = tx; cy = ty; }
      inner.style.setProperty("--mo-mx", cx.toFixed(2) + "px"); inner.style.setProperty("--mo-my", cy.toFixed(2) + "px");
      if (!rest) raf = s.frame(draw);
    };
    const go = () => { if (!raf) raf = s.frame(draw); };
    s.on(el, "pointermove", e => {
      if (e.pointerType !== "mouse" || !active() || el.getAttribute("aria-disabled") === "true" || el.disabled) return;
      const r = el.getBoundingClientRect();
      tx = clamp((e.clientX - (r.left + r.width / 2)) / (r.width / 2), -1, 1) * max;
      ty = clamp((e.clientY - (r.top + r.height / 2)) / (r.height / 2), -1, 1) * max * .7;
      go();
    });
    const rest = () => { tx = 0; ty = 0; go(); };
    s.on(el, "pointerleave", rest); s.on(el, "pointercancel", rest); s.on(el, "blur", rest);
    s.on(rmq, "change", rest);
    s.cleanup(() => { inner.style.removeProperty("--mo-mx"); inner.style.removeProperty("--mo-my"); });
    return {dispose() { s.dispose(); forget(el, "magnetic"); }};
  });
}

// ---------------------------------------------------------------- 4. tap pill glide
// An absolutely positioned indicator, moved with WAAPI from where it visibly is (so a second tap mid-slide retargets without a
// jump). The container's own items stay in charge of semantics: aria-pressed, aria-current and aria-selected are not touched.
// The container may be re-rendered (innerHTML) at any time: a MutationObserver puts the indicator back where it was and slides it.
function glide(container, opts = {}) {
  const {active = '[aria-pressed="true"], [aria-current="page"], [aria-selected="true"], .on', variant = "pill"} = opts;
  return once(container, "glide", () => {
    const s = scope();
    let ind = null, last = null, anim = null, queued = 0;
    container.setAttribute("data-mo-glide", "");
    const ensure = () => {
      if (ind && ind.parentNode === container) return ind;
      ind = document.createElement("span"); ind.className = "mo-glide-ind"; ind.setAttribute("aria-hidden", "true");
      anim = null; container.append(ind); return ind;
    };
    const geometry = el => {
      const g = {x: el.offsetLeft, y: el.offsetTop, w: el.offsetWidth, h: el.offsetHeight};
      return variant === "underline" ? {x: g.x, y: g.y + g.h - 2, w: g.w, h: 2} : g;
    };
    function place(animate) {
      queued = 0;
      if (!s.alive) return;
      const target = [...container.children].find(c => c !== ind && c.matches(active));
      if (!target || !target.offsetWidth) { ready(false); last = null; return; }
      const i = ensure(), g = geometry(target);
      let from = last;
      if (anim) {  // retarget: start from where the indicator is right now
        const cs = getComputedStyle(i), m = new DOMMatrixReadOnly(cs.transform);
        from = {x: m.m41, y: m.m42, w: parseFloat(cs.width) || g.w, h: parseFloat(cs.height) || g.h};
        anim.cancel(); anim = null;
      }
      const to = `translate(${g.x}px, ${g.y}px)`;
      i.style.width = g.w + "px"; i.style.height = g.h + "px"; i.style.transform = to;
      const moved = from && (from.x !== g.x || from.y !== g.y || from.w !== g.w || from.h !== g.h);
      if (animate && moved && !reduced() && container.classList.contains("mo-ready")) {
        anim = i.animate([
          {transform: `translate(${from.x}px, ${from.y}px)`, width: from.w + "px", height: from.h + "px"},
          {transform: to, width: g.w + "px", height: g.h + "px"},
        ], {duration: dur("d4"), easing: ease("ease")});
        const mine = anim;
        mine.onfinish = mine.oncancel = () => { if (anim === mine) anim = null; };
      }
      last = g;
      ready(true);
    }
    // classList writes queue a mutation record even when nothing changes, and the observer below watches "class":
    // touch the container's class only when it really changes, and ignore the container's own class records,
    // or every placement schedules the next one (a frame loop on every idle page).
    const ready = on => { if (container.classList.contains("mo-ready") !== on) container.classList.toggle("mo-ready", on); };
    const schedule = animate => { if (!queued) queued = s.frame(() => place(animate)); };
    const mo = new MutationObserver(records => {
      const ours = records.every(r =>
        (r.type === "childList" && [...r.addedNodes, ...r.removedNodes].every(n => n === ind)) ||
        (r.type === "attributes" && r.target === container && r.attributeName === "class") ||
        (r.target === ind));
      if (!ours) schedule(true);
    });
    mo.observe(container, {attributes: true, attributeFilter: ["aria-pressed", "aria-current", "aria-selected", "class", "hidden"], subtree: true, childList: true, characterData: true});
    const ro = new ResizeObserver(() => schedule(false));
    const watchSizes = () => { ro.disconnect(); ro.observe(container); [...container.children].forEach(c => { if (c !== ind) ro.observe(c); }); };
    watchSizes();
    const refit = new MutationObserver(watchSizes); refit.observe(container, {childList: true});
    document.fonts?.ready.then(() => schedule(false));
    s.cleanup(() => { mo.disconnect(); ro.disconnect(); refit.disconnect(); anim?.cancel(); ind?.remove(); container.classList.remove("mo-ready"); container.removeAttribute("data-mo-glide"); });
    place(false);
    return {refresh: () => schedule(true), dispose() { s.dispose(); forget(container, "glide"); }};
  });
}

// ---------------------------------------------------------------- 5. skeleton handoff
const skeleton = (() => {
  const KEY = "nc_mo_h:";
  const saved = id => { try { return +sessionStorage.getItem(KEY + id) || 0; } catch { return 0; } };
  const save = (id, h) => { try { if (h > 24) sessionStorage.setItem(KEY + id, String(Math.round(h))); } catch {} };
  // index.html's <head> already reserved these heights (a <style data-mo-reserve>) before the first paint; they are let go here
  const unreserve = (host, id) => { host.style.minHeight = ""; if (id) document.querySelectorAll(`style[data-mo-reserve="${id}"]`).forEach(e => e.remove()); };
  const hasSkel = host => !!host.querySelector(":scope > .skel-wrap, :scope > .mo-skel");
  const handoff = (host, id) => {
    host.removeAttribute("aria-busy"); host.removeAttribute("data-mo-skel-stale"); host.setAttribute("data-mo-loaded", "");
    host.querySelector(":scope > .mo-skel-note")?.remove();
    const kids = [...host.children];
    kids.forEach(k => k.animate?.([{opacity: 0, transform: `translateY(${dist("dist-2")}px)`}, {opacity: 1, transform: "none"}],
      {duration: dur("d3"), easing: ease("ease-enter"), fill: "backwards"}));
    // content often arrives in two steps: keep the reserved height a moment longer, and keep learning the final height
    const ro = new ResizeObserver(() => save(id, host.offsetHeight)); ro.observe(host);
    setTimeout(() => { unreserve(host, id); ro.disconnect(); save(id, host.offsetHeight); }, 1400);
  };
  // A host that starts with a placeholder: it reserves the height its content had last time, so the content lands without a jump,
  // says in words when the wait is long, and when the content arrives it fades in and aria-busy goes away.
  function watch(host, {staleMs = 12000, id = host.id, note = true} = {}) {
    if (!host || host.hasAttribute("data-mo-loaded")) return null;
    return once(host, "skeleton", () => {
      const s = scope();
      host.setAttribute("data-mo-skeleton", ""); host.setAttribute("aria-busy", "true");
      const h = id && saved(id); if (h) host.style.minHeight = h + "px";
      s.timeout(() => {
        unreserve(host, id);
        if (!note || !hasSkel(host)) return;
        host.setAttribute("data-mo-skel-stale", "");
        const n = document.createElement("p"); n.className = "mo-skel-note"; n.setAttribute("role", "status");
        n.textContent = "Still loading. This is taking longer than usual."; host.append(n);
      }, staleMs);
      const mo = new MutationObserver(() => {
        if (host.querySelector(":scope > .mo-skel-note") && host.children.length === 1) return;
        if (hasSkel(host)) return;
        mo.disconnect(); handoff(host, id); s.dispose(); forget(host, "skeleton");
      });
      mo.observe(host, {childList: true});
      s.cleanup(() => mo.disconnect());
      return {dispose() { s.dispose(); forget(host, "skeleton"); }};
    });
  }
  const state = (host, kind, message, retry) => {
    host.removeAttribute("aria-busy"); host.setAttribute("data-mo-loaded", "");
    host.replaceChildren();
    const box = document.createElement("div"); box.className = "mo-state"; box.dataset.kind = kind; if (kind === "error") box.setAttribute("role", "alert");
    const p = document.createElement("p"); p.textContent = message; box.append(p);
    if (retry) { const b = document.createElement("button"); b.type = "button"; b.textContent = "Try again"; b.addEventListener("click", () => retry(), {once: true}); box.append(b); }
    host.append(box);
  };
  return {
    watch,
    // for content that is fetched on demand: shows the placeholder only if the wait passes `delay`, keeps what is already on
    // screen during a background refresh, and keeps a shown placeholder up for `min` ms so it never flashes
    begin(host, {delay = 160, min = 320, html = NC.skel?.(3) || ""} = {}) {
      if (host.hasAttribute("data-mo-loaded")) { host.setAttribute("aria-busy", "true"); return {end: () => host.removeAttribute("aria-busy")}; }  // refresh: old content stays
      host.setAttribute("aria-busy", "true");
      const h = host.id && saved(host.id); if (h) host.style.minHeight = h + "px";
      let shownAt = 0, ended = false;
      const t = setTimeout(() => { if (ended) return; shownAt = performance.now(); host.innerHTML = html; }, delay);
      return {
        end(content) {
          ended = true; clearTimeout(t);
          const wait = shownAt ? Math.max(0, min - (performance.now() - shownAt)) : 0;
          setTimeout(() => { if (content != null) host.innerHTML = content; handoff(host, host.id); }, wait);
        },
      };
    },
    error: (host, message, retry) => state(host, "error", message, retry),
    empty: (host, message) => state(host, "empty", message),
  };
})();

// ---------------------------------------------------------------- 6. button to progress
// States come from what the page actually knows (a request in flight, a poll of the backend's phase, a job's status). `progress`
// is a measured fraction 0..1, or null for "working, no number available": then the fill is an indeterminate sheen, never an
// invented percentage. All labels are stacked in one cell, so the button never changes size.
const STATES = ["idle", "pressed", "queued", "running", "completed", "failed", "cancelled"];
function progress(btn, opts = {}) {
  return once(btn, "progress", () => {
    const s = scope();
    const L = {idle: opts.labels?.idle ?? btn.textContent.trim(), queued: "Starting…", running: "Working…", completed: "Done", failed: "Failed", cancelled: "Cancelled", ...(opts.labels || {})};
    const glyph = {completed: "✓ ", failed: "✕ "};
    const guard = opts.guard || ["queued", "running"], back = {completed: 1600, failed: 3600, cancelled: 2200, ...(opts.clearAfter || {})};
    btn.classList.add("mo-pb"); btn.textContent = "";
    const fill = document.createElement("span"); fill.className = "mo-pb-fill"; fill.setAttribute("aria-hidden", "true");
    const inner = document.createElement("span"); inner.className = "mo-in";
    const labs = document.createElement("span"); labs.className = "mo-pb-labs";
    const slot = {};
    for (const k of ["idle", "queued", "running", "completed", "failed", "cancelled"]) {
      const sp = document.createElement("span"); sp.dataset.s = k; sp.textContent = (glyph[k] || "") + L[k]; slot[k] = sp; labs.append(sp);
    }
    inner.append(labs); btn.append(fill, inner);
    let state = "idle", timer = 0;
    const live = () => state === "queued" || state === "running";
    function set(next, o = {}) {
      if (!STATES.includes(next)) return;
      s.clear(timer);
      const was = state; state = next;
      btn.dataset.moState = next;
      const shown = next === "pressed" ? "idle" : next;
      for (const k in slot) slot[k].classList.toggle("is-on", k === shown && k !== "idle");
      if (o.label && slot[shown]) slot[shown].textContent = (glyph[shown] || "") + o.label;
      const det = o.progress != null && Number.isFinite(o.progress);
      if (live() && det) { btn.removeAttribute("data-mo-ind"); btn.style.setProperty("--mo-p", clamp(o.progress, 0, 1).toFixed(3)); }
      else if (live()) { btn.setAttribute("data-mo-ind", ""); btn.style.removeProperty("--mo-p"); }
      else { btn.removeAttribute("data-mo-ind"); btn.style.setProperty("--mo-p", next === "completed" ? "1" : "0"); }
      const busy = guard.includes(next);
      if (busy) { btn.setAttribute("aria-disabled", "true"); btn.setAttribute("aria-busy", "true"); } else { btn.removeAttribute("aria-disabled"); btn.removeAttribute("aria-busy"); }
      if (o.detail) btn.title = o.detail; else if (!live()) btn.removeAttribute("title");
      // what a screen reader hears: every real change of state, in words (not "pressed", not the quiet return to idle)
      if (o.announce !== false && next !== was && next !== "pressed" && next !== "idle")
        announce(typeof o.announce === "string" ? o.announce : o.detail || slot[shown]?.textContent.replace(/^[✓✕] /, ""));
      else if (typeof o.announce === "string") announce(o.announce);
      if (back[next]) timer = s.timeout(() => set("idle", {announce: false}), back[next]);
    }
    s.on(btn, "click", e => { if (guard.includes(state)) { e.preventDefault(); e.stopImmediatePropagation(); } }, {capture: true});  // no double submit
    s.on(btn, "pointerdown", e => { if (e.isPrimary && state === "idle") set("pressed", {announce: false}); });
    const release = () => { if (state === "pressed") set("idle", {announce: false}); };
    s.on(btn, "pointerup", release); s.on(btn, "pointerleave", release); s.on(btn, "pointercancel", release);
    set("idle");
    return {
      set,
      get state() { return state; },
      get busy() { return guard.includes(state); },
      dispose() { s.dispose(); btn.textContent = L.idle; btn.classList.remove("mo-pb"); ["data-mo-state", "data-mo-ind", "aria-busy", "aria-disabled"].forEach(a => btn.removeAttribute(a)); forget(btn, "progress"); },
    };
  });
}

// ---------------------------------------------------------------- 7. origin-aware menu
const PLACEMENTS = ["bottom-start", "bottom-end", "top-start", "top-end"];
const menu = (() => {
  const items = panel => [...panel.querySelectorAll('a[href], button:not([disabled]), [role^="menuitem"]')].filter(e => e.offsetParent !== null || getComputedStyle(e).position === "fixed");
  // the point the panel hangs from, in the panel's own box, so it grows out of the trigger
  function origin(panel, trigger) {
    const p = panel.getBoundingClientRect(), t = trigger.getBoundingClientRect();
    const ox = clamp(t.left + t.width / 2 - p.left, 0, p.width), oy = t.top + t.height / 2 < p.top + p.height / 2 ? 0 : p.height;
    panel.style.setProperty("--mo-ox", ox.toFixed(0) + "px"); panel.style.setProperty("--mo-oy", oy.toFixed(0) + "px");
    panel.classList.add("mo-menu");
  }
  function enter(panel, trigger) {
    if (trigger) origin(panel, trigger);
    const d = dist("dist-3");
    return panel.animate?.([{opacity: 0, transform: `scale(${reduced() ? 1 : .94}) translateY(${(panel.style.getPropertyValue("--mo-oy") === "0px" ? -d : d)}px)`}, {opacity: 1, transform: "none"}],
      {duration: dur("d3"), easing: ease("ease-enter")});
  }
  function arrows(panel, e) {
    const list = items(panel); if (!list.length) return false;
    const i = list.indexOf(document.activeElement);
    const to = e.key === "ArrowDown" ? list[(i + 1) % list.length] : e.key === "ArrowUp" ? list[(i - 1 + list.length) % list.length] : e.key === "Home" ? list[0] : e.key === "End" ? list.at(-1) : null;
    if (!to) return false;
    e.preventDefault(); to.focus(); return true;
  }
  // the full menu: fixed position, flipped when it would leave the viewport, closes on Escape / outside press / Tab, focus returns to the trigger
  function create({trigger, panel, placement = "bottom-start", gap = 6, onOpen, onClose} = {}) {
    return once(panel, "menu", () => {
      const s = scope(); let open = false, place = placement;
      panel.classList.add("mo-menu"); panel.setAttribute("data-mo-placed", ""); panel.hidden = true;
      trigger.setAttribute("aria-haspopup", "menu"); trigger.setAttribute("aria-expanded", "false");
      const position = () => {
        const t = trigger.getBoundingClientRect(), p = panel.getBoundingClientRect(), vw = innerWidth, vh = innerHeight, m = 8;
        let [v, h] = place.split("-");
        if (v === "bottom" && t.bottom + gap + p.height > vh - m && t.top - gap - p.height >= m) v = "top";
        else if (v === "top" && t.top - gap - p.height < m && t.bottom + gap + p.height <= vh - m) v = "bottom";
        let x = h === "end" ? t.right - p.width : t.left;
        x = clamp(x, m, Math.max(m, vw - p.width - m));
        let y = v === "bottom" ? t.bottom + gap : t.top - gap - p.height;
        y = clamp(y, m, Math.max(m, vh - p.height - m));
        panel.style.transform = `translate(${x.toFixed(0)}px, ${y.toFixed(0)}px)`;
        panel.style.setProperty("--mo-ox", clamp(t.left + t.width / 2 - x, 0, p.width).toFixed(0) + "px");
        panel.style.setProperty("--mo-oy", v === "bottom" ? "0px" : p.height.toFixed(0) + "px");
        panel.dataset.moSide = v;
      };
      function show(focusFirst) {
        if (open) return; open = true; panel.hidden = false; trigger.setAttribute("aria-expanded", "true");
        position();
        panel.animate?.([{opacity: 0, scale: reduced() ? 1 : .94}, {opacity: 1, scale: 1}], {duration: dur("d3"), easing: ease("ease-enter")});  // `scale` composes with the transform that positions it
        if (focusFirst) items(panel)[0]?.focus({preventScroll: true});
        onOpen?.();
      }
      function hide(restore = true) {
        if (!open) return; open = false; trigger.setAttribute("aria-expanded", "false");
        const done = () => { if (!open) panel.hidden = true; };
        const a = reduced() ? null : panel.animate?.([{opacity: 1}, {opacity: 0}], {duration: dur("d2"), easing: ease("ease-exit")});
        a ? (a.onfinish = done) : done();
        if (restore) trigger.focus({preventScroll: true});
        onClose?.();
      }
      s.on(trigger, "click", () => open ? hide() : show(false));
      s.on(trigger, "keydown", e => { if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); show(true); } });
      s.on(panel, "keydown", e => {
        if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); hide(); }
        else if (e.key === "Tab") hide(false);
        else arrows(panel, e);
      });
      s.on(document, "pointerdown", e => { if (open && !panel.contains(e.target) && !trigger.contains(e.target)) hide(false); });
      s.on(window, "resize", () => { if (open) position(); });
      s.on(window, "scroll", () => { if (open) position(); }, {capture: true, passive: true});
      s.cleanup(() => { panel.removeAttribute("data-mo-placed"); panel.style.transform = ""; });
      return {show, hide, get open() { return open; }, dispose() { s.dispose(); forget(panel, "menu"); }};
    });
  }
  // a panel somebody else opens and closes (it toggles `hidden`): give it its origin and entrance, and arrow keys
  function adopt(panel, trigger) {
    return once(panel, "menu-adopt", () => {
      const s = scope();
      const mo = new MutationObserver(() => { if (!panel.hidden) { enter(panel, trigger); } });
      mo.observe(panel, {attributes: true, attributeFilter: ["hidden"]});
      s.on(panel, "keydown", e => { arrows(panel, e); });
      s.on(trigger, "keydown", e => { if (e.key === "ArrowUp" || e.key === "ArrowDown") { if (panel.hidden) trigger.click(); e.preventDefault(); s.frame(() => items(panel)[0]?.focus({preventScroll: true})); } });
      s.cleanup(() => mo.disconnect());
      return {dispose() { s.dispose(); forget(panel, "menu-adopt"); }};
    });
  }
  return {create, adopt, origin, enter, arrows, items};
})();

// ---------------------------------------------------------------- 8. search that expands from an icon
// `box` holds the input (and its icon). Collapsed it is a 36px icon button (the CSS decides at which widths); it opens on click,
// focuses the input, stays open while there is a query, and closes again when it is empty and loses focus or gets Escape.
// onQuery(q, {signal}) is debounced; a newer query aborts the signal of the older one, so an old answer can be dropped.
function searchExpand(box, {input = box.querySelector("input"), label = "Search", onQuery, delay = 200, narrow = "(max-width: 700px)"} = {}) {
  return once(box, "sx", () => {
    const s = scope(), mq = matchMedia(narrow);
    box.setAttribute("data-mo-sx", "");
    const btn = document.createElement("button"); btn.type = "button"; btn.className = "mo-sx-toggle"; btn.textContent = label;
    btn.setAttribute("aria-label", label); btn.setAttribute("aria-expanded", "false"); if (input.id) btn.setAttribute("aria-controls", input.id);
    box.prepend(btn);
    const sync = () => { const collapsed = mq.matches && !box.classList.contains("is-open"); input.inert = collapsed; btn.setAttribute("aria-expanded", String(!collapsed)); };
    const open = () => { box.classList.add("is-open"); sync(); s.frame(() => input.focus({preventScroll: true})); };
    const close = (focus) => { if (input.value) return; box.classList.remove("is-open"); sync(); if (focus && mq.matches) btn.focus({preventScroll: true}); };
    let ctl = null, timer = 0;
    s.on(btn, "click", open);
    s.on(input, "input", () => {
      box.classList.toggle("is-open", true); sync();
      if (!onQuery) return;
      s.clear(timer); ctl?.abort();
      timer = s.timeout(() => { ctl = new AbortController(); onQuery(input.value, {signal: ctl.signal}); }, delay);
    });
    s.on(input, "blur", () => s.timeout(() => { if (!box.contains(document.activeElement)) close(false); }, 120));
    s.on(input, "keydown", e => {
      if (e.key !== "Escape") return;
      if (input.value) { input.value = ""; input.dispatchEvent(new Event("input", {bubbles: true})); e.stopPropagation(); }
      else if (mq.matches) { e.stopPropagation(); close(true); }
    });
    s.on(mq, "change", sync);
    if (input.value) box.classList.add("is-open");
    sync();
    s.cleanup(() => { ctl?.abort(); btn.remove(); input.inert = false; box.removeAttribute("data-mo-sx"); box.classList.remove("is-open"); });
    return {open, close, dispose() { s.dispose(); forget(box, "sx"); }};
  });
}

// ---------------------------------------------------------------- 9. velocity tilt (opt-in)
// The tilt follows how fast the pointer moves over an element, not where it is: 1-3 degrees at most, smoothed. One pointermove
// listener for every element, added with the first and removed with the last. Not enabled in NetCheck (see docs/MOTION.md).
const tilt = (() => {
  const els = new Set(); let s = null, raf = 0, lastX = 0, lastY = 0, lastT = 0, vx = 0, vy = 0, cur = {x: 0, y: 0}, hot = null, max = 2;
  const frame = () => {
    raf = 0;
    vx *= .9; vy *= .9;
    const tx = clamp(vx * 1.4, -max, max), ty = clamp(-vy * 1.4, -max, max);
    cur.x += (tx - cur.x) * .18; cur.y += (ty - cur.y) * .18;
    for (const el of [...els]) { if (!el.isConnected) els.delete(el); }
    if (hot && els.has(hot)) { hot.style.setProperty("--mo-tilt-y", cur.x.toFixed(2) + "deg"); hot.style.setProperty("--mo-tilt-x", cur.y.toFixed(2) + "deg"); }
    const still = Math.abs(vx) < .02 && Math.abs(vy) < .02 && Math.abs(cur.x) < .02 && Math.abs(cur.y) < .02;
    if (still) { settle(); return; }
    if (s) raf = s.frame(frame);
  };
  function settle() {
    if (hot) { hot.style.removeProperty("--mo-tilt-x"); hot.style.removeProperty("--mo-tilt-y"); hot.classList.remove("is-tilting"); }
    hot = null; cur = {x: 0, y: 0}; vx = vy = 0;
  }
  function move(e) {
    if (e.pointerType !== "mouse" || reduced() || !finePointer.matches) return;
    const el = e.target instanceof Element ? e.target.closest("[data-mo-tilt]") : null;
    if (el !== hot) { if (hot) { hot.style.removeProperty("--mo-tilt-x"); hot.style.removeProperty("--mo-tilt-y"); hot.classList.remove("is-tilting"); } hot = el && els.has(el) ? el : null; cur = {x: 0, y: 0}; vx = vy = 0; }
    const now = performance.now(), dt = Math.max(8, now - lastT);
    vx = vx * .75 + ((e.clientX - lastX) / dt) * .25 * 16; vy = vy * .75 + ((e.clientY - lastY) / dt) * .25 * 16;
    lastX = e.clientX; lastY = e.clientY; lastT = now;
    if (hot) { hot.classList.add("is-tilting"); max = clamp(+hot.dataset.moTilt || 2, 1, 3); if (!raf && s) raf = s.frame(frame); }
  }
  return {
    attach(el, {max: m = 2} = {}) {
      el.setAttribute("data-mo-tilt", String(clamp(m, 1, 3))); els.add(el);
      if (!s) { s = scope(); s.on(document, "pointermove", move, {passive: true}); }
      return () => tilt.detach(el);
    },
    detach(el) {
      els.delete(el); el.removeAttribute("data-mo-tilt"); el.style.removeProperty("--mo-tilt-x"); el.style.removeProperty("--mo-tilt-y");
      if (hot === el) hot = null;
      if (!els.size && s) { s.dispose(); s = null; raf = 0; }
    },
    get size() { return els.size; },
  };
})();

// ---------------------------------------------------------------- 10. liquid state fill (opt-in)
const liquid = {
  mount(el) {
    return once(el, "liquid", () => {
      el.classList.add("mo-liquid");
      const f = document.createElement("span"); f.className = "mo-liquid-fill"; f.setAttribute("aria-hidden", "true");
      f.innerHTML = '<svg viewBox="0 0 200 10" preserveAspectRatio="none"><path d="M0 5 Q25 0 50 5 T100 5 T150 5 T200 5 V10 H0Z"/></svg>';
      el.prepend(f);
      return {set: p => el.style.setProperty("--mo-p", clamp(p, 0, 1).toFixed(3)), dispose() { f.remove(); el.classList.remove("mo-liquid"); el.style.removeProperty("--mo-p"); forget(el, "liquid"); }};
    });
  },
};

// ---------------------------------------------------------------- the page's own controls
// Everything below only finds elements that already exist and gives them the primitives; nothing is added to the page.
const attachStatic = () => {
  for (const sel of ["#grpTabs", "#tfRange", "#devFilters", "#relFilters", ".lm-ctl .seg", 'section[data-v="usage"] .seg']) {
    document.querySelectorAll(sel).forEach(el => glide(el, {variant: sel === "#grpTabs" ? "underline" : "pill"}));
  }
  document.querySelectorAll(".skel-wrap").forEach(w => { const host = w.parentElement; if (host && host.id) skeleton.watch(host); });
  // sections that start empty and fill from data: no placeholder, but they hold the height they had last time
  for (const [id, staleMs] of [["hmToday", 12000], ["hmCards", 12000], ["hmAttn", 2500]]) {  // "needs attention" may stay empty: its hold is short
    const h = document.getElementById(id); if (h && !h.children.length) skeleton.watch(h, {note: false, staleMs});
  }
  const dev = $("#devSearch")?.closest(".search-box"); if (dev) searchExpand(dev, {label: "Search devices"});
  const pdf = $("#audPdf"); if (pdf) magnetic(pdf);  // the report's primary action
  const nm = $("#navMore"), sheet = $("#navMoreSheet"); if (nm && sheet) menu.adopt(sheet, nm);
  const hs = $("#hdrSearchList"), hi = $("#hdrSearch"); if (hs && hi) {
    new MutationObserver(() => { if (!hs.hidden) menu.enter(hs, hi); }).observe(hs, {attributes: true, attributeFilter: ["hidden"]});
  }
};

// ---------------------------------------------------------------- 11. changed reading
// Pages re-render their figures from scratch on every update. After a render, changed(container) compares each item's value
// with the one shown last time and marks the ones that differ, so the eye catches what moved. The new value is shown at once
// (nothing is counted up or tweened); only its colour starts in the measured-data blue and settles. Never on the first render,
// never for a missing value, and not while the container is out of sight (it would flash later, out of context).
const shownValues = new WeakMap();
function changed(container, {item = ":scope > *", key = ".k", value = ".v", skip = null} = {}) {
  if (!container) return;
  const prev = shownValues.get(container), next = new Map();
  const visible = !document.hidden && (container.checkVisibility ? container.checkVisibility() : container.offsetWidth > 0);
  container.querySelectorAll(item).forEach((it, i) => {
    const v = it.querySelector(value); if (!v) return;
    const k = it.querySelector(key)?.textContent.trim() || String(i), t = v.textContent.trim();
    if (skip?.test(k)) return;
    next.set(k, t);
    if (visible && prev?.has(k) && prev.get(k) !== t && t !== "–") {
      v.setAttribute("data-mo-changed", "");
      v.addEventListener("animationend", () => v.removeAttribute("data-mo-changed"), {once: true});
    }
  });
  shownValues.set(container, next);
}

NC.motion = {reduced, dur, ease, dist, scope, announce, toggle, hold, magnetic, glide, skeleton, progress, menu, searchExpand, tilt, liquid, changed, PLACEMENTS};
attachStatic();
})();
