// Settings for optional, local-only Qwen narration of completed investigations.
(() => {
  const toggle = document.querySelector("#agentLlmEnabled");
  const status = document.querySelector("#agentLlmStatus");
  if (!toggle || !status) return;

  let enabled = false, timer = 0, saving = false;
  const label = state => ({off: "Off", loading: "Loading", ready: "Ready"}[state] || "Off");

  function schedule(ms) {
    clearTimeout(timer);
    if (ms > 0) timer = setTimeout(refresh, ms);
  }

  async function refresh() {
    try {
      const response = await fetch("/api/agent/narrator", {cache: "no-store"});
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const value = await response.json();
      enabled = !!value.enabled;
      if (!saving) toggle.checked = enabled;
      status.textContent = `Local model: ${label(value.state)}. ${value.message || ""}`;
      schedule(value.state === "loading" ? 900 : enabled ? 30000 : 0);
    } catch (error) {
      status.textContent = `Couldn't read the local model setting. ${error.message}`;
    }
  }

  toggle.addEventListener("change", async () => {
    if (saving) return;
    saving = true;
    toggle.disabled = true;
    const requested = toggle.checked;
    status.textContent = requested ? "Turning on local explanations…" : "Turning off local explanations…";
    try {
      const response = await fetch("/api/agent/narrator", {
        method: "POST", cache: "no-store",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({enabled: requested}),
      });
      const value = await response.json();
      if (!response.ok) throw new Error(value.detail || `HTTP ${response.status}`);
      enabled = !!value.enabled;
      toggle.checked = enabled;
      status.textContent = `Local model: ${label(value.state)}. ${value.message || ""}`;
      schedule(value.state === "loading" ? 900 : enabled ? 30000 : 0);
    } catch (error) {
      toggle.checked = enabled;
      status.textContent = `Couldn't save this setting. ${error.message}`;
    } finally {
      saving = false;
      toggle.disabled = false;
    }
  });

  refresh();
})();
