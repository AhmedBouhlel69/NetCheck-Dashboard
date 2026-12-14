// Local AI (Qwen through Ollama): how its text is shown everywhere, the Reliability card, and the Settings switch.
(() => {
  const MODEL_NAMES = {"qwen2.5:1.5b-instruct": "Qwen 2.5 1.5B", "qwen3:1.7b": "Qwen 3 1.7B"};
  const CAUSES = {router_overload: "Router overloaded", router_restart: "Router restarted", wifi_link: "Wi-Fi link problem",
    lte_fallback: "5G dropped to 4G", cell_switching: "5G cell switching", weak_signal: "Weak 5G signal",
    busy_network: "Network busy", pc_side: "Problem on this PC", not_explained: "Not explained locally"};
  // Why a text is the standard one, in words. Rejections show the fact checks doing their job.
  const WHY = reason => {
    reason = String(reason || "");
    if (reason.startsWith("model_")) return "local AI wasn't running";
    return ({disabled: "local AI is off in Settings", rules_only: "written from NetCheck's rules",
      narration_pending: "local AI is still writing", low_or_undetermined: "nothing measured to explain",
      no_hypotheses_or_measurements: "nothing measured to explain", no_measured_facts: "nothing measured to explain",
      number_check_failed: "AI answer rejected: it used a number that wasn't measured",
      cause_named_in_explanation: "AI answer rejected: it named a cause the rules didn't pick",
      another_cause_named: "AI answer rejected: it named a cause the rules didn't pick",
      uncertainty_missing: "AI answer rejected: it sounded surer than the data",
      certainty_overstated: "AI answer rejected: it sounded surer than the data",
      jargon_detected: "AI answer rejected: it used technical jargon",
      direction_not_in_facts: "AI answer rejected: it said above/below without data"}[reason])
      || "AI answer rejected by a safety or fact check";
  };
  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; };

  // Drawn icons in the app's device-tile stroke style: a sparkle for model-written text, lines for standard text.
  const SVG_NS = "http://www.w3.org/2000/svg";
  function icon(kind) {
    const svg = document.createElementNS(SVG_NS, "svg"); svg.setAttribute("viewBox", "0 0 24 24"); svg.setAttribute("aria-hidden", "true");
    if (kind === "ai") svg.setAttribute("class", "ai-ico");
    const path = document.createElementNS(SVG_NS, "path");
    path.setAttribute("d", kind === "ai" ? "M12 3.5l1.8 5.2 5.2 1.8-5.2 1.8L12 17.5l-1.8-5.2L5 10.5l5.2-1.8zM18.5 15.5l.7 1.8 1.8.7-1.8.7-.7 1.8-.7-1.8-1.8-.7 1.8-.7z"
                                         : "M5 7h14M5 12h14M5 17h9");
    svg.append(path); return svg;
  }
  const credit = meta => meta.source === "ollama"
    ? ["Local AI", `${MODEL_NAMES[meta.model] || meta.model || "Qwen"} on this PC`, meta.duration_ms ? `${(meta.duration_ms / 1000).toFixed(1)} s` : null,
       "checked against the measurements"].filter(Boolean).join(" · ")
    : `Standard text · ${WHY(meta.reason)}`;

  // The one mark for model-written words: a sparkle and "Local AI", the same everywhere.
  function badge(meta) {
    const b = el("span", "ai-mark"); b.append(icon("ai"));
    b.title = credit(meta || {}); b.setAttribute("role", "img"); b.setAttribute("aria-label", b.title);
    return b;
  }
  // Only what the sparkle and the glow don't already say.
  const detail = meta => meta.source === "ollama"
    ? ["checked against the measurements", meta.duration_ms ? `${(meta.duration_ms / 1000).toFixed(1)} s` : null].filter(Boolean).join(" · ")
    : String(meta.reason || "").includes("rejected") || WHY(meta.reason).startsWith("AI answer") ? WHY(meta.reason) : "";

  // Under a result (Insights, analyst, timeline): the text, then the badge and one quiet line.
  function block(text, meta) {
    meta = meta || {};
    const ai = meta.source === "ollama";
    const box = el("div", "ai-block" + (ai ? " ai-on" : ""));
    const by = el("div", "ai-by");
    if (ai) by.append(badge(meta));
    const d = detail(meta); if (d) by.append(el("span", "", d));
    box.append(el("p", "ai-text", text || ""));
    if (by.childElementCount) box.append(by);
    return box;
  }
  window.NCAI = {block, badge, icon, detail, causeName: key => CAUSES[key] || (key ? String(key).replaceAll("_", " ") : "")};

  // Settings: the panel's heading carries the sparkle like every other AI spot
  const panelHead = document.querySelector("#agentLlmPanel h3");
  if (panelHead && !panelHead.querySelector(".ai-ico")) { panelHead.style.display = "flex"; panelHead.style.alignItems = "center"; panelHead.style.gap = "8px"; panelHead.prepend(icon("ai")); }

  // ---------- Outages & alerts: AI status, totals and recent explanations ----------
  // The weekly text and its feedback belong to the same /api/reliability snapshot.
  const card = document.querySelector("#relAi");
  if (!card) return;
  card.querySelector("h2").prepend(icon("ai"));
  const status = card.querySelector("#relAiState"), stats = card.querySelector("#relAiStats");
  const list = card.querySelector("#relAiLatest");
  const when = ts => {
    if (!ts) return "";
    const d = new Date(ts * 1000), today = new Date();
    const time = d.toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"});
    if (d.toDateString() === today.toDateString()) return `today ${time}`;
    return `${d.toLocaleDateString([], {weekday: "short", day: "numeric", month: "short"})}, ${time}`;
  };

  function renderOverview(data) {
    NC.publish("aiSummary", data.summary || null);
    const st = data.status || {};
    const state = !st.enabled ? "disabled" : st.state === "ready" ? "ready" : st.state === "loading" ? "loading" : "off";
    status.replaceChildren(el("span", "dot " + ({ready: "good", loading: "warning", off: "serious"}[state] || "")),
      el("span", "", {ready: "Ready", loading: "Loading", off: "Not running", disabled: "Off"}[state]));
    status.title = st.message || "";
    list.replaceChildren();
    stats.replaceChildren();
    if (state === "disabled") {
      const note = el("p", "rel-ai-note", "Turn on Qwen to explain incidents on this PC. NetCheck still uses its measurements to determine the cause.");
      const link = el("a", "btnlink", "Turn on in Settings");
      link.href = "#settings";
      list.append(note, link);
      return;
    }

    const rejected = Object.values(data.rejected || {}).reduce((a, b) => a + b, 0);
    const figs = el("div", "rel-ai-figs");
    for (const [v, k] of [[data.written, "AI explanations"],
                          [data.median_ms != null ? `${(data.median_ms / 1000).toFixed(1)} s` : "–", "Median time"],
                          [rejected, "Rejected by checks"]]) {
      const f = el("div", "rel-ai-fig");
      f.append(el("span", "v", String(v)), el("span", "k", k));
      figs.append(f);
    }
    stats.append(figs, el("p", "rel-ai-note", "NetCheck identifies possible causes. Qwen explains them locally, and NetCheck checks the text against your measurements."));
    for (const item of (data.latest || []).slice(0, 3)) {
      const ai = item.narrator?.source === "ollama";
      const row = el("div", "rel-ai-row");
      const ic = el("span", "dev-ic rel-ai-ic" + (ai ? " on" : ""));
      ic.append(icon(ai ? "ai" : "std")); ic.title = credit(item.narrator || {});
      ic.setAttribute("role", "img"); ic.setAttribute("aria-label", credit(item.narrator || {}));
      const t = el("div", "rel-ai-t");
      const top = el("div", "rel-ai-top");
      top.append(el("b", "", item.title || NCAI.causeName(item.cause) || "Investigation"), el("span", "sub", when(item.at)));
      t.append(top, el("p", "", item.narrative || ""));
      row.append(ic, t); list.append(row);
    }
    if (!list.childElementCount) list.append(el("p", "rel-ai-note", "No explanations yet. One is written each time a connection problem ends."));
  }

  let loading = false;
  async function refreshOverview() {
    if (loading || document.hidden || card.hidden || card.closest(".module").hidden) return;
    loading = true;
    try {
      const response = await fetch("/api/agent/overview", {cache: "no-store"});
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      renderOverview(await response.json());
    } catch {
      status.textContent = "Unavailable";
      stats.replaceChildren();
      list.replaceChildren(el("p", "rel-ai-note", "Couldn't load the latest explanations. NetCheck will try again shortly."));
    } finally { loading = false; }
  }
  refreshOverview();
  setInterval(refreshOverview, 60000);
  window.addEventListener("nc:view", refreshOverview);
  document.addEventListener("visibilitychange", refreshOverview);
})();

// Settings for optional, local-only Qwen narration of completed investigations.
(() => {
  const toggle = document.querySelector("#agentLlmEnabled");
  const model = document.querySelector("#agentLlmModel");
  const status = document.querySelector("#agentLlmStatus");
  const panel = document.querySelector("#agentLlmPanel");
  if (!toggle || !model || !status) return;

  let enabled = false, selectedModel = "qwen2.5:1.5b-instruct", timer = 0, saving = false;
  const label = state => ({off: "Off", loading: "Loading", ready: "Ready"}[state] || "Off");
  const modelName = value => value === "qwen3:1.7b" ? "Qwen 3 1.7B" : "Qwen 2.5 1.5B";

  function update(value) {
    enabled = !!value.enabled;
    selectedModel = value.model || selectedModel;
    const state = value.state || "off";
    status.dataset.state = state;
    if (panel) {
      panel.dataset.ollamaEnabled = String(enabled);
      panel.dataset.ollamaState = state;
    }
    if (!saving) {
      toggle.checked = enabled;
      if (![...model.options].some(option => option.value === selectedModel)) {
        const option = document.createElement("option"); option.value = selectedModel;
        option.textContent = modelName(selectedModel); model.append(option);
      }
      model.value = selectedModel;
    }
    const extra = value.message && value.message.replace(/\.$/, "") !== label(value.state) ? ` ${value.message}` : "";
    status.textContent = label(value.state);
    status.title = extra.trim();
    const why = document.querySelector("#agentLlmWhy"); if (why) why.textContent = extra.trim();
    stats();
    schedule(value.state === "loading" ? 900 : enabled ? 30000 : 0);
  }

  async function stats() {
    const line = document.querySelector("#agentLlmStats");
    if (!line || panel?.closest(".module")?.hidden) return;
    try {
      const d = await (await fetch("/api/agent/overview", {cache: "no-store"})).json();
      const rejected = Object.values(d.rejected || {}).reduce((a, b) => a + b, 0);
      line.textContent = `Last ${d.days} days: ${d.written} written`
        + (d.median_ms ? ` (about ${(d.median_ms / 1000).toFixed(1)} s each)` : "")
        + `, ${d.standard} in standard text` + (rejected ? `, ${rejected} rejected by the fact checks` : "") + ".";
    } catch { line.textContent = ""; }
  }

  function schedule(ms) {
    clearTimeout(timer);
    if (ms > 0) timer = setTimeout(refresh, ms);
  }

  async function refresh() {
    try {
      const response = await fetch("/api/agent/narrator", {cache: "no-store"});
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      update(await response.json());
    } catch (error) {
      status.dataset.state = "error";
      if (panel) panel.dataset.ollamaState = "error";
      status.textContent = "Can't check"; status.title = error.message;
    }
  }

  async function save() {
    if (saving) return;
    saving = true;
    toggle.disabled = true;
    model.disabled = true;
    const requested = toggle.checked, requestedModel = model.value;
    status.textContent = requested ? "Saving…" : "Turning off…";
    try {
      const response = await fetch("/api/agent/narrator", {
        method: "POST", cache: "no-store",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({enabled: requested, model: requestedModel}),
      });
      const value = await response.json();
      if (!response.ok) throw new Error(value.detail || `HTTP ${response.status}`);
      saving = false;
      update(value);
    } catch (error) {
      toggle.checked = enabled;
      model.value = selectedModel;
      status.textContent = "Not saved"; status.title = error.message; NC?.toast?.(`Couldn't save this setting. ${error.message}`, {tone: "error"});
    } finally {
      saving = false;
      toggle.disabled = false;
      model.disabled = false;
    }
  }
  window.addEventListener("nc:view", e => {
    if (e.detail.mod === "settings" && e.detail.view === "main") stats();
  });
  toggle.addEventListener("change", save);
  model.addEventListener("change", save);

  refresh();
})();
