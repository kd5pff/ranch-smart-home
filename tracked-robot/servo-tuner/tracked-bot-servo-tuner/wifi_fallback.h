#pragma once
// v0.2.6 fallback hotspot: pure, host-testable state machine (no Arduino/Wi-Fi calls here).
// The sketch polls it from loop(); it only ever *requests a safety stop*, never enables anything.
#include <stdint.h>
namespace wfb {
constexpr uint32_t STA_FALLBACK_MS   = 18000;  // no home Wi-Fi this long (from boot or from a loss) -> start AP
constexpr uint32_t STA_STABLE_MS     = 30000;  // home Wi-Fi continuously up this long and 0 AP clients -> stop AP
constexpr uint32_t RETRY_STA_ONLY_MS = 6000;   // home reconnect attempts while the AP is off
constexpr uint32_t RETRY_AP_MS       = 30000;  // home reconnect attempts while the AP is on (each may scan)
constexpr uint8_t  AP_DEFAULT_CH     = 1;      // AP channel when the home channel has never been seen
constexpr uint8_t  AP_MAX_CLIENTS    = 4;
constexpr uint8_t  AP_IP[4]   = {192,0,2,1}   // EXAMPLE soft-AP address;
constexpr uint8_t  AP_MASK[4] = {255,255,255,0};
constexpr const char* AP_SSID = "TrackBot";
static_assert(!(AP_IP[0]==203 && AP_IP[1]==0 && AP_IP[2]==113), "AP subnet must not collide with the home LAN (EXAMPLE 203.0.113.x)");
constexpr bool passwordOk(uint32_t len){ return len>=8 && len<=63; }   // WPA2-PSK passphrase; never run an open AP

enum Stop : uint8_t { NONE=0, STA_LOST, STA_UP_MODE_SWITCH, AP_START, AP_STOP, AP_CLIENT_LEFT, AP_START_FAIL };
inline const char* stopName(Stop s){
  switch(s){ case STA_LOST: return "wifi-sta-lost"; case STA_UP_MODE_SWITCH: return "wifi-sta-up-mode-switch";
    case AP_START: return "wifi-ap-start"; case AP_STOP: return "wifi-ap-stop"; case AP_CLIENT_LEFT: return "wifi-ap-client-left";
    case AP_START_FAIL: return "wifi-ap-start-fail"; default: return "none"; }
}
struct Out { bool startAp=false, stopAp=false, retrySta=false; uint8_t retryChannel=0; Stop stop=NONE; };

struct Machine {
  bool apActive=false, staUp=false;
  uint32_t staChange=0, lastRetry=0;   // time of last STA up/down transition; last reconnect attempt
  uint8_t clients=0;                   // AP stations at the previous step
  uint8_t homeCh=0, apCh=0;            // last seen home channel (0 = unknown); channel the AP is on
  uint32_t apStarts=0, apStops=0, staLosses=0, retries=0, apFails=0, retriesDeferred=0;

  void begin(uint32_t now){ staChange=now; lastRetry=now; }
  void noteHomeChannel(uint8_t ch){ if(ch>=1 && ch<=14){ homeCh=ch; if(apActive) apCh=ch; } }  // STA connected: AP follows STA channel
  uint8_t apStartChannel() const { return homeCh?homeCh:AP_DEFAULT_CH; }
  // ESP32 AP+STA share one radio channel: a STA (re)connect on another channel moves the AP and drops its clients.
  // So while a client is on the AP we only retry when the home channel is known and equals the AP channel.
  bool retryAllowed(uint8_t apClients) const { return !apActive || apClients==0 || (homeCh!=0 && homeCh==apCh); }
  void apStartFailed(uint32_t now){ apActive=false; apFails++; staChange=now; clients=0; }  // back off a full fallback period
  const char* mode() const { return apActive ? (staUp ? "AP+STA" : "AP+STA-retrying") : (staUp ? "STA" : "STA-connecting"); }

  Out step(uint32_t now, bool sta, uint8_t apClients, bool apAllowed, bool haveCreds){
    Out o;
    auto setStop=[&](Stop s){ if(o.stop==NONE) o.stop=s; };
    if(sta!=staUp){
      staUp=sta; staChange=now;
      if(!sta){ staLosses++; setStop(STA_LOST); }
      else if(apActive) setStop(STA_UP_MODE_SWITCH);
    }
    if(apActive && apClients<clients) setStop(AP_CLIENT_LEFT);
    clients = apActive ? apClients : 0;
    if(!staUp && !apActive && apAllowed && uint32_t(now-staChange)>=STA_FALLBACK_MS){
      apActive=true; apCh=apStartChannel(); apStarts++; clients=0; lastRetry=now;
      o.startAp=true; o.stop=AP_START;            // outputs off before the radio changes mode
    } else if(staUp && apActive && apClients==0 && uint32_t(now-staChange)>=STA_STABLE_MS){
      apActive=false; apStops++; clients=0;
      o.stopAp=true; o.stop=AP_STOP;
    }
    if(!staUp && haveCreds && !o.startAp){
      uint32_t iv = apActive ? RETRY_AP_MS : RETRY_STA_ONLY_MS;
      if(uint32_t(now-lastRetry)>=iv){
        lastRetry=now;
        if(retryAllowed(apClients)){ o.retrySta=true; o.retryChannel = apActive ? homeCh : 0; retries++; }
        else retriesDeferred++;
      }
    }
    return o;
  }
};
}
