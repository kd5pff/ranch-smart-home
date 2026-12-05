#!/usr/bin/env python3
"""Publish ranch weather readings to Adafruit IO once a minute.

Reads the local weather-web API and POSTs one group batch per interval so
the free-plan rate limit (30 data points/min) is respected. Stale or
out-of-range values are skipped. The AIO key is read from config.env and
is never logged.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_CONFIG = SCRIPT_DIR / "config.env"
DEFAULT_WEATHER_URL = "http://127.0.0.1:8080/api/current"
DEFAULT_GROUP = "ranch-weather"
DEFAULT_INTERVAL_S = 60
DEFAULT_STALE_AFTER_S = 180
PA_TO_INHG = 3386.389
AIO_BASE = "https://io.adafruit.com/api/v2"

# Local API field candidates, first match wins.
FIELD_MAP = {
    "temperature": ("tempf", "temp_f", "temperature_f", "temperature"),
    "humidity": ("humidity",),
    "wind-speed": ("windspeedmph", "wind_speed_mph", "windspeed"),
    "wind-gust": ("windgustmph", "wind_gust_mph", "windgust"),
    "rain": ("dailyrainin", "daily_rain_in", "rainin"),
    "pressure": ("pressure_inhg", "barometer_inhg", "pressure"),
}

RANGES = {
    "temperature": (-60.0, 150.0),
    "humidity": (0.0, 100.0),
    "wind-speed": (0.0, 150.0),
    "wind-gust": (0.0, 150.0),
    "rain": (0.0, 30.0),
    "pressure": (25.0, 35.0),
}

PRECISION = {
    "temperature": 1,
    "humidity": 1,
    "wind-speed": 1,
    "wind-gust": 1,
    "rain": 2,
    "pressure": 2,
}


def log(msg: str) -> None:
    stamp = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")
    print(f"{stamp} {msg}", flush=True)


def load_config(path: Path) -> dict[str, str]:
    cfg: dict[str, str] = {}
    if not path.is_file():
        raise SystemExit(f"config file not found: {path}")
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        cfg[name.strip()] = value.strip().strip("'").strip('"')
    # Environment overrides, except we do not require the key in the env.
    for name in (
        "AIO_USERNAME",
        "AIO_KEY",
        "WEATHER_URL",
        "AIO_GROUP",
        "INTERVAL_S",
        "STALE_AFTER_S",
    ):
        if os.environ.get(name):
            cfg[name] = os.environ[name]
    if not cfg.get("AIO_USERNAME") or not cfg.get("AIO_KEY"):
        raise SystemExit("AIO_USERNAME and AIO_KEY must be set in config.env")
    return cfg


def first_number(data: dict[str, Any], keys: tuple[str, ...]) -> float | None:
    for key in keys:
        if key not in data or data[key] is None or data[key] == "":
            continue
        try:
            value = float(data[key])
        except (TypeError, ValueError):
            continue
        if value != value or value in (float("inf"), float("-inf")):
            continue
        return value
    return None


def pressure_inhg(data: dict[str, Any]) -> float | None:
    direct = first_number(data, FIELD_MAP["pressure"])
    if direct is not None:
        # If the value looks like pascals (typical ~100000), convert.
        if direct > 1000:
            return direct / PA_TO_INHG
        return direct
    pa = first_number(data, ("pressure_pa", "pressure_pascals"))
    if pa is not None:
        return pa / PA_TO_INHG
    return None


def parse_ts(data: dict[str, Any]) -> datetime | None:
    raw = data.get("ts") or data.get("timestamp") or data.get("time")
    if raw is None or raw == "":
        return None
    if isinstance(raw, (int, float)):
        # Seconds or milliseconds epoch
        epoch = float(raw)
        if epoch > 1e12:
            epoch /= 1000.0
        return datetime.fromtimestamp(epoch, tz=timezone.utc)
    text = str(raw).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def extract_feeds(data: dict[str, Any]) -> dict[str, float]:
    out: dict[str, float] = {}
    for feed_key, src_keys in FIELD_MAP.items():
        if feed_key == "pressure":
            value = pressure_inhg(data)
        else:
            value = first_number(data, src_keys)
        if value is None:
            continue
        lo, hi = RANGES[feed_key]
        if not (lo <= value <= hi):
            log(f"skip {feed_key}: {value} outside {lo}..{hi}")
            continue
        out[feed_key] = round(value, PRECISION[feed_key])
    return out


def fetch_weather(url: str, timeout: float = 15.0) -> dict[str, Any]:
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode())


def publish_group(
    username: str,
    aio_key: str,
    group: str,
    feeds: dict[str, float],
    created_at: datetime | None,
) -> list[dict[str, Any]]:
    body: dict[str, Any] = {
        "feeds": [{"key": key, "value": str(value)} for key, value in feeds.items()]
    }
    if created_at is not None:
        body["created_at"] = created_at.astimezone(timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )
    payload = json.dumps(body).encode()
    url = f"{AIO_BASE}/{username}/groups/{group}/data"
    req = urllib.request.Request(
        url,
        data=payload,
        method="POST",
        headers={
            "X-AIO-Key": aio_key,
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read().decode()
            return json.loads(raw) if raw else []
    except urllib.error.HTTPError as exc:
        err = exc.read().decode(errors="replace")[:300]
        raise RuntimeError(f"Adafruit IO HTTP {exc.code}: {err}") from None


def age_seconds(ts: datetime | None) -> float | None:
    if ts is None:
        return None
    return (datetime.now(timezone.utc) - ts.astimezone(timezone.utc)).total_seconds()


def publish_once(cfg: dict[str, str]) -> int:
    url = cfg.get("WEATHER_URL") or DEFAULT_WEATHER_URL
    group = cfg.get("AIO_GROUP") or DEFAULT_GROUP
    stale_after = int(cfg.get("STALE_AFTER_S") or DEFAULT_STALE_AFTER_S)
    try:
        data = fetch_weather(url)
    except Exception as exc:  # noqa: BLE001
        log(f"weather API error ({url}): {exc}")
        return 1
    if not isinstance(data, dict):
        log("weather API returned non-object JSON; skip")
        return 1
    if data.get("stale") is True:
        log("weather marked stale; skip publish")
        return 1
    ts = parse_ts(data)
    age = age_seconds(ts)
    if ts is None:
        log("weather payload missing timestamp; skip publish")
        return 1
    if age is not None and age > stale_after:
        log(f"weather stale ({int(age)}s old, limit {stale_after}s); skip publish")
        return 1
    if age is not None and age < -60:
        log(f"weather timestamp is {int(-age)}s in the future; skip publish")
        return 1

    feeds = extract_feeds(data)
    if not feeds:
        log("no in-range values to publish; skip")
        return 1
    try:
        result = publish_group(
            cfg["AIO_USERNAME"], cfg["AIO_KEY"], group, feeds, ts
        )
    except Exception as exc:  # noqa: BLE001
        log(f"publish failed: {exc}")
        return 1
    parts = [f"{k}={v}" for k, v in feeds.items()]
    n = len(result) if isinstance(result, list) else 0
    log(f"published {n} points to {group}: " + ", ".join(parts))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Publish ranch weather to Adafruit IO")
    parser.add_argument("--once", action="store_true", help="publish one batch and exit")
    parser.add_argument(
        "--config",
        default=str(DEFAULT_CONFIG),
        help="path to config.env (default: alongside this script)",
    )
    args = parser.parse_args()
    cfg = load_config(Path(args.config))
    if args.once:
        return publish_once(cfg)
    interval = int(cfg.get("INTERVAL_S") or DEFAULT_INTERVAL_S)
    log(f"starting publisher every {interval}s (ctrl-c to stop)")
    while True:
        publish_once(cfg)
        time.sleep(max(5, interval))


if __name__ == "__main__":
    sys.exit(main())
