#pragma once
// Pick ONE profile: edit below, or pass -DSENSOR_SHOP / -DSENSOR_RV / -DSENSOR_SQUABBLE at build time.
#if !defined(SENSOR_SHOP) && !defined(SENSOR_RV) && !defined(SENSOR_SQUABBLE) && !defined(SENSOR_OLED)
#define SENSOR_SHOP
#endif

#define TYPE_DS18B20 1
#define TYPE_BME280  2
// Pins are overridable at build time, e.g. -DONEWIRE_PIN_OVERRIDE=D3 -DLED_PIN_OVERRIDE=D4

#if defined(SENSOR_SHOP)
  // 0.9.0: shop now has a BME280 on D6 (SDA) / D7 (SCL); WS2812 LED stays on D1. DS18B20 removed.
  #define SENSOR_NAME   "shop"
  #define SENSOR_TYPE   TYPE_BME280
  #define I2C_SDA       D6
  #define I2C_SCL       D7
  #define BME280_ADDR   0x76        // auto-fallback to 0x77
  #define WEB_OTA       1           // readings page + /json + /update
#elif defined(SENSOR_RV)
  #define SENSOR_NAME   "rv"
  #define SENSOR_TYPE   TYPE_BME280
  #define I2C_SDA       D2
  #define I2C_SCL       D1
  #define BME280_ADDR   0x76        // try 0x77 if not found (auto-fallback below)
#elif defined(SENSOR_SQUABBLE)
  #define SENSOR_NAME   "squabble"
  #define SENSOR_TYPE   TYPE_DS18B20
  #define ONEWIRE_PIN   D2
#elif defined(SENSOR_OLED)
  // ex "ranch-wx" OLED weather display + BME280 + LED. OLED I2C on D3/D5, BME280 on its own I2C pins D6/D7
  // (ESP8266 Wire is a single software-I2C instance; firmware switches pins per transaction). LED stays on D1.
  #define SENSOR_NAME   "rv"          // this board IS the RV sensor (was "oled")
  #define SENSOR_TYPE   TYPE_BME280
  #define I2C_SDA       D6            // BME280 SDI
  #define I2C_SCL       D7            // BME280 SCK
  #define BME280_ADDR   0x76
  #define HAS_OLED      1
  #define OLED_SDA      D3            // moved off D4 so the onboard LED (GPIO2) stays dark; pulled up by OLED, OK at boot
  #define OLED_SCL      D5
  #define OLED_ADDR     0x3C
  #define WX_URL        "http://RANCH_BRIDGE_IP:8080/api/current"
  #define WX_REFRESH_MS 60000UL
  #define WEB_OTA       1             // ESP8266HTTPUpdateServer at http://<ip>/update (creds in ota_secret.h)
#endif
#ifndef HAS_OLED
  #define HAS_OLED 0
#endif
#ifndef WEB_OTA
  #define WEB_OTA 0
#endif

// ---- optional WS2812B alert LED (RGB LED shield). Shield ships with data on D2, which CONFLICTS with the
// DS18B20 shield (kept on D2). the owner cuts the LED shield trace and wires LED data to D1 (GPIO5) for shop/squabble.
// RV uses D1 as I2C SCL, so an RV LED (if added) goes on D4 instead (LED_ENABLED off by default for RV).
#if defined(SENSOR_SHOP) || defined(SENSOR_SQUABBLE) || defined(SENSOR_OLED)
  #define LED_ENABLED   1
  #define LED_PIN       D1
#else
  #ifndef LED_ENABLED
    #define LED_ENABLED 0
  #endif
  #define LED_PIN       D4
#endif
#define FW_VERSION      "0.9.0"
#define LED_COUNT       1
#define LED_BRIGHT      80
#define TOPIC_ALERT     "ranch/alerts/level"   // retained: warning / watch / clear (from Pi weather-web)
#define TOPIC_ALERT_TEST "ranch/alerts/test"   // NOT retained: "warning|watch|clear|off [seconds]" (default 60 s)

#define HOSTNAME        "temp-" SENSOR_NAME
#define MQTT_HOST       "RANCH_BRIDGE_IP"   // ranch-bridge Mosquitto
#define MQTT_PORT       1883
#define TOPIC_STATE     "ranch/sensors/" SENSOR_NAME
#define TOPIC_AVAIL     "ranch/sensors/" SENSOR_NAME "/status"
#define PUBLISH_MS      60000UL
#define TEMP_OFFSET_F   0.0f              // default only; live offset in EEPROM via MQTT .../cal/set

#ifdef ONEWIRE_PIN_OVERRIDE
  #undef ONEWIRE_PIN
  #define ONEWIRE_PIN ONEWIRE_PIN_OVERRIDE
#endif
#ifdef LED_PIN_OVERRIDE
  #undef LED_PIN
  #define LED_PIN LED_PIN_OVERRIDE
#endif
#if HAS_OLED
  static_assert(LED_PIN != OLED_SDA && LED_PIN != OLED_SCL, "LED pin collides with OLED I2C");
  #ifdef ONEWIRE_PIN
  static_assert(ONEWIRE_PIN != OLED_SDA && ONEWIRE_PIN != OLED_SCL, "OneWire pin collides with OLED I2C");
  #endif
  #ifdef I2C_SDA
  static_assert(I2C_SDA != OLED_SDA && I2C_SDA != OLED_SCL && I2C_SCL != OLED_SDA && I2C_SCL != OLED_SCL, "sensor I2C collides with OLED I2C");
  static_assert(LED_PIN != I2C_SDA && LED_PIN != I2C_SCL, "LED pin collides with sensor I2C");
  #endif
#endif
#if LED_ENABLED && defined(ONEWIRE_PIN)
  static_assert(LED_PIN != ONEWIRE_PIN, "LED_PIN and ONEWIRE_PIN are the same pin - move one shield's jumper");
#endif
