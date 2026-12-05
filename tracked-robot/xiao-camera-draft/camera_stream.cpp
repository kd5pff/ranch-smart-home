// camera_stream.cpp - OV2640 init + MJPEG server on its own port/task (ESP-IDF httpd).
// Kept in a separate translation unit: esp_http_server.h and ESPAsyncWebServer.h
// both define HTTP_GET and cannot be included together.
#include <Arduino.h>
#include "esp_camera.h"
#include "esp_http_server.h"
#include "config.h"
#include "camera_pins.h"
#include "camera_stream.h"

// ============================ Camera stream (port 81) ============================
static httpd_handle_t streamHttpd = nullptr;
#define PART_BOUNDARY "trackedbotframe"
static const char *STREAM_CT = "multipart/x-mixed-replace;boundary=" PART_BOUNDARY;
static const char *STREAM_BOUNDARY = "\r\n--" PART_BOUNDARY "\r\n";
static const char *STREAM_PART = "Content-Type: image/jpeg\r\nContent-Length: %u\r\n\r\n";

static esp_err_t streamHandler(httpd_req_t *req) {
  if (!cameraOk) { httpd_resp_send_err(req, HTTPD_500_INTERNAL_SERVER_ERROR, "camera not available"); return ESP_FAIL; }
  esp_err_t res = httpd_resp_set_type(req, STREAM_CT);
  httpd_resp_set_hdr(req, "Access-Control-Allow-Origin", "*");
  httpd_resp_set_hdr(req, "Cache-Control", "no-store");
  char hdr[64];
  while (res == ESP_OK) {
    camera_fb_t *fb = esp_camera_fb_get();
    if (!fb) { res = ESP_FAIL; break; }
    size_t hl = snprintf(hdr, sizeof(hdr), STREAM_PART, (unsigned)fb->len);
    res = httpd_resp_send_chunk(req, STREAM_BOUNDARY, strlen(STREAM_BOUNDARY));
    if (res == ESP_OK) res = httpd_resp_send_chunk(req, hdr, hl);
    if (res == ESP_OK) res = httpd_resp_send_chunk(req, (const char *)fb->buf, fb->len);
    esp_camera_fb_return(fb);
  }
  return res;
}

static esp_err_t captureHandler(httpd_req_t *req) {
  if (!cameraOk) { httpd_resp_send_err(req, HTTPD_500_INTERNAL_SERVER_ERROR, "camera not available"); return ESP_FAIL; }
  camera_fb_t *fb = esp_camera_fb_get();
  if (!fb) { httpd_resp_send_500(req); return ESP_FAIL; }
  httpd_resp_set_type(req, "image/jpeg");
  httpd_resp_set_hdr(req, "Access-Control-Allow-Origin", "*");
  esp_err_t r = httpd_resp_send(req, (const char *)fb->buf, fb->len);
  esp_camera_fb_return(fb);
  return r;
}

bool cameraBegin() {
  camera_config_t c = {};
  c.ledc_channel = LEDC_CHANNEL_7;   // keep clear of the motor channels
  c.ledc_timer = LEDC_TIMER_3;       // motors use a different timer (50 Hz)
  c.pin_d0 = Y2_GPIO_NUM; c.pin_d1 = Y3_GPIO_NUM; c.pin_d2 = Y4_GPIO_NUM; c.pin_d3 = Y5_GPIO_NUM;
  c.pin_d4 = Y6_GPIO_NUM; c.pin_d5 = Y7_GPIO_NUM; c.pin_d6 = Y8_GPIO_NUM; c.pin_d7 = Y9_GPIO_NUM;
  c.pin_xclk = XCLK_GPIO_NUM; c.pin_pclk = PCLK_GPIO_NUM; c.pin_vsync = VSYNC_GPIO_NUM; c.pin_href = HREF_GPIO_NUM;
  c.pin_sccb_sda = SIOD_GPIO_NUM; c.pin_sccb_scl = SIOC_GPIO_NUM;
  c.pin_pwdn = PWDN_GPIO_NUM; c.pin_reset = RESET_GPIO_NUM;
  c.xclk_freq_hz = CAM_XCLK_HZ;
  c.pixel_format = PIXFORMAT_JPEG;
  c.frame_size = CAM_FRAMESIZE;
  c.jpeg_quality = CAM_JPEG_QUALITY;
  c.grab_mode = CAMERA_GRAB_LATEST;  // always send the freshest frame (low latency)
  if (psramFound()) { c.fb_location = CAMERA_FB_IN_PSRAM; c.fb_count = CAM_FB_COUNT; }
  else { c.fb_location = CAMERA_FB_IN_DRAM; c.fb_count = 1; c.frame_size = FRAMESIZE_QVGA; }
  esp_err_t e = esp_camera_init(&c);
  if (e != ESP_OK) { Serial.printf("[cam] init failed 0x%x - driving still works\n", e); return false; }
  return true;
}

void streamBegin() {
  httpd_config_t cfg = HTTPD_DEFAULT_CONFIG();
  cfg.server_port = STREAM_PORT;
  cfg.ctrl_port = 32769;
  cfg.max_open_sockets = 3;
  cfg.lru_purge_enable = true;      // a new viewer kicks a stale one
  cfg.core_id = 0;                  // keep streaming off the Arduino loop core
  cfg.task_priority = tskIDLE_PRIORITY + 2;
  if (httpd_start(&streamHttpd, &cfg) != ESP_OK) { Serial.println("[cam] stream server failed"); return; }
  httpd_uri_t s = {.uri = "/stream", .method = HTTP_GET, .handler = streamHandler, .user_ctx = nullptr};
  httpd_uri_t j = {.uri = "/capture", .method = HTTP_GET, .handler = captureHandler, .user_ctx = nullptr};
  httpd_register_uri_handler(streamHttpd, &s);
  httpd_register_uri_handler(streamHttpd, &j);
}

