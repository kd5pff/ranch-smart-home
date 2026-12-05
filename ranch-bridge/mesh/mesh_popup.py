#!/usr/bin/env python3
"""
mesh_popup.py - show incoming Meshtastic text messages as an on-top popup on the
ranch-bridge touchscreen (labwc / Wayland), above the fullscreen Ranch Weather GUI.

How messages arrive
  ranch-mesh-bridge (the only process that owns the radio serial port) publishes every
  received packet as JSON to MQTT topic ranch/mesh/rx on the local Mosquitto broker:
      {"ts": "<iso utc>", "packet": {"from": 12345678, "to": 4294967295, "channel": 1,
       "id": 123, "decoded": {"portnum": "TEXT_MESSAGE_APP", "text": "hi"}}}
  This script only SUBSCRIBES (via mosquitto_sub) - it never touches the radio or transmits.
  Only portnum TEXT_MESSAGE_APP is shown; packets from our own node (MY_NODE_ID) are skipped.

Popup
  GTK3 window made a wlr-layer-shell surface on the OVERLAY layer (gtk-layer-shell), which
  wlroots compositors (labwc) draw above fullscreen windows. It never takes keyboard focus.
  Each message is a card that disappears after MP_DURATION seconds (default 15); tap a card
  to dismiss it early. Several messages stack (up to MP_MAX_VISIBLE), the rest queue.

Screen wake
  On every new message it sends SIGUSR1 to screen-control.service (counts as activity there,
  turns the HDMI panel on if it was off). Falls back to `wlopm --on` if that service is down.

Config (environment, see /home/ranch/mesh-popup/mesh-popup.env):
  MP_DURATION=15          seconds each message stays visible
  MP_MAX_VISIBLE=3        max cards on screen at once (others wait in a queue)
  MP_MQTT_HOST=127.0.0.1  MP_MQTT_PORT=1883  MP_TOPICS=ranch/mesh/rx
  MY_NODE_ID=!00000000    our own node; its packets are never shown
  MP_SHOW_OWN=false       true = also show texts from our own node
  MP_WAKE_SCREEN=true     MP_SCREEN_SERVICE=screen-control
  MP_CHANNEL_NAMES=       e.g. "0:LongFast,1:Ranch" (index:name), shown instead of "Ch N"
  MP_TOP_MARGIN=64        MP_SIDE_MARGIN=28   (pixels)
Usage:
  mesh_popup.py                  run (systemd service mesh-popup)
  mesh_popup.py --demo "text"    show one local demo card (no MQTT), then keep running 20 s
  mesh_popup.py --parse FILE     print what would be shown for JSON lines in FILE (no GUI)
"""
import argparse
import collections
import glob
import json
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

HOME = Path.home()
DURATION = float(os.environ.get("MP_DURATION", "15"))
MAX_VISIBLE = int(os.environ.get("MP_MAX_VISIBLE", "3"))
MQTT_HOST = os.environ.get("MP_MQTT_HOST", "127.0.0.1")
MQTT_PORT = os.environ.get("MP_MQTT_PORT", "1883")
TOPICS = [t.strip() for t in os.environ.get("MP_TOPICS", "ranch/mesh/rx").split(",") if t.strip()]
MY_NODE_ID = os.environ.get("MY_NODE_ID", "!00000000")
MY_NODE_NUM = int(MY_NODE_ID.lstrip("!"), 16)
SHOW_OWN = os.environ.get("MP_SHOW_OWN", "false").lower() in ("1", "true", "yes", "on")
WAKE_SCREEN = os.environ.get("MP_WAKE_SCREEN", "true").lower() in ("1", "true", "yes", "on")
SCREEN_SERVICE = os.environ.get("MP_SCREEN_SERVICE", "screen-control")
OUTPUT_NAME = os.environ.get("MP_OUTPUT", "HDMI-A-1")
TOP_MARGIN = int(os.environ.get("MP_TOP_MARGIN", "64"))
SIDE_MARGIN = int(os.environ.get("MP_SIDE_MARGIN", "28"))
MAX_STACK_PX = int(os.environ.get("MP_MAX_STACK_PX", "500"))
SHARED_NAMES = Path(os.environ.get("MP_NAMES_FILE", str(HOME / "ranch-bridge/mesh-tools/state/node_names.json")))
CACHE_FILE = Path(os.environ.get("MP_CACHE_FILE", str(HOME / "mesh-popup/node-cache.json")))
BROADCAST = 0xFFFFFFFF


_log_lock = threading.Lock()


def log(*a):
    line = " ".join([time.strftime("%Y-%m-%d %H:%M:%S")] + [str(x) for x in a])
    with _log_lock:
        print(line, flush=True)


def parse_channel_names(s):
    out = {}
    for part in (s or "").split(","):
        if ":" in part:
            k, v = part.split(":", 1)
            try:
                out[int(k.strip())] = v.strip()
            except ValueError:
                pass
    return out


CHANNEL_NAMES = parse_channel_names(os.environ.get("MP_CHANNEL_NAMES", ""))


def node_id(num):
    try:
        return "!%08x" % int(num)
    except (TypeError, ValueError):
        return str(num)


def to_num(v):
    if v is None:
        return None
    if isinstance(v, int):
        return v
    s = str(v)
    if s in ("^all",):
        return BROADCAST
    try:
        return int(s.lstrip("!"), 16) if s.startswith("!") else int(s)
    except ValueError:
        return None


# ----------------------------- node names -----------------------------
class Names:
    """longName/shortName from NODEINFO packets seen on MQTT (own cache) + the shared
    mesh-tools name file (longName only, maintained by mesh-ifttt-recap)."""

    def __init__(self):
        self.cache = {}
        self.shared = {}
        self.shared_mtime = None
        try:
            self.cache = json.loads(CACHE_FILE.read_text())
        except Exception:
            self.cache = {}

    def _reload_shared(self):
        try:
            m = SHARED_NAMES.stat().st_mtime
        except OSError:
            return
        if m != self.shared_mtime:
            try:
                self.shared = json.loads(SHARED_NAMES.read_text())
                self.shared_mtime = m
            except Exception:
                pass

    def learn(self, pkt):
        dec = pkt.get("decoded") or {}
        user = dec.get("user")
        if dec.get("portnum") != "NODEINFO_APP" or not isinstance(user, dict):
            return
        nid = user.get("id") or pkt.get("fromId") or node_id(pkt.get("from"))
        entry = {"long": str(user.get("longName") or "").strip(), "short": str(user.get("shortName") or "").strip()}
        if not (entry["long"] or entry["short"]) or self.cache.get(nid) == entry:
            return
        self.cache[nid] = entry
        try:
            CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
            tmp = CACHE_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.cache, indent=1, ensure_ascii=False))
            tmp.replace(CACHE_FILE)
        except OSError as e:
            log("cache save failed:", e)

    def label(self, nid):
        self._reload_shared()
        c = self.cache.get(nid) or {}
        long_n = c.get("long") or str(self.shared.get(nid) or "").strip()
        short_n = c.get("short") or ""
        if long_n and short_n and short_n.lower() != long_n.lower():
            return f"{long_n} ({short_n})"
        if long_n:
            return long_n
        if short_n:
            return f"{short_n} [{nid}]"
        return nid


# ----------------------------- parsing -----------------------------
def payload_text(dec):
    t = dec.get("text")
    if isinstance(t, str):
        return t
    p = dec.get("payload")
    if isinstance(p, str) and p[:2] in ("b'", 'b"'):
        import ast
        try:
            return ast.literal_eval(p).decode("utf-8", errors="replace")
        except Exception:
            return p[2:-1]
    return str(p or "")


def parse_message(raw, names):
    """Return a dict for a displayable text message, or None."""
    try:
        env = json.loads(raw)
    except (ValueError, TypeError):
        return None
    if not isinstance(env, dict):
        return None
    if "data" in env and isinstance(env["data"], dict) and "packet" in env["data"]:
        env = env["data"]
    pkt = env.get("packet") if isinstance(env.get("packet"), dict) else env
    dec = pkt.get("decoded") or {}
    names.learn(pkt)
    if dec.get("portnum") != "TEXT_MESSAGE_APP":
        return None
    from_num = to_num(pkt.get("from") if pkt.get("from") is not None else pkt.get("fromId"))
    from_id = pkt.get("fromId") or node_id(from_num)
    if from_num == MY_NODE_NUM and not SHOW_OWN:
        return {"skip": "own node", "from_id": from_id}
    text = payload_text(dec).strip()
    if not text:
        return None
    dest = to_num(pkt.get("to") if pkt.get("to") is not None else pkt.get("toId"))
    ch = int(pkt.get("channel") or 0)
    if dest in (None, BROADCAST):
        where = CHANNEL_NAMES.get(ch) or f"Ch {ch}"
        dm = False
    elif dest == MY_NODE_NUM:
        where, dm = "Direct message", True
    else:
        where, dm = f"DM to {names.label(node_id(dest))}", True
    when = None
    if pkt.get("rxTime"):
        try:
            when = datetime.fromtimestamp(int(pkt["rxTime"]), timezone.utc)
        except (ValueError, OSError, OverflowError):
            when = None
    if when is None and env.get("ts"):
        try:
            when = datetime.fromisoformat(str(env["ts"]).replace("Z", "+00:00"))
        except ValueError:
            when = None
    if when is None or when.tzinfo is None:
        when = datetime.now(timezone.utc)
    local = when.astimezone()
    return {
        "key": (from_num, pkt.get("id")) if pkt.get("id") else None,
        "from_id": from_id,
        "sender": names.label(from_id),
        "where": where,
        "dm": dm,
        "text": text,
        "time": local.strftime("%-I:%M:%S %p"),
    }


# ----------------------------- screen wake -----------------------------
def wayland_env():
    env = dict(os.environ)
    env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    env.setdefault("WAYLAND_DISPLAY", "wayland-0")
    return env


def wake_screen():
    if not WAKE_SCREEN:
        return
    try:
        out = subprocess.run(["systemctl", "show", "-p", "MainPID", "--value", SCREEN_SERVICE],
                             capture_output=True, text=True, timeout=5).stdout.strip()
        pid = int(out) if out.isdigit() else 0
        if pid > 0:
            os.kill(pid, signal.SIGUSR1)
            return
    except Exception as e:  # noqa: BLE001
        log("wake via", SCREEN_SERVICE, "failed:", e)
    if shutil.which("wlopm"):
        subprocess.run(["wlopm", "--on", OUTPUT_NAME], env=wayland_env(), capture_output=True, timeout=5)
        log("screen-control not running; used wlopm --on", OUTPUT_NAME)


# ----------------------------- MQTT reader -----------------------------
def reader(on_msg, stop):
    names = Names()
    seen = collections.deque(maxlen=300)
    cmd = ["mosquitto_sub", "-h", MQTT_HOST, "-p", str(MQTT_PORT), "-k", "30",
           "-i", f"mesh-popup-{os.getpid()}"]
    for t in TOPICS:
        cmd += ["-t", t]
    while not stop.is_set():
        log("subscribing", ",".join(TOPICS), f"@ {MQTT_HOST}:{MQTT_PORT}")
        try:
            p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                 encoding="utf-8", errors="replace", bufsize=1)
        except OSError as e:
            log("mosquitto_sub failed to start:", e)
            time.sleep(5)
            continue
        for line in p.stdout:
            line = line.strip()
            if not line.startswith("{"):
                if line:
                    log("mosquitto_sub:", line[:200])
                continue
            try:
                m = parse_message(line, names)
            except Exception as e:  # noqa: BLE001
                log("parse error:", e)
                continue
            if not m:
                continue
            if m.get("skip"):
                log("skip text from", m["from_id"], "(", m["skip"], ")")
                continue
            if m["key"]:
                if m["key"] in seen:
                    continue
                seen.append(m["key"])
            log("TEXT", m["sender"], "|", m["where"], "|", m["text"][:120])
            wake_screen()
            on_msg(m)
        p.wait()
        if not stop.is_set():
            log("mosquitto_sub exited rc=", p.returncode, "- restarting in 3 s")
            time.sleep(3)


# ----------------------------- GUI -----------------------------
CSS = b"""
window.mesh-popup { background-color: transparent; }
.card { background-color: #0a0f1c; border: 3px solid #ffc83d; border-radius: 16px;
        padding: 12px 20px 10px 20px; }
.card.dm { border-color: #4fd1ff; }
.sender { color: #ffc83d; font-family: Piboto, "DejaVu Sans", sans-serif; font-weight: bold; font-size: 26px; }
.card.dm .sender { color: #4fd1ff; }
.meta { color: #c9d3e6; font-family: Piboto, "DejaVu Sans", sans-serif; font-size: 21px; }
.badge { color: #0a0f1c; background-color: #ffc83d; border-radius: 8px; padding: 0 8px;
         font-family: Piboto, "DejaVu Sans", sans-serif; font-weight: bold; font-size: 17px; }
.card.dm .badge { background-color: #4fd1ff; }
.msg { color: #ffffff; font-family: Piboto, "DejaVu Sans", sans-serif; }
.msg-l { font-size: 34px; }
.msg-m { font-size: 28px; }
.msg-s { font-size: 23px; }
.hint { color: #7d8aa5; font-family: Piboto, "DejaVu Sans", sans-serif; font-size: 15px; }
progressbar trough { min-height: 5px; background-color: #26324a; border: none; border-radius: 3px; }
progressbar progress { min-height: 5px; background-color: #ffc83d; border: none; border-radius: 3px; }
.card.dm progressbar progress { background-color: #4fd1ff; }
"""


def est_height(m, width=960):
    n = len(m["text"])
    size, cls = (34, "msg-l") if n <= 60 else (28, "msg-m") if n <= 120 else (23, "msg-s")
    chars_per_line = max(10, int((width - 50) / (size * 0.52)))
    lines = max(1, math.ceil(n / chars_per_line)) + m["text"].count("\n")
    return 40 + lines * int(size * 1.3) + 40 + 10, cls


def run_gui(demo=None):
    # wait for the compositor before GTK initialises (boot ordering)
    rt = os.environ.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    os.environ.setdefault("NO_AT_BRIDGE", "1")
    os.environ.setdefault("GDK_BACKEND", "wayland")
    waited = 0
    while True:
        wd = os.environ.get("WAYLAND_DISPLAY")
        if wd and os.path.exists(os.path.join(rt, wd)):
            break
        socks = sorted(p for p in glob.glob(os.path.join(rt, "wayland-*")) if re.search(r"wayland-\d+$", p))
        if socks:
            os.environ["WAYLAND_DISPLAY"] = os.path.basename(socks[0])
            break
        if waited % 30 == 0:
            log("waiting for Wayland socket in", rt)
        time.sleep(2)
        waited += 2

    import gi
    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    gi.require_version("GtkLayerShell", "0.1")
    from gi.repository import GLib, Gdk, Gtk, GtkLayerShell

    if not Gtk.init_check(sys.argv[:1])[0]:
        log("GTK init failed (no display?)")
        sys.exit(1)

    prov = Gtk.CssProvider()
    prov.load_from_data(CSS)
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), prov,
                                             Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    win = Gtk.Window(title="Mesh message")
    win.get_style_context().add_class("mesh-popup")
    win.set_decorated(False)
    win.set_accept_focus(False)
    vis = win.get_screen().get_rgba_visual()
    if vis is not None:
        win.set_visual(vis)
    win.set_app_paintable(True)
    if GtkLayerShell.is_supported():
        GtkLayerShell.init_for_window(win)
        GtkLayerShell.set_namespace(win, "mesh-popup")
        GtkLayerShell.set_layer(win, GtkLayerShell.Layer.OVERLAY)
        for edge in (GtkLayerShell.Edge.TOP, GtkLayerShell.Edge.LEFT, GtkLayerShell.Edge.RIGHT):
            GtkLayerShell.set_anchor(win, edge, True)
        GtkLayerShell.set_margin(win, GtkLayerShell.Edge.TOP, TOP_MARGIN)
        GtkLayerShell.set_margin(win, GtkLayerShell.Edge.LEFT, SIDE_MARGIN)
        GtkLayerShell.set_margin(win, GtkLayerShell.Edge.RIGHT, SIDE_MARGIN)
        GtkLayerShell.set_exclusive_zone(win, -1)
        GtkLayerShell.set_keyboard_mode(win, GtkLayerShell.KeyboardMode.NONE)
        log("layer-shell overlay ready")
    else:
        log("WARNING: compositor lacks wlr-layer-shell; falling back to keep-above window")
        win.set_keep_above(True)
        win.set_default_size(1024 - 2 * SIDE_MARGIN, 10)

    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
    win.add(box)
    queue = collections.deque()
    visible = []   # list of dicts {widget, m, born, bar, h}

    def relayout():
        if visible:
            win.resize(1, 1)   # shrink to the remaining cards
            if not win.get_visible():
                win.show_all()
        elif win.get_visible():
            win.hide()

    def remove(card, why):
        if card not in visible:
            return False
        visible.remove(card)
        box.remove(card["widget"])
        card["widget"].destroy()
        log("popup closed (%s) after %.1fs: %s" % (why, time.monotonic() - card["born"], card["m"]["sender"]))
        pump()
        relayout()
        return False

    def tick():
        now = time.monotonic()
        for c in list(visible):
            left = DURATION - (now - c["born"])
            if left <= 0:
                remove(c, "timeout")
            else:
                c["bar"].set_fraction(max(0.0, left / DURATION))
        return True

    def build(m):
        h, cls = est_height(m)
        ev = Gtk.EventBox()
        ev.set_visible_window(False)
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        sc = card.get_style_context()
        sc.add_class("card")
        if m["dm"]:
            sc.add_class("dm")
        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        badge = Gtk.Label(label="DM" if m["dm"] else "MESH")
        badge.get_style_context().add_class("badge")
        badge.set_valign(Gtk.Align.CENTER)
        sender = Gtk.Label(label=m["sender"], xalign=0)
        sender.get_style_context().add_class("sender")
        sender.set_ellipsize(3)  # PANGO_ELLIPSIZE_END
        sender.set_hexpand(True)
        meta = Gtk.Label(label=f"{m['where']}  ·  {m['time']}", xalign=1)
        meta.get_style_context().add_class("meta")
        top.pack_start(badge, False, False, 0)
        top.pack_start(sender, True, True, 0)
        top.pack_end(meta, False, False, 0)
        text = Gtk.Label(label=m["text"], xalign=0)
        text.set_line_wrap(True)
        text.set_line_wrap_mode(2)  # PANGO_WRAP_WORD_CHAR
        text.set_max_width_chars(1)
        text.set_hexpand(True)
        text.get_style_context().add_class("msg")
        text.get_style_context().add_class(cls)
        bar = Gtk.ProgressBar()
        bar.set_fraction(1.0)
        hint = Gtk.Label(label="tap to dismiss", xalign=1)
        hint.get_style_context().add_class("hint")
        card.pack_start(top, False, False, 0)
        card.pack_start(text, False, False, 2)
        card.pack_start(bar, False, False, 4)
        card.pack_start(hint, False, False, 0)
        ev.add(card)
        c = {"widget": ev, "m": m, "born": time.monotonic(), "bar": bar, "h": h}
        ev.connect("button-press-event", lambda *_: remove(c, "tapped"))
        ev.connect("touch-event", lambda w, e: remove(c, "tapped") if e.type == Gdk.EventType.TOUCH_BEGIN else False)
        ev.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.TOUCH_MASK)
        return c

    def pump():
        while queue and len(visible) < MAX_VISIBLE:
            h, _ = est_height(queue[0])
            if visible and sum(c["h"] for c in visible) + h > MAX_STACK_PX:
                break
            m = queue.popleft()
            c = build(m)
            visible.append(c)
            box.pack_start(c["widget"], False, False, 0)
            c["widget"].show_all()
            log("popup shown (%d visible, %d queued): %s | %s" % (len(visible), len(queue), m["sender"], m["text"][:60]))

    def add(m):
        queue.append(m)
        pump()
        relayout()
        return False

    GLib.timeout_add(200, tick)
    stop = threading.Event()

    def quit_(*_):
        stop.set()
        Gtk.main_quit()

    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, quit_)
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, quit_)

    if demo is not None:
        now = datetime.now().strftime("%-I:%M:%S %p")
        add({"key": None, "from_id": "!demo", "sender": "Demo sender (DEMO)", "where": "Ch 0",
             "dm": False, "text": demo, "time": now})
        GLib.timeout_add_seconds(int(DURATION) + 5, quit_)
    else:
        threading.Thread(target=reader, args=(lambda m: GLib.idle_add(add, m), stop),
                         name="mqtt", daemon=True).start()
    log(f"mesh-popup running: duration={DURATION:g}s max_visible={MAX_VISIBLE} own={MY_NODE_ID} "
        f"show_own={SHOW_OWN} wake={WAKE_SCREEN}")
    Gtk.main()
    log("stopped")


def main():
    ap = argparse.ArgumentParser(description="Meshtastic text popup for the ranch touchscreen")
    ap.add_argument("--demo", metavar="TEXT", help="show a local demo card (no MQTT)")
    ap.add_argument("--parse", metavar="FILE", help="parse JSON lines and print results (no GUI)")
    a = ap.parse_args()
    if a.parse:
        names = Names()
        with open(a.parse, encoding="utf-8") as f:
            for line in f:
                print(parse_message(line.strip(), names))
        return
    run_gui(a.demo)


if __name__ == "__main__":
    main()
