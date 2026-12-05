#pragma once

// Wemos D1 mini. Arduino IDE FQBN: esp8266:esp8266:d1_mini:eesz=4M2M
// Hardware UART0, 9600 8N1. With WXE_UART_SWAP 1 (v1.1.1) the UART is swapped after boot to
// RX = D7 (GPIO13) and TX = D8 (GPIO15), because the CH340's ~470 ohm series resistor holds
// RX (GPIO3) high and a divider-fed signal there only dips to about 2 V.
// With WXE_UART_SWAP 0 it stays on the RX/TX silkscreen (GPIO3 / GPIO1).
// Do not print on Serial.
//
// The Pi on the home LAN cannot open a connection to SERIAL_WIFI_SHIM_IP.
// This sketch connects out to the Pi. The shim listens on the Pi.

#define FW_VERSION "1.1.1-d1mini"
#define WXE_HOSTNAME "ranch-wx-esp"
#define WXE_PI_HOST "RANCH_BRIDGE_IP"
#define WXE_PI_PORT 4210
#define WXE_HTTP_PORT 80
#define WXE_OTA_PORT 8266
#define WXE_UART_BAUD 9600

// 1: Serial.swap() after Serial.begin(): RX on D7 (GPIO13), TX on D8 (GPIO15).
// GPIO15/D8 is a boot strapping pin (must be low at reset; the board has a pull-down).
// The swap happens after boot and nothing is connected to D8, so boot is unaffected.
// TX stays unused while WXE_TX_ENABLE is 0.
#define WXE_UART_SWAP 1
#define WXE_BACKOFF_MIN_MS 1000
#define WXE_BACKOFF_MAX_MS 30000

// 0: TCP client (this deployment). 1: also listen for an inbound client.
#define WXE_TCP_SERVER 0

// Soak default. Nothing is written to Serial while this is 0.
// Set to 1 only after the XBee is removed and the D1 mini TX pin is wired to Arduino D10.
#define WXE_TX_ENABLE 0
