"""HTTP API, persistence across restart, and access rejection."""

from __future__ import annotations

import json
import socket
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from pathlib import Path
from typing import Any

from walmartlist.security import client_allowed
from walmartlist.server import ListHandler, make_server
from walmartlist.store import ListStore


def _free_port() -> int:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


class ApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "list.json"
        self.port = _free_port()
        self.server = make_server("127.0.0.1", self.port, self.path)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def _conn(self, host: str = "127.0.0.1") -> HTTPConnection:
        return HTTPConnection(host, self.port, timeout=5)

    def request(
        self,
        method: str,
        path: str,
        body: dict | None = None,
        headers: dict[str, str] | None = None,
        host: str | None = None,
    ) -> tuple[int, Any, dict[str, str]]:
        payload = None if body is None else json.dumps(body).encode("utf-8")
        hdrs = {"Host": host or f"127.0.0.1:{self.port}"}
        if payload is not None:
            hdrs["Content-Type"] = "application/json"
            hdrs["Content-Length"] = str(len(payload))
        if headers:
            hdrs.update(headers)
        conn = self._conn()
        try:
            conn.request(method, path, body=payload, headers=hdrs)
            response = conn.getresponse()
            raw = response.read()
            headers_out = {k.lower(): v for k, v in response.getheaders()}
            if not raw:
                data = None
            else:
                try:
                    text = raw.decode("utf-8")
                    try:
                        data = json.loads(text)
                    except json.JSONDecodeError:
                        data = text
                except UnicodeDecodeError:
                    data = raw
            return response.status, data, headers_out
        finally:
            conn.close()

    def test_page_loads(self) -> None:
        status, data, headers = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("Walmart List", data)
        self.assertIn("content-security-policy", headers)
        self.assertIn("worker-src 'self'", headers["content-security-policy"])

    def test_manifest_and_service_worker(self) -> None:
        status, data, headers = self.request("GET", "/manifest.json")
        self.assertEqual(status, 200)
        self.assertEqual(data["name"], "Walmart List")
        self.assertEqual(data["display"], "standalone")
        status, data, _ = self.request("GET", "/sw.js")
        self.assertEqual(status, 200)
        self.assertIn("walmart-list", data)

    def test_icons_present(self) -> None:
        for path in ("/icons/icon-192.png", "/icons/icon-512.png", "/icons/apple-touch-180.png"):
            status, data, headers = self.request("GET", path)
            self.assertEqual(status, 200, path)
            self.assertTrue(isinstance(data, (bytes, bytearray)) and data.startswith(b"\x89PNG"))
            self.assertTrue(headers["content-type"].startswith("image/png"))

    def test_crud_and_in_cart(self) -> None:
        status, item, _ = self.request(
            "POST",
            "/api/items",
            {"name": "Milk", "qty": "2", "added_by": "Kid 1"},
        )
        self.assertEqual(status, 201)
        self.assertEqual(item["name"], "Milk")
        self.assertEqual(item["qty"], "2")
        self.assertEqual(item["added_by"], "Kid 1")
        self.assertEqual(item["status"], "pending")
        item_id = item["id"]

        status, listing, _ = self.request("GET", "/api/list")
        self.assertEqual(status, 200)
        self.assertEqual(len(listing["items"]), 1)
        self.assertEqual(listing["items"][0]["id"], item_id)

        status, patched, _ = self.request("PATCH", f"/api/items/{item_id}", {"qty": "3"})
        self.assertEqual(status, 200)
        self.assertEqual(patched["qty"], "3")

        status, marked, _ = self.request("POST", f"/api/items/{item_id}/in-cart", {})
        self.assertEqual(status, 200)
        self.assertEqual(marked["status"], "in_cart")

        status, cleared, _ = self.request("POST", "/api/clear-in-cart", {})
        self.assertEqual(status, 200)
        self.assertEqual(cleared["removed"], 1)
        status, listing, _ = self.request("GET", "/api/list")
        self.assertEqual(listing["items"], [])

        status, item, _ = self.request("POST", "/api/items", {"name": "Eggs"})
        self.assertEqual(status, 201)
        status, deleted, _ = self.request("DELETE", f"/api/items/{item['id']}")
        self.assertEqual(status, 200)
        self.assertEqual(deleted["ok"], True)

    def test_favorites(self) -> None:
        status, data, _ = self.request("GET", "/api/favorites")
        self.assertEqual(status, 200)
        self.assertTrue(any(f["name"] == "Milk" for f in data["favorites"]))
        status, data, _ = self.request(
            "PUT",
            "/api/favorites",
            {"favorites": ["Tortillas", "Salsa", "Chips"]},
        )
        self.assertEqual(status, 200)
        self.assertEqual([f["name"] for f in data["favorites"]], ["Tortillas", "Salsa", "Chips"])

    def test_bad_item_rejected(self) -> None:
        status, data, _ = self.request("POST", "/api/items", {"name": ""})
        self.assertEqual(status, 400)
        self.assertIn("error", data)

    def test_unknown_item_404(self) -> None:
        status, data, _ = self.request(
            "DELETE", "/api/items/00000000-0000-0000-0000-000000000000"
        )
        self.assertEqual(status, 404)
        self.assertIn("error", data)

    def test_bad_host_rejected(self) -> None:
        status, data, _ = self.request("GET", "/api/list", host="evil.example:80")
        self.assertEqual(status, 403)
        self.assertIn("home" in data["error"].lower() or "computer" in data["error"].lower(), [True])

        status, data, _ = self.request(
            "POST",
            "/api/items",
            {"name": "Hacked"},
            headers={"Origin": "http://evil.example"},
        )
        self.assertEqual(status, 403)

    def test_non_lan_client_rejected(self) -> None:
        self.assertFalse(client_allowed("8.8.8.8"))
        self.assertFalse(client_allowed("203.0.113.36"))
        # Integration: the handler must 403 a non-LAN peer address.
        handler = ListHandler.__new__(ListHandler)
        rejected: dict[str, Any] = {}

        def fake_json(status: int, payload: dict) -> None:
            rejected["status"] = status
            rejected["payload"] = payload

        handler.client_address = ("8.8.8.8", 54321)
        handler.headers = {"Host": f"127.0.0.1:{self.port}"}  # type: ignore[assignment]
        handler.command = "GET"
        handler.server = self.server  # type: ignore[assignment]
        handler._json = fake_json  # type: ignore[method-assign]
        self.assertFalse(handler._authorized())
        self.assertEqual(rejected["status"], 403)
        self.assertIn("home network", rejected["payload"]["error"])

    def test_persistence_across_restart(self) -> None:
        status, item, _ = self.request(
            "POST", "/api/items", {"name": "Frozen pizza", "added_by": "Kid 2"}
        )
        self.assertEqual(status, 201)
        item_id = item["id"]

        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)

        self.port = _free_port()
        self.server = make_server("127.0.0.1", self.port, self.path)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

        status, listing, _ = self.request("GET", "/api/list")
        self.assertEqual(status, 200)
        self.assertEqual(len(listing["items"]), 1)
        self.assertEqual(listing["items"][0]["id"], item_id)
        self.assertEqual(listing["items"][0]["name"], "Frozen pizza")
        # Direct file read also matches.
        disk = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(disk["items"][0]["name"], "Frozen pizza")
        # A brand-new store object sees the same data.
        other = ListStore(self.path)
        self.assertEqual(other.list_items()[0]["id"], item_id)


if __name__ == "__main__":
    unittest.main()
