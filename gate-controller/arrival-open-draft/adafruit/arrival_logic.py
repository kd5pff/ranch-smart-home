"""Pure arrival-message logic (no MQTT or HTTP). Safe to unit-test on a PC.

Draft only. Never log secrets. Adafruit IO does not support MQTT retain;
clients that publish to the /get topic will still be replayed the last value,
so every message must have a fresh timestamp (default: under 60 s old).
"""
from __future__ import annotations

import hmac
import json
import re
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


ISO_CANDIDATES = (
    "%Y-%m-%dT%H:%M:%S.%fZ",
    "%Y-%m-%dT%H:%M:%SZ",
    "%Y-%m-%dT%H:%M:%S.%f%z",
    "%Y-%m-%dT%H:%M:%S%z",
    "%Y-%m-%d %H:%M:%S %Z",
    "%Y-%m-%d %H:%M:%S UTC",
)


def parse_timestamp(value: Any, now: float) -> float | None:
    """Return a UNIX epoch seconds, or None if unparseable."""
    if value is None or value is False:
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        ts = float(value)
        if ts > 1e12:  # milliseconds
            ts = ts / 1000.0
        return ts
    if not isinstance(value, str):
        return None
    s = value.strip()
    if not s:
        return None
    if re.fullmatch(r"\d+(\.\d+)?", s):
        return parse_timestamp(float(s), now)
    if s.endswith(" UTC") and "T" not in s:
        s = s[:-4].strip() + "+00:00"
    try:
        if s.endswith("Z"):
            s_iso = s[:-1] + "+00:00"
        else:
            s_iso = s
        # fromisoformat handles "2018-07-26T18:38:00.560+00:00"
        dt = datetime.fromisoformat(s_iso)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except ValueError:
        pass
    for fmt in ISO_CANDIDATES:
        try:
            dt = datetime.strptime(value.strip(), fmt)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.timestamp()
        except ValueError:
            continue
    return None


def _maybe_json(raw: Any) -> Any:
    if not isinstance(raw, str):
        return raw
    s = raw.strip()
    if not s or s[0] not in "{[\"":
        return raw
    try:
        return json.loads(s)
    except json.JSONDecodeError:
        return raw


def parse_aio_payload(payload: bytes | str | dict, retain: bool = False) -> dict:
    """Normalize an Adafruit IO MQTT payload into a flat dict.

    Expected /json topic shape (after 2018 feed-sharing change):
      {"key":"gate-arrival","last_value":"...","updated_at":"...",
       "data":{"created_at":"2026-11-25T19:00:00.560Z","value":"..."}}
    Plain-topic payloads may be a raw string or a JSON object.
    """
    if isinstance(payload, bytes):
        text = payload.decode("utf-8", errors="replace").strip()
    elif isinstance(payload, str):
        text = payload.strip()
    else:
        text = ""
        obj = payload
    if not isinstance(payload, dict):
        obj = _maybe_json(text)
        # Double-encoded JSON string (Adafruit IO documented pattern).
        if isinstance(obj, str):
            obj = _maybe_json(obj)

    value: Any = obj
    created = None
    updated = None
    key = ""
    if isinstance(obj, dict):
        key = str(obj.get("key") or "")
        data = obj.get("data") if isinstance(obj.get("data"), dict) else None
        if data is not None and ("value" in data or "created_at" in data):
            value = data.get("value", obj.get("last_value"))
            created = data.get("created_at") or data.get("created_epoch")
            updated = obj.get("updated_at")
        elif "value" in obj and not any(k in obj for k in ("secret", "who", "phone")):
            # IO-formatted wrapper {"value": "...", "lat": ...} or HTTP record.
            value = obj.get("value")
            created = obj.get("created_at") or obj.get("created_epoch")
            updated = obj.get("updated_at")
        else:
            value = obj
            created = obj.get("created_at") or obj.get("ts") or obj.get("time")
            updated = obj.get("updated_at")

    value = _maybe_json(value)
    if isinstance(value, str):
        value = _maybe_json(value)

    fields: dict[str, Any] = {}
    if isinstance(value, dict):
        fields = dict(value)
        if created is None:
            created = fields.get("created_at") or fields.get("ts") or fields.get("time")
    else:
        fields = {"raw": value}

    return {
        "retain": bool(retain),
        "key": key,
        "created_at": created,
        "updated_at": updated,
        "fields": fields,
        "raw_value": value,
    }


def extract_secret(fields: dict) -> str | None:
    for k in ("secret", "token", "key"):
        # "key" on the AIO envelope is the feed key; only honor payload fields.
        v = fields.get(k)
        if isinstance(v, str) and v.strip():
            if k == "key" and fields.get("secret"):
                continue
            return v.strip()
    raw = fields.get("raw")
    if isinstance(raw, str) and raw.strip():
        return raw.strip()
    return None


def extract_who(fields: dict) -> str:
    for k in ("who", "phone", "source", "id"):
        v = fields.get(k)
        if isinstance(v, str) and v.strip() and k != "id" or (
            k == "id" and isinstance(v, str) and not v.isupper()
        ):
            # AIO data.id is a long uppercase id; skip that.
            if k == "id" and len(v) > 20:
                continue
            return v.strip()[:40]
    return "unknown"


def secret_matches(given: str | None, expected: str) -> bool:
    if not expected or given is None:
        return False
    a = given.encode()
    b = expected.encode()
    if len(a) != len(b):
        # Compare digests of equal length so we do not raise; still reject.
        return False
    return hmac.compare_digest(a, b)


@dataclass
class Decision:
    ok_to_open: bool
    reason: str
    who: str = "unknown"
    age_s: float | None = None
    notify: bool = False  # tell the user (skip stale/rate-limit noise if False)


@dataclass
class Guard:
    """Rate limit, auth lockout, and 120 s success cooldown."""

    success_cooldown_s: float = 120.0
    reqs_per_min: int = 10
    bad_auth_max: int = 5
    bad_auth_window_s: float = 300.0
    bad_auth_lock_s: float = 600.0
    max_age_s: float = 60.0
    _req_times: deque[float] = field(default_factory=deque)
    _bad_auth: deque[float] = field(default_factory=deque)
    _lock_until: float = 0.0
    _last_success: float = 0.0

    def decide_message(
        self,
        parsed: dict,
        expected_secret: str,
        now: float,
        require_secret: bool = True,
    ) -> Decision:
        who = extract_who(parsed.get("fields") or {})
        if parsed.get("retain"):
            return Decision(False, "stale_retained", who, notify=False)

        ts = parse_timestamp(parsed.get("created_at"), now)
        if ts is None:
            ts = parse_timestamp(parsed.get("updated_at"), now)
        if ts is None:
            ts = parse_timestamp((parsed.get("fields") or {}).get("ts"), now)
        if ts is None:
            return Decision(False, "missing_timestamp", who, notify=False)
        age = now - ts
        if age > self.max_age_s or age < -30:
            # Negative age beyond clock skew is also rejected.
            return Decision(False, "stale_timestamp", who, age_s=age, notify=False)

        if require_secret:
            given = extract_secret(parsed.get("fields") or {})
            if not secret_matches(given, expected_secret):
                self.note_bad_auth(now)
                return Decision(False, "unauthorized", who, age_s=age, notify=True)

        if now < self._lock_until:
            return Decision(False, "auth_lockout", who, age_s=age, notify=True)

        while self._req_times and now - self._req_times[0] > 60:
            self._req_times.popleft()
        if len(self._req_times) >= self.reqs_per_min:
            return Decision(False, "rate_limited", who, age_s=age, notify=True)
        self._req_times.append(now)

        if self._last_success and now - self._last_success < self.success_cooldown_s:
            return Decision(False, "arrival_cooldown", who, age_s=age, notify=True)

        return Decision(True, "ok", who, age_s=age, notify=True)

    def note_bad_auth(self, now: float) -> None:
        while self._bad_auth and now - self._bad_auth[0] > self.bad_auth_window_s:
            self._bad_auth.popleft()
        self._bad_auth.append(now)
        if len(self._bad_auth) >= self.bad_auth_max:
            self._lock_until = now + self.bad_auth_lock_s
            self._bad_auth.clear()

    def note_success(self, now: float) -> None:
        self._last_success = now


def interpret_gate_status(status: dict | None, http_code: int | None) -> tuple[str, str]:
    """Return (gate_state, reason_if_must_skip). Empty reason means we may POST /api/open."""
    if http_code and http_code >= 400:
        return "unknown", "status_http_error"
    if not status:
        return "unknown", "status_unavailable"
    state = status.get("gate_state")
    if state is None:
        return "unknown", "firmware_too_old"  # gate-1.0.2 always sends gate_state
    if state != "closed":
        return str(state), "already_open_or_moving"
    return "closed", ""
