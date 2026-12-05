# Step-by-step setup (Adafruit IO + IFTTT)

Do these account and applet steps yourself. This draft does **not** create an Adafruit or IFTTT account, install a Pi service, wire AUX, or flash firmware. Generate the arrival secret on a machine you trust and keep it out of chat and screenshots.

## 1. Adafruit IO free account and feeds

1. Open [https://io.adafruit.com](https://io.adafruit.com) and create a free account (or sign in). The free plan is enough (10 feeds, 30 data points/minute).
2. Note your **Adafruit IO username** (not the email) and **AIO Key** from the site’s “My Key” / yellow key icon. Treat the key like a password.
3. Feeds → New Feed:
   - `gate-arrival` — IFTTT writes here when you enter the geofence. Keep it **private**.
   - `gate-status` — the Pi writes a no-secret result here (`ok`, `opened`, `reason`, `gate_state`, `who`). Keep it **private**.
4. Feed keys should be `gate-arrival` and `gate-status` (lowercase, hyphen). If the UI shows a different key, use that key in `config.env`.

## 2. Shared secret

On the build PC or the Pi (once you are ready to install, not before):

```powershell
python3 -c "import secrets; print(secrets.token_hex(32))"
```

You will paste this once into the Pi `secrets.env` as `ARRIVAL_SECRET` and once into the IFTTT applet data field. Do not put it in the feed name, a URL, or a chat message.

## 3. IFTTT arrival applet

On the S26 Ultra, IFTTT app:

1. Connect **Location**, **Adafruit**, and (for confirmations) **Webhooks** and **Notifications**.
2. Android: Settings → Apps → IFTTT → Location **Allow all the time**; battery **Don’t optimize**. Turn on Google Location Accuracy and Wi-Fi/Bluetooth scanning.
3. Create Applet A:
   - **If:** Location — *You enter an area*. Center on Ranch, radius large enough for the approach drive but not the public road (pick this on site).
   - **Then:** Adafruit — *Send data to Adafruit IO*.
     - Feed: `gate-arrival`
     - Data to save (exact JSON, your secret and phone id):

```json
{"secret":"PASTE_SECRET_HERE","who": "owner"}
```

   Do not use a `value` key inside this JSON (Adafruit IO reserves it for its own wrapper). The Pi also reads Adafruit’s `data.created_at` and ignores anything older than 60 seconds, so you do not need a timestamp in the data field.

4. Optional: a second copy of Applet A for another household phone, with `"who":"guest"` (same secret, or a per-person secret later).

## 4. IFTTT confirmation applet

Create Applet B (after the Pi is configured with the same Webhooks key already used for wind alerts):

- **If:** Webhooks — *Receive a web request*, event name `gate_arrival`.
- **Then:** Notifications — *Send a notification from the IFTTT app*.
  - Title: `{{Value1}}`
  - Message: `{{Value2}} ({{Value3}})`

The Pi sends `value1=Gate arrival`, `value2=Opened (…) / Already open or moving / Not opened: …`, `value3` a Central Time clock. Stale or missing-timestamp messages do not notify.

## 5. What still needs a later, approved implementation (not done now)

1. Improve gate Wi-Fi (RSSI was about −91 dBm). Hold go-live until then.
2. Wire AUX1 Close Limit (OFF-ON-OFF) to the Yunshan opto with the **N.C.** contact. gate-1.0.2 already reports `gate_state`; meter-prove it. The relay stays **COM and NO** across **OPN** and **COM**, not SBC.
3. `firmware/` is a draft `POST /api/open` that is **not** in gate-1.0.2. Do not flash it unless the owner reviews that addition. The published firmware to build is `yunshan-relay` (gate-1.0.2).
4. Copy `aio_arrival.py`, `arrival_logic.py`, and a real `secrets.env` (mode 0600) to `/opt/ranch-smart-home/var/gate-arrival/` on the bridge; `pip install paho-mqtt` if needed; install the systemd unit. Do not enable `ALLOW_TRIGGER_FALLBACK`. Do not publish to the Adafruit `/get` topic.
5. Document a UniFi allow for the Pi (and phones) to `GATE_CONTROLLER_IP:80` only. Do not publish OTA :8266.
6. Walk-up test with a meter on the relay, then one road arrival. Watch `aio-arrival.log`, the `gate-status` feed, and the confirmation notification.

## MQTT details the service uses

- Broker: `io.adafruit.com` port **8883** (TLS). Username = AIO username, password = AIO Key.
- Subscribe only to `{username}/feeds/gate-arrival/json` (plus `{username}/errors` and `{username}/throttle` for logs).
- It does **not** publish to `{username}/feeds/gate-arrival/get`, so Adafruit will not replay the last value on connect. Any message older than 60 s, or with the MQTT retain flag, is ignored.
- Result publish: `{username}/feeds/gate-status` (QoS 1, retain off, no secret in the payload).
