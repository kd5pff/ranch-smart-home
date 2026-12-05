#!/usr/bin/env python3
"""xbee-weather-rx: receive ranch weather frames over an XBee (transparent/AT mode) link.

Frames (from arduino/xbee_weather_station), one per line, ';' separated, NMEA-style XOR checksum:
  $WXA;seq;wdir;wspd;wgst;wgdir;ws2m;wd2m;wg10;wgd10;hum;tempf;rain;drain;presPa;batt;light*CS
  $WXM;seq;tMax;tMin;hMax;hMin;pMax;pMin;gustMax;gustDir;windMax;mmAgeMin;upMin;status*CS
  $WXK;cmd;result*CS       (command acknowledgement)

Writes  <data-dir>/latest.json, <data-dir>/status.json,
        <data-dir>/YYYY-MM-DD.jsonl (every valid frame), <data-dir>/YYYY-MM-DD.csv (one row per cycle)
MQTT    <prefix>/current (retained, same field names as ranch/weather/current + extras)
        <prefix>/maxmin  (retained), <prefix>/ack, <prefix>/status (retained, LWT "offline")
        subscribes <prefix>/cmd  -> forwards RESETMM | RESETRAIN | PING | SEND to the XBee
Sends RESETMM over the XBee at local midnight (disable with --no-midnight-reset).
Does NOT publish to ranch/weather/current (owned by ranch-weather-bridge).

--legacy-pty PATH: legacy 15-field CSV lines received over the radio (the station echoes its 1 Hz USB CSV
to the XBee) are forwarded into a virtual serial port (pty); PATH is a symlink to it. Point
ranch-weather-bridge --port at PATH and the unchanged weather_ingest.py reads the station over XBee.
"""
from __future__ import annotations

import argparse
import csv
import errno
import fcntl
import termios
import tty
import json
import os
import signal
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import serial  # pyserial

DEFAULT_PORT = "/dev/serial/by-id/usb-FTDI_FT232R_USB_UART_FTDI_SERIAL-if00-port0"
INHG_PER_PA = 1.0 / 3386.389

A_FIELDS = [  # (name, type) after "seq" – names match weather_ingest.py FIELDS
    ("winddir", int), ("windspeedmph", float), ("windgustmph", float), ("windgustdir", int),
    ("windspdmph_avg2m", float), ("winddir_avg2m", int), ("windgustmph_10m", float),
    ("windgustdir_10m", int), ("humidity", float), ("tempf", float), ("rainin", float),
    ("dailyrainin", float), ("pressure_pa", float), ("batt_lvl", float), ("light_lvl", float),
]
M_FIELDS = [
    ("tempf_max", float), ("tempf_min", float), ("humidity_max", float), ("humidity_min", float),
    ("pressure_pa_max", float), ("pressure_pa_min", float), ("windgustmph_max", float),
    ("windgustdir_max", int), ("windspdmph_avg2m_max", float), ("mm_age_min", int),
    ("uptime_min", int), ("status", int),
]
CSV_COLS = ["ts", "seq"] + [n for n, _ in A_FIELDS] + ["pressure_inhg"] + [n for n, _ in M_FIELDS]
ALLOWED_CMDS = {"RESETMM", "RESETRAIN", "PING", "SEND"}


def log(*a):
    print(datetime.now().strftime("%Y-%m-%d %H:%M:%S"), *a, flush=True)


def xor_cs(body: str) -> int:
    c = 0
    for ch in body.encode("ascii", "replace"):
        c ^= ch
    return c


def parse_frame(line: str):
    """Return (type, fields list) or raise ValueError."""
    line = line.strip()
    i = line.find("$")
    if i < 0:
        raise ValueError("no start marker")
    line = line[i:]
    star = line.rfind("*")
    if star < 0 or len(line) < star + 3:
        raise ValueError("no checksum")
    body, cs_txt = line[1:star], line[star + 1:star + 3]
    if int(cs_txt, 16) != xor_cs(body):
        raise ValueError(f"bad checksum {cs_txt} != {xor_cs(body):02X}")
    parts = body.split(";")
    return parts[0], parts[1:]


def conv(fields, spec):
    out = {}
    for (name, typ), raw in zip(spec, fields):
        if raw == "":
            out[name] = None
            continue
        try:
            out[name] = typ(float(raw)) if typ is int else float(raw)
        except ValueError:
            out[name] = None
    return out


class RainTracker:
    """Pi-side source of truth for rain. The station's dailyrainin restarts from 0 (or an EEPROM
    snapshot) after a reboot; we only add positive deltas, treat a backwards step as a station
    reset (count its new value as fresh rain), persist to rain_state.json, and zero the daily
    total at local midnight (system TZ = America/Chicago)."""

    def __init__(self, path: Path):
        self.path = path
        self.s = {"date": datetime.now().date().isoformat(), "daily_in": 0.0, "total_in": 0.0,
                  "last_station_daily": None, "station_resets": 0, "updated": None}
        try:
            self.s.update(json.loads(path.read_text()))
        except Exception:  # noqa: BLE001
            pass
        self.roll()

    def roll(self):
        today = datetime.now().date().isoformat()
        if self.s["date"] != today:
            log(f"rain: new day {today}, daily {self.s['daily_in']:.2f} in -> 0")
            self.s["date"], self.s["daily_in"] = today, 0.0
            self.save()

    def update(self, station_daily):
        self.roll()
        if station_daily is None:
            return
        last = self.s.get("last_station_daily")
        if last is None:
            delta = 0.0                       # first sample after (re)start of tracking: baseline only
        elif station_daily + 1e-6 < last:
            delta = station_daily             # station rebooted / reset: its new count is all new rain
            self.s["station_resets"] = self.s.get("station_resets", 0) + 1
            log(f"rain: station counter went back {last} -> {station_daily}; continuing accumulation")
        else:
            delta = station_daily - last
        self.s["last_station_daily"] = station_daily
        if delta > 0:
            self.s["daily_in"] = round(self.s["daily_in"] + delta, 3)
            self.s["total_in"] = round(self.s["total_in"] + delta, 3)
        self.save()

    def save(self):
        self.s["updated"] = datetime.now(timezone.utc).isoformat()
        atomic_write_json(self.path, self.s)


def atomic_write_json(path: Path, obj) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, separators=(",", ":")) + "\n", encoding="utf-8")
    os.replace(tmp, path)


class Mqtt:
    def __init__(self, host, port, prefix, on_cmd):
        self.prefix = prefix.rstrip("/")
        self.client = None
        if not host:
            return
        try:
            import paho.mqtt.client as mqtt
        except ImportError:
            log("paho-mqtt missing; MQTT disabled")
            return
        try:
            c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"xbee-weather-rx-{os.getpid()}")
        except AttributeError:  # paho 1.x
            c = mqtt.Client(client_id=f"xbee-weather-rx-{os.getpid()}")
        c.will_set(f"{self.prefix}/status", json.dumps({"state": "offline"}), retain=True)

        def on_connect(cl, userdata, flags, rc, props=None):
            cl.subscribe(f"{self.prefix}/cmd", qos=1)
            log(f"MQTT connected ({host}:{port}), listening on {self.prefix}/cmd")

        def on_message(cl, userdata, msg):
            try:
                txt = msg.payload.decode("utf-8", "replace").strip()
                if txt.startswith("{"):
                    txt = str(json.loads(txt).get("cmd", ""))
                on_cmd(txt.upper())
            except Exception as e:  # noqa: BLE001
                log("bad cmd payload", e)

        c.on_connect = on_connect
        c.on_message = on_message
        c.reconnect_delay_set(1, 30)
        c.connect_async(host, port, keepalive=60)
        c.loop_start()
        self.client = c

    def pub(self, sub, obj, retain=False):
        if self.client is None:
            return
        try:
            self.client.publish(f"{self.prefix}/{sub}", json.dumps(obj, separators=(",", ":")), qos=0, retain=retain)
        except Exception as e:  # noqa: BLE001
            log("mqtt publish failed", e)


class LegacyPty:
    """Virtual serial port fed with legacy CSV lines; drops data when nobody is reading."""

    def __init__(self, link: str):
        self.link = Path(link).expanduser()
        self.master, self.slave = os.openpty()
        tty.setraw(self.slave)
        attrs = termios.tcgetattr(self.slave)
        attrs[3] &= ~termios.ECHO
        termios.tcsetattr(self.slave, termios.TCSANOW, attrs)
        fl = fcntl.fcntl(self.master, fcntl.F_GETFL)
        fcntl.fcntl(self.master, fcntl.F_SETFL, fl | os.O_NONBLOCK)
        name = os.ttyname(self.slave)
        tmp = self.link.with_name(self.link.name + ".tmp")
        try:
            tmp.unlink()
        except FileNotFoundError:
            pass
        tmp.symlink_to(name)
        os.replace(tmp, self.link)
        self.lines = 0
        log(f"legacy CSV pty: {self.link} -> {name}")

    def write_line(self, line: str):
        try:
            import array
            buf = array.array("i", [0])
            fcntl.ioctl(self.slave, termios.FIONREAD, buf, True)
            if buf[0] > 2048:                      # no reader: discard stale data
                termios.tcflush(self.slave, termios.TCIFLUSH)
            os.write(self.master, (line + "\r\n").encode("ascii", "replace"))
            self.lines += 1
            try:
                while os.read(self.master, 4096):  # drain anything echoed back
                    pass
            except OSError:
                pass
        except OSError as e:
            if e.errno not in (errno.EAGAIN, errno.EWOULDBLOCK):
                log("legacy pty write failed", e)


    def close(self):
        try:
            if self.link.is_symlink():
                self.link.unlink()          # never leave a link to a pts number that may get reused
        except OSError:
            pass


class Receiver:
    def __init__(self, args):
        self.args = args
        self.data_dir = Path(args.data_dir).expanduser()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.ser = None
        self.ser_lock = threading.Lock()
        self.stop = False
        self.pending = None          # current record waiting for its WXM frame
        self.pending_t = 0.0
        self.last_maxmin = {}
        self.latest = {}
        self.last_seq = None
        self.stats = {"frames_ok": 0, "bad_checksum": 0, "garbage_lines": 0, "lost_frames": 0,
                      "reconnects": 0, "started": datetime.now(timezone.utc).isoformat()}
        self.state = "starting"
        self.last_frame_unix = None
        self.last_status_write = 0.0
        self.last_midnight_date = datetime.now().date()
        self.cmd_queue: list[str] = []
        self.mqtt = Mqtt(args.mqtt_host, args.mqtt_port, args.topic_prefix, self.queue_cmd)
        self.legacy = LegacyPty(args.legacy_pty) if args.legacy_pty else None
        self.rain = RainTracker(self.data_dir / "rain_state.json")

    # ---------- commands ----------
    def queue_cmd(self, cmd: str):
        if cmd not in ALLOWED_CMDS:
            log(f"ignored cmd {cmd!r} (allowed: {sorted(ALLOWED_CMDS)})")
            return
        self.cmd_queue.append(cmd)

    def send_cmd(self, cmd: str) -> bool:
        with self.ser_lock:
            if self.ser is None:
                log(f"cannot send {cmd}: serial not open")
                return False
            try:
                self.ser.write(f"\r\n{cmd}\r\n".encode())
                self.ser.flush()
                log(f"sent command {cmd} over XBee")
                self.mqtt.pub("ack", {"ts": datetime.now(timezone.utc).isoformat(), "cmd": cmd, "result": "sent"})
                return True
            except Exception as e:  # noqa: BLE001
                log(f"send {cmd} failed: {e}")
                return False

    # ---------- status ----------
    def write_status(self, force=False):
        now = time.time()
        if not force and now - self.last_status_write < 5:
            return
        self.last_status_write = now
        st = dict(self.stats)
        st.update({"state": self.state, "port": self.args.port, "baud": self.args.baud,
                   "last_frame_ts": (datetime.fromtimestamp(self.last_frame_unix, timezone.utc).isoformat()
                                     if self.last_frame_unix else None),
                   "age_s": round(now - self.last_frame_unix, 1) if self.last_frame_unix else None,
                   "updated": datetime.now(timezone.utc).isoformat()})
        try:
            atomic_write_json(self.data_dir / "status.json", st)
        except Exception as e:  # noqa: BLE001
            log("status write failed", e)
        self.mqtt.pub("status", st, retain=True)

    # ---------- storage ----------
    def day_path(self, ext):
        return self.data_dir / f"{datetime.now().strftime('%Y-%m-%d')}.{ext}"

    def append_jsonl(self, obj):
        with open(self.day_path("jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps(obj, separators=(",", ":")) + "\n")

    def append_csv(self, rec):
        p = self.day_path("csv")
        new = not p.exists()
        with open(p, "a", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=CSV_COLS, extrasaction="ignore")
            if new:
                w.writeheader()
            w.writerow({k: ("" if rec.get(k) is None else rec.get(k)) for k in CSV_COLS})

    def flush_pending(self):
        if self.pending is None:
            return
        rec = self.pending
        self.pending = None
        rec.update({k: v for k, v in self.last_maxmin.items() if k in dict(M_FIELDS)})
        try:
            self.append_csv(rec)
        except Exception as e:  # noqa: BLE001
            log("csv write failed", e)

    # ---------- frame handling ----------
    def handle_line(self, raw: bytes):
        line = raw.decode("ascii", "replace").strip()
        if not line:
            return
        if "$" not in line:
            if self.legacy is not None and line.count(",") >= 14 and not line.startswith("#"):
                self.legacy.write_line(line)
                self.stats["legacy_csv_lines"] = self.stats.get("legacy_csv_lines", 0) + 1
                return
            self.stats["garbage_lines"] += 1
            if self.args.verbose:
                log("non-frame line:", line[:120])
            return
        try:
            ftype, fields = parse_frame(line)
        except ValueError as e:
            self.stats["bad_checksum"] += 1
            log(f"rejected frame ({e}): {line[:120]}")
            return
        now_iso = datetime.now(timezone.utc).isoformat()
        self.stats["frames_ok"] += 1
        self.last_frame_unix = time.time()
        self.state = "receiving"

        if ftype == "WXA" and len(fields) >= 1 + len(A_FIELDS):
            self.flush_pending()
            seq = int(fields[0])
            if self.last_seq is not None:
                gap = (seq - self.last_seq) % 65536
                if 1 < gap < 1000:
                    self.stats["lost_frames"] += gap - 1
            self.last_seq = seq
            rec = {"ts": now_iso, "source": "xbee", "seq": seq}
            rec.update(conv(fields[1:], A_FIELDS))
            p = rec.get("pressure_pa")
            rec["pressure_inhg"] = round(p * INHG_PER_PA, 3) if p else None
            h = rec.get("humidity")
            if h is not None and not (0 <= h <= 100):
                rec["humidity_raw"], rec["humidity"] = h, max(0.0, min(100.0, h))
            sd = rec.get("dailyrainin")
            self.rain.update(sd)
            rec["dailyrainin_station"] = sd
            rec["dailyrainin"] = self.rain.s["daily_in"]
            rec["rain_total_in"] = self.rain.s["total_in"]
            self.latest = dict(rec)
            if self.last_maxmin:
                self.latest["maxmin"] = self.last_maxmin
            self.latest["link"] = {"frames_ok": self.stats["frames_ok"], "bad_checksum": self.stats["bad_checksum"],
                                   "lost_frames": self.stats["lost_frames"]}
            atomic_write_json(self.data_dir / "latest.json", self.latest)
            self.append_jsonl({"type": "current", **rec})
            self.mqtt.pub("current", rec, retain=True)
            self.pending, self.pending_t = rec, time.time()
            log(f"WXA seq={seq} T={rec.get('tempf')}F H={rec.get('humidity')}% P={rec.get('pressure_inhg')}inHg "
                f"wind={rec.get('windspeedmph')} gust={rec.get('windgustmph')} dir={rec.get('winddir')}")
        elif ftype == "WXM" and len(fields) >= 1 + len(M_FIELDS):
            seq = int(fields[0])
            mmv = conv(fields[1:], M_FIELDS)
            for k in ("pressure_pa_max", "pressure_pa_min"):
                v = mmv.get(k)
                mmv[k.replace("pressure_pa", "pressure_inhg")] = round(v * INHG_PER_PA, 3) if v else None
            mmv.update({"ts": now_iso, "seq": seq})
            self.last_maxmin = mmv
            if self.latest:
                self.latest["maxmin"] = mmv
                atomic_write_json(self.data_dir / "latest.json", self.latest)
            self.append_jsonl({"type": "maxmin", **mmv})
            self.mqtt.pub("maxmin", mmv, retain=True)
            if self.pending is not None and self.pending.get("seq") == seq:
                self.flush_pending()
        elif ftype == "WXK":
            ack = {"ts": now_iso, "cmd": fields[0] if fields else "", "result": fields[1] if len(fields) > 1 else "",
                   "from": "arduino"}
            log("ACK from station:", ack)
            self.append_jsonl({"type": "ack", **ack})
            self.mqtt.pub("ack", ack)
        else:
            log(f"unknown/short frame {ftype} ({len(fields)} fields)")
        self.write_status()

    # ---------- periodic ----------
    def periodic(self):
        if self.pending is not None and time.time() - self.pending_t > 5:
            self.flush_pending()
        self.rain.roll()
        today = datetime.now().date()
        if today != self.last_midnight_date:
            self.last_midnight_date = today
            if self.args.midnight_reset:
                log("local midnight -> sending RESETMM to station")
                self.cmd_queue.append("RESETMM")
        while self.cmd_queue:
            self.send_cmd(self.cmd_queue.pop(0))
        if self.last_frame_unix and time.time() - self.last_frame_unix > 120 and self.state == "receiving":
            self.state = "listening (no frames >120 s)"
        self.write_status()

    # ---------- main loop ----------
    def open_serial(self):
        s = serial.Serial()
        s.port = self.args.port
        s.baudrate = self.args.baud
        s.timeout = 1.0
        s.exclusive = True
        s.open()
        return s

    def run(self):
        backoff = 1.0
        while not self.stop:
            try:
                if not os.path.exists(self.args.port):
                    self.state = "waiting for device"
                    self.write_status()
                    time.sleep(min(backoff, 10))
                    backoff = min(backoff * 2, 10)
                    continue
                s = self.open_serial()
                with self.ser_lock:
                    self.ser = s
                self.state = "listening"
                backoff = 1.0
                log(f"opened {self.args.port} @ {self.args.baud} (real device {os.path.realpath(self.args.port)})")
                self.write_status(force=True)
                buf = b""
                while not self.stop:
                    chunk = s.read(256)
                    if chunk:
                        buf += chunk
                        while b"\n" in buf or b"\r" in buf:
                            idx = min(i for i in (buf.find(b"\n"), buf.find(b"\r")) if i >= 0)
                            line, buf = buf[:idx], buf[idx + 1:]
                            self.handle_line(line)
                        if len(buf) > 512:
                            self.stats["garbage_lines"] += 1
                            buf = b""
                    self.periodic()
            except (serial.SerialException, OSError) as e:
                self.state = f"serial error: {e}"
                self.stats["reconnects"] += 1
                log(f"serial problem: {e}; reconnecting in {backoff:.0f}s")
            finally:
                with self.ser_lock:
                    if self.ser is not None:
                        try:
                            self.ser.close()
                        except Exception:  # noqa: BLE001
                            pass
                    self.ser = None
            if not self.stop:
                self.write_status(force=True)
                time.sleep(backoff)
                backoff = min(backoff * 2, 10)
        self.state = "stopped"
        if self.legacy is not None:
            self.legacy.close()
        self.write_status(force=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", default=DEFAULT_PORT)
    ap.add_argument("--baud", type=int, default=9600)
    ap.add_argument("--data-dir", default=str(Path.home() / "ranch-bridge" / "xbee-weather" / "data"))
    ap.add_argument("--mqtt-host", default="127.0.0.1")
    ap.add_argument("--mqtt-port", type=int, default=1883)
    ap.add_argument("--topic-prefix", default="ranch/weather/xbee")
    ap.add_argument("--no-midnight-reset", dest="midnight_reset", action="store_false")
    ap.add_argument("--legacy-pty", default="", help="symlink path for a pty carrying legacy CSV lines")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()
    if args.topic_prefix.rstrip("/") == "ranch/weather":
        sys.exit("refusing to publish directly under ranch/weather (owned by ranch-weather-bridge)")
    rx = Receiver(args)

    def _stop(*_):
        rx.stop = True
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    log(f"xbee-weather-rx starting: port={args.port} data={args.data_dir} mqtt={args.mqtt_host or 'off'} "
        f"prefix={args.topic_prefix} midnight_reset={args.midnight_reset}")
    rx.run()


if __name__ == "__main__":
    main()
