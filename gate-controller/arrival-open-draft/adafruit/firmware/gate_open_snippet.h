// Integration notes for adding POST /api/open to gate.h. Draft only — not compiled here.
// Published tree: yunshan-relay, firmware gate-1.0.2, which already emits gate_state.
// Relay wiring there is COM and NO across OPN and COM, not SBC.
//
// 1. #include "gate_open_logic.h"
// 2. Add a second Cooldown arrivalCd(ARRIVAL_COOLDOWN_MS); keep existing cooldown for /api/trigger.
// 3. gate-1.0.2 statusJson() already appends gate_state (closed / not_closed).
//    Keep that field; /api/open reads it and does not invent a second one.
// 4. New handler handleOpen(), wired as server.on("/api/open", HTTP_POST, handleOpen);
//    Non-POST on /api/open returns 405.
//
// handleOpen() follows the same LAN / STA-interface allow-list as handleTrigger(), then:
//
//   gateopen::Inputs in{
//     ipOk, ready(), arrivalCd.ready(now), pinOn || pulse.on(),
//     OPTO_MEANS_CLOSED, optoIn.stableActive()
//   };
//   switch (gateopen::decide(in)) {
//     case NOT_LAN:       403 {"ok":false,"error":"not allowed from this network"}
//     case NOT_READY:     503 {"ok":false,"error":"not ready ..."}
//     case UNKNOWN_STATE: 503 {"ok":false,"opened":false,"reason":"unknown_state","gate_state":"unknown"}
//     case ALREADY_OPEN:  200 {"ok":true,"opened":false,"reason":"already_open_or_moving","gate_state":"..."}
//                         (do not pulse, do not mark arrival cooldown)
//     case BUSY:          409
//     case COOLDOWN:      429 + Retry-After + arrivalCd.remainingSec(now)
//     case OPEN:          startPulse(now); cooldown.mark(now); arrivalCd.mark(now);
//                         last_trigger_source = "http-open";
//                         200 {"ok":true,"opened":true,"pulse_ms":500,"gate_state":"closed",...}
//   }
//
// /api/trigger is unchanged (10 s cooldown, no gate_state check). It pulses the OPEN
// contact (COM–NO across OPN). It is not an SBC toggle.
