# TrackedBot servo tuner v0.2.8 — FLASH / ROLLBACK (v0.2.8 was cancelled before it was ever built; the deployed board runs v0.2.7)

v0.2.8 = v0.2.7 + Auto zero (firmware + page; Wi-Fi, servo, LED code unchanged):
* AUTO ZERO button on the Accelerometer card: lay the board FLAT, Z up, don't touch it. The accel task waits until it is
  still (every connected axis SD ≤ 0.03 g over 0.5 s, and |g| 0.85–1.15 g with the current zeros when all three axes are
  connected; 2 still blocks = 1 s), then averages 2 s and sets X/Y = 0 g and Z = +1 g (respects invert), skips unconnected
  axes, and saves to NVS (`acc`). Any motion during the average restarts the wait. Times out after 15 s with a reason
  (never still / magnitude not near 1 g / no axis connected); zeros are then left untouched. CANCEL button; progress bar + text.
* "Auto zero on boot when still" checkbox (NVS key `acco`, OFF by default): at boot waits up to 30 s for stillness, then
  zeros; if never still it keeps the saved zeros. The `acc` calibration blob format is unchanged, so v0.2.7 rollback keeps
  the calibration (it ignores `acco`).
* WS: `{"accel_autozero":true|false}` (start/cancel), `{"accel_az_boot":true|false}`. `accel_state` adds
  `az{phase: idle|waiting|averaging|done|failed, msg, boot, pct, remaining_ms, sd_g, mag, zero_mv[3] when done}` and
  `opts{boot_az, saved_nvs, save_fail}`; pushed to stream subscribers on every phase change and every 250 ms while running.
  Runs inside the accel task (core 0); NVS write in loop() after the safety work. Never touches servos/LED/OE/keep-alive.
* Current wiring (since Nov 17): sensor pads X/Y/Z straight to A0/A1/A2, no divider → DIVIDER 1000, zero 1500 mV, 0.3 V/g.


v0.2.7 = v0.2.6 + read-only analog accelerometer (FIRST "Accel" board, 5 V, ~2.5 V at 0 g, 0.3 V/g default).
* Wiring: X → A0 = GPIO4, Y → A1 = GPIO5, Z → A2 = GPIO6 (ADC1_CH3/4/5), each through a 10k (top) / 15k (bottom, to GND)
  divider (×0.600; 10k/18k ×0.643 also fine — set DIVIDER on the card). Accel board GND ↔ FireBeetle GND. Never feed the 5 V
  sensor output straight into a pin. No conflict with SDA 1 / SCL 2 / LED DIM 13 / OE 14 or strapping/USB pins (static_assert).
  Note: GPIO4/5/6 are also the FireBeetle camera-connector pins (VSYNC/PCLK/D) — don't fit a camera with this wiring.
* Firmware: own FreeRTOS task (core 0, lowest priority), 200 Hz, 4× oversampled analogReadMilliVolts (12-bit, 11 dB ≈ 0–3.1 V,
  factory-calibrated). g = (pin_mV / divider − zero_mV) / sens. Separate lock from the servo state; it never touches
  servos/LED/OE/keep-alive and the loop never waits for the ADC. 50 Hz samples are batched to subscribed WS clients every
  40 ms (only when the client queue has room — never queues up behind the keep-alive path).
* Unconnected axis: pin < 150 mV (divider pulls an open input to 0 V) → "not connected (~0 V)"; > 3150 mV → railed;
  mean sample-to-sample jump > 120 mV → "floating/noisy". Needs 3 consecutive 0.32 s windows to change (no flicker).
* Calibration (NVS key `acc`): per-axis zero mV (sensor side), sens mV/g, divider ×1000, invert per axis.
  ZERO ALL assumes the board is held still, FLAT, Z axis up: X/Y → 0 g, Z → +1 g; unconnected axes keep their zero.
* `GET /api/accel` (latest g/mV/connection/settings), `GET /api/accel/log.csv` (on-board ring: last 60 s at 50 Hz, 3000 rows,
  ~36 kB heap). WS: `{"accel":true}`, `{"accel_stream":bool}`, `{"accel_zero":true}`,
  `{"accel_cfg":true,"zero_mv":[x,y,z],"sens_mv_g":300,"div_pm":600,"inv":0..7}` (integers only). None of these feed the keep-alive.
* Page: Accelerometer card — live X/Y/Z/|g| + peaks; trend chart (5 s–10 min, auto/±0.5/1/2/4 g, pause, wheel/pinch/＋－ zoom);
  rotatable 3D view (board tilted from low-passed gravity, live vector, trailing point cloud); browser data logger
  (REC/STOP, count + duration, CSV `timestamp_ms,x_g,y_g,z_g,magnitude_g,x_mv,y_mv,z_mv`, CLEAR, 200 000-sample cap with
  90 % warning and auto-stop). Plain canvas, no external URLs — works offline on the TrackBot hotspot.
* Hotspot password unchanged: the v0.2.6 `ap-password.txt` is copied PC→PC into this folder and compiled in the same way.

v0.2.6 = v0.2.5 + fallback Wi-Fi hotspot (firmware + one page text change):
* Boots STA-only to home Wi-Fi as before. If home Wi-Fi is not connected for **18 s** (at boot, or 18 s continuously after a
  loss), it starts a **WPA2-PSK (CCMP) AP, SSID `TrackBot`, at http://SOFTAP_IP/** (SOFTAP_SUBNET_CIDR, DHCP from the ESP32,
  max 4 clients) in AP+STA mode. Same web server: same page, `/ws`, `/api/*`. mDNS `TRACKEDBOT_HOST` on both (if the phone resolves .local).
* Password: random 24 chars generated on the build PC by the compile script into
  `tracked-bot-firebeetle\servo-tuner-v0.2.6\ap-password.txt` (ACL: the owner only). Compiled in through the generated,
  git-ignored `tracked-bot-servo-tuner\ap_secret.h`. Never printed (serial, status, logs); redacted from compile-redacted.log.
  If the header is empty/short (< 8 chars) the AP is disabled — the firmware never runs an open AP.
* Home retry: firmware schedules reconnects itself (auto-reconnect off): every 6 s while the AP is off, every 30 s while it is on.
  **Channel constraint:** ESP32 AP and STA share one radio channel. The last home channel is remembered in NVS (`hch`) and the AP
  starts on it (channel 1 if never seen), and retries target it. While a phone is connected to TrackBot, retries run only if the
  home channel is known and equals the AP channel (a connect elsewhere would move the AP and drop the phone); otherwise they are
  deferred until the phone leaves (`sta_retries_deferred`). Scans in AP+STA return to the AP channel between channels (IDF home-channel dwell).
* AP shutdown (chosen): once home Wi-Fi has been up **30 s continuously and no client is on the AP**, the AP is stopped and the
  board is STA-only again. If a phone stays on TrackBot the AP stays up. (A later loss of 18 s starts it again.)
* Safety: every Wi-Fi mode change — AP start, AP stop, home Wi-Fi lost, home Wi-Fi back while the AP is on — and every AP client
  leaving calls STOP (all channels off, OE HIGH, LED off) *before* the radio is reconfigured. Nothing in the Wi-Fi path can
  enable a channel or the LED. Boot off/OE high, 1500 ms keep-alive, STOP ALL, WS-disconnect/hidden-page stop all unchanged.
* `/api/status` adds `wifi_mode` (`STA` | `STA-connecting` | `AP+STA` | `AP+STA-retrying`), `ap_active`, `ap_ip`, `ap_clients`,
  `ap_ssid`, `ap_allowed`, `ap_channel`, `home_channel`, `ap_starts`, `ap_stops`, `ap_start_fail`, `sta_losses`, `sta_retries`,
  `sta_retries_deferred`; `network_mode` now equals `wifi_mode`.
* Tilt on the hotspot: add `http://SOFTAP_IP` to the same Chrome flag (comma-separated):
  `http://ROBOT_IP,http://SOFTAP_IP`.

v0.2.5 = v0.2.4 + page-only tilt damping: SMOOTHING slider (0 = off … 100; time-based exponential low-pass on roll/pitch,
tau = 800 ms·(s/100)², default 60 ≈ 288 ms, alpha = 1−exp(−dt/tau) from real event dt) applied before deadband/mapping, and
MAX SPEED slider (output slew limit 100–4000 µs/s, 0 = off, default 1500 µs/s). Zero resets the filter; arming starts the filter
at the current reading. Both settings remembered in browser storage. Card shows raw → filtered angles. Disarm behaviour unchanged
(centers directly, not slewed). Firmware: version string only.

v0.2.4 = v0.2.3 + page-only "Tilt control" card (phone gyro: roll/gamma → CH 00, pitch/beta → CH 01). Firmware logic unchanged
(version string + page). Tilt uses only the existing `{"servo":ch,"us":n}` messages, never enables a channel, is never saved armed,
and disarms (centering both channels) on page hidden, orientation events stale > 0.5 s, screen rotation; disarms on STOP / link loss.

### Android Chrome: allow motion sensors on http://ROBOT_IP
Chrome only gives orientation data to secure pages. On the phone:
1. Open Chrome, type `chrome://flags` in the address bar.
2. Search **Insecure origins treated as secure**.
3. In its text box type `http://ROBOT_IP`.
4. Set the dropdown to **Enabled**.
5. Tap **Relaunch**, then reopen http://ROBOT_IP/ (the tilt card's message disappears once sensors work).

v0.2.3 = v0.2.2 + phone-Wi-Fi keep-alive fixes (1500 ms hold, signed hold age under lock, WiFi.setSleep(false), 200 ms page keep-alive, stop-reason banner, diagnostics fields).

v0.2.2 = v0.2.1 + PCA9685 MODE1 RESTART (bit7) fix: masked in the sleep/awake readbacks; cleared per datasheet (wake, 600 us, write 0xA0) in configurePca while all channels are full-OFF and OE is HIGH.

v0.2.1 = v0.2.0 + LED configured on **D11 = GPIO13**, `LED_PWM_INVERT 0` (non-inverting MOSFET board), per the owner Nov 15 2026.

**Do not flash without the owner's own OK.** Servo V+ is now powered (the owner, Nov 15): firmware keeps every output OFF from early setup(),
but the OE line's hardware pull-up/default-HIGH bias is still unverified, so servos may twitch during reset/flashing before firmware runs.

Board: DFRobot FireBeetle 2 ESP32-S3 (N4), COM17, MAC AA:BB:CC:DD:EE:FF, LAN http://ROBOT_IP/
FQBN: `esp32:esp32:dfrobot_firebeetle2_esp32s3:FlashSize=4M,FlashMode=qio,PSRAM=disabled,USBMode=hwcdc,CDCOnBoot=cdc,UploadMode=default,PartitionScheme=default,EraseFlash=none`
Core esp32 3.3.12, ArduinoJson 7.4.3, Async TCP 3.5.0, ESP Async WebServer 3.12.1. Hashes: `SHA256SUMS.txt`.

v0.2.7 build (Nov 17, 2026): `build\tracked-bot-servo-tuner.ino.bin` 1065408 bytes, SHA256
`f48a4653528a909191d1a42976e682ff36d5c35955bbda7aa9f2710a15fae4f4` (flash 81 %, RAM 50492 B / 15 %).
Bootloader `66cf6c06…e564` and partitions `148b959c…53a1` identical to the flashed ones. Scripted flash: `flash027.ps1 <sha>` (verifies hashes + MAC first).

## What changes
* New page at `/`: 16 PCA9685 channel cards (enable, position slider clamped to min/max, editable min/center/max µs,
  CENTER, SAVE) + high-power LED card (on/off, 0–100 %, save brightness). STOP ALL always visible.
* Drive (`l/r`, `x/y`, `/api/drive`) stays unavailable (503/error). OTA stays disabled (`/update` → 403), so **USB only**.

## Flash (USB, app partition only — keeps bootloader, partition table and NVS)
The partition table is unchanged (default 4 MB scheme; `build\tracked-bot-servo-tuner.ino.partitions.bin` hash equals the
currently flashed one, see SHA256SUMS.txt). From `tracked-bot-firebeetle\servo-tuner-v0.2.8`:

```powershell
$esptool = Get-ChildItem "$env:LOCALAPPDATA\Arduino15\packages\esp32\tools\esptool_py" -Recurse -Filter esptool.exe | Select-Object -First 1 -ExpandProperty FullName
& $esptool --chip esp32s3 --port COM17 --baud 921600 write-flash 0x10000 build\tracked-bot-servo-tuner.ino.bin
```
Do **not** flash `*.merged.bin` (it rewrites bootloader/partitions/NVS area).

## Post-flash checks (servo V+ still OFF, LED driver unpowered or DIM disconnected)
1. `GET /api/status`: `fw` = `0.2.8-firebeetle-servo-tuner`, `GET /api/accel` answers (has `az` and `opts`; `opts.boot_az` false unless set), `wifi_mode:"STA"`, `ap_active:false`, `ap_allowed:true`, `oe_commanded_high:true`, `pca_full_off_verified:true`,
   `servo_enabled_mask:0`, `led_on:false`, `output_mode:"disabled-no-pulses"`.
2. Open `/`, enable one channel → status shows OE LOW / mask bit set; scope/LED-probe the PCA output if available.
3. Press STOP ALL, close the tab, and separately stop sending (e.g. kill Wi-Fi on the phone): each must return OE HIGH,
   mask 0, `led_on:false` within ~1.5 s.
4. Power-cycle: confirm all channels and LED come up OFF and nothing is enabled (NVS restores only min/center/max/brightness).
5. Only then, with the owner's OK, verify the OE hardware bias at reset before ever powering servo V+.

## Rollback to v0.2.7 (currently flashed, since Nov 17 9:02 PM CT)
`tracked-bot-firebeetle\\servo-tuner-v0.2.7\\build\\tracked-bot-servo-tuner.ino.bin` (1065408 bytes, SHA256
`f48a4653528a909191d1a42976e682ff36d5c35955bbda7aa9f2710a15fae4f4`), same command at 0x10000.

## Older rollback to v0.2.6
`tracked-bot-firebeetle\\servo-tuner-v0.2.6\\build\\tracked-bot-servo-tuner.ino.bin` (1024784 bytes, SHA256
`1fd6a62539efde9bf661b3f0bb73ceca8e513eb221b102de1fbd42e1cc372d25`), same command at 0x10000.

## Older rollback to v0.2.5
`tracked-bot-firebeetle\\servo-tuner-v0.2.5\\build\\tracked-bot-servo-tuner.ino.bin` (1018784 bytes, SHA256
`a63d9f819869a7d45369f570d5b8140a790e5788ce4b17708b0562846f132bae`), same command at 0x10000.

## AP test after flashing (with the owner present; servos disabled)
Power the router's Wi-Fi off or move out of range → within ~18 s the phone sees `TrackBot`; join with the password from
ap-password.txt, open http://SOFTAP_IP/ → status `wifi_mode:"AP+STA-retrying"`, `ap_clients:1`. Restore home Wi-Fi →
mode `AP+STA` (a STOP is logged as `wifi-sta-up-mode-switch`); leave TrackBot → `wifi-ap-client-left`; ~30 s later AP stops.

## Older rollback to v0.2.4
`tracked-bot-firebeetle\\servo-tuner-v0.2.4\\build\\tracked-bot-servo-tuner.ino.bin` (1016400 bytes, SHA256
`8df0fc96ec55b095ad7731e2cca9666c7bbdb9da75ec4cd013d3111b2e77c490`), same command at 0x10000.

## Older rollback to v0.2.3
`tracked-bot-firebeetle\\servo-tuner-v0.2.3\\build\\tracked-bot-servo-tuner.ino.bin` (1010096 bytes, SHA256
`b04c611aa183a05944aaa6238eb5ff2c1c8770721e2353c3b62f9365d02eb4ca`), same command at 0x10000.

## Older rollback to v0.2.2
`tracked-bot-firebeetle\\servo-tuner-v0.2.2\\build\\tracked-bot-servo-tuner.ino.bin` (1007600 bytes, SHA256
`edbb556fdb5809e2672a05eacfc7b69445d33b57404ee7a1a7609c5438b565ed`), same command at 0x10000.

## Older rollback to v0.2.1
`tracked-bot-firebeetle\servo-tuner-v0.2.1\build\tracked-bot-servo-tuner.ino.bin` (1007568 bytes, SHA256
`2eb55ee500664e7ac4c1594cfe8839258817b433a0f8f844f571617847e41359`), same command at 0x10000. Note v0.2.1 has the RESTART readback bug.

## Older rollback to v0.1.0 logic-only
Backup app image already on the PC: `tracked-bot-firebeetle\build\tracked-bot-firebeetle.ino_flashed.bin`
(979824 bytes, SHA256 `1f259234911ff7bf992448fef47af374d45d529e8373b69cb9b1cce557283c96`, matches
flash-verification-summary.json).
```powershell
& $esptool --chip esp32s3 --port COM17 --baud 921600 write-flash 0x10000 tracked-bot-firebeetle\build\tracked-bot-firebeetle.ino_flashed.bin
```
v0.1.0 ignores the new NVS namespace `svtune` (harmless leftovers).

## Boot safety (how it works)
1. First lines of `setup()`: OE (GPIO14) output latch preset HIGH, then pin driver enabled HIGH (PCA outputs disabled).
   If the LED is configured, its pin is latched to the OFF level and driven before Serial/I2C/NVS/Wi-Fi.
2. `forceDisabled()` (unchanged from v0.1.0): PCA asleep, MODE2 OUTNE=00, ALL_LED + each channel full-OFF, read back.
3. NVS (`svtune`: `c00`..`c15` = min/center/max, `led` = brightness) is loaded **config only**; schema+checksum+range
   validated, bad records ignored. Enable/on state is never stored, so every channel and the LED are OFF after boot.
4. A channel pulses only after an explicit `servo_enable` in the current session. Then the loop wakes the PCA at 50 Hz
   (prescale 121), writes and **reads back** the channel registers, and only then drives OE LOW. OE LOW has exactly
   one call site, gated on: ≥1 channel enabled, PCA awake, readback verified for the current stop generation.
5. Any disable/STOP/WS disconnect/1.5 s keep-alive timeout/PCA readback failure forces OE HIGH immediately (under the
   same lock), turns the LED off, then the loop puts the PCA back to sleep with all channels full-OFF.

## High-power LED (Mean Well LDD DIM via LEDC ~1 kHz, 10-bit) — config in `tracked-bot-servo-tuner\led_config.h`
* As built: `LED_PWM_PIN 13` (D11). Setting `-1` makes the feature inert — no pin touched, `{"led":true}` rejected with `led_unavailable`.
* `LED_PWM_INVERT 0`: GPIO HIGH = DIM high = brighter (direct). `1`: inverting stage (e.g. MOSFET pulling DIM low), GPIO HIGH = OFF.
* **Requested pin D2 is GPIO3 — a strapping pin. Rejected**: `static_assert` fails the build for GPIO 0, 1, 2, 3, 14,
  19, 20, 22–37, 43, 44, 45, 46 and anything > 48.
  * Pins to avoid on the ESP32-S3: strapping GPIO0, 3, 45, 46; USB D-/D+ 19/20; flash/PSRAM 26–32 (33–37 on octal parts);
    UART0 TX/RX 43/44 (boot log toggles); JTAG 39–42 (camera data on this board); in use here: GPIO1 SDA, GPIO2 SCL, GPIO14 OE.
    Also avoid on this board: GPIO21/D13 (onboard LED / GDI backlight), camera DVP pins 4, 5, 6, 7, 8, 45, 46, 48, 39–42, and
    GPIO47/D14 (PWR in board definitions).
  * Suggested instead: **D12 = GPIO12** (only GDI touch-CS on the unused FPC) or **D11 = GPIO13** (GDI INT only).
  * the owner chose D11/GPIO13 (GDI INT on the unused FPC only; not strap/USB/flash/camera/I2C/OE).
* **DIM open/high = FULL brightness on the LDD.** Before the ESP32 drives the pin (reset, bootloader, flashing, brownout,
  unplugged board) the line floats. True off-at-reset needs hardware: a pulldown on DIM (direct wiring), or for an inverting
  MOSFET stage a gate pull-up that holds the MOSFET on (DIM pulled low). Firmware can only drive OFF from early `setup()` on.
* LED is OFF at boot; brightness (0–100 %, clamped) may be saved in NVS; ON never auto-restores. STOP, WS disconnect and the
  1.5 s keep-alive timeout turn it off. LEDC is attached only at the first ON; until then the pin is a plain GPIO at OFF level.
