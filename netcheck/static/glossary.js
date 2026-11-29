// NetCheck in plain language, for people who aren't IT experts.
// - Technical words and abbreviations get a dotted underline (the first time they appear in each card or panel).
//   Hover, tap or tab to one to read what it means and, where it helps, what a good value is.
// - Coloured dots say what their colour means.
// - The Help page (#help on the dashboard) shows a quick guide, every colour and sign, and the whole glossary.
// Self-contained: works on the dashboard and on the phone page (which gets its own small tooltip from here).
(() => {
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));

// ---------------------------------------------------------------- the glossary
// k: name shown; full: what the letters stand for; plain: the explanation; good: what a good value is.
// cs / ci: words matched case-sensitively / -insensitively; re: regex sources; auto:false = Help page only.
const G = {money: "Amounts and speed", quality: "Connection quality", mobile: "Mobile network (4G and 5G)",
  home: "Wi-Fi and your home network", windows: "Windows and NetCheck settings", stats: "Statistics and AI"};
const T = [
  // ---- amounts and speed
  {k: "ms", g: "money", full: "milliseconds", cs: ["ms"], plain: "Thousandths of a second, used for delays. 50 ms is a twentieth of a second. You start to notice lag above about 100 ms."},
  {k: "Mb/s", g: "money", full: "megabits per second", cs: ["Mb/s", "Mbps"], plain: "Speed: how much data flows each second. Divide by 8 to get megabytes per second. A video call needs about 2 to 4 Mb/s, HD video about 5 to 8 Mb/s."},
  {k: "kb/s", g: "money", full: "kilobits per second", cs: ["kb/s", "kbps"], plain: "A small unit of speed: 1000 kb/s make 1 Mb/s."},
  {k: "Gb/s", g: "money", full: "gigabits per second", cs: ["Gb/s", "Gbps"], plain: "A big unit of speed: 1 Gb/s is 1000 Mb/s. Usually the top speed of a Wi-Fi or cable link, not of your internet."},
  {k: "KB", g: "money", full: "kilobyte", cs: ["KB"], plain: "A small amount of data: 1000 bytes. A short text message is about 1 KB."},
  {k: "MB", g: "money", full: "megabyte", cs: ["MB"], plain: "An amount of data: 1000 KB. A photo is about 3 MB, a song about 4 MB. Not the same as Mb/s, which is speed."},
  {k: "GB", g: "money", full: "gigabyte", cs: ["GB"], plain: "A large amount of data: 1000 MB. An hour of HD video is about 3 GB. Mobile data plans are counted in GB."},
  {k: "TB", g: "money", full: "terabyte", cs: ["TB"], plain: "A very large amount of data: 1000 GB."},
  {k: "MHz / GHz", g: "money", full: "megahertz / gigahertz", cs: ["MHz", "GHz"], plain: "Radio frequency, like a station on a dial (1 GHz = 1000 MHz). For mobile links MHz can also mean how wide the channel is: wider is faster."},
  {k: "Download / upload", g: "money", auto: false, plain: "Download (↓) is data coming to you: web pages, videos, updates. Upload (↑) is data you send: photos, video calls, backups."},
  {k: "Data plan", g: "money", auto: false, plain: "How much mobile data your subscription includes each month. Set it on the Insights page to see how long it will last."},
  {k: "Billing period", g: "money", auto: false, plain: "The monthly cycle of your data plan: it starts again on your billing day."},
  {k: "Throughput", g: "money", ci: ["throughput"], plain: "How much data actually flows through the connection each second: the speed in use, not the maximum possible."},
  // ---- connection quality
  {k: "Latency", g: "quality", ci: ["latency"], plain: "How long data takes to reach a server and come back, in milliseconds. Lower is better: under 50 ms feels instant, over 150 ms makes calls and games lag.", good: "under 50 ms"},
  {k: "Ping", g: "quality", ci: ["pings", "ping"], plain: "A tiny test message sent to a server and back. The time it takes is the latency."},
  {k: "Jitter", g: "quality", ci: ["jitter"], plain: "How much the latency jumps around from moment to moment. High jitter makes calls choppy even when the average is fine.", good: "under 30 ms"},
  {k: "Packet loss", g: "quality", ci: ["packet loss", "loss"], plain: "Data travels in small pieces called packets. Loss is the share that never arrives and has to be sent again: it causes freezes and stutters.", good: "0%"},
  {k: "Bufferbloat", g: "quality", ci: ["bufferbloat", "latency under load"], plain: "Extra lag while the line is busy: a big download or upload fills a waiting line in the router, and everything else (calls, games) waits behind it."},
  {k: "Wi-Fi hop", g: "quality", ci: ["Wi-Fi hop"], plain: "The short trip between this PC and the router over Wi-Fi. If it's slow, the problem is the Wi-Fi in your home, not the internet.", good: "under 10 ms"},
  {k: "Uptime", g: "quality", ci: ["uptime"], plain: "The share of time the internet was working. 99.9% means about 1.5 minutes without internet per day.", good: "99.9% or more"},
  {k: "Outage", g: "quality", auto: false, plain: "A period when the internet didn't work at all, while the router itself was still on."},
  {k: "Speed test", g: "quality", auto: false, plain: "Measures how fast data can be downloaded and uploaded right now. It uses real mobile data, up to the limit you choose."},
  {k: "DNS", g: "quality", full: "Domain Name System", cs: ["DNS"], plain: "The internet's phone book: it turns names like google.com into the number addresses computers use. Slow DNS makes every new website take longer to start.", good: "under 100 ms"},
  {k: "Reverse DNS", g: "quality", ci: ["reverse DNS"], plain: "The name your mobile operator gave to your public address."},
  {k: "HTTPS", g: "quality", cs: ["HTTPS"], plain: "The secure way web pages load. NetCheck loads a small HTTPS page as an extra check that the internet really works."},
  {k: "MTU", g: "quality", full: "Maximum Transmission Unit", cs: ["MTU"], plain: "The biggest piece of data the connection carries in one go. A wrong setting can make some websites hang."},
  {k: "TCP", g: "quality", full: "Transmission Control Protocol", cs: ["TCP"], plain: "The rules computers follow to send data reliably and resend what gets lost."},
  {k: "Public IP", g: "quality", ci: ["public IP", "public address"], plain: "The address the rest of the internet sees for your home. All your devices share it."},
  {k: "ISP", g: "quality", full: "Internet Service Provider", cs: ["ISP"], plain: "The company that sells you internet access. Here, your mobile operator."},
  {k: "AS number", g: "quality", full: "Autonomous System number", re: ["AS\\d{2,7}"], plain: "An ID number for your operator's network on the internet."},
  // ---- mobile network
  {k: "4G", g: "mobile", cs: ["4G"], plain: "The fourth generation of mobile networks, also called LTE."},
  {k: "5G", g: "mobile", cs: ["5G"], plain: "The fifth generation of mobile networks: faster, and quicker to respond than 4G."},
  {k: "LTE", g: "mobile", full: "Long Term Evolution", cs: ["LTE"], plain: "The technical name for 4G."},
  {k: "NR", g: "mobile", full: "New Radio", cs: ["NR"], plain: "The technical name for 5G."},
  {k: "NSA", g: "mobile", full: "Non-Standalone 5G", cs: ["5G NSA", "5G(NSA)", "NSA"], plain: "A kind of 5G that rides on a 4G connection. The router keeps a 4G link (the anchor) and adds a 5G leg for extra speed. That's why the router reports it as 4G."},
  {k: "4G anchor", g: "mobile", ci: ["4G anchor"], plain: "The 4G connection that carries the control signals. The 5G leg only works while the anchor is up."},
  {k: "5G leg", g: "mobile", ci: ["5G leg"], plain: "The 5G part of your connection, which adds speed on top of the 4G anchor."},
  {k: "5G paired", g: "mobile", ci: ["5G paired"], plain: "4G and 5G were working together at that time. This is the normal, faster state."},
  {k: "4G only", g: "mobile", ci: ["4G only"], plain: "The 5G leg wasn't connected, so only 4G was in use. Usually slower; it often happens when the 5G signal is weak."},
  {k: "EN-DC", g: "mobile", full: "E-UTRA New Radio Dual Connectivity", cs: ["EN-DC"], plain: "The technical name for 4G and 5G working together at the same time (“5G paired”)."},
  {k: "SINR", g: "mobile", full: "Signal to Interference plus Noise Ratio", cs: ["SINR"], plain: "How clearly the router hears the mobile tower over background noise. The most important signal number: higher is better. Below 0 dB the noise is louder than the signal, so data must be resent.", good: "13 dB or more (5 dB or more is usable)"},
  {k: "RSRP", g: "mobile", full: "Reference Signal Received Power", cs: ["RSRP"], plain: "How strong the tower's signal is where the router stands, like volume. It's always negative: closer to zero is stronger (−80 dBm is strong, −110 dBm is weak).", good: "−90 dBm or higher"},
  {k: "RSRQ", g: "mobile", full: "Reference Signal Received Quality", cs: ["RSRQ"], plain: "Signal quality, which drops when the cell is busy or noisy. Closer to zero is better: −10 dB is good, −20 dB is poor.", good: "−15 dB or higher"},
  {k: "dB", g: "mobile", full: "decibel", cs: ["dB"], plain: "A scale for comparing two levels. For SINR, a higher number means a cleaner signal."},
  {k: "dBm", g: "mobile", full: "decibel-milliwatts", cs: ["dBm"], plain: "A scale for signal strength. The values are negative: closer to zero is stronger (−55 is stronger than −80)."},
  {k: "CQI", g: "mobile", full: "Channel Quality Indicator", cs: ["CQI"], plain: "The router's own rating of the connection, from 0 to 15. The tower uses it to choose how fast to send. Higher is better.", good: "10 or more"},
  {k: "Modulation", g: "mobile", cs: ["QPSK", "16QAM", "64QAM", "256QAM"], ci: ["modulation"], plain: "How much data is packed into each radio signal. QPSK is slow but robust, used when the signal is poor. 64QAM and 256QAM are fast but need a clean signal."},
  {k: "Band", g: "mobile", re: ["B(?:1|3|7|8|20|28|32|38|40|41)", "n(?:1|3|7|8|20|28|40|41|77|78)"], plain: "Which slice of the radio spectrum is used. Low bands like B20 (800 MHz) reach far and through walls. Higher bands like n3 or n78 are faster but reach less far."},
  {k: "Cell", g: "mobile", ci: ["cell changes", "cell change", "handover", "cell"], plain: "The area served by one antenna of a mobile tower. A cell change (handover) means the router switched to another one, which can cause a short hiccup."},
  {k: "Tower", g: "mobile", ci: ["tower"], plain: "The mobile network antenna your router connects to."},
  {k: "Operator", g: "mobile", auto: false, plain: "Your mobile network company."},
  {k: "Placement mode", g: "mobile", ci: ["placement mode"], plain: "A live view of the signal while you move the router around, to find the spot with the best signal. Saved spots are ranked by SINR."},
  {k: "Carrier NAT", g: "mobile", full: "Network Address Translation", ci: ["carrier NAT"], cs: ["CGNAT", "NAT"], plain: "Your operator shares one public address among many customers. Your devices can reach the internet, but the internet can't reach them, so port forwarding doesn't work."},
  {k: "MIFI", g: "mobile", cs: ["MIFI"], plain: "A small router that connects to the internet over the mobile network."},
  // ---- home network
  {k: "Router", g: "home", auto: false, plain: "The box that connects your devices to each other and to the internet. Yours connects through the mobile network."},
  {k: "Gateway", g: "home", ci: ["gateway"], plain: "The router's address in your home network: devices send everything meant for the internet there."},
  {k: "Wi-Fi bands", g: "home", ci: ["2.4 GHz", "5 GHz"], plain: "Wi-Fi uses two radio bands. 2.4 GHz reaches further and through walls but is slower and more crowded. 5 GHz is faster but reaches less far."},
  {k: "Channel", g: "home", ci: ["channels", "channel"], plain: "A lane within a Wi-Fi band. Neighbours' networks on the same lane slow each other down."},
  {k: "SSID", g: "home", full: "Service Set Identifier", cs: ["SSID"], plain: "The name of a Wi-Fi network."},
  {k: "RSSI", g: "home", full: "Received Signal Strength Indicator", cs: ["RSSI"], plain: "Wi-Fi signal strength as a device hears it, in dBm: closer to zero is stronger."},
  {k: "Link rate", g: "home", ci: ["link rate", "link speed", "Wi-Fi rate"], plain: "The top speed of the Wi-Fi or cable link between a device and the router. It isn't your internet speed: the mobile link is usually slower."},
  {k: "DFS", g: "home", full: "Dynamic Frequency Selection", cs: ["DFS"], plain: "Some 5 GHz Wi-Fi channels are shared with weather and aviation radar, so the router must leave them when it detects radar."},
  {k: "LAN", g: "home", full: "Local Area Network", cs: ["LAN"], plain: "Your home network: everything behind the router."},
  {k: "WAN", g: "home", full: "Wide Area Network", cs: ["WAN"], plain: "The router's connection to the internet. Here, that's the mobile network."},
  {k: "IP address", g: "home", full: "Internet Protocol address", ci: ["IP address"], cs: ["IPs", "IP"], plain: "A device's address on a network, like a house number. Inside your home they look like 192.168.1.x."},
  {k: "MAC address", g: "home", full: "Media Access Control address", cs: ["MAC"], plain: "A device's hardware ID on the network, like a serial number. Its first half usually tells who made the device."},
  {k: "Private MAC", g: "home", ci: ["private (randomized) MAC", "private MAC", "randomized MAC"], plain: "Phones and laptops invent a different MAC address for each Wi-Fi network, for privacy. Then the maker can't be looked up."},
  {k: "Subnet", g: "home", ci: ["subnet"], re: ["\\d{1,3}\\.\\d{1,3}\\.\\d{1,3}\\.\\d{1,3}/\\d{1,2}"], plain: "The range of addresses your home network uses. 192.168.1.0/24 means 192.168.1.0 up to 192.168.1.255."},
  {k: "Port", g: "home", ci: ["open ports", "ports", "port"], plain: "A numbered door on a device for one kind of service, for example 554 for camera video. Which doors are open helps guess what a device is."},
  {k: "Port forwarding", g: "home", ci: ["port forwarding"], plain: "Letting the internet reach a device at home, for example a game server or a camera. It doesn't work when the operator shares addresses (carrier NAT)."},
  {k: "DHCP lease", g: "home", full: "Dynamic Host Configuration Protocol", cs: ["DHCP"], plain: "The router hands out addresses automatically. A lease is how long a device may keep its address."},
  {k: "ARP", g: "home", full: "Address Resolution Protocol", cs: ["ARP"], plain: "How devices on the home network find each other. NetCheck uses it to discover devices."},
  {k: "mDNS / NetBIOS", g: "home", cs: ["mDNS", "NetBIOS"], plain: "Ways devices announce their own names on the home network, which NetCheck uses to name them."},
  {k: "Firewall", g: "home", ci: ["firewall"], plain: "A guard that decides which connections may come in or go out of a device."},
  {k: "PIN", g: "home", cs: ["PIN"], plain: "A 6-digit code a phone must enter before it can see NetCheck."},
  {k: "Connection table", g: "home", ci: ["connection table", "connection-table"], plain: "The router's list of every connection each device has open to the internet. NetCheck reads it to see who uses how much data."},
  {k: "Hardware accelerator", g: "home", ci: ["hardware accelerator"], plain: "A shortcut inside the router that moves traffic quickly but skips its counters, so some data can't be matched to a device."},
  {k: "OpenWrt", g: "home", cs: ["OpenWrt"], plain: "The software (operating system) that runs on your router."},
  // ---- windows and settings
  {k: "UAC", g: "windows", full: "User Account Control", cs: ["UAC"], ci: ["admin prompt", "admin permission"], plain: "Windows' “Do you want to allow this app to make changes?” window. NetCheck only changes system settings after you approve it there."},
  {k: "Metered connection", g: "windows", ci: ["metered connection", "metered"], plain: "A Windows setting saying the connection costs money per GB, so apps download less in the background."},
  {k: "Delivery Optimization", g: "windows", ci: ["Delivery Optimization"], plain: "The Windows service that downloads updates. It can be limited so updates don't take over the line."},
  {k: "QoS", g: "windows", full: "Quality of Service", cs: ["QoS"], plain: "Rules that limit or prioritise some traffic, so for example one PC's upload can't fill the whole line."},
  {k: "Auto-tuning / RSS", g: "windows", full: "RSS: Receive Side Scaling", cs: ["RSS"], ci: ["auto-tuning"], plain: "Windows network settings. Auto-tuning adapts how much data Windows accepts at once; RSS spreads network work over several processor cores."},
  {k: "Scheduled task", g: "windows", ci: ["scheduled task"], plain: "A Windows feature that starts programs automatically. Here it starts NetCheck when you log in."},
  // ---- statistics and AI
  {k: "Median", g: "stats", ci: ["median"], plain: "The middle value: half the measurements are lower and half are higher. A few huge spikes don't distort it the way they distort an average."},
  {k: "Percentile", g: "stats", re: ["\\d{2}th(?:-percentile| percentile| pct)"], ci: ["percentile"], plain: "The 90th percentile is the value that 9 out of 10 measurements stay under. It shows the “bad moments” without being thrown off by the single worst one."},
  {k: "80% range", g: "stats", ci: ["80% range"], plain: "How sure the forecast is: the real value should land inside this band 8 times out of 10."},
  {k: "Forecast", g: "stats", auto: false, plain: "A prediction of the coming hours, based on your past patterns."},
  {k: "ML", g: "stats", full: "machine learning", cs: ["ML"], ci: ["machine learning"], plain: "Software that learns patterns from your data instead of following fixed rules."},
  {k: "Anomaly", g: "stats", ci: ["anomalies", "anomalous", "anomaly"], plain: "Something unusual compared with your normal pattern."},
  {k: "Baseline", g: "stats", ci: ["baseline"], plain: "The usual or starting value that changes are compared with."},
  {k: "SHAP", g: "stats", full: "SHapley Additive exPlanations", cs: ["SHAP"], plain: "A method that shows how much each input pushed a model's answer up or down, so you can see why it said what it said."},
  {k: "TreeExplainer", g: "stats", cs: ["TreeExplainer"], plain: "The part of SHAP that explains tree-based models exactly, without estimating."},
  {k: "IsolationForest", g: "stats", cs: ["IsolationForest"], plain: "An anomaly detector: it flags moments that are easy to tell apart from your usual ones."},
  {k: "KMeans", g: "stats", cs: ["KMeans"], ci: ["clustering"], plain: "A method that sorts devices into groups that behave alike (when and how much they use the internet)."},
  {k: "Gradient boosting", g: "stats", ci: ["gradient boosting", "gradient-boosting"], plain: "A prediction method that adds up many small decision trees, each one correcting the mistakes of the ones before."},
  {k: "Regression", g: "stats", cs: ["Huber"], ci: ["regression"], plain: "Fitting a line through data points to measure a relationship. Huber's version isn't thrown off by rare extreme points."},
  {k: "Quantile", g: "stats", ci: ["quantile"], plain: "Like a percentile: a quantile of 90% is the value 9 out of 10 measurements stay under."},
  {k: "z-score", g: "stats", ci: ["z-score", "robust z"], plain: "How unusual a value is: how many normal-sized swings it sits away from typical. 4 or more is very unusual."},
  {k: "MAD", g: "stats", full: "Median Absolute Deviation", cs: ["MAD"], plain: "The typical distance of the measurements from their median: a robust measure of normal ups and downs."},
  {k: "R²", g: "stats", full: "R squared", cs: ["R²"], plain: "How well a fitted line matches the data, from 0 (not at all) to 1 (perfectly)."},
  {k: "Training data", g: "stats", ci: ["training data"], plain: "The past measurements a model learned from."},
  {k: "Fallback", g: "stats", ci: ["fallback"], plain: "The model doesn't have enough history yet, so a simpler method is used until it does."},
  {k: "Accuracy", g: "stats", auto: false, plain: "How close a model's predictions came to what really happened, checked on data it didn't learn from."},
];
T.forEach(e => { e.id = e.k.toLowerCase().replace(/[^a-z0-9²]+/g, "-"); });

// ---------------------------------------------------------------- matching
const rx = s => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
function matcher(flag) {  // one regex with one capture group per alternative, longest words first
  const alts = [];
  for (const e of T) {
    if (e.auto === false) continue;
    for (const w of (flag === "cs" ? e.cs : e.ci) || []) alts.push({src: rx(w), len: w.length, e});
    if (flag === "cs") for (const r of e.re || []) alts.push({src: r, len: 0, e});
  }
  alts.sort((a, b) => b.len - a.len);
  return {re: new RegExp(alts.map(a => `(?<![\\w])(${a.src})(?![\\w])`).join("|"), flag === "cs" ? "g" : "gi"), alts};
}
const M = [matcher("cs"), matcher("ci")];

const tipFor = (e, word) => `<b>${esc(word)}</b>${e.full && e.full.toLowerCase() !== word.toLowerCase() ? ` · ${esc(e.full)}` : ""}<br>${esc(e.plain)}` +
  (e.good ? `<br><span style="opacity:.8">Good: ${esc(e.good)}</span>` : "");
// not inside: form controls, links and buttons (a tap must still work), code, other tooltips, things that explain themselves
const SKIP = "script,style,svg,input,textarea,select,option,button,a,label,code,abbr,h1,.tip,.xinfo,.xtag,.nb,.modnav,.mod-title,[data-tip],[data-noterm]";
const SCOPE = ".why-body,.panel,.tile,.banner,.card,header,section";

function annotate(root) {
  const nodes = [], w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
    acceptNode: n => n.nodeValue.trim().length < 2 || n.parentElement?.closest(SKIP) ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT});
  while (w.nextNode()) nodes.push(w.currentNode);
  for (const node of nodes) {
    const text = node.nodeValue, hits = [];
    for (const {re, alts} of M) {
      re.lastIndex = 0;
      for (let m; (m = re.exec(text));) {
        const i = m.findIndex((g, j) => j > 0 && g !== undefined);
        hits.push({at: m.index, end: m.index + m[0].length, e: alts[i - 1].e});
      }
    }
    if (!hits.length) continue;
    hits.sort((a, b) => a.at - b.at || b.end - a.end);
    const scope = node.parentElement.closest(SCOPE) || document.body, frag = document.createDocumentFragment();
    let pos = 0, changed = false;
    const here = new Set();  // explained in this text node (not in the page yet, so querySelector can't see them)
    for (const h of hits) {  // skip overlaps, and words already explained in this card or panel
      if (h.at < pos || here.has(h.e.id) || scope.querySelector(`abbr.term[data-term="${h.e.id}"]`)) continue;
      const word = text.slice(h.at, h.end), a = document.createElement("abbr");
      a.className = "term"; a.dataset.term = h.e.id; a.tabIndex = 0; a.textContent = word;
      a.dataset.tip = tipFor(h.e, word);
      a.setAttribute("aria-label", `${word}: ${h.e.full ? h.e.full + ". " : ""}${h.e.plain}`);
      frag.append(text.slice(pos, h.at), a); pos = h.end; changed = true; here.add(h.e.id);
    }
    if (!changed) continue;
    frag.append(text.slice(pos));
    // in a flex or grid box every new piece would become its own spaced-out item: keep them in one span
    if (/flex|grid/.test(getComputedStyle(node.parentElement).display)) {
      const s = document.createElement("span"); s.appendChild(frag); node.replaceWith(s);
    } else node.replaceWith(frag);
  }
}

// coloured dots say what their colour means
const DOT = {good: "Green: good, working normally", warning: "Amber: works, but could be better or is unstable",
  serious: "Orange: a problem worth fixing", critical: "Red: a serious problem, or not working"};
function dots(root) {
  root.querySelectorAll(".dot:not([data-tip])").forEach(d => {
    if (d.parentElement.closest("[data-tip],[data-noterm]")) return;
    const lvl = Object.keys(DOT).find(k => d.classList.contains(k));
    d.dataset.tip = lvl ? DOT[lvl] : "Grey: information only, no rating"; d.dataset.xdot = "1";
  });
}

// ---------------------------------------------------------------- on/off (Help page), observing re-renders
const KEY = "netcheck.explainWords";
let on = true;
try { on = localStorage.getItem(KEY) !== "0"; } catch {}
const dash = !!document.querySelector(".module");
const roots = () => dash ? [document.querySelector("header"), document.querySelector(".module:not([hidden])")].filter(Boolean) : [document.body];
const watched = dash ? [document.querySelector("header"), document.querySelector("main")].filter(Boolean) : [document.body];
let pending = null;
const mo = new MutationObserver(() => { if (!pending) pending = setTimeout(run, 120); });
const watch = () => watched.forEach(r => mo.observe(r, {childList: true, subtree: true, characterData: true}));
function run() {
  pending = null;
  mo.disconnect();  // our own changes mustn't trigger another pass
  try { if (on) for (const r of roots()) { annotate(r); dots(r); } } finally { watch(); }
}
function unwrapAll() {
  mo.disconnect();
  document.querySelectorAll("abbr.term").forEach(a => { const p = a.parentNode; a.replaceWith(a.textContent); p.normalize(); });
  document.querySelectorAll("[data-xdot]").forEach(d => { delete d.dataset.tip; delete d.dataset.xdot; });
  watch();
}
// ---------------------------------------------------------------- tooltip: a tooltip for pages without one (the phone page),
// and taps: a tapped word or dot keeps its explanation open (pinned) until the next tap elsewhere or a scroll,
// even when the card re-renders underneath (the phone page refreshes every 5 s, the Overview every 3 s)
if (!document.getElementById("tip")) {
  const t = document.createElement("div");
  t.id = "tip"; t.className = "tip"; document.body.appendChild(t);
  document.addEventListener("focusin", e => { const el = e.target.closest?.("[data-tip]"); if (el) showFor(el); });
  document.addEventListener("focusout", () => { if (!t.dataset.pinned) t.style.display = "none"; });
}
const tipEl = () => document.getElementById("tip");
function showFor(el) {
  const tip = tipEl(), r = el.getBoundingClientRect();
  tip.innerHTML = el.dataset.tip; tip.style.display = "block";
  tip.style.left = Math.max(8, Math.min(r.left, innerWidth - tip.offsetWidth - 8)) + "px";
  tip.style.top = (r.bottom + 6 + tip.offsetHeight > innerHeight ? Math.max(8, r.top - tip.offsetHeight - 6) : r.bottom + 6) + "px";
}
document.addEventListener("click", e => {
  const el = e.target.closest?.("abbr.term, .dot[data-xdot]"), tip = tipEl();
  if (el) { e.stopPropagation(); showFor(el); tip.dataset.pinned = "1"; return; }  // don't also open the card or row around it
  if (tip?.dataset.pinned) { delete tip.dataset.pinned; tip.style.display = "none"; }
}, true);
const css = document.createElement("style");
css.textContent = `abbr.term { text-decoration: underline dotted; text-decoration-thickness: 1px; text-underline-offset: 3px; cursor: help; border-radius: 2px; }
abbr.term:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }
.tip { position: fixed; pointer-events: none; background: var(--surface); color: var(--text); border: 1px solid var(--line); border-radius: 6px;
  padding: 6px 9px; font-size: 12px; line-height: 1.45; box-shadow: 0 4px 14px rgba(0,0,0,.15); display: none; z-index: 20;
  white-space: normal; max-width: min(340px, calc(100vw - 16px)); }`;
document.head.appendChild(css);

// ---------------------------------------------------------------- the Help page
const GUIDE = [
  ["Overview", "Start here. Each card is one part of your connection. Green means fine; amber or red means have a look. Click a card to open its page."],
  ["Connection", "Tests your internet right now (“Run check”) and shows the router. The speed test uses real mobile data."],
  ["Mobile signal", "How well the router hears the mobile tower. If the grades say poor, use Placement mode and move the router to a better spot."],
  ["Devices", "Everything connected to your Wi-Fi, and how much data each one uses."],
  ["Reliability", "When the internet failed and for how long. You can export it for your provider."],
  ["Insights", "Predictions and patterns: how much data you'll use, when the connection is best, and what causes lag."],
  ["Optimize", "Finds settings that slow you down and fixes them with one click. Every change can be undone."],
  ["Settings", "Start NetCheck with Windows, see it on your phone, and choose which alerts you get."],
];
const sw = c => `<i style="display:inline-block;width:12px;height:12px;border-radius:2px;background:${c};vertical-align:-1px"></i>`;
const line = (style) => `<svg width="34" height="12" style="vertical-align:-1px"><line x1="1" x2="33" y1="6" y2="6" ${style}/></svg>`;
const SIGNS = [
  ["Colours", [
    [`<span class="dot good" style="display:inline-block"></span>`, "Green: good, working normally."],
    [`<span class="dot warning" style="display:inline-block"></span>`, "Amber: works, but could be better or is unstable."],
    [`<span class="dot serious" style="display:inline-block"></span>`, "Orange: a problem worth fixing."],
    [`<span class="dot critical" style="display:inline-block"></span>`, "Red: a serious problem, or not working at all."],
    [`<span class="dot" style="display:inline-block"></span>`, "Grey: information only, no rating."],
    [`<span class="g-excellent">excellent</span> · <span class="g-good">good</span> · <span class="g-fair">fair</span> · <span class="g-poor">poor</span>`, "Signal grades, from best to worst. Point at a grade to see its range."],
  ]],
  ["Arrows and units", [
    ["↓ ↑", "↓ download (data coming in) and ↑ upload (data going out)."],
    ["MB · GB", "Amounts of data (how much)."],
    ["Mb/s · kb/s", "Speed (how much per second). 8 Mb/s moves 1 MB each second."],
    ["ms", "Delay, in thousandths of a second. Lower is better."],
  ]],
  ["Sidebar badges", [
    [`<span class="nb warning dot-only" style="display:inline-block"></span>`, "A dot next to a page: something there needs a look (amber) or is wrong (red)."],
    [`<span class="nb" style="display:inline-block">6</span>`, "A number: how many (devices online, or things to improve on Optimize)."],
    [`<span class="nb critical" style="display:inline-block">down</span>`, "The internet is down right now."],
    [`<span class="nb accent" style="display:inline-block">live</span>`, "Placement mode is running."],
  ]],
  ["Tags", [
    [`<span class="tag">you</span>`, "This PC, the one running NetCheck."],
    [`<span class="tag">offline</span>`, "Not connected right now; seen earlier."],
    [`<span class="tag">5G</span><span class="tag" style="background:color-mix(in srgb, var(--warning) 25%, var(--surface-2))">4G only</span>`, "The mobile link at that time: 5G paired, or 4G only (usually slower)."],
    [`<span class="tag">auto</span>`, "A scheduled speed test, not one you started."],
    [`<span class="tag">now</span>`, "Still happening."],
    [`<span class="xtag">SHAP</span>`, "Explained with SHAP: the numbers show how much each factor pushed the result."],
  ]],
  ["Charts", [
    [sw("var(--down)"), "Blue: download, or measured values."],
    [sw("var(--up)"), "Orange: upload."],
    [line('stroke="var(--down)" stroke-width="2" stroke-dasharray="5 4"'), "Dashed line: a forecast, or the “bad moments” line (90th percentile)."],
    [sw("color-mix(in srgb, var(--down) 25%, transparent)"), "Shaded band: the forecast's range. The real value should land inside it 8 times out of 10."],
    [`<svg width="14" height="12" style="vertical-align:-1px"><path d="M2,1 h10 l-5,7z" fill="var(--critical)"/></svg>`, "Red triangle with a line: an incident (lag spike, packet loss or outage) found by the anomaly detector."],
    [line('stroke="var(--text-2)" stroke-dasharray="2 3"'), "Dotted line marked “now”: left of it is measured, right of it is forecast."],
    [sw("color-mix(in srgb, var(--warning) 35%, transparent)"), "Amber shading on the signal chart: times on 4G only."],
    [line('stroke="var(--critical)" stroke-width="1.5" stroke-dasharray="6 4"'), "Red dashed line: a limit, like 0 dB on the signal chart (below it the signal is poor)."],
    [`<i style="display:inline-block;width:18px;height:12px;border-radius:2px;background:repeating-linear-gradient(45deg, var(--surface-2) 0 3px, transparent 3px 6px);outline:1px solid var(--line)"></i>`, "Hatched square on the heatmap: NetCheck wasn't running, so there's no data."],
  ]],
  ["Explanations", [
    [`<abbr class="term">SINR</abbr>`, "Dotted underline: point at it, tap it or tab to it for a plain explanation."],
    [`<span class="xinfo">i</span>`, "How a number is measured or calculated."],
    [`<span style="color:var(--accent);font-size:12px">▸ Why …?</span>`, "Opens the reasons behind a verdict, a flag or a forecast."],
    [`${sw("var(--up)")} ${sw("var(--down)")}`, "In “Why this forecast?”: orange raises the forecast, blue lowers it."],
    [`${sw("var(--critical)")} ${sw("var(--good)")}`, "In “What's behind your lag”: red adds delay, green removes it."],
  ]],
  ["Statuses", [
    ["Good · Can improve · Problem · Info", "How Optimize rates each check."],
    ["Active · Fallback · Learning", "Model status: working; using a simpler method until it has enough history; still collecting data."],
  ]],
];

function renderHelp() {
  const g = document.getElementById("helpGuide"); if (!g) return;
  g.innerHTML = `<ol class="hguide">${GUIDE.map(([p, t]) => `<li><a href="#${p.toLowerCase().replace(" signal", "")}">${esc(p)}</a><span>${esc(t)}</span></li>`).join("")}</ol>
    <p class="sub" style="margin:10px 0 0">Anywhere in NetCheck, words with a dotted underline explain themselves when you point at them or tap them, and an “i” says how a number is measured.</p>`;
  document.getElementById("helpSigns").innerHTML = `<div class="hsigns">${SIGNS.map(([h, rows]) => `<div><h3>${esc(h)}</h3><table><tbody>${rows.map(([s, t]) =>
    `<tr><td class="hs">${s}</td><td>${esc(t)}</td></tr>`).join("")}</tbody></table></div>`).join("")}</div>`;
  const q = document.getElementById("helpSearch"), box = document.getElementById("helpTerms"), toggle = document.getElementById("helpUnderline");
  const draw = () => {
    const s = (q.value || "").trim().toLowerCase();
    const hit = e => !s || [e.k, e.full, e.plain, ...(e.cs || []), ...(e.ci || [])].some(x => x && x.toLowerCase().includes(s));
    const parts = Object.entries(G).map(([gid, gname]) => {
      const items = T.filter(e => e.g === gid && hit(e));
      return items.length ? `<h3>${esc(gname)}</h3><div class="hterms">${items.map(e => `<div class="hterm"><div><b>${esc(e.k)}</b>${e.full ? ` <span class="sub">${esc(e.full)}</span>` : ""}</div>
        <div>${esc(e.plain)}</div>${e.good ? `<div class="sub">Good: ${esc(e.good)}</div>` : ""}</div>`).join("")}</div>` : "";
    }).join("");
    box.innerHTML = parts || `<p class="sub">Nothing matches “${esc(q.value)}”.</p>`;
  };
  q.oninput = draw; draw();
  toggle.checked = on;
  toggle.onchange = () => { on = toggle.checked; try { localStorage.setItem(KEY, on ? "1" : "0"); } catch {} on ? run() : unwrapAll(); };
}

window.NCGlossary = {terms: T, run};
renderHelp();
// a tooltip must not outlive the word it belongs to: hide it on page switch and on scroll
const hideTip = () => { const t = tipEl(); if (t) { t.style.display = "none"; delete t.dataset.pinned; } };
addEventListener("nc:show", () => { hideTip(); run(); });
addEventListener("scroll", hideTip, {passive: true});
watch(); run();
})();
