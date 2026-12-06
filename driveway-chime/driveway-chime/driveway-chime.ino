/*
 * Driveway chime unit — MP3 playback export
 * Board: Wemos / LOLIN D1 mini (ESP8266), 4MB flash
 * Module: DY-SV17F in UART mode (CON1=GND, CON2=GND, CON3 pulled up)
 *
 * Default UART: hardware Serial1, TX-only on D4 / GPIO2 @ 9600, to DY-SV17F IO1/RXD
 * through a 1 kΩ resistor. USB Serial stays on GPIO1/GPIO3 for debug and uploads.
 * BUSY (CON3, after boot) is read on D5 / GPIO14.
 *
 * See ../WIRING.md for the full pin map, power, and why Serial1 is used
 * instead of UART0 or an ESP32.
 *
 * v0.2.0: Track List on the web page (GET /api/tracks, generated tracks.h),
 * 20 tracks (00001 driveway chime, 00002+ NWS weather alerts), optional
 * weather auto-alerts in alerts.h (ALERTS_ENABLE, default 0 = compiled out).
 *
 * This export plays a track when:
 *   - GET or POST /api/play (web "Play test chime" / per-track Play buttons)
 *   - MQTT ranch/driveway/chime/cmd  (optional, if MQTT_HOST is set)
 *   - the weather-alert path in alerts.h (only if built with ALERTS_ENABLE 1)
 *
 * Driveway / gate trigger-input handling (HTTP poll of a sensor box, and
 * MQTT event/state subscriptions that fire the chime on a vehicle) is not
 * included in this export. pollMagtest() is left as a documented stub so
 * the sketch still builds.
 *
 * Wi-Fi / OTA / MQTT credentials live in secrets.h (never printed to Serial).
 * Copy secrets.h.example to secrets.h and fill in placeholders. Nothing here
 * is flashed until authorized.
 */

#include <ESP8266WiFi.h>
#include <ESP8266WebServer.h>
#include <ESP8266HTTPClient.h>
#include <ESP8266mDNS.h>
#include <ArduinoOTA.h>
#include <WiFiClient.h>
#include <EEPROM.h>
#include <PubSubClient.h>
#include "secrets.h"
#include "config.h"
#include "dy_sv17f.h"
#include "page.h"
#include "tracks.h"

#ifndef MQTT_HOST
#define MQTT_HOST ""
#endif
#ifndef MQTT_PORT
#define MQTT_PORT 1883
#endif
#ifndef MQTT_USER
#define MQTT_USER ""
#endif
#ifndef MQTT_PASS
#define MQTT_PASS ""
#endif
#ifndef OTA_PASS
#ifdef OTA_PASSWORD
#define OTA_PASS OTA_PASSWORD
#else
#define OTA_PASS "YOUR_OTA_PASSWORD"
#endif
#endif

ESP8266WebServer server(80);
WiFiClient mqttNet;
PubSubClient mqtt(mqttNet);

struct Settings {
  uint32_t magic;
  uint8_t volume;
  uint16_t track;
  uint16_t cooldown_s;
};
static const uint32_t SETTINGS_MAGIC = 0x43484D32;  // "CHM2" (playback-only settings)
Settings cfg;

uint32_t lastChimeMs = 0;
uint32_t playUntilMs = 0;
bool sawBusyHigh = false;
char lastReason[48] = "none";
uint32_t lastMqttTry = 0;
uint32_t lastHealth = 0;
uint16_t lastTrack = 0;
bool lastWasAlert = false;

void saveCfg() { EEPROM.put(0, cfg); EEPROM.commit(); }

void loadCfg() {
  EEPROM.begin(160);
  EEPROM.get(0, cfg);
  if (cfg.magic != SETTINGS_MAGIC || cfg.volume > 30 || cfg.track == 0 ||
      cfg.cooldown_s > 600) {
    memset(&cfg, 0, sizeof cfg);
    cfg.magic = SETTINGS_MAGIC;
    cfg.volume = DY_DEFAULT_VOLUME;
    cfg.track = DY_DEFAULT_TRACK;
    cfg.cooldown_s = CHIME_COOLDOWN_S_DEFAULT;
    saveCfg();
  }
}

int cooldownLeft() {
  if (!lastChimeMs || !cfg.cooldown_s) return 0;
  uint32_t used = millis() - lastChimeMs;
  uint32_t win = (uint32_t)cfg.cooldown_s * 1000UL;
  if (used >= win) return 0;
  return (int)((win - used + 999) / 1000);
}

bool busyPin() { return digitalRead(DY_BUSY_PIN) == HIGH; }

bool isPlaying() {
  if (busyPin()) return true;
  if (playUntilMs && (int32_t)(millis() - playUntilMs) < 0) return true;
  return false;
}

void noteReason(const char* why) {
  strncpy(lastReason, why ? why : "unknown", sizeof(lastReason) - 1);
  lastReason[sizeof(lastReason) - 1] = 0;
}

void doStop() {
  dy::stop();
  playUntilMs = 0;
}

bool isAlertReason(const char* why) { return why && strncmp(why, "alert", 5) == 0; }

bool doPlay(const char* why, int trackOverride = -1) {
  int left = cooldownLeft();
  bool manual = why && (strcmp(why, "web") == 0 || strcmp(why, "mqtt-cmd") == 0);
  if (!manual && !isAlertReason(why) && lastWasAlert && isPlaying()) {
    // A vehicle must not cut off a weather alert that is still playing.
    Serial.printf("# chime skipped (alert playing) reason=%s\n", why ? why : "?");
    return false;
  }
  if (left > 0 && !manual && !isAlertReason(why)) {
    // Manual / test / alert plays bypass cooldown; automatic events honor it.
    Serial.printf("# chime skipped (cooldown %ds) reason=%s\n", left, why);
    return false;
  }
  uint16_t track = (trackOverride > 0) ? (uint16_t)trackOverride : cfg.track;
  dy::setSingleStop();
  delay(20);
  dy::playSpecified(track);
  lastTrack = track;
  lastWasAlert = isAlertReason(why);
  lastChimeMs = millis();
  playUntilMs = millis() + DY_PLAY_TIMEOUT_MS;
  sawBusyHigh = false;
  noteReason(why);
  Serial.printf("# chime play track=%u reason=%s\n", track, lastReason);
  return true;
}

#include "alerts.h"  // after doPlay(); compiled out unless ALERTS_ENABLE=1

String statusJson() {
  int ago = lastChimeMs ? (int)((millis() - lastChimeMs) / 1000UL) : -1;
  char b[640];
  snprintf(b, sizeof b,
    "{\"fw\":\"%s\",\"ip\":\"%s\",\"rssi\":%d,\"uptime_s\":%lu,"
    "\"uart\":\"%s\",\"volume\":%u,\"track\":%u,\"playing\":%s,"
    "\"busy_raw\":%s,\"cooldown_s\":%u,\"cooldown_remaining_s\":%d,"
    "\"last_reason\":\"%s\",\"last_ago_s\":%d,"
    "\"mqtt\":\"%s\",\"last_track\":%u,\"track_count\":%u,\"alerts\":\"%s\"}",
    FW_VERSION,
    WiFi.isConnected() ? WiFi.localIP().toString().c_str() : "",
    WiFi.isConnected() ? WiFi.RSSI() : 0,
    millis() / 1000UL,
#if DY_USE_SERIAL1
    "Serial1 TX D4/GPIO2",
#else
    "SoftwareSerial TX D7/GPIO13",
#endif
    cfg.volume, cfg.track,
    isPlaying() ? "true" : "false",
    busyPin() ? "high" : "low",
    cfg.cooldown_s, cooldownLeft(),
    lastReason, ago,
    mqtt.connected() ? "connected" : (MQTT_HOST[0] ? "down" : "disabled"),
    lastTrack, (unsigned)TRACK_COUNT, alertsStatus());
  return String(b);
}

int argInt(const char* name, int fallback) {
  if (!server.hasArg(name)) return fallback;
  return server.arg(name).toInt();
}

void handleCfg() {
  if (server.hasArg("volume")) cfg.volume = (uint8_t)constrain(server.arg("volume").toInt(), 0, 30);
  if (server.hasArg("track")) cfg.track = (uint16_t)constrain(server.arg("track").toInt(), 1, 65535);
  if (server.hasArg("cooldown_s")) cfg.cooldown_s = (uint16_t)constrain(server.arg("cooldown_s").toInt(), 0, 600);
  saveCfg();
  dy::setVolume(cfg.volume);
  server.send(200, "application/json", statusJson());
}

void handlePlay() {
  int tr = argInt("track", -1);
  String why = server.hasArg("reason") ? server.arg("reason") : "web";
  if (why.length() > 40) why.remove(40);
  doPlay(why.c_str(), tr);
  server.send(200, "application/json", statusJson());
}

void handleVolume() {
  int v = argInt("v", cfg.volume);
  cfg.volume = (uint8_t)constrain(v, 0, 30);
  saveCfg();
  dy::setVolume(cfg.volume);
  server.send(200, "application/json", statusJson());
}

// Trigger-input side (HTTP poll of a driveway sensor, and MQTT vehicle
// event/state topics) is excluded from this export. Keep a no-op so the
// sketch stays buildable; do not restore sensor polling here without a
// deliberate, reviewed change.
void pollMagtest() {}

void mqttPublishHealth() {
  if (!mqtt.connected()) return;
  String s = statusJson();
  mqtt.publish(MQTT_HEALTH_TOPIC, s.c_str(), false);
}

void onMqtt(char* topic, byte* payload, unsigned int len) {
  String t = topic;
  String p;
  p.reserve(len + 1);
  for (unsigned int i = 0; i < len; i++) p += (char)payload[i];

  if (t == MQTT_CMD_TOPIC) {
    int tr = -1;
    int i = p.indexOf("\"track\"");
    if (i >= 0) {
      i = p.indexOf(':', i);
      if (i >= 0) tr = p.substring(i + 1).toInt();
    }
    if (p.indexOf("stop") >= 0 && p.indexOf("play") < 0) { doStop(); return; }
    doPlay("mqtt-cmd", tr);
    return;
  }
  alertsOnMqtt(t, p);
}

void mqttTick() {
  if (!MQTT_HOST[0]) return;
  if (mqtt.connected()) { mqtt.loop(); return; }
  if (!WiFi.isConnected()) return;
  if (millis() - lastMqttTry < 5000) return;
  lastMqttTry = millis();
  mqtt.setServer(MQTT_HOST, MQTT_PORT);
  mqtt.setCallback(onMqtt);
  mqtt.setBufferSize(512);
  // LWT: broker publishes offline if we drop.
  bool ok;
  if (MQTT_USER[0])
    ok = mqtt.connect(MDNS_NAME, MQTT_USER, MQTT_PASS, MQTT_STATUS_TOPIC, 0, true, "offline");
  else
    ok = mqtt.connect(MDNS_NAME, MQTT_STATUS_TOPIC, 0, true, "offline");
  if (!ok) {
    Serial.printf("# mqtt connect failed rc=%d\n", mqtt.state());
    return;
  }
  mqtt.publish(MQTT_STATUS_TOPIC, "online", true);
  mqtt.subscribe(MQTT_CMD_TOPIC);
  alertsMqttSubscribe(mqtt);
  mqttPublishHealth();
  Serial.println("# mqtt connected");
}

void setupWifi() {
  WiFi.mode(WIFI_STA);
  WiFi.hostname(MDNS_NAME);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  uint32_t t = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - t < 20000) delay(250);
  if (WiFi.isConnected())
    Serial.printf("# WiFi STA IP: %s  http://%s.local/\n", WiFi.localIP().toString().c_str(), MDNS_NAME);
  else
    Serial.println("# WiFi failed (will keep retrying)");
}

void setupOta() {
  ArduinoOTA.setHostname(MDNS_NAME);
  ArduinoOTA.setPassword(OTA_PASS);
  ArduinoOTA.onStart([]() { Serial.println("# OTA start"); });
  ArduinoOTA.onEnd([]() { Serial.println("# OTA end"); });
  ArduinoOTA.onError([](ota_error_t e) { Serial.printf("# OTA error %u\n", e); });
  ArduinoOTA.begin();
}

void setup() {
  Serial.begin(115200);
  delay(200);
  Serial.printf("\n# Driveway chime %s boot\n", FW_VERSION);
#if DY_USE_SERIAL1
  Serial.println("# UART: Serial1 TX-only D4/GPIO2 -> DY-SV17F IO1/RXD");
#else
  Serial.println("# UART: SoftwareSerial TX D7/GPIO13 -> DY-SV17F IO1/RXD");
#endif

  pinMode(DY_BUSY_PIN, INPUT);  // CON3 is pushed by the module; 10 kΩ pull-up is on the board side
  loadCfg();

  dy::begin();
  dy::init(cfg.volume);

  setupWifi();
  MDNS.begin(MDNS_NAME);
  MDNS.addService("http", "tcp", 80);
  setupOta();
  alertsSetup();

  server.on("/", [] { server.send_P(200, "text/html", PAGE); });
  server.on("/api/status", [] { server.send(200, "application/json", statusJson()); });
  server.on("/api/tracks", [] { server.send_P(200, "application/json", TRACKS_JSON); });
  server.on("/api/play", HTTP_POST, handlePlay);
  server.on("/api/play", HTTP_GET, handlePlay);  // convenient from a browser
  server.on("/api/stop", HTTP_POST, [] { doStop(); server.send(200, "application/json", statusJson()); });
  server.on("/api/volume", HTTP_POST, handleVolume);
  server.on("/api/cfg", HTTP_POST, handleCfg);
  server.begin();
}

void loop() {
  server.handleClient();
  MDNS.update();
  ArduinoOTA.handle();
  mqttTick();
  pollMagtest();  // stub — trigger-input side not included
  alertsTick();
  if (playUntilMs) {
    if (busyPin()) sawBusyHigh = true;
    // Datasheet: CON3 is HIGH while playing. If we saw that, clear "playing"
    // when it drops. If BUSY is unwired or inverted, the timeout still ends it.
    if (sawBusyHigh && !busyPin() && (millis() - lastChimeMs) > 250)
      playUntilMs = 0;
    else if ((int32_t)(millis() - playUntilMs) >= 0)
      playUntilMs = 0;
  }
  if (mqtt.connected() && millis() - lastHealth > 30000) {
    lastHealth = millis();
    mqttPublishHealth();
  }
}
