// Standalone gate controller for the Yunshan WIFI-RELAY board (ESP-12F, single relay on GPIO4,
// PC817 opto input on GPIO5). Pulses a dry contact across the LiftMaster LA500UL OPEN input.
// Gate-only firmware: relay pulse, opto status, LAN allow-list. No other sensors.
// CODE ONLY: not flashed. See README.md.
#include <ESP8266WiFi.h>
#include <ESP8266WebServer.h>
#include <ESP8266mDNS.h>
#include "secrets.h"
#include "config.h"

ESP8266WebServer server(80);
#include "gate.h"

static uint32_t lastLed = 0; static bool ledOn = false;
static void statusLed() {
#if STATUS_LED_ENABLED
  uint32_t now = millis();
  bool up = WiFi.status() == WL_CONNECTED;
  // Solid when connected, ~2 Hz blink while searching. LED is active LOW.
  if (up) { if (!ledOn) { digitalWrite(STATUS_LED_PIN, LOW); ledOn = true; } }
  else if (now - lastLed >= 250) { lastLed = now; ledOn = !ledOn; digitalWrite(STATUS_LED_PIN, ledOn ? LOW : HIGH); }
#endif
}

void setup() {
  gateEarlyInit();                       // relay OFF before anything else (also done in preinit)
  Serial.begin(115200); delay(50);
  Serial.printf("\n# %s boot, reset reason: %s\n", FW_VERSION, ESP.getResetReason().c_str());
#if STATUS_LED_ENABLED
  digitalWrite(STATUS_LED_PIN, HIGH); pinMode(STATUS_LED_PIN, OUTPUT);   // off (active LOW), after boot only
#endif
  WiFi.persistent(false);
  WiFi.mode(WIFI_STA);                   // STA only, no soft-AP fallback
  WiFi.hostname(HOSTNAME);
  WiFi.setAutoReconnect(true);
  gatefw::setupWifiGuards();             // relay forced off on Wi-Fi loss
  WiFi.begin(WIFI_SSID, WIFI_PASS);      // non-blocking; loop keeps servicing the relay
  gatefw::setupRoutes();
  server.on("/", HTTP_GET, [] { server.sendHeader("Location", "/gate"); server.send(302, "text/plain", "/gate"); });
  server.onNotFound([] { server.send(404, "text/plain", "not found"); });
  server.begin();
  gatefw::setupOta();                    // begins once Wi-Fi has an IP
  Serial.printf("# relay %s active-%s, opto GPIO%d trigger %s\n", RELAY_PIN_NAME, RELAY_ACTIVE_HIGH ? "high" : "low",
                OPTO_PIN, OPTO_TRIGGER_ENABLED ? "ENABLED" : "disabled");
}

static bool wasUp = false;
void loop() {
  gatefw::service();
  server.handleClient();
  gatefw::service();
  bool up = WiFi.status() == WL_CONNECTED;
  if (up && !wasUp) Serial.printf("# WiFi up %s RSSI %d  http://%s/gate\n", WiFi.localIP().toString().c_str(), WiFi.RSSI(), WiFi.localIP().toString().c_str());
  if (!up && wasUp) Serial.println("# WiFi lost (relay forced off), auto-reconnect");
  wasUp = up;
  statusLed();
}
