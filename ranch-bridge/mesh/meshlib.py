"""Shared helpers for ranch mesh tools (reads ranch/mesh/rx from local Mosquitto)."""
import ast, json, os, time
from pathlib import Path

BROKER = os.environ.get("MQTT_HOST", "127.0.0.1")
RX_TOPIC = "ranch/mesh/rx"
TX_TOPIC = "ranch/mesh/tx"
MY_NODE_ID = os.environ.get("MY_NODE_ID", "!00000000")
MY_NODE_NUM = int(MY_NODE_ID.lstrip("!"), 16)
BROADCAST = 0xFFFFFFFF
STATE_DIR = Path(os.environ.get("MESH_STATE_DIR", "/opt/ranch-smart-home/var/mesh"))
STATE_DIR.mkdir(parents=True, exist_ok=True)
NAMES_FILE = STATE_DIR / "node_names.json"

def log(*a):
    print(time.strftime("%Y-%m-%d %H:%M:%S"), *a, flush=True)

def load_names():
    try:
        return json.loads(NAMES_FILE.read_text())
    except Exception:
        return {}

def save_names(names):
    tmp = NAMES_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(names, indent=1))
    tmp.replace(NAMES_FILE)

def node_id(num):
    try:
        return "!%08x" % int(num)
    except Exception:
        return str(num)

def _payload_bytes(p):
    if isinstance(p, (bytes, bytearray)):
        return bytes(p)
    if isinstance(p, str) and p[:2] in ("b'", 'b"'):
        try:
            return ast.literal_eval(p)
        except Exception:
            return p.encode()
    return str(p).encode()

def parse_rx(raw):
    """Return dict with keys packet, portnum, text, from_num, from_id, to_num, channel, pid; or None."""
    try:
        msg = json.loads(raw)
    except Exception:
        return None
    pkt = msg.get("packet") or {}
    dec = pkt.get("decoded") or {}
    port = dec.get("portnum")
    out = {"packet": pkt, "portnum": port, "decoded": dec,
           "from_num": pkt.get("from"), "from_id": pkt.get("fromId") or node_id(pkt.get("from")),
           "to_num": pkt.get("to"), "channel": int(pkt.get("channel") or 0), "pid": pkt.get("id")}
    if port == "TEXT_MESSAGE_APP":
        t = dec.get("text")
        if not isinstance(t, str):
            t = _payload_bytes(dec.get("payload", b"")).decode("utf-8", errors="replace")
        out["text"] = t.strip()
    return out

def learn_name(info, names):
    """Update names from a NODEINFO packet. Returns True if changed."""
    if info.get("portnum") != "NODEINFO_APP":
        return False
    user = info["decoded"].get("user")
    if not isinstance(user, dict):
        return False
    nid = user.get("id") or info["from_id"]
    name = user.get("longName") or user.get("shortName")
    if nid and name and names.get(nid) != name:
        names[nid] = name
        return True
    return False

def display_name(nid, names):
    return names.get(nid) or nid
