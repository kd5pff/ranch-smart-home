#include <ESP8266WiFi.h>
#include <ESP8266WebServer.h>
#include <ESP8266HTTPUpdateServer.h>
#include <ESP8266mDNS.h>
#include <DNSServer.h>
#include <ArduinoOTA.h>
#include <Wire.h>
#include <Adafruit_Sensor.h>
#include <Adafruit_BME280.h>
#include "ota_secret.h"
#include "web_ui.h"

const IPAddress apIP(192,0,2,1);   // EXAMPLE soft-AP address (any private /24 works)
DNSServer dns;
ESP8266WebServer server(80);
ESP8266HTTPUpdateServer updater;
Adafruit_BME280 bme;
bool sensorOk=false;

#define H_N 288
#define L_N 120
// temp F*10, hum*10, pressure (hPa-800)*10
struct S{int16_t t,h,p;};
S hist[H_N]; uint16_t hHead=0,hCount=0;
S live[L_N]; uint16_t lHead=0,lCount=0;
float curT=NAN,curH=NAN,curP=NAN,curD=NAN;
float minT=1e9,maxT=-1e9,minH=1e9,maxH=-1e9,minP=1e9,maxP=-1e9;
uint32_t lastRead=0,lastHist=0,lastRetry=0;
const uint32_t READ_MS=10000, HIST_MS=300000;

void initSensor(){
  sensorOk=bme.begin(0x77,&Wire);
  if(!sensorOk) sensorOk=bme.begin(0x76,&Wire);
}
float dewF(float tF,float rh){
  float tc=(tF-32)/1.8f; float a=17.62f,b=243.12f;
  float g=log(rh/100.0f)+a*tc/(b+tc); float d=b*g/(a-g); return d*1.8f+32;
}
S pack(){S s; s.t=(int16_t)lroundf(curT*10); s.h=(int16_t)lroundf(curH*10); s.p=(int16_t)lroundf((curP-800)*10); return s;}
void push(S*buf,uint16_t n,uint16_t&head,uint16_t&cnt,S s){buf[head]=s;head=(head+1)%n;if(cnt<n)cnt++;}
S liveAgo(uint16_t k){return live[(lHead+L_N-1-k)%L_N];}
S histAgo(uint16_t k){return hist[(hHead+H_N-1-k)%H_N];}

void readSensor(){
  if(!sensorOk){ if(millis()-lastRetry>30000){lastRetry=millis();initSensor();} if(!sensorOk){curT=curH=curP=curD=NAN;return;} }
  float t=bme.readTemperature(), h=bme.readHumidity(), p=bme.readPressure()/100.0f;
  if(isnan(t)||isnan(h)||isnan(p)||p<300){sensorOk=false;curT=curH=curP=curD=NAN;return;}
  curT=t*1.8f+32; curH=h; curP=p; curD=dewF(curT,curH);
  minT=min(minT,curT);maxT=max(maxT,curT);minH=min(minH,curH);maxH=max(maxH,curH);minP=min(minP,curP);maxP=max(maxP,curP);
  push(live,L_N,lHead,lCount,pack());
}
// trend over ~30 min: use hist 6 samples back if available else oldest live
int trend(int which,float thr){
  if(!sensorOk) return 0;
  S now=pack(), old; bool have=false;
  if(hCount>=6){old=histAgo(5);have=true;} else if(lCount>=30){old=liveAgo(lCount-1);have=true;}
  if(!have) return 0;
  float d = which==0?(now.t-old.t)/10.0f: which==1?(now.h-old.h)/10.0f:(now.p-old.p)/10.0f;
  return d>thr?1:(d<-thr?-1:0);
}
String f(float v,int dp){ if(isnan(v)||fabs(v)>1e8) return "null"; return String(v,dp); }

void sendCurrent(){
  float hmT=1e9,hxT=-1e9,hmH=1e9,hxH=-1e9,hmP=1e9,hxP=-1e9;
  for(uint16_t i=0;i<hCount;i++){S s=histAgo(i);float t=s.t/10.0f,h=s.h/10.0f,p=s.p/10.0f+800;
    hmT=min(hmT,t);hxT=max(hxT,t);hmH=min(hmH,h);hxH=max(hxH,h);hmP=min(hmP,p);hxP=max(hxP,p);}
  String j; j.reserve(600);
  j="{\"ok\":";j+=sensorOk?"true":"false";
  j+=",\"uptime\":";j+=millis()/1000;
  j+=",\"t\":"+f(curT,1)+",\"h\":"+f(curH,1)+",\"p\":"+f(curP,1)+",\"inhg\":"+f(isnan(curP)?NAN:curP*0.02953f,2)+",\"d\":"+f(curD,1);
  j+=",\"tr\":["+String(trend(0,0.5f))+","+String(trend(1,1.5f))+","+String(trend(2,0.5f))+"]";
  j+=",\"boot\":{\"t\":["+f(minT,1)+","+f(maxT,1)+"],\"h\":["+f(minH,1)+","+f(maxH,1)+"],\"p\":["+f(minP,1)+","+f(maxP,1)+"]}";
  j+=",\"day\":{\"t\":["+f(hmT,1)+","+f(hxT,1)+"],\"h\":["+f(hmH,1)+","+f(hxH,1)+"],\"p\":["+f(hmP,1)+","+f(hxP,1)+"]}}";
  server.sendHeader("Cache-Control","no-store");
  server.send(200,"application/json",j);
}
void sendBuf(const char*name,S*buf,uint16_t n,uint16_t head,uint16_t cnt,bool first){
  String c; c.reserve(1200);
  c=first?"":","; c+="\""; c+=name; c+="\":[";
  for(uint16_t k=0;k<cnt;k++){ S s=buf[(head+n-cnt+k)%n]; // oldest first
    if(k)c+=","; c+="["+String(s.t)+","+String(s.h)+","+String(s.p)+"]";
    if(c.length()>1000){server.sendContent(c);c="";}
  }
  c+="]"; server.sendContent(c);
}
void sendHistory(){
  server.sendHeader("Cache-Control","no-store");
  server.setContentLength(CONTENT_LENGTH_UNKNOWN);
  server.send(200,"application/json","");
  server.sendContent("{\"liveStep\":10,\"histStep\":300,\"scale\":\"t=F*10,h=%*10,p=(hPa-800)*10\",\"sinceHist\":"+String((millis()-lastHist)/1000));
  server.sendContent(",\"sinceLive\":"+String((millis()-lastRead)/1000));
  sendBuf("live",live,L_N,lHead,lCount,false);
  sendBuf("hist",hist,H_N,hHead,hCount,false);
  server.sendContent("}"); server.sendContent("");
}
void redirectHome(){ server.sendHeader("Location","http://"+apIP.toString()+"/",true); server.send(302,"text/plain",""); }
void handleNotFound(){
  String host=server.hostHeader();
  if(host!=apIP.toString() && host!=(String("camp-weather")+".local")){redirectHome();return;}
  server.send(404,"text/plain","Not found");
}

void setup(){
  Serial.begin(115200);
  Wire.begin(4,5);
  initSensor();
  WiFi.mode(WIFI_AP);
  WiFi.hostname("camp-weather");
  WiFi.softAPConfig(apIP,apIP,IPAddress(255,255,255,0));
  WiFi.softAP("CampWeather");
  dns.setErrorReplyCode(DNSReplyCode::NoError);
  dns.start(53,"*",apIP);
  MDNS.begin("camp-weather");
  ArduinoOTA.setHostname("camp-weather");
  ArduinoOTA.setPassword(OTA_PASS);
  ArduinoOTA.begin();
  updater.setup(&server,"/update",OTA_USER,OTA_PASS);
  server.on("/",[](){server.send_P(200,"text/html",WEB_UI);});
  server.on("/api/current",sendCurrent);
  server.on("/api/history",sendHistory);
  const char* caps[]={"/generate_204","/gen_204","/hotspot-detect.html","/connecttest.txt","/ncsi.txt","/fwlink","/redirect","/success.txt","/canonical.html"};
  for(auto c:caps) server.on(c,redirectHome);
  server.onNotFound(handleNotFound);
  server.begin();
  readSensor(); lastRead=millis();
  if(sensorOk){push(hist,H_N,hHead,hCount,pack());} lastHist=millis();
  Serial.printf("CampWeather up, sensor %s\n",sensorOk?"OK":"MISSING");
}
void loop(){
  dns.processNextRequest();
  server.handleClient();
  ArduinoOTA.handle();
  MDNS.update();
  uint32_t now=millis();
  if(now-lastRead>=READ_MS){lastRead=now;readSensor();}
  if(now-lastHist>=HIST_MS){lastHist=now; if(sensorOk) push(hist,H_N,hHead,hCount,pack());}
}
