# Camp Weather (ESP8266 + BME280, offline)

## Wiring (Adafruit BME280, I2C)
| BME280 | NodeMCU / D1 mini |
|---|---|
| VIN | 3V3 |
| GND | G |
| SCK (SCL) | D1 / GPIO5 |
| SDI (SDA) | D2 / GPIO4 |
Address 0x77 (falls back to 0x76). If the sensor is missing, the dashboard shows a red SENSOR OFFLINE banner and retries every 30 s.

## Build / flash (USB, first time)
```powershell
$cli="tools\arduino-cli\arduino-cli.exe"
cd esp8266-camp-weather
& $cli lib install "Adafruit BME280 Library" "Adafruit Unified Sensor"
& $cli compile --fqbn esp8266:esp8266:nodemcuv2 --output-dir build .
& $cli upload -p COMx --fqbn esp8266:esp8266:nodemcuv2 --input-dir build .   # COMx = TBD, confirm port first
```
D1 mini: use `--fqbn esp8266:esp8266:d1_mini` for both compile and upload.

## Using it
1. Join Wi-Fi **CampWeather** (open, no password).
2. The dashboard should pop up automatically (captive portal). If not, browse to **http://SOFTAP_IP/** (or http://CAMP_WEATHER_HOST/).
3. Readings refresh every 5 s; charts: LIVE (last 20 min @ 10 s) and 24 HOURS (288 × 5 min). There's no clock at camp, so the axis is "minutes/hours ago". History lives in RAM and is lost on reboot/power loss.
Trend arrows compare against ~30 min ago (thresholds: 0.5 °F, 1.5 %RH, 0.5 hPa).

## OTA updates (over CampWeather Wi-Fi, no internet needed)
- Web: join CampWeather, open **http://SOFTAP_IP/update**, log in as `admin` / password in `ota_secret.h`, upload `build\esp8266-camp-weather.ino.bin`.
- ArduinoOTA: from a PC on CampWeather:
  `& $cli upload --fqbn esp8266:esp8266:nodemcuv2 --port SOFTAP_IP --protocol network --upload-field password=<pass> --input-dir build .`
  (or Arduino IDE → Port → camp-weather network port).

## Security note
The AP is open, so anyone nearby can see the dashboard (intended). Only `/update` and ArduinoOTA require the password. Don't share the password; change it in `ota_secret.h` (template: `ota_secret.h.example`) and reflash if needed. The page is HTTP only, so the login travels unencrypted over the open Wi-Fi; do updates when nobody else is nearby.
