// Standalone logic-only FireBeetle N4 build. NO reachable arm/PWM path.
#include <Arduino.h>
#include <driver/gpio.h>
#include <WiFi.h>
#include <ESPmDNS.h>
#include <Wire.h>
#include <AsyncTCP.h>
#include <ESPAsyncWebServer.h>
#include <ArduinoJson.h>
#include <atomic>
#include "wifi_secret.h"
#include "safety_policy.h"
#include "page.h"
constexpr uint8_t SDA_PIN=1, SCL_PIN=2, OE_PIN=14, PCA_ADDR=0x40;
AsyncWebServer server(80);
AsyncWebSocket ws("/ws");
std::atomic<bool> fullOffRequested{true};
portMUX_TYPE stateMux=portMUX_INITIALIZER_UNLOCKED;
safety::State state;
bool pcaPresent=false, pcaVerified=false;
uint32_t lastCheck=0, lastPush=0;
bool networkStarted=false;

// All hardware output writes are confined to this loop-owned disable-only routine.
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
void forceDisabled(){
 digitalWrite(OE_PIN,HIGH); // Never driven LOW anywhere in this build.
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
  good=readReg(0x00,value) && good; good=(value==0x10) && good;
  good=readReg(0x01,value) && good; good=(value==0x04) && good;
  for(uint8_t ch=0;ch<16;ch++){
   bool readOK=readReg(0x09+4*ch,value);
   good=readOK && ((value&0x10)!=0) && good;
  }
 }
 portENTER_CRITICAL(&stateMux);
 pcaPresent=present; pcaVerified=good;
 portEXIT_CRITICAL(&stateMux);
}
void stopNow(const char* source){
 // GPIO assertion is immediate; I2C full-off is queued to loop to avoid bus races.
 digitalWrite(OE_PIN,HIGH);
 portENTER_CRITICAL(&stateMux); state.stop(source); portEXIT_CRITICAL(&stateMux);
 fullOffRequested.store(true);
}
String statusJson(){
 JsonDocument doc;
 uint32_t now=millis();
 portENTER_CRITICAL(&stateMux);
 safety::State snapshot=state;
 bool present=pcaPresent, verified=pcaVerified;
 portEXIT_CRITICAL(&stateMux);
 doc["type"]="status"; doc["fw"]="0.1.0-firebeetle-logic-only";
 doc["l"]=0; doc["r"]=0; doc["l_us"]=0; doc["r_us"]=0;
 doc["failsafe"]=snapshot.failsafe; doc["last_cmd_age_ms"]=snapshot.age(now);
 doc["failsafe_ms"]=safety::FAILSAFE_MS; doc["source"]=snapshot.source;
 doc["cmd_count"]=snapshot.acceptedCommands; doc["uptime_ms"]=now;
 doc["camera"]=false; doc["stream_url"]=""; doc["ap_ip"]=""; doc["ap_clients"]=0;
 doc["sta_ip"]=WiFi.status()==WL_CONNECTED?WiFi.localIP().toString():String("");
 doc["sta_rssi"]=WiFi.status()==WL_CONNECTED?WiFi.RSSI():0;
 doc["heap"]=ESP.getFreeHeap(); doc["psram"]=ESP.getPsramSize();
 doc["armed"]=false; doc["can_arm"]=false; doc["drive_available"]=false;
 doc["output_mode"]="disabled-no-pulses"; doc["oe_commanded_high"]=true;
 doc["oe_gpio_readback_high"]=(digitalRead(OE_PIN)==HIGH);
 doc["hardware_oe_bias_verified"]=false;
 doc["pca_address"]="0x40"; doc["pca_present"]=present;
 doc["pca_full_off_verified"]=verified;
 doc["i2c_sda"]=SDA_PIN; doc["i2c_scl"]=SCL_PIN; doc["oe_gpio"]=OE_PIN;
 doc["full_off_pending"]=fullOffRequested.load();
 doc["network_mode"]="STA-only"; doc["credentials_configured"]=(strlen(WIFI_SSID)>0);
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
void onWs(AsyncWebSocket*, AsyncWebSocketClient* client,AwsEventType type,void* arg,uint8_t* data,size_t len){
 if(type==WS_EVT_CONNECT){client->text(statusJson());return;}
 if(type==WS_EVT_DISCONNECT){stopNow("ws-disconnect");return;}
 if(type!=WS_EVT_DATA) return;
 auto* info=static_cast<AwsFrameInfo*>(arg);
 if(!info->final || info->index || info->len!=len || info->opcode!=WS_TEXT || len>512){
  wsError(client,"complete text JSON frame required (max 512 bytes)");return;
 }
 JsonDocument doc;
 if(deserializeJson(doc,data,len) || !doc.is<JsonObject>()){wsError(client,"invalid JSON object");return;}
 if(doc["stop"].is<bool>() && doc["stop"].as<bool>()){stopNow("ws-stop");client->text(statusJson());return;}
 if(!doc["l"].isNull() || !doc["r"].isNull() || !doc["x"].isNull() || !doc["y"].isNull()){
  wsError(client,"drive_unavailable: permanently disarmed; hardware mapping absent");return;
 }
 if((doc["status"].is<bool>() && doc["status"].as<bool>()) || !doc["ping"].isNull()){
  client->text(statusJson());return; // No watchdog update.
 }
 wsError(client,"unsupported command; no arm/servo commands available");
}
void setup(){
 // Preload output latch HIGH before enabling the GPIO output driver.
 gpio_set_level(GPIO_NUM_14,1); // Native latch preload works before Arduino pin ownership.
 pinMode(OE_PIN,OUTPUT); digitalWrite(OE_PIN,HIGH);
 Serial.begin(115200);
 Wire.begin(SDA_PIN,SCL_PIN); Wire.setClock(100000); Wire.setTimeOut(20);
 forceDisabled();
 WiFi.persistent(false); WiFi.mode(WIFI_STA); WiFi.setAutoReconnect(true);
 if(strlen(WIFI_SSID)>0) WiFi.begin(WIFI_SSID,WIFI_PASSWORD);
 ws.onEvent(onWs); server.addHandler(&ws);
 server.on("/",HTTP_GET,[](AsyncWebServerRequest* r){r->send_P(200,"text/html",PAGE);});
 server.on("/api/status",HTTP_GET,sendStatus);
 server.on("/api/stop",HTTP_GET|HTTP_POST,[](AsyncWebServerRequest* r){stopNow("http-stop");sendStatus(r);});
 server.on("/api/drive",HTTP_GET,[](AsyncWebServerRequest* r){
  bool tank=r->hasParam("l") && r->hasParam("r");
  bool arcade=r->hasParam("x") && r->hasParam("y");
  if(!tank && !arcade){r->send(400,"application/json",R"({"type":"error","error":"missing drive parameters"})");return;}
  r->send(503,"application/json",R"({"type":"error","error":"drive_unavailable: permanently disarmed; hardware mapping absent"})");
 });
 server.on("/update",HTTP_ANY,[](AsyncWebServerRequest* r){r->send(403,"application/json",R"({"type":"error","error":"OTA disabled in logic-only build"})");});
 server.onNotFound([](AsyncWebServerRequest* r){r->send(404,"application/json",R"({"type":"error","error":"not found"})");});
 server.begin();
 Serial.println("LOGIC ONLY: permanently disarmed; OE bias NOT hardware-verified. No AP. No OTA.");
}
void loop(){
 uint32_t now=millis();
 portENTER_CRITICAL(&stateMux); state.tick(now); portEXIT_CRITICAL(&stateMux);
 digitalWrite(OE_PIN,HIGH);
 if(fullOffRequested.exchange(false) || uint32_t(now-lastCheck)>=500){forceDisabled();lastCheck=now;}
 if(WiFi.status()==WL_CONNECTED && !networkStarted){
  networkStarted=MDNS.begin("trackedbot");
  Serial.print("LAN control/status URL: http://");Serial.println(WiFi.localIP());
 }
 if(uint32_t(now-lastPush)>=500){ws.textAll(statusJson());ws.cleanupClients();lastPush=now;}
 delay(2);
}
