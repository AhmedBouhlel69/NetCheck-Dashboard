<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="netcheck/static/brand/4-theta-lockup-dark.png">
    <img src="netcheck/static/brand/5-theta-lockup-light.png" width="360" alt="Theta">
  </picture>
  <br>
  <em>From telemetry to intelligence.</em>
</p>

# Theta Dashboard

**A local dashboard that tells you, in plain language, how your internet is doing, who is using it, and why it stops.**

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)
![Platforms: Windows and Linux](https://img.shields.io/badge/platform-Windows%20%7C%20Linux-lightgrey.svg)

NetCheck runs on your own PC, watches your connection and your router around the clock, and keeps its history on your machine. No account, no cloud, no telemetry. Ask it things like *Is it my Wi-Fi or the internet?*, *Which device used all the data?* or *Why does 5G keep dropping?* and it answers from your own measurements.

## Screenshots

All screenshots show **sample data**: device names, addresses, network names, provider and cell identifiers are made up, and data amounts are scaled. The layout and the way the numbers are presented are real.

| | |
|---|---|
| ![Home](docs/screenshots/home.png)<br>**Home**: the verdict, the health ring and what needs attention | ![Home, dark theme](docs/screenshots/home-dark.png)<br>**Home, dark theme** |
| ![Devices](docs/screenshots/devices.png)<br>**Devices**: usage, type and online time for everything on the Wi-Fi | ![The Analyst](docs/screenshots/analyst.png)<br>**The Analyst**: your own figures in plain words |
| ![Speed test](docs/screenshots/speed-test.png)<br>**Speed test**: dial, ping, jitter and lag under load | ![Router health](docs/screenshots/router-health.png)<br>**Router health**: a score with the reason for each factor |
| ![Mobile signal](docs/screenshots/mobile-signal.png)<br>**Mobile signal**: 4G anchor and 5G leg (supported router only) | ![Forecast](docs/screenshots/forecast.png)<br>**Forecast**: hourly usage with an 80% range and the "why" |
| ![Scorecard](docs/screenshots/scorecard.png)<br>**Scorecard**: every KPI against its target | |

## Highlights

- **A verdict you can read.** Home states the situation in one sentence ("Internet works, but it's jumpy right now") with ping, jitter and loss, and a health ring for Internet, Wi-Fi, mobile signal and router.
- **Speed test and connection check.** A live dial fed by the real byte counter, ping and jitter, and how much the line lags while it is busy (bufferbloat), with every earlier test saved.
- **Every device on your Wi-Fi.** Data used per device, what it talks to, when it was online, and risky behavior. Block, pause or schedule a device, or hold new devices until you approve them, through the router's firewall.
- **Router health.** A score with the reason for each factor, the cause of every restart, Wi-Fi radios, and optional ad and malware blocking at the router's DNS.
- **5G NSA signal.** SINR, RSRP and RSRQ for the 4G anchor and the 5G leg, a 24-hour chart, and a placement mode for finding the best spot for the router.
- **Outages you can prove.** An outage log with uptime over 24 h, 7 and 30 days, desktop alerts, and CSV exports to send to your provider.
- **Weekly SLA and QoS audit.** A report card with a score, KPIs against targets you can edit, findings and actions, as a web page, PDF or CSV.
- **Forecasts and unusual activity.** Data-plan run-out dates, anomaly detection and "why" explanations (SHAP) for every model.
- **The Analyst.** A local assistant that explains your own figures in everyday words. It is not a chatbot and sends nothing anywhere.
- **The Interpreter.** A local chat about the charts you pick, or the whole page. Ask in your own words ("Is my connection OK?", "Anything weird?", "Good enough for gaming?", "Explain like I'm 5") and it answers from every reading in the snapshot, flags spikes, packet loss and outages, remembers the conversation and cites the charts it used. NetCheck writes each answer from the measurements. With the optional local Qwen 2.5 1.5B model (through [Ollama](https://ollama.com)), Qwen understands unusual wording, rewords answers that pass a fact check, and can choose the order of read-only **Investigate** checks around a peak. Without Ollama, everything except the rewording still works.
- **Phone view.** Open NetCheck on your phone over the home Wi-Fi, behind a PIN, with a QR code to get there.

## Quick start

You need Python 3.10 or newer. A router is optional; the router-dependent pages only work with the supported router type (see [What works with what](#what-works-with-what)).

**Windows**

```powershell
git clone https://github.com/AhmedBouhlel69/NetCheck-Dashboard.git
cd NetCheck-Dashboard
pip install -r requirements.txt
.\NetCheck.bat
```

`NetCheck.bat` opens <http://127.0.0.1:8765>, or just opens the page if NetCheck is already running. History only builds while NetCheck runs, so the best setup is background mode:

- `netcheck_service.pyw` runs NetCheck without a window (log: `data/netcheck.log`).
- **Settings > NetCheck app > "Start NetCheck when I log in"** creates a scheduled task that starts it hidden at every logon. It runs as you, with no admin rights.
- **Quit NetCheck** on the same card stops it.

**Linux**

```bash
git clone https://github.com/AhmedBouhlel69/NetCheck-Dashboard.git
cd NetCheck-Dashboard
./netcheck.sh
```

The first start creates a virtual environment in `.venv` and installs `requirements.txt` into it. Needs `ping` (iputils) and `ip` (iproute2). Desktop notifications need `notify-send` (libnotify), and Wi-Fi details need NetworkManager (`nmcli`).

| Command | What it does |
|---|---|
| `./netcheck.sh` | Starts NetCheck in the background if it isn't running, then opens the page (log: `data/netcheck.log`) |
| `./netcheck.sh run` | Runs it in the terminal instead (Ctrl+C stops it) |
| `./netcheck.sh stop` / `status` | Stops it / says whether it is running |
| `./netcheck.sh install` / `uninstall` | Starts it 30 s after you log in, as a systemd user service (no root). The Settings button does the same |
| `./netcheck.sh log` | Follows the background log |

**Optional:** `pip install shap` adds the "why" explanations on the Insights page. NetCheck runs without it.

**Run it by hand** (any platform, for development):

```bash
python -m uvicorn netcheck.server:app --host 127.0.0.1 --port 8765
```

## First run

1. Open <http://127.0.0.1:8765>. The connection check, speed test, outage log and uptime work straight away.
2. For per-device data, device control, router health and ad blocking, open **Internet > Router login** and sign in with your router's admin account. Tick "Remember" to stay signed in after a restart.
3. Leave NetCheck running. Usage, outages and the weekly audit build up from what it records.

## What works with what

| Feature | Needs |
|---|---|
| Connection check, speed test, DNS, outage log, uptime, notifications | Just this PC |
| Device list, names, makers, open ports | This PC on the same network (it scans the LAN) |
| Per-device data use, "talks to", behavior flags, device control, router health, ad blocking, reboot, Wi-Fi radios | The **supported router type** (below), signed in to through its ubus API |
| 5G NSA signal, placement mode, signal history | The same router type: only it reports the 4G and 5G radio readings these pages read |
| Optimize: PC tweaks and one-click fixes | Windows. On Linux, Optimize keeps the checks that don't depend on the PC |
| Audit PDF | Edge, Chrome or Chromium installed. Otherwise open the report and print to PDF |

**Supported router type.** The router features work only with the router NetCheck was built and tested on: an **OpenWrt 21.02 router with a MediaTek-based 5G NSA modem**. The mobile-signal pages read that router's own status pages, and the device, health and control features use its ubus API. On any other router they are not supported, and may fail or show nothing. Everything listed as "Just this PC" works with any router.

The PC side was developed on Windows and also runs on Linux. Wi-Fi name and signal for this PC need Windows Location turned on (Settings > Privacy & security > Location), or NetworkManager on Linux.

## What's in the dashboard

The sidebar has eight groups; on a phone it becomes a bottom bar. Every page and tab has its own address, so bookmarks and the back button work.

| Group | What's there |
|---|---|
| **Home** | The one-sentence verdict, what needs attention, today's data, top devices and apps, last week's grade |
| **Internet** | Connection, Live monitor, Speed test, Router login, Mobile signal, Signal history, Outages & alerts, Stability, Optimize |
| **Devices** | Every device, its activity and services, and Control (block, pause, schedule, approve new devices) |
| **Traffic** | Right now, Where it goes (categories to apps to devices), Breakdown tables with change vs the period before |
| **Router** | Health score, ad and malware blocking, last 30 days of memory, load and response time, every restart with its cause |
| **Reports** | The weekly Audit, Scorecard, Latency & incidents, Traffic & stability, Week by week, and Insights (Forecast, Lag & latency, Usage patterns, Devices & models) |
| **Help** | A map of every page, what every colour and sign means, and a searchable glossary |
| **Settings** | NetCheck app (start at login, phone view, restart, quit), Notifications, Appearance |

Every technical word has a dotted underline that explains it in everyday words when you point at it. Press `Ctrl K` to search pages and devices, and `/` to open the Analyst.

The full reference for each feature, with its limits, is in **[docs/FEATURES.md](docs/FEATURES.md)**.

## Phone view

Turn it on in **Settings > NetCheck app**. Windows asks once for admin permission to let devices on your Wi-Fi reach port 8766 (on Linux with ufw, run `sudo ufw allow from 192.168.1.0/24 to any port 8766 proto tcp` for your own subnet). Scan the QR code with the phone's camera, or type the address (for example `https://192.168.1.50:8766/m`), and enter the 6-digit PIN. The QR code holds only the address, never the PIN. The first time, the phone warns that the connection isn't private: NetCheck made its own certificate, since no public authority can vouch for an address inside your home. The phone-view card shows the start of its fingerprint so you can check it's this PC before you continue.

- The phone page shows internet status, both signal legs with placement mode, today's usage and alerts.
- Phones can look and run the connection check. Anything that changes something (Optimize, router login, settings) only works on the PC.
- Phone view closes by itself whenever this PC is on a different network. A new PIN logs out every phone, and turning it off removes the firewall rule.
- Five wrong PINs lock that device out for 10 minutes, twice as long each time after that, without affecting other phones. Ten wrong PINs in an hour from any devices show a notification; a new PIN makes the guesses so far worthless.

## Privacy and security

**What leaves your PC.** NetCheck runs locally. The Analyst, the Interpreter and all the models run on your machine, with no accounts and no telemetry. Qwen is reached only through Ollama on `127.0.0.1`, and chart questions and readings are never sent anywhere else. It contacts these services:

- `ipinfo.io`: your public IP, provider and city, when you press "Run check" on the Connection page.
- `api.macvendors.com`: only the first 3 bytes of a device's MAC (its maker), automatically for each new device the scan finds. Results are cached in `data/vendors.json`.
- `speed.cloudflare.com`: the speed test and the Optimize load test, only when you start one (or when you switch on the scheduled speed test, which is off by default).
- Public resolvers and sites used as probes in the background: it pings `1.1.1.1` and `8.8.8.8`, and falls back to `https://www.google.com/generate_204` before calling something an outage. The DNS benchmark in Optimize queries Cloudflare, Google, Quad9 and AdGuard.

**What stays on your PC.** Everything else, including usage history, device names and MAC addresses, the router login and reports, lives in `data/`. Never commit or share it. It is in `.gitignore`.

**Who can reach it.** The dashboard listens on `127.0.0.1` only and refuses other websites and unknown host names. No other site can show it inside a frame, so a page can't trick your clicks onto its buttons. It has no login, but it answers only programs running as your own account: another account on this PC, or a service running as someone else, is refused. Phone view is off by default. When on, it opens port 8766 behind a 6-digit PIN, over HTTPS with NetCheck's own certificate, so other devices on your Wi-Fi can't read the PIN or a phone's login off the air. Press "New PIN" if a phone is lost.

**Router access.** NetCheck signs in to your router with the account you give it. It can reboot the router, change firewall rules for device control, and change DNS blocking, each through the router's rollback safety net. Routers sign their own HTTPS certificate, so NetCheck trusts the one it sees the first time and remembers its fingerprint (`data/router_tls.json`). If the router later shows a different one, NetCheck stops talking to it, sends nothing (the password least of all) and asks on the next login whether to trust the new certificate: say yes after a reset, a firmware update or a new router. Once a router has answered over HTTPS, NetCheck never falls back to plain HTTP for it, and a router that doesn't answer on HTTPS gets the password over plain HTTP only after you agree on the login form (someone on the network could otherwise block HTTPS to read it). The read-only router explorer (`/api/router/raw`) makes only a fixed list of status calls and hides any field that looks like a password. Use it on a network you control. The remembered login is encrypted with Windows DPAPI, or kept in a file only your user can read (mode 600) on Linux.

**Found a vulnerability?** Please report it privately. See [SECURITY.md](SECURITY.md).

## Documentation

| | |
|---|---|
| [docs/FEATURES.md](docs/FEATURES.md) | Every feature in detail, with measurements and limits |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | How it fits together, the runtime files, and what each source file does |
| [ROADMAP.md](ROADMAP.md) | The project's phase log, including what the development router's admin account allows |
| [docs/](docs) | Plans for data engineering, MLOps and next features |
| [SECURITY.md](SECURITY.md) | How to report a vulnerability |
| [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) | Icon licenses and dependencies |

## Development

There is no build step: the dashboard is plain JavaScript, HTML and CSS under `netcheck/static/`, served by FastAPI.

```bash
pip install -r requirements.txt
python -m uvicorn netcheck.server:app --host 127.0.0.1 --port 8765 --reload
python -m netcheck.analyst.eval   # checks the Analyst on phrasings it was not trained on
python -m pytest tests            # Interpreter, investigations and planner tests (some need Node)
node --test tests/chart-reader.test.js
```

To try the Interpreter's local model, install [Ollama](https://ollama.com), run `ollama pull qwen2.5:1.5b-instruct`, then switch on Local AI in Settings.

Set `NETCHECK_DATA=<folder>` to run against a separate data folder, for demos or experiments. Keep `data/` out of every commit, issue and screenshot: it holds your devices, addresses and router login.

## License

[MIT](LICENSE). Brand names and logos shown for apps and services belong to their owners and are used only to show which service a device is talking to. Logo sources and licenses are in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
