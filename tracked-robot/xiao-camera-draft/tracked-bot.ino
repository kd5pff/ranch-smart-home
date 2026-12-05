// TrackedBot - phone-controlled tank-drive bot
// Board: Seeed XIAO ESP32S3 Sense (FQBN esp32:esp32:XIAO_ESP32S3, PSRAM=opi)
// Control API: see API.md.  Pins & tuning: config.h.
#include <WiFi.h>
#include <DNSServer.h>
#include <ESPmDNS.h>
#include <ArduinoOTA.h>
#include <Update.h>
#include <AsyncTCP.h>
#include <ESPAsyncWebServer.h>
#include <ArduinoJson.h>

#include "config.h"
#include "camera_stream.h"
#include "web_ui.h"
#if __has_include("wifi_secret.h")
#include "wifi_secret.h"
#endif
#ifndef WIFI_STA_SSID
#define WIFI_STA_SSID ""
#define WIFI_STA_PASSWORD ""
#endif
#if __has_include("ota_secret.h")
#include "ota_secret.h"
#else
#error "Create ota_secret.h from ota_secret.h.example"
#endif

#define FW_VERSION "0.1.0"

// ============================ Motors ============================
struct Channel {
  uint8_t pin; bool invert; int trimUs; float maxThrottle;
  float cmd;      // last requested -1..1 (after deadband, before limits)
  uint16_t us;    // pulse currently output
};
static Channel chL = {PIN_LEFT,  LEFT_INVERT,  LEFT_TRIM_US,  LEFT_MAX_THROTTLE,  0, PULSE_NEUTRAL_US};
static Channel chR = {PIN_RIGHT, RIGHT_INVERT, RIGHT_TRIM_US, RIGHT_MAX_THROTTLE, 0, PULSE_NEUTRAL_US};

// Mutex (not a spinlock): ledcWrite() must not run inside a critical section.
static SemaphoreHandle_t driveMux = nullptr;
#define DRIVE_LOCK()   xSemaphoreTake(driveMux, portMAX_DELAY)
#define DRIVE_UNLOCK() xSemaphoreGive(driveMux)
static volatile uint32_t lastCmdMs = 0;
static volatile bool failsafe = true;      // true = outputs held at neutral
static volatile bool otaActive = false;
static volatile uint32_t cmdCount = 0;
static const char *lastSource = "boot";

static inline uint32_t usToDuty(uint32_t us) {
  const uint32_t periodUs = 1000000UL / PWM_FREQ_HZ;
  return (us * ((1UL << PWM_RES_BITS))) / periodUs;
}

static uint16_t cmdToUs(const Channel &c, float v) {
  if (fabsf(v) < INPUT_DEADBAND) v = 0;
  v = constrain(v, -1.0f, 1.0f);
  if (c.invert) v = -v;
  float span = (PULSE_MAX_US - PULSE_MIN_US) / 2.0f;
  int us = PULSE_NEUTRAL_US + c.trimUs + (int)lroundf(v * c.maxThrottle * span);
  return (uint16_t)constrain(us, PULSE_MIN_US, PULSE_MAX_US);
}

static void writeChannel(Channel &c, float v) {
  if (fabsf(v) < INPUT_DEADBAND) v = 0;
  c.cmd = constrain(v, -1.0f, 1.0f);
  c.us = cmdToUs(c, c.cmd);
  ledcWrite(c.pin, usToDuty(c.us));
}

// Called from any task (async_tcp, loop). Applies a tank command and feeds the failsafe.
static void drive(float l, float r, const char *src) {
  if (otaActive) return;
  if (isnan(l) || isnan(r)) return;
  DRIVE_LOCK();
  writeChannel(chL, l);
  writeChannel(chR, r);
  lastCmdMs = millis();
  failsafe = false;
  cmdCount = cmdCount + 1;
  lastSource = src;
  DRIVE_UNLOCK();
}

static void stopMotors(const char *why) {
  DRIVE_LOCK();
  writeChannel(chL, 0);
  writeChannel(chR, 0);
  failsafe = true;
  lastSource = why;
  DRIVE_UNLOCK();
}

// Arcade (x = turn, y = throttle) -> tank, normalised so neither side exceeds 1.
static void arcadeToTank(float x, float y, float &l, float &r) {
  x = constrain(x, -1.0f, 1.0f); y = constrain(y, -1.0f, 1.0f);
  l = y + x; r = y - x;
  float m = max(fabsf(l), fabsf(r));
  if (m > 1.0f) { l /= m; r /= m; }
}

static void motorsBegin() {
  driveMux = xSemaphoreCreateMutex();
  ledcAttach(chL.pin, PWM_FREQ_HZ, PWM_RES_BITS);
  ledcAttach(chR.pin, PWM_FREQ_HZ, PWM_RES_BITS);
  stopMotors("boot");  // neutral pulses from the very first frame
}

// ============================ Status ============================
bool cameraOk = false;

static String statusJson() {
  JsonDocument d;
  DRIVE_LOCK();
  float l = chL.cmd, r = chR.cmd; uint16_t lus = chL.us, rus = chR.us;
  bool fs = failsafe; uint32_t age = millis() - lastCmdMs; uint32_t n = cmdCount; const char *src = lastSource;
  DRIVE_UNLOCK();
  d["type"] = "status";
  d["fw"] = FW_VERSION;
  d["l"] = l; d["r"] = r; d["l_us"] = lus; d["r_us"] = rus;
  d["failsafe"] = fs;
  d["last_cmd_age_ms"] = fs && n == 0 ? -1 : (int32_t)age;
  d["failsafe_ms"] = FAILSAFE_MS;
  d["source"] = src;
  d["cmd_count"] = n;
  d["uptime_ms"] = millis();
  d["camera"] = cameraOk;
  d["stream_url"] = String("http://") + WiFi.softAPIP().toString() + ":" + STREAM_PORT + "/stream";
  d["ap_ip"] = WiFi.softAPIP().toString();
  d["ap_clients"] = WiFi.softAPgetStationNum();
  if (WiFi.status() == WL_CONNECTED) { d["sta_ip"] = WiFi.localIP().toString(); d["sta_rssi"] = WiFi.RSSI(); }
  else { d["sta_ip"] = nullptr; d["sta_rssi"] = nullptr; }
  d["heap"] = ESP.getFreeHeap(); d["psram"] = ESP.getFreePsram();
  String out; serializeJson(d, out); return out;
}

// ============================ Web (port 80) ============================
static AsyncWebServer server(80);
static AsyncWebSocket ws("/ws");
static DNSServer dns;
static bool updateAuthOk = false;
static volatile uint32_t restartAtMs = 0;

static void handleWsText(AsyncWebSocketClient *client, const char *data, size_t len) {
  JsonDocument d;
  if (deserializeJson(d, data, len)) { client->text("{\"type\":\"error\",\"error\":\"bad json\"}"); return; }
  if (d["stop"].is<bool>() && d["stop"].as<bool>()) { stopMotors("ws-stop"); return; }
  if (d["l"].is<float>() && d["r"].is<float>()) { drive(d["l"].as<float>(), d["r"].as<float>(), "ws"); return; }
  if (d["x"].is<float>() && d["y"].is<float>()) {
    float l, r; arcadeToTank(d["x"].as<float>(), d["y"].as<float>(), l, r); drive(l, r, "ws"); return;
  }
  if (d["status"].is<bool>() || d["ping"].is<int>() || d["ping"].is<bool>()) { client->text(statusJson()); return; }
  client->text("{\"type\":\"error\",\"error\":\"expected {l,r} | {x,y} | {stop:true} | {status:true}\"}");
}

static void onWsEvent(AsyncWebSocket *s, AsyncWebSocketClient *client, AwsEventType type, void *arg, uint8_t *data, size_t len) {
  switch (type) {
    case WS_EVT_CONNECT:
      client->setCloseClientOnQueueFull(false);
      client->text(statusJson());
      break;
    case WS_EVT_DISCONNECT:
      stopMotors("ws-disconnect");   // any controller dropping = stop
      break;
    case WS_EVT_DATA: {
      AwsFrameInfo *info = (AwsFrameInfo *)arg;
      if (info->final && info->index == 0 && info->len == len && info->opcode == WS_TEXT) handleWsText(client, (const char *)data, len);
      break;
    }
    default: break;
  }
}

static float argF(AsyncWebServerRequest *req, const char *name, bool &ok) {
  if (!req->hasParam(name)) { ok = false; return NAN; }
  String v = req->getParam(name)->value();
  char *end; float f = strtof(v.c_str(), &end);
  if (end == v.c_str()) { ok = false; return NAN; }
  return f;
}

static void sendStatus(AsyncWebServerRequest *req, int code = 200) {
  AsyncWebServerResponse *res = req->beginResponse(code, "application/json", statusJson());
  res->addHeader("Access-Control-Allow-Origin", "*");
  res->addHeader("Cache-Control", "no-store");
  req->send(res);
}

static void webBegin() {
  ws.onEvent(onWsEvent);
  server.addHandler(&ws);

  server.on("/", HTTP_GET, [](AsyncWebServerRequest *req) {
    req->send(200, "text/html", (const uint8_t *)INDEX_HTML, strlen_P(INDEX_HTML));
  });

  server.on("/api/status", HTTP_GET, [](AsyncWebServerRequest *req) { sendStatus(req); });

  server.on("/api/stop", HTTP_ANY, [](AsyncWebServerRequest *req) { stopMotors("http-stop"); sendStatus(req); });

  server.on("/api/drive", HTTP_GET, [](AsyncWebServerRequest *req) {
    bool okL = true, okR = true, okX = true, okY = true;
    float l = argF(req, "l", okL), r = argF(req, "r", okR);
    if (okL && okR) { drive(l, r, "http"); sendStatus(req); return; }
    float x = argF(req, "x", okX), y = argF(req, "y", okY);
    if (okX && okY) { arcadeToTank(x, y, l, r); drive(l, r, "http"); sendStatus(req); return; }
    req->send(400, "application/json", "{\"error\":\"need l&r or x&y in -1..1\"}");
  });

  // ---- Web OTA: GET form, POST firmware (HTTP basic auth) ----
  server.on("/update", HTTP_GET, [](AsyncWebServerRequest *req) {
    if (!req->authenticate(OTA_USER, OTA_PASSWORD)) return req->requestAuthentication();
    req->send(200, "text/html", (const uint8_t *)UPDATE_HTML, strlen_P(UPDATE_HTML));
  });
  server.on("/update", HTTP_POST,
    [](AsyncWebServerRequest *req) {
      if (!req->authenticate(OTA_USER, OTA_PASSWORD)) return req->requestAuthentication();
      bool ok = !Update.hasError();
      AsyncWebServerResponse *res = req->beginResponse(ok ? 200 : 500, "text/plain", ok ? "Update OK, rebooting..." : String("Update failed: ") + Update.errorString());
      res->addHeader("Connection", "close");
      req->send(res);
      if (ok) restartAtMs = millis() + 500;   // reboot from loop() after the reply is sent
      else otaActive = false;
    },
    [](AsyncWebServerRequest *req, const String &filename, size_t index, uint8_t *data, size_t len, bool final) {
      if (index == 0) {
        updateAuthOk = req->authenticate(OTA_USER, OTA_PASSWORD);
        if (!updateAuthOk) return;
        stopMotors("ota"); otaActive = true;
        Serial.printf("[ota-web] start %s\n", filename.c_str());
        if (!Update.begin(UPDATE_SIZE_UNKNOWN, U_FLASH)) Update.printError(Serial);
      }
      if (!updateAuthOk) return;
      if (len && Update.write(data, len) != len) Update.printError(Serial);
      if (final) {
        if (Update.end(true)) Serial.printf("[ota-web] done %u bytes\n", (unsigned)(index + len));
        else Update.printError(Serial);
      }
    });

  server.onNotFound([](AsyncWebServerRequest *req) {
    if (req->method() == HTTP_OPTIONS) {
      AsyncWebServerResponse *res = req->beginResponse(204);
      res->addHeader("Access-Control-Allow-Origin", "*");
      res->addHeader("Access-Control-Allow-Methods", "GET, POST, OPTIONS");
      req->send(res); return;
    }
#if ENABLE_CAPTIVE_DNS
    // Captive portal: send stray hostnames (phone connectivity checks) to the UI.
    // Match the soft-AP address from config.h (example 192.0.2.1), not a private range.
    String apHost = WiFi.softAPIP().toString();
    if (!req->host().startsWith(apHost) && !req->host().startsWith(HOSTNAME)) {
      req->redirect(String("http://") + apHost + "/"); return;
    }
#endif
    req->send(404, "text/plain", "Not found");
  });

  server.begin();
}

// ============================ Wi-Fi / OTA ============================
static void wifiBegin() {
  bool sta = strlen(WIFI_STA_SSID) > 0;
  WiFi.mode(sta ? WIFI_AP_STA : WIFI_AP);
  WiFi.setSleep(false);  // lower control latency
  WiFi.softAPConfig(IPAddress(AP_IP), IPAddress(AP_IP), IPAddress(AP_NETMASK));
  const char *pw = strlen(AP_PASSWORD) >= 8 ? AP_PASSWORD : nullptr;
  WiFi.softAP(AP_SSID, pw, AP_CHANNEL);
  Serial.printf("[wifi] AP '%s' %s at %s\n", AP_SSID, pw ? "(WPA2)" : "(open)", WiFi.softAPIP().toString().c_str());
  if (sta) {
    WiFi.setHostname(HOSTNAME);
    WiFi.setAutoReconnect(true);
    WiFi.begin(WIFI_STA_SSID, WIFI_STA_PASSWORD);
    Serial.printf("[wifi] joining '%s' (non-blocking)\n", WIFI_STA_SSID);
  }
#if ENABLE_CAPTIVE_DNS
  dns.setErrorReplyCode(DNSReplyCode::NoError);
  dns.start(53, "*", WiFi.softAPIP());
#endif
  if (MDNS.begin(HOSTNAME)) { MDNS.addService("http", "tcp", 80); }
}

static void otaBegin() {
  ArduinoOTA.setHostname(HOSTNAME);
  ArduinoOTA.setPassword(OTA_PASSWORD);
  ArduinoOTA.onStart([]() { stopMotors("ota"); otaActive = true; Serial.println("[ota] start"); });
  ArduinoOTA.onEnd([]() { Serial.println("[ota] end"); });
  ArduinoOTA.onError([](ota_error_t e) { otaActive = false; Serial.printf("[ota] error %u\n", e); });
  ArduinoOTA.begin();
}

// ============================ Main ============================
static void led(bool on) { digitalWrite(PIN_STATUS_LED, (on ^ STATUS_LED_ACTIVE_LOW) ? HIGH : LOW); }

void setup() {
  motorsBegin();                 // first: outputs at neutral before anything else
  Serial.begin(115200);
  pinMode(PIN_STATUS_LED, OUTPUT); led(true);
  Serial.printf("\nTrackedBot %s  L=GPIO%u R=GPIO%u\n", FW_VERSION, PIN_LEFT, PIN_RIGHT);
  cameraOk = cameraBegin();
  wifiBegin();
  webBegin();
  if (cameraOk) streamBegin();
  otaBegin();
  Serial.printf("[ready] http://%s/  stream :%d  psram %s\n", WiFi.softAPIP().toString().c_str(), STREAM_PORT, psramFound() ? "yes" : "NO");
}

void loop() {
#if ENABLE_CAPTIVE_DNS
  dns.processNextRequest();
#endif
  ArduinoOTA.handle();

  // Failsafe: no control message for FAILSAFE_MS -> neutral
  bool trip = false;
  DRIVE_LOCK();
  if (!failsafe && (millis() - lastCmdMs) > FAILSAFE_MS) trip = true;
  DRIVE_UNLOCK();
  if (trip) { stopMotors("failsafe-timeout"); Serial.println("[failsafe] no command, neutral"); }
  if (otaActive) stopMotors("ota");
  if (restartAtMs && (int32_t)(millis() - restartAtMs) >= 0) ESP.restart();

  static uint32_t tStat = 0, tClean = 0;
  uint32_t now = millis();
  if (now - tStat >= 500) { tStat = now; if (ws.count()) ws.textAll(statusJson()); }
  if (now - tClean >= 1000) { tClean = now; ws.cleanupClients(); }

  // LED: solid = failsafe/neutral, fast blink = driving
  led(failsafe ? true : ((now / 100) & 1));
  delay(2);
}
