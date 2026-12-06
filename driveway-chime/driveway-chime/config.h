#pragma once
// Driveway chime — Wemos / LOLIN D1 mini (ESP8266), DY-SV17F in UART mode.
// This export is the MP3 playback firmware (web / MQTT play + optional
// weather-alert audio). Driveway/gate trigger-input handling is not included.

#define FW_VERSION "chime-0.2.0"
#define MDNS_NAME  "driveway-chime"

// ----- UART path (pick one) -------------------------------------------------
// Default: hardware Serial1, TX-only, 9600 8N1 on D4 / GPIO2.
//   USB Serial (GPIO1/GPIO3) stays free for flashing and debug.
//   Leave the DY-SV17F TX pin (IO0) unconnected. We do not need replies
//   to play a track or set volume, and that keeps 5 V logic off the ESP.
//
// Alternative: SoftwareSerial TX on D7 / GPIO13 if you need D4 for something
//   else, or if Serial1 is awkward on a particular D1 clone. 9600 is reliable
//   enough on ESP8266 if you keep the wires short. RX is unused.
//
// Do not use UART0 (the USB TX/RX pins) for the module: boot messages and
// uploads would be heard by the DY-SV17F, and you would lose the serial
// console. Do not use D3 (GPIO0) or D8 (GPIO15); both are boot-strap pins.
#define DY_USE_SERIAL1 1
#if !DY_USE_SERIAL1
#define DY_SOFT_RX_PIN 12  // D6, not wired; SoftwareSerial wants an RX pin
#define DY_SOFT_TX_PIN 13  // D7 -> DY-SV17F IO1 / RXD, through 1 kΩ
#endif

// Serial1 TX is fixed on GPIO2 (D4) in the ESP8266 Arduino core.
#define DY_SERIAL1_TX_PIN 2  // D4, documented only; Serial1.begin() owns it
#define DY_BUSY_PIN      14  // D5 <- DY-SV17F CON3 (BUSY after boot), 3.3 V
#define DY_BAUD        9600

// Track 1 is the first MP3 copied onto the module (00001.mp3 recommended).
#define DY_DEFAULT_TRACK  1
#define DY_DEFAULT_VOLUME 20  // 0–30, module default is 20
#define DY_CMD_GAP_MS    150  // settle after begin() / between init commands

// Datasheet: CON3 is HIGH while playing, LOW when stopped. One field report
// saw the opposite; status exposes the raw pin and firmware treats either
// edge after a play command as "busy" with a timeout fallback.
#define DY_PLAY_TIMEOUT_MS 15000

// Cooldown applies to automatic driveway chimes when that path is wired up
// again. Manual / test / weather-alert plays bypass it.
#define CHIME_COOLDOWN_S_DEFAULT 10

// Play-command MQTT (optional, if MQTT_HOST is set in secrets.h).
#define MQTT_STATUS_TOPIC "ranch/driveway/chime/status"   // retained online/offline (LWT)
#define MQTT_HEALTH_TOPIC "ranch/driveway/chime/health"
#define MQTT_CMD_TOPIC    "ranch/driveway/chime/cmd"

// ----- Optional weather auto-alerts (alerts.h) -------------------------------
// DEFAULT OFF. With ALERTS_ENABLE 0 none of this is compiled in, so 0.2.0
// still serves the Track List and play endpoints. Turning it on is a
// separate build (ALERTS_ENABLE 1) and needs a source of alert events.
#ifndef ALERTS_ENABLE
#define ALERTS_ENABLE 0
#endif
// Source: 1 = poll api.weather.gov directly over HTTPS (set RANCH_LAT / RANCH_LON).
//         2 = MQTT topic published by ranch-bridge (no HTTPS on the ESP8266).
#ifndef ALERTS_SOURCE
#define ALERTS_SOURCE 2
#endif
// Example coordinates only (documentation range). Replace with your location
// before building with ALERTS_SOURCE 1.
#ifndef RANCH_LAT
#define RANCH_LAT "35.0000"
#define RANCH_LON "-97.0000"
#endif
#define ALERTS_NWS_URL "https://api.weather.gov/alerts/active?point=" RANCH_LAT "," RANCH_LON
#define ALERTS_NWS_UA  "(ranch-driveway-chime, you@example.com)"  // NWS asks for a contact UA
#define ALERTS_POLL_S  120          // NWS asks clients not to poll faster than ~1/min
// MQTT payload: {"event":"Tornado Warning","id":"urn:oid:...","status":"active"}
// or {"id":"...","status":"ended"}; {"clear":true} ends everything.
#define ALERTS_MQTT_TOPIC "ranch/weather/alerts"
// Quiet hours (local, from NTP): watches / advisories / all-clear are held
// silent; warnings always play. Set QUIET_START == QUIET_END to disable.
#define ALERTS_TZ          "CST6CDT,M3.2.0,M11.1.0"
#define ALERTS_QUIET_START 22
#define ALERTS_QUIET_END    6
#define ALERTS_REPEAT_WARN_MIN 0    // re-announce active warnings every N min (0 = once)
#define ALERTS_PLAY_ALL_CLEAR  1    // play track TRACK_ALL_CLEAR when the last mapped alert ends
