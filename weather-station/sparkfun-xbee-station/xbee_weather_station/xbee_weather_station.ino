/*
  xbee_weather_station.ino  —  Ranch weather station, XBee transparent-mode transmitter
  ----------------------------------------------------------------------------------
  Target : Arduino Uno / RedBoard (ATmega328P) + SparkFun Weather Shield (DEV-12081 / DEV-13956)
           + SparkFun Weather Meters (SEN-15901 / SEN-08942) + XBee (ZigBee S2, AT/transparent fw)
  Sensors: MPL3115A2 pressure (I2C 0x60), HTU21D humidity/temp (I2C 0x40; Si7021 works too),
           ALS-PT19 light (A1), battery divider (A2), 3.3V reference (A3), wind vane (A0),
           anemometer (D3 / INT1), rain gauge (D2 / INT0), status LEDs D7/D8.

  Field set matches the existing "WeatherStation_Efficient" sketch that ranch-weather-bridge
  (weather_ingest.py) parses from USB:
    winddir,windspeedmph,windgustmph,windgustdir,windspdmph_avg2m,winddir_avg2m,
    windgustmph_10m,windgustdir_10m,humidity,tempf,rainin,dailyrainin,pressure_pa,batt_lvl,light_lvl

  OUTPUTS
   * USB Serial 9600 : legacy CSV line every 1 s (LEGACY_USB_CSV=1) so the existing USB ingest keeps
                       working unchanged, PLUS a copy of every XBee frame (lines start with '$',
                       contain no commas, so the legacy parser ignores them).
   * XBee (SoftwareSerial D10=RX, D11=TX, 9600 8N1) every TX_INTERVAL_MS (15 s), two frames:
       $WXA;seq;wdir;wspd;wgst;wgdir;ws2m;wd2m;wg10;wgd10;hum;tempf;rain;drain;presPa;batt;light*CS
       $WXM;seq;tMax;tMin;hMax;hMin;pMax;pMin;gustMax;gustDir;windMax;mmAgeMin;upMin;status*CS
     ';' separated, CS = 2 hex digits, XOR of all chars between '$' and '*' (NMEA style).
     Empty field = sensor invalid. Each frame <= 84 bytes (fits one XBee ZB RF payload, NP=0x54).
   * Command replies:  $WXK;<cmd>;<result>*CS

  COMMANDS (line terminated by CR or LF, from XBee or USB):
     RESETMM    reset max/min + daily rain (the Pi receiver sends this at local midnight)
     RESETRAIN  reset daily rain only
     PING       reply $WXK;PING;<uptime min>
     SEND       transmit a frame pair immediately

  MAX/MIN persistence: kept in RAM, saved to EEPROM (with magic + CRC) at most every
  EEPROM_SAVE_MS when changed, and immediately after a reset. EEPROM.put only rewrites changed
  bytes and saves rotate over 8 EEPROM slots, so even 144 saves/day is ~18 writes/day per
  slot => well over 10 years of EEPROM life.
  Automatic daily reset: if no RESETMM has been received for AUTO_RESET_MINUTES (default 25 h,
  so the Pi's midnight reset normally wins), max/min reset by uptime. Minutes-since-reset is
  persisted too, so it keeps counting (coarsely) across power cycles.

  DO NOT upload without deciding to replace the running sketch. See README.md for the command.
*/

#include <Wire.h>
#include <EEPROM.h>
#include <SoftwareSerial.h>
#include <avr/wdt.h>
#include "SparkFunMPL3115A2.h"
#include "SparkFunHTU21D.h"

// ---------------- configuration ----------------
#define XBEE_RX_PIN        10      // Arduino RX  <- XBee DOUT (pin 2)
#define XBEE_TX_PIN        11      // Arduino TX  -> XBee DIN  (pin 3)
#define XBEE_BAUD          9600    // must equal XBee ATBD (3 = 9600)
#define USB_BAUD           9600    // matches ranch-weather-bridge --baud 9600
#define LEGACY_USB_CSV     1       // 1 = keep 1 Hz legacy CSV on USB for weather_ingest.py
#define TX_INTERVAL_MS     15000UL
#define EEPROM_SAVE_MS     600000UL // 10 min
#define AUTO_RESET_MINUTES 1500UL   // 25 h fallback daily reset
#define EEPROM_ADDR        0        // start of the slot ring
#define EEPROM_SLOTS       8        // wear levelling: saves rotate over 8 slots
#define MM_MAGIC           0xB35E
#define MM_VERSION         1

// ---------------- Weather Shield pins ----------------
const byte WSPEED = 3;
const byte RAIN = 2;
const byte STAT1 = 7;
const byte STAT2 = 8;
const byte REFERENCE_3V3 = A3;
const byte LIGHT = A1;
const byte BATT = A2;
const byte WDIR = A0;

MPL3115A2 myPressure;
HTU21D myHumidity;
SoftwareSerial xbee(XBEE_RX_PIN, XBEE_TX_PIN);

// ---------------- state ----------------
unsigned long lastSecond, lastTx, lastSave, lastMinuteTick;
byte seconds, seconds_2m, minutes, minutes_10m;
long lastWindCheck = 0;
volatile long lastWindIRQ = 0;
volatile byte windClicks = 0;
volatile unsigned long raintime, rainlast;

byte windspdavg[120];        // 2 min of 1 s samples (mph, rounded)
int  winddiravg[120];
float windgust_10m[10];
int  windgustdirection_10m[10];
volatile float rainHour[60];

int winddir = 0;
float windspeedmph = 0, windgustmph = 0, windspdmph_avg2m = 0, windgustmph_10m = 0;
int windgustdir = 0, winddir_avg2m = 0, windgustdir_10m = 0;
float humidity = 0, tempf = 0, rainin = 0, pressure = 0, batt_lvl = 0, light_lvl = 0;
volatile float dailyrainin = 0;
bool humOk = false, presOk = false, humClamped = false;
uint16_t seq = 0;

struct MaxMin {
  uint16_t magic;
  uint8_t  version;
  uint32_t gen;                 // save generation (highest valid slot wins on boot)
  float tMax, tMin, hMax, hMin, pMax, pMin, gustMax, windMax;
  int16_t gustDir;
  float rainDay;
  uint32_t minutesSinceReset;
  uint8_t crc;
};
MaxMin mm;
bool mmDirty = false;
byte mmSlot = 0;

char cmdBuf[16];
byte cmdLen = 0;
char cmdBufU[16];
byte cmdLenU = 0;

// ---------------- interrupts ----------------
void rainIRQ() {
  raintime = millis();
  if (raintime - rainlast > 10) {        // 10 ms debounce
    dailyrainin += 0.011;
    rainHour[minutes] += 0.011;
    rainlast = raintime;
  }
}
void wspeedIRQ() {
  if (millis() - lastWindIRQ > 10) {     // 10 ms debounce
    lastWindIRQ = millis();
    windClicks++;
  }
}

// ---------------- helpers ----------------
uint8_t crc8(const uint8_t *d, size_t n) {
  uint8_t c = 0;
  while (n--) {
    uint8_t b = *d++;
    for (byte i = 0; i < 8; i++) { uint8_t mix = (c ^ b) & 1; c >>= 1; if (mix) c ^= 0x8C; b >>= 1; }
  }
  return c;
}
uint8_t mmCrc() { return crc8((const uint8_t *)&mm, sizeof(MaxMin) - 1); }

void mmClear(bool keepRain) {
  float r = mm.rainDay;
  mm.magic = MM_MAGIC; mm.version = MM_VERSION;
  mm.tMax = mm.hMax = mm.pMax = -1e6; mm.tMin = mm.hMin = mm.pMin = 1e6;
  mm.gustMax = 0; mm.windMax = 0; mm.gustDir = 0;
  mm.rainDay = keepRain ? r : 0;
  mm.minutesSinceReset = 0;
}
void mmSave() {
  mm.gen++;
  mmSlot = (mmSlot + 1) % EEPROM_SLOTS;
  mm.crc = mmCrc();
  EEPROM.put(EEPROM_ADDR + mmSlot * sizeof(MaxMin), mm);   // put() only rewrites changed bytes
  mmDirty = false;
  lastSave = millis();
}
void mmLoad() {
  bool found = false;
  MaxMin best, t;
  for (byte i = 0; i < EEPROM_SLOTS; i++) {
    EEPROM.get(EEPROM_ADDR + i * sizeof(MaxMin), t);
    mm = t;
    if (t.magic == MM_MAGIC && t.version == MM_VERSION && t.crc == mmCrc()) {
      if (!found || t.gen > best.gen) { best = t; mmSlot = i; found = true; }
    }
  }
  if (found) {
    mm = best;
  } else {
    mm.gen = 0;
    mmClear(false);
    mmSave();
  }
  dailyrainin = mm.rainDay;
}
void resetMaxMin() {
  mmClear(false);
  noInterrupts(); dailyrainin = 0; interrupts();
  mmSave();
}
void resetRain() {
  noInterrupts(); dailyrainin = 0; interrupts();
  mm.rainDay = 0;
  mmSave();
}

// Append helpers build frames without sprintf-float
void appendStr(char *buf, const char *s) { strcat(buf, s); }
void appendSep(char *buf) { strcat(buf, ";"); }
void appendInt(char *buf, long v) { char t[12]; ltoa(v, t, 10); strcat(buf, t); }
void appendFloat(char *buf, float v, byte dec) {
  char t[14];
  dtostrf(v, 0, dec, t);
  char *p = t; while (*p == ' ') p++;
  strcat(buf, p);
}
void appendOpt(char *buf, bool ok, float v, byte dec) { if (ok) appendFloat(buf, v, dec); }
void finishFrame(char *buf) {           // buf starts with '$'
  uint8_t cs = 0;
  for (char *p = buf + 1; *p; p++) cs ^= (uint8_t)*p;
  char t[4];
  t[0] = '*';
  t[1] = "0123456789ABCDEF"[cs >> 4];
  t[2] = "0123456789ABCDEF"[cs & 0x0F];
  t[3] = 0;
  strcat(buf, t);
}
void emit(const char *buf) {
  xbee.print(buf); xbee.print("\r\n");
  Serial.print(buf); Serial.print("\r\n");
}

// ---------------- sensors ----------------
int get_wind_direction() {
  unsigned int adc = analogRead(WDIR);
  if (adc < 380) return 113;
  if (adc < 393) return 68;
  if (adc < 414) return 90;
  if (adc < 456) return 158;
  if (adc < 508) return 135;
  if (adc < 551) return 203;
  if (adc < 615) return 180;
  if (adc < 680) return 23;
  if (adc < 746) return 45;
  if (adc < 801) return 248;
  if (adc < 833) return 225;
  if (adc < 878) return 338;
  if (adc < 913) return 0;
  if (adc < 940) return 293;
  if (adc < 967) return 315;
  if (adc < 990) return 270;
  return -1;
}
float get_wind_speed() {
  float deltaTime = millis() - lastWindCheck;
  if (deltaTime < 1) deltaTime = 1;
  deltaTime /= 1000.0;
  noInterrupts(); byte c = windClicks; windClicks = 0; interrupts();
  lastWindCheck = millis();
  return (c / deltaTime) * 1.492;        // 1 click/s = 1.492 mph
}
float get_light_level() {
  float operatingVoltage = analogRead(REFERENCE_3V3);
  float lightSensor = analogRead(LIGHT);
  if (operatingVoltage < 1) operatingVoltage = 1;
  operatingVoltage = 3.3 / operatingVoltage;
  return operatingVoltage * lightSensor;
}
float get_battery_level() {
  float operatingVoltage = analogRead(REFERENCE_3V3);
  float rawVoltage = analogRead(BATT);
  if (operatingVoltage < 1) operatingVoltage = 1;
  operatingVoltage = 3.30 / operatingVoltage;
  return rawVoltage * operatingVoltage * 4.90;   // (3.9k+1k)/1k divider
}

void calcWeather() {
  winddir = get_wind_direction();

  // 2 min average wind direction (vector-ish SparkFun method)
  long sum = winddiravg[0];
  int D = winddiravg[0];
  for (int i = 1; i < 120; i++) {
    int delta = winddiravg[i] - D;
    if (delta < -180) D += delta + 360;
    else if (delta > 180) D += delta - 360;
    else D += delta;
    sum += D;
  }
  winddir_avg2m = sum / 120;
  if (winddir_avg2m >= 360) winddir_avg2m -= 360;
  if (winddir_avg2m < 0) winddir_avg2m += 360;

  float temp = 0;
  for (int i = 0; i < 120; i++) temp += windspdavg[i];
  windspdmph_avg2m = temp / 120.0;

  windgustmph_10m = 0; windgustdir_10m = 0;
  for (int i = 0; i < 10; i++) {
    if (windgust_10m[i] > windgustmph_10m) { windgustmph_10m = windgust_10m[i]; windgustdir_10m = windgustdirection_10m[i]; }
  }

  float h = myHumidity.readHumidity();
  float tc = myHumidity.readTemperature();
  // Sensor read OK unless the library returned an error code (998/999). Temperature is always sent
  // when the read worked; out-of-range humidity (e.g. wet sensor >100%) is clamped to 0-100, not dropped.
  humOk = (h < 997.0 && tc < 997.0 && tc > -60.0 && tc < 100.0);
  humClamped = humOk && (h < 0 || h > 100);
  if (humOk) { humidity = h > 100 ? 100 : (h < 0 ? 0 : h); tempf = tc * 1.8 + 32; }
  else { humidity = h; tempf = tc * 1.8 + 32; }       // legacy CSV keeps library error codes (998/999)

  float p = myPressure.readPressure();
  presOk = (p > 30000 && p < 120000);
  pressure = p;

  rainin = 0;
  for (int i = 0; i < 60; i++) rainin += rainHour[i];

  light_lvl = get_light_level();
  batt_lvl = get_battery_level();
}

void updateMaxMin() {
  bool ch = false;
  if (humOk) {
    if (tempf > mm.tMax) { mm.tMax = tempf; ch = true; }
    if (tempf < mm.tMin) { mm.tMin = tempf; ch = true; }
    if (humidity > mm.hMax) { mm.hMax = humidity; ch = true; }
    if (humidity < mm.hMin) { mm.hMin = humidity; ch = true; }
  }
  if (presOk) {
    if (pressure > mm.pMax) { mm.pMax = pressure; ch = true; }
    if (pressure < mm.pMin) { mm.pMin = pressure; ch = true; }
  }
  if (windgustmph > mm.gustMax) { mm.gustMax = windgustmph; mm.gustDir = windgustdir; ch = true; }
  if (windspdmph_avg2m > mm.windMax) { mm.windMax = windspdmph_avg2m; ch = true; }
  noInterrupts(); float dr = dailyrainin; interrupts();
  if (dr != mm.rainDay) { mm.rainDay = dr; ch = true; }
  if (ch) mmDirty = true;
}

void printLegacyCsv() {
  // Same order/format as WeatherStation_Efficient (parsed by weather_ingest.py)
  Serial.print(winddir); Serial.print(',');
  Serial.print(windspeedmph, 1); Serial.print(',');
  Serial.print(windgustmph, 1); Serial.print(',');
  Serial.print(windgustdir); Serial.print(',');
  Serial.print(windspdmph_avg2m, 1); Serial.print(',');
  Serial.print(winddir_avg2m); Serial.print(',');
  Serial.print(windgustmph_10m, 1); Serial.print(',');
  Serial.print(windgustdir_10m); Serial.print(',');
  Serial.print(humidity, 1); Serial.print(',');
  Serial.print(tempf, 1); Serial.print(',');
  Serial.print(rainin, 2); Serial.print(',');
  noInterrupts(); float dr = dailyrainin; interrupts();
  Serial.print(dr, 2); Serial.print(',');
  Serial.print(pressure, 2); Serial.print(',');
  Serial.print(batt_lvl, 2); Serial.print(',');
  Serial.println(light_lvl, 2);
}

void sendFrames() {
  char buf[96];
  seq++;
  noInterrupts(); float dr = dailyrainin; interrupts();

  // Frame A: current values
  buf[0] = 0;
  appendStr(buf, "$WXA;"); appendInt(buf, seq); appendSep(buf);
  appendInt(buf, winddir); appendSep(buf);
  appendFloat(buf, windspeedmph, 1); appendSep(buf);
  appendFloat(buf, windgustmph, 1); appendSep(buf);
  appendInt(buf, windgustdir); appendSep(buf);
  appendFloat(buf, windspdmph_avg2m, 1); appendSep(buf);
  appendInt(buf, winddir_avg2m); appendSep(buf);
  appendFloat(buf, windgustmph_10m, 1); appendSep(buf);
  appendInt(buf, windgustdir_10m); appendSep(buf);
  appendOpt(buf, humOk, humidity, 1); appendSep(buf);
  appendOpt(buf, humOk, tempf, 1); appendSep(buf);
  appendFloat(buf, rainin, 2); appendSep(buf);
  appendFloat(buf, dr, 2); appendSep(buf);
  appendOpt(buf, presOk, pressure, 0); appendSep(buf);
  appendFloat(buf, batt_lvl, 2); appendSep(buf);
  appendFloat(buf, light_lvl, 2);
  finishFrame(buf);
  emit(buf);

  // Frame M: max/min since last reset
  bool tv = mm.tMax > -1e5, pv = mm.pMax > -1e5;
  buf[0] = 0;
  appendStr(buf, "$WXM;"); appendInt(buf, seq); appendSep(buf);
  appendOpt(buf, tv, mm.tMax, 1); appendSep(buf);
  appendOpt(buf, tv, mm.tMin, 1); appendSep(buf);
  appendOpt(buf, tv, mm.hMax, 1); appendSep(buf);
  appendOpt(buf, tv, mm.hMin, 1); appendSep(buf);
  appendOpt(buf, pv, mm.pMax, 0); appendSep(buf);
  appendOpt(buf, pv, mm.pMin, 0); appendSep(buf);
  appendFloat(buf, mm.gustMax, 1); appendSep(buf);
  appendInt(buf, mm.gustDir); appendSep(buf);
  appendFloat(buf, mm.windMax, 1); appendSep(buf);
  appendInt(buf, (long)mm.minutesSinceReset); appendSep(buf);
  appendInt(buf, (long)(millis() / 60000UL)); appendSep(buf);
  appendInt(buf, (humOk ? 1 : 0) | (presOk ? 2 : 0) | (humClamped ? 4 : 0));   // bit2 = humidity clamped
  finishFrame(buf);
  emit(buf);
}

void reply(const char *cmd, const char *res) {
  char buf[48];
  buf[0] = 0;
  appendStr(buf, "$WXK;"); appendStr(buf, cmd); appendSep(buf); appendStr(buf, res);
  finishFrame(buf);
  emit(buf);
}

void handleCommand(char *c) {
  while (*c == ' ' || *c == '$') c++;       // tolerate "$RESETMM"
  char *star = strchr(c, '*'); if (star) *star = 0;   // tolerate an appended checksum
  for (char *p = c; *p; p++) if (*p >= 'a' && *p <= 'z') *p -= 32;
  if (strcmp(c, "RESETMM") == 0) { resetMaxMin(); reply("RESETMM", "OK"); }
  else if (strcmp(c, "RESETRAIN") == 0) { resetRain(); reply("RESETRAIN", "OK"); }
  else if (strcmp(c, "PING") == 0) { char t[12]; ltoa(millis() / 60000UL, t, 10); reply("PING", t); }
  else if (strcmp(c, "SEND") == 0) { sendFrames(); lastTx = millis(); }
  else if (*c) reply("ERR", "UNKNOWN");
}

void pollStream(Stream &s, char *b, byte &len) {
  while (s.available()) {
    char ch = s.read();
    if (ch == '\r' || ch == '\n') {
      if (len) { b[len] = 0; handleCommand(b); len = 0; }
    } else if (len < 15) {
      b[len++] = ch;
    } else {
      len = 0;                                  // overflow: drop line
    }
  }
}

// ---------------- setup / loop ----------------
void setup() {
  Serial.begin(USB_BAUD);
  xbee.begin(XBEE_BAUD);
  Serial.println(F("# XBeeWeatherStation v1 ready"));

  pinMode(STAT1, OUTPUT);
  pinMode(STAT2, OUTPUT);
  pinMode(WSPEED, INPUT_PULLUP);
  pinMode(RAIN, INPUT_PULLUP);
  pinMode(REFERENCE_3V3, INPUT);
  pinMode(LIGHT, INPUT);

  // I2C timeout so a missing/unplugged shield (floating SDA/SCL) can never hang the sketch
  Wire.begin();
  Wire.setWireTimeout(25000, true);        // 25 ms, reset TWI on timeout
  myPressure.begin();
  Wire.setWireTimeout(25000, true);
  myPressure.setModeBarometer();
  myPressure.setOversampleRate(7);
  myPressure.enableEventFlags();
  myHumidity.begin();
  Wire.setWireTimeout(25000, true);
  Serial.println(F("# sensors initialised"));

  mmLoad();

  seconds = 0;
  lastSecond = lastTx = lastSave = lastMinuteTick = millis();
  lastWindCheck = millis();

  attachInterrupt(digitalPinToInterrupt(RAIN), rainIRQ, FALLING);
  attachInterrupt(digitalPinToInterrupt(WSPEED), wspeedIRQ, FALLING);
  interrupts();
  wdt_enable(WDTO_8S);                     // auto-reboot if anything ever hangs
}

void loop() {
  wdt_reset();
  pollStream(xbee, cmdBuf, cmdLen);
  pollStream(Serial, cmdBufU, cmdLenU);

  if (millis() - lastSecond >= 1000) {
    digitalWrite(STAT1, HIGH);
    lastSecond += 1000;

    if (++seconds_2m > 119) seconds_2m = 0;
    float currentSpeed = get_wind_speed();
    windspeedmph = currentSpeed;
    int currentDirection = get_wind_direction();
    windspdavg[seconds_2m] = (byte)(currentSpeed + 0.5);
    winddiravg[seconds_2m] = currentDirection;

    if (currentSpeed > windgust_10m[minutes_10m]) {
      windgust_10m[minutes_10m] = currentSpeed;
      windgustdirection_10m[minutes_10m] = currentDirection;
    }
    if (currentSpeed > windgustmph) {         // gust = max 1 s speed of the current minute
      windgustmph = currentSpeed;
      windgustdir = currentDirection;
    }

    if (++seconds > 59) {
      seconds = 0;
      if (++minutes > 59) minutes = 0;
      if (++minutes_10m > 9) minutes_10m = 0;
      rainHour[minutes] = 0;
      windgust_10m[minutes_10m] = 0;
      windgustmph = 0;
      windgustdir = 0;
    }

    if (Wire.getWireTimeoutFlag()) { Wire.clearWireTimeoutFlag(); }
    calcWeather();
    updateMaxMin();
#if LEGACY_USB_CSV
    printLegacyCsv();
#endif
    digitalWrite(STAT1, LOW);
  }

  if (millis() - lastMinuteTick >= 60000UL) {
    lastMinuteTick += 60000UL;
    mm.minutesSinceReset++;                      // persisted with the next save (values change or hourly)
    if (millis() - lastSave >= 3600000UL) mmDirty = true;
    if (mm.minutesSinceReset >= AUTO_RESET_MINUTES) { resetMaxMin(); reply("AUTORESET", "OK"); }
  }

  if (millis() - lastTx >= TX_INTERVAL_MS) {
    lastTx += TX_INTERVAL_MS;
    digitalWrite(STAT2, HIGH);
    sendFrames();
    digitalWrite(STAT2, LOW);
  }

  if (mmDirty && millis() - lastSave >= EEPROM_SAVE_MS) mmSave();
}
