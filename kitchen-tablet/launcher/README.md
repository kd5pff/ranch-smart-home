# Ranch Launcher

Custom Android home-screen launcher for the owner's Samsung Galaxy tablet.
Black Ranch Project Dashboard style, with live Weather, Gate, and RV temp tiles,
a favorites dock, and one searchable alphabetical app drawer.

## Sideload (Galaxy tablet)

1. Copy `ranch-launcher.apk` to the tablet (USB, Drive, or Files).
2. Settings → Apps → Special app access → Install unknown apps → allow the app you use to open the APK (Files, Chrome, etc.).
3. Open the APK and install it.
4. Settings → Apps → Choose default apps → Home app → Ranch.
5. If Android asks at the Home press, pick Ranch and set it as default.

To go back to One UI Home, use the same Home app setting.

## Tiles

Tiles refresh every 45 seconds (configurable 30–60). Weather tries the LAN URL first, then Adafruit IO if an AIO key is saved, then the Tailscale fallback URL. Gate and RV tiles still use only their LAN / fallback URLs. Failed or stale reads show Offline / Stale / Fault and keep the last attempt from looking like live data. Adafruit weather is marked Stale if the reading is older than 5 minutes, and the tile shows the source label “Adafruit” plus the data age.

The launcher only issues HTTP GET. It never calls gate open/trigger endpoints. Enter your Adafruit IO username (default `your_aio_username`) and AIO key in Settings, in the Adafruit IO section (gear icon on the home screen). The key is stored in EncryptedSharedPreferences on the tablet (falling back to private app prefs). It is never logged or baked into the APK.

Default endpoints (editable in Settings):

- Weather: `http://RANCH_BRIDGE_IP:8080/api/current`, fallback `http://RANCH_BRIDGE_TAILSCALE_IP:8080/api/current`
- Gate: `http://GATE_CONTROLLER_IP/api/status` (read `gate_state`, `rssi` only)
- RV temp: `http://RANCH_BRIDGE_IP:8080/api/sensors`, fallback `http://RANCH_BRIDGE_TAILSCALE_IP:8080/api/sensors` (sensor key `rv`). The temp-rv board at `TEMP_RV_IP` / `TEMP_RV_HOST` has no JSON HTTP route in firmware 0.8.1.

## Build

```
export JAVA_HOME=/usr/lib/jvm/java-21-openjdk-amd64
export ANDROID_HOME=$HOME/android-sdk
./gradlew assembleRelease
cp app/build/outputs/apk/release/app-release.apk ranch-launcher-v4.apk
```
