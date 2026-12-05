# Arrival-open notes (draft, not in gate-1.0.2)

The published controller is [`yunshan-relay`](../../../yunshan-relay), firmware **gate-1.0.2**.

That tree already:

- Reports `gate_state` on `GET /api/status` (`closed` when the opto is stable-active, otherwise `not_closed`) because `OPTO_MEANS_CLOSED` is 1.
- Pulses a dry contact: **COM and NO** across the LA500UL expansion board **OPN (+)** and **COM (−)**. **Not SBC.** **Never NC** (NC would hold OPEN whenever the relay is off). A pulse is an OPEN request, not a toggle that closes the gate.

**`POST /api/open` is not in gate-1.0.2.** Nothing in this folder has been copied into `yunshan-relay` or flashed.

## What gate-1.0.2 already has

- Opto on GPIO5, active-low, 50 ms debounce, reported in `GET /api/status` as `opto{...}` and as `gate_state`.
- `OPTO_TRIGGER_ENABLED 0` (the opto is state, not a trigger).
- `POST /api/trigger` with the LAN allow-list, a 500 ms pulse, a 10 s cooldown, and a 5 s boot hold-off. It does not check `gate_state` before pulsing OPEN.
- Relay wiring: COM and NO across OPN and COM. Not SBC.

## What this draft would add

- `ARRIVAL_COOLDOWN_MS 120000`.
- `POST /api/open`: same allow-list; pulses only if `gate_state` is **closed**; otherwise 200 `opened:false` (or 503 if state is unknown). 120 s arrival cooldown.

Pulsing OPEN while the gate is moving is still refused here, even though the contact is not SBC.

## Opto wiring (power the operator off first)

AUX1 switches **OFF, ON, OFF** (Close Limit). Board 5V → AUX1 COM, AUX1 **N.C.** → Yunshan GPIO5 terminal, jumper opto GND to board GND. Prove with a meter and `/api/status` before enabling arrival: fully closed → opto active / `gate_state=closed`; open or moving → inactive / `not_closed`.

## Files

| File | Role |
|---|---|
| `config.h.draft` | Lines still missing from gate-1.0.2 `config.h` |
| `gate_open_logic.h` | Pure `decide()` (host-tested) |
| `gate_open_snippet.h` | How to wire it into `gate.h` |
| `test_gate_open_logic.cpp` | Host unit tests |
| `../draft/firmware-api-open.md` | Original proposal, updated to match gate-1.0.2 |

Run `sh run_tests.sh` here, or `sh ../run_tests.sh` from the adafruit folder. Do not flash until the owner reviews and says to.
