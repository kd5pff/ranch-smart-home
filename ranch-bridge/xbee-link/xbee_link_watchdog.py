#!/usr/bin/env python3
"""xbee-link-watchdog: reboot the Pi-side XBee (ZB coordinator, AT firmware) when no weather data
has arrived from the Arduino station for --stale seconds (default 180 s = 3 min).

How "fresh data" is judged: the "ts" of data/latest.json, which xbee-weather-rx rewrites on every
valid $WXA frame from the Arduino (every ~15 s).

Reboot procedure (runs as root):
  1. systemctl stop xbee-weather-rx  (it holds the serial port exclusively; ranch-weather-bridge is
     PartOf it and stops too)
  2. open the FTDI port at 9600, 1.1 s silence, "+++", wait for "OK" (AT command mode),
     send "ATFR" (XBee software reset = same as a power cycle of the module; no settings are changed,
     nothing is written with ATWR)
  3. if the XBee never answers "OK": fallback = USB unbind/bind of the FTDI explorer (re-enumerates it)
  4. systemctl start xbee-weather-rx ranch-weather-bridge (always, even if steps 2-3 failed)
After a reboot it waits another --stale seconds for data. If the link still stays dead (e.g. the
Arduino/station side is down), the wait between reboots doubles up to --max-backoff so it does
not hammer the radio all night. Everything is logged to the journal (journalctl -u xbee-link-watchdog).
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import serial  # pyserial (from ~/.venvs/xbee-weather)

PORT = "/dev/serial/by-id/usb-FTDI_FT232R_USB_UART_FTDI_SERIAL-if00-port0"
FTDI_SERIAL = "FTDI_SERIAL"
LATEST = "/home/ranch/ranch-bridge/xbee-weather/data/latest.json"
RX_UNIT = "xbee-weather-rx.service"
BRIDGE_UNIT = "ranch-weather-bridge.service"
STATE = "/home/ranch/ranch-bridge/xbee-weather/data/watchdog.json"


def log(*a):
    print(datetime.now().strftime("%Y-%m-%d %H:%M:%S"), *a, flush=True)


def last_data_unix() -> float | None:
    try:
        d = json.loads(Path(LATEST).read_text())
        return datetime.fromisoformat(d["ts"]).timestamp()
    except Exception:  # noqa: BLE001
        try:
            return os.path.getmtime(LATEST)
        except OSError:
            return None


def systemctl(*args) -> int:
    r = subprocess.run(["systemctl", *args], capture_output=True, text=True)
    if r.returncode:
        log(f"systemctl {' '.join(args)} -> rc={r.returncode} {r.stderr.strip()}")
    return r.returncode


def read_until(s: serial.Serial, token: bytes, timeout: float) -> bytes:
    buf, end = b"", time.time() + timeout
    while time.time() < end:
        buf += s.read(64)
        if token in buf:
            break
    return buf


def at_session(cmds: list[str], port: str) -> tuple[bool, list[str]]:
    """Enter AT command mode and run cmds; returns (all_ok, replies)."""
    replies = []
    with serial.Serial(port, 9600, timeout=0.2, exclusive=True) as s:
        s.reset_input_buffer()
        time.sleep(1.2)                      # guard time (GT default 1 s) of silence
        s.reset_input_buffer()
        s.write(b"+++")
        s.flush()
        r = read_until(s, b"OK\r", 3.0)
        if b"OK" not in r:
            return False, [f"+++ -> {r!r}"]
        replies.append("+++ -> OK")
        ok = True
        for c in cmds:
            s.write((c + "\r").encode())
            s.flush()
            r = read_until(s, b"\r", 2.0).strip()
            replies.append(f"{c} -> {r.decode('ascii', 'replace')}")
            if not r or r == b"ERROR":
                ok = False
    return ok, replies


def ftdi_usb_dev() -> str | None:
    for f in glob.glob("/sys/bus/usb/devices/*/serial"):
        try:
            if Path(f).read_text().strip() == FTDI_SERIAL:
                return Path(f).parent.name           # e.g. "3-1"
        except OSError:
            pass
    return None


def usb_rebind() -> bool:
    dev = ftdi_usb_dev()
    if not dev:
        log("USB fallback: FTDI explorer (serial FTDI_SERIAL) not found on USB at all - check the cable")
        return False
    log(f"USB fallback: unbind/bind FTDI explorer at USB {dev}")
    try:
        Path("/sys/bus/usb/drivers/usb/unbind").write_text(dev)
        time.sleep(3)
        Path("/sys/bus/usb/drivers/usb/bind").write_text(dev)
    except OSError as e:
        log(f"USB rebind failed: {e}")
        return False
    for _ in range(20):
        if os.path.exists(PORT):
            log("USB fallback: port is back")
            return True
        time.sleep(0.5)
    log("USB fallback: port did not come back within 10 s")
    return False


def reboot_xbee(port: str) -> str:
    log("stopping xbee-weather-rx to take the serial port")
    systemctl("stop", RX_UNIT)
    result = "failed"
    try:
        time.sleep(1.0)
        if not os.path.exists(port):
            log("XBee port missing -> USB fallback")
            result = "usb-rebind" if usb_rebind() else "failed"
        else:
            try:
                ok, rep = at_session(["ATFR"], port)
                log("AT reboot:", "; ".join(rep))
                if ok:
                    result = "ATFR"
                    time.sleep(5)            # module restarts and rejoins as coordinator
                else:
                    log("XBee did not answer in command mode -> USB fallback")
                    result = "usb-rebind" if usb_rebind() else "failed"
            except (serial.SerialException, OSError) as e:
                log(f"serial error during AT reboot: {e} -> USB fallback")
                result = "usb-rebind" if usb_rebind() else "failed"
    finally:
        log("starting xbee-weather-rx + ranch-weather-bridge")
        systemctl("start", RX_UNIT)
        time.sleep(3)
        systemctl("start", BRIDGE_UNIT)
    return result


def save_state(st: dict):
    try:
        tmp = STATE + ".tmp"
        Path(tmp).write_text(json.dumps(st) + "\n")
        os.chown(tmp, 1000, 1000) if os.geteuid() == 0 else None
        os.replace(tmp, STATE)
    except Exception as e:  # noqa: BLE001
        log("state write failed", e)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", default=PORT)
    ap.add_argument("--stale", type=int, default=180, help="seconds without Arduino data before reboot")
    ap.add_argument("--interval", type=int, default=15, help="check period, s")
    ap.add_argument("--max-backoff", type=int, default=1800, help="max wait between repeated reboots, s")
    ap.add_argument("--dry-run", action="store_true", help="log what would happen, never touch the XBee")
    ap.add_argument("--check", action="store_true",
                    help="one-off: briefly stop rx, query XBee (ATVR/ATAI/ATOP) in command mode, restart rx; no reboot")
    a = ap.parse_args()

    if a.check:
        ok = False
        systemctl("stop", RX_UNIT)
        try:
            time.sleep(1.0)
            ok, rep = at_session(["ATVR", "ATAI", "ATOP", "ATCN"], a.port)
            print("ok" if ok else "FAILED", *rep, sep="\n  ")
        finally:
            systemctl("start", RX_UNIT)
            time.sleep(3)
            systemctl("start", BRIDGE_UNIT)
        sys.exit(0 if ok else 1)

    log(f"xbee-link-watchdog: stale={a.stale}s interval={a.interval}s max_backoff={a.max_backoff}s "
        f"dry_run={a.dry_run} watching {LATEST}")
    started = time.time()
    last_action = started              # grace period after start-up = one full stale window
    wait = a.stale                     # time to give the link after an action before acting again
    resets = 0
    healthy_logged = True
    st = {"resets_total": 0, "last_reset": None, "last_result": None}
    while True:
        now = time.time()
        t = last_data_unix()
        age = now - t if t else None
        if age is not None and age <= a.stale:
            if not healthy_logged:
                log(f"weather data is flowing again (age {age:.0f}s) after {resets} reboot(s)")
                healthy_logged = True
            resets, wait = 0, a.stale
        elif now - last_action >= wait:
            healthy_logged = False
            agetxt = f"{age/60:.1f} min" if age is not None else "never"
            if a.dry_run:
                log(f"[dry-run] no Arduino data for {agetxt} -> would reboot XBee")
            else:
                log(f"no Arduino weather data for {agetxt} -> rebooting XBee (attempt {resets + 1})")
                res = reboot_xbee(a.port)
                log(f"reboot result: {res}")
                st.update({"resets_total": st["resets_total"] + 1,
                           "last_reset": datetime.now().astimezone().isoformat(), "last_result": res,
                           "last_data_age_s": round(age) if age is not None else None})
                save_state(st)
            resets += 1
            last_action = time.time()
            wait = a.stale if resets < 2 else min(a.stale * 2 ** (resets - 1), a.max_backoff)
            if resets >= 2:
                log(f"still no data; next reboot in {wait/60:.0f} min unless data returns")
        time.sleep(a.interval)


if __name__ == "__main__":
    main()
