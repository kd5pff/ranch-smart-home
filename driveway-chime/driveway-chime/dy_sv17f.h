#pragma once
// Minimal TX-only driver for the DY-SV17F UART protocol (9600 8N1).
// Frame: AA  TYPE  LEN  DATA...  SM    SM = low 8 bits of the sum of all prior bytes.
// We never read from the module, so this works on Serial1 (GPIO2 TX only)
// or SoftwareSerial with the RX pin left unconnected.

#include "config.h"

#if DY_USE_SERIAL1
#define DY_PORT Serial1
#else
#include <SoftwareSerial.h>
static SoftwareSerial dySoft(DY_SOFT_RX_PIN, DY_SOFT_TX_PIN);
#define DY_PORT dySoft
#endif

namespace dy {

inline void begin() {
#if DY_USE_SERIAL1
  // Hardware UART1 is TX-only on GPIO2 / D4. RX is not available.
  Serial1.begin(DY_BAUD);
#else
  pinMode(DY_SOFT_TX_PIN, OUTPUT);
  digitalWrite(DY_SOFT_TX_PIN, HIGH);  // idle, and a safe level if used near boot
  dySoft.begin(DY_BAUD);
#endif
}

inline void send(const uint8_t* data, uint8_t n) {
  uint8_t sm = 0;
  for (uint8_t i = 0; i < n; i++) sm += data[i];
  DY_PORT.write(data, n);
  DY_PORT.write(sm);
  DY_PORT.flush();
}

inline void cmd(uint8_t type) {
  uint8_t b[] = {0xAA, type, 0x00};
  send(b, 3);
}

inline void setVolume(uint8_t vol) {
  if (vol > 30) vol = 30;
  uint8_t b[] = {0xAA, 0x13, 0x01, vol};
  send(b, 4);
}

inline void setSingleStop() {
  // AA 18 01 02 C5 — play the current track once, then stop.
  uint8_t b[] = {0xAA, 0x18, 0x01, 0x02};
  send(b, 4);
}

inline void playSpecified(uint16_t track) {
  if (track == 0) track = 1;
  uint8_t b[] = {0xAA, 0x07, 0x02, (uint8_t)(track >> 8), (uint8_t)(track & 0xFF)};
  send(b, 5);
}

inline void stop() { cmd(0x04); }

inline void init(uint8_t volume) {
  delay(DY_CMD_GAP_MS);
  setSingleStop();
  delay(DY_CMD_GAP_MS);
  setVolume(volume);
}

}  // namespace dy
