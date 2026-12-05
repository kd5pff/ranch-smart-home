# Proposed firmware additions (gate-1.0.1) — draft, not applied

Live tree stays at `yunshan-relay` / firmware **gate-1.0.0**.
Do not copy these into that tree or flash until the owner reviews.

## config.h

```c
// Opto (GPIO5) is wired to LA500 AUX Close Limit, N.C. contact, fail-safe:
// opto active (pin LOW) means "confirmed fully closed".
// Leave OPTO_TRIGGER_ENABLED 0 — this input is state, not a trigger.
#define OPTO_MEANS_CLOSED 1
#define ARRIVAL_COOLDOWN_MS 120000UL
```

## /api/status

Add `"gate_state":"closed"|"not_closed"|"unknown"` derived from the debounced opto
when `OPTO_MEANS_CLOSED` is 1 (`closed` iff `opto.stableActive()`). No other new secrets.

## POST /api/open

Same LAN allow-list, boot hold-off, busy (409), and pulse watchdog as `/api/trigger`.

Then, in order:

1. If `gate_state != closed` → HTTP 200, JSON
   `{"ok":true,"opened":false,"reason":"already_open_or_moving","gate_state":"..."}`
   and do **not** pulse. (A 200 lets IFTTT show success when the gate is already open.)
2. If a dedicated arrival cooldown is not ready → 429 with `retry_after_s`.
3. Otherwise start the 500 ms pulse, mark both cooldowns, `last_trigger_source="http-open"`.

`POST /api/trigger` stays the manual toggle for the hold-to-open/close page (10 s cooldown).

## Tests

Extend `tests/test_gate_logic.cpp` with: closed → OK; not_closed → no pulse; unknown → no pulse;
allow-list still 403 for off-LAN; arrival cooldown 120 s; `/api/trigger` still works when open.
