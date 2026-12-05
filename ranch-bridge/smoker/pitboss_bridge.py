#!/usr/bin/env python3
"""Pit Boss -> MQTT/SQLite/IFTTT bridge. STRICTLY READ-ONLY.

Only ever calls the grill's read RPCs (PB.GetState, Sys.GetInfo, PB.GetFirmwareVersion)
via plain HTTP POST to /rpc. Never sends PB.SendMCUCommand or any setter.
State bytes are decoded with pytboss's control-board parser (no grill I/O).
"""
import json, os, sqlite3, time, urllib.request
from pathlib import Path
import paho.mqtt.client as mqtt
from pytboss import grills

BASE = Path.home() / "ranch-bridge" / "smoker"
def load_env(p):
    d = {}
    if p.exists():
        for line in p.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1); d[k.strip()] = v.strip().strip('"')
    return d
CFG = load_env(BASE / "config.env")
IFT = load_env(Path.home() / "ranch-bridge" / "mesh-tools" / "config.env")
def c(k, d): return CFG.get(k, os.environ.get(k, d))

HOST = c("GRILL_HOST", "SMOKER_IP")
MODEL = c("GRILL_MODEL", "PB1150PS2")
POLL = int(c("POLL_SECS", "10"))
MAX_BACKOFF = int(c("MAX_BACKOFF_SECS", "300"))
OFFLINE_AFTER = int(c("OFFLINE_AFTER_FAILS", "3"))
MQTT_HOST = c("MQTT_HOST", "127.0.0.1"); MQTT_PORT = int(c("MQTT_PORT", "1883"))
TOPIC = c("MQTT_TOPIC", "ranch/smoker")
DEV_F = int(c("DEVIATION_F", "25")); DEV_SECS = int(c("DEVIATION_SECS", "300"))
WARMUP_SECS = int(c("WARMUP_SECS", "1200"))
ALERT_COOLDOWN = int(c("ALERT_COOLDOWN_SECS", "1800"))
EVENT = c("IFTTT_EVENT", "smoker_alert")
KEY = c("IFTTT_KEY", IFT.get("IFTTT_KEY", ""))
ALERTS_ON = c("ALERTS_ENABLED", "1") == "1"
PROBE_TARGETS = {i: int(c(f"P{i}_TARGET", "0") or 0) for i in range(1, 5)}
DB = BASE / "history.db"; LATEST = BASE / "latest.json"; ASTATE = BASE / "alert_state.json"

def log(*a): print(time.strftime("%Y-%m-%d %H:%M:%S"), *a, flush=True)

READ_ONLY_METHODS = {"PB.GetState", "Sys.GetInfo", "PB.GetFirmwareVersion"}
def rpc(method):
    assert method in READ_ONLY_METHODS, "read-only bridge"
    req = urllib.request.Request(f"http://{HOST}/rpc", data=json.dumps({"id": 1, "method": method}).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=6) as r:
        j = json.loads(r.read())
    if "error" in j: raise RuntimeError(j["error"])
    return j["result"]

CB = grills.get_grill(MODEL).control_board
def read_state():
    raw = rpc("PB.GetState")
    st = CB.parse_status(raw["sc_11"]) or {}
    st.update(CB.parse_temperatures(raw["sc_12"]) or {})
    return st

def fire(title, body):
    log("ALERT", title, "|", body)
    if not (ALERTS_ON and KEY): return
    url = f"https://maker.ifttt.com/trigger/{EVENT}/with/key/{KEY}"
    data = json.dumps({"value1": title, "value2": body, "value3": time.strftime("%-I:%M %p")}).encode()
    for i in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"}), timeout=15) as r:
                log("IFTTT", r.status); return
        except Exception as e:
            log("IFTTT error", e); time.sleep(5 * (i + 1))

def db():
    con = sqlite3.connect(DB)
    con.execute("""CREATE TABLE IF NOT EXISTS readings(ts REAL PRIMARY KEY, on_ INTEGER, grill REAL, setp REAL,
        p1 REAL, p2 REAL, p3 REAL, p4 REAL, p1t REAL, fan INTEGER, hot INTEGER, motor INTEGER, err TEXT)""")
    con.execute("CREATE TABLE IF NOT EXISTS events(ts REAL, kind TEXT, msg TEXT)")
    return con

ERR_KEYS = {"err1": "Probe/sensor error 1", "err2": "Sensor error 2", "err3": "Sensor error 3",
            "highTempErr": "High temp error", "fanErr": "Fan error", "hotErr": "Igniter error",
            "motorErr": "Auger motor error", "noPellets": "Out of pellets", "erL": "ErL (flame-out/low temp)"}

class Alerts:
    def __init__(self):
        try: self.s = json.loads(ASTATE.read_text())
        except Exception: self.s = {}
        self.dev_since = None
    def save(self): ASTATE.write_text(json.dumps(self.s))
    def once(self, key, title, body, con, cooldown=ALERT_COOLDOWN):
        last = self.s.get(key, 0)
        if time.time() - last < cooldown: return
        self.s[key] = time.time(); self.save()
        con.execute("INSERT INTO events VALUES(?,?,?)", (time.time(), key, f"{title}: {body}")); con.commit()
        fire(title, body)
    def clear(self, key):
        if self.s.pop(key, None) is not None: self.save()
    def check(self, st, con):
        on = bool(st.get("moduleIsOn"))
        if on: self.s.setdefault("on_since", time.time()); self.s["cooking"] = True
        else: self.s.pop("on_since", None); self.s["cooking"] = False
        # probe targets: config override, else grill-reported p1Target if plausible
        for i in range(1, 5):
            t = PROBE_TARGETS[i] or (st.get("p1Target") if i == 1 and (st.get("p1Target") or 0) >= 100 else 0)
            v = st.get(f"p{i}Temp")
            k = f"probe{i}"
            if t and v is not None and v > 0:
                if v >= t: self.once(k, f"Smoker probe {i} done", f"Probe {i} is {v}°F (target {t}°F). Grill {st.get('grillTemp')}°F.", con, cooldown=10**9)
                elif v < t - 10: self.clear(k)
        # deviation
        g, sp = st.get("grillTemp"), st.get("grillSetTemp")
        warm = on and time.time() - self.s.get("on_since", time.time()) > WARMUP_SECS
        if warm and g and sp and sp > 0 and abs(g - sp) > DEV_F:
            self.dev_since = self.dev_since or time.time()
            if time.time() - self.dev_since >= DEV_SECS:
                self.once("deviation", "Smoker temp off target", f"Grill {g}°F vs set {sp}°F for {int((time.time()-self.dev_since)/60)}+ min.", con)
        else:
            self.dev_since = None
            if g and sp and abs(g - sp) <= DEV_F / 2: self.clear("deviation")
        # errors
        for ek, label in ERR_KEYS.items():
            if st.get(ek) and on: self.once("err_" + ek, f"Smoker: {label}", f"Grill {g}°F, set {sp}°F.", con)
            elif not st.get(ek): self.clear("err_" + ek)
    def offline(self, con):
        if self.s.get("cooking"):
            self.once("offline", "Smoker went offline", f"Lost contact with the grill at {HOST} mid-cook.", con)
    def online(self): self.clear("offline")

def main():
    BASE.mkdir(parents=True, exist_ok=True)
    con = db(); al = Alerts()
    m = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="pitboss-bridge")
    m.will_set(f"{TOPIC}/status", "offline", retain=True)
    m.connect_async(MQTT_HOST, MQTT_PORT); m.loop_start()
    info = {}
    fails, delay, online = 0, POLL, None
    log(f"pitboss-bridge read-only: host={HOST} model={MODEL} poll={POLL}s")
    while True:
        try:
            if not info:
                info = rpc("Sys.GetInfo"); info["mcu_fw"] = rpc("PB.GetFirmwareVersion").get("firmwareVersion")
            st = read_state()
            ts = time.time()
            payload = {"ts": ts, "time": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "online": True, "host": HOST,
                       "model": MODEL, "grill_id": info.get("id"), "fw": info.get("fw_version"),
                       "mcu_fw": info.get("mcu_fw"), "probe_targets": {f"p{i}": PROBE_TARGETS[i] or None for i in range(1, 5)},
                       "state": st}
            m.publish(f"{TOPIC}/state", json.dumps(payload), retain=True)
            if online is not True: m.publish(f"{TOPIC}/status", "online", retain=True); log("grill online"); al.online()
            online, fails, delay = True, 0, POLL
            LATEST.write_text(json.dumps(payload))
            errs = ",".join(k for k in ERR_KEYS if st.get(k))
            con.execute("INSERT OR REPLACE INTO readings VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (ts, int(bool(st.get("moduleIsOn"))), st.get("grillTemp"), st.get("grillSetTemp"), st.get("p1Temp"),
                 st.get("p2Temp"), st.get("p3Temp"), st.get("p4Temp"), st.get("p1Target"), int(bool(st.get("fanState"))),
                 int(bool(st.get("hotState"))), int(bool(st.get("motorState"))), errs))
            con.commit()
            al.check(st, con)
        except Exception as e:
            fails += 1
            if fails == 1 or fails == OFFLINE_AFTER: log("poll failed", fails, type(e).__name__, e)
            if fails >= OFFLINE_AFTER and online is not False:
                online = False; info = {}
                m.publish(f"{TOPIC}/status", "offline", retain=True)
                try:
                    p = json.loads(LATEST.read_text()); p["online"] = False; LATEST.write_text(json.dumps(p))
                except Exception: pass
                log("grill offline; backing off"); al.offline(con)
            if fails >= OFFLINE_AFTER: delay = min(MAX_BACKOFF, max(POLL, delay * 2))
        time.sleep(delay)

if __name__ == "__main__":
    main()
