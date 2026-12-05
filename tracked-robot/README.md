# tracked-robot

A small tracked robot being built toward a semi-autonomous porch patrol robot. **Read [ROADMAP.md](ROADMAP.md)** for what is built versus planned.

| Folder | What | Status |
|---|---|---|
| `firebeetle-base/` | Logic-only FireBeetle 2 ESP32-S3 (N4) firmware: Wi-Fi + web page + HTTP/WebSocket API, PCA9685 servo driver held asleep with output-enable latched HIGH and all 16 channels full-OFF (read back every 500 ms), STOP handling. **No drive, arm or pulse command exists in this build.** Host policy tests in `safety_policy.h` / tests. | Built, hardware-held by design |
| `servo-tuner/` | Web servo tuner for the same board (v0.2.x): per-channel min / center / max stored in NVS, channels only enabled explicitly per session (always OFF at boot), LED PWM, read-only analog 3-axis accelerometer with auto-zero, Wi-Fi fallback hotspot, safety policy tests. Source here is v0.2.8; **v0.2.8 was cancelled before it was built, the board runs v0.2.7** (the only difference is auto-zero). | v0.2.7 deployed |
| `xiao-camera-draft/` | Seeed XIAO ESP32-S3 Sense firmware: phone UI with live MJPEG video (OV2640), tank/joystick drive through two servo-style PWM outputs, 500 ms failsafe, OTA, documented control API (`API.md`). Compile-verified, **never flashed** (board superseded by the FireBeetle). | Draft |

## Safety posture in the code

Outputs are OFF at boot, enables are session-only, watchdogs stop motion, and flashing requires the owner's approval because the output-enable line's hardware default bias is still unverified.

## Config

Copy `wifi_secret.h.example`, `ap_secret.h.example`, `ota_secret.h.example` next to the sketches. The fallback hotspot password and home Wi-Fi credentials are never committed. Soft-AP addresses in the code are example values (`192.0.2.1`).
