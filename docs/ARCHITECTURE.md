# Theta architecture

Theta is a FastAPI app (`netcheck/server.py`) that serves a static, build-free dashboard (`netcheck/static/`) and runs background threads that poll the internet, the router and the local network. State lives in a local SQLite database under `data/`.

## How it fits together
- **Collect:** background loops sample latency and loss every 30 s, read the router every few seconds (whole-network counters every 5 s, connection table at an adaptive interval), scan the LAN every 3 minutes and read the 4G/5G radio every 15 s.
- **Store:** `data/netcheck.db` (SQLite) keeps quality samples, per-device usage, outages, router health, radio readings, speed tests, saved audits and settings. Retention: usage per hour forever, daily traffic 400 days, destination detail 35 days, radio and router samples 30 days. Saved weekly audits are kept.
- **Serve:** one API under `/api/...` feeds every page. There is no front-end build step: plain JavaScript modules, one stylesheet block and shared helpers in `index.html` and `nav.js`.
- **Learn:** scikit-learn models retrain in the background every 5 minutes; SHAP explanations are optional.
- **Stay local:** the Analyst and the models never leave the PC. See the privacy section of the README for the few outside requests.

## Runtime files and settings
| Path / variable | What it is |
|---|---|
| `data/` | Everything Theta stores. Never commit or share it. Created on first run |
| `data/netcheck.db` | SQLite database |
| `data/router.cred` | Remembered router login. Windows DPAPI-encrypted; mode 600 on Linux |
| `data/router_tls.json` | The router's HTTPS certificate fingerprint, trusted at the first login (or your OK for plain HTTP, for a router without HTTPS) |
| `data/phone_tls_cert.pem`, `data/phone_tls_key.pem` | Phone view's own HTTPS certificate and its private key (readable by your account only) |
| `data/netcheck.log`, `data/crash.log` | Background log and crash log |
| `data/optimizations.json` | Previous values for every applied Optimize fix, used by Undo |
| `data/analyst_learned.json` | Topics the Analyst learned from your corrections |
| `NETCHECK_DATA=<folder>` | Use a different data folder (useful for demos) |

## Files
- `netcheck/server.py`: API and background polling
- `netcheck/router.py`: router client; the "remember me" password is encrypted with Windows DPAPI in `data/router.cred`
- `netcheck/usage.py`: usage accounting (SQLite `data/netcheck.db`)
- `netcheck/analyst/`, `netcheck/static/analyst.js`: the Analyst (understanding questions, reading the data, writing answers, Explain, briefings, the report) and its side panel
- `netcheck/static/glossary.js`, `glossary.json`: plain-language explanations of every word, abbreviation and sign (shared with the Analyst), and the Help page
- `netcheck/explain.py`, `netcheck/static/xai.js`: explanations (SHAP and exact decompositions) and how the page shows them
- `netcheck/dnsblock.py`: ad & malware DNS blocking through the router's adblock package (settings, pause, daily refresh, live DNS test)
- `netcheck/views.py`: router health score, radios and the live top devices / top apps; `netcheck/static/router.js`, `traffic.js`: the Router and Traffic pages
- `netcheck/stability.py`: crash log, heartbeat, PC power events, router restarts, gap labels; `netcheck/traffic.py`: daily traffic rollup and categories
- `netcheck/audit.py`, `netcheck/static/audit.js`: the weekly audit (KPIs, targets, scoring, findings, saved weeks, printable report and CSV) and its page
- `netcheck/history.py`: 30-s quality samples, outage detector and log, uptime, speed-test history, router health, settings
- `netcheck/lan.py`, `netcheck/appctl.py`, `netcheck_service.pyw`: phone view (PIN, per-device lockout, rules, HTTPS listener with its own certificate in `data/phone_tls_*.pem`), start at logon (Windows scheduled task or systemd user service), quit, background launcher
- `Theta.bat` and `NetCheck.bat` (Windows), `theta.sh` and `netcheck.sh` (Linux): start Theta and open the page (`Theta.bat` and `theta.sh` call the NetCheck-named launchers, which keep older shortcuts working); `requirements.txt`: the Python packages
<<<<<<< HEAD
- `netcheck/static/brand-icons.js`: logos for about 200 apps and services (Google, YouTube, Meta, WhatsApp, Apple, Cloudflare, GitHub, Steam, Roblox, Vimeo, Vinted…) from [Simple Icons](https://simpleicons.org) 16.40.0, CC0 (android, debian and vivaldi are CC-BY and credited in the file). Only each logo's outline path, name and colour are kept, and they're drawn locally, so nothing is fetched while Theta runs. Microsoft, Xbox, Amazon/AWS and LinkedIn aren't in that set (removed at those companies' request), so Windows, Microsoft, Amazon and AWS get a simple pictogram (a window, a cart, a cloud) instead of a logo. Computers show their operating system (Windows pictogram, Linux, macOS, Ubuntu, Debian) when Theta can tell, routers running OpenWrt show that, and a device with no logo shows its silhouette in a colour for its kind. Brand names and logos belong to their owners and only show which service a device talks to.
- `netcheck/static/nav.js`: device icons (24 drawn line icons; a device is shown by its name and maker when its type is vague, so a "TV / media" named Roku shows a streamer) and the app-to-logo lookup by domain
- `netcheck/localuser.py`: refuses dashboard connections from programs running as another account (traced through the system's connection table)
=======
- `netcheck/static/icons.js` matches app names and domains to logos, checks product names and vendors for device tiles, and falls back to an operating system or device silhouette. Home, Traffic, Devices and search share the renderer through `nav.js`.
- `netcheck/static/brand-icons.js` holds the lookup tables and common logos. Less common icons load from local `netcheck/static/icons/*.svg` sheets. Add aliases to `tools/icon-domains.txt` and follow the pinned build commands in `tools/build-icons.mjs` to regenerate the catalogue. Run `node --test tests/icons.test.cjs` to check it. The app needs no icon service or Node.js at runtime. See [third-party notices](../THIRD_PARTY_NOTICES.md) for sources and licences.
>>>>>>> 3809e24 (Fixed: UI Logos + Interpreter Response Fluidity)
- `netcheck/static/qr.js`: QR code encoder for the phone view address (no library)
- `netcheck/static/phone.html`, `pin.html`: phone page and PIN page
- `netcheck/wifiscan.py`: parses this PC's Wi-Fi scan and scores channels (2.4 GHz overlap, 5 GHz 80 MHz blocks, DFS)
- `netcheck/radio.py`: 4G/5G radio readings (parser, band math, grades), link events, radio-state vs. latency analysis
- `netcheck/notify.py`: desktop notifications (Windows: WinRT through Windows PowerShell, nothing to install; Linux: `notify-send`) and the alert log
- `netcheck/scanner.py`, `conn.py`, `identify.py`, `dnsmini.py`: discovery and connection tests; `scanner.py` also holds the Windows/Linux differences (ping, network adapter, ARP table, Wi-Fi link)
- `netcheck/static/index.html`: the dashboard shell (header, sidebar and tabs), shared helpers, and the Connection, Devices and Optimize pages
- `netcheck/static/nav.js`, `overview.js`: page navigation, sidebar badges and the Overview page; `topbar.js`, `search.js`: the top bar (verdict, line-rate sparkline) and its search
- `netcheck/static/mobile.js`, `reliability.js`, `insights.js`, `app.js`: the Mobile signal, Reliability, Insights and Settings pages
- `netcheck/livemon.py`, `icmp.py`, `netcheck/static/livemon.js`: the Live monitor page. It pings four times a second only while a tab has it open, and streams each reply to the page (`/api/livemon/stream`)
- `netcheck/static/speedtest.js`: the Speed test page (the live dial, results, lag under load, history); `netcheck/static/fill.js`: the stat strips and charts on the other pages
