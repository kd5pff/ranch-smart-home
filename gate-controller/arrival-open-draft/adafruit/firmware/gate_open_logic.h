#pragma once
// Pure /api/open decision logic (no Arduino). Draft only.
// Not copied into yunshan-relay (gate-1.0.2) and not flashed.
// gate-1.0.2 already reports gate_state and pulses OPN via COM–NO, not SBC.
#include <stdint.h>

namespace gateopen {

enum class Verdict { OPEN, ALREADY_OPEN, UNKNOWN_STATE, NOT_LAN, NOT_READY, COOLDOWN, BUSY };

struct Inputs {
  bool ipOk;
  bool ready;              // Wi-Fi STA up, not OTA, past boot hold-off
  bool arrivalCooldownReady;
  bool relayAlreadyOn;
  bool stateKnown;         // OPTO_MEANS_CLOSED compiled in
  bool confirmedClosed;    // opto stable-active on AUX1 N.C. close-limit
};

inline Verdict decide(const Inputs& in) {
  if (!in.ipOk) return Verdict::NOT_LAN;             // 403
  if (!in.ready) return Verdict::NOT_READY;          // 503
  if (!in.stateKnown) return Verdict::UNKNOWN_STATE; // 503, no pulse
  if (!in.confirmedClosed) return Verdict::ALREADY_OPEN; // 200 opened:false, no pulse
  if (in.relayAlreadyOn) return Verdict::BUSY;       // 409
  if (!in.arrivalCooldownReady) return Verdict::COOLDOWN; // 429
  return Verdict::OPEN;                              // 200, pulse
}

// Opto active (GPIO5 LOW, debounced) + N.C. close-limit wiring => confirmed closed.
inline const char* stateName(bool stateKnown, bool confirmedClosed) {
  if (!stateKnown) return "unknown";
  return confirmedClosed ? "closed" : "not_closed";
}

}  // namespace gateopen
