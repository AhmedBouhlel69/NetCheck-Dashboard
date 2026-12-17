// Notifications: a bell in the top bar and a list under it. Every incident, with its explanation attached
// (the model-written ones glow), plus the other alerts Theta logged. "New" is anything since you last looked.
(() => {
  const actions = document.querySelector("header .hdr-actions");
  if (!actions) return;
  const SEEN_KEY = "nc-notif-seen";
  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; };
  const NS = "http://www.w3.org/2000/svg";
  const svg = d => { const s = document.createElementNS(NS, "svg"); s.setAttribute("viewBox", "0 0 24 24"); s.setAttribute("aria-hidden", "true");
    for (const part of d) { const p = document.createElementNS(NS, "path"); p.setAttribute("d", part); s.append(p); } return s; };

  const bell = el("button", "hdr-bell"); bell.type = "button"; bell.id = "btnNotif";
  bell.setAttribute("aria-haspopup", "dialog"); bell.setAttribute("aria-expanded", "false"); bell.setAttribute("aria-controls", "ncNotif");
  bell.append(svg(["M6 9a6 6 0 1 1 12 0c0 4.2 1.4 6 2.3 7H3.7C4.6 15 6 13.2 6 9z", "M10 19.5a2.2 2.2 0 0 0 4 0"]));
  const count = el("span", "hdr-bell-n"); count.hidden = true; bell.append(count);
  const sep = el("span", "hdr-sep"); sep.setAttribute("aria-hidden", "true");
  actions.prepend(bell, sep);

  const panel = el("div", "nc-notif"); panel.id = "ncNotif"; panel.setAttribute("popover", "auto");
  panel.setAttribute("role", "dialog"); panel.setAttribute("aria-label", "Notifications");
  const head = el("div", "nc-notif-head");
  head.append(el("h2", "", "Notifications"));
  const filters = el("div", "nc-notif-filters"); filters.setAttribute("role", "group"); filters.setAttribute("aria-label", "Show");
  const fAll = el("button", "", "All"), fExp = el("button", "", "Explained");
  for (const [b, v] of [[fAll, "all"], [fExp, "explained"]]) { b.type = "button"; b.dataset.filter = v; filters.append(b); }
  head.append(filters);
  const close = el("button", "rst-close nc-notif-close"); close.type = "button"; close.setAttribute("aria-label", "Close notifications");
  close.title = "Close";
  close.append(svg(["M6 6l12 12M18 6L6 18"]));
  head.append(close);
  const list = el("div", "nc-notif-list");
  const foot = el("div", "nc-notif-foot");
  const all = el("a", "", "All incidents"); all.href = "#reliability";
  const markRead = el("button", "an-link", "Mark all as read"); markRead.type = "button";
  foot.append(markRead, all);
  panel.append(head, list, foot);
  document.body.append(panel);
  NC.motion?.glide(filters);  // the All / Explained pill slides

  let items = [], filter = "all", seen = Number(localStorage.getItem(SEEN_KEY) || 0), shownSeen = seen;
  const isNew = item => item.updated > shownSeen;
  const newExplanation = item => item.explanation?.ai && item.explanation.updated_at > shownSeen && item.ts <= shownSeen;

  const when = ts => {
    const d = new Date(ts * 1000), now = new Date(), mins = Math.round((now - d) / 60000);
    if (mins < 1) return "just now";
    if (mins < 60) return `${mins} min ago`;
    if (d.toDateString() === now.toDateString()) return d.toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"});
    return d.toLocaleDateString([], {weekday: "short", day: "numeric", month: "short"}) + ", " + d.toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"});
  };
  const causeName = key => window.NCAI ? NCAI.causeName(key) : String(key || "").replaceAll("_", " ");

  function render() {
    list.replaceChildren();
    fAll.setAttribute("aria-pressed", String(filter === "all")); fExp.setAttribute("aria-pressed", String(filter === "explained"));
    const shown = filter === "explained" ? items.filter(i => i.explanation?.ai) : items;
    if (!shown.length) {
      list.append(el("p", "nc-notif-empty", filter === "explained" ? "No explained incidents in the last 7 days." : "Nothing in the last 7 days. All quiet."));
      return;
    }
    for (const item of shown) {
      const row = el(item.href ? "a" : "div", "nc-item" + (isNew(item) || newExplanation(item) ? " is-new" : "") + (item.explanation?.ai ? " has-ai" : ""));
      if (item.href) row.href = item.href;
      row.append(el("span", "dot " + ({critical: "critical", serious: "serious", warning: "warning"}[item.tone] || "")));
      const body = el("div", "nc-item-b");
      const top = el("div", "nc-item-top");
      top.append(el("b", "", item.title));
      if (item.ongoing) top.append(el("span", "nc-pill", "Ongoing"));
      else if (newExplanation(item)) top.append(el("span", "nc-pill ai", "New explanation"));
      else if (isNew(item)) top.append(el("span", "nc-pill", "New"));
      top.append(el("time", "", when(item.ts)));
      body.append(top);
      const cause = item.explanation?.cause && item.kind === "incident" ? causeName(item.explanation.cause) : "";
      const line = [item.body, cause && `Cause: ${cause}`].filter(Boolean).join(" · ");
      if (line) body.append(el("p", "nc-item-sub", line));
      if (item.explanation?.text && window.NCAI) {
        body.append(NCAI.block(item.explanation.text, {source: item.explanation.ai ? "ollama" : "template",
          duration_ms: item.explanation.duration_ms, reason: item.explanation.reason}));
      }
      row.append(body);
      list.append(row);
    }
  }

  function badge() {
    // the count is for what matters: incidents, data spikes and warnings, not every device that joins
    const fresh = items.filter(i => i.updated > seen && (i.kind !== "alert" || ["critical", "serious", "warning"].includes(i.tone)));
    count.hidden = !fresh.length;
    count.textContent = fresh.length > 9 ? "9+" : String(fresh.length);
    bell.classList.toggle("ai-new", fresh.some(i => i.explanation?.ai));
    const label = fresh.length ? `Notifications, ${fresh.length} new` : "Notifications";
    bell.setAttribute("aria-label", label); bell.title = label;
  }

  async function load() {
    try {
      const r = await fetch("/api/notifications?days=7", {cache: "no-store"});
      if (!r.ok) return;
      items = (await r.json()).items || [];
      badge();
      if (panel.matches(":popover-open")) render();
    } catch { /* keep the last list */ }
  }

  function markSeen() {
    seen = Math.max(seen, ...items.map(i => i.updated), Date.now() / 1000);
    localStorage.setItem(SEEN_KEY, String(seen));
    badge();
  }

  bell.addEventListener("click", () => panel.togglePopover());
  panel.addEventListener("toggle", e => {
    const open = e.newState === "open";
    bell.setAttribute("aria-expanded", String(open));
    if (open) { shownSeen = seen; render(); markSeen(); list.scrollTop = 0; }
  });
  filters.addEventListener("click", e => { const b = e.target.closest("[data-filter]"); if (b) { filter = b.dataset.filter; render(); } });
  markRead.addEventListener("click", () => { shownSeen = Date.now() / 1000; markSeen(); render(); });
  list.addEventListener("click", e => { if (e.target.closest("a.nc-item")) panel.hidePopover(); });
  all.addEventListener("click", () => panel.hidePopover());
  close.addEventListener("click", () => { panel.hidePopover(); bell.focus(); });  // back to the bell, which opened it

  load();
  setInterval(() => { if (!document.hidden) load(); }, 60000);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) load(); });
})();
