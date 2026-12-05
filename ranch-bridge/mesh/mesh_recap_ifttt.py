#!/usr/bin/env python3
"""Mesh text -> IFTTT recap.

Listens to ranch/mesh/rx. When a mesh text arrives, waits BATCH_SECS for more,
then fires ONE IFTTT webhook with a recap of everything in that window.
  value1 = title   ("Mesh: 2 new messages")
  value2 = recap   ("SmokingGouda-Base: hi | eRg: hello")
  value3 = time    ("9:31 PM")
Skips our own transmissions, duplicates, and "grok ..." bot commands.
Config: ~/ranch-bridge/mesh-tools/config.env  (IFTTT_KEY, IFTTT_EVENT, BATCH_SECS, MAX_WAIT_SECS)
"""
import os, threading, time, urllib.parse, urllib.request, json
import paho.mqtt.client as mqtt
import meshlib as M

KEY = os.environ["IFTTT_KEY"]
EVENT = os.environ.get("IFTTT_EVENT", "mesh_recap")
BATCH = int(os.environ.get("BATCH_SECS", "120"))      # quiet time after the last message before sending
MAX_WAIT = int(os.environ.get("MAX_WAIT_SECS", "600"))  # never hold a recap longer than this
MAX_CHARS = 900

names = M.load_names()
buf, seen = [], []
lock = threading.Lock()
first_at = last_at = 0.0

MODE = os.environ.get("IFTTT_MODE", "json")   # json = /json/ endpoint, value = classic Value1-3

def refresh_names():
    """Pull the node list from the Heltec over Wi-Fi (TCP) to learn names."""
    try:
        from meshtastic.tcp_interface import TCPInterface
        i = TCPInterface(os.environ.get("MESH_TCP_HOST", "MESH_NODE_IP"))
        for nid, n in (i.nodes or {}).items():
            u = n.get("user", {})
            if u.get("longName"):
                names[u.get("id", nid)] = u["longName"]
        i.close()
        M.save_names(names)
        M.log("names refreshed", len(names))
    except Exception as e:
        M.log("name refresh failed", e)

def fire(title, body, when):
    line = f"{title} · {body}"
    if MODE == "json":
        url = f"https://maker.ifttt.com/trigger/{EVENT}/json/with/key/{KEY}"
        data = json.dumps({"msg": line}).encode()
    else:
        url = f"https://maker.ifttt.com/trigger/{EVENT}/with/key/{KEY}"
        data = json.dumps({"value1": line, "value2": body, "value3": when}).encode()
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=15) as r:
                M.log("IFTTT", r.status, title)
                return True
        except Exception as e:
            M.log("IFTTT error", attempt + 1, e)
            time.sleep(10 * (attempt + 1))
    return False

def flusher():
    global buf, first_at, last_at
    while True:
        time.sleep(5)
        with lock:
            if not buf:
                continue
            now = time.time()
            if now - last_at < BATCH and now - first_at < MAX_WAIT:
                continue
            items, buf = buf, []
        if any(i["from_id"] not in names for i in items):
            refresh_names()
        lines = [f"{M.display_name(i['from_id'], names)}{' (DM)' if i['dm'] else ''}: {i['text']}" for i in items]
        body = " | ".join(lines)
        if len(body) > MAX_CHARS:
            body = body[:MAX_CHARS - 1] + "…"
        n = len(items)
        when = time.strftime("%-I:%M %p", time.localtime(items[-1]["t"]))
        title = f"Mesh {when}" if n == 1 else f"Mesh {when} ({n} msgs)"
        fire(title, body, when)

def on_connect(c, u, f, rc, p=None):
    M.log("mqtt connected", rc)
    c.subscribe(M.RX_TOPIC, qos=0)

def on_message(c, u, msg):
    global first_at, last_at
    info = M.parse_rx(msg.payload)
    if not info:
        return
    if M.learn_name(info, names):
        M.save_names(names)
        return
    if info["portnum"] != "TEXT_MESSAGE_APP" or not info.get("text"):
        return
    if info["from_num"] == M.MY_NODE_NUM:
        return
    key = (info["from_num"], info["pid"])
    if info["pid"] and key in seen:
        return
    seen.append(key); del seen[:-200]
    if info["text"].lower().startswith("grok "):
        return
    now = time.time()
    with lock:
        if not buf:
            first_at = now
        last_at = now
        buf.append({"t": now, "from_id": info["from_id"], "text": info["text"],
                    "dm": info["to_num"] not in (None, M.BROADCAST)})
    M.log("queued", info["from_id"], info["text"][:80])

threading.Thread(target=flusher, daemon=True).start()
cl = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="mesh-ifttt-recap")
cl.on_connect, cl.on_message = on_connect, on_message
cl.reconnect_delay_set(1, 30)
cl.connect(M.BROKER, 1883, 60)
cl.loop_forever()
