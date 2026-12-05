# Ranch watch face (Garmin fēnix 5)

A custom Connect IQ watch face for the fēnix 5 (240×240 round MIP, 64 colors).
It keeps time, date, moon phase, battery, heart rate, elevation, the watch
barometer, sunrise/sunset, and steps, and adds ranch weather, mesh traffic,
and gate state from Adafruit IO.

The Adafruit IO key is entered in the Garmin Connect app after install. It is
never baked into the app.

## Mockup

All values on the mockup are **demo data**, not a reading from a watch:

| Field | Demo | Source |
| --- | --- | --- |
| Time, battery, HR, steps | 12:00, 50%, 60, 5,000 | Round demo figures |
| Date | Wed 25 Nov | Demo date used for the moon icon |
| Sunrise, sunset | 7:12 / 17:18 | Computed for the example coordinates 35.0000, -97.0000 (America/Chicago) on 25 Nov 2026 |
| Elevation | 1000 ft | Round demo figure |
| Watch barometer | BARO 29.92 | Round demo figure for the watch's own ambient pressure in inHg. It is not a ranch pressure feed and is labeled BARO so the two cannot be confused. The ranch block still omits pressure. |
| Moon phase | Full moon icon next to the date | Computed for 25 Nov 2026 (about 99–100% illuminated). |
| Temperature, gust, rain | 39°F, G19, 0.01" | Sample figures |
| Wind | 8 mph | Sample figure |
| Data age | 3m | Placeholder |
| Mesh snippet and nodes | `RANCH: afternoon check`, 7n | Sample value (live values come from the `nodes` / `mesh` feeds published by `ranch-bridge/aio/aio_status.py`) |
| Gate | CLOSED | Sample value (live value comes from the `gate` feed) |

Files:

- `mockup.png` — 240×240, official 64-color MIP palette, circular
- `mockup-2x.png` — 480×480 preview, same palette
- `tools/make_mockup.py` — regenerates both, plus the 40×40 launcher icon

## Layout

- Top: battery % and heart rate
- Date plus a moon-phase icon (computed locally from the date), then large time
- Ranch: temperature, wind, gust, rain, and data age, from Adafruit group `ranch-weather` (feeds `ranch-weather.temperature`, `wind-speed`, `wind-gust`, `rain`). Ranch pressure is not shown.
- Mesh: last message snippet and nodes heard (shown as "no mesh feed yet" until the feed has data)
- Gate: CLOSED or NOT CLOSED (shown as — until the feed has data)
- Watch elevation (ft) and watch barometer (inHg, labeled BARO)
- Bottom: sunrise / steps / sunset

Sunrise and sunset use the watch's last GPS fix. They show `--:--` until the
watch has a location. fēnix 5 is Connect IQ 3.1, so `Toybox.Weather` is not
available. Elevation comes from `Activity.Info.altitude` (meters, converted
to feet), falling back to `SensorHistory.getElevationHistory`. Barometer
comes from `Activity.Info.ambientPressure` (pascals, converted to inHg),
falling back to `SensorHistory.getPressureHistory`. That is the watch's own
sensor, not the ranch feed.

### Layout tradeoffs

The 240×240 round MIP face was already full. To add three fields without
shrinking the large time:

- The moon sits on the date row (no extra vertical band). The date shifts
  slightly left so the date-plus-moon group stays centered.
- Elevation and BARO share one slim row above sunrise/steps, with "BARO" as
  a brass prefix and two-decimal inHg, not a bare inch mark (rain in the
  ranch block already uses `"`).
- They were not put on the sunrise/steps row. The bottom chord is only about
  170 px wide; five values there would be cramped.
- Vertical room came from tightening the ranch/mesh gaps by about 12 px,
  not from shrinking the time. The mid-section is denser, and the three
  hairline rules remain.

## Project layout

```
source/RanchFaceApp.mc       App entry (foreground + background)
source/RanchFaceView.mc      Drawing and local sensors
source/RanchFaceService.mc   Background Adafruit fetch (every 5 min)
source/SunCalc.mc            Sunrise / sunset
source/MoonPhase.mc          Local moon-phase index and icon
resources/settings/          aioUser + aioKey (key defaults to empty)
resources/drawables/         40×40 launcher icon
keys/developer_key.der       Throwaway sideload signing key
```

Username defaults to `your_aio_username`. The key must be pasted in Garmin Connect.

## Build

The Connect IQ SDK (9.3.0) installs without a Garmin login. Compiling a
`.prg` for `fenix5` also needs the fēnix 5 **device profile**, which Garmin
only serves after a developer-account login (SDK Manager or
`connect-iq-sdk-manager-cli login`). This project stops short of inventing
that profile. A `.prg` built against a fake device will not load on a real
watch.

Once the `fenix5` profile is on the machine
(`~/.Garmin/ConnectIQ/Devices/fenix5/`):

```bash
./build.sh
# or, with the SDK on PATH:
monkeyc -f monkey.jungle -o bin/RanchFace.prg -y keys/developer_key.der -d fenix5 -w
```

`build.sh` looks for the SDK in `$CIQ_SDK`, `~/ciq-sdk`, or
`~/.Garmin/ConnectIQ/Sdks/*`.

## Sideload (USB)

1. Build `bin/RanchFace.prg` (see above).
2. Plug the fēnix 5 in over USB and wait until the computer mounts the
   `GARMIN` drive.
3. Copy `RanchFace.prg` to `GARMIN/APPS/` (not `APPS/SETTINGS`, not the
   root). Leave any existing `.prg` names alone; a new face can sit beside
   them.
4. Eject the drive safely, unplug, and let the watch restart if it wants to.
5. Hold Up (or go to Watch Face in the menu), pick **Ranch**, and apply it.
6. In the **Garmin Connect** phone app: Garmin Devices → (your fēnix 5) →
   Activities & Apps → watch faces → **Ranch** → Settings.
   Enter the Adafruit IO username (`your_aio_username`) and paste the IO key. Save.
7. Keep the watch connected to the phone. The background service talks to
   Adafruit through Garmin Connect Mobile, about every 5 minutes. Until the
   first successful fetch, weather shows "SET KEY" or "—".

To update later, copy the new `.prg` over the old one with the same
developer key. A different key looks like a second app.

If the face is set as the home screen and misbehaves, hold Up and choose
the previous watch face.

## How the data gets there

Every 5 minutes (the watch-face minimum) the background service calls:

`GET https://io.adafruit.com/api/v2/<username>/groups/ranch-weather`

with the header `X-AIO-Key` from settings. It stores a compact record in
`Application.Storage` (`t`, `w`, `g`, `r`, `ts`, and later `m` / `n` /
`gt`). The face never holds the key in code, and it never talks to the
ranch Pi directly.

The phone must be nearby and online. fēnix 5 background memory is 32 KB
(about 28 KB usable). If the full group JSON is too large to parse, the
face will show ERR and the compact `ranch-status.watch` feed below is the
fallback.

## Proposed mesh / gate feeds (not created)

Do not create these until you're ready. The watch already knows how to
read them if they appear under the `ranch-weather` group, or you can add a
second request later.

Adafruit IO free plan: 10 feeds. Weather already uses 6
(`temperature`, `humidity`, `wind-speed`, `wind-gust`, `rain`, `pressure`).
The gate already uses 2, leaving **2**.

**Recommended: one new compact feed, 9/10 used.**

- Group: `ranch-status` (or add the feed to `ranch-weather` so the watch
  keeps making a single HTTP request)
- Feed key: `ranch-status.watch` (or `ranch-weather.watch`)
- Value, under 200 characters, updated with the weather sender (about once
  a minute, still well under the 30 points/minute cap):

```json
{"t":39,"w":8.0,"g":19,"r":0.01,"m":"RANCH: afternoon check","n":7,"gt":"closed","ts":"2026-11-25T12:00:00-06:00"}
```

`gt` should be `closed` or `not closed`. `m` is `CALLSIGN: text`, already
truncated. `n` is nodes heard in the current window (for example the last
hour). This one small payload is much easier on the fēnix 5's 32 KB
background limit than the full weather group JSON.

**Alternative: two feeds, 10/10 used.**

- `ranch-status.mesh` — either the same JSON minus weather, or a pipe
  string: `7|RANCH: afternoon check`
- `ranch-status.gate` — `closed` or `not closed`, derived from the two
  existing gate feeds so the watch does not have to interpret them

The existing gate feeds can stay as they are for the dashboard and
launcher. The watch should read a single derived state, not the raw pair.

Nothing in this project writes to Adafruit or touches the ranch Pi.
