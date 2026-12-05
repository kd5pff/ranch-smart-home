# Proposed `/api/open` (draft, not applied)

Published tree: `yunshan-relay`, firmware **gate-1.0.2**.

gate-1.0.2 already reports `gate_state` (`closed` or `not_closed`) and pulses **COM and NO** across the LA500UL **OPN (+)** and **COM (−)**. That is an OPEN contact, **not SBC**. Do not copy this draft in or flash it until the owner reviews it.

## config.h

gate-1.0.2 already has `OPTO_MEANS_CLOSED 1`. The draft only adds the arrival cooldown:

```c
#define ARRIVAL_COOLDOWN_MS 120000UL
```

## /api/status

gate-1.0.2 already sends `"gate_state":"closed"|"not_closed"` from the debounced opto
(`closed` when `opto.stableActive()`). No new secrets.

## POST /api/open

Not in gate-1.0.2. Same LAN allow-list, boot hold-off, busy (409), and pulse watchdog as `/api/trigger`.

Then, in order:

1. If `gate_state != closed` → HTTP 200, JSON
   `{"ok":true,"opened":false,"reason":"already_open_or_moving","gate_state":"..."}`
   and do **not** pulse. (A 200 lets IFTTT show success when the gate is already open.)
2. If a dedicated arrival cooldown is not ready → 429 with `retry_after_s`.
3. Otherwise start the 500 ms pulse, mark both cooldowns, `last_trigger_source="http-open"`.

`POST /api/trigger` stays the manual OPEN pulse for the hold-to-open page (10 s cooldown, no `gate_state` check). It is not an SBC toggle.

## Tests

Extend `tests/test_gate_logic.cpp` with: closed → OK; not_closed → no pulse; unknown → no pulse;
allow-list still 403 for off-LAN; arrival cooldown 120 s; `/api/trigger` still works when open.
