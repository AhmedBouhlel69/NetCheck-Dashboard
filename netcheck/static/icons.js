// Local brand and device tiles shared by Home, Traffic, Devices and search.
(() => {
const brands = window.NC_BRAND_ICONS || {};
const domains = window.NC_BRAND_DOMAINS || {};
const esc = s => String(s).replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));

// A live top row may have a custom name in place of the device's hostname.
// Reuse the existing Devices snapshot, without a separate request for each tile.
function withIdentity(row) {
  if (!row?.mac || row.hostname || row.names) return row;
  const device = window.NC?.data?.devices?.devices?.find(d => d.mac === row.mac);
  return device ? {...device, ...row} : row;
}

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
  doorbell: '<rect x="6" y="2" width="12" height="20" rx="5"/><circle cx="12" cy="8" r="2.6"/><circle cx="12" cy="16" r="1.4"/>',
  cctv: '<path d="m3 6 16-3 2 9-16 3zM5 15l-.5 2.5M10 14l1 5h7M18 17v4M17 4l1.7 8.4"/>',
  nas: '<rect x="3" y="3" width="18" height="18" rx="3"/><path d="M7.5 7v7M12 7v7M16.5 7v7M7.5 17.5h.01M12 17.5h.01M16.5 17.5h.01"/>',
  switch: '<rect x="2" y="7" width="20" height="10" rx="2"/><path d="M5 11h2v2H5zM11 11h2v2h-2zM17 11h2v2h-2z"/>',
  mesh: '<rect x="6" y="9" width="12" height="12" rx="3"/><path d="M6 4.5a10 10 0 0 1 12 0M9 6.5a6 6 0 0 1 6 0M11 17h2"/>',
  extender: '<rect x="6" y="8" width="12" height="13" rx="2"/><path d="M3 3v11h3M21 3v11h-3M9 12a5 5 0 0 1 6 0M12 16h.01"/>',
  headset: '<path d="M3 14v-3a9 9 0 0 1 18 0v3M21 15v1a5 5 0 0 1-5 5h-4"/><rect x="3" y="11" width="4" height="7" rx="2"/><rect x="17" y="11" width="4" height="7" rx="2"/>',
  vr: '<path d="M6 6h12q3 0 3.4 3l.6 6q0 3-3 3h-3l-3-3h-2l-3 3H5q-3 0-3-3l.6-6Q3 6 6 6Z"/><circle cx="7" cy="11" r="1.5"/><circle cx="17" cy="11" r="1.5"/>',
  soundbar: '<rect x="2" y="9" width="20" height="6" rx="2"/><path d="M6 12h.01M10 12h4M18 12h.01"/>',
  lock: '<rect x="5" y="10" width="14" height="11" rx="2"/><path d="M8 10V7a4 4 0 0 1 8 0v3M12 14v3"/>',
  sensor: '<circle cx="12" cy="12" r="2"/><path d="M7 7a7 7 0 0 0 0 10m10-10a7 7 0 0 1 0 10M4 4a11 11 0 0 0 0 16M20 4a11 11 0 0 1 0 16"/>',
  fan: '<circle cx="12" cy="12" r="2"/><path d="M10 11c-6-10 8-13 4-2l-1 1m1 0c11-5 11 9 2 5l-2-2m-1 1c5 10-9 11-5 2l2-3m0 0c-10 6-11-8-2-5l2 2"/>',
  aircon: '<rect x="2" y="4" width="20" height="10" rx="2"/><path d="M5 11h14M7 17l-1 3m6-3v4m5-4 1 3"/>',
  projector: '<rect x="2" y="6" width="20" height="12" rx="2"/><circle cx="15.5" cy="12" r="3.5"/><path d="M5 11h3M5 14h3M6 18v2M18 18v2"/>',
  handheld: '<rect x="2" y="5" width="20" height="14" rx="4"/><path d="M7 5v14M17 5v14M4.5 9h.01m15 6h.01"/>',
  printer3d: '<rect x="4" y="3" width="16" height="18" rx="1"/><path d="M4 7h16M10 7v3l2 2 2-2V7M8 18h8M10 15h4"/>',
  fridge: '<rect x="6" y="2" width="12" height="20" rx="2"/><path d="M6 10h12M9 6v1M9 13v2"/>',
  drone: '<circle cx="6" cy="6" r="3.5"/><circle cx="18" cy="6" r="3.5"/><circle cx="6" cy="18" r="3.5"/><circle cx="18" cy="18" r="3.5"/><path d="M6 6l12 12M6 18 18 6"/>',
  hub: '<rect x="8" y="8" width="8" height="8" rx="2"/><path d="M12 8V3M12 16v5M8 12H3M16 12h5M10 3h4M10 21h4M3 10v4M21 10v4"/>',
  unknown: '<circle cx="12" cy="12" r="9"/><path d="M9.5 9.6a2.6 2.6 0 1 1 3.6 2.4c-.7.3-1.1.9-1.1 1.6v.4M12 17.3v.2"/>',
};
const DEV_KIND = {"This PC": "laptop", "Computer": "laptop", "Computer (Windows)": "laptop", "Mac": "laptop", "Linux / server": "server",
  "iPhone": "phone", "iPhone / iPad": "phone", "Phone / tablet": "phone", "Android device": "phone", "Apple device": "phone",
  "Phone / laptop (private MAC)": "phone", "iPad": "tablet", "Smartwatch": "watch", "TV / media": "tv", "TV / Chromecast": "tv",
  "Printer": "printer", "Camera": "camera", "Smart-home / IoT": "bulb", "Game console": "game", "Amazon device": "speaker",
  "Router": "router", "Network gear": "router"};
// Refine generic types using product names first, then the maker.
const DEV_GENERIC = new Set(["Unknown", "Computer", "Computer (Windows)", "Mac", "Phone / tablet", "Phone / laptop (private MAC)",
  "Smart-home / IoT", "TV / media", "TV / Chromecast", "Game console", "Amazon device", "Apple device", "Android device", "Network gear",
  "Linux / server", "This PC"]);
const DEV_NAME_RULES = [
  [/\b(?:door ?bell|video door)\b/, "doorbell"],
  [/\b(?:cctv|nvr|dvr|hikvision|dahua|reolink|ezviz|imou|tapo c\d+|wyzecam|ip camera|blink cam)\b/, "cctv"],
  [/\b(?:synology|qnap|diskstation|nas|truenas|unraid|openmediavault)\b/, "nas"],
  [/\b(?:network switch|ethernet switch|poe switch|unifi switch|switch \d+ port)\b/, "switch"],
  [/\b(?:mesh|deco|orbi|access point|unifi ap|eero|nest wifi)\b/, "mesh"],
  [/\b(?:extender|repeater|range extender)\b/, "extender"],
  [/\b(?:router|gateway|openwrt|pfsense|opnsense|mikrotik|fritz ?box|tplinkwifi|archer|keenetic|linksys|netgear|miwifi)\b/, "router"],
  [/\b(?:oculus|quest [23]|vr headset|vive)\b/, "vr"],
  [/\b(?:headphones|headset|earbuds|airpods|earphones)\b/, "headset"],
  [/\bsound ?bar\b/, "soundbar"],
  [/\b(?:door ?lock|smart ?lock|deadbolt)\b/, "lock"],
  [/\b(?:sensor|detector|motion|thermometer|smoke alarm)\b/, "sensor"],
  [/\b(?:fan|air purifier)\b/, "fan"],
  [/\b(?:air ?con|air conditioner|hvac|heat pump)\b/, "aircon"],
  [/\bprojector\b/, "projector"],
  [/\b(?:steam ?deck|nintendo switch|rog ally|legion go)\b/, "handheld"],
  [/\b(?:bambu ?lab|creality|ender 3|3d printer|prusa)\b/, "printer3d"],
  [/\b(?:fridge|refrigerator)\b/, "fridge"],
  [/\b(?:drone|dji)\b/, "drone"],
  [/\b(?:home ?assistant|hassio|homebridge|smartthings|hue bridge|zigbee|smart hub|hubitat)\b/, "hub"],
  [/\b(?:bulb|lamp|lightstrip|lights?|led strip)\b/, "bulb"],
  [/\b(?:plug|smart ?plug|socket|tapo p\d+|kasa|shelly)\b/, "plug"],
  [/\b(?:macbook|thinkpad|ideapad|vivobook|zenbook|laptop|notebook|chromebook|elitebook|probook)\b/, "laptop"],
  [/\b(?:ipad|tablet|galaxy tab|fire hd|surface pro)\b/, "tablet"],
  [/\b(?:android tv|smart tv|bravia|webos|tizen)\b/, "tv"],
  [/watch|fitbit|garmin/, "watch"],
  [/\b(?:iphone\d*|android|galaxy [sazm]\d+|pixel\d*|redmi|oneplus|poco|realme|infinix|tecno|oppo|vivo|xperia)\b/, "phone"],
  [/\b(?:server|proxmox|homelab|ubuntu|linux|debian)\b/, "server"],
  [/xbox|playstation|\bps[345]\b|nintendo|steam deck|\bgame ?console\b/, "console"],
  [/roku|apple ?tv|fire ?tv|firestick|chromecast|nvidia shield|google tv|\bstreamer\b/, "streamer"],
  [/nest (mini|hub)|google home|homepod|\becho\b|alexa|sonos|soundbar|\bspeaker\b/, "speaker"],
  [/thermostat|ecobee|\btado\b|\bhive\b/, "thermostat"],
  [/raspberry|\bpi\b|arduino|esp32|esp8266|pi ?hole|jetson/, "board"],
  [/kindle|kobo|e ?reader/, "reader"],
  [/\btesla\b|\bcar\b|vehicle|\bbmw\b|toyota|volkswagen|\bford\b/, "car"],
  [/roomba|roborock|dreame|vacuum|\brobot\b/, "robot"],
  [/washer|washing|dryer|fridge|refrigerator|dishwasher|\boven\b|family ?hub|lg thinq|appliance/, "appliance"],
  [/yealink|grandstream|fanvil|polycom|\bvoip\b|desk ?phone/, "voip"],
  [/\bphone\b/, "phone"],
  [/imac|mac ?mini|mac ?pro|desktop|\btower\b|\bpc\b/, "desktop"],
  [/doorbell|\bring\b|camera|\bcam\b|\bipc\b/, "camera"],
  [/printer|epson|brother|laserjet|deskjet|officejet/, "printer"],
  [/\btv\b|television|bravia|smart ?tv|webos|tizen/, "tv"],
];
const DEV_VENDOR_RULES = [
  [/hikvision|dahua|reolink|ezviz|imou|wyze/, "cctv"], [/canon|epson|brother|xerox|kyocera/, "printer"],
  [/tp ?link|netgear|mikrotik|ubiquiti|cisco|linksys|d link|zte|tenda/, "router"],
  [/roku/, "streamer"], [/sonos/, "speaker"], [/nintendo|sony interactive/, "console"], [/tesla/, "car"],
  [/raspberry/, "board"], [/synology|qnap/, "nas"], [/ecobee/, "thermostat"], [/kobo|amazon kindle/, "reader"],
];
// live_tops may display the type in place of a missing name. Don't treat
// "Phone / laptop (private MAC)" as evidence that this is a laptop.
const normalize = text => String(text || "").toLowerCase().replace(/[-_.!]+/g, " ").trim();
const devNames = d => normalize([d?.custom_name, d?.name !== d?.type && d?.name, d?.hostname,
  ...Object.values(d?.names || {})].filter(Boolean).join(" "));
function devKind(d) {
  if (typeof d === "string") return Object.hasOwn(DEV_KIND, d) ? DEV_KIND[d] : "unknown";
  const type = d?.type || "", fallback = Object.hasOwn(DEV_KIND, type) ? DEV_KIND[type] : "unknown";
  const kind = matchRule(DEV_NAME_RULES, devNames(d)) || matchRule(DEV_VENDOR_RULES, normalize(d?.vendor));
  if (type === "Camera" && (kind === "doorbell" || kind === "cctv")) return kind;
  if (type === "Printer" && kind === "printer3d") return kind;
  return (!type || DEV_GENERIC.has(type)) && kind ? kind : fallback;
}
function deviceIcon(d) {
  return `<svg viewBox="0 0 24 24" aria-hidden="true">${DEV_PATHS[devKind(d)] || DEV_PATHS.unknown}</svg>`;
}

// Match products before broad families. Boundaries avoid names like “spring”
// being mistaken for Ring, or “desktop” being mistaken for a smart speaker.
const product = [
  [/\b(?:ps5|playstation ?5)\b/, "playstation5"], [/\b(?:ps4|playstation ?4)\b/, "playstation4"],
  [/\b(?:ps3|playstation ?3)\b/, "playstation3"], [/\bplaystation\b/, "playstation"],
  [/\bxbox/, "xbox"], [/\bnintendo\b/, "nintendo-switch"], [/\bsteam ?deck/, "steamdeck"],
  [/\b(?:oculus|meta quest|quest [23])\b/, "oculus"],
  [/\bapple ?tv/, "appletv"], [/\b(?:iphone|ipad|macbook|imac|mac ?mini|mac ?pro|airpods|homepod|apple)\b|\b(?:iphone|ipad|macbook)\d/, "apple"],
  [/\bchromecast|google cast/, "googlecast"], [/\bgoogle ?tv\b/, "googletv"],
  [/\b(?:google home|nest (?:mini|audio|hub|wifi)|google nest)\b/, "googlehome"],
  [/\b(?:pixel(?:book)?\d*|google|nest)\b/, "google"], [/\bchromebook\b/, "googlechrome"],
  [/\bsmartthings/, "smartthings"], [/\b(?:samsung|galaxy|s2[0-9])\b|\bsm [agmnfstx]\d{3}/, "samsung"],
  [/\b(?:xiaomi|redmi|poco|miui|mi (?:box|tv|stick|band|phone)|miwifi)\b/, "xiaomi"],
  [/\b(?:one ?plus|oneplus\d+)\b/, "oneplus"], [/\b(?:motorola|moto [egxz]\d*)\b/, "motorola"],
  [/\bthinkpad\b/, "thinkpad"], [/\b(?:thinkbook|ideapad|lenovo|yoga slim|legion)\b/, "lenovo"],
  [/\brog (?:ally|phone|strix|zephyrus)\b/, "republicofgamers"], [/\b(?:zenbook|vivobook|asustek|asus)\b/, "asus"],
  [/\balienware\b/, "alienware"], [/\b(?:dell|latitude|optiplex|inspiron|xps)\b/, "dell"],
  [/\b(?:hp|hewlett packard|elitebook|probook|laserjet|deskjet|officejet|hp envy)\b/, "hp"],
  [/\b(?:surface (?:pro|book|laptop|go|studio)|microsoft)\b/, "microsoft"],
  [/\b(?:bravia|xperia|sony)\b/, "sony"], [/\b(?:lg|webos|thinq)\b/, "lg"],
  [/\b(?:echo (?:dot|show|studio)|alexa)\b/, "alexa"], [/\b(?:amazon|fire ?tv|fire ?stick|kindle)\b/, "amazon"],
  [/\b(?:hue bridge|philips hue|hue bulb)\b/, "philipshue"], [/\b(?:roomba|irobot)\b/, "irobot"],
  [/\bkasa\b/, "kasasmart"], [/\b(?:tp ?link\b|archer |tapo\b|deco [mxew]\d)/, "tplink"],
  [/\b(?:ubiquiti|unifi|ubnt)\b/, "ubiquiti"], [/\b(?:netgear|orbi|nighthawk)\b/, "netgear"],
  [/\b(?:mikrotik|routerboard)\b/, "mikrotik"], [/\bfritz(?:box|repeater)?\b/, "fritz"],
  [/\bgl inet\b/, "gldotinet"], [/\b(?:synology|diskstation)\b/, "synology"],
  [/\b(?:raspberry ?pi|raspberry|raspi|rpi\d?)\b/, "raspberrypi"], [/\bpi ?hole\b/, "pihole"],
  [/\b(?:esp32|esp8266|espressif)\b/, "espressif"], [/\b(?:bambu ?lab)\b/, "bambulab"],
  [/\b(?:home ?assistant|hassio)\b/, "homeassistant"], [/\b(?:nvidia|shield tv)\b/, "nvidia"],
  [/\b(?:garmin|fitbit|roku|arlo|imou|wyze|ring|sonos|tesla|nokia|honor|huawei|oppo|vivo|htc|meizu|fairphone|blackberry|razer|msi|acer|toshiba|fujitsu|corsair|panasonic|bose|jbl|epson|kyocera|qnap|cisco|linksys|firewalla|keenetic|shelly|lifx|tado|wemo|ecovacs|creality|dji|arduino|openhab|esphome|tasmota|homebridge|bmw|audi|ford|toyota|volkswagen)\b/],
];
const maker = [
  [/\bsony interactive\b/, "playstation"], [/\bhuacheng\b/, "imou"],
  [/\b(?:micro star|microstar)\b/, "msi"], [/\bhewlett\b/, "hp"],
  [/\bjuniper networks\b/, "junipernetworks"], [/\bavm\b/, "avm"],
  [/\b(?:signify|philips lighting)\b/, "philipshue"],
];
const byType = {"iPhone": "apple", "iPhone / iPad": "apple", "iPad": "apple", "Apple device": "apple", "Mac": "macos"};
function matchRule(rules, text) {
  if (!text) return null;
  for (const [pattern, slug] of rules) {
    const match = pattern.exec(text);
    if (match) return slug || match[0];
  }
  return null;
}

// Prefer a named device or its maker to a guessed OS. Ignore generic
// network card vendors (Intel, Realtek, etc.) as a source of device identity.
const operatingSystems = [
  [/\b(?:linux ?mint)\b/, "linuxmint"], [/\barch(?:linux| linux)\b/, "archlinux"],
  [/\bkali\b/, "kalilinux"], [/\b(?:ubuntu|debian|freebsd|openbsd|alpinelinux|manjaro|centos|redhat|opensuse|proxmox|truenas|unraid|openmediavault|pfsense|opnsense|openwrt|linux|macos)\b/],
  [/\b(?:win(?:dows)?(?:10|11)?|desktop [a-z0-9]+|laptop [a-z0-9]+)\b/, "windows"],
  [/\b(?:fedora|arch)\b/, "linux"],
];
function deviceBrand(d) {
  const type = typeof d === "string" ? d : d?.type;
  const name = devNames(d), vendor = normalize(d?.vendor);
  const named = matchRule(product, name);
  if (named) return named;
  if (Object.hasOwn(byType, type)) return byType[type];
  const vendorBrand = matchRule(maker, vendor) || matchRule(product, vendor);
  if (vendorBrand) return vendorBrand;
  if (type === "Android device" || /\bandroid\b/.test(name)) return "android";
  const live = window.NC?.data?.live;
  if (d?.is_self || type === "This PC") {
    const platform = live?.platform;
    if (platform) return platform === "darwin" ? "macos" : platform === "windows" ? "windows" : "linux";
  }
  if ((type === "Router" || d?.is_gateway) && /openwrt/i.test(live?.router_system?.firmware || "")) return "openwrt";
  const os = matchRule(operatingSystems, name);
  if (os) return os;
  if (type === "Computer (Windows)") return "windows";
  if (type === "Linux / server") return "linux";
  if (type && !["Computer", "Unknown", "Phone / laptop (private MAC)"].includes(type)) return null;
  const ports = (d?.ports || []).map(Number);
  if (ports.some(p => [3389, 445, 135, 139].includes(p))) return "windows";
  return ports.includes(22) ? "linux" : null;
}


// Plain service names, including the grouped labels emitted by behavior.py.
// A group stays a group. For example, a Meta connection needn't be Instagram.
const aliases = {
  "Google (incl. YouTube)": "google", "Meta (Facebook, Instagram, WhatsApp)": "meta",
  "X (Twitter)": "x", Twitter: "x", "Huawei / Honor": "huawei", "iCloud Private Relay": "icloud",
  "Amazon Web Services": "aws", "Amazon CloudFront": "aws", CloudFront: "aws",
  Edgio: "p-cloud", "Tuya (smart home)": "p-bulb",
  "VPN provider": "p-shield", VPN: "p-shield", "VPN (IPsec)": "p-shield", "VPN (L2TP)": "p-shield",
  "VPN (PPTP)": "p-shield", "VPN (OpenVPN)": "openvpn", "VPN (WireGuard)": "wireguard",
  Tor: "torproject", "Xbox Live": "xbox", "PlayStation Network": "playstation", "Steam games": "steam",
  "Google push messages": "google", "Apple push messages": "apple", "chat (XMPP / WhatsApp)": "p-chat",
  "voice / video calls": "p-calls", "voice / video calls (Google)": "googlemeet", "live streaming (RTMP)": "p-video",
  "DNS lookups": "p-network", "encrypted DNS": "p-shield", "clock sync (NTP)": "p-clock",
  "web (HTTPS)": "p-web", "web (QUIC)": "p-web", "web (plain HTTP)": "p-web",
  "sending e-mail": "p-mail", "sending e-mail (SMTP)": "p-mail", "e-mail (IMAP)": "p-mail", "e-mail (POP3)": "p-mail",
  "remote login (SSH)": "p-terminal", "remote login (Telnet, unencrypted)": "p-terminal",
  "Telnet (IoT malware port)": "p-terminal", "remote desktop (RDP)": "p-remote",
  "Windows file sharing (SMB)": "p-folder", "IRC chat": "p-chat", "IoT messaging (MQTT)": "p-bulb",
  "ping (ICMP)": "p-ping", "multicast (IGMP)": "p-network",
  ChatGPT: "openai", "Chat GPT": "openai", Gemini: "googlegemini", "Apple TV+": "appletv",
  "Disney+": "p-video", "Disney Plus": "p-video", "Prime Video": "p-video", "Amazon Prime Video": "p-video", Hulu: "p-video",
  "Yahoo Mail": "yahoo", "Microsoft Outlook": "p-mail", "Microsoft Office": "microsoft",
  Blink: "p-camera", Dahua: "p-camera", Hikvision: "p-camera", Reolink: "p-camera", Ezviz: "p-camera",
  "HBO Max": "hbomax", "YouTube Music": "youtubemusic", Teams: "microsoft-teams", "Microsoft 365": "microsoft",
  Outlook: "p-mail", "Google Play Store": "googleplay", "Google Play Services": "googleplay",
  "Nintendo Switch": "nintendo-switch", "Battle.net": "battledotnet", "GOG": "gogdotcom", Minecraft: "p-game",
  "TP-Link": "tplink", "Pi-hole": "pihole", "Bunny CDN": "bunnydotnet", "Speedtest by Ookla": "speedtest",
};
const services = new Map();
for (const [slug, icon] of Object.entries(brands)) {
  if (slug.startsWith("p-")) continue;
  services.set(slug, slug);
  services.set(icon.t.toLowerCase(), slug);
}
for (const [label, slug] of Object.entries(aliases)) services.set(label.toLowerCase(), slug);

function brandSlug(service) {
  let name = String(service || "").trim().toLowerCase();
  name = name.replace(/^unnamed servers \((.*)\)$/, "$1").replace(/ \((cdn, )?many apps\)$/, "");
  // Match only whole host labels, most specific first. Never infer a brand
  // from a substring in another domain or from a URL's query string.
  if (/^https?:\/\//.test(name)) {
    try { name = new URL(name).hostname; } catch { return null; }
  }
  name = name.replace(/:\d+$/, "").replace(/\.$/, "");
  if (services.has(name)) return services.get(name);
  if (!/^[a-z0-9_-]+(?:\.[a-z0-9_-]+)+$/.test(name)) return null;
  for (let host = name; host.includes("."); host = host.slice(host.indexOf(".") + 1)) {
    if (Object.hasOwn(domains, host)) return domains[host];
  }
  return null;
}

// Some marks have a familiar foreground/background pairing at app icon size.
const tileColours = {
  instagram: ["linear-gradient(35deg,#ffad33,#ef0060 45%,#7836ce)", "#fff"],
  netflix: ["#080808", "#E50914"],
  whatsapp: ["#25D366", "#fff"],
  telegram: ["#fff", "#229ED9"],
  skype: ["#fff", "#00AFF0"],
  xiaomi: ["#fff", "#FF6900"],
};
function ink(hex) {
  const [r, g, b] = hex.match(/../g).map(pair => {
    const v = parseInt(pair, 16) / 255;
    return v <= .04045 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4;
  });
  return .2126 * r + .7152 * g + .0722 * b > .30 ? "#111" : "#fff";
}
function brandTile(slug, base, extra = "") {
  if (!slug || !Object.hasOwn(brands, slug)) return null;
  const {t, c, d, sheet, view = "24 24", wide, colour} = brands[slug];
  const [background, foreground] = tileColours[slug] || ["#" + c, ink(c)];
  let glyph;
  if (sheet != null) glyph = `<use href="/static/icons/${sheet}.svg#${slug}"/>`;
  else if (Array.isArray(d)) glyph = d.map(p =>
    `<path d="${p.path}"${p.rule ? ' fill-rule="evenodd"' : ""}${p.fill ? ` fill="${p.fill}"` : ""}/>`).join("");
  else glyph = `<path d="${d}"/>`;
  const variant = wide ? " wordmark" : colour ? " colour" : "";
  return `<span class="${base} brand${variant}" aria-hidden="true" style="background:${background};color:${foreground}" title="${esc(t)}"><svg viewBox="0 0 ${view}">${glyph}</svg>${extra}</span>`;
}

function brandIcon(service, cls = "tf-ic") {
  return brandTile(brandSlug(service), cls);
}
function deviceTile(row, base = "dev-ic", extra = "") {
  const d = withIdentity(row), kind = devKind(d), slug = deviceBrand(d);
  const badge = base === "dev-ic" && !extra && kind !== "unknown"
    ? `<span class="dev-kind">${deviceIcon(d)}</span>` : "";
  return brandTile(slug, base, extra || badge) ||
    `<span class="${base}" data-k="${kind}" aria-hidden="true">${deviceIcon(d)}${extra}</span>`;
}

window.NCIcons = {deviceIcon, deviceTile, deviceBrand, brandIcon, devKind};
})();
