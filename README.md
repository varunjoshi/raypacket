<div align="center">

<img src="assets/RayPacket-newlogo.png" alt="RayPacket Logo" width="96" height="96" />

# RayPacket

**Local-first, read-only solar inverter telemetry reader, analytics console, and lifetime archive.**

Read live power, DC string balance, grid quality, and energy history directly from Solarman V5 Wi-Fi loggers over your home network with zero cloud dependency.

[![License: MIT](https://img.shields.io/badge/License-MIT-0f766e.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776ab.svg)](https://www.python.org/)
[![Docker Ready](https://img.shields.io/badge/Docker-Multi--Stage-2496ed.svg)](Dockerfile)
[![CI](https://github.com/varunjoshi/raypacket/actions/workflows/ci.yml/badge.svg)](https://github.com/varunjoshi/raypacket/actions/workflows/ci.yml)

</div>

---

## Dashboard Preview

Explore live power and energy trends alongside grid voltage history in RayPacket's local dashboard.

<p align="center">
  <img src="power-graph.png" alt="RayPacket dashboard showing solar and consumption power over time" width="49%" />
  <img src="grid-V-graph.png" alt="RayPacket dashboard showing grid voltage over time" width="49%" />
</p>

<p align="center">
  <em>Solar and consumption power</em> &nbsp;·&nbsp; <em>Grid voltage</em>
</p>

---

## Why RayPacket?

Most residential solar Wi-Fi data loggers ship telemetry to external vendor cloud servers before your phone app ever sees it. If the cloud goes down, throttles polling, or discontinues support, you lose live visibility and ownership of your own generation history.

**RayPacket** talks directly to your Wi-Fi logger on your local Wi-Fi network over TCP port `8899` using read-only Solarman V5 + Modbus RTU frames. No opening the inverter, no wiring changes, no external APIs, and zero third-party Python packages.

```text
+-------------------+      RS485 / Modbus RTU      +--------------------+
|  Solar Inverter   | <--------------------------> | Solarman V5 Logger |
| (Sofar/Deye/etc.) |                              |   (Wi-Fi Stick)    |
+-------------------+                              +---------+----------+
                                                             |
                                          Local LAN TCP 8899 | UDP 48899 Discovery
                                                             v
                                                   +--------------------+
                                                   |     RayPacket      |
                                                   |  Python + SQLite   |
                                                   |  + Local Web UI    |
                                                   +---------+----------+
                                                             |
                                                    http://<LAN-IP>:8080
                                                             v
                                                   Phone / Laptop Browser
                                                 (100% inside your home LAN)
```

---

## Key Features

* **Strictly Read-Only Multi-Transport Protocol:** Supports **Solarman V5** (TCP `8899`), **Modbus TCP** (TCP `502`), and **Modbus RTU over TCP** (RS485 bridges like Waveshare or Elfin EW11). Enforces Modbus function codes `0x03` and `0x04` at the protocol layer; write commands are rejected by design.
* **Zero Runtime Dependencies:** Backend runs on the Python 3 standard library (`socket`, `struct`, `sqlite3`, `json`, `http.server`) and serves a pre-built offline web bundle. Works on Windows, Linux, macOS, Raspberry Pi, and Termux.
* **Multi-Probe LAN Discovery:** Finds loggers on your Wi-Fi via `UDP 48899` dual broadcasts (`WIFIKIT-214028-READ` and `HF-A11ASSISTHREAD`) plus a fast parallel `TCP 8899` local subnet probe.
* **JSON Inverter Profiles & Auto-Detection:** Built-in JSON register maps under `raypacket/profile_defs/` with automatic inverter signature detection, automatic hardware Inverter SN decoding, request coalescing, and a live **Register Probe** for custom models.
* **Precision Electrical Analytics:** Live DC-to-AC conversion efficiency, PV1/PV2 string split, trapezoidal energy integration (`∫ P dt`), distribution statistics (`Min`, `P50`, `Mean`, `P90`, `P95`, `P99`, `Max`, `σ`), grid voltage/frequency excursion tracking, sampling completeness, and offline sun-position / clear-sky modeling.
* **Live Power Flow Diagram:** Animated topology showing Total PV, Inverter (center), Grid (top, bidirectional feed-in and purchase), and Total Load (bottom), paired with Daily Production, Daily Purchase, Daily Feed-in, and Daily Consumption counters.
* **Flexible Reports & Operation Stats:** Filter `Day`, `Month`, `Year`, `Total`, and custom `From -> To` date cycles across Solar Power, Consumption Power, Feed-in Power, and Purchasing Power, plus Running Days, Total Production (`MWh`), CO2 Reduction, and Equivalent Trees Planted.
* **Devices View:** Displays both Inverter and Wi-Fi Logger serial numbers, status, latency, and connection diagnostics.
* **Lifetime Archival & Portability:** Local SQLite database with WAL mode, automatic daily rollups, wide CSV (`raw`, `hourly`, `daily`), full-register NDJSON exports, atomic online `.db` backups, and deduplicated CSV/NDJSON archive merge.
* **Air-Gap Compatible:** Once local polling works, you can block outbound internet access for your logger IP in your router firewall and continue collecting data indefinitely.

---

## Supported Inverter Profiles

| Profile ID | Inverter Family | Modbus Function | Core Metrics |
| --- | --- | --- | --- |
| `sofar_ktlx` | Sofar Solar KTL-X / G3 (3.3K to 12K) | `0x03` Holding | PV1/PV2 V/A/W, AC Output, Grid V/Hz/A, Fault Flags, Daily & Total kWh, Temp, Inverter SN |
| `sofar_hyd` | Sofar Solar HYD-EP / G3 Hybrid | `0x03` Holding | PV1/PV2 V/A/W, AC/Grid/Load W, Daily Buy/Sell/Consumption, Total kWh, Temp, Inverter SN |
| `deye_sunsynk` | Deye / Sunsynk 1-Phase Hybrid | `0x03` Holding | PV1/PV2 W, Battery SOC/V/W, Grid & Load W, Grid V/Hz, Daily & Total kWh, Temp, Inverter SN |
| `deye_sunsynk_3p` | Deye / Sunsynk 3-Phase Hybrid | `0x03` Holding | PV1/PV2 W, Battery SOC/V/W, Grid & Load W, Grid V/Hz, Daily & Total kWh, Temp, Inverter SN |
| `solis_hybrid` | Solis RHI / S5 / S6 Hybrid | `0x04` Input | PV1/PV2 V/A, AC/Grid/Load W, Battery SOC/V, Daily Buy/Sell/Consumption, Temp, Inverter SN |
| `growatt_min_spf` | Growatt MIN / TL-X | `0x04` Input | PV1/PV2 V/A, AC Output, Grid V/Hz, Daily & Total kWh, Temp, State |
| `afore_bnr` | Afore BNR / BNT String | `0x03` Holding | PV1/PV2 V/A, AC Output, Grid V/Hz/A, Daily & Total kWh, Temp, State |
| `generic_solarman` | Any Solarman V5 Logger | `0x03` Holding | Starter 16-register map; pair with **Register Probe** to map custom registers |

---

## Quick Start

### Option 1: Run Directly with Python (Zero `pip install`)

Requires **Python 3.10+** (and **Node.js 20+** once to compile the offline web UI bundle).

```bash
git clone https://github.com/varunjoshi/raypacket.git
cd raypacket
npm install --prefix frontend
npm run build --prefix frontend
python app.py --open
```

Open `http://127.0.0.1:8080` on the same machine, or `http://<YOUR_HOST_IP>:8080` from any phone or tablet on your home Wi-Fi.

> **No inverter connected right now?** Click **Launch Demo Mode** on the home screen to seed realistic multi-day solar curves through the real Solarman V5 decoder. Demo data is isolated from live readings and can be cleared in one click from **Archive & Export**.

### Option 2: Run with Docker

```bash
git clone https://github.com/varunjoshi/raypacket.git
cd raypacket
docker compose up -d --build
```

Your settings and lifetime archive persist in `./data`. On Linux hosts, uncomment `network_mode: host` in [docker-compose.yml](docker-compose.yml) to enable `UDP 48899` automatic LAN discovery inside the container.

### Option 3: Linux / Raspberry Pi (`systemd`)

Copy the repository to `/opt/raypacket`, copy [deploy/raypacket.service](deploy/raypacket.service) to `/etc/systemd/system/raypacket.service`, and enable it:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now raypacket
```

---

## Mobile Apps (Android APK, iOS IPA & PWA)

RayPacket ships native **Android** and **iOS** companion apps (built with Capacitor under `frontend/android` and `frontend/ios`) plus an installable **Progressive Web App (PWA)**:

- **Download Pre-Built Releases:** Grab `raypacket-android.apk` and `raypacket-ios-unsigned.ipa` directly from [GitHub Releases](https://github.com/varunjoshi/raypacket/releases).
- **Android:** Install `raypacket-android.apk` directly on your phone, open RayPacket, and enter your local server address (for example `http://192.168.1.50:8080`).
- **iOS:** Install `raypacket-ios-unsigned.ipa` with AltStore, SideStore, Sideloadly, or Xcode signing. Or open `http://<YOUR_LAN_IP>:8080` in Safari and tap **Share -> Add to Home Screen** to install the full-screen PWA without sideloading.
- **Build Locally:**
  ```bash
  npm ci --prefix frontend
  npm run build --prefix frontend
  npx --prefix frontend cap sync
  # Android Studio: npx --prefix frontend cap open android
  # Xcode (macOS):  npx --prefix frontend cap open ios
  ```

---

## Configuration Options

| CLI Flag | Environment Variable | Default | Description |
| --- | --- | --- | --- |
| `--host` | `RAYPACKET_HOST` | `0.0.0.0` | Network interface to bind |
| `--port` | `RAYPACKET_PORT` | `8080` | HTTP server port |
| `--data-dir` | `RAYPACKET_DATA_DIR` | `data` | Directory for `config.json` and `raypacket.db` |
| `--open` | `n/a` | `false` | Open the web interface in your default browser |

---

## Local HTTP API & Exports

All endpoints are served locally with zero external network calls:

| Method & Endpoint | Description |
| --- | --- |
| `GET /api/health` | Lightweight JSON health check for Docker or local monitoring |
| `GET /api/status` | Active configuration, poller state, latest reading, and storage health |
| `GET /api/history?range=24h&granularity=raw\|5m\|1h` | Time-series readings and electrical distribution analytics |
| `GET /api/daily?days=30\|365\|all` | Daily energy, peak power, efficiency, and temperature rollups |
| `GET /api/report?mode=day\|month\|year\|total\|custom` | Flexible period report (`date`, `from`, `to`) with 4-way power/energy series and operation stats |
| `GET /api/devices` | Inverter and Wi-Fi Logger hardware metadata, serial numbers, and connection status |
| `GET /api/export.csv?range=all&granularity=raw\|hourly\|daily` | Standardized wide RFC-4180 CSV with UTC + local ISO-8601 timestamps and Unix epochs |
| `GET /api/export.ndjson?range=all` | Newline-delimited JSON including every decoded Modbus register |
| `GET /api/backup.db` | Atomic online SQLite backup safe during live polling |
| `POST /api/import` | Deduplicated archive import/merge from previous CSV or NDJSON files |
| `POST /api/discover` | Trigger local `UDP 48899` + `TCP 8899` logger scan |
| `POST /api/probe` | Read an arbitrary read-only Modbus register block (`0x03` / `0x04`) |

---

## Project Structure

```text
raypacket/
├── app.py                   # CLI entrypoint
├── raypacket/
│   ├── protocol.py          # Read-only Modbus RTU, Solarman V5 framing, UDP/TCP discovery
│   ├── profiles.py          # Inverter register profiles and decoding engine
│   ├── analytics.py         # Percentiles, trapezoidal integration, grid quality, sun position
│   ├── storage.py           # Local JSON config, SQLite archive, daily rollups, export/import
│   ├── poller.py            # Background polling loop and register probe
│   ├── openui_lang.py       # Local structured report synthesizer
│   ├── server.py            # Multi-threaded local HTTP server and JSON API
│   └── web/                 # Compiled offline web bundle (generated by vite build)
├── frontend/                # React + TypeScript + Vite + OpenUI source
├── deploy/                  # systemd service unit
├── tests/                   # Unit and end-to-end HTTP tests
├── Dockerfile               # Multi-stage Node + Python Alpine build
└── docker-compose.yml       # Ready-to-run Docker Compose stack
```

---

## Development & Testing

### Run Backend & API Tests

```bash
python -m unittest discover -s tests -v
```

### Rebuild the Frontend Bundle

Requires **Node.js 20+**. The UI is built with React, TypeScript, Vite, and [OpenUI](https://github.com/thesysdev/openui).

```bash
npm install --prefix frontend
npm run build --prefix frontend   # Compiles offline bundle into raypacket/web/
npm run dev --prefix frontend     # Optional dev server proxying /api to :8080
```

---

## Contributing & License

Contributions are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md) for adding new inverter profiles and [SECURITY.md](SECURITY.md) for our read-only safety guarantees.

Licensed under the [MIT License](LICENSE).
