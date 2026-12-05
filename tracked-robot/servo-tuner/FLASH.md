# Flashing the FireBeetle servo tuner

The sketch in `tracked-bot-servo-tuner/` is the **v0.2.8** source (auto-zero on top of the v0.2.7 accelerometer). **v0.2.8 was cancelled before it was built. The board runs v0.2.7.** Flashing this tree is a new build, not a copy of the image on the board. There is no committed firmware binary and no hash to check against.

Do not flash unless you mean to replace what is on the board. Servo power stays off until output-enable behavior is verified on the hardware. The output-enable line's pull at reset is still unverified, so a servo can twitch during reset or flashing before `setup()` runs. OTA is disabled (`/update` returns 403). USB only.

## Build

Board: DFRobot FireBeetle 2 ESP32-S3 (N4). Copy `wifi_secret.h.example` to `wifi_secret.h` and `ap_secret.h.example` to `ap_secret.h` (gitignored). An empty or short AP password disables the fallback hotspot; the firmware does not run an open AP.

```
arduino-cli compile --fqbn "esp32:esp32:dfrobot_firebeetle2_esp32s3:FlashSize=4M,FlashMode=qio,PSRAM=disabled,USBMode=hwcdc,CDCOnBoot=cdc,UploadMode=default,PartitionScheme=default,EraseFlash=none" --output-dir build tracked-bot-servo-tuner
```

## Flash the application only

Use the app image at offset `0x10000`. Do not flash `*.merged.bin`: that rewrites the bootloader, partition table, and NVS. Replace `PORT` with the board's serial device (`COMx` on Windows, `/dev/ttyACM0` on Linux).

```
esptool --chip esp32s3 --port PORT --baud 921600 write-flash 0x10000 build/tracked-bot-servo-tuner.ino.bin
```

## After flashing

1. `GET /api/status` reports the version you just built (`fw` is `0.2.8-firebeetle-servo-tuner` for this tree). Until you flash, the board still reports v0.2.7.
2. Outputs stay off: `oe_commanded_high` true, `servo_enabled_mask` 0, `led_on` false.
3. Enable one channel only with servo power still off, then STOP. Closing the page or losing the link must drop outputs within about 1.5 s.
4. Power-cycle and confirm nothing comes up enabled. NVS restores limits and brightness only, not an enabled channel.

Drive commands stay unavailable. A fallback hotspot named `TrackBot` can start about 18 s after home Wi-Fi is lost, using the password compiled in from `ap_secret.h`.

## LED pin

`led_config.h` sets `LED_PWM_PIN`. `-1` leaves the LED inert. Do not use strapping pins GPIO 0, 3, 45, or 46; USB GPIO 19/20; flash/PSRAM GPIO 26–37; UART0 GPIO 43/44; or pins already used here (GPIO 1 SDA, GPIO 2 SCL, GPIO 14 output-enable). The default in this tree is GPIO 13 (D11).
