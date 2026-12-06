# Driveway chime wiring — ESP8266 D1 mini + DY-SV17F

This unit is a **Wemos / LOLIN D1 mini (ESP8266)**, not an ESP32. The ESP8266
has one full hardware UART (used by USB) and a second UART that is **TX only**.
The design uses that TX-only UART so flashing and the serial console stay on
USB, and so we never feed a possibly-5 V module TX into an ESP8266 pin.

Nothing is flashed until the owner says OK.

## Power (do this first)

The DY-SV17F has a built-in ~5 W amp. Peak current into a 4 Ω speaker can
exceed 1 A. **Do not power the module from the D1 mini's 3.3 V pin, and do not
run the speaker off a PC USB port.**

- One **5 V, 2 A** wall supply.
- Supply 5 V and GND to the DY-SV17F **V5** and **GND**.
- The same 5 V goes to the D1 mini **5V / VIN**, common GND.
- Unplug USB from the D1 mini when that 5 V supply is connected, so you do not
  back-feed the computer. After the first USB flash, use OTA.

Speaker: 4–8 Ω, **SPK+** and **SPK−** on the module only. Do not drive the
speaker from an ESP pin.

## Load the sounds onto the module

1. Unplug the module from the D1 (or at least leave UART wires off).
2. Plug the module's **micro-USB** into a computer. It mounts as a flash drive
   of about 4 MB.
3. Back up whatever is already on the drive, then quick-format it (FAT).
4. UART "play specified track N" plays the **N-th file in storage order**, not
   by name. Copy files one at a time, `00001.mp3` first, onto an empty drive.
   Explorer's multi-select copy does not guarantee that order.
5. From this folder, run `sounds-v2/copy-to-module.ps1 -Drive <letter>` on the
   flash PC. The script refuses non-removable or large drives and non-empty
   drives, then copies `00001`…`00020` in order and checks each file's hash.
6. Eject, unplug, re-wire, and power up.

The MP3 files themselves are not in this repo folder (see the track list in
`sounds-v2/TRACKS.md` and the README). Place `00001.mp3` … `00020.mp3` next to
the copy script before running it.

## UART mode on the DY-SV17F

Tie the CON pins **before** you apply power. The module samples them in the
first ~30 ms, then **CON3 becomes the BUSY output**.

| CON pin | Level | How to wire it |
| --- | --- | --- |
| CON1 | 0 | Directly to GND (or 10 kΩ to GND) |
| CON2 | 0 | Directly to GND (or 10 kΩ to GND) |
| CON3 | 1 at boot, then BUSY | **10 kΩ pull-up to the module's 3.3 V pin**, and a wire to D5. Do **not** tie CON3 hard to 5 V. After boot the pin is an output; a hard tie to 5 V fights BUSY when it goes low. |

In UART mode:

- **IO0** is the module **TXD** — leave it **unconnected** (TX-only design).
- **IO1** is the module **RXD** — this is what the ESP transmits into.

Logic is 3.3 V compatible. A **1 kΩ series resistor** on the ESP TX line is
cheap insurance.

## Default pin map (Serial1, recommended)

| D1 mini | GPIO | Direction | Goes to | Why this pin |
| --- | --- | --- | --- | --- |
| **D4** | GPIO2 | TX only, 9600 8N1 | DY-SV17F **IO1 / RXD** through 1 kΩ | Hardware **Serial1** is TX-only on GPIO2. USB Serial stays free. GPIO2 must be **high at boot**; UART idle is high, and the module RX does not pull it down. The onboard LED may flicker during TX; that is normal. |
| **D5** | GPIO14 | Input | DY-SV17F **CON3** (BUSY) | Safe at boot (not a strap pin). Datasheet: HIGH while playing, LOW when stopped. The page also shows the raw level in case a given board is inverted. |
| TX / RX | GPIO1 / GPIO3 | USB UART0 | USB serial only | Programming and debug at 115200. Do **not** also attach the module here. |
| 5V, GND | — | Power | Shared 5 V supply, common ground | See power section. |
| 3V3 | — | — | CON3 pull-up *or* use the module's own 3.3 V pin (preferred) | Never power the amp from 3V3. |

Leave D3 (GPIO0, flash button, must be high at boot) and D8 (GPIO15, must be
low at boot) unwired.

```
5 V supply (2 A)
  ├─ DY-SV17F V5
  └─ D1 mini 5V / VIN
GND ───────────────── common (supply, D1, module, speaker return is via SPK−)

D1 D4 (GPIO2, Serial1 TX) ── 1 kΩ ── DY-SV17F IO1 / RXD
D1 D5 (GPIO14) ──────────────────── DY-SV17F CON3   (+ 10 kΩ to module 3.3 V)
DY-SV17F CON1 ── GND
DY-SV17F CON2 ── GND
DY-SV17F IO0 / TXD  (no connect)
DY-SV17F SPK+ / SPK− ── 4–8 Ω speaker
```

## Alternative: SoftwareSerial on D7

If a particular D1 clone makes Serial1 / D4 awkward, set `DY_USE_SERIAL1` to
`0` in `driveway-chime/config.h`. TX moves to **D7 / GPIO13**, still 9600 8N1,
still through 1 kΩ into IO1/RXD. D6 is claimed as an unused SoftwareSerial RX
pin and is not wired. 9600 is within what ESP8266 SoftwareSerial can do with
short wires; Serial1 is still the better default.

## Why not UART0, and why not an ESP32

- **UART0** (the TX/RX pins next to USB) is the boot console and the upload
  path. Sharing it with the module would dump boot text into the player and
  would make USB flashing unreliable.
- **ESP32** has extra hardware UARTs, which is why it often shows up in
  examples. This design stays on an ESP8266 D1 mini, using Serial1 TX-only
  (or SoftwareSerial) instead.

## How a track is started

This export is the **MP3 playback** side only. A track plays when:

1. Someone opens `http://driveway-chime.local/` and uses **Play test chime**
   or a Track list Play button (`POST /api/play`, also accepted as GET).
2. Optional MQTT, if `MQTT_HOST` is set in `secrets.h`: a message on
   `ranch/driveway/chime/cmd`.
3. The optional weather-alert path in `alerts.h`, when the firmware is built
   with `ALERTS_ENABLE 1` (off by default). See the README.

A 10 s cooldown (settable on the page) is still stored for an automatic
driveway trigger, but that trigger-input path is not included here.
