#!/usr/bin/env python3
"""Local syntax/logic tests with mocked MQTT payloads and HTTP. No network."""
from __future__ import annotations

import importlib.util
import json
import sys
import time
import unittest
from pathlib import Path
from urllib.error import HTTPError
from io import BytesIO

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import arrival_logic as L
import aio_arrival as S


SECRET = "a" * 32
NOW = 1732561200.0  # 2024-11-25 19:00:00 UTC (fixed)


def aio_json(value, created_at="2024-11-25T19:00:00.000Z", feed="gate-arrival"):
    if isinstance(value, dict):
        value = json.dumps(value)
    return json.dumps({
        "last_value": value,
        "updated_at": "2024-11-25 19:00:00 UTC",
        "key": feed,
        "data": {
            "created_at": created_at,
            "value": value,
            "id": "0DY1QDB7K3VN8YDCYCAD538Z5Q",
        },
    }).encode()


class ParseTests(unittest.TestCase):
    def test_aio_json_envelope(self):
        p = L.parse_aio_payload(aio_json({"secret": SECRET, "who": "owner"}))
        self.assertEqual(p["fields"]["who"], "owner")
        self.assertEqual(p["fields"]["secret"], SECRET)
        self.assertTrue(str(p["created_at"]).startswith("2024-11-25"))

    def test_double_encoded_value(self):
        inner = json.dumps({"secret": SECRET, "who": "owner"})
        p = L.parse_aio_payload(aio_json(json.dumps(inner)))
        self.assertEqual(p["fields"]["secret"], SECRET)

    def test_raw_json_on_plain_topic(self):
        p = L.parse_aio_payload(json.dumps({"secret": SECRET, "who": "guest", "ts": NOW}))
        self.assertEqual(p["fields"]["who"], "guest")
        self.assertEqual(L.extract_who(p["fields"]), "guest")

    def test_timestamps(self):
        self.assertEqual(L.parse_timestamp("2024-11-25T19:00:00.000Z", NOW), NOW)
        self.assertEqual(L.parse_timestamp("2024-11-25 19:00:00 UTC", NOW), NOW)
        self.assertEqual(L.parse_timestamp(NOW, NOW), NOW)
        self.assertEqual(L.parse_timestamp(NOW * 1000, NOW), NOW)
        self.assertIsNone(L.parse_timestamp("not-a-date", NOW))


class GuardTests(unittest.TestCase):
    def setUp(self):
        self.g = L.Guard(success_cooldown_s=120, reqs_per_min=3, max_age_s=60, bad_auth_max=3, bad_auth_window_s=300, bad_auth_lock_s=600)
        S.guard = self.g
        S.ARRIVAL_SECRET = SECRET
        S.REQUIRE_SECRET = True
        S.IFTTT_KEY = ""
        S.IFTTT_EVENT = "gate_arrival"

    def _dec(self, payload, retain=False, now=NOW):
        parsed = L.parse_aio_payload(payload, retain=retain)
        return self.g.decide_message(parsed, SECRET, now)

    def test_fresh_ok(self):
        d = self._dec(aio_json({"secret": SECRET, "who": "owner"}))
        self.assertTrue(d.ok_to_open)
        self.assertEqual(d.reason, "ok")
        self.assertEqual(d.who, "owner")
        self.assertEqual(d.age_s, 0)

    def test_stale_timestamp(self):
        d = self._dec(aio_json({"secret": SECRET, "who": "owner"}, created_at="2024-11-25T18:58:00Z"))
        self.assertFalse(d.ok_to_open)
        self.assertEqual(d.reason, "stale_timestamp")
        self.assertFalse(d.notify)

    def test_boundary_60s_ok(self):
        d = self._dec(aio_json({"secret": SECRET}, created_at="2024-11-25T18:59:00Z"))
        self.assertTrue(d.ok_to_open)

    def test_missing_timestamp(self):
        d = self._dec(b'{"secret":"%s","who": "owner"}' % SECRET.encode())
        self.assertEqual(d.reason, "missing_timestamp")

    def test_retain_ignored(self):
        d = self._dec(aio_json({"secret": SECRET, "who": "owner"}), retain=True)
        self.assertEqual(d.reason, "stale_retained")

    def test_bad_secret(self):
        d = self._dec(aio_json({"secret": "wrong-secret-wrong-secret-xxxx", "who": "owner"}))
        self.assertEqual(d.reason, "unauthorized")
        self.assertTrue(d.notify)

    def test_auth_lockout(self):
        for _ in range(3):
            self._dec(aio_json({"secret": "wrong-secret-wrong-secret-xxxx"}))
        d = self._dec(aio_json({"secret": SECRET, "who": "owner"}))
        self.assertEqual(d.reason, "auth_lockout")

    def test_cooldown_after_success(self):
        d1 = self._dec(aio_json({"secret": SECRET, "who": "owner"}))
        self.assertTrue(d1.ok_to_open)
        self.g.note_success(NOW)
        d2 = self._dec(aio_json({"secret": SECRET, "who": "owner"}, created_at="2024-11-25T19:00:30Z"), now=NOW + 30)
        self.assertEqual(d2.reason, "arrival_cooldown")
        d3 = self._dec(aio_json({"secret": SECRET, "who": "owner"}, created_at="2024-11-25T19:02:00Z"), now=NOW + 120)
        self.assertTrue(d3.ok_to_open)

    def test_rate_limit(self):
        for i in range(3):
            ts = NOW + i
            created = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))
            d = self._dec(aio_json({"secret": SECRET}, created_at=created), now=ts)
            self.assertTrue(d.ok_to_open, d.reason)
        d = self._dec(aio_json({"secret": SECRET}, created_at="2024-11-25T19:00:03Z"), now=NOW + 3)
        self.assertEqual(d.reason, "rate_limited")


class HttpMockTests(unittest.TestCase):
    def setUp(self):
        S.guard = L.Guard(success_cooldown_s=120, reqs_per_min=10, max_age_s=60)
        S.ARRIVAL_SECRET = SECRET
        S.REQUIRE_SECRET = True
        S.IFTTT_KEY = "TESTKEYNOTREAL"
        S.IFTTT_EVENT = "gate_arrival"
        S.IFTTT_MODE = "value"
        self.calls = []

    def _http(self, status_map):
        def http(method, url, timeout=5):
            self.calls.append((method, url))
            if url.endswith("/api/status"):
                body, code = status_map.get("status", ({"fw": "gate-1.0.2", "gate_state": "closed"}, 200))
            elif url.endswith("/api/open"):
                body, code = status_map.get("open", ({"ok": True, "opened": True, "gate_state": "closed"}, 200))
            elif url.endswith("/api/trigger"):
                raise AssertionError("must not call /api/trigger")
            else:
                raise AssertionError(f"unexpected url {url}")
            if code >= 400:
                raise HTTPError(url, code, "err", hdrs=None, fp=BytesIO(json.dumps(body).encode()))
            return code, body
        return http

    def _ifttt(self):
        seen = []
        def opener(req, timeout=15):
            url = req.full_url if hasattr(req, "full_url") else req
            self.assertNotIn("TESTKEYNOTREAL", json.dumps(self.calls))  # key not stored in http gate calls
            # The request URL contains the key by IFTTT design; the test just records that we fired.
            seen.append(req)
            class R:
                status = 200
                def read(self): return b"ok"
                def __enter__(self): return self
                def __exit__(self, *a): return False
            return R()
        return opener, seen

    def test_opens_when_closed(self):
        http = self._http({})
        opener, seen = self._ifttt()
        ev = S.handle_message(
            aio_json({"secret": SECRET, "who": "owner"}),
            now=NOW, http=http, publisher=lambda p: seen.append(("pub", p)), ifttt_opener=opener,
        )
        self.assertTrue(ev["opened"])
        self.assertEqual(ev["reason"], "opened")
        self.assertEqual([c[0] for c in self.calls], ["GET", "POST"])
        self.assertTrue(any(c[1].endswith("/api/open") for c in self.calls))
        pubs = [p for p in seen if isinstance(p, tuple) and p[0] == "pub"]
        self.assertEqual(pubs[0][1]["opened"], True)
        self.assertNotIn("secret", json.dumps(pubs[0][1]))
        self.assertTrue(any(not isinstance(x, tuple) for x in seen))  # IFTTT request

    def test_skips_when_not_closed(self):
        http = self._http({"status": ({"fw": "gate-1.0.2", "gate_state": "not_closed"}, 200)})
        ev = S.handle_message(
            aio_json({"secret": SECRET, "who": "owner"}),
            now=NOW, http=http, publisher=lambda p: None, ifttt_opener=lambda *a, **k: None,
        )
        self.assertFalse(ev["opened"])
        self.assertEqual(ev["reason"], "already_open_or_moving")
        self.assertEqual([c[0] for c in self.calls], ["GET"])  # no POST

    def test_firmware_too_old_no_trigger_fallback(self):
        # A status body with no gate_state. gate-1.0.2 always sends the field.
        http = self._http({"status": ({"fw": "no-gate-state", "ready": True}, 200)})
        ev = S.handle_message(
            aio_json({"secret": SECRET, "who": "owner"}),
            now=NOW, http=http, publisher=lambda p: None, ifttt_opener=lambda *a, **k: None,
        )
        self.assertEqual(ev["reason"], "firmware_too_old")
        self.assertEqual([c[0] for c in self.calls], ["GET"])

    def test_open_404_no_trigger_fallback(self):
        http = self._http({"open": ({"error": "not found"}, 404)})
        ev = S.handle_message(
            aio_json({"secret": SECRET, "who": "owner"}),
            now=NOW, http=http, publisher=lambda p: None, ifttt_opener=lambda *a, **k: None,
        )
        self.assertEqual(ev["reason"], "firmware_too_old")
        self.assertFalse(any(u.endswith("/api/trigger") for _, u in self.calls))

    def test_stale_does_not_hit_gate(self):
        ev = S.handle_message(
            aio_json({"secret": SECRET, "who": "owner"}, created_at="2024-11-25T18:00:00Z"),
            now=NOW, http=self._http({}), publisher=lambda p: self.fail("no publish"),
            ifttt_opener=lambda *a, **k: self.fail("no ifttt"),
        )
        self.assertIsNone(ev)
        self.assertEqual(self.calls, [])

    def test_validate_config(self):
        S.ALLOW_TRIGGER_FALLBACK = True
        self.assertEqual(S.validate_config(), 2)
        S.ALLOW_TRIGGER_FALLBACK = False
        S.AIO_PORT = 1883
        self.assertEqual(S.validate_config(), 2)
        S.AIO_PORT = 8883
        S.AIO_USERNAME = ""
        S.AIO_KEY = ""
        self.assertEqual(S.validate_config(), 2)
        S.AIO_USERNAME = "demo"
        S.AIO_KEY = "placeholder"
        S.REQUIRE_SECRET = True
        S.ARRIVAL_SECRET = "short"
        self.assertEqual(S.validate_config(), 2)
        S.ARRIVAL_SECRET = SECRET
        self.assertEqual(S.validate_config(), 0)

    def test_topics(self):
        self.assertEqual(S.arrival_topic("demo", "gate-arrival"), "demo/feeds/gate-arrival/json")
        self.assertFalse(S.arrival_topic("demo", "gate-arrival").endswith("/get"))


if __name__ == "__main__":
    unittest.main()
