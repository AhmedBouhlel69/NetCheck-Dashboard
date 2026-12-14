// Build one isolated snapshot for each reader registered by the dashboard.
// Run from pytest or pipe into the local Interpreter for a model smoke test.
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");
const days = [{day:1766000000000,count:2,total:200},{day:1766086400000,count:1,total:150}];
const devices = [{mac:"m",label:"Private label",name:"Private laptop",bytes:160,down_bps:120},
  {mac:"z",label:"Second label",name:"Other laptop",bytes:40,down_bps:25}];
const apps = [{service:"Private service",devices:2,bytes:100},{service:"Second service",devices:1,bytes:80}];
const radios = [{band:"5 GHz",width_mhz:80,channel:36},{band:"2.4 GHz",width_mhz:20,channel:1}];
const shares = [{f:"Hour of day",share:.7},{f:"Traffic",share:.3}];
const usage = {by_device:devices,by_category:[{category:"Stream",bytes:130,share:.65}],
  by_service:apps,total_bytes:200,pairs:[{mac:"m",service:"Private service",bytes:100}],daily:days};
const report = {score:87,prev:{score:81},incidents:days,kpis:[{status:"pass"},{status:"fail"}],
  hours:[{hour:1,latency_p50:17},{hour:2,latency_p50:105}],info:{data_bytes:4400,peak_hour_bytes:230,peak_down_mbps:54}};
const tests = [{at:1766000000,down_mbps:45,up_mbps:8},{at:1766100000,down_mbps:20,up_mbps:5}];
const elements = {tfCard:{ncReport:usage},audCard:{ncReport:report},relDays:{ncRows:days},
  stHero:{ncTest:{at:1766100000,download:{mbps:20},upload:{mbps:5},ping:{ms:41,jitter:9}}},
  stChart:{ncRows:tests},tfTopDev:{ncRows:devices},tfTopApps:{ncRows:apps},share:{ncRows:devices},
  audTrend:{ncRows:[{score:86,week:"Dec 1"},{score:71,week:"Dec 8"}]},
  devChart:{ncRows:[{t:1766000000000,down:50,up:20},{t:1766003600000,down:110,up:40}]}};
const uptime = {pct:100,outages:0,down_s:0,observed_s:23150};
const NC = {data:{
  home:{status:{ping:42,jitter:35,loss:0,wifi_ms:2},radios,today:{down:330,up:100,devices_online:3,uptime},tops:{devices,apps}},
  reliability:{uptime:{"24h":uptime,"7d":{pct:99.88,outages:1,down_s:206}}},
  router_health:{radios,health:{score:89,level:"fair",factors:[{level:"fair"},{level:"good"}]}},
  radio:{now:{lte:{sinr:15},nr:{sinr:-3}},stats:{paired_pct:64},compare:[
    {label:"5G paired",median:44,loss:0},{label:"4G only",median:82,loss:1}]},
  insights:{devices:{share24:devices,heatmap:{grid:[[1,2,8]],days:["Dec 1"]}},
    latency:{drivers:{shares},anomaly_drivers:{shares},load:{points:Array.from({length:16},(_,i)=>[i,40+i*3])}}},
  test:{gateway:{loss_pct:0,avg:2},internet:[{loss_pct:33,avg:233},{loss_pct:0,avg:40}]}
}};
const plot = {times:[1766000000000,1766000060000,1766000120000,1766000180000,1766000240000],
  series:[[34,36,39,55,315],[2,5,3,4,14],[5000,8000,1000,700,900]]};
const document = {
  getElementById:id=>elements[id],
  querySelectorAll:selector=>selector.split(",").map(s=>{
    const id=s.slice(1);
    const loss = ["lmLat","cnChart"].includes(id) ? [0,0,0,1,0] : undefined;
    return {id,closest:()=>true,getClientRects:()=>[1],ncPlot:{...plot,loss},...elements[id]};
  })
};
vm.runInNewContext(fs.readFileSync(path.join(__dirname,"../netcheck/static/chart-reader.js"),"utf8"),
  {document,NC,fmtB:b=>b+" B"});
function snapshot(cards) {
  const readings=NC.chartReader.observations(cards);
  return {facts:readings.map(r=>r.fact),notes:readings.map(r=>({chart:r.card.title,meaning:r.meaning || "",
    check:r.card.check,uptime:r.row?.uptime,metric:r.metric}))};
}
const cards=NC.chartReader.list();
const output=Object.fromEntries(cards.map(c=>[c.id,snapshot([c])]));
output.live=snapshot(cards.filter(c=>["lmLat","lmTput"].includes(c.id)));
output.home=snapshot(cards.filter(c=>c.id.startsWith("hm")));
output.reliability=snapshot(cards.filter(c=>["relTiles","relDays"].includes(c.id)));
process.stdout.write(JSON.stringify(output));
