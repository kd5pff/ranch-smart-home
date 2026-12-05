# FireBeetle TrackedBot — permanently disarmed logic-only staging

Standalone sketch, not a Git repository. Original `tracked-bot` files were not modified. Protocol reference: original `API.md` v0.1. Gyro excluded.

## HARD HOLD / physical state
Not flashed or hardware-tested. PCA and servos remain attached; external servo V+ is unpowered per owner. This is NOT disconnected-load confirmation. OE bias is unverified: reset/power-up safety cannot be guaranteed by firmware. Keep external servo power OFF. Flash requires fresh permission through parent.

## Board / wiring plan
DFRobot FireBeetle 2 ESP32-S3(N4) V1.1: 4 MB QIO, no PSRAM. Native USB hardware CDC/JTAG. SDA GPIO1, SCL GPIO2, OE GPIO14/D10 (GDI unused), PCA 0x40. PCA logic VCC from 3V3, common GND. Hardware default-HIGH OE circuit remains a blocker before servo power.

## Behavior
No arm, pulse width, movement or individual-servo command exists. OE is only commanded HIGH. PCA oscillator remains asleep; MODE2 OUTNE=00; all 16 channels full-OFF, read back and checked every 500 ms and on STOP/disconnect requests. STOP immediately reasserts OE and queues loop-owned I2C disable writes. Status reports actual ACK/register readback (not sensor/hardware authenticity), not assumed presence. No successful drive command exists, so `cmd_count=0`, age=-1 and failsafe=true remain invariant.

HTTP `/`, `/api/status`, GET/POST `/api/stop`; `/api/drive` returns 400 for missing pairs or 503 for unmapped drive hardware. WebSocket `/ws` preserves l/r, x/y, stop, status and ping shapes: drive requests error; stop disables; status/ping only report. No status/ping watchdog refresh. Status pushed every 500 ms. Original 500-ms watchdog policy is retained but no drive is accepted in this build. `l_us/r_us=0` denote no pulses, NOT original neutral 1500 us. Camera absent; no port-81 video server. `/update` explicitly disabled (403), no OTA. No CORS wildcard added. HUD has status and STOP only.

## LAN configuration
`wifi_secret.h` contains empty OFFLINE placeholders. `wifi_secret.h.example` is the private-include template. Empty SSID never invokes WiFi.begin. STA-only, no AP fallback. No credentials read from old projects or PC. Needs authorized existing home-LAN SSID/password configuration; do not paste credentials into reports. Later rebuild required after configuration. DHCP URL will be reported over USB; mDNS `TRACKEDBOT_HOST` requested (possible conflict if old bot shares name). No current live URL. No public forwarding or remote tunnel.

## Compile
ESP32 core 3.3.12; ArduinoJson 7.4.3; Async TCP 3.5.0; ESP Async WebServer 3.12.1.

`arduino-cli compile --fqbn esp32:esp32:dfrobot_firebeetle2_esp32s3:FlashSize=4M,FlashMode=qio,PSRAM=disabled,USBMode=hwcdc,CDCOnBoot=cdc,UploadMode=default,PartitionScheme=default,EraseFlash=none --output-dir <project-dir>/build <project-dir>`

PASS: 979480-byte sketch (74% of 1310720), globals 49144 bytes (14%). All artifacts built with empty placeholder credentials. They will NOT join home LAN as built. Do not flash merged binary casually: it includes bootloader/partitions and may overwrite existing configuration areas.

## Tests / limitations
`python3 -m unittest discover -s tests -p 'test_*.py' -v`: source invariants and source-derived watchdog arithmetic model; not on-device HTTP/WS or electrical testing. `tests/policy_test.cpp` is an actual C++ assertion suite for boot/rejected-drive/status/stop/watchdog/rollover but host execution was unavailable because g++ was absent; attempted apt install did not supply it. Firmware itself compiled successfully with ESP32 toolchain. No claim of host C++ execution or hardware validation.
