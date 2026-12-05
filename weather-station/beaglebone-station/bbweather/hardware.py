"""GPIO, IIO ADC, and I2C sensor access, plus a dry-run simulator.

Real hardware is only opened when StationConfig.simulate is False. This
module never drives the cape relays.
"""

import os
import sys
import threading

from .config import StationConfig, VaneScale
from .constants import SI1145_I2C_ADDR, HTU21D_I2C_ADDR, BME280_I2C_ADDRS
from .math_wx import DebounceCounter, scale_iio_to_adc10


# P8/P9 -> (gpiochip, line) for AM335x BeagleBone Green / Black.
# gpio number = chip * 32 + line. Only pins we might use are listed.
HEADER_TO_GPIO = {
    "P9_11": (0, 30),
    "P9_12": (1, 28),
    "P9_13": (0, 31),
    "P9_14": (1, 18),
    "P9_15": (1, 16),
    "P9_16": (1, 19),
    "P9_17": (0, 5),
    "P9_18": (0, 4),
    "P9_21": (0, 3),
    "P9_22": (0, 2),
    "P9_23": (1, 17),  # labeled on the cape aux header
    "P9_24": (0, 15),
    "P9_25": (3, 21),
    "P9_26": (0, 14),
    "P9_27": (3, 19),
    "P9_30": (3, 16),
    "P9_41": (0, 20),
    "P9_42": (0, 7),
    "P8_7": (2, 2),
    "P8_8": (2, 3),
    "P8_9": (2, 5),
    "P8_10": (2, 4),
    "P8_11": (1, 13),
    "P8_12": (1, 12),
    "P8_13": (0, 23),
    "P8_14": (0, 26),
    "P8_15": (1, 15),
    "P8_16": (1, 14),
    "P8_17": (0, 27),
    "P8_18": (2, 1),
    "P8_19": (0, 22),
    "P8_26": (1, 29),
}

AIN_CHANNEL_TO_PIN = {
    0: "P9_39",
    1: "P9_40",
    2: "P9_37",
    3: "P9_38",
    4: "P9_35",
    5: "P9_36",
    6: "P9_33",
}


def parse_pin(name):
    """Return (gpiochip, line) from 'P9_23', 'gpiochip1:17', or 'gpio49'."""
    text = name.strip().upper().replace("-", "_")
    if text in HEADER_TO_GPIO:
        return HEADER_TO_GPIO[text]
    if text.startswith("GPIOCHIP"):
        chip_s, line_s = text.replace("GPIOCHIP", "").split(":")
        return int(chip_s), int(line_s)
    if text.startswith("GPIO"):
        num = int(text[4:])
        return num // 32, num % 32
    raise ValueError(
        "Unknown pin name %r. Use a P8/P9 label, gpiochipN:line, or gpioNN."
        % (name,)
    )


class PulseInput(object):
    """Falling-edge counter with debounce, over libgpiod, Adafruit_BBIO, or a hook."""

    def __init__(self, pin_name, debounce_s, simulate=False):
        self.pin_name = pin_name
        self.counter = DebounceCounter(debounce_s)
        self.simulate = simulate
        self._backend = "simulate" if simulate else None
        self._stop = threading.Event()
        self._thread = None
        self._close = None

    def start(self, clock):
        if self.simulate:
            return
        errors = []
        for starter in (self._start_libgpiod, self._start_bbio, self._start_sysfs):
            try:
                if starter(clock):
                    return
            except Exception as exc:
                errors.append("%s: %s" % (starter.__name__, exc))
        raise RuntimeError(
            "Could not open GPIO %s for edge interrupts. "
            "Install python3-libgpiod or Adafruit_BBIO, export the pin as GPIO "
            "(config-pin %s gpio), or use --simulate. Errors: %s"
            % (self.pin_name, self.pin_name, " ; ".join(errors))
        )

    def inject(self, t):
        return self.counter.pulse(t)

    def snapshot_and_reset(self):
        return self.counter.snapshot_and_reset()

    def close(self):
        self._stop.set()
        if self._close:
            try:
                self._close()
            except Exception:
                pass
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.0)

    def _start_libgpiod(self, clock):
        try:
            import gpiod
        except ImportError:
            return False
        chip_n, line_n = parse_pin(self.pin_name)
        # libgpiod v1
        if hasattr(gpiod, "Chip") and hasattr(gpiod, "LINE_REQ_EV_FALLING_EDGE"):
            chip = gpiod.Chip("gpiochip%d" % chip_n)
            line = chip.get_line(line_n)
            line.request(
                consumer="beaglebone-weather",
                type=gpiod.LINE_REQ_EV_FALLING_EDGE,
                flags=getattr(gpiod, "LINE_REQ_FLAG_BIAS_PULL_UP", 0),
            )
            self._backend = "libgpiod-v1"

            def _close():
                self._stop.set()
                try:
                    line.release()
                finally:
                    chip.close()

            def _loop():
                while not self._stop.is_set():
                    if line.event_wait(1):
                        line.event_read()
                        self.counter.pulse(clock())

            self._close = _close
            self._thread = threading.Thread(
                target=_loop, name="gpio-%s" % self.pin_name
            )
            self._thread.daemon = True
            self._thread.start()
            return True
        # libgpiod v2
        if hasattr(gpiod, "request_lines") or hasattr(gpiod, "Chip"):
            try:
                from gpiod.line import Bias, Edge
            except Exception:
                return False
            chip = gpiod.Chip("/dev/gpiochip%d" % chip_n)
            req = chip.request_lines(
                consumer="beaglebone-weather",
                config={
                    line_n: gpiod.LineSettings(
                        edge_detection=Edge.FALLING, bias=Bias.PULL_UP
                    )
                },
            )
            self._backend = "libgpiod-v2"

            def _close():
                self._stop.set()
                req.release()
                chip.close()

            def _loop():
                while not self._stop.is_set():
                    if req.wait_edge_events(1):
                        for _event in req.read_edge_events():
                            self.counter.pulse(clock())

            self._close = _close
            self._thread = threading.Thread(
                target=_loop, name="gpio-%s" % self.pin_name
            )
            self._thread.daemon = True
            self._thread.start()
            return True
        return False

    def _start_bbio(self, clock):
        try:
            import Adafruit_BBIO.GPIO as GPIO
        except ImportError:
            return False
        GPIO.setup(self.pin_name, GPIO.IN, pull_up_down=GPIO.PUD_UP)
        GPIO.add_event_detect(
            self.pin_name,
            GPIO.FALLING,
            callback=lambda _ch: self.counter.pulse(clock()),
            bouncetime=max(1, int(self.counter.debounce_s * 1000)),
        )
        self._backend = "Adafruit_BBIO"
        self._close = lambda: GPIO.remove_event_detect(self.pin_name)
        return True



    def _start_sysfs(self, clock):
        """Falling-edge counter via /sys/class/gpio (Debian 8 / kernel 4.4)."""
        import select
        chip_n, line_n = parse_pin(self.pin_name)
        gpio_n = chip_n * 32 + line_n
        base = "/sys/class/gpio/gpio%d" % gpio_n
        if not os.path.isdir(base):
            try:
                with open("/sys/class/gpio/export", "w") as fh:
                    fh.write("%d\n" % gpio_n)
            except Exception:
                if not os.path.isdir(base):
                    return False
        try:
            with open(os.path.join(base, "direction"), "w") as fh:
                fh.write("in\n")
            with open(os.path.join(base, "edge"), "w") as fh:
                fh.write("falling\n")
        except Exception:
            return False
        value_path = os.path.join(base, "value")
        fd = os.open(value_path, os.O_RDONLY)
        os.read(fd, 8)
        poller = select.poll()
        poller.register(fd, select.POLLPRI | select.POLLERR)
        self._backend = "sysfs"

        def _close():
            self._stop.set()
            try:
                poller.unregister(fd)
            except Exception:
                pass
            try:
                os.close(fd)
            except Exception:
                pass

        def _loop():
            while not self._stop.is_set():
                ev = poller.poll(1000)
                if not ev:
                    continue
                try:
                    os.lseek(fd, 0, os.SEEK_SET)
                    os.read(fd, 8)
                except Exception:
                    continue
                self.counter.pulse(clock())

        self._close = _close
        self._thread = threading.Thread(
            target=_loop, name="gpio-%s" % self.pin_name
        )
        self._thread.daemon = True
        self._thread.start()
        return True


class AnalogVane(object):
    def __init__(self, cfg):
        self.cfg = cfg
        self._path = (
            "/sys/bus/iio/devices/iio:device0/in_voltage%d_raw"
            % cfg.ain_channel()
        )
        self._sim_raw = 3500  # mid-ish 12-bit value for dry-run

    def read_raw(self):
        if self.cfg.simulate:
            return int(self._sim_raw)
        with open(self._path, "r") as fh:
            return int(fh.read().strip())

    def read_adc10(self):
        raw = self.read_raw()
        adc10 = scale_iio_to_adc10(
            raw,
            mode=self.cfg.vane_scale,
            custom_scale=self.cfg.vane_custom_scale,
        )
        return raw, adc10


class I2cSensors(object):
    """Best-effort SI1145 + optional BME280 / HTU21D. Missing chips are fine."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.bus = None
        self.si1145_ok = False
        self.bme_ok = False
        self.bme_addr = None
        self.htu_ok = False
        self._bme_calib = None
        if cfg.simulate:
            return
        self.bus = _open_smbus(cfg.i2c_bus)
        if self.bus is None:
            return
        if cfg.use_si1145:
            self.si1145_ok = _si1145_setup(self.bus)
        if cfg.use_htu21d:
            self.htu_ok = _device_present(self.bus, HTU21D_I2C_ADDR)
        if cfg.use_bme280:
            for addr in BME280_I2C_ADDRS:
                if _device_present(self.bus, addr):
                    self.bme_addr = addr
                    self._bme_calib = _bme280_setup(self.bus, addr)
                    self.bme_ok = self._bme_calib is not None
                    break

    def read(self):
        if self.cfg.simulate:
            return {
                "humidity": 45.0,
                "tempf": 72.0,
                "pressure": 101325.0,
                "light_lvl": 123.00,
                "uv_index": 3.2,
                "vis": 123,
                "ir": 80,
            }
        out = {
            "humidity": 0.0,
            "tempf": 0.0,
            "pressure": 0.0,
            "light_lvl": 0.0,
            "uv_index": None,
            "vis": None,
            "ir": None,
        }
        if self.bus is None:
            return out
        if self.si1145_ok:
            vis, ir, uv = _si1145_read(self.bus)
            if vis is not None:
                out["vis"] = vis
                out["ir"] = ir
                out["uv_index"] = (uv / 100.0) if uv is not None else None
                # light_lvl takes the visible channel; units are SI1145 counts,
                # not the Arduino ALS-PT19 voltage.
                out["light_lvl"] = float(vis)
        if self.htu_ok:
            rh, tc = _htu21d_read(self.bus)
            if tc is not None:
                out["tempf"] = tc * 9.0 / 5.0 + 32.0
            if rh is not None:
                out["humidity"] = rh
        if self.bme_ok and self._bme_calib is not None:
            bme = _bme280_read(self.bus, self.bme_addr, self._bme_calib)
            if bme:
                out["tempf"] = bme["tempf"]
                out["humidity"] = bme["humidity"]
                out["pressure"] = bme["pressure"]
        return out



# Linux /dev/i2c-* SMBus ioctl fallback (no python3-smbus needed).
I2C_SLAVE = 0x0703
I2C_SMBUS = 0x0720
I2C_SMBUS_WRITE = 0
I2C_SMBUS_READ = 1
I2C_SMBUS_QUICK = 0
I2C_SMBUS_BYTE = 1
I2C_SMBUS_BYTE_DATA = 2
I2C_SMBUS_I2C_BLOCK_DATA = 8
I2C_SMBUS_BLOCK_MAX = 32

import ctypes
import fcntl as _fcntl


class _i2c_smbus_data(ctypes.Union):
    _fields_ = [
        ("byte", ctypes.c_uint8),
        ("word", ctypes.c_uint16),
        ("block", ctypes.c_uint8 * (I2C_SMBUS_BLOCK_MAX + 2)),
    ]


class _i2c_smbus_ioctl_data(ctypes.Structure):
    _fields_ = [
        ("read_write", ctypes.c_uint8),
        ("command", ctypes.c_uint8),
        ("size", ctypes.c_uint32),
        ("data", ctypes.POINTER(_i2c_smbus_data)),
    ]


class _PosixSmbus(object):
    """Minimal smbus-compatible wrapper used on the 2016 BeagleBone image."""

    def __init__(self, bus_n):
        self.fd = os.open("/dev/i2c-%d" % bus_n, os.O_RDWR)

    def close(self):
        try:
            os.close(self.fd)
        except Exception:
            pass

    def _set(self, addr):
        _fcntl.ioctl(self.fd, I2C_SLAVE, addr)

    def _ioc(self, rw, command, size, data):
        args = _i2c_smbus_ioctl_data(rw, command, size, ctypes.pointer(data))
        _fcntl.ioctl(self.fd, I2C_SMBUS, args)

    def write_quick(self, addr):
        self._set(addr)
        data = _i2c_smbus_data()
        self._ioc(I2C_SMBUS_WRITE, 0, I2C_SMBUS_QUICK, data)

    def read_byte(self, addr):
        self._set(addr)
        data = _i2c_smbus_data()
        self._ioc(I2C_SMBUS_READ, 0, I2C_SMBUS_BYTE, data)
        return int(data.byte)

    def write_byte_data(self, addr, reg, val):
        self._set(addr)
        data = _i2c_smbus_data()
        data.byte = int(val) & 0xFF
        self._ioc(I2C_SMBUS_WRITE, int(reg) & 0xFF, I2C_SMBUS_BYTE_DATA, data)

    def read_byte_data(self, addr, reg):
        self._set(addr)
        data = _i2c_smbus_data()
        self._ioc(I2C_SMBUS_READ, int(reg) & 0xFF, I2C_SMBUS_BYTE_DATA, data)
        return int(data.byte)

    def read_i2c_block_data(self, addr, reg, length):
        self._set(addr)
        data = _i2c_smbus_data()
        length = int(length)
        if length < 1:
            return []
        if length > I2C_SMBUS_BLOCK_MAX:
            length = I2C_SMBUS_BLOCK_MAX
        data.block[0] = length
        self._ioc(I2C_SMBUS_READ, int(reg) & 0xFF, I2C_SMBUS_I2C_BLOCK_DATA, data)
        n = data.block[0]
        return [int(data.block[i + 1]) for i in range(n)]

    def write_i2c_block_data(self, addr, reg, values):
        self._set(addr)
        data = _i2c_smbus_data()
        values = list(values)
        n = len(values)
        if n > I2C_SMBUS_BLOCK_MAX:
            n = I2C_SMBUS_BLOCK_MAX
        data.block[0] = n
        for i, v in enumerate(values[:n]):
            data.block[i + 1] = int(v) & 0xFF
        self._ioc(I2C_SMBUS_WRITE, int(reg) & 0xFF, I2C_SMBUS_I2C_BLOCK_DATA, data)


def _open_smbus(bus_n):
    try:
        import smbus2
        return smbus2.SMBus(bus_n)
    except Exception:
        pass
    try:
        import smbus
        return smbus.SMBus(bus_n)
    except Exception:
        pass
    try:
        return _PosixSmbus(bus_n)
    except Exception:
        return None


def _device_present(bus, addr):
    try:
        bus.write_quick(addr)
        return True
    except Exception:
        try:
            bus.read_byte(addr)
            return True
        except Exception:
            return False


# ----- SI1145 (Adafruit breakout, addr 0x60) -----
_SI_PART_ID = 0x00
_SI_HW_KEY = 0x07
_SI_HW_KEY_VAL = 0x17
_SI_MEAS_RATE0 = 0x08
_SI_MEAS_RATE1 = 0x09
_SI_UCOEF0 = 0x13
_SI_COMMAND = 0x18
_SI_RESPONSE = 0x20
_SI_ALS_VIS0 = 0x22
_SI_ALS_IR0 = 0x24
_SI_AUX0 = 0x2C
_SI_PARAM_WR = 0x17
_SI_CMD_RESET = 0x01
_SI_CMD_PSALS_AUTO = 0x0F
_SI_CMD_PARAM_SET = 0xA0
_SI_PARAM_CHLIST = 0x01
_SI_CHLIST_VIS_IR_UV = 0xB0  # ALS VIS + IR + UV (AUX)
_SI_UCOEF = (0x7B, 0x6B, 0x01, 0x00)


def _si1145_setup(bus):
    try:
        part = bus.read_byte_data(SI1145_I2C_ADDR, _SI_PART_ID)
        if part not in (0x45, 0x46, 0x47):  # SI1145/46/47
            return False
        bus.write_byte_data(SI1145_I2C_ADDR, _SI_COMMAND, _SI_CMD_RESET)
        import time as _t
        _t.sleep(0.02)
        bus.write_byte_data(SI1145_I2C_ADDR, _SI_HW_KEY, _SI_HW_KEY_VAL)
        for i, val in enumerate(_SI_UCOEF):
            bus.write_byte_data(SI1145_I2C_ADDR, _SI_UCOEF0 + i, val)
        bus.write_byte_data(SI1145_I2C_ADDR, _SI_PARAM_WR, _SI_CHLIST_VIS_IR_UV)
        bus.write_byte_data(
            SI1145_I2C_ADDR, _SI_COMMAND, _SI_CMD_PARAM_SET | _SI_PARAM_CHLIST
        )
        bus.write_byte_data(SI1145_I2C_ADDR, _SI_MEAS_RATE0, 0xFF)
        bus.write_byte_data(SI1145_I2C_ADDR, _SI_MEAS_RATE1, 0x00)
        bus.write_byte_data(SI1145_I2C_ADDR, _SI_COMMAND, _SI_CMD_PSALS_AUTO)
        return True
    except Exception:
        return False


def _si1145_read(bus):
    try:
        vis = _read_u16(bus, SI1145_I2C_ADDR, _SI_ALS_VIS0)
        ir = _read_u16(bus, SI1145_I2C_ADDR, _SI_ALS_IR0)
        uv = _read_u16(bus, SI1145_I2C_ADDR, _SI_AUX0)
        return vis, ir, uv
    except Exception:
        return None, None, None


def _read_u16(bus, addr, reg):
    lo = bus.read_byte_data(addr, reg)
    hi = bus.read_byte_data(addr, reg + 1)
    return lo | (hi << 8)


# ----- HTU21D / Si7021 -----
_HTU_TEMP = 0xE3
_HTU_HUM = 0xE5


def _htu21d_read(bus):
    try:
        raw_t = _i2c_read_u16be(bus, HTU21D_I2C_ADDR, _HTU_TEMP)
        raw_h = _i2c_read_u16be(bus, HTU21D_I2C_ADDR, _HTU_HUM)
        raw_t &= 0xFFFC
        raw_h &= 0xFFFC
        tc = -46.85 + 175.72 * raw_t / 65536.0
        rh = -6.0 + 125.0 * raw_h / 65536.0
        return rh, tc
    except Exception:
        return None, None


def _i2c_read_u16be(bus, addr, reg):
    data = bus.read_i2c_block_data(addr, reg, 3)
    return (data[0] << 8) | data[1]


# ----- BME280 (optional, Pressure/Temp+Humidity header) -----
def _bme280_setup(bus, addr):
    try:
        chip = bus.read_byte_data(addr, 0xD0)
        if chip != 0x60:
            return None
        calib = {}
        calib.update(_bme_calib_block(bus, addr))
        bus.write_byte_data(addr, 0xF2, 0x01)  # ctrl_hum
        bus.write_byte_data(addr, 0xF4, 0x27)  # ctrl_meas
        bus.write_byte_data(addr, 0xF5, 0x00)  # config
        return calib
    except Exception:
        return None


def _bme_calib_block(bus, addr):
    c1 = bus.read_i2c_block_data(addr, 0x88, 24)
    c2 = bus.read_i2c_block_data(addr, 0xA1, 1)
    c3 = bus.read_i2c_block_data(addr, 0xE1, 7)

    def u16(b, i):
        return b[i] | (b[i + 1] << 8)

    def s16(b, i):
        v = u16(b, i)
        return v - 65536 if v > 32767 else v

    h4 = (c3[3] << 4) | (c3[4] & 0x0F)
    if h4 & 0x800:
        h4 -= 4096
    h5 = (c3[5] << 4) | (c3[4] >> 4)
    if h5 & 0x800:
        h5 -= 4096
    return {
        "T1": u16(c1, 0),
        "T2": s16(c1, 2),
        "T3": s16(c1, 4),
        "P1": u16(c1, 6),
        "P2": s16(c1, 8),
        "P3": s16(c1, 10),
        "P4": s16(c1, 12),
        "P5": s16(c1, 14),
        "P6": s16(c1, 16),
        "P7": s16(c1, 18),
        "P8": s16(c1, 20),
        "P9": s16(c1, 22),
        "H1": c2[0],
        "H2": s16(c3, 0),
        "H3": c3[2],
        "H4": h4,
        "H5": h5,
        "H6": c3[6] if c3[6] < 128 else c3[6] - 256,
    }


def _bme280_read(bus, addr, calib):
    try:
        d = bus.read_i2c_block_data(addr, 0xF7, 8)
        adc_p = (d[0] << 12) | (d[1] << 4) | (d[2] >> 4)
        adc_t = (d[3] << 12) | (d[4] << 4) | (d[5] >> 4)
        adc_h = (d[6] << 8) | d[7]
        tvar1 = (((adc_t >> 3) - (calib["T1"] << 1)) * calib["T2"]) >> 11
        tvar2 = (
            ((((adc_t >> 4) - calib["T1"]) * ((adc_t >> 4) - calib["T1"])) >> 12)
            * calib["T3"]
        ) >> 14
        t_fine = tvar1 + tvar2
        tc = ((t_fine * 5 + 128) >> 8) / 100.0

        var1 = t_fine - 128000
        var2 = var1 * var1 * calib["P6"] + ((var1 * calib["P5"]) << 17) + (calib["P4"] << 35)
        var1 = ((var1 * var1 * calib["P3"]) >> 8) + ((var1 * calib["P2"]) << 12)
        var1 = (((1 << 47) + var1) * calib["P1"]) >> 33
        if var1 == 0:
            pressure = 0.0
        else:
            p = 1048576 - adc_p
            p = (((p << 31) - var2) * 3125) // var1
            var1 = (calib["P9"] * (p >> 13) * (p >> 13)) >> 25
            var2 = (calib["P8"] * p) >> 19
            pressure = ((p + var1 + var2) >> 8) + (calib["P7"] << 4)
            pressure = pressure / 256.0  # Pa

        v_x1 = t_fine - 76800
        v_x1 = (
            ((((adc_h << 14) - (calib["H4"] << 20) - (calib["H5"] * v_x1)) + 16384) >> 15)
            * (
                (
                    (
                        (((v_x1 * calib["H6"]) >> 10)
                        * (((v_x1 * calib["H3"]) >> 11) + 32768))
                        >> 10
                    )
                    + 2097152
                )
                * calib["H2"]
                + 8192
            )
            >> 14
        )
        v_x1 = v_x1 - (((((v_x1 >> 15) * (v_x1 >> 15)) >> 7) * calib["H1"]) >> 4)
        if v_x1 < 0:
            v_x1 = 0
        if v_x1 > 419430400:
            v_x1 = 419430400
        humidity = (v_x1 >> 12) / 1024.0
        return {
            "tempf": tc * 9.0 / 5.0 + 32.0,
            "humidity": humidity,
            "pressure": pressure,
        }
    except Exception:
        return None
