// config.h - TrackedBot hardware & behaviour settings
// Board: Seeed XIAO ESP32S3 Sense (OV2640, 8 MB OPI PSRAM)
#pragma once

// ---------------- Wi-Fi access point ----------------
#define AP_SSID        "TrackedBot"
#define AP_PASSWORD    ""            // "" = open AP; otherwise 8+ chars (WPA2)
#define AP_CHANNEL     6
#define AP_IP          192, 0, 2, 1   // EXAMPLE soft-AP address; must not overlap your home LAN
#define AP_NETMASK     255, 255, 255, 0
#define ENABLE_CAPTIVE_DNS 1         // 1 = any hostname on the AP resolves to the bot
#define HOSTNAME       "trackedbot"  // mDNS: http://TRACKEDBOT_HOST (STA side) + OTA name

// ---------------- Motor outputs (servo-style PWM via LEDC) ----------------
// XIAO D1 = GPIO2, D2 = GPIO3. Neither is used by the Sense camera (GPIO10-18,
// 38-40, 47, 48), the Sense microSD (GPIO21 CS, GPIO7/8/9 = D8/D9/D10),
// the Sense PDM mic (GPIO41/42) or USB/UART (GPIO19/20, 43/44).
#define PIN_LEFT       D1   // GPIO2
#define PIN_RIGHT      D2   // GPIO3
// Alternatives if needed: D0 (GPIO1), D3 (GPIO4), D4 (GPIO5), D5 (GPIO6).

#define PWM_FREQ_HZ    50
#define PWM_RES_BITS   14       // 20000 us / 16384 steps ~= 1.22 us per step

#define PULSE_MIN_US     1000
#define PULSE_NEUTRAL_US 1500
#define PULSE_MAX_US     2000

// Per-channel tuning
#define LEFT_INVERT      0       // 1 = reverse direction of this track
#define RIGHT_INVERT     0
#define LEFT_TRIM_US     0       // added to neutral, e.g. +8 if track creeps backward at stop
#define RIGHT_TRIM_US    0
#define LEFT_MAX_THROTTLE  0.60f // 0..1, fraction of full +/-500 us travel allowed
#define RIGHT_MAX_THROTTLE 0.60f // start low on a new chassis; raise once tested
#define INPUT_DEADBAND   0.04f   // |cmd| below this = exact neutral

// ---------------- Failsafe ----------------
#define FAILSAFE_MS      500     // neutral if no control message for this long

// ---------------- Camera ----------------
#define CAM_FRAMESIZE    FRAMESIZE_VGA   // FRAMESIZE_QVGA for lower latency
#define CAM_JPEG_QUALITY 14              // 10 (best) .. 63 (worst)
#define CAM_FB_COUNT     2
#define CAM_XCLK_HZ      20000000
#define STREAM_PORT      81

// Status LED (XIAO user LED, active LOW). Note: shared with the Sense SD CS (GPIO21).
#define PIN_STATUS_LED   21
#define STATUS_LED_ACTIVE_LOW 1
