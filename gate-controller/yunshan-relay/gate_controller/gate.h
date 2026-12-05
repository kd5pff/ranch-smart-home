#pragma once
// Gate relay controller for the Yunshan WIFI-RELAY board. Included by gate_controller.ino.
// Gate relay + status handlers. Relay pin/level from config.h. Non-blocking.
// Firmware title/version: gate-1.0.2. No gate token; /api/trigger is allowed from ALLOW_NETS only
// (examples 203.0.113.0/24 and 198.51.100.0/24).
#include <ESP8266WiFi.h>
#include <ESP8266WebServer.h>
#include <ArduinoOTA.h>
#include <Ticker.h>
#include "config.h"
#include "gate_logic.h"
#include "gate_page.h"
#include "opto_logic.h"

#ifndef GATE_OTA_PASS
#error "GATE_OTA_PASS missing: copy secrets.example.h to secrets.h and fill it in"
#endif
#if RELAY_PIN == 0 || RELAY_PIN == 2 || RELAY_PIN == 15 || RELAY_PIN == 16
#error "RELAY_PIN must not be a boot-strap pin (GPIO0/2/15) or GPIO16"
#endif
#if RELAY_PIN == 1 || RELAY_PIN == 3 || (RELAY_PIN >= 6 && RELAY_PIN <= 11)
#error "RELAY_PIN must not be TX/RX or a flash pin (GPIO6-11)"
#endif
#if RELAY_PIN == OPTO_PIN
#error "RELAY_PIN and OPTO_PIN must differ"
#endif
#if STATUS_LED_ENABLED && (STATUS_LED_PIN == RELAY_PIN || STATUS_LED_PIN == OPTO_PIN)
#error "STATUS_LED_PIN collides with relay/opto"
#endif
static_assert(RELAY_PULSE_MS >= 100 && RELAY_PULSE_MS < RELAY_MAX_ON_MS, "pulse must be 100ms..max-on");
static_assert(RELAY_MAX_ON_MS <= 2000, "hard max-on must stay <= 2 s");

#define RELAY_ON_LEVEL  (RELAY_ACTIVE_HIGH ? HIGH : LOW)
#define RELAY_OFF_LEVEL (RELAY_ACTIVE_HIGH ? LOW : HIGH)

extern ESP8266WebServer server;
static const bool apMode = false;  // STA only, no soft-AP in this firmware

namespace gatefw {

static const gate::Net kNets[] = ALLOW_NETS;
static gate::Cooldown cooldown(GATE_COOLDOWN_MS);
static gate::Pulse pulse(RELAY_PULSE_MS, RELAY_MAX_ON_MS);
static Ticker endTicker, watchdogTicker;
static volatile bool pinOn = false;
static volatile uint32_t onAt = 0;
static bool otaActive = false;
static uint32_t triggerCount = 0, lastTrigMs = 0, forcedOffCount = 0;
static bool haveLastTrig = false;
static char lastTrigIp[16] = "";
static const char* lastOffReason = "boot";
static WiFiEventHandler onDisc;
static opto::EdgeDebounce optoIn(OPTO_DEBOUNCE_MS);
static uint32_t optoTriggers = 0, optoRefused = 0;
static const char* lastTrigSource = "";
static bool otaWanted = false, otaBegun = false;
void beginOtaNow();

// Lowest-level drive. Called from preinit (before C++ globals), setup, loop and timer callbacks.
inline void pinOff() { digitalWrite(RELAY_PIN, RELAY_OFF_LEVEL); pinOn = false; }

void forceOff(const char* why) {
  bool was = pinOn;
  endTicker.detach(); watchdogTicker.detach();
  pinOff(); pulse.forceOff();
  if (was) { forcedOffCount++; lastOffReason = why; Serial.printf("# GATE relay OFF (%s)\n", why); }
}

static void onEndTick() { pinOff(); }          // normal end of pulse (timer context)
static void onWatchdogTick() { pinOff(); }     // independent hard max-on (timer context)

bool startPulse(uint32_t now) {
  if (!pulse.start(now)) return false;
  onAt = now;
  // Arm both timers BEFORE energising, so the off-path exists before the on-state does.
  endTicker.once_ms(RELAY_PULSE_MS, onEndTick);
  watchdogTicker.once_ms(RELAY_MAX_ON_MS, onWatchdogTick);
  digitalWrite(RELAY_PIN, RELAY_ON_LEVEL); pinOn = true;
  return true;
}

bool ready();
// Called every loop(): third, loop-based off-path.
void service() {
  uint32_t now = millis();
  if (!pulse.update(now) && pinOn) { pinOff(); endTicker.detach(); watchdogTicker.detach(); lastOffReason = "pulse end"; }
  if (pinOn && (uint32_t)(now - onAt) >= RELAY_MAX_ON_MS) forceOff("max-on watchdog (loop)");
  if (pinOn && (WiFi.status() != WL_CONNECTED || otaActive || apMode)) forceOff("wifi/ota/ap");
  // Keep the pin driven to OFF while idle (cheap, defends against stray writes).
  if (!pinOn && digitalRead(RELAY_PIN) != RELAY_OFF_LEVEL) digitalWrite(RELAY_PIN, RELAY_OFF_LEVEL);
  // Opto input: always read and debounced (reported in status); pulses only if enabled.
  bool raw = digitalRead(OPTO_PIN) == (OPTO_ACTIVE_LOW ? LOW : HIGH);
  if (optoIn.update(now, raw)) {
#if OPTO_TRIGGER_ENABLED
    if (ready() && cooldown.ready(now) && !pinOn && !pulse.on() && startPulse(now)) {
      cooldown.mark(now); triggerCount++; optoTriggers++; lastTrigMs = now; haveLastTrig = true;
      lastTrigSource = "opto"; strncpy(lastTrigIp, "opto", sizeof lastTrigIp - 1);
      Serial.printf("# GATE PULSE %lums from opto input (#%lu)\n", (unsigned long)RELAY_PULSE_MS, (unsigned long)triggerCount);
    } else { optoRefused++; Serial.println("# GATE opto edge refused (not ready/cooldown/busy)"); }
#else
    Serial.println("# opto edge seen (trigger disabled)");
#endif
  }
  if (otaWanted && !otaBegun && WiFi.status() == WL_CONNECTED) beginOtaNow();  // start OTA once STA has an IP
  if (otaBegun) ArduinoOTA.handle();
}

bool ready() {
  return WiFi.status() == WL_CONNECTED && !apMode && !otaActive && millis() >= GATE_BOOT_HOLDOFF_MS;
}

static uint32_t remoteHostOrder(const IPAddress& ip) { return gate::ip4(ip[0], ip[1], ip[2], ip[3]); }

static void sendJson(int code, const String& body) {
  server.sendHeader("Cache-Control", "no-store");
  server.send(code, "application/json", body);
}

void handleTrigger() {
  WiFiClient c = server.client();
  IPAddress rip = c.remoteIP();
  // Must arrive on the station interface (not a soft-AP) and come from an allowed subnet.
  bool viaSta = (c.localIP() == WiFi.localIP());
  bool ipOk = viaSta && gate::ipAllowed(remoteHostOrder(rip), kNets, sizeof(kNets) / sizeof(kNets[0]));
  uint32_t now = millis();

  gate::TriggerInputs in{ipOk, ready(), cooldown.ready(now), pinOn || pulse.on()};
  gate::Verdict v = gate::decide(in);
  char b[160];
  switch (v) {
    case gate::Verdict::NOT_LAN:
      Serial.printf("# GATE reject not-LAN %s\n", rip.toString().c_str());
      sendJson(403, "{\"ok\":false,\"error\":\"not allowed from this network\"}"); return;
    case gate::Verdict::NOT_READY:
      sendJson(503, "{\"ok\":false,\"error\":\"not ready (boot hold-off, Wi-Fi, OTA or AP mode)\"}"); return;
    case gate::Verdict::BUSY:
      sendJson(409, "{\"ok\":false,\"error\":\"pulse already in progress\"}"); return;
    case gate::Verdict::COOLDOWN:
      snprintf(b, sizeof b, "{\"ok\":false,\"error\":\"cooldown\",\"retry_after_s\":%lu}", (unsigned long)cooldown.remainingSec(now));
      server.sendHeader("Retry-After", String(cooldown.remainingSec(now)));
      sendJson(429, b); return;
    case gate::Verdict::OK: break;
  }
  if (!startPulse(now)) { sendJson(409, "{\"ok\":false,\"error\":\"pulse already in progress\"}"); return; }
  cooldown.mark(now);
  triggerCount++; lastTrigMs = now; haveLastTrig = true; lastTrigSource = "http";
  strncpy(lastTrigIp, rip.toString().c_str(), sizeof lastTrigIp - 1);
  Serial.printf("# GATE PULSE %lums from %s (#%lu)\n", (unsigned long)RELAY_PULSE_MS, lastTrigIp, (unsigned long)triggerCount);
  snprintf(b, sizeof b, "{\"ok\":true,\"pulse_ms\":%lu,\"cooldown_s\":%lu,\"count\":%lu}",
           (unsigned long)RELAY_PULSE_MS, (unsigned long)(GATE_COOLDOWN_MS / 1000), (unsigned long)triggerCount);
  sendJson(200, b);
}

String statusJson() {
  uint32_t now = millis();
  String ip = WiFi.status() == WL_CONNECTED ? WiFi.localIP().toString() : String("");
#ifndef OPTO_MEANS_CLOSED
#define OPTO_MEANS_CLOSED 0
#endif
#if OPTO_MEANS_CLOSED
  const char* gs = optoIn.stableActive() ? "closed" : "not_closed";
#else
  const char* gs = "unknown";
#endif
  char b[1024];
  snprintf(b, sizeof b,
    "{\"fw\":\"%s\",\"gate_state\":\"%s\",\"uptime_s\":%lu,\"wifi_connected\":%s,\"ip\":\"%s\",\"rssi\":%d,\"ap_mode\":%s,\"ota_active\":%s,"
    "\"ready\":%s,\"relay_on\":%s,\"relay_pin\":\"%s\",\"relay_active_high\":%s,\"pulse_ms\":%lu,\"max_on_ms\":%lu,"
    "\"cooldown_ms\":%lu,\"cooldown_remaining_s\":%lu,\"trigger_count\":%lu,\"last_trigger_uptime_s\":%ld,"
    "\"last_trigger_ago_s\":%ld,\"last_trigger_ip\":\"%s\",\"last_off_reason\":\"%s\",\"forced_off_count\":%lu,"
    "\"reset_reason\":\"%s\",\"free_heap\":%u,\"last_trigger_source\":\"%s\","
    "\"opto\":{\"pin\":\"GPIO%d\",\"trigger_enabled\":%s,\"active\":%s,\"raw_active\":%s,\"armed\":%s,\"edges\":%lu,\"triggers\":%lu,\"refused\":%lu}}",
    FW_VERSION, gs, (unsigned long)(now / 1000), WiFi.status() == WL_CONNECTED ? "true" : "false", ip.c_str(),
    WiFi.status() == WL_CONNECTED ? WiFi.RSSI() : 0, apMode ? "true" : "false", otaActive ? "true" : "false",
    ready() ? "true" : "false", pinOn ? "true" : "false", RELAY_PIN_NAME, RELAY_ACTIVE_HIGH ? "true" : "false",
    (unsigned long)RELAY_PULSE_MS, (unsigned long)RELAY_MAX_ON_MS, (unsigned long)GATE_COOLDOWN_MS,
    (unsigned long)cooldown.remainingSec(now), (unsigned long)triggerCount,
    haveLastTrig ? (long)(lastTrigMs / 1000) : -1L, haveLastTrig ? (long)((now - lastTrigMs) / 1000) : -1L,
    lastTrigIp, lastOffReason, (unsigned long)forcedOffCount,
    ESP.getResetReason().c_str(), ESP.getFreeHeap(), lastTrigSource,
    OPTO_PIN, OPTO_TRIGGER_ENABLED ? "true" : "false", optoIn.stableActive() ? "true" : "false", optoIn.rawActive() ? "true" : "false",
    optoIn.armed() ? "true" : "false", (unsigned long)optoIn.edges(), (unsigned long)optoTriggers, (unsigned long)optoRefused);
  return b;
}

void setupRoutes() {
  server.on("/gate", HTTP_GET, [] { server.sendHeader("Cache-Control", "no-store"); server.send_P(200, "text/html", GATE_PAGE); });
  server.on("/api/status", HTTP_GET, [] { sendJson(200, statusJson()); });
  server.on("/api/trigger", HTTP_POST, handleTrigger);
  server.on("/api/trigger", HTTP_ANY, [] { server.sendHeader("Allow", "POST"); sendJson(405, "{\"ok\":false,\"error\":\"POST only\"}"); });
}

void setupWifiGuards() {
  onDisc = WiFi.onStationModeDisconnected([](const WiFiEventStationModeDisconnected&) { forceOff("wifi lost"); });
}

void setupOta() { otaWanted = true; }

void beginOtaNow() {
  otaBegun = true;
  ArduinoOTA.setHostname(HOSTNAME);
  ArduinoOTA.setPort(OTA_PORT);
  ArduinoOTA.setPassword(GATE_OTA_PASS);
  ArduinoOTA.onStart([] { otaActive = true; forceOff("ota start"); Serial.println("# OTA start (relay locked off)"); });
  ArduinoOTA.onEnd([] { forceOff("ota end"); Serial.println("# OTA end"); });
  ArduinoOTA.onError([](ota_error_t e) { forceOff("ota error"); otaActive = false; Serial.printf("# OTA error %u\n", (unsigned)e); });
  ArduinoOTA.begin(true);    // also advertises GATE_CONTROLLER_HOST (OTA still works by IP)
  Serial.printf("# OTA ready by IP on port %u (password set, not printed)\n", OTA_PORT);
}

}  // namespace gatefw

// Runs right after the core sets every pin to INPUT and before C++ globals / setup().
// Drives the relay pin to OFF as early as software can.
extern "C" void preinit() {
  digitalWrite(RELAY_PIN, RELAY_OFF_LEVEL);
  pinMode(RELAY_PIN, OUTPUT);
  digitalWrite(RELAY_PIN, RELAY_OFF_LEVEL);
}

// First line of setup().
inline void gateEarlyInit() {
  digitalWrite(RELAY_PIN, RELAY_OFF_LEVEL);   // latch OFF level before enabling the driver
  pinMode(RELAY_PIN, OUTPUT);
  digitalWrite(RELAY_PIN, RELAY_OFF_LEVEL);
  pinMode(OPTO_PIN, INPUT_PULLUP);
}
