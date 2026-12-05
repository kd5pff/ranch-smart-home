# TrackedBot: phone-controlled mini tracked bot

Firmware for a **Seeed XIAO ESP32S3 Sense** (OV2640 camera, 8 MB PSRAM) driving a
tank-style tracked chassis through a motor driver/ESC that takes servo-style PWM.

**Status: drafted and compile-verified on the box. Not flashed yet; the board hasn't arrived.**

## Features
- Wi-Fi access point **`TrackedBot`** at **http://SOFTAP_IP/** (open by default; set `AP_PASSWORD` in `config.h` for WPA2). The example soft-AP address is `192.0.2.1` (`AP_IP` in `config.h`). Pick a subnet that does not overlap your home LAN. Captive-portal DNS makes the phone pop the UI open.
- Optional join of home Wi-Fi (`wifi_secret.h`), with mDNS `TRACKEDBOT_HOST`. The AP stays up either way.
- Phone UI: live video, **Tank** mode (two touch sliders that spring back to centre, multi-touch), **Joystick** mode (arcade), speed limiter, big **STOP**.
- MJPEG camera on **port 81** (`/stream`, `/capture`), VGA by default, on its own server so control stays responsive.
- Control API (WebSocket `/ws` and HTTP `/api/*`), documented in [API.md](API.md) so it can be reused.
- 2× servo PWM via LEDC: 50 Hz, 1000–2000 µs, neutral 1500 µs, per-channel invert/trim/max-throttle.
- Failsafe: neutral on boot, after 500 ms with no command, on WebSocket disconnect, on STOP and during OTA. Also stops when the phone browser goes to the background.
- OTA: ArduinoOTA (host `trackedbot`, password from `ota_secret.h`) and web upload at `/update` (HTTP basic auth, credentials from `ota_secret.h`).

## Files
| File | Purpose |
|---|---|
| `tracked-bot.ino` | Wi-Fi, motors, failsafe, API, OTA |
| `camera_stream.cpp/.h` | camera init and port-81 MJPEG server (separate file because `esp_http_server.h` and ESPAsyncWebServer clash on `HTTP_GET`) |
| `config.h` | pins, PWM, limits, failsafe, camera, AP settings |
| `camera_pins.h` | XIAO ESP32S3 Sense camera pinout |
| `web_ui.h` | phone UI and update page (PROGMEM) |
| `wifi_secret.h(.example)` | optional home Wi-Fi (blank = AP only) |
| `ota_secret.h(.example)` | OTA user/password |
| `API.md` | control API reference |

## Pins (defaults, `config.h`)
| Signal | XIAO pin | GPIO |
|---|---|---|
| Left track PWM | **D1** | GPIO2 |
| Right track PWM | **D2** | GPIO3 |
| GND | GND | – |

Why D1/D2: the Sense camera uses GPIO10–18, 38–40, 47 and 48, none of which reach the edge pins. The Sense microSD uses GPIO21 (CS) plus D8/D9/D10 (GPIO7/8/9), and the PDM mic uses GPIO41/42. D6/D7 are the UART (TX/RX). D1/D2 are clear of all of these, can do LEDC and sit next to each other.
GPIO3 is technically an ESP32-S3 strapping pin (JTAG source select), but that only matters when a specific eFuse is burned, which it isn't on the XIAO. If it ever gives trouble, move the right track to **D0 (GPIO1)** or **D3 (GPIO4)**.
The XIAO's 3.3 V PWM is enough for almost every ESC/servo-input driver. If the driver needs 5 V logic, add a level shifter.

## Wiring (TBD: placeholders until the hardware is confirmed)
```
Battery (+) ── [fuse] ── motor driver/ESC power in          Battery: ____ V, chemistry ____
Battery (-) ── motor driver GND ──┬── XIAO GND              (common ground is required)
Motor driver model: ______________   ESC-style reversible w/ 1500 µs neutral? ____
Driver signal L ─── XIAO D1        Driver signal R ─── XIAO D2
XIAO power: 5 V pin from driver BEC (if 5 V and ≥1 A) ____  or separate 5 V buck ____
            (or USB-C while testing; don't feed 5 V pin and USB at the same time without a diode)
Camera: plug-in Sense board (no wiring).  Antenna: attach the u.FL antenna that comes with the board.
```
**First power-up:** put the chassis up on a block so the tracks are off the ground. Many ESCs need to see neutral (1500 µs) for a second or two at power-on to arm. The firmware outputs neutral from the first frame.
If a track runs backwards, set `LEFT_INVERT` / `RIGHT_INVERT`. If it creeps at stop, adjust `*_TRIM_US`. Raise `*_MAX_THROTTLE` (default 0.60) once it behaves.
**If the driver is *not* ESC-style** (for example one-direction, 1000 µs = stop), `cmdToUs()` needs a different mapping. Tell Programmer which board it is.

## Build and flash (the build PC, arduino-cli)
One-time setup:
```powershell
arduino-cli config add board_manager.additional_urls https://espressif.github.io/arduino-esp32/package_esp32_index.json
arduino-cli core update-index
arduino-cli core install esp32:esp32          # verified with 3.3.12
arduino-cli lib install "ESP Async WebServer" "Async TCP" ArduinoJson   # verified 3.12.1 / 3.5.0 / 7.4.3
```
Copy `wifi_secret.h.example` to `wifi_secret.h` (leave it blank for AP only) and check `ota_secret.h`.

**PSRAM must be enabled** (`PSRAM=opi`), or the camera falls back to QVGA with one frame buffer:
```powershell
$FQBN = "esp32:esp32:XIAO_ESP32S3:PSRAM=opi,PartitionScheme=default_8MB"
arduino-cli compile -b $FQBN --output-dir build .
arduino-cli board list                        # find the COM port (USB-C, native USB)
arduino-cli upload  -b $FQBN -p COMxx --input-dir build .
arduino-cli monitor -p COMxx -c baudrate=115200
```
First flash: if no port shows up or the upload fails, hold **BOOT**, tap **RESET**, release BOOT, then upload again. After a USB-mode flash, press RESET once.

Updating over Wi-Fi afterwards:
- Web: open `http://SOFTAP_IP/update` (credentials from `ota_secret.h`) and upload `build/tracked-bot.ino.bin`.
- ArduinoOTA: `arduino-cli upload -b $FQBN -p SOFTAP_IP --input-dir build . ` (or the STA IP; password from `ota_secret.h`).
- The PC must be on the bot's AP or the same LAN. When it's on the TrackedBot AP only, it has no internet.

## Using it
1. Join Wi-Fi **TrackedBot** on the phone, then open **http://SOFTAP_IP/** (the captive portal usually opens it automatically).
2. Tank mode: drag each slider. Release returns it to stop. Joystick mode: one-thumb arcade. **STOP** always wins.
3. The status line shows µs outputs, failsafe state and RSSI. The board LED is solid when idle/neutral and blinks while driving.

Note: in AP+STA mode the AP follows the home router's channel, so `AP_CHANNEL` is ignored.

## Compile check (box, 2026-10-18)
`esp32:esp32 3.3.12`, `PSRAM=opi`, `default_8MB` partitions (3 MB app / OTA):
Flash 1,139,709 bytes (34 % of 3,342,336). Globals 63,352 bytes (19 % of 327,680).
Camera frame buffers are allocated in PSRAM at runtime.
