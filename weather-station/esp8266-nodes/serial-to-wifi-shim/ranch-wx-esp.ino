// ranch-wx-esp
// Board: Wemos D1 mini (ESP-12F, CH340, 4MB)
// Arduino IDE FQBN: esp8266:esp8266:d1_mini:eesz=4M2M
//
// Data path is hardware Serial at 9600 8N1, swapped to RX=D7/GPIO13 (TX=D8/GPIO15)
// when WXE_UART_SWAP is 1. No banner and no SDK debug
// on Serial. Bytes read while the Pi TCP session is down are discarded
// and are not replayed after reconnect.

#include <Arduino.h>
#include <ArduinoOTA.h>
#include <ESP8266WiFi.h>
#include <ESP8266WebServer.h>
#include <ESP8266mDNS.h>

#include "config.h"

#if __has_include("secrets.h")
#include "secrets.h"
#else
#include "secrets.example.h"
#endif

#if WXE_TCP_SERVER
static WiFiServer tcp_server(WXE_PI_PORT);
#endif
static ESP8266WebServer http_server(WXE_HTTP_PORT);
static WiFiClient tcp_client;
static bool tcp_live = false;
static bool services_up = false;
static bool ota_on = false;
static uint32_t bytes_in = 0;
static uint32_t bytes_out = 0;
static uint32_t connects = 0;
static uint32_t last_connect_ms = 0;
static uint32_t next_attempt_ms = 0;
static uint32_t backoff_ms = WXE_BACKOFF_MIN_MS;
static int last_error = 0;

static void fill_status(char *buf, size_t n) {
  String ip = WiFi.localIP().toString();
  snprintf(buf, n,
           "{\"fw\":\"%s\",\"ip\":\"%s\",\"rssi\":%d,\"uptime_ms\":%lu,"
           "\"client_connected\":%s,\"bytes_in\":%lu,\"bytes_out\":%lu,"
           "\"tx_enabled\":%s,\"mode\":\"%s\",\"pi_host\":\"%s\",\"pi_port\":%u,"
           "\"connects\":%lu,\"last_connect_ms\":%lu,\"last_error\":%d,"
           "\"uart_swap\":%s,\"uart_rx_pin\":\"%s\"}",
           FW_VERSION, ip.c_str(), WiFi.RSSI(), (unsigned long)millis(),
           (tcp_live && tcp_client.connected()) ? "true" : "false",
           (unsigned long)bytes_in, (unsigned long)bytes_out,
           WXE_TX_ENABLE ? "true" : "false",
#if WXE_TCP_SERVER
           "server",
#else
           "client",
#endif
           WXE_PI_HOST, (unsigned)WXE_PI_PORT, (unsigned long)connects,
           (unsigned long)last_connect_ms, last_error,
           WXE_UART_SWAP ? "true" : "false", WXE_UART_SWAP ? "D7" : "RX");
}

static void send_page() {
  char body[512];
  fill_status(body, sizeof body);
  String page = String("<!doctype html><meta charset=utf-8>"
                       "<meta name=viewport content=\"width=device-width,initial-scale=1\">"
                       "<title>ranch-wx-esp</title><pre>") +
                body + "</pre>";
  http_server.send(200, "text/html; charset=utf-8", page);
}

static void send_json() {
  char body[512];
  fill_status(body, sizeof body);
  http_server.send(200, "application/json", body);
}

static void note_client() {
  tcp_client.setNoDelay(true);
  tcp_client.keepAlive(5, 1, 3);
  tcp_live = true;
  connects++;
  last_connect_ms = millis();
  last_error = 0;
  backoff_ms = WXE_BACKOFF_MIN_MS;
}

static void schedule_retry(uint32_t now) {
  next_attempt_ms = now + backoff_ms;
  uint32_t doubled = backoff_ms << 1;
  if (doubled > WXE_BACKOFF_MAX_MS || doubled < backoff_ms) {
    doubled = WXE_BACKOFF_MAX_MS;
  }
  backoff_ms = doubled;
}

static void drop_client(int err) {
  if (tcp_client) {
    tcp_client.stop();
  }
  tcp_live = false;
  last_error = err;
}

static void service_uplink(uint32_t now) {
#if WXE_TCP_SERVER
  if (tcp_live && !tcp_client.connected()) {
    drop_client(2);
  }
  WiFiClient incoming = tcp_server.accept();
  if (incoming) {
    if (tcp_live && tcp_client.connected()) {
      incoming.stop();
    } else {
      tcp_client = incoming;
      note_client();
    }
  }
#else
  if (tcp_live && !tcp_client.connected()) {
    drop_client(2);
    schedule_retry(now);
  }
  if (tcp_live || WiFi.status() != WL_CONNECTED) {
    return;
  }
  if ((int32_t)(now - next_attempt_ms) < 0) {
    return;
  }
  tcp_client = WiFiClient();
  if (tcp_client.connect(WXE_PI_HOST, WXE_PI_PORT)) {
    note_client();
  } else {
    last_error = 1;
    schedule_retry(now);
  }
#endif
}

static void bring_up() {
  if (services_up || WiFi.status() != WL_CONNECTED) {
    return;
  }
  MDNS.begin(WXE_HOSTNAME);
#if WXE_TCP_SERVER
  tcp_server.begin();
  tcp_server.setNoDelay(true);
#endif
  http_server.on("/", HTTP_GET, send_page);
  http_server.on("/json", HTTP_GET, send_json);
  http_server.begin();
  static char ota_pass[] = OTA_PASSWORD;
  volatile char *ota_check = ota_pass;
  if (ota_check[0] != '\0') {
    ArduinoOTA.setHostname(WXE_HOSTNAME);
    ArduinoOTA.setPassword(ota_pass);
    ArduinoOTA.setPort(WXE_OTA_PORT);
    ArduinoOTA.begin();
    ota_on = true;
  }
  services_up = true;
}

static void pump() {
  service_uplink(millis());
  while (Serial.available() > 0) {
    int raw = Serial.read();
    if (raw < 0) {
      break;
    }
    bytes_in++;
    if (!(tcp_live && tcp_client.connected())) {
      continue;
    }
    uint8_t b = (uint8_t)raw;
    tcp_client.write(b);
    if (b == '\n') {
      tcp_client.flush();
    }
  }
  while (tcp_live && tcp_client.available() > 0) {
    int raw = tcp_client.read();
    if (raw < 0) {
      break;
    }
#if WXE_TX_ENABLE
    Serial.write((uint8_t)raw);
    bytes_out++;
#else
    (void)raw;
#endif
  }
}

void setup() {
  Serial.setDebugOutput(false);
  Serial.setRxBufferSize(512);
  Serial.begin(WXE_UART_BAUD, SERIAL_8N1);
  Serial.setDebugOutput(false);
#if WXE_UART_SWAP
  // RX -> D7 (GPIO13), TX -> D8 (GPIO15). D8 is a boot strap pin; swapping after boot
  // is safe and nothing is wired to D8. Nothing is written to Serial while TX is disabled.
  Serial.swap();
#endif
  WiFi.persistent(false);
  WiFi.setAutoReconnect(true);
  WiFi.setSleepMode(WIFI_NONE_SLEEP);
  WiFi.mode(WIFI_STA);
  WiFi.hostname(WXE_HOSTNAME);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
}

void loop() {
  bring_up();
  if (ota_on) {
    ArduinoOTA.handle();
  }
  if (services_up) {
    http_server.handleClient();
    MDNS.update();
  }
  pump();
}
