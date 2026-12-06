# Next features: plan

Planned 2026-12-06. Covers seven requests:
1. Radios, top devices and top apps widgets (from the reference screenshot)
2. A more inviting front page and a rework of the whole UI/UX
3. Router health
4. A 30-day traffic history, built into the weekly audit
5. Finding out why things keep crashing
6. Seeing where all your traffic goes
7. Blocking 80k+ ad and malware domains at DNS

## What I checked first (2026-12-06, read-only)

**What the router allows.** I read the router `admin` account's permission list (`session.access`) and made a few read-only calls:

- **DNS blocking is already half there.** The router has the OpenWrt **adblock** package installed. Its settings say `adb_enabled=1`, the backend is dnsmasq and downloads use curl. But no block-list sources are set, and `/tmp/dnsmasq.d/adb_list.overall` is **0 bytes**, so it blocks nothing. `admin` may change the `adblock` and `dhcp` settings and may restart services through `luci.setInitAction`.
- **What it allows for health readings:**

  | Reading | Source | Allowed? |
  |---|---|---|
  | Memory (total, free, available, cached, swap) | `system.info` | yes |
  | Uptime and load | `system.info` | yes |
  | Processes with CPU and memory | `luci.getProcessList` | yes |
  | Storage (`/overlay`, 20 MB free) | `luci.getMountPoints` | yes |
  | Kernel log (`dmesg`), system log (`logread`), temperature (`sensors`) | `file.exec` | no ("not supported"), even though they're on the permission list |
  | Files under `/proc` | `file.read` | no |

- **Router resources.** 657 MB RAM with about 312 MB available, 207 MB swap (unused), and `/tmp` (in RAM) has 325 MB free. A list of 80k–150k domains needs roughly 10–25 MB of dnsmasq memory, which fits.
- **Wi-Fi settings** (from `uci get wireless`):
  - 2.4 GHz `MyWiFi_2.4G`: Wi-Fi 6 at 40 MHz (`HE40`), channel `auto`.
  - 5 GHz `MyWiFi_5G`: Wi-Fi 6 at 160 MHz (`HE160`), channel `auto`.
  - A guest network exists but is off.
  - `auto` means the actual channel has to be read live. `iwinfo` is known to stall this router's API; `luci-rpc.getWirelessDevices` is allowed and needs one careful test.

**What NetCheck already has:**

| Data | Kept for | Notes |
|---|---|---|
| `usage_hourly` (per device + `WAN`) | forever (never pruned) | |
| `dest_hourly` (per device × service, bytes and connections) | 35 days | built by `behavior.py` from the connection table plus reverse DNS and known address blocks |
| `quality` | 90 days | |
| `radio` | 30 days | |
| `router_health` | 30 days | connection-table read time, failures, load, connections; no memory or uptime |
| Per-device live speed | — | in `/api/devices` |
| Device type and maker | — | in `identify.py` |

**Crash evidence so far:**
- **NetCheck's log** has only one repeated error: `ConnectionResetError` from Windows asyncio. It's harmless noise, not a crash.
- **13 gaps over 5 minutes** in sampling since 28 Nov, from 1 hour to 2.9 days. From the data alone they can't be told apart: PC asleep or off, NetCheck quit, or NetCheck crashed.
- **The router restarted today.** `system.info` uptime was 5.3 h at about 21:10. One restart was requested from the dashboard (log line), and today's outage log has "PC lost the router" at 15:11.
- **24 failed connection-table reads** in 5,203 health rows, the slowest at 15 s. So the router's API does stall at times.

---

## Order of work

| Phase | What | Why this order | Risk |
|---|---|---|---|
| **1. Start collecting** | Crash/stability tracking, router health readings, daily traffic rollup | History has to build up before charts and audits can show it, so this starts first | Low, read-only |
| **2. New views** | Router page (health, radios, restarts), Traffic page (where traffic goes), audit sections for traffic and stability | Uses the data from phase 1 | Low |
| **3. DNS blocking** | Configure the router's adblock, plus controls and checks | Changes the router for every device, so it needs your go-ahead and its own testing | Medium |
| **4. UI/UX rework** | New home page, navigation, design pass over every page | Designing last means it's built around all the new features instead of being redone twice. A mockup comes first, for your approval | Medium (large) |

Each phase ends usable and committed on its own.

---

## Phase 1: Start collecting

**Status: done 2026-12-06** (`netcheck/stability.py`, `netcheck/traffic.py`; `/api/stability`, `/api/router/health/full`,
`/api/traffic`; a Stability panel on the Reliability page). What it showed on the first run:
- **This PC is the main thing crashing.** It had 8 hard resets in 30 days (Kernel-Power 41). Seven had no blue screen: a freeze, power loss or a failed sleep/wake; one of those happened while going to sleep. One was a blue screen, `0x50` PAGE_FAULT_IN_NONPAGED_AREA (24 Nov), usually a driver or RAM. Worth checking: Windows Update / chipset and Wi-Fi drivers, sleep settings, `mdsched` (memory test), the power supply.
- **Every recording gap is now explained.** Of the 169 h not recorded: 96 h the PC was frozen or crashed, 36 h asleep, 35 h switched off, and 1.5 h NetCheck wasn't running. NetCheck itself hasn't crashed so far (tracked from now on).
- **The router** restarted once today. That was the restart requested from NetCheck at 15:11, not a crash. Its memory is fine (≈ 315 MB free of 657 MB, no swap in use) and its load sits at 8.3–8.5.
- **The router's process list is empty for `admin`** (like `dmesg`), so per-process tracking isn't possible on this firmware. Storage is captured (overlay ≈ 20 MB free).
- **Traffic:** the daily rollup has 6 days so far (per-service tracking started 30 Nov). Per-service bytes cover about 77% of the WAN counters on days that have both.

### 1a. Crash & stability tracking ("why things keep crashing")
Three things can "crash", and each needs its own evidence:

| What | How NetCheck will tell |
|---|---|
| **NetCheck itself** | A crash log (`data/crash.log`): `sys.excepthook`, `threading.excepthook` (a background loop that dies silently today) and `faulthandler` (hard crashes). A **heartbeat** row every minute plus a **clean-shutdown marker** written on Quit/Restart. At startup NetCheck compares the last heartbeat with the marker: clean stop, crash (no marker) or PC asleep/off. |
| **The PC** | Windows event log: Kernel-Power 42 (sleep), 107 (resume), 41 / EventLog 6008 (unexpected shutdown), 6006 (clean shutdown). Linux: `journalctl --list-boots`, plus systemd sleep entries. These explain most gaps. |
| **The router** | `system.info` uptime every minute. When uptime goes down, the router restarted at *now − uptime*. The cause is labelled with what NetCheck knows: requested from NetCheck or by automatic recovery, preceded by low memory / high load / API stalls, or no warning at all (power or firmware). The internet side is already logged (outages, 5G drops, cell changes). |

New table `stability_events (ts, source, kind, detail)`. Sources: netcheck, pc, router, link. Kinds: crash, clean_stop, sleep, resume, reboot, api_stall…

**Done when:** every gap in history has a label, and the Reliability page lists "router restarted 2× this week (1 requested, 1 unexpected after memory fell to 40 MB)".

### 1b. Router health readings
- **Every 60 s, one cheap `system.info` call.** Adds `mem_avail`, `mem_total`, `swap_used`, `uptime` and the 1/5/15-minute load to `router_health` (schema migration).
- **Every 10 min, the heavier calls.**
  - `luci.getProcessList`: top 5 processes by memory, to catch something growing.
  - `luci.getMountPoints`: overlay free space.
- Keep 30 days, like the other router tables.

### 1c. 30-day traffic history
- Keep `dest_hourly` 35 days (it already does) and `usage_hourly` as is.
- **New daily rollup `traffic_daily (day, mac, service, category, down, up, conns)`**, kept 400 days, so monthly and yearly views and audits stay fast and outlive the hourly detail.
- **Service categories:** video, social, gaming, messaging, cloud/backup, updates, web, other. A `category` field on each `SERVICES` entry in `behavior.py`.
- **Done when:** a 30-day query by device, service or category answers in under 50 ms.

---

## Phase 2: New views

**Status: done 2026-12-06** (Router page, Traffic page, audit sections; `netcheck/views.py`, `static/router.js`, `static/traffic.js`).
- **Health score:** 95/100 (good) right now. The one fair factor is 8 failed reads in 24 h.
- **Live channel and devices per band aren't available.** `luci-rpc.getWirelessDevices` answers quickly but empty, and `iwinfo assoclist` is empty too (MediaTek driver). So the Radios cards show each band's settings (Wi-Fi 6, 160 MHz on 5 GHz, 40 MHz on 2.4 GHz, channel auto) and live traffic per band from the interface counters.
- **Charts** use the validated categorical palette (`--cat-1..7`, fixed per category, everything else grey "Other"). Lines break where nothing was recorded instead of bridging the gap.
- **Audit:** "Traffic this week" and "Stability" sections, plus the KPIs *Unexpected router restarts* and *Data plan on track*. Weeks saved before keep their layout.
- **App icons:** coloured letter tiles for now. The brand icon set waits for your OK (question 3).

### 2a. Router page (new; groups everything about the box)
- **Health score** (good / fair / poor) from memory available, load, API response, failed reads, connection-table use and restarts in the last 7 days. Each factor shows its value and limit ("why", same style as the verdicts).
- **30-day charts:** memory available, load, API response time, connections. Restarts are marked on every chart.
- **Restarts log:** when, uptime before, likely cause.
- **Top processes** (memory), so a leak shows up.
- **Radios** (as in the screenshot):
  - per band: name, number of devices, channel, and width pills 20/40/80/160 with the active one highlighted
  - Wi-Fi standard (Wi-Fi 6 from `HE`)
  - **Live channel:** first test `luci-rpc.getWirelessDevices` once, off-peak, with a timeout, and watch router response. If it stalls the router like `iwinfo`, show the configured channel ("auto") plus the channel this PC sees in its own scan.
- **DNS blocking card** (phase 3) and the existing Router login card move here.

### 2b. Traffic page: "where all your traffic goes"
- **Range:** 24 h / 7 d / 30 d.
- **Flow view:** Internet → categories → services → devices, as a Sankey-style diagram. Click a service to see its devices, or a device to see its services.
- **Breakdown tables:** by service, by category and by device, each with share, bytes, and change vs the previous period.
- **Over time:** stacked daily bars by category for 30 days; hour-of-day heat strip.
- **New this period:** services a device talked to for the first time (from `svc_seen`).
- **Honest gaps:** the "unnamed" share is shown, and so is the coverage note. Per-device numbers are 95% of WAN, because of the router's hardware offload.
- **Top devices now** and **Top apps** (as in the screenshot) also appear here, live.

### 2c. Widgets from the screenshot
- **Top devices (download speed now):** the 8 fastest devices from the existing live rates. Each shows a device icon (OS/maker: Windows, Apple, Android brands, TV, console…), its speed, and a small badge for the app that's busiest on it right now.
- **Top apps (devices connected to each):** services seen in the last 10–15 minutes, ranked by number of devices, then bytes. Each shows a service icon and "N devices".
- **Icons:** a bundled set of about 60 monochrome SVG brand icons from **Simple Icons** (CC0), stored in `static/icons/`. That covers common services (Google, YouTube, Instagram, WhatsApp, TikTok, Netflix, Steam, GitHub, iCloud, Microsoft, Spotify…) and device makers. Anything else gets a coloured letter tile. Icons are never fetched from the internet while the app runs (privacy, works offline). *Bundling means downloading the icon files once, which needs your OK.*

### 2d. Audit integration
- **New section "Traffic & capacity" in the weekly report and PDF:**
  - data this week vs last week and vs the 4-week average
  - a 30-day daily chart, with this week highlighted
  - top 5 devices and top 5 services with share and change
  - busiest hour
  - new services seen this week
  - usage spikes
  - data-plan burn and forecast
- **New scored KPI "Data plan on track"**, only when a plan is set on Insights: projected use by the billing date ≤ the plan.
- **New section "Stability":**
  - router restarts (requested vs unexpected)
  - NetCheck crashes, clean stops and PC sleep time (explains the coverage figure)
  - API stalls
- **New KPI "Unexpected router restarts"**, target 0, warning 1 per week.
- Saved (frozen) weeks keep their old layout; new weeks get the new sections.

---

## Phase 3: DNS blocking of 80k+ ad/malware domains

**Status: done and switched on 2026-12-06** (`netcheck/dnsblock.py`, `/api/dnsblock`, card on the Router page).
- **What the router turned out to have:** adblock 4.1 (`adblock.sources.gz`, whitelist/blacklist file names). Its catalogue, runtime status and allowlist under `/etc/adblock` can't be read or written by `admin`. UCI writes to `adblock`, `luci.setInitAction` (adblock and cron restarts) and the root crontab are allowed. `file.exec` isn't supported.
- **Before:** every test ad domain resolved. **After:** 5/5 test ad domains return NXDOMAIN, 4/4 normal sites resolve. The list is 10.1 MB, about 337,000 domains (estimated from its size).
- **Router impact:** free memory 296 → 217 MB of 627. Load (8.3) and lookup times unchanged.
- **Daily refresh:** a tagged line in the router's crontab (it was empty before). The edit refuses to write if the crontab couldn't be read, so other jobs can't be lost.
- **Left out on purpose:** *Force router DNS* is off by default, and there's no adult-content list until you answer question 2. Per-query stats aren't possible (no `logread`). There's no allowlist (the file isn't writable); pausing covers broken sites.

**Approach:** turn on the router's own **adblock** package. It's already installed, enabled and empty. Blocking then works for every device, even while the PC is off. That rules out running a DNS server on the PC, which only works while the PC is on.

1. **Check first (read-only):**
   - adblock version
   - its source catalogue (`/etc/adblock/adblock.sources`, if `file.read` allows it)
   - whether the allowlist and blocklist files are writable (for adblock 4.x they're files under `/etc/adblock/`, which may not be on the `file.write` list)
   - whether the router can reach the list servers
2. **Configure through UCI:**
   - `adb_sources`: a preset that adds up to about 80k–150k domains
     - Ads & trackers: AdGuard, AdAway, Disconnect, yoyo
     - Malware & phishing: URLhaus, Phishing Army
     - optional extra categories
   - `adb_forcedns` (redirect devices that hard-code another DNS server to the router)
   - daily refresh via `adb_trigger`
   - then `luci.setInitAction("adblock", "restart")`
3. **Verify, without trusting the router's word:**
   - the list file size and domain count
   - from the PC, ask the router's DNS for a test ad domain (e.g. `doubleclick.net`): it should come back blocked (`0.0.0.0` / NXDOMAIN), while a normal domain still resolves
   - run with `uci apply` rollback, like the firewall rule, so a broken config reverts by itself
4. **Controls** (Router page → DNS blocking card):
   - on/off and preset choice
   - "pause 10 minutes" (adblock `suspend` / `resume`)
   - allowlist: domains that must never be blocked, for when a site or app breaks
   - list size and last update
5. **What it can't do here:**
   - **Per-query stats** ("1,234 blocked today") need dnsmasq's query log. `logread` isn't available to `admin`, so stats are limited to list size and spot checks unless query logging to a readable file turns out to be possible.
   - **Devices using encrypted DNS** (Android Private DNS, Chrome or iOS secure DNS, iCloud Private Relay) bypass any router DNS blocking. NetCheck will say so, and `adb_forcedns` only catches plain DNS on port 53.
6. **Fallback,** if adblock can't be configured with `admin`'s rights: put the list in dnsmasq's `confdir` (`/tmp/dnsmasq.d`, the directory adblock uses) through `file.write`, if allowed, and restart dnsmasq. Otherwise, document what's needed.

**Needs your go-ahead before anything is changed** (every device on the Wi-Fi is affected). It can be switched off again in one click.

---

## Phase 4: Front page and UI/UX rework

**Status: done 2026-12-06** (mockup approved: https://claude.ai/artifact/TSDyLaRpTjj7nfdEwz9pAw).
- **New home page** (`static/overview.js`, `/api/home` in `server.py`, status logic in `views.home_status`): status sentence, health ring, needs attention, today, top devices / apps, radios, summary cards, quick actions. The first load reads the event log (about 5 s); the background loop keeps that warm, so later loads take milliseconds.
- **Grouped navigation** (`static/nav.js`): Home, Internet (Connection, Mobile signal, Reliability, Optimize), Devices, Traffic, Router, Reports (Audit, Insights), Help, Settings. Old addresses still work; group badges show their most urgent page.
- **Phone:** a bottom tab bar with four groups and a *More* sheet; the Analyst button sits above it.
- **Design pass:** rounder cards, line-drawn device icons (`NC.deviceIcon`) instead of emoji on Home, Devices and Traffic. Light and dark both use the same tokens.
- **Brand icons (added after your OK):** 67 logos from Simple Icons 16.40.0 (CC0) in `static/brand-icons.js`, used on Home and Traffic, with brand badges on device tiles. They're path data only, validated on import. Microsoft, Xbox, Amazon/AWS and LinkedIn stay letter tiles (not in the set).
- **Not done:** the separate phone-view page (`/m`) still has its old layout.

**Process:** an interactive mockup of the new home page and navigation comes first (published as a private page for you to review). Then a short round of your feedback, then the build, page by page.

**Home page ("is everything OK, and what's happening?"):**
- **Hero:** one big plain-language status ("Internet is good" / "Slow right now" / "Down since 14:21") with an overall health ring. The ring combines internet, Wi-Fi, mobile signal and router.
- **Today strip:** data used, devices online, uptime, ads blocked (phase 3).
- **Live widgets:** Top devices, Top apps, Radios (from phase 2).
- **Cards that lead somewhere:** last week's audit grade, router health, data plan, recent alerts.
- **Quick actions:** speed test, block or pause a device, pause ad blocking, reboot router.
- **Calm by default:** problems rise to the top, and everything else stays quiet.

**Navigation:** fewer, clearer groups.

| Group | Contents |
|---|---|
| Home | the new home page |
| Internet | Connection, Mobile signal, Reliability |
| Devices | devices and their control |
| Traffic | new (phase 2) |
| Router | health, radios, DNS blocking, login (new) |
| Reports | Audit, Insights, Analyst |
| Settings, Help | as today |

Each group uses tabs inside instead of more sidebar items.

**Design pass on every page:**
- one card anatomy (title, one-line meaning, main number, detail on demand)
- consistent empty, loading and error states
- device and app icons everywhere a device or service is named
- fewer simultaneous colours, with the colours reserved for meaning
- motion only for state changes
- phone layout parity (the `/m` page gains the new widgets)
- **Performance:** one `/api/home` endpoint replaces the 6–8 requests the Overview makes every few seconds today.
- **Accessibility:** keyboard paths, contrast in both themes, reduced motion. This keeps the current standard.

---

## Questions for you
1. **What keeps crashing?** The router restarting by itself, NetCheck stopping, the internet dropping, or a specific device or app? Phase 1a covers all of them; knowing which one matters most decides what gets looked at first.
2. **Block-list strength:** ads + trackers + malware as the default. Should adult content (or anything else) be an option?
3. **Brand icons:** OK to download the Simple Icons set (CC0, about 60 SVGs) once into `static/icons/`?
4. **UI rework:** mockup first, as planned, or straight to building?
