// Read the same series and report objects as the visible charts. Snapshot only
// on request, so live refreshes cannot change the evidence for a follow-up.
(() => {
const finite = Number.isFinite;
const sum = a => a.reduce((n, v) => n + v, 0);
const num = n => String(+n.toFixed(2));
const ms = n => num(n) + " ms", pct = n => num(n) + "%", db = n => num(n) + " dB";
const mbps = n => num(n) + " Mb/s";
const bits = n => n >= 1e6 ? mbps(n / 1e6) : num(n / 1e3) + " kb/s";
const bytesRate = n => bits(n * 8);
const date = t => new Date(+t).toLocaleDateString("en-GB", {month: "short", day: "numeric"});
const time = t => new Date(+t).toTimeString().slice(0, 5);
function median(values) {
  const a = values.slice().sort((a, b) => a - b), mid = Math.floor(a.length / 2);
  return a.length % 2 ? a[mid] : (a[mid - 1] + a[mid]) / 2;
}
function line(label, value, detail = "", publicLabel = label, stats = {}) {
  return {label, value, detail, publicLabel, stats};
}
function point(label, value, format = num) {
  return finite(value) ? line(label, format(value), "", label, {value}) : null;
}
function reading(rows, check, more = {}) {
  rows = rows.filter(Boolean);
  if (rows.length) return {rows, check, ...more};
}

// Keep the identity of a device or service in the UI only. Names can contain
// arbitrary text and do not belong in the prompt.
function ranking(rows, label, key, format, check, share = false) {
  if (!rows?.length) return;
  const total = sum(rows.map(d => d[key]).filter(finite));
  const ranked = rows.filter(d => finite(d[key])).slice().sort((a,b) => b[key] - a[key]);
  return reading(ranked.slice(0, 3).map((d, i) => line(d[label] || "Unknown", format(d[key]),
    share && total ? pct(100 * d[key] / total) + " of tracked data" : "", "Rank " + (i + 1),
    {value:d[key], share:share && total ? d[key]/total : null})), check);
}
const latencyCheck = "Compare the internet and router lines at the same time. A jump on both is a reason to check the local link first.";
const rateCheck = "Check whether the busiest interval also had high ping. Traffic here measures usage, not the speed limit of the line.";
const radioCheck = "Look for dips below 0 dB and compare those times with the incident log. A higher signal-to-noise ratio is better.";
const shareCheck = "Check the busiest entries against the router total. Some traffic bypasses per-app tracking.";
const ping = [["Internet", ms], ["Router", ms]];
const rates = [["Download", bytesRate], ["Upload", bytesRate]];
const plots = {
  latChart: ["Latency · 24 h", ping, latencyCheck],
  tpChart: ["Network throughput · 24 h", [["Download", bits], ["Upload", bits]], rateCheck],
  cnChart: ["Latency & loss · 24 h", ping, latencyCheck],
  lmLat: ["Live latency", ping, latencyCheck],
  lmTput: ["Live throughput", [["PC download", bytesRate], ["PC upload", bytesRate], ["Network download", bytesRate]], rateCheck],
  rlLive: ["Live line rate", rates, rateCheck],
  trLive: ["Live line rate", rates, rateCheck],
  mobChart: ["Signal quality · 24 h", [["4G", db, true], ["5G", db, true]], radioCheck],
  rhChart: ["Router response · 24 h", [["Response time", ms]], "Look for a restart or an incident at the slowest reading."],
  rtMs: ["Router response · 30 d", [["Slowest read", ms]], "Compare the slowest interval with the load and memory graphs."],
  rtMem: ["Free memory · 30 d", [["Free memory", v => num(v) + " MB", true]], "Check whether free memory recovered after its low point."],
  rtLoad: ["Router load · 30 d", [["Load", num]], "Compare load peaks with router response time. Load is a count of work, not a percentage."],
  fcChart: ["Hourly data & forecast", [["Measured", fmtB], ["Forecast", fmtB]], "Use the dashed part as an estimate. Check it against the actual usage once that hour has passed."],
  hourChart: ["Ping by hour", [["Hourly median", ms, true], ["90th percentile", ms, true]], "For calls, look for hours with a low median and a low 90th percentile. Check packet loss too."],
};
function describePlot(id, p, specs, check) {
  if (!p?.times.length) return;
  const rows = [], times = p.times.map(Number);
  let mark, trace, series;
  function stamp(i) {
    if (id === "hourChart") return String(i).padStart(2,"0") + ":00";
    if (id === "stChart") return date(times[i]);
    if (times.at(-1) - times[0] < 600000) return new Date(times[i]).toTimeString().slice(0, 8);
    return date(times[i]) + " " + time(times[i]);
  }
  specs.forEach(([label, format, low], k) => {
    const values = p.series[k], valid = values?.filter(finite);
    if (!valid?.length) return;
    const extreme = valid.reduce((a,b) => low ? Math.min(a,b) : Math.max(a,b));
    const i = values.indexOf(extreme), flat = valid.every(v => v === extreme);
    const detail = valid.length === 1 ? "only reading at " + stamp(i)
      : flat ? "unchanged across " + valid.length + " readings"
      : (low ? "low" : "peak") + " at " + stamp(i) + " · median " + format(median(valid));
    const metric = ["latChart","lmLat","cnChart"].includes(id) ? label + " ping"
      : id === "mobChart" ? label + " signal quality" : id === "fcChart" ? label + " hourly usage" : label;
    const sentence = flat ? (valid.length === 1 ? metric + " has just one reading of " + format(extreme) + "."
      : metric + " stayed at " + format(extreme) + " across " + valid.length + " readings.")
      : metric + (low ? " reached a low of " : " peaked at ") + format(extreme) + " at " + stamp(i) +
        ", compared with a median of " + format(median(valid)) + ".";
    const typical = median(valid);
    const timing = !flat && valid.length >= 5 && !["fcChart","hourChart","stChart"].includes(id);
    const ratio = typical > 0 && !low && timing && extreme >= 2 * typical ? extreme/typical : null;
    let meaning = ratio ? "That peak was " + num(ratio) + " times the median. " +
      (valid.filter(v => v >= 2 * typical).length + " of " + valid.length + " readings reached twice the median.") : "";
    if (id === "lmLat" && k === 0 && valid.length >= 2) {
      // Grade the median, just like the Live monitor's Ping tile. A peak
      // on its own cannot establish the quality of the whole connection.
      const rating = typical <= 80 ? "good" : typical <= 200 ? "fair" : "poor";
      const difference = ms(extreme - typical);
      const gap = extreme > typical ? "The peak was " + difference + " above the median." : "";
      meaning = ("NetCheck rates the median internet ping as " + rating + ". " + (meaning || gap)).trim();
    }
    rows.push({...line(label,format(extreme),detail), sentence, meaning, trace:values, mark:flat ? null : times[i],
      stats:{value:extreme, median:typical, count:valid.length, flat}});
    if (!trace || (mark == null && !flat)) {
      trace = values;
      if (!flat && id !== "stChart") mark = times[i];
    }
    if (k === 0 && id !== "hourChart") series = {times, values, format, label};
  });
  if (p.loss) {
    const loss = p.loss.filter(finite);
    if (loss.length) {
      const factor = id === "lmLat" ? 100 : 1;
      const peak = Math.max(...loss)*factor;
      rows.push(line("Peak loss", pct(peak), "", "Peak loss", {value:peak, count:loss.length}));
    }
  }
  return reading(rows, check, {trace, mark, series});
}

function daily(days, incidents) {
  if (!days?.length) return;
  const values = days.map(d => incidents ? d.count : d.total);
  const peak = Math.max(...values), d = days[values.indexOf(peak)];
  if (!incidents && !peak) return;
  const rows = [line(incidents ? "Recorded starts" : "Tracked total", incidents ? String(sum(values)) : fmtB(sum(values)))];
  rows[0].stats = {value:sum(values), count:days.length, reference:values.filter(Boolean).length};
  if (peak) {
    const when = incidents ? date(d.day) : d.day;
    const amount = incidents ? peak + (peak === 1 ? " incident start" : " incident starts") : fmtB(peak) + " of tracked traffic";
    rows.push({...line("Busiest day", incidents ? String(peak) : fmtB(peak), when),
      stats:{value:peak, median:median(values), count:days.length},
      meaning: incidents ? "Across the last " + days.length + " days, " + sum(values) + " incidents started on " + values.filter(Boolean).length + " different days." : "",
      sentence: when + " was " + (values.filter(v => v === peak).length > 1 ? "one of the busiest days" : "the busiest day") + " with " + amount + "."});
  }
  if (incidents) {
    const active = values.filter(Boolean).length;
    rows.push(line("Days with incidents", active + " of " + days.length, "", "Days with incidents", {value:active,count:days.length}));
  }
  return reading(rows, incidents ? "Select a day in the chart to see which incidents started then. The bars count starts, not time offline."
    : "Compare the busiest day with the widest paths in the flow diagram. The diagram covers the whole selected period.",
    {trace: values, day: incidents && peak ? d.day : null});
}
function scatter(points) {
  const a = (points || []).filter(([x,y]) => finite(x) && finite(y)).sort((a,b) => a[0]-b[0]);
  if (!a.length) return;
  const rows = [line("Paired readings", String(a.length))];
  const n = Math.floor(a.length / 4);
  if (n >= 3 && a[n-1][0] < a.at(-n)[0]) {
    const quiet = median(a.slice(0,n).map(p => p[1])), busy = median(a.slice(-n).map(p => p[1]));
    const sentence = "Median ping was " + ms(busy) + " in the busiest quarter of readings and " + ms(quiet) + " in the quietest quarter.";
    rows[0].stats = {value:busy, reference:quiet, count:a.length};
    rows.push({...line("Lightest quarter", ms(quiet), "median ping"), sentence, stats:rows[0].stats},
      {...line("Busiest quarter", ms(busy), "median ping"), sentence, stats:rows[0].stats});
  }
  return reading(rows, rows.length > 1 ? "Compare the two medians. Higher ping in busy periods suggests a link worth testing, but the dots cannot establish a cause."
    : "More pairs at different traffic levels are needed to compare quiet and busy periods.");
}
function heatmap(hm) {
  if (!hm?.grid.length) return;
  const all = hm.grid.flat(), seen = all.filter(finite);
  if (!seen.length) return;
  const peak = Math.max(...seen), i = all.indexOf(peak);
  return reading([line("Busiest hour", fmtB(peak), hm.days[Math.floor(i / 24)] + " " + String(i % 24).padStart(2,"0") + ":00",
      "Busiest hour", {value:peak,median:median(seen),count:seen.length}),
    line("Recorded hours", seen.length + " of " + all.length, "", "Recorded hours", {value:seen.length,count:all.length})], "Check if the same hour is busy on several days. Hatched cells have no readings.", {cell: i});
}
function flow(r) {
  if (!r?.pairs?.length) return;
  const c = r.by_category[0], p = r.pairs.reduce((a,b) => a.bytes > b.bytes ? a : b);
  const dev = r.by_device.find(d => d.mac === p.mac);
  return reading([point("Tracked traffic", r.total_bytes, fmtB),
    c && {...line(c.category, fmtB(c.bytes), pct(c.share * 100) + " of tracked data", "Top category", {share:c.share}),
      display:c.category + " was the largest category with " + pct(c.share*100) + " of tracked traffic."},
    {...line(p.service + " → " + (dev?.label || "device"), fmtB(p.bytes), "", "Largest app to device flow", {share:r.total_bytes > 0 ? p.bytes/r.total_bytes : null}),
      display:"The largest app-to-device flow was " + fmtB(p.bytes) + " between " + p.service + " and " + (dev?.label || "one device") + ".",
      meaning:r.total_bytes > 0 ? "That path represents " + pct(100*p.bytes/r.total_bytes) + " of the traffic NetCheck could follow." : ""}], shareCheck);
}
function drivers(shares) {
  if (!shares?.length) return;
  return reading(shares.slice(0,3).map(d => line(d.f, pct(d.share * 100), "model contribution", d.f, {share:d.share})),
    "These bars explain the model’s estimate. Check the underlying readings before attributing a problem to the largest bar.");
}

const byId = id => document.getElementById(id);
const online = "Compare this reading with recent history to see whether it’s typical.";
const speed = "Compare the most recent speed test with its 30-day median. Results can vary with other activity.";
const topDevices = rows => ranking(rows?.slice(0,4), "name", "down_bps", bytesRate, "Check whether the leading device is still downloading when ping rises.");
const topApps = rows => ranking(rows?.slice(0,8), "service", "devices", v => v + (v === 1 ? " device" : " devices"), "Open connections show reach. Check Traffic for how much data those apps actually used.");
const deviceShare = rows => ranking(rows, "name", "bytes", fmtB, shareCheck, true);
const report = () => byId("tfCard")?.ncReport;
const other = {
  hmHero: ["Connection health", (el,d) => {
    const s = d.home?.status || {};
    return reading([point("Ping", s.ping, ms), point("Jitter", s.jitter, ms), point("Packet loss", s.loss, pct), point("Wi-Fi to router", s.wifi_ms, ms)], online);
  }],
  hmToday: ["Today’s activity", (el,d) => {
    const t = d.home?.today || {};
    const up = t.uptime, u = point("24 h uptime", up?.pct, pct);
    if (u && finite(up.outages)) {
      u.uptime = {period:"24h", pct:up.pct, outages:up.outages, down_s:up.down_s};
      u.detail = up.outages + (up.outages === 1 ? " outage" : " outages");
    }
    return reading([point("Data down", t.down, fmtB), point("Data up", t.up, fmtB), point("Devices online", t.devices_online), u],
      "Check Reliability for when interruptions occurred. The data totals start at midnight.");
  }],
  hmDev: ["Top devices", (el,d) => topDevices(d.home?.tops?.devices)],
  hmApps: ["Top apps", (el,d) => topApps(d.home?.tops?.apps)],
  hmRadios: ["Wi-Fi radios", (el,d) => radioWidths(d.home?.radios)],
  rtRadios: ["Wi-Fi radios", (el,d) => radioWidths(d.router_health?.radios)],
  rtHealth: ["Router health", (el,d) => {
    const h = d.router_health?.health;
    const health = point("Health", h?.score, v => num(v) + " of 100");
    if (health) health.stats.level = h.level;
    return reading([health,
      h?.factors?.length && line("Checks rated good", h.factors.filter(f => f.level === "good").length + " of " + h.factors.length)], online);
  }],
  mobNow: ["Current mobile signal", (el,d) => reading([point("4G", d.radio?.now?.lte?.sinr, db),
    point("5G", d.radio?.now?.nr?.sinr, db), point("5G paired · 24 h", d.radio?.stats?.paired_pct, pct)], radioCheck)],
  mobCompare: ["Radio vs. ping · 7 d", (el,d) => reading((d.radio?.compare || []).map(r => finite(r.median) && line(r.label,
    ms(r.median), "median ping · " + pct(r.loss) + " loss", r.label, {median:r.median,reference:r.loss})), "Compare loss as well as ping between radio states.")],
  relTiles: ["Internet uptime", (el,d) => reading(["24h","7d","30d"].map(k => {
    const u = d.reliability?.uptime?.[k];
    if (!finite(u?.pct)) return;
    const period = {"24h":"24 hours","7d":"7 days","30d":"30 days"}[k];
    const down = Math.round(u.down_s);
    const duration = (down >= 60 ? Math.floor(down/60) + "m " : "") + down%60 + "s";
    const outages = u.outages + (u.outages === 1 ? " outage" : " outages");
    const value = u.pct.toFixed(2) + "%";
    const active = el.querySelector?.('[data-period][aria-pressed="true"]')?.dataset.period === k;
    const watched = Math.round(u.observed_s / 60);
    const coverage = finite(u.observed_s) ? "NetCheck monitored about " + (watched >= 60 ? Math.floor(watched / 60) + "h " : "") +
      watched % 60 + "m of this period. Gaps in monitoring and time off Wi-Fi are excluded." : "";
    return {...line(period, value, outages + " · " + duration + " down"),
      uptime:{period:k, pct:u.pct, outages:u.outages, down_s:down, active}, meaning:coverage,
      sentence:"Uptime over " + (k === "7d" ? "one week (7 days)" : period) + " was " + value + ", with " + outages +
        (down ? " lasting " + duration + " in total." : ".")};
  }), "Uptime covers monitored time. Check the incident log for Wi-Fi losses and slow periods that may not count as internet outages.")],
  relDays: ["Incident history · 30 d", el => daily(el.ncRows, true)],
  stHero: ["Latest speed test", el => {
    const r = el.ncTest;
    const others = (byId("stChart")?.ncRows || []).filter(t => t.at !== r?.at);
    function rate(label, value, key) {
      const item = point(label,value,mbps), compared = others.map(t => t[key]).filter(finite);
      if (item && compared.length) {
        item.stats.reference = median(compared);
        item.detail = "Other tests in the last 30 days · median " + mbps(item.stats.reference);
      }
      return item;
    }
    return reading([rate("Download",r?.download?.mbps,"down_mbps"),rate("Upload",r?.upload?.mbps,"up_mbps"),
      point("Ping", r?.ping?.ms, ms),point("Jitter", r?.ping?.jitter, ms)],speed);
  }],
  stChart: ["Speed tests · 30 d", el => {
    const tests = el.ncRows || [];
    return describePlot("stChart", {times: tests.map(t => t.at * 1000), series: ["down_mbps","up_mbps"].map(k => tests.map(t => t[k]))},
      [["Download", mbps],["Upload", mbps]],speed);
  }],
  tfFlow: ["Traffic flow", () => flow(report())],
  tfDaily: ["Daily usage", () => daily(report()?.daily, false)],
  tfTopDev: ["Top devices", el => topDevices(el.ncRows)],
  tfTopApps: ["Top apps", el => topApps(el.ncRows)],
  tfCats: ["Traffic by category", () => ranking(report()?.by_category,"category","bytes",fmtB,shareCheck,true)],
  tfDevs: ["Traffic by device", () => ranking(report()?.by_device,"label","bytes",fmtB,shareCheck,true)],
  tfSvcs: ["Traffic by app", () => ranking(report()?.by_service,"service","bytes",fmtB,shareCheck,true)],
  share: ["Device share", el => deviceShare(el.ncRows)],
  rlShare: ["Device share · 24 h", (el,d) => deviceShare(d.insights?.devices?.share24)],
  scatter: ["Traffic vs. ping", (el,d) => scatter(d.insights?.latency?.load?.points)],
  heatmap: ["Weekly heatmap", (el,d) => heatmap(d.insights?.devices?.heatmap)],
  drivers: ["Latency factors", (el,d) => drivers(d.insights?.latency?.drivers?.shares)],
  anDrivers: ["Unusual activity factors", (el,d) => drivers(d.insights?.latency?.anomaly_drivers?.shares)],
  audBody: ["Weekly audit", () => {
    const r = byId("audCard").ncReport;
    const score = point("Weekly score",r?.score,Math.round);
    if (score && finite(r?.prev?.score)) {
      score.stats.reference = r.prev.score;
      score.detail = "Previous week " + Math.round(r.prev.score);
    }
    return reading([score, point("Previous score",r?.prev?.score,Math.round),
      point("Recorded incidents",r?.incidents?.length)],"Compare the monitoring coverage before drawing conclusions across weeks.");
  }],
  audSecKpi: ["Weekly targets", () => {
    const items = byId("audCard").ncReport?.kpis;
    if (!items?.length) return;
    return reading(["pass","warn","fail","nodata"].map((k,i) => line(["Met","Close","Missed","No data"][i],
      items.filter(v => v.status === k).length + " of " + items.length, "", ["Met","Close","Missed","No data"][i],
      {value:items.filter(v => v.status === k).length,count:items.length,reference:items.filter(v => v.status === "fail").length})), "Check missed targets first, then confirm how much of the week was monitored.");
  }],
  audSecHours: ["Ping by hour", () => {
    const a = byId("audCard").ncReport?.hours?.filter(h => finite(h.latency_p50)).sort((x,y) => x.latency_p50-y.latency_p50);
    if (!a?.length) return;
    return reading([a[0],a.at(-1)].map((h,i) => line(i ? "Highest median" : "Lowest median",ms(h.latency_p50),
      String(h.hour).padStart(2,"0") + ":00", i ? "Highest median" : "Lowest median", {median:h.latency_p50})), "Check loss and the number of readings for each hour.");
  }],
  audSecCap: ["Traffic & capacity", () => {
    const a = byId("audCard").ncReport?.info;
    return reading([point("Data used",a?.data_bytes,fmtB),point("Busiest hour",a?.peak_hour_bytes,fmtB),
      point("Peak download",a?.peak_down_mbps,mbps)],rateCheck);
  }],
  audTrend: ["Score by week", el => {
    const a = el.ncRows?.slice().sort((x,y) => x.score-y.score);
    if (!a?.length) return;
    return reading([line("Best week",Math.round(a.at(-1).score),a.at(-1).week,"Best week", {value:a.at(-1).score,count:a.length}),
      line("Weakest week",Math.round(a[0].score),a[0].week,"Weakest week", {value:a[0].score,count:a.length})],"Open a week to check which targets moved the score.");
  }],
  devChart: ["Hourly device usage", el => {
    const a = el.ncRows || [];
    return describePlot("devChart", {times:a.map(d => d.t),series:["down","up"].map(k => a.map(d => d[k]))},
      [["Download",fmtB],["Upload",fmtB]],shareCheck);
  }],
  pingTbl: ["Ping test", (el,d) => {
    const t = d.test;
    return reading([t?.gateway,...(t?.internet || [])].map((p,i) => finite(p?.loss_pct) &&
      line(["Router","Cloudflare","Google"][i],pct(p.loss_pct) + " loss",finite(p.avg) ? ms(p.avg) + " average" : "no replies", ["Router","Cloudflare","Google"][i], {value:p.loss_pct,reference:p.avg})),latencyCheck);
  }]
};
function radioWidths(radios) {
  return reading((radios || []).map((r,i) => finite(r.width_mhz) && line(r.band || "Radio " + (i+1),
    num(r.width_mhz) + " MHz", finite(r.channel) ? "channel " + r.channel : "", r.band || "Radio", {value:r.width_mhz})), "Channel width alone cannot tell you the speed each device gets.");
}

// Match the exact buckets. Never align by array index or mix past and forecast.
function compare(cards) {
  const ping = cards.find(c => ["latChart","lmLat"].includes(c.id))?.series;
  const rate = cards.find(c => ["tpChart","lmTput"].includes(c.id))?.series;
  if (ping && rate) {
    const speeds = new Map(rate.times.map((t,i) => [t,rate.values[i]]));
    const pairs = ping.times.map((t,i) => [ping.values[i],speeds.get(t),t]).filter(([p,s]) => finite(p) && finite(s));
    if (!pairs.length) return "No overlapping ping and download readings.";
    const [p,s,t] = pairs.reduce((a,b) => a[0] >= b[0] ? a : b);
    const middle = median(pairs.map(v => v[1]));
    const text = "At the highest matched ping (" + ms(p) + " at " + time(t) + "), " + rate.label.toLowerCase() +
      " was " + rate.format(s) + ". Its median was " + rate.format(middle) + " across " + pairs.length + " matched readings.";
    const peak = Math.max(...ping.values.filter(finite));
    const meaning = peak > p ? "The overall ping peak of " + ms(peak) + " has no matching download reading, so it is excluded here."
      : "A shared timestamp does not show whether traffic caused the lag.";
    return {text,meaning,mark:t,heading:"At the same time",stats:{value:s,median:middle,count:pairs.length},card:cards.find(c => c.series === ping)};
  }
  const uptime = cards.find(c => c.id === "relTiles")?.rows.find(r => r.label === "30 days");
  const days = cards.find(c => c.id === "relDays");
  if (uptime && days) {
    return {text:uptime.sentence + " The incident chart shows " + days.rows[0].value + " recorded starts.",
      meaning:"The daily bars also count Wi-Fi interruptions and periods of poor quality. Those events can leave internet uptime unchanged.",
      heading:"Uptime and incidents",card:days};
  }
  const home = cards.find(c => c.id === "hmHero");
  const today = cards.find(c => c.id === "hmToday");
  if (home && today) {
    const value = (card,label) => card.rows.find(r => r.label === label)?.value;
    const pingNow = value(home,"Ping"), loss = value(home,"Packet loss"), up = value(today,"24 h uptime");
    if (pingNow && loss && up) return {text:"The latest check shows " + pingNow + " ping and " + loss + " packet loss. Uptime was " + up + " over the last 24 hours.",
      meaning:"The latest ping measures how quickly a reply came back. Uptime measures how often the internet was reachable.",heading:"Connection overview",card:home};
  }
  const paths = cards.find(c => c.id === "tfFlow"), bars = cards.find(c => c.id === "tfDaily");
  if (paths && bars?.rows[1]) return {text:bars.rows[1].sentence + " The full period accounts for " + paths.rows[0].value + " of tracked data.",
    heading:"Usage across the period",card:bars};
  const memory = cards.find(c => c.id === "rtMem")?.series;
  const load = cards.find(c => c.id === "rtLoad")?.series;
  const response = cards.find(c => c.id === "rtMs")?.series;
  if ([memory,load,response].filter(Boolean).length > 1) {
    const main = response || load;
    const peak = Math.max(...main.values.filter(finite)), t = main.times[main.values.indexOf(peak)];
    const found = [response,load,memory].filter(Boolean).map(s => point(s.label,s.values[s.times.indexOf(t)],s.format)).filter(Boolean);
    if (found.length > 1) return {text:date(t) + " " + time(t) + " · " + found.map(r => r.label + " " + r.value).join(" · "),
      mark:t,heading:"At the same time"};
  }
  return "";
}
// Attach only numeric summaries and public labels to the snapshot. Ranked device
// and app names stay in the display text in this tab.
function observations(cards) {
  const result = [];
  const paired = compare(cards);
  if (paired) {
    const card = paired.card || cards.find(c => c.series);
    result.push({...paired, fact:paired.text,card,paired:true,
      metric:{id:card.id, name:paired.heading, paired:true, ...paired.stats}});
  }
  for (const card of cards) {
    const livePing = card.id === "lmLat" && card.rows.find(r => r.label === "Internet");
    for (const row of card.rows) {
      const text = label => card.title + " · " + label + " " + row.value + (row.detail ? " · " + row.detail : "") + ".";
      result.push({text:row.display || row.sentence || text(row.label), fact:row.sentence || text(row.publicLabel),
        meaning:row.meaning, card, row, metric:{id:card.id,name:String(row.publicLabel).slice(0,100),...row.stats},
        // Keep a live latency overview useful if Qwen leads with loss or the router hop.
        context:livePing && row !== livePing ? [livePing.sentence, livePing.meaning].filter(Boolean).join(" ") : ""});
    }
  }
  return result;
}
// Narrow explicit metric questions before ranking, especially for short
// follow-ups. Keep the complete snapshot for broad or ambiguous questions.
function candidates(readings, question) {
  const q = question.toLowerCase();
  if (!q) return readings;
  const terms = q.match(/\b(?:busiest|upload|download|jitter|uptime|loss|latency|ping|router|5g|4g|memory|signal|median|devices|outages|forecast|measured)\b/g) || [];
  const matches = readings.filter(r => terms.every(term => r.fact.toLowerCase().includes(term)));
  if (terms.includes("busiest") && /\b(day|date)\b/.test(q)) {
    const days = matches.filter(r => r.row?.label === "Busiest day");
    if (days.length) return days;
  }
  const fields = readings.filter(r => r.row?.label && q.includes(String(r.row.label).toLowerCase()) && String(r.row.label).length > 2);
  if (fields.length && !/compare|correlat|together/.test(q)) return fields;
  return matches.length ? matches : readings;
}
const selector = Object.keys({...plots,...other}).map(id => "#" + id).join(",");
function list() {
  return [...document.querySelectorAll(selector)].filter(el => el.closest(".module") && el.getClientRects().length)
    .map(el => {
      const id = el.id, spec = plots[id] || other[id];
      const result = plots[id] ? describePlot(id, el.ncPlot, spec[1], spec[2]) : spec[1](el, NC.data);
      return {id, el, title:spec[0], ...result};
    });
}
NC.chartReader = {list, observations, candidates};
})();
