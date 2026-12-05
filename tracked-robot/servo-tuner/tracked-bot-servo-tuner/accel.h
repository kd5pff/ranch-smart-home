#pragma once
// v0.2.7/v0.2.8 analog 3-axis accelerometer (FIRST "Accel" board, 5 V, ~2.5 V at 0 g) — pure, host-testable logic.
// READ-ONLY INPUT: nothing here touches servo/LED state, OE, or the keep-alive.
#include <stdint.h>
#include <string.h>
#include <stdio.h>
#include <math.h>
#include <initializer_list>
namespace acc {
constexpr uint8_t AXES = 3;
constexpr uint8_t PIN_X = 4, PIN_Y = 5, PIN_Z = 6;        // FireBeetle 2 S3 A0/A1/A2 = GPIO4/5/6 (ADC1_CH3/4/5)
constexpr uint8_t PINS[AXES] = {PIN_X, PIN_Y, PIN_Z};
constexpr uint32_t SAMPLE_HZ = 200, SAMPLE_MS = 1000/SAMPLE_HZ;   // ADC task rate
constexpr uint8_t  OVERSAMPLE = 4;                          // ADC reads averaged per axis per sample
constexpr uint8_t  DECIM = 4;                               // 200 Hz -> 50 Hz stream/log rate
constexpr uint32_t STREAM_MS = 40;                          // WS batch every 40 ms (25 msgs/s, ~2 samples each)
constexpr uint16_t LOG_LEN = 3000;                          // on-board ring: 60 s at 50 Hz, 10 B each = 30 kB
// pins already used by the robot; the accel pins must not collide
constexpr uint8_t USED_PINS[] = {1, 2, 13, 14};             // SDA, SCL, LED DIM (D11), PCA OE
constexpr bool pinFree(uint8_t p){ for (uint8_t u : USED_PINS) if (u==p) return false; return !(p==0||p==3||p==45||p==46||p==19||p==20||(p>=26&&p<=32)||p==43||p==44); }
static_assert(pinFree(PIN_X) && pinFree(PIN_Y) && pinFree(PIN_Z), "accel pin collides with I2C/LED/OE/strapping/USB/flash/UART0");
static_assert(PIN_X>=1 && PIN_Z<=10, "must be ADC1 (GPIO1..10) so Wi-Fi never blocks the ADC");

struct Cfg {
  int16_t  zero_mv[AXES] = {2500, 2500, 2500};   // SENSOR-side mV at 0 g
  uint16_t sens_mv_g = 300;                       // sensor mV per g (0.3 V/g like the 8266 demo)
  uint16_t div_pm = 600;                          // divider ratio x1000 (pin = sensor * div): 10k/15k = 600, 10k/18k = 643
  uint8_t  inv = 0;                               // bit per axis
  bool operator==(const Cfg& o) const { return memcmp(zero_mv,o.zero_mv,sizeof zero_mv)==0 && sens_mv_g==o.sens_mv_g && div_pm==o.div_pm && inv==o.inv; }
};
enum class Err : uint8_t { OK=0, BAD_ZERO, BAD_SENS, BAD_DIV, BAD_INV };
inline const char* errName(Err e){ switch(e){ case Err::BAD_ZERO: return "accel_zero_out_of_range (0..5000 mV)";
  case Err::BAD_SENS: return "accel_sens_out_of_range (50..2000 mV/g)"; case Err::BAD_DIV: return "accel_div_out_of_range (100..1000 per mille)";
  case Err::BAD_INV: return "accel_inv_out_of_range (0..7)"; default: return "ok"; } }
inline Err validate(int32_t z0,int32_t z1,int32_t z2,int32_t sens,int32_t div,int32_t inv){
  for (int32_t z : {z0,z1,z2}) if (z<0 || z>5000) return Err::BAD_ZERO;
  if (sens<50 || sens>2000) return Err::BAD_SENS;
  if (div<100 || div>1000) return Err::BAD_DIV;
  if (inv<0 || inv>7) return Err::BAD_INV;
  return Err::OK;
}
// pin mV (what the ADC sees) -> sensor mV (before the divider)
inline float sensorMv(float pinMv, const Cfg& c){ return pinMv * 1000.0f / float(c.div_pm); }
inline float toG(float pinMv, uint8_t axis, const Cfg& c){
  float g = (sensorMv(pinMv,c) - float(c.zero_mv[axis])) / float(c.sens_mv_g);
  return (c.inv & (1u<<axis)) ? -g : g;
}
inline float magnitude(const float g[AXES]){ return sqrtf(g[0]*g[0]+g[1]*g[1]+g[2]*g[2]); }
// "Zero all": board held still and FLAT, Z axis pointing up. X/Y read 0 g, Z reads +1 g (gravity).
// Axes that are not connected keep their old zero. Respects invert (Z inverted -> zero such that the shown value is +1 g).
inline void zeroAll(Cfg& c, const float pinMv[AXES], const bool conn[AXES]){
  for (uint8_t a=0;a<AXES;a++){
    if (!conn[a]) continue;
    float s = sensorMv(pinMv[a], c);
    if (a==2) s += (c.inv & 4u) ? float(c.sens_mv_g) : -float(c.sens_mv_g);
    long z = lroundf(s); if (z<0) z=0; if (z>5000) z=5000;
    c.zero_mv[a] = int16_t(z);
  }
}
// NVS blob: magic 'A', version 1, 3x zero, sens, div, inv, checksum
constexpr size_t BLOB_LEN = 13;
inline uint8_t sum(const uint8_t* b, size_t n){ uint8_t s=0x5A; for (size_t i=0;i<n;i++) s = uint8_t((s<<1 | s>>7) ^ b[i]); return s; }
inline void encode(const Cfg& c, uint8_t out[BLOB_LEN]){
  out[0]='A'; out[1]=1;
  for (uint8_t a=0;a<AXES;a++){ out[2+2*a]=uint8_t(c.zero_mv[a]&0xFF); out[3+2*a]=uint8_t((uint16_t(c.zero_mv[a])>>8)&0xFF); }
  out[8]=uint8_t(c.sens_mv_g&0xFF); out[9]=uint8_t(c.sens_mv_g>>8); out[10]=uint8_t(c.div_pm&0xFF); out[11]=uint8_t(c.div_pm>>8);
  out[12]=uint8_t((c.inv&7) | (sum(out,12)&0xF8));
}
inline bool decode(const uint8_t* in, size_t n, Cfg& c){
  if (n!=BLOB_LEN || in[0]!='A' || in[1]!=1) return false;
  if ((in[12]&0xF8) != (sum(in,12)&0xF8)) return false;
  int32_t z[3]; for (uint8_t a=0;a<AXES;a++) z[a]=int16_t(uint16_t(in[2+2*a] | in[3+2*a]<<8));
  int32_t sens=in[8]|in[9]<<8, div=in[10]|in[11]<<8, inv=in[12]&7;
  if (validate(z[0],z[1],z[2],sens,div,inv)!=Err::OK) return false;
  for (uint8_t a=0;a<AXES;a++) c.zero_mv[a]=int16_t(z[a]);
  c.sens_mv_g=uint16_t(sens); c.div_pm=uint16_t(div); c.inv=uint8_t(inv); return true;
}
// Unconnected-axis detector on PIN mV. With the divider fitted, an open input is pulled to ~0 V by the bottom
// resistor -> "low". Without it, a floating ADC pin wanders -> "noisy" (large sample-to-sample jumps).
// A real 5 V sensor at 0 g sits ~1.5 V at the pin and moves smoothly even when the robot vibrates.
constexpr uint16_t WIN = 64;                 // samples per decision (0.32 s at 200 Hz)
constexpr float LOW_MV = 150.0f;             // below: nothing driving the pin
constexpr float HIGH_MV = 3150.0f;           // above: railed/shorted to 3V3
constexpr float JUMP_MV = 120.0f;            // mean |x[n]-x[n-1]| above this = floating noise
enum class Conn : uint8_t { C_UNKNOWN=0, C_OK, C_LOW, C_HIGH, C_NOISY };   // C_ prefix: Arduino defines LOW/HIGH macros
inline const char* connName(Conn c){ switch(c){ case Conn::C_OK: return "ok"; case Conn::C_LOW: return "not connected (~0 V)";
  case Conn::C_HIGH: return "not connected (railed high)"; case Conn::C_NOISY: return "not connected (floating/noisy)"; default: return "checking"; } }
struct Detector {
  float sum=0, jump=0, prev=0; uint16_t n=0; Conn state=Conn::C_UNKNOWN, pending=Conn::C_UNKNOWN; uint8_t agree=0;
  float lastMean=0, lastJump=0;
  void feed(float mv){
    if (n) jump += fabsf(mv-prev);
    prev=mv; sum+=mv; n++;
    if (n<WIN) return;
    float mean=sum/n, j=jump/(n-1); lastMean=mean; lastJump=j;
    Conn v = mean<LOW_MV ? Conn::C_LOW : mean>HIGH_MV ? Conn::C_HIGH : j>JUMP_MV ? Conn::C_NOISY : Conn::C_OK;
    if (state==Conn::C_UNKNOWN) { state=v; agree=0; }
    else if (v==state) agree=0;
    else if (v==pending && ++agree>=3) { state=v; agree=0; }      // 3 windows (~1 s) to change: no flicker
    else if (v!=pending) { pending=v; agree=1; }
    sum=0; jump=0; n=0;
  }
  bool ok() const { return state==Conn::C_OK; }
};
// fixed-size ring for the on-board log (50 Hz)
struct Rec { uint32_t ms; int16_t mv[AXES]; };
template<uint16_t N> struct Ring {
  Rec r[N]; uint16_t head=0; uint16_t count=0; uint32_t total=0;
  void push(const Rec& x){ r[head]=x; head=uint16_t((head+1)%N); if (count<N) count++; total++; }
  // i = 0 oldest .. count-1 newest
  const Rec& at(uint16_t i) const { return r[(uint16_t)((head + N - count + i) % N)]; }
};
// one CSV row, shared header for the on-board log and documented for the page logger
constexpr const char* CSV_HEADER = "timestamp_ms,x_g,y_g,z_g,magnitude_g,x_mv,y_mv,z_mv\n";   // same columns as the page logger
inline int csvRow(char* buf, size_t len, uint32_t ms, const int16_t mv[AXES], const Cfg& c, const bool conn[AXES]){
  float g[AXES]; for (uint8_t a=0;a<AXES;a++) g[a]= conn[a] ? toG(mv[a],a,c) : 0.0f;
  char gs[AXES][16];
  for (uint8_t a=0;a<AXES;a++){ if (conn[a]) snprintf(gs[a],sizeof gs[a],"%.4f",double(g[a])); else gs[a][0]=0; }
  return snprintf(buf,len,"%lu,%s,%s,%s,%.4f,%d,%d,%d\n",(unsigned long)ms,gs[0],gs[1],gs[2],double(magnitude(g)),mv[0],mv[1],mv[2]);
}

// ---- v0.2.8 Auto zero: wait until still, average, then zeroAll (flat, Z up). Pure; fed with 50 Hz pin-mV samples. ----
// Still = every connected axis has SD <= AZ_SD_G over a 0.5 s block, and (when all three axes are connected) the
// magnitude with the CURRENT zeros is within AZ_MAG_MIN..AZ_MAG_MAX. Two still blocks (1 s) -> average for 2 s
// (any motion restarts the wait). Timeout -> FAIL and the zeros are left untouched. Unconnected axes keep their zero.
constexpr uint16_t AZ_BLOCK = 25;            // 0.5 s at 50 Hz per stillness decision
constexpr uint8_t  AZ_STILL_BLOCKS = 2;      // 1 s still before averaging starts
constexpr uint16_t AZ_AVG_N = 100;           // 2 s average at 50 Hz
constexpr uint32_t AZ_TIMEOUT_MS = 15000, AZ_BOOT_TIMEOUT_MS = 30000;
constexpr float AZ_SD_G = 0.03f, AZ_MAG_MIN = 0.85f, AZ_MAG_MAX = 1.15f;
enum class AzPhase : uint8_t { IDLE=0, WAIT, AVG, DONE, FAIL };
enum class AzWhy : uint8_t { NONE=0, MOVING, MAG, NO_AXES, CANCELLED };
inline const char* azPhaseName(AzPhase p){ switch(p){ case AzPhase::WAIT: return "waiting"; case AzPhase::AVG: return "averaging";
  case AzPhase::DONE: return "done"; case AzPhase::FAIL: return "failed"; default: return "idle"; } }
inline const char* azWhyName(AzWhy w){ switch(w){ case AzWhy::MOVING: return "timed out: board never still (keep it flat and don't touch it)";
  case AzWhy::MAG: return "timed out: magnitude not near 1 g (board not still/flat, or zero/sensitivity/divider far off: check them or use Zero all)";
  case AzWhy::NO_AXES: return "timed out: no axis connected"; case AzWhy::CANCELLED: return "cancelled"; default: return ""; } }
struct AutoZero {
  AzPhase phase=AzPhase::IDLE; AzWhy why=AzWhy::NONE; bool boot=false;
  uint32_t t0=0, timeout=0, tEnd=0; uint8_t mask=0, stillBlocks=0;
  uint16_t bn=0; float blk[AXES][AZ_BLOCK];
  uint16_t an=0; float asum[AXES]={0,0,0};
  float lastSdG=0, lastMag=0; AzWhy lastFail=AzWhy::NONE; int16_t result[AXES]={0,0,0};
  bool active() const { return phase==AzPhase::WAIT || phase==AzPhase::AVG; }
  void start(uint32_t now, bool isBoot){ phase=AzPhase::WAIT; why=AzWhy::NONE; boot=isBoot; t0=now; tEnd=0;
    timeout=isBoot?AZ_BOOT_TIMEOUT_MS:AZ_TIMEOUT_MS; mask=0; stillBlocks=0; bn=0; an=0; lastFail=AzWhy::MOVING; lastSdG=0; lastMag=0; }
  void cancel(uint32_t now){ if(active()){ phase=AzPhase::FAIL; why=AzWhy::CANCELLED; tEnd=now; } }
  uint32_t remainingMs(uint32_t now) const { if(!active()) return 0; uint32_t e=now-t0; return e>=timeout?0:timeout-e; }
  uint8_t progressPct() const { return phase==AzPhase::DONE?100: phase==AzPhase::AVG? uint8_t(an*100u/AZ_AVG_N) : 0; }
  // one 50 Hz sample. Returns true exactly once, when DONE: c.zero_mv updated for the connected axes (caller saves).
  bool feed(uint32_t now, const float pinMv[AXES], const bool conn[AXES], Cfg& c){
    if (!active()) return false;
    if (uint32_t(now-t0) >= timeout){ phase=AzPhase::FAIL; why=lastFail; tEnd=now; return false; }
    uint8_t m=uint8_t((conn[0]?1:0)|(conn[1]?2:0)|(conn[2]?4:0));
    if (!m){ lastFail=AzWhy::NO_AXES; phase=AzPhase::WAIT; stillBlocks=0; bn=0; an=0; return false; }
    if (m!=mask){ mask=m; phase=AzPhase::WAIT; stillBlocks=0; bn=0; an=0; }       // connection changed: start over
    for (uint8_t a=0;a<AXES;a++){ blk[a][bn]=sensorMv(pinMv[a],c); if(phase==AzPhase::AVG) asum[a]+=pinMv[a]; }
    if (phase==AzPhase::AVG) an++;
    if (++bn < AZ_BLOCK) return false;
    bn=0;
    float sdMax=0, g[AXES]={0,0,0};
    for (uint8_t a=0;a<AXES;a++){ if(!(m&(1u<<a))) continue;
      float mean=0; for(uint16_t i=0;i<AZ_BLOCK;i++) mean+=blk[a][i]; mean/=AZ_BLOCK;
      float v=0; for(uint16_t i=0;i<AZ_BLOCK;i++){ float d=blk[a][i]-mean; v+=d*d; } v/=AZ_BLOCK;
      float sd=sqrtf(v)/float(c.sens_mv_g); if(sd>sdMax) sdMax=sd;
      g[a]=(mean-float(c.zero_mv[a]))/float(c.sens_mv_g); }
    float mag=magnitude(g); lastSdG=sdMax; lastMag=mag;
    bool quiet = sdMax<=AZ_SD_G, magOk = (m!=7) || (mag>=AZ_MAG_MIN && mag<=AZ_MAG_MAX);
    bool still = quiet && magOk;
    if (!still) lastFail = quiet ? AzWhy::MAG : AzWhy::MOVING;
    if (phase==AzPhase::WAIT){
      if (!still){ stillBlocks=0; return false; }
      if (++stillBlocks>=AZ_STILL_BLOCKS){ phase=AzPhase::AVG; an=0; for(uint8_t a=0;a<AXES;a++) asum[a]=0; }
      return false;
    }
    // AVG
    if (!still){ phase=AzPhase::WAIT; stillBlocks=0; an=0; return false; }
    if (an < AZ_AVG_N) return false;
    float mean[AXES]; bool cn[AXES];
    for (uint8_t a=0;a<AXES;a++){ mean[a]=asum[a]/an; cn[a]=(m>>a)&1; }
    zeroAll(c, mean, cn);
    for (uint8_t a=0;a<AXES;a++) result[a]=c.zero_mv[a];
    phase=AzPhase::DONE; why=AzWhy::NONE; tEnd=now; return true;
  }
};
// Options blob (NVS key "acco", separate from the v0.2.7 "acc" blob so v0.2.7 rollback still reads its calibration)
struct Opts { bool bootAz=false; bool operator==(const Opts& o) const { return bootAz==o.bootAz; } };
constexpr size_t OPTS_LEN = 4;
inline void encodeOpts(const Opts& o, uint8_t out[OPTS_LEN]){ out[0]='Z'; out[1]=1; out[2]=o.bootAz?1:0; out[3]=sum(out,3); }
inline bool decodeOpts(const uint8_t* in, size_t n, Opts& o){
  if (n!=OPTS_LEN || in[0]!='Z' || in[1]!=1 || in[3]!=sum(in,3) || (in[2]&~1u)) return false;
  o.bootAz = in[2]&1; return true;
}
}
