#!/usr/bin/env python3
"""Pick the ranch outdoor temperature that is closer to the nearest NWS observation station (set NWS_STATION_ID).

Compares the unadjusted BeagleBone reading (~/weather/latest.json, same as /api/current)
and the backup DS18B20 comparator at BACKUP_THERMO_IP (with the display offset of -7.2°F)
against the latest NWS station observation. Writes ~/weather/temp_selected.json for the web
dashboard and HMI headline temperature. Does not change ingest, /api/current, MQTT,
history, or failover for other fields.

Run as a systemd service (ranch-temp-selector.service) or once with --once.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("America/Chicago")

NWS_STATION = os.environ.get("NWS_STATION_ID", "KXXX")   # ICAO id of the nearest NWS station
NWS_URL = f"https://api.weather.gov/stations/{NWS_STATION}/observations/latest"
NWS_UA = "RanchWeatherSelector/1.0 (RANCH; you@example.com)"
NWS_POLL_S = 600              # fetch NWS station about every 10 minutes
SELECT_S = 30                 # re-compare live sensors this often, reusing the NWS cache
NWS_STALE_S = 90 * 60         # observation older than 90 min is not used for a new pick
LAST_CHOICE_MAX_S = 3 * 3600  # keep the last NWS-based source at most a few hours
BEAGLE_ONLINE_S = 180         # same staleness rule as the HMI / web main link
COMPARATOR_ONLINE_S = 120     # same as BACKUP_MAX_AGE_S
BACKUP_URL = "http://BACKUP_THERMO_IP/json"
BACKUP_TIMEOUT_S = 4
BACKUP_VALID_F = (-40.0, 140.0)
# Software calibration for the backup DS18B20 only. Corrected tempf = raw + offset.
# -7.2°F, matched to the NWS station 24.8°F on Nov 25, 2026. Does not affect the BeagleBone/main station.
BACKUP_TEMP_OFFSET_F = -7.2

LATEST_JSON = Path.home() / "weather" / "latest.json"
OUT_JSON = Path.home() / "weather" / "temp_selected.json"
NWS_CACHE = Path.home() / "weather" / "nws_cache.json"


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_ts(value) -> datetime | None:
    if not value:
        return None
    try:
        t = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return t if t.tzinfo else t.replace(tzinfo=timezone.utc)
    except Exception:  # noqa: BLE001
        return None


def _age_s(ts: datetime | None) -> float | None:
    if ts is None:
        return None
    return max(0.0, (_utc_now() - ts).total_seconds())


def _to_f(value, unit: str | None) -> float | None:
    if not isinstance(value, (int, float)):
        return None
    u = (unit or "").lower()
    if "degc" in u or u.endswith(":c") or u == "celsius" or u == "c":
        return float(value) * 9.0 / 5.0 + 32.0
    return float(value)


def _atomic_write(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(obj, indent=2, allow_nan=False) + "\n"
    fd, tmp = tempfile.mkstemp(prefix=".tmp-temp-selected-", dir=str(path.parent), text=True)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        os.chmod(path, 0o644)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _load_json(path: Path) -> dict | None:
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else None
    except Exception:  # noqa: BLE001
        return None


def read_beaglebone() -> tuple[float | None, float | None, str | None]:
    """Return (tempf, age_s, error). tempf is the unadjusted /api/current value."""
    obj = _load_json(LATEST_JSON)
    if not obj:
        return None, None, "no latest.json"
    t = obj.get("tempf")
    if not isinstance(t, (int, float)):
        return None, _age_s(_parse_ts(obj.get("ts"))), "no tempf"
    age = _age_s(_parse_ts(obj.get("ts")))
    return round(float(t), 1), None if age is None else round(age), None


def read_comparator() -> tuple[float | None, float | None, str | None]:
    """Fetch the .172 DS18B20 and apply BACKUP_TEMP_OFFSET_F. Returns (tempf, age_s, error)."""
    import time as _time
    t0 = _time.time()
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
        tempf = round(raw + BACKUP_TEMP_OFFSET_F, 1)
        age = max(0.0, _time.time() - t0)
        return tempf, round(age), None
    except Exception as e:  # noqa: BLE001
        return None, None, (str(e)[:120] or "unreachable")


def fetch_nws(timeout: int = 15) -> dict:
    """Return a cache record. On failure, caller should keep the previous cache."""
    req = urllib.request.Request(
        NWS_URL,
        headers={"User-Agent": NWS_UA, "Accept": "application/geo+json, application/ld+json, application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        body = json.loads(r.read().decode("utf-8"))
    props = body.get("properties") if isinstance(body, dict) else None
    if not isinstance(props, dict):
        raise ValueError("no properties in NWS response")
    temp = props.get("temperature") or {}
    if not isinstance(temp, dict):
        temp = {}
    tempf = _to_f(temp.get("value"), temp.get("unitCode"))
    obs = _parse_ts(props.get("timestamp"))
    if tempf is None:
        raise ValueError("NWS observation has no temperature")
    if obs is None:
        raise ValueError("NWS observation has no timestamp")
    rec = {
        "ok": True,
        "nws_tempf": round(float(tempf), 1),
        "nws_obs_time": obs.astimezone(timezone.utc).isoformat(),
        "nws_obs_time_local": obs.astimezone(TZ).strftime("%Y-%m-%d %-I:%M %p %Z").replace(" 0", " "),
        "nws_station": NWS_STATION,
        "nws_text": props.get("textDescription"),
        "fetched_at": _utc_now().isoformat(),
        "error": None,
    }
    return rec


class Selector:
    def __init__(self):
        self.nws = _load_json(NWS_CACHE) or {}
        self.last = _load_json(OUT_JSON) or {}
        self._nws_next = 0.0

    def refresh_nws(self, force: bool = False) -> None:
        now = time.time()
        if not force and now < self._nws_next:
            return
        try:
            rec = fetch_nws()
            self.nws = rec
            _atomic_write(NWS_CACHE, rec)
            self._nws_next = now + NWS_POLL_S
            print(f"nws ok {rec['nws_tempf']}F obs={rec['nws_obs_time_local']}", flush=True)
        except Exception as e:  # noqa: BLE001
            err = str(e)[:200]
            if self.nws:
                self.nws["error"] = err
            else:
                self.nws = {"ok": False, "error": err, "nws_tempf": None, "nws_obs_time": None, "nws_station": NWS_STATION}
            self._nws_next = now + min(NWS_POLL_S, 120)
            print(f"nws fetch failed: {err}", flush=True)

    def nws_view(self) -> dict:
        rec = dict(self.nws or {})
        obs = _parse_ts(rec.get("nws_obs_time"))
        age = _age_s(obs)
        rec["nws_age_s"] = None if age is None else round(age)
        rec["nws_stale"] = age is None or age > NWS_STALE_S or rec.get("nws_tempf") is None
        rec["nws_usable"] = (not rec["nws_stale"]) and isinstance(rec.get("nws_tempf"), (int, float))
        return rec

    def choose(self) -> dict:
        b_temp, b_age, b_err = read_beaglebone()
        c_temp, c_age, c_err = read_comparator()
        b_on = b_temp is not None and b_age is not None and b_age <= BEAGLE_ONLINE_S
        c_on = c_temp is not None and (c_age is None or c_age <= COMPARATOR_ONLINE_S)
        nws = self.nws_view()
        now = time.time()

        sensors = {}
        if b_on:
            sensors["beaglebone"] = b_temp
        if c_on:
            sensors["comparator"] = c_temp

        selected_source = None
        selected_tempf = None
        reason = ""
        fallback = False
        choice_made_at = now

        if not sensors:
            # Nothing online: republish last file as stale if we have one, else empty.
            reason = "no sensors online"
            fallback = True
            out = self._base(b_temp, b_age, b_err, b_on, c_temp, c_age, c_err, c_on, nws)
            if isinstance(self.last.get("selected_tempf"), (int, float)) and self.last.get("selected_source"):
                last_age = now - float(self.last.get("written_at") or 0)
                if last_age <= LAST_CHOICE_MAX_S:
                    out.update(
                        ok=True,
                        selected_tempf=self.last["selected_tempf"],
                        selected_source=self.last["selected_source"],
                        reason="no sensors online, keeping last reading",
                        fallback=True,
                        choice_made_at=self.last.get("choice_made_at"),
                    )
                    return out
            out.update(ok=False, error=reason, selected_tempf=None, selected_source=None, fallback=True)
            return out

        if len(sensors) == 1:
            selected_source, selected_tempf = next(iter(sensors.items()))
            reason = f"only {selected_source} online"
        elif nws.get("nws_usable"):
            nws_t = float(nws["nws_tempf"])
            # Closer to NWS wins; exact tie -> lower reading (sun heating only pushes values up).
            ranked = sorted(sensors.items(), key=lambda kv: (abs(kv[1] - nws_t), kv[1]))
            selected_source, selected_tempf = ranked[0]
            d0 = abs(ranked[0][1] - nws_t)
            d1 = abs(ranked[1][1] - nws_t)
            if d0 == d1:
                reason = "tie vs NWS, lower reading (sun heating)"
            else:
                reason = "closer to NWS station"
        else:
            fallback = True
            last_src = self.last.get("selected_source")
            last_at = float(self.last.get("choice_made_at") or 0)
            keepable = (
                last_src in sensors
                and last_at > 0
                and (now - last_at) <= LAST_CHOICE_MAX_S
            )
            if keepable:
                selected_source = last_src
                selected_tempf = sensors[last_src]
                reason = "NWS stale or unavailable, keeping last choice"
                choice_made_at = last_at  # cap is from the original NWS-based pick
            else:
                # Default to the lower of the two (sun heating only pushes readings up).
                selected_source, selected_tempf = min(sensors.items(), key=lambda kv: kv[1])
                reason = "NWS stale or unavailable, default to lower reading"

        out = self._base(b_temp, b_age, b_err, b_on, c_temp, c_age, c_err, c_on, nws)
        out.update(
            ok=True,
            selected_tempf=selected_tempf,
            selected_source=selected_source,
            reason=reason,
            fallback=fallback,
            choice_made_at=choice_made_at,
        )
        if nws.get("nws_usable") and nws.get("nws_tempf") is not None:
            nws_t = float(nws["nws_tempf"])
            out["delta_beaglebone"] = None if b_temp is None else round(b_temp - nws_t, 1)
            out["delta_comparator"] = None if c_temp is None else round(c_temp - nws_t, 1)
        return out

    def _base(self, b_temp, b_age, b_err, b_on, c_temp, c_age, c_err, c_on, nws) -> dict:
        return {
            "ok": False,
            "written_at": time.time(),
            "ts": _utc_now().isoformat(),
            "selected_tempf": None,
            "selected_source": None,
            "beaglebone_tempf": b_temp,
            "beaglebone_online": b_on,
            "beaglebone_age_s": b_age,
            "beaglebone_error": b_err,
            "comparator_tempf": c_temp,
            "comparator_online": c_on,
            "comparator_age_s": c_age,
            "comparator_error": c_err,
            "nws_tempf": nws.get("nws_tempf"),
            "nws_obs_time": nws.get("nws_obs_time"),
            "nws_obs_time_local": nws.get("nws_obs_time_local"),
            "nws_station": nws.get("nws_station") or NWS_STATION,
            "nws_age_s": nws.get("nws_age_s"),
            "nws_stale": nws.get("nws_stale"),
            "nws_error": nws.get("error"),
            "delta_beaglebone": None,
            "delta_comparator": None,
            "reason": "",
            "fallback": False,
            "temp_offset_comparator_f": BACKUP_TEMP_OFFSET_F,
        }

    def cycle(self, force_nws: bool = False) -> dict:
        self.refresh_nws(force=force_nws)
        out = self.choose()
        _atomic_write(OUT_JSON, out)
        self.last = out
        print(
            f"selected {out.get('selected_source')} {out.get('selected_tempf')}F "
            f"(beagle={out.get('beaglebone_tempf')} comp={out.get('comparator_tempf')} "
            f"nws={out.get('nws_tempf')} stale={out.get('nws_stale')}) {out.get('reason')}",
            flush=True,
        )
        return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Select ranch headline temp vs NWS station")
    ap.add_argument("--once", action="store_true", help="run one cycle and exit")
    ap.add_argument("--interval", type=int, default=SELECT_S, help="seconds between sensor comparisons")
    args = ap.parse_args(argv)
    sel = Selector()
    if args.once:
        sel.cycle(force_nws=True)
        return 0 if sel.last.get("ok") else 1
    print(f"temp_selector started interval={args.interval}s nws_poll={NWS_POLL_S}s out={OUT_JSON}", flush=True)
    while True:
        try:
            sel.cycle()
        except Exception as e:  # noqa: BLE001
            print(f"cycle failed: {e}", flush=True)
        time.sleep(max(5, int(args.interval)))


if __name__ == "__main__":
    sys.exit(main())
