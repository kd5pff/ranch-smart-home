# weather-station

Three independent data paths feed the Pi in [`../ranch-bridge`](../ranch-bridge), so one failure does not blank the dashboard.

| Folder | Hardware | What it does | Status |
|---|---|---|---|
| `sparkfun-xbee-station/` | Arduino + SparkFun Weather Shield + wind/rain meters + XBee (D10/D11) | Reads the shield once a second and sends framed lines over XBee: `$WXA;seq;wdir;wspd;wgst;...*CS` (current), `$WXM;...` (max/min), `$WXK;...` (command ack), NMEA-style XOR checksum. Accepts `RESETMM`, `RESETRAIN`, `PING`, `SEND` commands from the Pi. | Running |
| `beaglebone-station/` | BeagleBone Green + weather cape | Python port of the Arduino sketch's CSV output (same 15 fields); GPIO/ADC drivers, sensor math with unit tests, systemd unit; sends to the Pi over UDP/TCP. | Running (primary feed in `weather_ingest.py`) |
| `esp8266-nodes/serial-to-wifi-shim/` | Wemos D1 mini | Bridges the XBee serial stream to a TCP session on the Pi (the Pi side is `ranch-bridge/xbee-link/wifi_shim.py`). | Running |
| `esp8266-nodes/temp-sensor/` | D1 mini + BME280 or DS18B20 (+ optional OLED) | One sketch with build profiles (`SENSOR_SHOP`, `SENSOR_RV`, ...). Publishes retained MQTT JSON (`raw_f`, `offset_f`, pressure, firmware version), calibration offset set over MQTT and stored in EEPROM, ArduinoOTA + web `/update`, small status page. | Running |
| `esp8266-nodes/backup-thermometer/` | D1 mini + DS18B20 | Keeps reporting if the main station link is down and cross-checks the main station's `tempf` over HTTP; `STANDALONE` / `COMPARATOR` modes. | Running |
| `esp8266-nodes/oled-display/` | D1 mini + SSD1306 | Fetches the dashboard's `/api/current` and shows it on a 128x64 OLED. | Built |
| `esp8266-nodes/camp-weather/` | D1 mini / NodeMCU + BME280 | Offline access-point weather page with captive portal and live / 24-hour charts (history in RAM). For camp, no network needed. | Built |

## Config

* Arduino sketches include a gitignored `secrets.h` / `ota_secret.h`: copy the `*.example` header next to each sketch and fill it in.
* Default URLs such as `http://RANCH_BRIDGE_IP:8080/api/current` are placeholders: edit the macro in the sketch's `config.h` / source.
* Build with `arduino-cli` (ESP8266 core, FQBN `esp8266:esp8266:d1_mini:eesz=4M2M`); libraries are listed in each sketch / README.

## Tests

`beaglebone-station/tests/` (`python3 tests/test_math.py`, `python3 tests/test_logging.py`). The Pi-side parsers live in `ranch-bridge/`.
