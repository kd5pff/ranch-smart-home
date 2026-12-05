# Family Walmart List

A kid-friendly shopping list for the kitchen Android tablet. It runs on the build PC only, on the home LAN. There is no Walmart login, no scraping, and no checkout in this app.

## Tablet URL

http://TABLET_SERVER_IP:8770/

That address is the build PC's current Wi-Fi IP on `LAN_SUBNET_CIDR`. Loopback works too: http://127.0.0.1:8770/

## What it does

- Big favorite-item buttons (editable in Settings: add, remove, reorder)
- A text box to type anything else
- Optional quantity and who added it (Parent 1, Parent 2, Kid 1, Kid 2, or a typed name)
- A running list with item, quantity, who, and time
- Tap an item to edit, remove, or mark it in the cart
- In-cart items are shown separately and greyed; "Clear these" removes them

## Where it lives

- App and data in this folder (`kitchen-tablet/family-list`)
- List file: `data/list.json`
- Logs: `logs/` (created by the start script; not committed)

Runtime matches the Ranch Project Dashboard: Python 3.12 from `py -3.12`, standard library only. Port 8770, bound to `0.0.0.0`.

## Autostart

A per-user scheduled task named **Family Walmart List** starts the server at logon (hidden window) and checks again every 5 minutes so a crash is restarted. The start script is `start-walmart-list.ps1`. It is idempotent: if port 8770 is already listening, it does nothing.

To install or reinstall the task, from this directory:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\install-autostart.ps1
```

To remove it: `uninstall-autostart.ps1`.

## Network limits

The app itself rejects any client that is not loopback or `LAN_SUBNET_CIDR` (example `198.51.100.0/24`). It also checks the Host header (localhost, 127.0.0.1, and the host's own name and addresses). It is not exposed outside the LAN: no port forwards, tunnels, or funnels were set up.

This project does not create or change Windows Firewall rules, router, UniFi, or Pi settings.

## API

All routes return JSON except the web page and static files. Mutating calls from a browser must come from this page's Origin. `curl` from the LAN does not need extra headers.

Example calls from the build PC:

```powershell
curl http://127.0.0.1:8770/api/list

curl -X POST http://127.0.0.1:8770/api/items -H "Content-Type: application/json" -d "{\"name\":\"Milk\",\"qty\":\"2\",\"added_by\":\"Kid 1\"}"

curl -X PATCH http://127.0.0.1:8770/api/items/ITEM_ID -H "Content-Type: application/json" -d "{\"qty\":\"3\"}"

curl -X POST http://127.0.0.1:8770/api/items/ITEM_ID/in-cart

curl -X DELETE http://127.0.0.1:8770/api/items/ITEM_ID

curl -X POST http://127.0.0.1:8770/api/clear-in-cart

curl http://127.0.0.1:8770/api/favorites

curl -X PUT http://127.0.0.1:8770/api/favorites -H "Content-Type: application/json" -d "{\"favorites\":[\"Milk\",\"Eggs\",\"Bread\"]}"
```

Item fields: `id`, `name`, `qty`, `added_by`, `added_at`, `status` (`pending` or `in_cart`).

## Add to the Android home screen

Full PWA install needs a secure context (HTTPS or localhost). This page is plain HTTP on the LAN, so Chrome will not treat it as a fully installable PWA and the service worker will not run on the tablet. Chrome can still add a home-screen shortcut. That is expected; HTTPS certificates were not set up.

On the kitchen tablet:

1. Join the home Wi-Fi (`LAN_SUBNET_CIDR`, example `198.51.100.0/24`).
2. Open Chrome and go to http://TABLET_SERVER_IP:8770/
3. Tap the three-dot menu in the upper right.
4. Tap **Add to Home screen**. If you see **Install app**, that may appear on some Chrome versions but can still be only a shortcut over HTTP.
5. Keep the name **Walmart List** and tap **Add**.
6. Open it from the new home-screen icon.

The list is live only while the tablet can reach the build PC on the home network.

## Tests

From `app` (this project's `app` directory):

```powershell
py -3.12 app.py --self-check
```

## Manual start

From this directory:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\start-walmart-list.ps1
```
