"""Gate Wi-Fi poller: outbound GET to the ESP /json once a second, CSV append, page on 127.0.0.1 only."""
import csv, json, os, sys, threading, time, urllib.request
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
TARGET = sys.argv[1] if len(sys.argv) > 1 else "http://GATE_WIFI_HOST"
PORT = int(sys.argv[2]) if len(sys.argv) > 2 else 8766
LOG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs")
os.makedirs(LOG, exist_ok=True)
FIELDS = ["time_local", "ok", "connected", "rssi", "quality", "channel", "bssid", "min", "avg", "max", "samples", "uptime_s", "disconnected_s", "ip"]
last = {"ok": False}; rows = 0
def poll():
    global last, rows
    while True:
        t = datetime.now().astimezone().isoformat(timespec="seconds"); rec = {"time_local": t}
        try:
            with urllib.request.urlopen(TARGET + "/json", timeout=3) as r: d = json.load(r)
            rec.update({k: d.get(k) for k in FIELDS if k in d}); rec["ok"] = True
        except Exception as e:
            rec["ok"] = False; rec["quality"] = "NO RESPONSE (" + type(e).__name__ + ")"
        path = os.path.join(LOG, "gate-wifi-" + t[:10] + ".csv"); new = not os.path.exists(path)
        with open(path, "a", newline="") as f:
            w = csv.DictWriter(f, FIELDS, extrasaction="ignore")
            if new: w.writeheader()
            w.writerow(rec)
        last = rec; rows += 1; time.sleep(1)
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        if self.headers.get("Host", "") not in (f"127.0.0.1:{PORT}", f"localhost:{PORT}"):
            self.send_response(403); self.end_headers(); return
        if self.path == "/json":
            b = json.dumps({"target": TARGET, "rows_this_run": rows, "last": last}).encode(); ct = "application/json"
        else:
            b = (b"<!doctype html><meta name=viewport content='width=device-width'><body style='background:#000;color:#5f5;font-family:monospace'>"
                 b"<h3>GATE WI-FI LOGGER (127.0.0.1 only)</h3><pre id=p></pre><script>setInterval(async()=>{document.getElementById('p').textContent="
                 b"JSON.stringify(await (await fetch('/json')).json(),null,1)},1000)</script>"); ct = "text/html"
        self.send_response(200); self.send_header("Content-Type", ct); self.send_header("Cache-Control", "no-store"); self.end_headers(); self.wfile.write(b)
threading.Thread(target=poll, daemon=True).start()
ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
