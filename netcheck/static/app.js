// NetCheck app card: start at logon (scheduled task), phone view (LAN + PIN), appearance, restart, quit.
// Uses helpers from index.html ($, esc, api, ago) and nav.js (NC).
(() => {
let A = null, msg = {start: "", lan: ""}, restarting = false, pinVisible = false;
let elapsedTimer = null, lastOldPid = null, lastOldStarted = null;

function busy(btn, on) { btn.disabled = on; btn.classList.toggle("spin", on); }

async function copyText(text, label) {
  try {
    await navigator.clipboard.writeText(text);
    NC.toast(`Copied ${label}`);
  } catch {
    NC.toast(`Couldn't copy ${label}`, {tone: "error"});
  }
}

// ---------- Appearance (System / Light / Dark) ----------
function syncThemeUI() {
  const mode = NC.theme.get(), sys = NC.theme.systemDark() ? "dark" : "light";
  const lbl = $("#themeSysLbl");
  if (lbl) lbl.textContent = `System (${sys})`;
  document.querySelectorAll("#themeControl [data-theme]").forEach(b => {
    b.setAttribute("aria-pressed", String(b.dataset.theme === mode));
  });
}
document.querySelectorAll("#themeControl [data-theme]").forEach(b => {
  b.addEventListener("click", () => {
    NC.theme.set(b.dataset.theme);
    const label = b.dataset.theme === "system" ? `Following system (${NC.theme.systemDark() ? "dark" : "light"})`
      : `Switched to ${b.dataset.theme} mode`;
    NC.toast(label, {tone: "info"});
  });
});
window.addEventListener("nc:theme", syncThemeUI);
syncThemeUI();

function render() {
  if (!A) return;
  NC.publish("app", A);
  const T = A.task || {}, L = A.lan || {};
  $("#appMeta").textContent = A.mode === "background" ? "running in the background" : "running in a console window";
  // ---- start at logon: Windows scheduled task, or a systemd user service on Linux ----
  const win = (A.platform || "windows") === "windows";
  $("#appStart").innerHTML = `<p style="margin:0 0 10px">${T.installed
      ? `<span class="dot good" style="display:inline-block;margin-right:7px"></span><b>Enabled</b> · starts hidden 30 s after you log in${T.ours === false ? " (the task points to another copy)" : ""}.`
      : "NetCheck only runs while you keep it open, so history has gaps and alerts can't reach you."}</p>
    <div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap">
      <button type="button" id="btnStart" class="${T.installed ? "" : "primary"}">${T.installed ? "Disable logon startup" : win ? "Enable at Windows logon" : "Start at login"}</button>
      <span class="sub">${esc(msg.start)}</span></div>
    <p class="sub" style="margin:8px 0 0">${win ? `Creates a Windows scheduled task named “NetCheck” that runs as you, without admin rights.
      In the background there's no window: open this page from <code>NetCheck.bat</code> (it detects the running copy) and use “Quit NetCheck” to stop it.`
      : `Creates a systemd user service (<code>netcheck.service</code>) that runs as you, without root.
      Open this page with <code>./netcheck.sh</code> (it detects the running copy) and use “Quit NetCheck” or <code>./netcheck.sh stop</code> to stop it.`}
      ${A.log ? `Log: <code>${esc(A.log)}</code>.` : ""}</p>`;
  $("#btnStart").onclick = async e => {
    busy(e.target, true);
    try {
      A = await api("/api/app/autostart", {method: "POST", body: JSON.stringify({on: !T.installed})});
      msg.start = "";
      NC.toast(T.installed ? "Disabled startup at logon" : "NetCheck will start when you log in");
    } catch (err) {
      msg.start = err.message;
      NC.toast("Couldn't update startup task: " + err.message, {tone: "error"});
    }
    render();
  };
  // ---- phone view ----
  if (!L.enabled) {
    $("#appLan").innerHTML = `<p style="margin:0 0 10px">See NetCheck on your phone over the home Wi-Fi, including Placement mode while you move the router.</p>
      <div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap"><button type="button" id="btnLan" class="primary">Turn on phone view</button><span class="sub">${esc(msg.lan)}</span></div>
      <p class="sub" style="margin:8px 0 0">${(A.platform || "windows") === "windows" ? `Windows asks for admin permission to let devices on your Wi-Fi reach port ${L.port}.`
        : `NetCheck opens port ${L.port} for devices on your Wi-Fi (if you use a firewall such as ufw, allow that port from your local network).`} Phones need a 6-digit PIN and can only look and run the
        connection check; changes stay on this PC. It closes by itself whenever this PC is on another network.
        ${L.network_category === "Public" ? "Your Wi-Fi is set as a <b>Public</b> network in Windows; that's fine, the rule only allows devices on the same subnet." : ""}</p>`;
    $("#btnLan").onclick = async e => {
      busy(e.target, true); msg.lan = (A.platform || "windows") === "windows" ? "Approve the Windows admin prompt…" : "Turning on…"; $("#appLan .sub").textContent = msg.lan;
      try { A = await api("/api/lan/enable", {method: "POST"}); msg.lan = ""; NC.toast("Phone view enabled"); }
      catch (err) { msg.lan = err.message; NC.toast("Couldn't enable phone view: " + err.message, {tone: "error"}); }
      render();
    };
    return;
  }
  const pinDisplay = L.pin ? (pinVisible ? esc(L.pin) : "••••••") : "–";
  $("#appLan").innerHTML = `<p style="margin:0 0 10px"><span class="dot ${L.running ? "good" : "warning"}" style="display:inline-block;margin-right:7px"></span>${
      L.running ? "On · open on a phone connected to your Wi-Fi:" : esc(L.paused || "Starting…")}</p>
    <div class="stats" style="margin-bottom:10px" data-noterm>
      <div class="stat"><span class="sub">Address</span>
        <div class="copy-row"><span class="big" style="font-size:18px;user-select:all">${esc(L.url || "–")}</span>
          ${L.url ? `<button type="button" class="btn-xs" id="btnCopyUrl">Copy</button>` : ""}</div></div>
      <div class="stat"><span class="sub">PIN</span>
        <div class="copy-row"><span class="big" style="font-size:18px;letter-spacing:.16em;${pinVisible ? "user-select:all" : ""}">${pinDisplay}</span>
          ${L.pin ? `<button type="button" class="btn-xs" id="btnPinVis" aria-pressed="${pinVisible}">${pinVisible ? "Hide" : "Show"}</button><button type="button" class="btn-xs" id="btnCopyPin">Copy</button>` : ""}</div></div>
      <div class="stat"><span class="sub">Phones logged in</span><span class="big" style="font-size:18px">${L.phones}</span></div></div>
    ${L.url && L.running && window.NCQR ? `<div class="lan-qr">${NCQR.svg(L.url, {label: "QR code for " + L.url})}
      <p class="sub">Point the phone's camera at the code to open NetCheck, then enter the PIN. The code holds only the address, never the PIN.</p></div>` : ""}
    <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap"><button type="button" id="btnPin">New PIN (logs out all phones)</button><button type="button" id="btnLanOff">Turn off</button>
      <span class="sub">${esc(msg.lan)}</span></div>
    ${L.firewall ? "" : `<p class="note warn">The Windows firewall rule is missing, so phones can't connect. Turn phone view off and on again.</p>`}`;
  if ($("#btnCopyUrl")) $("#btnCopyUrl").onclick = () => copyText(L.url, "phone view address");
  if ($("#btnCopyPin")) $("#btnCopyPin").onclick = () => copyText(L.pin, "PIN");
  if ($("#btnPinVis")) $("#btnPinVis").onclick = () => { pinVisible = !pinVisible; render(); };
  $("#btnPin").onclick = async e => {
    busy(e.target, true);
    try { A = await api("/api/lan/newpin", {method: "POST"}); msg.lan = ""; NC.toast("New PIN generated (existing phones logged out)"); }
    catch (err) { msg.lan = err.message; NC.toast(err.message, {tone: "error"}); }
    render();
  };
  $("#btnLanOff").onclick = async e => {
    busy(e.target, true); msg.lan = (A.platform || "windows") === "windows" ? "Approve the Windows admin prompt to remove the firewall rule…" : "Turning off…"; $("#appLan .sub:last-child").textContent = msg.lan;
    try { A = await api("/api/lan/disable", {method: "POST"}); msg.lan = ""; pinVisible = false; NC.toast("Phone view turned off", {tone: "info"}); }
    catch (err) { msg.lan = err.message; NC.toast(err.message, {tone: "error"}); }
    render();
  };
}

// ---------- Restart dialog: native <dialog> wired through shared NC.wireDialog / NC.closeDialog ----------
const dlg = $("#restartDialog");
if (dlg) {
  NC.wireDialog(dlg, () => !restarting);
  $("#rstCloseX").onclick = () => NC.closeDialog(dlg, () => !restarting);
  $("#rstErrClose").onclick = () => NC.closeDialog(dlg, () => !restarting);
  $("#rstGo").onclick = () => runRestart();
  $("#rstRetry").onclick = () => waitForServer(lastOldPid, lastOldStarted, Date.now());
}

const SVG_RESTART = `<svg class="ic-rot" viewBox="0 0 24 24"><path d="M21 12a9 9 0 1 1-2.64-6.36"/><path d="M21 3v6h-6"/></svg>`;
const SVG_CHECK = `<svg viewBox="0 0 24 24"><path d="M5 13l4 4L19 7"/></svg>`;
const SVG_WARN = `<svg viewBox="0 0 24 24"><path d="M12 9v4M12 17h.01"/><path d="M10.3 3.9L1.8 18.4A2 2 0 0 0 3.5 21h17a2 2 0 0 0 1.7-2.6L13.7 3.9a2 2 0 0 0-3.4 0z"/></svg>`;

function setView(view) {
  $("#rstConfirm").hidden = view !== "confirm";
  $("#rstProgress").hidden = view !== "progress";
  $("#rstError").hidden = view !== "error";
  const badge = $("#rstBadge");
  badge.className = "rst-badge" + (view === "progress" ? " rst-spinning" : view === "error" ? " is-err" : "");
  badge.innerHTML = view === "error" ? SVG_WARN : SVG_RESTART;
  const dismissible = view !== "progress";
  dlg.setAttribute("closedby", dismissible ? "any" : "none");
  $("#rstCloseX").hidden = !dismissible;
  if (view === "confirm") {
    $("#rstTitle").textContent = "Restart NetCheck?";
    $("#rstSub").textContent = A?.mode === "background" ? "Background service · reloads this page" : "Local server · reloads this page";
  } else if (view === "progress") {
    $("#rstTitle").textContent = "Restarting NetCheck";
    $("#rstSub").textContent = "Please wait — this page reloads automatically";
  } else {
    $("#rstTitle").textContent = "Restart timed out";
    $("#rstSub").textContent = "Couldn't reconnect automatically";
  }
}

function setStep(activeStep, note, pct) {
  dlg.querySelectorAll(".rst-step").forEach(li => {
    const n = +li.dataset.step;
    li.classList.toggle("is-done", n < activeStep || activeStep > 3);
    li.classList.toggle("is-active", n === activeStep);
  });
  const fill = $("#rstBarFill");
  fill.style.width = pct + "%";
  fill.classList.toggle("is-done", activeStep > 3);
  if (note) $("#rstStageNote").textContent = note;
}

function setRestartButtons(on) {
  NC.restarting = on;
  restarting = on;
  [$("#btnRestart")].filter(Boolean).forEach(b => {
    b.disabled = on;
    b.classList.toggle("rst-spinning", on);
  });
  if ($("#btnQuit")) $("#btnQuit").disabled = on;
}

function startTimer(t0) {
  clearInterval(elapsedTimer);
  const tick = () => { $("#rstTimer").textContent = ((Date.now() - t0) / 1000).toFixed(1) + " s"; };
  tick();
  elapsedTimer = setInterval(tick, 100);
}

function openRestartDialog() {
  if (!dlg || restarting) return;
  dlg.removeAttribute("data-closing");
  setView("confirm");
  dlg.showModal();
}

async function runRestart() {
  if (restarting) return;
  const t0 = Date.now();
  setRestartButtons(true);
  setView("progress");
  setStep(1, "Flushing data and stopping server…", 22);
  startTimer(t0);
  // Capture the current process identity BEFORE requesting restart so a socket drop during shutdown
  // still knows which old PID to wait out (and never treats the old server as "restarted").
  let prevPid = A?.pid ?? null, prevStarted = A?.started ?? null;
  if (prevPid == null) {
    try {
      const r0 = await fetch("/api/app", {cache: "no-store"});
      if (r0.ok) { const j0 = await r0.json().catch(() => ({})); prevPid = j0.pid ?? null; prevStarted = j0.started ?? null; }
    } catch {}
  }
  lastOldPid = prevPid;
  lastOldStarted = prevStarted;
  let info = null;
  try {
    const r = await fetch("/api/app/restart", {method: "POST", headers: {"Content-Type": "application/json"}, body: "{}"});
    const j = await r.json().catch(() => ({}));
    if (r.status === 404) {
      showRestartError("Running server needs one manual restart",
        "This background copy of NetCheck started before the Restart button was added. Quit NetCheck once and open NetCheck.bat, then one-click restart will work.", false);
      return;
    }
    if (!r.ok) {
      showRestartError("Couldn't trigger restart", j.detail || r.statusText, false);
      return;
    }
    info = j;
  } catch (err) {
    if (prevPid == null) {
      showRestartError("Couldn't reach NetCheck", err.message, true);
      return;
    }
  }
  if (info) {
    lastOldPid = info.pid ?? prevPid;
    lastOldStarted = info.started ?? prevStarted;
  }
  await new Promise(r => setTimeout(r, 850));
  await waitForServer(lastOldPid, lastOldStarted, t0);
}

async function waitForServer(oldPid, oldStarted, t0) {
  setRestartButtons(true);
  setView("progress");
  setStep(2, "Waiting for the new server process…", 58);
  startTimer(t0);
  const deadline = Date.now() + 45000;
  let pct = 58, sawDown = false;
  while (Date.now() < deadline) {
    try {
      const r = await fetch("/api/app", {cache: "no-store"});
      if (r.ok) {
        const j = await r.json().catch(() => ({}));
        const isNew = oldPid != null ? (j.pid !== oldPid || j.started !== oldStarted) : sawDown;
        if (j.ok && isNew) {
          clearInterval(elapsedTimer);
          const badge = $("#rstBadge");
          badge.className = "rst-badge is-done";
          badge.innerHTML = SVG_CHECK;
          $("#rstTitle").textContent = "NetCheck is back";
          $("#rstSub").textContent = "Loading fresh dashboard…";
          setStep(4, "Connected — refreshing page…", 100);
          try { sessionStorage.setItem("nc_restarted", String(Date.now())); } catch {}
          setTimeout(() => location.reload(), 380);
          return;
        }
      } else {
        sawDown = true;
      }
    } catch {
      sawDown = true;
    }
    pct = Math.min(92, pct + 1.2);
    $("#rstBarFill").style.width = pct + "%";
    await new Promise(r => setTimeout(r, 550));
  }
  showRestartError("Server didn't come back within 45 s", "The port may still be releasing, or the server stopped.", true);
}

function showRestartError(title, detail, canRetry = true) {
  clearInterval(elapsedTimer);
  setRestartButtons(false);
  setView("error");
  $("#rstErrTitle").textContent = title;
  $("#rstErrMsg").textContent = detail || "";
  if ($("#rstRetry")) $("#rstRetry").hidden = !canRetry;
}

if ($("#btnRestart")) $("#btnRestart").onclick = openRestartDialog;

// Post-reload confirmation toast ("NetCheck restarted")
(() => {
  try {
    const ts = Number(sessionStorage.getItem("nc_restarted") || 0);
    if (!ts || Date.now() - ts > 15000) return;
    sessionStorage.removeItem("nc_restarted");
    NC.toast("NetCheck restarted");
  } catch {}
})();

$("#btnQuit").onclick = async () => {
  const ok = await NC.confirm({
    title: "Quit NetCheck?",
    sub: "Local server & background monitor",
    body: `Recording, alerts, device schedules, and phone view will stop until you launch ${(A?.platform || "windows") === "windows" ? "NetCheck.bat" : "./netcheck.sh"} again.`,
    okLabel: "Quit NetCheck",
    tone: "danger",
  });
  if (!ok) return;
  await api("/api/app/quit", {method: "POST"}).catch(() => {});
  document.body.innerHTML = `<div style="margin:80px auto;max-width:420px;padding:24px;border-radius:14px;background:var(--surface);border:1px solid var(--line);text-align:center">
    <h2 style="margin:0 0 8px;font-size:18px">NetCheck has stopped</h2>
    <p class="sub" style="margin:0;font-size:13.5px">Start it again whenever you want using <code>NetCheck.bat</code>.</p></div>`;
};

async function load() { try { A = await api("/api/app/status"); render(); } catch {} }
load();
addEventListener("nc:show", e => { if (e.detail === "settings") load(); });
setInterval(() => {
  if (!document.hidden && !document.querySelector('.module[data-mod="settings"]')?.hidden) load();
}, 30000);
})();
