# ranch-smart-home

A home-built smart-ranch system: a DIY weather station and temperature nodes, an always-on Raspberry Pi 5 "bridge"
that collects everything and serves a dashboard, a gate controller, an indoor driveway chime, a Garmin watch face,
a kitchen-tablet launcher, a Snapmaker A350 control page, the plans and firmware for a small tracked patrol robot, and an [offline reference kit](offline-kit/) (scripts and a download manifest only). It is written and maintained by one person, with
[Grok Bot](#built-with-grok-bot) agents helping to write, review, test and (with approval) deploy it.

Everything here has been **sanitized for publication**: no tokens, keys, Wi-Fi names or passwords, private IP
addresses, hostnames, MAC addresses, e-mail addresses or coordinates. Every such value is an obvious placeholder
(`RANCH_BRIDGE_IP`, `YOUR_WIFI_SSID`, `your_aio_username`, ...) or comes from a gitignored file with a committed
`*.example` template. See [Configuration and secrets](#configuration-and-secrets).

> Status labels used in this repo: **Running** (in daily use), **Built** (written and tested, not in daily use),
> **Draft** (written, deliberately not installed or flashed), **Planned** (no code yet).

## Architecture

```mermaid
flowchart LR
  subgraph Field["Field hardware"]
    WS["SparkFun Weather Shield<br>+ Arduino + wind/rain meters"]
    XB["XBee pair (ZigBee, AT mode)"]
    SH["D1 mini serial-to-Wi-Fi shim"]
    BBG["BeagleBone Green<br>weather station (Python)"]
    NODES["ESP8266 temp nodes<br>BME280 / DS18B20 / OLED"]
    GATE["Yunshan ESP-12F relay<br>gate controller"]
    SMK["Pit Boss smoker<br>(read-only)"]
    MESH["Meshtastic radio (USB)"]
    PRN["Snapmaker A350<br>dual-head printer"]
  end

  subgraph Pi["ranch-bridge: Raspberry Pi 5"]
    RX["xbee_weather_rx + wifi_shim"]
    ING["weather_ingest.py<br>(source select + failover)"]
    MQ[("Mosquitto MQTT")]
    WEB["Weather dashboard<br>:8080 /api/*"]
    HMI["Touchscreen HMI (PyQt5)<br>+ PIR screen control"]
    AIO["aio_weather.py / aio_status.py"]
    ALERT["IFTTT alerts<br>wind gust, mesh recap, smoker"]
    MP["mesh popup + 'grok wx' responder"]
    SNAP["A350 control page<br>:8740"]
  end

  WS --> XB --> SH --> RX --> ING
  BBG -->|"UDP / TCP"| ING
  NODES -->|"MQTT"| MQ
  ING --> MQ
  ING --> WEB
  MQ --> WEB
  SMK --> MQ
  MESH <--> MQ
  PRN <-->|"Luban HTTP, LAN"| SNAP
  MQ --> MP
  MQ --> HMI
  WEB --> HMI
  WEB --> ALERT
  GATE -->|"GET /api/status"| AIO
  WEB --> AIO

  AIO --> ADA[("Adafruit IO feeds<br>ranch-weather group")]
  ADA --> GARMIN["Garmin fenix 5 Plus<br>watch face"]
  WEB --> TABLET["Kitchen tablet launcher<br>(Android)"]
  ADA --> TABLET
  GATE --> TABLET
  ALERT --> IFTTT["IFTTT push notifications"]

  AGENTS["Grok Bot agents"] -.->|"SSH, HTTP, MQTT<br>(read-mostly)"| Pi
  AGENTS -.->|"build / flash with approval"| Field
  AGENTS -.-> GATE
  ROBOT["Tracked robot<br>(FireBeetle ESP32-S3)"] -.->|"planned: patrol reports"| AGENTS
```

The indoor driveway chime (`driveway-chime/`) is an ESP8266 D1 mini and DY-SV17F that plays MP3s from its own
web page; weather-alert audio stays off unless the firmware is built with `ALERTS_ENABLE` set to 1.

## Projects

| Folder | What it is | Status |
|---|---|---|
| [`weather-station/`](weather-station/) | SparkFun weather shield + XBee link firmware, BeagleBone station, ESP8266 temperature nodes (BME280 / DS18B20 / OLED), camp weather | Running |
| [`ranch-bridge/`](ranch-bridge/) | Raspberry Pi 5 services: ingest, MQTT, web dashboard, touchscreen HMI, Adafruit IO publishers, IFTTT alerts, Meshtastic bridge/popup, read-only smoker bridge, systemd units | Running |
| [`gate-controller/`](gate-controller/) | Yunshan relay firmware that pulses the gate operator's OPEN input, plus a Wi-Fi signal survey tool and a draft arrival-open flow | Running; arrival flow **Draft** |
| [`driveway-chime/`](driveway-chime/) | ESP8266 D1 mini + DY-SV17F MP3 playback for a driveway chime and numbered NWS alert sounds (trigger-input side not included) | Built |
| [`garmin-ranch-face/`](garmin-ranch-face/) | Connect IQ watch face for the Garmin fenix 5 / 5 Plus showing ranch weather, mesh and gate state | Running |
| [`kitchen-tablet/`](kitchen-tablet/) | Android home-screen launcher with live weather / gate / RV tiles, and a kid-friendly shared shopping-list web app | Running |
| [`snapmaker-a350-control/`](snapmaker-a350-control/) | Standalone web dashboard for a Snapmaker 2.0 A350 dual-extruder head: Luban API proxy, calibration tools, local STL staging | Running |
| [`tracked-robot/`](tracked-robot/) | FireBeetle ESP32-S3 firmware and servo tuner, an ESP32-S3 camera firmware draft, and the [roadmap](tracked-robot/ROADMAP.md) for a semi-autonomous patrol robot | Partly built; patrol is **Planned** |
| [`offline-kit/`](offline-kit/) | Offline reference library for a Windows PC: rebuild scripts and a manifest for Kiwix ZIMs, documents, and Ollama models. Weights and library files are not in the repo | Scripts |

### weather-station
Weather data comes from three independent paths so one failure never blanks the dashboard:
1. A **SparkFun Weather Shield** on an Arduino prints a CSV line each second; `sparkfun-xbee-station` frames it
   (`$WXA` / `$WXM` with an XOR checksum) and sends it over an **XBee ZigBee** link. The Pi side is
   `ranch-bridge/xbee-link/xbee_weather_rx.py`, reached through a small **D1 mini serial-to-Wi-Fi shim**
   (`esp8266-nodes/serial-to-wifi-shim`) and `wifi_shim.py`.
2. A **BeagleBone Green** (`beaglebone-station/`, Python, with drivers for BME280 / HTU21D / SI1145 / MPL3115-class
   sensors) prints the same 15-field CSV and sends it to the Pi; `weather_ingest.py` treats it as the primary feed
   and fails over to the XBee path if it goes stale.
3. **ESP8266 nodes** (`esp8266-nodes/`): a configurable temperature/humidity/pressure node that publishes retained
   MQTT JSON with OTA updates and a calibration offset stored in EEPROM, a DS18B20 backup thermometer that
   cross-checks the main station, an SSD1306 OLED weather display, and an offline "camp weather" access-point
   dashboard with a BME280.

### ranch-bridge
A Pi 5 running everything as systemd units (see [`ranch-bridge/systemd/`](ranch-bridge/systemd/)):
`weather_ingest.py` (SQLite history + `latest.json` + MQTT), `temp_selector.py` (chooses the headline outdoor
temperature by comparing sources with the nearest NWS observation), the web dashboard (`weather/web/server.py`,
port 8080, `/api/current`, `/api/history`, `/api/forecast`, `/api/sensors`, NWS alerts), a PyQt5 touchscreen HMI,
a PIR/touch **screen controller**, **Adafruit IO** publishers (`aio_weather.py` for weather feeds,
`aio_status.py` for mesh node count / last mesh text / gate open-closed), **IFTTT** alerts (wind gust, mesh recap,
smoker), a **Meshtastic** USB-serial to MQTT bridge, an on-screen mesh popup and a `grok wx` mesh responder, and a
strictly **read-only Pit Boss smoker bridge**. The Ranch Smoker page
([`ranch-bridge/smoker/smoker_web.py`](ranch-bridge/smoker/smoker_web.py), served at `/smoker` on the dashboard)
shows grill temperature and set point, probes 1–4, fan, igniter, and auger status, a history chart, and alerts.
It never sends a command to the grill. Alex uses this page in preference to the Pit Boss app.
Mosquitto runs from `docker/docker-compose.yml`
(broker config is intentionally not published; supply your own).

### gate-controller
Firmware for a Yunshan 7-30 V Wi-Fi relay (ESP-12F) that pulses a LiftMaster LA500UL's OPEN input.
Design goals visible in the code: a LAN-only allow-list, pulse-length and cooldown limits, a boot hold-off after reset, an optocoupler input that reports "confirmed closed", and host-compilable
unit tests for the decision logic. `GET /api/status` is the read-only endpoint other tools use; monitors and
dashboards never call the trigger endpoint. `arrival-open-draft/` is a drafted, **not installed** flow that would open
the gate on phone-geofence arrival through IFTTT and Adafruit IO, with secret + freshness + cooldown checks.
From the truck, Alex can ask Grok by voice to open the gate. The request is relayed to his Grok Bot agents, which pulse the gate controller's LAN-only, rate-limited trigger. The gate firmware has no in-vehicle client of its own.

### driveway-chime
Indoor MP3 playback on a Wemos / LOLIN D1 mini and a DY-SV17F module: a Track List web page, a TX-only UART
driver, and an optional weather-alert audio path in `alerts.h` that is compiled out unless `ALERTS_ENABLE` is 1.
The driveway sensor / trigger-input side is not included. Wiring and the track map are in
[`driveway-chime/`](driveway-chime/). The weather alert audio path was reported not working on Dec 5, 2026.

### garmin-ranch-face
A Monkey C watch face (240x240 round MIP) with time, date, moon phase, battery, heart rate, elevation, watch
barometer, sunrise/sunset, steps, and a ranch block (temperature, wind, gust, rain, data age) read from Adafruit IO
every 5 minutes by a background service, plus mesh and gate lines. The AIO key is entered in the Garmin Connect app,
never compiled into the source.

### kitchen-tablet
`launcher/` is a Kotlin / Jetpack Compose home-screen replacement for an Android tablet with live Weather, Gate and
RV-temp tiles (GET-only: it can never open the gate), a favorites dock and a searchable app drawer; the Adafruit IO key is stored in
EncryptedSharedPreferences. `family-list/` is a stdlib-only Python web app (PWA) for a shared shopping list: big
favorite-item buttons, quantities, who-added, LAN-only access control, and a unit-test suite.

### snapmaker-a350-control
[`snapmaker-a350-control/`](snapmaker-a350-control/) is a standalone control page for a Snapmaker 2.0 A350 with the dual-extruder head.
It is the tool Alex uses to run that printer, and it is written so other A350 owners can run the same folder on their own machine:
copy `config.env.example`, set `SNAP_HOST` to the printer's Luban HTTP address, and start `app.py`. The page proxies the printer API
(the browser never sees the session token), adds connection reuse, jog, temperatures, per-nozzle extrude, e-steps, Z and XY nozzle offset,
bed-mesh display, and local STL staging that is never sent to the printer. It runs on the Pi and talks to the printer on the LAN (port 8740).
Tests, from that directory: `python3 -m unittest discover -s tests -p 'test_*.py' -v` (9 tests) and `for test in tests/test_*.js; do node "$test"; done` (6 files).

### offline-kit
[`offline-kit/`](offline-kit/) rebuilds a Windows offline library (Kiwix, local Ollama models, and a document list) from `manifest.json`. The repository holds the scripts and the manifest. Model weights, ZIMs, PDFs, and map or well data stay out. The repository MIT license covers those scripts only.

### tracked-robot
A tracked robot built around a DFRobot FireBeetle 2 ESP32-S3 and a PCA9685 servo driver. Today: safety-first
firmware (output-enable latching, full-off readback, watchdogs, no drive/arm path), a web servo tuner with a
read-only accelerometer, and a separate drafted camera + tank-drive firmware for a XIAO ESP32-S3 Sense.
The semi-autonomous porch-dock patrol robot is the goal: see **[tracked-robot/ROADMAP.md](tracked-robot/ROADMAP.md)**
for what is built versus planned.

## Hardware

| Area | Parts used in this repo |
|---|---|
| Hub | Raspberry Pi 5 (8 GB), 7" 1024x600 HDMI touchscreen with USB touch, PIR sensor on a GPIO, Docker |
| Weather | SparkFun Weather Shield + weather meters (wind/rain), Arduino Uno-class board, XBee S2 (ZigBee) pair + FTDI XBee Explorer, BeagleBone Green + weather cape |
| Nodes | Wemos / LOLIN D1 mini (ESP8266), BME280, DS18B20, SSD1306 128x64 OLED |
| Gate | Yunshan "WIFI-RELAY" 7-30 V ESP-12F board (HW-622), LiftMaster LA500UL gate operator, PC817 optocoupler input |
| Chime | Wemos / LOLIN D1 mini (ESP8266), DY-SV17F MP3 module (UART, built-in amp), 4–8 Ω speaker |
| Radio | Meshtastic-compatible LoRa radio on USB serial |
| Cooking | Pit Boss Wi-Fi pellet grill (read-only monitoring) |
| Printer | Snapmaker A350 dual-head 3D printer |
| Wearable | Garmin fenix 5 / fenix 5 Plus (Connect IQ 3.x) |
| Tablet | Android tablet (API 26+) |
| Robot | DFRobot FireBeetle 2 ESP32-S3 (N4), PCA9685 16-channel servo driver, analog 3-axis accelerometer, XIAO ESP32-S3 Sense (OV2640 camera), tracked chassis with servo-style PWM drive |

## Adafruit IO feeds

Group `ranch-weather` (names the Garmin face and tablet already parse):
`temperature`, `humidity`, `wind-speed`, `wind-gust`, `rain`, `pressure` (published once a minute by `aio_weather.py`;
stale or out-of-range values are skipped to respect the free-plan rate limit), and `nodes`, `mesh`, `gate`
(published by `aio_status.py` on change, with a 5-minute heartbeat; gate is read-only).
The username and key come from `config.env`; nothing is hard-coded.

## Configuration and secrets

* Copy each `*.example` file (`config.env.example`, `secrets.h.example`, `wifi_secret.h.example`,
  `ota_secret.h.example`, ...) to its real name next to it. The real names are in `.gitignore`.
* Python services read `config.env` / environment variables; Arduino sketches include a gitignored `secrets.h`.
* Set your own location with `RANCH_LAT` / `RANCH_LON` and your nearest NWS station with `NWS_STATION_ID`
  (see `ranch-bridge/weather/weather.env.example`). The shipped defaults are examples, not a real place.
* Address placeholders such as `RANCH_BRIDGE_IP` and `GATE_CONTROLLER_IP` appear in docs and in default URLs: replace them with your own.
* Documentation-range addresses (`192.0.2.x`, `198.51.100.x`, `203.0.113.x`) in code and tests are examples only.
* Firmware images, logs and build output are not in the repo (see `.gitignore`).

## Built with Grok Bot

This system is built and operated together with **Grok Bot**, an AI assistant that runs on its own always-on Linux
box and works through the same interfaces a person would: SSH to the Pi, HTTP and MQTT on the LAN, the Arduino /
Gradle / Connect IQ toolchains on the build PC, and the Adafruit IO and IFTTT APIs.

### How we build
Grok Bot writes, tests, and debugs the code, and diagnoses wiring problems from photos Alex takes with his phone camera.
Alex does the physical side: assembling, wiring, and soldering the hardware, and installing it around the ranch.

What the agents do here:
* **Write and review code**, including the tested decision logic (gate allow-list and cooldown, arrival guards,
  servo-tuner safety policy, stale-data handling) and the hardware notes that sit beside each firmware sketch.
* **Operate and diagnose**: read the dashboard, MQTT topics, systemd journals and Adafruit IO feeds to explain what
  the system is doing. (The Pi itself also answers `grok wx` on the Meshtastic mesh with the current weather.)
* **Build and flash firmware only with explicit approval.** Several projects (`gate-controller`, `tracked-robot`)
  carry hard-hold notes: output-enable lines are verified safe first, flashes happen one step at a time, and
  rollback images and notes are kept next to the firmware.
* **Stay read-only where it matters**: the gate status poller, the smoker bridge and the tablet launcher
  never issue commands; the only thing that can open the gate is the relay's own trigger endpoint, which is LAN-only
  and rate-limited in firmware.
* **Open the gate by voice.** From the truck, Alex can ask Grok by voice to open the gate. The request is relayed to his Grok Bot agents, which pulse the gate controller's LAN-only, rate-limited trigger.
* **Plan next steps** such as the patrol robot in [`tracked-robot/ROADMAP.md`](tracked-robot/ROADMAP.md). A patrol
  agent would be dispatched on missions and would report findings back the same way these agents report today.

## License

MIT, see [LICENSE](LICENSE).
