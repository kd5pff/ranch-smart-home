# Tracked patrol robot: roadmap

## Goal

A semi-autonomous tracked robot that lives on the porch on a **wireless charging dock**, does **random patrols** of
the property to check the **gate** and the **lawn-equipment lean-to**, and can be **sent on a mission** to check
something specific. It uses its **camera plus GPS and maps** to see and navigate, then **reports its findings back**
(photos and a short written summary) to the owner's Grok Bot agents.

## Built today vs planned

Legend: **BUILT** = source exists in this repo; **DRAFT** = written but never flashed; **PLANNED** = no code and
no hardware selected yet.

| Capability | Status | Where / notes |
|---|---|---|
| Tracked chassis with servo-style PWM drive | Hardware exists | Drive/arm commands are intentionally unavailable in firmware today |
| FireBeetle 2 ESP32-S3 base firmware: Wi-Fi, web page, HTTP + WebSocket API | **BUILT** | `firebeetle-base/` |
| Safety layer: output-enable latched, PCA9685 asleep and full-OFF readback, STOP, watchdogs, no drive path | **BUILT** | `firebeetle-base/`, `servo-tuner/` policy tests |
| Servo tuner (per-channel limits in NVS, session-only enables), LED PWM | **BUILT**, v0.2.7 deployed | `servo-tuner/` |
| Read-only 3-axis accelerometer (tilt / motion logging) | **BUILT** | `servo-tuner/` (`accel.h`) |
| Wi-Fi fallback hotspot when the home network is lost | **BUILT** | `servo-tuner/` (`wifi_fallback.h`) |
| Phone UI with live MJPEG camera and tank drive | **DRAFT** | `xiao-camera-draft/` (XIAO ESP32-S3 Sense, never flashed) |
| Control API reference | **BUILT** | `xiao-camera-draft/API.md` |
| Verify the output-enable hardware bias so resets cannot twitch servos | **PLANNED** (blocker before motion) | Noted as unverified in `firebeetle-base/README.md` |
| Safe drive commands with deadman / watchdog on the FireBeetle | **PLANNED** | Needs the OE blocker closed and the owner's approval |
| Camera on the FireBeetle platform | **PLANNED** | Note: the current accelerometer wiring uses GPIO4/5/6, which are the camera-connector pins; pick one or rewire |
| Wireless charging dock on the porch and automatic docking | **PLANNED** | Dock hardware not chosen |
| Battery / charge monitoring and return-to-dock on low battery | **PLANNED** | |
| GPS and maps / waypoint navigation of the property | **PLANNED** | GPS module not chosen |
| Random patrol scheduler (gate, lawn-equipment lean-to, other checkpoints) | **PLANNED** | |
| On-demand missions ("go check X") dispatched by a Grok Bot agent | **PLANNED** | |
| Findings report back: camera photo + position + short summary to the agents / owner | **PLANNED** | Would reuse the MQTT / HTTP patterns in `ranch-bridge/` |
| Geofence, hard stop, obstacle handling, weather lockout | **PLANNED** | |

## Suggested milestones

1. **Close the safety blocker:** verify the OE bias on the real hardware, then enable only a deadman-guarded
   drive command (still tethered, LAN-only).
2. **Eyes:** decide camera platform (FireBeetle camera connector vs the XIAO Sense on board), stream and capture to the Pi.
3. **Position:** add GPS and log tracks while driven by hand; build a waypoint map of the property.
4. **Autonomy v0:** drive a recorded route to the gate and back with the camera, stopping on watchdog or low battery.
5. **Dock:** wireless charging dock on the porch, automatic return and charge detection.
6. **Patrols and missions:** random patrol scheduler plus mission requests from Grok Bot, with photo + summary reports.

Each step that flashes hardware needs the owner's explicit approval; rollback images are kept first.
