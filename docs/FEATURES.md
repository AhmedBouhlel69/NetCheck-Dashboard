# NetCheck features

The detailed reference for everything NetCheck does. For installation and an overview, see the [README](../README.md).

> Numbers such as memory use, list sizes and coverage were measured on the author's development setup: a Windows PC and an OpenWrt 21.02 router with a MediaTek-based 5G NSA modem. Your router may differ, and where a limit is router-specific this document says so.

- [Pages and navigation](#pages-and-navigation)
- [Device monitoring & control](#device-monitoring--control)
- [Mobile link (5G NSA)](#mobile-link-5g-nsa)
- [Reliability & alerts](#reliability--alerts)
- [Ad & malware blocking](#ad--malware-blocking)
- [Stability](#stability)
- [Traffic history](#traffic-history)
- [Weekly audit (SLA & QoS)](#weekly-audit-sla--qos)
- [Optimize](#optimize)
- [Insights & predictions](#insights--predictions)
- [NetCheck Analyst](#netcheck-analyst)
- [Plain language](#plain-language)
- [Explanations](#explanations)
- [How per-device data is measured](#how-per-device-data-is-measured)

## Pages and navigation
The sidebar has eight groups: Home, Internet, Devices, Traffic, Router, Reports, Help and Settings (on a phone: a bottom bar with Home, Internet, Devices, Traffic and *More*). On wide windows the open group's pages are listed under it in the sidebar. Every page keeps its own address, so the back button and bookmarks work (for example http://127.0.0.1:8765/#reliability), and a group opens on the tab you used last. Busy pages are split into tabs with their own addresses (for example `#insights/lag`, `#traffic/breakdown`, `#reliability/stability`): Internet, Devices, Traffic, Router, Reports, Help and Settings each show one focused set of cards at a time.
- **Home**: the status in one plain sentence ("Internet works, but it's jumpy right now") with ping, jitter, loss and the Wi-Fi hop, and a health ring made of four parts (Internet, Wi-Fi, mobile signal, router). Below it:
  - what needs attention (an outage, packet loss above the audit target, unexpected router restarts, a data plan that won't last)
  - today's data, devices online, 24-h uptime and ad blocking
  - top devices and top apps right now, and the Wi-Fi radios
  - last week's audit grade, router health, the billing period and the latest alert
  - quick actions
  It loads from one request (`/api/home`); the slow parts are cached on the server.
- **Internet** (tabs): **Connection** (check, the last 24 hours of ping and loss, data used this month), **Live monitor** (four pings a second to the router and 1.1.1.1, pushed to the page as each reply comes back: ping, Wi-Fi hop, jitter, loss, call quality (MOS), DNS and HTTPS time, this PC's throughput, what the connection is good enough for right now and whether trouble is the Wi-Fi or beyond the router; it runs only while the tab is open, about 2 MB of mobile data an hour), **Speed test** (a live dial fed by the real byte counter; download, upload, ping, jitter and how much the line lags while it is busy, with every earlier test), **Router login**, **Mobile signal** and **Signal history** (the 5G NSA link, placement mode), **Outages & alerts**, **Stability**, **Optimize** (analyze and one-click fixes).
- **Devices**: every device on the Wi-Fi, its data use, what it talks to, and control over its internet.
- **Traffic**: where the traffic goes. Top devices by speed and top apps by number of devices right now; a flow from categories to apps to devices; day-by-day bars by category; tables by category, device and app with the change vs the period before; apps a device used for the first time. Today, 7 or 30 days.
- **Router**: the router's health score (with the reason for each factor), ad & malware blocking, its radios (band, Wi-Fi standard, channel width, live traffic per band), 30-day memory / load / response charts and every restart with its cause.
- **Reports** (tabs): **Audit** (the weekly report card and its PDF, split into Audit, Scorecard, Latency & incidents, Traffic & stability and Week by week) and **Insights** (Forecast, Lag & latency, Usage patterns, Devices & models; the data plan is set on Forecast).
- **Settings** (tabs): NetCheck app (start with Windows, phone view with a QR code, restart and quit), Notifications and Appearance.
- **Help** (tabs): Guide (a map of every page), Colours & signs, and Words: a searchable glossary.


The browser tab shows trouble even when it's in the background: the icon gets a red dot and the title starts with “Internet down” (amber for a bad connection or a router restart, grey when NetCheck itself stopped answering). Clicking a Windows notification opens the page it's about. The top bar shows the state of the internet in one pill (the Home verdict with ping and loss; click it for the connection check), a search box (Ctrl K) that jumps to any page or device, and the live line rate with the last 10 minutes of download beside it (the server keeps them, so it is full when you open the page). **Reboot router** is the round power button at the top right (shown while NetCheck is logged in to the router); while the router restarts, a ring fills around it and the top bar counts down. **Restart NetCheck** and **Quit** are under Settings.

Badges show what needs a look. Each sidebar group shows the most urgent badge of its pages, and the tabs show each page's own: a word (Problem, Issue or Check) on Connection or Mobile signal when the check or the signal isn't good, shrinking to a dot where only an icon fits, the number of devices online, “down” during an outage, the number of Optimize findings, and “live” while placement mode runs.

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
- About 90% of the development router's traffic runs through a hardware fast path that skips the firewall once a connection is running. A block refuses every new connection at once, but a video or download that's already playing can go on for a few minutes until the app reconnects.
- Wi-Fi stays connected and the device can still reach other devices at home. Per-device speed limits aren't possible on the development router: the admin account has no traffic shaping, and the fast path would skip it anyway.
- Pauses and schedules are switched by NetCheck, so they change only while NetCheck runs. When this PC is off the router keeps the last list it got.
- A device using a private (randomized) MAC that changes it looks like a new device and escapes a block. Turn that off for your network on the device (iPhone: Wi-Fi > ⓘ > Private Wi-Fi Address; Android: Wi-Fi > network > Privacy > Use device MAC).

## Mobile link (5G NSA)
A 5G NSA line is a 4G anchor (for example band 20, 800 MHz) plus a 5G leg (for example n3, 1810 MHz). Some routers label it "4G". NetCheck reads the router's own status endpoint every 15 s and shows:
- each leg's SINR, RSRP and RSRQ with grades, whether the 5G leg is paired (EN-DC), CQI, modulation and bandwidth;
- a 24-hour SINR chart, with periods of "4G only" shaded and events marked (5G leg dropped, 4G anchor changed cell);
- latency and packet loss compared between radio states (5G paired vs. 4G only, SINR above vs. below 0 dB);
- **Placement mode:** live readings every 2 s while you move the router. "Save this spot" averages the last 5 readings, and saved spots are ranked by SINR.

SINR is the number to optimize: below 0 dB, interference is as strong as the signal, so the tower uses slow modulation and resends data.

## Reliability & alerts
- **Outage log.** "Internet down" is recorded only when 1.1.1.1, 8.8.8.8 and an HTTPS check all fail while the router still answers. "Wi-Fi link lost" and "bad connection" (90 s+ of ≥50% loss or >400 ms) are logged separately. During an outage NetCheck samples every ~10 s, so start and end times are accurate.
- **Uptime %** over 24 h, 7 days and 30 days. Time NetCheck wasn't running, and time this PC was off the Wi-Fi, don't count.
- **Speed tests.** Every test is saved on the Speed test page, with its ping, jitter and lag under load, and the history and comparison beside it. Optional scheduled small tests, off by default, with the monthly data cost shown. They're skipped during outages and once the data plan is 90% used.
- **CSV exports** of outages and speed tests, ready to send to your ISP.
- **Desktop notifications** (Windows toasts, or `notify-send` on Linux) for: internet down and back up, data plan at 80/95/100%, a new device on the Wi-Fi, a device using far more than usual, the weekly audit, and optionally long stretches of bad connection. Each type can be turned on or off. Every alert is also listed in the page.
- **Router responsiveness chart.** The connection-table read is the expensive call, so NetCheck slows it down (up to every 60 s) when the router answers slowly and speeds back up when it recovers. The cheap whole-network counters stay on every 5 s.
- **Automatic recovery (off by default).** Restarts the router after 5–30 minutes of "Internet down" while the router still answers. Once per outage, at most every 2 hours, and logged and notified.
- **Router session recovery.** If the router forgets NetCheck's login, NetCheck logs in again by itself, with a backoff. It stops if the router rejects the saved password. If the router is unreachable at startup, it keeps retrying in the background.

## Ad & malware blocking
The router blocks ad, tracker and malware domains for every device, even while this PC is off. It uses the router's own adblock package, which was installed but had no lists. NetCheck sets it up and checks it:
- **Lists:** *Ads, trackers and malware* (AdGuard DNS filter, AdAway, Disconnect, Peter Lowe, URLhaus, Phishing Army), about 337,000 domains. *Strict* adds StevenBlack, OISD basic and tracking lists. They're refreshed daily at 04:30 by one tagged line in the router's crontab.
- **How it's applied:** a UCI change with the router's rollback safety net, then a restart of adblock. Downloading takes about a minute.
- **How it's checked:** NetCheck asks the router's DNS from this PC for known ad domains (they should come back blocked) and normal sites (they should resolve). *Test now* repeats it.
- **Controls:** on/off, choice of lists, *Force router DNS* (catches devices that use another plain DNS server), pause for 30 min or 2 h (resumed automatically, also after NetCheck was off), update lists now.
- **Limits on the development router:** `admin` can't edit adblock's allowlist file, so a broken site means pausing rather than allowlisting it. Encrypted DNS (Android Private DNS, Chrome/iPhone secure DNS, iCloud Private Relay) gets around any router-level blocking. With the list loaded, the development router (627 MB RAM) had about 80 MB less free memory; its load and lookup times didn't change.

## Stability
A gap in the history can mean four different things, and NetCheck labels each one (`/api/stability`). The Stability tab (Internet → Stability) shows router restarts and NetCheck's own crashes; the PC-side events below are recorded but are no longer shown on the dashboard or in the audit page:
- **NetCheck itself.** Uncaught errors in any thread and hard crashes are written to `data/crash.log`. A heartbeat every minute plus a clean-shutdown marker (Quit, Restart, Ctrl+C) show whether the last run crashed, was killed, or went down with the PC.
- **The PC.** Sleep, resume, shutdown, boot and unexpected shutdowns, with the blue-screen code if there was one. These come from the Windows System event log (journalctl on Linux) and need no admin rights.
- **The router.** Its uptime is read every minute; a restart is labelled *requested* (Reboot button or automatic recovery), *on its own after strain* (low memory, high load, failed reads just before), or *on its own with no warning*.
- **Every gap in the 30-s samples** gets a cause: PC asleep, PC off, PC froze/crashed, NetCheck closed, NetCheck stopped unexpectedly, or not running.

Router health now also records memory available, swap, uptime and the 5/15-minute load (`/api/router/health/full`, 30 days), plus storage every 10 minutes.

## Traffic history
`traffic_daily` rolls `dest_hourly` up to one row per day, device and service, with a category (video & music, social, messaging & calls, gaming, Google/Apple/Microsoft, content networks, other websites…). It's kept 400 days; `usage_daily` does the same for per-device download/upload. `/api/traffic?days=30` gives totals by category, service and device, a daily series, the change vs the previous period, and how much of the WAN total the per-service numbers cover (about 77%: the router's hardware offload hides the rest).

## Weekly audit (SLA & QoS)
A report card for each week (Monday to Sunday, ISO week such as `2026-W49`), built only from what NetCheck already records.
- **KPIs, each with a target and a warning limit** (editable under **Targets**; defaults below). Met = full weight, close = half, missed = 0; the weighted share is the score, graded A ≥ 90, B ≥ 80, C ≥ 70, D ≥ 60, F below. **SLA met** needs every KPI tagged SLA to be met.
  - Service level: availability ≥ 99.5% (SLA), outages of 60 s or more ≤ 3, MTTR ≤ 5 min (SLA), longest outage ≤ 15 min, MTBF ≥ 48 h, bad-connection time ≤ 1%.
  - Quality of service: median latency ≤ 80 ms (SLA), 95th-percentile latency ≤ 200 ms, jitter ≤ 30 ms, packet loss ≤ 1% (SLA), samples meeting the QoS class (≤ 150 ms, ≤ 30 ms jitter, no loss) ≥ 95%, voice-call MOS (ITU-T G.107 E-model) ≥ 3.6.
  - Router & Wi-Fi: Wi-Fi hop p95 ≤ 10 ms, router response p95 ≤ 2 s, failed router reads ≤ 2%, connection-table peak ≤ 70%.
  - Mobile radio: 5G leg attached ≥ 80%, 4G and 5G median SINR ≥ 5 dB, 5G drops ≤ 5 a day.
  - Monitoring coverage ≥ 90% (not scored: it says how much of the week was watched).
- **Traffic & stability sections** (weeks from 6 Dec on): data this week vs last week and the 4-week average (only fully recorded weeks), a 30-day daily chart, top devices and apps, new apps, usage spikes, data-plan projection; router restarts with their cause, NetCheck crashes, time not recorded and why (PC events are recorded but hidden from the page). Two more scored KPIs: *Unexpected router restarts* (target 0) and *Data plan on track* (projected use ≤ the plan; only when a plan is set).
- **On the Audit page** the report is split into tabs: Audit (score, findings, actions), Scorecard (every KPI and the day-by-day table), Latency & incidents, Traffic & stability, and Week by week, which charts every saved week's score.
- **Also in the report**: comparison with the week before, day-by-day table, latency by hour of day, latency/loss with 5G attached vs 4G only, incident log, traffic and capacity, plain-language findings and recommended actions.
- **PDF** (A4, `/api/audit/report.pdf?week=…`), made by printing the report with headless Microsoft Edge (Chrome as a fallback), so nothing extra to install. Also the report as a web page (`/api/audit/report.html?week=…`) and a **CSV** of the scorecard (`/api/audit/report.csv?week=…`).
- **Frozen weeks.** Early on Monday NetCheck generates last week's audit, saves it in `audit_reports` and sends a notification (“The weekly router audit is ready”, can be turned off). A saved week stays as it was even after the raw radio and router rows (kept 30 days) are gone; **Recalculate** rebuilds it with the current targets from whatever raw data is left.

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
- **Wi-Fi bands and channels**: how traffic splits between 2.4 and 5 GHz, and the quietest channels from this PC's scan of nearby networks. The scan needs Windows Location on. NetCheck never asks the router to scan, because that stalls the development router.
- **Carrier NAT**: why port forwarding can't work on your line, and what to use instead.

Fixes are one click. Windows changes show a UAC prompt that you approve, and every change keeps its previous value in `data/optimizations.json`, so **Undo** restores it. The router restart asks for confirmation first.

## Insights & predictions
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

## Assistant

The **Assistant** button in the bottom-right corner opens Interpreter or Analyst.

### Interpreter

Choose a chart, several charts or **Entire page** to start a conversation. Interpreter captures the readings once so the values stay the same as you ask follow-up questions. Select a citation to view the original measurements. Refreshing the snapshot, changing the selection or leaving Interpreter starts a new conversation.

- Ask in your own words. NetCheck grades every reading in the snapshot and notes anything unusual, such as a ping spike, packet loss or outages. Questions about the whole connection (“Is my connection OK?”, “Anything weird?”, “Should I be worried?”, “Any drops?”) are answered from all of these readings, not just the closest one. A rating answer also mentions a spike that the median hides.
- Ask whether the connection suits an activity (“Good enough for gaming?”, “Can I do Zoom calls?”, “Will Netflix buffer?”). Each activity is judged on the readings that matter for it. Streaming needs a speed test, because usage charts can't show what the line can carry.
- Follow-ups use the conversation so far: “Tell me more” adds something not yet said, “Explain like I'm 5” rephrases the last answer in plain words, “What about the other one?” moves to the next reading, and repeated questions never get a word-for-word repeat. Interpreter also replies to greetings and thanks, and says when a reading you ask about is not in the snapshot.
- NetCheck writes each answer from the measurements. When Qwen 2.5 1.5B is on, it classifies questions the built-in patterns don't recognise and may reword the answer. That wording is shown only if every rating, number, time and topic in it matches NetCheck's version and it adds no causes or advice. Otherwise NetCheck's own wording is shown.
- Ask “Is that good?”, “Why?” or “What should I check next?” to follow up on a reading. Interpreter uses the dashboard's rating thresholds where available. For traffic, rankings and other charts without a quality rating, it compares readings with the selected baseline or explains which information is missing. Exact comparisons and fallback answers are labeled **NetCheck · Measurements**.
- **Investigate** checks stored network history from five minutes before a selected measurement to two minutes after it, stopping at the snapshot time. These samples can be less frequent than the live measurements. Ask about nearby jitter, the recorded findings or the checks Qwen selected. The investigation is saved locally. The conversation stays in the dashboard tab.
- Qwen can choose the order of a limited set of read-only investigation checks. NetCheck rules determine causes and confidence. If the local model is unavailable or switched off, the checks run in a predefined order and the readings remain available.

## NetCheck Analyst

Choose **Assistant → Analyst** or press `/` to open the existing network analysis panel. It works on this PC and can show how it calculated the figures in an answer.

- **Briefing**: opening it on a page gives a plain summary of that page, plus *Things I noticed*: findings compared with your own normal (an outage, latency or data use well above usual, more 5G drops than usual, a data plan that will run out early, a device using far more than usual, a new device, a slow speed test).
- **Questions** in everyday words, with suggestions and autocomplete: *Why is it slow?* · *Is it my Wi-Fi or the internet?* · *What was the worst ping yesterday evening?* · *How often was latency above 200 ms today?* · *How much did the TV use this week vs last week?* · *Will my data last the month?* · *Why does 5G keep dropping?* · *When is the best time for video calls?* · *What is SINR?* Times ("tonight", "at 9pm", "between 8 and 10pm", "last week", "on Saturday"), devices (by name, even misspelled, or by kind: "the cameras"), worst/best/average/total, thresholds and comparisons are understood, and follow-ups like *and yesterday?* or *what about the TV?* keep the topic.
- **Explain** buttons on every chart and card say what it shows, read its current values and say what stands out and what to do.
- **Report**: a plain-language report for the past 7 days (connection, outages with times, data use, signal, what to do), to copy or download, for example for your provider.
- **When it isn't sure**, it asks *Did you mean…?* instead of guessing. *Not what you meant?* lets you pick the right topic, and it remembers that phrasing on this PC (`data/analyst_learned.json`).

How it understands: a small intent model (TF-IDF on words and letter fragments + logistic regression, scikit-learn) trained at startup on about 430 example phrasings in 27 topics, plus rules for times, devices, glossary words and follow-ups. Answers are written from the live figures with plain-English wording that uses the same limits as the rest of NetCheck, and reuse the explanations (SHAP, model cards) where they apply. `python -m netcheck.analyst.eval` measures it on phrasings it never trained on: currently 99% of topics right, 100% of off-topic questions refused, and all time and device test cases correct.

## Plain language
Every technical word and abbreviation in the dashboard and on the phone page (SINR, RSRP, ms, Mb/s, jitter, 5G NSA, MAC, median, SHAP and about 100 more) has a dotted underline the first time it appears in a card. Point at it, tap it or tab to it to read what it means in everyday words and, where it helps, what a good value is (for example *SINR: how clearly the router hears the tower over background noise; good: 13 dB or more*). Coloured dots say what their colour means. A tapped explanation stays open until you tap elsewhere, even while the card refreshes.

The **Help** page collects it all: what each page is for, every colour and sign, and the glossary with a search box. Experts can switch the underlines off there. The words, their explanations and the matching rules live in `netcheck/static/glossary.js`.

## Explanations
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
1. Per-station Wi-Fi byte counters, if the router's driver provides them (some drivers, such as MediaTek `mtkwifi`, don't).
2. Otherwise the router's connection table: byte growth of every internet connection, summed per device every 5 s, and capped by what the router's internet link actually carried in the same window. Download/upload is split ~90/10 because the table gives one total per connection.

Checked on the development network: an 8 MB test download was credited as 8.82 MB to this PC while the router's link moved 8.81 MB.
