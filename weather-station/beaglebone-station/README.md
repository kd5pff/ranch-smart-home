# BeagleBone Green weather station

A Python 3.4-compatible port of the Arduino `WeatherStation_Efficient` sketch for a BeagleBone Green with a homemade
weather cape. It prints the same 15-field CSV the Pi's `ranch-bridge/weather/weather_ingest.py` parses, and with
`--tcp-host` / `--tcp-port` it sends the lines to the Pi (the Pi listens on UDP/TCP 4211 and treats this station as the
primary feed, failing over to the XBee path when it goes stale).

Layout: `weather_station.py` (entry point), `bbweather/` (config, GPIO/ADC/I2C drivers for BME280 / HTU21D / SI1145 /
MPL3115-class sensors, sensor math, logging), `systemd/` (service unit and a GPIO pin-mux prep script),
`config/logging.ini`, `tests/`.

Run the unit tests with `python3 tests/test_math.py` and `python3 tests/test_logging.py`.

Set the destination in the systemd unit (`--tcp-host RANCH_BRIDGE_IP --tcp-port 4211`) and verify the pin map
(`--pin-rain`, `--pin-wspeed`, `--ain-wdir`) against your own cape before enabling the unit.
