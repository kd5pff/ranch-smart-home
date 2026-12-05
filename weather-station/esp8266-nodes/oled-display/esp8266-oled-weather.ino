/*
 * ESP8266 ranch weather on 0.96" SSD1306 OLED (Layout A)
 * SDA = D4 (GPIO2), SCL = D5 (GPIO14)
 */
#include <ESP8266WiFi.h>
#include <ESP8266HTTPClient.h>
#include <WiFiClient.h>
#include <ArduinoJson.h>
#include <Wire.h>
#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>
#include <time.h>
#include <ESP8266WebServer.h>
#include <ESP8266HTTPUpdateServer.h>
#include <ESP8266mDNS.h>
#include "ota_secret.h"

// Wi-Fi credentials live in secrets.h (gitignored); copy secrets.example.h and fill it in.
#include "secrets.h"
const char* WX_URL    = "http://RANCH_BRIDGE_IP:8080/api/current";
const unsigned long REFRESH_MS = 60000;

Adafruit_SSD1306 display(128, 64, &Wire, -1);
ESP8266WebServer server(80);
ESP8266HTTPUpdateServer httpUpdater;
unsigned long lastFetch = 0;

const char* compass(int deg) {
  static const char* dirs[] = {"N","NE","E","SE","S","SW","W","NW"};
  return dirs[((deg + 22) % 360) / 45];
}

void showMsg(const char* a, const char* b) {
  display.clearDisplay();
  display.setTextSize(1);
  display.setCursor(0, 20); display.println(a);
  display.setCursor(0, 34); display.println(b);
  display.display();
}

void drawWeather(float tempf, float wind, float gust, int dir, float rh, float inhg) {
  char buf[32];
  struct tm t; time_t now = time(nullptr); localtime_r(&now, &t);
  display.clearDisplay();
  display.setTextSize(1);
  display.setCursor(2, 1); display.print("Ranch WX");
  if (now > 100000) {
    snprintf(buf, sizeof(buf), "%02d:%02d", t.tm_hour, t.tm_min);
    display.setCursor(128 - 6 * strlen(buf) - 2, 1); display.print(buf);
  }
  display.setTextSize(3);
  snprintf(buf, sizeof(buf), "%.1f", tempf);
  display.setCursor(4, 16); display.print(buf);
  display.setTextSize(1);
  display.setCursor(4 + 18 * strlen(buf) + 2, 16); display.print("F");
  display.setCursor(4, 42);
  snprintf(buf, sizeof(buf), "Wind %.0f  Gust %.1f", wind, gust); display.print(buf);
  display.setCursor(4, 54);
  snprintf(buf, sizeof(buf), "%s  %.0f%%  %.2fin", compass(dir), rh, inhg); display.print(buf);
  display.display();
}

void fetchWeather() {
  if (WiFi.status() != WL_CONNECTED) { showMsg("Wi-Fi lost", "reconnecting..."); return; }
  WiFiClient client; HTTPClient http;
  http.setTimeout(8000);
  if (!http.begin(client, WX_URL)) { showMsg("Weather", "bad URL"); return; }
  int code = http.GET();
  Serial.printf("HTTP %d\n", code);
  if (code != 200) { char b[24]; snprintf(b, sizeof(b), "HTTP %d", code); showMsg("Weather error", b); http.end(); return; }
  JsonDocument doc;
  DeserializationError err = deserializeJson(doc, http.getStream());
  http.end();
  if (err) { showMsg("Weather", "bad JSON"); return; }
  float tempf = doc["tempf"] | 0.0;
  float wind  = doc["windspeedmph"] | 0.0;
  float gust  = doc["windgustmph"] | 0.0;
  int dir     = doc["winddir"] | 0;
  float rh    = doc["humidity"] | 0.0;
  float inhg  = (doc["pressure_pa"] | 0.0) / 3386.39;
  Serial.printf("T=%.1f W=%.1f G=%.1f D=%d RH=%.0f P=%.2f\n", tempf, wind, gust, dir, rh, inhg);
  drawWeather(tempf, wind, gust, dir, rh, inhg);
}

void setup() {
  Serial.begin(115200);
  Wire.begin(D4, D5);
  display.begin(SSD1306_SWITCHCAPVCC, 0x3C);
  display.setTextColor(SSD1306_WHITE);
  showMsg("Connecting Wi-Fi", WIFI_SSID);
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  unsigned long start = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - start < 30000) { delay(500); Serial.print('.'); }
  Serial.println();
  if (WiFi.status() == WL_CONNECTED) {
    Serial.printf("WIFI OK IP=%s\n", WiFi.localIP().toString().c_str());
    showMsg("Wi-Fi OK", WiFi.localIP().toString().c_str());
  } else {
    Serial.printf("WIFI FAIL status=%d\n", WiFi.status());
    showMsg("Wi-Fi failed", "check SSID/range");
  }
  WiFi.hostname("ranch-wx");
  MDNS.begin("ranch-wx");
  httpUpdater.setup(&server, "/update", OTA_USER, OTA_PASS);
  server.on("/", []() { server.send(200, "text/plain", "Ranch WX display. Firmware update at /update"); });
  server.begin();
  MDNS.addService("http", "tcp", 80);
  configTime("CST6CDT,M3.2.0,M11.1.0", "pool.ntp.org", "time.nist.gov");
  delay(1500);
  fetchWeather();
  lastFetch = millis();
}

void loop() {
  server.handleClient();
  MDNS.update();
  if (millis() - lastFetch >= REFRESH_MS) { lastFetch = millis(); fetchWeather(); }
  delay(10);
}





