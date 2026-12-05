#!/bin/sh
# Local syntax and logic tests. No network, no Adafruit account, no gate.
set -e
cd "$(dirname "$0")"
python3 -m py_compile arrival_logic.py aio_arrival.py tests/test_arrival_logic.py
python3 -m unittest tests.test_arrival_logic -v
if command -v g++ >/dev/null 2>&1; then
  sh firmware/run_tests.sh
fi
