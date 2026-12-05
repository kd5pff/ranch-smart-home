#!/bin/sh
set -e
cd "$(dirname "$0")"
g++ -std=c++17 -Wall -Wextra -UNDEBUG -o /tmp/test_gate_open_logic test_gate_open_logic.cpp
/tmp/test_gate_open_logic
rm -f /tmp/test_gate_open_logic
