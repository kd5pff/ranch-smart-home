#!/usr/bin/env python3
"""Adafruit IO MQTT arrival subscriber for the ranch gate.

Draft only. Do not install or start this until the owner reviews it.
Subscribes to {AIO_USERNAME}/feeds/{AIO_ARRIVAL_FEED}/json on io.adafruit.com:8883 (TLS).
Does not publish to the /get topic (that would replay the last value).
On a fresh, authorized message, GET /api/status then POST /api/open — never /api/trigger.
Publishes a no-secret summary to the gate-status feed and optionally fires an outbound
IFTTT event for a confirmation notification.

Never print or log AIO_KEY, ARRIVAL_SECRET, or IFTTT_KEY.
"""
from __future__ import annotations

import json
import logging
import os
import ssl
import sys
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from arrival_logic import (
    Guard,
    interpret_gate_status,
    parse_aio_payload,
)

try:
    import paho.mqtt.client as mqtt
except ImportError as e:  # pragma: no cover
    raise SystemExit("paho-mqtt is required: pip install paho-mqtt") from e

CT = ZoneInfo("America/Chicago")
log = logging.getLogger("aio-arrival")

AIO_HOST = os.environ.get("AIO_HOST", "io.adafruit.com")
AIO_PORT = int(os.environ.get("AIO_PORT", "8883"))
AIO_USERNAME = os.environ.get("AIO_USERNAME", "")
AIO_KEY = os.environ.get("AIO_KEY", "")
AIO_ARRIVAL_FEED = os.environ.get("AIO_ARRIVAL_FEED", "gate-arrival")
AIO_STATUS_FEED = os.environ.get("AIO_STATUS_FEED", "gate-status")
AIO_CLIENT_ID = os.environ.get("AIO_CLIENT_ID", "")
ARRIVAL_SECRET = os.environ.get("ARRIVAL_SECRET", "")
REQUIRE_SECRET = os.environ.get("REQUIRE_SECRET", "1") != "0"
ALLOW_TRIGGER_FALLBACK = os.environ.get("ALLOW_TRIGGER_FALLBACK", "0") == "1"
GATE_OPEN_URL = os.environ.get("GATE_OPEN_URL", "http://GATE_CONTROLLER_IP/api/open")
GATE_STATUS_URL = os.environ.get("GATE_STATUS_URL", "http://GATE_CONTROLLER_IP/api/status")
HTTP_TIMEOUT_S = float(os.environ.get("GATE_HTTP_TIMEOUT_S", "5"))
SUCCESS_COOLDOWN_S = float(os.environ.get("ARRIVAL_SUCCESS_COOLDOWN_S", "120"))
MAX_AGE_S = float(os.environ.get("ARRIVAL_MAX_AGE_S", "60"))
REQS_PER_MIN = int(os.environ.get("ARRIVAL_REQS_PER_MIN", "10"))
IFTTT_KEY = os.environ.get("IFTTT_KEY", "")
IFTTT_EVENT = os.environ.get("IFTTT_EVENT", "gate_arrival")
IFTTT_MODE = os.environ.get("IFTTT_MODE", "value")  # value = value1-3, json = /json/
LOG_PATH = os.environ.get("ARRIVAL_LOG", "")

guard = Guard(
    success_cooldown_s=SUCCESS_COOLDOWN_S,
    reqs_per_min=REQS_PER_MIN,
    max_age_s=MAX_AGE_S,
)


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


def arrival_topic(username: str, feed: str) -> str:
    return f"{username}/feeds/{feed}/json"


def status_topic(username: str, feed: str) -> str:
    return f"{username}/feeds/{feed}"


def errors_topic(username: str) -> str:
    return f"{username}/errors"


def throttle_topic(username: str) -> str:
    return f"{username}/throttle"


def now_ct_label(ts: float | None = None) -> str:
    dt = datetime.fromtimestamp(ts if ts is not None else time.time(), CT)
    return dt.strftime("%-I:%M %p CT").lstrip("0") if os.name != "nt" else dt.strftime("%I:%M %p CT").lstrip("0")


# ---- HTTP (injectable for tests) ----
def http_json(method: str, url: str, timeout: float = HTTP_TIMEOUT_S):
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


def _http_error(exc: urllib.error.HTTPError):
    try:
        data = json.loads(exc.read().decode() or "{}")
    except Exception:
        data = {"error": f"http_{exc.code}"}
    return exc.code, data


def read_gate_status(http=http_json) -> tuple[int | None, dict | None]:
    try:
        return http("GET", GATE_STATUS_URL)
    except urllib.error.HTTPError as e:
        return _http_error(e)
    except Exception as e:
        log.warning("status fetch failed: %s", type(e).__name__)
        return None, None


def post_open(http=http_json) -> tuple[int, dict]:
    try:
        return http("POST", GATE_OPEN_URL)
    except urllib.error.HTTPError as e:
        return _http_error(e)
    except Exception as e:
        return 502, {"ok": False, "error": "gate_unreachable", "detail": type(e).__name__}


def fire_ifttt(event: dict, opener=None) -> bool:
    if not IFTTT_KEY or not IFTTT_EVENT:
        return False
    title = "Gate arrival"
    reason = event.get("reason") or ""
    state = event.get("gate_state") or ""
    if event.get("opened"):
        body = f"Opened ({event.get('who', 'unknown')})"
    elif reason == "already_open_or_moving":
        body = f"Already open or moving ({state})"
    else:
        body = f"Not opened: {reason}"
    when = now_ct_label()
    if IFTTT_MODE == "json":
        url = f"https://maker.ifttt.com/trigger/{IFTTT_EVENT}/json/with/key/{IFTTT_KEY}"
        data = json.dumps({"msg": f"{title} · {body}"}).encode()
    else:
        url = f"https://maker.ifttt.com/trigger/{IFTTT_EVENT}/with/key/{IFTTT_KEY}"
        data = json.dumps({"value1": title, "value2": body, "value3": when}).encode()
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    try:
        urlopen = opener or urllib.request.urlopen
        resp = urlopen(req, timeout=15)
        if hasattr(resp, "__enter__"):
            with resp as r:
                log.info("IFTTT notify %s", getattr(r, "status", "?"))
        else:
            log.info("IFTTT notify %s", getattr(resp, "status", "?"))
        return True
    except Exception:
        log.exception("IFTTT notify failed")
        return False


def act_on_decision(dec, http=http_json) -> dict:
    event = {
        "ok": False,
        "opened": False,
        "reason": dec.reason,
        "gate_state": None,
        "who": dec.who,
        "age_s": None if dec.age_s is None else round(dec.age_s, 1),
    }
    if not dec.ok_to_open:
        return event

    code, status = read_gate_status(http=http)
    state, skip = interpret_gate_status(status, code)
    event["gate_state"] = state
    if skip:
        event["reason"] = skip
        event["ok"] = skip == "already_open_or_moving"
        return event

    status_code, data = post_open(http=http)
    if status_code == 404:
        event["reason"] = "firmware_too_old"
        log.error("POST /api/open returned 404; not falling back to /api/trigger")
        return event
    event["gate_http"] = status_code
    event["gate_state"] = data.get("gate_state", state)
    event["ok"] = status_code == 200 and bool(data.get("ok", True))
    if "opened" in data:
        event["opened"] = bool(data.get("opened"))
        if data.get("reason"):
            event["reason"] = data["reason"]
        elif event["opened"]:
            event["reason"] = "opened"
    elif event["ok"]:
        event["opened"] = True
        event["reason"] = "opened"
    else:
        event["reason"] = data.get("error") or data.get("reason") or f"gate_http_{status_code}"
    return event


def public_status(event: dict) -> dict:
    """Payload written to the gate-status feed: no secrets."""
    keys = ("ok", "opened", "reason", "gate_state", "who", "age_s")
    return {k: event.get(k) for k in keys}


# ---- MQTT ----
_mqtt_client = None


def handle_message(payload: bytes | str | dict, retain: bool = False, now: float | None = None,
                   http=http_json, publisher=None, ifttt_opener=None) -> dict | None:
    now = time.time() if now is None else now
    parsed = parse_aio_payload(payload, retain=retain)
    dec = guard.decide_message(parsed, ARRIVAL_SECRET, now, require_secret=REQUIRE_SECRET)
    log.info(
        "arrival who=%s reason=%s age_s=%s open=%s",
        dec.who, dec.reason, None if dec.age_s is None else round(dec.age_s, 1), dec.ok_to_open,
    )
    if not dec.ok_to_open and not dec.notify:
        return None
    event = act_on_decision(dec, http=http)
    if event.get("opened") or event.get("reason") == "already_open_or_moving":
        guard.note_success(now)
    if publisher is not None:
        try:
            publisher(public_status(event))
        except Exception:
            log.exception("status publish failed")
    elif _mqtt_client is not None and AIO_USERNAME:
        try:
            _mqtt_client.publish(
                status_topic(AIO_USERNAME, AIO_STATUS_FEED),
                json.dumps(public_status(event)),
                qos=1,
                retain=False,
            )
        except Exception:
            log.exception("status publish failed")
    if dec.notify:
        fire_ifttt(event, opener=ifttt_opener)
    return event


def _make_client():
    cid = AIO_CLIENT_ID or f"ranch-bridge-aio-arrival-{uuid.uuid4().hex[:8]}"
    if hasattr(mqtt, "CallbackAPIVersion"):
        client = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id=cid,
            protocol=mqtt.MQTTv311,
        )
    else:
        client = mqtt.Client(client_id=cid, protocol=mqtt.MQTTv311)
    client.username_pw_set(AIO_USERNAME, AIO_KEY)
    ctx = ssl.create_default_context()
    client.tls_set_context(ctx)
    client.tls_insecure_set(False)

    def on_connect(client, _userdata, _flags, reason_code, _properties=None):
        # paho v1: rc is int; v2: reason_code object or int depending on version.
        rc = reason_code
        if hasattr(reason_code, "value"):
            rc = reason_code.value
        # VERSION2 with MQTTv311 may still pass (client, userdata, flags, reason_code, properties)
        # or the v1 signature if we got a mismatch — also accept 4-arg via wrapper below.
        if rc != 0:
            log.error("MQTT connect failed rc=%s", rc)
            return
        topic = arrival_topic(AIO_USERNAME, AIO_ARRIVAL_FEED)
        client.subscribe(topic, qos=1)
        client.subscribe(errors_topic(AIO_USERNAME), qos=0)
        client.subscribe(throttle_topic(AIO_USERNAME), qos=0)
        log.info("subscribed to %s (TLS %s:%s); not requesting /get", topic, AIO_HOST, AIO_PORT)

    def on_connect_v2(client, userdata, flags, reason_code, properties):
        on_connect(client, userdata, flags, reason_code, properties)

    def on_message(client, _userdata, msg, _properties=None):
        topic = msg.topic or ""
        if topic.endswith("/errors") or topic.endswith("/throttle"):
            log.warning("aio %s: %s", topic.split("/")[-1], (msg.payload or b"")[:200])
            return
        if not topic.endswith(f"/feeds/{AIO_ARRIVAL_FEED}/json") and not topic.endswith(f"/f/{AIO_ARRIVAL_FEED}/json"):
            return
        handle_message(msg.payload, retain=bool(getattr(msg, "retain", False)))

    client.on_connect = on_connect_v2
    client.on_message = on_message
    client.reconnect_delay_set(min_delay=5, max_delay=120)
    return client


def validate_config() -> int:
    if ALLOW_TRIGGER_FALLBACK:
        log.error("ALLOW_TRIGGER_FALLBACK is set; refusing to start (/api/trigger pulses OPEN with no closed check)")
        return 2
    if AIO_PORT != 8883:
        log.error("refusing non-TLS port %s; set AIO_PORT=8883", AIO_PORT)
        return 2
    if not AIO_USERNAME or not AIO_KEY:
        log.error("AIO_USERNAME and AIO_KEY are required")
        return 2
    if REQUIRE_SECRET and (not ARRIVAL_SECRET or len(ARRIVAL_SECRET) < 16):
        log.error("ARRIVAL_SECRET missing or shorter than 16 characters")
        return 2
    return 0


def main() -> int:
    _setup_logging()
    rc = validate_config()
    if rc:
        return rc
    global _mqtt_client
    _mqtt_client = _make_client()
    log.info("connecting to %s:%s as %s", AIO_HOST, AIO_PORT, AIO_USERNAME)
    _mqtt_client.connect(AIO_HOST, AIO_PORT, keepalive=60)
    _mqtt_client.loop_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
