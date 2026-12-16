// Regenerate the offline icon catalogue with Node 20+ (no build step for app users).
// npm install --prefix <temp> --ignore-scripts simple-icons@16.40.0 bootstrap-icons@1.13.2 svg-path-bbox@2.1.0 @iconify-json/logos@1.2.21
// node tools/build-icons.mjs <temp>/node_modules
import { readFileSync, writeFileSync, mkdirSync } from "node:fs";
import { resolve, join } from "node:path";
import { fileURLToPath } from "node:url";
import { createRequire } from "node:module";
import assert from "node:assert/strict";

const modules = resolve(process.argv[2] || "node_modules");
const out = fileURLToPath(new URL("../netcheck/static/", import.meta.url));
const read = path => readFileSync(path, "utf8");
for (const [pkg, version] of [["simple-icons", "16.40.0"], ["bootstrap-icons", "1.13.2"],
                              ["svg-path-bbox", "2.1.0"], ["@iconify-json/logos", "1.2.21"]]) {
  assert.equal(JSON.parse(read(join(modules, pkg, "package.json"))).version, version, pkg);
}
const require = createRequire(import.meta.url);
const {svgPathBbox} = require(join(modules, "svg-path-bbox"));
const simple = Object.values(require(join(modules, "simple-icons")));
const bySlug = new Map(simple.map(i => [i.slug, i]));
const domains = new Map(), curated = new Set();
for (const row of read(new URL("./icon-domains.txt", import.meta.url)).split(/\r?\n/)) {
  if (!row.trim() || row.startsWith("#")) continue;
  const [slug, ...hosts] = row.trim().split(/\s+/);
  assert(!curated.has(slug), "Repeated icon " + slug);
  curated.add(slug);
  for (const host of hosts) {
    assert(/^[a-z0-9.-]+$/.test(host) && !domains.has(host), "Invalid or repeated host " + host);
    domains.set(host, slug);
  }
}

// Only use an upstream host if the brand itself matches the domain. A source
// on a third-party site (e.g. a GitHub repository) doesn't identify that site.
const credited = new Set(["android", "debian", "vivaldi"]);
const eligible = i => !i.license || i.license.type === "CC0-1.0" || credited.has(i.slug);
for (const icon of simple.filter(eligible)) {
  const name = icon.slug.replaceAll("dot", ".");
  if (name.length < 3) continue;
  for (const url of [icon.guidelines, icon.source]) {
    if (!url?.startsWith("https://")) continue;
    const host = new URL(url).hostname;
    const root = host.split(".").slice(-2).join(".");
    if (root.split(".")[0].replaceAll("-", "") !== name && root !== name) continue;
    if (!domains.has(root)) domains.set(root, icon.slug);
  }
}

// Bootstrap supplies additional brand marks and neutral category pictograms.
// Import only path data, never raw SVG markup or external links.
const bootstrap = {
  alexa: ["Alexa", "00CAFF"], amazon: ["Amazon", "FF9900"], bing: ["Bing", "008373"],
  linkedin: ["LinkedIn", "0A66C2"],
  "microsoft-teams": ["Microsoft Teams", "5059C9"], "nintendo-switch": ["Nintendo Switch", "E60012"],
  openai: ["OpenAI", "101010"], skype: ["Skype", "00AFF0"],
  windows: ["Windows", "0078D4"], xbox: ["Xbox", "107C10"],
  "p-bulb": ["Smart home", "F5B301", "lightbulb-fill"], "p-camera": ["Camera", "435970", "camera-video-fill"],
  "p-cart": ["Shopping", "F58420", "cart-fill"], "p-cloud": ["Cloud", "FF9900", "cloud-fill"],
  "p-folder": ["File sharing", "1177CA", "folder-fill"], "p-game": ["Gaming", "7046C5", "controller"],
  "p-mail": ["Email", "2873CB", "envelope-fill"], "p-network": ["Network", "007682", "hdd-network-fill"],
  "p-news": ["News", "B02230", "newspaper"], "p-shield": ["VPN", "415BC4", "shield-lock-fill"],
  "p-video": ["Streaming", "623AAF", "play-btn-fill"], "p-web": ["Web", "3167AF", "globe2"],
  "p-clock": ["Clock sync", "1E746F", "clock-fill"], "p-calls": ["Calls", "02875C", "telephone-fill"],
  "p-chat": ["Chat", "007AC0", "chat-dots-fill"], "p-terminal": ["Remote login", "37445C", "terminal-fill"],
  "p-remote": ["Remote desktop", "4164A1", "display"], "p-ping": ["Ping", "198178", "broadcast"],
};
const safePath = d => assert(/^[Mm][MmZzLlHhVvCcSsQqTtAaEe\d\s.,+-]+$/.test(d), "Invalid SVG path");
const catalog = new Map();
for (const [slug, [t, c, file = slug]] of Object.entries(bootstrap)) {
  const svg = read(join(modules, "bootstrap-icons", "icons", file + ".svg"));
  const paths = [...svg.matchAll(/<path (?:fill-rule="(evenodd)" )?d="([^"]+)"\s*\/>/g)];
  assert(paths.length && paths.length === svg.match(/<path /g).length, file);
  const d = paths.map(([, rule, path]) => {
    safePath(path);
    return rule ? {path, rule} : {path};
  });
  catalog.set(slug, {t, c, d, view: "16 16"});
}

// Selected full-colour marks that can be rendered with plain paths.
const logos = JSON.parse(read(join(modules, "@iconify-json/logos/icons.json")));
const colour = {
  aws: ["aws", "Amazon Web Services"], azure: ["azure-icon", "Microsoft Azure"],
  microsoft: ["microsoft-icon", "Microsoft"], onedrive: ["microsoft-onedrive", "OneDrive"],
  slack: ["slack-icon", "Slack"], adobe: ["adobe-icon", "Adobe"], yahoo: ["yahoo", "Yahoo!"],
  google: ["google-icon"], gmail: ["google-gmail-2020"], googlechrome: ["chrome"],
  googledrive: ["google-drive-2020"], googlemeet: ["google-meet-2020"],
  googlecloud: ["google-cloud"], googleplay: ["google-play-icon"], googlehome: ["google-home-2020"],
  googlecalendar: ["google-calendar-2020"], googlephotos: ["google-photos-2020"],
  googlemaps: ["google-maps"], googlekeep: ["google-keep-2020"], googlepay: ["google-pay-icon"],
  googlefonts: ["google-fonts-icon"], googleanalytics: ["google-analytics"], googleadmob: ["google-admob"],
  gitlab: ["gitlab-icon"], cloudflare: ["cloudflare-icon"], figma: ["figma"], tiktok: ["tiktok-icon"],
};
for (const [slug, [file, title]] of Object.entries(colour)) {
  const {body, width = logos.width, height = logos.height} = logos.icons[file];
  const paths = body.match(/<path [^>]+\/>/g);
  assert(paths && paths.join("") === body, file);
  const d = paths.map(element => {
    const path = element.match(/ d="([^"]+)"/)?.[1];
    const fill = element.match(/ fill="([^"]+)"/)?.[1] || "#000";
    safePath(path);
    assert(/^#(?:[0-9a-f]{3}|[0-9a-f]{6})$/i.test(fill), file);
    return {path, fill};
  });
  const data = {t: title || bySlug.get(slug).title, c: "FFFFFF", d, view: width + " " + height, colour: true};
  if (width > 1.7 * height) data.wide = true;
  catalog.set(slug, data);
}

// Keep uncommon paths in local SVG symbol sheets. A view needs only the
// sheets containing its visible icons. Stable buckets avoid reshuffling files.
const sheets = Array.from({length: 8}, () => []);
const selected = new Set([...curated, ...domains.values()]);
for (const slug of [...selected].sort()) {
  if (catalog.has(slug)) continue;
  const icon = bySlug.get(slug);
  assert(icon && eligible(icon), "Check icon and licence for " + slug);
  assert(/^[a-z0-9_-]+$/.test(slug) && /^[0-9A-F]{6}$/i.test(icon.hex), slug);
  safePath(icon.path);
  const data = {t: icon.title, c: icon.hex};
  const [x1, y1, x2, y2] = svgPathBbox(icon.path);
  if (x2 - x1 > 1.7 * (y2 - y1)) data.wide = true;
  if (curated.has(slug)) data.d = icon.path;
  else {
    let hash = 0;
    for (const char of slug) hash = (hash * 31 + char.charCodeAt(0)) | 0;
    data.sheet = (hash >>> 0) % sheets.length;
    sheets[data.sheet].push('<symbol id="' + slug + '" viewBox="0 0 24 24"><path d="' + icon.path + '"/></symbol>');
  }
  catalog.set(slug, data);
}

mkdirSync(join(out, "icons"), {recursive: true});
sheets.forEach((symbols, i) => {
  writeFileSync(join(out, "icons", i + ".svg"), [
    '<svg xmlns="http://www.w3.org/2000/svg">', ...symbols, '</svg>', '',
  ].join("\n"));
});
const object = map => "{\n" + [...map.keys()].sort().map(k =>
  "  " + JSON.stringify(k) + ": " + JSON.stringify(map.get(k))).join(",\n") + "\n}";
writeFileSync(join(out, "brand-icons.js"), [
  "// Generated by tools/build-icons.mjs. See THIRD_PARTY_NOTICES.md for licences and credits.",
  "// Simple Icons 16.40.0, Bootstrap Icons 1.13.2, SVG Logos 1.2.21. No remote image requests.",
  "window.NC_BRAND_ICONS = " + object(catalog) + ";",
  "window.NC_BRAND_DOMAINS = " + object(domains) + ";", "",
].join("\n"));
console.log(catalog.size, "icons,", domains.size, "domains,", sheets.flat().length, "icons in local sheets");
