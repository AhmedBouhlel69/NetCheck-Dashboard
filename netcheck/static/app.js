// NetCheck app card: start at logon (scheduled task), phone view (LAN + PIN), quit.
// Uses helpers from index.html ($, esc, api, ago).
(() => {
let A = null, msg = {start: "", lan: ""};

function busy(btn, on) { btn.disabled = on; btn.classList.toggle("spin", on); }

function render() {
  if (!A) return;
  NC.publish("app", A);
  const T = A.task || {}, L = A.lan || {};
  $("#appMeta").textContent = A.mode === "background" ? "running in the background" : "running in a console window";
  // ---- start with Windows ----
  $("#appStart").innerHTML = `<p style="margin:0 0 10px">${T.installed
      ? `<span class="dot good" style="display:inline-block;margin-right:6px"></span>NetCheck starts hidden 30 s after you log in${T.ours === false ? " (the task points to another copy)" : ""}.`
      : "NetCheck only runs while you keep it open, so history has gaps and alerts can't reach you."}</p>
    <div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap">
      <button id="btnStart" class="${T.installed ? "" : "primary"}">${T.installed ? "Don't start at logon" : "Start NetCheck when I log in"}</button>
      <span class="sub">${esc(msg.start)}</span></div>
    <p class="sub" style="margin:8px 0 0">Creates a Windows scheduled task named “NetCheck” that runs as you, without admin rights.
      In the background there's no window: open this page from <code>NetCheck.bat</code> (it detects the running copy) and use “Quit NetCheck” to stop it.
      ${A.log ? `Log: <code>${esc(A.log)}</code>.` : ""}</p>`;
  $("#btnStart").onclick = async e => {
    busy(e.target, true);
    try { A = await api("/api/app/autostart", {method: "POST", body: JSON.stringify({on: !T.installed})}); msg.start = T.installed ? "Removed." : "Done."; }
    catch (err) { msg.start = err.message; }
    render();
  };
  // ---- phone view ----
  if (!L.enabled) {
    $("#appLan").innerHTML = `<p style="margin:0 0 10px">See NetCheck on your phone over the home Wi-Fi, including Placement mode while you move the router.</p>
      <div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap"><button id="btnLan" class="primary">Turn on phone view</button><span class="sub">${esc(msg.lan)}</span></div>
      <p class="sub" style="margin:8px 0 0">Windows asks for admin permission to let devices on your Wi-Fi reach port ${L.port}. Phones need a 6-digit PIN and can only look and run the
        connection check; changes stay on this PC. It closes by itself whenever this PC is on another network.
        ${L.network_category === "Public" ? "Your Wi-Fi is set as a <b>Public</b> network in Windows; that's fine, the rule only allows devices on the same subnet." : ""}</p>`;
    $("#btnLan").onclick = async e => { busy(e.target, true); msg.lan = "Approve the Windows admin prompt…"; $("#appLan .sub").textContent = msg.lan;
      try { A = await api("/api/lan/enable", {method: "POST"}); msg.lan = ""; } catch (err) { msg.lan = err.message; } render(); };
    return;
  }
  $("#appLan").innerHTML = `<p style="margin:0 0 8px"><span class="dot ${L.running ? "good" : "warning"}" style="display:inline-block;margin-right:6px"></span>${
      L.running ? "On. Open this on a phone connected to your Wi-Fi:" : esc(L.paused || "Starting…")}</p>
    <div class="stats" style="margin-bottom:8px"><div class="stat"><span class="sub">Address</span><span class="big" style="font-size:20px;user-select:all">${esc(L.url || "–")}</span></div>
      <div class="stat"><span class="sub">PIN</span><span class="big" style="font-size:20px;letter-spacing:.15em;user-select:all">${esc(L.pin || "–")}</span></div>
      <div class="stat"><span class="sub">Phones logged in</span><span class="big" style="font-size:20px">${L.phones}</span></div></div>
    <div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap"><button id="btnPin">New PIN (logs out all phones)</button><button id="btnLanOff">Turn off</button>
      <span class="sub">${esc(msg.lan)}</span></div>
    ${L.firewall ? "" : `<p class="note warn">The Windows firewall rule is missing, so phones can't connect. Turn phone view off and on again.</p>`}`;
  $("#btnPin").onclick = async e => { busy(e.target, true); try { A = await api("/api/lan/newpin", {method: "POST"}); msg.lan = "New PIN set."; } catch (err) { msg.lan = err.message; } render(); };
  $("#btnLanOff").onclick = async e => { busy(e.target, true); msg.lan = "Approve the Windows admin prompt to remove the firewall rule…"; $("#appLan .sub:last-child").textContent = msg.lan;
    try { A = await api("/api/lan/disable", {method: "POST"}); msg.lan = ""; } catch (err) { msg.lan = err.message; } render(); };
}

$("#btnQuit").onclick = async () => {
  if (!confirm("Quit NetCheck? Recording, alerts and phone view stop until you start it again.")) return;
  await api("/api/app/quit", {method: "POST"}).catch(() => {});
  document.body.innerHTML = `<p style="margin:60px auto;max-width:420px;text-align:center;font:16px system-ui">NetCheck has stopped. Start it again with <b>NetCheck.bat</b>.</p>`;
};

async function load() { try { A = await api("/api/app/status"); render(); } catch {} }
load(); setInterval(load, 30000);
})();
