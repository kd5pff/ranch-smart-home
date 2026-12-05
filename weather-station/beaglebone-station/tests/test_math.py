#!/usr/bin/env python3
"""Unit tests for rain, wind, vane lookup, averages, windows, and CSV format."""

from __future__ import print_function

import io
import shutil
import sys
import tempfile
import unittest
import os
from os.path import abspath, dirname, join

sys.path.insert(0, dirname(dirname(abspath(__file__))))

from bbweather.config import VaneScale
from bbweather.constants import RAIN_IN_PER_TIP, VANE_ADC10_TABLE, WIND_MPH_PER_HZ
from bbweather.math_wx import (
    adc10_to_raw12,
    adc10_to_volts_1v8,
    raw12_to_volts_1v8,
    vane_bands_1v8,

    DebounceCounter,
    RAIN_DEBOUNCE_S,
    Reading,
    WIND_DEBOUNCE_S,
    WeatherAccumulator,
    adc10_to_direction,
    rain_inches_from_tips,
    scale_iio_to_adc10,
    vector_average_direction,
    wind_mph_from_clicks,
)
from bbweather.hardware import parse_pin, HEADER_TO_GPIO, AIN_CHANNEL_TO_PIN


class RainTests(unittest.TestCase):
    def test_one_tip_is_011_inch(self):
        self.assertAlmostEqual(rain_inches_from_tips(1), 0.011)
        self.assertAlmostEqual(rain_inches_from_tips(1), RAIN_IN_PER_TIP)

    def test_ten_tips(self):
        self.assertAlmostEqual(rain_inches_from_tips(10), 0.110)

    def test_zero_and_fractional(self):
        self.assertEqual(rain_inches_from_tips(0), 0.0)
        self.assertAlmostEqual(rain_inches_from_tips(2.5), 0.0275)

    def test_mm_constant(self):
        from bbweather.constants import RAIN_MM_PER_TIP
        self.assertAlmostEqual(RAIN_MM_PER_TIP, 0.011 * 25.4, places=4)


class WindSpeedTests(unittest.TestCase):
    def test_one_hz_is_1_492_mph(self):
        self.assertAlmostEqual(wind_mph_from_clicks(1, 1.0), 1.492)
        self.assertAlmostEqual(wind_mph_from_clicks(1, 1.0), WIND_MPH_PER_HZ)

    def test_ten_clicks_in_one_second(self):
        self.assertAlmostEqual(wind_mph_from_clicks(10, 1.0), 14.92)

    def test_window_normalization(self):
        self.assertAlmostEqual(wind_mph_from_clicks(10, 2.0), 7.46)
        self.assertEqual(wind_mph_from_clicks(0, 1.0), 0.0)

    def test_zero_elapsed_defaults_to_one_second(self):
        self.assertAlmostEqual(wind_mph_from_clicks(2, 0.0), 2 * 1.492)


class VaneLookupTests(unittest.TestCase):
    def test_band_edges(self):
        self.assertEqual(adc10_to_direction(0), 113)
        self.assertEqual(adc10_to_direction(379), 113)
        self.assertEqual(adc10_to_direction(380), 68)
        self.assertEqual(adc10_to_direction(392), 68)
        self.assertEqual(adc10_to_direction(393), 90)
        self.assertEqual(adc10_to_direction(912), 0)
        self.assertEqual(adc10_to_direction(913), 293)
        self.assertEqual(adc10_to_direction(989), 270)
        self.assertEqual(adc10_to_direction(990), -1)
        self.assertEqual(adc10_to_direction(1023), -1)

    def test_every_official_band(self):
        expected_mids = {
            113: 370,
            68: 386,
            90: 400,
            158: 430,
            135: 480,
            203: 530,
            180: 580,
            23: 650,
            45: 720,
            248: 770,
            225: 820,
            338: 850,
            0: 900,
            293: 920,
            315: 950,
            270: 980,
        }
        for degrees, sample in expected_mids.items():
            self.assertEqual(
                adc10_to_direction(sample), degrees, msg="adc=%s" % sample
            )

    def test_table_has_sixteen_directions(self):
        self.assertEqual(len(VANE_ADC10_TABLE), 16)

    def test_ratio_fullscale_mapping(self):
        self.assertEqual(scale_iio_to_adc10(0), 0)
        self.assertEqual(scale_iio_to_adc10(4095), 1023)
        self.assertEqual(scale_iio_to_adc10(2048, VaneScale.RATIO_FULLSCALE), 512)

    def test_direct_1v8_mapping_compresses_into_low_bands(self):
        adc10 = scale_iio_to_adc10(4095, VaneScale.DIRECT_1V8_VS_5V_TABLE)
        self.assertEqual(adc10, int(round(1023 * 1.8 / 5.0)))
        self.assertEqual(adc10_to_direction(adc10), 113)



    def test_1v8_ratiometric_full_scale(self):
        # 10 kOhm to VDD_ADC 1.8 V: full scale 4095 raw == 1023 adc10 == 1.8 V
        self.assertEqual(scale_iio_to_adc10(0, VaneScale.RATIO_FULLSCALE), 0)
        self.assertEqual(scale_iio_to_adc10(4095, VaneScale.RATIO_FULLSCALE), 1023)
        self.assertAlmostEqual(raw12_to_volts_1v8(0), 0.0)
        self.assertAlmostEqual(raw12_to_volts_1v8(4095), 1.8)
        self.assertAlmostEqual(adc10_to_volts_1v8(0), 0.0)
        self.assertAlmostEqual(adc10_to_volts_1v8(1023), 1.8)

    def test_sixteen_1v8_bands_match_lookup(self):
        rows = vane_bands_1v8()
        self.assertEqual(len(rows), 16)
        seen = []
        for row in rows:
            mid = (row["adc10_lo"] + row["adc10_hi_excl"] - 1) // 2
            self.assertEqual(adc10_to_direction(row["adc10_lo"]), row["degrees"])
            self.assertEqual(adc10_to_direction(mid), row["degrees"])
            self.assertEqual(adc10_to_direction(row["adc10_hi_excl"] - 1), row["degrees"])
            # IIO mid count, scaled back, still in this band
            adc10 = scale_iio_to_adc10(row["raw12_mid"], VaneScale.RATIO_FULLSCALE)
            self.assertEqual(adc10_to_direction(adc10), row["degrees"], msg=str(row))
            self.assertAlmostEqual(row["volts_mid"], adc10_to_volts_1v8(mid), places=4)
            self.assertGreaterEqual(row["volts_mid"], 0.0)
            self.assertLess(row["volts_hi"], 1.8)
            seen.append(row["degrees"])
        self.assertEqual(len(set(seen)), 16)

    def test_raw12_roundtrip_in_bands(self):
        for adc10, degrees in ((0, 113), (379, 113), (912, 0), (989, 270)):
            raw = adc10_to_raw12(adc10)
            self.assertEqual(adc10_to_direction(scale_iio_to_adc10(raw)), degrees)



class AverageAndWindowsTests(unittest.TestCase):
    def test_vector_average_cardinal(self):
        self.assertEqual(vector_average_direction([0, 90]), 45)
        self.assertEqual(vector_average_direction([0, 0, 0]), 0)
        self.assertEqual(vector_average_direction([90, 90]), 90)

    def test_vector_average_wraps_north(self):
        avg = vector_average_direction([350, 10])
        self.assertTrue(avg <= 10 or avg >= 350, msg=str(avg))

    def test_empty_average_is_zero(self):
        self.assertEqual(vector_average_direction([]), 0)

    def test_two_minute_history_caps_at_120(self):
        acc = WeatherAccumulator()
        acc.start(0.0)
        for i in range(130):
            acc.update(float(i), 1.0, 90, 0)
        self.assertEqual(len(acc.hist_spd), 120)
        self.assertEqual(len(acc.hist_dir), 120)

    def test_session_gust_tracks_max(self):
        acc = WeatherAccumulator()
        acc.start(0.0)
        acc.update(1.0, 3.0, 90, 0)
        r = acc.update(2.0, 10.0, 180, 0)
        self.assertAlmostEqual(r.windgustmph, 10.0)
        self.assertEqual(r.windgustdir, 180)
        r = acc.update(3.0, 4.0, 0, 0)
        self.assertAlmostEqual(r.windgustmph, 10.0)
        self.assertEqual(r.windgustdir, 180)

    def test_ten_minute_gust_uses_buckets(self):
        acc = WeatherAccumulator()
        acc.start(0.0)
        acc.update(1.0, 20.0, 45, 0)
        r = acc.update(61.0, 5.0, 90, 0)
        self.assertAlmostEqual(r.windgustmph_10m, 20.0)
        self.assertEqual(r.windgustdir_10m, 45)

    def test_hourly_rain_resets_after_3600s(self):
        acc = WeatherAccumulator()
        acc.start(0.0)
        r = acc.update(1.0, 0.0, 0, 10)
        self.assertAlmostEqual(r.rainin, 0.110)
        r = acc.update(3600.0, 0.0, 0, 0)
        self.assertAlmostEqual(r.rainin, 0.0)
        r = acc.update(3601.0, 0.0, 0, 1)
        self.assertAlmostEqual(r.rainin, 0.011)

    def test_daily_rain_and_gust_reset_after_24h(self):
        acc = WeatherAccumulator()
        acc.start(0.0)
        acc.update(1.0, 12.0, 90, 5)
        r = acc.update(2.0, 1.0, 0, 0)
        self.assertAlmostEqual(r.dailyrainin, 0.055)
        self.assertAlmostEqual(r.windgustmph, 12.0)
        r = acc.update(86400.0, 1.0, 0, 0)
        self.assertAlmostEqual(r.dailyrainin, 0.0)
        self.assertAlmostEqual(r.windgustmph, 0.0)


class DebounceTests(unittest.TestCase):
    def test_rain_50ms(self):
        c = DebounceCounter(RAIN_DEBOUNCE_S)
        self.assertTrue(c.pulse(0.0))
        self.assertFalse(c.pulse(0.049))
        self.assertTrue(c.pulse(0.051))
        self.assertEqual(c.snapshot_and_reset(), 2)
        self.assertEqual(c.snapshot_and_reset(), 0)

    def test_wind_10ms(self):
        c = DebounceCounter(WIND_DEBOUNCE_S)
        self.assertTrue(c.pulse(1.0))
        self.assertFalse(c.pulse(1.010))  # equal to debounce: sketch uses >
        self.assertTrue(c.pulse(1.011))
        self.assertEqual(c.count, 2)


class CsvFormatTests(unittest.TestCase):
    def test_fifteen_fields_and_precision(self):
        r = Reading(
            winddir=113,
            windspeedmph=1.492,
            windgustmph=14.92,
            windgustdir=90,
            windspdmph_avg2m=3.0,
            winddir_avg2m=45,
            windgustmph_10m=8.5,
            windgustdir_10m=180,
            humidity=44.0,
            tempf=72.1,
            rainin=0.11,
            dailyrainin=0.22,
            pressure=101325.0,
            batt_lvl=0.0,
            light_lvl=12.3,
            clicks=1,
        )
        line = r.format_csv()
        parts = line.split(",")
        self.assertEqual(len(parts), 15)
        self.assertEqual(parts[0], "113")
        self.assertEqual(parts[1], "1.5")
        self.assertEqual(parts[2], "14.9")
        self.assertEqual(parts[3], "90")
        self.assertEqual(parts[10], "0.11")
        self.assertEqual(parts[12], "101325.00")
        self.assertEqual(parts[14], "12.30")
        debug = r.format_csv(pulse_debug=True)
        self.assertTrue(debug.startswith(line))
        self.assertIn(",pulses=1", debug)
        stripped = debug.split(",pulses=")[0]
        self.assertEqual(len(stripped.split(",")), 15)

    def test_extended_fields_come_after_ingest_fields(self):
        r = Reading(light_lvl=10, uv_index=3.2, vis=100, ir=80, vane_adc10=900, clicks=4)
        line = r.format_csv(pulse_debug=True, extended=True)
        head = line.split(",uv=")[0]
        self.assertEqual(len(head.split(",")), 15)
        self.assertIn(",uv=3.20", line)
        self.assertIn(",vis=100", line)
        self.assertIn(",pulses=4", line)


class PinParseTests(unittest.TestCase):
    def test_p9_23_is_gpio1_17(self):
        self.assertEqual(parse_pin("P9_23"), (1, 17))
        self.assertEqual(parse_pin("p9-23"), (1, 17))
        self.assertEqual(parse_pin("gpio49"), (1, 17))
        self.assertEqual(parse_pin("gpiochip1:17"), (1, 17))

    def test_ain2_is_p9_37(self):
        self.assertEqual(AIN_CHANNEL_TO_PIN[2], "P9_37")
        self.assertEqual(AIN_CHANNEL_TO_PIN[3], "P9_38")
        self.assertIn("P9_23", HEADER_TO_GPIO)

    def test_bad_pin_raises(self):
        with self.assertRaises(ValueError):
            parse_pin("P9_99")


class SimulateSmokeTests(unittest.TestCase):
    def test_simulate_emits_ingestible_lines(self):
        from weather_station import main
        from contextlib import redirect_stdout

        log_dir = tempfile.mkdtemp(prefix="bbweather-sim-")
        buf = io.StringIO()
        try:
            with redirect_stdout(buf):
                rc = main([
                    "--simulate", "--duration", "2.2", "--pulse-debug",
                    "--sim-wind-hz", "5", "--sim-vane-raw", "3600",
                    "--log-dir", log_dir,
                ])
            self.assertEqual(rc, 0)
            csvs = [n for n in os.listdir(log_dir) if n.startswith("weather-") and n.endswith(".csv")]
            self.assertEqual(len(csvs), 1, msg=os.listdir(log_dir))
        finally:
            shutil.rmtree(log_dir, ignore_errors=True)
        lines = [ln for ln in buf.getvalue().splitlines() if ln and not ln.startswith("#")]
        self.assertGreaterEqual(len(lines), 2)
        for ln in lines:
            body = ln.split(",pulses=")[0]
            parts = body.split(",")
            self.assertGreaterEqual(len(parts), 15, msg=ln)
            spd = float(parts[1])
            self.assertGreater(spd, 6.0)
            self.assertLess(spd, 9.0)


# contextlib.redirect_stdout is 3.4+; it exists in 3.4. Good.

if __name__ == "__main__":
    unittest.main(verbosity=2)
