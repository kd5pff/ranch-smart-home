#!/usr/bin/env python3
"""Reply to "grok wx" on the mesh with current ranch weather.

Listens to ranch/mesh/rx. A text that is exactly "grok wx" (any case, extra spaces ok)
gets a one-line weather report sent back:
  - on the same channel if it was a channel message
  - as a DM to the sender if it was a DM to our node
Data comes from the local weather app (http://127.0.0.1:8080/api/current).
Cooldown COOLDOWN_SECS (default 60) so a flood of requests can't tie up the air.
"""
import json, os, re, time, urllib.request
from datetime import datetime, timezone
import paho.mqtt.client as mqtt
import meshlib as M

API = os.environ.get("WX_API", "http://127.0.0.1:8080/api/current")
COOLDOWN = int(os.environ.get("COOLDOWN_SECS", "60"))
STALE_SECS = 300
TRIGGER = re.compile(r"^\s*grok\s+wx\s*[.!?]*\s*$", re.I)
DIRS = ["N","NNE","NE","ENE","E","ESE","SE","SSE","S","SSW","SW","WSW","W","WNW","NW","NNW"]
last_sent = 0.0
seen = []

def compass(deg):
    try:
        return DIRS[int((float(deg) % 360) / 22.5 + 0.5) % 16]
    except Exception:
        return "?"

def report():
    with urllib.request.urlopen(API, timeout=5) as r:
        d = json.load(r)
    ts = datetime.fromisoformat(d["ts"])
    age = (datetime.now(timezone.utc) - ts).total_seconds()
    local = ts.astimezone().strftime("%-I:%M%p").lower()
    wspd = d.get("windspdmph_avg2m", d.get("windspeedmph", 0))
    wdir = d.get("winddir_avg2m", d.get("winddir"))
    gust = max(d.get("windgustmph", 0) or 0, d.get("windgustmph_10m", 0) or 0)
    inhg = (d.get("pressure_pa") or 0) / 3386.389
    s = (f"ERG WX {local}: {d['tempf']:.0f}F {d['humidity']:.0f}%RH, "
         f"wind {compass(wdir)} {wspd:.0f} G{gust:.0f}mph, "
         f"rain {d.get('dailyrainin', 0):.2f}in, {inhg:.2f}inHg")
    if age > STALE_SECS:
        s += f" (STALE {int(age // 60)}m)"
    return s

def on_connect(c, u, f, rc, p=None):
    M.log("mqtt connected", rc)
    c.subscribe(M.RX_TOPIC, qos=0)

def on_message(c, u, msg):
    global last_sent
    info = M.parse_rx(msg.payload)
    if not info or info["portnum"] != "TEXT_MESSAGE_APP":
        return
    if info["from_num"] == M.MY_NODE_NUM or not TRIGGER.match(info.get("text", "")):
        return
    key = (info["from_num"], info["pid"])
    if info["pid"] and key in seen:
        return
    seen.append(key); del seen[:-100]
    if time.time() - last_sent < COOLDOWN:
        M.log("cooldown, ignoring request from", info["from_id"])
        return
    try:
        text = report()
    except Exception as e:
        text = "ERG WX: weather station data unavailable right now"
        M.log("api error", e)
    dm = info["to_num"] not in (None, M.BROADCAST)
    out = {"text": text, "channel": info["channel"], "to": info["from_id"] if dm else "^all",
           "want_ack": dm, "id": f"wx-{int(time.time())}"}
    c.publish(M.TX_TOPIC, json.dumps(out), qos=1)
    last_sent = time.time()
    M.log("replied", "DM" if dm else f"ch{info['channel']}", "to", info["from_id"], "|", text)

cl = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="mesh-wx-responder")
cl.on_connect, cl.on_message = on_connect, on_message
cl.reconnect_delay_set(1, 30)
cl.connect(M.BROKER, 1883, 60)
cl.loop_forever()
