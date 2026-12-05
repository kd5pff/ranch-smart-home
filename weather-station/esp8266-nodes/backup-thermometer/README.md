# Ranch backup outdoor thermometer (ESP8266 / D1 mini)

Standalone DS18B20 outdoor thermometer that keeps reporting when the SparkFun weather-station link is down, and cross-checks against the ranch Pi dashboard when that link is healthy.

## Wiring

- Board: Wemos / LOLIN D1 mini, 4 MB flash (`eesz=4M2M`, FS 2 MB, OTA ~1019 KB)
- DS18B20 in normal (not parasite) power:
  - VDD to 3V3
  - GND to GND
  - DQ to D2 (GPIO4)
  - 4.7 kΩ pull-up between DQ and 3V3
- Do not use boot pins D3 (GPIO0), D4 (GPIO2), or D8 (GPIO15)

## Main-station endpoint

Polls `http://RANCH_BRIDGE_IP:8080/api/current` (same JSON as `/latest.json`).
Verified read-only on ranch-bridge on 23 Nov 2026: HTTP 200, fields `tempf` (calibrated °F) and `ts` (ISO-8601). If that path ever changes, edit `MAIN_CURRENT_URL`.

The ESP lives on the IoT Wi-Fi (example `203.0.113.0/24`). It must be able to reach the Pi at `RANCH_BRIDGE_IP:8080`. If that route is blocked, the unit stays in STANDALONE and still reports its own temperature.

## Files

- `esp8266-backup-thermo.ino` — sketch
- `secrets.h` — Wi-Fi and OTA placeholders only in this folder; real credentials belong on the build PC, never in git or chat

## Build

```
arduino-cli compile --fqbn esp8266:esp8266:d1_mini:eesz=4M2M --output-dir /tmp/esp8266-backup-thermo-build .
```

Libraries: OneWire, DallasTemperature, ArduinoJson. PubSubClient only if `MQTT_ENABLED` is set to 1.

After flash: `http://BACKUP_THERMO_HOST/` and `/json`. OTA hostname is `backup-thermo`; the OTA password is in `secrets.h` and is never printed to Serial.

MQTT publish and the HTTP alert hook are compiled out unless you set `MQTT_ENABLED` or `ALERT_ENABLED` to 1.
