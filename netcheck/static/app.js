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
  const T = A.task || {}, L = A.lan || {}, win = (A.platform || "windows") === "windows";
  $("#appMeta").textContent = A.mode === "background" ? "Running in the background" : "Running in a console window";
  const since = A.started ? new Date(A.started * 1000) : null;
  const sinceText = !since ? "" : since.toDateString() === new Date().toDateString()
    ? `since ${since.toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"})} today`
    : `since ${since.toLocaleDateString([], {weekday: "short", day: "numeric", month: "short"})}, ${since.toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"})}`;
  $("#appSince").textContent = [sinceText && sinceText[0].toUpperCase() + sinceText.slice(1), win ? "Windows" : A.platform, A.pid && `process ${A.pid}`].filter(Boolean).join(" · ");
  // ---- start at logon: Windows scheduled task, or a systemd user service on Linux ----
  $("#appStart").innerHTML = `<div class="set-row"><div class="set-t">
      <label class="set-name" for="swStart">${win ? "Start with Windows" : "Start at login"}</label>
      <p>${T.installed ? `Starts hidden 30 s after you log in, so NetCheck keeps watching with this page closed.${T.ours === false ? " The task points to another copy of NetCheck." : ""}`
        : "Off. NetCheck only runs while you keep it open, so history has gaps and alerts can't reach you."}</p>
      <p class="set-msg is-err" aria-live="polite">${esc(msg.start)}</p>
      <details class="set-more"><summary>How it works</summary><p>${win ? `A Windows scheduled task named “NetCheck” runs it as you, without admin rights. There's no window:
        open this page from <code>NetCheck.bat</code> (it finds the running copy) and use Quit to stop it.`
        : `A systemd user service (<code>netcheck.service</code>) runs it as you, without root. Open this page with <code>./netcheck.sh</code>
        (it finds the running copy) and use Quit or <code>./netcheck.sh stop</code> to stop it.`}${A.log ? ` Log: <code>${esc(A.log)}</code>.` : ""}</p></details>
    </div><div class="set-ctl"><input type="checkbox" class="sw" role="switch" id="swStart" ${T.installed ? "checked" : ""}></div></div>`;
  $("#swStart").onchange = async e => {
    busy(e.target, true); NC.motion.toggle.pending(e.target);
    let saved = true;
    try {
      A = await api("/api/app/autostart", {method: "POST", body: JSON.stringify({on: !T.installed})});
      msg.start = "";
      NC.toast(T.installed ? "Disabled startup at logon" : "NetCheck will start when you log in");
    } catch (err) {
      saved = false;
      msg.start = err.message;
      NC.toast("Couldn't update startup task: " + err.message, {tone: "error"});
    }
    render();  // redraws from the server's answer, so a failed save puts the switch back
    NC.motion.toggle.settle("#swStart", saved);
    $("#swStart")?.focus();
  };
  // ---- phone view ----
  const lanRow = (on, text) => `<div class="set-row"><div class="set-t">
      <label class="set-name" for="swLan">Phone view</label><p>${text}</p>
      <p class="set-msg${/couldn|fail|error/i.test(msg.lan) ? " is-err" : ""}" aria-live="polite">${esc(msg.lan)}</p>
      ${on ? "" : `<details class="set-more"><summary>How it works</summary><p>${win ? `Windows asks for admin permission once, to let devices on your Wi-Fi reach port ${L.port}.`
        : `NetCheck opens port ${L.port} for devices on your Wi-Fi (with a firewall such as ufw, allow that port from your local network).`}
        Phones need a 6-digit PIN and can only look and run the connection check; changes stay on this PC. It closes by itself whenever this PC is on another network.
        ${L.network_category === "Public" ? "Your Wi-Fi is set as a Public network in Windows. That's fine: the rule only allows devices on the same subnet." : ""}</p></details>`}
      ${on && !L.firewall ? `<p class="note warn">The Windows firewall rule is missing, so phones can't connect. Turn phone view off and on again.</p>` : ""}
    </div><div class="set-ctl"><input type="checkbox" class="sw" role="switch" id="swLan" ${on ? "checked" : ""}></div></div>`;
  const wire = () => {
    $("#swLan").onchange = async e => {
      const turnOn = e.target.checked;
      busy(e.target, true); NC.motion.toggle.pending(e.target);
      let saved = true;
      msg.lan = win ? `Approve the Windows admin prompt${turnOn ? "" : " to remove the firewall rule"}…` : turnOn ? "Turning on…" : "Turning off…";
      $("#appLan .set-msg").textContent = msg.lan;
      try {
        A = await api(turnOn ? "/api/lan/enable" : "/api/lan/disable", {method: "POST"}); msg.lan = "";
        if (!turnOn) pinVisible = false;
        NC.toast(turnOn ? "Phone view enabled" : "Phone view turned off", {tone: turnOn ? undefined : "info"});
      } catch (err) { saved = false; msg.lan = `Couldn't turn it ${turnOn ? "on" : "off"}: ${err.message}`; NC.toast(msg.lan, {tone: "error"}); }
      render();
      NC.motion.toggle.settle("#swLan", saved);
      $("#swLan")?.focus();
    };
  };
  if (!L.enabled) {
    $("#appLan").innerHTML = lanRow(false, "See NetCheck on your phone over the home Wi-Fi, including Placement mode while you move the router.");
    wire();
    return;
  }
  const pinDisplay = L.pin ? (pinVisible ? esc(L.pin) : "••••••") : "–";
  const showDetails = L.url && L.running;
  $("#appLan").innerHTML = lanRow(true, L.running ? "On. Open the address below on a phone connected to your Wi-Fi." : esc(L.paused || "Starting…"))
    + (showDetails ? `<div class="set-row set-lan" data-noterm>
      ${window.NCQR ? `<div class="set-qr">${NCQR.svg(L.url, {label: "QR code for " + L.url})}<p>Scan with the phone's camera, then enter the PIN. The code holds only the address.</p></div>` : ""}
      <div class="set-fields">
        <div class="set-field"><span>Address</span><div><b style="user-select:all">${esc(L.url)}</b><button type="button" class="btn-xs" id="btnCopyUrl">Copy</button></div></div>
        <div class="set-field"><span>PIN</span><div><b class="pin" ${pinVisible ? 'style="user-select:all"' : ""}>${pinDisplay}</b>
          ${L.pin ? `<button type="button" class="btn-xs" id="btnPinVis" aria-pressed="${pinVisible}">${pinVisible ? "Hide" : "Show"}</button><button type="button" class="btn-xs" id="btnCopyPin">Copy</button>` : ""}</div></div>
        <div class="set-field"><span>Phones signed in</span><div><b>${L.phones}</b></div></div>
        ${L.fingerprint ? `<details class="set-more"><summary>Make sure it's this PC</summary><p>The connection is encrypted with a certificate NetCheck made for itself, so the phone warns once that it doesn't know it.
          Check that the certificate's SHA-256 fingerprint starts with <code>${esc(L.fingerprint.slice(0, 16).match(/.{4}/g).join(" "))}</code>, then continue.</p></details>` : ""}
      </div></div>` : "")
    + `<div class="set-row"><div class="set-t"><b class="set-name">New PIN</b><p>Signs out every phone. Use it if someone you don't know has the PIN.</p>
        ${L.wrong_pins_hour ? `<p class="note warn">${L.wrong_pins_hour} wrong PIN${L.wrong_pins_hour === 1 ? "" : "s"} in the last hour. If that wasn't you, choose New PIN: guesses at the old one are then worthless.</p>` : ""}
      </div><div class="set-ctl"><button type="button" id="btnPin">New PIN</button></div></div>`;
  wire();
  if ($("#btnCopyUrl")) $("#btnCopyUrl").onclick = () => copyText(L.url, "phone view address");
  if ($("#btnCopyPin")) $("#btnCopyPin").onclick = () => copyText(L.pin, "PIN");
  if ($("#btnPinVis")) $("#btnPinVis").onclick = () => { pinVisible = !pinVisible; render(); $("#btnPinVis")?.focus(); };
  $("#btnPin").onclick = async e => {
    busy(e.target, true);
    try { A = await api("/api/lan/newpin", {method: "POST"}); msg.lan = ""; NC.toast("New PIN made. Phones that were signed in need the new one."); }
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
    hold: true,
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
