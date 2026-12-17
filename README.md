<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="netcheck/static/brand/4-theta-lockup-dark.png">
    <img src="netcheck/static/brand/5-theta-lockup-light.png" width="360" alt="Theta">
  </picture>
  <br>
  <em>From telemetry to intelligence.</em>
</p>

# Theta Router Manager

![License: MIT](https://img.shields.io/badge/license-MIT-2f7d6d) ![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776ab) ![Windows and Linux](https://img.shields.io/badge/platform-Windows%20%7C%20Linux-555) ![Runs locally](https://img.shields.io/badge/data-stays%20on%20your%20PC-6f4bd8)

Theta is a local network dashboard for Windows and Linux. It compares the connection from your PC to your router with the connection out to the internet. When a call freezes, you can check whether Wi-Fi slowed down, the internet stopped responding, or another device was using most of the bandwidth.

Theta stores its history on your PC. You can monitor connection quality with any router. **Per-device traffic, mobile signal and router controls require [compatible hardware](#router-compatibility).**

[Quick start](#quick-start) · [Dashboard tour](#dashboard-tour) · [Guides](#guides) · [Phone view](#phone-view) · [Privacy](#privacy-and-network-access) · [Troubleshooting](#troubleshooting) · [FAQ](#faq) · [Development](#development)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/home-dark.png">
  <img src="docs/screenshots/home.png" alt="Theta Home showing connection quality, device activity, Wi-Fi radios and weekly health">
</picture>

[Light dashboard](docs/screenshots/home.png) · [Dark dashboard](docs/screenshots/home-dark.png)

All screenshots were captured with Playwright using simulated network data. The device names, addresses, traffic and reports are examples.

## What Theta tells you

| Question | Where Theta answers it |
| --- | --- |
| Is the problem my Wi-Fi, my router or my provider? | **Home** and **Internet → Live monitor** compare the PC-to-router link with the link out to the internet. |
| When did the connection fail, and for how long? | **Internet → Outages & alerts** keeps an outage log with uptime over 24 hours, 7 days and 30 days. |
| Did the router restart or struggle? | **Router → Health** and **Last 30 days** show memory, load and response time, with every restart marked. |
| Is the 5G link behind the lag? | **Internet → Mobile signal** separates the 4G anchor from the 5G leg and lists drops and tower changes. |
| Which device or app is using the data? | **Devices** and **Traffic** group usage by device and service. |
| Will I stay within my data cap? | **Reports → Forecast** projects usage to the end of your billing period. |
| How was the week overall? | **Reports → Audit** scores the week against service targets and says what to fix. |
| What changed, and why? | The Assistant explains any chart in plain language, using only your own measurements. |

## Quick start

Install [Python 3.10 or newer](https://www.python.org/downloads/) and [Git](https://git-scm.com/downloads), then clone the repository.

```sh
git clone https://github.com/AhmedBouhlel69/theta-router-manager.git
cd theta-router-manager
```

Already have a checkout from before the rename? Keep the existing folder and run `git remote set-url origin https://github.com/AhmedBouhlel69/theta-router-manager.git` inside it. Your local history and settings stay in place.

### Windows

From PowerShell in the project folder, run the following commands. They install the dependencies in a virtual environment and start the dashboard in the current terminal.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn netcheck.server:app --host 127.0.0.1 --port 8765
```

Open **[127.0.0.1:8765](http://127.0.0.1:8765/)**. Keep the terminal open while you monitor the network. Press `Ctrl+C` to stop. If the dashboard is already running, open the address directly.

If you installed the requirements in your default Python environment, you can also start the dashboard by double-clicking `Theta.bat`. It opens the page, or just opens it if Theta is already running.

For background monitoring, enable startup at login under **Settings → General**. You can also run `.\.venv\Scripts\pythonw.exe .\netcheck_service.pyw` after stopping the foreground server. The background log is in `data/netcheck.log`.

### Linux

The launcher creates `.venv`, installs the requirements, starts Theta in the background and opens the dashboard. Install Python's `venv` module, `ping` and `ip` first. On Debian or Ubuntu the packages are `python3-venv`, `iputils-ping` and `iproute2`.

```bash
bash netcheck.sh
```

| Command | What it does |
| --- | --- |
| `bash netcheck.sh status` | Check whether Theta is running |
| `bash netcheck.sh run` | Run in the foreground |
| `bash netcheck.sh stop` | Stop background monitoring |
| `bash netcheck.sh install` | Start at login through a systemd user service |
| `bash netcheck.sh uninstall` | Remove the login service |
| `bash netcheck.sh log` | Follow the background log |

`theta.sh` accepts the same commands. Desktop notifications use `notify-send`. Local Wi-Fi details use NetworkManager's `nmcli`.

## First run

1. Open **Home** for the latest ping, jitter, packet loss and response time to your router.
2. Open **Internet → Connection** for a connection check. **Internet → Speed test** measures download, upload and latency under load. Speed tests consume data, so check your allowance on a metered connection.
3. On a supported router, sign in under **Internet → Router login**. Choose whether Theta should remember the login.
4. Leave Theta running to build an outage history. Set your allowance and billing day under **Reports → Forecast** if you have a data cap. Weekly reports show how much of the week Theta actually monitored.

## Router compatibility

The router integration was developed and tested on **OpenWrt 21.02 with a MediaTek-based 5G NSA modem**. It uses the router's ubus interface and device-specific radio status pages. Other OpenWrt builds and modems may expose different data or controls.

| What you want to do | What you need |
| --- | --- |
| Check latency, packet loss, DNS, speed and uptime | A PC with a network connection |
| Discover devices, assign names and inspect local services | A PC on the same LAN |
| Track usage by device, see contacted services, pause devices or schedule access | A supported router and a login with the required permissions |
| Check router health, Wi-Fi radios and DNS blocking | A supported router with the relevant services enabled |
| Compare 4G and 5G readings or test router placement | A supported 5G NSA modem reporting both radio links |
| Apply PC network tweaks in Optimize | Windows. Linux retains the platform-independent checks |
| Generate a PDF audit | Edge, Chrome or Chromium. You can also print the HTML report from your browser |

On Windows, local Wi-Fi details may require **Settings → Privacy & security → Location**. Router readings and traffic totals reflect what Theta could observe while running. Compare billing totals with your provider's records.

## Dashboard tour

Press `Ctrl+K` to find a page or device. Switch between Light, Dark and System under **Settings → Appearance**. Open **Help** for the glossary and an explanation of the status indicators.

| Devices | Internet speed |
| --- | --- |
| [![Devices with signal strength, live rates and data totals](docs/screenshots/devices.png)](docs/screenshots/devices.png) | [![Speed test showing download, upload, ping and loaded latency](docs/screenshots/speed-test.png)](docs/screenshots/speed-test.png) |
| Compare current traffic with today's totals. Open a device to see details and available controls. | Compare the latest result with earlier tests and see how much latency rises during a transfer. |

| Router health | Mobile signal |
| --- | --- |
| [![Router health checks and Wi-Fi radio settings](docs/screenshots/router-health.png)](docs/screenshots/router-health.png) | [![4G and 5G signal measurements with a 24-hour chart](docs/screenshots/mobile-signal.png)](docs/screenshots/mobile-signal.png) |
| See which checks contribute to the health score, then inspect memory, CPU load and active connections. | Compare the 4G anchor with the 5G link. Use placement mode to test another spot for the router. |

| Usage forecast | Weekly scorecard |
| --- | --- |
| [![Measured hourly usage, forecast range and model explanations](docs/screenshots/forecast.png)](docs/screenshots/forecast.png) | [![Weekly service targets compared with the previous week](docs/screenshots/scorecard.png)](docs/screenshots/scorecard.png) |
| Review the next 24 hours, your projected billing total and the inputs behind the prediction. | Compare uptime, latency and loss against your targets. Export a PDF or CSV for your records. |

**Traffic** groups activity by device and service. Shared infrastructure and encrypted traffic can make service identification uncertain. **Internet → Outages & alerts** shows when interruptions happened and how long they lasted.

### Where to find things

| Page | Tabs |
| --- | --- |
| **Home** | One-screen summary of connection quality, devices, Wi-Fi radios and weekly health |
| **Internet** | Connection · Live monitor · Speed test · Router login · Mobile signal · Signal history · Outages & alerts · Stability · Optimize |
| **Devices** | Devices · Control |
| **Traffic** | Right now · Where it goes · Breakdown |
| **Router** | Health · Ad blocking · Last 30 days |
| **Reports** | Audit · Scorecard · Latency & incidents · Traffic & stability · Week by week · Forecast · Lag & latency · Usage patterns · Devices & models |
| **Help** | Guide · Colours & signs · Words |
| **Settings** | General · Notifications · Appearance |

| Shortcut | Action |
| --- | --- |
| `Ctrl+K` | Search pages and devices |
| `/` | Open the Assistant, when no text field is focused |

The browser tab shows trouble even in the background. The icon gets a red dot when the internet is down, and the title changes to match.

### Ask Theta about your measurements

Open the Assistant with `/` for a briefing, or use **Explain** on a chart to ask about a particular spike. Try *Which device used the most data today?* or *Did packet loss increase when the connection was busy?* The answers depend on the readings available for that period. Builds with separate Analyst and Interpreter panels use the Analyst for history and the Interpreter for selected charts.

[![Theta Assistant showing a local connection briefing and suggested questions](docs/screenshots/analyst.png)](docs/screenshots/analyst.png)

Local AI is optional. To use Qwen, install [Ollama](https://ollama.com/), run `ollama pull qwen2.5:1.5b-instruct` and enable **Use Qwen on this PC** in Settings. Theta connects to Ollama on `127.0.0.1:11434`, and starts `ollama serve` in the background itself when the switch is on and nothing is answering. The built-in checks and rule-based explanations work without it.

## Guides

### Find out why a call froze

1. Open **Internet → Live monitor** while the problem is happening. It samples ping, jitter and loss four times a second and shows where the trouble starts.
2. If the PC-to-router numbers are bad and the internet numbers follow them, the problem is the Wi-Fi link or the router. If only the internet side is bad, the problem is beyond your router.
3. Afterwards, open **Internet → Outages & alerts** to see whether the interruption was logged and how long it lasted.
4. Select **Explain** on a chart, or press `/`, and ask what happened around the time of the freeze. The Assistant answers from the readings Theta recorded.
5. On a supported router, check **Router → Last 30 days** for a restart marker at the same time.

### Connect Theta to your router

1. Open **Internet → Router login** and sign in with the router's admin account.
2. Choose whether Theta remembers the login. On Windows it is encrypted with DPAPI. On Linux the file is readable by your account only.
3. The first time you connect over HTTPS, Theta stores the router's certificate fingerprint. If the fingerprint changes later, check that it is really your router before you accept it.
4. Per-device usage, router health and device controls appear after the first successful login. If the router drops the session, Theta signs in again by itself with a backoff. It stops if the router rejects the saved password.

### Stay within a data cap

1. Set your allowance and billing day under **Reports → Forecast**.
2. Check the projected total for the period. It uses what you have used so far and your average day.
3. Open **Traffic → Where it goes** and **Devices** to see which devices and apps are responsible.
4. Theta can notify you when your data plan reaches 80%, 95% and 100%. Check **Settings → Notifications** to choose which alerts you receive.

Speed tests and the Optimize load test use real data. Skip them on a metered connection.

### Block or pause a device

1. Open **Devices → Control**, or open a device from **Devices**.
2. Choose to block it, pause it for a set time, or add a schedule. You can also hold new devices until you approve them.
3. Theta keeps one managed firewall rule on the router and rewrites it only when the list changes. Pauses and schedules are switched by Theta, so they change only while Theta is running. When the PC is off, the router keeps the last list it received.
4. Use **Unblock everything** to lift every block at once.

This needs a supported router and an account with permission to edit its firewall.

### Produce the weekly report

1. Open **Reports → Audit** for the score, the service-level verdict and the findings for the week.
2. **Scorecard** compares every KPI with its target and with the previous week. **Week by week** lines up past weeks.
3. Export a PDF or CSV for your records. The PDF needs Edge, Chrome or Chromium. Otherwise print the HTML report from your browser.
4. Theta generates last week's audit early on Monday and can notify you. You can turn that notification off.

## Phone view

Enable **Phone view** under **Settings → General** while connected to your home network. On Windows, allow the firewall prompt if you want phones to connect. On Linux, allow TCP port `8766` only from your home subnet if your firewall requires it.

Scan the QR code or open the displayed HTTPS address on your phone, then enter the six-digit PIN shown on the PC. The QR code contains only the address. Theta uses a self-signed certificate. Compare its fingerprint with the one shown on the PC before trusting it.

The phone view shows connection status, usage, signal and alerts. It can run the connection check and help compare router locations. Router login and configuration changes stay on the PC. Use **New PIN** to sign out connected phones, or disable phone view to close access.

## Privacy and network access

The desktop dashboard listens on `127.0.0.1:8765` and checks the local account behind each connection. Phone view is off by default. Keep both ports private and use Theta only on networks you manage.

**Local storage.** The default `data/` directory contains the SQLite database, device names, logs, router certificate fingerprints and any remembered credentials. Windows protects saved router credentials with DPAPI. Linux restricts the credential file to its owner. Keep this directory out of commits, screenshots and support requests.

**Network requests.** Theta needs no hosted account. Its measurements and lookups still generate network traffic.

| Activity | Destination |
| --- | --- |
| Background reachability checks | `1.1.1.1`, with `8.8.8.8` and Google's `generate_204` endpoint as fallback checks |
| Public IP and provider lookup during a connection check | `ipinfo.io` |
| Device manufacturer lookup | `api.macvendors.com` receives the first three bytes of a MAC address. Results are cached locally |
| Manual or scheduled speed tests and the Optimize load test | `speed.cloudflare.com` |
| DNS benchmarking | Cloudflare, Google, Quad9 and AdGuard resolvers |

**Router access.** Theta remembers the router's HTTPS certificate fingerprint after first use. If it changes, verify the router's identity before accepting a replacement. A router that only supports HTTP requires explicit consent to send credentials without encryption. Device rules, reboots and DNS changes affect other people on the network.

## Data, backups and updates

### What Theta stores

Everything lives in the `data/` folder next to the project, or in the folder named by `NETCHECK_DATA`. It is excluded from Git. Never commit or share it.

| File | Contents |
| --- | --- |
| `data/netcheck.db` | SQLite database with quality samples, usage, outages, router health, radio readings, speed tests, saved audits and settings |
| `data/router.cred` | Remembered router login, encrypted with DPAPI on Windows |
| `data/router_tls.json` | The router's trusted certificate fingerprint |
| `data/phone_tls_cert.pem` and `data/phone_tls_key.pem` | Phone view's own certificate and private key |
| `data/netcheck.log` and `data/crash.log` | Background log and crash log |
| `data/optimizations.json` | Previous values for every applied Optimize fix, used by Undo |

### Back up

1. Quit Theta from the Settings page, or stop it with `Ctrl+C`.
2. Copy the whole `data/` folder to a safe place. Keep it private, because it contains your network history and may contain the router login.
3. To restore, stop Theta and copy the folder back.

A copy made while Theta is running can miss recent writes, because SQLite keeps recent changes in `netcheck.db-wal`. Copy the `-wal` and `-shm` files together with the database if you cannot stop Theta.

### Update

1. Back up `data/`, then stop Theta.
2. Run `git pull` in the project folder.
3. Install any new requirements with `python -m pip install -r requirements.txt` (use the virtual environment's Python if you made one).
4. Start Theta again. It creates any new tables it needs. Your history stays in place.

### Uninstall

1. Turn off **Start with Windows** under **Settings → General**, or run `bash netcheck.sh uninstall` on Linux.
2. Turn off Phone view and remove the firewall rule you added for it.
3. Quit Theta, then delete the project folder. Keep `data/` if you want to restore your history later.

Optimize changes made on the PC can be undone from the same page. Router block rules are removed with **Unblock everything**.

## Troubleshooting

| Symptom | What to try |
| --- | --- |
| The page does not load, or the port is in use | Another copy may be running on port `8765`. Open `http://127.0.0.1:8765/` directly, or quit the other copy first. Only one instance can use the database. |
| Startup fails with "database is locked" | A second process has the database open. Stop every Theta process, including the background one, then start it once. |
| No per-device data, or the router page is empty | Sign in again under **Internet → Router login**. The session may have expired, or the saved password may have been rejected. Check that your router is [supported](#router-compatibility). |
| Wi-Fi details are missing on Windows | Turn on **Settings → Privacy & security → Location**. Windows requires it for the scan. |
| The phone cannot connect | Use the same Wi-Fi network as the PC. Allow the Windows firewall prompt, or open TCP port `8766` on Linux for your home subnet only. The certificate warning is expected, so compare the fingerprint shown on the PC. |
| The PIN is rejected | Select **New PIN** on the PC and enter the new one. |
| The Assistant gives short template answers | The built-in answers always work. For model-written wording, install Ollama, run `ollama pull qwen2.5:1.5b-instruct`, and enable **Use Qwen on this PC**. |
| The PDF audit fails | Install Edge, Chrome or Chromium, or print the HTML report from your browser. |
| No desktop notifications on Linux | Install `notify-send`. |
| Gaps in the history | Theta cannot record while the PC is asleep, off, or when Theta is closed. **Internet → Stability** labels each gap with its likely cause. |

If a problem persists, check `data/netcheck.log` and `data/crash.log`. Remove personal details such as device names and addresses before sharing them.

## FAQ

**Does Theta send my data anywhere?** No hosted account is involved. The lookups listed under [Network requests](#privacy-and-network-access) are the only outside traffic, and the Assistant runs on your PC.

**Does it work without a supported router?** Yes. Connection quality, outages, speed tests, DNS checks and the Assistant need only your PC. Per-device traffic, mobile signal and router controls need [compatible hardware](#router-compatibility).

**Does monitoring use my data allowance?** Latency checks are tiny. Speed tests and the Optimize load test transfer real data, so run them deliberately on a metered connection.

**Why is the code called netcheck?** Theta was developed as NetCheck. The Python package, database and storage identifiers, environment variables and scheduled task keep that name so existing installations and data keep working.

**Can I run it on another machine?** Run one copy per network. Phone view lets phones on the same network read it. It is not designed to be exposed to the internet.

**Is Linux fully supported?** The Linux launcher and platform checks are in place, but the Linux code paths have been tested only against recorded command output, not yet on a Linux machine. Optimize's PC tweaks are Windows-only. Treat Linux as less proven than Windows, and report what you find.

## Development

The backend uses FastAPI, Uvicorn and SQLite. The frontend is plain HTML, CSS and JavaScript under `netcheck/static/`. The Python package and compatibility scripts retain the internal name `netcheck`.

Use a separate data directory for development. Stop any existing instance before starting another on the same port. In an activated virtual environment, install the development requirements and run the checks.

```sh
python -m pip install -r requirements-dev.txt
python -m pytest -q
node --test tests/chart-reader.test.js tests/icons.test.cjs
```

Set `NETCHECK_DATA` to a scratch directory with `$env:NETCHECK_DATA = "$PWD/data/dev"` in PowerShell or `export NETCHECK_DATA="$PWD/data/dev"` in Bash. Then run the development server.

```sh
python -m uvicorn netcheck.server:app --host 127.0.0.1 --port 8765 --reload
```

There is no frontend build step. After changing the [Theta SVG sources](netcheck/static/brand/), run `python scripts/build_icons.py` to regenerate the icons and inline marks. The icon tools are development dependencies. For optional SHAP model explanations, install `shap` in the environment running Theta.

### Project layout

| Path | Contents |
| --- | --- |
| `netcheck/server.py` | FastAPI app and background polling |
| `netcheck/router.py` | Router client |
| `netcheck/agent/` | Investigations, the Assistant's routing and the optional local model |
| `netcheck/analyst/` | Question understanding and answers from your readings |
| `netcheck/static/` | The dashboard: plain HTML, CSS and JavaScript, with `brand/` for the logo and icons |
| `tests/` | Python tests and JavaScript tests for charts and icons |
| `scripts/build_icons.py` | Regenerates icons and inline marks from the SVG source |
| `docs/` | Feature reference, architecture and design notes |

### Contributing

1. Create a branch, make a focused change and add a test when behavior changes.
2. Run `python -m pytest -q` and the `node --test` command above before you open a pull request.
3. Use **Theta** in everything users see. Keep `netcheck` in package names, imports, API and database identifiers, storage keys, environment variables, data paths and the scheduled task and firewall names. [AGENTS.md](AGENTS.md) has the full rule.
4. Use simulated data in screenshots and examples. Never include real device names, addresses or router details.

## Documentation and license

- [Feature reference](docs/FEATURES.md) and [architecture](docs/ARCHITECTURE.md)
- [Roadmap](ROADMAP.md) and [project documentation](docs/)
- [Report a security issue privately](SECURITY.md)
- [MIT license](LICENSE) and [third-party notices](THIRD_PARTY_NOTICES.md)

App and service logos identify the services that devices contact. They belong to their respective owners.
