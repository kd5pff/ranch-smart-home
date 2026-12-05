"""Pin map and runtime config for the homemade BeagleBone weather cape.

Almost every cape-to-header assignment is UNVERIFIED. The silkscreen and
the official BeagleBone Green pin names are solid; which RJ11 conductor
lands on which P8/P9 pin was not confirmed from a schematic (none was
found) or a continuity trace. Edit the constants below after walking the
meter checklist in the README, or pass --pin-rain / --pin-wspeed / --ain-wdir.

BeagleBone analog inputs are 1.8 V MAX. The authorized vane hookup is a
10 kOhm from VDD_ADC P9_32 (1.8 V) into the SparkFun network, GNDA_ADC
P9_34, and an AIN on the wiper. Do not excite the vane from 5 V or 3.3 V
into AIN2/AIN3, and check the voltage at the AIN pin before leaving the
vane connected if the cape has not been continuity-checked.
"""

import os


# Official BeagleBone Green header names (not cape-specific):
# AIN0=P9_39, AIN1=P9_40, AIN2=P9_37, AIN3=P9_38,
# AIN4=P9_35, AIN5=P9_36, AIN6=P9_33,
# VDD_ADC (1.8 V) = P9_32, GNDA_ADC = P9_34
# I2C2 SCL=P9_19, SDA=P9_20
# VDD_5V input = P9_5 / P9_6 (cape PWR terminal continuity-checked to these)
# DGND = P9_1 / P9_2, SYS_5V = P9_7 / P9_8, VDD_3V3 = P9_3 / P9_4

class VaneScale(object):
    """How to turn a 12-bit IIO count (0-4095, 0-1.8 V) into Arduino 10-bit space.

    RATIO_FULLSCALE (default): 10 kOhm from VDD_ADC P9_32 (1.8 V) to the
        SparkFun vane, GNDA_ADC P9_34, AIN to the wiper. Ratiometric, so
        full-scale 4095 == full-scale 1023. adc10 = raw * 1023 / 4095.
    DIRECT_1V8_VS_5V_TABLE: only if someone applies the 5 V Arduino voltages
        directly against a 1.8 V AIN without a matching 10 k / VDD_ADC feed.
        adc10 = raw * 1023 / 4095 * (1.8 / 5.0). Bands collapse; do not use
        for the 10 k / P9_32 hookup.
    CUSTOM: adc10 = raw * custom_scale.
    """

    RATIO_FULLSCALE = "ratio_fullscale"
    DIRECT_1V8_VS_5V_TABLE = "direct_1v8_vs_5v_table"
    CUSTOM = "custom"


# Silkscreen on the cape's aux header: VCC GND SCK SDA AIN2 AIN3 P9_23
# SCK is almost certainly SCL (I2C2). AIN2=P9_37, AIN3=P9_38, P9_23=GPIO1_17.
CAPE_AUX_HEADER = ("VCC", "GND", "SCK", "SDA", "AIN2", "AIN3", "P9_23")

# UNVERIFIED defaults. Hardware mode refuses to start if any of these is
# still marked unverified unless --accept-unverified is passed.
PIN_RAIN_DEFAULT = "UNVERIFIED:P9_15"      # rain-gauge reed; GPIO, not AIN
PIN_WSPEED_DEFAULT = "UNVERIFIED:P9_23"    # anemometer reed; P9_23 is labeled
AIN_WDIR_DEFAULT = "UNVERIFIED:2"          # IIO in_voltage2_raw = AIN2 = P9_37
I2C_BUS_DEFAULT = 2                        # /dev/i2c-2, standard cape I2C

# Relays on the cape are NOT driven by this program.
PIN_RELAY_K1 = "UNVERIFIED:unused"
PIN_RELAY_K2 = "UNVERIFIED:unused"


class StationConfig(object):
    def __init__(self, **kwargs):
        self.pin_rain = PIN_RAIN_DEFAULT
        self.pin_wspeed = PIN_WSPEED_DEFAULT
        self.ain_wdir = AIN_WDIR_DEFAULT
        self.i2c_bus = I2C_BUS_DEFAULT
        self.i2c_dev = "/dev/i2c-2"
        self.vane_scale = VaneScale.RATIO_FULLSCALE
        self.vane_custom_scale = 1023.0 / 4095.0
        self.pulse_debug = False
        self.extended = False
        self.simulate = False
        self.report_s = 1.0
        self.accept_unverified = False
        self.use_si1145 = True
        self.use_bme280 = True
        self.use_htu21d = True
        # light_lvl in the 15-field CSV is SI1145 visible (raw counts), not the
        # Arduino ALS-PT19 voltage. See README.
        self.extra_notes = []
        for key, value in kwargs.items():
            if not hasattr(self, key):
                raise TypeError("unexpected StationConfig field: %s" % key)
            setattr(self, key, value)

    def unverified_items(self):
        items = []
        for name, value in (
            ("pin_rain", self.pin_rain),
            ("pin_wspeed", self.pin_wspeed),
            ("ain_wdir", self.ain_wdir),
        ):
            if str(value).upper().startswith("UNVERIFIED"):
                items.append("%s=%s" % (name, value))
        items.append(
            "vane_scale=%s (10k/P9_32 ratiometric 1.8 V)"
            % self.vane_scale
        )
        return items

    def require_verified(self):
        if self.simulate or self.accept_unverified:
            return
        pending = [
            i for i in self.unverified_items()
            if i.startswith("pin_") or i.startswith("ain_")
        ]
        if pending:
            raise SystemExit(
                "Refusing to open hardware pins that are still marked UNVERIFIED:\n  "
                + "\n  ".join(pending)
                + "\nEdit bbweather/config.py, pass --pin-rain / --pin-wspeed / --ain-wdir, "
                "or run --simulate / --accept-unverified."
            )

    def rain_pin_name(self):
        return _strip_unverified(self.pin_rain)

    def wspeed_pin_name(self):
        return _strip_unverified(self.pin_wspeed)

    def ain_channel(self):
        return int(_strip_unverified(self.ain_wdir))


def _strip_unverified(value):
    text = str(value).strip()
    prefix = "UNVERIFIED:"
    if text.upper().startswith(prefix):
        return text[len(prefix):].strip()
    return text
