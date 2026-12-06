#pragma once
// Optional weather auto-alerts. Included from driveway-chime.ino after doPlay().
// Compiled out unless ALERTS_ENABLE is 1 (config.h, default 0).
//
// Behaviour when enabled:
//  - Each active alert is keyed by its NWS id. A new id whose "event" maps to a
//    track (NWS_TRACKS in tracks.h) is announced once; the same id is never
//    replayed (optional repeat for warnings: ALERTS_REPEAT_WARN_MIN).
//  - Several new alerts at once: the highest-priority one plays first (table
//    order = severity order), the rest queue and play when the module is idle.
//  - Quiet hours: watches / advisories / all-clear are recorded but not played.
//    Warnings always play.
//  - When the last mapped alert ends, play All clear once (if enabled).
//  - Never interrupts a playing track; a vehicle chime will not cut off an alert.
#include <PubSubClient.h>

#if !ALERTS_ENABLE
inline void alertsSetup() {}
inline void alertsTick() {}
inline void alertsMqttSubscribe(PubSubClient&) {}
inline bool alertsOnMqtt(const String&, const String&) { return false; }
inline const char* alertsStatus() { return "disabled (build flag)"; }
#else
#include <time.h>
#if ALERTS_SOURCE == 1
#include <WiFiClientSecureBearSSL.h>
#endif

namespace alerts {

struct Active { char id[56]; uint8_t track; uint8_t warning; uint8_t seen; uint32_t lastPlayMs; };
static Active act[10];
static uint8_t queue[8];
static uint8_t qn = 0;
static bool hadAny = false;
#if ALERTS_SOURCE == 1
static uint32_t lastPollMs = 0;
#endif
static char status[48] = "starting";

inline const NwsTrack* lookup(const char* ev) {
  for (auto& m : NWS_TRACKS) if (strcmp(m.event, ev) == 0) return &m;
  return nullptr;
}

inline bool quietNow() {
  if (ALERTS_QUIET_START == ALERTS_QUIET_END) return false;
  time_t now = time(nullptr);
  if (now < 1700000000) return false;  // no NTP yet: fail loud, not silent
  struct tm lt;
  localtime_r(&now, &lt);
  int h = lt.tm_hour;
  return (ALERTS_QUIET_START > ALERTS_QUIET_END) ? (h >= ALERTS_QUIET_START || h < ALERTS_QUIET_END)
                                                 : (h >= ALERTS_QUIET_START && h < ALERTS_QUIET_END);
}

inline void enqueue(uint8_t track, bool warning) {
  if (!warning && quietNow()) { Serial.printf("# alert track %u held (quiet hours)\n", track); return; }
  for (uint8_t i = 0; i < qn; i++) if (queue[i] == track) return;
  if (qn >= sizeof queue) return;
  // keep queue sorted by track number = severity order from tracks.json
  uint8_t i = qn++;
  while (i > 0 && queue[i - 1] > track) { queue[i] = queue[i - 1]; i--; }
  queue[i] = track;
}

// Mark-and-sweep: begin() clears seen flags, see() marks/adds, end() expires.
inline void begin() { for (auto& a : act) a.seen = 0; }

inline void see(const char* id, const char* event) {
  const NwsTrack* m = lookup(event);
  if (!m) return;  // unmapped event (e.g. Special Weather Statement): ignore
  for (auto& a : act) if (a.id[0] && strcmp(a.id, id) == 0) {
    a.seen = 1;
    if (a.warning && ALERTS_REPEAT_WARN_MIN &&
        millis() - a.lastPlayMs > ALERTS_REPEAT_WARN_MIN * 60000UL) {
      a.lastPlayMs = millis();
      enqueue(a.track, true);
    }
    return;
  }
  for (auto& a : act) if (!a.id[0]) {
    strncpy(a.id, id, sizeof a.id - 1);
    a.id[sizeof a.id - 1] = 0;
    a.track = m->track; a.warning = m->warning; a.seen = 1; a.lastPlayMs = millis();
    Serial.printf("# alert new: %s -> track %u\n", event, a.track);
    enqueue(a.track, a.warning);
    return;
  }
}

inline void endOne(const char* id) {
  for (auto& a : act) if (a.id[0] && strcmp(a.id, id) == 0) a.id[0] = 0;
}

inline void finish() {  // after a full snapshot (NWS poll)
  for (auto& a : act) if (a.id[0] && !a.seen) a.id[0] = 0;
}

inline uint8_t count() { uint8_t n = 0; for (auto& a : act) if (a.id[0]) n++; return n; }

inline void afterUpdate() {
  uint8_t n = count();
  if (hadAny && n == 0 && ALERTS_PLAY_ALL_CLEAR) enqueue(TRACK_ALL_CLEAR, false);
  hadAny = n > 0;
  snprintf(status, sizeof status, "on, %u active", n);
}

#if ALERTS_SOURCE == 1
// Stream-scan the GeoJSON for "id" / "event" pairs inside features[].properties
// without buffering the (often 20-80 kB) body. Small rolling window parser.
inline bool readQuoted(Stream& s, char* out, size_t cap, uint32_t deadline) {
  size_t n = 0; int c;
  while (millis() < deadline) {  // skip to opening quote
    c = s.read(); if (c < 0) { delay(1); continue; }
    if (c == '"') break;
  }
  while (millis() < deadline) {
    c = s.read(); if (c < 0) { delay(1); continue; }
    if (c == '"') { out[n] = 0; return true; }
    if (c == '\\') { c = s.read(); }
    if (n + 1 < cap) out[n++] = (char)c;
  }
  return false;
}

inline void pollNws() {
  BearSSL::WiFiClientSecure tls;
  tls.setInsecure();               // public read-only data; no secrets sent
  tls.setBufferSizes(4096, 512);   // ESP8266 heap
  HTTPClient http;
  http.setTimeout(8000);
  if (!http.begin(tls, ALERTS_NWS_URL)) { strcpy(status, "on, begin failed"); return; }
  http.setUserAgent(ALERTS_NWS_UA);
  http.addHeader("Accept", "application/geo+json");
  int code = http.GET();
  if (code != 200) { snprintf(status, sizeof status, "on, http %d", code); http.end(); return; }
  Stream& s = *http.getStreamPtr();
  const char* keys[] = {"\"id\"", "\"event\"", "\"messageType\""};
  char win[16] = {0}; uint8_t wl = 0;
  char id[56] = "", ev[48] = "", mt[16] = "";
  uint32_t deadline = millis() + 15000;
  begin();
  while (http.connected() && millis() < deadline) {
    int c = s.read();
    if (c < 0) { if (!s.available() && !http.connected()) break; delay(1); continue; }
    if (wl < sizeof win - 1) win[wl++] = (char)c; else { memmove(win, win + 1, sizeof win - 2); win[sizeof win - 2] = (char)c; }
    win[wl] = 0;
    for (uint8_t k = 0; k < 3; k++) {
      size_t kl = strlen(keys[k]);
      if (wl >= kl && strcmp(win + wl - kl, keys[k]) == 0) {
        char* dst = k == 0 ? id : (k == 1 ? ev : mt);
        size_t cap = k == 0 ? sizeof id : (k == 1 ? sizeof ev : sizeof mt);
        readQuoted(s, dst, cap, deadline);
        wl = 0; win[0] = 0;
        // properties order in NWS output: id ... messageType ... event
        if (k == 1 && id[0]) {
          if (strcmp(mt, "Cancel") != 0) see(id, ev);
          id[0] = ev[0] = mt[0] = 0;
        }
      }
    }
  }
  http.end();
  finish();
  afterUpdate();
}
#endif

}  // namespace alerts

inline const char* alertsStatus() { return alerts::status; }

inline void alertsSetup() {
  configTime(ALERTS_TZ, "pool.ntp.org", "time.nist.gov");
  strcpy(alerts::status, "on, waiting");
}

inline void alertsTick() {
#if ALERTS_SOURCE == 1
  if (WiFi.isConnected() && !isPlaying() &&
      (alerts::lastPollMs == 0 || millis() - alerts::lastPollMs > ALERTS_POLL_S * 1000UL)) {
    alerts::lastPollMs = millis();
    alerts::pollNws();
  }
#endif
  if (alerts::qn && !isPlaying()) {
    uint8_t t = alerts::queue[0];
    memmove(alerts::queue, alerts::queue + 1, --alerts::qn);
    doPlay(t == TRACK_ALL_CLEAR ? "alert-clear" : "alert", t);
  }
}

inline void alertsMqttSubscribe(PubSubClient& m) {
#if ALERTS_SOURCE == 2
  m.subscribe(ALERTS_MQTT_TOPIC);
#else
  (void)m;
#endif
}

// Minimal field grab for the flat MQTT payload the Pi publishes.
inline String jsonStr(const String& p, const char* key) {
  String k = String("\"") + key + "\"";
  int i = p.indexOf(k); if (i < 0) return String();
  i = p.indexOf(':', i); if (i < 0) return String();
  i = p.indexOf('"', i); if (i < 0) return String();
  int j = p.indexOf('"', i + 1); if (j < 0) return String();
  return p.substring(i + 1, j);
}

inline bool alertsOnMqtt(const String& topic, const String& p) {
#if ALERTS_SOURCE == 2
  if (topic != ALERTS_MQTT_TOPIC) return false;
  if (p.indexOf("\"clear\":true") >= 0) {
    for (auto& a : alerts::act) a.id[0] = 0;
  } else {
    String id = jsonStr(p, "id"), ev = jsonStr(p, "event"), st = jsonStr(p, "status");
    if (id.length()) {
      if (st == "ended" || st == "cancelled" || st == "expired") alerts::endOne(id.c_str());
      else alerts::see(id.c_str(), ev.c_str());
    }
  }
  alerts::afterUpdate();
  return true;
#else
  (void)topic; (void)p;
  return false;
#endif
}
#endif  // ALERTS_ENABLE
