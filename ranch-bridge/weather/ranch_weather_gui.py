#!/usr/bin/env python3
"""Ranch Weather — desktop GUI / touchscreen HMI (PyQt5).

Primary live data is the same feed as the web dashboard: http://127.0.0.1:8080/api/current
(BeagleBone primary, D1 comparator/failover via /api/sources). Falls back to
~/weather/latest.json, then the D1 receiver file in --data-dir.
Charts prefer /api/history (history.db), then the D1 jsonl files.
Theme matches the Ranch Project Dashboard (Nov 8, 2026): dark olive / brass (default new-page template; Walmart is the light exception).

Also:  5-day forecast + sunrise/sunset + moon strip along the bottom. Forecast comes from the
       ranch-weather-web service (http://127.0.0.1:8080/api/forecast, Open-Meteo/NWS cached there; falls back
       to ~/weather/forecast_cache.json). Sun/moon are computed locally via weather-web/forecast_astro.py.
Keys:  F11 fullscreen  ·  Esc leave fullscreen  ·  Q quit
Options: --fullscreen, --data-dir DIR, --demo (synthetic data, clearly labelled),
         --screenshot out.png [--size 1024x600]  (render once and exit; works with QT_QPA_PLATFORM=offscreen)
"""
from __future__ import annotations

import argparse
import json
import math
import random
import sys
import threading
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from PyQt5.QtCore import QPointF, QRectF, Qt, QTimer
from PyQt5.QtGui import (QBrush, QColor, QFont, QFontDatabase, QLinearGradient, QPainter, QPainterPath,
                         QPen, QPolygonF, QRadialGradient)
from PyQt5.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout,
                             QWidget)

INHG_PER_PA = 1.0 / 3386.389
DIRS16 = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"]

# Ranch Project Dashboard palette (Nov 8, 2026): dark olive / brass
# Keep symbol names used by paint code; map them onto the dashboard tokens.
NAVY, NAVY_DARK = QColor("#e4c79a"), QColor("#10200a")  # brass titles / green-ink on live pill
GOLD = QColor("#e4c79a")  # brass
CREAM, PAPER = QColor("#f4f0e6"), QColor(25, 28, 20, 240)  # ink / card bg-2
INK = QColor("#f4f0e6")
BG_TOP, BG_BOT = QColor("#10120e"), QColor("#15180f")
CARD, CARD_EDGE = QColor(25, 28, 20, 240), QColor(228, 199, 154, 115)
TXT, MUTED, DIM = QColor("#f4f0e6"), QColor("#cfc6b6"), QColor("#8a8170")
WHITE = QColor("#f4f0e6")
BRASS, MOSS, GREEN_HI, GREEN_INK = QColor("#e4c79a"), QColor("#8eae62"), QColor("#d7f0a8"), QColor("#10200a")
DANGER, EXAMPLE = QColor("#f0b5a6"), QColor("#f2d48a")
HEADER_BG = QColor("#191c14")
CYAN, BLUE, ORANGE, RED, GREEN, YELLOW, VIOLET = (
    QColor("#8eae62"), QColor("#e4c79a"), QColor("#d7f0a8"),
    QColor("#f0b5a6"), QColor("#f2d48a"), QColor("#6a9fd4"),
    QColor("#a78bfa"),
)

WEB_BASE = "http://127.0.0.1:8080"
FORECAST_CACHE = Path.home() / "weather" / "forecast_cache.json"
sys.path.insert(0, str(Path.home() / "ranch-bridge" / "weather-web"))
try:
    import forecast_astro  # local sun/moon math (stdlib only)
except Exception:  # noqa: BLE001
    forecast_astro = None

GREEN_S, YELLOW_S = 45, 180      # link age thresholds (s): <45 green, <180 yellow, else red

# Backup outdoor thermometer (ESP8266 + DS18B20, "backup-thermo" on the IoT subnet). Used ONLY for the
# temperature card while the main station shows LINK DOWN / NO DATA; display-only (never logged, never alerts).
BACKUP_URL = "http://BACKUP_THERMO_IP/json"
BACKUP_POLL_S = 30        # poll interval while the main link is down
BACKUP_TIMEOUT_S = 4      # HTTP timeout per poll
BACKUP_MAX_AGE_S = 120    # ignore the last good backup reading if older than this
BACKUP_VALID_F = (-40.0, 140.0)
# Software calibration for the backup DS18B20 only. Corrected tempf = raw + offset.
# -7.2°F, matched to the NWS station 24.8°F on Nov 25, 2026. Does not affect the BeagleBone/main station.
BACKUP_TEMP_OFFSET_F = -7.2


def compass(deg):
    if deg is None or deg < 0:
        return "--"
    return DIRS16[int((deg % 360) / 22.5 + 0.5) % 16]


def fmt(v, nd=1, dash="--"):
    if v is None:
        return dash
    try:
        return f"{float(v):.{nd}f}"
    except (TypeError, ValueError):
        return dash


def parse_ts(s):
    try:
        t = datetime.fromisoformat(s)
        return t if t.tzinfo else t.replace(tzinfo=timezone.utc)
    except Exception:  # noqa: BLE001
        return None


def temp_color(f):
    if f is None:
        return TXT
    stops = [(20, QColor("#93c5fd")), (45, QColor("#67e8f9")), (65, QColor("#86efac")),
             (80, QColor("#fde047")), (92, QColor("#fb923c")), (105, QColor("#f87171"))]
    if f <= stops[0][0]:
        return stops[0][1]
    for (a, ca), (b, cb) in zip(stops, stops[1:]):
        if f <= b:
            t = (f - a) / (b - a)
            return QColor(int(ca.red() + (cb.red() - ca.red()) * t), int(ca.green() + (cb.green() - ca.green()) * t),
                          int(ca.blue() + (cb.blue() - ca.blue()) * t))
    return stops[-1][1]


# ------------------------------------------------------------------ data
class DataSource:
    def __init__(self, data_dir: Path, demo: bool):
        self.dir = data_dir
        self.demo = demo
        self.latest: dict = {}
        self.status: dict = {}
        self.history: list[dict] = []      # current records, oldest first, with "_t" (datetime)
        self._last_hist_load = None
        self.temp_offset = 0.0
        self._tempf_calibrated = False
        self._offset_src = Path("~/weather/latest.json").expanduser()
        self.ingest_latest = Path("~/weather/latest.json").expanduser()
        self.sources: dict = {}
        if demo:
            self._make_demo()

    def _make_demo(self):
        now = datetime.now(timezone.utc)
        rnd = random.Random(42)
        hist = []
        p0 = 101150.0
        noise = 0.0
        for i in range(24 * 60 // 5, -1, -1):
            t = now - timedelta(minutes=5 * i)
            hr = (t.astimezone().hour + t.astimezone().minute / 60)
            temp = 70 + 14 * math.sin((hr - 9) / 24 * 2 * math.pi) + rnd.uniform(-0.6, 0.6)
            hum = max(15, min(98, 55 - 25 * math.sin((hr - 9) / 24 * 2 * math.pi) + rnd.uniform(-2, 2)))
            noise = 0.8 * noise + 0.2 * rnd.uniform(-4, 4) if i < 288 else 0.0
            wind = max(0, 7 + 5 * math.sin((hr - 12) / 24 * 2 * math.pi) + noise)
            gust = wind + 4 + abs(noise) * 1.5 + rnd.uniform(0, 2)
            p = p0 - i * 1.1 + rnd.uniform(-8, 8)
            hist.append({"_t": t, "tempf": round(temp, 1), "humidity": round(hum, 1), "windspdmph_avg2m": round(wind, 1),
                         "windgustmph": round(gust, 1), "pressure_pa": p, "winddir": 225})
        self.history = hist
        last = hist[-1]
        temps = [h["tempf"] for h in hist]
        hums = [h["humidity"] for h in hist]
        self.latest = {
            "ts": (now - timedelta(seconds=7)).isoformat(), "source": "DEMO", "seq": 1234,
            "winddir": 236, "windspeedmph": 11.2, "windgustmph": 18.6, "windgustdir": 248,
            "windspdmph_avg2m": last["windspdmph_avg2m"], "winddir_avg2m": 229, "windgustmph_10m": 21.4,
            "windgustdir_10m": 248, "humidity": last["humidity"], "tempf": last["tempf"], "rainin": 0.02,
            "dailyrainin": 0.18, "pressure_pa": last["pressure_pa"], "batt_lvl": 4.08, "light_lvl": 1.62,
            "maxmin": {"tempf_max": max(temps), "tempf_min": min(temps), "humidity_max": max(hums),
                       "humidity_min": min(hums), "windgustmph_max": 31.7, "windgustdir_max": 248,
                       "pressure_pa_max": max(h["pressure_pa"] for h in hist),
                       "pressure_pa_min": min(h["pressure_pa"] for h in hist)},
        }
        self.status = {"state": "DEMO", "frames_ok": 1234, "bad_checksum": 2, "lost_frames": 3}

    def refresh(self):
        if self.demo:
            return
        self._tempf_calibrated = False
        cur = None
        try:
            with urllib.request.urlopen(WEB_BASE + "/api/current", timeout=2) as r:
                cur = json.loads(r.read().decode())
        except Exception:  # noqa: BLE001
            cur = None
        if isinstance(cur, dict) and (cur.get("tempf") is not None or cur.get("source")):
            self.latest = cur
            self._tempf_calibrated = True  # /api/current already matches the webpage
        else:
            self.latest = {}
            for path in (self.ingest_latest, self.dir / "latest.json"):
                try:
                    self.latest = json.loads(path.read_text())
                    if path == self.ingest_latest:
                        self._tempf_calibrated = True
                    break
                except Exception:  # noqa: BLE001
                    continue
            # Raw D1/XBee file only: apply the bridge offset so we still match the webpage.
            self.temp_offset = self._read_temp_offset()
            if not self._tempf_calibrated and self.latest.get("source") != "beaglebone":
                if isinstance(self.latest.get("tempf"), (int, float)):
                    self.latest["tempf_raw"] = self.latest["tempf"]
                    self.latest["tempf"] = round(self.latest["tempf"] + self.temp_offset, 1)
                mm = self.latest.get("maxmin")
                if isinstance(mm, dict):
                    for k in ("tempf_max", "tempf_min"):
                        if isinstance(mm.get(k), (int, float)):
                            mm[k] = round(mm[k] + self.temp_offset, 1)
        h = self.latest.get("humidity")
        if isinstance(h, (int, float)) and not (0 <= h <= 100):
            self.latest.setdefault("humidity_raw", h)
            self.latest["humidity"] = max(0.0, min(100.0, float(h)))
        try:
            with urllib.request.urlopen(WEB_BASE + "/api/sources", timeout=2) as r:
                srcs = json.loads(r.read().decode())
            if isinstance(srcs, dict):
                self.sources = srcs
        except Exception:  # noqa: BLE001
            pass
        try:
            self.status = json.loads((self.dir / "status.json").read_text())
        except Exception:  # noqa: BLE001
            self.status = {}
        now = datetime.now()
        if self._last_hist_load is None or (now - self._last_hist_load).total_seconds() > 30:
            self._last_hist_load = now
            self._load_history()

    def _load_history(self):
        if self._load_history_api():
            return
        cutoff = datetime.now(timezone.utc) - timedelta(hours=24)
        rows = []
        for d in (datetime.now() - timedelta(days=1), datetime.now()):
            p = self.dir / f"{d.strftime('%Y-%m-%d')}.jsonl"
            if not p.exists():
                continue
            try:
                with open(p, encoding="utf-8") as f:
                    for line in f:
                        try:
                            r = json.loads(line)
                        except ValueError:
                            continue
                        if r.get("type") != "current":
                            continue
                        t = parse_ts(r.get("ts", ""))
                        if t and t >= cutoff:
                            r["_t"] = t
                            if isinstance(r.get("tempf"), (int, float)):
                                r["tempf"] = round(r["tempf"] + self.temp_offset, 1)
                            rows.append(r)
            except OSError:
                pass
        rows.sort(key=lambda r: r["_t"])
        self.history = rows


    def _load_history_api(self) -> bool:
        """Use the same history.db the webpage charts use."""
        try:
            with urllib.request.urlopen(WEB_BASE + "/api/history?range=day", timeout=4) as r:
                payload = json.loads(r.read().decode())
            pts = payload.get("points") or []
            rows = []
            for item in pts:
                if not isinstance(item, dict):
                    continue
                tval = item.get("t") or item.get("ts")
                dt = None
                if isinstance(tval, (int, float)):
                    dt = datetime.fromtimestamp(float(tval), tz=timezone.utc)
                else:
                    dt = parse_ts(str(tval or ""))
                if dt is None:
                    continue
                row = dict(item)
                row["_t"] = dt
                rows.append(row)
            if not rows:
                return False
            rows.sort(key=lambda r: r["_t"])
            self.history = rows
            return True
        except Exception:  # noqa: BLE001
            return False

    def _read_temp_offset(self) -> float:
        try:
            v = json.loads(self._offset_src.read_text()).get("temp_offset_f")
            if isinstance(v, (int, float)) and -20 <= v <= 20:
                return float(v)
        except Exception:  # noqa: BLE001
            pass
        return self.temp_offset  # keep last known value

    # derived values
    def age_s(self):
        t = parse_ts(self.latest.get("ts", "")) if self.latest else None
        return None if t is None else max(0.0, (datetime.now(timezone.utc) - t).total_seconds())

    def series(self, key, conv=None, max_points=240):
        pts = [(r["_t"], r.get(key)) for r in self.history if r.get(key) is not None]
        if conv:
            pts = [(t, conv(v)) for t, v in pts]
        if len(pts) > max_points:
            step = len(pts) / max_points
            pts = [pts[int(i * step)] for i in range(max_points)]
        return pts

    def wind_empty_message(self) -> str:
        """Clearer than 'collecting history' when wind is missing from the feed."""
        keys = ("windspdmph_avg2m", "windspeedmph", "windgustmph")
        last = None
        for r in self.history:
            if any(r.get(k) is not None for k in keys):
                last = r["_t"]
        latest = self.latest or {}
        live = any(isinstance(latest.get(k), (int, float)) for k in keys)
        if live:
            # Message is only shown when the chart still has fewer than 2 points.
            return "collecting history…"
        if last is not None:
            local = last.astimezone()
            return f"No wind data since {local.strftime('%-I:%M %p %-m/%-d')}"
        if self.history:
            return "No wind data in the last 24 hours"
        return "collecting history…"

    def pressure_trend(self):
        """(delta inHg over ~3 h, hours used) or (None, None)."""
        p = self.latest.get("pressure_pa")
        if p is None or not self.history:
            return None, None
        now = datetime.now(timezone.utc)
        target = now - timedelta(hours=3)
        old = [r for r in self.history if r.get("pressure_pa") is not None and r["_t"] <= now - timedelta(minutes=50)]
        if not old:
            return None, None
        ref = min(old, key=lambda r: abs((r["_t"] - target).total_seconds()))
        hrs = (now - ref["_t"]).total_seconds() / 3600
        return (p - ref["pressure_pa"]) * INHG_PER_PA, hrs

    def today_maxmin(self):
        mm = dict(self.latest.get("maxmin") or {})
        if not mm and self.history:
            midnight = datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
            today = [r for r in self.history if r["_t"] >= midnight]
            for key in ("tempf", "humidity", "windgustmph", "pressure_pa"):
                vals = [r[key] for r in today if r.get(key) is not None]
                if vals:
                    mm[f"{key}_max"], mm[f"{key}_min"] = max(vals), min(vals)
            if "windgustmph_max" in mm:
                mm["windgustdir_max"] = None
        return mm


class ExtrasSource:
    """Forecast (from the local web service) and sun/moon (computed locally). Never raises; keeps last good data."""

    def __init__(self, demo: bool):
        self.demo = demo
        self.forecast: dict = {}
        self.astro: dict = {}
        self._fc_next = 0.0
        self._astro_next = 0.0
        self._busy = False
        self.sensors: dict = {}
        self._sn_next = 0.0
        self.alerts: list = []
        self._al_next = 0.0
        self.alerts_file = None   # testing: path to sample /api/alerts JSON

    def tick(self):
        now = datetime.now().timestamp()
        if now >= self._astro_next:
            self._astro_next = now + 60
            self._update_astro()
        if now >= self._fc_next and not self._busy:
            self._busy = True
            threading.Thread(target=self._fetch_forecast, daemon=True).start()
        if now >= self._sn_next:
            self._sn_next = now + 15
            threading.Thread(target=self._fetch_sensors, daemon=True).start()
        if now >= self._al_next:
            self._al_next = now + 30
            threading.Thread(target=self._fetch_alerts, daemon=True).start()

    def _fetch_alerts(self):
        try:
            if self.alerts_file:
                d = json.loads(Path(self.alerts_file).read_text())
            else:
                with urllib.request.urlopen(WEB_BASE + "/api/alerts", timeout=4) as r:
                    d = json.loads(r.read().decode())
            if d.get("ok", True):
                self.alerts = d.get("alerts", []) or []
        except Exception:  # noqa: BLE001
            pass   # keep last known list

    def _fetch_sensors(self):
        try:
            with urllib.request.urlopen(WEB_BASE + "/api/sensors", timeout=4) as r:
                self.sensors = json.loads(r.read().decode()).get("sensors", {})
        except Exception:  # noqa: BLE001
            self.sensors = {}   # web service down -> everything shows "--"

    def _update_astro(self):
        try:
            if forecast_astro is not None:
                self.astro = forecast_astro.astro()
                return
        except Exception:  # noqa: BLE001
            pass
        try:
            with urllib.request.urlopen(WEB_BASE + "/api/astro", timeout=3) as r:
                self.astro = json.loads(r.read().decode())
        except Exception:  # noqa: BLE001
            pass

    def _fetch_forecast(self):
        ok = False
        try:
            with urllib.request.urlopen(WEB_BASE + "/api/forecast", timeout=5) as r:
                d = json.loads(r.read().decode())
            if d.get("days"):
                self.forecast = d
                ok = True
            elif not self.forecast:
                self.forecast = d
        except Exception:  # noqa: BLE001
            pass
        if not ok:      # web service down: read its cache file directly (if any)
            try:
                raw = json.loads(FORECAST_CACHE.read_text())
                today = datetime.now().date().isoformat()
                days = [x for x in raw.get("days", []) if x.get("date", "") >= today][:5]
                if days:
                    self.forecast = {"ok": True, "days": days, "source": raw.get("source"),
                                     "fetched_at": raw.get("fetched_at"), "stale": True}
                    ok = True
            except Exception:  # noqa: BLE001
                pass
        self._fc_next = datetime.now().timestamp() + (300 if ok else 60)
        self._busy = False


class BackupThermo:
    """Polls the backup thermometer's /json (always, for the comparator tile). Never raises."""

    def __init__(self, url: str = BACKUP_URL):
        self.url = url
        self.tempf = None        # last GOOD reading (°F)
        self.ok_at = 0.0         # unix time of last good reading
        self.rssi = None
        self.last_error = None   # why the last poll was rejected (unreachable / SENSOR_FAULT / ...)
        self._next = 0.0
        self._busy = False

    def tick(self, main_down: bool = True):
        # Always poll so the Temperature Comparator tile has live data.
        # main_down is kept for call-site compatibility; the main temp card still uses backup_temp().
        now = datetime.now().timestamp()
        if now >= self._next and not self._busy:
            self._busy = True
            self._next = now + BACKUP_POLL_S
            threading.Thread(target=self._fetch, daemon=True).start()

    def _fetch(self):
        try:
            with urllib.request.urlopen(self.url, timeout=BACKUP_TIMEOUT_S) as r:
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
            self.tempf = round(raw + BACKUP_TEMP_OFFSET_F, 1)
            self.rssi = d.get("wifi_rssi")
            self.ok_at = datetime.now().timestamp()
            self.last_error = None
        except Exception as e:  # noqa: BLE001
            self.tempf = None    # fault or unreachable: drop it, card falls back to the normal link-down view
            self.ok_at = 0.0
            self.last_error = str(e)[:60] or "unreachable"
        finally:
            self._busy = False

    def current(self):
        """(tempf, age_s) of a usable reading, or (None, None)."""
        if self.tempf is None:
            return None, None
        age = datetime.now().timestamp() - self.ok_at
        return (self.tempf, age) if age <= BACKUP_MAX_AGE_S else (None, None)


# ------------------------------------------------------------------ NWS alert overlay
SEV_COLORS = {"Extreme": "#b91c1c", "Severe": "#dc2626", "Moderate": "#ea580c", "Minor": "#ca8a04"}
try:
    from zoneinfo import ZoneInfo
    CENTRAL = ZoneInfo("America/Chicago")
except Exception:  # noqa: BLE001
    CENTRAL = None


def fmt_central(iso):
    if not iso:
        return "--"
    try:
        t = datetime.fromisoformat(iso.replace("Z", "+00:00"))
        if CENTRAL:
            t = t.astimezone(CENTRAL)
        return t.strftime("%a %-I:%M %p ") + (t.tzname() or "CT")
    except Exception:  # noqa: BLE001
        return iso


class AlertOverlay(QFrame):
    """Non-modal child widget over the forecast strip. Never grabs input outside itself; Dashboard timers keep running."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("alertOverlay")
        self.minimized = False
        self.seen_ids: set = set()
        self.alerts: list = []
        self.idx = 0
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 6, 10, 6)
        lay.setSpacing(2)
        top = QHBoxLayout()
        self.title = QLabel()
        self.title.setStyleSheet("color:white;font-weight:bold;font-size:17px;")
        self.meta = QLabel()
        self.meta.setStyleSheet("color:#fde68a;font-size:12px;")
        self.next_btn = QPushButton("next ▸")
        self.min_btn = QPushButton("▁  minimize")
        for b in (self.next_btn, self.min_btn):
            b.setCursor(Qt.PointingHandCursor)
            b.setStyleSheet("QPushButton{color:white;background:rgba(0,0,0,0.35);border:1px solid rgba(255,255,255,0.5);"
                            "border-radius:6px;padding:3px 10px;font-size:13px;}")
        self.next_btn.clicked.connect(self._next)
        self.min_btn.clicked.connect(self.minimize)
        top.addWidget(self.title, 1)
        top.addWidget(self.meta)
        top.addWidget(self.next_btn)
        top.addWidget(self.min_btn)
        lay.addLayout(top)
        self.headline = QLabel()
        self.headline.setWordWrap(True)
        self.headline.setStyleSheet("color:#fff7ed;font-size:13px;font-weight:600;")
        lay.addWidget(self.headline)
        self.desc = QLabel()
        self.desc.setWordWrap(True)
        self.desc.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.desc.setStyleSheet("color:#f1f5f9;font-size:12px;background:transparent;")
        self.scroll = QScrollArea()
        self.scroll.setWidget(self.desc)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setStyleSheet("QScrollArea{background:transparent;} QScrollArea>QWidget>QWidget{background:transparent;}"
                                  "QScrollBar:vertical{width:14px;background:rgba(0,0,0,0.25);}"
                                  "QScrollBar::handle:vertical{background:rgba(255,255,255,0.55);border-radius:6px;}")
        lay.addWidget(self.scroll, 1)
        self.badge = QPushButton(parent)
        self.badge.setCursor(Qt.PointingHandCursor)
        self.badge.clicked.connect(self.restore)
        self.badge.hide()
        self.hide()

    def _next(self):
        if self.alerts:
            self.idx = (self.idx + 1) % len(self.alerts)
            self._fill()

    def minimize(self):
        self.minimized = True
        self.hide()
        self._show_badge()

    def restore(self):
        self.minimized = False
        self.badge.hide()
        self.show()
        self.raise_()

    def _show_badge(self):
        if not self.alerts:
            self.badge.hide()
            return
        a = self.alerts[0]
        col = SEV_COLORS.get(a.get("severity"), "#ca8a04")
        n = len(self.alerts)
        self.badge.setText(f"⚠ {a.get('event', 'Alert')}" + (f"  (+{n - 1})" if n > 1 else "") + "  ▴")
        self.badge.setStyleSheet(f"QPushButton{{color:white;background:{col};border:1px solid white;border-radius:10px;"
                                 "padding:3px 12px;font-weight:bold;font-size:13px;}")
        self.badge.adjustSize()
        self.badge.show()
        self.badge.raise_()

    def _fill(self):
        a = self.alerts[self.idx]
        col = SEV_COLORS.get(a.get("severity"), "#ca8a04")
        self.setStyleSheet(f"QFrame#alertOverlay{{background:{col};border:2px solid white;border-radius:12px;}}")
        n = len(self.alerts)
        self.title.setText(f"⚠ {a.get('event', 'Weather Alert')}" + (f"   ({self.idx + 1}/{n})" if n > 1 else ""))
        self.meta.setText(f"{a.get('severity') or ''} · expires {fmt_central(a.get('ends') or a.get('expires'))}")
        self.headline.setText(a.get("headline") or "")
        body = (a.get("description") or "").strip()
        if a.get("instruction"):
            body += "\n\n" + a["instruction"].strip()
        self.desc.setText(body)
        self.next_btn.setVisible(n > 1)

    def update_alerts(self, alerts: list):
        ids = {a.get("id") for a in alerts}
        new = ids - self.seen_ids
        self.seen_ids |= ids
        changed = [a.get("id") for a in alerts] != [a.get("id") for a in self.alerts]
        self.alerts = alerts
        if not alerts:
            self.hide()
            self.badge.hide()
            self.minimized = False
            return
        if changed:
            self.idx = 0
            self._fill()
        if new:
            self.restore()          # brand-new alert ID -> pop up expanded again
        elif self.minimized:
            self._show_badge()
        else:
            self.show()

    def place(self, r: QRectF):
        self.setGeometry(r.toRect())
        if self.badge.isVisible():
            self.badge.adjustSize()
            self.badge.move(int(r.right() - self.badge.width() - 8), int(r.y() + 4))
            self.badge.raise_()


# ------------------------------------------------------------------ NWS-vs-sensor headline pick (display-only)
class SelectedTemp:
    """Reads ~/weather/temp_selected.json written by ranch-temp-selector.service."""

    def __init__(self, path: Path | None = None):
        self.path = path or (Path.home() / "weather" / "temp_selected.json")
        self.data = None

    def tick(self):
        try:
            obj = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(obj, dict) or obj.get("selected_tempf") is None or not obj.get("ok"):
                self.data = None
                return
            written = obj.get("written_at")
            age = time.time() - float(written) if isinstance(written, (int, float)) else 9999
            self.data = obj if age <= 600 else None
        except Exception:  # noqa: BLE001
            self.data = None

    def current(self):
        return self.data


# ------------------------------------------------------------------ widget
class Dashboard(QWidget):
    def __init__(self, src: DataSource):
        super().__init__()
        self.src = src
        self.setWindowTitle("Ranch Weather" + (" — DEMO DATA" if src.demo else ""))
        self.setMinimumSize(800, 480)
        self.resize(1024, 600)
        fams = set(QFontDatabase().families())
        self.family = next((f for f in ("Piboto", "Roboto", "Cantarell", "DejaVu Sans") if f in fams), "Sans Serif")
        self.src.refresh()
        self.extras = ExtrasSource(src.demo)
        self.extras.tick()
        self.backup = BackupThermo()
        self.backup.tick(self.main_down())
        self.selected = SelectedTemp()
        self.selected.tick()
        self.alert_ov = AlertOverlay(self)
        self.t_data = QTimer(self, timeout=self._tick_data)
        self.t_data.start(2000)
        self.t_ui = QTimer(self, timeout=self.update)
        self.t_ui.start(1000)

    def main_down(self) -> bool:
        """True when the header shows LINK DOWN or NO DATA for the main station."""
        if self.src.demo:
            return False
        age = self.src.age_s()
        return age is None or age >= YELLOW_S

    def backup_temp(self):
        """(tempf, age_s) from the backup thermometer if the main link is down and the backup is good."""
        if not self.main_down():
            return None, None
        return self.backup.current()

    def _tick_data(self):
        self.src.refresh()
        self.extras.tick()
        self.backup.tick(self.main_down())
        self.selected.tick()
        self.alert_ov.update_alerts(self.extras.alerts)
        self.update()

    def keyPressEvent(self, e):  # noqa: N802
        if e.key() == Qt.Key_F11:
            self.showNormal() if self.isFullScreen() else self.showFullScreen()
        elif e.key() == Qt.Key_Escape and self.isFullScreen():
            self.showNormal()
        elif e.key() == Qt.Key_Q:
            self.close()

    def mouseDoubleClickEvent(self, e):  # noqa: N802  (touchscreen-friendly fullscreen toggle)
        self.showNormal() if self.isFullScreen() else self.showFullScreen()

    # ---- drawing helpers
    def font(self, px, weight=QFont.Normal):
        f = QFont(self.family)
        f.setPixelSize(max(6, int(px * self.s)))
        f.setWeight(weight)
        return f

    def text(self, p, rect, s, px, color=TXT, align=Qt.AlignLeft | Qt.AlignVCenter, weight=QFont.Normal):
        p.setFont(self.font(px, weight))
        p.setPen(color)
        p.drawText(rect, int(align), s)

    def card(self, p, r, title=None):
        path = QPainterPath()
        path.addRoundedRect(r, 14 * self.s, 14 * self.s)
        p.fillPath(path, QBrush(PAPER))
        p.setPen(QPen(CARD_EDGE, 2))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
        if title:
            self.text(p, QRectF(r.x() + 14 * self.s, r.y() + 8 * self.s, r.width() - 28 * self.s, 20 * self.s),
                      title.upper(), 12, NAVY, weight=QFont.DemiBold)

    # ---- paint
    def paintEvent(self, _):  # noqa: N802
        W, H = self.width(), self.height()
        self.s = min(W / 1024.0, H / 600.0)
        s = self.s
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        bg = QLinearGradient(0, 0, 0, H)
        bg.setColorAt(0, BG_TOP)
        bg.setColorAt(1, BG_BOT)
        p.fillRect(self.rect(), QBrush(bg))

        L = self.src.latest
        mm = self.src.today_maxmin()
        m = 12 * s
        # header
        hh = 50 * s
        self.draw_header(p, QRectF(m, 6 * s, W - 2 * m, hh))
        top = 6 * s + hh + 4 * s
        chart_h = 78 * s   # was 108; trimmed to make room for the sensors row
        strip_h = 90 * s   # was 96
        sens_h = 38 * s
        body_h = H - top - chart_h - strip_h - sens_h - 4 * m
        colw = (W - 4 * m)
        c1w, c2w = colw * 0.33, colw * 0.36
        c3w = colw - c1w - c2w
        x1, x2 = m, m + c1w + m
        x3 = x2 + c2w + m

        # --- column 1: temperature + humidity
        th = body_h * 0.62
        self.draw_temp(p, QRectF(x1, top, c1w, th), L, mm)
        self.draw_humidity(p, QRectF(x1, top + th + m, c1w, body_h - th - m), L, mm)
        # --- column 2: wind
        self.draw_wind(p, QRectF(x2, top, c2w, body_h), L, mm)
        # --- column 3: pressure / rain / station
        ph = body_h * 0.39
        rh = body_h * 0.28
        self.draw_pressure(p, QRectF(x3, top, c3w, ph), L, mm)
        self.draw_rain(p, QRectF(x3, top + ph + m, c3w, rh), L)
        self.draw_station(p, QRectF(x3, top + ph + rh + 2 * m, c3w, body_h - ph - rh - 2 * m), L)
        # --- charts
        cy = top + body_h + m
        cw = (W - 4 * m) / 3
        self.draw_chart(p, QRectF(m, cy, cw, chart_h), "Temperature · 24 h", self.src.series("tempf"), ORANGE, "°F", 1)
        wind_avg = self.src.series("windspdmph_avg2m")
        wind_spd = self.src.series("windspeedmph")
        # Prefer the station 2-min average once it covers roughly the same 24 h window.
        # Otherwise fall back to instantaneous speed (that is what history.db stored
        # before windspdmph_avg2m was added), so the panel is not stuck empty.
        use_avg = False
        if len(wind_avg) >= 2 and wind_spd:
            if (wind_spd[0][0] - wind_avg[0][0]).total_seconds() <= 2 * 3600:
                use_avg = True
        elif len(wind_avg) >= 2 and not wind_spd:
            use_avg = True
        wind_pts = wind_avg if use_avg else wind_spd
        wind_title = "Wind (avg / gust) · 24 h" if use_avg else "Wind (speed / gust) · 24 h"
        self.draw_chart(p, QRectF(2 * m + cw, cy, cw, chart_h), wind_title,
                        wind_pts, CYAN, " mph", 0,
                        second=self.src.series("windgustmph"), second_color=VIOLET,
                        empty_msg=self.src.wind_empty_message())
        self.draw_chart(p, QRectF(3 * m + 2 * cw, cy, cw, chart_h), "Pressure · 24 h",
                        self.src.series("pressure_pa", lambda v: v * INHG_PER_PA), GREEN, " inHg", 2)
        # --- indoor/remote sensors row (directly above the forecast)
        sy = cy + chart_h + m
        self.draw_sensors(p, QRectF(m, sy, W - 2 * m, sens_h))
        # --- forecast + sun/moon strip (bottom)
        strip_r = QRectF(m, sy + sens_h + m, W - 2 * m, strip_h)
        self.draw_strip(p, strip_r)
        if self.alert_ov.geometry() != strip_r.toRect() or self.alert_ov.badge.isVisible():
            self.alert_ov.place(strip_r)

        if self.src.demo:
            self.draw_demo_banner(p, W, H)
        p.end()

    def draw_header(self, p, r):
        s = self.s
        bar = QPainterPath()
        bar.addRoundedRect(r, 16 * s, 16 * s)
        p.fillPath(bar, QBrush(HEADER_BG))
        src_name = str((self.src.latest or {}).get("source") or "")
        if src_name == "beaglebone":
            src_label = "BeagleBone · primary"
        elif src_name == "d1":
            src_label = "D1 mini · backup"
        elif src_name:
            src_label = src_name
        else:
            src_label = "station link"
        self.text(p, QRectF(r.x() + 14 * s, r.y(), 420 * s, r.height()), "RANCH WEATHER", 22, WHITE, weight=QFont.Bold)
        self.text(p, QRectF(r.x() + 230 * s, r.y() + 3 * s, 280 * s, r.height()), src_label, 13, GOLD)
        now = datetime.now()
        self.text(p, QRectF(r.center().x() - 120 * s, r.y(), 240 * s, r.height()),
                  now.strftime("%a %b %-d  ·  %-I:%M:%S %p"), 15, CREAM, Qt.AlignCenter)
        age = self.src.age_s()
        if self.src.demo:
            col, label = YELLOW, f"DEMO · updated {int(age or 0)} s ago"
        elif age is None:
            st = self.src.status.get("state", "receiver not running")
            col, label = RED, f"NO DATA · {st}"
        else:
            col = GREEN if age < GREEN_S else (YELLOW if age < YELLOW_S else RED)
            word = "LIVE" if age < GREEN_S else ("LATE" if age < YELLOW_S else "LINK DOWN")
            src = str((self.src.latest or {}).get("source") or "").strip()
            label = f"{word} · {src} · updated {self.ago(age)}" if src else f"{word} · updated {self.ago(age)}"
            if word == "LINK DOWN":
                st = self.src.status.get("state")
                if st and st not in ("receiving",):
                    label += f" · {st}"
        if self.selected.current() is None and self.backup_temp()[0] is not None:
            label += " · backup temp"
        p.setFont(self.font(14, QFont.DemiBold))
        tw = p.fontMetrics().horizontalAdvance(label) + 44 * s
        pill = QRectF(r.right() - tw, r.y() + r.height() / 2 - 16 * s, tw, 32 * s)
        path = QPainterPath()
        path.addRoundedRect(pill, 16 * s, 16 * s)
        p.fillPath(path, QColor(col.red(), col.green(), col.blue(), 40))
        p.setPen(QPen(QColor(col.red(), col.green(), col.blue(), 160), 1.2))
        p.drawPath(path)
        glow = QRadialGradient(QPointF(pill.x() + 18 * s, pill.center().y()), 11 * s)
        glow.setColorAt(0, col)
        glow.setColorAt(0.45, col)
        glow.setColorAt(1, QColor(col.red(), col.green(), col.blue(), 0))
        p.setPen(Qt.NoPen)
        p.setBrush(glow)
        p.drawEllipse(QPointF(pill.x() + 18 * s, pill.center().y()), 11 * s, 11 * s)
        pill_txt = NAVY_DARK if (not self.src.demo and age is not None and age < GREEN_S) else WHITE
        # Gold pill for LIVE (Walmart accent); white text on red/muted, navy text on gold.
        if age is not None and age < GREEN_S and not self.src.demo:
            p.fillPath(path, GOLD)
            pill_txt = NAVY_DARK
        self.text(p, QRectF(pill.x() + 34 * s, pill.y(), tw - 38 * s, pill.height()), label, 14, pill_txt,
                  weight=QFont.DemiBold)

    @staticmethod
    def ago(a):
        a = int(a)
        if a < 90:
            return f"{a} s ago"
        if a < 5400:
            return f"{a // 60} min ago"
        if a < 172800:
            return f"{a // 3600} h ago"
        return f"{a // 86400} d ago"

    def draw_temp(self, p, r, L, mm):
        s = self.s
        self.card(p, r, "Temperature")
        t = L.get("tempf")
        bt, bage = self.backup_temp()
        sel = self.selected.current()
        used_backup_fallback = False
        if sel and sel.get("selected_tempf") is not None:
            t = sel["selected_tempf"]
            via = "via comparator" if sel.get("selected_source") == "comparator" else "via BeagleBone"
            nws = sel.get("nws_tempf")
            if isinstance(nws, (int, float)) and not sel.get("nws_stale"):
                via += " · NWS %.0f°F" % nws
            elif sel.get("nws_stale"):
                via += " · NWS stale"
            self.text(p, QRectF(r.x() + 14 * s, r.y() + 8 * s, r.width() - 28 * s, 20 * s),
                      via, 11, GOLD, Qt.AlignRight | Qt.AlignVCenter)
        elif bt is not None:
            t = bt
            used_backup_fallback = True
            tag = "BACKUP SENSOR"
            p.setFont(self.font(11, QFont.Bold))
            tw = p.fontMetrics().horizontalAdvance(tag) + 16 * s
            pill = QRectF(r.right() - tw - 10 * s, r.y() + 7 * s, tw, 18 * s)
            path = QPainterPath()
            path.addRoundedRect(pill, 9 * s, 9 * s)
            p.fillPath(path, QColor(YELLOW.red(), YELLOW.green(), YELLOW.blue(), 50))
            p.setPen(QPen(YELLOW, 1))
            p.drawPath(path)
            self.text(p, pill, tag, 11, YELLOW, Qt.AlignCenter, QFont.Bold)
        big = fmt(t, 1)
        col = temp_color(t)
        ty = r.y() + 26 * s
        ah = (r.bottom() - 66 * s) - ty                 # space between title and the high/low row
        bp = max(40.0, min(92.0, ah / s * 0.92))       # big-number pixel size (92 at full height)
        k = bp / 92.0
        p.setFont(self.font(bp, QFont.Light))
        fm = p.fontMetrics()
        tw = fm.horizontalAdvance(big)
        rr = QRectF(r.x() + 16 * s, ty, tw + 4, ah)
        self.text(p, rr, big, bp, col, Qt.AlignLeft | Qt.AlignVCenter, QFont.Light)
        uy = rr.center().y() - 38 * s * k
        self.text(p, QRectF(rr.right() + 2 * s, uy, 60 * s, 40 * s), "°F", 30 * max(k, 0.8), MUTED,
                  Qt.AlignLeft | Qt.AlignTop)
        if t is not None:
            c = (t - 32) / 1.8
            self.text(p, QRectF(rr.right() + 2 * s, uy + 40 * s * max(k, 0.8), 90 * s, 30 * s), f"{c:.1f}°C", 15, DIM,
                      Qt.AlignLeft | Qt.AlignTop)
        # today's max/min
        y = r.bottom() - 58 * s
        p.setPen(QPen(CARD_EDGE, 1))
        p.drawLine(QPointF(r.x() + 14 * s, y - 6 * s), QPointF(r.right() - 14 * s, y - 6 * s))
        if used_backup_fallback:   # selector unavailable and main link down: keep the old backup note
            self.text(p, QRectF(r.x() + 14 * s, y, r.width() - 28 * s, 18 * s), "BACKUP DS18B20 · MAIN LINK DOWN",
                      11, YELLOW, weight=QFont.DemiBold)
            self.text(p, QRectF(r.x() + 14 * s, y + 18 * s, r.width() - 28 * s, 30 * s),
                      f"BACKUP_THERMO_IP · read {self.ago(bage)}", 14, MUTED)
            return
        half = (r.width() - 28 * s) / 2
        self.text(p, QRectF(r.x() + 14 * s, y, half, 18 * s), "TODAY HIGH", 11, MUTED, weight=QFont.DemiBold)
        self.text(p, QRectF(r.x() + 14 * s, y + 16 * s, half, 34 * s), "▲ " + fmt(mm.get("tempf_max")) + "°", 24,
                  RED, weight=QFont.DemiBold)
        self.text(p, QRectF(r.x() + 14 * s + half, y, half, 18 * s), "TODAY LOW", 11, MUTED, weight=QFont.DemiBold)
        self.text(p, QRectF(r.x() + 14 * s + half, y + 16 * s, half, 34 * s), "▼ " + fmt(mm.get("tempf_min")) + "°", 24,
                  BLUE, weight=QFont.DemiBold)

    def draw_humidity(self, p, r, L, mm):
        s = self.s
        self.card(p, r, "Humidity")
        h = L.get("humidity")
        self.text(p, QRectF(r.x() + 16 * s, r.y() + 26 * s, r.width() / 2, 48 * s), fmt(h, 0) + "%", 40, CYAN,
                  weight=QFont.Normal)
        self.text(p, QRectF(r.x() + r.width() / 2, r.y() + 30 * s, r.width() / 2 - 16 * s, 20 * s),
                  f"H {fmt(mm.get('humidity_max'), 0)}%  ·  L {fmt(mm.get('humidity_min'), 0)}%", 13, MUTED,
                  Qt.AlignRight | Qt.AlignVCenter)
        # dew point
        t = L.get("tempf")
        if h and t is not None and h > 0:
            tc = (t - 32) / 1.8
            a, b = 17.62, 243.12
            g = math.log(h / 100.0) + a * tc / (b + tc)
            dp = b * g / (a - g) * 1.8 + 32
            self.text(p, QRectF(r.x() + r.width() / 2, r.y() + 50 * s, r.width() / 2 - 16 * s, 20 * s),
                      f"Dew point {dp:.0f}°F", 13, MUTED, Qt.AlignRight | Qt.AlignVCenter)
        bar = QRectF(r.x() + 16 * s, r.bottom() - 22 * s, r.width() - 32 * s, 8 * s)
        path = QPainterPath()
        path.addRoundedRect(bar, 4 * s, 4 * s)
        p.fillPath(path, QColor("#191c14"))
        if h is not None:
            fill = QRectF(bar.x(), bar.y(), bar.width() * max(0, min(100, h)) / 100, bar.height())
            path2 = QPainterPath()
            path2.addRoundedRect(fill, 4 * s, 4 * s)
            g = QLinearGradient(bar.topLeft(), bar.topRight())
            g.setColorAt(0, QColor("#8eae62"))
            g.setColorAt(1, QColor("#d7f0a8"))
            p.fillPath(path2, QBrush(g))

    def draw_wind(self, p, r, L, mm):
        s = self.s
        self.card(p, r, "Wind")
        d = L.get("winddir")
        d2 = L.get("winddir_avg2m")
        sustained = L.get("windspdmph_avg2m")
        gust = L.get("windgustmph")
        info_h = 64 * s
        area = QRectF(r.x(), r.y() + 26 * s, r.width(), r.height() - 26 * s - info_h)
        R = min(area.width(), area.height()) / 2 - 10 * s
        c = area.center()
        # ring
        ring = QRadialGradient(c, R)
        ring.setColorAt(0, QColor(34, 38, 27))
        ring.setColorAt(0.85, QColor(16, 18, 14))
        ring.setColorAt(1, QColor(40, 44, 30))
        p.setPen(QPen(QColor(228, 199, 154, 115), 2 * s))
        p.setBrush(ring)
        p.drawEllipse(c, R, R)
        for deg in range(0, 360, 5):
            rad = math.radians(deg)
            major = deg % 45 == 0
            ln = (14 if deg % 90 == 0 else 10 if major else 5) * s
            p.setPen(QPen(MUTED if major else DIM, (2 if major else 1) * s))
            o = QPointF(c.x() + math.sin(rad) * (R - 3 * s), c.y() - math.cos(rad) * (R - 3 * s))
            i = QPointF(c.x() + math.sin(rad) * (R - 3 * s - ln), c.y() - math.cos(rad) * (R - 3 * s - ln))
            p.drawLine(o, i)
        for lab, deg in (("N", 0), ("E", 90), ("S", 180), ("W", 270), ("NE", 45), ("SE", 135), ("SW", 225), ("NW", 315)):
            rad = math.radians(deg)
            rr = R - 30 * s
            pt = QPointF(c.x() + math.sin(rad) * rr, c.y() - math.cos(rad) * rr)
            card = len(lab) == 1
            self.text(p, QRectF(pt.x() - 20 * s, pt.y() - 11 * s, 40 * s, 22 * s), lab, 17 if card else 11,
                      (RED if lab == "N" else TXT) if card else DIM, Qt.AlignCenter,
                      QFont.Bold if card else QFont.Normal)
        # 2-min average direction marker
        if d2 is not None and d2 >= 0:
            rad = math.radians(d2)
            p.setPen(QPen(QColor(56, 189, 248, 120), 6 * s, Qt.SolidLine, Qt.RoundCap))
            p.drawArc(QRectF(c.x() - R + 5 * s, c.y() - R + 5 * s, 2 * R - 10 * s, 2 * R - 10 * s),
                      int((90 - d2 - 10) * 16), int(20 * 16))
        # needle: points toward where wind comes FROM (meteorological)
        if d is not None and d >= 0:
            rad = math.radians(d)
            tip = QPointF(c.x() + math.sin(rad) * (R - 16 * s), c.y() - math.cos(rad) * (R - 16 * s))
            tail = QPointF(c.x() - math.sin(rad) * (R - 22 * s), c.y() + math.cos(rad) * (R - 22 * s))
            perp = QPointF(math.cos(rad) * 11 * s, math.sin(rad) * 11 * s)
            head = QPolygonF([tip, c + perp, c - perp])
            g = QLinearGradient(c, tip)
            g.setColorAt(0, QColor("#f97316"))
            g.setColorAt(1, QColor("#fde047"))
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(g))
            p.drawPolygon(head)
            p.setBrush(QColor("#22261b"))
            p.drawPolygon(QPolygonF([tail, c + perp * 0.7, c - perp * 0.7]))
        # hub with speed (fonts scale with the dial; full size at R = 128 px @1024x600)
        kf = max(0.6, min(1.0, R / (128 * s)))
        hub = R * 0.38
        hg = QRadialGradient(c, hub)
        hg.setColorAt(0, QColor(16, 18, 14, 250))
        hg.setColorAt(1, QColor(25, 28, 20, 250))
        p.setBrush(hg)
        p.setPen(QPen(QColor(228, 199, 154, 115), 1.5 * s))
        p.drawEllipse(c, hub, hub)
        self.text(p, QRectF(c.x() - hub, c.y() - hub * 0.66, 2 * hub, hub * 0.8), fmt(sustained, 1), 36 * kf, TXT,
                  Qt.AlignCenter, QFont.DemiBold)
        self.text(p, QRectF(c.x() - hub, c.y() + hub * 0.10, 2 * hub, hub * 0.3), "mph avg", 11 * max(kf, 0.9), MUTED,
                  Qt.AlignCenter)
        self.text(p, QRectF(c.x() - hub * 1.2, c.y() + hub * 0.38, 2.4 * hub, hub * 0.34), f"{compass(d)} {fmt(d, 0)}°",
                  13 * max(kf, 0.85), ORANGE, Qt.AlignCenter, QFont.DemiBold)
        # info row
        y = r.bottom() - info_h
        cols = [("NOW", fmt(L.get("windspeedmph")), "mph", TXT),
                ("GUST", fmt(gust), "mph", VIOLET),
                ("10-MIN GUST", fmt(L.get("windgustmph_10m")), "mph", VIOLET),
                ("MAX TODAY", fmt(mm.get("windgustmph_max")), compass(mm.get("windgustdir_max"))
                 if mm.get("windgustdir_max") is not None else "mph", RED)]
        cw = (r.width() - 20 * s) / 4
        for k, (lab, val, unit, col) in enumerate(cols):
            x = r.x() + 10 * s + k * cw
            self.text(p, QRectF(x, y + 4 * s, cw, 16 * s), lab, 10, MUTED, Qt.AlignCenter, QFont.DemiBold)
            self.text(p, QRectF(x, y + 20 * s, cw, 28 * s), val, 22, col, Qt.AlignCenter, QFont.DemiBold)
            self.text(p, QRectF(x, y + 45 * s, cw, 14 * s), unit, 10, DIM, Qt.AlignCenter)

    def draw_pressure(self, p, r, L, mm):
        s = self.s
        self.card(p, r, "Barometer")
        pa = L.get("pressure_pa")
        inhg = pa * INHG_PER_PA if pa else None
        val = fmt(inhg, 2)
        p.setFont(self.font(38))
        vw = p.fontMetrics().horizontalAdvance(val)
        self.text(p, QRectF(r.x() + 16 * s, r.y() + 26 * s, vw + 4, 48 * s), val, 38, TXT, weight=QFont.Normal)
        self.text(p, QRectF(r.x() + 22 * s + vw, r.y() + 44 * s, 60 * s, 22 * s), "inHg", 14, MUTED)
        delta, hrs = self.src.pressure_trend()
        if delta is None:
            arrow, word, col = "•", "trend n/a", DIM
        elif delta > 0.02:
            arrow, word, col = "↑", "Rising", GREEN
        elif delta < -0.02:
            arrow, word, col = "↓", "Falling", ORANGE
        else:
            arrow, word, col = "→", "Steady", CYAN
        self.text(p, QRectF(r.right() - 70 * s, r.y() + 20 * s, 56 * s, 56 * s), arrow, 40, col, Qt.AlignCenter,
                  QFont.Bold)
        sub = word if delta is None else f"{word} {delta:+.2f} / {hrs:.0f}h"
        self.text(p, QRectF(r.x() + 16 * s, r.y() + 72 * s, r.width() - 32 * s, 20 * s), sub, 14, col,
                  weight=QFont.DemiBold)
        hi, lo = mm.get("pressure_pa_max"), mm.get("pressure_pa_min")
        self.text(p, QRectF(r.x() + 16 * s, r.bottom() - 24 * s, r.width() - 32 * s, 18 * s),
                  f"Today  H {fmt(hi * INHG_PER_PA if hi else None, 2)}  ·  L {fmt(lo * INHG_PER_PA if lo else None, 2)}",
                  12, MUTED)

    def draw_rain(self, p, r, L):
        s = self.s
        self.card(p, r, "Rain")
        half = (r.width() - 32 * s) / 2
        self.text(p, QRectF(r.x() + 16 * s, r.y() + 24 * s, half, 36 * s), fmt(L.get("dailyrainin"), 2) + '"', 28,
                  BLUE)
        self.text(p, QRectF(r.x() + 16 * s, r.y() + 58 * s, half, 16 * s), "today", 12, MUTED)
        self.text(p, QRectF(r.x() + 16 * s + half, r.y() + 24 * s, half, 36 * s), fmt(L.get("rainin"), 2) + '"', 28,
                  QColor("#93c5fd"), Qt.AlignRight | Qt.AlignVCenter)
        self.text(p, QRectF(r.x() + 16 * s + half, r.y() + 58 * s, half, 16 * s), "last hour", 12, MUTED,
                  Qt.AlignRight | Qt.AlignVCenter)

    def draw_station(self, p, r, L):
        s = self.s
        self.card(p, r, "Station")
        srcs = getattr(self.src, "sources", None) or {}
        d1 = (srcs.get("d1") or {})
        light = L.get("vis")
        light_lab, light_val = ("Light", fmt(L.get("light_lvl"), 2) + " V")
        if light is not None:
            light_lab, light_val = ("Vis", fmt(light, 0))
        elif L.get("source") == "beaglebone":
            light_lab, light_val = ("Vis", fmt(L.get("light_lvl"), 0))
        src = str(L.get("source") or srcs.get("selected") or "--")
        d1_age = d1.get("age_s")
        if d1.get("fresh"):
            d1_txt = "live " + (self.ago(d1_age) if d1_age is not None else "")
        else:
            d1_txt = "stale / no data"
        items = [("UV", fmt(L.get("uv_index"), 2)), (light_lab, light_val),
                 ("Source", src),
                 ("D1", d1_txt.strip()), ("Batt", fmt(L.get("batt_lvl"), 2) + " V")]
        x = r.x() + 16 * s
        y = r.y() + 28 * s
        w = (r.width() - 32 * s) / 3
        for k, (lab, val) in enumerate(items[:3]):
            self.text(p, QRectF(x + k * w, y, w, 16 * s), lab.upper(), 10, MUTED, weight=QFont.DemiBold)
            self.text(p, QRectF(x + k * w, y + 14 * s, w, 22 * s), val, 15, TXT)
        if r.height() > 90 * s:
            for k, (lab, val) in enumerate(items[3:]):
                self.text(p, QRectF(x + k * w, y + 40 * s, w, 16 * s), lab.upper(), 10, MUTED, weight=QFont.DemiBold)
                self.text(p, QRectF(x + k * w, y + 54 * s, w, 22 * s), val, 15, TXT)
        # BBG vs D1 difference when both have a temperature
        diff = srcs.get("diff_bbg_minus_d1") or {}
        d1_data = (d1.get("data") or {})
        if d1.get("fresh") and d1_data.get("tempf") is not None and L.get("tempf") is not None:
            dt = diff.get("tempf")
            if dt is None:
                dt = L.get("tempf") - d1_data.get("tempf")
            line = "BBG vs D1  ΔT {0:+.1f}°F".format(dt)
            dh = diff.get("humidity")
            if isinstance(dh, (int, float)):
                line += "  ΔH {0:+.0f}%".format(dh)
            self.text(p, QRectF(x, r.bottom() - 20 * s, r.width() - 32 * s, 16 * s), line, 11, NAVY)

    def draw_chart(self, p, r, title, pts, color, unit, nd, second=None, second_color=None,
                   empty_msg=None):
        s = self.s
        self.card(p, r, title)
        plot = QRectF(r.x() + 14 * s, r.y() + 34 * s, r.width() - 28 * s, r.height() - 52 * s)
        if (not pts or len(pts) < 2) and second and len(second) >= 2:
            pts, color = second, (second_color or color)
            second = None
        allv = [v for _, v in pts] + ([v for _, v in second] if second else [])
        if len(pts) < 2:
            self.text(p, plot, empty_msg or "collecting history…", 13, DIM, Qt.AlignCenter)
            return
        lo, hi = min(allv), max(allv)
        if hi - lo < 1e-6:
            hi, lo = hi + 0.5, lo - 0.5
        pad = (hi - lo) * 0.12
        lo, hi = lo - pad, hi + pad
        t0, t1 = pts[0][0], pts[-1][0]
        span = max(1.0, (t1 - t0).total_seconds())

        def xy(t, v):
            return QPointF(plot.x() + (t - t0).total_seconds() / span * plot.width(),
                           plot.bottom() - (v - lo) / (hi - lo) * plot.height())

        p.setPen(QPen(QColor(255, 255, 255, 14), 1))
        for k in range(1, 4):
            y = plot.y() + plot.height() * k / 4
            p.drawLine(QPointF(plot.x(), y), QPointF(plot.right(), y))

        def line(series, col, fill):
            path = QPainterPath(xy(*series[0]))
            for t, v in series[1:]:
                path.lineTo(xy(t, v))
            if fill:
                area = QPainterPath(path)
                area.lineTo(QPointF(xy(*series[-1]).x(), plot.bottom()))
                area.lineTo(QPointF(xy(*series[0]).x(), plot.bottom()))
                area.closeSubpath()
                g = QLinearGradient(plot.topLeft(), plot.bottomLeft())
                g.setColorAt(0, QColor(col.red(), col.green(), col.blue(), 90))
                g.setColorAt(1, QColor(col.red(), col.green(), col.blue(), 0))
                p.fillPath(area, QBrush(g))
            p.setPen(QPen(col, 2 * s, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.setBrush(Qt.NoBrush)
            p.drawPath(path)

        if second and len(second) > 1:
            line(second, second_color, False)
        line(pts, color, True)
        last = xy(*pts[-1])
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawEllipse(last, 3.5 * s, 3.5 * s)
        vals = [v for _, v in pts]
        self.text(p, QRectF(r.right() - 170 * s, r.y() + 8 * s, 156 * s, 20 * s), f"{vals[-1]:.{nd}f}{unit}", 13,
                  color, Qt.AlignRight | Qt.AlignVCenter, QFont.DemiBold)
        self.text(p, QRectF(plot.x(), r.bottom() - 18 * s, plot.width(), 14 * s),
                  f"min {min(vals):.{nd}f}   max {max(vals):.{nd}f}", 10, DIM, Qt.AlignLeft | Qt.AlignVCenter)
        self.text(p, QRectF(plot.x(), r.bottom() - 18 * s, plot.width(), 14 * s),
                  f"{t0.astimezone().strftime('%-I %p')} → now", 10, DIM, Qt.AlignRight | Qt.AlignVCenter)

    # ---- RV / Shop / Squabble Box sensors
    def draw_sensors(self, p, r):
        s = self.s
        items = (("rv", "RV", True), ("shop", "Shop", True), ("squabble", "Squabble Box", False),
                 ("comparator", "Temperature Comparator", False))
        gap = 12 * s
        w = (r.width() - 3 * gap) / 4
        sn = self.extras.sensors or {}
        for i, (key, label, has_h) in enumerate(items):
            cr = QRectF(r.x() + i * (w + gap), r.y(), w, r.height())
            self.card(p, cr)
            if key == "comparator":
                tf, age = self.backup.current()
                hu = None
                stale = tf is None
                d = {"age_s": age, "temp_f": tf}
            else:
                d = sn.get(key) or {}
                stale = d.get("stale", True)
                tf = None if stale else d.get("temp_f")
                hu = None if stale else d.get("humidity")
            if key == "comparator":
                lab_rect = QRectF(cr.x() + 8 * s, cr.y() + 2 * s, w * 0.62, 16 * s)
                p.setFont(self.font(10, QFont.DemiBold))
                lab = p.fontMetrics().elidedText(label.upper(), Qt.ElideRight, int(lab_rect.width()))
                self.text(p, lab_rect, lab, 10, MUTED, weight=QFont.DemiBold)
            else:
                lab_rect = QRectF(cr.x() + 14 * s, cr.y(), w * 0.42, cr.height())
                p.setFont(self.font(13, QFont.DemiBold))
                lab = p.fontMetrics().elidedText(label.upper(), Qt.ElideRight, int(lab_rect.width()))
                self.text(p, lab_rect, lab, 13, MUTED, weight=QFont.DemiBold)
            val = (fmt(tf, 1) + "°F") if tf is not None else "--"
            if has_h:
                val += "   " + ((fmt(hu, 0) + "%") if hu is not None else "--")
            col = temp_color(tf) if tf is not None else DIM
            self.text(p, QRectF(cr.x() + w * 0.40, cr.y(), w * 0.58 - 14 * s, cr.height()), val, 22, col,
                      Qt.AlignRight | Qt.AlignVCenter, QFont.DemiBold)
            if key == "comparator":
                if tf is not None:
                    note = "online" if age is None else ("online · %ds" % int(age) if age < 90 else "online")
                    self.text(p, QRectF(cr.x() + 14 * s, cr.y() + cr.height() - 16 * s, w - 28 * s, 14 * s), note, 9, MUTED)
                else:
                    note = "no data" if self.backup.last_error is None else "offline"
                    self.text(p, QRectF(cr.x() + 14 * s, cr.y() + cr.height() - 16 * s, w - 28 * s, 14 * s), note, 9, YELLOW)
            elif not stale and d.get("pressure_inhg") is not None:
                self.text(p, QRectF(cr.x() + 14 * s, cr.y() + cr.height() - 16 * s, w - 28 * s, 14 * s),
                          "%.2f inHg" % d["pressure_inhg"], 9, MUTED)
            elif stale:
                age = d.get("age_s")
                note = "no data" if age is None or d.get("temp_f") is None else "stale"
                self.text(p, QRectF(cr.x() + 14 * s, cr.y() + cr.height() - 16 * s, w * 0.42, 14 * s), note, 9, YELLOW)

    # ---- forecast / sun / moon strip
    def draw_strip(self, p, r):
        s = self.s
        self.card(p, r)
        fc = self.extras.forecast or {}
        days = (fc.get("days") or [])[:5]
        days_w = r.width() * 0.63
        dw = days_w / 5
        if days:
            for k, d in enumerate(days):
                self.draw_fc_day(p, QRectF(r.x() + k * dw, r.y(), dw, r.height()), d)
                if k:
                    p.setPen(QPen(CARD_EDGE, 1))
                    p.drawLine(QPointF(r.x() + k * dw, r.y() + 10 * s), QPointF(r.x() + k * dw, r.bottom() - 10 * s))
            if fc.get("stale"):
                self.text(p, QRectF(r.x() + 10 * s, r.bottom() - 15 * s, days_w - 20 * s, 13 * s),
                          "forecast may be out of date (offline)", 9, YELLOW, Qt.AlignRight | Qt.AlignVCenter)
        else:
            self.text(p, QRectF(r.x(), r.y(), days_w, r.height() / 2 + 6 * s), "5-DAY FORECAST", 12, MUTED,
                      Qt.AlignCenter, QFont.DemiBold)
            self.text(p, QRectF(r.x(), r.y() + r.height() / 2, days_w, 22 * s), "forecast unavailable", 15, DIM,
                      Qt.AlignHCenter | Qt.AlignTop)
        x0 = r.x() + days_w
        p.setPen(QPen(CARD_EDGE, 1.5))
        p.drawLine(QPointF(x0, r.y() + 8 * s), QPointF(x0, r.bottom() - 8 * s))
        rest = r.width() - days_w
        sun_w = rest * 0.45
        self.draw_sun_panel(p, QRectF(x0, r.y(), sun_w, r.height()))
        self.draw_moon_panel(p, QRectF(x0 + sun_w, r.y(), rest - sun_w, r.height()))

    def draw_fc_day(self, p, r, d):
        s = self.s
        x, y, w = r.x() + 10 * s, r.y(), r.width() - 20 * s
        dow = d.get("dow") or "--"
        self.text(p, QRectF(x, y + 5 * s, w, 18 * s), dow, 14, TXT if dow != "Today" else CYAN,
                  Qt.AlignLeft | Qt.AlignVCenter, QFont.DemiBold)
        try:
            dd = datetime.fromisoformat(d.get("date", ""))
            self.text(p, QRectF(x, y + 5 * s, w, 18 * s), dd.strftime("%b %-d"), 10, DIM, Qt.AlignRight | Qt.AlignVCenter)
        except ValueError:
            pass
        self.draw_wx_icon(p, QRectF(x - 2 * s, y + 25 * s, 44 * s, 36 * s), d.get("icon") or "partly_cloudy")
        hi, lo = d.get("hi"), d.get("lo")
        self.text(p, QRectF(x + 40 * s, y + 22 * s, w - 40 * s, 24 * s), f"{hi}°" if hi is not None else "--", 22,
                  temp_color(hi), Qt.AlignRight | Qt.AlignVCenter, QFont.DemiBold)
        self.text(p, QRectF(x + 40 * s, y + 45 * s, w - 40 * s, 17 * s), f"{lo}°" if lo is not None else "--", 15,
                  BLUE, Qt.AlignRight | Qt.AlignVCenter)
        cond = d.get("cond") or ""
        p.setFont(self.font(11))
        cond = p.fontMetrics().elidedText(cond, Qt.ElideRight, int(w))
        self.text(p, QRectF(x, y + 63 * s, w, 15 * s), cond, 11, MUTED, Qt.AlignLeft | Qt.AlignVCenter)
        pop = d.get("pop")
        # raindrop + precip chance
        drop_c = QPointF(x + 4 * s, y + 86 * s)
        path = QPainterPath()
        path.moveTo(drop_c.x(), drop_c.y() - 7 * s)
        path.cubicTo(drop_c.x() + 5 * s, drop_c.y() - 1 * s, drop_c.x() + 4 * s, drop_c.y() + 4 * s, drop_c.x(),
                     drop_c.y() + 4 * s)
        path.cubicTo(drop_c.x() - 4 * s, drop_c.y() + 4 * s, drop_c.x() - 5 * s, drop_c.y() - 1 * s, drop_c.x(),
                     drop_c.y() - 7 * s)
        p.fillPath(path, BLUE if (pop or 0) >= 20 else DIM)
        self.text(p, QRectF(x + 11 * s, y + 77 * s, w / 2, 15 * s), f"{pop}%" if pop is not None else "--", 11,
                  BLUE if (pop or 0) >= 20 else MUTED, Qt.AlignLeft | Qt.AlignVCenter, QFont.DemiBold)
        wind = d.get("wind_mph")
        if wind is not None:
            self.text(p, QRectF(x + w / 2 - 14 * s, y + 77 * s, w / 2 + 14 * s, 15 * s),
                      f"{d.get('wind_dir') or ''} {wind} mph".strip(), 10, DIM, Qt.AlignRight | Qt.AlignVCenter)

    def draw_wx_icon(self, p, r, kind):
        s = self.s
        p.save()
        sun_col, cloud_hi, cloud_lo = QColor("#fbbf24"), QColor("#e2e8f0"), QColor("#94a3b8")

        def sun(c, rad, rays=True):
            if rays:
                p.setPen(QPen(sun_col, 1.6 * s, Qt.SolidLine, Qt.RoundCap))
                for a in range(0, 360, 45):
                    ar = math.radians(a)
                    p.drawLine(QPointF(c.x() + math.cos(ar) * rad * 1.35, c.y() + math.sin(ar) * rad * 1.35),
                               QPointF(c.x() + math.cos(ar) * rad * 1.75, c.y() + math.sin(ar) * rad * 1.75))
            g = QRadialGradient(c, rad)
            g.setColorAt(0, QColor("#fde68a"))
            g.setColorAt(1, sun_col)
            p.setPen(Qt.NoPen)
            p.setBrush(g)
            p.drawEllipse(c, rad, rad)

        def cloud(cr, dark=False):
            path = QPainterPath()
            w, h = cr.width(), cr.height()
            path.addRoundedRect(QRectF(cr.x(), cr.y() + h * 0.45, w, h * 0.55), h * 0.27, h * 0.27)
            path.addEllipse(QRectF(cr.x() + w * 0.12, cr.y() + h * 0.22, w * 0.42, h * 0.62))
            path.addEllipse(QRectF(cr.x() + w * 0.36, cr.y(), w * 0.5, h * 0.8))
            path = path.simplified()
            g = QLinearGradient(cr.topLeft(), cr.bottomLeft())
            g.setColorAt(0, QColor("#9aa6b8") if dark else cloud_hi)
            g.setColorAt(1, QColor("#5b6678") if dark else cloud_lo)
            p.setPen(Qt.NoPen)
            p.fillPath(path, QBrush(g))

        c = r.center()
        if kind == "clear":
            sun(c, r.height() * 0.25)
        elif kind in ("mostly_clear", "partly_cloudy"):
            big = kind == "mostly_clear"
            sun(QPointF(r.x() + r.width() * 0.38, r.y() + r.height() * 0.36), r.height() * (0.21 if big else 0.18))
            cw = r.width() * (0.55 if big else 0.72)
            cloud(QRectF(r.right() - cw - 2 * s, r.y() + r.height() * (0.48 if big else 0.36), cw,
                         r.height() * (0.46 if big else 0.58)))
        elif kind == "cloudy":
            cloud(QRectF(r.x() + r.width() * 0.22, r.y() + r.height() * 0.06, r.width() * 0.66, r.height() * 0.5),
                  dark=True)
            cloud(QRectF(r.x() + r.width() * 0.06, r.y() + r.height() * 0.28, r.width() * 0.8, r.height() * 0.62))
        elif kind == "fog":
            cloud(QRectF(r.x() + r.width() * 0.16, r.y() + r.height() * 0.02, r.width() * 0.7, r.height() * 0.52),
                  dark=True)
            p.setPen(QPen(cloud_lo, 2.2 * s, Qt.SolidLine, Qt.RoundCap))
            for k in range(3):
                yy = r.y() + r.height() * (0.66 + 0.15 * k)
                p.drawLine(QPointF(r.x() + r.width() * (0.12 + 0.06 * (k % 2)), yy),
                           QPointF(r.right() - r.width() * (0.1 + 0.06 * ((k + 1) % 2)), yy))
        else:
            cr = QRectF(r.x() + r.width() * 0.1, r.y(), r.width() * 0.8, r.height() * 0.6)
            cloud(cr, dark=kind in ("thunder", "rain", "showers"))
            base = cr.bottom() + 2 * s
            if kind in ("rain", "showers", "drizzle"):
                p.setPen(QPen(QColor("#60a5fa"), 2 * s, Qt.SolidLine, Qt.RoundCap))
                n, ln = (3, 9) if kind != "drizzle" else (4, 4)
                for k in range(n):
                    xx = cr.x() + cr.width() * (0.25 + 0.5 * k / max(1, n - 1))
                    p.drawLine(QPointF(xx, base), QPointF(xx - 3 * s, base + ln * s))
            elif kind == "thunder":
                bx, by = cr.center().x(), base - 4 * s
                bolt = QPolygonF([QPointF(bx + 2 * s, by), QPointF(bx - 5 * s, by + 9 * s), QPointF(bx, by + 9 * s),
                                  QPointF(bx - 3 * s, by + 17 * s), QPointF(bx + 7 * s, by + 6 * s),
                                  QPointF(bx + 2 * s, by + 6 * s), QPointF(bx + 6 * s, by)])
                p.setPen(Qt.NoPen)
                p.setBrush(YELLOW)
                p.drawPolygon(bolt)
            else:   # snow / sleet
                p.setPen(Qt.NoPen)
                p.setBrush(QColor("#f8fafc") if kind == "snow" else QColor("#93c5fd"))
                for k in range(3):
                    xx = cr.x() + cr.width() * (0.25 + 0.25 * k)
                    p.drawEllipse(QPointF(xx, base + (4 if k % 2 else 9) * s), 2.2 * s, 2.2 * s)
        p.restore()

    def draw_sun_panel(self, p, r):
        s = self.s
        a = self.extras.astro or {}
        sun = a.get("sun") or {}
        x = r.x() + 14 * s
        rows = (("SUNRISE", sun.get("sunrise_12h") or "--", True), ("SUNSET", sun.get("sunset_12h") or "--", False))
        for k, (lab, val, up) in enumerate(rows):
            y = r.y() + 8 * s + k * 38 * s
            self.draw_horizon_sun(p, QRectF(x, y + 6 * s, 30 * s, 24 * s), up)
            self.text(p, QRectF(x + 38 * s, y, r.width() - 52 * s, 14 * s), lab, 10, MUTED, weight=QFont.DemiBold)
            self.text(p, QRectF(x + 38 * s, y + 12 * s, r.width() - 52 * s, 24 * s), val, 18, TXT, weight=QFont.DemiBold)
        if sun.get("day_length"):
            self.text(p, QRectF(x, r.bottom() - 17 * s, r.width() - 24 * s, 14 * s), f"Daylight {sun['day_length']}", 10,
                      DIM)

    def draw_horizon_sun(self, p, r, up):
        s = self.s
        p.save()
        hy = r.bottom() - 4 * s
        c = QPointF(r.center().x(), hy)
        rad = r.height() * 0.36
        p.setClipRect(QRectF(r.x() - 4 * s, r.y() - 4 * s, r.width() + 8 * s, hy - r.y() + 4 * s))
        p.setPen(QPen(QColor("#fbbf24"), 1.5 * s, Qt.SolidLine, Qt.RoundCap))
        for ang in (180, 225, 270, 315, 360):
            ar = math.radians(ang)
            p.drawLine(QPointF(c.x() + math.cos(ar) * rad * 1.3, c.y() + math.sin(ar) * rad * 1.3),
                       QPointF(c.x() + math.cos(ar) * rad * 1.7, c.y() + math.sin(ar) * rad * 1.7))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#fbbf24") if up else QColor("#fb923c"))
        p.drawEllipse(c, rad, rad)
        p.setClipping(False)
        p.setPen(QPen(MUTED, 1.5 * s, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(r.x(), hy), QPointF(r.right(), hy))
        # arrow up/down
        ax = r.right() + 2 * s
        col = GREEN if up else ORANGE
        p.setPen(QPen(col, 1.6 * s, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawLine(QPointF(ax, r.y() + 2 * s), QPointF(ax, hy - 3 * s))
        if up:
            p.drawPolyline(QPolygonF([QPointF(ax - 3 * s, r.y() + 5 * s), QPointF(ax, r.y() + 2 * s),
                                      QPointF(ax + 3 * s, r.y() + 5 * s)]))
        else:
            p.drawPolyline(QPolygonF([QPointF(ax - 3 * s, hy - 6 * s), QPointF(ax, hy - 3 * s),
                                      QPointF(ax + 3 * s, hy - 6 * s)]))
        p.restore()

    def draw_moon_panel(self, p, r):
        s = self.s
        moon = (self.extras.astro or {}).get("moon") or {}
        p.setPen(QPen(CARD_EDGE, 1))
        p.drawLine(QPointF(r.x(), r.y() + 14 * s), QPointF(r.x(), r.bottom() - 14 * s))
        if not moon:
            self.text(p, r, "moon n/a", 12, DIM, Qt.AlignCenter)
            return
        R = 25 * s
        c = QPointF(r.x() + 14 * s + R, r.center().y())
        self.draw_moon_icon(p, c, R, float(moon.get("illumination", 0)), bool(moon.get("waxing")))
        tx = c.x() + R + 12 * s
        tw = r.right() - tx - 8 * s
        self.text(p, QRectF(tx, r.y() + 8 * s, tw, 14 * s), "MOON", 10, MUTED, weight=QFont.DemiBold)
        name = moon.get("name", "--")
        p.setFont(self.font(14, QFont.DemiBold))
        if p.fontMetrics().horizontalAdvance(name) > tw:
            name = name.replace("Waxing ", "Wax. ").replace("Waning ", "Wan. ")
        self.text(p, QRectF(tx, r.y() + 22 * s, tw, 20 * s), name, 14, TXT, weight=QFont.DemiBold)
        self.text(p, QRectF(tx, r.y() + 42 * s, tw, 24 * s), f"{moon.get('illumination_pct', '--')}% lit", 18,
                  QColor("#f1ecd2"), weight=QFont.DemiBold)
        nxt = []
        if moon.get("next_new_label"):
            nxt.append(("New " + moon["next_new_label"], moon.get("next_new", "")))
        if moon.get("next_full_label"):
            nxt.append(("Full " + moon["next_full_label"], moon.get("next_full", "")))
        nxt.sort(key=lambda t: t[1])
        if nxt:
            self.text(p, QRectF(tx, r.bottom() - 19 * s, tw, 14 * s), "Next: " + nxt[0][0], 10, DIM)

    def draw_moon_icon(self, p, c, R, k, waxing):
        s = self.s
        p.save()
        glow = QRadialGradient(c, R * 1.35)
        glow.setColorAt(0.7, QColor(241, 236, 210, 40))
        glow.setColorAt(1, QColor(241, 236, 210, 0))
        p.setPen(Qt.NoPen)
        p.setBrush(glow)
        p.drawEllipse(c, R * 1.35, R * 1.35)
        p.setBrush(QColor("#191c14"))
        p.drawEllipse(c, R, R)
        k = max(0.0, min(1.0, k))
        if k > 0.005:
            circ = QRectF(c.x() - R, c.y() - R, 2 * R, 2 * R)
            tx = abs(1 - 2 * k) * R
            ell = QRectF(c.x() - tx, c.y() - R, 2 * tx, 2 * R)
            lit_sweep = -180 if waxing else 180
            if k < 0.5:
                term_sweep = 180 if waxing else -180
            else:
                term_sweep = -180 if waxing else 180
            path = QPainterPath(QPointF(c.x(), c.y() - R))
            path.arcTo(circ, 90, lit_sweep)
            path.arcTo(ell, 270, term_sweep)
            path.closeSubpath()
            g = QRadialGradient(QPointF(c.x() + (R * 0.3 if waxing else -R * 0.3), c.y() - R * 0.3), R * 1.4)
            g.setColorAt(0, QColor("#fffbea"))
            g.setColorAt(1, QColor("#d9d2b0"))
            p.fillPath(path, QBrush(g))
        p.setPen(QPen(QColor(228, 199, 154, 115), 1))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(c, R, R)
        p.restore()

    def draw_demo_banner(self, p, W, H):
        s = self.s
        p.save()
        p.translate(W / 2, H / 2)
        p.rotate(-18)
        self.text(p, QRectF(-W, -60 * s, 2 * W, 120 * s), "DEMO DATA", 110, QColor(250, 204, 21, 38),
                  Qt.AlignCenter, QFont.Black)
        p.restore()
        band = QRectF(0, H - 22 * s, W, 22 * s)
        p.fillRect(band, QColor(250, 204, 21, 220))
        self.text(p, band, "DEMO DATA — synthetic sample values, not real station readings", 13, QColor("#1f2937"),
                  Qt.AlignCenter, QFont.Bold)


def main():
    ap = argparse.ArgumentParser(description="Ranch Weather desktop GUI")
    ap.add_argument("--data-dir", default=str(Path.home() / "ranch-bridge" / "xbee-weather" / "data"))
    ap.add_argument("--fullscreen", action="store_true")
    ap.add_argument("--demo", action="store_true", help="synthetic sample data (labelled DEMO)")
    ap.add_argument("--screenshot", help="render to PNG and exit")
    ap.add_argument("--size", default="1024x600")
    ap.add_argument("--alerts-file", help="testing: sample /api/alerts JSON instead of the web service")
    ap.add_argument("--minimize-alert", action="store_true", help="testing: screenshot with the alert minimized")
    args = ap.parse_args()

    import os
    if not os.environ.get("QT_QPA_PLATFORM") and os.environ.get("WAYLAND_DISPLAY"):
        os.environ["QT_QPA_PLATFORM"] = "wayland;xcb"      # Pi OS labwc: native Wayland, fall back to Xwayland
    app = QApplication(sys.argv[:1])
    app.setApplicationName("Ranch Weather")
    w = Dashboard(DataSource(Path(args.data_dir).expanduser(), args.demo))
    if args.alerts_file:
        w.extras.alerts_file = args.alerts_file
        w.extras._fetch_alerts()
        w.alert_ov.update_alerts(w.extras.alerts)
    if args.screenshot:
        wd, ht = (int(x) for x in args.size.lower().split("x"))
        w.resize(wd, ht)
        w.show()

        def snap():
            if args.minimize_alert:
                w.alert_ov.minimize()
                w.repaint()
            ok = w.grab().save(args.screenshot, "PNG")
            print(("saved " if ok else "FAILED ") + args.screenshot, flush=True)
            app.exit(0 if ok else 1)
        QTimer.singleShot(2500, snap)  # allow the forecast fetch thread to finish
    elif args.fullscreen:
        w.showFullScreen()
    else:
        w.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
