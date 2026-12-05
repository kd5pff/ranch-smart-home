# TrackedBot control API (v0.1)

Plain HTTP and WebSocket. No libraries needed on the client side, so a phone page,
a Python script on a Pi, or another bot can all drive it the same way.

- **Control / status:** port 80 at `http://SOFTAP_IP` (AP), or the bot's STA IP / `http://TRACKEDBOT_HOST` on home Wi-Fi
- **Video:** port 81, a separate server and task, so streaming never blocks control

## Values
- `l`, `r`: left and right track, from **-1.0 (full reverse) to +1.0 (full forward)**. 0 is neutral.
- `x`, `y`: arcade mode. `y` is throttle (+ forward), `x` is turn (+ right). Mixed as `l = y + x`, `r = y - x`, then scaled down so neither side goes past 1.
- Firmware limits are applied after this, from `config.h`: deadband (±0.04 becomes 0), per-channel invert, trim (µs added to neutral) and max throttle (fraction of ±500 µs). Out-of-range input is clamped.
- Output is servo PWM at 50 Hz: `pulse_us = 1500 + trim + v * max_throttle * 500`, clamped to 1000..2000 µs.

## Failsafe (important for any client)
- If no drive command arrives for **500 ms** (`FAILSAFE_MS`), both outputs go to neutral.
- **Clients must re-send the current command at 5 Hz or more**, even when it hasn't changed. 10–20 Hz is recommended. The web UI sends every 100 ms.
- Outputs also go neutral on boot, on **any** WebSocket client disconnecting, on `stop`, and for the whole of an OTA update.
- Status and ping messages do **not** feed the failsafe. Only drive commands do.
- With several controllers connected, the last command received wins. Pick one driver.

## WebSocket `ws://<host>/ws`
Send text frames containing JSON:

| Message | Effect |
|---|---|
| `{"l":0.5,"r":0.5}` | tank drive |
| `{"x":0.2,"y":0.6}` | arcade drive |
| `{"stop":true}` | neutral right away (failsafe state) |
| `{"status":true}` or `{"ping":1}` | reply with one status object |

The server pushes a status object to every client on connect and then every 500 ms.
A bad message gets `{"type":"error","error":"..."}`.

## HTTP
| Request | Effect | Reply |
|---|---|---|
| `GET /api/drive?l=0.5&r=-0.5` | tank drive (counts as a failsafe keep-alive) | status JSON |
| `GET /api/drive?x=0&y=0.4` | arcade drive | status JSON |
| `GET` or `POST /api/stop` | neutral | status JSON |
| `GET /api/status` | none | status JSON |
| `GET /` | phone control UI | HTML |
| `GET/POST /update` | web firmware update (basic auth, from `ota_secret.h`) | HTML/text |
| `:81 GET /stream` | MJPEG (`multipart/x-mixed-replace`) | stream |
| `:81 GET /capture` | single JPEG | image/jpeg |

Missing parameters return a 400 error. CORS is `*` on the API and video, so a dashboard served from another host (for example the ranch Pi) can call it.
HTTP drive commands work fine but cost a TCP connection each time. Use the WebSocket for continuous driving.

## Status JSON
```json
{"type":"status","fw":"0.1.0","l":0.5,"r":0.5,"l_us":1650,"r_us":1650,
 "failsafe":false,"last_cmd_age_ms":42,"failsafe_ms":500,"source":"ws","cmd_count":1234,
 "uptime_ms":123456,"camera":true,"stream_url":"http://SOFTAP_IP:81/stream",
 "ap_ip":"SOFTAP_IP","ap_clients":1,"sta_ip":"ROBOT_IP","sta_rssi":-58,
 "heap":180000,"psram":7900000}
```
`source` is the last thing that set the outputs: `boot`, `ws`, `http`, `ws-stop`, `http-stop`, `ws-disconnect`, `failsafe-timeout` or `ota`.
`last_cmd_age_ms` is -1 before the first command.

## Example: Python driver (for a future Pi-driven bot)
```python
import asyncio, json, websockets            # pip install websockets
async def main():
    async with websockets.connect("ws://SOFTAP_IP/ws") as ws:
        for _ in range(30):                   # 3 s forward at 40 %
            await ws.send(json.dumps({"l": 0.4, "r": 0.4}))
            await asyncio.sleep(0.1)
        await ws.send(json.dumps({"stop": True}))
asyncio.run(main())
```
curl: `curl "http://SOFTAP_IP/api/drive?l=0.3&r=0.3"` (it stops again after 500 ms unless repeated).

## Stability promise
New fields may be added to the status object. The existing message shapes (`l/r`, `x/y`, `stop`) and endpoints stay as they are, so the bigger Pi bot can implement the same API.
