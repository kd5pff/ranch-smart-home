// Host C++ assertion suite for servo_tuner.h (pure logic). Build: c++ -std=c++17 tests/tuner_test.cpp
#include "../servo_tuner.h"
#include "../safety_policy.h"
#undef NDEBUG   // some toolchains (zig c++ -O1+) define NDEBUG; these asserts must always run
#include <cassert>
#include <cstdio>
#include <cstring>
#include <initializer_list>
using namespace tuner;
static int n=0;
#define T(x) do{ assert(x); n++; }while(0)
int main(){
 // Boot state: nothing enabled, defaults, no pending saves.
 Tuner t;
 T(!t.anyEnabled() && t.mask()==0 && t.saveMask==0 && t.stopGen==0);
 for(int i=0;i<CHANNELS;i++){ T(!t.enabled[i]); T(t.cfg[i].min==1000 && t.cfg[i].center==1500 && t.cfg[i].max==2000); T(t.us[i]==1500); T(!t.dirty(i)); }
 T(!t.tick(0) && !t.tick(100000));               // watchdog idle with nothing enabled
 // Validation
 T(validate(1000,1500,2000)==Err::E_OK);
 T(validate(500,501,2500)==Err::E_OK);
 T(validate(499,1500,2000)==Err::E_OUT_OF_BOUNDS);
 T(validate(1000,1500,2501)==Err::E_OUT_OF_BOUNDS);
 T(validate(1000,3000,2000)==Err::E_OUT_OF_BOUNDS);
 T(validate(-5,1500,2000)==Err::E_OUT_OF_BOUNDS);
 T(validate(1500,1500,2000)==Err::E_ORDER);
 T(validate(1000,2000,2000)==Err::E_ORDER);
 T(validate(2000,1500,1000)==Err::E_ORDER);
 T(!validChannel(-1) && !validChannel(16) && validChannel(0) && validChannel(15));
 // Clamp + ticks
 Cfg c; c.min=900; c.center=1400; c.max=2100;
 T(clampUs(c,100)==900 && clampUs(c,5000)==2100 && clampUs(c,1234)==1234 && clampUs(c,-99999)==900);
 T(usToTicks(1500)==307 && usToTicks(1000)==205 && usToTicks(2000)==410 && usToTicks(500)==102 && usToTicks(2500)==512);
 T(usToTicks(0)==1 && usToTicks(65535)==4095);
 // Enable gating
 T(t.enable(3,true,10,false)==Err::E_PCA_NOT_READY && !t.enabled[3]);
 T(t.enable(16,true,10,true)==Err::E_BAD_CHANNEL && t.enable(-1,true,10,true)==Err::E_BAD_CHANNEL);
 T(t.setUs(3,1600,10)==Err::E_DISABLED && t.center(3,10)==Err::E_DISABLED);
 T(t.us[3]==1500);
 T(t.enable(3,true,10,true)==Err::E_OK && t.enabled[3] && t.us[3]==1500 && t.mask()==(1u<<3));
 // Position commands clamp to the channel limits
 T(t.setUs(3,2400,20)==Err::E_OK && t.us[3]==2000);
 T(t.setUs(3,600,30)==Err::E_OK && t.us[3]==1000);
 T(t.setUs(3,1750,40)==Err::E_OK && t.us[3]==1750);
 T(t.center(3,50)==Err::E_OK && t.us[3]==1500);
 // Config: validated, rejected leaves old cfg, live position re-clamped
 T(t.setUs(3,1900,60)==Err::E_OK);
 T(t.setCfg(3,1100,1300,1200,60)==Err::E_ORDER && t.cfg[3].max==2000);
 T(t.setCfg(3,400,1300,1800,60)==Err::E_OUT_OF_BOUNDS && t.cfg[3].min==1000);
 T(t.setCfg(3,1100,1300,1800,60)==Err::E_OK && t.us[3]==1800 && t.dirty(3));
 T(t.setCfg(5,1200,1250,1300,60)==Err::E_OK && t.us[5]==1250 && !t.enabled[5]); // cfg on disabled channel never enables
 // Re-enable starts from center, not last position
 uint32_t sg=t.stopGen;
 T(t.enable(3,false,70,true)==Err::E_OK && !t.enabled[3] && t.stopGen==sg+1);
 T(t.enable(3,false,70,true)==Err::E_OK && t.stopGen==sg+1);  // idempotent disable
 T(t.enable(3,true,80,true)==Err::E_OK && t.us[3]==1300);
 // Watchdog: 1500 ms without servo traffic disables all; status/ping must not call hold()
 T(!t.tick(1579) && t.enabled[3]);
 T(t.tick(1580) && !t.anyEnabled() && strcmp(t.source,"servo-failsafe-timeout")==0);
 T(t.enable(1,true,1000,true)==Err::E_OK); t.hold(1400); T(!t.tick(2899) && t.tick(2900));
 // Rollover
 T(t.enable(2,true,0xFFFFFF00u,true)==Err::E_OK);
 T(!t.tick(0x000004DBu) && t.tick(0x000004DCu));
 // hold() with nothing enabled must not arm anything
 t.hold(5); T(!t.anyEnabled());
 // stopAll
 t.enable(0,true,10,true); t.enable(15,true,10,true); sg=t.stopGen;
 t.stopAll("ws-stop"); T(!t.anyEnabled() && t.stopGen==sg+1 && strcmp(t.source,"ws-stop")==0);
 // Saves
 T(t.requestSave(3)==Err::E_OK && t.requestSave(15)==Err::E_OK && t.saveMask==((1u<<3)|(1u<<15)));
 T(t.requestSave(16)==Err::E_BAD_CHANNEL);
 t.markSaved(3,t.cfg[3]); T(!t.dirty(3));
 // NVS schema round trip and corruption rejection
 uint8_t b[NVS_BLOB_LEN]; Cfg in; in.min=750; in.center=1475; in.max=2250; Cfg out;
 encode(7,in,b);
 T(b[0]==NVS_SCHEMA && b[1]==7 && b[2]==0xEE && b[3]==0x02);
 T(decode(7,b,NVS_BLOB_LEN,out) && out==in);
 T(!decode(8,b,NVS_BLOB_LEN,out));            // key/channel mismatch
 T(!decode(7,b,NVS_BLOB_LEN-1,out));          // short read
 T(!decode(7,nullptr,NVS_BLOB_LEN,out));
 { uint8_t x[NVS_BLOB_LEN]; memcpy(x,b,sizeof x); x[4]^=1; T(!decode(7,x,NVS_BLOB_LEN,out)); }      // checksum
 { uint8_t x[NVS_BLOB_LEN]; memcpy(x,b,sizeof x); x[0]=2; x[8]=checksum(x,8); T(!decode(7,x,NVS_BLOB_LEN,out)); } // schema
 { Cfg bad; bad.min=1600; bad.center=1500; bad.max=2000; uint8_t x[NVS_BLOB_LEN]; encode(7,bad,x); T(!decode(7,x,NVS_BLOB_LEN,out)); } // invalid order
 { Cfg bad; bad.min=100; bad.center=1500; bad.max=2000; uint8_t x[NVS_BLOB_LEN]; encode(7,bad,x); T(!decode(7,x,NVS_BLOB_LEN,out)); }  // out of bounds
 T(out==in);                                  // failed decodes never overwrite
 char k[4]; nvsKey(0,k); T(strcmp(k,"c00")==0); nvsKey(15,k); T(strcmp(k,"c15")==0);
 // Boot load from NVS: config only, never enables
 Tuner boot; boot.loadCfg(7,in);
 T(!boot.anyEnabled() && boot.cfg[7]==in && boot.us[7]==1475 && !boot.dirty(7));
 T(boot.setUs(7,1500,1)==Err::E_DISABLED);
 static_assert(!safety::CAN_ARM && !safety::CAN_DRIVE && safety::CAN_SERVO_TUNE, "policy");
 static_assert(HOLD_MS==1500 && HOLD_MS>=safety::FAILSAFE_MS, "tuner keep-alive 1.5 s (v0.2.3)");
 // ===== High-power LED =====
 { Tuner L;
   T(!L.ledOn && L.ledPct==LED_DEF_PCT && !L.anyActive());                    // off at boot
   T(L.ledSet(true,10,false)==Err::E_LED_UNAVAILABLE && !L.ledOn);           // pin -1 -> inert
   T(L.ledSet(true,10,true)==Err::E_OK && L.ledOn && L.anyActive() && !L.anyEnabled());
   L.ledBrightness(150,20); T(L.ledPct==100); L.ledBrightness(-7,30); T(L.ledPct==0); L.ledBrightness(42,40); T(L.ledPct==42);
   T(ledClampPct(101)==100 && ledClampPct(-1)==0 && ledClampPct(55)==55 && ledClampPct(2147483647)==100);
   // watchdog: LED alone is watched; brightness change feeds it, hold feeds it
   T(!L.tick(1539)); L.hold(1600); T(!L.tick(3099)); T(L.tick(3100) && !L.ledOn && strcmp(L.source,"servo-failsafe-timeout")==0);
   T(L.ledPct==42);                                                         // brightness kept, on-state dropped
   // STOP turns it off
   L.ledSet(true,2000,true); uint32_t g=L.ledGen; L.stopAll("ws-stop"); T(!L.ledOn && L.ledGen==g+1);
   // off command
   L.ledSet(true,3000,true); T(L.ledSet(false,3001,true)==Err::E_OK && !L.ledOn);
   // servo and LED share the keep-alive: LED on keeps nothing else enabled
   L.ledSet(true,4000,true); T(L.mask()==0);
   // boot load: brightness only
   Tuner B; B.ledLoad(77); T(!B.ledOn && B.ledPct==77 && B.ledSavedPct==77); B.ledLoad(250); T(B.ledPct==100);
 }
 // duty mapping, 10-bit, full scale 1024
 T(ledFull(10)==1024);
 T(ledDuty(false,100,10,false)==0 && ledDuty(false,100,10,true)==1024);     // OFF regardless of brightness
 T(ledOffDuty(10,false)==0 && ledOffDuty(10,true)==1024);
 T(ledDuty(true,0,10,false)==0 && ledDuty(true,0,10,true)==1024);           // 0% == off level
 T(ledDuty(true,100,10,false)==1024 && ledDuty(true,100,10,true)==0);       // 100% == constant on level
 T(ledDuty(true,50,10,false)==512 && ledDuty(true,50,10,true)==512);
 T(ledDuty(true,25,10,false)==256 && ledDuty(true,25,10,true)==768);
 T(ledDuty(true,1,10,false)==10 && ledDuty(true,1,10,true)==1014);
 T(ledDuty(true,200,10,false)==1024);                                     // clamped
 for(int p=0;p<=100;p++){ T(ledDuty(true,p,10,false)+ledDuty(true,p,10,true)==1024); if(p) T(ledDuty(true,p,10,false)>=ledDuty(true,p-1,10,false)); }
 T(ledOffLevel(false)==0 && ledOffLevel(true)==1);
 // pin policy: D2 = GPIO3 (strap) rejected; candidate D12/GPIO12, D11/GPIO13 accepted
 T(ledPinAllowed(-1) && !ledPinAllowed(3) && ledPinAllowed(12) && ledPinAllowed(13));
 for(int bad: {0,1,2,3,14,19,20,22,26,30,32,33,37,43,44,45,46,49,-2}) T(!ledPinAllowed(bad));
 // LED NVS blob
 { uint8_t lb[LED_BLOB_LEN]; uint8_t pct=0; ledEncode(64,lb); T(ledDecode(lb,LED_BLOB_LEN,pct) && pct==64);
   lb[1]=65; T(!ledDecode(lb,LED_BLOB_LEN,pct) && pct==64); ledEncode(64,lb); T(!ledDecode(lb,2,pct));
   uint8_t x[LED_BLOB_LEN]={NVS_SCHEMA,101,0}; x[2]=checksum(x,2); T(!ledDecode(x,LED_BLOB_LEN,pct)); }
 // ===== v0.2.3 keep-alive regressions =====
 { Tuner K; K.enable(0,true,1000,true);
   K.hold(1005);                                   // feed stamped by the WS task...
   T(!K.tick(1004) && K.enabled[0]);               // ...after the loop sampled 1004: v0.2.2 wrapped to ~4e9 and timed out instantly
   T(K.holdAge(1004)==-1);
   K.hold(1003); T(K.lastHoldMs==1005);            // stamp never moves backwards
   K.hold(1405); K.hold(2605); T(K.maxHoldGapMs==1200 && K.timeouts==0);
   T(!K.tick(4104) && K.tick(4105) && K.timeouts==1 && !K.anyEnabled());
   K.hold(9000); T(K.maxHoldGapMs==1200);          // gaps are not recorded while nothing is active
   K.enable(0,true,10000,true); T(K.maxHoldGapMs==1200 && K.lastHoldMs==10000); // enabling restarts the timer
   // 200 ms page cadence with a 1200 ms Wi-Fi stall survives; a 1500 ms silence does not
   for(uint32_t ms=10200; ms<=12000; ms+=200) K.hold(ms);
   T(!K.tick(13199) && K.enabled[0]); K.hold(13200); T(!K.tick(14699) && K.tick(14700));
 }
 // ===== PCA9685 MODE1 RESTART regression (v0.2.2) =====
 { // Minimal MODE1 model per datasheet: sleeping while PWM ran sets RESTART; writing 1 to RESTART
   // (awake, after >=500 us) clears it; writing 0 to RESTART has no effect.
   struct FakePca { uint8_t mode1=0x11; bool pwmRan=false;
     void write(uint8_t v){ bool r=mode1&0x80; bool goingToSleep=(v&0x10)&&!(mode1&0x10);
       if(goingToSleep&&pwmRan) r=true;
       if((v&0x80)&&!(v&0x10)) r=false;                 // write 1 to RESTART while awake clears it
       mode1=uint8_t((v&0x7F)|(r?0x80:0)); } };
   FakePca p;
   p.write(0x10); T(p.mode1==0x10 && mode1SleepOk(p.mode1));                 // fresh boot: fine
   // enable a channel (configurePca wake), PWM runs, then STOP -> forceDisabled sleep
   p.write(0x30); p.write(0x20); p.pwmRan=true; T(mode1AwakeOk(p.mode1));
   p.write(0x10); T(p.mode1==0x90);                                            // live symptom: MODE1 reads 0x90
   T(!(p.mode1==0x10));                                                        // v0.2.1 strict compare -> pca_full_off_verified=false (bug)
   T(mode1SleepOk(p.mode1) && restartPending(p.mode1));                        // v0.2.2 masked compare -> verified
   p.write(0x10); T(p.mode1==0x90 && mode1SleepOk(p.mode1));                   // survives repeated forceDisabled / ESP reset
   // next enable: configurePca sequence
   p.write(0x30); T(restartPending(p.mode1));                                  // writing 0 to bit7 doesn't clear it
   p.write(0x20); T(restartPending(p.mode1) && mode1AwakeOk(p.mode1));         // awake, flag still set
   if(restartPending(p.mode1)) p.write(0xA0);                                  // datasheet clear after 500 us
   T(p.mode1==0x20 && mode1AwakeOk(p.mode1) && !restartPending(p.mode1));
   // masks must still reject real faults
   T(!mode1SleepOk(0x00) && !mode1SleepOk(0x11) && !mode1SleepOk(0x30) && !mode1SleepOk(0xB0) && !mode1SleepOk(0x91));
   T(!mode1AwakeOk(0x30) && !mode1AwakeOk(0x21) && !mode1AwakeOk(0x00) && mode1AwakeOk(0xA0));
 }
 std::printf("tuner_test: %d assertions passed\n",n);
}
