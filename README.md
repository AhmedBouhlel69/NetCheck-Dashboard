<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="netcheck/static/brand/4-theta-lockup-dark.png">
    <img src="netcheck/static/brand/5-theta-lockup-light.png" width="360" alt="Theta">
  </picture>
  <br>
  <em>From telemetry to intelligence.</em>
</p>

# Theta Router Manager

Theta is a local network dashboard for Windows and Linux. It compares the connection from your PC to your router with the connection out to the internet. When a call freezes, you can check whether Wi-Fi slowed down, the internet stopped responding, or another device was using most of the bandwidth.

Theta stores its history on your PC. You can monitor connection quality with any router. **Per-device traffic, mobile signal and router controls require [compatible hardware](#router-compatibility).**

[Quick start](#quick-start) · [Dashboard tour](#dashboard-tour) · [Phone view](#phone-view) · [Privacy](#privacy-and-network-access) · [Development](#development)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/home-dark.png">
  <img src="docs/screenshots/home.png" alt="Theta Home showing connection quality, device activity, Wi-Fi radios and weekly health">
</picture>

[Light dashboard](docs/screenshots/home.png) · [Dark dashboard](docs/screenshots/home-dark.png)

All screenshots were captured with Playwright using simulated network data. The device names, addresses, traffic and reports are examples.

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

If you installed the requirements in your default Python environment, you can also open the dashboard with `Theta.bat` in checkouts that include the shortcut.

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

The `theta.sh` shortcut, when present, accepts the same commands. Desktop notifications use `notify-send`. Local Wi-Fi details use NetworkManager's `nmcli`.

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

### Ask Theta about your measurements

Open the Assistant with `/` for a briefing, or use **Explain** on a chart to ask about a particular spike. Try *Which device used the most data today?* or *Did packet loss increase when the connection was busy?* The answers depend on the readings available for that period. Builds with separate Analyst and Interpreter panels use the Analyst for history and the Interpreter for selected charts.

[![Theta Assistant showing a local connection briefing and suggested questions](docs/screenshots/analyst.png)](docs/screenshots/analyst.png)

Local AI is optional. To use Qwen, install [Ollama](https://ollama.com/), run `ollama pull qwen2.5:1.5b-instruct` and enable **Use Qwen on this PC** in Settings. Theta connects to Ollama on `127.0.0.1:11434`. The built-in checks and rule-based explanations work without it.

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

## Documentation and license

- [Feature reference](docs/FEATURES.md) and [architecture](docs/ARCHITECTURE.md)
- [Roadmap](ROADMAP.md) and [project documentation](docs/)
- [Report a security issue privately](SECURITY.md)
- [MIT license](LICENSE) and [third-party notices](THIRD_PARTY_NOTICES.md)

App and service logos identify the services that devices contact. They belong to their respective owners.
