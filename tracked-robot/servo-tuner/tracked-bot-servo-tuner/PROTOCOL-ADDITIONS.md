# v0.2.0–v0.2.3 protocol additions (TrackedBot API v0.1 compatible)
Existing shapes unchanged: `{"l","r"}`, `{"x","y"}` → drive_unavailable error; `{"stop":true}`; `{"status":true}`/`{"ping":1}`;
`GET /api/status`, `GET|POST /api/stop`, `GET /api/drive` (400/503), `/update` (403). STOP now also disables servo channels and LED.

WebSocket (`ws://<host>/ws`, JSON text ≤ 512 bytes, integers only for ch/µs/%):
| Message | Effect | Reply |
|---|---|---|
| `{"servo_enable":3,"on":true}` | enable ch3 at its center (needs PCA verified) / `false` disables | servos |
| `{"servo":3,"us":1600}` | set position, clamped to ch min..max; feeds keep-alive | error only |
| `{"servo_center":3}` | move to center | servos |
| `{"servo_cfg":3,"min":1000,"center":1500,"max":2000}` | validate 500..2500 and min<center<max, apply in session | servos / error |
| `{"servo_save":3}` | persist ch3 min/center/max to NVS (loop-owned write, verified) | servos |
| `{"led":true}` / `{"led":false}` | LED on/off (rejected if LED_PWM_PIN=-1) | servos |
| `{"led_pct":40}` | brightness, clamped 0..100 | error only |
| `{"led_save":true}` | persist brightness | servos |
| `{"servo_hold":1}` | keep-alive only | none |
| `{"servos":true}` | request servo/LED state | servos |

Keep-alive: while any channel or the LED is on, some servo/LED message must arrive at least every 1500 ms (v0.2.3; page sends
`servo_hold` every 200 ms). Status/ping do not count. Timeout → everything off, source `servo-failsafe-timeout`. (Drive FAILSAFE_MS stays 500 ms; drive remains unavailable.)
v0.2.3 status adds `servo_hold_age_ms`, `servo_max_hold_gap_ms`, `servo_timeouts`, `oe_low_count`, `oe_low_total_ms`. `servos` is pushed on change (≤5/s) or every 2 s.
Pushed every 500 ms: `status` (adds `servo_enabled_mask`, `servo_us[16]`, `servo_outputs_verified`, `servo_failsafe_ms`,
`servo_cmd_count`, `servo_source`, `led_available`, `led_pin`, `led_invert`, `led_on`, `led_pct`) and `servos`
(`ch[16]{en,us,min,center,max,saved}`, `led{available,pin,invert,freq_hz,on,pct,saved,save_fail}`, nvs counters).
HTTP: `GET /api/servos` (read-only servos JSON). No motion over HTTP (needs WS so disconnect = stop). No CORS wildcard.

## v0.2.6 fallback hotspot
STA first; after 18 s without home Wi-Fi: WPA2 AP `TrackBot`, http://SOFTAP_IP/ (same page, `/ws`, `/api/*`), AP+STA keeps retrying home.
AP stops after 30 s of stable home Wi-Fi with no AP clients. Every mode change and AP-client departure = STOP (`servo_source`:
`wifi-ap-start`, `wifi-ap-stop`, `wifi-sta-lost`, `wifi-sta-up-mode-switch`, `wifi-ap-client-left`, `wifi-ap-start-fail`).
Status adds `wifi_mode`, `ap_active`, `ap_ip`, `ap_clients`, `ap_ssid`, `ap_allowed`, `ap_channel`, `home_channel`, `ap_starts`,
`ap_stops`, `ap_start_fail`, `sta_losses`, `sta_retries`, `sta_retries_deferred`. The AP password is never reported.

## v0.2.7 accelerometer (read-only)
WS in: `{"accel":true}` → `accel_state`; `{"accel_stream":true|false}` (per client, max 4); `{"accel_zero":true}`;
`{"accel_cfg":true,"zero_mv":[x,y,z],"sens_mv_g":n,"div_pm":n,"inv":0..7}`. None feed the servo keep-alive or change outputs.
WS out (every 40 ms to subscribers): `{"type":"accel","c":bitmask_connected,"t":[ms..],"g":[[x,y,z]..],"mv":[[x,y,z]..]}`
(`g` entries null for unconnected axes; `mv` = pin-side mV after the divider). HTTP: `GET /api/accel`, `GET /api/accel/log.csv`.

## v0.2.8 Auto zero
WS in: `{"accel_autozero":true}` start (flat, Z up; waits ≤15 s for still, averages 2 s), `{"accel_autozero":false}` cancel;
`{"accel_az_boot":true|false}` saves "auto zero on boot when still" (NVS `acco`, default off; boot waits ≤30 s).
`accel_state` adds `az{phase,msg,boot,pct,remaining_ms,sd_g,mag,zero_mv?}` and `opts{boot_az,saved_nvs,save_fail}`;
pushed to accel stream subscribers on each phase change and every 250 ms while running. None feed the keep-alive or change outputs.
