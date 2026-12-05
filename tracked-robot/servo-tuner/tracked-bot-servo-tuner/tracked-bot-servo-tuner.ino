// TrackedBot FireBeetle 2 ESP32-S3 (N4) — v0.2.8 servo tuner (LED on D11/GPIO13) + fallback hotspot "TrackBot" (SOFTAP_IP)
// + read-only analog accelerometer on A0/A1/A2 = GPIO4/5/6 (own task; never touches outputs or keep-alive).
// v0.2.8: Auto zero (wait for still -> 2 s average -> zero, flat/Z up) on demand and optionally at boot; runs in the accel task.
// Drive/arm remain unavailable. Only explicitly enabled tuner channels may pulse.
// Boot: OE latched HIGH before the pin driver is enabled, PCA asleep, all 16 channels full-OFF.
// NVS holds min/center/max only; enable state is session-only and always OFF at boot.
#include <Arduino.h>
#include <driver/gpio.h>
#include <WiFi.h>
#include <ESPmDNS.h>
#include <Wire.h>
#include <Preferences.h>
#include <AsyncTCP.h>
#include <ESPAsyncWebServer.h>
#include <ArduinoJson.h>
#include <atomic>
#include "wifi_secret.h"
#include "ap_secret.h"   // generated on the build PC from ap-password.txt; never printed
#include "wifi_fallback.h"
#include "accel.h"
#include <memory>
#include "safety_policy.h"
#include "servo_tuner.h"
#include "led_config.h"
#include "page.h"
constexpr const char* FW_VERSION="0.2.8-firebeetle-servo-tuner";
constexpr bool AP_ALLOWED=wfb::passwordOk(sizeof(AP_PASSWORD)-1);   // < 8 chars: fallback AP disabled (never open)
constexpr bool STA_CREDS=(sizeof(WIFI_SSID)>1);
static_assert(tuner::ledPinAllowed(LED_PWM_PIN), "LED_PWM_PIN is a strapping/USB/flash/UART0/in-use pin; see FLASH.md");
constexpr int LED_PIN=LED_PWM_PIN; constexpr bool LED_INVERT=(LED_PWM_INVERT!=0); constexpr bool LED_AVAILABLE=(LED_PWM_PIN>=0);
constexpr uint8_t SDA_PIN=1, SCL_PIN=2, OE_PIN=14, PCA_ADDR=0x40;
AsyncWebServer server(80);
AsyncWebSocket ws("/ws");
Preferences prefs;
std::atomic<bool> fullOffRequested{true};
portMUX_TYPE stateMux=portMUX_INITIALIZER_UNLOCKED;
safety::State state;
tuner::Tuner tune;
bool pcaPresent=false, pcaVerified=false;     // last disable-path readback
bool pcaActive=false;                         // loop-owned: PCA awake at 50 Hz
bool outputsVerified=false;                   // last apply readback matched desired
uint32_t verifiedStopGen=0xFFFFFFFFu;
bool nvsOpen=false; uint8_t nvsLoaded=0, nvsRejected=0; uint32_t nvsWriteFail=0;
uint16_t appliedOff[tuner::CHANNELS];         // loop-owned cache of LEDn_OFF last written
uint32_t lastCheck=0, lastPush=0, lastServosPush=0, servosPushedGen=0xFFFFFFFFu;
uint32_t oeLowSinceMs=0, oeLowTotalMs=0, oeLowCount=0; bool oeWasLow=false;  // diagnostics: did outputs ever go live?
bool networkStarted=false;
// v0.2.6 fallback hotspot. Machine is loop-owned; wifiSnap is the copy other tasks read (under stateMux).
wfb::Machine wifiM;
struct WifiSnap { const char* mode="STA-connecting"; bool apActive=false; uint8_t apClients=0, apCh=0, homeCh=0;
  uint32_t apStarts=0, apStops=0, staLosses=0, retries=0, deferred=0, apFails=0; } wifiSnap;
std::atomic<bool> staLinkUp{false};
uint32_t lastWifiStep=0; uint8_t hchStored=0;
// ---- v0.2.7 accelerometer: ADC task (core 0, prio 1) -> accMux-protected snapshot/rings -> loop streams them.
// accMux is separate from stateMux: nothing here can take the servo lock, enable, feed, or delay the safety path.
portMUX_TYPE accMux=portMUX_INITIALIZER_UNLOCKED;
acc::Cfg accCfg;                                   // guarded by accMux
struct AccSnap { float pinMv[acc::AXES]={0,0,0}; float meanMv[acc::AXES]={0,0,0}; acc::Conn conn[acc::AXES]={}; uint32_t samples=0, ms=0, overruns=0; } accSnap;
acc::Ring<acc::LOG_LEN>* accLog=nullptr;           // heap; nullptr = on-board log disabled (allocation failed)
acc::Ring<32> accStreamQ;                          // 50 Hz samples waiting for the next WS batch
uint32_t accStreamSeq=0;                           // last streamed accStreamQ.total
constexpr uint8_t ACC_MAX_SUBS=4; uint32_t accSubs[ACC_MAX_SUBS]={0,0,0,0};   // WS client ids that asked for the stream
std::atomic<bool> accSaveReq{false}; uint32_t accSaveFail=0, lastAccPush=0; bool accLoaded=false;
TaskHandle_t accTask=nullptr;
// v0.2.8 Auto zero: state machine owned by the accel task; commands arrive through accAzCmd; status published in azSnap (accMux).
acc::AutoZero accAz;                               // accel task only
std::atomic<uint8_t> accAzCmd{0};                  // 1 start, 2 cancel, 3 start (boot)
struct AzSnap { acc::AzPhase phase=acc::AzPhase::IDLE; acc::AzWhy why=acc::AzWhy::NONE; bool boot=false; uint8_t pct=0; uint32_t rem=0, seq=0;
  float sd=0, mag=0; int16_t res[acc::AXES]={0,0,0}; } azSnap;   // guarded by accMux
acc::Opts accOpts;                                 // guarded by accMux
std::atomic<bool> accOptsSaveReq{false}; uint32_t accOptsFail=0, lastAzSeq=0, lastAzPush=0; bool accOptsLoaded=false;
bool handleAccel(AsyncWebSocketClient* client,JsonDocument& doc); void accSub(uint32_t id,bool on);
void stopNow(const char* source);
bool ledAttached=false;   // LEDC attached lazily on first ON; until then the pin is a plain GPIO at the OFF level
uint32_t ledAppliedGen=0xFFFFFFFFu; uint32_t ledLastDuty=0; uint8_t ledSaveFail=0;

// OE is active-LOW. gpio_set_level is safe inside the spinlock critical section.
inline void oeHigh(){ gpio_set_level(GPIO_NUM_14,1); }
inline void oeLow(){ gpio_set_level(GPIO_NUM_14,0); }

bool writeReg(uint8_t reg,uint8_t value){
 Wire.beginTransmission(PCA_ADDR); Wire.write(reg); Wire.write(value);
 return Wire.endTransmission()==0;
}
bool readReg(uint8_t reg,uint8_t &value){
 Wire.beginTransmission(PCA_ADDR); Wire.write(reg);
 if(Wire.endTransmission(false)!=0) return false;
 if(Wire.requestFrom(PCA_ADDR,uint8_t(1))!=1) return false;
 value=Wire.read(); return true;
}
// One auto-increment transaction so all 4 bytes latch together on I2C STOP (no glitch frame).
bool writeChannel(uint8_t ch,uint16_t off){
 Wire.beginTransmission(PCA_ADDR); Wire.write(uint8_t(0x06+4*ch));
 Wire.write(uint8_t(0)); Wire.write(uint8_t(0));
 Wire.write(uint8_t(off&0xFF)); Wire.write(uint8_t((off>>8)&0x1F));
 return Wire.endTransmission()==0;
}
bool verifyChannel(uint8_t ch,uint16_t off){
 uint8_t a=0,b=0,c=0,d=0;
 if(!readReg(0x06+4*ch,a)||!readReg(0x07+4*ch,b)||!readReg(0x08+4*ch,c)||!readReg(0x09+4*ch,d)) return false;
 if(off&tuner::PCA_FULL_OFF) return (d&0x10)!=0;
 return a==0 && b==0 && c==uint8_t(off&0xFF) && d==uint8_t((off>>8)&0x0F);
}
void invalidateCache(){ for(uint8_t ch=0;ch<tuner::CHANNELS;ch++) appliedOff[ch]=tuner::PCA_FULL_OFF; }

// LED: drive OFF. Safe from any task (not inside a spinlock). Inert when LED_PWM_PIN = -1.
void ledForceOff(){
 if(!LED_AVAILABLE) return;
 if(ledAttached) ledcWrite(LED_PIN,tuner::ledOffDuty(LED_PWM_BITS,LED_INVERT));
 else digitalWrite(LED_PIN,tuner::ledOffLevel(LED_INVERT));
 ledLastDuty=tuner::ledOffDuty(LED_PWM_BITS,LED_INVERT);
}
// Loop-owned: apply desired LED state; re-check after writing so a concurrent STOP can never be overwritten.
void ledApply(){
 if(!LED_AVAILABLE) return;
 portENTER_CRITICAL(&stateMux); bool on=tune.ledOn; uint8_t pct=tune.ledPct; uint32_t g=tune.ledGen; portEXIT_CRITICAL(&stateMux);
 if(g==ledAppliedGen) return;
 if(on && !ledAttached){ ledAttached=ledcAttach(LED_PIN,LED_PWM_FREQ_HZ,LED_PWM_BITS); if(!ledAttached){ stopNow("led-attach-fail"); return; } }
 if(!on){ ledForceOff(); ledAppliedGen=g; return; }
 uint32_t d=tuner::ledDuty(true,pct,LED_PWM_BITS,LED_INVERT); ledcWrite(LED_PIN,d); ledLastDuty=d;
 portENTER_CRITICAL(&stateMux); bool still=tune.ledOn && tune.ledGen==g; portEXIT_CRITICAL(&stateMux);
 if(!still){ ledForceOff(); return; }
 ledAppliedGen=g;
}

// Disable path (unchanged from v0.1.0 logic-only build).
void forceDisabled(){
 digitalWrite(OE_PIN,HIGH);
 Wire.beginTransmission(PCA_ADDR);
 bool present=(Wire.endTransmission()==0);
 bool good=present;
 if(present){
  // Sleep disables oscillator; disable ALLCALL. No PWM frequency or pulse values loaded.
  good=writeReg(0x00,0x10) && good;
  good=writeReg(0x01,0x04) && good; // non-inverted, totem-pole, OUTNE=00 -> LOW with OE HIGH
  good=writeReg(0xFD,0x10) && good; // ALL_LED_OFF_H full-off
  for(uint8_t ch=0;ch<16;ch++) good=writeReg(0x09+4*ch,0x10) && good;
  uint8_t value=0;
  good=readReg(0x00,value) && good; good=tuner::mode1SleepOk(value) && good; // RESTART bit7 masked (v0.2.2)
  good=readReg(0x01,value) && good; good=(value==0x04) && good;
  for(uint8_t ch=0;ch<16;ch++){
   bool readOK=readReg(0x09+4*ch,value);
   good=readOK && ((value&0x10)!=0) && good;
  }
 }
 pcaActive=false; invalidateCache();
 portENTER_CRITICAL(&stateMux);
 pcaPresent=present; pcaVerified=good; outputsVerified=false;
 portEXIT_CRITICAL(&stateMux);
}
// Enable path: only reached from loop when >=1 channel is enabled. OE is HIGH while this runs.
bool configurePca(){
 bool ok=writeReg(0x00,0x30);                 // SLEEP + AI, ALLCALL off
 ok=writeReg(0xFE,tuner::PRESCALE) && ok;     // PRE_SCALE only writable while asleep
 ok=writeReg(0x01,0x04) && ok;                // totem-pole, OUTNE=00
 for(uint8_t ch=0;ch<16;ch++) ok=writeChannel(ch,tuner::PCA_FULL_OFF) && ok;
 ok=writeReg(0x00,0x20) && ok;                // wake, AI
 delayMicroseconds(600);                      // oscillator start-up (>500 us)
 uint8_t v=0;
 // Datasheet restart sequence: SLEEP cleared + >=500 us, then write 1 to RESTART to clear the flag.
 // Every channel was just written full-OFF and OE is still HIGH, so this restarts nothing visible.
 if(readReg(0x00,v) && tuner::restartPending(v)) ok=writeReg(0x00,0xA0) && ok;
 ok=readReg(0xFE,v) && v==tuner::PRESCALE && ok;
 ok=readReg(0x00,v) && tuner::mode1AwakeOk(v) && !tuner::restartPending(v) && ok;
 ok=readReg(0x01,v) && v==0x04 && ok;
 invalidateCache();
 return ok;
}
bool applyOutputs(const bool en[],const uint16_t us[],bool full){
 bool ok=true;
 for(uint8_t ch=0;ch<tuner::CHANNELS;ch++){
  uint16_t off=en[ch]?tuner::usToTicks(us[ch]):tuner::PCA_FULL_OFF;
  if(off!=appliedOff[ch]){
   bool w=writeChannel(ch,off)&&verifyChannel(ch,off);
   appliedOff[ch]=w?off:0xFFFF; ok=w&&ok;
  } else if(full){
   ok=verifyChannel(ch,off)&&ok;
  }
 }
 if(full){
  uint8_t v=0;
  ok=readReg(0xFE,v) && v==tuner::PRESCALE && ok;
  ok=readReg(0x00,v) && tuner::mode1AwakeOk(v) && ok;
  ok=readReg(0x01,v) && v==0x04 && ok;
 }
 return ok;
}
void stopNow(const char* source){
 // OE HIGH immediately (under the same lock that gates OE LOW); I2C full-off queued to loop.
 portENTER_CRITICAL(&stateMux);
 oeHigh(); state.stop(source); tune.stopAll(source); outputsVerified=false;
 portEXIT_CRITICAL(&stateMux);
 digitalWrite(OE_PIN,HIGH);
 ledForceOff();
 fullOffRequested.store(true);
}
String statusJson(){
 JsonDocument doc;
 uint32_t now=millis();
 portENTER_CRITICAL(&stateMux);
 safety::State snapshot=state;
 bool present=pcaPresent, verified=pcaVerified, outVer=outputsVerified;
 uint16_t mask=tune.mask(); uint32_t scount=tune.cmdCount; const char* ssrc=tune.source;
 int32_t holdAge=tune.anyActive()?tune.holdAge(now):-1; uint32_t maxGap=tune.maxHoldGapMs, tos=tune.timeouts;
 uint16_t us[tuner::CHANNELS]; for(uint8_t i=0;i<tuner::CHANNELS;i++) us[i]=tune.enabled[i]?tune.us[i]:0;
 portEXIT_CRITICAL(&stateMux);
 bool oeHighNow=(digitalRead(OE_PIN)==HIGH);
 doc["type"]="status"; doc["fw"]=FW_VERSION;
 doc["l"]=0; doc["r"]=0; doc["l_us"]=0; doc["r_us"]=0;
 doc["failsafe"]=snapshot.failsafe; doc["last_cmd_age_ms"]=snapshot.age(now);
 doc["failsafe_ms"]=safety::FAILSAFE_MS; doc["source"]=snapshot.source;
 doc["cmd_count"]=snapshot.acceptedCommands; doc["uptime_ms"]=now;
 portENTER_CRITICAL(&stateMux); WifiSnap w=wifiSnap; portEXIT_CRITICAL(&stateMux);
 doc["camera"]=false; doc["stream_url"]="";
 doc["wifi_mode"]=w.mode; doc["ap_active"]=w.apActive; doc["ap_ip"]=w.apActive?"SOFTAP_IP":""; doc["ap_clients"]=w.apActive?w.apClients:0;
 doc["ap_ssid"]=wfb::AP_SSID; doc["ap_allowed"]=AP_ALLOWED; doc["ap_channel"]=w.apActive?w.apCh:0; doc["home_channel"]=w.homeCh;
 doc["ap_starts"]=w.apStarts; doc["ap_stops"]=w.apStops; doc["ap_start_fail"]=w.apFails;
 doc["sta_losses"]=w.staLosses; doc["sta_retries"]=w.retries; doc["sta_retries_deferred"]=w.deferred;
 doc["sta_ip"]=WiFi.status()==WL_CONNECTED?WiFi.localIP().toString():String("");
 doc["sta_rssi"]=WiFi.status()==WL_CONNECTED?WiFi.RSSI():0;
 doc["heap"]=ESP.getFreeHeap(); doc["psram"]=ESP.getPsramSize();
 doc["armed"]=false; doc["can_arm"]=false; doc["drive_available"]=false;
 doc["output_mode"]=mask?"servo-tuner":"disabled-no-pulses";
 doc["oe_commanded_high"]=oeHighNow;
 doc["oe_gpio_readback_high"]=oeHighNow;
 doc["hardware_oe_bias_verified"]=false;
 doc["pca_address"]="0x40"; doc["pca_present"]=present;
 doc["pca_full_off_verified"]=verified;
 doc["i2c_sda"]=SDA_PIN; doc["i2c_scl"]=SCL_PIN; doc["oe_gpio"]=OE_PIN;
 doc["full_off_pending"]=fullOffRequested.load();
 doc["network_mode"]=w.mode; doc["credentials_configured"]=(strlen(WIFI_SSID)>0);
 doc["servo_tuner"]=true; doc["servo_enabled_mask"]=mask; doc["servo_outputs_verified"]=outVer;
 doc["servo_failsafe_ms"]=tuner::HOLD_MS; doc["servo_cmd_count"]=scount; doc["servo_source"]=ssrc;
 doc["servo_hold_age_ms"]=holdAge; doc["servo_max_hold_gap_ms"]=maxGap; doc["servo_timeouts"]=tos;
 doc["oe_low_count"]=oeLowCount; doc["oe_low_total_ms"]=oeLowTotalMs+(oeWasLow?uint32_t(now-oeLowSinceMs):0);
 portENTER_CRITICAL(&stateMux); bool lOn=tune.ledOn; uint8_t lPct=tune.ledPct; portEXIT_CRITICAL(&stateMux);
 doc["led_available"]=LED_AVAILABLE; doc["led_pin"]=LED_PIN; doc["led_invert"]=LED_INVERT; doc["led_on"]=lOn; doc["led_pct"]=lPct;
 JsonArray a=doc["servo_us"].to<JsonArray>(); for(uint8_t i=0;i<tuner::CHANNELS;i++) a.add(us[i]);
 String out; serializeJson(doc,out); return out;
}
String servosJson(){
 JsonDocument doc;
 portENTER_CRITICAL(&stateMux);
 tuner::Tuner t=tune; bool ready=pcaVerified||pcaActive;
 portEXIT_CRITICAL(&stateMux);
 doc["type"]="servos"; doc["fw"]=FW_VERSION;
 doc["abs_min"]=tuner::US_ABS_MIN; doc["abs_max"]=tuner::US_ABS_MAX;
 doc["pwm_hz"]=tuner::PWM_HZ; doc["prescale"]=tuner::PRESCALE; doc["hold_ms"]=tuner::HOLD_MS;
 doc["pca_ready"]=ready; doc["nvs_ok"]=nvsOpen; doc["nvs_loaded"]=nvsLoaded; doc["nvs_rejected"]=nvsRejected;
 doc["nvs_write_fail"]=nvsWriteFail; doc["enabled_mask"]=t.mask();
 JsonObject led=doc["led"].to<JsonObject>();
 led["available"]=LED_AVAILABLE; led["pin"]=LED_PIN; led["invert"]=LED_INVERT; led["freq_hz"]=LED_PWM_FREQ_HZ;
 led["on"]=t.ledOn; led["pct"]=t.ledPct; led["saved"]=(t.ledPct==t.ledSavedPct); led["save_fail"]=ledSaveFail;
 JsonArray arr=doc["ch"].to<JsonArray>();
 for(uint8_t i=0;i<tuner::CHANNELS;i++){
  JsonObject o=arr.add<JsonObject>();
  o["en"]=t.enabled[i]; o["us"]=t.us[i];
  o["min"]=t.cfg[i].min; o["center"]=t.cfg[i].center; o["max"]=t.cfg[i].max; o["saved"]=!t.dirty(i);
 }
 String out; serializeJson(doc,out); return out;
}
void sendStatus(AsyncWebServerRequest* req){
 auto* response=req->beginResponse(200,"application/json",statusJson());
 response->addHeader("Cache-Control","no-store"); req->send(response);
}
void wsError(AsyncWebSocketClient* client,const char* error){
 JsonDocument doc; doc["type"]="error"; doc["error"]=error;
 String out; serializeJson(doc,out); client->text(out);
}
// Integer-only field read; floats/strings/missing are rejected (returns false).
bool getInt(JsonDocument& doc,const char* key,int32_t& out){
 if(!doc[key].is<int32_t>()) return false; out=doc[key].as<int32_t>(); return true;
}
bool handleServo(AsyncWebSocketClient* client,JsonDocument& doc){
 uint32_t now=millis(); int32_t ch=-1;
 tuner::Err e=tuner::Err::E_OK; bool reply=true;
 if(!doc["servo_hold"].isNull()){
  portENTER_CRITICAL(&stateMux); tune.hold(now); portEXIT_CRITICAL(&stateMux); return true;
 }
 if(doc["servos"].is<bool>() && doc["servos"].as<bool>()){ client->text(servosJson()); return true; }
 if(!doc["servo"].isNull()){
  int32_t us=0;
  if(!getInt(doc,"servo",ch)) e=tuner::Err::E_BAD_CHANNEL;
  else if(!getInt(doc,"us",us)) e=tuner::Err::E_OUT_OF_BOUNDS;
  else { portENTER_CRITICAL(&stateMux); e=tune.setUs(ch,us,now); portEXIT_CRITICAL(&stateMux); }
  reply=false; // high-rate slider traffic: errors only
 } else if(!doc["servo_enable"].isNull()){
  if(!getInt(doc,"servo_enable",ch)) e=tuner::Err::E_BAD_CHANNEL;
  else if(!doc["on"].is<bool>()){ wsError(client,"servo_enable requires boolean on"); return true; }
  else {
   bool on=doc["on"].as<bool>(); bool stopNeeded=false;
   portENTER_CRITICAL(&stateMux);
   e=tune.enable(ch,on,now,pcaVerified||pcaActive);
   if(!on){ oeHigh(); outputsVerified=false; stopNeeded=!tune.anyEnabled(); }
   portEXIT_CRITICAL(&stateMux);
   if(stopNeeded) fullOffRequested.store(true);
  }
 } else if(!doc["servo_center"].isNull()){
  if(!getInt(doc,"servo_center",ch)) e=tuner::Err::E_BAD_CHANNEL;
  else { portENTER_CRITICAL(&stateMux); e=tune.center(ch,now); portEXIT_CRITICAL(&stateMux); }
 } else if(!doc["servo_cfg"].isNull()){
  int32_t mn=0,c=0,mx=0;
  if(!getInt(doc,"servo_cfg",ch)) e=tuner::Err::E_BAD_CHANNEL;
  else if(!getInt(doc,"min",mn)||!getInt(doc,"center",c)||!getInt(doc,"max",mx)) e=tuner::Err::E_OUT_OF_BOUNDS;
  else { portENTER_CRITICAL(&stateMux); e=tune.setCfg(ch,mn,c,mx,now); portEXIT_CRITICAL(&stateMux); }
 } else if(!doc["led"].isNull()){
  if(!doc["led"].is<bool>()){ wsError(client,"led requires boolean"); return true; }
  bool on=doc["led"].as<bool>();
  portENTER_CRITICAL(&stateMux); e=tune.ledSet(on,now,LED_AVAILABLE); portEXIT_CRITICAL(&stateMux);
  if(!on) ledForceOff();
 } else if(!doc["led_pct"].isNull()){
  int32_t pct=0;
  if(!getInt(doc,"led_pct",pct)){ wsError(client,"led_pct requires integer 0..100"); return true; }
  portENTER_CRITICAL(&stateMux); tune.ledBrightness(pct,now); portEXIT_CRITICAL(&stateMux);
  reply=false;
 } else if(doc["led_save"].is<bool>() && doc["led_save"].as<bool>()){
  portENTER_CRITICAL(&stateMux); tune.ledSaveReq=true; portEXIT_CRITICAL(&stateMux);
 } else if(!doc["servo_save"].isNull()){
  if(!getInt(doc,"servo_save",ch)) e=tuner::Err::E_BAD_CHANNEL;
  else { portENTER_CRITICAL(&stateMux); e=tune.requestSave(ch); portEXIT_CRITICAL(&stateMux); }
 } else return false;
 if(e!=tuner::Err::E_OK){ wsError(client,tuner::errName(e)); return true; }
 if(reply) client->text(servosJson());
 return true;
}
void onWs(AsyncWebSocket*, AsyncWebSocketClient* client,AwsEventType type,void* arg,uint8_t* data,size_t len){
 if(type==WS_EVT_CONNECT){client->text(statusJson());client->text(servosJson());return;}
 if(type==WS_EVT_DISCONNECT){accSub(client->id(),false);stopNow("ws-disconnect");return;}
 if(type!=WS_EVT_DATA) return;
 auto* info=static_cast<AwsFrameInfo*>(arg);
 if(!info->final || info->index || info->len!=len || info->opcode!=WS_TEXT || len>512){
  wsError(client,"complete text JSON frame required (max 512 bytes)");return;
 }
 JsonDocument doc;
 if(deserializeJson(doc,data,len) || !doc.is<JsonObject>()){wsError(client,"invalid JSON object");return;}
 if(doc["stop"].is<bool>() && doc["stop"].as<bool>()){stopNow("ws-stop");client->text(statusJson());return;}
 if(!doc["l"].isNull() || !doc["r"].isNull() || !doc["x"].isNull() || !doc["y"].isNull()){
  wsError(client,"drive_unavailable: drive disarmed; hardware mapping absent");return;
 }
 if((doc["status"].is<bool>() && doc["status"].as<bool>()) || !doc["ping"].isNull()){
  client->text(statusJson());return; // No watchdog update (drive or servo).
 }
 if(handleAccel(client,doc)) return;   // read-only sensor: never feeds the keep-alive
 if(handleServo(client,doc)) return;
 wsError(client,"unsupported command");
}
void loadNvs(){
 nvsOpen=prefs.begin("svtune",false);
 if(!nvsOpen) return;
 for(uint8_t ch=0;ch<tuner::CHANNELS;ch++){
  char key[4]; tuner::nvsKey(ch,key);
  if(!prefs.isKey(key)) continue;
  uint8_t blob[tuner::NVS_BLOB_LEN]={0}; tuner::Cfg c;
  size_t n=prefs.getBytes(key,blob,sizeof(blob));
  if(tuner::decode(ch,blob,n,c)){ tune.loadCfg(ch,c); nvsLoaded++; } else nvsRejected++;
 }
 if(prefs.isKey("led")){ // brightness only; on-state is never stored
  uint8_t lb[tuner::LED_BLOB_LEN]={0}; uint8_t pct=0;
  size_t n=prefs.getBytes("led",lb,sizeof(lb));
  if(tuner::ledDecode(lb,n,pct)) tune.ledLoad(pct); else nvsRejected++;
 }
}
void saveLed(uint8_t pct){
 uint8_t lb[tuner::LED_BLOB_LEN], back[tuner::LED_BLOB_LEN]={0}; uint8_t rb=0;
 tuner::ledEncode(pct,lb);
 bool ok=nvsOpen && prefs.putBytes("led",lb,sizeof(lb))==sizeof(lb) && tuner::ledDecode(back,prefs.getBytes("led",back,sizeof(back)),rb) && rb==pct;
 if(ok){ portENTER_CRITICAL(&stateMux); tune.ledSavedPct=rb; portEXIT_CRITICAL(&stateMux); } else ledSaveFail++;
}
void saveQueued(uint16_t mask,const tuner::Cfg* cfgs){
 if(!mask) return;
 for(uint8_t ch=0;ch<tuner::CHANNELS;ch++){
  if(!(mask&(1u<<ch))) continue;
  char key[4]; tuner::nvsKey(ch,key);
  uint8_t blob[tuner::NVS_BLOB_LEN], back[tuner::NVS_BLOB_LEN]={0}; tuner::Cfg rb;
  tuner::encode(ch,cfgs[ch],blob);
  bool ok=nvsOpen && prefs.putBytes(key,blob,sizeof(blob))==sizeof(blob)
          && tuner::decode(ch,back,prefs.getBytes(key,back,sizeof(back)),rb) && rb==cfgs[ch];
  if(ok){ portENTER_CRITICAL(&stateMux); tune.markSaved(ch,rb); portEXIT_CRITICAL(&stateMux); }
  else nvsWriteFail++;
 }
}
// ---- v0.2.7 accelerometer ----
void accelTaskFn(void*){
 analogReadResolution(12);
 for(uint8_t a=0;a<acc::AXES;a++) analogSetPinAttenuation(acc::PINS[a],ADC_11db);   // 11/12 dB: ~0..3.1 V, calibrated mV
 acc::Detector det[acc::AXES]; float dsum[acc::AXES]={0,0,0}; uint8_t dn=0;
 TickType_t wake=xTaskGetTickCount();
 for(;;){
  if(xTaskDelayUntil(&wake,pdMS_TO_TICKS(acc::SAMPLE_MS))==pdFALSE){ portENTER_CRITICAL(&accMux); accSnap.overruns++; portEXIT_CRITICAL(&accMux); }
  float mv[acc::AXES];
  for(uint8_t a=0;a<acc::AXES;a++){ uint32_t s=0; for(uint8_t k=0;k<acc::OVERSAMPLE;k++) s+=analogReadMilliVolts(acc::PINS[a]); mv[a]=float(s)/acc::OVERSAMPLE; det[a].feed(mv[a]); dsum[a]+=mv[a]; }
  bool dec=(++dn>=acc::DECIM); acc::Rec r{};
  if(dec){ r.ms=millis(); for(uint8_t a=0;a<acc::AXES;a++){ r.mv[a]=int16_t(lroundf(dsum[a]/dn)); dsum[a]=0; } dn=0; }
  portENTER_CRITICAL(&accMux);
  for(uint8_t a=0;a<acc::AXES;a++){ accSnap.pinMv[a]=mv[a]; accSnap.meanMv[a]=det[a].lastMean; accSnap.conn[a]=det[a].state; }
  accSnap.samples++; accSnap.ms=millis();
  if(dec){ accStreamQ.push(r); if(accLog) accLog->push(r); }
  portEXIT_CRITICAL(&accMux);
  if(dec){                                          // v0.2.8 Auto zero at 50 Hz (math outside the spinlock)
   uint8_t cmd=accAzCmd.exchange(0);
   if(cmd==1||cmd==3) accAz.start(r.ms,cmd==3); else if(cmd==2) accAz.cancel(r.ms);
   if(cmd || accAz.active()){
    acc::AzPhase before=accAz.phase; bool cn[acc::AXES]; float pm[acc::AXES];
    for(uint8_t a=0;a<acc::AXES;a++){ cn[a]=det[a].state==acc::Conn::C_OK; pm[a]=r.mv[a]; }
    portENTER_CRITICAL(&accMux); acc::Cfg c=accCfg; portEXIT_CRITICAL(&accMux);
    bool done=accAz.feed(r.ms,pm,cn,c);
    portENTER_CRITICAL(&accMux);
    if(done) for(uint8_t a=0;a<acc::AXES;a++) if(accAz.mask&(1u<<a)) accCfg.zero_mv[a]=c.zero_mv[a];
    azSnap.phase=accAz.phase; azSnap.why=accAz.why; azSnap.boot=accAz.boot; azSnap.pct=accAz.progressPct(); azSnap.rem=accAz.remainingMs(r.ms);
    azSnap.sd=accAz.lastSdG; azSnap.mag=accAz.lastMag; if(done) memcpy(azSnap.res,accAz.result,sizeof azSnap.res);
    if(cmd || before!=accAz.phase) azSnap.seq++;
    portEXIT_CRITICAL(&accMux);
    if(done) accSaveReq.store(true);              // NVS write happens in loop()
   }
  }
 }
}
void accConn(bool c[acc::AXES]){ portENTER_CRITICAL(&accMux); for(uint8_t a=0;a<acc::AXES;a++) c[a]=accSnap.conn[a]==acc::Conn::C_OK; portEXIT_CRITICAL(&accMux); }
String accelJson(){
 portENTER_CRITICAL(&accMux); AccSnap sn=accSnap; acc::Cfg c=accCfg; AzSnap az=azSnap; acc::Opts op=accOpts; uint16_t lc=accLog?accLog->count:0; uint32_t lt=accLog?accLog->total:0; portEXIT_CRITICAL(&accMux);
 JsonDocument doc; doc["type"]="accel_state"; doc["fw"]=FW_VERSION;
 doc["pins"][0]=acc::PIN_X; doc["pins"][1]=acc::PIN_Y; doc["pins"][2]=acc::PIN_Z;
 doc["sample_hz"]=acc::SAMPLE_HZ; doc["stream_hz"]=acc::SAMPLE_HZ/acc::DECIM; doc["oversample"]=acc::OVERSAMPLE;
 doc["samples"]=sn.samples; doc["age_ms"]=sn.samples?int32_t(millis()-sn.ms):-1; doc["overruns"]=sn.overruns;
 float g[acc::AXES]; bool cn[acc::AXES];
 for(uint8_t a=0;a<acc::AXES;a++){ cn[a]=sn.conn[a]==acc::Conn::C_OK; g[a]=cn[a]?acc::toG(sn.meanMv[a],a,c):0.0f;
  doc["pin_mv"][a]=lroundf(sn.meanMv[a]); doc["sensor_mv"][a]=lroundf(acc::sensorMv(sn.meanMv[a],c));
  if(cn[a]) doc["g"][a]=roundf(g[a]*1000)/1000; else doc["g"][a]=nullptr;
  doc["conn"][a]=cn[a]; doc["conn_why"][a]=acc::connName(sn.conn[a]); }
 doc["mag"]=roundf(acc::magnitude(g)*1000)/1000;
 JsonObject cf=doc["cfg"].to<JsonObject>();
 for(uint8_t a=0;a<acc::AXES;a++){ cf["zero_mv"][a]=c.zero_mv[a]; cf["inv"][a]=bool(c.inv&(1u<<a)); }
 cf["sens_mv_g"]=c.sens_mv_g; cf["div_pm"]=c.div_pm; cf["saved_nvs"]=accLoaded; cf["save_fail"]=accSaveFail;
 doc["log_len"]=lc; doc["log_cap"]=accLog?acc::LOG_LEN:0; doc["log_total"]=lt;
 JsonObject z=doc["az"].to<JsonObject>(); z["phase"]=acc::azPhaseName(az.phase); z["msg"]=acc::azWhyName(az.why); z["boot"]=az.boot;
 z["pct"]=az.pct; z["remaining_ms"]=az.rem; z["sd_g"]=roundf(az.sd*1000)/1000; z["mag"]=roundf(az.mag*1000)/1000;
 if(az.phase==acc::AzPhase::DONE) for(uint8_t a=0;a<acc::AXES;a++) z["zero_mv"][a]=az.res[a];
 JsonObject o=doc["opts"].to<JsonObject>(); o["boot_az"]=op.bootAz; o["saved_nvs"]=accOptsLoaded; o["save_fail"]=accOptsFail;
 String out; serializeJson(doc,out); return out;
}
void accSub(uint32_t id,bool on){ portENTER_CRITICAL(&accMux);
 for(uint8_t i=0;i<ACC_MAX_SUBS;i++) if(accSubs[i]==id) accSubs[i]=0;
 if(on) for(uint8_t i=0;i<ACC_MAX_SUBS;i++) if(!accSubs[i]){ accSubs[i]=id; break; }
 portEXIT_CRITICAL(&accMux); }
// Accel WS commands. Never call tune.* (no keep-alive feed, no enable) and never stopNow(). Returns false if not an accel message.
bool handleAccel(AsyncWebSocketClient* client,JsonDocument& doc){
 if(doc["accel"].is<bool>() && doc["accel"].as<bool>()){ client->text(accelJson()); return true; }
 if(doc["accel_stream"].is<bool>()){ accSub(client->id(),doc["accel_stream"].as<bool>()); return true; }
 if(doc["accel_zero"].is<bool>() && doc["accel_zero"].as<bool>()){
  bool cn[acc::AXES]; accConn(cn);
  if(!cn[0]&&!cn[1]&&!cn[2]){ wsError(client,"accel_zero: no axis connected"); return true; }
  portENTER_CRITICAL(&accMux); float m[acc::AXES]={accSnap.meanMv[0],accSnap.meanMv[1],accSnap.meanMv[2]}; acc::zeroAll(accCfg,m,cn); portEXIT_CRITICAL(&accMux);
  accSaveReq.store(true); client->text(accelJson()); return true;
 }
 if(doc["accel_autozero"].is<bool>()){ accAzCmd.store(doc["accel_autozero"].as<bool>()?1:2); client->text(accelJson()); return true; }
 if(doc["accel_az_boot"].is<bool>()){ bool v=doc["accel_az_boot"].as<bool>(); portENTER_CRITICAL(&accMux); accOpts.bootAz=v; portEXIT_CRITICAL(&accMux);
  accOptsSaveReq.store(true); client->text(accelJson()); return true; }
 if(!doc["accel_cfg"].isNull()){
  int32_t z[3], sens=0, div=0, inv=0; JsonArray za=doc["zero_mv"];
  bool ok=za.size()==3 && getInt(doc,"sens_mv_g",sens) && getInt(doc,"div_pm",div) && getInt(doc,"inv",inv);
  for(uint8_t a=0;ok&&a<3;a++){ if(!za[a].is<int32_t>()) ok=false; else z[a]=za[a].as<int32_t>(); }
  if(!ok){ wsError(client,"accel_cfg needs integer zero_mv[3], sens_mv_g, div_pm, inv"); return true; }
  acc::Err e=acc::validate(z[0],z[1],z[2],sens,div,inv);
  if(e!=acc::Err::OK){ wsError(client,acc::errName(e)); return true; }
  portENTER_CRITICAL(&accMux); for(uint8_t a=0;a<3;a++) accCfg.zero_mv[a]=int16_t(z[a]); accCfg.sens_mv_g=uint16_t(sens); accCfg.div_pm=uint16_t(div); accCfg.inv=uint8_t(inv); portEXIT_CRITICAL(&accMux);
  accSaveReq.store(true); client->text(accelJson()); return true;
 }
 return false;
}
void accSaveIfRequested(){
 if(accOptsSaveReq.exchange(false)){
  portENTER_CRITICAL(&accMux); acc::Opts o=accOpts; portEXIT_CRITICAL(&accMux);
  uint8_t b[acc::OPTS_LEN], back[acc::OPTS_LEN]={0}; acc::Opts rb; acc::encodeOpts(o,b);
  bool ok=nvsOpen && prefs.putBytes("acco",b,sizeof b)==sizeof b && acc::decodeOpts(back,prefs.getBytes("acco",back,sizeof back),rb) && rb==o;
  if(ok) accOptsLoaded=true; else accOptsFail++;
 }
 if(!accSaveReq.exchange(false)) return;
 portENTER_CRITICAL(&accMux); acc::Cfg c=accCfg; portEXIT_CRITICAL(&accMux);
 uint8_t b[acc::BLOB_LEN], back[acc::BLOB_LEN]={0}; acc::Cfg rb; acc::encode(c,b);
 bool ok=nvsOpen && prefs.putBytes("acc",b,sizeof b)==sizeof b && acc::decode(back,prefs.getBytes("acc",back,sizeof back),rb) && rb==c;
 if(ok) accLoaded=true; else accSaveFail++;
}
// loop: push accel_state to stream subscribers when the Auto-zero phase changes, and every 250 ms while it runs
void accAzService(uint32_t now){
 portENTER_CRITICAL(&accMux); uint32_t seq=azSnap.seq; bool run=azSnap.phase==acc::AzPhase::WAIT||azSnap.phase==acc::AzPhase::AVG;
 uint32_t subs[ACC_MAX_SUBS]; memcpy(subs,accSubs,sizeof subs); portEXIT_CRITICAL(&accMux);
 if(seq==lastAzSeq && !(run && uint32_t(now-lastAzPush)>=250)) return;
 lastAzSeq=seq; lastAzPush=now;
 bool any=false; for(uint8_t i=0;i<ACC_MAX_SUBS;i++) any|=subs[i]!=0; if(!any) return;
 String out=accelJson();
 for(uint8_t i=0;i<ACC_MAX_SUBS;i++) if(subs[i] && ws.availableForWrite(subs[i])) ws.text(subs[i],out.c_str());
}
// loop: every 40 ms, batch the queued 50 Hz samples to subscribed clients that have queue room (never blocks, drops if busy)
void accStreamService(uint32_t now){
 if(uint32_t(now-lastAccPush)<acc::STREAM_MS) return; lastAccPush=now;
 acc::Rec rs[16]; uint8_t n=0; uint32_t subs[ACC_MAX_SUBS]; acc::Cfg c; bool cn[acc::AXES];
 portENTER_CRITICAL(&accMux);
 uint32_t avail=accStreamQ.total-accStreamSeq; if(avail>accStreamQ.count) avail=accStreamQ.count; if(avail>16) avail=16;
 for(uint32_t i=0;i<avail;i++) rs[n++]=accStreamQ.at(uint16_t(accStreamQ.count-avail+i));
 accStreamSeq=accStreamQ.total; memcpy(subs,accSubs,sizeof subs); c=accCfg;
 for(uint8_t a=0;a<acc::AXES;a++) cn[a]=accSnap.conn[a]==acc::Conn::C_OK;
 portEXIT_CRITICAL(&accMux);
 if(!n) return;
 bool any=false; for(uint8_t i=0;i<ACC_MAX_SUBS;i++) any|=subs[i]!=0; if(!any) return;
 JsonDocument doc; doc["type"]="accel"; doc["c"]=(cn[0]?1:0)|(cn[1]?2:0)|(cn[2]?4:0);
 JsonArray t=doc["t"].to<JsonArray>(), mv=doc["mv"].to<JsonArray>(), g=doc["g"].to<JsonArray>();
 for(uint8_t i=0;i<n;i++){ t.add(rs[i].ms); JsonArray m=mv.add<JsonArray>(), gg=g.add<JsonArray>();
  for(uint8_t a=0;a<acc::AXES;a++){ m.add(rs[i].mv[a]); if(cn[a]) gg.add(roundf(acc::toG(rs[i].mv[a],a,c)*1000)/1000); else gg.add(nullptr); } }
 String out; serializeJson(doc,out);
 for(uint8_t i=0;i<ACC_MAX_SUBS;i++) if(subs[i] && ws.availableForWrite(subs[i])) ws.text(subs[i],out.c_str());
}
// GET /api/accel/log.csv: chunked, reads one record at a time under accMux by absolute sequence (overwritten rows skipped)
void sendAccLog(AsyncWebServerRequest* r){
 if(!accLog){ r->send(503,"application/json",R"J({"type":"error","error":"accel log unavailable (allocation failed)"})J"); return; }
 struct St { uint32_t seq, end; acc::Cfg c; bool hdr=false; char line[112]; size_t len=0, off=0; };
 auto st=std::make_shared<St>();
 portENTER_CRITICAL(&accMux); st->end=accLog->total; st->seq=accLog->total-accLog->count; st->c=accCfg; portEXIT_CRITICAL(&accMux);
 bool cn[acc::AXES]; accConn(cn);
 auto* resp=r->beginChunkedResponse("text/csv",[st,cn0=cn[0],cn1=cn[1],cn2=cn[2]](uint8_t* buf,size_t maxLen,size_t)->size_t{
  size_t w=0; const bool cn[acc::AXES]={cn0,cn1,cn2};
  while(w<maxLen){
   if(st->off>=st->len){
    st->off=0; st->len=0;
    if(!st->hdr){ st->hdr=true; st->len=strlcpy(st->line,acc::CSV_HEADER,sizeof st->line); }
    else {
     acc::Rec rec; bool have=false;
     while(!have && st->seq<st->end){
      portENTER_CRITICAL(&accMux); uint32_t oldest=accLog->total-accLog->count;
      if(st->seq>=oldest){ rec=accLog->r[st->seq%acc::LOG_LEN]; have=true; } portEXIT_CRITICAL(&accMux);
      st->seq++;
     }
     if(!have) break;
     int k=acc::csvRow(st->line,sizeof st->line,rec.ms,rec.mv,st->c,cn); st->len=k>0?size_t(k):0;
    }
   }
   size_t cp=st->len-st->off; if(cp>maxLen-w) cp=maxLen-w;
   memcpy(buf+w,st->line+st->off,cp); st->off+=cp; w+=cp;
  }
  return w;
 });
 resp->addHeader("Content-Disposition","attachment; filename=trackbot-accel-board-log.csv"); resp->addHeader("Cache-Control","no-store");
 r->send(resp);
}
// ---- v0.2.6 Wi-Fi: home STA first; fallback WPA2 AP "TrackBot" on SOFTAP_IP/24 (AP+STA, keeps retrying home) ----
// Safety: every mode change (AP start/stop, STA lost, STA up while AP on) and every AP client leaving calls stopNow()
// BEFORE the radio is reconfigured. Nothing in this path can enable a channel or the LED.
void onWifiEvent(arduino_event_id_t e, arduino_event_info_t){
 if(e==ARDUINO_EVENT_WIFI_STA_GOT_IP) staLinkUp.store(true);
 else if(e==ARDUINO_EVENT_WIFI_STA_DISCONNECTED || e==ARDUINO_EVENT_WIFI_STA_LOST_IP){ if(staLinkUp.exchange(false)) stopNow("wifi-sta-lost"); }
 else if(e==ARDUINO_EVENT_WIFI_AP_STADISCONNECTED) stopNow("wifi-ap-client-left");
}
void startMdnsOnce(){ if(!networkStarted){ networkStarted=MDNS.begin("trackedbot"); if(networkStarted) MDNS.addService("http","tcp",80); } }  // TRACKEDBOT_HOST on STA and AP
void wifiService(uint32_t now){
 if(uint32_t(now-lastWifiStep)<250) return; lastWifiStep=now;
 bool sta=(WiFi.status()==WL_CONNECTED);
 uint8_t cl=wifiM.apActive?WiFi.softAPgetStationNum():0;
 if(sta){
  wifiM.noteHomeChannel(WiFi.channel());
  if(wifiM.homeCh!=hchStored && nvsOpen){ prefs.putUChar("hch",wifiM.homeCh); hchStored=wifiM.homeCh; }   // only on change
 }
 bool wasUp=wifiM.staUp;
 wfb::Out o=wifiM.step(now,sta,cl,AP_ALLOWED,STA_CREDS);
 if(o.stop!=wfb::NONE) stopNow(wfb::stopName(o.stop));          // outputs off first, then touch the radio
 if(o.startAp){
  WiFi.mode(WIFI_AP_STA);
  bool ok=WiFi.softAPConfig(IPAddress(wfb::AP_IP[0],wfb::AP_IP[1],wfb::AP_IP[2],wfb::AP_IP[3]),
                            IPAddress(wfb::AP_IP[0],wfb::AP_IP[1],wfb::AP_IP[2],wfb::AP_IP[3]),
                            IPAddress(wfb::AP_MASK[0],wfb::AP_MASK[1],wfb::AP_MASK[2],wfb::AP_MASK[3]));
  ok = ok && WiFi.softAP(wfb::AP_SSID,AP_PASSWORD,wifiM.apCh,0,wfb::AP_MAX_CLIENTS,false,WIFI_AUTH_WPA2_PSK,WIFI_CIPHER_TYPE_CCMP);
  if(!ok){ wifiM.apStartFailed(now); stopNow(wfb::stopName(wfb::AP_START_FAIL)); WiFi.softAPdisconnect(true); }
  else { startMdnsOnce(); Serial.printf("FALLBACK AP up: SSID %s, http://SOFTAP_IP/ (ch %u)\n",wfb::AP_SSID,wifiM.apCh); }
 }
 if(o.stopAp){ WiFi.softAPdisconnect(true); Serial.println("Home Wi-Fi stable and no AP clients: fallback AP stopped"); }
 if(o.retrySta){ WiFi.begin(WIFI_SSID,WIFI_PASSWORD,o.retryChannel); }
 if(sta && !wasUp){ startMdnsOnce(); Serial.print("LAN control/status URL: http://"); Serial.println(WiFi.localIP()); }
 portENTER_CRITICAL(&stateMux);
 wifiSnap.mode=wifiM.mode(); wifiSnap.apActive=wifiM.apActive; wifiSnap.apClients=wifiM.clients; wifiSnap.apCh=wifiM.apCh; wifiSnap.homeCh=wifiM.homeCh;
 wifiSnap.apStarts=wifiM.apStarts; wifiSnap.apStops=wifiM.apStops; wifiSnap.staLosses=wifiM.staLosses; wifiSnap.retries=wifiM.retries;
 wifiSnap.deferred=wifiM.retriesDeferred; wifiSnap.apFails=wifiM.apFails;
 portEXIT_CRITICAL(&stateMux);
}
void setup(){
 // Preload output latch HIGH before enabling the GPIO output driver.
 gpio_set_level(GPIO_NUM_14,1); // Native latch preload works before Arduino pin ownership.
 pinMode(OE_PIN,OUTPUT); digitalWrite(OE_PIN,HIGH);
 // LED DIM line: latch OFF level, then enable driver — before Serial/I2C/NVS/Wi-Fi. Inert when pin = -1.
 if(LED_AVAILABLE){
  gpio_set_level((gpio_num_t)LED_PIN,tuner::ledOffLevel(LED_INVERT));
  pinMode(LED_PIN,OUTPUT); digitalWrite(LED_PIN,tuner::ledOffLevel(LED_INVERT));
 }
 Serial.begin(115200);
 Wire.begin(SDA_PIN,SCL_PIN); Wire.setClock(100000); Wire.setTimeOut(20);
 forceDisabled();
 loadNvs(); // config only; every channel stays disabled until enabled in-session
 if(nvsOpen){ hchStored=prefs.getUChar("hch",0); wifiM.noteHomeChannel(hchStored); }   // last home channel: AP starts there
 if(nvsOpen && prefs.isKey("acc")){ uint8_t b[acc::BLOB_LEN]={0}; acc::Cfg c; if(acc::decode(b,prefs.getBytes("acc",b,sizeof b),c)){ accCfg=c; accLoaded=true; } else nvsRejected++; }
 if(nvsOpen && prefs.isKey("acco")){ uint8_t b[acc::OPTS_LEN]={0}; acc::Opts o; if(acc::decodeOpts(b,prefs.getBytes("acco",b,sizeof b),o)){ accOpts=o; accOptsLoaded=true; } else nvsRejected++; }
 if(accOpts.bootAz) accAzCmd.store(3);            // v0.2.8: Auto zero on boot when still (waits <=30 s, else keeps saved zeros)
 accLog=new (std::nothrow) acc::Ring<acc::LOG_LEN>();
 xTaskCreatePinnedToCore(accelTaskFn,"accel",4096,nullptr,1,&accTask,0);   // core 0, lowest app priority
 WiFi.persistent(false); WiFi.onEvent(onWifiEvent); WiFi.mode(WIFI_STA);
 WiFi.setAutoReconnect(false);   // v0.2.6: reconnects are scheduled by wifiService so they can't keep the shared radio scanning
 WiFi.setSleep(false); // v0.2.3: no modem sleep, so inbound keep-alives are not held until DTIM wake-ups
 wifiM.begin(millis());
 if(STA_CREDS) WiFi.begin(WIFI_SSID,WIFI_PASSWORD);
 ws.onEvent(onWs); server.addHandler(&ws);
 server.on("/",HTTP_GET,[](AsyncWebServerRequest* r){r->send_P(200,"text/html",PAGE);});
 server.on("/api/status",HTTP_GET,sendStatus);
 server.on("/api/accel/log.csv",HTTP_GET,sendAccLog);
 server.on("/api/accel",HTTP_GET,[](AsyncWebServerRequest* r){ auto* resp=r->beginResponse(200,"application/json",accelJson()); resp->addHeader("Cache-Control","no-store"); r->send(resp); });
 server.on("/api/servos",HTTP_GET,[](AsyncWebServerRequest* r){
  auto* response=r->beginResponse(200,"application/json",servosJson());
  response->addHeader("Cache-Control","no-store"); r->send(response);
 });
 server.on("/api/stop",HTTP_GET|HTTP_POST,[](AsyncWebServerRequest* r){stopNow("http-stop");sendStatus(r);});
 server.on("/api/drive",HTTP_GET,[](AsyncWebServerRequest* r){
  bool tank=r->hasParam("l") && r->hasParam("r");
  bool arcade=r->hasParam("x") && r->hasParam("y");
  if(!tank && !arcade){r->send(400,"application/json",R"({"type":"error","error":"missing drive parameters"})");return;}
  r->send(503,"application/json",R"({"type":"error","error":"drive_unavailable: drive disarmed; hardware mapping absent"})");
 });
 server.on("/update",HTTP_ANY,[](AsyncWebServerRequest* r){r->send(403,"application/json",R"({"type":"error","error":"OTA disabled in this build"})");});
 server.onNotFound([](AsyncWebServerRequest* r){r->send(404,"application/json",R"({"type":"error","error":"not found"})");});
 server.begin();
 Serial.printf("SERVO TUNER %s: all outputs OFF at boot; OE bias NOT hardware-verified. Fallback AP %s after 18 s without home Wi-Fi. No OTA. NVS cfg loaded=%u rejected=%u. LED pin=%d invert=%d (%s)\n",FW_VERSION,AP_ALLOWED?"enabled":"DISABLED (no password)",nvsLoaded,nvsRejected,LED_PIN,int(LED_INVERT),LED_AVAILABLE?"configured":"inert");
}
void loop(){
 uint32_t now=millis();
 bool en[tuner::CHANNELS]; uint16_t us[tuner::CHANNELS]; tuner::Cfg cfgs[tuner::CHANNELS];
 portENTER_CRITICAL(&stateMux);
 uint32_t tnow=millis(); // sampled under the lock so no feed can be newer than the tick timestamp
 state.tick(tnow);
 bool timedOut=tune.tick(tnow);
 if(timedOut){ oeHigh(); state.stop("servo-failsafe-timeout"); outputsVerified=false; }
 for(uint8_t i=0;i<tuner::CHANNELS;i++){ en[i]=tune.enabled[i]; us[i]=tune.us[i]; cfgs[i]=tune.cfg[i]; }
 uint32_t sg=tune.stopGen; uint16_t saveMask=tune.saveMask; tune.saveMask=0;
 bool ledSave=tune.ledSaveReq; tune.ledSaveReq=false; uint8_t ledPct=tune.ledPct;
 bool any=tune.anyEnabled();
 portEXIT_CRITICAL(&stateMux);
 if(timedOut){ ledForceOff(); fullOffRequested.store(true); }
 bool forceReq=fullOffRequested.exchange(false);
 if(!any || forceReq){
  if(forceReq || pcaActive || uint32_t(now-lastCheck)>=500){forceDisabled();lastCheck=now;}
 } else {
  bool ok=true;
  if(!pcaActive){ ok=configurePca(); pcaActive=ok; }
  bool full=uint32_t(now-lastCheck)>=500;
  if(ok) ok=applyOutputs(en,us,full);
  if(full) lastCheck=now;
  if(!ok){ stopNow("pca-verify-fail"); }
  else { portENTER_CRITICAL(&stateMux); if(tune.stopGen==sg){ outputsVerified=true; verifiedStopGen=sg; } portEXIT_CRITICAL(&stateMux); }
 }
 // Sole OE-LOW site: requires enabled channel(s), PCA awake, readback verified for the current stop generation.
 portENTER_CRITICAL(&stateMux);
 bool allowOutputs=outputsVerified && pcaActive && verifiedStopGen==tune.stopGen && tune.anyEnabled();
 if(allowOutputs) oeLow(); else oeHigh();
 portEXIT_CRITICAL(&stateMux);
 if(allowOutputs && !oeWasLow){ oeLowSinceMs=now; oeLowCount++; }
 if(!allowOutputs && oeWasLow){ oeLowTotalMs+=uint32_t(now-oeLowSinceMs); }
 oeWasLow=allowOutputs;
 ledApply();
 saveQueued(saveMask,cfgs);
 if(ledSave) saveLed(ledPct);
 wifiService(now);
 accSaveIfRequested(); accAzService(now);
 accStreamService(now);
 // status every 500 ms; the larger servos object only on change (max 5/s) or every 2 s, to keep airtime/queue small
 if(uint32_t(now-lastPush)>=500){ws.textAll(statusJson());ws.cleanupClients();lastPush=now;}
 portENTER_CRITICAL(&stateMux); uint32_t cg=tune.changeGen; portEXIT_CRITICAL(&stateMux);
 if((cg!=servosPushedGen && uint32_t(now-lastServosPush)>=200) || uint32_t(now-lastServosPush)>=2000){ws.textAll(servosJson());servosPushedGen=cg;lastServosPush=now;}
 delay(2);
}
