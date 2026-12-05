/*
 * Ranch backup outdoor thermometer
 * Board: Wemos / LOLIN D1 mini (ESP8266), 4MB flash, 2MB FS / ~1019KB OTA
 *
 * Wiring (DS18B20, normal powered mode — not parasite power):
 *   VDD -> 3V3
 *   GND -> GND
 *   DQ  -> D2 (GPIO4)
 *   4.7k pull-up between DQ and 3V3
 * Avoid boot-strap pins D3 (GPIO0), D4 (GPIO2), and D8 (GPIO15).
 *
 * Main-station poll URL (verified read-only on ranch-bridge, 23 Nov 2026):
 *   http://RANCH_BRIDGE_IP:8080/api/current
 *   JSON fields: tempf (deg F, calibrated) and ts (ISO-8601).
 *   /latest.json is the same payload. Change MAIN_CURRENT_URL if needed.
 *
 * Modes:
 *   STANDALONE  — main station offline; report local temp only, no mismatch flags
 *   COMPARATOR  — main station online; cross-check and flag persistent mismatches
 *
 * Wi-Fi / OTA passwords live in secrets.h (never printed to Serial).
 * Nothing here is flashed until authorized.
 */

#include <ESP8266WiFi.h>
#include <ESP8266WebServer.h>
#include <ESP8266HTTPClient.h>
#include <ESP8266mDNS.h>
#include <ArduinoOTA.h>
#include <WiFiClient.h>
#include <OneWire.h>
#include <DallasTemperature.h>
#include <ArduinoJson.h>
#include "secrets.h"
#ifndef OTA_PASS
#ifdef OTA_PASSWORD
#define OTA_PASS OTA_PASSWORD
#else
#define OTA_PASS "YOUR_OTA_PASSWORD"
#endif
#endif
#include <time.h>
#include <math.h>
#include <string.h>
#include <stdlib.h>

// ---------------- pins ----------------
// D2 = GPIO4 on the D1 mini. Do not move this to D3/D4/D8.
#ifndef ONE_WIRE_PIN
#define ONE_WIRE_PIN D2
#endif

// ---------------- main station ----------------
#ifndef MAIN_CURRENT_URL
#define MAIN_CURRENT_URL "http://RANCH_BRIDGE_IP:8080/api/current"
#endif
#ifndef MAIN_TEMP_KEY
#define MAIN_TEMP_KEY "tempf"
#endif
#ifndef MAIN_TS_KEY
#define MAIN_TS_KEY "ts"
#endif

// ---------------- timing (all non-blocking) ----------------
#ifndef LOCAL_SAMPLE_MS
#define LOCAL_SAMPLE_MS 15000UL
#endif
#ifndef MAIN_POLL_MS
#define MAIN_POLL_MS 30000UL
#endif
#ifndef WIFI_RETRY_MS
#define WIFI_RETRY_MS 20000UL
#endif
#ifndef HTTP_TIMEOUT_MS
#define HTTP_TIMEOUT_MS 2500
#endif

// ---------------- mode switching ----------------
// Offline if N failed polls in a row, or the last main sample is older than X seconds.
// Return to COMPARATOR only after M consecutive fresh, good polls (hysteresis).
#ifndef MAIN_OFFLINE_FAILS
#define MAIN_OFFLINE_FAILS 3
#endif
#ifndef MAIN_STALE_SEC
#define MAIN_STALE_SEC 600L
#endif
#ifndef MAIN_ONLINE_OK_POLLS
#define MAIN_ONLINE_OK_POLLS 3
#endif

// ---------------- comparison ----------------
#ifndef TOLERANCE_F
#define TOLERANCE_F 3.0f
#endif
#ifndef MISMATCH_HYSTERESIS_F
#define MISMATCH_HYSTERESIS_F 0.5f
#endif
#ifndef MISMATCH_PERSIST_COUNT
#define MISMATCH_PERSIST_COUNT 6
#endif
#ifndef MISMATCH_PERSIST_MS
#define MISMATCH_PERSIST_MS (10UL * 60UL * 1000UL)
#endif
#ifndef SMOOTH_WINDOW
#define SMOOTH_WINDOW 5
#endif
#ifndef TEMP_MIN_F
#define TEMP_MIN_F -40.0f
#endif
#ifndef TEMP_MAX_F
#define TEMP_MAX_F 150.0f
#endif
#ifndef MAX_ROC_F_PER_MIN
#define MAX_ROC_F_PER_MIN 15.0f
#endif
#ifndef STUCK_MS
#define STUCK_MS (3UL * 60UL * 60UL * 1000UL)
#endif
#ifndef STUCK_EPS_F
#define STUCK_EPS_F 0.12f
#endif

// ---------------- optional MQTT / alert (off by default) ----------------
#ifndef MQTT_ENABLED
#define MQTT_ENABLED 0
#endif
#ifndef MQTT_BROKER
#define MQTT_BROKER "RANCH_BRIDGE_IP"
#endif
#ifndef MQTT_PORT
#define MQTT_PORT 1883
#endif
#ifndef MQTT_TOPIC
#define MQTT_TOPIC "ranch/weather/backup-thermo"
#endif
#ifndef MQTT_RETRY_MS
#define MQTT_RETRY_MS 15000UL
#endif
#ifndef ALERT_ENABLED
#define ALERT_ENABLED 0
#endif
#ifndef ALERT_URL
#define ALERT_URL ""
#endif

#ifndef HOSTNAME
#define HOSTNAME "backup-thermo"
#endif
#ifndef HTTP_PORT
#define HTTP_PORT 80
#endif

#if MQTT_ENABLED
#include <PubSubClient.h>
#endif

// DS18B20 power-on reset value (deg C) and Dallas disconnect sentinel.
static const float DS_POR_C = 85.0f;
static const float DS_DISCONNECT_C = DEVICE_DISCONNECTED_C;

enum Mode : uint8_t { MODE_STANDALONE = 0, MODE_COMPARATOR = 1 };
enum Status : uint8_t {
  ST_OK = 0,
  ST_MISMATCH,
  ST_MAIN_STALE,
  ST_MAIN_DOWN,
  ST_SENSOR_FAULT
};

static const char* modeName(Mode m) {
  return (m == MODE_COMPARATOR) ? "COMPARATOR" : "STANDALONE";
}

static const char* statusName(Status s) {
  switch (s) {
    case ST_OK: return "OK";
    case ST_MISMATCH: return "MISMATCH";
    case ST_MAIN_STALE: return "MAIN_STALE";
    case ST_MAIN_DOWN: return "MAIN_DOWN";
    case ST_SENSOR_FAULT: return "SENSOR_FAULT";
    default: return "UNKNOWN";
  }
}

struct Sample {
  bool valid = false;
  float rawF = NAN;
  float smoothF = NAN;
  uint32_t ms = 0;
  time_t unixTs = 0;      // 0 if unknown
  char iso[40] = {0};
};

struct MedianBuf {
  float v[SMOOTH_WINDOW];
  uint8_t n = 0;
  uint8_t i = 0;
  void push(float x) {
    v[i] = x;
    i = (uint8_t)((i + 1) % SMOOTH_WINDOW);
    if (n < SMOOTH_WINDOW) n++;
  }
  void reset() { n = 0; i = 0; }
  float median() const {
    if (n == 0) return NAN;
    float tmp[SMOOTH_WINDOW];
    for (uint8_t k = 0; k < n; k++) tmp[k] = v[k];
    for (uint8_t a = 1; a < n; a++) {
      float key = tmp[a];
      int b = a - 1;
      while (b >= 0 && tmp[b] > key) {
        tmp[b + 1] = tmp[b];
        b--;
      }
      tmp[b + 1] = key;
    }
    if (n & 1) return tmp[n / 2];
    return 0.5f * (tmp[n / 2 - 1] + tmp[n / 2]);
  }
};

OneWire oneWire(ONE_WIRE_PIN);
DallasTemperature dallas(&oneWire);
ESP8266WebServer server(HTTP_PORT);
WiFiClient httpWifi;

#if MQTT_ENABLED
WiFiClient mqttWifi;
PubSubClient mqtt(mqttWifi);
uint32_t lastMqttTryMs = 0;
uint32_t lastMqttPubMs = 0;
#endif

Mode mode = MODE_STANDALONE;
Status status = ST_MAIN_DOWN;
char reason[128] = "starting";

Sample localSamp;
Sample mainSamp;
MedianBuf localMed;
MedianBuf mainMed;

bool localPresent = false;
uint8_t localRom[8] = {0};
char localRomHex[24] = "none";
bool localFault = false;
char localFaultWhy[80] = "";
uint32_t localStuckSinceMs = 0;
float localStuckRefF = NAN;
uint32_t lastLocalReqMs = 0;
uint32_t localReadyMs = 0;
bool localConvPending = false;
bool printedFirstTemp = false;

int mainFailStreak = 0;
int mainOkStreak = 0;
uint32_t lastMainPollMs = 0;
uint32_t lastMainTsChangeMs = 0;
char lastMainTsSeen[40] = {0};
bool mainEverOk = false;
bool mainLastPollFresh = false;
bool mainLastPollFailed = false;

int mismatchCount = 0;
uint32_t mismatchSinceMs = 0;
bool mismatchLatched = false;

bool ntpStarted = false;
bool otaBegun = false;
bool wifiWasConnected = false;
uint32_t lastWifiTryMs = 0;
uint32_t bootMs = 0;

Status lastAlertStatus = ST_OK;
bool alertArmed = false;

// ---------- helpers ----------
static bool finiteF(float x) {
  return !isnan(x) && !isinf(x);
}

static int32_t daysFromCivil(int y, unsigned m, unsigned d) {
  y -= (m <= 2);
  const int era = (y >= 0 ? y : y - 399) / 400;
  const unsigned yoe = (unsigned)(y - era * 400);
  const unsigned doy = (153u * (m + (m > 2 ? -3u : 9u)) + 2u) / 5u + d - 1u;
  const unsigned doe = yoe * 365u + yoe / 4u - yoe / 100u + doy;
  return (int32_t)era * 146097 + (int32_t)doe - 719468;
}

static time_t civilToUnix(int y, int mo, int d, int h, int mi, int se) {
  const int32_t days = daysFromCivil(y, (unsigned)mo, (unsigned)d);
  return (time_t)days * 86400L + (time_t)h * 3600L + (time_t)mi * 60L + se;
}

static bool parseIso8601ToUnix(const char* s, time_t* out) {
  if (!s || !s[0] || !out) return false;
  int y = 0, mo = 0, d = 0, h = 0, mi = 0, se = 0;
  if (sscanf(s, "%d-%d-%dT%d:%d:%d", &y, &mo, &d, &h, &mi, &se) < 6) return false;
  if (mo < 1 || mo > 12 || d < 1 || d > 31) return false;

  const char* t = strchr(s, 'T');
  if (!t) t = strchr(s, 't');
  if (!t) return false;
  const char* p = strchr(t + 1, ':');
  if (!p) return false;
  p = strchr(p + 1, ':');
  if (!p) return false;
  p += 1;
  while (*p >= '0' && *p <= '9') p++;
  if (*p == '.') {
    p++;
    while (*p >= '0' && *p <= '9') p++;
  }

  int offsec = 0;
  if (*p == 'Z' || *p == 'z' || *p == '\0') {
    offsec = 0;
  } else if (*p == '+' || *p == '-') {
    const int sign = (*p == '-') ? -1 : 1;
    int oh = 0, om = 0;
    const char* tz = p + 1;
    if (strchr(tz, ':')) {
      sscanf(tz, "%d:%d", &oh, &om);
    } else {
      int raw = 0;
      sscanf(tz, "%d", &raw);
      if (raw >= 100 || raw <= -100) {
        oh = abs(raw) / 100;
        om = abs(raw) % 100;
      } else {
        oh = abs(raw);
        om = 0;
      }
    }
    offsec = sign * (oh * 3600 + om * 60);
  }
  *out = civilToUnix(y, mo, d, h, mi, se) - offsec;
  return true;
}

static bool ntpReady() {
  time_t now = time(nullptr);
  return now > 1700000000;
}

static void formatNowIso(char* buf, size_t n) {
  if (!buf || n < 21) return;
  if (!ntpReady()) {
    snprintf(buf, n, "uptime-%lus", (unsigned long)((millis() - bootMs) / 1000UL));
    return;
  }
  const time_t now = time(nullptr);
  struct tm tmv;
  gmtime_r(&now, &tmv);
  snprintf(buf, n, "%04d-%02d-%02dT%02d:%02d:%02dZ",
           tmv.tm_year + 1900, tmv.tm_mon + 1, tmv.tm_mday,
           tmv.tm_hour, tmv.tm_min, tmv.tm_sec);
}

static void romToHex(const uint8_t* rom, char* out, size_t n) {
  if (!out || n < 24) return;
  snprintf(out, n, "%02X%02X%02X%02X%02X%02X%02X%02X",
           rom[0], rom[1], rom[2], rom[3], rom[4], rom[5], rom[6], rom[7]);
}

static long mainAgeSec() {
  if (mainSamp.unixTs > 0 && ntpReady()) {
    long age = (long)(time(nullptr) - mainSamp.unixTs);
    return age;
  }
  if (lastMainTsChangeMs != 0 && lastMainTsSeen[0]) {
    return (long)((millis() - lastMainTsChangeMs) / 1000UL);
  }
  return -1;
}

static bool mainDataIsStale() {
  if (!mainSamp.valid && !lastMainTsSeen[0]) return false;
  const long age = mainAgeSec();
  if (age < 0) return false;
  return age > MAIN_STALE_SEC;
}

static bool wifiCredsPresent() {
  return (WIFI_SSID[0] != '\0') && strcmp(WIFI_SSID, "YOUR_WIFI_SSID") != 0;
}

// ---------- sensor ----------
static void scanDs18b20() {
  dallas.begin();
  dallas.setWaitForConversion(false);
  dallas.setResolution(12);
  localPresent = false;
  memset(localRom, 0, sizeof(localRom));
  strncpy(localRomHex, "none", sizeof(localRomHex) - 1);

  const int n = dallas.getDeviceCount();
  Serial.printf("DS18B20 scan: getDeviceCount=%d\n", n);
  if (n <= 0) {
    // Fallback search in case the library count is stale.
    if (oneWire.search(localRom)) {
      localPresent = true;
      romToHex(localRom, localRomHex, sizeof(localRomHex));
      Serial.printf("DS18B20 found (OneWire search) ROM %s\n", localRomHex);
      oneWire.reset_search();
    } else {
      Serial.println("DS18B20 not found");
      oneWire.reset_search();
    }
    return;
  }
  if (dallas.getAddress(localRom, 0)) {
    localPresent = true;
    romToHex(localRom, localRomHex, sizeof(localRomHex));
    Serial.printf("DS18B20 found ROM %s\n", localRomHex);
  } else {
    Serial.println("DS18B20 not found (no address)");
  }
}

static bool classifyLocalTempC(float c, float* outF, char* why, size_t whyN) {
  if (!finiteF(c) || c <= DS_DISCONNECT_C + 0.05f) {
    snprintf(why, whyN, "DS18B20 disconnect or CRC fail (%.1f C)", c);
    return false;
  }
  if (fabsf(c - DS_POR_C) < 0.05f) {
    snprintf(why, whyN, "DS18B20 power-on value 85 C");
    return false;
  }
  const float f = c * 1.8f + 32.0f;
  if (f < TEMP_MIN_F || f > TEMP_MAX_F) {
    snprintf(why, whyN, "local temp out of range (%.1f F)", f);
    return false;
  }
  *outF = f;
  why[0] = '\0';
  return true;
}

static void noteLocalValue(float f) {
  const uint32_t now = millis();
  if (localSamp.valid && finiteF(localSamp.rawF)) {
    const float dtMin = (now - localSamp.ms) / 60000.0f;
    if (dtMin > 0.02f) {
      const float roc = fabsf(f - localSamp.rawF) / dtMin;
      if (roc > MAX_ROC_F_PER_MIN) {
        localFault = true;
        snprintf(localFaultWhy, sizeof(localFaultWhy),
                 "implausible rate of change (%.1f F/min)", roc);
        // Still record the sample so the page shows what was read.
      }
    }
    if (fabsf(f - localStuckRefF) > STUCK_EPS_F) {
      localStuckRefF = f;
      localStuckSinceMs = now;
    } else if ((now - localStuckSinceMs) >= STUCK_MS) {
      localFault = true;
      snprintf(localFaultWhy, sizeof(localFaultWhy),
               "local temperature stuck for %lu h",
               (unsigned long)(STUCK_MS / 3600000UL));
    }
  } else {
    localStuckRefF = f;
    localStuckSinceMs = now;
  }

  localMed.push(f);
  localSamp.rawF = f;
  localSamp.smoothF = localMed.median();
  localSamp.valid = true;
  localSamp.ms = now;
  localSamp.unixTs = ntpReady() ? time(nullptr) : 0;
  formatNowIso(localSamp.iso, sizeof(localSamp.iso));

  if (!printedFirstTemp) {
    printedFirstTemp = true;
    Serial.printf("First local temperature: %.2f F (smooth %.2f F)\n",
                  localSamp.rawF, localSamp.smoothF);
  } else {
    Serial.printf("Local temp: %.2f F  smooth=%.2f F  mode=%s  status=%s\n",
                  localSamp.rawF, localSamp.smoothF, modeName(mode), statusName(status));
  }
}

static void startLocalConversion() {
  if (!localPresent) {
    scanDs18b20();
    if (!localPresent) {
      localFault = true;
      snprintf(localFaultWhy, sizeof(localFaultWhy), "DS18B20 not found on GPIO%d", ONE_WIRE_PIN);
      localSamp.valid = false;
      return;
    }
  }
  dallas.requestTemperatures();
  localConvPending = true;
  lastLocalReqMs = millis();
  // 12-bit conversion is 750 ms; add a little slop so we don't read early.
  localReadyMs = lastLocalReqMs + dallas.millisToWaitForConversion() + 80;
}

static float readLocalTempC() {
  float c = localPresent ? dallas.getTempC(localRom) : dallas.getTempCByIndex(0);
  if (finiteF(c) && c > DS_DISCONNECT_C + 0.05f) return c;
  // Retry the scratchpad read once; Wi-Fi can glitch a single OneWire CRC.
  ArduinoOTA.handle();
  c = localPresent ? dallas.getTempC(localRom) : dallas.getTempCByIndex(0);
  if (finiteF(c) && c > DS_DISCONNECT_C + 0.05f) return c;
  dallas.requestTemperatures();
  const uint32_t waitUntil = millis() + dallas.millisToWaitForConversion() + 80;
  while ((int32_t)(millis() - waitUntil) < 0) {
    ArduinoOTA.handle();
    server.handleClient();
    yield();
  }
  return localPresent ? dallas.getTempC(localRom) : dallas.getTempCByIndex(0);
}

static void finishLocalConversion() {
  if (!localConvPending) return;
  if ((int32_t)(millis() - localReadyMs) < 0) return;
  localConvPending = false;

  const float c = readLocalTempC();
  float f = NAN;
  char why[80];
  if (!classifyLocalTempC(c, &f, why, sizeof(why))) {
    localFault = true;
    strncpy(localFaultWhy, why, sizeof(localFaultWhy) - 1);
    Serial.printf("SENSOR_FAULT: %s\n", localFaultWhy);
    return;
  }
  // A good read clears fault unless we immediately re-detect a ROC/stuck issue.
  localFault = false;
  localFaultWhy[0] = '\0';
  noteLocalValue(f);
}

// ---------- main station HTTP ----------
static bool pollMainStation() {
  mainLastPollFresh = false;
  mainLastPollFailed = false;
  lastMainPollMs = millis();

  if (WiFi.status() != WL_CONNECTED) {
    mainLastPollFailed = true;
    return false;
  }

  HTTPClient http;
  http.setTimeout(HTTP_TIMEOUT_MS);
  http.setFollowRedirects(HTTPC_STRICT_FOLLOW_REDIRECTS);
  if (!http.begin(httpWifi, MAIN_CURRENT_URL)) {
    mainLastPollFailed = true;
    Serial.println("Main poll: http.begin failed");
    return false;
  }
  const int code = http.GET();
  String body;
  if (code > 0) body = http.getString();
  http.end();
  ArduinoOTA.handle();

  if (code != 200) {
    mainLastPollFailed = true;
    Serial.printf("Main poll failed: HTTP %d\n", code);
    return false;
  }

  JsonDocument doc;
  const DeserializationError err = deserializeJson(doc, body);
  if (err) {
    mainLastPollFailed = true;
    Serial.printf("Main poll: JSON parse error (%s)\n", err.c_str());
    return false;
  }
  if (doc[MAIN_TEMP_KEY].isNull()) {
    mainLastPollFailed = true;
    Serial.println("Main poll: tempf missing");
    return false;
  }

  const float f = doc[MAIN_TEMP_KEY].as<float>();
  if (!finiteF(f)) {
    mainLastPollFailed = true;
    Serial.println("Main poll: tempf not numeric");
    return false;
  }

  const char* ts = doc[MAIN_TS_KEY].isNull() ? "" : doc[MAIN_TS_KEY].as<const char*>();
  if (ts && ts[0]) {
    if (strcmp(ts, lastMainTsSeen) != 0) {
      strncpy(lastMainTsSeen, ts, sizeof(lastMainTsSeen) - 1);
      lastMainTsChangeMs = millis();
    } else if (lastMainTsChangeMs == 0) {
      lastMainTsChangeMs = millis();
    }
    strncpy(mainSamp.iso, ts, sizeof(mainSamp.iso) - 1);
    time_t unixTs = 0;
    if (parseIso8601ToUnix(ts, &unixTs)) mainSamp.unixTs = unixTs;
  } else {
    mainSamp.iso[0] = '\0';
    mainSamp.unixTs = ntpReady() ? time(nullptr) : 0;
    lastMainTsChangeMs = millis();
  }

  mainMed.push(f);
  mainSamp.rawF = f;
  mainSamp.smoothF = mainMed.median();
  mainSamp.valid = true;
  mainSamp.ms = millis();

  const bool stale = mainDataIsStale();
  mainLastPollFresh = !stale;
  if (stale) {
    Serial.printf("Main poll: got tempf=%.2f F but data is STALE (age %ld s)\n",
                  f, mainAgeSec());
  } else {
    Serial.printf("Main poll: tempf=%.2f F  ts=%s  age=%ld s\n",
                  f, mainSamp.iso[0] ? mainSamp.iso : "n/a", mainAgeSec());
  }
  return true;
}

static void updateMode() {
  const Mode before = mode;
  const bool stale = mainDataIsStale();

  if (mainLastPollFailed) {
    if (mainFailStreak < 10000) mainFailStreak++;
    mainOkStreak = 0;
  } else if (mainLastPollFresh) {
    mainFailStreak = 0;
    if (mainOkStreak < 10000) mainOkStreak++;
    mainEverOk = true;
  } else {
    // Reachable but stale: not a failure, not a fresh ok poll.
    mainOkStreak = 0;
  }

  const bool offline = (mainFailStreak >= MAIN_OFFLINE_FAILS) || stale || !mainEverOk;

  if (mode == MODE_COMPARATOR) {
    if (offline) {
      mode = MODE_STANDALONE;
      mismatchCount = 0;
      mismatchSinceMs = 0;
      mismatchLatched = false;
    }
  } else {
    if (mainOkStreak >= MAIN_ONLINE_OK_POLLS && !stale) {
      mode = MODE_COMPARATOR;
    } else {
      mode = MODE_STANDALONE;
    }
  }

  if (mode != before) {
    Serial.printf("Mode change: %s -> %s (fail=%d ok=%d stale=%s)\n",
                  modeName(before), modeName(mode),
                  mainFailStreak, mainOkStreak, stale ? "yes" : "no");
  }
}

static void updateStatus() {
  if (localFault || !localSamp.valid) {
    status = ST_SENSOR_FAULT;
    if (localFaultWhy[0]) {
      strncpy(reason, localFaultWhy, sizeof(reason) - 1);
    } else {
      strncpy(reason, "local sensor has no valid reading yet", sizeof(reason) - 1);
    }
    return;
  }

  if (mode == MODE_STANDALONE) {
    mismatchCount = 0;
    mismatchSinceMs = 0;
    mismatchLatched = false;
    // Prefer MAIN_STALE when the dashboard is reachable but the sample is old.
    if (mainSamp.valid && mainDataIsStale()) {
      status = ST_MAIN_STALE;
      snprintf(reason, sizeof(reason),
               "standalone: main data stale (%ld s old)", mainAgeSec());
    } else if (!mainSamp.valid || mainFailStreak >= MAIN_OFFLINE_FAILS) {
      status = ST_MAIN_DOWN;
      snprintf(reason, sizeof(reason),
               "standalone: main unreachable (%d failed polls)", mainFailStreak);
    } else {
      // Waiting for hysteresis before entering COMPARATOR.
      status = ST_MAIN_DOWN;
      snprintf(reason, sizeof(reason),
               "standalone: waiting for %d fresh polls (have %d)",
               MAIN_ONLINE_OK_POLLS, mainOkStreak);
    }
    return;
  }

  // COMPARATOR — both sides considered live. No mismatch flags in STANDALONE.
  if (!mainSamp.valid) {
    status = ST_MAIN_DOWN;
    strncpy(reason, "comparator missing main sample", sizeof(reason) - 1);
    return;
  }

  const float a = finiteF(localSamp.smoothF) ? localSamp.smoothF : localSamp.rawF;
  const float b = finiteF(mainSamp.smoothF) ? mainSamp.smoothF : mainSamp.rawF;
  const float delta = a - b;
  const float band = mismatchLatched ? (TOLERANCE_F - MISMATCH_HYSTERESIS_F) : TOLERANCE_F;
  const uint32_t now = millis();

  // If the main reading is stuck for hours while local is still moving, treat
  // that as an out-of-band condition so the same persistence window can flag it.
  bool stuckDisagree = false;
  static float mainStuckRef = NAN;
  static uint32_t mainStuckSince = 0;
  if (!finiteF(mainStuckRef) || fabsf(b - mainStuckRef) > STUCK_EPS_F) {
    mainStuckRef = b;
    mainStuckSince = now;
  } else if ((now - mainStuckSince) >= STUCK_MS &&
             finiteF(localSamp.smoothF) &&
             fabsf(localSamp.smoothF - b) > TOLERANCE_F) {
    stuckDisagree = true;
  }

  if (fabsf(delta) > band || stuckDisagree) {
    if (mismatchCount == 0) mismatchSinceMs = now;
    if (mismatchCount < 10000) mismatchCount++;
    const bool persisted = (mismatchCount >= MISMATCH_PERSIST_COUNT) &&
                           ((now - mismatchSinceMs) >= MISMATCH_PERSIST_MS);
    if (persisted) {
      mismatchLatched = true;
      status = ST_MISMATCH;
      if (stuckDisagree && !(fabsf(delta) > band)) {
        snprintf(reason, sizeof(reason),
                 "main temperature stuck while local moved (local %.1f F, main %.1f F)",
                 a, b);
      } else {
        snprintf(reason, sizeof(reason),
                 "smoothed delta %.1f F exceeds %.1f F for %d checks / %lu min",
                 delta, TOLERANCE_F, mismatchCount,
                 (unsigned long)((now - mismatchSinceMs) / 60000UL));
      }
      return;
    }
    status = ST_OK;
    snprintf(reason, sizeof(reason),
             "delta %.1f F is outside band, waiting for persistence (%d/%d, %lu s)",
             delta, mismatchCount, MISMATCH_PERSIST_COUNT,
             (unsigned long)((now - mismatchSinceMs) / 1000UL));
    return;
  }

  mismatchCount = 0;
  mismatchSinceMs = 0;
  mismatchLatched = false;
  status = ST_OK;
  snprintf(reason, sizeof(reason),
           "smoothed delta %.1f F within %.1f F band", delta, TOLERANCE_F);
}

// ---------- web ----------
static void handleJson() {
  JsonDocument doc;
  doc["mode"] = modeName(mode);
  doc["status"] = statusName(status);
  doc["reason"] = reason;
  if (localSamp.valid) {
    doc["local_tempf"] = localSamp.rawF;
    if (finiteF(localSamp.smoothF)) doc["local_tempf_smooth"] = localSamp.smoothF;
    else doc["local_tempf_smooth"] = nullptr;
  } else {
    doc["local_tempf"] = nullptr;
    doc["local_tempf_smooth"] = nullptr;
  }
  if (mainSamp.valid) {
    doc["main_tempf"] = mainSamp.rawF;
    if (finiteF(mainSamp.smoothF)) doc["main_tempf_smooth"] = mainSamp.smoothF;
    else doc["main_tempf_smooth"] = nullptr;
  } else {
    doc["main_tempf"] = nullptr;
    doc["main_tempf_smooth"] = nullptr;
  }
  if (localSamp.valid && mainSamp.valid) {
    doc["delta_f"] = localSamp.rawF - mainSamp.rawF;
    const float a = finiteF(localSamp.smoothF) ? localSamp.smoothF : localSamp.rawF;
    const float b = finiteF(mainSamp.smoothF) ? mainSamp.smoothF : mainSamp.rawF;
    doc["delta_smooth_f"] = a - b;
  } else {
    doc["delta_f"] = nullptr;
    doc["delta_smooth_f"] = nullptr;
  }
  doc["uptime_s"] = (millis() - bootMs) / 1000UL;
  doc["local_ts"] = localSamp.iso[0] ? localSamp.iso : nullptr;
  doc["main_ts"] = mainSamp.iso[0] ? mainSamp.iso : nullptr;
  const long age = mainAgeSec();
  if (age >= 0) doc["main_age_s"] = age;
  else doc["main_age_s"] = nullptr;
  doc["main_fail_streak"] = mainFailStreak;
  doc["main_ok_streak"] = mainOkStreak;
  doc["ds18b20_rom"] = localRomHex;
  doc["ds18b20_found"] = localPresent;
  doc["wifi_connected"] = (WiFi.status() == WL_CONNECTED);
  if (WiFi.status() == WL_CONNECTED) {
    doc["wifi_rssi"] = WiFi.RSSI();
    doc["ip"] = WiFi.localIP().toString();
  } else {
    doc["wifi_rssi"] = nullptr;
    doc["ip"] = nullptr;
  }
  doc["hostname"] = HOSTNAME;
  doc["main_url"] = MAIN_CURRENT_URL;
  doc["tolerance_f"] = TOLERANCE_F;

  String out;
  serializeJson(doc, out);
  server.sendHeader("Cache-Control", "no-store");
  server.sendHeader("Access-Control-Allow-Origin", "*");
  server.send(200, "application/json", out);
}

static const char INDEX_HTML[] PROGMEM = R"HTML(<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>Backup outdoor thermometer</title>
<style>
:root { --bg:#0f1410; --card:#1a231c; --text:#e8efe6; --muted:#9aab9a;
        --ok:#7cb87c; --warn:#d4a574; --bad:#d0776a; --border:#2a362c; }
*{box-sizing:border-box}
body{margin:0;font-family:Segoe UI,system-ui,sans-serif;background:#0f1410;color:var(--text);min-height:100vh}
header,main{max-width:720px;margin:0 auto;padding:20px}
h1{font-size:1.25rem;margin:0 0 .25rem}
.sub{color:var(--muted);font-size:.9rem}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;margin:18px 0}
.card{background:var(--card);border:1px solid var(--border);border-radius:12px;padding:14px 16px}
.label{color:var(--muted);font-size:.75rem;text-transform:uppercase;letter-spacing:.04em}
.value{font-size:1.6rem;font-weight:650;margin-top:4px}
.unit{font-size:.9rem;color:var(--muted);font-weight:500}
.ok{color:var(--ok)}.warn{color:var(--warn)}.bad{color:var(--bad)}
#reason{color:var(--muted);line-height:1.4}
footer{color:var(--muted);font-size:.8rem;margin-top:24px}
</style>
</head>
<body>
<header>
  <h1>Backup outdoor thermometer</h1>
  <div class="sub">DS18B20 standalone / cross-check vs ranch weather station</div>
</header>
<main>
  <div class="grid">
    <div class="card"><div class="label">Mode</div><div class="value" id="mode">—</div></div>
    <div class="card"><div class="label">Status</div><div class="value" id="status">—</div></div>
    <div class="card"><div class="label">Local</div><div class="value" id="local">—</div></div>
    <div class="card"><div class="label">Main station</div><div class="value" id="main">—</div></div>
    <div class="card"><div class="label">Delta</div><div class="value" id="delta">—</div></div>
    <div class="card"><div class="label">Uptime</div><div class="value" id="uptime">—</div></div>
  </div>
  <p id="reason"></p>
  <p class="sub" id="meta"></p>
</main>
<footer>Auto-refresh ~10s · /json · hostname backup-thermo</footer>
<script>
function fmt(v, u){ if(v===null||v===undefined||v==='') return '—'; return Number(v).toFixed(1)+' <span class="unit">'+u+'</span>'; }
function cls(st){
  if(st==='OK') return 'ok';
  if(st==='MISMATCH'||st==='SENSOR_FAULT') return 'bad';
  return 'warn';
}
function up(s){ if(s==null) return '—'; const h=Math.floor(s/3600), m=Math.floor((s%3600)/60); return h+'h '+m+'m'; }
async function tick(){
  try{
    const d = await (await fetch('/json?_='+Date.now(),{cache:'no-store'})).json();
    document.getElementById('mode').textContent = d.mode||'—';
    const st = d.status||'—';
    const el = document.getElementById('status');
    el.textContent = st;
    el.className = 'value '+cls(st);
    document.getElementById('local').innerHTML = fmt(d.local_tempf,'°F');
    document.getElementById('main').innerHTML = fmt(d.main_tempf,'°F');
    document.getElementById('delta').innerHTML = fmt(d.delta_smooth_f||d.delta_f,'°F');
    document.getElementById('uptime').textContent = up(d.uptime_s);
    document.getElementById('reason').textContent = d.reason||'';
    document.getElementById('meta').textContent =
      (d.ip?('IP '+d.ip+' · '):'offline · ')+
      (d.ds18b20_found?('ROM '+d.ds18b20_rom):'no DS18B20')+
      (d.main_ts?(' · main ts '+d.main_ts):'');
  }catch(e){
    document.getElementById('reason').textContent = 'waiting for /json';
  }
}
tick(); setInterval(tick, 10000);
</script>
</body>
</html>
)HTML";

static void handleRoot() {
  server.sendHeader("Cache-Control", "no-store");
  server.send_P(200, "text/html; charset=utf-8", INDEX_HTML);
}

static void handleNotFound() {
  server.send(404, "text/plain", "not found\n");
}

// ---------- optional MQTT / alerts ----------
#if MQTT_ENABLED
static void mqttEnsure() {
  if (WiFi.status() != WL_CONNECTED) return;
  if (mqtt.connected()) return;
  if ((millis() - lastMqttTryMs) < MQTT_RETRY_MS) return;
  lastMqttTryMs = millis();
  mqtt.setServer(MQTT_BROKER, MQTT_PORT);
  // Username/password may be empty placeholders; never printed.
  const char* user = (MQTT_USER[0] && strcmp(MQTT_USER, "") != 0) ? MQTT_USER : nullptr;
  const char* pass = (MQTT_PASS[0] && strcmp(MQTT_PASS, "") != 0) ? MQTT_PASS : nullptr;
  if (mqtt.connect(HOSTNAME, user, pass)) {
    Serial.println("MQTT connected");
  } else {
    Serial.printf("MQTT connect failed, rc=%d\n", mqtt.state());
  }
}

static void mqttPublish() {
  if (!mqtt.connected()) return;
  if ((millis() - lastMqttPubMs) < 15000UL && lastMqttPubMs != 0) return;
  lastMqttPubMs = millis();
  JsonDocument doc;
  doc["mode"] = modeName(mode);
  doc["status"] = statusName(status);
  doc["reason"] = reason;
  if (localSamp.valid) doc["local_tempf"] = localSamp.rawF;
  if (mainSamp.valid) doc["main_tempf"] = mainSamp.rawF;
  if (localSamp.valid && mainSamp.valid) doc["delta_f"] = localSamp.rawF - mainSamp.rawF;
  doc["uptime_s"] = (millis() - bootMs) / 1000UL;
  char buf[384];
  const size_t n = serializeJson(doc, buf, sizeof(buf));
  mqtt.publish(MQTT_TOPIC, buf, true);
  (void)n;
}
#endif

#if ALERT_ENABLED
static void maybeAlert() {
  if (!ALERT_URL[0]) return;
  if (WiFi.status() != WL_CONNECTED) return;
  if (!alertArmed) {
    lastAlertStatus = status;
    alertArmed = true;
    return;
  }
  if (status == lastAlertStatus) return;
  const bool interesting = (status == ST_MISMATCH || status == ST_SENSOR_FAULT);
  const bool wasInteresting = (lastAlertStatus == ST_MISMATCH || lastAlertStatus == ST_SENSOR_FAULT);
  lastAlertStatus = status;
  if (!interesting && !wasInteresting) return;

  HTTPClient http;
  http.setTimeout(HTTP_TIMEOUT_MS);
  if (!http.begin(httpWifi, ALERT_URL)) return;
  http.addHeader("Content-Type", "application/json");
  JsonDocument doc;
  doc["mode"] = modeName(mode);
  doc["status"] = statusName(status);
  doc["reason"] = reason;
  if (localSamp.valid) doc["local_tempf"] = localSamp.rawF;
  String body;
  serializeJson(doc, body);
  http.POST(body);
  http.end();
  ArduinoOTA.handle();
}
#endif

// ---------- wifi / OTA ----------
static void startNtp() {
  if (ntpStarted) return;
  // Unix UTC from NTP; TZ only affects localtime displays (we use gmtime).
  configTime(0, 0, "pool.ntp.org", "time.nist.gov", "time.google.com");
  setenv("TZ", "CST6CDT,M3.2.0,M11.1.0", 1);
  tzset();
  ntpStarted = true;
  Serial.println("NTP started");
}

static void startOta() {
  ArduinoOTA.setHostname(HOSTNAME);
  ArduinoOTA.setPassword(OTA_PASS);
  ArduinoOTA.onStart([]() {
    Serial.println("OTA start");
  });
  ArduinoOTA.onEnd([]() {
    Serial.println("\nOTA end");
  });
  ArduinoOTA.onError([](ota_error_t err) {
    Serial.printf("OTA error %u\n", (unsigned)err);
  });
  ArduinoOTA.begin();
  otaBegun = true;
  Serial.printf("OTA ready on %s (password is set, not printed)\n", HOSTNAME);
}

static void onWifiUp() {
  Serial.printf("Wi-Fi connected, IP %s  RSSI %d dBm\n",
                WiFi.localIP().toString().c_str(), WiFi.RSSI());
  startNtp();
  if (MDNS.begin(HOSTNAME)) {
    MDNS.addService("http", "tcp", 80);
    Serial.printf("mDNS started: http://%s/\n", HOSTNAME);
  } else {
    Serial.println("mDNS start failed");
  }
  startOta();
}

static void ensureWifi() {
  const uint32_t now = millis();
  const wl_status_t st = WiFi.status();
  if (st == WL_CONNECTED) {
    if (!wifiWasConnected) {
      wifiWasConnected = true;
      onWifiUp();
    }
    return;
  }
  if (wifiWasConnected) {
    wifiWasConnected = false;
    Serial.println("Wi-Fi lost; will retry (OTA handle still called)");
  }
  if (!wifiCredsPresent()) return;
  // Do not call WiFi.begin() while an attempt is still in progress — that
  // aborts association on the ESP8266. Wait out WIFI_RETRY_MS first.
  if (lastWifiTryMs != 0 && (now - lastWifiTryMs) < WIFI_RETRY_MS) return;
  lastWifiTryMs = now;
  Serial.printf("Wi-Fi connecting... (status=%d)\n", (int)st);
  WiFi.mode(WIFI_STA);
  WiFi.hostname(HOSTNAME);
  WiFi.setAutoReconnect(true);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
}

// ---------- setup / loop ----------
void setup() {
  bootMs = millis();
  Serial.begin(115200);
  delay(50);
  Serial.println();
  Serial.println(F("========================================"));
  Serial.println(F("Ranch backup outdoor thermometer boot"));
  Serial.println(F("board=ESP8266 D1 mini  flash=4M2M  host=backup-thermo"));
  Serial.printf("DS18B20 pin D2/GPIO%d, 4.7k pull-up required\n", ONE_WIRE_PIN);
  Serial.printf("Main URL: %s\n", MAIN_CURRENT_URL);
  Serial.println(F("========================================"));

  scanDs18b20();

  WiFi.persistent(false);
  WiFi.mode(WIFI_STA);
  WiFi.hostname(HOSTNAME);
  if (wifiCredsPresent()) {
    Serial.printf("Wi-Fi SSID configured (password not printed), starting STA\n");
    lastWifiTryMs = millis();
    WiFi.begin(WIFI_SSID, WIFI_PASS);
  } else {
    Serial.println("No Wi-Fi credentials in secrets.h; running standalone offline");
  }

  server.on("/", HTTP_GET, handleRoot);
  server.on("/json", HTTP_GET, handleJson);
  server.on("/api/current", HTTP_GET, handleJson);
  server.onNotFound(handleNotFound);
  server.begin();
  Serial.printf("HTTP server on port %d  (/ and /json)\n", HTTP_PORT);
  Serial.printf("Initial mode=%s status=%s\n", modeName(mode), statusName(status));

  // Kick the first conversion immediately so a reading appears in the first minute.
  startLocalConversion();
}

void loop() {
  // Always service OTA first, even if Wi-Fi dropped or the main station is down.
  ArduinoOTA.handle();
  server.handleClient();
  if (wifiWasConnected) MDNS.update();

  ensureWifi();

#if MQTT_ENABLED
  mqttEnsure();
  if (mqtt.connected()) mqtt.loop();
#endif

  finishLocalConversion();
  if (!localConvPending && (millis() - lastLocalReqMs) >= LOCAL_SAMPLE_MS) {
    startLocalConversion();
  }

  if ((millis() - lastMainPollMs) >= MAIN_POLL_MS || lastMainPollMs == 0) {
    if (WiFi.status() == WL_CONNECTED) {
      pollMainStation();
      updateMode();
      updateStatus();
      Serial.printf("After main poll: mode=%s status=%s\n",
                    modeName(mode), statusName(status));
    } else if (lastMainPollMs == 0 || (millis() - lastMainPollMs) >= MAIN_POLL_MS) {
      mainLastPollFailed = true;
      mainLastPollFresh = false;
      lastMainPollMs = millis();
      updateMode();
    }
  }

  updateStatus();

#if MQTT_ENABLED
  mqttPublish();
#endif
#if ALERT_ENABLED
  maybeAlert();
#endif
}
