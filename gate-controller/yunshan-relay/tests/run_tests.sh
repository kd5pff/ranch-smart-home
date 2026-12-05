#!/bin/sh
# Host unit tests: gate logic + opto debounce/edge logic.
# gate-1.0.0: decide() no longer requires a token; IP allow-list, cooldown and pulse checks remain.
set -e
cd "$(dirname "$0")"
g++ -std=c++17 -Wall -Wextra -Werror -UNDEBUG -o /tmp/yg_test_gate test_gate_logic.cpp && /tmp/yg_test_gate
g++ -std=c++17 -Wall -Wextra -Werror -UNDEBUG -o /tmp/yg_test_opto test_opto_logic.cpp && /tmp/yg_test_opto
