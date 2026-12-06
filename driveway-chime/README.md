# Driveway chime (ESP8266 D1 mini + DY-SV17F)

Indoor MP3 player for a ranch driveway chime and numbered National Weather
Service alert sounds. A Wemos / LOLIN D1 mini talks UART to a DY-SV17F
(4 MB flash, built-in 5 W amp) and plays a short MP3 on demand.

This folder is a **sanitized export** of the playback firmware: the DY-SV17F
UART driver, track mapping, volume, the Track List web page, play endpoints,
and the optional weather-alert audio path. The driveway / gate **trigger-input**
side (polling a sensor box, or MQTT vehicle event/state topics) is not
included. Credentials are placeholders only.

See [WIRING.md](WIRING.md) for power, CON pin ties, and why TX-only Serial1
on D4 is the UART path.

Status: **Built**. Auto-alerts are compiled out unless you turn them on.

## Hardware

| Part | Role |
| --- | --- |
| Wemos / LOLIN D1 mini (ESP8266, 4 MB flash) | Runs this firmware |
| DY-SV17F MP3 module, UART mode | Plays numbered tracks; built-in amp |
| 4–8 Ω speaker | On the module SPK+ / SPK− only |
| 5 V, 2 A wall supply | Powers the module and the D1 (common ground) |

Default wiring (see WIRING.md for the full map):

- **D4 / GPIO2** (Serial1 TX, 9600 8N1) → 1 kΩ → DY-SV17F **IO1 / RXD**
- **D5 / GPIO14** ← DY-SV17F **CON3** (BUSY after boot), with 10 kΩ to the module 3.3 V
- **CON1** and **CON2** tied to GND (UART mode)
- Module **IO0 / TXD** left unconnected
- Shared 5 V on module V5 and D1 5V / VIN

## Firmware

Source is in `driveway-chime/`. Version **chime-0.2.0**.

- Board: **LOLIN(Wemos) D1 R2 & mini**, ESP8266 Arduino core, 4 MB flash, 115200 upload.
- Copy `driveway-chime/secrets.h.example` to `driveway-chime/secrets.h` and
  fill in `YOUR_WIFI_SSID`, `YOUR_WIFI_PASSWORD`, and `YOUR_OTA_PASSWORD`.
  Optionally set `MQTT_HOST` to `RANCH_BRIDGE_IP` (or leave it empty to skip
  MQTT). Secrets are gitignored and are never printed to Serial.
- Library: **PubSubClient** by Nick O'Leary. No third-party DY-SV17F library;
  the UART frames are in `dy_sv17f.h`.
- First flash is USB. After that, OTA at hostname `driveway-chime`
  (`http://driveway-chime.local/`).

If you need the SoftwareSerial pinout instead of Serial1, set
`DY_USE_SERIAL1` to `0` in `config.h` and wire TX to D7 as described in
WIRING.md.

## What it does

- Plays **track 1** (driveway chime) once (single-stop mode) at a saved volume (0–30).
- A **Track List** on the web page (all 20 tracks: number, name, exact NWS
  event string, urgency tag, Play button). Built from `GET /api/tracks`,
  which serves `driveway-chime/tracks.h`, generated from
  `sounds-v2/tracks.json`. Play buttons call `/api/play?track=N` and ignore
  the driveway cooldown. `/api/status` reports volume, last track, BUSY pin,
  MQTT, and whether weather auto-alerts are enabled.
- Web page at `/`: test play, stop, volume, default driveway track, cooldown.
- Endpoints: `GET /api/status`, `GET /api/tracks`, `GET` or `POST /api/play`,
  `POST /api/stop`, `POST /api/volume`, `POST /api/cfg`.
- If MQTT is configured: subscribes to `ranch/driveway/chime/cmd` and
  (when auto-alerts are enabled) `ranch/weather/alerts`. Publishes retained
  `ranch/driveway/chime/status` (`online` / LWT `offline`) and periodic
  `ranch/driveway/chime/health`.

## Track list

MP3 audio files are **not** committed here. They are original ranch sounds
(synthesized triple ping plus offline Piper TTS alerts), mono 44.1 kHz
192 kbps CBR, no ID3 tags, totaling **2,258,207 bytes (2.15 MiB)** of the
module's 4 MB flash. Full loudness and duration numbers are in
`sounds-v2/TRACKS.md`. The metadata used to generate `tracks.h` is
`sounds-v2/tracks.json`.

| # | File | Name | Size | Kind |
| --- | --- | --- | ---: | --- |
| 1 | 00001.mp3 | Driveway chime (triple ping, −2.4 LUFS) | 41,377 | chime |
| 2 | 00002.mp3 | Tornado Warning | 122,252 | warning |
| 3 | 00003.mp3 | Tornado Watch | 82,755 | watch |
| 4 | 00004.mp3 | Severe Thunderstorm Warning | 147,956 | warning |
| 5 | 00005.mp3 | Severe Thunderstorm Watch | 97,801 | watch |
| 6 | 00006.mp3 | Flash Flood Warning | 128,521 | warning |
| 7 | 00007.mp3 | Flash Flood Watch | 87,770 | watch |
| 8 | 00008.mp3 | Flood Warning | 112,848 | warning |
| 9 | 00009.mp3 | Flood Watch | 78,366 | watch |
| 10 | 00010.mp3 | Winter Storm Warning | 128,521 | warning |
| 11 | 00011.mp3 | Winter Storm Watch | 87,770 | watch |
| 12 | 00012.mp3 | Ice Storm Warning | 137,298 | warning |
| 13 | 00013.mp3 | Blizzard Warning | 118,490 | warning |
| 14 | 00014.mp3 | High Wind Warning | 117,863 | warning |
| 15 | 00015.mp3 | Extreme Heat Warning | 134,164 | warning |
| 16 | 00016.mp3 | Red Flag Warning | 215,039 | warning |
| 17 | 00017.mp3 | Dense Fog Advisory | 73,977 | advisory |
| 18 | 00018.mp3 | Extreme Cold Warning | 144,821 | warning |
| 19 | 00019.mp3 | All clear | 120,371 | other |
| 20 | 00020.mp3 | Test | 80,247 | other |

Warnings use a fast alarm with the name spoken twice; watches use a calmer
bell with the name spoken once. To rebuild the MP3s you need Piper voices in
`tools/voices/` (not included; see `tools/build_sounds.py`), then
`python3 tools/build_sounds.py && python3 tools/gen_tracks.py`.

## Weather-alert audio path

`driveway-chime/alerts.h` maps an NWS event name to a track and plays it when
idle (it never interrupts a track already playing). It is compiled in only
when `ALERTS_ENABLE` is `1` in `config.h` (**default 0**, so a normal 0.2.0
build contains none of the auto-play logic).

Two sources, selected by `ALERTS_SOURCE`:

1. `1` — the D1 polls `api.weather.gov/alerts/active?point=…` over HTTPS.
   Set `RANCH_LAT` / `RANCH_LON` in `config.h` (the shipped values are
   documentation examples, not a real site).
2. `2` (default when enabled) — the D1 subscribes to MQTT topic
   `ranch/weather/alerts` and expects a flat JSON payload such as
   `{"event":"Tornado Warning","id":"…","status":"active"}`, or
   `{"id":"…","status":"ended"}`, or `{"clear":true}`.

Each NWS alert id is announced once; the most severe queued track plays
first; watches and advisories are held during quiet hours 22:00–06:00
local (warnings always play); All clear plays when the last mapped alert
ends.

The ranch-bridge weather dashboard already fetches NWS alerts for its
own page and publishes a retained coarse level on `ranch/alerts/level`
(for indicator LEDs). That is **not** the payload or the topic this
firmware listens on, and there is no Pi publisher for
`ranch/weather/alerts` in ranch-bridge today. Turning auto-alerts on
needs an explicit build with `ALERTS_ENABLE 1`, an approved flash or OTA,
and either a publisher on that MQTT topic or `ALERTS_SOURCE 1`.

## How to build

1. Install the ESP8266 Arduino core and the **PubSubClient** library.
2. Copy `driveway-chime/secrets.h.example` to `driveway-chime/secrets.h`
   and replace the placeholders. Do not commit `secrets.h`.
3. In the Arduino IDE, board **LOLIN(Wemos) D1 R2 & mini**, 4 MB flash,
   115200 upload. Open `driveway-chime/driveway-chime.ino`.
4. USB-flash once. Later updates can use ArduinoOTA at hostname
   `driveway-chime` with `OTA_PASS`.
5. Load the 20 MP3s onto the module as described in WIRING.md, then open
   `http://driveway-chime.local/`. Play track 20 (Test) and track 2
   (Tornado Warning) to confirm file order.

Do not flash or restart a live unit from this export until the owner
approves it.

## Known issues

The weather alert audio path was reported not working on Dec 5, 2026.
