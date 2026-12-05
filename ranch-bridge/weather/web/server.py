#!/usr/bin/env python3
"""Ranch weather dashboard: current + extremes + history charts."""
from __future__ import annotations

import argparse
import json
import sqlite3
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import sys as _sys
_sys.path.insert(0, str(Path.home() / "ranch-bridge" / "smoker"))
try:
    import smoker_web
except Exception:
    smoker_web = None
import threading

# web service runs under system python (no paho); borrow paho from the bridge venv if needed
try:
    import paho.mqtt  # noqa: F401
except Exception:  # noqa: BLE001
    import glob as _glob
    for _sp in _glob.glob(str(Path.home() / ".venvs" / "weather" / "lib" / "python3*" / "site-packages")):
        _sys.path.append(_sp)

# ---- indoor/remote temp sensors (ESP8266 -> MQTT ranch/sensors/<name>, retained JSON)
SENSOR_NAMES = ("rv", "shop", "squabble")
SENSOR_STALE_S = 300
SENSORS: dict = {}          # name -> {"data": {...}, "rx": unix_ts, "status": "online"/"offline"}
_SENSORS_LOCK = threading.Lock()


def start_sensor_listener(host: str = "127.0.0.1", port: int = 1883) -> None:
    """Background MQTT subscriber; never raises. Requires paho-mqtt (already used by weather_ingest)."""
    try:
        import paho.mqtt.client as mqtt
    except Exception as e:  # noqa: BLE001
        print(f"sensors: paho-mqtt unavailable ({e}); /api/sensors will show no data", flush=True)
        return

    def on_connect(c, *_a, **_k):
        c.subscribe("ranch/sensors/#", qos=0)

    def on_message(_c, _u, msg):
        parts = msg.topic.split("/")
        if len(parts) < 3 or parts[2] not in SENSOR_NAMES:
            return
        name = parts[2]
        with _SENSORS_LOCK:
            e = SENSORS.setdefault(name, {})
            if len(parts) == 4 and parts[3] == "status":
                e["status"] = msg.payload.decode("utf-8", "replace")
                return
            if len(parts) != 3:            # ignore sub-topics such as <name>/cal/set, <name>/led
                return
            try:
                d = json.loads(msg.payload.decode("utf-8"))
                if not isinstance(d, dict):
                    return
                e["data"] = d
                # retained messages arrive at connect: trust 'uptime' age only if fresh; mark rx=now
                e["rx"] = time.time()
                e["retained"] = bool(msg.retain)
            except Exception:  # noqa: BLE001
                pass

    try:
        try:
            c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="ranch-weather-web-sensors")
        except AttributeError:
            c = mqtt.Client(client_id="ranch-weather-web-sensors")
        c.on_connect = on_connect
        c.on_message = on_message
        c.reconnect_delay_set(2, 60)
        c.connect_async(host, port, keepalive=60)
        c.loop_start()
    except Exception as e:  # noqa: BLE001
        print(f"sensors: mqtt start failed: {e}", flush=True)


def sensors_payload() -> dict:
    now = time.time()
    out = {}
    with _SENSORS_LOCK:
        for n in SENSOR_NAMES:
            e = SENSORS.get(n, {})
            d = e.get("data") or {}
            rx = e.get("rx")
            # a retained msg replayed on (re)connect is not proof of freshness: treat as stale until a live one arrives
            fresh = rx is not None and not e.get("retained") and (now - rx) <= SENSOR_STALE_S
            out[n] = {
                "temp_f": d.get("temp_f"), "temp_c": d.get("temp_c"), "humidity": d.get("humidity"),
                "pressure_hpa": d.get("pressure_hpa"), "pressure_inhg": d.get("pressure_inhg"),
                "rssi": d.get("rssi"), "uptime": d.get("uptime"), "error": d.get("error"),
                "age_s": None if rx is None else round(now - rx), "stale": not fresh,
                "status": e.get("status"),
            }
    return {"ok": True, "stale_after_s": SENSOR_STALE_S, "sensors": out}


# ---- Backup outdoor thermometer (ESP8266 + DS18B20 at BACKUP_THERMO_IP). DISPLAY-ONLY fallback for the web page
# while the main station is stale. Exposed only via /api/backup; never written to /api/current, logs, DB, MQTT,
# alerts, mesh or IFTTT (the backup itself reads /api/current as its "main" reference).
BACKUP_URL = "http://BACKUP_THERMO_IP/json"
BACKUP_POLL_S = 30        # at most one fetch per 30 s (cached between page refreshes)
BACKUP_TIMEOUT_S = 4
BACKUP_MAX_AGE_S = 120    # last good reading older than this is not shown
BACKUP_MAIN_STALE_S = 180 # same LINK DOWN rule as the touchscreen HMI
BACKUP_VALID_F = (-40.0, 140.0)
# Software calibration for the backup DS18B20 only. Corrected tempf = raw + offset.
# -7.2°F, matched to the NWS station 24.8°F on Nov 25, 2026. Does not affect the BeagleBone/main station.
BACKUP_TEMP_OFFSET_F = -7.2
_BK = {"tempf": None, "tempf_raw": None, "ok_at": 0.0, "rssi": None, "error": None, "fetched_at": 0.0}
_BK_LOCK = threading.Lock()


def _backup_fetch() -> None:
    import urllib.request
    try:
        with urllib.request.urlopen(BACKUP_URL, timeout=BACKUP_TIMEOUT_S) as r:
            d = json.loads(r.read().decode())
        t = d.get("local_tempf")
        if not isinstance(t, (int, float)):
            t = d.get("local_tempf_smooth")
        status = str(d.get("status", "")).upper()
        if "FAULT" in status or "FAULT" in str(d.get("mode", "")).upper():
            raise ValueError(status or "SENSOR_FAULT")
        if d.get("ds18b20_found") is False:
            raise ValueError("probe not found")
        if not isinstance(t, (int, float)) or not (BACKUP_VALID_F[0] <= t <= BACKUP_VALID_F[1]):
            raise ValueError("no valid temperature")
        raw = round(float(t), 1)
        _BK.update(tempf=round(raw + BACKUP_TEMP_OFFSET_F, 1), tempf_raw=raw,
                   ok_at=time.time(), rssi=d.get("wifi_rssi"), error=None)
    except Exception as e:  # noqa: BLE001
        _BK.update(tempf=None, tempf_raw=None, ok_at=0.0, error=(str(e)[:80] or "unreachable"))


def backup_payload(json_path: Path) -> dict:
    """Main-station staleness + backup reading. Always polls (cached) so the comparator tile can show live data."""
    from datetime import datetime, timezone
    main_age = None
    try:
        ts = json.loads(json_path.read_text(encoding="utf-8")).get("ts")
        t = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        t = t if t.tzinfo else t.replace(tzinfo=timezone.utc)
        main_age = max(0.0, (datetime.now(timezone.utc) - t).total_seconds())
    except Exception:  # noqa: BLE001
        pass
    main_stale = main_age is None or main_age >= BACKUP_MAIN_STALE_S
    out = {"ok": True, "source": "backup-ds18b20", "url": BACKUP_URL, "main_stale": main_stale,
           "main_age_s": None if main_age is None else round(main_age), "main_stale_after_s": BACKUP_MAIN_STALE_S,
           "active": False, "tempf": None, "tempf_raw": None, "temp_offset_f": BACKUP_TEMP_OFFSET_F,
           "age_s": None, "wifi_rssi": None, "error": None,
           "online": False}
    with _BK_LOCK:
        if time.time() - _BK["fetched_at"] >= BACKUP_POLL_S:
            _BK["fetched_at"] = time.time()
            _backup_fetch()
        bk = dict(_BK)
    age = time.time() - bk["ok_at"] if bk["tempf"] is not None else None
    if age is not None and age <= BACKUP_MAX_AGE_S:
        out.update(tempf=bk["tempf"], tempf_raw=bk.get("tempf_raw"),
                   temp_offset_f=BACKUP_TEMP_OFFSET_F, age_s=round(age), wifi_rssi=bk["rssi"], online=True)
        if main_stale:
            out["active"] = True
    else:
        out["error"] = bk["error"] or "no recent reading"
    return out


SELECTED_JSON = Path.home() / "weather" / "temp_selected.json"
SELECTED_MAX_AGE_S = 600  # ignore a selector file older than 10 min (service writes every 30 s)


def temp_selected_payload() -> dict:
    """Headline pick written by ranch-temp-selector.service. Display-only; /api/current is unchanged."""
    try:
        obj = json.loads(SELECTED_JSON.read_text(encoding="utf-8"))
        if not isinstance(obj, dict):
            return {"ok": False, "error": "invalid temp_selected.json"}
        written = obj.get("written_at")
        if isinstance(written, (int, float)):
            obj["file_age_s"] = round(max(0.0, time.time() - float(written)))
            if obj["file_age_s"] > SELECTED_MAX_AGE_S:
                obj["ok"] = False
                obj["error"] = "temp_selected.json stale"
        obj.setdefault("ok", True)
        return obj
    except FileNotFoundError:
        return {"ok": False, "error": "no selection yet"}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e)[:200]}




def sources_payload() -> dict:
    """BeagleBone vs D1 weather relay, written by weather_ingest.py."""
    path = Path.home() / "weather" / "sources.json"
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(obj, dict):
            return {"ok": False, "error": "invalid sources.json"}
        obj["ok"] = True
        return obj
    except FileNotFoundError:
        return {"ok": False, "error": "no sources.json yet", "selected": None}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e), "selected": None}


import forecast_astro  # same directory: 5-day forecast (Open-Meteo/NWS, cached) + local sun/moon math

FORECAST = forecast_astro.ForecastCache()

# ---- NOAA/NWS active alerts for the ranch point (background, 60 s)
import os as _os
ALERTS_URL = "https://api.weather.gov/alerts/active?point=%s,%s" % (_os.environ.get("RANCH_LAT", "35.0"), _os.environ.get("RANCH_LON", "-97.0"))   # EXAMPLE defaults
ALERTS_UA = "RanchWeatherHMI/1.0 (you@example.com)"
ALERTS: dict = {"ok": False, "alerts": [], "fetched_at": None, "error": "not fetched yet"}
_ALERTS_LOCK = threading.Lock()


def _parse_alerts(d: dict) -> list:
    out = []
    for f in d.get("features", []) or []:
        p = f.get("properties") or {}
        if p.get("status", "Actual") != "Actual":
            continue
        out.append({k: p.get(k) for k in ("id", "event", "headline", "severity", "urgency", "certainty",
                                           "effective", "onset", "expires", "ends", "senderName",
                                           "areaDesc", "description", "instruction")})
    rank = {"Extreme": 0, "Severe": 1, "Moderate": 2, "Minor": 3}
    out.sort(key=lambda a: rank.get(a.get("severity"), 4))
    return out


def _alerts_loop(interval: int = 60) -> None:
    import urllib.request
    while True:
        try:
            req = urllib.request.Request(ALERTS_URL, headers={"User-Agent": ALERTS_UA,
                                                             "Accept": "application/geo+json"})
            with urllib.request.urlopen(req, timeout=15) as r:
                al = _parse_alerts(json.loads(r.read().decode("utf-8")))
            with _ALERTS_LOCK:
                ALERTS.update(ok=True, alerts=al, fetched_at=time.time(), error=None, level=alert_level(al))
            publish_level(al)
        except Exception as e:  # noqa: BLE001  keep last good list, flag error
            with _ALERTS_LOCK:
                ALERTS.update(error=str(e)[:200])
        time.sleep(interval)


MQTT_HOST_PUB = "127.0.0.1"
_last_level = None


def alert_level(alerts: list) -> str:
    ev = " ".join((a.get("event") or "") for a in alerts).lower()
    return "warning" if "warning" in ev else "watch" if "watch" in ev else "clear"


def mqtt_pub(topic: str, payload: str, retain: bool) -> bool:
    try:
        import paho.mqtt.publish as publish
        publish.single(topic, payload, hostname=MQTT_HOST_PUB, retain=retain, qos=1)
        return True
    except Exception as e:  # noqa: BLE001
        print(f"alerts: mqtt publish {topic} failed: {e}", flush=True)
        return False


def publish_level(alerts: list) -> None:
    """Retained ranch/alerts/level for the ESP LEDs; re-published every cycle so it self-heals after broker restarts."""
    global _last_level
    lv = alert_level(alerts)
    if mqtt_pub("ranch/alerts/level", lv, True) and lv != _last_level:
        print(f"alerts: level -> {lv}", flush=True)
        _last_level = lv


ALERT_TEST_HTML = """<!doctype html><meta name=viewport content="width=device-width,initial-scale=1">
<title>LED alert test</title><style>body{font-family:sans-serif;background:#0a0f1c;color:#e8ecf4;padding:20px}
button{font-size:20px;padding:14px 22px;margin:6px;border-radius:10px;border:0;color:#fff;cursor:pointer}
input{font-size:18px;width:70px}</style><h2>Shop LED alert test</h2>
<p>Overrides the real NOAA level on the LEDs for <input id=s type=number value=60 min=1 max=3600> s, then reverts.</p>
<button style=background:#dc2626 onclick="t('warning')">Warning</button>
<button style=background:#ca8a04 onclick="t('watch')">Watch</button>
<button style=background:#16a34a onclick="t('clear')">Clear</button>
<button style=background:#475569 onclick="t('off')">Off</button>
<pre id=o></pre><script>async function t(l){const r=await fetch('/api/alerts/test?level='+l+'&seconds='+
document.getElementById('s').value,{method:'POST'});document.getElementById('o').textContent=await r.text();}</script>"""


def start_alerts() -> None:
    threading.Thread(target=_alerts_loop, daemon=True, name="nws-alerts").start()

HISTORY_SENSORS = [
    "winddir",
    "windspeedmph",
    "windgustmph",
    "windspdmph_avg2m",
    "humidity",
    "tempf",
    "rainin",
    "dailyrainin",
    "pressure_pa",
    "batt_lvl",
    "light_lvl",
]

# Sensors shown in extremes / charts
EXTREME_SENSORS = [
    "tempf",
    "humidity",
    "pressure_pa",
    "windspeedmph",
    "windgustmph",
    "rainin",
    "dailyrainin",
]

RANGE_SECONDS = {
    "day": 24 * 3600,
    "week": 7 * 24 * 3600,
    "month": 30 * 24 * 3600,
}

INDEX_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>Ranch Weather</title>
<style>
:root {
  /* Ranch Project Dashboard theme (Nov 8, 2026): dark olive / brass. Default for new pages; Walmart is the light exception. */
  color-scheme: dark;
  --bg: #10120e;
  --bg-2: #191c14;
  --bg-3: #22261b;
  --ink: #f4f0e6;
  --muted: #cfc6b6;
  --brass: #e4c79a;
  --brass-line: rgba(228, 199, 154, 0.45);
  --green: #d7f0a8;
  --green-ink: #10200a;
  --moss: #8eae62;
  --danger: #f0b5a6;
  --example: #f2d48a;
  --shadow: 0 16px 40px rgba(0, 0, 0, 0.28);
  --card: #191c14;
  --text: #f4f0e6;
  --accent: #d7f0a8;
  --warn: #f2d48a;
  --border: rgba(228, 199, 154, 0.45);
  --line: #8eae62;
  --line2: #e4c79a;
}
* { box-sizing: border-box; }
body {
  margin: 0; font-family: "Segoe UI", Candara, "Trebuchet MS", sans-serif;
  background-color: var(--bg);
  background-image: radial-gradient(rgba(228, 199, 154, 0.14) 1px, transparent 1px),
    linear-gradient(180deg, rgba(142, 174, 98, 0.05), transparent 28%);
  background-size: 18px 18px, 100% 100%;
  color: var(--text); min-height: 100vh;
}
header {
  padding: 1.25rem 1.5rem 0.85rem; display: flex; justify-content: space-between;
  align-items: baseline; gap: 1rem; flex-wrap: wrap;
  border-bottom: 1px solid var(--brass-line);
}
h1 { margin: 0; font-size: 1.4rem; font-weight: 620; letter-spacing: 0.12em; text-transform: uppercase; color: var(--ink); }
h2 { margin: 1.25rem 0 0.6rem; font-size: 1.05rem; font-weight: 600; color: var(--brass);
  text-transform: uppercase; letter-spacing: 0.08em; max-width: 980px; padding: 0 1.5rem; }
.sub { color: var(--muted); font-size: 0.9rem; letter-spacing: 0.06em; }
header a { color: var(--brass); }
main.cards {
  padding: 0.75rem 1.5rem 0.5rem;
  display: grid; gap: 0.9rem;
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  max-width: 980px;
}
.card {
  background: rgba(25, 28, 20, 0.94);
  border: 1px solid var(--brass-line); border-radius: 2px;
  padding: 1rem 1.1rem; box-shadow: var(--shadow);
}
.card .label { color: var(--muted); font-size: 0.78rem; text-transform: uppercase; letter-spacing: 0.06em; }
.card .value { font-size: 1.85rem; font-weight: 650; margin-top: 0.25rem; line-height: 1.1; }
.card .unit { font-size: 0.95rem; color: var(--muted); font-weight: 500; }
.stale { color: var(--danger); }
.bk-tag { display: inline-block; margin-left: .4rem; padding: 0 .45rem; border: 1px solid var(--example); border-radius: 2px;
  color: #241c10; background: var(--example); font-size: .68rem; font-weight: 700; letter-spacing: .05em; text-transform: uppercase; }
.bk-note { color: var(--example); font-size: .75rem; margin-top: .3rem; }
.sel-note { color: var(--brass); font-size: .75rem; margin-top: .3rem; }
.ok { color: var(--green); }
footer { padding: 0 1.5rem 1.5rem; color: var(--muted); font-size: 0.8rem; max-width: 980px; }
.section { max-width: 980px; padding: 0 1.5rem 0.5rem; }
.toolbar { display: flex; flex-wrap: wrap; gap: 0.5rem; align-items: center; margin-bottom: 0.75rem; }
.btn {
  appearance: none; border: 1px solid var(--brass-line); background: transparent;
  color: var(--ink); border-radius: 2px; padding: 0.35rem 0.9rem;
  font-size: 0.85rem; cursor: pointer;
}
.btn.active { background: var(--green); border-color: var(--green); color: var(--green-ink); font-weight: 650; }
.extremes {
  display: grid; gap: 0.75rem;
  grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
}
.ext-card .pair { display: flex; justify-content: space-between; gap: 0.5rem; margin-top: 0.45rem; font-size: 0.92rem; }
.ext-card .pair span { color: var(--muted); }
.ext-card .pair strong { font-weight: 600; }
.charts {
  display: grid; gap: 0.9rem;
  grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
}
.chart-card { padding-bottom: 0.75rem; }
.chart-card svg { width: 100%; height: 120px; display: block; margin-top: 0.4rem; }
.chart-card .meta { color: var(--muted); font-size: 0.75rem; margin-top: 0.25rem; }
.axis { fill: none; stroke: var(--border); stroke-width: 1; }
.spark { fill: none; stroke: var(--line); stroke-width: 2; stroke-linejoin: round; stroke-linecap: round; }
.fc-wrap { display: grid; gap: 0.9rem; grid-template-columns: minmax(0, 3fr) minmax(220px, 1.25fr); }
@media (max-width: 760px) { .fc-wrap { grid-template-columns: 1fr; } }
.fc-days { display: grid; gap: 0.6rem; grid-template-columns: repeat(5, minmax(0, 1fr)); }
.fc-day { text-align: center; padding: 0.75rem 0.4rem; }
.fc-day .dow { font-weight: 650; }
.fc-day .date { color: var(--muted); font-size: 0.75rem; }
.fc-day .ico { font-size: 1.9rem; line-height: 1.2; margin: 0.25rem 0; }
.fc-day .hl { font-size: 1.15rem; font-weight: 650; }
.fc-day .hl .lo { color: var(--line2); font-weight: 500; }
.fc-day .cond { color: var(--muted); font-size: 0.78rem; min-height: 1.1em; }
.fc-day .pop { color: var(--line2); font-size: 0.78rem; margin-top: 0.15rem; }
.fc-day .wind { color: var(--muted); font-size: 0.72rem; }
.astro .row { display: flex; justify-content: space-between; gap: 0.5rem; margin-top: 0.4rem; font-size: 0.95rem; }
.astro .row span { color: var(--muted); }
.astro .moon { display: flex; align-items: center; gap: 0.75rem; margin-top: 0.6rem; }
.astro .moon svg { width: 46px; height: 46px; flex: none; }
.fc-note { color: var(--muted); font-size: 0.75rem; margin-top: 0.4rem; }
.spark-area { fill: color-mix(in srgb, var(--line) 18%, transparent); stroke: none; }
.sensors { display: grid; gap: 0.9rem; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); }
.sensor .value .hum { font-size: 1.1rem; color: var(--line2); font-weight: 600; margin-left: 0.4rem; }
.sensor .meta { color: var(--muted); font-size: 0.75rem; margin-top: 0.35rem; }
.alert-banner { max-width: 980px; margin: 0.75rem 1.5rem 0; padding: 0.75rem 1rem; border-radius: 14px;
  border: 1px solid var(--warn); background: color-mix(in srgb, var(--warn) 16%, var(--card)); }
.alert-banner.warning { border-color: #d45a4a; background: color-mix(in srgb, #d45a4a 20%, var(--card)); }
.alert-banner .ab-head { display: flex; justify-content: space-between; align-items: center; gap: 0.5rem; }
.alert-banner .ab-title { font-weight: 650; }
.alert-banner .ab-btns { display: flex; gap: 0.4rem; flex: none; }
.alert-banner .ab-btns .btn { padding: 0.2rem 0.7rem; font-size: 0.8rem; }
.alert-banner .ab-item { margin-top: 0.5rem; font-size: 0.9rem; }
.alert-banner .ab-item .when { color: var(--muted); font-size: 0.78rem; }
.alert-banner.min .ab-body { display: none; }
.alert-pill { margin: 0.75rem 1.5rem 0; }

.sources { display: grid; gap: 0.9rem; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); }
.src-table { width: 100%; font-size: 0.85rem; border-collapse: collapse; margin-top: 0.4rem; }
.src-table td { padding: 0.12rem 0.25rem; }
.src-table td:last-child { text-align: right; font-variant-numeric: tabular-nums; }
.comparator-row { margin-top: 0.9rem; grid-template-columns: repeat(auto-fit, minmax(200px, 280px)); }

</style>
</head>
<body>
<header>
  <div>
    <h1>Ranch Weather</h1>
    <div class="sub">SparkFun station · ranch-bridge · <a href="/smoker" style="color:var(--accent)">Smoker →</a></div>
  </div>
  <div class="sub" id="updated">Waiting for data…</div>
</header>
<div id="alert-box"></div>
<main class="cards" id="grid">
  <div class="card" id="tempcard"><div class="label" id="templabel">Temperature</div><div class="value" id="tempf">—</div><div class="bk-note" id="bknote" hidden></div></div>
  <div class="card"><div class="label">Humidity</div><div class="value" id="humidity">—</div></div>
  <div class="card"><div class="label">Pressure</div><div class="value" id="pressure">—</div></div>
  <div class="card"><div class="label">Wind</div><div class="value" id="wind">—</div></div>
  <div class="card"><div class="label">Gust</div><div class="value" id="gust">—</div></div>
  <div class="card"><div class="label">Direction</div><div class="value" id="winddir">—</div></div>
  <div class="card"><div class="label">Rain (rate)</div><div class="value" id="rainin">—</div></div>
  <div class="card"><div class="label">Rain (today)</div><div class="value" id="dailyrain">—</div></div>
  <div class="card"><div class="label">Battery</div><div class="value" id="batt">—</div></div>
  <div class="card"><div class="label">Light</div><div class="value" id="light">—</div></div>
  <div class="card"><div class="label">UV index</div><div class="value" id="uv">—</div></div>
</main>

<h2>Station Sources</h2>
<div class="section">
  <div class="sub" id="source-selected">Selected: —</div>
  <div class="sources" id="sources"></div>
  <div class="sensors comparator-row" id="comparator">
    <div class="card sensor"><div class="label">Temperature Comparator</div><div class="value">--</div></div>
  </div>
</div>

<h2>Ranch Sensors</h2>
<div class="section"><div class="sensors" id="sensors">
  <div class="card sensor"><div class="label">RV</div><div class="value">--</div></div>
  <div class="card sensor"><div class="label">Shop</div><div class="value">--</div></div>
  <div class="card sensor"><div class="label">Squabble Box</div><div class="value">--</div></div>
</div></div>

<h2>5-Day Forecast</h2>
<div class="section">
  <div class="fc-wrap">
    <div>
      <div class="fc-days" id="fc-days"><div class="card fc-day"><div class="cond">Loading forecast…</div></div></div>
      <div class="fc-note" id="fc-note"></div>
    </div>
    <div class="card astro" id="astro"><div class="label">Sun &amp; Moon</div><div class="row"><span>Loading…</span></div></div>
  </div>
</div>

<h2>Extremes</h2>
<div class="section">
  <div class="toolbar" id="ext-range">
    <button class="btn active" data-range="day">Today</button>
    <button class="btn" data-range="week">7 days</button>
    <button class="btn" data-range="month">30 days</button>
    <button class="btn" data-range="all">All time</button>
  </div>
  <div class="extremes" id="extremes"></div>
</div>

<h2>Trends</h2>
<div class="section">
  <div class="toolbar" id="chart-range">
    <button class="btn active" data-range="day">Day</button>
    <button class="btn" data-range="week">Week</button>
    <button class="btn" data-range="month">Month</button>
  </div>
  <div class="charts" id="charts"></div>
</div>

<footer>Auto-refresh ~15s · times in America/Chicago · MQTT topic ranch/weather/current · history in ~/weather/history.db</footer>
<script>
const TZ = 'America/Chicago';
const PA_TO_INHG = 3386.389;
const dirs = ['N','NNE','NE','ENE','E','ESE','SE','SSE','S','SSW','SW','WSW','W','WNW','NW','NNW'];
let extRange = 'day';
let chartRange = 'day';
let extremesCache = null;
let historyCache = {};

const EXT_META = [
  { key: 'tempf', label: 'Temperature', unit: '°F', digits: 1 },
  { key: 'humidity', label: 'Humidity', unit: '%', digits: 0 },
  { key: 'pressure_inhg', label: 'Pressure', unit: 'inHg', digits: 2 },
  { key: 'windspeedmph', label: 'Wind', unit: 'mph', digits: 1 },
  { key: 'windgustmph', label: 'Gust', unit: 'mph', digits: 1 },
  { key: 'rainin', label: 'Rain rate', unit: 'in', digits: 2 },
  { key: 'dailyrainin', label: 'Rain today', unit: 'in', digits: 2 },
];

const CHART_META = [
  { key: 'tempf', label: 'Temperature', unit: '°F', digits: 1 },
  { key: 'humidity', label: 'Humidity', unit: '%', digits: 0 },
  { key: 'pressure_inhg', label: 'Pressure', unit: 'inHg', digits: 2 },
  { key: 'windspeedmph', label: 'Wind', unit: 'mph', digits: 1 },
  { key: 'windgustmph', label: 'Gust', unit: 'mph', digits: 1 },
];

function degToCompass(d) {
  if (d == null || Number.isNaN(+d)) return '—';
  const i = Math.round(((+d % 360) / 22.5)) % 16;
  return dirs[i] + ' (' + Math.round(+d) + '°)';
}
function fmt(n, digits=1) {
  if (n == null || n === '' || Number.isNaN(+n)) return '—';
  return (+n).toFixed(digits);
}
function set(id, html) { const el = document.getElementById(id); if (el) el.innerHTML = html; }
function fmtTs(ts) {
  if (ts == null) return '';
  const dt = new Date(typeof ts === 'number' ? ts * 1000 : ts);
  if (Number.isNaN(dt.getTime())) return '';
  return dt.toLocaleString('en-US', { timeZone: TZ, month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });
}

function bindRange(id, get, setFn, onChange) {
  document.getElementById(id).addEventListener('click', (ev) => {
    const btn = ev.target.closest('button[data-range]');
    if (!btn) return;
    setFn(btn.dataset.range);
    document.querySelectorAll('#' + id + ' .btn').forEach(b => b.classList.toggle('active', b === btn));
    onChange();
  });
}


async function refreshSources() {
  const box = document.getElementById('sources');
  const sel = document.getElementById('source-selected');
  const cmp = document.getElementById('comparator');
  if (!box || !sel) return;
  let s = null, bak = {};
  try {
    const [rs, rb] = await Promise.all([
      fetch('/api/sources?_=' + Date.now(), { cache: 'no-store' }),
      fetch('/api/backup?_=' + Date.now(), { cache: 'no-store' }),
    ]);
    if (rs.ok) s = await rs.json();
    if (rb.ok) bak = await rb.json();
  } catch (e) {}
  if (cmp) cmp.innerHTML = comparatorCard(bak);
  if (!s || !s.ok) {
    sel.textContent = 'Selected: — (no source data yet)';
    box.innerHTML = '';
    return;
  }
  const fail = s.failover_s != null ? s.failover_s : 180;
  sel.textContent = 'Selected: ' + (s.selected || 'none') + ' · failover ' + fail + ' s';
  const rows = [
    ['Temp', 'tempf', 1, '°F'],
    ['Humidity', 'humidity', 0, '%'],
    ['Pressure', 'pressure_pa', 0, 'Pa'],
    ['Wind', 'windspeedmph', 1, 'mph'],
    ['Dir', 'winddir', 0, '°'],
    ['Rain rate', 'rainin', 2, 'in'],
    ['UV', 'uv_index', 2, ''],
  ];
  function card(title, node, key) {
    const fresh = node && node.fresh;
    const age = node && node.age_s;
    const d = (node && node.data) || {};
    const meta = fresh ? ('<span class=ok>live</span> · ' + (age != null ? age + ' s ago' : ''))
                      : '<span class=stale>stale / no data</span>';
    const diff = (s.diff_bbg_minus_d1 || {});
    const tr = rows.map(r => {
      const v = d[r[1]];
      let dv = '';
      if (key === 'beaglebone' && diff[r[1]] != null) dv = ' <span class=sub>(Δ ' + (diff[r[1]] > 0 ? '+' : '') + fmt(diff[r[1]], r[2]) + ')</span>';
      return '<tr><td>' + r[0] + '</td><td>' + fmt(v, r[2]) + (r[3] ? ' ' + r[3] : '') + dv + '</td></tr>';
    }).join('');
    const tag = (s.selected === key) ? ' <span class=bk-tag>SELECTED</span>' : '';
    const note = (key === 'beaglebone') ? 'primary station · ' : '';
    return '<div class=card><div class=label>' + title + tag + '</div><div class=sub>' + note + meta + '</div><table class=src-table>' + tr + '</table></div>';
  }
  // Display only: the .44 D1 weather relay card is hidden. Ingest/failover is unchanged.
  box.innerHTML = card('BeagleBone', s.beaglebone, 'beaglebone');
}

function comparatorCard(bak) {
  // Match the HMI Temperature Comparator tile: temp °F and "online · Ns".
  let cval = '--', cmeta = '<span class="stale">no data</span>';
  if (bak && bak.online && bak.tempf != null) {
    cval = Number(bak.tempf).toFixed(1) + '<span class="unit">°F</span>';
    if (bak.age_s == null) cmeta = 'online';
    else if (Number(bak.age_s) < 90) cmeta = 'online · ' + Math.round(Number(bak.age_s)) + 's';
    else cmeta = 'online';
  } else if (bak && bak.error) {
    cmeta = '<span class="stale">offline</span>';
  }
  return '<div class="card sensor"><div class="label">Temperature Comparator</div><div class="value">' + cval + '</div><div class="meta">' + cmeta + '</div></div>';
}

async function refreshCurrent() {
  try {
    const r = await fetch('/api/current?_=' + Date.now(), { cache: 'no-store' });
    if (!r.ok) throw new Error('HTTP ' + r.status);
    const d = await r.json();
    set('tempf', fmt(d.tempf,1) + ' <span class="unit">°F</span>');
    await applyHeadlineTemp();
    set('humidity', fmt(d.humidity,0) + ' <span class="unit">%</span>');
    const inhg = d.pressure_pa != null ? (+d.pressure_pa) / PA_TO_INHG : (d.pressure_inhg != null ? +d.pressure_inhg : null);
    set('pressure', fmt(inhg,2) + ' <span class="unit">inHg</span>');
    set('wind', fmt(d.windspeedmph,1) + ' <span class="unit">mph</span>');
    set('gust', fmt(d.windgustmph,1) + ' <span class="unit">mph</span>');
    set('winddir', degToCompass(d.winddir));
    set('rainin', fmt(d.rainin,2) + ' <span class="unit">in</span>');
    set('dailyrain', fmt(d.dailyrainin,2) + ' <span class="unit">in</span>');
    set('batt', fmt(d.batt_lvl,2) + ' <span class="unit">V</span>');
    if (d.vis != null) set('light', fmt(d.vis,0) + ' <span class="unit">vis</span>');
    else set('light', fmt(d.light_lvl,2));
    set('uv', d.uv_index != null ? fmt(d.uv_index,2) : '—');
    let when = 'No timestamp';
    let cls = 'stale';
    if (d.ts) {
      const dt = new Date(d.ts);
      when = dt.toLocaleString('en-US', { timeZone: TZ, dateStyle: 'medium', timeStyle: 'medium' }) + ' CT';
      const age = (Date.now() - dt.getTime()) / 1000;
      cls = age < 120 ? 'ok' : 'stale';
      if (age >= 120) when += ' · stale';
      if (d.source) when += ' · ' + d.source;
    }
    const u = document.getElementById('updated');
    u.textContent = 'Updated ' + when;
    u.className = 'sub ' + cls;
  } catch (e) {
    const u = document.getElementById('updated');
    u.textContent = 'Error: ' + e.message;
    u.className = 'sub stale';
  }
}

// Backup DS18B20 (display-only): replaces the Temperature card value only while main data is stale (server rule: 180 s).
async function applyHeadlineTemp() {
  // Prefer the NWS-vs-sensor pick from /api/temp_selected for the headline only.
  const lab = document.getElementById('templabel'), note = document.getElementById('bknote');
  let s = null;
  try { const r = await fetch('/api/temp_selected?_=' + Date.now(), { cache: 'no-store' }); if (r.ok) s = await r.json(); } catch (e) {}
  if (s && s.ok && s.selected_tempf != null) {
    set('tempf', fmt(s.selected_tempf,1) + ' <span class="unit">°F</span>');
    lab.textContent = 'Temperature';
    const via = (s.selected_source === 'comparator') ? 'via comparator' : 'via BeagleBone';
    let nws = '';
    if (s.nws_tempf != null && !s.nws_stale) nws = ' · NWS ' + Math.round(Number(s.nws_tempf)) + '°F';
    else if (s.nws_stale) nws = ' · NWS stale';
    note.textContent = via + nws;
    note.className = 'sel-note';
    note.hidden = false;
    return;
  }
  // Selector unavailable: previous display-only fallback when the main link is down.
  await applyBackup();
}

async function applyBackup() {
  const lab = document.getElementById('templabel'), note = document.getElementById('bknote');
  let b = null;
  try { const r = await fetch('/api/backup?_=' + Date.now(), { cache: 'no-store' }); if (r.ok) b = await r.json(); } catch (e) {}
  if (b && b.active && b.tempf != null) {
    set('tempf', fmt(b.tempf,1) + ' <span class="unit">°F</span>');
    lab.innerHTML = 'Temperature <span class="bk-tag">BACKUP SENSOR</span>';
    note.textContent = 'Backup DS18B20 · main link down · read ' + b.age_s + ' s ago';
    note.className = 'bk-note';
    note.hidden = false;
  } else {
    lab.textContent = 'Temperature';
    note.className = 'bk-note';
    note.hidden = true;
  }
}

function normalizeExtremes(raw) {
  const out = {};
  for (const [period, sensors] of Object.entries(raw || {})) {
    out[period] = {};
    for (const [k, v] of Object.entries(sensors || {})) {
      out[period][k] = v;
    }
    const pa = sensors && sensors.pressure_pa;
    if (pa) {
      out[period].pressure_inhg = {
        min: pa.min != null ? pa.min / PA_TO_INHG : null,
        max: pa.max != null ? pa.max / PA_TO_INHG : null,
        min_ts: pa.min_ts,
        max_ts: pa.max_ts,
      };
    }
  }
  return out;
}

function renderExtremes() {
  const box = document.getElementById('extremes');
  const data = (extremesCache && extremesCache[extRange]) || {};
  box.innerHTML = EXT_META.map(m => {
    const e = data[m.key] || {};
    return `<div class="card ext-card">
      <div class="label">${m.label}</div>
      <div class="pair"><span>Max</span><strong>${fmt(e.max, m.digits)} ${m.unit}</strong></div>
      <div class="pair"><span></span><span>${fmtTs(e.max_ts)}</span></div>
      <div class="pair"><span>Min</span><strong>${fmt(e.min, m.digits)} ${m.unit}</strong></div>
      <div class="pair"><span></span><span>${fmtTs(e.min_ts)}</span></div>
    </div>`;
  }).join('');
}

async function refreshExtremes() {
  try {
    const r = await fetch('/api/extremes?_=' + Date.now(), { cache: 'no-store' });
    if (!r.ok) throw new Error('HTTP ' + r.status);
    extremesCache = normalizeExtremes(await r.json());
    renderExtremes();
  } catch (e) {
    document.getElementById('extremes').innerHTML =
      `<div class="card"><div class="label">Extremes</div><div class="value" style="font-size:1rem">${e.message}</div></div>`;
  }
}

function sparkline(points, digits) {
  const w = 320, h = 120, pad = 8;
  if (!points || !points.length) {
    return `<svg viewBox="0 0 ${w} ${h}" preserveAspectRatio="none"><text x="50%" y="50%" text-anchor="middle" fill="currentColor" opacity="0.5" font-size="12">No data yet</text></svg>`;
  }
  const ys = points.map(p => p.v).filter(v => v != null && !Number.isNaN(v));
  if (!ys.length) {
    return `<svg viewBox="0 0 ${w} ${h}" preserveAspectRatio="none"><text x="50%" y="50%" text-anchor="middle" fill="currentColor" opacity="0.5" font-size="12">No data yet</text></svg>`;
  }
  let ymin = Math.min(...ys), ymax = Math.max(...ys);
  if (ymin === ymax) { ymin -= 1; ymax += 1; }
  const t0 = points[0].t, t1 = points[points.length - 1].t || (t0 + 1);
  const span = Math.max(t1 - t0, 1);
  const coords = points.filter(p => p.v != null && !Number.isNaN(p.v)).map(p => {
    const x = pad + ((p.t - t0) / span) * (w - 2 * pad);
    const y = pad + (1 - (p.v - ymin) / (ymax - ymin)) * (h - 2 * pad);
    return [x, y];
  });
  const line = coords.map((c,i) => (i ? 'L' : 'M') + c[0].toFixed(1) + ',' + c[1].toFixed(1)).join(' ');
  const area = line + ` L${coords[coords.length-1][0].toFixed(1)},${h-pad} L${coords[0][0].toFixed(1)},${h-pad} Z`;
  const last = ys[ys.length - 1];
  return `<svg viewBox="0 0 ${w} ${h}" preserveAspectRatio="none">
    <path class="spark-area" d="${area}"/>
    <path class="spark" d="${line}"/>
    <line class="axis" x1="${pad}" y1="${h-pad}" x2="${w-pad}" y2="${h-pad}"/>
  </svg><div class="meta">${fmt(ymin, digits)} – ${fmt(ymax, digits)} · now ${fmt(last, digits)}</div>`;
}

function historyToPoints(hist, key) {
  const pts = (hist && hist.points) || [];
  if (key === 'pressure_inhg') {
    return pts.map(p => ({ t: p.ts, v: p.pressure_pa != null ? p.pressure_pa / PA_TO_INHG : null }));
  }
  return pts.map(p => ({ t: p.ts, v: p[key] != null ? +p[key] : null }));
}

function renderCharts() {
  const hist = historyCache[chartRange];
  const box = document.getElementById('charts');
  box.innerHTML = CHART_META.map(m => {
    const pts = historyToPoints(hist, m.key);
    return `<div class="card chart-card"><div class="label">${m.label} <span class="unit">${m.unit}</span></div>${sparkline(pts, m.digits)}</div>`;
  }).join('');
}

async function refreshHistory() {
  try {
    const r = await fetch('/api/history?range=' + chartRange + '&_=' + Date.now(), { cache: 'no-store' });
    if (!r.ok) throw new Error('HTTP ' + r.status);
    historyCache[chartRange] = await r.json();
    renderCharts();
  } catch (e) {
    document.getElementById('charts').innerHTML =
      `<div class="card"><div class="label">Charts</div><div class="value" style="font-size:1rem">${e.message}</div></div>`;
  }
}

bindRange('ext-range', () => extRange, (v) => { extRange = v; }, renderExtremes);
bindRange('chart-range', () => chartRange, (v) => { chartRange = v; }, () => {
  if (historyCache[chartRange]) renderCharts();
  else refreshHistory();
});

const FC_ICON = { clear: '☀️', mostly_clear: '🌤️', partly_cloudy: '⛅', cloudy: '☁️', fog: '🌫️',
  drizzle: '🌦️', rain: '🌧️', showers: '🌦️', thunder: '⛈️', snow: '🌨️', sleet: '🌨️' };
function esc(s) { return String(s == null ? '' : s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c])); }
async function refreshForecast() {
  const box = document.getElementById('fc-days');
  const note = document.getElementById('fc-note');
  try {
    const r = await fetch('/api/forecast?_=' + Date.now(), { cache: 'no-store' });
    const d = await r.json();
    if (!d.days || !d.days.length) throw new Error(d.error || 'forecast unavailable');
    box.innerHTML = d.days.map(x => `<div class="card fc-day">
      <div class="dow">${esc(x.dow)}</div><div class="date">${esc(x.label)}</div>
      <div class="ico">${FC_ICON[x.icon] || '🌡️'}</div>
      <div class="hl">${x.hi != null ? x.hi + '°' : '—'} <span class="lo">/ ${x.lo != null ? x.lo + '°' : '—'}</span></div>
      <div class="cond">${esc(x.cond)}</div>
      <div class="pop">💧 ${x.pop != null ? x.pop + '%' : '—'}</div>
      <div class="wind">${x.wind_mph != null ? esc((x.wind_dir || '') + ' ' + x.wind_mph + ' mph') : ''}${x.gust_mph != null ? ' · G ' + x.gust_mph : ''}</div>
    </div>`).join('');
    note.textContent = 'Source: ' + (d.source === 'nws' ? 'NWS api.weather.gov' : 'Open-Meteo') + ' · updated ' + (d.fetched_at_local || '') + ' CT' + (d.stale ? ' · STALE (offline?)' : '');
    note.className = 'fc-note' + (d.stale ? ' stale' : '');
  } catch (e) {
    box.innerHTML = `<div class="card fc-day" style="grid-column: 1 / -1"><div class="cond">Forecast unavailable (${esc(e.message)})</div></div>`;
    note.textContent = '';
  }
}
function moonSvg(illum, waxing) {
  // lit part: right side when waxing, left when waning (northern hemisphere)
  const r = 20, cx = 23, cy = 23, k = Math.max(0, Math.min(1, illum));
  const tx = Math.abs(1 - 2 * k) * r;            // terminator ellipse x-radius
  const s = waxing ? 1 : 0;
  const sweepTerm = (k > 0.5) ? (waxing ? 1 : 0) : (waxing ? 0 : 1);
  const d = `M ${cx} ${cy - r} A ${r} ${r} 0 0 ${s} ${cx} ${cy + r} A ${tx} ${r} 0 0 ${sweepTerm} ${cx} ${cy - r} Z`;
  return `<svg viewBox="0 0 46 46"><circle cx="${cx}" cy="${cy}" r="${r}" fill="#2a3346"/><path d="${d}" fill="#f1ecd2"/><circle cx="${cx}" cy="${cy}" r="${r}" fill="none" stroke="#56627f" stroke-width="1"/></svg>`;
}
async function refreshAstro() {
  const box = document.getElementById('astro');
  try {
    const r = await fetch('/api/astro?_=' + Date.now(), { cache: 'no-store' });
    const d = await r.json();
    const m = d.moon, s = d.sun;
    box.innerHTML = `<div class="label">Sun &amp; Moon · today</div>
      <div class="row"><span>🌅 Sunrise</span><strong>${esc(s.sunrise_12h || '—')}</strong></div>
      <div class="row"><span>🌇 Sunset</span><strong>${esc(s.sunset_12h || '—')}</strong></div>
      <div class="row"><span>Daylight</span><strong>${esc(s.day_length || '—')}</strong></div>
      <div class="moon">${moonSvg(m.illumination, m.waxing)}<div><strong>${esc(m.name)}</strong><br>
        <span style="color:var(--muted)">${m.illumination_pct}% illuminated</span></div></div>
      <div class="row"><span>Next new</span><strong>${esc(m.next_new_label)}</strong></div>
      <div class="row"><span>Next full</span><strong>${esc(m.next_full_label)}</strong></div>`;
  } catch (e) {
    box.innerHTML = `<div class="label">Sun &amp; Moon</div><div class="row"><span>${esc(e.message)}</span></div>`;
  }
}


// ---- ranch sensors (/api/sensors) + NOAA alerts (/api/alerts)
const SENSORS = [["rv", "RV", true], ["shop", "Shop", true], ["squabble", "Squabble Box", false]];
function ago(s) { if (s == null) return ''; s = Math.round(s); return s < 90 ? s + 's ago' : s < 5400 ? Math.round(s / 60) + 'm ago' : Math.round(s / 3600) + 'h ago'; }
async function refreshSensors() {
  const box = document.getElementById('sensors');
  let all = {};
  try { const r = await fetch('/api/sensors?_=' + Date.now(), { cache: 'no-store' }); all = (await r.json()).sensors || {}; }
  catch (e) { all = {}; }
  box.innerHTML = SENSORS.map(([key, name, hum]) => {
    const d = all[key]; let val = '--', meta = '<span class="stale">no data</span>';
    if (d && d.age_s != null) {
      const stale = d.stale || d.status === 'offline';
      const t = (!stale && d.temp_f != null) ? Number(d.temp_f).toFixed(1) : '--';
      val = `${t}<span class="unit">°F</span>`;
      if (hum) val += `<span class="hum">${(!stale && d.humidity != null) ? Math.round(d.humidity) : '--'}%</span>`;
      meta = stale ? `<span class="stale">stale · ${esc(ago(d.age_s))}</span>`
           : d.error ? `<span class="stale">${esc(d.error)}</span>` : `<span class="ok">●</span> ${esc(ago(d.age_s))}`;
    }
    let pr = '';
    if (d && !d.stale && d.pressure_inhg != null) pr = `<div class="meta">${Number(d.pressure_inhg).toFixed(2)} inHg · ${Number(d.pressure_hpa).toFixed(0)} hPa</div>`;
    return `<div class="card sensor"><div class="label">${esc(name)}</div><div class="value">${val}</div>${pr}<div class="meta">${meta}</div></div>`;
  }).join('');
}
let alertMin = localStorage.getItem('alertMin') === '1';
function fmtWhen(iso) { if (!iso) return ''; try { return new Date(iso).toLocaleString([], { timeZone: TZ, weekday: 'short', hour: 'numeric', minute: '2-digit' }); } catch (e) { return iso; } }
async function refreshAlerts() {
  const box = document.getElementById('alert-box');
  let al = [];
  try { const r = await fetch('/api/alerts?_=' + Date.now(), { cache: 'no-store' }); al = (await r.json()).alerts || []; }
  catch (e) { return; }                         // keep whatever is showing; never block other updates
  if (!al.length) { box.innerHTML = ''; return; }
  const sig = al.map(a => a.id).join('|');
  if (localStorage.getItem('alertDismissed') === sig) {
    box.innerHTML = `<button class="btn alert-pill" onclick="localStorage.removeItem('alertDismissed');refreshAlerts()">⚠ ${al.length} NOAA alert${al.length > 1 ? 's' : ''} · show</button>`;
    return;
  }
  const warn = al.some(a => /warning/i.test(a.event || ''));
  box.innerHTML = `<div class="alert-banner ${warn ? 'warning' : ''} ${alertMin ? 'min' : ''}" data-sig="${esc(sig)}">
    <div class="ab-head"><div class="ab-title">⚠ ${al.map(a => esc(a.event)).join(' · ')}</div>
      <div class="ab-btns"><button class="btn" onclick="alertMin=!alertMin;localStorage.setItem('alertMin',alertMin?'1':'0');refreshAlerts()">${alertMin ? 'Expand' : 'Minimize'}</button>
      <button class="btn" onclick="localStorage.setItem('alertDismissed',this.closest('.alert-banner').dataset.sig);refreshAlerts()">Dismiss</button></div></div>
    <div class="ab-body">${al.map(a => `<div class="ab-item">${esc(a.headline || a.event)}<div class="when">${esc(a.severity || '')} · until ${esc(fmtWhen(a.ends || a.expires))} · ${esc(a.senderName || 'NWS')}</div></div>`).join('')}</div></div>`;
}
async function tick() {
  await Promise.allSettled([refreshCurrent(), refreshSources(), refreshExtremes(), refreshHistory(), refreshSensors(), refreshAlerts()]);
}
tick();
setInterval(tick, 15000);
refreshForecast(); refreshAstro();
setInterval(refreshForecast, 10 * 60 * 1000);
setInterval(refreshAstro, 5 * 60 * 1000);
</script>
</body>
</html>
"""




def open_db(db_path: Path) -> sqlite3.Connection | None:
    if not db_path.exists():
        return None
    conn = sqlite3.connect(str(db_path), timeout=5)
    conn.row_factory = sqlite3.Row
    return conn


def compute_window_extremes(conn: sqlite3.Connection, since: float | None) -> dict:
    out: dict = {}
    for sensor in EXTREME_SENSORS:
        if since is None:
            # all-time from extremes table (preferred) with fallback to readings
            row = conn.execute(
                "SELECT min_val, max_val, min_ts, max_ts FROM extremes WHERE sensor = ?",
                (sensor,),
            ).fetchone()
            if row and row["min_val"] is not None:
                out[sensor] = {
                    "min": row["min_val"],
                    "max": row["max_val"],
                    "min_ts": row["min_ts"],
                    "max_ts": row["max_ts"],
                }
                continue
            where = f"{sensor} IS NOT NULL"
            params: list = []
        else:
            where = f"ts >= ? AND {sensor} IS NOT NULL"
            params = [since]

        mn = conn.execute(
            f"SELECT {sensor} AS v, ts FROM readings WHERE {where} ORDER BY {sensor} ASC LIMIT 1",
            params,
        ).fetchone()
        mx = conn.execute(
            f"SELECT {sensor} AS v, ts FROM readings WHERE {where} ORDER BY {sensor} DESC LIMIT 1",
            params,
        ).fetchone()
        if mn is None and mx is None:
            out[sensor] = {"min": None, "max": None, "min_ts": None, "max_ts": None}
        else:
            out[sensor] = {
                "min": None if mn is None else mn["v"],
                "max": None if mx is None else mx["v"],
                "min_ts": None if mn is None else mn["ts"],
                "max_ts": None if mx is None else mx["ts"],
            }
    return out


def downsample_history(conn: sqlite3.Connection, since: float, target: int = 300) -> list[dict]:
    rows = conn.execute(
        f"""
        SELECT ts, {", ".join(HISTORY_SENSORS)}
        FROM readings
        WHERE ts >= ?
        ORDER BY ts ASC
        """,
        (since,),
    ).fetchall()
    n = len(rows)
    if n == 0:
        return []
    if n <= target:
        return [dict(r) for r in rows]

    # Bucket by time into ~target bins; average numeric values
    t0 = rows[0]["ts"]
    t1 = rows[-1]["ts"]
    span = max(t1 - t0, 1e-6)
    buckets: list[list] = [[] for _ in range(target)]
    for r in rows:
        idx = min(target - 1, int((r["ts"] - t0) / span * target))
        buckets[idx].append(r)

    out = []
    for bucket in buckets:
        if not bucket:
            continue
        avg = {"ts": sum(b["ts"] for b in bucket) / len(bucket)}
        for s in HISTORY_SENSORS:
            vals = [b[s] for b in bucket if b[s] is not None]
            avg[s] = (sum(vals) / len(vals)) if vals else None
        out.append(avg)
    return out


class Handler(BaseHTTPRequestHandler):
    json_path: Path = Path.home() / "weather" / "latest.json"
    db_path: Path = Path.home() / "weather" / "history.db"

    def log_message(self, fmt: str, *args) -> None:
        sys_stderr = __import__("sys").stderr
        sys_stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def _send(self, code: int, body: bytes, content_type: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, code: int, obj) -> None:
        self._send(code, (json.dumps(obj) + "\n").encode("utf-8"), "application/json")

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)

        if smoker_web and path.startswith(("/smoker", "/api/smoker")):
            if smoker_web.handle(self, path, qs):
                return

        if path in ("/", "/index.html"):
            self._send(200, INDEX_HTML.encode("utf-8"), "text/html; charset=utf-8")
            return

        if path in ("/api/current", "/latest.json"):
            try:
                text = self.json_path.read_text(encoding="utf-8").strip()
                obj = json.loads(text)
                h = obj.get("humidity") if isinstance(obj, dict) else None
                if isinstance(h, (int, float)) and not (0 <= h <= 100):
                    obj["humidity_raw"] = h
                    obj["humidity"] = max(0.0, min(100.0, float(h)))
                    text = json.dumps(obj, separators=(",", ":"))
                try:  # Pi-side persisted rain (xbee receiver) is the source of truth for the D1 path only
                    rs = json.loads((Path.home() / "ranch-bridge/xbee-weather/data/rain_state.json").read_text())
                    if isinstance(obj, dict) and obj.get("source") in (None, "d1") and rs.get("date") == time.strftime("%Y-%m-%d"):
                        obj["dailyrainin_station"] = obj.get("dailyrainin")
                        obj["dailyrainin"] = rs["daily_in"]
                        obj["rain_total_in"] = rs["total_in"]
                        text = json.dumps(obj, separators=(",", ":"))
                except Exception:  # noqa: BLE001
                    pass
                self._send(200, (text + "\n").encode("utf-8"), "application/json")
            except FileNotFoundError:
                self._send(503, b'{"error":"no data yet"}\n', "application/json")
            except Exception as e:
                self._send_json(500, {"error": str(e)})
            return

        if path == "/api/backup":
            self._send_json(200, backup_payload(self.json_path))
            return

        if path == "/api/temp_selected":
            self._send_json(200, temp_selected_payload())
            return

        if path == "/api/sources":
            self._send_json(200, sources_payload())
            return

        if path == "/api/extremes":
            try:
                conn = open_db(self.db_path)
                if conn is None:
                    empty = {s: {"min": None, "max": None, "min_ts": None, "max_ts": None} for s in EXTREME_SENSORS}
                    self._send_json(200, {"day": empty, "week": empty, "month": empty, "all": empty})
                    return
                try:
                    now = time.time()
                    payload = {
                        "day": compute_window_extremes(conn, now - RANGE_SECONDS["day"]),
                        "week": compute_window_extremes(conn, now - RANGE_SECONDS["week"]),
                        "month": compute_window_extremes(conn, now - RANGE_SECONDS["month"]),
                        "all": compute_window_extremes(conn, None),
                    }
                    self._send_json(200, payload)
                finally:
                    conn.close()
            except Exception as e:
                self._send_json(500, {"error": str(e)})
            return

        if path == "/api/history":
            try:
                range_key = (qs.get("range", ["day"])[0] or "day").lower()
                if range_key not in RANGE_SECONDS:
                    self._send_json(400, {"error": "range must be day|week|month"})
                    return
                conn = open_db(self.db_path)
                if conn is None:
                    self._send_json(200, {"range": range_key, "points": []})
                    return
                try:
                    since = time.time() - RANGE_SECONDS[range_key]
                    points = downsample_history(conn, since, target=300)
                    # Round floats lightly for payload size
                    clean = []
                    for p in points:
                        item = {"ts": round(p["ts"], 3)}
                        for s in HISTORY_SENSORS:
                            v = p.get(s)
                            item[s] = None if v is None else (round(v, 4) if isinstance(v, float) else v)
                        clean.append(item)
                    self._send_json(200, {"range": range_key, "count": len(clean), "points": clean})
                finally:
                    conn.close()
            except Exception as e:
                self._send_json(500, {"error": str(e)})
            return

        if path == "/api/forecast":
            try:
                self._send_json(200, FORECAST.payload())
            except Exception as e:
                self._send_json(200, {"ok": False, "error": str(e), "days": []})
            return

        if path == "/alert-test":
            self._send(200, ALERT_TEST_HTML.encode("utf-8"), "text/html; charset=utf-8")
            return

        if path == "/api/alerts":
            with _ALERTS_LOCK:
                self._send_json(200, dict(ALERTS))
            return

        if path == "/api/sensors":
            self._send_json(200, sensors_payload())
            return

        if path == "/api/astro":
            try:
                ds = (qs.get("date", [""])[0] or "").strip()
                d = forecast_astro.date.fromisoformat(ds) if ds else None
                self._send_json(200, forecast_astro.astro(d))
            except ValueError:
                self._send_json(400, {"error": "date must be YYYY-MM-DD"})
            except Exception as e:
                self._send_json(500, {"error": str(e)})
            return

        self._send(404, b"not found\n", "text/plain")


def _do_post(self) -> None:
    parsed = urlparse(self.path)
    qs = parse_qs(parsed.query)
    if parsed.path == "/api/alerts/test":
        lv = (qs.get("level", [""])[0] or "").lower()
        if lv not in ("warning", "watch", "clear", "off"):
            self._send_json(400, {"ok": False, "error": "level must be warning|watch|clear|off"})
            return
        try:
            secs = max(1, min(3600, int(qs.get("seconds", ["60"])[0])))
        except ValueError:
            secs = 60
        ok = mqtt_pub("ranch/alerts/test", f"{lv} {secs}", False)
        self._send_json(200 if ok else 502, {"ok": ok, "topic": "ranch/alerts/test", "payload": f"{lv} {secs}"})
        return
    self._send(404, b"not found\n", "text/plain")


Handler.do_POST = _do_post  # noqa: N815


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--json", default=str(Path.home() / "weather" / "latest.json"))
    ap.add_argument("--db", default=str(Path.home() / "weather" / "history.db"))
    ap.add_argument("--mqtt-host", default="127.0.0.1")
    ap.add_argument("--mqtt-port", type=int, default=1883)
    args = ap.parse_args()
    Handler.json_path = Path(args.json)
    Handler.db_path = Path(args.db)
    FORECAST.start_background()
    start_sensor_listener(args.mqtt_host, args.mqtt_port)
    start_alerts()
    httpd = ThreadingHTTPServer((args.host, args.port), Handler)
    print(
        f"weather web on http://{args.host}:{args.port}  json={Handler.json_path} db={Handler.db_path}",
        flush=True,
    )
    httpd.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
