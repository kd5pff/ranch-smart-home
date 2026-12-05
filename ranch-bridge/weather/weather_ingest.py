#!/usr/bin/env python3
"""Read SparkFun WeatherStation_Efficient CSV from serial and/or BeagleBone UDP.

BeagleBone (UDP :4211) is the primary feed when fresh. The existing D1 mini
path (legacy PTY via wx-wifi-tty) is kept as a comparator and automatic
failover if BeagleBone data is older than --failover-s (default 180).
Publishes MQTT + latest.json + SQLite history for the selected source only.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import queue
import socket
import sqlite3
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

FIELDS = [
    "winddir",
    "windspeedmph",
    "windgustmph",
    "windgustdir",
    "windspdmph_avg2m",
    "winddir_avg2m",
    "windgustmph_10m",
    "windgustdir_10m",
    "humidity",
    "tempf",
    "rainin",
    "dailyrainin",
    "pressure_pa",
    "batt_lvl",
    "light_lvl",
]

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

EXTRA_HISTORY_COLUMNS = ["tempf_raw", "source"]

DEFAULT_TEMP_OFFSET_F = 0.0
DEFAULT_FAILOVER_S = 180.0
DEFAULT_BBG_PORT = 4211


def apply_temp_offset(data: dict, offset_f: float) -> dict:
    """Keep the sensor value in tempf_raw and replace tempf with the calibrated value.

    Humidity is left untouched. This script computes no temperature-derived values
    (dew point / heat index / feels-like); downstream consumers derive from tempf.
    Applied only to the D1/Arduino path, not the BeagleBone BME280.
    """
    raw = data.get("tempf")
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        data["tempf_raw"] = raw
        data["tempf"] = round(raw + offset_f, 1)
        data["temp_offset_f"] = offset_f
    return data


class Rejected(Exception):
    """Line looked like station data but failed format or plausibility checks."""


LIMITS = {
    "winddir": (-1, 360),
    "windspeedmph": (0, 150),
    "windgustmph": (0, 150),
    "humidity": (0, 120),
    "tempf": (-30, 135),
    "rainin": (0, 10),
    "dailyrainin": (0, 30),
    "pressure_pa": (85000, 110000),
    "batt_lvl": (0, 20),
    "light_lvl": (0, 5),
}
# SI1145 visible counts on the BeagleBone; Arduino ALS-PT19 stays in 0-5 V.
BBG_LIGHT_LIMITS = (0, 200000)
SPEED_OVER_GUST_MAX = 15.0
TEMP_JUMP_MAX_F = 10.0
TEMP_JUMP_WINDOW_S = 120.0
TEMP_JUMP_REBASE_AFTER = 5
DROP_LOG = Path.home() / "weather" / "ingest_dropped.log"
DROP_LOG_MAX_BYTES = 5_000_000
SWITCH_LOG = Path.home() / "weather" / "source_switches.log"


def log_drop(reason: str, raw: str) -> None:
    try:
        if DROP_LOG.exists() and DROP_LOG.stat().st_size > DROP_LOG_MAX_BYTES:
            DROP_LOG.replace(DROP_LOG.with_name(DROP_LOG.name + ".1"))
        with DROP_LOG.open("a", encoding="utf-8") as fh:
            fh.write(f"{datetime.now(timezone.utc).isoformat()}\t{reason}\t{raw.strip()!r}\n")
    except Exception as e:
        print(f"drop log write failed: {e}", file=sys.stderr)


def log_switch(msg: str) -> None:
    line = f"{datetime.now(timezone.utc).isoformat()}\t{msg}"
    print(f"SOURCE {msg}", flush=True)
    try:
        SWITCH_LOG.parent.mkdir(parents=True, exist_ok=True)
        with SWITCH_LOG.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except Exception as e:
        print(f"switch log write failed: {e}", file=sys.stderr)


def parse_line(line: str) -> dict | None:
    """Return parsed dict, None for blank/comment lines, or raise Rejected for malformed lines."""
    line = line.strip()
    if not line or line.startswith("#"):
        return None
    parts = [p.strip() for p in line.split(",")]
    extras: dict[str, str] = {}
    core: list[str] = []
    for tok in parts:
        if "=" in tok:
            key, _, val = tok.partition("=")
            key = key.strip()
            if key and key[0].isalpha() and key.replace("_", "").isalnum():
                extras[key] = val.strip()
                continue
        core.append(tok)
    if len(core) != len(FIELDS):
        raise Rejected(f"field count {len(core)} != {len(FIELDS)}")
    out = {"ts": datetime.now(timezone.utc).isoformat()}
    for i, name in enumerate(FIELDS):
        tok = core[i]
        try:
            val = float(tok) if "." in tok else int(tok)
        except ValueError:
            raise Rejected(f"non-numeric {name}={tok!r}")
        if not math.isfinite(val):
            raise Rejected(f"non-finite {name}={tok!r}")
        out[name] = val
    def _ex(keys):
        for k in keys:
            if k in extras:
                try:
                    return float(extras[k])
                except ValueError:
                    return None
        return None
    uv = _ex(("uv", "uv_index"))
    vis = _ex(("vis",))
    ir = _ex(("ir",))
    if uv is not None:
        out["uv_index"] = uv
    if vis is not None:
        out["vis"] = vis
    if ir is not None:
        out["ir"] = ir
    return out


def check_plausible(data: dict, source: str | None = None) -> str | None:
    """Return a rejection reason, or None if the (calibrated) sample is plausible."""
    limits = dict(LIMITS)
    is_bbg = source == "beaglebone" or data.get("vis") is not None or data.get("uv_index") is not None
    if is_bbg:
        limits["light_lvl"] = BBG_LIGHT_LIMITS
        if data.get("vis") is None and isinstance(data.get("light_lvl"), (int, float)):
            data["vis"] = data["light_lvl"]
    for name, (lo, hi) in limits.items():
        v = data.get(name)
        if not isinstance(v, (int, float)) or v < lo or v > hi:
            return f"{name}={v} outside {lo}..{hi}"
    if data["windspeedmph"] > data["windgustmph"] + SPEED_OVER_GUST_MAX:
        return f"windspeedmph={data['windspeedmph']} >> windgustmph={data['windgustmph']}"
    return None


def choose_source(now: float, last_bbg, last_d1, failover_s: float):
    """Return (source_name, sample_dict) or (None, None). last_* is (unix, data) or None."""
    bbg_fresh = last_bbg is not None and (now - last_bbg[0]) <= failover_s
    d1_fresh = last_d1 is not None and (now - last_d1[0]) <= failover_s
    if bbg_fresh:
        return "beaglebone", last_bbg[1]
    if d1_fresh:
        return "d1", last_d1[1]
    return None, None


def _as_float(v) -> float | None:
    try:
        if v is None or v == "":
            return None
        return float(v)
    except (TypeError, ValueError):
        return None


def init_db(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=10)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    cols = ", ".join(f"{s} REAL" for s in HISTORY_SENSORS)
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS readings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts REAL NOT NULL,
            ts_iso TEXT,
            {cols}
        )
        """
    )
    existing = {r[1] for r in conn.execute("PRAGMA table_info(readings)")}
    for col in HISTORY_SENSORS:
        if col not in existing:
            conn.execute(f"ALTER TABLE readings ADD COLUMN {col} REAL")
    existing = {r[1] for r in conn.execute("PRAGMA table_info(readings)")}
    for col in EXTRA_HISTORY_COLUMNS:
        if col not in existing:
            typ = "TEXT" if col == "source" else "REAL"
            conn.execute(f"ALTER TABLE readings ADD COLUMN {col} {typ}")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_readings_ts ON readings(ts)")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS extremes (
            sensor TEXT PRIMARY KEY,
            min_val REAL,
            max_val REAL,
            min_ts REAL,
            max_ts REAL
        )
        """
    )
    conn.commit()
    return conn


def persist_sample(conn: sqlite3.Connection, data: dict, ts_unix: float) -> None:
    values = [_as_float(data.get(s)) for s in HISTORY_SENSORS]
    extra = []
    for s in EXTRA_HISTORY_COLUMNS:
        if s == "source":
            extra.append(data.get("source"))
        else:
            extra.append(_as_float(data.get(s)))
    all_cols = HISTORY_SENSORS + EXTRA_HISTORY_COLUMNS
    placeholders = ", ".join("?" for _ in all_cols)
    col_names = ", ".join(all_cols)
    conn.execute(
        f"INSERT INTO readings (ts, ts_iso, {col_names}) VALUES (?, ?, {placeholders})",
        [ts_unix, data.get("ts"), *values, *extra],
    )
    for sensor, val in zip(HISTORY_SENSORS, values):
        if val is None:
            continue
        row = conn.execute(
            "SELECT min_val, max_val, min_ts, max_ts FROM extremes WHERE sensor = ?",
            (sensor,),
        ).fetchone()
        if row is None:
            conn.execute(
                "INSERT INTO extremes (sensor, min_val, max_val, min_ts, max_ts) VALUES (?, ?, ?, ?, ?)",
                (sensor, val, val, ts_unix, ts_unix),
            )
        else:
            min_val, max_val, min_ts, max_ts = row
            new_min, new_max = min_val, max_val
            new_min_ts, new_max_ts = min_ts, max_ts
            if min_val is None or val < min_val:
                new_min, new_min_ts = val, ts_unix
            if max_val is None or val > max_val:
                new_max, new_max_ts = val, ts_unix
            if (new_min, new_max, new_min_ts, new_max_ts) != (min_val, max_val, min_ts, max_ts):
                conn.execute(
                    "UPDATE extremes SET min_val=?, max_val=?, min_ts=?, max_ts=? WHERE sensor=?",
                    (new_min, new_max, new_min_ts, new_max_ts, sensor),
                )
    conn.commit()


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, separators=(",", ":")) + "\n", encoding="utf-8")


def _age_payload(last, now: float) -> dict:
    if last is None:
        return {"fresh": False, "age_s": None, "data": None}
    age = round(now - last[0], 1)
    return {"fresh": True, "age_s": age, "data": last[1]}


def _serial_reader(port: str, baud: int, out_q: queue.Queue, stop: threading.Event,
                   offset_f: float) -> None:
    try:
        import serial
    except ImportError:
        print("pip install pyserial", file=sys.stderr)
        return
    ser = serial.Serial(port, baud, timeout=2)
    last_temp = None
    jump_rejects = 0
    while not stop.is_set():
        raw = ser.readline().decode("utf-8", errors="replace")
        try:
            data = parse_line(raw)
        except Rejected as e:
            log_drop(f"d1 {e}", raw)
            continue
        if not data:
            continue
        apply_temp_offset(data, offset_f)
        reason = check_plausible(data, source="d1")
        if reason:
            log_drop(f"d1 {reason}", raw)
            continue
        t_now = time.time()
        if last_temp is not None and t_now - last_temp[0] <= TEMP_JUMP_WINDOW_S:
            jump = abs(data["tempf"] - last_temp[1])
            if jump > TEMP_JUMP_MAX_F and jump_rejects < TEMP_JUMP_REBASE_AFTER:
                jump_rejects += 1
                log_drop(f"d1 tempf jump {last_temp[1]}->{data['tempf']}", raw)
                continue
        jump_rejects = 0
        last_temp = (t_now, data["tempf"])
        data["source"] = "d1"
        out_q.put(("d1", data))



def _tcp_reader(bind: str, port: int, out_q: queue.Queue, stop: threading.Event) -> None:
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((bind, port))
    srv.listen(5)
    srv.settimeout(1.0)
    print(f"listening for BeagleBone TCP on {bind}:{port}", flush=True)
    last_temp = None
    jump_rejects = 0

    def handle_line(raw: str):
        nonlocal last_temp, jump_rejects
        try:
            data = parse_line(raw)
        except Rejected as e:
            log_drop(f"beaglebone {e}", raw)
            return
        if not data:
            return
        data["tempf_raw"] = data.get("tempf")
        data["temp_offset_f"] = 0.0
        reason = check_plausible(data, source="beaglebone")
        if reason:
            log_drop(f"beaglebone {reason}", raw)
            return
        t_now = time.time()
        if last_temp is not None and t_now - last_temp[0] <= TEMP_JUMP_WINDOW_S:
            jump = abs(data["tempf"] - last_temp[1])
            if jump > TEMP_JUMP_MAX_F and jump_rejects < TEMP_JUMP_REBASE_AFTER:
                jump_rejects += 1
                log_drop(f"beaglebone tempf jump {last_temp[1]}->{data['tempf']}", raw)
                return
        jump_rejects = 0
        last_temp = (t_now, data["tempf"])
        data["source"] = "beaglebone"
        out_q.put(("beaglebone", data))

    clients = []
    leftovers = {}
    while not stop.is_set():
        try:
            conn, addr = srv.accept()
            conn.settimeout(1.0)
            clients.append(conn)
            print(f"beaglebone tcp connected {addr}", flush=True)
        except socket.timeout:
            pass
        except OSError:
            if stop.is_set():
                break
        still = []
        for conn in clients:
            if stop.is_set():
                break
            try:
                data = conn.recv(4096)
            except socket.timeout:
                still.append(conn)
                continue
            except OSError:
                try:
                    conn.close()
                except OSError:
                    pass
                continue
            if not data:
                try:
                    conn.close()
                except OSError:
                    pass
                continue
            text = data.decode("utf-8", errors="replace")
            buf = leftovers.pop(id(conn), "") + text
            while "\n" in buf:
                raw, buf = buf.split("\n", 1)
                handle_line(raw)
            leftovers[id(conn)] = buf
            still.append(conn)
        clients = still
    for conn in clients:
        try:
            conn.close()
        except OSError:
            pass
    try:
        srv.close()
    except OSError:
        pass


def _udp_reader(bind: str, port: int, out_q: queue.Queue, stop: threading.Event) -> None:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((bind, port))
    sock.settimeout(1.0)
    print(f"listening for BeagleBone UDP on {bind}:{port}", flush=True)
    last_temp = None
    jump_rejects = 0
    while not stop.is_set():
        try:
            pkt, _addr = sock.recvfrom(4096)
        except socket.timeout:
            continue
        except OSError:
            if stop.is_set():
                break
            continue
        text = pkt.decode("utf-8", errors="replace")
        for raw in text.splitlines():
            try:
                data = parse_line(raw)
            except Rejected as e:
                log_drop(f"beaglebone {e}", raw)
                continue
            if not data:
                continue
            # No Arduino TEMP_OFFSET_F on the BeagleBone BME280.
            data["tempf_raw"] = data.get("tempf")
            data["temp_offset_f"] = 0.0
            reason = check_plausible(data, source="beaglebone")
            if reason:
                log_drop(f"beaglebone {reason}", raw)
                continue
            t_now = time.time()
            if last_temp is not None and t_now - last_temp[0] <= TEMP_JUMP_WINDOW_S:
                jump = abs(data["tempf"] - last_temp[1])
                if jump > TEMP_JUMP_MAX_F and jump_rejects < TEMP_JUMP_REBASE_AFTER:
                    jump_rejects += 1
                    log_drop(f"beaglebone tempf jump {last_temp[1]}->{data['tempf']}", raw)
                    continue
            jump_rejects = 0
            last_temp = (t_now, data["tempf"])
            data["source"] = "beaglebone"
            out_q.put(("beaglebone", data))
    try:
        sock.close()
    except OSError:
        pass


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="/dev/ttyUSB0")
    ap.add_argument("--baud", type=int, default=9600)
    ap.add_argument("--out", default=str(Path.home() / "weather" / "latest.json"))
    ap.add_argument("--bbg-out", default=str(Path.home() / "weather" / "latest_bbg.json"))
    ap.add_argument("--d1-out", default=str(Path.home() / "weather" / "latest_d1.json"))
    ap.add_argument("--sources-out", default=str(Path.home() / "weather" / "sources.json"))
    ap.add_argument("--db", default=str(Path.home() / "weather" / "history.db"))
    ap.add_argument("--mqtt-host", default="")
    ap.add_argument("--mqtt-topic", default="ranch/weather/current")
    ap.add_argument("--every", type=float, default=5.0, help="min seconds between writes")
    ap.add_argument(
        "--temp-offset-f",
        type=float,
        default=float(os.environ.get("TEMP_OFFSET_F", DEFAULT_TEMP_OFFSET_F)),
        help="calibration offset added to D1/Arduino tempf only (env TEMP_OFFSET_F)",
    )
    ap.add_argument(
        "--bbg-port",
        type=int,
        default=int(os.environ.get("BBG_UDP_PORT", DEFAULT_BBG_PORT)),
        help="UDP port for BeagleBone CSV (0 disables). Default 4211.",
    )
    ap.add_argument("--bbg-bind", default="0.0.0.0")
    ap.add_argument(
        "--failover-s",
        type=float,
        default=float(os.environ.get("BBG_FAILOVER_S", DEFAULT_FAILOVER_S)),
        help="use D1 if BeagleBone data is older than this many seconds (default 180)",
    )
    args = ap.parse_args()

    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    mqtt_client = None
    if args.mqtt_host:
        try:
            import paho.mqtt.publish as publish

            def mqtt_pub(payload: str) -> None:
                publish.single(args.mqtt_topic, payload, hostname=args.mqtt_host, retain=True)

            mqtt_client = mqtt_pub
        except ImportError:
            print("mqtt requested but paho-mqtt missing; file-only mode", file=sys.stderr)

    try:
        db = init_db(Path(args.db))
    except Exception as e:
        print(f"history db init failed: {e}", file=sys.stderr)
        db = None

    stop = threading.Event()
    out_q: queue.Queue = queue.Queue()
    threads = []
    t_serial = threading.Thread(
        target=_serial_reader,
        args=(args.port, args.baud, out_q, stop, args.temp_offset_f),
        name="wx-d1",
        daemon=True,
    )
    t_serial.start()
    threads.append(t_serial)
    if args.bbg_port > 0:
        t_udp = threading.Thread(
            target=_udp_reader,
            args=(args.bbg_bind, args.bbg_port, out_q, stop),
            name="wx-bbg-udp",
            daemon=True,
        )
        t_udp.start()
        threads.append(t_udp)
        t_tcp = threading.Thread(
            target=_tcp_reader,
            args=(args.bbg_bind, args.bbg_port, out_q, stop),
            name="wx-bbg-tcp",
            daemon=True,
        )
        t_tcp.start()
        threads.append(t_tcp)

    last_bbg = None
    last_d1 = None
    current_source = None
    last_pub = 0.0
    print(
        f"reading d1 {args.port} @ {args.baud} bbg_udp={args.bbg_port or 'off'} "
        f"failover_s={args.failover_s:g} db={args.db} d1_temp_offset_f={args.temp_offset_f:+.1f} "
        f"filters=on drop_log={DROP_LOG}",
        flush=True,
    )
    try:
        while True:
            try:
                src, data = out_q.get(timeout=1.0)
            except queue.Empty:
                src, data = None, None
            now = time.time()
            if src == "beaglebone":
                last_bbg = (now, data)
                _write_json(Path(args.bbg_out), data)
            elif src == "d1":
                last_d1 = (now, data)
                _write_json(Path(args.d1_out), data)

            chosen_src, chosen = choose_source(now, last_bbg, last_d1, args.failover_s)
            sources = {
                "ts": datetime.now(timezone.utc).isoformat(),
                "selected": chosen_src,
                "failover_s": args.failover_s,
                "beaglebone": _age_payload(last_bbg, now),
                "d1": _age_payload(last_d1, now),
            }
            if last_bbg and last_d1:
                diff = {}
                for key in ("tempf", "humidity", "pressure_pa", "windspeedmph", "winddir", "rainin", "uv_index"):
                    a = last_bbg[1].get(key)
                    b = last_d1[1].get(key)
                    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
                        diff[key] = round(a - b, 3)
                sources["diff_bbg_minus_d1"] = diff
            try:
                _write_json(Path(args.sources_out), sources)
            except Exception as e:
                print(f"sources write failed: {e}", file=sys.stderr)

            if chosen_src is None or chosen is None:
                continue
            if chosen_src != current_source:
                log_switch(f"{current_source or 'none'} -> {chosen_src}")
                current_source = chosen_src
            if now - last_pub < args.every:
                continue
            last_pub = now
            chosen = dict(chosen)
            chosen["source"] = chosen_src
            text = json.dumps(chosen, separators=(",", ":"))
            Path(args.out).write_text(text + "\n", encoding="utf-8")
            if db is not None:
                try:
                    persist_sample(db, chosen, now)
                except Exception as e:
                    print(f"history write failed: {e}", file=sys.stderr)
                    try:
                        db.rollback()
                    except Exception:
                        pass
            if mqtt_client:
                mqtt_client(text)
            print(text, flush=True)
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())