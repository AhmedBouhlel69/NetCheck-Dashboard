# NetCheck roadmap

Your line is **5G NSA Option 3**: a 4G (LTE) anchor plus a 5G (NR) leg on the 4G core, so the router labels it "4G".
Revised 2026-11-27 after checking live data and what the router's `admin` account is allowed to read.

## What the checks showed
- **NetCheck's router session had died** ("Access denied"). The app never logged back in, so per-device tracking silently stopped and the page said "Router busy" instead. A second login doesn't end the first, so the session expired on the router's side, probably while the router was unresponsive.
- **Router load stays around 8.2** (1/5/15-minute averages) even with NetCheck not polling. NetCheck isn't the cause. That load is common on MediaTek modem platforms and isn't necessarily CPU.
- A connection-table read takes about 0.1 s when the router is healthy (195 entries, table limit 16384).
- In the first ~50 minutes of history, packet loss to the internet averaged 2.2%, while the Wi-Fi hop to the router stayed at about 1 ms. The loss is on the mobile side.
- Your WAN address is carrier NAT (10.x), so port forwarding isn't possible.
- `admin` **can** read: connection table, interface counters, `iwinfo.scan/info`, process list, realtime stats, conntrack counters (`file.read`), and can restart the router.
  `admin` **can't** read: radio and signal data (`ril.ril_request`), the system log, DNS metrics, mDNS hosts, `/proc/stat`.

## Phase 1: reliability (done 2026-11-28)
1. **Router session auto-recovery.** Log back in when the router says "Access denied", with a backoff, and show the real reason instead of "Router busy".
2. **Adaptive polling.** Keep the cheap whole-network counters on 5 s. Run the expensive connection-table read on its own cadence, slowing to 60 s when the router answers slowly and speeding back up when it recovers. Record router health (load, poll time, connection count) and chart it.
3. **Outage log and uptime.** A deterministic outage detector (confirmed with a second target and HTTPS), saved to the database. Separates "internet down" from "this PC lost the Wi-Fi" and "degraded". Shows uptime % over 24 h, 7 d and 30 d.
4. **Speed test history.** Save every test. Optional scheduled small tests (off by default, data estimate shown). CSV export of outages and speed tests for the ISP.
5. **Windows notifications.** Internet down and back up, data plan at 80/95/100%, new device on the Wi-Fi, a device using far more than usual. Each can be turned on or off, and there's a log in the page.
6. **Labels.** "4G" becomes "mobile link (5G NSA)", with placement tips for both the 4G anchor and the 5G leg.

## Phase 2: 5G NSA link monitor (done 2026-11-28)
- **Source:** the router's web interface, vendor LuCI endpoint `admin/status/get_sim_detail` (same `admin` login, about 0.2 s per call). NetCheck logs in to the web page itself with the saved login and drops the SIM/device IDs it also returns.
- **Your link:** 4G anchor on **B20 (800 MHz)**, 5G leg on **n3 (1810 MHz)**, 10 + 10 MHz. On 2026-11-28 around midnight both legs had SINR between −8 and 0 dB (poor), CQI 8–13 and QPSK/16QAM modulation.
- **Router quirk:** its PCI fields rotate between readings of the same cell, so handovers are detected from the cell ID only.
- **Mobile link card:** both legs with grades, a 24-hour SINR chart with "4G only" shading and events, 5G drops and cell changes, and latency/loss compared across radio states.
- **Placement mode:** live readings every 2 s, saved spots ranked by SINR.
- **Tags:** speed tests and outages show the link state at the time. Optimize's link check uses the live readings.
- **Still open:** a 5G-on vs 4G-only comparison would need the router's network-mode setting. The vendor endpoints for this exist (`lock_band`, `switch_flight_mode`), but changing them is a radio setting, so it needs your explicit go-ahead.

## Phase 3: optimizations (done 2026-11-28, revised after checking what's possible)
- **Download limits.** Windows QoS can only slow *uploads*, so download limits have to live in each app. Optimize now reports Windows Update's Delivery Optimization cap (already about 0.1 Mb/s on this PC) and Steam's own limit (none set). When Windows Update has no cap, it offers a one-click cap (`Set-DOMaxBackgroundBandwidth`, with undo), sized from the load-to-latency model.
- **Upload cap for this PC.** A Windows QoS policy "NetCheck upload cap" at 80% of the measured upload speed, with apply and undo. It needs a speed test first.
- **Wi-Fi bands and channels.** Shows the 2.4/5 GHz traffic split (most traffic is on 2.4 GHz). Channel advice comes from the PC's own scan, which needs Windows Location on. It never uses `iwinfo` on this router, because that stalls the router's API.
- **Carrier NAT explainer.** The router is on a private 10.x address with no IPv6 from the carrier, so port forwarding can't work. Covers what that means for games, and Tailscale for remote access.
- **Opt-in automatic router restart.** After 5–30 minutes of "Internet down" while the router still answers. Once per outage, at most every 2 hours, logged and notified. A gentler "reconnect mobile data" isn't possible: `admin` may not bring the WAN interface down or up.
- Not done: changing the router's Wi-Fi channel from NetCheck (the vendor endpoint exists, but every device would reconnect; needs your go-ahead), and editing Steam's config file (Steam overwrites it; set the limit in Steam).

## Phase 4: convenience (done 2026-11-28)
- **Background mode:** `netcheck_service.pyw` runs NetCheck without a window and logs to `data/netcheck.log`. If NetCheck is already running it exits, and so does `NetCheck.bat` (it just opens the page).
- **Start with Windows:** a button on the NetCheck app card creates the scheduled task "NetCheck". It runs as you, not elevated, 30 s after logon, restarts on failure and has no time limit. Another button removes it. There's also a "Quit NetCheck" button.
- **Phone view:** a second listener on port 8766, only while turned on and only while the PC is connected to the same router (checked by the gateway's MAC). It has a Windows firewall rule for the local subnet (added at the admin prompt), a 6-digit PIN with lockout, and 30-day HttpOnly cookies. Phones can read everything and run the connection check; all changes are PC-only. `/m` is a phone page with status, both signal legs, **placement mode**, today's usage and alerts.
- **QR code** for the phone address (2026-12-06): drawn by NetCheck's own encoder (`static/qr.js`, no library), so it works offline. It holds only the address, never the PIN.

## Phase 5: device monitoring & control (2026-11-30)
- **What the `admin` account can change** (read from its own permission list, `session.access`): full UCI read/write (firewall, DHCP, wireless), `uci apply`/`confirm` with rollback, `iptables-save`, firewall restart, reverse-DNS lookups through the router (`network.rrdns`). It can't run `tc` (no traffic shaping), `conntrack` (no cutting running connections) or `logread` (no DNS query log). `hostapd` isn't present (MediaTek `mtkwifi` driver), so there's no per-device Wi-Fi kick.
- **Firewall:** OpenWrt 21.02, fw3/iptables. The router already had its own rule refusing two MACs. Kernel modules `xt_mac`, `xt_time`, `xt_limit`, `xt_connlimit`; no `hashlimit`.
- **Hardware fast path:** the mobile interface carried 7.2 GB while the firewall's FORWARD chain saw 0.7 GB: about 90% of traffic is offloaded after a connection starts. That's why a block stops new connections at once but not a stream already running, and why per-device speed limits with iptables wouldn't work.
- **Done:** one managed rule "NetCheck: blocked devices" (block, pause, schedules, approval of new devices), presence sessions, services per device from the connection table plus reverse DNS and known address blocks, live connections, behavior flags, "watch" notifications. See the README.
- **Possible next:** a Wi-Fi deny list (`access_policy`/`access_list` on `ra0`) would kick a device off Wi-Fi entirely, but applying it reloads Wi-Fi for every device; DHCP reservations (fixed IP per device); router-side schedules with `xt_time` so they work while the PC is off (needs checking that the router's iptables has the `time` match).

## Next: MLOps and data engineering (planned 2026-12-05, to build by hand)
- `docs/DATA_ENGINEERING_PLAN.md`: migrations and UTC timestamps, a raw append-only layer, a Parquet lake queried with DuckDB, silver/gold marts and ML feature tables, a job runner with catch-up and backfills, data-quality checks, catalog, backups.
- `docs/MLOPS_PLAN.md`: models behind one interface, point-in-time datasets, MLflow tracking and registry, backtests against baselines with a promotion gate, daily training in a subprocess, hot-swapped serving with fallbacks, monitoring (realised accuracy, drift), CI.

## Linux (2026-12-06)
- `netcheck.sh` starts, stops and installs NetCheck (systemd user service); `requirements.txt` lists the packages.
- Linux paths in `scanner.py` (ping, `ip -j`, `/proc/net/arp`, `nmcli`), `notify-send` notifications, owner-only credential file. Optimize's PC tweaks stay Windows-only.
- Tested against recorded Linux command output, not yet on a Linux machine.

## Next features, phase 1 (done 2026-12-06)
Stability tracking (NetCheck crashes, PC sleep/shutdown/crashes from the event log, router restarts from uptime, every gap labelled), router memory/swap/uptime history, and a 400-day daily traffic rollup with categories. The plan for phases 2–4 is in `docs/NEXT_FEATURES_PLAN.md`.

## Next features, phases 2–3 (done 2026-12-06)
Router page (health score, radios, 30-day charts, restarts), Traffic page (live top devices and apps, flow, daily bars), traffic and stability in the weekly audit; ad & malware blocking on the router (about 337,000 domains, daily refresh, pause). Phase 4 (UI/UX rework) is next; see `docs/NEXT_FEATURES_PLAN.md`.

## Next features, phase 4 (done 2026-12-06)
New home page (status sentence, health ring, attention, live tops, summary cards, quick actions), navigation grouped into Home / Internet / Devices / Traffic / Router / Reports with tabs, a phone bottom bar, and line-drawn device icons. Left: the `/m` phone-view page's layout and brand app icons.
