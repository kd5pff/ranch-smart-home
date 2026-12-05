#!/usr/bin/env python3
"""LAN-side arrival webhook for the ranch gate.

Bind localhost only and sit behind a Cloudflare named tunnel.
Auth is a Bearer secret. This service may call POST /api/open on the
gate controller; it must not call POST /api/trigger unless
ALLOW_TRIGGER_FALLBACK is explicitly set (default off: /api/trigger pulses OPEN
with no closed check; the published wiring is COM–NO across OPN, not SBC).

Draft only. Do not install or start this until the owner reviews it.
Never print or log the secret.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import sys
import threading
import time
import urllib.error
import urllib.request
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

# ---- config from environment (see secrets.example.env) ----
LISTEN_HOST = os.environ.get("ARRIVAL_LISTEN_HOST", "127.0.0.1")
LISTEN_PORT = int(os.environ.get("ARRIVAL_LISTEN_PORT", "8780"))
GATE_OPEN_URL = os.environ.get("GATE_OPEN_URL", "http://GATE_CONTROLLER_IP/api/open")
GATE_STATUS_URL = os.environ.get("GATE_STATUS_URL", "http://GATE_CONTROLLER_IP/api/status")
ALLOW_TRIGGER_FALLBACK = os.environ.get("ALLOW_TRIGGER_FALLBACK", "0") == "1"
GATE_TRIGGER_URL = os.environ.get("GATE_TRIGGER_URL", "http://GATE_CONTROLLER_IP/api/trigger")
SECRET = os.environ.get("ARRIVAL_SECRET", "")
REQS_PER_MIN = int(os.environ.get("ARRIVAL_REQS_PER_MIN", "10"))
SUCCESS_COOLDOWN_S = int(os.environ.get("ARRIVAL_SUCCESS_COOLDOWN_S", "120"))
BAD_AUTH_MAX = int(os.environ.get("ARRIVAL_BAD_AUTH_MAX", "5"))
BAD_AUTH_WINDOW_S = int(os.environ.get("ARRIVAL_BAD_AUTH_WINDOW_S", "300"))
BAD_AUTH_LOCK_S = int(os.environ.get("ARRIVAL_BAD_AUTH_LOCK_S", "600"))
HTTP_TIMEOUT_S = float(os.environ.get("GATE_HTTP_TIMEOUT_S", "5"))
MQTT_HOST = os.environ.get("MQTT_HOST", "")
MQTT_TOPIC = os.environ.get("MQTT_TOPIC", "ranch/gate/arrival")
LOG_PATH = os.environ.get("ARRIVAL_LOG", "")

log = logging.getLogger("arrival")
_lock = threading.Lock()
_req_times: deque[float] = deque()
_bad_auth: deque[float] = deque()
_lock_until = 0.0
_last_success = 0.0


def _setup_logging() -> None:
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stdout)]
    if LOG_PATH:
        Path(LOG_PATH).parent.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.FileHandler(LOG_PATH))
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        handlers=handlers,
    )


def _secret_ok() -> bool:
    # 32 bytes hex-encoded is 64 chars; also accept any >= 32 char secret.
    return isinstance(SECRET, str) and len(SECRET) >= 32


def _bearer(header: str | None) -> str | None:
    if not header:
        return None
    parts = header.strip().split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        return None
    return parts[1].strip()


def _auth_ok(given: str | None) -> bool:
    if not given or not _secret_ok():
        return False
    a = given.encode()
    b = SECRET.encode()
    # Length is not secret-critical (it is fixed). Pad compare via hmac.
    return hmac.compare_digest(
        hashlib.sha256(a).digest(),
        hashlib.sha256(b).digest(),
    ) and hmac.compare_digest(a, b) if len(a) == len(b) else False


def _client_ip(handler: BaseHTTPRequestHandler) -> str:
    # Trust forwarded headers only from the local cloudflared hop.
    peer = handler.client_address[0]
    if peer not in ("127.0.0.1", "::1"):
        return peer
    cf = handler.headers.get("CF-Connecting-IP")
    if cf:
        return cf.strip()
    xff = handler.headers.get("X-Forwarded-For")
    if xff:
        return xff.split(",")[0].strip()
    return peer


def _rate_gate(now: float) -> str | None:
    """Return a reject reason or None if the request may proceed."""
    global _lock_until
    with _lock:
        if now < _lock_until:
            return "auth_lockout"
        while _req_times and now - _req_times[0] > 60:
            _req_times.popleft()
        if len(_req_times) >= REQS_PER_MIN:
            return "rate_limited"
        _req_times.append(now)
        if _last_success and now - _last_success < SUCCESS_COOLDOWN_S:
            return "arrival_cooldown"
    return None


def _note_bad_auth(now: float) -> None:
    global _lock_until
    with _lock:
        while _bad_auth and now - _bad_auth[0] > BAD_AUTH_WINDOW_S:
            _bad_auth.popleft()
        _bad_auth.append(now)
        if len(_bad_auth) >= BAD_AUTH_MAX:
            _lock_until = now + BAD_AUTH_LOCK_S
            _bad_auth.clear()
            log.warning("auth lockout for %ss", BAD_AUTH_LOCK_S)


def _note_success(now: float) -> None:
    global _last_success
    with _lock:
        _last_success = now


def _http_json(method: str, url: str, timeout: float = HTTP_TIMEOUT_S):
    req = urllib.request.Request(url, method=method, headers={"Accept": "application/json"})
    if method == "POST":
        req.data = b"{}"
        req.add_header("Content-Type", "application/json")
        req.add_header("Content-Length", str(len(req.data)))
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = resp.read()
        try:
            data = json.loads(body.decode() or "{}")
        except json.JSONDecodeError:
            data = {"raw": body.decode(errors="replace")[:200]}
        return resp.status, data


def _mqtt(payload: dict) -> None:
    if not MQTT_HOST:
        return
    try:
        import paho.mqtt.publish as publish

        publish.single(
            MQTT_TOPIC,
            json.dumps(payload),
            hostname=MQTT_HOST,
            retain=False,
        )
    except Exception:
        log.exception("mqtt publish failed")


def _forward_open() -> tuple[int, dict]:
    try:
        status, data = _http_json("POST", GATE_OPEN_URL)
        return status, data
    except urllib.error.HTTPError as e:
        try:
            data = json.loads(e.read().decode() or "{}")
        except Exception:
            data = {"error": str(e)}
        if e.code == 404 and ALLOW_TRIGGER_FALLBACK:
            log.error("refusing implicit trigger fallback after 404; "
                      "ALLOW_TRIGGER_FALLBACK is set but /api/open is required for safety")
        return e.code, data
    except Exception as e:
        return 502, {"ok": False, "error": "gate_unreachable", "detail": type(e).__name__}


class Handler(BaseHTTPRequestHandler):
    server_version = "arrival-webhook"
    sys_version = ""

    def log_message(self, fmt: str, *args) -> None:
        # Use our logger; do not write Authorization or URLs with secrets.
        log.info("http %s %s", self.command, self.path.split("?", 1)[0])

    def _send(self, code: int, obj: dict) -> None:
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_POST(self) -> None:
        path = self.path.split("?", 1)[0]
        if path != "/arrival":
            self._send(404, {"ok": False, "error": "not_found"})
            return
        now = time.time()
        ip = _client_ip(self)
        token = _bearer(self.headers.get("Authorization"))
        # Drain body (unused for auth) so the client is not left hanging.
        length = int(self.headers.get("Content-Length") or "0")
        if length > 4096:
            self._send(413, {"ok": False, "error": "body_too_large"})
            return
        if length:
            self.rfile.read(length)

        if not _auth_ok(token):
            _note_bad_auth(now)
            log.warning("reject unauthorized from %s", ip)
            self._send(401, {"ok": False, "error": "unauthorized"})
            return

        reason = _rate_gate(now)
        if reason:
            log.info("reject %s from %s", reason, ip)
            code = 503 if reason == "auth_lockout" else 429
            self._send(code, {"ok": False, "error": reason})
            return

        status, data = _forward_open()
        opened = bool(data.get("ok") and data.get("opened", data.get("ok")))
        # Firmware returns opened:false when the gate is already open; that is success.
        already = data.get("reason") == "already_open_or_moving" or data.get("opened") is False
        if status == 200:
            _note_success(now)
        event = {
            "ok": status == 200,
            "opened": bool(data.get("opened")) if "opened" in data else opened and not already,
            "gate_http": status,
            "gate_state": data.get("gate_state"),
            "reason": data.get("reason") or data.get("error"),
            "ip": ip,
        }
        log.info(
            "arrival from %s gate_http=%s opened=%s state=%s reason=%s",
            ip, status, event["opened"], event["gate_state"], event["reason"],
        )
        _mqtt(event)
        self._send(200 if status == 200 else 502, event)

    def do_GET(self) -> None:
        if self.path.split("?", 1)[0] == "/healthz":
            # Liveness only. Does not move the gate or reveal config.
            self._send(200, {"ok": True})
            return
        self.send_response(405)
        self.send_header("Allow", "POST")
        self.end_headers()

    do_HEAD = do_GET
    def do_PUT(self): self._send(405, {"ok": False, "error": "POST only"})
    do_DELETE = do_PATCH = do_OPTIONS = do_PUT


def main() -> int:
    _setup_logging()
    if LISTEN_HOST not in ("127.0.0.1", "localhost", "::1"):
        log.error("refusing to bind %s (localhost only)", LISTEN_HOST)
        return 2
    if not _secret_ok():
        log.error("ARRIVAL_SECRET missing or shorter than 32 characters")
        return 2
    if ALLOW_TRIGGER_FALLBACK:
        log.error("ALLOW_TRIGGER_FALLBACK is set; this draft will not start "
                  "because /api/trigger pulses OPEN with no closed check")
        return 2
    log.info("listening on %s:%s -> %s", LISTEN_HOST, LISTEN_PORT, GATE_OPEN_URL)
    ThreadingHTTPServer((LISTEN_HOST, LISTEN_PORT), Handler).serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
