#!/usr/bin/env python3
"""Ranch wind gust alert -> IFTTT.

Polls the local weather app every POLL_SECS. Fires IFTTT event WIND_EVENT when:
  - a gust >= GUST_MPH is seen (repeat alerts at most every REPEAT_SECS,
    unless the gust beats the last alerted gust by BUMP_MPH or more)
  - the station has sent no fresh data for STALE_SECS (once), and again when it recovers
  value1 = title, value2 = details, value3 = time
State survives restarts in state/wind_alert.json.
"""
import json, os, time, urllib.request
from datetime import datetime, timezone
from pathlib import Path

KEY = os.environ["IFTTT_KEY"]
EVENT = os.environ.get("WIND_EVENT", "ranch_wind_alert")
API = os.environ.get("WX_API", "http://127.0.0.1:8080/api/current")
GUST = float(os.environ.get("GUST_MPH", "40"))
POLL = int(os.environ.get("POLL_SECS", "30"))
REPEAT = int(os.environ.get("REPEAT_SECS", "3600"))
BUMP = float(os.environ.get("BUMP_MPH", "10"))
STALE = int(os.environ.get("STALE_SECS", "1800"))
DIRS = ["N","NNE","NE","ENE","E","ESE","SE","SSE","S","SSW","SW","WSW","W","WNW","NW","NNW"]
STATE = Path(os.environ.get("WIND_STATE", "/opt/ranch-smart-home/var/mesh/wind_alert.json"))
STATE.parent.mkdir(parents=True, exist_ok=True)

def log(*a): print(time.strftime("%Y-%m-%d %H:%M:%S"), *a, flush=True)
def compass(d):
    try: return DIRS[int((float(d) % 360) / 22.5 + 0.5) % 16]
    except Exception: return "?"
def load():
    try: return json.loads(STATE.read_text())
    except Exception: return {"last_alert_t": 0, "last_alert_gust": 0, "stale_alerted": False, "peak_since_alert": 0}
def save(s): STATE.write_text(json.dumps(s))

def fire(title, body):
    url = f"https://maker.ifttt.com/trigger/{EVENT}/with/key/{KEY}"
    data = json.dumps({"value1": title, "value2": body, "value3": time.strftime("%-I:%M %p")}).encode()
    for i in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"}), timeout=15) as r:
                log("IFTTT", r.status, title, "|", body); return True
        except Exception as e:
            log("IFTTT error", e); time.sleep(10 * (i + 1))
    return False

s = load()
log(f"watching {API}: gust>={GUST} mph, repeat {REPEAT}s, stale {STALE}s")
last_ok = time.time()
while True:
    try:
        with urllib.request.urlopen(API, timeout=5) as r:
            d = json.load(r)
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(d["ts"])).total_seconds()
        if age > STALE:
            raise RuntimeError(f"data {int(age)}s old")
        last_ok = time.time()
        if s["stale_alerted"]:
            fire("Ranch weather back online", "Station data is fresh again.")
            s["stale_alerted"] = False; save(s)
        g = max(d.get("windgustmph") or 0, 0)
        if g >= GUST:
            now = time.time()
            if now - s["last_alert_t"] >= REPEAT or g >= s["last_alert_gust"] + BUMP:
                body = (f"Gust {g:.0f} mph from {compass(d.get('windgustdir', d.get('winddir')))}, "
                        f"sustained {d.get('windspdmph_avg2m', d.get('windspeedmph', 0)):.0f} mph, "
                        f"{d.get('tempf', 0):.0f}F, {(d.get('pressure_pa') or 0)/3386.389:.2f} inHg")
                if fire(f"Ranch wind gust {g:.0f} mph", body):
                    s.update(last_alert_t=now, last_alert_gust=g); save(s)
    except Exception as e:
        if time.time() - last_ok > STALE and not s["stale_alerted"]:
            fire("Ranch weather station offline", f"No fresh data for {int((time.time()-last_ok)//60)}+ min ({e}).")
            s["stale_alerted"] = True; save(s)
    time.sleep(POLL)
