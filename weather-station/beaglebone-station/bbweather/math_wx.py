"""Weather math and CSV formatting, matching WeatherStation_Efficient.ino."""

import math

from .constants import (
    CSV_FIELDS,
    GUST10_BUCKET_S,
    GUST10_BUCKETS,
    HIST_SECONDS,
    RAIN_DAY_S,
    RAIN_HOUR_S,
    RAIN_DEBOUNCE_S,
    RAIN_IN_PER_TIP,
    VANE_ADC10_TABLE,
    VANE_DISCONNECTED,
    WIND_DEBOUNCE_S,
    WIND_MPH_PER_HZ,
)
from .config import VaneScale


def wind_mph_from_clicks(clicks, elapsed_s=1.0):
    """Convert anemometer reed pulses over a window to mph.

    WeatherStation_Efficient assumes a 1 s report window and uses
    `clicks * 1.492`. This function generalizes that to any window:
    (clicks / elapsed_s) * 1.492, which is the XBee sketch form and equals
    the Efficient form when elapsed_s == 1.
    """
    if elapsed_s <= 0:
        elapsed_s = 1.0
    return (float(clicks) / elapsed_s) * WIND_MPH_PER_HZ


def rain_inches_from_tips(tips):
    return float(tips) * RAIN_IN_PER_TIP


def adc10_to_direction(adc10):
    """SparkFun vane table on a 10-bit 0-1023 scale. Returns degrees or -1."""
    adc = int(adc10)
    for upper, degrees in VANE_ADC10_TABLE:
        if adc < upper:
            return degrees
    return VANE_DISCONNECTED


def scale_iio_to_adc10(raw, mode=None, custom_scale=None, full_scale=4095.0):
    """Map a BeagleBone IIO raw count into Arduino 10-bit space."""
    if mode is None:
        mode = VaneScale.RATIO_FULLSCALE
    if custom_scale is None:
        custom_scale = 1023.0 / 4095.0
    raw_f = float(raw)
    if mode == VaneScale.RATIO_FULLSCALE:
        adc10 = raw_f * 1023.0 / full_scale
    elif mode == VaneScale.DIRECT_1V8_VS_5V_TABLE:
        adc10 = raw_f * 1023.0 / full_scale * (1.8 / 5.0)
    else:
        adc10 = raw_f * custom_scale
    return int(round(adc10))



def adc10_to_volts_1v8(adc10):
    """Voltage at AIN when VDD_ADC is 1.8 V and the 10 kOhm divider is ratiometric."""
    return (float(adc10) / 1023.0) * 1.8


def adc10_to_raw12(adc10, full_scale=4095.0):
    """12-bit IIO count corresponding to an Arduino 10-bit count at the same ratio."""
    return int(round(float(adc10) * full_scale / 1023.0))


def raw12_to_volts_1v8(raw, full_scale=4095.0):
    return (float(raw) / full_scale) * 1.8


def vane_bands_1v8():
    """16 SparkFun bands for the 1.8 V / 10 kOhm / P9_32 hookup.

    Each row is a dict:
      degrees, adc10_lo, adc10_hi_excl, volts_mid, raw12_mid,
      volts_lo, volts_hi, raw12_lo, raw12_hi
    volts are at the AIN pin vs GNDA_ADC, 0-1.8 V. raw12 is IIO in_voltageN_raw.
    """
    rows = []
    lo = 0
    for hi, deg in VANE_ADC10_TABLE:
        # Inclusive top of the band for mid/high display; lookup still uses adc < hi.
        last = hi - 1 if hi > lo else lo
        mid = (lo + last) // 2
        rows.append({
            "degrees": deg,
            "adc10_lo": lo,
            "adc10_hi_excl": hi,
            "volts_lo": adc10_to_volts_1v8(lo),
            "volts_mid": adc10_to_volts_1v8(mid),
            "volts_hi": adc10_to_volts_1v8(last),
            "raw12_lo": adc10_to_raw12(lo),
            "raw12_mid": adc10_to_raw12(mid),
            "raw12_hi": adc10_to_raw12(last),
        })
        lo = hi
    return rows


def vector_average_direction(degrees):
    """2-minute wind direction, WeatherStation_Efficient cos/sin method."""
    if not degrees:
        return 0
    sum_x = 0.0
    sum_y = 0.0
    for d in degrees:
        r = d * 0.0174533  # same constant as the sketch
        sum_x += math.cos(r)
        sum_y += math.sin(r)
    ang = math.atan2(sum_y, sum_x) * 57.29578
    if ang < 0:
        ang += 360.0
    return int(ang + 0.5)


class DebounceCounter(object):
    """ISR-style counter: increment only if the last accepted pulse is older than debounce_s."""

    def __init__(self, debounce_s):
        self.debounce_s = debounce_s
        self.count = 0
        self.last_t = -1e9

    def pulse(self, t):
        # Match Arduino millis() integer compare: accept only if (now - last) > debounce_ms.
        now_ms = int(round(t * 1000.0))
        last_ms = int(round(self.last_t * 1000.0))
        debounce_ms = int(round(self.debounce_s * 1000.0))
        if now_ms - last_ms > debounce_ms:
            self.last_t = t
            self.count += 1
            return True
        return False

    def snapshot_and_reset(self):
        clicks = self.count
        self.count = 0
        return clicks


class Reading(object):
    def __init__(self, **kwargs):
        self.winddir = 0
        self.windspeedmph = 0.0
        self.windgustmph = 0.0
        self.windgustdir = 0
        self.windspdmph_avg2m = 0.0
        self.winddir_avg2m = 0
        self.windgustmph_10m = 0.0
        self.windgustdir_10m = 0
        self.humidity = 0.0
        self.tempf = 0.0
        self.rainin = 0.0
        self.dailyrainin = 0.0
        self.pressure = 0.0
        self.batt_lvl = 0.0
        self.light_lvl = 0.0
        self.clicks = 0
        self.rain_tips = 0
        self.uv_index = None
        self.vis = None
        self.ir = None
        self.vane_adc10 = None
        self.vane_raw = None
        for key, value in kwargs.items():
            setattr(self, key, value)

    def format_csv(self, pulse_debug=False, extended=False):
        """15-field CSV matching WeatherStation_Efficient / weather_ingest.py.

        Integers for directions, 1 decimal for speeds / humidity / temp,
        2 decimals for rain / pressure / batt / light. Optional ,pulses=N
        is stripped by the Pi ingest parser. Extra fields after the 15th
        are ignored by ingest.
        """
        parts = [
            "%d" % int(self.winddir),
            "%.1f" % self.windspeedmph,
            "%.1f" % self.windgustmph,
            "%d" % int(self.windgustdir),
            "%.1f" % self.windspdmph_avg2m,
            "%d" % int(self.winddir_avg2m),
            "%.1f" % self.windgustmph_10m,
            "%d" % int(self.windgustdir_10m),
            "%.1f" % self.humidity,
            "%.1f" % self.tempf,
            "%.2f" % self.rainin,
            "%.2f" % self.dailyrainin,
            "%.2f" % self.pressure,
            "%.2f" % self.batt_lvl,
            "%.2f" % self.light_lvl,
        ]
        line = ",".join(parts)
        if extended:
            if self.uv_index is not None:
                line += ",uv=%.2f" % self.uv_index
            if self.vis is not None:
                line += ",vis=%s" % self.vis
            if self.ir is not None:
                line += ",ir=%s" % self.ir
            if self.vane_adc10 is not None:
                line += ",adc10=%s" % self.vane_adc10
        if pulse_debug:
            line += ",pulses=%d" % int(self.clicks)
        return line


class WeatherAccumulator(object):
    """Rolling state for gusts, 2-minute averages, and rain windows.

    Window behaviour matches WeatherStation_Efficient, not the later XBee
    sketch (which uses 60 one-minute rain buckets and resets the 1 s gust
    every minute). See the README for the differences.
    """

    def __init__(self):
        self.hist_spd = []
        self.hist_dir = []
        self.gust10_spd = [0.0] * GUST10_BUCKETS
        self.gust10_dir = [0] * GUST10_BUCKETS
        self.gust_bucket = 0
        self.gust_bucket_start = 0.0
        self.rain_hour_tips = 0.0
        self.rain_day_tips = 0.0
        self.last_rain_hour_t = 0.0
        self.day_start_t = 0.0
        self.windgustmph = 0.0
        self.windgustdir = 0
        self.started = False

    def start(self, t):
        self.gust_bucket_start = t
        self.last_rain_hour_t = t
        self.day_start_t = t
        self.started = True

    def update(self, t, windspeedmph, winddir, rain_tips):
        if not self.started:
            self.start(t)

        if windspeedmph > self.windgustmph:
            self.windgustmph = windspeedmph
            self.windgustdir = winddir

        self.hist_spd.append(windspeedmph)
        self.hist_dir.append(winddir)
        if len(self.hist_spd) > HIST_SECONDS:
            self.hist_spd.pop(0)
            self.hist_dir.pop(0)
        n = len(self.hist_spd)
        avg_spd = (sum(self.hist_spd) / n) if n else 0.0
        avg_dir = vector_average_direction(self.hist_dir) if n else 0

        if t - self.gust_bucket_start >= GUST10_BUCKET_S:
            self.gust_bucket_start = t
            self.gust_bucket = (self.gust_bucket + 1) % GUST10_BUCKETS
            self.gust10_spd[self.gust_bucket] = 0.0
            self.gust10_dir[self.gust_bucket] = 0
        if windspeedmph > self.gust10_spd[self.gust_bucket]:
            self.gust10_spd[self.gust_bucket] = windspeedmph
            self.gust10_dir[self.gust_bucket] = winddir
        gust10 = 0.0
        gust10_dir = 0
        for i in range(GUST10_BUCKETS):
            if self.gust10_spd[i] > gust10:
                gust10 = self.gust10_spd[i]
                gust10_dir = self.gust10_dir[i]

        self.rain_hour_tips += rain_tips
        self.rain_day_tips += rain_tips
        if t - self.last_rain_hour_t >= RAIN_HOUR_S:
            self.last_rain_hour_t = t
            self.rain_hour_tips = 0.0
        if t - self.day_start_t >= RAIN_DAY_S:
            self.day_start_t = t
            self.rain_day_tips = 0.0
            self.windgustmph = 0.0

        return Reading(
            winddir=winddir,
            windspeedmph=windspeedmph,
            windgustmph=self.windgustmph,
            windgustdir=self.windgustdir,
            windspdmph_avg2m=avg_spd,
            winddir_avg2m=avg_dir,
            windgustmph_10m=gust10,
            windgustdir_10m=gust10_dir,
            rainin=rain_inches_from_tips(self.rain_hour_tips),
            dailyrainin=rain_inches_from_tips(self.rain_day_tips),
            clicks=0,
            rain_tips=rain_tips,
        )
