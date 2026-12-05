# Gate controller: Yunshan WIFI-RELAY (ESP-12F)

Standalone gate-only firmware for the Yunshan 7–30 V DC Wi-Fi relay board (also sold as **HW-622**,
"ESP8266 relay 7-30V Yunshan/Lysignal ESP-12F"). It pulses the relay's dry contact across the LiftMaster
LA500UL **OPEN** input. There is no other sensor code.

Firmware version in source: `gate-1.0.2` (see `config.h`). "Yunshan" is the hardware only; the hostname is
`gate-controller`. `gate_logic.h` covers the IP allow-list, cooldown and pulse limits; since `gate-1.0.0`
`decide()` no longer requires a token (LAN-only access plus the allow-list).

Flashing is done one step at a time, only with the owner's approval, after backing up the factory image.
Host unit tests are in `tests/` (`tests/run_tests.sh`, needs `g++`).

## Pinout verdict

| GPIO | Function | Level | Confidence |
|---|---|---|---|
| **4** | **Relay** (via NPN transistor, 2N3904 per teardown) | **HIGH = relay on** (NO–COM closed), red LED on | **High** |
| **5** | **Opto input** (PC817): energising the input terminal pulls GPIO5 **LOW** | active LOW | **High** |
| 2 | Blue status LED (Tasmota: "Link and Power status") | active LOW | High (most boards) |
| 0 | Boot jumper (P5) to GND for flashing | — | High |
| 1 / 3 | TX / RX on header P6 (with GND) | — | High |
| 12 | Second blue LED near the antenna on *some* variants (blakadder "ESP12F-10A" calls it Relay2) | — | Low; unused |

Sources (all agree on relay = GPIO4, input = GPIO5, LED = GPIO2):
- Tasmota built-in module **"Yunshan Relay" (Module 33)**, `tasmota/include/tasmota_template.h`: GPIO04 "Red Led and Relay (0 = Off, 1 = On)", GPIO05 "Blue Led and OptoCoupler input", GPIO02 "Blue Led (0 = On, 1 = Off)", GPIO00 "Flash jumper".
  https://github.com/arendst/Tasmota/blob/development/tasmota/include/tasmota_template.h
- blakadder template "Yunshan 7-30V 10A Relay Board (HW-622)": GPIO4 Relay1, GPIO5 Switch, GPIO2 Led1i, GPIO0 Button. https://templates.blakadder.com/yunshan_HW-622.html
- ucexperiment teardown (2016): ESP-12E module, MP2303 buck regulator, JQC-3FF relay, **GPIO4 → 2N3904 → relay, HIGH = NO closed**, PC817 on GPIO5 (input high → GPIO5 low), blue LED on GPIO2 (low = on), P5 boot jumper, P6 TX/RX/GND. Needed ≥9 V, 5 V didn't work.
  https://ucexperiment.wordpress.com/2016/12/18/yunshan-esp8266-250v-15a-acdc-network-wifi-relay-module/
- zorruno (2020): GPIO4 relay, GPIO5 input, GPIO0 header; 5 V supply didn't work, 12 V did. https://zorruno.com/2020/yunshan-hw-622-network-relay-module/
- ayatec HW-622: opto input isolated (GND EXT separate from board GND), no 3.3 V/5 V header pins for flashing, so the board needs its own supply; recommends ≤12 V input to limit heat. https://control.ayatec.eu/introducing-relay-module-hw-622/
- haade.fr: ESP-12F version; terminals: 7–30 V in; NC/COM/NO; input 5V/GPIO5/GND; FT232 at 3.3 V, TX↔RX crossed, GND common. https://haade.fr/en/blog/domotize-your-garage-door-for-5

**Overall confidence: high** for relay GPIO4 active-high and opto GPIO5 active-low. No official vendor schematic was found.
The transistor's base pull-down resistor is **unconfirmed** (no published schematic).

**Variants:**
- Older boards carry an ESP-12E, newer ones an ESP-12F. Both normally have a **4 MB** flash. Confirm with `esptool flash_id` before choosing the layout (see below); `4M2M` is used here.
- Some boards have the extra GPIO12 LED.
- **Don't confuse this board with the "LC Technology" ESP-01 relay boards** (they switch the relay through a serial MCU) or other
  "ESP12F_Relay_X1"-style boards that use other GPIOs. If the board isn't silkscreened Yunshan/HW-622, or doesn't have the 7–30 V / NC-COM-NO /
  5V-GPIO5-GND terminal layout, stop and re-check.

## Boot safety

1. **GPIO4 is not a strap pin.** Only GPIO0, GPIO2 and GPIO15 are sampled at reset, and GPIO16 (D0) is the one that goes high at boot.
   GPIO4 is not driven by the boot ROM; it is a high-impedance input through reset and the ~100–300 ms boot. A floating, high-impedance pin can't
   supply the milliamps of base current a 2N3904 needs to pull in a relay coil.
2. The ESP8266 core sets every pin to INPUT at start. The sketch's `preinit()` hook then drives GPIO4 **LOW**, latching the level before enabling the
   output, before C++ globals or `setup()` run. The first line of `setup()` repeats this.
3. Pulse 500 ms, hard watchdog at 2 s (two independent timers plus a loop check). Triggers are refused for 5 s after boot. The relay is forced off on
   Wi-Fi loss and during OTA.
4. **Unconfirmed:** whether the board has a base-to-emitter pull-down on the transistor. Check it with a meter, power off: measure the resistance from the
   transistor base, or GPIO4, to GND. **Bench test (required):** 10+ power cycles plus the reset button, and watch the red relay LED and listen. It must never click.
5. One teardown (haade.fr) says that if the red relay LED is lit at power-up the board won't enter flash mode. Treat a lit relay LED at power-up as
   "stop and investigate".
6. GPIO2 (blue LED, active LOW) is a strap pin that must be high at boot. The LED and its resistor to 3V3 already hold it high. The firmware only drives it
   after boot: solid when Wi-Fi is up, blinking while searching. Set `STATUS_LED_ENABLED 0` to leave GPIO2 alone.

Pins and levels are in `gate_controller/config.h`: `RELAY_PIN 4`, `RELAY_ACTIVE_HIGH 1`, `OPTO_PIN 5`, `OPTO_ACTIVE_LOW 1`, `STATUS_LED_PIN 2`. The pin
guard in `gate.h` refuses GPIO0/2/15/16, TX/RX and the flash pins (6–11) for the relay.

## Firmware behaviour

- **STA-only Wi-Fi**. No soft-AP fallback, auto-reconnect. Hostname `gate-controller`.
- `GET /gate`: status page in the Ranch Project Dashboard colors (bg `#10120e`, panels `#191c14` / `#22261b`, ink `#f4f0e6`, brass `#e4c79a`,
  green `#d7f0a8`, moss `#8eae62`). A large **Hold to open** button sits at the top, above the status table. It must be held for **2 seconds**
  continuously (progress fill); releasing early cancels and does not fire. Works with touch (Android Chrome) and mouse. There is **no token**
  field. `GET /` redirects there.
- `GET /api/status`: JSON with fw (`gate-1.0.2`), `gate_state` (`closed` or `not_closed` when `OPTO_MEANS_CLOSED` is 1), uptime, IP, RSSI, relay state/pin/level, cooldown left, trigger count, last trigger time/age/IP/source,
  last off reason, reset reason, free heap, and `opto{pin, trigger_enabled, active, raw_active, armed, edges, triggers, refused}`. No secrets.
- `POST /api/trigger`, checked in this order (no token, no bad-token lockout):
  1. The client must be in IOT_SUBNET_CIDR or LAN_SUBNET_CIDR and reach the board via its station IP → else **403**.
  2. Ready (Wi-Fi up, not OTA, past the 5 s hold-off) → else **503**.
  3. A pulse already running → **409**.
  4. 10 s cooldown → **429** with `retry_after_s` and a `Retry-After` header.
  5. Otherwise **200**. Non-POST gets **405**.
- **OTA:** ArduinoOTA, hostname `gate-controller`, port 8266, password from `secrets.h`. Starts once Wi-Fi is up and also advertises `GATE_CONTROLLER_HOST`.
- **Opto input (GPIO5), `OPTO_TRIGGER_ENABLED 0` by default:**
  - The input is always read (INPUT_PULLUP, active LOW), debounced (50 ms) and reported in status.
  - With the flag set to 1, a debounced **inactive→active edge** pulses the relay. A held input never repeats; it must be released first. An input
    that is already active at boot won't fire until it has been released.
  - The trigger obeys the same 10 s cooldown, 5 s boot hold-off, Wi-Fi/OTA readiness and busy check. Edges it refuses are counted in `opto.refused`.
  - The opto input is isolated: its GND terminal is not board GND. To use the board's own 5 V for a dry contact, follow the teardowns: board **5V → switch →
    GPIO5 terminal**, and link the input **GND** terminal to board GND.

## Secrets

- `gate_controller/secrets.h` (gitignored, user-only) holds `WIFI_SSID`, `WIFI_PASS`, and
  `GATE_OTA_PASS`. There is **no gate token** as of `gate-1.0.0`; the page and `/api/trigger` rely on being on the LAN (plus the source-IP
  allow-list). The OTA password is still required and must never be printed in chat.
- `private\ota-password.txt`: user-only. `private\gate-token.txt` and `private\gate-token.header` are leftover from the previous firmware
  and are **not used**.
- `build\` and `backup\` are gitignored and locked to user. The .bin contains the Wi-Fi and OTA secrets.

## Build and test (compile only)

```powershell
cd gate-controller\yunshan-relay
.\build.ps1    # FQBN esp8266:esp8266:generic:eesz=4M2M,ResetMethod=ck,FlashMode=dout,led=2 (core 3.1.2)
```
- `eesz=4M2M`: 4 MB flash, 2 MB filesystem, about 1 MB OTA slot.
- `ResetMethod=ck` (no DTR/RTS auto-reset): this board is put into flash mode by hand with the jumper.
- `FlashMode=dout`: the most compatible mode.

Host tests: `sh tests/run_tests.sh` runs `test_gate_logic.cpp` (IP allow-list, cooldown, pulse, `decide()` without a token) and
`test_opto_logic.cpp` (debounce, edge-only, boot-active, bounce, millis() wrap, shared cooldown).

## USB-serial flashing (ONLY after the owner's OK, one step at a time)

**Hardware:**
- A **3.3 V** USB-TTL adapter (set its jumper to 3.3 V; FT232/CP2102/CH340). **Never 5 V on the ESP pins.**
- Header **P6**: adapter **TX → ESP RX**, adapter **RX → ESP TX**, **GND ↔ GND**. Don't connect the adapter's 3.3 V or 5 V pin: this board has no
  3.3 V header pin for it, and the adapter can't supply the ESP's Wi-Fi current anyway.
- **Power from the board's own DC terminal**: 9–12 V DC recommended. The range is 7–30 V; teardowns say 5 V doesn't work and >12 V runs hot.
  Use its own supply, separate from the gate operator's power.
- **Flash mode:** close the **P5 boot jumper** (GPIO0 to GND), then power-cycle the DC supply. The blue LED should be on and the **red relay LED off**.
  After flashing: **remove the jumper** and power-cycle again to run.
- Each esptool command below leaves the chip in the bootloader (`--after no_reset`). Power-cycle with the jumper still closed between commands.

```powershell
$py   = "$env:LOCALAPPDATA\Arduino15\packages\esp8266\tools\python3\3.7.2-post1\python3.exe"
$core = "$env:LOCALAPPDATA\Arduino15\packages\esp8266\hardware\esp8266\3.1.2\tools"
$port = "COMx"     # placeholder: the USB-TTL adapter's port
$root = "gate-controller\yunshan-relay"   # from the repository root

# 1) Identify the chip and flash size (confirms 4 MB) - jumper closed, power-cycled
& $py "$core\esptool\esptool.py" --chip esp8266 --port $port --baud 115200 --before no_reset --after no_reset flash_id

# 2) Back up the factory firmware (whole 4 MB; use the size flash_id reported) - power-cycle first
New-Item -ItemType Directory "$root\backup" -Force | Out-Null
& $py "$core\esptool\esptool.py" --chip esp8266 --port $port --baud 115200 --before no_reset --after no_reset read_flash 0x0 0x400000 "$root\backup\yunshan-factory-4MB.bin"
Get-FileHash "$root\backup\yunshan-factory-4MB.bin"

# 3) Flash this firmware - power-cycle first. Either esptool...
& $py "$core\esptool\esptool.py" --chip esp8266 --port $port --baud 115200 --before no_reset --after soft_reset write_flash --flash_mode dout --flash_size 4MB 0x0 "$root\build\gate_controller.ino.bin"
#    ...or arduino-cli (same FQBN as the build)
tools\arduino-cli\arduino-cli.exe upload -p $port --fqbn "esp8266:esp8266:generic:eesz=4M2M,ResetMethod=ck,FlashMode=dout,led=2" --input-dir "$root\build"

# 4) Remove the P5 jumper, power-cycle, then watch the boot log (only after the owner OKs opening the port)
```

To restore the factory firmware: `write_flash 0x0 "$root\backup\yunshan-factory-4MB.bin"` (jumper closed). Optionally run `erase_flash` first if
the stored Wi-Fi config misbehaves. This firmware uses `WiFi.persistent(false)` and doesn't rely on the flash Wi-Fi config.

## OTA (after the first USB flash)

The board is already on the network at **GATE_CONTROLLER_IP**, hostname `gate-controller`, OTA port **8266**. Do not run this until the owner says to.

```powershell
$py   = "$env:LOCALAPPDATA\Arduino15\packages\esp8266\tools\python3\3.7.2-post1\python3.exe"
$core = "$env:LOCALAPPDATA\Arduino15\packages\esp8266\hardware\esp8266\3.1.2\tools"
$pw = (Get-Content "$root\private\ota-password.txt" -Raw).Trim()
& $py "$core\espota.py" -i GATE_CONTROLLER_IP -p 8266 -a $pw -f "$root\build\gate_controller.ino.bin"
Remove-Variable pw
```
The relay is forced off for the whole upload. The password shows in the local process list while espota runs; that's fine on the build PC.
Never print the password in chat.

## Trigger from a PC

No token header. Must be sent from an address in `ALLOW_NETS` (examples `203.0.113.0/24` and `198.51.100.0/24`).

```powershell
curl.exe -s -X POST http://GATE_CONTROLLER_IP/api/trigger
curl.exe -s http://GATE_CONTROLLER_IP/api/status
```

## Gate wiring (after the bench test and the owner's OK, power off)

1. Relay terminals: **COM and NO only** → across the LA500UL expansion board (ExB 014D1415A) **OPN (+)** and **COM (−)**. **Never NC**: NC is closed
   whenever the relay is off or unpowered, which would hold OPEN. **Not SBC.** It's a dry contact; nothing else on those wires.
2. Before wiring, confirm the terminal labels and OPEN-only behaviour against the LA500UL manual and the actual board. The board's own NC/COM/NO silkscreen order
   varies between batches, so beep the contacts out with a meter (relay off: COM–NC closed, COM–NO open).
3. Board power: its own 9–12 V DC supply on the 7–30 V terminal, **separate from the gate operator's power**. Don't power it from the gate's accessory output
   unless the LA500UL manual says that output is suitable.
4. The gate's own obstruction and safety sensing (photo-eyes, edges, entrapment) stays in charge. This relay only emulates a button press.

## Bench test before connecting the gate

- 10+ DC power cycles plus resets with nothing on the relay contacts: the red LED stays off and there's no click.
- Then, with a meter on COM–NO:
  - Hold **Hold to open** for 2 s, or `POST /api/trigger` from an allowed LAN address: a 500 ms closure;
  - releasing the button early: no pulse;
  - again within 10 s: 429;
  - from a client outside the allowed subnets: 403;
  - Wi-Fi off mid-pulse: the relay opens;
  - OTA: the relay stays open.

## Things the owner must verify

- The board is the Yunshan/HW-622 layout (7–30 V, NC/COM/NO, 5V/GPIO5/GND terminals, P5 jumper, P6 TX/RX/GND).
- `flash_id` reports 4 MB (otherwise change `eesz` and rebuild).
- The transistor base pull-down, measured power-off (unconfirmed), and the boot no-click test.
- That the red relay LED is off at power-up in both run and flash mode.
- The 3.3 V adapter setting, TX/RX crossed, and the adapter's power pin not connected.
- Supply voltage: 9–12 V, separate from the gate.
- The OPN+/COM− labels on the ExB board, and COM/NO beeped out on the relay.
- That the opto trigger stays disabled until he wants it, and how it will be wired (5V → switch → GPIO5, input GND linked to board GND).
- Each step (flash_id, backup, flash, serial monitor, OTA) needs his own OK.
