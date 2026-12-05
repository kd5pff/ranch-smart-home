#pragma once
#include <stdint.h>
namespace safety {
constexpr uint32_t FAILSAFE_MS = 500;
constexpr bool CAN_ARM = false;
constexpr bool CAN_DRIVE = false;
// v0.2.0: per-channel servo tuner outputs exist (servo_tuner.h). Drive/arm stay unavailable.
constexpr bool CAN_SERVO_TUNE = true;
struct State {
  bool failsafe = true;
  bool everAcceptedDrive = false;
  uint32_t lastDriveMs = 0;
  uint32_t acceptedCommands = 0;
  const char* source = "boot";
  void stop(const char* why) { failsafe = true; source = why; }
  bool drive(uint32_t) { return false; } // No accepted commands or output mapping in this build.
  void ping(uint32_t) const {}           // Deliberately cannot feed watchdog.
  void tick(uint32_t now) {
    if (everAcceptedDrive && uint32_t(now-lastDriveMs) >= FAILSAFE_MS)
      stop("failsafe-timeout");
  }
  int64_t age(uint32_t now) const {
    return everAcceptedDrive ? int64_t(uint32_t(now-lastDriveMs)) : -1;
  }
};
static_assert(!CAN_ARM && !CAN_DRIVE, "Drive/arm must remain unavailable; only the servo tuner can output");
}
