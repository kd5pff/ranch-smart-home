// Host C++ suite for wifi_fallback.h (v0.2.6 fallback hotspot state machine) + safety model on mode changes.
// Build: c++ -std=c++17 tests/wifi_test.cpp
#include "../wifi_fallback.h"
#include "../servo_tuner.h"
#undef NDEBUG   // some toolchains (zig c++ -O1+) define NDEBUG; these asserts must always run
#include <cassert>
#include <cstdio>
#include <cstring>
static int n=0;
#define CHECK(c) do{ if(!(c)){ std::printf("FAIL line %d: %s\n",__LINE__,#c); return 1; } n++; }while(0)
using namespace wfb;
struct Sim {                       // drives the machine every 250 ms like loop()/wifiService
  Machine m; uint32_t t; int starts=0, stops=0, retries=0, stopsReq=0; Stop last=NONE; uint8_t lastRetryCh=255;
  explicit Sim(uint32_t t0=0):t(t0){ m.begin(t0); }
  Out run(uint32_t ms,bool sta,uint8_t cl=0,bool apOk=true,bool creds=true){
    Out last_o; for(uint32_t e=0;e<ms;e+=250){ t+=250; Out o=m.step(t,sta,cl,apOk,creds);
      starts+=o.startAp; stops+=o.stopAp; retries+=o.retrySta; if(o.retrySta) lastRetryCh=o.retryChannel;
      if(o.stop!=NONE){ stopsReq++; last=o.stop; } if(o.startAp||o.stopAp||o.retrySta||o.stop!=NONE) last_o=o; }
    return last_o; }
};
int main(){
  // constants / subnet / password policy
  CHECK(STA_FALLBACK_MS>=15000 && STA_FALLBACK_MS<=20000);
  CHECK(AP_IP[0]==192 && AP_IP[1]==0 && AP_IP[2]==2 && AP_IP[3]==1 && AP_IP[2]!=113);
  CHECK(AP_MASK[3]==0 && std::strcmp(AP_SSID,"TrackBot")==0);
  CHECK(!passwordOk(0) && !passwordOk(7) && passwordOk(8) && passwordOk(24) && passwordOk(63) && !passwordOk(64));
  // 1. home Wi-Fi connects at boot within the window: no AP ever
  { Sim s; s.run(5000,false); s.run(120000,true); CHECK(s.starts==0 && !s.m.apActive && s.stopsReq==0 && std::strcmp(s.m.mode(),"STA")==0); }
  // 2. boot timeout: AP exactly at 18 s, not before; outputs-off requested with it
  { Sim s; s.run(17750,false); CHECK(s.starts==0 && !s.m.apActive && std::strcmp(s.m.mode(),"STA-connecting")==0);
    CHECK(s.retries==2);                                  // pre-AP retries every 6 s (6, 12 s)
    Out o=s.run(250,false); CHECK(o.startAp && o.stop==AP_START && s.m.apActive && s.starts==1);
    CHECK(s.m.apCh==AP_DEFAULT_CH && std::strcmp(s.m.mode(),"AP+STA-retrying")==0);
    // keeps retrying every 30 s while AP up with no clients, full scan (channel 0 = unknown home channel)
    s.run(29750,false); CHECK(s.retries==2); s.run(250,false); CHECK(s.retries==3 && s.lastRetryCh==0);
    s.run(60000,false); CHECK(s.retries==5 && s.starts==1);   // no repeated AP starts
  }
  // 3. no AP when password invalid (never an open AP); no retries without credentials
  { Sim s; s.run(120000,false,0,false); CHECK(s.starts==0 && !s.m.apActive);
    Sim s2; s2.run(60000,false,0,true,false); CHECK(s2.retries==0 && s2.starts==1); }
  // 4. channel constraint: with a client on the AP and unknown home channel, retries are deferred (would move the AP)
  { Sim s; s.run(18000,false); CHECK(s.m.apActive); int r0=s.retries;
    s.run(90000,false,1); CHECK(s.retries==r0 && s.m.retriesDeferred==3);
    s.run(250,false,0); CHECK(s.stopsReq>=2 && s.last==AP_CLIENT_LEFT);       // client left -> outputs off
    s.run(30000,false,0); CHECK(s.retries>r0); }
  // 5. known home channel == AP channel: retry allowed even with a client, targeted to that channel
  { Sim s; s.m.noteHomeChannel(6); s.run(18000,false); CHECK(s.m.apActive && s.m.apCh==6);
    s.run(30000,false,2); CHECK(s.retries>=1 && s.lastRetryCh==6 && s.m.retriesDeferred==0); }
  // 6. STA comes back while AP up: mode-switch stop; AP kept while clients present; stops 30 s after clients leave
  { Sim s; s.run(18000,false); s.run(1000,false,1); int sr=s.stopsReq;
    Out o=s.run(250,true,1); CHECK(o.stop==STA_UP_MODE_SWITCH && s.stopsReq==sr+1);
    s.m.noteHomeChannel(11); CHECK(s.m.apCh==11);                              // AP follows the STA channel
    s.run(120000,true,1); CHECK(s.m.apActive && s.stops==0 && std::strcmp(s.m.mode(),"AP+STA")==0);
    o=s.run(250,true,0); CHECK(o.stopAp && o.stop==AP_STOP && !s.m.apActive && s.stops==1);  // stable long ago, last client gone
    CHECK(std::strcmp(s.m.mode(),"STA")==0); }
  // 7. AP shutdown only after STA_STABLE_MS of continuous home Wi-Fi; a flap restarts the clock
  { Sim s; s.run(18000,false); s.run(20000,true); CHECK(s.m.apActive);
    s.run(250,false); s.run(250,true); s.run(29000,true); CHECK(s.m.apActive);
    s.run(1000,true); CHECK(!s.m.apActive && s.stops==1); }
  // 8. later loss: immediate STA_LOST stop, AP after 18 s of continuous loss, short blips don't start AP
  { Sim s; s.run(1000,true); int sr=s.stopsReq; Out o=s.run(250,false); CHECK(o.stop==STA_LOST && s.stopsReq==sr+1 && s.m.staLosses==1);
    s.run(10000,false); s.run(250,true); s.run(10000,true); CHECK(s.starts==0);
    s.run(17750,false); CHECK(s.starts==0); s.run(500,false); CHECK(s.starts==1 && s.m.apActive && s.m.staLosses==2);
    // and back again
    s.run(31000,true); CHECK(!s.m.apActive && s.m.apStops==1);
    s.run(18250,false); CHECK(s.m.apStarts==2); }
  // 9. AP start failure backs off a full fallback period (no tight loop)
  { Sim s; s.run(18000,false); CHECK(s.m.apActive); s.m.apStartFailed(s.t); CHECK(!s.m.apActive && s.m.apFails==1);
    s.run(17750,false); CHECK(s.starts==1); s.run(250,false); CHECK(s.starts==2); }
  // 10. millis() wrap-around
  { Sim s(0xFFFFF000u); s.run(17750,false); CHECK(s.starts==0); s.run(250,false); CHECK(s.starts==1);
    s.run(1000,true); s.run(30000,true); CHECK(!s.m.apActive); }
  // 11. safety model: every requested stop disables outputs + LED; the machine has no enable path
  { tuner::Tuner tu; uint32_t now=0;
    auto armAll=[&](){ for(int c=0;c<3;c++) assert(tu.enable(c,true,now,true)==tuner::Err::E_OK); assert(tu.ledSet(true,now,true)==tuner::Err::E_OK); };
    Sim s; int seen=0;
    struct Step{uint32_t ms; bool sta; uint8_t cl;} plan[]={{18000,false,0},{2000,false,1},{2000,false,2},{250,false,1},{250,false,0},{250,true,0},{31000,true,0},{250,false,0},{18250,false,0},{250,true,1}};
    for(auto& p:plan){ for(uint32_t e=0;e<p.ms;e+=250){ armAll(); s.t+=250; now=s.t; Out o=s.m.step(s.t,p.sta,p.cl,true,true);
        if(o.stop!=NONE){ tu.stopAll(stopName(o.stop)); seen++; CHECK(!tu.anyEnabled() && !tu.ledOn && tu.mask()==0); }
        else { CHECK(tu.anyEnabled()); }                 // no stop requested -> the machine changed nothing
        CHECK(!(o.startAp||o.stopAp) || o.stop!=NONE);    // every radio mode change carries a stop
      } }
    CHECK(seen>=7);
    CHECK(std::strcmp(stopName(AP_CLIENT_LEFT),"wifi-ap-client-left")==0 && std::strcmp(stopName(STA_LOST),"wifi-sta-lost")==0); }
  std::printf("wifi_test: %d checks passed\n",n); return 0;
}
