# ranch-bridge (Raspberry Pi 5)

The always-on hub. Everything runs as a systemd service (see [`systemd/`](systemd/)). The units expect this
repository at `/opt/ranch-smart-home` and a service account named `ranch`. See [Install the systemd units](#install-the-systemd-units).

| Folder | Service | What it does |
|---|---|---|
| `weather/weather_ingest.py` | `ranch-weather-bridge` | Reads the SparkFun CSV (via the XBee PTY) and/or BeagleBone UDP; BeagleBone is primary, XBee is comparator and automatic failover. Publishes MQTT `ranch/weather/current`, writes `latest.json` and SQLite history. Applies `TEMP_OFFSET_F` calibration (raw kept as `tempf_raw`). |
| `weather/temp_selector.py` | `ranch-temp-selector` | Picks the headline outdoor temperature (main station vs DS18B20 comparator) by closeness to the nearest NWS observation (`NWS_STATION_ID`). |
| `weather/web/` | `ranch-weather-web` | Dashboard on port 8080: current conditions, extremes, history charts, forecast + sun/moon (`forecast_astro.py`), NWS alerts, sensor tiles, smoker page. JSON at `/api/current`, `/api/history`, `/api/forecast`, `/api/sources`, `/api/sensors`. |
| `weather/ranch_weather_gui.py` | (autostart) | PyQt5 touchscreen HMI with the same data, charts, 5-day forecast and sun/moon strip. `--demo` for synthetic data, `--screenshot` for headless renders. |
| `xbee-link/` | `xbee-weather-rx`, `wx-wifi-tty`, `xbee-link-watchdog` | Receives the framed XBee weather lines, validates the checksum, writes JSONL/CSV, publishes `ranch/weather/xbee/#`; TCP-to-PTY shim for the D1 mini; a watchdog that resets a wedged XBee link with backoff. |
| `aio/` | `ranch-aio-weather`, `ranch-aio-status` | Publish weather (once a minute, one batch per interval) and mesh/gate status (on change + 5-minute heartbeat) to Adafruit IO group `ranch-weather`. Gate is read-only. |
| `mesh/` | `mesh-popup`, `ranch-wind-alert` (+ bridge, recap, responder) | `usb_mqtt_bridge.py`: Meshtastic USB serial to MQTT (`ranch/mesh/rx`, `ranch/mesh/tx`). `mesh_popup.py`: on-screen text popups. `mesh_wx_responder.py`: replies to `grok wx`. `mesh_recap_ifttt.py`: batches mesh texts into one IFTTT notification. `wind_gust_alert.py`: gust and stale-data alerts to IFTTT. |
| `smoker/` | `pitboss-bridge` | **Strictly read-only** Pit Boss grill bridge to MQTT/SQLite with IFTTT alerts, plus a smoker page for the dashboard. |
| `screen/` | `screen-control` | Turns the touchscreen on with a PIR (GPIO24) or touch and off after an idle period (Wayland DPMS). |
| `docker/` | (compose) | Mosquitto broker. Copy `docker/mosquitto/config/mosquitto.conf.example` to `mosquitto.conf` and add your own password file. ACL/passwords are not published. |

## Configure

1. Copy `aio/config.env.example`, `mesh/config.env.example`, `smoker/config.env.example`, `weather/weather.env.example`
   to `config.env` / `.env` next to the code and `chmod 600` them.
2. Set `RANCH_LAT`, `RANCH_LON` and `NWS_STATION_ID` for your location.
3. Replace placeholders in default URLs (`RANCH_BRIDGE_IP`, `SMOKER_IP`, `MESH_NODE_IP`, `FTDI_SERIAL`, ...).
4. Install the units as below.

## Install the systemd units

`ExecStart` and `WorkingDirectory` use the repo layout under `/opt/ranch-smart-home`
(`ranch-bridge/weather/weather_ingest.py`, `ranch-bridge/xbee-link/xbee_weather_rx.py`, and so on).
To install somewhere else, symlink that prefix at the real checkout, or edit `/opt/ranch-smart-home` in
`systemd/*.service` and `systemd/*.service.d/*`.

```bash
sudo ln -sfn /path/to/ranch-smart-home /opt/ranch-smart-home
sudo useradd --system --user-group --groups dialout,gpio,input,video ranch || true
sudo mkdir -p /opt/ranch-smart-home/var/weather /opt/ranch-smart-home/var/xbee/data
sudo chown -R ranch:ranch /opt/ranch-smart-home/var
sudo cp ranch-bridge/systemd/*.service /etc/systemd/system/
sudo cp -a ranch-bridge/systemd/*.service.d /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now ranch-weather-web.service   # and any other unit you want
```

Copy these examples to the filenames the units and scripts read, then `chmod 600` them:
`aio/config.env` (from `aio/config.env.example`), `mesh/config.env`, `mesh/mesh-popup.env`,
`screen/screen-control.env`, and `smoker/config.env`. Weather programs read `RANCH_LAT`, `RANCH_LON`,
`NWS_STATION_ID`, and `TEMP_OFFSET_F` from the environment (`weather/weather.env.example`); the
`temp-offset.conf` drop-in sets `TEMP_OFFSET_F` for the ingest service. Units run `/usr/bin/python3`.
Point `ExecStart` at a virtualenv interpreter if a service needs extra packages.

Runtime files, not source:

| Path | Used by |
|---|---|
| `/opt/ranch-smart-home/var/weather/latest.json` | `ranch-weather-bridge`, `ranch-weather-web` |
| `/opt/ranch-smart-home/var/xbee/wifi-tty` | `wx-wifi-tty`, and `xbee-weather-rx` when `wifi-port.conf` is installed |
| `/opt/ranch-smart-home/var/xbee/legacy-weather-tty` | `xbee-weather-rx`, and `ranch-weather-bridge` when `port.conf` is installed |
| `/opt/ranch-smart-home/var/xbee/data` | `xbee-weather-rx` (also `rain_state.json` and `latest.json`) |
| `/opt/ranch-smart-home/var/mesh/` | mesh name cache, wind-alert state |

`ranch-weather-bridge.service.d/port.conf` reads the XBee PTY instead of `/dev/ttyUSB0`.
`xbee.conf` waits for that PTY. `temp-offset.conf` sets `TEMP_OFFSET_F`.
`xbee-weather-rx.service.d/wifi-port.conf` reads the Wi-Fi shim instead of the FTDI adapter
(`FTDI_SERIAL` in the base unit). Replace that id before enabling the serial path.
Screen and mesh drop-ins only change boot order so they start after Wayland.

## Design notes

* Local-first: every consumer (dashboard, HMI, tablet, Garmin via Adafruit IO) reads the same JSON.
* Stale or out-of-range readings are dropped, never published.
* Services that touch hardware you do not own (the grill, the gate) only ever read.
