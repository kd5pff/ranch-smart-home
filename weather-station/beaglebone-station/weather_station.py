#!/usr/bin/env python3
"""BeagleBone Green weather station — port of WeatherStation_Efficient.

Prints the same 15-field CSV the ranch Pi ingest already parses. Does not
flash, deploy, or change any running service. Run with --simulate on any
machine; hardware mode is for Debian on the BeagleBone after the pin map
is verified.

Compatible with Python 3.4 (the 2016 BeagleBone image) and newer.

  python3 weather_station.py --simulate
  python3 weather_station.py --simulate --duration 5 --pulse-debug
  python3 tests/test_math.py
"""

from __future__ import print_function

import argparse
import socket
import sys
import time
from os.path import abspath, dirname, join

# Allow running from the project root without installing the package.
sys.path.insert(0, dirname(abspath(__file__)))

from bbweather.config import StationConfig, VaneScale
from bbweather.constants import RAIN_DEBOUNCE_S, WIND_DEBOUNCE_S
from bbweather.hardware import AnalogVane, I2cSensors, PulseInput
from bbweather.logging_setup import DailyCsvWriter, setup_logging
from bbweather.math_wx import WeatherAccumulator, adc10_to_direction, wind_mph_from_clicks


def parse_args(argv=None):
    p = argparse.ArgumentParser(
        description="BeagleBone weather station (WeatherStation_Efficient CSV)"
    )
    p.add_argument("--simulate", action="store_true", help="Dry-run: no GPIO/I2C/ADC, print sample CSV")
    p.add_argument("--duration", type=float, default=0.0, help="Stop after N seconds (0 = run forever)")
    p.add_argument("--report-s", type=float, default=1.0, help="Report interval in seconds (default 1)")
    p.add_argument("--pulse-debug", action="store_true", help="Append ,pulses=N like the Arduino debug flag")
    p.add_argument("--extended", action="store_true", help="Append uv/vis/ir/adc10 after the 15 ingest fields")
    p.add_argument("--pin-rain", help="GPIO for the rain gauge reed (e.g. P9_15). Overrides UNVERIFIED default.")
    p.add_argument("--pin-wspeed", help="GPIO for the anemometer reed (e.g. P9_23).")
    p.add_argument("--ain-wdir", help="IIO channel number for the vane (2 = AIN2 = P9_37).")
    p.add_argument(
        "--vane-scale",
        choices=[
            VaneScale.RATIO_FULLSCALE,
            VaneScale.DIRECT_1V8_VS_5V_TABLE,
            VaneScale.CUSTOM,
        ],
        default=VaneScale.RATIO_FULLSCALE,
        help="How to map 12-bit IIO counts onto the 10-bit SparkFun table. Default ratio_fullscale is the 10 kOhm / VDD_ADC P9_32 / GNDA_ADC P9_34 hookup.",
    )
    p.add_argument(
        "--accept-unverified",
        action="store_true",
        help="Allow hardware mode even if rain/wind/vane pins are still marked UNVERIFIED.",
    )
    p.add_argument("--i2c-bus", type=int, default=2, help="I2C bus number (default 2 = /dev/i2c-2)")
    p.add_argument(
        "--sim-wind-hz",
        type=float,
        default=5.0,
        help="In --simulate, inject this many anemometer pulses per second.",
    )
    p.add_argument(
        "--sim-rain-tips-per-min",
        type=float,
        default=0.0,
        help="In --simulate, inject this many rain tips per minute.",
    )
    p.add_argument("--sim-vane-raw", type=int, default=3500, help="Simulated 12-bit IIO raw for the vane")
    p.add_argument(
        "--log-config",
        default=None,
        help="Path to logging.ini (default: ./logging.ini, then config/logging.ini, then ../shared/logging.ini).",
    )
    p.add_argument(
        "--log-dir",
        default=None,
        help="Write bbweather.log and weather-YYYY-MM-DD.csv here. Default: /mnt/wxsd/logs if the SD card is mounted, else /home/debian/bbweather/logs.",
    )
    p.add_argument("--udp-host", default="", help="If set, send each CSV line as UDP to this host (ranch Pi).")
    p.add_argument("--udp-port", type=int, default=4211, help="UDP port on --udp-host (default 4211).")
    p.add_argument("--tcp-host", default="", help="If set, send each CSV line over TCP to this host (ranch Pi).")
    p.add_argument("--tcp-port", type=int, default=4211, help="TCP port on --tcp-host (default 4211).")
    return p.parse_args(argv)



class TcpSender(object):
    """Reconnectable TCP line sender for the ranch Pi ingest."""

    def __init__(self, host, port):
        self.host = host
        self.port = int(port)
        self.sock = None

    def _ensure(self):
        if self.sock is not None:
            return True
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(2)
            sock.connect((self.host, self.port))
            sock.settimeout(0.5)
            self.sock = sock
            return True
        except Exception:
            try:
                if self.sock is not None:
                    self.sock.close()
            except Exception:
                pass
            self.sock = None
            return False

    def send(self, line):
        payload = line if line.endswith("\n") else (line + "\n")
        data = payload.encode("ascii", "replace")
        if not self._ensure():
            return
        try:
            self.sock.sendall(data)
        except Exception:
            try:
                self.sock.close()
            except Exception:
                pass
            self.sock = None

    def close(self):
        if self.sock is not None:
            try:
                self.sock.close()
            except Exception:
                pass
            self.sock = None


class UdpSender(object):
    """Best-effort 15-field CSV datagrams to the ranch Pi."""

    def __init__(self, host, port):
        self.addr = (host, int(port))
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setblocking(False)

    def send(self, line):
        try:
            payload = line if line.endswith("\n") else (line + "\n")
            self.sock.sendto(payload.encode("ascii", "replace"), self.addr)
        except Exception:
            pass

    def close(self):
        try:
            self.sock.close()
        except Exception:
            pass


def config_from_args(args):
    cfg = StationConfig(
        simulate=args.simulate,
        pulse_debug=args.pulse_debug,
        extended=args.extended,
        report_s=args.report_s,
        accept_unverified=args.accept_unverified,
        i2c_bus=args.i2c_bus,
        i2c_dev="/dev/i2c-%d" % args.i2c_bus,
        vane_scale=args.vane_scale,
    )
    if args.pin_rain:
        cfg.pin_rain = args.pin_rain
    if args.pin_wspeed:
        cfg.pin_wspeed = args.pin_wspeed
    if args.ain_wdir:
        cfg.ain_wdir = args.ain_wdir
    return cfg


def run(cfg, args):
    cfg.require_verified()
    start_dir = dirname(abspath(__file__))
    setup_kwargs = {
        "config_path": args.log_config,
        "start_dir": start_dir,
    }
    if args.log_dir:
        # Explicit directory: do not require an SD mount point.
        setup_kwargs["preferred"] = args.log_dir
        setup_kwargs["fallback"] = args.log_dir
        setup_kwargs["mount_point"] = ""
    csv_writer = None
    logger, log_dir, used_fallback = setup_logging(**setup_kwargs)
    csv_writer = DailyCsvWriter(log_dir)
    logger.info("logging to %s (fallback=%s)", log_dir, used_fallback)
    udp = None
    if args.udp_host:
        udp = UdpSender(args.udp_host, args.udp_port)
        logger.info("udp send to %s:%s", args.udp_host, args.udp_port)
        print("# udp %s:%s" % (args.udp_host, args.udp_port), flush=True)
    tcp = None
    if args.tcp_host:
        tcp = TcpSender(args.tcp_host, args.tcp_port)
        logger.info("tcp send to %s:%s", args.tcp_host, args.tcp_port)
        print("# tcp %s:%s" % (args.tcp_host, args.tcp_port), flush=True)

    clock = time.monotonic
    rain = PulseInput(cfg.rain_pin_name(), RAIN_DEBOUNCE_S, simulate=cfg.simulate)
    wind = PulseInput(cfg.wspeed_pin_name(), WIND_DEBOUNCE_S, simulate=cfg.simulate)
    vane = AnalogVane(cfg)
    vane._sim_raw = args.sim_vane_raw
    sensors = I2cSensors(cfg)
    acc = WeatherAccumulator()

    rain.start(clock)
    wind.start(clock)
    acc.start(clock())

    print("# beaglebone-weather ready", flush=True)
    print("# logs %s" % log_dir, flush=True)
    if cfg.simulate:
        print("# simulate mode: no hardware opened", flush=True)
    else:
        print("# " + "; ".join(cfg.unverified_items()), flush=True)
        print(
            "# gpio rain=%s (%s) wspeed=%s (%s) ain%d i2c-%d si1145=%s bme280=%s htu21d=%s"
            % (
                cfg.rain_pin_name(),
                rain._backend,
                cfg.wspeed_pin_name(),
                wind._backend,
                cfg.ain_channel(),
                cfg.i2c_bus,
                "ok" if sensors.si1145_ok else "no",
                "ok" if sensors.bme_ok else "no",
                "ok" if sensors.htu_ok else "no",
            ),
            flush=True,
        )

    start = clock()
    last = start
    if args.sim_rain_tips_per_min > 0:
        next_rain_tip = start + (60.0 / args.sim_rain_tips_per_min)
    else:
        next_rain_tip = start + 1e18

    try:
        while True:
            now = clock()
            if now - last < cfg.report_s:
                time.sleep(min(0.05, cfg.report_s / 4))
                continue
            elapsed = now - last
            last = now

            if cfg.simulate:
                nwind = max(0, int(round(args.sim_wind_hz * elapsed)))
                for i in range(nwind):
                    wind.inject(now - elapsed + (i + 1) * (elapsed / (nwind + 1)))
                while args.sim_rain_tips_per_min > 0 and now >= next_rain_tip:
                    rain.inject(next_rain_tip)
                    next_rain_tip += 60.0 / args.sim_rain_tips_per_min

            clicks = wind.snapshot_and_reset()
            tips = rain.snapshot_and_reset()
            raw, adc10 = vane.read_adc10()
            direction = adc10_to_direction(adc10)
            if direction < 0:
                direction = 0  # Efficient: disconnected vane reports as 0
            speed = wind_mph_from_clicks(clicks, elapsed)
            reading = acc.update(now, speed, direction, tips)
            env = sensors.read()
            reading.humidity = env["humidity"]
            reading.tempf = env["tempf"]
            reading.pressure = env["pressure"]
            reading.light_lvl = env["light_lvl"]
            reading.uv_index = env.get("uv_index")
            reading.vis = env.get("vis")
            reading.ir = env.get("ir")
            reading.batt_lvl = 0.0  # no battery divider on this cape
            reading.clicks = clicks
            reading.vane_adc10 = adc10
            reading.vane_raw = raw
            line = reading.format_csv(pulse_debug=cfg.pulse_debug, extended=cfg.extended)
            print(line, flush=True)
            csv_writer.write(line)
            if udp is not None:
                udp.send(line)
            if tcp is not None:
                tcp.send(line)

            if args.duration > 0 and (now - start) >= args.duration:
                break
    except KeyboardInterrupt:
        print("# stopped", flush=True)
    finally:
        rain.close()
        wind.close()
        if csv_writer is not None:
            csv_writer.close()
        if udp is not None:
            udp.close()
        if tcp is not None:
            tcp.close()
    return 0


def main(argv=None):
    args = parse_args(argv)
    return run(config_from_args(args), args)


if __name__ == "__main__":
    sys.exit(main())
