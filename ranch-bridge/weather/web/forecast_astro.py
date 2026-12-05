#!/usr/bin/env python3
"""Forecast + sun/moon helpers for the ranch weather display (stdlib only).

- 5-day forecast: Open-Meteo (no key), NWS api.weather.gov as fallback.
  Cached on disk (~/weather/forecast_cache.json); last good data is kept when offline.
- Sunrise/sunset: NOAA solar algorithm, computed locally (no network).
- Moon phase / illumination: Meeus (Astronomical Algorithms, ch. 48) low-precision, computed locally.

Location: set RANCH_LAT / RANCH_LON in the environment (decimal degrees).
"""
from __future__ import annotations

import json
import math
import os
import tempfile
import threading
import time
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import os
LAT, LON = float(os.environ.get("RANCH_LAT", "35.0")), float(os.environ.get("RANCH_LON", "-97.0"))   # EXAMPLE values: set your own
TZ = ZoneInfo("America/Chicago")
USER_AGENT = "ranch-bridge RANCH you@example.com"
CACHE_PATH = Path.home() / "weather" / "forecast_cache.json"
REFRESH_OK_S = 30 * 60        # refresh interval after a good fetch
REFRESH_FAIL_S = 5 * 60       # retry interval after a failed fetch
STALE_AFTER_S = 6 * 3600      # flag forecast as stale after this long without a good fetch
DAYS = 5

DIRS16 = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"]


def compass(deg):
    if deg is None:
        return None
    return DIRS16[int((float(deg) % 360) / 22.5 + 0.5) % 16]


def fmt_time12(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return dt.astimezone(TZ).strftime("%I:%M %p").lstrip("0")


# ------------------------------------------------------------------ WMO weather codes -> (condition, icon)
WMO = {
    0: ("Clear", "clear"), 1: ("Mostly clear", "mostly_clear"), 2: ("Partly cloudy", "partly_cloudy"),
    3: ("Cloudy", "cloudy"), 45: ("Fog", "fog"), 48: ("Freezing fog", "fog"),
    51: ("Light drizzle", "drizzle"), 53: ("Drizzle", "drizzle"), 55: ("Heavy drizzle", "drizzle"),
    56: ("Frz drizzle", "sleet"), 57: ("Frz drizzle", "sleet"),
    61: ("Light rain", "rain"), 63: ("Rain", "rain"), 65: ("Heavy rain", "rain"),
    66: ("Freezing rain", "sleet"), 67: ("Freezing rain", "sleet"),
    71: ("Light snow", "snow"), 73: ("Snow", "snow"), 75: ("Heavy snow", "snow"), 77: ("Snow grains", "snow"),
    80: ("Showers", "showers"), 81: ("Showers", "showers"), 82: ("Heavy showers", "showers"),
    85: ("Snow showers", "snow"), 86: ("Snow showers", "snow"),
    95: ("T-storms", "thunder"), 96: ("T-storms, hail", "thunder"), 99: ("T-storms, hail", "thunder"),
}


def nws_icon(short: str) -> str:
    s = (short or "").lower()
    if "thunder" in s or "t-storm" in s:
        return "thunder"
    if "snow" in s or "flurr" in s or "blizzard" in s:
        return "snow"
    if "sleet" in s or "freezing" in s or "ice" in s:
        return "sleet"
    if "shower" in s:
        return "showers"
    if "drizzle" in s:
        return "drizzle"
    if "rain" in s:
        return "rain"
    if "fog" in s or "haze" in s or "smoke" in s:
        return "fog"
    if "partly" in s or "mostly sunny" in s or "mostly clear" in s:
        return "partly_cloudy" if "partly" in s else "mostly_clear"
    if "cloudy" in s or "overcast" in s:
        return "cloudy"
    if "sunny" in s or "clear" in s:
        return "clear"
    return "partly_cloudy"


def _get_json(url: str, timeout: float = 15.0):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/geo+json, application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def fetch_open_meteo() -> list[dict]:
    url = ("https://api.open-meteo.com/v1/forecast"
           f"?latitude={LAT:.4f}&longitude={LON:.4f}"
           "&daily=weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,"
           "precipitation_sum,wind_speed_10m_max,wind_gusts_10m_max,wind_direction_10m_dominant,sunrise,sunset"
           "&temperature_unit=fahrenheit&wind_speed_unit=mph&precipitation_unit=inch"
           "&timezone=America%2FChicago&forecast_days=7")
    d = _get_json(url)["daily"]
    out = []
    for i, ds in enumerate(d["time"]):
        code = d["weather_code"][i]
        cond, icon = WMO.get(int(code) if code is not None else -1, ("--", "partly_cloudy"))
        out.append({
            "date": ds,
            "hi": _r(d["temperature_2m_max"][i]), "lo": _r(d["temperature_2m_min"][i]),
            "pop": _r(d["precipitation_probability_max"][i]),
            "precip_in": d["precipitation_sum"][i],
            "wind_mph": _r(d["wind_speed_10m_max"][i]), "gust_mph": _r(d["wind_gusts_10m_max"][i]),
            "wind_dir": compass(d["wind_direction_10m_dominant"][i]),
            "code": code, "cond": cond, "icon": icon,
            "sunrise": d["sunrise"][i], "sunset": d["sunset"][i],
        })
    return out


def fetch_nws() -> list[dict]:
    pts = _get_json(f"https://api.weather.gov/points/{LAT:.4f},{LON:.4f}")
    fc = _get_json(pts["properties"]["forecast"])
    days: dict[str, dict] = {}
    for per in fc["properties"]["periods"]:
        st = datetime.fromisoformat(per["startTime"]).astimezone(TZ)
        ds = st.date().isoformat()
        if not per["isDaytime"] and st.hour < 6:      # overnight period belongs to the previous evening
            ds = (st.date() - timedelta(days=1)).isoformat()
        day = days.setdefault(ds, {"date": ds, "hi": None, "lo": None, "pop": None, "precip_in": None,
                                   "wind_mph": None, "gust_mph": None, "wind_dir": None, "code": None,
                                   "cond": None, "icon": None})
        t = per.get("temperature")
        if per.get("temperatureUnit") == "C" and t is not None:
            t = t * 9 / 5 + 32
        pop = (per.get("probabilityOfPrecipitation") or {}).get("value")
        if pop is not None:
            day["pop"] = max(day["pop"] or 0, pop)
        ws = [int(x) for x in "".join(c if c.isdigit() else " " for c in per.get("windSpeed", "")).split()]
        if ws:
            day["wind_mph"] = max(day["wind_mph"] or 0, max(ws))
        if per["isDaytime"]:
            day["hi"] = _r(t)
            day["cond"] = (per.get("shortForecast") or "")[:28]
            day["icon"] = nws_icon(per.get("shortForecast"))
            day["wind_dir"] = per.get("windDirection")
        else:
            day["lo"] = _r(t)
            if day["cond"] is None:
                day["cond"] = (per.get("shortForecast") or "")[:28]
                day["icon"] = nws_icon(per.get("shortForecast"))
                day["wind_dir"] = per.get("windDirection")
    return [days[k] for k in sorted(days)]


def _r(v):
    return None if v is None else int(round(float(v)))


# ------------------------------------------------------------------ forecast cache / refresher
class ForecastCache:
    def __init__(self, path: Path = CACHE_PATH):
        self.path = path
        self.lock = threading.Lock()
        self.data: dict | None = None
        self.last_attempt = 0.0
        self.last_error: str | None = None
        try:
            self.data = json.loads(self.path.read_text())
        except Exception:  # noqa: BLE001
            self.data = None

    def refresh(self) -> bool:
        self.last_attempt = time.time()
        errors = []
        for name, fn in (("open-meteo", fetch_open_meteo), ("nws", fetch_nws)):
            try:
                days = fn()
                if len([d for d in days if d.get("hi") is not None or d.get("lo") is not None]) < 3:
                    raise ValueError("too few days")
                data = {"source": name, "fetched_at": time.time(), "lat": LAT, "lon": LON, "days": days}
                with self.lock:
                    self.data = data
                    self.last_error = None
                self._save(data)
                return True
            except Exception as e:  # noqa: BLE001
                errors.append(f"{name}: {e}")
        with self.lock:
            self.last_error = "; ".join(errors)
        return False

    def _save(self, data):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=str(self.path.parent), prefix=".forecast_", suffix=".json")
            with os.fdopen(fd, "w") as f:
                json.dump(data, f)
            os.chmod(tmp, 0o644)
            os.replace(tmp, self.path)
        except OSError:
            pass

    def payload(self) -> dict:
        with self.lock:
            data = self.data
            err = self.last_error
        today = datetime.now(TZ).date()
        if not data:
            return {"ok": False, "error": err or "forecast unavailable", "days": []}
        days = []
        for d in data.get("days", []):
            try:
                dd = date.fromisoformat(d["date"])
            except Exception:  # noqa: BLE001
                continue
            if dd < today:
                continue
            item = dict(d)
            item["dow"] = "Today" if dd == today else dd.strftime("%a")
            item["label"] = dd.strftime("%a %b %-d")
            days.append(item)
        days = days[:DAYS]
        age = time.time() - float(data.get("fetched_at", 0))
        return {"ok": bool(days), "source": data.get("source"), "fetched_at": data.get("fetched_at"),
                "fetched_at_local": datetime.fromtimestamp(float(data.get("fetched_at", 0)), TZ).strftime("%a %-I:%M %p"),
                "age_s": int(age), "stale": age > STALE_AFTER_S, "error": err, "days": days}

    def run_forever(self, stop: threading.Event | None = None):
        stop = stop or threading.Event()
        while not stop.is_set():
            ok_age = time.time() - float((self.data or {}).get("fetched_at", 0))
            if self.data is None or ok_age >= REFRESH_OK_S:
                ok = self.refresh()
                wait = REFRESH_OK_S if ok else REFRESH_FAIL_S
            else:
                wait = REFRESH_OK_S - ok_age
            stop.wait(max(30.0, wait))

    def start_background(self):
        t = threading.Thread(target=self.run_forever, name="forecast-refresh", daemon=True)
        t.start()
        return t


# ------------------------------------------------------------------ astronomy
def julian_day(dt: datetime) -> float:
    return dt.astimezone(timezone.utc).timestamp() / 86400.0 + 2440587.5


def _sun_event(d: date, rising: bool, zenith: float = 90.833):
    """NOAA sunrise/sunset (UTC datetime) for local calendar date d; None if no event."""
    # iterate twice using the event time estimate for better accuracy
    noon_local = datetime(d.year, d.month, d.day, 12, 0, tzinfo=TZ)
    t_est = noon_local
    for _ in range(3):
        jd = julian_day(t_est)
        T = (jd - 2451545.0) / 36525.0
        L0 = (280.46646 + T * (36000.76983 + 0.0003032 * T)) % 360
        M = 357.52911 + T * (35999.05029 - 0.0001537 * T)
        e = 0.016708634 - T * (0.000042037 + 0.0000001267 * T)
        Mr = math.radians(M)
        C = (math.sin(Mr) * (1.914602 - T * (0.004817 + 0.000014 * T)) + math.sin(2 * Mr) * (0.019993 - 0.000101 * T)
             + math.sin(3 * Mr) * 0.000289)
        true_long = L0 + C
        omega = 125.04 - 1934.136 * T
        lam = true_long - 0.00569 - 0.00478 * math.sin(math.radians(omega))
        eps0 = 23 + (26 + (21.448 - T * (46.815 + T * (0.00059 - T * 0.001813))) / 60) / 60
        eps = eps0 + 0.00256 * math.cos(math.radians(omega))
        decl = math.asin(math.sin(math.radians(eps)) * math.sin(math.radians(lam)))
        y = math.tan(math.radians(eps / 2)) ** 2
        L0r = math.radians(L0)
        eqt = 4 * math.degrees(y * math.sin(2 * L0r) - 2 * e * math.sin(Mr) + 4 * e * y * math.sin(Mr) * math.cos(2 * L0r)
                               - 0.5 * y * y * math.sin(4 * L0r) - 1.25 * e * e * math.sin(2 * Mr))   # minutes
        lat = math.radians(LAT)
        cos_ha = math.cos(math.radians(zenith)) / (math.cos(lat) * math.cos(decl)) - math.tan(lat) * math.tan(decl)
        if cos_ha > 1 or cos_ha < -1:
            return None
        ha = math.degrees(math.acos(cos_ha))
        solar_noon_utc_min = 720 - 4 * LON - eqt
        ev_min = solar_noon_utc_min + (-4 * ha if rising else 4 * ha)
        t_new = datetime(d.year, d.month, d.day, tzinfo=timezone.utc) + timedelta(minutes=ev_min)
        # make sure the event lands on the requested local date (UTC rollover for evening events)
        if t_new.astimezone(TZ).date() < d:
            t_new += timedelta(days=1)
        elif t_new.astimezone(TZ).date() > d:
            t_new -= timedelta(days=1)
        t_est = t_new
    return t_est


def sun_times(d: date | None = None) -> dict:
    d = d or datetime.now(TZ).date()
    rise, sset = _sun_event(d, True), _sun_event(d, False)
    out = {"date": d.isoformat(),
           "sunrise": rise.astimezone(TZ).isoformat() if rise else None,
           "sunset": sset.astimezone(TZ).isoformat() if sset else None,
           "sunrise_12h": fmt_time12(rise), "sunset_12h": fmt_time12(sset)}
    if rise and sset:
        mins = int(round((sset - rise).total_seconds() / 60))
        out["day_length"] = f"{mins // 60}h {mins % 60:02d}m"
    return out


SYNODIC = 29.530588853


def _moon_elong_illum(jd: float):
    """(elongation deg 0..360 east of sun, illuminated fraction 0..1) — Meeus ch. 48 (eq. 48.4)."""
    T = (jd - 2451545.0) / 36525.0
    D = 297.8501921 + 445267.1114034 * T - 0.0018819 * T * T + T ** 3 / 545868 - T ** 4 / 113065000
    M = 357.5291092 + 35999.0502909 * T - 0.0001536 * T * T + T ** 3 / 24490000
    Mp = 134.9633964 + 477198.8675055 * T + 0.0087414 * T * T + T ** 3 / 69699 - T ** 4 / 14712000
    rad = math.radians
    i = (180 - D - 6.289 * math.sin(rad(Mp)) + 2.100 * math.sin(rad(M)) - 1.274 * math.sin(rad(2 * D - Mp))
         - 0.658 * math.sin(rad(2 * D)) - 0.214 * math.sin(rad(2 * Mp)) - 0.110 * math.sin(rad(D)))
    k = (1 + math.cos(rad(i))) / 2
    elong = (180 - i) % 360
    return elong, k


def _next_phase(jd0: float, target: float) -> float:
    """JD of the next time elongation crosses target (0=new, 180=full)."""
    step = 1 / 24
    def f(jd):
        return ((_moon_elong_illum(jd)[0] - target + 180) % 360) - 180
    prev = f(jd0)
    jd = jd0
    for _ in range(int(31 / step)):
        jd += step
        cur = f(jd)
        if prev < 0 <= cur and cur - prev < 90:
            a, b = jd - step, jd
            for _ in range(30):
                mid = (a + b) / 2
                if f(mid) < 0:
                    a = mid
                else:
                    b = mid
            return (a + b) / 2
        prev = cur
    return jd0


def _jd_to_local(jd: float) -> datetime:
    return datetime.fromtimestamp((jd - 2440587.5) * 86400.0, tz=timezone.utc).astimezone(TZ)


def moon_phase(when: datetime | None = None) -> dict:
    when = when or datetime.now(TZ)
    jd = julian_day(when)
    elong, k = _moon_elong_illum(jd)
    waxing = elong < 180
    win = 12.2   # ~1 day either side of an exact primary phase
    if elong < win or elong > 360 - win:
        name = "New Moon"
    elif abs(elong - 90) < win:
        name = "First Quarter"
    elif abs(elong - 180) < win:
        name = "Full Moon"
    elif abs(elong - 270) < win:
        name = "Last Quarter"
    elif elong < 90:
        name = "Waxing Crescent"
    elif elong < 180:
        name = "Waxing Gibbous"
    elif elong < 270:
        name = "Waning Gibbous"
    else:
        name = "Waning Crescent"
    nn, nf = _jd_to_local(_next_phase(jd, 0.0)), _jd_to_local(_next_phase(jd, 180.0))
    return {"name": name, "illumination_pct": round(k * 100), "illumination": round(k, 4),
            "elongation_deg": round(elong, 1), "age_days": round(elong / 360 * SYNODIC, 1), "waxing": waxing,
            "next_new": nn.isoformat(), "next_new_label": nn.strftime("%b %-d"),
            "next_full": nf.isoformat(), "next_full_label": nf.strftime("%b %-d"),
            "computed_at": when.astimezone(TZ).isoformat()}


def astro(d: date | None = None) -> dict:
    now = datetime.now(TZ)
    d = d or now.date()
    when = now if d == now.date() else datetime(d.year, d.month, d.day, 21, 0, tzinfo=TZ)
    return {"date": d.isoformat(), "tz": "America/Chicago", "lat": LAT, "lon": LON,
            "sun": sun_times(d), "moon": moon_phase(when)}


if __name__ == "__main__":
    import sys
    print(json.dumps(astro(), indent=1))
    if "--fetch" in sys.argv:
        c = ForecastCache(Path(tempfile.gettempdir()) / "fc_test.json")
        print("refresh ok:", c.refresh(), c.last_error)
        print(json.dumps(c.payload(), indent=1))
        print(json.dumps(fetch_nws()[:6], indent=1))
