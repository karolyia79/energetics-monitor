# ⚡ Energetics Monitor

<p align="center">
  <a href="#english">🇬🇧 English</a> &nbsp;|&nbsp; <a href="#magyar">🇭🇺 Magyar</a>
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-GPLv3-blue.svg" alt="License: GPL v3"></a>
</p>

---

<a id="english"></a>

## 🇬🇧 English

**Local-first, cloud-free, Home Assistant-powered building energetics, heating, utility cost, and heat-loss analytics platform.**

Built on a Python **FastAPI** backend, **SQLite** (`data/energy_analytics.db`) storage, native **C++** utilities (`engine/`), **Core Engine** building-physics, telemetry-processing, and MQTT publishing modules (`core_engine/`), and a responsive, multi-theme, multi-language browser **Web UI** (`web_ui/`).

---

### 📋 Table of Contents

1. [Key Features](#en-features)
2. [Project Structure](#en-structure)
3. [Installation](#en-installation)
4. [First Startup & Security](#en-security)
5. [Step-by-Step User Guide](#en-guide)
6. [Environment Variables](#en-env)
7. [Updates, Backups & Troubleshooting](#en-troubleshooting)
8. [License](#en-license)

---

<a id="en-features"></a>
### ✨ Key Features

#### 🌐 Multi-Language UI (i18n) & Custom Currency
- **Full Hungarian & English localization:** complete translation across the Web UI, API responses, diagnostics, PDF reports, and Home Assistant MQTT Discovery entities, with instant live switching (no restart required).
- **Extensible `.lang` dictionary loader (`language/*.lang`):** add any new language by dropping a JSON `.lang` file into the `language/` folder — it is automatically detected under *System Settings → General → Language*.
- **Custom Currency:** freely enter any currency symbol or code (e.g. `Ft`, `EUR`, `€`, `USD`, `$`, `CHF`) under *System Settings → General*. Stored in SQLite and applied consistently across all views, charts, PDF reports, and MQTT Discovery units without altering stored numeric values.

#### 🏠 Building Physics & Heat-Loss Model
- **Multi-story building geometry & slab assemblies:** per-room floor level (`-2` to `+3`), heated/unheated flag, lower/upper boundary (*ground*, *unheated space*, *heated level*, *exterior*), exterior wall and plinth lengths, plus a custom **floor & slab layer catalog** with calculated or manual $U$-values.
- **Extended opening & ventilation model:**
  - Windows, exterior doors, and **garage doors** (`garage_door`, 4 subtypes) with size-dependent, edge-loss-adjusted $U$-values.
  - Frame materials (`PVC`, `PVC + Aluminum`, `Modern wood`, `Wood-Aluminum`, `Old wood`, `Aluminum`), solid/unglazed (`glazing_layers = 0`) openings, and custom glass dimensions.
  - **Double openings** (outer + inner plane) computed via series thermal resistance (*closed* or *slightly ventilated* air gap) without double-counting opening area.
  - Contact sensors (`window_contact`, `door_contact`) linked directly to openings for live ventilation heat-loss calculations.
- **Empirical (measured) heat loss & Energy Rating (`A+++` – `I`):**
  - Energy balance integrated over continuous 24+ hour heating periods (high accuracy at 7+ days), accounting for building thermal mass ($\tau$), outdoor-temperature-dependent heat-pump/AC COP, and gas meter consumption.
  - Automatic **incomplete heat-metering detection:** flags unmetered heat sources (e.g., fireplace or sensorless boiler) so measured $\text{W/K}$ values are never skewed.
  - Downloadable **PDF Energy Analysis Report** (`/api/reports/analysis.pdf`).

#### 🔥 4-Branch Heating Mix, Gas Heating, Cooling & HVAC Auxiliaries
- **4-branch heating split:** **Wood / Solid-fuel + Buffer**, **Natural Gas (Gas Boiler)**, **Air Conditioner / Heat Pump (SCOP)**, and **Direct Electric Heating ($\text{SCOP}=1$)**.
- **Dedicated tracking for heating, cooling & HVAC auxiliaries:** separately tracks AC heating (`ac_elec_kwh`), cooling (`cooling_elec_kwh`), direct electric heating (`direct_elec_kwh`), and **HVAC auxiliary loads** (`mech_elec_kwh` — fan-coil fans, circulation pumps, boiler-room auxiliaries).
- **Accurate gas heating model:**
  - Monotonic `gas_meter` role with meter-replacement/reset protection, pairable directly to a gas boiler.
  - Configurable calorific basis (**lower $H_u$** or **higher $H_s$**), $\text{MJ/m}^3 \leftrightarrow \text{kWh/m}^3$ conversion, boiler efficiency, and daily non-heating gas deduction (DHW + cooking).
  - **Zero double-counting:** when a gas boiler is measured by both hydronic sensors (`supply_temp` / `return_temp`) and a gas meter, heat input is counted only once.
- **Electric heater level tracking:** `electric_heater_level` role (`select.*`, `input_select.*`, `number.*`, `input_number.*`) with 1–3 power levels. Priority order: **1. Live HA wattmeter → 2. Live level entity → 3. Manual W → 4. Nominal power (100%)**.
- **Buffer & hydraulic interlocks + counter guard:** buffer pump start and return thresholds, active/passive fan-coil output, manifold circuit flow rates (`L/min`), and automatic filtering of cumulative (`kWh`) counters from instantaneous power integration.

#### 📡 Two-Way Home Assistant Integration (HA Publish — MQTT Auto-Discovery)
- **Native Home Assistant device:** appears as a standalone device under Home Assistant MQTT with 15 computed entities, `retain` support, and automatic `online` / `offline` (LWT) availability tracking.
- **Dedicated *HA Publish* view:** broker configuration (host/IP, port, username, encrypted password storage, TLS, custom discovery & entity prefixes), live connection test, click-to-copy `entity_id`s, one-click publish all / single topic, and one-click Discovery cleanup.
- **Group & per-topic scheduler:** 4 sensor groups configurable by **interval** (`30 s` – `24 h`) or **fixed daily time** (`HH:MM`), with per-topic override or disable (automatically removing disabled Discovery entries).
- **Restart-safe scheduling & isolated background loop:** last-sent timestamps persist in SQLite (`mqtt_publish_config`); an unreachable broker never stalls telemetry sampling.
- **Published sensor groups:**
  - **Heating & Buffer:** stored buffer heat (`kWh`), estimated buffer autonomy (`h`), live building heat loss (`kW`), hydronic thermal output (`kW`), live hourly heating cost (`<currency>/h`).
  - **Utilities & Quotas:** today's cost, current month cost, monthly heating/cooling/HVAC cost, projected annual cost (`<currency>`), plus gas and electricity quota utilization (`%`).
  - **Building Energetics:** energy rating (`A+++`–`I`) and empirical heat loss (`W/K`).
  - **Status & Alerts (`binary_sensor`):** monthly meter dictation due (`dictation_due`) and daily consumption spike detected (`anomaly_detected`).

#### 🧾 Energy Costs, Utility Reports & ROI Planner
- **12-month billing year:** customizable start date (defaults to August 1 – July 31) with pro-rata annual projections.
- **Hybrid meter tracking (Manual + Home Assistant) & dictation reminders:** per-utility source mode (*Hybrid*, *HA only*, *Manual only*), direct HA meter entity binding, and monthly dictation day (`1–28`). Historical manual readings seamlessly stitch together with HA telemetry without double-counting.
- **Optional tiered pricing & subsidized quotas:** globally or per-utility toggleable tiers for gas (with large-family allowance) and electricity, optional H-tariff, dedicated **PV export meter** (`elec_export_meter`) with **Gross (monthly)** and **Net metering** modes, firewood logging (`q` / `kg` / `m³` / `forest m³`), and independent **Water** and **Sewage** utilities (mirroring water meter or separate `sewage_meter`, e.g., for private wells).
- **Detailed Utility Reports & PDF export (`/api/reports/energy-costs.pdf`):** daily, weekly, monthly, yearly, and custom date ranges, automated narrative summaries, interactive SVG charts, and a scrollable 7-day breakdown.
- **ROI Planner:** material, labor, and subsidy tracking with automatic payback period and 10-year net balance calculations, synced bidirectionally with Energy Costs.

#### 🔄 Home Assistant LTS Sync, Anomaly Watcher & Snapshot Recovery
- **HA Long-Term Statistics (LTS) sync:** import up to **1–2 years** of historical daily meter data directly via the Home Assistant WebSocket API (*fill missing days* or *overwrite*) with spike filtering.
- **Automatic restore points:** every LTS sync, manual daily edit, and snapshot repair creates an automatic restore snapshot (`energy_sync_backups`) without touching manual readings or tariffs.
- **Anomaly Watcher & Daily Editor:** flags outliers via physical limits and statistical medians; legitimate spikes (e.g., EV charging, welding, pool filling) can be **approved** with a note or unapproved anytime, while faulty days can be edited manually or re-synced from HA in one click.
- **Database Anomaly Scanner & Snapshot Rebuilder** (*System Settings → Database*): compares `daily_energy_rollup` against re-integrated `telemetry_snapshots` and supports **per-cell**, **per-day**, or **batch** restoration.

#### 🔐 Built-In Security & Authentication
- **Dedicated login & initial setup screen:** signed `HttpOnly` session cookie (`ea_session`), salted `PBKDF2-HMAC-SHA256` password hashing (**600,000 iterations** with automatic re-hashing on login), and brute-force rate limiting.
- **Offline Recovery Key:** one-time recovery key for password resets without email (plus CLI fallback: `python -m web_ui.reset_password`).
- **Protected security switches, DB maintenance & timed terminal:** built-in terminal runs with `shell=False`, requires password re-verification + risk acknowledgment, and auto-locks after 10 minutes of inactivity. All database maintenance endpoints (`db-sync`, `db-backup`, `db-vacuum`, `db-reset`, `db-anomalies/repair`) require admin authentication.
- **CSRF, Reverse-Proxy, Input & Host protection:** `Origin`/`Referer`/`Sec-Fetch-Site` validation with trusted reverse-proxy support (`ENERGY_TRUST_PROXY_HEADERS` + `ENERGY_TRUSTED_PROXIES` right-to-left XFF anti-spoofing and `X-Forwarded-Host`), pure-ASGI `JsonSafetyMiddleware` rejecting `NaN`/`Infinity` payloads, HA URL validation, optional `ENERGY_ALLOWED_HOSTS` allowlist, and HTTP Basic Auth compatibility for scripts.

#### 🎨 UI, Status Bar & One-Click GitHub Release Updater / Rollback
- **Top status bar:** live clock, clickable energy rating badge (`A+++`–`I`), current month's active utility totals, and sidebar dictation alert.
- **5 built-in skins:** *Home Assistant style*, *Dark*, *Light*, *Sharp*, and *High-Tech*, plus toggleable 10 s live refresh.
- **Built-in GitHub Release updater & Rollback selector:** checks `karolyia79/energetics-monitor` releases every 15 minutes and lets you install any published release or roll back to an earlier version directly from *System Settings → Updates*. Enforces SHA256 verification by default, creates automatic SQLite backups (`pre_update_*.db` / `pre_rollback_*.db`), preserves your database, HA token, backups, and `venv`, updates dependencies and schema, and restarts the service.

---

<a id="en-structure"></a>
### 📁 Project Structure

```text
energetics-monitor/
├── LICENSE                        # GNU General Public License v3.0
├── VERSION                        # Currently installed version
├── requirements.txt               # Python dependencies (FastAPI, paho-mqtt, websockets, reportlab...)
├── language/                      # Extensible JSON translation packs (*.lang)
│   ├── hu.lang                    # Hungarian dictionary
│   └── en.lang                    # English dictionary
├── core_engine/                   # Background sampling, HA processing, MQTT publishing, physics
│   ├── background_sampler.py      # Continuous background telemetry & MQTT publishing loop
│   ├── ha_processor.py            # Live HA telemetry, meter deltas, gas heat, daily rollup
│   ├── ha_publisher.py            # MQTT Auto-Discovery client, scheduler & HA sensor publisher
│   ├── ha_lts_sync.py             # HA WebSocket LTS sync, anomaly scanner & snapshot rebuilder
│   ├── heating_physics.py         # Buffer, fan-coil, AC COP/EER, auxiliaries, heater levels
│   └── param_calibrator.py        # Building physics U-values, slab layers & calibration
├── engine/                        # Native C++ components (db_migrator.hpp, logger.hpp)
├── data/
│   ├── schema.json                # SQLite schema definition
│   ├── energy_analytics.db        # SQLite database (protected in .gitignore)
│   ├── system.log                 # Error-focused system log
│   └── backups/                   # Automatic and manual backups (protected in .gitignore)
└── web_ui/
    ├── app.py                     # FastAPI application and main endpoints
    ├── i18n.py                    # Language loader, ContextVar middleware helper & custom currency API
    ├── security.py                # Auth, PBKDF2 hashing, session cookies, CSRF, terminal guard
    ├── db_migrator.py             # Schema synchronization from schema.json
    ├── entity_grouping_routes.py  # HA entity grouping & device pairing
    ├── ha_publish_routes.py       # MQTT publish config, connection test & manual trigger API
    ├── system_update_routes.py    # GitHub Release self-updater & DB snapshot anomaly endpoints
    ├── dashboard/                 # Analysis, ROI, Energy Costs, Charts, PDF reports
    └── static/                    # HTML, CSS, JS (i18n.js, ha_layout.js, ha_publish_view.js...)
```

---

<a id="en-installation"></a>
### 🧰 Installation

#### 1. System dependencies & clone

```bash
sudo apt update
sudo apt install -y python3 python3-pip python3-venv build-essential curl git
git clone https://github.com/karolyia79/energetics-monitor.git ~/energy-analyzer
cd ~/energy-analyzer
```

#### 2. Python virtual environment & packages

```bash
cd ~/energy-analyzer
python3 -m venv venv
source venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

#### 3. Create & start the `systemd` service

Create `/etc/systemd/system/energetics-monitor.service` (replace `<user>` with your Linux username; `Restart=always` and `RestartSec=5` enable automatic restarts after self-updates):

```ini
[Unit]
Description=Energetics Monitor FastAPI Service
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=<user>
WorkingDirectory=/home/<user>/energy-analyzer
ExecStart=/home/<user>/energy-analyzer/venv/bin/uvicorn web_ui.app:app --host 0.0.0.0 --port 8080
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

*(If running behind a reverse proxy or on localhost only, use `--host 127.0.0.1`.)*

Enable and start the service:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now energetics-monitor.service
systemctl is-active energetics-monitor.service
```

The Web UI is now available at `http://<server-ip>:8080`.

---

<a id="en-security"></a>
### 🔐 First Startup & Security

1. Open `http://<server-ip>:8080` in your browser.
2. On a fresh installation, create your admin username and password (at least 8 characters) in the setup overlay and **save the generated one-time Recovery Key** in a safe place. *(Existing installations still using the legacy default credentials will be prompted to change the password under **System Settings → General**.)*
3. Under **System Settings → General**, you can configure:
   - **Language & Currency:** switch UI language instantly and enter your preferred currency symbol/code (e.g. `EUR`, `€`, `USD`, `$`, `Ft`).
   - **Password authentication:** enabled by default; disabling requires current password + risk acknowledgment (recommended only on fully isolated LANs).
   - **Built-in terminal:** locked by default; requires active password auth, password re-confirmation, and automatically locks after 10 minutes of idle time.

---

<a id="en-guide"></a>
### 📖 Step-by-Step User Guide

1. **Building, Rooms & HVAC (*Settings*):** enter total heated area, ceiling height, heated floors, rooms (mark basements/garages as *Unheated*), wall/slab insulation, slab assemblies, openings (windows/doors/garage doors/double openings), heat emitters, heat generators, hydraulic components, and solar/battery specs.
2. **Home Assistant Connection (*HA Entities*):** enter your Home Assistant URL and Long-Lived Access Token, load entities, assign roles (`outdoor_temp`, `room_temp`, `buffer_temp`, `supply_temp`, `return_temp`, `gas_meter`, `elec_meter`, `elec_export_meter`, `water_meter`, `sewage_meter`, `pv_power`, `house_load_power`, `grid_power`, `hvac_power`, thermostats, relays, `electric_heater_level`, contact sensors), and click **Save**.
3. **Publish Sensors to Home Assistant (*HA Publish*):** configure your MQTT broker, run **Test Connection**, adjust group/topic schedules, enable publishing, save, and click **Publish all active now**.
4. **Energy Costs, Reports & HA LTS Sync (*Energy Costs*):** set billing year, tariffs, PV billing mode, sewage mode, and monthly dictation days; optionally import 30–730 days of historical data via **HA LTS Sync**, log manual readings or firewood, inspect reports, export PDFs, and review outliers via the **Anomaly Watcher**.
5. **Analysis, ROI & Charts (*Analysis*, *ROI*, *Charts*):** inspect your `A+++`–`I` rating, 4-branch heating breakdown, envelope $U$-value audit, room heat-loss ranking, investment payback table, and downloadable PDF reports.

---

<a id="en-env"></a>
### 🧩 Environment Variables

Optional variables for the `systemd` `[Service]` block (`Environment="KEY=VALUE"`):

| Variable | Description |
| :--- | :--- |
| `ENERGY_ALLOWED_HOSTS` | Comma-separated allowlist of `Host` headers (e.g. `localhost,127.0.0.1,192.168.1.10`) to prevent DNS rebinding. |
| `ENERGY_ENABLE_TERMINAL` | Set to `1` to enable the built-in terminal at the environment level (otherwise controlled by the timed unlock in *System Settings → General*). |
| `ENERGY_TERMINAL_IDLE_SEC` | Idle auto-lock timeout in seconds for the built-in terminal (`60`–`3600`, default: `600`). |
| `ENERGY_UI_PASSWORD` | Fallback password for HTTP Basic Auth / scripted access (username: `ENERGY_UI_USER`, default: `admin`). |
| `ENERGY_UPDATE_REQUIRE_CHECKSUM` | SHA256 verification policy for GitHub Release updates: unset = required by default (with explicit UI override for older checksumless releases), `1` = strictly enforced, `0` = optional. |
| `ENERGY_TRUST_PROXY_HEADERS` | Set to `1` behind a trusted reverse proxy to honor `X-Forwarded-For`, `X-Real-IP`, `X-Forwarded-Proto`, and `X-Forwarded-Host` (only accepted from `ENERGY_TRUSTED_PROXIES`). |
| `ENERGY_TRUSTED_PROXIES` | Comma-separated proxy IPs or CIDRs trusted for forwarded headers (default: `127.0.0.1/32,::1/128`). |
| `ENERGY_COOKIE_SECURE` | Set to `1` to always mark the session cookie as `Secure` (HTTPS only). |

---

<a id="en-troubleshooting"></a>
### 🔧 Updates, Backups & Troubleshooting

- **Web UI updates:** **System Settings → Updates → Check for updates → Start update**. Press **`Ctrl + F5`** in the browser afterward.
- **Database maintenance & snapshot repair:** under **System Settings → Database**, create manual backups, run `VACUUM`, sync `schema.json`, or launch the **DB Anomaly Scanner & Snapshot Rebuilder**.
- **System log:** all backend errors are logged to `data/system.log` and viewable under **System Settings → Logs**.
- **Linux service log:** `journalctl -u energetics-monitor.service -f`

---

<a id="en-license"></a>
### 📄 License

Copyright (C) 2026 **András Károlyi** (`karolyia79`)

This project is licensed under the **GNU General Public License v3.0 (GPL-3.0)** — see the [LICENSE](LICENSE) file for the full text.

- You are free to **use, study, modify, and redistribute** this software.
- Any distributed modifications or derivative works must also be licensed under **GPL-3.0** with source code made available.
- Provided **"AS IS"**, without warranty of any kind.

---
---

<a id="magyar"></a>

## 🇭🇺 Magyar

**Lokális, felhőmentes, Home Assistant alapú épületenergetikai, fűtés-, rezsi- és hőveszteség-elemző rendszer.**

Python **FastAPI** backendből, **SQLite** (`data/energy_analytics.db`) adattárból, natív **C++** elemzőmotorból (`engine/`), **Core Engine** fizikai, telemetria-feldolgozó és MQTT publikáló modulokból (`core_engine/`), valamint reszponzív, többtémás (skin-támogatott) és többnyelvű böngészős **Web UI** felületből (`web_ui/`) épül fel.

---

### 📋 Tartalomjegyzék

1. [Főbb funkciók](#hu-funkciok)
2. [Projektstruktúra](#hu-struktura)
3. [Telepítés](#hu-telepites)
4. [Első indulás és biztonsági beállítások](#hu-biztonsag)
5. [Részletes használati útmutató (lépésről lépésre)](#hu-hasznalat)
6. [Környezeti változók](#hu-kornyezet)
7. [Frissítés, biztonsági mentés és hibaelhárítás](#hu-hibaelharitas)
8. [Licenc](#hu-licenc)

---

<a id="hu-funkciok"></a>
### ✨ Főbb funkciók

#### 🌐 Többnyelvű felület (i18n) és egyedi pénznem
- **Teljes magyar / angol lokalizáció:** a teljes Web UI, az API üzenetek, a diagnosztikák, a PDF riportok és a Home Assistant MQTT Discovery entitások egyaránt többnyelvűek, azonnali, újraindítás nélküli nyelvváltással.
- **Bővíthető `.lang` szótárrendszer (`language/*.lang`):** bármilyen új nyelv hozzáadható egy JSON `.lang` fájl `language/` mappába másolásával — a rendszer automatikusan felismeri a *Rendszerbeállítások → Általános → Nyelv* kártyán.
- **Szabadon megadható pénznem:** manuálisan beírható pénznem-jelölés (pl. `Ft`, `EUR`, `€`, `USD`, `$`, `CHF`) a *Rendszerbeállítások → Általános* fülön. SQLite-ban tárolódik, és minden nézetben, diagramon, PDF riportban és MQTT szenzorban érvényesül a tárolt számértékek átváltása nélkül.

#### 🏠 Épületfizikai és hőveszteség-modell
- **Többszintes épületgeometria és szint-rétegzés:** helyiségenként megadható szint (`-2` – `+3`), fűtött/fűtetlen besorolás, alsó/felső határolás (*talaj*, *fűtetlen tér*, *fűtött szint*, *külső tér*), külső fal- és lábazathossz, valamint egyedi **födém- és padló-rétegrend katalógus** automatikus vagy kézi $U$-értékkel.
- **Bővített nyílászáró- és szellőzés-modell:**
  - Ablakok, ajtók és **garázsajtók** (`garage_door`, 4 altípus) méretfüggő, peremveszteséggel korrigált $U$-értékkel.
  - Keretanyagok (`PVC`, `PVC + Alumínium`, `Korszerű fa`, `Fa-Alumínium`, `Régi fa`, `Alumínium`), üveg nélküli (`glazing_layers = 0`) kivitel és egyedi üvegméret támogatása.
  - **Dupla nyílászárók** (külső + belső falsík) soros hőellenállással (*zárt* vagy *enyhén szellőző* légrés) a nyílásfelület duplázása nélkül.
  - Nyitásérzékelők (`window_contact`, `door_contact`) párosítása nyílászárókra dinamikus szellőztetési hőveszteség-számítással.
- **Empirikus (mért) hőveszteség és energetikai tanúsítvány (`A+++` – `I`):**
  - 24+ órás összefüggő fűtési időszakokra (7+ napnál kiemelt pontossággal) integrált hőmérleg, amely figyelembe veszi az épület hőtároló tömegét ($\tau$), a klímák külső hőmérséklet-függő COP-ját és a gázóra fogyasztását is.
  - Automatikus **hiányos hőmérés detektálás:** ha van nem mért hőforrás (pl. kandalló vagy szenzor nélküli kazán), a rendszer jelzi és nem torzítja el a mért $\text{W/K}$ értéket.
  - Letölthető **PDF energetikai riport** (`/api/reports/analysis.pdf`).

#### 🔥 4-ágú fűtési mix, gázfűtés, hűtés és HVAC gépészet követés
- **Önálló 4-ágú fűtési bontás:** **Vegyes/fatüzelés + puffer**, **Földgáz (gázkazán)**, **Klíma / hőszivattyú (SCOP)** és **Direkt elektromos fűtés ($\text{SCOP}=1$)**.
- **Fűtés, hűtés és HVAC gépészet szétválasztása:** külön méri és integrálja a klímák fűtési (`ac_elec_kwh`) és hűtési (`cooling_elec_kwh`) áramát, a direkt elektromos fűtést (`direct_elec_kwh`), valamint a **HVAC gépészeti segédüzemet** (`mech_elec_kwh` — fancoil ventilátorok, keringető szivattyúk, kazánházi segédüzem).
- **Pontos gázfűtés-modellezés:**
  - Növekvő számlálós **gázóra** (`gas_meter`) szerepkör óracsere- és nullázásvédelemmel, közvetlenül párosítható a gázkazánhoz.
  - Állítható fűtőérték-alap (**alsó $H_u$** vagy **felső $H_s$**), $\text{MJ/m}^3 \leftrightarrow \text{kWh/m}^3$ átváltás, kazánhatásfok és napi nem fűtési gáz (HMV + főzés) levonása.
  - **Duplaszámolás kizárása:** ha a gázkazán hője vízkörből (`supply_temp` / `return_temp`) és gázórából is mérve van, a motor csak egyszer számolja bele a hőmérlegbe.
- **Elektromos fűtések és befújók fokozat-követése:**
  - `electric_heater_level` szerepkör (`select.*`, `input_select.*`, `number.*`, `input_number.*`) és 1–3. fokozat profilok.
  - Prioritási sorrend: **1. HA wattmérő → 2. Élő fokozat-segédentitás → 3. Manuális W → 4. Névleges teljesítmény (100%)**.
- **Puffer- és hidraulikai retesz-kezelés + számlálóvédelem:** pufferszivattyú indítási és visszatérő küszöbök, fancoil aktív/passzív hőleadás, osztó-gyűjtő körök térfogatárama, valamint kumulatív (`kWh`) számlálók automatikusan kiszűrése a pillanatnyi teljesítmény-integrálásból.

#### 📡 Kétirányú Home Assistant integráció (HA Publikálás — MQTT Auto-Discovery)
- **Natív Home Assistant eszköz:** az Energetics Monitor önálló eszközként jelenik meg a Home Assistant MQTT integrációjában, 15 számított entitással, `retain` támogatással és automatikus `online` / `offline` (LWT) elérhetőség-követéssel.
- **Önálló *HA Publikálás* sidemenü-nézet:** közvetlenül a *HA Entitások* alatt elérhető felület MQTT bróker beállításokkal (hoszt/IP, port, felhasználónév, titkosított jelszótárolás, TLS, egyedi Discovery és entitás előtag), élő kapcsolatteszttel, kattintásra másolható `entity_id` azonosítókkal, azonnali teljes vagy szenzoronkénti küldéssel és egykattintásos Discovery-törléssel.
- **Csoportos és egyedi topic-szintű ütemező:** 4 külön szabályozható szenzorcsoport, mindegyiknél választható **intervallum** (`30 mp` – `24 óra`) vagy **fix napi időpont** (`HH:MM`). Bármelyik egyes topicnál egyedileg felülírható vagy kikapcsolható az ütemezés — kikapcsoláskor a rendszer automatikusan törli a felesleges Discovery bejegyzést a Home Assistantból.
- **Újraindítás-biztos ütemezés és elszigetelt háttérfutás:** az utolsó sikeres küldések ideje SQLite-ban (`mqtt_publish_config`) tárolódik; egy elérhetetlen bróker sem akasztja meg a mintavételezést.
- **Publikált szenzorcsoportok:**
  - **Fűtés & Puffer:** puffer tárolt hőenergia (`kWh`), puffer becsült áthidalási idő (`h`), pillanatnyi épület-hőveszteség (`kW`), vízköri leadott teljesítmény (`kW`), pillanatnyi fűtési költség (`<pénznem>/h`).
  - **Rezsi & Keretek:** mai, aktuális havi, havi fűtés/hűtés/HVAC gépészet és éves előrejelzett költség (`<pénznem>`), valamint gáz és villany rezsikeret kihasználtság (`%`).
  - **Épületenergetika:** energetikai besorolás (`A+++`–`I`) és empirikus épület-hőveszteség (`W/K`).
  - **Állapotok & Riasztások (`binary_sensor`):** esedékes havi diktálás (`dictation_due`) és kiugró napi adat (`anomaly_detected`).

#### 🧾 Energiaköltségek & Rezsi Monitor + Kimutatás & Megtérülés (ROI)
- **12 hónapos elszámolási időszak (rezsiév):** alapértelmezetten a magyar rezsiév (**augusztus 1. – július 31.**), szabadon állítható fordulónappal és időarányos éves előrejelzéssel.
- **Hibrid mérőóra-követés (Kézi + Home Assistant) és havi diktálás:**
  - Közművenként választható forrásmód (*Hibrid*, *Csak HA*, *Csak kézi*), közvetlen HA mérőentitás-választás és havi diktálási nap (`1–28.`).
  - A HA mérés indulása előtti kézi óraállások automatikusan, duplaszámolás nélkül összefűződnek a HA adatokkal; HA entitás hiányában az oldalsáv alján megjelenő értesítő figyelmeztet az esedékes havi diktálásra.
- **Magyar sávos kedvezményes keretek (globálisan és közművenként ki-/bekapcsolható):**
  - **Földgáz:** `63 645 MJ/év` alapkeret + **nagycsaládos pótlék** (3 gyermek után $+600\text{ m}^3$, minden további gyermek után $+300\text{ m}^3$), kedvezményes és piaci ár, havi alapdíj.
  - **Villamos energia és napelemes visszatáplálás:** `2 523 kWh/év` kedvezményes keret, 1./2. sáv ára, opcionális H-tarifa, önálló **kimenő PV villanyóra** (`elec_export_meter`) **Bruttó (havi)** és **Szaldó (nettó)** elszámolással, valamint havi **Visszaigényelve** jelölővel és összesítővel.
  - **Tűzifa / biomassza:** egységárak, `q` / `kg` / `m³` / `erdei m³` átszámítás, manuális napló vagy HA vízköri hőből becsült üzemmód.
  - **Víz és önálló Szennyvíz közmű:** külön-külön kapcsolható és árazható; a szennyvíz számolható a bejövő vízmérő alapján vagy **külön szennyvízmérővel** (`sewage_meter`, pl. saját kút esetén).
- **Részletes Rezsi Kimutatás & PDF export (`/api/reports/energy-costs.pdf`):** napi, heti, havi, éves és egyéni időszakos bontás, időszak-lapozó, automatikus szöveges kiértékelés, interaktív SVG diagramok és lapozható 7 napos napi energiafelhasználás elemzés.
- **Megtérülés (ROI) modul:** beruházási költségek (anyag + munkadíj − támogatás), automatikus megtérülési idő és 10 éves nettó egyenleg számítás, kétirányú árszinkronnal az Energiaköltségek modullal.

#### 🔄 Home Assistant LTS szinkronizálás, Kiugrás-figyelő & Snapshot helyreállítás
- **HA Long-Term Statistics (LTS) adatszinkronizálás:** akár **1–2 évnyi** történeti napi mérőóra-adat áthúzása közvetlenül a Home Assistant WebSocket API-n keresztül (*csak hiányzó napok pótlása* vagy *felülírás* módban), beépített tüske-szűréssel.
- **Automatikus visszaállítási pontok:** minden LTS szinkronizálás, kézi napi módosítás és snapshot helyreállítás előtt automatikus pillanatkép készül (`energy_sync_backups`), amely egy kattintással visszaállítható a kézi óraállások és árak érintése nélkül.
- **Kiugró adatok figyelő & Napi adatszerkesztő:** statisztikai medián és fizikai korlátok alapján kigyűjti a kiugró napokat; a jogos kiugrások (pl. EV töltés, hegesztés, medencetöltés) megjegyzéssel **jóváhagyhatók** és bármikor **visszavonhatók**, a hibás napok pedig kézzel szerkeszthetők vagy egy kattintással újrahúzhatók HA-ból.
- **Adatbázis anomália-kereső & Snapshot helyreállító** (*Rendszerbeállítások → Adatbázis műveletek*): összeveti a napi összesítő (`daily_energy_rollup`) táblát a percenkénti `telemetry_snapshots` mintákból újraintegrált értékekkel; oszlop- és dátumszűréssel támogatja a **cellánkénti**, **naponkénti** vagy **csoportos** helyreállítást.

#### 🔐 Beépített biztonság és saját bejelentkezés
- **Elhomályosított hátterű bejelentkező és kezdeti beállító felület:** aláírt `HttpOnly` munkamenet-süti (`ea_session`), sózott `PBKDF2-HMAC-SHA256` jelszótárolás (**600 000 iteráció**, automatikus frissítéssel belépéskor) és brute-force védelem.
- **Offline helyreállító kulcs:** egyszer használatos kulcs e-mail nélküli jelszó-visszaállításhoz (SSH vészhelyzeti parancs: `python -m web_ui.reset_password`).
- **Védett biztonsági kapcsolók, DB-karbantartás és időzített terminál:** a **Beépített terminál** `shell=False` módban fut, újbóli jelszó-megerősítést és kockázat-elfogadást igényel, és 10 perc tétlenség után automatikusan lezár. Minden adatbázis-karbantartó végpont (`db-sync`, `db-backup`, `db-vacuum`, `db-reset`, `db-anomalies/repair`) admin hitelesítéshez kötött.
- **CSRF, Reverse-Proxy, bemenet- és Host-védelem:** `Origin`/`Referer`/`Sec-Fetch-Site` ellenőrzés megbízható reverse-proxy támogatással (`ENERGY_TRUST_PROXY_HEADERS` + `ENERGY_TRUSTED_PROXIES` jobbról balra XFF spoofing védelemmel és `X-Forwarded-Host` támogatással), tisztán ASGI `JsonSafetyMiddleware` (`NaN`/`Infinity` kizárása), HA URL sémavalidálás, opcionális `ENERGY_ALLOWED_HOSTS` allowlist és HTTP Basic Auth kompatibilitás szkriptekhez.

#### 🎨 Felület, Állapotsáv & GitHub Release önfrissítő / Verzióválasztó (Rollback)
- **Felső energetikai állapotsáv:** valós idejű óra, kattintható épületenergetikai besorolás (`A+++`–`I`) és az aktuális naptári hónap bekapcsolt közműveinek összesített fogyasztása, valamint gyors kijelentkezés és diktálási értesítő az oldalsáv alján.
- **5 választható skin:** *Home Assistant style*, *Dark*, *Light*, *Szögletes* és *High-Tech*, valamint ki-/bekapcsolható 10 mp-es élő adatfrissítés.
- **Automatikus frissítés-ellenőrzés, önfrissítő és Rollback:** 15 percenként ellenőrzi a `karolyia79/energetics-monitor` GitHub kiadásait, és a *Rendszerbeállítások → Frissítés* fülön bármely publikált verzió telepíthető vagy visszaállítható. Alapértelmezetten SHA256-ellenőrzést alkalmaz, automatikus SQLite biztonsági mentést készít (`pre_update_*.db` / `pre_rollback_*.db`), megőrzi az adatbázist, a HA tokent, a mentéseket és a `venv` környezetet, frissíti a függőségeket és a sémát, majd újraindítja a szolgáltatást.

---

<a id="hu-struktura"></a>
### 📁 Projektstruktúra

```text
energetics-monitor/
├── LICENSE                        # GNU General Public License v3.0
├── VERSION                        # Aktuális telepített verzió
├── requirements.txt               # Python függőségek (FastAPI, paho-mqtt, websockets, reportlab...)
├── language/                      # Bővíthető JSON szótárcsomagok (*.lang)
│   ├── hu.lang                    # Magyar szótár
│   └── en.lang                    # Angol szótár
├── core_engine/                   # Háttérmintavételezés, HA feldolgozás, MQTT publikálás, fizika
│   ├── background_sampler.py      # Folyamatos háttér-mintavételező és MQTT publikálási ciklus
│   ├── ha_processor.py            # Élő HA telemetria, mérőóra-delta, gázfűtési hő, napi rollup
│   ├── ha_publisher.py            # MQTT Auto-Discovery kliens, ütemező és HA szenzor-publikáló
│   ├── ha_lts_sync.py             # HA WebSocket LTS szinkron, anomália-kereső és snapshot javító
│   ├── heating_physics.py         # Puffer, fancoil, klíma COP/EER, gépészet, elektromos fokozatok
│   └── param_calibrator.py        # Épületfizikai U-értékek, rétegrendek és kalibráció
├── engine/                        # C++ komponensek (db_migrator.hpp, logger.hpp)
├── data/
│   ├── schema.json                # SQLite sémadefiníció
│   ├── energy_analytics.db        # SQLite adatbázis (a .gitignore-ban védve)
│   ├── system.log                 # Hibaorientált rendszernapló
│   └── backups/                   # Automatikus és kézi mentések (a .gitignore-ban védve)
└── web_ui/
    ├── app.py                     # FastAPI alkalmazás és fő végpontok
    ├── i18n.py                    # Szótárbetöltő, ContextVar nyelvi kontextus és pénznem API
    ├── security.py                # Login, PBKDF2 hash, munkamenet-süti, CSRF, terminál-védelem
    ├── db_migrator.py             # Sémaszinkronizálás a schema.json alapján
    ├── entity_grouping_routes.py  # HA entitás-csoportosítás és eszköz-párosítás
    ├── ha_publish_routes.py       # MQTT publikálási konfiguráció, teszt és azonnali küldés API
    ├── system_update_routes.py    # GitHub Release önfrissítő és DB snapshot anomália végpontok
    ├── dashboard/                 # Elemzés, Megtérülés (ROI), Energiaköltségek, Diagramok, PDF
    └── static/                    # HTML, CSS, JS (i18n.js, ha_layout.js, ha_publish_view.js...)
```

---

<a id="hu-telepites"></a>
### 🧰 Telepítés

#### 1. Rendszerfüggőségek és forráskód letöltése

```bash
sudo apt update
sudo apt install -y python3 python3-pip python3-venv build-essential curl git
git clone https://github.com/karolyia79/energetics-monitor.git ~/energy-analyzer
cd ~/energy-analyzer
```

#### 2. Python virtuális környezet és csomagok telepítése

```bash
cd ~/energy-analyzer
python3 -m venv venv
source venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

#### 3. `systemd` szolgáltatás létrehozása és indítása

Hozd létre az `/etc/systemd/system/energetics-monitor.service` fájlt (a `<felhasznalo>` helyére írd a saját Linux felhasználónevedet; a `Restart=always` és `RestartSec=5` biztosítja az önfrissítés utáni automatikus újraindulást):

```ini
[Unit]
Description=Energetics Monitor FastAPI Service
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=<felhasznalo>
WorkingDirectory=/home/<felhasznalo>/energy-analyzer
ExecStart=/home/<felhasznalo>/energy-analyzer/venv/bin/uvicorn web_ui.app:app --host 0.0.0.0 --port 8080
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

*(Ha csak helyi gépről vagy reverse proxy mögül szeretnéd elérni, használd a `--host 127.0.0.1` beállítást.)*

Engedélyezd és indítsd el a szolgáltatást:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now energetics-monitor.service
systemctl is-active energetics-monitor.service
```

A webes felület ezután a `http://<szerver-ip>:8080` címen érhető el.

---

<a id="hu-biztonsag"></a>
### 🔐 Első indulás és biztonsági beállítások

1. Nyisd meg a böngészőben a `http://<szerver-ip>:8080` címet.
2. Friss telepítéskor a kezdeti beállító ablakban hozz létre saját admin felhasználónevet és legalább 8 karakteres jelszót, majd **mentsd el biztonságos helyre a generált egyszer használatos helyreállító kulcsot**. *(Korábbi telepítéseknél, ahol még az alapértelmezett jelszó aktív, a belépés után a rendszer a **Rendszerbeállítások → Általános** fülre irányít a kötelező jelszócseréhez.)*
3. A **Rendszerbeállítások → Általános** fülön állítható be:
   - **Nyelv és Pénznem:** azonnali nyelvváltás és szabadon beírható pénznem (pl. `Ft`, `EUR`, `€`, `USD`, `$`).
   - **Jelszavas beléptetés:** alapértelmezetten bekapcsolva; kikapcsolásához aktuális jelszó és biztonsági jóváhagyás szükséges (csak zárt otthoni hálózatban javasolt).
   - **Beépített terminálparancsok:** alapértelmezetten lezárva; kizárólag aktív jelszavas beléptetés mellett, újbóli jelszó-megerősítéssel oldható fel, és 10 perc tétlenség után automatikusan lezár.

---

<a id="hu-hasznalat"></a>
### 📖 Részletes használati útmutató (lépésről lépésre)

1. **Épület, helyiségek és gépészet (*Beállítások*):** add meg a fűtött alapterületet, belmagasságot, szinteket, helyiségeket (pince/garázs *Fűtetlen*), fal-/födém-/aljzat-szigetelést, szint-rétegzéseket, nyílászárókat (ablak, ajtó, garázsajtó, dupla nyílászáró), hőleadókat, hőtermelőket, HVAC elemeket és napelem/akkumulátor adatokat.
2. **Home Assistant kapcsolat (*HA Entitások*):** add meg a Home Assistant URL-jét és Long-Lived Access Tokenjét, töltsd be az entitásokat, rendeld hozzá a szerepköröket (`outdoor_temp`, `room_temp`, `buffer_temp`, `supply_temp`, `return_temp`, `gas_meter`, `elec_meter`, `elec_export_meter`, `water_meter`, `sewage_meter`, `pv_power`, `house_load_power`, `grid_power`, `hvac_power`, termosztátok, relék, `electric_heater_level`, nyitásérzékelők), majd kattints a **💾 Mentés** gombra.
3. **Számított szenzorok publikálása (*HA Publikálás*):** add meg az MQTT bróker adatait, futtass kapcsolattesztet, állítsd be a csoport-/topic-ütemezést, kapcsold be a publikálást, mentsd el, majd nyomj a **🚀 Összes aktív küldése most** gombra.
4. **Energiaköltségek, Kimutatás & HA LTS szinkron (*Energiaköltségek*):** állítsd be a rezsiévet, díjakat, PV elszámolást, szennyvíz módot és diktálási napokat; szükség esetén szinkronizálj 30–730 napot HA LTS-ből, rögzíts kézi óraállásokat vagy tűzifát, exportálj PDF-et, és kezeld a kiugrásokat a **🔍 Kiugró adatok & Napi szerkesztő** ablakban.
5. **Elemzés, Megtérülés & Diagramok (*Elemzés*, *Megtérülés*, *Diagramok*):** tekintsd át az `A+++`–`I` besorolást, a 4-ágú fűtési bontást, a szerkezeti $U$-auditot, a helyiségrangsort, a beruházások megtérülését és a letölthető PDF riportokat.

---

<a id="hu-kornyezet"></a>
### 🧩 Környezeti változók

A `systemd` unit `[Service]` blokkjában opcionálisan az alábbi környezeti változók adhatók meg (`Environment="KULCS=ÉRTÉK"`):

| Változó | Leírás |
| :--- | :--- |
| `ENERGY_ALLOWED_HOSTS` | Vesszővel elválasztott engedélyezett `Host` fejlécek listája (pl. `localhost,127.0.0.1,192.168.1.10`) DNS-rebinding ellen. |
| `ENERGY_ENABLE_TERMINAL` | `1` érték esetén környezeti szinten engedélyezi a beépített terminált (egyébként az Általános fül időzített feloldása vezérli). |
| `ENERGY_TERMINAL_IDLE_SEC` | A beépített terminál automatikus tétlenségi lezárása másodpercben (`60`–`3600`, alap: `600`). |
| `ENERGY_UI_PASSWORD` | Tartalék jelszó HTTP Basic Auth / szkriptes eléréshez (felhasználónév: `ENERGY_UI_USER`, alap: `admin`). |
| `ENERGY_UPDATE_REQUIRE_CHECKSUM` | SHA256 ellenőrzési szabályzat frissítéskor: nincs megadva = alapértelmezetten kötelező (régi, checksum nélküli kiadásoknál felületi jóváhagyással felülírható), `1` = szigorúan kötelező, `0` = opcionális. |
| `ENERGY_TRUST_PROXY_HEADERS` | `1` érték esetén reverse proxy mögött elfogadja az `X-Forwarded-For`, `X-Real-IP`, `X-Forwarded-Proto` és `X-Forwarded-Host` fejléceket (kizárólag `ENERGY_TRUSTED_PROXIES` IP-kről). |
| `ENERGY_TRUSTED_PROXIES` | Vesszővel elválasztott megbízható proxy IP-k / CIDR tartományok (alap: `127.0.0.1/32,::1/128`). |
| `ENERGY_COOKIE_SECURE` | `1` érték esetén a munkamenet-süti mindig `Secure` jelzőt kap (csak HTTPS). |

---

<a id="hu-hibaelharitas"></a>
### 🔧 Frissítés, biztonsági mentés és hibaelhárítás

- **Frissítés a Web UI-ból:** **Rendszerbeállítások → Frissítés → Frissítések keresése most → Frissítés indítása**. Frissítés után nyomj **`Ctrl + F5`**-öt a böngészőben.
- **Adatbázis karbantartás & Snapshot helyreállítás:** a **Rendszerbeállítások → Adatbázis műveletek** fülön bármikor készíthető kézi SQLite backup, `VACUUM` tömörítés, `schema.json` séma-szinkronizálás, illetve futtatható a **🔍 Anomália-kereső & Snapshot javító** a napi összesítők cellánkénti, napi vagy csoportos újraszámolásához.
- **Hibanapló:** minden Python és C++ motor hiba a `data/system.log` fájlba kerül, amely a **Rendszerbeállítások → Hibanapló (Log)** fülön szűrve is megtekinthető.
- **Szolgáltatás naplója Linuxon:** `journalctl -u energetics-monitor.service -f`

---

<a id="hu-licenc"></a>
### 📄 Licenc

Copyright (C) 2026 **Károlyi András** (`karolyia79`)

A projekt a **GNU General Public License v3.0 (GPL-3.0)** licenc alatt áll — a teljes, hivatalos angol szöveg a [LICENSE](LICENSE) fájlban található.

- A szoftver szabadon **használható, tanulmányozható, módosítható és terjeszthető**.
- Bármely terjesztett módosítást vagy származtatott művet szintén **GPL-3.0** licenc alatt, nyilvános forráskóddal kell kiadni.
- A szoftver **„ahogy van” (AS IS)**, mindennemű garancia nélkül kerül átadásra.
