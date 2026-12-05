# Firmware gate-1.0.1 draft

**Status (25 Nov 2026):** notes already existed in `../draft/firmware-api-open.md` (24 Nov). This folder adds testable decision logic and integration snippets. Nothing has been copied into the live tree `yunshan-relay`, which still runs **gate-1.0.0**. There is still no `/api/open` and no `gate_state` on the board.

## What 1.0.0 already has (reusable)

- Opto on GPIO5, active-low, 50 ms debounce, reported in `GET /api/status` as `opto{...}`.
- `OPTO_TRIGGER_ENABLED 0` (must stay 0 — the opto becomes a *state* input, not a trigger).
- `POST /api/trigger` with LAN allow-list, 500 ms pulse, 10 s cooldown, 5 s boot hold-off.
- Relay on the LA500UL **SBC** input (toggle). Blind arrival pulses are unsafe without the closed check.

## What 1.0.1 adds

- `OPTO_MEANS_CLOSED 1` and `ARRIVAL_COOLDOWN_MS 120000`.
- `GET /api/status` gains `"gate_state":"closed"|"not_closed"|"unknown"`.
- `POST /api/open`: same allow-list; pulses only if AUX1 N.C. close-limit says **confirmed closed**; otherwise 200 `opened:false` (or 503 if state is unknown). 120 s arrival cooldown.

## Wiring (power the operator off first)

AUX1 switches **OFF, ON, OFF** (Close Limit). Board 5V → AUX1 COM, AUX1 **N.C.** → Yunshan GPIO5 terminal, jumper opto GND to board GND. Prove with a meter and `/api/status` before enabling arrival: fully closed → opto active / `gate_state=closed`; open or moving → inactive / `not_closed`.

## Files

| File | Role |
|---|---|
| `config.h.draft` | Lines to add to `config.h` |
| `gate_open_logic.h` | Pure `decide()` (host-tested) |
| `gate_open_snippet.h` | How to wire it into `gate.h` |
| `test_gate_open_logic.cpp` | Host unit tests |
| `../draft/firmware-api-open.md` | Original 24 Nov notes (still valid) |

Run `sh run_tests.sh` here, or `sh ../run_tests.sh` from the adafruit folder. Do not flash until the owner reviews and says to.
