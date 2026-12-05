// Ranch temp sensor: ESP8266 (Wemos D1 mini) -> MQTT retained JSON, ArduinoOTA.
#include <ESP8266WiFi.h>
#include <ESP8266mDNS.h>
#include <ArduinoOTA.h>
#include <PubSubClient.h>
#include "config.h"
#include <EEPROM.h>
#include "secrets.h"
#if HAS_OLED
  #include <Wire.h>
  #include <ESP8266HTTPClient.h>
  #include <ArduinoJson.h>
  #include <Adafruit_GFX.h>
  #include <Adafruit_SSD1306.h>
  #include <time.h>
  Adafruit_SSD1306 display(128, 64, &Wire, -1);
#endif
#if WEB_OTA
  #include <ESP8266WebServer.h>
  #include <ESP8266HTTPUpdateServer.h>
  #include "ota_secret.h"   // OTA_USER / OTA_PASS for the /update page (gitignored, lives on the PC only)
  ESP8266WebServer web(80);
  ESP8266HTTPUpdateServer httpUpdater;
#endif
#if SENSOR_TYPE == TYPE_DS18B20
  #include <OneWire.h>
  #include <DallasTemperature.h>
  OneWire oneWire(ONEWIRE_PIN);
  DallasTemperature ds(&oneWire);
#else
  #include <Wire.h>
  #include <Adafruit_Sensor.h>
  #include <Adafruit_BME280.h>
  Adafruit_BME280 bme;
  bool bmeOk = false;
#endif

#if LED_ENABLED
  #include <Adafruit_NeoPixel.h>
  Adafruit_NeoPixel led(LED_COUNT, LED_PIN, NEO_GRB + NEO_KHZ800);
#endif
enum AlertLevel { AL_CLEAR, AL_WATCH, AL_WARNING };
volatile AlertLevel alertLevel = AL_CLEAR;   // real level from the Pi
AlertLevel testLevel = AL_CLEAR;
unsigned long testUntil = 0;                 // 0 = no test override active
AlertLevel parseLevel(const String& v) {
  return v.startsWith("warn") ? AL_WARNING : v.startsWith("watch") ? AL_WATCH : AL_CLEAR;
}
AlertLevel effectiveLevel() {
  if (testUntil && (long)(millis() - testUntil) >= 0) { testUntil = 0; Serial.println("LED test ended"); }
  return testUntil ? testLevel : alertLevel;
}

// ---- temperature calibration: offset_f kept in EEPROM, set via retained MQTT ranch/sensors/<name>/cal/set
#define TOPIC_CAL_SET   "ranch/sensors/" SENSOR_NAME "/cal/set"
#define CAL_MAGIC       0xCA1B0001UL
float calOffsetF = TEMP_OFFSET_F;
void calLoad() {
  EEPROM.begin(16);
  uint32_t m; float v; EEPROM.get(0, m); EEPROM.get(4, v);
  if (m == CAL_MAGIC && !isnan(v) && fabsf(v) <= 30.0f) calOffsetF = v;
  Serial.printf("CAL offset_f=%.2f (%s)\n", calOffsetF, m == CAL_MAGIC ? "eeprom" : "default");
}
void calSave(float v) {
  uint32_t m; float old; EEPROM.get(0, m); EEPROM.get(4, old);
  if (m == CAL_MAGIC && old == v) return;           // avoid flash wear on retained replays
  EEPROM.put(0, (uint32_t)CAL_MAGIC); EEPROM.put(4, v); EEPROM.commit();
}

WiFiClient net;
PubSubClient mqtt(net);
unsigned long lastPub = 0, lastMqttTry = 0;

void wifiBegin() {
  WiFi.mode(WIFI_STA);
  WiFi.hostname(HOSTNAME);
  WiFi.persistent(false);
  WiFi.setAutoReconnect(true);
  Serial.printf("WiFi: connecting to \"%s\"\n", WIFI_SSID);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
}

void onMqtt(char* topic, byte* payload, unsigned int len) {
  String v; for (unsigned i = 0; i < len && i < 32; i++) v += (char)tolower(payload[i]);
  v.trim();
  if (strcmp(topic, TOPIC_CAL_SET) == 0) {
    char* end; float f = strtof(v.c_str(), &end);
    if (end != v.c_str() && !isnan(f) && fabsf(f) <= 30.0f) {
      calOffsetF = roundf(f * 100) / 100; calSave(calOffsetF);
      Serial.printf("CAL set offset_f=%.2f\n", calOffsetF);
      lastPub = 0;                                    // publish a corrected reading right away
    } else Serial.printf("CAL rejected '%s'\n", v.c_str());
    return;
  }
  if (strcmp(topic, TOPIC_ALERT) == 0) {
    alertLevel = parseLevel(v);
    Serial.printf("ALERT level=%s\n", v.c_str());
  } else if (strcmp(topic, TOPIC_ALERT_TEST) == 0) {
    int sp = v.indexOf(' ');
    String lv = sp > 0 ? v.substring(0, sp) : v;
    long secs = sp > 0 ? v.substring(sp + 1).toInt() : 60;
    if (secs <= 0 || secs > 3600) secs = 60;
    testLevel = parseLevel(lv);                       // "off"/"clear" -> dark for the test window
    testUntil = millis() + secs * 1000UL;
    if (!testUntil) testUntil = 1;
    Serial.printf("LED test %s for %lds\n", lv.c_str(), secs);
  }
}

// non-blocking LED animation, called every loop
void ledTick() {
#if LED_ENABLED
  static unsigned long last = 0;
  static uint32_t lastColor = 0xFFFFFFFF;
  unsigned long now = millis();
  if (now - last < 20) return;              // ~50 fps
  last = now;
  uint32_t c = 0;
  AlertLevel lvl = effectiveLevel();
  bool wifiDown = WiFi.status() != WL_CONNECTED;
  if (lvl == AL_WARNING) {                                       // last-known warning keeps priority even offline
    c = ((now / 125) % 2) ? led.Color(255, 0, 0) : 0;          // 4 Hz on/off red
  } else if (wifiDown) {
    c = (now % 1000) < 120 ? led.Color(0, 0, 255) : 0;          // Wi-Fi down: short blue blink ~1 Hz
  } else if (lvl == AL_WATCH) {
    float ph = (now % 2000) / 2000.0f;                          // 2 s fade in/out
    float k = ph < 0.5f ? ph * 2 : (1 - ph) * 2;
    k = k * k;                                                  // perceptual-ish
    c = led.Color((uint8_t)(255 * k), (uint8_t)(170 * k), 0);
  }
  if (c != lastColor) {
    lastColor = c;
    for (int i = 0; i < LED_COUNT; i++) led.setPixelColor(i, c);
    led.show();
  }
#endif
}

float localTempF = NAN;   // last own-sensor reading (calibrated), shown on the OLED
float localRh = NAN;
#if SENSOR_TYPE == TYPE_BME280
inline void busSensor() { Wire.begin(I2C_SDA, I2C_SCL); }
inline void busOled()   {
#if HAS_OLED
  Wire.begin(OLED_SDA, OLED_SCL);
#endif
}
#endif
#if HAS_OLED
struct Wx { bool ok = false; float tempf, wind, gust, rh, inhg; int dir; char err[20] = "waiting..."; } wx;
unsigned long lastWx = 0;

const char* compass(int deg) {
  static const char* dirs[] = {"N","NE","E","SE","S","SW","W","NW"};
  return dirs[((deg % 360 + 360 + 22) % 360) / 45];
}

void oledMsg(const char* a, const char* b) {
  display.clearDisplay(); display.setTextSize(1);
  display.setCursor(0, 20); display.println(a);
  display.setCursor(0, 34); display.println(b);
  display.display();
}

// Layout B: title/clock (alert tag replaces title), big "Ext" outdoor temp, wind/RH/pressure, big "Int" own sensor temp + RH
void oledDraw() {
  char buf[32];
  struct tm t; time_t now = time(nullptr); localtime_r(&now, &t);
  display.clearDisplay(); display.setTextSize(1);
  AlertLevel lvl = effectiveLevel();
  const char* tag = lvl == AL_WARNING ? "WARNING" : lvl == AL_WATCH ? "WATCH" : "";
  if (*tag) {
    int w = 6 * strlen(tag) + 4;
    bool hollow = lvl == AL_WARNING && (millis() / 500) % 2;   // WARNING blinks 1 Hz
    if (hollow) display.drawRect(0, 0, w, 10, SSD1306_WHITE); else display.fillRect(0, 0, w, 10, SSD1306_WHITE);
    display.setTextColor(hollow ? SSD1306_WHITE : SSD1306_BLACK);
    display.setCursor(2, 1); display.print(tag); display.setTextColor(SSD1306_WHITE);
  } else {
    display.setCursor(0, 1); display.print(mqtt.connected() ? "Ranch" : "Ranch noMQTT");
  }
  if (now > 100000) {
    snprintf(buf, sizeof buf, "%02d:%02d", t.tm_hour, t.tm_min);
    display.setCursor(128 - 6 * strlen(buf), 1); display.print(buf);
  }
  display.setTextSize(2);
  display.setCursor(0, 16);
  if (wx.ok) snprintf(buf, sizeof buf, "Ext %.1fF", wx.tempf); else snprintf(buf, sizeof buf, "Ext --.-F");
  display.print(buf);
  display.setTextSize(1);
  display.setCursor(0, 32);
  if (wx.ok) snprintf(buf, sizeof buf, "%s %.0f/%.0f %.0f%% %.2f", compass(wx.dir), wx.wind, wx.gust, wx.rh, wx.inhg);
  else snprintf(buf, sizeof buf, "wx: %s", wx.err);
  display.print(buf);
  display.drawFastHLine(0, 43, 128, SSD1306_WHITE);
  display.setTextSize(2);
  display.setTextSize(1); display.setCursor(0, 51); display.print("Int");
  display.setTextSize(2); display.setCursor(20, 47);
  if (isnan(localTempF)) snprintf(buf, sizeof buf, "--.-F");
  else if (isnan(localRh)) snprintf(buf, sizeof buf, "%.1fF", localTempF);
  else snprintf(buf, sizeof buf, "%.1fF %.0f%%", localTempF, localRh);
  display.print(buf);
  display.setTextSize(1);
  display.display();
}

void fetchWeather() {
  if (WiFi.status() != WL_CONNECTED) { wx.ok = false; strcpy(wx.err, "no Wi-Fi"); return; }
  WiFiClient client; HTTPClient http;
  http.setTimeout(8000);
  if (!http.begin(client, WX_URL)) { wx.ok = false; strcpy(wx.err, "bad URL"); return; }
  int code = http.GET();
  Serial.printf("WX HTTP %d\n", code);
  if (code != 200) { wx.ok = false; snprintf(wx.err, sizeof wx.err, "HTTP %d", code); http.end(); return; }
  JsonDocument doc;
  DeserializationError err = deserializeJson(doc, http.getStream());
  http.end();
  if (err) { wx.ok = false; strcpy(wx.err, "bad JSON"); return; }
  wx.tempf = doc["tempf"] | 0.0; wx.wind = doc["windspeedmph"] | 0.0; wx.gust = doc["windgustmph"] | 0.0;
  wx.dir = doc["winddir"] | 0; wx.rh = doc["humidity"] | 0.0; wx.inhg = (doc["pressure_pa"] | 0.0) / 3386.39;
  wx.ok = true;
  Serial.printf("WX T=%.1f W=%.1f G=%.1f D=%d RH=%.0f P=%.2f\n", wx.tempf, wx.wind, wx.gust, wx.dir, wx.rh, wx.inhg);
}

void oledTick() {
  static unsigned long lastDraw = 0;
  if (WiFi.status() == WL_CONNECTED && (lastWx == 0 || millis() - lastWx >= WX_REFRESH_MS)) { lastWx = millis(); fetchWeather(); }
  if (millis() - lastDraw >= 250) { lastDraw = millis(); oledDraw(); }   // 4 Hz: clock + blinking WARNING tag
}
#endif

void mqttEnsure() {
  if (mqtt.connected() || WiFi.status() != WL_CONNECTED) return;
  if (millis() - lastMqttTry < 5000 && lastMqttTry) return;
  lastMqttTry = millis();
  String cid = String(HOSTNAME) + "-" + String(ESP.getChipId(), HEX);
  bool ok = strlen(MQTT_USER)
    ? mqtt.connect(cid.c_str(), MQTT_USER, MQTT_PASS, TOPIC_AVAIL, 1, true, "offline")
    : mqtt.connect(cid.c_str(), TOPIC_AVAIL, 1, true, "offline");
  if (ok) { mqtt.publish(TOPIC_AVAIL, "online", true);
    mqtt.subscribe(TOPIC_CAL_SET);
#if LED_ENABLED
    mqtt.subscribe(TOPIC_ALERT);
    mqtt.subscribe(TOPIC_ALERT_TEST);
#endif
    lastPub = 0; Serial.println("MQTT connected"); }
  else Serial.printf("MQTT fail rc=%d\n", mqtt.state());
}

char lastJson[360] = "";
float localHpa = NAN;
unsigned long lastReadMs = 0;

void publishReading() {
  float tc = NAN, hum = NAN, pa = NAN;
#if SENSOR_TYPE == TYPE_DS18B20
  ds.requestTemperatures();
  tc = ds.getTempCByIndex(0);
  if (tc == DEVICE_DISCONNECTED_C || tc == 85.0f) tc = NAN;
#else
  busSensor();
  if (!bmeOk && (bmeOk = bme.begin(BME280_ADDR) || bme.begin(0x77))) Serial.println("BME280: found on retry");
  if (bmeOk) {
    tc = bme.readTemperature(); hum = bme.readHumidity(); pa = bme.readPressure();
    if (hum < 0 || hum > 100) hum = NAN;
    if (pa < 30000.0f || pa > 110000.0f) pa = NAN;
  }
  busOled();
  localRh = hum;
#endif
  localHpa = isnan(pa) ? NAN : pa / 100.0f;
  char buf[360];
  if (isnan(tc)) {
    localTempF = NAN;
    snprintf(buf, sizeof buf, "{\"sensor\":\"%s\",\"error\":\"sensor_read_failed\",\"fw\":\"%s\",\"rssi\":%d,\"uptime\":%lu}",
             SENSOR_NAME, FW_VERSION, WiFi.RSSI(), millis() / 1000);
  } else {
    float raw = tc * 9.0f / 5.0f + 32.0f;
    float tf = raw + calOffsetF;
    localTempF = tf;
    tc = (tf - 32.0f) * 5.0f / 9.0f;
    char h[24] = "", p[64] = "";
    if (!isnan(hum)) snprintf(h, sizeof h, ",\"humidity\":%.1f", hum);
    if (!isnan(pa)) snprintf(p, sizeof p, ",\"pressure_hpa\":%.2f,\"pressure_inhg\":%.3f", pa / 100.0f, pa / 3386.389f);
    snprintf(buf, sizeof buf, "{\"sensor\":\"%s\",\"temp_f\":%.1f,\"temp_c\":%.2f%s%s,\"raw_f\":%.2f,\"offset_f\":%.2f,\"fw\":\"%s\",\"rssi\":%d,\"uptime\":%lu}",
             SENSOR_NAME, tf, tc, h, p, raw, calOffsetF, FW_VERSION, WiFi.RSSI(), millis() / 1000);
  }
  strlcpy(lastJson, buf, sizeof lastJson);
  lastReadMs = millis();
  bool ok = mqtt.connected() && mqtt.publish(TOPIC_STATE, buf, true);
  Serial.printf("%s %s\n", ok ? "PUB ok" : "PUB skipped (mqtt down)", buf);
}

#if WEB_OTA
static const char PAGE[] PROGMEM = R"HTML(<!doctype html>
<html><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>Ranch sensor</title>
<style>
:root{--bg:#000;--card:#0b0f14;--line:rgba(140,170,210,.25);--txt:#e8eef5;--mut:#9ab;--ok:#6f6;--bad:#f66}
*{box-sizing:border-box}
body{background:var(--bg);color:var(--txt);font-family:"Segoe UI",system-ui,Arial,sans-serif;margin:0;padding:4vh 5vw}
h1{font-weight:200;letter-spacing:.3em;font-size:1.3rem;text-transform:uppercase;margin:0}
.sub{color:var(--mut);letter-spacing:.2em;font-size:.72rem;text-transform:uppercase;margin:.4rem 0 1.2rem}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;max-width:44rem}
.card{background:var(--card);border:1px solid var(--line);padding:1rem}
.label{color:var(--mut);font-size:.72rem;text-transform:uppercase;letter-spacing:.12em}
.value{font-size:2.1rem;font-weight:200;margin-top:.3rem}
.unit{font-size:.9rem;color:var(--mut);margin-left:.3rem}
.meta{margin-top:1.2rem;color:var(--mut);font-size:.8rem;line-height:1.7}
.ok{color:var(--ok)}.bad{color:var(--bad)}a{color:#8bf}
</style></head><body>
<h1 id=h>Ranch sensor</h1><div class=sub id=s>Loading...</div>
<div class=grid>
<div class=card><div class=label>Temperature</div><div class=value><span id=t>--</span><span class=unit>&deg;F</span></div></div>
<div class=card><div class=label>Humidity</div><div class=value><span id=hu>--</span><span class=unit>%</span></div></div>
<div class=card><div class=label>Pressure</div><div class=value><span id=pi>--</span><span class=unit>inHg</span></div><div class=label style="margin-top:.5rem"><span id=ph>--</span> hPa</div></div>
</div>
<div class=meta id=m></div>
<div class=meta><a href="/json">/json</a> &middot; <a href="/update">/update</a></div>
<script>
const f=(v,d)=>(v==null?'--':Number(v).toFixed(d));
async function tick(){
 try{const r=await fetch('/json?_='+Date.now(),{cache:'no-store'});const d=await r.json();
  document.getElementById('h').textContent='Ranch '+(d.sensor||'sensor');
  document.getElementById('s').textContent='BME280 environment sensor';
  document.getElementById('t').textContent=f(d.temp_f,1);
  document.getElementById('hu').textContent=f(d.humidity,0);
  document.getElementById('pi').textContent=f(d.pressure_inhg,2);
  document.getElementById('ph').textContent=f(d.pressure_hpa,1);
  const ok=!d.error;
  document.getElementById('m').innerHTML=(ok?'<span class=ok>&#9679;</span> reading ok':'<span class=bad>'+d.error+'</span>')
   +'<br>updated '+(d.age_s==null?'--':d.age_s+' s ago')+' &middot; fw '+(d.fw||'')+' &middot; RSSI '+(d.rssi||'')+' dBm &middot; uptime '+Math.round((d.uptime||0)/60)+' min'
   +(d.offset_f!=null?'<br>cal offset '+d.offset_f+' &deg;F (raw '+d.raw_f+' &deg;F)':'');
 }catch(e){document.getElementById('s').textContent='offline';}
}
tick();setInterval(tick,5000);
</script></body></html>)HTML";

void webJson() {
  String s = lastJson[0] ? String(lastJson) : String("{\"sensor\":\"" SENSOR_NAME "\",\"error\":\"no_reading_yet\"}");
  s.remove(s.length() - 1);
  s += ",\"age_s\":";
  s += lastReadMs ? (long)((millis() - lastReadMs) / 1000) : -1L;
  s += "}";
  web.sendHeader("Access-Control-Allow-Origin", "*");
  web.sendHeader("Cache-Control", "no-store");
  web.send(200, "application/json", s);
}
#endif

void setup() {
  Serial.begin(115200);
  delay(100);
  Serial.printf("\n%s boot fw %s\n", HOSTNAME, FW_VERSION);
#if HAS_OLED
  pinMode(D4, OUTPUT); digitalWrite(D4, HIGH);  // onboard LED (GPIO2) off, active-low
  Wire.begin(OLED_SDA, OLED_SCL);
  Serial.printf("OLED: %s\n", display.begin(SSD1306_SWITCHCAPVCC, OLED_ADDR) ? "ok" : "NOT FOUND");
  display.setTextColor(SSD1306_WHITE);
  oledMsg("Connecting Wi-Fi", WIFI_SSID);
  configTime("CST6CDT,M3.2.0,M11.1.0", "pool.ntp.org", "time.nist.gov");
#endif
#if SENSOR_TYPE == TYPE_DS18B20
  ds.begin();
  Serial.printf("DS18B20 devices: %d\n", ds.getDeviceCount());
#else
  busSensor();
  bmeOk = bme.begin(BME280_ADDR) || bme.begin(0x77);
  if (!bmeOk) {   // diagnostics: scan all pin pairs, report chip id (0x60=BME280, 0x58=BMP280)
    const int P[] = {D2, D3, D4, D5, D6, D7}; const char* N[] = {"D2","D3","D4","D5","D6","D7"};
    for (int i = 0; i < 6; i++) for (int j = 0; j < 6; j++) if (i != j) {
      Wire.begin(P[i], P[j]);
      for (uint8_t a = 0x08; a < 0x78; a++) { Wire.beginTransmission(a); if (Wire.endTransmission() == 0) {
        Wire.beginTransmission(a); Wire.write(0xD0); Wire.endTransmission(); Wire.requestFrom(a, (uint8_t)1);
        Serial.printf("I2C found sda=%s scl=%s 0x%02X id 0x%02X\n", N[i], N[j], a, Wire.available() ? Wire.read() : 0); } }
    }
    Serial.println("I2C scan done");
    busSensor();
  }
  Serial.printf("BME280: %s (SDA %d SCL %d)\n", bmeOk ? "ok" : "NOT FOUND", I2C_SDA, I2C_SCL);
  busOled();
#endif
  calLoad();
  wifiBegin();
  ArduinoOTA.setHostname(HOSTNAME);
  ArduinoOTA.setPassword(OTA_PASSWORD);
  ArduinoOTA.onStart([]() { if (mqtt.connected()) mqtt.publish(TOPIC_AVAIL, "updating", true); });
  ArduinoOTA.begin();
#if WEB_OTA
  httpUpdater.setup(&web, "/update", OTA_USER, OTA_PASS);
  web.on("/", []() { web.sendHeader("Cache-Control", "no-store"); web.send_P(200, "text/html", PAGE); });
  web.on("/json", webJson);
  web.begin();
  MDNS.addService("http", "tcp", 80);
#endif
  mqtt.setServer(MQTT_HOST, MQTT_PORT);
  mqtt.setCallback(onMqtt);
#if LED_ENABLED
  led.begin(); led.setBrightness(LED_BRIGHT); led.clear(); led.show();
  Serial.printf("LED on pin %d\n", LED_PIN);
#endif
  mqtt.setBufferSize(512);
}

void loop() {
  static bool wasUp = false;
  bool up = WiFi.status() == WL_CONNECTED;
  if (up != wasUp) {
    wasUp = up;
    if (up) Serial.printf("WiFi up ip=%s rssi=%d gw=%s\n", WiFi.localIP().toString().c_str(), WiFi.RSSI(),
                          WiFi.gatewayIP().toString().c_str());
    else Serial.println("WiFi down");
  }
  ArduinoOTA.handle();
#if WEB_OTA
  web.handleClient();
#endif
#if HAS_OLED
  oledTick();
#endif
  ledTick();
  mqttEnsure();
  mqtt.loop();
  if (up && (lastPub == 0 || millis() - lastPub >= PUBLISH_MS)) {
    lastPub = millis();
    publishReading();
  }
  yield();
}
