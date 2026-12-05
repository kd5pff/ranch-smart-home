#!/usr/bin/env python3
"""USB Meshtastic serial <-> local Mosquitto JSON bridge.

RX: every received packet -> ranch/mesh/rx (unchanged from v1)
TX: ranch/mesh/tx  -> interface.sendText(), result -> ranch/mesh/tx/ack
    payload JSON {"text":"...","channel":0,"to":"^all","id":"optional-req-id","want_ack":false}
    or plain text (= broadcast on channel 0).
"""
import json, os, queue, threading, time, traceback
from datetime import datetime, timezone

import paho.mqtt.client as mqtt
from meshtastic.serial_interface import SerialInterface
from pubsub import pub

# Prefer the stable by-id path (ttyUSB numbering can swap with the weather FTDI on replug)
PORT_BY_ID = "/dev/serial/by-id/usb-Silicon_Labs_CP2102_USB_to_UART_Bridge_Controller_0001-if00-port0"
PORT = PORT_BY_ID if os.path.exists(PORT_BY_ID) else "/dev/ttyUSB0"
BROKER = "127.0.0.1"
TOPIC_ROOT = "ranch/mesh"
TX_TOPIC = f"{TOPIC_ROOT}/tx"
ACK_TOPIC = f"{TOPIC_ROOT}/tx/ack"
MAX_TEXT_BYTES = 200

iface = None
iface_lock = threading.Lock()
lost = threading.Event()
tx_queue = queue.Queue(maxsize=50)

def now():
    return datetime.now(timezone.utc).isoformat()

def log(*a):
    print(now(), *a, flush=True)

def publish(topic, payload):
    body = json.dumps(payload, default=str)
    client.publish(topic, body, qos=0)
    print(now(), topic, body[:180], flush=True)

# ---------------- MQTT ----------------
def on_mqtt_connect(c, userdata, flags, reason_code, properties=None):
    log("mqtt connected rc=", reason_code, "subscribing", TX_TOPIC)
    c.subscribe(TX_TOPIC, qos=1)   # re-subscribes automatically on every reconnect

def on_mqtt_message(c, userdata, msg):
    if msg.topic != TX_TOPIC:
        return
    try:
        tx_queue.put_nowait(msg.payload)
    except queue.Full:
        publish(ACK_TOPIC, {"ts": now(), "status": "error", "error": "tx queue full"})

client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="ranch-bridge-usb")
client.on_connect = on_mqtt_connect
client.on_message = on_mqtt_message
client.reconnect_delay_set(1, 30)
client.connect(BROKER, 1883, 60)
client.loop_start()

# ---------------- TX ----------------
def truncate_utf8(s, limit):
    b = s.encode("utf-8")
    if len(b) <= limit:
        return s, False
    return b[:limit].decode("utf-8", errors="ignore"), True

def parse_tx(raw):
    """Return dict(text, channel, to, req_id, want_ack) or raise ValueError."""
    s = raw.decode("utf-8", errors="replace").strip()
    req = None
    if s.startswith("{"):
        try:
            req = json.loads(s)
        except json.JSONDecodeError as e:
            raise ValueError(f"invalid JSON: {e}")
    if isinstance(req, dict):
        text = req.get("text", "")
        if not isinstance(text, str):
            text = str(text)
        ch = req.get("channel", 0)
        try:
            ch = int(ch)
        except (TypeError, ValueError):
            raise ValueError(f"bad channel {ch!r}")
        if not 0 <= ch <= 7:
            raise ValueError(f"channel out of range 0-7: {ch}")
        to = req.get("to") or "^all"
        if isinstance(to, str):
            to = to.strip()
            if to.lower() in ("^all", "all", "broadcast"):
                to = "^all"
            elif not to.startswith("!"):
                try:
                    to = int(to, 0)
                except ValueError:
                    raise ValueError(f"bad destination {to!r} (use ^all, !hexid or int)")
        elif not isinstance(to, int):
            raise ValueError(f"bad destination {to!r}")
        return dict(text=text, channel=ch, to=to, req_id=req.get("id"),
                    want_ack=bool(req.get("want_ack", False)))
    # plain text -> broadcast on channel 0
    return dict(text=s, channel=0, to="^all", req_id=None, want_ack=False)

def handle_tx(raw):
    ack = {"ts": now()}
    try:  # echo request id even when validation fails
        j = json.loads(raw)
        if isinstance(j, dict) and j.get("id") is not None:
            ack["id"] = j["id"]
    except Exception:
        pass
    try:
        r = parse_tx(raw)
    except ValueError as e:
        ack.update(status="error", error=str(e))
        publish(ACK_TOPIC, ack)
        return
    if r["req_id"] is not None:
        ack["id"] = r["req_id"]
    text = r["text"].strip()
    ack.update(to=r["to"], channel=r["channel"])
    if not text:
        ack.update(status="ignored", error="empty text")
        publish(ACK_TOPIC, ack)
        return
    text, truncated = truncate_utf8(text, MAX_TEXT_BYTES)
    ack.update(text=text, bytes=len(text.encode("utf-8")), truncated=truncated)
    with iface_lock:
        cur = iface
    if cur is None or lost.is_set():
        ack.update(status="error", error="radio not connected")
        publish(ACK_TOPIC, ack)
        return
    try:
        log("TX sendText called to=%r channel=%d bytes=%d want_ack=%s" %
            (r["to"], r["channel"], ack["bytes"], r["want_ack"]))
        pkt = cur.sendText(text, destinationId=r["to"], wantAck=r["want_ack"],
                           channelIndex=r["channel"])
        ack.update(status="sent", packet_id=getattr(pkt, "id", None))
    except Exception as e:
        traceback.print_exc()
        ack.update(status="error", error=f"{type(e).__name__}: {e}")
    publish(ACK_TOPIC, ack)

def tx_worker():
    while True:
        raw = tx_queue.get()
        try:
            handle_tx(raw)
        except Exception:
            traceback.print_exc()

threading.Thread(target=tx_worker, name="tx-worker", daemon=True).start()

# ---------------- RX (unchanged behaviour) ----------------
def on_receive(packet, interface):
    try:
        publish(f"{TOPIC_ROOT}/rx", {"ts": now(), "packet": packet})
    except Exception:
        traceback.print_exc()

def on_connection(interface, topic=pub.AUTO_TOPIC):
    publish(f"{TOPIC_ROOT}/status", {"event": "connected", "port": PORT})

def on_lost(interface, topic=pub.AUTO_TOPIC):
    lost.set()

pub.subscribe(on_receive, "meshtastic.receive")
pub.subscribe(on_connection, "meshtastic.connection.established")
pub.subscribe(on_lost, "meshtastic.connection.lost")

# ---------------- main loop with reconnect ----------------
while True:
    try:
        lost.clear()
        port = PORT_BY_ID if os.path.exists(PORT_BY_ID) else "/dev/ttyUSB0"
        new = SerialInterface(port)
        with iface_lock:
            iface = new
        publish(f"{TOPIC_ROOT}/status", {"event": "serial_open", "port": port})
        while not lost.is_set():
            time.sleep(1)
        publish(f"{TOPIC_ROOT}/status", {"event": "serial_lost", "port": port})
    except Exception as e:
        publish(f"{TOPIC_ROOT}/status", {"event": "error", "error": str(e)})
    with iface_lock:
        old, iface = iface, None
    if old is not None:
        try:
            old.close()
        except Exception:
            pass
    time.sleep(5)
