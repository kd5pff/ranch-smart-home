#pragma once
// Pure debounce + edge logic for the optocoupler input (no Arduino deps, host-testable).
// rawActive = the input is energised (on the Yunshan board the PC817 pulls GPIO5 LOW when the
// input terminal is driven, so the firmware passes rawActive = (digitalRead(5) == LOW)).
#include <stdint.h>

namespace opto {

class EdgeDebounce {
 public:
  explicit EdgeDebounce(uint32_t debounceMs) : db_(debounceMs) {}

  // Feed every loop. Returns true exactly once per debounced inactive->active transition,
  // and only after the input has first been seen stably INACTIVE (so an input that is already
  // active at boot, or held on, never fires; it must be released and pressed again).
  bool update(uint32_t now, bool rawActive) {
    if (!init_) { init_ = true; raw_ = stable_ = rawActive; tChange_ = now; armed_ = false; return false; }
    if (rawActive != raw_) { raw_ = rawActive; tChange_ = now; }
    bool settled = (uint32_t)(now - tChange_) >= db_;
    if (settled && raw_ != stable_) {
      stable_ = raw_;
      if (stable_) { activations_++; if (armed_) { armed_ = false; edges_++; return true; } }
      else armed_ = true;                       // released: next press may fire
    }
    if (settled && !stable_) armed_ = true;     // covers boot: stably inactive -> armed
    return false;
  }
  bool stableActive() const { return stable_; }
  bool rawActive() const { return raw_; }
  bool armed() const { return armed_; }
  uint32_t edges() const { return edges_; }
  uint32_t activations() const { return activations_; }

 private:
  uint32_t db_;
  bool init_ = false, raw_ = false, stable_ = false, armed_ = false;
  uint32_t tChange_ = 0, edges_ = 0, activations_ = 0;
};

}  // namespace opto
