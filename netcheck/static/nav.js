// NetCheck navigation: one page per module (hash routes such as #devices), a small data bus the modules
// publish to (overview.js reads it), and the badges next to each nav item. Loaded before every other script.
(() => {
const data = {}, subs = [];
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
};

// the label doubles as a tooltip when the sidebar shrinks to icons
document.querySelectorAll("#modnav a").forEach(a => a.title = a.querySelector(".nl")?.textContent || "");

const mods = [...document.querySelectorAll(".module")];
const names = mods.map(m => m.dataset.mod);
let current = null;

function show() {
  const want = decodeURIComponent(location.hash.slice(1));
  const name = names.includes(want) ? want : "overview";
  if (name === current) return;
  const first = current === null; current = name;
  mods.forEach(m => m.hidden = m.dataset.mod !== name);
  let label = "";
  document.querySelectorAll("#modnav a").forEach(a => {
    if (a.dataset.mod === name) { a.setAttribute("aria-current", "page"); label = a.querySelector(".nl")?.textContent || ""; }
    else a.removeAttribute("aria-current");
  });
  document.title = name === "overview" ? "NetCheck" : `${label} · NetCheck`;
  if (!first) window.scrollTo(0, 0);
  const strip = document.querySelector("#modnav"), link = strip.querySelector(`a[data-mod="${name}"]`);
  if (link && strip.scrollWidth > strip.clientWidth)  // phone width: keep the active tab visible in the strip
    strip.scrollLeft += link.getBoundingClientRect().left - strip.getBoundingClientRect().left - (strip.clientWidth - link.offsetWidth) / 2;
  window.dispatchEvent(new CustomEvent("nc:show", {detail: name}));
}

// the sidebar sticks just below the header, whose height changes when it wraps
const hdr = document.querySelector("header");
new ResizeObserver(() => document.documentElement.style.setProperty("--hdr-h", hdr.offsetHeight + "px")).observe(hdr);

addEventListener("hashchange", show);
show();
})();
