#pragma once
// Yunshan WIFI-RELAY (ESP-12F, 7-30 V DC, one JQC-3FF relay, PC817 opto input). Non-secret settings.
// Firmware title/version is gate-1.0.2 (the "Yunshan" name is the hardware only).

// ---- relay ----
// GPIO4 drives the relay through an NPN (2N3904 per ucexperiment teardown): HIGH = relay on (NO closed).
#define RELAY_PIN 4
#define RELAY_PIN_NAME "GPIO4"
#define RELAY_ACTIVE_HIGH 1

#define RELAY_PULSE_MS 500UL
#define RELAY_MAX_ON_MS 2000UL
#define GATE_COOLDOWN_MS 10000UL
#define GATE_BOOT_HOLDOFF_MS 5000UL

// EXAMPLE subnets (documentation ranges): replace with your IoT and LAN subnets.
#define ALLOW_NETS { gate::makeNet(203,0,113,0,24), gate::makeNet(198,51,100,0,24) }

// ---- optocoupler input (gate position / close-limit state) ----
// GPIO5: PC817 pulls it LOW when the input terminal is energised. INPUT_PULLUP is used in case the
// board has no external pull-up (unconfirmed).
#define OPTO_PIN 5
#define OPTO_ACTIVE_LOW 1
#define OPTO_TRIGGER_ENABLED 0       // 0 = input is only reported in /api/status, never pulses the relay
#define OPTO_DEBOUNCE_MS 50UL
// Opto wired to LA500 AUX1 Close Limit, N.C.: stable-active (pin LOW) means confirmed fully closed.
#define OPTO_MEANS_CLOSED 1

// ---- status LED ----
// Blue LED on GPIO2 (active LOW) on most boards. GPIO2 is a boot-strap pin that must be HIGH at boot,
// which the LED + resistor to 3V3 already ensures; we only drive it after boot. Set to 0 to leave GPIO2 alone.
#define STATUS_LED_ENABLED 1
#define STATUS_LED_PIN 2
// GPIO12 drives a second blue LED on some variants (blakadder "ESP12F-10A" template calls it Relay2). Not used.

// ---- network ----
#define HOSTNAME "gate-controller"
#define OTA_PORT 8266
#define FW_VERSION "gate-1.0.2"
