# NetCheck

Local dashboard for your internet connection and every device on your Wi-Fi, including how much data each one uses.

Start it with **`NetCheck.bat`**. It opens http://127.0.0.1:8765, and if NetCheck is already running it just opens the page.
History only builds while NetCheck runs, so the best setup is the background mode:
- **`netcheck_service.pyw`** runs NetCheck without a window (log: `data/netcheck.log`).
- **Settings > NetCheck app > “Start NetCheck when I log in”** creates a scheduled task that starts it hidden at every logon. It runs as you, without admin rights.
- **“Quit NetCheck”** on the same card stops it.

## Pages
The dashboard is split into pages, listed in the sidebar (a tab strip on phones). Each page has its own address, so the browser's back button and bookmarks work (for example http://127.0.0.1:8765/#devices).
- **Overview**: what needs attention (outage in progress, router not logged in), then one card per page with its headline numbers. Click a card to open its page.
- **Connection**: connection check, speed test and the router (login, data counters, link details).
- **Mobile signal**: the 5G NSA link and placement mode.
- **Devices**: every device on the Wi-Fi, its data use, what it talks to, and control over its internet.
- **Reliability**: uptime, outage log, speed-test history, router responsiveness and alerts.
- **Insights**: usage forecast, latency patterns and the ML models. The data plan is set here.
- **Optimize**: analyze and one-click fixes.
- **Settings**: start with Windows, phone view, Windows notifications and automatic recovery.
- **Help**: a short guide to reading NetCheck, what every colour, badge, tag and chart mark means, and a searchable glossary of every word and abbreviation in plain language.

Badges in the sidebar show what needs a look: a dot on Connection or Mobile signal when the check or the signal isn't good, the number of devices online, “down” during an outage, the number of Optimize findings, and “live” while placement mode runs.

## Phone view
Turn it on in Settings > NetCheck app. Windows asks once for admin permission to let devices on your Wi-Fi reach port 8766. Then open the address shown (for example `http://192.168.1.50:8766/m`) on your phone and enter the 6-digit PIN.
- The phone page shows internet status, both signal legs with **placement mode** (handy while you walk around with the router), today's usage and alerts. “Full dashboard” opens the whole page.
- Phones can look and run the connection check. Everything that changes something (Optimize, router login, settings) only works on the PC.
- Phone view closes by itself whenever this PC is on a different network. A new PIN logs out every phone, and turning it off removes the firewall rule.

## What it shows
- **Internet connection**: latency, jitter and packet loss to the router and to the internet; DNS speed; public IP and provider; an optional speed test with a data cap.
- **Router** (after logging in with the router's admin account): total data used today and since the router started, live whole-network speed, WAN/4G link details.
- **Devices**: every device on the LAN with name, maker, type, IP/MAC, open ports, live speed, how long it's been online, data used today and in total, and a 24-hour chart per device (click a row). Devices can be renamed.

## Device monitoring & control
Click a device, then its **Activity & services** or **Control** tab. The **Control & monitoring** card above the table sums it up.

**Monitoring** (needs the router login):
- **Online / offline**: a device counts as online while it has connections in the router's table or answers a scan, and as offline after 10 quiet minutes. A 7-day timeline shows when it was online and how much data it used each hour.
- **Talks to**: every connection in the router's table has a remote address. The router's own resolver turns it into a name, and NetCheck groups names into services (Google, YouTube, Meta, Netflix, TikTok, Apple, Microsoft, Steam, CDNs...), with data and connection counts for today and the last 7 days. Addresses without a name are matched against the published address blocks of Apple, Google, Meta, Cloudflare, Netflix and Microsoft. NetCheck never sees inside a connection, only who it's with, the port and the bytes. CDNs (Akamai, CloudFront, Fastly) carry many apps, so they're named as such.
- **Connections right now**: server, service, kind of traffic (web, calls, push messages, VPN, games...), bytes and how long it's been open.
- **Behavior flags**: risky ports (Telnet, port 2323, SMB or IRC to the internet, direct SMTP), far more open connections than normal (scanning or peer-to-peer), VPN/relay use, data at an hour it's never active, and services it talks to for the first time today.
- **Alerts**: “Watch” a device to get a notification when it comes online or goes offline. Suspicious behavior also notifies (once a day per device and reason). Both can be turned off in Settings.

**Control** (through the router's firewall):
- **Block internet** / **Unblock**, **Pause** for 15 min, 1 h, 2 h or until 07:00, and **schedules** (for example 22:00–07:00 on weekdays).
- **Block new devices until I approve them**: a device NetCheck has never seen gets no internet until you approve it.
- **Unblock everything** lifts every NetCheck block at once (schedules stay).
- Devices blocked by the router's own rule show up too, and Unblock takes them off it.
- This PC and the router can't be blocked, so you can't lock yourself out.

How it works and its limits:
- NetCheck keeps one firewall rule on the router, “NetCheck: blocked devices”, refusing internet (LAN → WAN) to a list of MAC addresses, and rewrites it only when the list changes. Changes use the router's rollback: if NetCheck can't confirm within 30 s, the router undoes them. The rule is deleted when nobody is blocked, because a rule with no MACs would block everyone.
- About 90% of this router's traffic runs through a hardware fast path that skips the firewall once a connection is running. A block refuses every new connection at once, but a video or download that's already playing can go on for a few minutes until the app reconnects.
- Wi-Fi stays connected and the device can still reach other devices at home. Per-device speed limits aren't possible on this router: the admin account has no traffic shaping, and the fast path would skip it anyway.
- Pauses and schedules are switched by NetCheck, so they change only while NetCheck runs. When this PC is off the router keeps the last list it got.
- A device using a private (randomized) MAC that changes it looks like a new device and escapes a block. Turn that off for your network on the device (iPhone: Wi-Fi > ⓘ > Private Wi-Fi Address; Android: Wi-Fi > network > Privacy > Use device MAC).

## Mobile link (5G NSA)
Your line is 5G NSA: a 4G anchor (band 20, 800 MHz) plus a 5G leg (n3, 1810 MHz). The router labels it "4G". NetCheck reads the router's own status endpoint every 15 s and shows:
- each leg's SINR, RSRP and RSRQ with grades, whether the 5G leg is paired (EN-DC), CQI, modulation and bandwidth;
- a 24-hour SINR chart, with periods of "4G only" shaded and events marked (5G leg dropped, 4G anchor changed cell);
- latency and packet loss compared between radio states (5G paired vs. 4G only, SINR above vs. below 0 dB);
- **Placement mode:** live readings every 2 s while you move the router. "Save this spot" averages the last 5 readings, and saved spots are ranked by SINR.

SINR is the number to optimize: below 0 dB, interference is as strong as the signal, so the tower uses slow modulation and resends data.

## Reliability & alerts
- **Outage log.** "Internet down" is recorded only when 1.1.1.1, 8.8.8.8 and an HTTPS check all fail while the router still answers. "PC lost the router" and "bad connection" (90 s+ of ≥50% loss or >400 ms) are logged separately. During an outage NetCheck samples every ~10 s, so start and end times are accurate.
- **Uptime %** over 24 h, 7 days and 30 days. Time NetCheck wasn't running, and time this PC was off the Wi-Fi, don't count.
- **Speed test history.** Every test is saved. Optional scheduled small tests, off by default, with the monthly data cost shown. They're skipped during outages and once the data plan is 90% used.
- **CSV exports** of outages and speed tests, ready to send to your ISP.
- **Windows notifications** for: internet down and back up, data plan at 80/95/100%, a new device on the Wi-Fi, a device using far more than usual, and optionally long stretches of bad connection. Each type can be turned on or off. Every alert is also listed in the page.
- **Router responsiveness chart.** The connection-table read is the expensive call, so NetCheck slows it down (up to every 60 s) when the router answers slowly and speeds back up when it recovers. The cheap whole-network counters stay on every 5 s.
- **Automatic recovery (off by default).** Restarts the router after 5–30 minutes of "Internet down" while the router still answers. Once per outage, at most every 2 hours, and logged and notified.
- **Router session recovery.** If the router forgets NetCheck's login, NetCheck logs in again by itself, with a backoff. It stops if the router rejects the saved password. If the router is unreachable at startup, it keeps retrying in the background.

See `ROADMAP.md` for what's next (5G NSA signal monitor, QoS throttling, Wi-Fi channel advisor).

## Optimize
**Analyze** runs read-only checks and ranks what to fix:
- **4G link quality**: latency, jitter and loss, with router placement tips.
- **Latency under load (bufferbloat)**: how much your ping rises while the line is busy. This is opt-in because it uses about 40 MB.
- **Metered connection**: whether Windows treats your 4G Wi-Fi as unlimited, plus how much Windows Update downloaded this month.
- **DNS**: benchmarks your current DNS, the router's upstream, Cloudflare, Google, Quad9 and AdGuard.
- **Packet size (MTU)**: path MTU test.
- **Windows TCP settings**: auto-tuning and receive-side scaling.
- **Wi-Fi adapter**: preferred band, roaming aggressiveness, transmit power.
- **Router health**: RAM, connection table, uptime.
- **Biggest data users** and **apps online on this PC**.
- **Big downloads**: the Windows Update (Delivery Optimization) cap and Steam's own download limit. Windows can only slow uploads, so download limits are set per app. If Windows Update has no cap, there's a one-click cap sized to keep the extra lag around 30 ms.
- **Upload cap for this PC**: a Windows QoS policy at 80% of your measured upload speed, so a big upload from this PC can't fill the line. Needs a speed test first.
- **Wi-Fi bands and channels**: how traffic splits between 2.4 and 5 GHz, and the quietest channels from this PC's scan of nearby networks. The scan needs Windows Location on. NetCheck never asks the router to scan, because that stalls this router.
- **Carrier NAT**: why port forwarding can't work on your line, and what to use instead.

Fixes are one click. Windows changes show a UAC prompt that you approve, and every change keeps its previous value in `data/optimizations.json`, so **Undo** restores it. The router restart asks for confirmation first.

## Insights & predictions (statistics + ML)
NetCheck samples latency, packet loss and whole-network throughput every 30 s (`quality` table). It also records hourly usage per device. Models retrain in the background every 5 minutes, and each one shows its status, how much training data it has and its accuracy in the **Models** table:

| Model | Method | Needs |
|---|---|---|
| Usage forecaster (next 24 h, end of billing period, data-plan run-out date) | Gradient boosting, quantile loss (10/50/90%), calendar and lag features. Until it has 48 h of history it uses the router's own average since boot. | 48 h |
| Latency anomaly detector (outages, loss bursts, spikes) | IsolationForest on latency, jitter, loss, the Wi-Fi hop and hour of day | 1 h (120 samples) |
| Load → latency (how much each Mb/s of traffic raises ping) | Huber robust regression | 60 samples incl. busy moments |
| Best hours to game or call | Latency distribution per hour of day | 6 hours of the day covered |
| Usage anomalies per device | Robust z-score against the same hour on other days | 24 h per device |
| Device behavior groups | KMeans on usage-pattern features | 4 devices with 3+ h |

Charts: hourly usage with the forecast band, latency and throughput timelines with incident markers, a 7-day day × hour heatmap, latency by hour of day, load-vs-latency scatter with the regression line, and device share (24 h / 7 days). Every chart has hover tooltips. Set your monthly data plan and billing day in the section header to get run-out predictions.

The models were checked on synthetic history with known answers:
- learned lag per Mb/s: 6.55 ms vs 6.0 ms true (R² 0.91);
- planted 4-minute outage and planted camera spike: both detected;
- peak hour and best/worst hours: correct;
- 24 h forecast: within about 10%.

`NETCHECK_DATA=<folder>` runs NetCheck on a different data folder (useful for demos).

## NetCheck Analyst (your figures explained in plain English)
The **Analyst** button (bottom right, or press `/`) opens a side panel that interprets NetCheck's own measurements. It is not a chatbot: it only talks about this network, runs entirely on this PC (nothing is sent anywhere), and never invents a number. Every figure in an answer is read from the same data the pages show, and each one can show how it was computed.

- **Briefing**: opening it on a page gives a plain summary of that page, plus *Things I noticed*: findings compared with your own normal (an outage, latency or data use well above usual, more 5G drops than usual, a data plan that will run out early, a device using far more than usual, a new device, a slow speed test).
- **Questions** in everyday words, with suggestions and autocomplete: *Why is it slow?* · *Is it my Wi-Fi or the internet?* · *What was the worst ping yesterday evening?* · *How often was latency above 200 ms today?* · *How much did the TV use this week vs last week?* · *Will my data last the month?* · *Why does 5G keep dropping?* · *When is the best time for video calls?* · *What is SINR?* Times ("tonight", "at 9pm", "between 8 and 10pm", "last week", "on Saturday"), devices (by name, even misspelled, or by kind: "the cameras"), worst/best/average/total, thresholds and comparisons are understood, and follow-ups like *and yesterday?* or *what about the TV?* keep the topic.
- **Explain** buttons on every chart and card say what it shows, read its current values and say what stands out and what to do.
- **Report**: a plain-language report for the past 7 days (connection, outages with times, data use, signal, what to do), to copy or download, for example for your provider.
- **When it isn't sure**, it asks *Did you mean…?* instead of guessing. *Not what you meant?* lets you pick the right topic, and it remembers that phrasing on this PC (`data/analyst_learned.json`).

How it understands: a small intent model (TF-IDF on words and letter fragments + logistic regression, scikit-learn) trained at startup on about 430 example phrasings in 27 topics, plus rules for times, devices, glossary words and follow-ups. Answers are written from the live figures with plain-English wording that uses the same limits as the rest of NetCheck, and reuse the explanations (SHAP, model cards) where they apply. `python -m netcheck.analyst.eval` measures it on phrasings it never trained on: currently 99% of topics right, 100% of off-topic questions refused, and all time and device test cases correct.

## Plain language (for people who aren't IT experts)
Every technical word and abbreviation in the dashboard and on the phone page (SINR, RSRP, ms, Mb/s, jitter, 5G NSA, MAC, median, SHAP and about 100 more) has a dotted underline the first time it appears in a card. Point at it, tap it or tab to it to read what it means in everyday words and, where it helps, what a good value is (for example *SINR: how clearly the router hears the tower over background noise; good: 13 dB or more*). Coloured dots say what their colour means. A tapped explanation stays open until you tap elsewhere, even while the card refreshes.

The **Help** page collects it all: what each page is for, every colour and sign, and the glossary with a search box. Experts can switch the underlines off there. The words, their explanations and the matching rules live in `netcheck/static/glossary.js`.

## Explanations (why the app says what it says)
Every model result and every verdict can show its reasons. Tree models use **SHAP** (`shap.TreeExplainer`, exact for tree ensembles); models that are already transparent show their own arithmetic.

Small **i** markers next to numbers say how each one is measured or calculated (hover, or focus with the keyboard). Every model also has a **model card** in Insights > Models: its inputs, training data, how often it updates, how its accuracy is measured and where it falls short.

| Where | What it explains | How |
|---|---|---|
| Insights > **Why this forecast?** | How much each input raised or lowered a forecast hour (pick an hour or click it on the chart), and which inputs the forecaster relies on most | SHAP on the gradient-boosting model. It works on a log scale, so each input is a factor: typical hour × factor × factor … = forecast. Before 48 h of history, the fallback formula with its numbers |
| Insights > **What's behind your lag** | Which conditions go with higher latency (traffic, Wi-Fi hop, 5G pairing, 4G/5G SINR, time of day, devices online): overall, right now in ms, and as extra latency by cause per hour, with a link to the fix | A median-latency gradient-boosting model, explained with SHAP. It reports its error on the newest 20% of samples, which it didn't train on, and shows nothing until it beats always guessing your usual latency by 5%. Time of day joins after 2 days of history |
| Insights > Why this forecast? (right side) | How the hour of day and the day of the week move the forecast on average | SHAP dependence |
| Insights > **Unusual activity**, latency chart markers | Which measurements made each incident stand out (packet loss, latency, jitter, Wi-Fi hop, time of day), compared with your normal values, and whether it would have looked normal with its top cause at its usual value | SHAP on the IsolationForest, plus a counterfactual check |
| Insights > **What makes latency unusual** | The same, over all unusual samples of the last 7 days | SHAP, 300-sample average |
| Insights > latency chart tooltip | The two biggest factors for each 5-minute point (or idle baseline + traffic + other causes before the drivers model is reliable) | Latency drivers SHAP, or the load → latency line |
| Insights > usage anomalies | z = (used − typical) ÷ usual spread, with the thresholds | Robust z-score arithmetic |
| Insights > **device groups**, Devices > device details | Which features put a device in its group, the next closest group, and why the group has its name | Each feature's share of the KMeans distance margin (exact) |
| Insights > best hours tooltip | Rank score = 90th-percentile latency + 20 per 1% loss | Ranking formula |
| Insights > Models | Which method explains each model | |
| Connection > **Why this verdict?**, Overview | Every check behind the connection verdict with its value and limits | Rule list (the verdict is the worst check) |
| Mobile signal > grades | What each grade means (for example fair = SINR 0 to 13 dB) | Thresholds |
| Mobile signal > Does the radio explain the lag? | How much of what moves your latency goes with the radio, and what it adds right now | Latency drivers SHAP |
| Devices > Type | Why a device got its type (name, open port, maker or private MAC) | The first identification rule that matched |
| Settings > Windows notifications | When each kind of alert fires | Alert rules |
| Overview > Internet | What adds latency right now | Latency drivers SHAP |
| Reliability > outage log | Why an incident got its kind | Detector rules |

SHAP is optional: without the `shap` package the models still run and the page leaves the SHAP parts out. Explanations and the latency drivers model add about 4 s to each background retrain (every 5 minutes), plus about 4 s the first time `shap` loads.

## How per-device data is measured
A PC on Wi-Fi can't see other devices' traffic, so NetCheck reads the router (OpenWrt ubus API):
1. Per-station Wi-Fi byte counters, if the router's driver provides them (yours doesn't: MediaTek `mtkwifi`).
2. Otherwise the router's connection table: byte growth of every internet connection, summed per device every 5 s, and capped by what the router's internet link actually carried in the same window. Download/upload is split ~90/10 because the table gives one total per connection.

Checked on this network: an 8 MB test download was credited as 8.82 MB to this PC while the router's link moved 8.81 MB.

## Files
- `netcheck/server.py`: API and background polling
- `netcheck/router.py`: router client; the "remember me" password is encrypted with Windows DPAPI in `data/router.cred`
- `netcheck/usage.py`: usage accounting (SQLite `data/netcheck.db`)
- `netcheck/analyst/`, `netcheck/static/analyst.js`: the Analyst (understanding questions, reading the data, writing answers, Explain, briefings, the report) and its side panel
- `netcheck/static/glossary.js`, `glossary.json`: plain-language explanations of every word, abbreviation and sign (shared with the Analyst), and the Help page
- `netcheck/explain.py`, `netcheck/static/xai.js`: explanations (SHAP and exact decompositions) and how the page shows them
- `netcheck/history.py`: 30-s quality samples, outage detector and log, uptime, speed-test history, router health, settings
- `netcheck/lan.py`, `netcheck/appctl.py`, `netcheck_service.pyw`: phone view (PIN, rules, listener), start at logon, quit, background launcher
- `netcheck/static/phone.html`, `pin.html`: phone page and PIN page
- `netcheck/wifiscan.py`: parses this PC's Wi-Fi scan and scores channels (2.4 GHz overlap, 5 GHz 80 MHz blocks, DFS)
- `netcheck/radio.py`: 4G/5G radio readings (parser, band math, grades), link events, radio-state vs. latency analysis
- `netcheck/notify.py`: Windows notifications (WinRT through Windows PowerShell, nothing to install) and the alert log
- `netcheck/scanner.py`, `conn.py`, `identify.py`, `dnsmini.py`: discovery and connection tests
- `netcheck/static/index.html`: the dashboard (Connection, Devices and Optimize pages, shared helpers)
- `netcheck/static/nav.js`, `overview.js`: page navigation, sidebar badges and the Overview page
- `netcheck/static/mobile.js`, `reliability.js`, `insights.js`, `app.js`: the Mobile signal, Reliability, Insights and Settings pages

External services used: ipinfo.io (public IP), api.macvendors.com (only the first 3 bytes of a MAC), speed.cloudflare.com (speed test, only when you click it).

Wi-Fi name/signal for this PC needs Windows Location turned on (Settings > Privacy & security > Location).
"# netcheck" 
