"""Math constants and the SparkFun wind-vane ADC table.

Taken from the owner's WeatherStation_Efficient sketch (and the later
xbee_weather_station.ino, which uses the same vane table and mph/tip
constants). These match the official SparkFun Weather Shield example.

Written for Python 3.4 (the 2016 BeagleBone image) as well as newer CPython.
"""

# SparkFun / Davis anemometer: 1.492 mph per Hz (one reed pulse per revolution).
WIND_MPH_PER_HZ = 1.492

# SparkFun weather-meter rain bucket.
RAIN_IN_PER_TIP = 0.011
RAIN_MM_PER_TIP = 0.2794  # 0.011 in * 25.4 mm/in

# Debounce, from WeatherStation_Efficient. The XBee sketch uses 10 ms for both.
WIND_DEBOUNCE_S = 0.010
RAIN_DEBOUNCE_S = 0.050

REPORT_S = 1.0
HIST_SECONDS = 120          # 2-minute average window
GUST10_BUCKETS = 10         # one-minute buckets for 10-minute gust
GUST10_BUCKET_S = 60.0
RAIN_HOUR_S = 3600.0        # Efficient resets the whole hour accumulator
RAIN_DAY_S = 86400.0        # Efficient: 24 h of uptime, not local midnight

# Wind-vane lookup: first ADC count that is *not* in the band, on a 10-bit
# (0-1023) scale as used by an Arduino Uno. Official SparkFun Weather Shield
# hookup-guide bands, copied verbatim from WeatherStation_Efficient.ino.
#
# Hardware (ratiometric, safe for the BeagleBone 1.8 V AIN):
#   10 kOhm from VDD_ADC P9_32 (1.8 V) into the SparkFun vane network,
#   vane ground to GNDA_ADC P9_34, wiper to an AIN pin (default AIN2 / P9_37).
# That is the same 10 kOhm / vane divider the Arduino used at 5 V, so the
# *ratios* match. Scale IIO counts with RATIO_FULLSCALE:
#   adc10 = raw12 * 1023 / 4095
#   volts = raw12 / 4095 * 1.8
# A disconnected / open cable (adc10 >= 990) returns -1.
#
VANE_ADC10_TABLE = (
    (380, 113),  # ESE
    (393, 68),   # ENE
    (414, 90),   # E
    (456, 158),  # SSE
    (508, 135),  # SE
    (551, 203),  # SSW
    (615, 180),  # S
    (680, 23),   # NNE
    (746, 45),   # NE
    (801, 248),  # WSW
    (833, 225),  # SW
    (878, 338),  # NNW
    (913, 0),    # N
    (940, 293),  # WNW
    (967, 315),  # NW
    (990, 270),  # W
)

VANE_DISCONNECTED = -1

# 15-field CSV order consumed by ranch-bridge weather_ingest.py
CSV_FIELDS = (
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
    "pressure",
    "batt_lvl",
    "light_lvl",
)

# I2C addresses
SI1145_I2C_ADDR = 0x60
# MPL3115A2 is also 0x60 — do not fit one on the same bus as the SI1145.
HTU21D_I2C_ADDR = 0x40  # Si7021 is also 0x40
BME280_I2C_ADDRS = (0x76, 0x77)
