// NetCheck core UI & navigation: hash routing with view transitions, pub/sub bus, nav badges,
// theme preference (System / Light / Dark), shared native <dialog> helpers, and accessible toasts.
// Loaded before every other script.
(() => {
const data = {}, subs = [];
const escH = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));

// ---------- Top-layer <dialog> animation + closedby="any" fallback ----------
let supportsDisplayTransition;
function canTransitionDisplay() {
  if (supportsDisplayTransition !== undefined) return supportsDisplayTransition;
  if (!window.CSS?.supports?.("transition-behavior", "allow-discrete") || !document.body) return false;
  const probe = document.createElement("div");
  probe.style.cssText = "transition: display 1s allow-discrete !important; display: block;";
  document.body.appendChild(probe);
  getComputedStyle(probe).display;
  probe.style.display = "none";
  supportsDisplayTransition = getComputedStyle(probe).display === "block";
  probe.remove();
  return supportsDisplayTransition;
}
function supportsTopLayerExit() {
  return Boolean(window.CSS?.supports?.("overlay", "auto") && canTransitionDisplay());
}
async function closeDialog(d, canClose = () => true) {
  if (!d || !d.open || !canClose()) return;
  if (!supportsTopLayerExit()) {
    d.setAttribute("data-closing", "");
    const anims = d.getAnimations({subtree: true});
    if (anims.length > 0) {
      await Promise.race([Promise.allSettled(anims.map(a => a.finished)), new Promise(r => setTimeout(r, 600))]);
    }
    if (!d.hasAttribute("data-closing")) return;
    d.removeAttribute("data-closing");
  }
  d.close();
}
function wireDialog(d, canClose = () => true) {
  if (!d || d.dataset.ncWired) return;
  d.dataset.ncWired = "1";
  d.addEventListener("cancel", e => {
    e.preventDefault();
    if (canClose()) closeDialog(d, canClose);
  });
  d.addEventListener("close", () => {
    d.returnValue = "";
    flushQueuedToasts();
  });
  if (!("closedBy" in HTMLDialogElement.prototype)) {
    const outside = e => {
      const r = d.getBoundingClientRect();
      return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
    };
    let pressedOutside = false;
    d.addEventListener("pointerdown", e => { pressedOutside = d.getAttribute("closedby") === "any" && outside(e); });
    d.addEventListener("pointerup", e => {
      if (pressedOutside && d.getAttribute("closedby") === "any" && outside(e) && canClose()) closeDialog(d, canClose);
      pressedOutside = false;
    });
  }
  d.querySelector('form[method="dialog"]')?.addEventListener("submit", e => {
    if (!supportsTopLayerExit()) { e.preventDefault(); closeDialog(d, canClose); }
  });
}

// ---------- Shared confirm / prompt native modal (#ncModal) ----------
const ICON_WARN = `<svg viewBox="0 0 24 24"><path d="M12 9v4M12 17h.01"/><path d="M10.3 3.9L1.8 18.4A2 2 0 0 0 3.5 21h17a2 2 0 0 0 1.7-2.6L13.7 3.9a2 2 0 0 0-3.4 0z"/></svg>`;
const ICON_EDIT = `<svg viewBox="0 0 24 24"><path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/></svg>`;
const ICON_INFO = `<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M12 8h.01M11 12h1v4h1"/></svg>`;
const ICON_CHECK = `<svg class="t-ic" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 13l4 4L19 7"/></svg>`;
const ICON_ERR = `<svg class="t-ic" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 8v5M12 16h.01"/></svg>`;
const ICON_TINFO = `<svg class="t-ic" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8h.01"/></svg>`;
const ICON_X = `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18"/></svg>`;

const ncModal = document.getElementById("ncModal");
let modalResolve = null, modalMode = "confirm";
if (ncModal) {
  wireDialog(ncModal);
  const finish = val => {
    const res = modalResolve; modalResolve = null;
    closeDialog(ncModal);
    if (res) res(val);
  };
  ncModal.addEventListener("close", () => {
    if (modalResolve) { const res = modalResolve; modalResolve = null; res(modalMode === "prompt" ? null : false); }
  });
  document.getElementById("ncmCloseX").onclick = () => finish(modalMode === "prompt" ? null : false);
  document.getElementById("ncmCancel").onclick = () => finish(modalMode === "prompt" ? null : false);
  document.getElementById("ncmOk").onclick = () => finish(modalMode === "prompt" ? document.getElementById("ncmInput").value : true);
  document.getElementById("ncmInput").addEventListener("keydown", e => {
    if (e.key === "Enter") { e.preventDefault(); finish(e.target.value); }
  });
}

function openModal(mode, opts = {}) {
  if (!ncModal) return Promise.resolve(mode === "prompt" ? prompt(opts.body || opts.title || "", opts.value || "") : confirm(opts.body || opts.title || ""));
  if (modalResolve) { const prev = modalResolve; modalResolve = null; prev(modalMode === "prompt" ? null : false); }
  modalMode = mode;
  ncModal.removeAttribute("data-closing");
  const badge = document.getElementById("ncmBadge");
  const tone = opts.tone || (mode === "prompt" ? "accent" : "warning");
  badge.className = "rst-badge" + (tone === "danger" ? " is-err" : tone === "warning" ? " is-warn" : "");
  badge.innerHTML = mode === "prompt" ? ICON_EDIT : tone === "info" ? ICON_INFO : ICON_WARN;
  document.getElementById("ncmTitle").textContent = opts.title || (mode === "prompt" ? "Enter value" : "Are you sure?");
  const sub = document.getElementById("ncmSub");
  sub.textContent = opts.sub || "";
  sub.hidden = !opts.sub;
  const body = document.getElementById("ncmBody");
  body.textContent = opts.body || "";
  body.hidden = !opts.body;
  const wrap = document.getElementById("ncmInputWrap"), inp = document.getElementById("ncmInput"), lbl = document.getElementById("ncmInputLabel");
  wrap.hidden = mode !== "prompt";
  if (mode === "prompt") {
    lbl.textContent = opts.label || "Name";
    inp.value = opts.value ?? "";
    inp.placeholder = opts.placeholder || "";
  }
  const ok = document.getElementById("ncmOk"), cancel = document.getElementById("ncmCancel");
  ok.textContent = opts.okLabel || (mode === "prompt" ? "Save" : "Continue");
  ok.className = tone === "danger" ? "danger" : "primary";
  cancel.textContent = opts.cancelLabel || "Cancel";
  if (!ncModal.open) ncModal.showModal();
  requestAnimationFrame(() => {
    if (mode === "prompt") { inp.focus(); inp.select(); }
    else cancel.focus();
  });
  return new Promise(r => { modalResolve = r; });
}

// ---------- Accessible toast notifications (popover="manual" + graceful fallback) ----------
const toastRegion = document.getElementById("ncToasts");
const liveRegion = document.getElementById("ncLive");
const hasPopover = Object.hasOwn(HTMLElement.prototype, "popover");
const activeToasts = [], queuedToasts = [];
let toastSeq = 0;

function layoutPopoverToasts() {
  if (!hasPopover) return;
  let y = 0;
  for (let i = activeToasts.length - 1; i >= 0; i--) {
    const t = activeToasts[i];
    t.el.style.setProperty("--toast-y", y + "px");
    y += (t.el.offsetHeight || 42) + 8;
  }
}
function announce(text) {
  if (typeof document.ariaNotify === "function") {
    try { document.ariaNotify(text); return; } catch {}
  }
  if (!liveRegion) return;
  liveRegion.textContent = "";
  setTimeout(() => { liveRegion.textContent = text; }, 40);
}
function dismissToast(entry, manual) {
  const idx = activeToasts.indexOf(entry);
  if (idx === -1) return;
  clearTimeout(entry.timer);
  const wasFocused = entry.el.contains(document.activeElement);
  activeToasts.splice(idx, 1);
  if (hasPopover) {
    try { if (entry.el.matches(":popover-open")) entry.el.hidePopover(); } catch {}
  } else {
    entry.el.classList.remove("is-show");
  }
  layoutPopoverToasts();
  setTimeout(() => entry.el.remove(), 260);
  if (manual && wasFocused) {
    const next = activeToasts[activeToasts.length - 1];
    if (next) next.closeBtn.focus({preventScroll: true});
    else if (entry.trigger && document.contains(entry.trigger)) entry.trigger.focus({preventScroll: true});
  }
}
function showToast(message, opts = {}) {
  const text = String(message || "").trim();
  if (!text || !toastRegion) return;
  // Don't surface toasts behind an open modal dialog (wait until it closes)
  if (document.querySelector("dialog[open]")) {
    queuedToasts.push({message: text, opts});
    return;
  }
  const tone = opts.tone || "good";
  const duration = opts.duration ?? (tone === "error" ? 6500 : 3800);
  const id = `ncToast-${++toastSeq}`;
  const el = document.createElement("div");
  el.id = id;
  el.className = "nc-toast" + (tone === "error" ? " is-err" : tone === "info" ? " is-info" : "");
  el.setAttribute("data-noterm", "");
  if (hasPopover) el.setAttribute("popover", "manual");
  const icon = tone === "error" ? ICON_ERR : tone === "info" ? ICON_TINFO : ICON_CHECK;
  el.innerHTML = `${icon}<span class="t-msg">${escH(text)}</span>` +
    `<button type="button" class="t-x" aria-label="Dismiss notification"${hasPopover ? ` popovertarget="${id}" popovertargetaction="hide"` : ""}>${ICON_X}</button>`;
  toastRegion.appendChild(el);
  const closeBtn = el.querySelector(".t-x");
  const entry = {el, closeBtn, timer: null, paused: false, trigger: document.activeElement instanceof HTMLElement ? document.activeElement : null};
  const arm = () => {
    if (!duration || entry.paused) return;
    clearTimeout(entry.timer);
    entry.timer = setTimeout(() => {
      if (el.contains(document.activeElement)) return;
      dismissToast(entry, false);
    }, duration);
  };
  el.addEventListener("pointerenter", () => { entry.paused = true; clearTimeout(entry.timer); });
  el.addEventListener("pointerleave", () => { entry.paused = false; arm(); });
  el.addEventListener("focusin", () => { entry.paused = true; clearTimeout(entry.timer); });
  el.addEventListener("focusout", () => { if (!el.contains(document.activeElement)) { entry.paused = false; arm(); } });
  closeBtn.addEventListener("click", () => dismissToast(entry, true));
  if (hasPopover) {
    el.addEventListener("toggle", e => { if (e.newState === "closed") dismissToast(entry, false); });
  }
  activeToasts.push(entry);
  while (activeToasts.length > 3) dismissToast(activeToasts[0], false);
  if (hasPopover) {
    try { el.showPopover(); } catch {}
    layoutPopoverToasts();
  } else {
    requestAnimationFrame(() => requestAnimationFrame(() => el.classList.add("is-show")));
  }
  announce(text);
  arm();
}
function flushQueuedToasts() {
  if (document.querySelector("dialog[open]") || !queuedToasts.length) return;
  const batch = queuedToasts.splice(0, queuedToasts.length);
  for (const item of batch) showToast(item.message, item.opts);
}

// ---------- Color scheme preference (System / Light / Dark) ----------
const THEME_KEY = "color-scheme";
const metaCS = document.querySelector('meta[name="color-scheme"]');
const darkMQ = matchMedia("(prefers-color-scheme: dark)");
function getTheme() {
  const c = metaCS?.content;
  return c === "light" || c === "dark" ? c : "system";
}
function setTheme(mode, persist = true) {
  const val = mode === "light" || mode === "dark" ? mode : "system";
  if (metaCS) metaCS.content = val === "system" ? "light dark" : val;
  if (persist) {
    try {
      if (val === "system") localStorage.removeItem(THEME_KEY);
      else localStorage.setItem(THEME_KEY, val);
    } catch {}
  }
  window.dispatchEvent(new CustomEvent("nc:theme", {detail: {mode: val, systemDark: darkMQ.matches}}));
}
window.addEventListener("storage", e => {
  if (e.key === THEME_KEY) setTheme(e.newValue === "light" || e.newValue === "dark" ? e.newValue : "system", false);
});
darkMQ.addEventListener("change", () => {
  window.dispatchEvent(new CustomEvent("nc:theme", {detail: {mode: getTheme(), systemDark: darkMQ.matches}}));
});

// ---------- Shared UI primitives ----------
const skel = (n = 3) => `<div class="skel-wrap" aria-hidden="true"><div class="skel lg"></div>` +
  Array.from({length: Math.max(1, n - 1)}, (_, i) => `<div class="skel ${i % 2 ? "sm" : "md"}"></div>`).join("") + `</div>`;

// Accurate proportional bar (0%..100% inside a consistent full-width track)
function bar(down, up, max) {
  const d = Math.max(0, down || 0), u = Math.max(0, up || 0), tot = d + u;
  const pct = tot > 0 ? Math.max(1.5, Math.min(100, 100 * tot / Math.max(max || 1, tot))) : 0;
  return `<div class="bar-track">${pct ? `<div class="bar-fill" style="width:${pct.toFixed(1)}%">${d ? `<span class="d" style="flex:${d}"></span>` : ""}${u ? `<span class="u" style="flex:${u}"></span>` : ""}</div>` : ""}</div>`;
}

window.NC = {
  data,
  publish(key, value) { data[key] = value; for (const f of subs) { try { f(key, value); } catch (e) { console.error(e); } } },
  on(f) { subs.push(f); },
  // text: short label ("3", "live"); level: good | warning | serious | critical | accent; no text + level = a dot
  badge(mod, text, level, tip) {
    const el = document.querySelector(`[data-badge="${mod}"]`); if (!el) return;
    el.textContent = text || ""; el.title = tip || "";
    el.className = "nb" + (level ? " " + level : "") + (!text && level ? " dot-only" : "");
    el.hidden = !text && !level;
  },
  toast: showToast,
  confirm: opts => openModal("confirm", opts),
  prompt: opts => openModal("prompt", opts),
  closeDialog,
  wireDialog,
  supportsTopLayerExit,
  theme: {get: getTheme, set: setTheme, systemDark: () => darkMQ.matches},
  skel,
  bar,
};

// the label doubles as a tooltip when the sidebar shrinks to icons
document.querySelectorAll("#modnav a").forEach(a => a.title = a.querySelector(".nl")?.textContent || "");
// make every module heading programmatically focusable for view transition accessibility routing
document.querySelectorAll(".module .mod-title").forEach(h => { if (!h.hasAttribute("tabindex")) h.tabIndex = -1; });

// ---------- status in the browser tab: favicon dot + title prefix, so a background tab still shows trouble ----------
// Sources ("incident", "server", "reboot") each set {level, text} or null; the most severe one wins.
let baseTitle = document.title, statusSrc = {};
const LEVEL = {critical: [3, "#e5484d"], muted: [2, "#8a919c"], warning: [1, "#e0a400"]};
function favicon(color) {
  const dot = color ? `<circle cx="25" cy="25" r="7" fill="${color}" stroke="#fff" stroke-width="2.5"/>` : "";
  return "data:image/svg+xml," + encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><rect width="32" height="32" rx="8" fill="#2370d1"/>` +
    `<path d="M5 17.5h5.5l3.6-9 5.8 16 3.6-7H27" fill="none" stroke="#fff" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round"/>${dot}</svg>`);
}
function applyStatus() {
  const top = Object.values(statusSrc).filter(Boolean).sort((a, b) => (LEVEL[b.level]?.[0] || 0) - (LEVEL[a.level]?.[0] || 0))[0];
  document.title = top ? `${top.text} · ${baseTitle}` : baseTitle;
  const href = favicon(top ? LEVEL[top.level]?.[1] : null), link = document.getElementById("favicon");
  if (link && link.getAttribute("href") !== href) link.setAttribute("href", href);
}
function setStatus(source, st) {
  if (JSON.stringify(statusSrc[source] || null) === JSON.stringify(st || null)) return;
  statusSrc[source] = st || null;
  applyStatus();
}
window.NC.setStatus = setStatus;
applyStatus();

const mods = [...document.querySelectorAll(".module")];
const names = mods.map(m => m.dataset.mod);
let current = null;

function show() {
  let want = "";
  try { want = decodeURIComponent(location.hash.slice(1)); } catch {}
  const name = names.includes(want) ? want : "overview";
  if (name === current) return;
  const first = current === null; current = name;
  const apply = () => {
    mods.forEach(m => m.hidden = m.dataset.mod !== name);
    let label = "";
    document.querySelectorAll("#modnav a").forEach(a => {
      if (a.dataset.mod === name) { a.setAttribute("aria-current", "page"); label = a.querySelector(".nl")?.textContent || ""; }
      else a.removeAttribute("aria-current");
    });
    baseTitle = name === "overview" ? "NetCheck" : `${label} · NetCheck`;
    applyStatus();
    if (!first) window.scrollTo(0, 0);
    const strip = document.querySelector("#modnav"), link = strip?.querySelector(`a[data-mod="${name}"]`);
    if (link && strip.scrollWidth > strip.clientWidth)  // phone width: keep the active tab visible in the strip
      strip.scrollLeft += link.getBoundingClientRect().left - strip.getBoundingClientRect().left - (strip.clientWidth - link.offsetWidth) / 2;
    window.dispatchEvent(new CustomEvent("nc:show", {detail: name}));
  };
  const focusHeading = () => {
    if (first) return;
    const h = document.querySelector(`.module[data-mod="${name}"] .mod-title`);
    if (h) h.focus({preventScroll: true});
  };
  const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (!first && !reduce && typeof document.startViewTransition === "function") {
    try {
      const vt = document.startViewTransition(apply);
      vt.finished.finally(focusHeading);
      return;
    } catch {}
  }
  apply();
  focusHeading();
}

// the sidebar sticks just below the header, whose height changes when it wraps
// defer via rAF and guard on real height change to avoid ResizeObserver loop notifications
const hdr = document.querySelector("header");
if (hdr) {
  let lastH = 0, raf = 0;
  new ResizeObserver(() => {
    if (raf) return;
    raf = requestAnimationFrame(() => {
      raf = 0;
      const h = hdr.offsetHeight;
      if (h && h !== lastH) { lastH = h; document.documentElement.style.setProperty("--hdr-h", h + "px"); }
    });
  }).observe(hdr);
}

addEventListener("hashchange", show);
show();
})();
