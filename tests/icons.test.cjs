// Run with node --test tests/icons.test.cjs. No browser, server or network needed.
const test = require("node:test");
const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const {join} = require("node:path");

global.window = {};
require("../netcheck/static/brand-icons.js");
require("../netcheck/static/icons.js");
const {brandIcon, deviceBrand, devKind, deviceTile} = window.NCIcons;

test("individual services select their own marks and old grouped records still work", () => {
  for (const [service, title] of [
    ["YouTube", "YouTube"], ["Google", "Google"], ["Meta", "Meta"], ["Facebook", "Facebook"],
    ["Instagram", "Instagram"], ["WhatsApp", "WhatsApp"],
    ["Google (incl. YouTube)", "Google"], ["Meta (Facebook, Instagram, WhatsApp)", "Meta"],
    ["Amazon Web Services (many apps)", "Amazon Web Services"],
    ["unnamed servers (VPN (WireGuard))", "WireGuard"], ["DNS lookups", "Network"],
    ["MAIL.GOOGLE.COM.", "Gmail"], ["r1.googlevideo.com:443", "YouTube"],
    ["https://music.youtube.com/watch?v=1", "YouTube Music"], ["teams.live.com", "Microsoft Teams"],
    ["chatgpt.com", "OpenAI"], ["Xbox Live", "Xbox"], ["login.yahoo.fr", "Yahoo!"],
  ]) assert.ok(brandIcon(service)?.includes('title="' + title + '"'), service);
});

test("unknowns, lookalike hosts and arbitrary labels use the existing fallback", () => {
  for (const item of ["notyoutube.com", "youtube.com.example.invalid", "https://unknown.invalid/?q=google.com",
    "https://google.com@unknown.invalid", "constructor", "__proto__", "<svg>", "", null]) {
    assert.equal(brandIcon(item), null, item);
  }
});

test("each domain points to a bundled icon and every SVG reference has a local symbol", () => {
  const icons = window.NC_BRAND_ICONS;
  const sheets = new Map();
  for (const [host, slug] of Object.entries(window.NC_BRAND_DOMAINS)) {
    const tile = brandIcon(host);
    assert.ok(icons[slug] && tile, host);
    if (!slug.startsWith("p-")) assert.equal(tile, brandIcon(slug), host);
  }
  for (const [slug, icon] of Object.entries(icons)) {
    if (icon.sheet == null) {
      assert.ok(icon.d?.length, slug);
      continue;
    }
    const file = icon.sheet + ".svg";
    if (!sheets.has(file)) {
      const svg = readFileSync(join(__dirname, "../netcheck/static/icons", file), "utf8");
      sheets.set(file, new Set([...svg.matchAll(/<symbol id="([^"]+)"/g)].map(m => m[1])));
    }
    assert.ok(sheets.get(file).has(slug), slug);
    assert.ok(brandIcon(slug).includes('href="/static/icons/' + file + '#' + slug + '"'), slug);
  }
});

test("device models and makers take priority over generic OS hints", () => {
  assert.equal(deviceBrand({type: "Computer (Windows)", vendor: "Dell Inc."}), "dell");
  assert.equal(deviceBrand({type: "Computer (Windows)", vendor: "Intel Corporation"}), "windows");
  assert.equal(deviceBrand({type: "Android device", name: "Galaxy-S24"}), "samsung");
  assert.equal(deviceBrand({hostname: "PS5", vendor: "Sony"}), "playstation5");
  assert.equal(deviceBrand({names: {mdns: "Kitchen-iPad"}}), "apple");
  assert.equal(deviceBrand({name: "Spring", vendor: "Realtek"}), null);
  assert.equal(deviceBrand({type: "Unknown", name: "desktop"}), null);
});

test("device kinds refine ambiguous labels while keeping specific types", () => {
  for (const [name, kind] of [
    ["VR headset", "vr"], ["Samsung Galaxy Tab S9", "tablet"], ["Office ThinkPad", "laptop"],
    ["Ring doorbell", "doorbell"], ["Synology DiskStation", "nas"], ["Nintendo Switch", "handheld"],
    ["PoE switch", "switch"], ["Unidentified", "unknown"],
  ]) assert.equal(devKind({name}), kind, name);
  const type = "Phone / laptop (private MAC)";
  assert.equal(devKind({name: type, type}), "phone");
  assert.equal(devKind({name: "Garage PC", type: "Camera"}), "camera");
  assert.match(deviceTile({name: "VR headset"}), /data-k="vr"/);
});

test("renamed top devices reuse known hostnames and only one corner badge", t => {
  window.NC = {data: {devices: {devices: [{mac: "sample", hostname: "Samsung-Smart-TV"}]}}};
  t.after(() => { delete window.NC; });
  const row = {mac: "sample", name: "Living room", type: "TV / media"};
  const home = deviceTile(row);
  assert.match(home, /brand wordmark.*title="Samsung"/);
  assert.match(home, /class="dev-kind"/);
  const traffic = deviceTile(row, "tf-ic", brandIcon("Netflix", "badge"));
  assert.match(traffic, /class="badge brand".*title="Netflix"/);
  assert.doesNotMatch(traffic, /dev-kind/);
});
