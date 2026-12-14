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

// ---------- device icons: simple line drawings by device type (identify.py's types) ----------
const DEV_PATHS = {
  laptop: '<rect x="4" y="5" width="16" height="11" rx="1.6"/><path d="M2 19h20"/>',
  phone: '<rect x="7" y="2.5" width="10" height="19" rx="2.5"/><path d="M11 18.5h2"/>',
  tablet: '<rect x="4.5" y="3" width="15" height="18" rx="2.2"/><path d="M11 18h2"/>',
  watch: '<rect x="7" y="7" width="10" height="10" rx="2.5"/><path d="M9 7l.6-4h4.8l.6 4M9 17l.6 4h4.8l.6-4"/>',
  tv: '<rect x="2.5" y="4.5" width="19" height="12" rx="1.6"/><path d="M8 20h8M12 16.5V20"/>',
  printer: '<path d="M7 8V3.5h10V8"/><rect x="3.5" y="8" width="17" height="8" rx="1.6"/><path d="M7 13.5h10V20.5H7z"/>',
  camera: '<path d="M4 8h3l1.6-2.5h6.8L17 8h3v11H4z"/><circle cx="12" cy="13.2" r="3.4"/>',
  bulb: '<path d="M9 18h6M10 21h4"/><path d="M12 3a6 6 0 0 0-3.5 10.9c.6.5 1 1.2 1 2.1h5c0-.9.4-1.6 1-2.1A6 6 0 0 0 12 3z"/>',
  game: '<path d="M7 9h10a4 4 0 0 1 3.9 4.9l-.8 3.3a2 2 0 0 1-3.4.9L14.5 16h-5l-2.2 2.1a2 2 0 0 1-3.4-.9l-.8-3.3A4 4 0 0 1 7 9z"/><path d="M8 11.5v3M6.5 13h3M15.5 12.5h.01M17.5 14h.01"/>',
  speaker: '<rect x="6" y="2.5" width="12" height="19" rx="3"/><circle cx="12" cy="14" r="3.4"/><path d="M12 6.5h.01"/>',
  router: '<rect x="3" y="13" width="18" height="7" rx="2"/><path d="M7 16.5h.01M11 16.5h.01"/><path d="M8.5 9.5a5 5 0 0 1 7 0M6 7a8.5 8.5 0 0 1 12 0"/>',
  server: '<rect x="4" y="3.5" width="16" height="7" rx="1.5"/><rect x="4" y="13.5" width="16" height="7" rx="1.5"/><path d="M8 7h.01M8 17h.01"/>',
  desktop: '<rect x="6.5" y="2.5" width="11" height="19" rx="2"/><path d="M6.5 7.5h11M10 17.5h4"/><circle cx="12" cy="5" r=".6"/>',
  console: '<rect x="2.5" y="8" width="19" height="8.5" rx="2.6"/><path d="M6.2 12.25h3.6M14.6 11.5h.01M17.6 13h.01"/>',
  streamer: '<rect x="3.5" y="7.5" width="17" height="9" rx="2.8"/><path d="M10.4 10.3v3.4l2.9-1.7z"/>',
  thermostat: '<circle cx="12" cy="13.5" r="7.5"/><path d="M12 13.5l3.2-3.2M12 3.7v1.6M7.6 5.8l.8 1.2M16.4 5.8l-.8 1.2"/>',
  plug: '<rect x="5.5" y="3" width="13" height="18" rx="3.2"/><path d="M9.5 8.2V5.5M14.5 8.2V5.5"/><circle cx="12" cy="14.2" r="2.6"/>',
  board: '<rect x="3.5" y="5.5" width="17" height="13" rx="2"/><rect x="7" y="9" width="4.2" height="4.2" rx=".7"/><path d="M14.2 9.2h2.6M14.2 11.6h2.6M14.2 14h2.6"/>',
  reader: '<rect x="5.5" y="3" width="13" height="18" rx="1.8"/><path d="M8.5 7.8h7M8.5 11h7M8.5 14.2h4.2"/>',
  car: '<path d="M4.6 15.2l1.5-4.6a2.2 2.2 0 0 1 2.1-1.5h7.6a2.2 2.2 0 0 1 2.1 1.5l1.5 4.6"/><rect x="3" y="15.2" width="18" height="4.3" rx="1.8"/><circle cx="7.4" cy="17.4" r="1"/><circle cx="16.6" cy="17.4" r="1"/>',
  appliance: '<rect x="4.5" y="2.8" width="15" height="18.4" rx="2.4"/><circle cx="12" cy="13.2" r="4.3"/><path d="M7.4 6.4h2.4M15.4 6.4h.01"/>',
  robot: '<circle cx="12" cy="12" r="8.6"/><circle cx="12" cy="12" r="3.6"/><path d="M12 3.4v2.2"/>',
  voip: '<path d="M5.2 4.2h3.6l1.6 4.1-2.1 1.6a10.2 10.2 0 0 0 6 6l1.6-2.1 4.1 1.6v3.6a2 2 0 0 1-2.2 2A15.8 15.8 0 0 1 3.2 6.4a2 2 0 0 1 2-2.2z"/>',
  unknown: '<circle cx="12" cy="12" r="9"/><path d="M9.5 9.6a2.6 2.6 0 1 1 3.6 2.4c-.7.3-1.1.9-1.1 1.6v.4M12 17.3v.2"/>',
};
const DEV_KIND = {"This PC": "laptop", "Computer": "laptop", "Computer (Windows)": "laptop", "Mac": "laptop", "Linux / server": "server",
  "iPhone": "phone", "iPhone / iPad": "phone", "Phone / tablet": "phone", "Android device": "phone", "Apple device": "phone",
  "Phone / laptop (private MAC)": "phone", "iPad": "tablet", "Smartwatch": "watch", "TV / media": "tv", "TV / Chromecast": "tv",
  "Printer": "printer", "Camera": "camera", "Smart-home / IoT": "bulb", "Game console": "game", "Amazon device": "speaker",
  "Router": "router", "Network gear": "router"};
// Vague types ("Unknown", "Computer", "Smart-home / IoT"...) are refined by what the device calls itself: its name, then its
// maker. A specific type (iPad, Printer, Camera...) is kept as it is. The first matching rule wins.
const DEV_GENERIC = new Set(["Unknown", "Computer", "Computer (Windows)", "Mac", "Phone / tablet", "Phone / laptop (private MAC)",
  "Smart-home / IoT", "TV / media", "TV / Chromecast", "Game console", "Amazon device", "Apple device", "Android device", "Network gear",
  "Linux / server", "This PC"]);
const DEV_NAME_RULES = [
  [/xbox|playstation|\bps[345]\b|nintendo|steam deck|\bgame ?console\b/, "console"],
  [/roku|apple ?tv|fire ?tv|firestick|chromecast|nvidia shield|google tv|\bstreamer\b/, "streamer"],
  [/nest (mini|hub)|google home|homepod|\becho\b|alexa|sonos|soundbar|\bspeaker\b/, "speaker"],
  [/thermostat|ecobee|\btado\b|\bhive\b/, "thermostat"],
  [/\bplug\b|smart ?plug|\bsocket\b|\bkasa\b|shelly|tapo p/, "plug"],
  [/raspberry|\bpi\b|arduino|esp32|esp8266|pi-?hole|jetson/, "board"],
  [/kindle|kobo|e-?reader/, "reader"],
  [/\btesla\b|\bcar\b|vehicle|\bbmw\b|toyota|volkswagen|\bford\b/, "car"],
  [/roomba|roborock|dreame|vacuum|\brobot\b/, "robot"],
  [/washer|washing|dryer|fridge|refrigerator|dishwasher|\boven\b|family ?hub|lg thinq|appliance/, "appliance"],
  [/yealink|grandstream|fanvil|polycom|\bvoip\b|desk ?phone/, "voip"],
  [/synology|qnap|diskstation|\bnas\b/, "server"],
  [/imac|mac ?mini|mac ?pro|desktop|\btower\b|\bpc\b/, "desktop"],
  [/ipad|\btablet\b|galaxy tab/, "tablet"],
  [/watch|fitbit|garmin/, "watch"],
  [/doorbell|\bring\b|camera|\bcam\b|\bipc\b/, "camera"],
  [/printer|epson|brother|laserjet|deskjet|officejet/, "printer"],
  [/\btv\b|television|bravia|smart ?tv|webos|tizen/, "tv"],
];
const DEV_VENDOR_RULES = [
  [/roku/, "streamer"], [/sonos/, "speaker"], [/nintendo|sony interactive/, "console"], [/tesla/, "car"],
  [/raspberry/, "board"], [/synology|qnap/, "server"], [/ecobee/, "thermostat"], [/kobo|amazon kindle/, "reader"],
];
// every name a device is known by: the one shown, a name you gave it, its hostname and the names it announced
const devNames = d => [d.custom_name, d.name, d.hostname, ...Object.values(d.names || {})].filter(Boolean).join(" ");
function devKind(d) {
  if (typeof d === "string") return DEV_KIND[d] || "unknown";
  const type = d?.type || "", generic = DEV_GENERIC.has(type) || !type;
  if (generic && d) {
    const name = devNames(d), vendor = String(d.vendor || "");
    const byName = DEV_NAME_RULES.find(([re]) => re.test(name.toLowerCase()));
    if (byName) return byName[1];
    const byVendor = DEV_VENDOR_RULES.find(([re]) => re.test(vendor.toLowerCase()));
    if (byVendor) return byVendor[1];
  }
  return DEV_KIND[type] || "unknown";
}
function deviceIcon(d) {
  return `<svg viewBox="0 0 24 24" aria-hidden="true">${DEV_PATHS[devKind(d)] || DEV_PATHS.unknown}</svg>`;
}

// The maker's logo, when it is known: from what the device calls itself, its type (an "iPhone / iPad" is Apple whatever its
// private MAC says) or its network card's maker. Network-card makers (Intel, Realtek, AzureWave...) are not device brands and are skipped.
const DEV_BRAND_NAME = [
  [/iphone|ipad|macbook|imac|mac ?mini|airpods|apple/, "apple"], [/galaxy|samsung|\bs2[0-5]\b/, "samsung"], [/xiaomi|redmi|\bpoco\b/, "xiaomi"],
  [/huawei/, "huawei"], [/\bhonor\b/, "honor"], [/oneplus/, "oneplus"], [/oppo/, "oppo"], [/\bvivo\b/, "vivo"], [/pixel|nest|chromecast/, "google"],
  [/android/, "android"], [/irobot|roomba/, "irobot"], [/wyze/, "wyze"], [/\bring\b/, "ring"], [/arlo/, "arlo"], [/imou|dahua/, "imou"],
  [/playstation|\bps[45]\b/, "playstation"], [/roku/, "roku"], [/sonos/, "sonos"], [/raspberry/, "raspberrypi"], [/\btesla\b/, "tesla"],
];
const DEV_BRAND_TYPE = {"iPhone": "apple", "iPhone / iPad": "apple", "iPad": "apple", "Apple device": "apple", "Mac": "apple", "Android device": "android"};
const DEV_BRAND_VENDOR = [
  [/apple/, "apple"], [/samsung/, "samsung"], [/xiaomi/, "xiaomi"], [/huawei/, "huawei"], [/\bhonor\b/, "honor"], [/oneplus/, "oneplus"],
  [/motorola/, "motorola"], [/nokia/, "nokia"], [/oppo/, "oppo"], [/\bvivo\b/, "vivo"], [/huacheng|imou|dahua/, "imou"], [/netgear/, "netgear"],
  [/mikrotik|routerboard/, "mikrotik"], [/cisco/, "cisco"], [/google|nest labs/, "google"], [/sony interactive/, "playstation"], [/roku/, "roku"], [/sonos/, "sonos"],
  [/tp-?link/, "tplink"], [/ubiquiti/, "ubiquiti"], [/synology/, "synology"], [/\bdell\b/, "dell"], [/hewlett|\bhp\b/, "hp"], [/lenovo/, "lenovo"],
  [/\bacer\b/, "acer"], [/asustek/, "asus"], [/raspberry/, "raspberrypi"], [/tesla/, "tesla"], [/philips/, "philipshue"],
];
// The operating system of a computer or router, from what NetCheck knows: this PC's own platform, the type, the names it
// announced and the ports it answers on (445, 135, 139 and 3389 are Windows; 22 alone is Linux). No logo for Windows is
// in the Simple Icons set (Microsoft asked for its logos to be removed), so it gets a plain "window" pictogram.
const DEV_COMPUTER = new Set(["This PC", "Computer", "Computer (Windows)", "Mac", "Linux / server", "Unknown", "Phone / laptop (private MAC)"]);
function devOS(d) {
  const type = d.type || "", name = devNames(d).toLowerCase(), ports = (d.ports || []).map(Number), live = window.NC?.data?.live;
  if (d.is_self || type === "This PC") { const p = live?.platform || ""; return p === "windows" ? "p-windows" : p === "darwin" ? "macos" : p ? "linux" : null; }
  if (type === "Router" || d.is_gateway) return /openwrt/i.test(live?.router_system?.firmware || "") ? "openwrt" : null;
  if (!DEV_COMPUTER.has(type)) return null;
  if (type === "Computer (Windows)") return "p-windows";
  if (type === "Mac") return "macos";
  if (type === "Linux / server") return /ubuntu/.test(name) ? "ubuntu" : /debian/.test(name) ? "debian" : "linux";
  if (/ubuntu/.test(name)) return "ubuntu";
  if (/debian/.test(name)) return "debian";
  if (/openwrt/.test(name)) return "openwrt";
  if (/\blinux\b|\bkali\b|\bfedora\b|\barch\b/.test(name)) return "linux";
  if (/\bwin(dows)?\b|desktop-[a-z0-9]+|laptop-[a-z0-9]+/.test(name)) return "p-windows";
  if (ports.some(p => [3389, 445, 135, 139].includes(p))) return "p-windows";
  if (ports.includes(22)) return "linux";
  return null;
}
function deviceBrand(d) {
  if (!d || typeof d === "string") return DEV_BRAND_TYPE[d] || null;
  const os = devOS(d); if (os) return os;
  const name = devNames(d).toLowerCase(), vendor = String(d.vendor || "").toLowerCase();
  const hit = DEV_BRAND_NAME.find(([re]) => re.test(name)) || (DEV_BRAND_TYPE[d.type] && [null, DEV_BRAND_TYPE[d.type]]) || DEV_BRAND_VENDOR.find(([re]) => re.test(vendor));
  return hit ? hit[1] : null;
}
// Pictograms for what has no logo in the set (drawn here; one filled path each). They only say what kind of thing it is.
const NC_PICTO = {
  "p-windows": {t: "Windows", c: "0078D4", d: "M4.5 4h15A1.5 1.5 0 0 1 21 5.5v13a1.5 1.5 0 0 1-1.5 1.5h-15A1.5 1.5 0 0 1 3 18.5v-13A1.5 1.5 0 0 1 4.5 4zM4.9 8.5v9.6h14.2V8.5zM6.6 5.7a.8.8 0 1 0 0 1.6.8.8 0 0 0 0-1.6zm3 0a.8.8 0 1 0 0 1.6.8.8 0 0 0 0-1.6z", rule: "evenodd"},
  "p-cloud": {t: "Cloud", c: "FF9900", d: "M6.5 19A4.5 4.5 0 0 1 6 10.05 6.5 6.5 0 0 1 18.6 9.4 4.8 4.8 0 0 1 17.5 19z"},
  "p-cart": {t: "Shopping", c: "FF9900", d: "M3 3h2.2l.5 2H20a1 1 0 0 1 .97 1.25l-1.7 6A1 1 0 0 1 18.3 13H8.1l.4 1.5H18V16H7.2a1 1 0 0 1-.97-.75L4.2 4.5H3zM8 18a1.6 1.6 0 1 0 0 3.2A1.6 1.6 0 0 0 8 18zm9 0a1.6 1.6 0 1 0 0 3.2A1.6 1.6 0 0 0 17 18z"},
  "p-shield": {t: "VPN", c: "4C6EF5", d: "M12 2.5 4.5 5.6v5.9c0 4.5 3.1 8.1 7.5 10 4.4-1.9 7.5-5.5 7.5-10V5.6zM10.6 15.4 7.9 12.7l1.1-1.1 1.6 1.6 4.4-4.4 1.1 1.1z", rule: "evenodd"},
  "p-bulb": {t: "Smart home", c: "F5B301", d: "M12 2a6.5 6.5 0 0 0-3.6 11.9c.5.4.8 1 .8 1.6V17h5.6v-1.5c0-.6.3-1.2.8-1.6A6.5 6.5 0 0 0 12 2zM9.2 18.5h5.6V20a2 2 0 0 1-2 2h-1.6a2 2 0 0 1-2-2z"},
};
const brandData = slug => (window.NC_BRAND_ICONS || {})[slug] || NC_PICTO[slug] || null;
const brandGlyph = c => { const [r, g, b] = [0, 2, 4].map(i => parseInt(c.slice(i, i + 2), 16) / 255); return 0.2126 * r + 0.7152 * g + 0.0722 * b > 0.6 ? "#111" : "#fff"; };
// Logos that are wordmarks (much wider than tall: ASUS, imou, OPPO...) are unreadable in a small square, so a device with one of
// those is shown as its silhouette on its kind's colour instead. Measured once per logo.
const _wide = new Map();
function brandIsWide(slug, d) {
  if (_wide.has(slug)) return _wide.get(slug);
  let wide = false;
  try {
    const NSV = "http://www.w3.org/2000/svg", svg = document.createElementNS(NSV, "svg"), path = document.createElementNS(NSV, "path");
    svg.setAttribute("viewBox", "0 0 24 24"); svg.style.cssText = "position:absolute;width:0;height:0;visibility:hidden";
    path.setAttribute("d", d); svg.appendChild(path); document.body.appendChild(svg);
    const bb = path.getBBox(); wide = bb.height > 0 && bb.width / bb.height > 2.1; svg.remove();
  } catch {}
  _wide.set(slug, wide); return wide;
}
// A tile for a device: its maker's logo (or its operating system's) on the brand colour, or, with no readable logo, the
// silhouette on a tint of its kind, so no tile is left grey. `base` is the tile's class (dev-ic, ico, tf-ic); `extra` goes inside
// it (an app badge).
function deviceTile(d, base = "dev-ic", extra = "") {
  const slug = deviceBrand(d), b = slug && brandData(slug);
  if (!b || brandIsWide(slug, b.d)) return `<span class="${base}" data-k="${devKind(d)}" aria-hidden="true">${deviceIcon(d)}${extra}</span>`;
  return `<span class="${base} brand" aria-hidden="true" style="background:#${b.c};color:${brandGlyph(b.c)}" title="${escH(b.t)}"><svg viewBox="0 0 24 24"><path d="${b.d}"${b.rule ? ` fill-rule="${b.rule}"` : ""}/></svg>${extra}</span>`;
}

// ---------- brand tiles for apps and services (logos in brand-icons.js; a letter tile when there's none) ----------
const SERVICE_SLUG = {"YouTube": "youtube", "Google (incl. YouTube)": "google", "WhatsApp": "whatsapp", "Instagram": "instagram",
  "Meta (Facebook, Instagram, WhatsApp)": "meta", "Netflix": "netflix", "TikTok": "tiktok", "Snapchat": "snapchat", "X (Twitter)": "x",
  "Spotify": "spotify", "Discord": "discord", "Telegram": "telegram", "Steam": "steam", "PlayStation": "playstation",
  "Epic Games": "epicgames", "Riot Games": "riotgames", "iCloud Private Relay": "icloud", "Apple": "apple", "Xiaomi": "xiaomi",
  "Samsung": "samsung", "Huawei / Honor": "huawei", "Akamai (CDN, many apps)": "akamai", "Fastly (CDN, many apps)": "fastly",
  "Cloudflare": "cloudflare",
  // no logo in the set for these (Microsoft and Amazon asked for theirs to be removed): a pictogram of what they are
  "Microsoft": "p-windows", "Amazon": "p-cart", "Amazon Web Services (many apps)": "p-cloud", "Amazon CloudFront (CDN, many apps)": "p-cloud",
  "Edgio (CDN, many apps)": "p-cloud", "Tuya (smart home)": "p-bulb", "VPN provider": "p-shield", "VPN (IPsec)": "p-shield", "VPN (L2TP)": "p-shield",
  "VPN (PPTP)": "p-shield", "VPN (OpenVPN)": "p-shield", "VPN (WireGuard)": "p-shield", "Tor": "torproject", "BitTorrent": "bittorrent"};
const DOMAIN_SLUG = {"github.com": "github", "githubusercontent.com": "github", "githubassets.com": "github", "reddit.com": "reddit",
  "redd.it": "reddit", "redditmedia.com": "reddit", "twitch.tv": "twitch", "ttvnw.net": "twitch", "jtvnw.net": "twitch",
  "wikipedia.org": "wikipedia", "wikimedia.org": "wikipedia", "zoom.us": "zoom", "adguard-dns.com": "adguard", "adguard.com": "adguard",
  "quad9.net": "quad9", "bunnyinfra.net": "bunnydotnet", "b-cdn.net": "bunnydotnet", "bunny.net": "bunnydotnet",
  "nordvpn.com": "nordvpn", "expressvpn.com": "expressvpn", "protonvpn.net": "protonvpn", "proton.me": "protonvpn",
  "surfshark.com": "surfshark", "mullvad.net": "mullvad", "pinterest.com": "pinterest", "pinimg.com": "pinterest",
  "tumblr.com": "tumblr", "signal.org": "signal", "messenger.com": "messenger", "viber.com": "viber", "line.me": "line",
  "line-scdn.net": "line", "wechat.com": "wechat", "weixin.qq.com": "wechat", "duolingo.com": "duolingo", "deezer.com": "deezer",
  "dzcdn.net": "deezer", "soundcloud.com": "soundcloud", "sndcdn.com": "soundcloud", "hbomax.com": "hbo", "max.com": "hbo",
  "dropbox.com": "dropbox", "dropboxapi.com": "dropbox", "notion.so": "notion", "anthropic.com": "anthropic", "claude.ai": "claude",
  "paypal.com": "paypal", "paypalobjects.com": "paypal", "shopee.com": "shopee", "aliexpress.com": "aliexpress", "alicdn.com": "aliexpress",
  "ubuntu.com": "ubuntu", "canonical.com": "ubuntu", "debian.org": "debian", "mozilla.org": "firefox", "mozilla.net": "firefox",
  "mozilla.com": "firefox", "firefox.com": "firefox", "brave.com": "brave", "opera.com": "opera", "android.com": "android",
  "gmail.com": "gmail", "youtube.com": "youtube", "googlevideo.com": "youtube", "instagram.com": "instagram",
  "facebook.com": "facebook", "fbcdn.net": "meta", "whatsapp.net": "whatsapp", "netflix.com": "netflix", "spotify.com": "spotify",
  "tiktok.com": "tiktok", "snapchat.com": "snapchat", "discord.com": "discord", "telegram.org": "telegram", "steampowered.com": "steam",
  "apple.com": "apple", "icloud.com": "icloud", "samsung.com": "samsung", "xiaomi.com": "xiaomi", "cloudflare.com": "cloudflare"};
// more domains for the logos added with Simple Icons 16.40.0 (exact host or any subdomain, first match wins)
Object.assign(DOMAIN_SLUG, {
  "roblox.com": "roblox", "rbxcdn.com": "roblox", "kick.com": "kick", "vimeo.com": "vimeo", "vimeocdn.com": "vimeo",
  "dailymotion.com": "dailymotion", "dmcdn.net": "dailymotion", "shazam.com": "shazam", "tinder.com": "tinder", "gotinder.com": "tinder",
  "airbnb.com": "airbnb", "muscache.com": "airbnb", "uber.com": "uber", "ubercdn.com": "uber", "ubereats.com": "ubereats",
  "booking.com": "bookingdotcom", "bstatic.com": "bookingdotcom", "ebay.com": "ebay", "ebaystatic.com": "ebay",
  "etsy.com": "etsy", "etsystatic.com": "etsy", "ikea.com": "ikea", "trello.com": "trello", "figma.com": "figma",
  "docker.com": "docker", "docker.io": "docker", "gitlab.com": "gitlab", "stackoverflow.com": "stackoverflow", "sstatic.net": "stackoverflow",
  "medium.com": "medium", "wordpress.com": "wordpress", "wp.com": "wordpress", "shopify.com": "shopify", "myshopify.com": "shopify",
  "stripe.com": "stripe", "revolut.com": "revolut", "wise.com": "wise", "transferwise.com": "wise", "binance.com": "binance",
  "coinbase.com": "coinbase", "vinted.com": "vinted", "vinted.net": "vinted", "bitdefender.com": "bitdefender", "kaspersky.com": "kaspersky",
  "mcafee.com": "mcafee", "avast.com": "avast", "avg.com": "avast", "malwarebytes.com": "malwarebytes", "nvidia.com": "nvidia",
  "ubisoft.com": "ubisoft", "ubi.com": "ubisoft", "battle.net": "battledotnet", "crunchyroll.com": "crunchyroll", "vrv.co": "crunchyroll",
  "tidal.com": "tidal", "tidalhifi.com": "tidal", "pandora.com": "pandora", "plex.tv": "plex", "plex.direct": "plex", "jellyfin.org": "jellyfin",
  "kodi.tv": "kodi", "videolan.org": "vlcmediaplayer", "meet.google.com": "googlemeet", "drive.google.com": "googledrive",
  "maps.google.com": "googlemaps", "maps.googleapis.com": "googlemaps", "play.google.com": "googleplay", "photos.google.com": "googlephotos",
  "calendar.google.com": "googlecalendar", "docs.google.com": "googledocs", "waze.com": "waze", "fitbit.com": "fitbit", "strava.com": "strava",
  "garmin.com": "garmin", "bsky.app": "bluesky", "bsky.social": "bluesky", "joinmastodon.org": "mastodon", "quora.com": "quora",
  "flickr.com": "flickr", "staticflickr.com": "flickr", "behance.net": "behance", "dribbble.com": "dribbble", "bitbucket.org": "bitbucket",
  "atlassian.net": "jira", "vercel.app": "vercel", "vercel.com": "vercel", "netlify.app": "netlify", "netlify.com": "netlify",
  "digitalocean.com": "digitalocean", "ovh.com": "ovh", "ovh.net": "ovh", "hetzner.com": "hetzner", "hetzner.de": "hetzner",
  "namecheap.com": "namecheap", "godaddy.com": "godaddy", "tailscale.com": "tailscale", "tailscale.io": "tailscale", "wireguard.com": "wireguard",
  "openvpn.net": "openvpn", "torproject.org": "torproject", "archlinux.org": "archlinux", "kali.org": "kalilinux",
  "raspberrypi.com": "raspberrypi", "raspberrypi.org": "raspberrypi", "oneplus.com": "oneplus", "oneplus.net": "oneplus",
  "duckduckgo.com": "duckduckgo", "ddg.gg": "duckduckgo", "vivaldi.com": "vivaldi", "paramountplus.com": "paramountplus",
  "audible.com": "audible", "tripadvisor.com": "tripadvisor", "expedia.com": "expedia", "trivago.com": "trivago", "ryanair.com": "ryanair",
  "easyjet.com": "easyjet", "vodafone.com": "vodafone", "kakao.com": "kakaotalk", "kakaocdn.net": "kakaotalk", "threads.net": "threads",
  "bereal.com": "bereal", "substack.com": "substack", "substackcdn.com": "substack", "rockstargames.com": "rockstargames",
  "dota2.com": "dota2", "leagueoflegends.com": "leagueoflegends", "itch.io": "itchdotio", "humblebundle.com": "humblebundle",
  "roku.com": "roku", "sonos.com": "sonos", "meethue.com": "philipshue", "tp-link.com": "tplink", "tplinkcloud.com": "tplink",
  "ui.com": "ubiquiti", "ubnt.com": "ubiquiti", "synology.com": "synology", "synology.me": "synology", "asus.com": "asus",
  "dell.com": "dell", "hp.com": "hp", "lenovo.com": "lenovo", "acer.com": "acer", "intel.com": "intel", "amd.com": "amd",
  "amazon.com": "p-cart", "media-amazon.com": "p-cart", "amazonvideo.com": "p-cart", "a2z.com": "p-cart", "amazonaws.com": "p-cloud",
  "cloudfront.net": "p-cloud", "microsoft.com": "p-windows", "windows.com": "p-windows", "windowsupdate.com": "p-windows", "office.com": "p-windows",
  "live.com": "p-windows", "msn.com": "p-windows", "msedge.net": "p-windows", "oppo.com": "oppo", "vivo.com": "vivo", "imou.com": "imou",
  "razer.com": "razer", "corsair.com": "corsair", "arduino.cc": "arduino", "tesla.com": "tesla", "motorola.com": "motorola", "nokia.com": "nokia",
});
function brandSlug(service) {
  const s = String(service || "");
  if (SERVICE_SLUG[s]) return SERVICE_SLUG[s];
  const host = s.toLowerCase();
  for (const [dom, slug] of Object.entries(DOMAIN_SLUG)) if (host === dom || host.endsWith("." + dom)) return slug;
  return null;
}
function brandIcon(service, cls = "tf-ic") {
  const b = brandData(brandSlug(service));
  if (!b) return null;
  return `<div class="${cls} brand" style="background:#${b.c};color:${brandGlyph(b.c)}" title="${escH(b.t)}"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="${b.d}"${b.rule ? ` fill-rule="${b.rule}"` : ""}/></svg></div>`;
}


// ---- shared status visuals: the Router-health look (ring, tinted cards, three-zone gauge) used across the pages ----
// level words: good | fair/warning | poor/critical/serious (all accepted); a tone is one of good | warning | serious | critical
const TONE = {good: "good", pass: "good", fair: "warning", warning: "warning", warn: "warning", serious: "serious", poor: "critical", critical: "critical", fail: "critical",
  excellent: "good"};
const toneOf = lv => TONE[lv] || "";
const LV_WORD = {good: "Good", warning: "Fair", serious: "Poor", critical: "Poor"};
// where a value sits on a three-zone bar (left good, middle fair, right poor), 0..1; each zone is a third of the bar
function zone(value, good, fair, hib = false, top = null) {
  if (value == null || isNaN(value)) return null;
  let z, t;
  if (hib) {
    top = top ?? good * 3;
    if (value >= good) { z = 0; t = 1 - Math.min(1, (value - good) / Math.max(top - good, 1e-9)); }
    else if (value >= fair) { z = 1; t = (good - value) / Math.max(good - fair, 1e-9); }
    else { z = 2; t = Math.min(1, (fair - value) / Math.max(Math.abs(fair), 1e-9)); }
  } else if (value <= good) { z = 0; t = good ? value / good : .5; }
  else if (value <= fair) { z = 1; t = (value - good) / Math.max(fair - good, 1e-9); }
  else { z = 2; t = Math.min(1, (value - fair) / Math.max(Math.abs(fair), 1e-9)); }
  return (z + Math.min(Math.max(t, 0), 1)) / 3;
}
// the level of a value against the same limits
function zoneLevel(value, good, fair, hib = false) {
  if (value == null || isNaN(value)) return "";
  return hib ? (value >= good ? "good" : value >= fair ? "warning" : "critical") : (value <= good ? "good" : value <= fair ? "warning" : "critical");
}
// {level, pos} for a tile or card: NC.gauge(NC.zoneOf(v, good, fair, hib, top))
const zoneOf = (v, good, fair, hib, top) => ({level: zoneLevel(v, good, fair, hib), pos: zone(v, good, fair, hib, top)});
function gauge(g, ends = true) {
  if (!g || g.pos == null) return "";
  const p = Math.min(.96, Math.max(.04, g.pos)) * 100, tn = toneOf(g.level) || "good", lv = tn === "good" ? "good" : tn === "warning" ? "fair" : "poor";
  return `<div class="gz" data-level="${lv}" style="--p:${p.toFixed(1)}%" aria-hidden="true"><i></i><i></i><i></i><b></b></div>` +
    (ends ? `<div class="gz-ends" aria-hidden="true"><span>good</span><span>poor</span></div>` : "");
}
// a ring with the score in the middle; size in px
function ring(score, level, {size = 132, label = "out of 100", stroke = 9} = {}) {
  const C = 2 * Math.PI * 52, sc = Math.max(0, Math.min(100, score ?? 0)), tn = toneOf(level) || "";
  return `<div class="ring" data-tone="${tn}" style="--rs:${size}px;--rw:${stroke}" role="img" aria-label="${score ?? "No"} out of 100${level ? ", " + (LV_WORD[tn] || level) : ""}">
    <svg viewBox="0 0 120 120" aria-hidden="true"><circle class="trk" cx="60" cy="60" r="52"/><circle class="arc" cx="60" cy="60" r="52" stroke-dasharray="${(C * sc / 100).toFixed(1)} ${C.toFixed(1)}"/></svg>
    <div class="num"><b>${score ?? "–"}</b>${label ? `<span>${label}</span>` : ""}</div></div>`;
}

window.NC = {
  deviceIcon, deviceTile, deviceBrand, brandIcon, devKind,
  zone, zoneLevel, zoneOf, gauge, ring, toneOf, LV_WORD,
  data,
  publish(key, value) { data[key] = value; for (const f of subs) { try { f(key, value); } catch (e) { console.error(e); } } },
  on(f) { subs.push(f); },
  // text: short label ("3", "live"); level: good | warning | serious | critical | accent; no text + level = a dot
  // badges are kept per page (module); the sidebar shows each group's most urgent one, the tabs show each page's
  badge(mod, text, level, tip) {
    badgeState[mod] = {text: text || "", level: level || "", tip: tip || ""};
    paintBadges();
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

// ---------- groups: the sidebar shows groups; a group with several pages gets tabs ----------
// A page ("module") can have several views, shown as tabs: "insights" is its first view, "insights/lag" another one.
// Sections of a module carry data-v="view [view…]" in index.html; only the active view's sections are shown.
const GROUPS = [
  {id: "home", label: "Home", tabs: ["overview"]},
  {id: "internet", label: "Internet", sub: "How the connection is doing, the mobile signal behind it, its history, and what to tune.",
   tabs: ["connection", "connection/live", "connection/speed", "connection/router", "mobile", "mobile/history", "reliability", "reliability/stability", "optimize"]},
  {id: "devices", label: "Devices", tabs: ["devices", "devices/control"]},
  {id: "traffic", label: "Traffic", tabs: ["traffic", "traffic/where", "traffic/breakdown"]},
  {id: "router", label: "Router", tabs: ["router", "router/blocking", "router/history"]},
  {id: "reports", label: "Reports", sub: "The weekly audit against SLA and quality targets, and what the models learned from your history.",
   tabs: ["audit", "audit/kpis", "audit/detail", "audit/traffic", "audit/weeks", "insights", "insights/lag", "insights/usage", "insights/models"]},
  {id: "help", label: "Help", tabs: ["help", "help/signs", "help/words"]},
  {id: "settings", label: "Settings", tabs: ["settings", "settings/notifications", "settings/appearance"]},
];
for (const g of GROUPS) g.mods = [...new Set(g.tabs.map(t => t.split("/")[0]))];
const TAB = {connection: "Connection", "connection/live": "Live monitor", "connection/speed": "Speed test", "connection/router": "Router login",
  mobile: "Mobile signal", "mobile/history": "Signal history",
  reliability: "Outages & alerts", "reliability/stability": "Stability", optimize: "Optimize",
  devices: "Devices", "devices/control": "Control",
  traffic: "Right now", "traffic/where": "Where it goes", "traffic/breakdown": "Breakdown",
  router: "Health", "router/blocking": "Ad blocking", "router/history": "Last 30 days",
  audit: "Audit", "audit/kpis": "Scorecard", "audit/detail": "Latency & incidents", "audit/traffic": "Traffic & stability", "audit/weeks": "Week by week", insights: "Forecast", "insights/lag": "Lag & latency", "insights/usage": "Usage patterns", "insights/models": "Devices & models",
  help: "Guide", "help/signs": "Colours & signs", "help/words": "Words",
  settings: "General", "settings/notifications": "Notifications", "settings/appearance": "Appearance"};
// the one-line description under each page's title (a page with several tabs describes the tab you are on, not the whole group)
const TAB_SUB = {
  connection: "Run a check of your internet right now: ping, jitter, loss, DNS and your public address, with the last 24 hours behind it.",
  "connection/live": "Ping, jitter, loss, DNS and throughput four times a second, what the connection is good enough for right now, and where trouble comes from.",
  "connection/speed": "Download, upload and ping, how much the line lags while it's busy, and every earlier test. It uses real mobile data.",
  "connection/router": "The router you're signed in to: its model, uptime, line rate and who used the data.",
  mobile: "Your 5G NSA link: the 4G anchor and the 5G leg, and where to put the router.",
  "mobile/history": "Whether the radio explains the lag, and every 5G drop and tower change.",
  reliability: "When the internet failed and for how long, and the alerts you were sent.",
  "reliability/stability": "Router restarts and how responsive the router has been.",
  optimize: "Find what slows your connection and fix it with one click. Every change can be undone.",
  devices: "Everything on your Wi-Fi, how much data each device uses and what it talks to. Click a row for details.",
  "devices/control": "Who is blocked, paused or on a schedule, and the rules for new devices.",
  traffic: "The line rate live, and the devices and apps busiest this moment.",
  "traffic/where": "Where your traffic goes: categories, apps and devices as a flow, and day-by-day bars.",
  "traffic/breakdown": "The same traffic as tables, with the change against the period before.",
  router: "A health score with the reason for each factor, and the router's Wi-Fi radios.",
  "router/blocking": "Ad and malware blocking at the router's DNS: what's on, whether it works, and how to pause it.",
  "router/history": "Memory, load and response time over the last 30 days, with every restart marked.",
  audit: "The weekly report card: score, SLA verdict, findings and what to do about them.",
  "audit/kpis": "Every KPI for the week against its target, compared with the week before.",
  "audit/detail": "Latency by day and hour, and the week's incidents.",
  "audit/traffic": "Data use for the week and how stable the router was.",
  "audit/weeks": "Every week's score side by side.",
  insights: "Data used so far, the forecast for the next day and your data plan.",
  "insights/lag": "What is behind your lag, and how traffic slows your ping.",
  "insights/usage": "When you use data, and the best time to game or call.",
  "insights/models": "Unusual activity, device groups and what the models learned.",
  help: "What the pages in NetCheck are for, and where to find them.",
  "help/signs": "What the colours, dots and signs in NetCheck mean.",
  "help/words": "Plain-language meanings of the words and abbreviations used here.",
  settings: "How NetCheck runs on this PC, phone view and explanations.",
  "settings/notifications": "What NetCheck tells you about, and automatic router recovery.",
  "settings/appearance": "Theme, and where the other settings live."};
const ALL_TABS = GROUPS.flatMap(g => g.tabs);
const groupOf = m => GROUPS.find(g => g.mods.includes(m)) || GROUPS[0];
// every page, for the search in the top bar: its address, its name and the group it is in
window.NC.pages = () => GROUPS.flatMap(g => g.tabs.map(id => ({id, label: TAB[id] || g.label, group: g.label, first: id === g.tabs[0]})));
const badgeState = {};
const RANK = {critical: 4, serious: 3, warning: 2, accent: 1, good: 0, "": 0};
const lastTab = {};
try { Object.assign(lastTab, JSON.parse(sessionStorage.getItem("nc_last_tab") || "{}")); } catch {}
const BADGE_WORD = {critical: "Problem right now", serious: "Serious issue", warning: "Needs a look", accent: "New"};
// the word a status dot carries where there is room for it (the full sidebar and the page lists): urgency is said, not only coloured
const BADGE_SHORT = {critical: "Problem", serious: "Issue", warning: "Check"};
function paintOne(el, st) {
  if (!el) return;
  st = st || {text: "", level: "", tip: ""};
  const word = !st.text && BADGE_SHORT[st.level];
  if (word) el.innerHTML = `<span class="nbw">${word}</span>`; else el.textContent = st.text;
  el.title = st.tip;
  // a dot with no number says nothing to a screen reader (a title on a bare span is not exposed): give it a name
  if (!st.text && st.level) { el.setAttribute("role", "img"); el.setAttribute("aria-label", st.tip || BADGE_WORD[st.level] || "Needs a look"); }
  else { el.removeAttribute("role"); el.removeAttribute("aria-label"); }
  el.className = "nb" + (st.level ? " " + st.level : "") + (!st.text && st.level ? " dot-only" : "");
  el.hidden = !st.text && !st.level;
}
function topOf(mods) {
  const list = mods.map(m => badgeState[m]).filter(b => b && (b.text || b.level));
  return list.sort((a, b) => (RANK[b.level] || 0) - (RANK[a.level] || 0))[0];
}
function paintBadges() {
  for (const g of GROUPS) paintOne(document.querySelector(`[data-gbadge="${g.id}"]`), topOf(g.mods));
  // phone: "More" carries the most urgent badge of the groups folded into it
  const moreMods = [...document.querySelectorAll("#modnav a[data-more]")].flatMap(a => (GROUPS.find(g => g.id === a.dataset.group) || {mods: []}).mods);
  const mb = topOf(moreMods);
  paintOne(document.querySelector('[data-gbadge="more"]'), mb && mb.level ? {text: "", level: mb.level, tip: mb.tip} : null);
  document.querySelectorAll("#grpTabs [data-badge], .subnav [data-badge]").forEach(el => paintOne(el, badgeState[el.dataset.badge]));
}
// the label doubles as a tooltip when the sidebar shrinks to icons
document.querySelectorAll("#modnav a").forEach(a => a.title = a.querySelector(".nl")?.textContent || "");

// phone width: four groups in a bottom bar, the rest in a "More" sheet
const moreBtn = document.getElementById("navMore"), moreSheet = document.getElementById("navMoreSheet");
if (moreBtn && moreSheet) {
  moreSheet.innerHTML = [...document.querySelectorAll("#modnav a[data-more]")].map(a =>
    `<a href="${a.getAttribute("href")}" data-group="${a.dataset.group}">${a.querySelector(".ni").outerHTML}<span>${escH(a.querySelector(".nl").textContent)}</span></a>`).join("") +
    // The two Assistant actions live in More on narrow screens.
    `<button type="button" class="nav-more-analyst"><span class="ni"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 5h16v11H9l-5 4z"/><path d="M8.5 9.5h7M8.5 12.5h4"/></svg></span><span>Ask the Analyst</span></button>
     <button type="button" class="nav-more-interpreter"><span class="ni"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 20h18M3 14l5-6 5 5 7-9m-6 0h6v6"/></svg></span><span>Chart Interpreter</span></button>`;
  const setOpen = open => { moreSheet.hidden = !open; moreBtn.setAttribute("aria-expanded", String(open)); };
  moreBtn.addEventListener("click", () => setOpen(moreSheet.hidden));
  moreSheet.addEventListener("click", e => {
    if (e.target.closest(".nav-more-analyst")) { setOpen(false); window.dispatchEvent(new Event("nc:analyst")); }
    else if (e.target.closest(".nav-more-interpreter")) { setOpen(false); window.dispatchEvent(new Event("nc:interpreter")); }
    else if (e.target.closest("a")) setOpen(false);
  });
  document.addEventListener("keydown", e => { if (e.key === "Escape" && !moreSheet.hidden) { setOpen(false); moreBtn.focus(); } });
  document.addEventListener("click", e => { if (!moreSheet.hidden && !e.target.closest("#navMore, #navMoreSheet")) setOpen(false); });
}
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
// charts are drawn at their container's width, so they redraw when a section's width changes, which includes it appearing
// (a tab opening takes it from display:none to visible). One callback for every section of a module, debounced.
window.NC.onWidth = (els, cb) => {
  const last = new Map(); let t;
  const ro = new ResizeObserver(entries => {
    let changed = false;
    for (const e of entries) { const w = Math.round(e.contentRect.width); if (last.get(e.target) !== w) { last.set(e.target, w); changed = true; } }
    if (changed) { clearTimeout(t); t = setTimeout(cb, 120); }
  });
  els.forEach(el => el && ro.observe(el));
};
applyStatus();

// wide screens: the sidebar lists the pages of the open group under it (the tab strip above the page is for narrower windows)
for (const g of GROUPS) {
  if (g.tabs.length < 2) continue;
  const link = document.querySelector(`#modnav a[data-group="${g.id}"]`); if (!link) continue;
  const seen = new Set();
  link.setAttribute("aria-expanded", "false");
  link.insertAdjacentHTML("afterend", `<nav class="subnav" data-group="${g.id}" aria-label="${escH(g.label)} pages" hidden>${g.tabs.map(t => {
    const m = t.split("/")[0], badge = seen.has(m) ? "" : `<span class="nb" data-badge="${m}" hidden></span>`; seen.add(m);
    return `<a href="#${t}">${escH(TAB[t] || t)}${badge}</a>`; }).join("")}</nav>`);
}
const mods = [...document.querySelectorAll(".module")];
const names = mods.map(m => m.dataset.mod);
let current = null;

function show() {
  let want = "";
  try { want = decodeURIComponent(location.hash.slice(1)); } catch {}
  const id = ALL_TABS.includes(want) ? want : ALL_TABS.includes(want.split("/")[0]) ? want.split("/")[0] : "overview";
  if (id === current) return;
  const first = current === null, prevMod = current ? current.split("/")[0] : null; current = id;
  const name = id.split("/")[0], view = id.includes("/") ? id.split("/")[1] : "main";
  const apply = () => {
    mods.forEach(m => m.hidden = m.dataset.mod !== name);
    document.querySelectorAll(`.module[data-mod="${name}"] > [data-v]`).forEach(sec => { sec.hidden = !sec.dataset.v.split(" ").includes(view); });
    const g = groupOf(name), grouped = g.tabs.length > 1;
    lastTab[g.id] = id;
    try { sessionStorage.setItem("nc_last_tab", JSON.stringify(lastTab)); } catch {}
    document.querySelectorAll("#modnav a[data-group], #navMoreSheet a[data-group]").forEach(a => {
      const gg = GROUPS.find(x => x.id === a.dataset.group);
      if (gg) a.setAttribute("href", "#" + (gg.tabs.includes(lastTab[gg.id]) ? lastTab[gg.id] : gg.tabs[0]));  // a group opens on the tab you used last
      if (a.dataset.group === g.id) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
    });
    document.querySelectorAll(".subnav").forEach(n => { n.hidden = n.dataset.group !== g.id;
      n.previousElementSibling?.setAttribute("aria-expanded", String(n.dataset.group === g.id));
      n.querySelectorAll("a").forEach(a => { if (a.getAttribute("href") === "#" + id) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current"); }); });
    moreBtn?.classList.toggle("is-current", !!document.querySelector(`#modnav a[data-more][data-group="${g.id}"]`));
    const head = document.getElementById("grpHead");
    if (head) {
      head.hidden = !grouped;
      document.body.toggleAttribute("data-grouped", grouped);
      if (grouped) {
        const gt = document.getElementById("grpTitle"), crumb = document.createElement("span");
        crumb.className = "grp-crumb"; crumb.textContent = TAB[id] === g.label ? "" : (TAB[id] || id);  // shown when the sidebar lists the pages (wide screens)
        gt.replaceChildren(g.label, crumb);
        document.getElementById("grpSub").textContent = g.sub || "";
        const tabs = document.getElementById("grpTabs"), seen = new Set();
        tabs.setAttribute("aria-label", `${g.label} sections`);
        tabs.innerHTML = g.tabs.map(t => { const m = t.split("/")[0], badge = seen.has(m) ? "" : `<span class="nb" data-badge="${m}" hidden></span>`; seen.add(m);
          return `<a href="#${t}"${t === id ? ' aria-current="page"' : ""}>${escH(TAB[t] || t)}${badge}</a>`; }).join("");
        paintBadges();
        const cur = tabs.querySelector('[aria-current="page"]');  // a long tab strip (phone): keep the active tab in view
        if (cur && tabs.scrollWidth > tabs.clientWidth) tabs.scrollLeft += cur.getBoundingClientRect().left - tabs.getBoundingClientRect().left - (tabs.clientWidth - cur.offsetWidth) / 2;
      }
    }
    const subEl = document.querySelector(`.module[data-mod="${name}"] .mod-head > .sub:not([id])`);
    if (subEl) { if (!subEl.dataset.orig) subEl.dataset.orig = subEl.textContent; subEl.textContent = grouped && TAB_SUB[id] ? TAB_SUB[id] : subEl.dataset.orig; }
    const label = grouped ? `${TAB[id] || id} · ${g.label}` : g.label;
    baseTitle = name === "overview" ? "NetCheck" : `${label} · NetCheck`;
    applyStatus();
    if (!first) window.scrollTo(0, 0);
    const strip = document.querySelector("#modnav"), link = strip?.querySelector(`a[data-group="${g.id}"]`);
    if (link && strip.scrollWidth > strip.clientWidth)  // phone width: keep the active tab visible in the strip
      strip.scrollLeft += link.getBoundingClientRect().left - strip.getBoundingClientRect().left - (strip.clientWidth - link.offsetWidth) / 2;
    if (name !== prevMod) window.dispatchEvent(new CustomEvent("nc:show", {detail: name}));  // the page's data loads when the page opens, not per tab
    window.dispatchEvent(new CustomEvent("nc:view", {detail: {mod: name, view}}));
  };
  const focusHeading = () => {
    if (first) return;
    const h = document.body.hasAttribute("data-grouped") ? document.getElementById("grpTitle")
      : document.querySelector(`.module[data-mod="${name}"] .mod-title`);
    if (h) h.focus({preventScroll: true});
  };
  const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (!first && !reduce && typeof document.startViewTransition === "function") {
    try {
      const vt = document.startViewTransition(apply);
      // switching again before the animation ends skips it: `ready` then rejects (AbortError) while the page itself still
      // updates and `finished` still resolves, so that rejection means nothing (errors in apply still surface via finished)
      vt.ready.catch(() => {});
      vt.finished.finally(focusHeading);
      return;
    } catch {}
  }
  apply();
  focusHeading();
}

// the page title takes focus after every navigation (so a screen reader announces it); draw its ring only for keyboard users
const setInput = m => { if (document.documentElement.dataset.input !== m) document.documentElement.dataset.input = m; };
addEventListener("pointerdown", () => setInput("pointer"), true);
addEventListener("keydown", e => { if (e.key === "Tab" || e.key.startsWith("Arrow")) setInput("key"); }, true);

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
