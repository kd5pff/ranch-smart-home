# Snapmaker A350 control page

A local web dashboard for a Snapmaker 2.0 A350, written for the dual-extruder head. It proxies the printer's Luban HTTP API so the browser never sees the printer token, and it adds connection handling and calibration tools that the stock touchscreen / Luban flow does not.

The page is meant to run on the same always-on host as the other services on the ranch hub, on port 8740. The controls are not authenticated. Keep it on a trusted local network, and do not expose the port to the internet.

## Features

Only what this code actually does:

- **Connection reuse and disconnect.** The server stores the Luban session token in `token.json` (mode 0600, not in this repo). Reconnect reuses that token so you do not have to tap Accept on the touchscreen. If the printer keeps returning 401 after several reconnects, the token is discarded and a fresh authorization is required. Disconnect pauses the poller (the pause survives restarts), tells the printer the session is leaving, and keeps the saved token for later.
- **Status and job control.** Shows online / authorized state, head type, temperatures, position, filament, and job progress. Pause, resume, stop, or start a loaded job.
- **Upload & print.** Sends sliced `.gcode`, `.nc`, or `.cnc` toolpaths to the printer, optionally starting the job. STL files are rejected here on purpose.
- **STL model staging.** Drag-and-drop or file-picker uploads stay on the dashboard host under `uploads/stl/`. They are never sent to the printer. Limits are 50 MiB per file and 1 GiB total, with checks on triangle structure and finite coordinates (not a mesh-repair or printability check). You can list, download, or delete staged copies. Slice the model in Luban or another slicer, then upload the G-code with the separate print controls.
- **Move.** Jog X / Y / Z and home.
- **Temperature.** Set nozzle and bed temperature, with PLA / PETG presets and cooldown.
- **Extrude / Retract.** Per-nozzle (T0 / T1), with a temperature guard that blocks extrusion when the selected nozzle is below 200 °C.
- **E-steps calibration.** Reads `M92` / `M503`, a measured-extrusion wizard, optional manual entry, then apply `M92` and save with `M500`. On the dual-extruder head both nozzles share one E value (the firmware's "BACKUP DUAL" slot), so calibrating T0 also sets T1.
- **Z offset (first layer).** `M206 Z` moves both nozzles; `M218 T1 Z` is T1 relative to T0. Raise or lower in 0.01 / 0.02 / 0.05 mm steps, apply, save, or undo. A first-layer guide is on the page. The touchscreen's live Z-offset (`M290`) is not driven here, and Apply is disabled while a print is running.
- **Bed mesh heatmap.** Reads an existing mesh with `M420 V` and draws a color grid with high / low points, tilt versus warp, and a paste-in fallback for offline `M420 V` output. Auto-level probe (`G1029 A`) is offered but disabled on the dual-extruder head: this firmware refuses auto-leveling without the single-extruder 3DP head. Level from the touchscreen, then read the mesh here.
- **Dual-head XY nozzle offset.** Reads `M218`, generates a vernier test print, uploads it without starting, then applies the computed `M218 T1 X/Y` and saves with `M500`. The sign convention follows Marlin and should be confirmed on the first reprint.
- **Lights & fans.** Per-nozzle part fans (`M106` / `M107 P0/P1`). Enclosure light and fan (`M1010 S3/S4`) appear when the printer reports an enclosure. The dual-extruder head has no LED; the hotend / heatsink fan is firmware-automatic.
- **G-code console.** Multi-line input is sent one line at a time, because the printer's `execute_code` API only runs the first line of a batch.
- **Camera.** If a USB UVC webcam is present, the `snapmaker-cam` service runs ustreamer on localhost:8741 and the page proxies the stream. No camera, no stream.

STL staging does not contact, prepare, or start the printer. CSRF protection on staging (`X-Staging-Request` plus a same-origin check) is not authentication.

## Configure

1. Copy `config.env.example` to `config.env` beside the app and `chmod 600` it.
2. Set `SNAP_HOST` to your printer's Luban HTTP URL, for example `http://192.0.2.10:8080` (`192.0.2.0/24` is a documentation placeholder).
3. The first connection may still need a tap on the Snapmaker touchscreen. After that, the saved token is reused.

## Install

This folder is standalone. Other Snapmaker A350 owners can copy it by itself. The unit files assume user `ranch` and this folder at `/opt/ranch-smart-home/snapmaker-a350-control` (a checkout of this repository at `/opt/ranch-smart-home`, or this directory copied there). Edit that prefix if you install somewhere else.

```sh
sudo mkdir -p /opt/ranch-smart-home/snapmaker-a350-control
sudo cp -a app.py stl_uploads.py snapmaker-cam.sh static tests requirements.txt /opt/ranch-smart-home/snapmaker-a350-control/
sudo cp config.env /opt/ranch-smart-home/snapmaker-a350-control/config.env
sudo chmod 600 /opt/ranch-smart-home/snapmaker-a350-control/config.env
sudo cp systemd/snapmaker-web.service systemd/snapmaker-cam.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now snapmaker-web snapmaker-cam
```

Open `http://RANCH_BRIDGE_IP:8740/` on your LAN. Do not replace a live `token.json` when updating the files.

Python 3 and Flask 3.1+ are required (per-request upload limits). The camera service also needs [ustreamer](https://github.com/pikvm/ustreamer) and a USB UVC webcam.

## Run and test locally

Safe local preview, **no poll thread and no printer communication**:

```sh
python3 -m flask --app app run --host 127.0.0.1 --port 8740 --no-reload
```

Open http://127.0.0.1:8740/ on the machine running it. `/api/status` reads cached state; `/api/stl` never contacts the printer. Do not click existing control buttons during a preview unless you intend to talk to a printer.

`python3 app.py` starts the printer poll thread and binds all interfaces. Only use that on a trusted printer network, with `SNAP_HOST` set.

```sh
python3 -m unittest discover -s tests -p 'test_*.py' -v
for test in tests/test_*.js; do node "$test"; done
```

## Screenshots

| File | What it shows |
|---|---|
| [`screenshots/screenshot-overview.png`](screenshots/screenshot-overview.png) | Status, job/upload, motion, temperature, extrude, e-steps, console, camera |
| [`screenshots/screenshot-disconnect.png`](screenshots/screenshot-disconnect.png) | Persisted disconnect / reconnect with the saved token |
| [`screenshots/screenshot-extrude.png`](screenshots/screenshot-extrude.png) | Extrude / retract with per-nozzle temperature guard |
| [`screenshots/screenshot-esteps.png`](screenshots/screenshot-esteps.png) | E-steps calibration wizard |
| [`screenshots/screenshot-zoffset.png`](screenshots/screenshot-zoffset.png) | Per-nozzle Z-offset controls and first-layer guide |
| [`screenshots/screenshot-lights.png`](screenshots/screenshot-lights.png) | Lights and fans, including enclosure controls |
| [`screenshots/screenshot-mesh.png`](screenshots/screenshot-mesh.png) | Bed mesh heatmap from `M420 V` |
| [`screenshots/screenshot-xy-offset.png`](screenshots/screenshot-xy-offset.png) | Dual-head XY vernier offset tool |
| [`screenshots/screenshot-xy-preview.png`](screenshots/screenshot-xy-preview.png) | Vernier preview graphic |

## Layout

```
snapmaker-a350-control/
  app.py                 Flask backend (Luban API proxy, job/upload, camera)
  stl_uploads.py         Local STL staging (not sent to the printer)
  snapmaker-cam.sh       ustreamer launcher for a USB webcam
  config.env.example     SNAP_HOST / PORT
  systemd/               snapmaker-web.service, snapmaker-cam.service
  static/                Page, calibration tools, STL UI
  tests/                 Python and Node unit tests
  screenshots/
```
