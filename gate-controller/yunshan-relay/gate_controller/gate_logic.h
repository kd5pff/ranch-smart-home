#pragma once
// Pure gate-relay logic (no Arduino dependencies) so it can be unit-tested on a PC.
// All times are uint32_t milliseconds from millis(); every comparison is wrap-safe.
// v gate-1.0.0: decide() no longer requires a token or auth lockout (LAN IP allow-list only).
// Token-compare / AuthLimiter helpers remain for tests, but this firmware does not call them.
#include <stdint.h>
#include <stddef.h>
#include <string.h>

namespace gate {

// ---------- IP allow-list ----------
struct Net { uint32_t base; uint32_t mask; };   // host byte order

inline uint32_t ip4(uint8_t a, uint8_t b, uint8_t c, uint8_t d) {
  return ((uint32_t)a << 24) | ((uint32_t)b << 16) | ((uint32_t)c << 8) | (uint32_t)d;
}
inline uint32_t prefixMask(uint8_t bits) {
  if (bits == 0) return 0;
  if (bits >= 32) return 0xFFFFFFFFu;
  return 0xFFFFFFFFu << (32 - bits);
}
inline Net makeNet(uint8_t a, uint8_t b, uint8_t c, uint8_t d, uint8_t bits) {
  Net n; n.mask = prefixMask(bits); n.base = ip4(a, b, c, d) & n.mask; return n;
}
// Rejects 0.0.0.0 and anything not inside one of the nets. A /0 entry is ignored on purpose
// (it would allow everything).
inline bool ipAllowed(uint32_t ip, const Net* nets, size_t count) {
  if (ip == 0) return false;
  for (size_t i = 0; i < count; i++) {
    if (nets[i].mask == 0) continue;
    if ((ip & nets[i].mask) == nets[i].base) return true;
  }
  return false;
}

// ---------- constant-time token compare (unused by this firmware; kept for tests) ----------
// Time depends only on the length of `expected` (the secret's length is not secret-critical:
// it is fixed by the generator). Empty expected token never matches (fail closed).
inline bool ctEquals(const char* given, size_t givenLen, const char* expected, size_t expLen) {
  if (expected == nullptr || expLen == 0 || given == nullptr) return false;
  volatile uint8_t diff = (uint8_t)(givenLen != expLen);
  for (size_t i = 0; i < expLen; i++) {
    uint8_t g = (givenLen > 0) ? (uint8_t)given[i % givenLen] : 0;
    diff |= (uint8_t)(g ^ (uint8_t)expected[i]);
  }
  return diff == 0;
}

// Accepts "Authorization: Bearer <tok>". Returns pointer/length of the token portion
// inside `authHeader` (no copy). Unused by this firmware; kept for tests.
inline bool bearerToken(const char* authHeader, const char** tok, size_t* len) {
  if (!authHeader) return false;
  const char* p = authHeader;
  const char* pre = "Bearer ";
  for (int i = 0; pre[i]; i++) {
    char c = p[i]; if (!c) return false;
    char lc = (c >= 'A' && c <= 'Z') ? (char)(c + 32) : c;
    char lp = (pre[i] >= 'A' && pre[i] <= 'Z') ? (char)(pre[i] + 32) : pre[i];
    if (lc != lp) return false;
  }
  p += 7; while (*p == ' ') p++;
  size_t n = strlen(p); while (n && (p[n - 1] == ' ' || p[n - 1] == '\r' || p[n - 1] == '\n')) n--;
  if (!n) return false;
  *tok = p; *len = n; return true;
}

// ---------- cooldown ----------
class Cooldown {
 public:
  explicit Cooldown(uint32_t ms) : ms_(ms) {}
  bool ready(uint32_t now) const { return !armed_ || (uint32_t)(now - last_) >= ms_; }
  uint32_t remainingMs(uint32_t now) const {
    if (ready(now)) return 0;
    return ms_ - (uint32_t)(now - last_);
  }
  // Seconds remaining, rounded up (what a 429 reports).
  uint32_t remainingSec(uint32_t now) const { return (remainingMs(now) + 999) / 1000; }
  void mark(uint32_t now) { last_ = now; armed_ = true; }
 private:
  uint32_t ms_; uint32_t last_ = 0; bool armed_ = false;
};

// ---------- bad-auth limiter (unused by this firmware; kept for tests) ----------
// More than `maxBad` failures inside `windowMs` locks every trigger attempt out for `lockMs`.
class AuthLimiter {
 public:
  AuthLimiter(uint8_t maxBad, uint32_t windowMs, uint32_t lockMs) : max_(maxBad), win_(windowMs), lock_(lockMs) {}
  bool locked(uint32_t now) const { return lockedFlag_ && (uint32_t)(now - lockStart_) < lock_; }
  uint32_t lockRemainingSec(uint32_t now) const {
    if (!locked(now)) return 0;
    return (lock_ - (uint32_t)(now - lockStart_) + 999) / 1000;
  }
  void fail(uint32_t now) {
    totalBad_++;
    if (count_ == 0 || (uint32_t)(now - winStart_) >= win_) { winStart_ = now; count_ = 0; }
    if (++count_ > max_) { lockedFlag_ = true; lockStart_ = now; count_ = 0; }
  }
  void success() { count_ = 0; }
  uint32_t totalBad() const { return totalBad_; }
 private:
  uint8_t max_; uint32_t win_, lock_;
  uint8_t count_ = 0; uint32_t winStart_ = 0; bool lockedFlag_ = false; uint32_t lockStart_ = 0; uint32_t totalBad_ = 0;
};

// ---------- pulse state ----------
// Tells the firmware whether the relay should be energised right now. The firmware ALSO has
// an independent timer that forces the pin off at maxOnMs, so a bug here cannot hold it on.
class Pulse {
 public:
  Pulse(uint32_t pulseMs, uint32_t maxOnMs) : pulse_(pulseMs < maxOnMs ? pulseMs : maxOnMs), max_(maxOnMs) {}
  bool start(uint32_t now) { if (on_) return false; on_ = true; t0_ = now; return true; }
  // Call often. Returns true while the relay should stay on.
  bool update(uint32_t now) {
    if (on_ && (uint32_t)(now - t0_) >= pulse_) on_ = false;
    if (on_ && (uint32_t)(now - t0_) >= max_) on_ = false;   // belt and braces
    return on_;
  }
  void forceOff() { on_ = false; }
  bool on() const { return on_; }
  uint32_t pulseMs() const { return pulse_; }
 private:
  uint32_t pulse_, max_; bool on_ = false; uint32_t t0_ = 0;
};

// What the trigger endpoint should answer, in priority order. Kept pure for tests.
// No token / auth-lockout: this firmware is LAN-IP-restricted only.
enum class Verdict { OK, NOT_LAN, NOT_READY, COOLDOWN, BUSY };
struct TriggerInputs {
  bool ipOk; bool ready;     // ready = Wi-Fi STA up, not OTA, not AP mode, past boot hold-off
  bool cooldownReady; bool relayAlreadyOn;
};
inline Verdict decide(const TriggerInputs& in) {
  if (!in.ipOk) return Verdict::NOT_LAN;           // 403
  if (!in.ready) return Verdict::NOT_READY;        // 503
  if (in.relayAlreadyOn) return Verdict::BUSY;     // 409
  if (!in.cooldownReady) return Verdict::COOLDOWN; // 429 (cooldown)
  return Verdict::OK;                              // 200, pulse
}

}  // namespace gate
