# kitchen-tablet

| Folder | What | Status |
|---|---|---|
| `launcher/` | Android home-screen launcher (Kotlin, Jetpack Compose, minSdk 26) styled to match the ranch dashboard. Live **Weather**, **Gate** and **RV temp** tiles refreshed every 30-60 s with Offline / Stale / Fault states, a favorites dock and a searchable alphabetical app drawer. HTTP **GET only**: it reads gate status and never calls any open/trigger endpoint. Weather tries the LAN dashboard, then Adafruit IO, then a Tailscale fallback URL. The AIO key is stored in EncryptedSharedPreferences, never logged or baked into the APK. | Running |
| `family-list/` | Kid-friendly shared shopping list for the kitchen tablet. Python standard library only; big favorite-item buttons (editable), free text, quantity, who-added, in-cart state, installable PWA (manifest + service worker). Access control: loopback and one configured LAN subnet only (`WALMARTLIST_LAN_CIDR`), Host/Origin checks, strict security headers, body-size limit. No login, no store accounts, no checkout. 30 unit tests. | Running |

## Build / run

* Launcher: set the default endpoints in `launcher/app/src/main/java/com/ranch/launcher/data/Models.kt` and `res/xml/network_security_config.xml` (placeholders `RANCH_BRIDGE_IP`, `GATE_CONTROLLER_IP`, ...), then `./gradlew assembleRelease`. Signing keys and `local.properties` are not in the repo.
* Family list: `cd family-list/app && python3 -m unittest discover -s tests`; start with `python3 app.py` (port 8770). Windows autostart scripts are included (`install-autostart.ps1`).
