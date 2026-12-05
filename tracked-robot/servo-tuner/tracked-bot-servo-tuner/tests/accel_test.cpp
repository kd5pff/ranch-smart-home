// Host C++ suite for accel.h (v0.2.7 analog accelerometer + v0.2.8 Auto zero). Build: c++ -std=c++17 tests/accel_test.cpp
#undef NDEBUG   // some toolchains (zig c++ -O1+) define NDEBUG; these asserts must always run
#include <cassert>
#include <cstdio>
#include <cstring>
#include <cmath>
#include <cstdlib>
#include "../accel.h"
using namespace acc;
static int n=0;
#define T(x) do{ assert(x); n++; }while(0)
static bool near(float a,float b,float e=1e-3f){ return std::fabs(a-b)<=e; }

// ---- v0.2.8 Auto zero simulation helpers (50 Hz, 20 ms) ----
static uint32_t rng=12345; static float noise(float amp){ rng=rng*1103515245u+12345u; return amp*(float((rng>>16)&0x7FFF)/32767.0f*2.0f-1.0f); }
struct AzRun { int dones=0; uint32_t t=1000; int samples=0; };
// feed `ms` of samples with sensor-side values sv[] (pin = sv*div/1000) + noise + optional sine motion of `wob` mV
static void azFeed(AutoZero& z, Cfg& c, AzRun& r, uint32_t ms, const float sv[3], const bool conn[3], float nz=2.0f, float wob=0.0f){
  for(uint32_t e=0;e<ms;e+=20){ r.t+=20; r.samples++; float pm[3];
    for(int a=0;a<3;a++) pm[a]=(sv[a]+noise(nz)+wob*std::sin(r.t*0.03f+a))*float(c.div_pm)/1000.0f;
    if(z.feed(r.t,pm,conn,c)) r.dones++; } }
static Cfg direct(){ Cfg c; c.div_pm=1000; c.zero_mv[0]=c.zero_mv[1]=c.zero_mv[2]=1500; c.sens_mv_g=300; c.inv=0; return c; }
int main(){
  // pins: A0/A1/A2 = GPIO4/5/6, ADC1, no collision with SDA1/SCL2/LED13/OE14 or strapping/USB pins
  T(PIN_X==4 && PIN_Y==5 && PIN_Z==6);
  for(uint8_t p: PINS){ T(pinFree(p)); T(p!=1&&p!=2&&p!=13&&p!=14); T(p>=1&&p<=10); }
  T(!pinFree(1)&&!pinFree(2)&&!pinFree(13)&&!pinFree(14)&&!pinFree(0)&&!pinFree(3)&&!pinFree(45)&&!pinFree(46)&&!pinFree(19)&&!pinFree(20));
  T(SAMPLE_HZ>=100 && SAMPLE_HZ<=200 && SAMPLE_HZ/DECIM>=20 && SAMPLE_HZ/DECIM<=50 && 1000/STREAM_MS>=20 && 1000/STREAM_MS<=50);
  // divider + g conversion (defaults: 2500 mV zero, 300 mV/g, x0.600)
  Cfg c;
  T(c.zero_mv[0]==2500 && c.sens_mv_g==300 && c.div_pm==600 && c.inv==0);
  T(near(sensorMv(1500,c),2500)); T(near(toG(1500,0,c),0));          // 0 g -> 2.5 V sensor -> 1.5 V pin
  T(near(toG(1680,0,c),1.0f)); T(near(toG(1320,1,c),-1.0f));          // +-1 g = +-300 mV sensor = +-180 mV pin
  T(near(toG(2040,2,c),3.0f)); T(near(toG(960,2,c),-3.0f));
  Cfg c18=c; c18.div_pm=643; T(near(sensorMv(1607.5f,c18),2500,0.01f)); T(near(toG(1607.5f+192.9f,0,c18),1.0f,0.002f));   // 10k/18k
  T(near(18.0f/28.0f,0.643f,0.001f) && near(15.0f/25.0f,0.600f,1e-6f));
  Cfg ci=c; ci.inv=0b101; T(near(toG(1680,0,ci),-1)); T(near(toG(1680,1,ci),1)); T(near(toG(1680,2,ci),-1));
  { float g[3]={0,0,1}; T(near(magnitude(g),1)); float h[3]={0.6f,0.8f,0}; T(near(magnitude(h),1)); }
  // full ADC span stays inside 11 dB range: +-3 g at x0.643 -> <= 2.19 V pin
  T((2500+900)*0.643f < 3100 && (2500-900)*0.600f > LOW_MV);
  // validation
  T(validate(2500,2500,2500,300,600,0)==Err::OK);
  T(validate(-1,0,0,300,600,0)==Err::BAD_ZERO && validate(0,0,5001,300,600,0)==Err::BAD_ZERO);
  T(validate(0,0,0,49,600,0)==Err::BAD_SENS && validate(0,0,0,2001,600,0)==Err::BAD_SENS);
  T(validate(0,0,0,300,99,0)==Err::BAD_DIV && validate(0,0,0,300,1001,0)==Err::BAD_DIV);
  T(validate(0,0,0,300,600,8)==Err::BAD_INV && validate(0,0,0,300,600,-1)==Err::BAD_INV);
  T(std::strstr(errName(Err::BAD_DIV),"div")!=nullptr);
  // zero all: flat, Z up -> X/Y 0 g, Z +1 g; unconnected axes keep their zero; inverted Z still shows +1
  { Cfg z=c; float pin[3]={1530,1470,1700}; bool cn[3]={true,true,true}; zeroAll(z,pin,cn);
    T(near(toG(1530,0,z),0,0.004f) && near(toG(1470,1,z),0,0.004f) && near(toG(1700,2,z),1,0.004f));
    T(z.zero_mv[0]==2550 && z.zero_mv[1]==2450 && z.zero_mv[2]==int16_t(lroundf(1700/0.6f-300)));
    Cfg u=c; bool cx[3]={true,false,false}; zeroAll(u,pin,cx); T(u.zero_mv[0]==2550 && u.zero_mv[1]==2500 && u.zero_mv[2]==2500);
    Cfg iz=c; iz.inv=4; zeroAll(iz,pin,cn); T(near(toG(1700,2,iz),1,0.004f));
    Cfg cl=c; float hi[3]={3100,0,3100}; zeroAll(cl,hi,cn); T(cl.zero_mv[0]==5000 && cl.zero_mv[1]==0); }
  // NVS blob round trip + corruption rejection
  { Cfg a; a.zero_mv[0]=2611; a.zero_mv[1]=2389; a.zero_mv[2]=2207; a.sens_mv_g=330; a.div_pm=643; a.inv=5;
    uint8_t b[BLOB_LEN]; encode(a,b); Cfg r; int rej=0; T(decode(b,BLOB_LEN,r) && r==a);
    T(!decode(b,BLOB_LEN-1,r));
    for(size_t i=0;i<BLOB_LEN;i++){ uint8_t x[BLOB_LEN]; memcpy(x,b,BLOB_LEN); x[i]^=0x10; Cfg q; bool ok=decode(x,BLOB_LEN,q); rej+=!ok; if(ok) T(validate(q.zero_mv[0],q.zero_mv[1],q.zero_mv[2],q.sens_mv_g,q.div_pm,q.inv)==Err::OK); }
    T(rej>=10);   // single-bit corruption is almost always rejected (checksum 5 bits + magic/version/range)
    uint8_t bad[BLOB_LEN]; Cfg o; o.div_pm=600; encode(o,bad); bad[10]=50; bad[11]=0; bad[12]=uint8_t((bad[12]&7)|(sum(bad,12)&0xF8)); T(!decode(bad,BLOB_LEN,r));   // out-of-range div rejected
    uint8_t v2[BLOB_LEN]; encode(a,v2); v2[1]=2; T(!decode(v2,BLOB_LEN,r)); }
  // unconnected detection
  srand(1);
  auto run=[&](Detector& d,int windows,auto gen){ for(int i=0;i<windows*WIN;i++) d.feed(gen(i)); };
  { Detector d; run(d,1,[](int){ return 1500.0f+float(rand()%11-5); }); T(d.state==Conn::C_OK && d.ok()); }                    // real sensor, ADC noise
  { Detector d; run(d,1,[](int i){ return 1500.0f+180.0f*sinf(i*2*3.14159f*8/200); }); T(d.ok()); }                       // 1 g @ 8 Hz vibration
  { Detector d; run(d,1,[](int){ return float(rand()%40); }); T(d.state==Conn::C_LOW && !d.ok()); }                         // divider pulls open input to ~0 V
  { Detector d; run(d,1,[](int){ return 3290.0f; }); T(d.state==Conn::C_HIGH); }
  { Detector d; run(d,1,[](int){ return 400.0f+float(rand()%1200); }); T(d.state==Conn::C_NOISY && std::strstr(connName(d.state),"not connected")); }   // floating pin
  { Detector d; run(d,1,[](int){ return 1500.0f; }); T(d.ok()); run(d,2,[](int){ return 10.0f; }); T(d.ok());              // hysteresis: 2 windows not enough
    run(d,1,[](int){ return 10.0f; }); T(d.state==Conn::C_LOW);                                                             // 3rd window flips
    run(d,1,[](int){ return 1500.0f; }); run(d,1,[](int){ return 10.0f; }); run(d,1,[](int){ return 1500.0f; }); T(d.state==Conn::C_LOW); // flicker ignored
    run(d,3,[](int){ return 1500.0f; }); T(d.ok()); }
  T(std::strcmp(connName(Conn::C_UNKNOWN),"checking")==0);
  // ring buffer
  { Ring<5> r; for(uint32_t i=0;i<3;i++){ Rec x{i,{int16_t(i),0,0}}; r.push(x);} T(r.count==3 && r.at(0).ms==0 && r.at(2).ms==2);
    for(uint32_t i=3;i<12;i++){ Rec x{i,{0,0,0}}; r.push(x);} T(r.count==5 && r.total==12 && r.at(0).ms==7 && r.at(4).ms==11 && r.head==12%5); }
  T(sizeof(Ring<LOG_LEN>)<=LOG_LEN*12+16);
  // CSV
  { char buf[128]; int16_t mv[3]={1680,1500,0}; bool cn[3]={true,true,false};
    int k=csvRow(buf,sizeof buf,123456,mv,c,cn); T(k>0 && std::strcmp(buf,"123456,1.0000,0.0000,,1.0000,1680,1500,0\n")==0);
    T(std::strcmp(CSV_HEADER,"timestamp_ms,x_g,y_g,z_g,magnitude_g,x_mv,y_mv,z_mv\n")==0);
    int commas=0; for(const char* p=CSV_HEADER;*p;p++) commas+=*p==','; T(commas==7);
    int16_t mx[3]={-32768,32767,-1}; bool all[3]={true,true,true}; T(csvRow(buf,sizeof buf,4294967295u,mx,c,all)<int(sizeof buf)); }

  { // AZ1: still + flat -> waits 1 s, averages 2 s, zeros X/Y at 0 g and Z with +1 g removed
    Cfg c=direct(); AutoZero z; AzRun r; const bool all[3]={true,true,true}; const float sv[3]={1510,1490,1820};
    T(!z.active()); T(z.phase==AzPhase::IDLE); z.start(r.t,false); T(z.active()); T(z.timeout==AZ_TIMEOUT_MS); T(z.phase==AzPhase::WAIT);
    azFeed(z,c,r,1000,sv,all); T(z.phase==AzPhase::AVG); T(z.progressPct()==0);
    azFeed(z,c,r,1000,sv,all); T(z.phase==AzPhase::AVG); T(z.progressPct()==50);
    T(r.dones==0); azFeed(z,c,r,1000,sv,all); T(r.dones==1); T(z.phase==AzPhase::DONE); T(!z.active()); T(z.progressPct()==100);
    T(std::abs(c.zero_mv[0]-1510)<=1); T(std::abs(c.zero_mv[1]-1490)<=1); T(std::abs(c.zero_mv[2]-1520)<=1);
    T(z.result[0]==c.zero_mv[0] && z.result[2]==c.zero_mv[2]); T(z.lastSdG<AZ_SD_G); T(near(z.lastMag,1.0f,0.1f));
    T(near(toG(1820,2,c),1.0f,0.01f)); T(near(toG(1510,0,c),0.0f,0.01f));
    azFeed(z,c,r,2000,sv,all); T(r.dones==1);                                 // reports done exactly once
    T(z.remainingMs(r.t)==0); }
  { // AZ2: averaging = mean of the 2 s window (noise averages out)
    Cfg c=direct(); AutoZero z; AzRun r; const bool all[3]={true,true,true}; const float sv[3]={1400,1600,1800};
    z.start(r.t,false); azFeed(z,c,r,4000,sv,all,8.0f); T(r.dones==1); T(std::abs(c.zero_mv[0]-1400)<=3); T(std::abs(c.zero_mv[1]-1600)<=3); T(std::abs(c.zero_mv[2]-1500)<=3); }
  { // AZ3: divider respected (zeros are sensor-side)
    Cfg c=direct(); c.div_pm=600; AutoZero z; AzRun r; const bool all[3]={true,true,true}; const float sv[3]={1500,1500,1800};
    z.start(r.t,false); azFeed(z,c,r,4000,sv,all); T(r.dones==1); T(std::abs(c.zero_mv[2]-1500)<=2); T(std::abs(c.zero_mv[0]-1500)<=2); }
  { // AZ4: invert Z -> zero = sensor + sens, shown value +1 g; invert X does not change a 0 g zero
    Cfg c=direct(); c.inv=4|1; AutoZero z; AzRun r; const bool all[3]={true,true,true}; const float sv[3]={1520,1500,1210};
    z.start(r.t,false); azFeed(z,c,r,4000,sv,all); T(r.dones==1);
    T(std::abs(c.zero_mv[2]-1510)<=1); T(near(toG(1210,2,c),1.0f,0.01f)); T(std::abs(c.zero_mv[0]-1520)<=1); T(near(toG(1520,0,c),0.0f,0.01f)); }
  { // AZ5: never still -> FAIL after 15 s, reason MOVING, zeros untouched
    Cfg c=direct(); Cfg before=c; AutoZero z; AzRun r; const bool all[3]={true,true,true}; const float sv[3]={1500,1500,1800};
    z.start(r.t,false); azFeed(z,c,r,14900,sv,all,2.0f,60.0f); T(z.active()); T(z.remainingMs(r.t)<=100);
    azFeed(z,c,r,200,sv,all,2.0f,60.0f); T(z.phase==AzPhase::FAIL); T(z.why==AzWhy::MOVING); T(r.dones==0); T(c==before); T(!z.active());
    T(std::strstr(azWhyName(z.why),"never still")!=nullptr); T(z.lastSdG>AZ_SD_G); }
  { // AZ6: still but magnitude not near 1 g (bad current calibration / not gravity) -> FAIL reason MAG
    Cfg c=direct(); c.zero_mv[2]=2500; Cfg before=c; AutoZero z; AzRun r; const bool all[3]={true,true,true}; const float sv[3]={1500,1500,1800};
    z.start(r.t,false); azFeed(z,c,r,16000,sv,all); T(z.phase==AzPhase::FAIL); T(z.why==AzWhy::MAG); T(c==before); T(z.lastMag>AZ_MAG_MAX); }
  { // AZ7: magnitude gate bounds
    Cfg c=direct(); const bool all[3]={true,true,true};
    for (float zs : {1500.f+0.80f*300, 1500.f+1.20f*300}){ AutoZero z; AzRun r; Cfg cc=c; const float sv[3]={1500,1500,zs}; z.start(r.t,false); azFeed(z,cc,r,16000,sv,all); T(z.why==AzWhy::MAG); }
    for (float zs : {1500.f+0.90f*300, 1500.f+1.10f*300}){ AutoZero z; AzRun r; Cfg cc=c; const float sv[3]={1500,1500,zs}; z.start(r.t,false); azFeed(z,cc,r,4000,sv,all); T(r.dones==1); } }
  { // AZ8: unconnected axis skipped (keeps its zero; magnitude gate only with all three axes)
    Cfg c=direct(); c.zero_mv[1]=1234; AutoZero z; AzRun r; const bool cn[3]={true,false,true}; const float sv[3]={1510,30,1820};
    z.start(r.t,false); azFeed(z,c,r,4000,sv,cn); T(r.dones==1); T(c.zero_mv[1]==1234); T(std::abs(c.zero_mv[0]-1510)<=1); T(std::abs(c.zero_mv[2]-1520)<=1); T(z.mask==5); }
  { // AZ9: no axis connected -> FAIL NO_AXES, nothing changed
    Cfg c=direct(); Cfg before=c; AutoZero z; AzRun r; const bool none[3]={false,false,false}; const float sv[3]={0,0,0};
    z.start(r.t,false); azFeed(z,c,r,16000,sv,none); T(z.phase==AzPhase::FAIL); T(z.why==AzWhy::NO_AXES); T(c==before); }
  { // AZ10: motion during averaging restarts the wait (and still finishes)
    Cfg c=direct(); AutoZero z; AzRun r; const bool all[3]={true,true,true}; const float sv[3]={1500,1500,1800};
    z.start(r.t,false); azFeed(z,c,r,1500,sv,all); T(z.phase==AzPhase::AVG);
    azFeed(z,c,r,500,sv,all,2.0f,80.0f); T(z.phase==AzPhase::WAIT); T(z.progressPct()==0);
    azFeed(z,c,r,2900,sv,all); T(r.dones==0); azFeed(z,c,r,200,sv,all); T(r.dones==1); }
  { // AZ11: connection change during averaging restarts
    Cfg c=direct(); AutoZero z; AzRun r; const bool all[3]={true,true,true}, two[3]={true,true,false}; const float sv[3]={1500,1500,1800};
    z.start(r.t,false); azFeed(z,c,r,1500,sv,all); T(z.phase==AzPhase::AVG); azFeed(z,c,r,20,sv,two); T(z.phase==AzPhase::WAIT); T(z.mask==3); }
  { // AZ12: cancel
    Cfg c=direct(); Cfg before=c; AutoZero z; AzRun r; const bool all[3]={true,true,true}; const float sv[3]={1500,1500,1800};
    z.start(r.t,false); azFeed(z,c,r,1500,sv,all); z.cancel(r.t); T(z.phase==AzPhase::FAIL); T(z.why==AzWhy::CANCELLED); T(!z.active());
    azFeed(z,c,r,4000,sv,all); T(r.dones==0); T(c==before); z.cancel(r.t); T(z.why==AzWhy::CANCELLED); }
  { // AZ13: boot mode waits up to 30 s (moving 20 s then still -> done); never still -> keeps saved zeros
    Cfg c=direct(); AutoZero z; AzRun r; const bool all[3]={true,true,true}; const float sv[3]={1505,1495,1810};
    z.start(r.t,true); T(z.boot); T(z.timeout==AZ_BOOT_TIMEOUT_MS); azFeed(z,c,r,20000,sv,all,2.0f,60.0f); T(z.active());
    azFeed(z,c,r,4000,sv,all); T(r.dones==1); T(std::abs(c.zero_mv[0]-1505)<=1);
    Cfg c2=direct(); c2.zero_mv[0]=1555; Cfg b2=c2; AutoZero z2; AzRun r2; z2.start(r2.t,true);
    azFeed(z2,c2,r2,29900,sv,all,2.0f,60.0f); T(z2.active()); azFeed(z2,c2,r2,200,sv,all,2.0f,60.0f); T(z2.phase==AzPhase::FAIL); T(c2==b2); }
  { // AZ14: restart after done/fail works; millis wrap-safe
    Cfg c=direct(); AutoZero z; AzRun r; r.t=0xFFFFFF00u; const bool all[3]={true,true,true}; const float sv[3]={1500,1500,1800};
    z.start(r.t,false); azFeed(z,c,r,4000,sv,all); T(r.dones==1); z.start(r.t,false); T(z.phase==AzPhase::WAIT); T(z.why==AzWhy::NONE); azFeed(z,c,r,4000,sv,all); T(r.dones==2); }
  { // names
    T(std::strcmp(azPhaseName(AzPhase::WAIT),"waiting")==0); T(std::strcmp(azPhaseName(AzPhase::AVG),"averaging")==0);
    T(std::strcmp(azPhaseName(AzPhase::DONE),"done")==0); T(std::strcmp(azPhaseName(AzPhase::FAIL),"failed")==0); T(std::strcmp(azWhyName(AzWhy::NONE),"")==0); }
  { // boot setting blob (NVS "acco"): default off, round trip, corruption rejected
    Opts o; T(!o.bootAz); uint8_t b[OPTS_LEN]; Opts r;
    for (bool v : {false,true}){ o.bootAz=v; encodeOpts(o,b); r.bootAz=!v; T(decodeOpts(b,OPTS_LEN,r)); T(r==o); }
    encodeOpts(o,b); Opts keep; keep.bootAz=false;
    uint8_t bad[OPTS_LEN]; for (size_t i=0;i<OPTS_LEN;i++){ std::memcpy(bad,b,OPTS_LEN); bad[i]^=0x40; Opts t2=keep; T(!decodeOpts(bad,OPTS_LEN,t2)); T(!t2.bootAz); }
    T(!decodeOpts(b,OPTS_LEN-1,r)); T(!decodeOpts(b,0,r)); uint8_t v027[BLOB_LEN]; encode(Cfg{},v027); T(!decodeOpts(v027,BLOB_LEN,r)); }
  std::printf("accel_test: %d checks passed\n",n); return 0;
}
