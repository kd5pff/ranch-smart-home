# gate-controller

| Folder | What | Status |
|---|---|---|
| `yunshan-relay/` | ESP8266 firmware (Arduino core) for a Yunshan 7-30 V Wi-Fi relay board that pulses a LiftMaster LA500UL gate operator's OPEN input. Web page, `GET /api/status` (read-only: `gate_state`, `rssi`), `POST /api/trigger`, ArduinoOTA. Safety logic lives in `gate_logic.h` / `opto_logic.h` with host tests in `tests/`: LAN subnet allow-list, pulse length cap, cooldown, boot hold-off, optocoupler debounce ("confirmed closed" input). | Controller built (see its README for pinout, wiring and flashing notes) |
| `wifi-survey/` | Read-only ESP8266 Wi-Fi signal logger for the gate location (RSSI, channel, disconnect time) plus a PC poller that appends to CSV. No GPIO outputs. | Built |
| `arrival-open-draft/` | **Draft, not installed.** IFTTT phone-location geofence -> Adafruit IO feed -> a Pi MQTT subscriber that calls the gate's `POST /api/open` only if the gate is currently closed, with shared-secret, freshness (60 s) and cooldown checks, and logic tests. | Draft |

## Safety conventions

* Monitors and dashboards (`ranch-bridge/aio/aio_status.py`, the tablet launcher) only `GET /api/status`; they never call a trigger endpoint.
* The relay firmware is LAN-only (`ALLOW_NETS` in `config.h`: replace the documentation-range example subnets with your own).
* Flash one step at a time, with a backup of the factory image first.

## Config

Copy `yunshan-relay/gate_controller/secrets.example.h` to `secrets.h`; copy `arrival-open-draft/*/config.env.example` / `secrets.example.env` to their real names. Replace `GATE_CONTROLLER_IP` and other placeholders. Build with `arduino-cli` (`esp8266:esp8266:generic:eesz=4M2M`, see `yunshan-relay/build.ps1`).

Tests: `sh yunshan-relay/tests/run_tests.sh` (needs `g++`), `python3 -m unittest discover -s arrival-open-draft/adafruit/tests`.
