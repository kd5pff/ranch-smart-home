#pragma once
// High-power LED (10 W COB on Mean Well LDD, PWM into DIM) — BUILD-TIME CONFIG.
// LED_PWM_PIN = -1  -> LED feature inert: no pin touched, on-commands rejected.
// Pin is UNCONFIRMED. Set it only after wiring is verified; see FLASH.md for pins to avoid.
#ifndef LED_PWM_PIN
#define LED_PWM_PIN 13   // D11 = GPIO13 (the owner, Nov 15 2026). -1 disables the LED feature.
#endif
// 0: GPIO HIGH = DIM high = LED brighter (direct to DIM).  1: inverting stage (e.g. low-side MOSFET pulling DIM to GND), GPIO HIGH = LED OFF.
#ifndef LED_PWM_INVERT
#define LED_PWM_INVERT 0
#endif
#define LED_PWM_FREQ_HZ 1000
#define LED_PWM_BITS 10
