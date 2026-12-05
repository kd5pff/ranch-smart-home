#pragma once
// Pure, hardware-free servo tuner logic (host-testable). No Arduino/I2C/GPIO here.
#include <stdint.h>
#include <stddef.h>
namespace tuner {
constexpr uint8_t  CHANNELS     = 16;
constexpr int32_t  US_ABS_MIN   = 500;    // hard server-side bounds for any pulse/config value
constexpr int32_t  US_ABS_MAX   = 2500;
constexpr uint16_t DEF_MIN      = 1000;
constexpr uint16_t DEF_CENTER   = 1500;
constexpr uint16_t DEF_MAX      = 2000;
constexpr uint32_t PCA_OSC_HZ   = 25000000; // PCA9685 internal oscillator, nominal (+/- several %)
constexpr uint32_t PWM_HZ       = 50;
constexpr uint8_t  PRESCALE     = 121;      // round(25e6/(4096*50)) - 1  -> 50.03 Hz
constexpr uint32_t HOLD_MS      = 1500;     // tuner keep-alive watchdog (v0.2.3: 500 ms was too tight for phone Wi-Fi)
constexpr uint8_t  NVS_SCHEMA   = 1;
constexpr size_t   NVS_BLOB_LEN = 9;        // schema, ch, min(2), center(2), max(2), checksum
constexpr uint16_t PCA_FULL_OFF = 0x1000;   // LEDn_OFF_H bit4 as a 16-bit OFF value

struct Cfg { uint16_t min = DEF_MIN, center = DEF_CENTER, max = DEF_MAX; };
inline bool operator==(const Cfg& a, const Cfg& b){ return a.min==b.min && a.center==b.center && a.max==b.max; }

enum class Err : uint8_t { E_OK, E_BAD_CHANNEL, E_OUT_OF_BOUNDS, E_ORDER, E_DISABLED, E_PCA_NOT_READY, E_LED_UNAVAILABLE };
inline const char* errName(Err e){
  switch(e){
    case Err::E_OK: return "ok";
    case Err::E_BAD_CHANNEL: return "bad_channel: ch must be integer 0..15";
    case Err::E_OUT_OF_BOUNDS: return "out_of_bounds: min/center/max must be integers 500..2500 us";
    case Err::E_ORDER: return "bad_order: require min < center < max";
    case Err::E_DISABLED: return "channel_disabled: enable the channel first";
    case Err::E_PCA_NOT_READY: return "pca_not_verified: PCA9685 absent or full-off readback failed";
    case Err::E_LED_UNAVAILABLE: return "led_unavailable: LED_PWM_PIN not configured in this build";
  }
  return "error";
}
inline bool validChannel(int32_t ch){ return ch >= 0 && ch < CHANNELS; }
inline Err validate(int32_t mn, int32_t c, int32_t mx){
  if (mn < US_ABS_MIN || mn > US_ABS_MAX || c < US_ABS_MIN || c > US_ABS_MAX || mx < US_ABS_MIN || mx > US_ABS_MAX)
    return Err::E_OUT_OF_BOUNDS;
  if (!(mn < c && c < mx)) return Err::E_ORDER;
  return Err::E_OK;
}
inline uint16_t clampUs(const Cfg& cfg, int32_t us){
  if (us < cfg.min) return cfg.min;
  if (us > cfg.max) return cfg.max;
  return uint16_t(us);
}
// 50 Hz frame = 4096 ticks; tick = (PRESCALE+1)/25 MHz = 4.88 us.
inline uint16_t usToTicks(uint16_t us){
  uint32_t ticks = (uint32_t(us) * (PCA_OSC_HZ / 1000000u) + (PRESCALE + 1u) / 2u) / (PRESCALE + 1u);
  if (ticks < 1) ticks = 1;
  if (ticks > 4095) ticks = 4095;
  return uint16_t(ticks);
}

// --- NVS record (little-endian, checksummed). Enable state is NEVER persisted. ---
inline uint8_t checksum(const uint8_t* b, size_t n){ uint8_t s = 0xA5; for (size_t i=0;i<n;i++) s = uint8_t((s<<1 | s>>7) ^ b[i]); return s; }
inline void encode(uint8_t ch, const Cfg& c, uint8_t out[NVS_BLOB_LEN]){
  out[0]=NVS_SCHEMA; out[1]=ch;
  out[2]=uint8_t(c.min); out[3]=uint8_t(c.min>>8);
  out[4]=uint8_t(c.center); out[5]=uint8_t(c.center>>8);
  out[6]=uint8_t(c.max); out[7]=uint8_t(c.max>>8);
  out[8]=checksum(out,8);
}
inline bool decode(uint8_t ch, const uint8_t* in, size_t len, Cfg& out){
  if (!in || len != NVS_BLOB_LEN || in[0] != NVS_SCHEMA || in[1] != ch || in[8] != checksum(in,8)) return false;
  Cfg c; c.min = uint16_t(in[2] | in[3]<<8); c.center = uint16_t(in[4] | in[5]<<8); c.max = uint16_t(in[6] | in[7]<<8);
  if (validate(c.min, c.center, c.max) != Err::E_OK) return false;
  out = c; return true;
}
inline void nvsKey(uint8_t ch, char key[4]){ key[0]='c'; key[1]=char('0'+ch/10); key[2]=char('0'+ch%10); key[3]=0; }

// --- PCA9685 MODE1 readback checks. Bit7 = RESTART: the chip sets it when it is put to sleep after PWM ran,
// and it stays set across ESP resets while the PCA stays powered. It is NOT a fault, so it is masked here.
constexpr uint8_t MODE1_RESTART = 0x80, MODE1_SLEEP = 0x10, MODE1_AI = 0x20;
inline bool mode1SleepOk(uint8_t v){ return uint8_t(v & 0x7F) == MODE1_SLEEP; }            // asleep, AI off, ALLCALL off
inline bool mode1AwakeOk(uint8_t v){ return uint8_t(v & 0x7F) == MODE1_AI; }               // awake, AI on, ALLCALL off
inline bool restartPending(uint8_t v){ return (v & MODE1_RESTART) != 0; }

// --- High-power LED (LEDC PWM into LDD DIM). Pure mapping helpers. ---
constexpr uint8_t LED_DEF_PCT = 20;
constexpr size_t  LED_BLOB_LEN = 3;          // schema, pct, checksum
inline uint8_t ledClampPct(int32_t p){ return p < 0 ? 0 : (p > 100 ? 100 : uint8_t(p)); }
// LEDC duty for 'bits' resolution; full scale is 1<<bits (constant level, no glitch).
inline uint32_t ledFull(uint8_t bits){ return 1u << bits; }
inline uint32_t ledOffDuty(uint8_t bits, bool invert){ return invert ? ledFull(bits) : 0u; }
inline uint32_t ledDuty(bool on, uint8_t pct, uint8_t bits, bool invert){
  uint32_t logical = on ? (uint32_t(ledClampPct(pct)) * ledFull(bits) + 50u) / 100u : 0u;
  return invert ? ledFull(bits) - logical : logical;
}
inline int ledOffLevel(bool invert){ return invert ? 1 : 0; }   // GPIO level that means LED OFF
// ESP32-S3 pins unsuitable for the LED: strapping (0,3,45,46), USB D-/D+ (19,20), SPI flash/PSRAM (26-32, 33-37),
// UART0 boot log TX/RX (43,44), non-existent (22-25, >48), and pins this firmware already uses (1,2 I2C; 14 OE).
constexpr bool ledPinAllowed(int pin){
  return pin == -1 || (pin >= 0 && pin <= 48 && pin != 0 && pin != 3 && pin != 45 && pin != 46 && pin != 19 && pin != 20 &&
         !(pin >= 22 && pin <= 37) && pin != 43 && pin != 44 && pin != 1 && pin != 2 && pin != 14);
}
inline void ledEncode(uint8_t pct, uint8_t out[LED_BLOB_LEN]){ out[0]=NVS_SCHEMA; out[1]=ledClampPct(pct); out[2]=checksum(out,2); }
inline bool ledDecode(const uint8_t* in, size_t len, uint8_t& pct){
  if (!in || len != LED_BLOB_LEN || in[0] != NVS_SCHEMA || in[1] > 100 || in[2] != checksum(in,2)) return false;
  pct = in[1]; return true;
}

// --- Session state. Construction == boot state: every channel disabled. ---
struct Tuner {
  Cfg cfg[CHANNELS];
  Cfg saved[CHANNELS];          // last value known to be in NVS (defaults if none)
  bool enabled[CHANNELS] = {};  // session-only; always false at boot
  uint16_t us[CHANNELS];
  uint32_t lastHoldMs = 0;
  uint32_t maxHoldGapMs = 0;    // diagnostics: largest gap between keep-alive-feeding messages while active
  uint32_t timeouts = 0;
  uint32_t stopGen = 0;         // bumps whenever any output must be removed (gates OE)
  uint32_t changeGen = 0;       // bumps on any change to desired outputs/config
  uint32_t cmdCount = 0;
  uint16_t saveMask = 0;        // channels queued for loop-owned NVS write
  const char* source = "boot";
  bool ledOn = false;           // session-only; always false at boot, never persisted
  uint8_t ledPct = LED_DEF_PCT; // brightness, may be loaded from NVS
  uint8_t ledSavedPct = LED_DEF_PCT;
  uint32_t ledGen = 0;          // bumps on any LED change (loop re-checks before/after writing)
  bool ledSaveReq = false;
  Tuner(){ for (uint8_t i=0;i<CHANNELS;i++) us[i] = cfg[i].center; }

  bool anyActive() const { return anyEnabled() || ledOn; }
  // Every valid servo/LED command and servo_hold feeds the watchdog (status/ping never do).
  void feed(uint32_t now){
    if (anyActive()){ int32_t gap=int32_t(now-lastHoldMs); if (gap>0 && uint32_t(gap)>maxHoldGapMs) maxHoldGapMs=uint32_t(gap); }
    if (!anyActive() || int32_t(now-lastHoldMs) > 0) lastHoldMs = now;   // never move the stamp backwards
  }
  // Signed age: a feed stamped a few ms AFTER the loop's timestamp (other task/core) is age<=0, never a wrap to 4e9.
  int32_t holdAge(uint32_t now) const { return int32_t(now - lastHoldMs); }
  bool anyEnabled() const { for (uint8_t i=0;i<CHANNELS;i++) if (enabled[i]) return true; return false; }
  uint16_t mask() const { uint16_t m=0; for (uint8_t i=0;i<CHANNELS;i++) if (enabled[i]) m |= uint16_t(1u<<i); return m; }

  // Boot-time NVS load: config only, never enables or moves anything.
  void loadCfg(uint8_t ch, const Cfg& c){ if (ch<CHANNELS){ cfg[ch]=c; saved[ch]=c; us[ch]=c.center; } }

  Err enable(int32_t ch, bool on, uint32_t now, bool pcaReady){
    if (!validChannel(ch)) return Err::E_BAD_CHANNEL;
    if (!on){
      if (enabled[ch]){ enabled[ch]=false; stopGen++; }
      changeGen++; source="servo-disable"; return Err::E_OK;
    }
    if (!pcaReady) return Err::E_PCA_NOT_READY;
    if (!enabled[ch]) us[ch] = cfg[ch].center;   // always start from this channel's center
    feed(now); enabled[ch]=true; changeGen++; cmdCount++; source="servo-enable";
    return Err::E_OK;
  }
  Err setUs(int32_t ch, int32_t value, uint32_t now){
    if (!validChannel(ch)) return Err::E_BAD_CHANNEL;
    if (!enabled[ch]) return Err::E_DISABLED;
    us[ch] = clampUs(cfg[ch], value); feed(now); changeGen++; cmdCount++; source="servo";
    return Err::E_OK;
  }
  Err center(int32_t ch, uint32_t now){
    if (!validChannel(ch)) return Err::E_BAD_CHANNEL;
    if (!enabled[ch]) return Err::E_DISABLED;
    return setUs(ch, cfg[ch].center, now);
  }
  Err setCfg(int32_t ch, int32_t mn, int32_t c, int32_t mx, uint32_t now){
    if (!validChannel(ch)) return Err::E_BAD_CHANNEL;
    Err e = validate(mn,c,mx); if (e != Err::E_OK) return e;
    cfg[ch].min=uint16_t(mn); cfg[ch].center=uint16_t(c); cfg[ch].max=uint16_t(mx);
    us[ch] = enabled[ch] ? clampUs(cfg[ch], us[ch]) : cfg[ch].center;
    if (anyActive()) feed(now);
    changeGen++; return Err::E_OK;
  }
  Err requestSave(int32_t ch){
    if (!validChannel(ch)) return Err::E_BAD_CHANNEL;
    saveMask |= uint16_t(1u<<ch); return Err::E_OK;
  }
  // LED: on requires a configured pin; brightness is clamped 0..100 and may be set any time.
  Err ledSet(bool on, uint32_t now, bool available){
    if (on && !available) return Err::E_LED_UNAVAILABLE;
    if (on) feed(now);
    ledOn = on; ledGen++; changeGen++; source = on ? "led-on" : "led-off";
    return Err::E_OK;
  }
  void ledBrightness(int32_t pct, uint32_t now){
    ledPct = ledClampPct(pct); if (anyActive()) feed(now); ledGen++; changeGen++;
  }
  void ledLoad(uint8_t pct){ ledPct = ledClampPct(pct); ledSavedPct = ledPct; }   // boot: brightness only, never on
  void markSaved(uint8_t ch, const Cfg& c){ if (ch<CHANNELS) saved[ch]=c; }
  bool dirty(uint8_t ch) const { return ch<CHANNELS && !(cfg[ch]==saved[ch]); }
  void hold(uint32_t now){ if (anyActive()) feed(now); }   // status/ping must NOT call this
  void stopAll(const char* why){
    for (uint8_t i=0;i<CHANNELS;i++) enabled[i]=false;
    ledOn=false; ledGen++;
    stopGen++; changeGen++; source=why;
  }
  bool tick(uint32_t now){
    if (anyActive() && holdAge(now) >= int32_t(HOLD_MS)){ timeouts++; stopAll("servo-failsafe-timeout"); return true; }
    return false;
  }
};
}
