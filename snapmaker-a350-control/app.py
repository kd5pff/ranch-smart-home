"""Snapmaker 2.0 web dashboard - proxies the Luban HTTP API (v1) so the browser never sees the token."""
import glob, json, os, threading, time, urllib.parse, urllib.request, uuid
from stl_uploads import register_stl_uploads
from flask import Flask, jsonify, request, send_from_directory

PRINTER = os.environ.get("SNAP_HOST", "http://192.0.2.10:8080")
BASE = os.path.dirname(os.path.abspath(__file__))
TOKEN_FILE = os.path.join(BASE, "token.json")
PAUSE_FILE = os.path.join(BASE, "paused.json")
CAM_URL = os.environ.get("CAM_URL", "/camera/stream")  # proxied via ustreamer on :8741
HEADS = {1: ("3D Printer", "Single extruder"), 2: ("CNC", "Standard CNC"), 3: ("Laser", "1.6W laser"),
         4: ("Laser", "10W laser"), 5: ("3D Printer", "Dual extruder"), 6: ("Laser", "20W laser"),
         7: ("Laser", "40W laser"), 8: ("CNC", "200W CNC"), 9: ("Laser", "2W IR laser")}
app = Flask(__name__, static_folder="static")
register_stl_uploads(app, BASE)
lock = threading.Lock()
state = {"paused": os.path.exists(PAUSE_FILE), "online": False, "authorized": False, "last": None, "error": None, "info": {}, "ts": 0}


def _load_token():
    try:
        with open(TOKEN_FILE) as f:
            return json.load(f).get("token")
    except Exception:
        return None


def _save(d):
    old = os.umask(0o077)
    try:
        with open(TOKEN_FILE, "w") as f:
            json.dump(d, f)
    finally:
        os.umask(old)


def _req(path, data=None, timeout=6, method=None):
    url = PRINTER + path
    body = urllib.parse.urlencode(data).encode() if data is not None else None
    r = urllib.request.urlopen(urllib.request.Request(url, data=body, method=method), timeout=timeout)
    raw = r.read().decode(errors="replace")
    return r.status, raw


def connect():
    tok = _load_token()
    code, raw = _req("/api/v1/connect", {"token": tok} if tok else {})
    d = json.loads(raw) if raw.strip() else {}
    if d.get("token") and d["token"] != tok:
        _save(d)
    state["info"] = {k: v for k, v in d.items() if k != "token"}
    return d


def poll_loop():
    last_connect = 0
    while True:
        if state["paused"]:
            state.update(online=False, authorized=False, error=None, ts=time.time()); last_connect = 0
            time.sleep(1); continue
        try:
            if time.time() - last_connect > 60 or not state["online"]:
                connect(); last_connect = time.time()
            code, raw = _req("/api/v1/status?token=%s&%d" % (_load_token(), int(time.time() * 1000)))
            state["online"] = True; state["error"] = None
            if code == 204 or not raw.strip():
                state["authorized"] = False
            else:
                state["authorized"] = True; state["last"] = json.loads(raw); state["fails401"] = 0
        except urllib.error.HTTPError as e:
            state["online"] = True; state["error"] = "HTTP %s" % e.code
            if e.code == 401:  # session dropped: re-/connect with the SAME token first (no touchscreen prompt);
                state["authorized"] = False  # only discard it if the printer keeps refusing it after re-connects
                fails = state.get("fails401", 0) + 1; state["fails401"] = fails
                if fails >= 5:
                    try: os.remove(TOKEN_FILE)
                    except OSError: pass
                    state["fails401"] = 0
                last_connect = 0
        except Exception as e:
            state["online"] = False; state["error"] = type(e).__name__
        state["ts"] = time.time()
        time.sleep(2)


def camera_devices():
    out = []
    for d in sorted(glob.glob("/sys/class/video4linux/video*")):
        try: name = open(d + "/name").read().strip()
        except OSError: continue
        if name.startswith(("pispbe", "rpi-hevc", "bcm2835-codec", "bcm2835-isp", "rp1-cfe")):
            continue
        out.append({"dev": "/dev/" + os.path.basename(d), "name": name})
    return out


@app.get("/")
def index():
    return send_from_directory(BASE + "/static", "index.html")


@app.get("/api/status")
def api_status():
    s = state["last"] or {}
    ht = s.get("headType", state["info"].get("headType"))
    kind, tool = HEADS.get(ht, ("Unknown", ""))
    return jsonify(paused=state["paused"], online=state["online"], authorized=state["authorized"], error=state["error"],
                   age=round(time.time() - state["ts"], 1) if state["ts"] else None,
                   series=state["info"].get("series"), headKind=kind, toolHead=tool,
                   hasEnclosure=state["info"].get("hasEnclosure"), status=s)


def _cmd(path, extra=None, timeout=30):
    tok = _load_token()
    if not tok: return jsonify(ok=False, error="no token"), 503
    try:
        code, raw = _req(path, dict(token=tok, **(extra or {})), timeout=timeout)
        return jsonify(ok=200 <= code < 300, code=code, text=raw[:2000])
    except urllib.error.HTTPError as e:
        return jsonify(ok=False, code=e.code, error=e.read().decode(errors="replace")[:500]), 502
    except Exception as e:
        return jsonify(ok=False, error=str(e)), 502


@app.post("/api/disconnect")
def api_disconnect():
    state["paused"] = True
    with open(PAUSE_FILE, "w") as f: json.dump({"since": time.time()}, f)
    tok = _load_token(); res = None
    if tok:  # tell the printer we're leaving; token is kept on disk for reuse
        try: res = _req("/api/v1/disconnect", {"token": tok})[0]
        except urllib.error.HTTPError as e: res = e.code
        except Exception as e: res = str(e)
    return jsonify(ok=True, paused=True, printer=res)


@app.post("/api/connect")
def api_connect():
    try: os.remove(PAUSE_FILE)
    except OSError: pass
    state["paused"] = False
    return jsonify(ok=True, paused=False, reusingToken=bool(_load_token()))


@app.post("/api/<action>")
def api_action(action):
    if action in ("pause", "resume", "stop", "start"):
        return _cmd("/api/v1/%s_print" % action)
    if action == "gcode":
        code = (request.get_json(silent=True) or {}).get("code", "").strip()
        if not code: return jsonify(ok=False, error="empty"), 400
        # Snapmaker's execute_code only runs the first line, so send lines one at a time
        lines = [l.split(";")[0].strip() for l in code.splitlines()]
        lines = [l for l in lines if l]
        tok = _load_token()
        if not tok: return jsonify(ok=False, error="no token"), 503
        out = []
        try:
            for l in lines:
                c, raw = _req("/api/v1/execute_code", {"token": tok, "code": l}, timeout=120)
                out.append("> %s\n%s" % (l, raw.strip()))
                if not (200 <= c < 300):
                    return jsonify(ok=False, code=c, text="\n".join(out)[:4000]), 502
            return jsonify(ok=True, code=200, text="\n".join(out)[:4000])
        except urllib.error.HTTPError as e:
            return jsonify(ok=False, code=e.code, error=e.read().decode(errors="replace")[:500], text="\n".join(out)), 502
        except Exception as e:
            return jsonify(ok=False, error=str(e), text="\n".join(out)), 502
    return jsonify(ok=False, error="unknown action"), 404


@app.post("/api/upload")
def api_upload():
    f = request.files.get("file")
    if f and os.path.splitext(f.filename or "")[1].lower() not in (".gcode", ".nc", ".cnc"):
        return jsonify(ok=False, error="Only sliced G-code/toolpath files can be sent to the printer. Stage STL models separately."), 400
    tok = _load_token()
    if not f or not tok: return jsonify(ok=False, error="file/token missing"), 400
    kind = state["last"] and HEADS.get(state["last"].get("headType"), ("3D Printer",))[0] or "3D Printer"
    ftype = {"3D Printer": "3DP", "Laser": "Laser", "CNC": "CNC"}.get(kind, "3DP")
    b = uuid.uuid4().hex; data = f.read(); parts = []
    for k, v in (("token", tok), ("type", ftype)):
        parts.append(('--%s\r\nContent-Disposition: form-data; name="%s"\r\n\r\n%s\r\n' % (b, k, v)).encode())
    parts.append(('--%s\r\nContent-Disposition: form-data; name="file"; filename="%s"\r\nContent-Type: application/octet-stream\r\n\r\n' % (b, os.path.basename(f.filename))).encode() + data + b"\r\n")
    parts.append(("--%s--\r\n" % b).encode())
    try:
        r = urllib.request.urlopen(urllib.request.Request(PRINTER + "/api/v1/prepare_print", data=b"".join(parts),
            headers={"Content-Type": "multipart/form-data; boundary=" + b}), timeout=600)
        ok = 200 <= r.status < 300; txt = r.read().decode(errors="replace")[:500]
    except Exception as e:
        return jsonify(ok=False, error=str(e)), 502
    if ok and request.form.get("start") == "1":
        return _cmd("/api/v1/start_print", timeout=120)
    return jsonify(ok=ok, text=txt)


@app.get("/api/camera")
def api_camera():
    devs = camera_devices()
    return jsonify(devices=devs, url=CAM_URL if devs else None)


@app.get("/camera/stream")
def cam_stream():
    from flask import Response
    try:
        up = urllib.request.urlopen("http://127.0.0.1:8741/stream", timeout=5)
    except Exception:
        return "camera not running", 503
    def gen():
        while True:
            c = up.read(16384)
            if not c: break
            yield c
    return Response(gen(), content_type=up.headers.get("Content-Type"))


if __name__ == "__main__":
    threading.Thread(target=poll_loop, daemon=True).start()
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 8740)), threaded=True)
