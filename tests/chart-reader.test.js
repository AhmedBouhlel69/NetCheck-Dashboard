// node --test tests/chart-reader.test.js
const {test} = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const path = require("node:path");

const src = fs.readFileSync(path.join(__dirname,"../netcheck/static/chart-reader.js"),"utf8");
function fixture(nodes, data={}) {
  const elements = Object.entries(nodes).map(([id, props]) => ({
    id, closest:() => true, getClientRects:() => [1], ...props
  }));
  const document = {getElementById:id => elements.find(e => e.id === id), querySelectorAll:() => elements};
  const NC = {data};
  vm.runInNewContext(src,{document,NC,fmtB:b => b+" B"});
  return NC.chartReader;
}
const plot = (times,...series) => ({ncPlot:{times,series}});

test("comparisons align actual timestamps and skip missing buckets", () => {
  const reader = fixture({latChart:plot([1,2,3],[11,90,50]),tpChart:plot([1,3,4],[null,2400000,1])});
  const findings = reader.observations(reader.list());
  assert.match(findings[0].text,/50 ms.*2.4 Mb\/s/);
  assert.match(findings[0].meaning,/90 ms has no matching download/);
  assert.equal(findings[0].mark,3);
});

test("live ping is graded by the median and a higher peak is given context", () => {
  const reader = fixture({lmLat:plot([1,2,3,4,5],[36,38,38.47,42,65.85])});
  const [reading] = reader.observations(reader.list());
  assert.match(reading.meaning,/median internet ping as good/);
  assert.match(reading.meaning,/27\.38 ms above the median/);
});

test("a loss observation preserves the live ping context even with no lost pings", () => {
  const chart = plot([1,2,3],[38.47,35,65.85]);
  chart.ncPlot.loss = [0,0,0];
  const reader = fixture({lmLat:chart});
  const loss = reader.observations(reader.list()).find(r => r.row.label === "Peak loss");
  assert.match(loss.context,/65\.85 ms.*38\.47 ms.*good/);
});

test("zero is observed, null is missing, and hidden modules are excluded", () => {
  const reader = fixture({tpChart:plot([1,2],[0,0],[null,null]),rtLoad:plot([1],[null]),
    rtMs:{...plot([1],[22]),getClientRects:()=>[]}});
  const cards = reader.list();
  assert.equal(cards.length,2);
  assert.equal(cards[0].rows.length,1);
  assert.equal(cards[0].rows[0].value,"0 kb/s");
  assert.equal(cards[1].rows,undefined);
});

test("forecast and historical series are interpreted separately", () => {
  const reader = fixture({fcChart:plot([1,2,3,4],[10,5,null,null],[null,null,15,8])});
  const facts = reader.observations(reader.list());
  assert.match(facts[0].fact,/Measured hourly usage peaked at 10 B/);
  assert.match(facts[1].fact,/Forecast hourly usage peaked at 15 B/);
});

test("busiest day question binds date, count and downtime units", () => {
  const day = new Date(2026,10,29).getTime();
  const reader = fixture({relTiles:{},relDays:{ncRows:[{day,count:7},{day:day+86400000,count:1}]}},
    {reliability:{uptime:{"30d":{pct:99.9,outages:9,down_s:356}}}});
  const readings = reader.observations(reader.list());
  const choices = reader.candidates(readings,"Which day was busiest?");
  assert.equal(choices.length,1);
  assert.match(choices[0].fact,/29 Nov.*7 incident starts/);
  assert.match(readings[0].fact,/99.90%.*5m 56s/);
});

test("uptime captures the active period, sampling coverage and outages", () => {
  const relTiles = {querySelector:() => ({dataset:{period:"7d"}})};
  const reader = fixture({relTiles},{reliability:{uptime:{
    "24h":{pct:100, outages:0, down_s:0, observed_s:33856},
    "7d":{pct:99.88, outages:1, down_s:206, observed_s:167791}
  }}});
  const [day, week] = reader.observations(reader.list());
  assert.equal(day.fact, "Uptime over 24 hours was 100.00%, with 0 outages.");
  assert.match(day.meaning, /9h 24m/);
  assert.equal(day.row.uptime.active, false);
  assert.equal(week.row.uptime.active, true);
  assert.equal(week.row.uptime.pct, 99.88);
  assert.equal(week.row.uptime.down_s, 206);
});

test("device names remain in the UI and out of model evidence", () => {
  const reader = fixture({hmDev:{}},{home:{tops:{devices:[{name:"Private laptop",down_bps:1000000}]}}});
  const [reading] = reader.observations(reader.list());
  assert.match(reading.text,/Private laptop/);
  assert.doesNotMatch(reading.fact,/Private laptop/);
  assert.match(reading.fact,/8 Mb\/s/);
});
