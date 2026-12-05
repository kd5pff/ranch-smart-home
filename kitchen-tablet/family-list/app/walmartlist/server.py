"""LAN-only HTTP server for the family Walmart list."""

from __future__ import annotations

import json
import mimetypes
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from .security import (
    MAX_BODY,
    client_allowed,
    host_allowed,
    mutation_origin_ok,
    security_headers,
)
from .store import FAMILY_NAMES, ListStore, StoreError

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
APP_SHELL = (
    "index.html",
    "style.css",
    "app.js",
    "manifest.json",
    "sw.js",
)
ICON_NAME = re.compile(r"^icon-(192|512)\.png$|^apple-touch-180\.png$")
ITEM_ID = re.compile(r"^/api/items/([A-Za-z0-9-]{1,40})$")
ITEM_IN_CART = re.compile(r"^/api/items/([A-Za-z0-9-]{1,40})/in-cart$")
STATIC_CACHE = "public, max-age=86400"
HTML_CACHE = "no-cache"


class ListHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, host: str, port: int, store: ListStore):
        super().__init__((host, port), ListHandler)
        self.store = store
        self.bind_host = host


class ListHandler(BaseHTTPRequestHandler):
    server_version = "WalmartList/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: object) -> None:
        message = f"{self.address_string()} {format % args}"
        print(message, flush=True)

    def do_GET(self) -> None:
        if not self._authorized():
            return
        path = urlparse(self.path).path
        if path == "/api/list":
            self._json(200, {"items": self.server.store.list_items()})
            return
        if path == "/api/favorites":
            self._json(200, {"favorites": self.server.store.list_favorites()})
            return
        if path == "/api/family":
            self._json(200, {"family": list(FAMILY_NAMES)})
            return
        self._serve_static(path)

    def do_POST(self) -> None:
        if not self._authorized():
            return
        path = urlparse(self.path).path
        if path == "/api/items":
            body = self._read_json()
            if body is None:
                return
            try:
                item = self.server.store.add_item(
                    body.get("name"),
                    body.get("qty"),
                    body.get("added_by"),
                )
            except StoreError as exc:
                self._json(exc.status, {"error": exc.message})
                return
            self._json(201, item)
            return
        match = ITEM_IN_CART.fullmatch(path)
        if match:
            try:
                item = self.server.store.mark_in_cart(match.group(1))
            except StoreError as exc:
                self._json(exc.status, {"error": exc.message})
                return
            self._json(200, item)
            return
        if path == "/api/clear-in-cart":
            removed = self.server.store.clear_in_cart()
            self._json(200, {"removed": removed})
            return
        self._json(404, {"error": "That page is not on this list."})

    def do_PATCH(self) -> None:
        if not self._authorized():
            return
        path = urlparse(self.path).path
        match = ITEM_ID.fullmatch(path)
        if not match:
            self._json(404, {"error": "That page is not on this list."})
            return
        body = self._read_json()
        if body is None:
            return
        if not isinstance(body, dict):
            self._json(400, {"error": "The request was not valid JSON."})
            return
        allowed = {"name", "qty", "added_by", "status"}
        unknown = set(body) - allowed
        if unknown:
            self._json(400, {"error": "The request included a field this list does not store."})
            return
        try:
            item = self.server.store.patch_item(match.group(1), body)
        except StoreError as exc:
            self._json(exc.status, {"error": exc.message})
            return
        self._json(200, item)

    def do_PUT(self) -> None:
        if not self._authorized():
            return
        path = urlparse(self.path).path
        if path != "/api/favorites":
            self._json(404, {"error": "That page is not on this list."})
            return
        body = self._read_json()
        if body is None:
            return
        favorites = body.get("favorites") if isinstance(body, dict) else None
        if favorites is None:
            self._json(400, {"error": "Send a favorites list."})
            return
        try:
            saved = self.server.store.replace_favorites(favorites)
        except StoreError as exc:
            self._json(exc.status, {"error": exc.message})
            return
        self._json(200, {"favorites": saved})

    def do_DELETE(self) -> None:
        if not self._authorized():
            return
        path = urlparse(self.path).path
        match = ITEM_ID.fullmatch(path)
        if not match:
            self._json(404, {"error": "That page is not on this list."})
            return
        try:
            self.server.store.delete_item(match.group(1))
        except StoreError as exc:
            self._json(exc.status, {"error": exc.message})
            return
        self._json(200, {"ok": True})

    def do_OPTIONS(self) -> None:
        # No CORS. Preflight from other origins is rejected after Host/IP checks.
        if not self._authorized():
            return
        self._json(405, {"error": "That method is not used."})

    def do_HEAD(self) -> None:
        if not self._authorized():
            return
        path = urlparse(self.path).path
        if path.startswith("/api/"):
            self._json(405, {"error": "That method is not used."})
            return
        self._serve_static(path, head_only=True)

    def _authorized(self) -> bool:
        client = self.client_address[0]
        if not client_allowed(client):
            self._json(403, {"error": "This list is only available on the home network."})
            return False
        port = self.server.server_address[1]
        if not host_allowed(self.headers.get("Host"), port):
            self._json(403, {"error": "This list only answers requests for this computer."})
            return False
        if self.command in {"POST", "PUT", "PATCH", "DELETE"}:
            if not mutation_origin_ok(
                self.headers.get("Origin"),
                self.headers.get("Referer"),
                port,
            ):
                self._json(403, {"error": "Saves are accepted only from this list's own page."})
                return False
        return True

    def _read_json(self) -> dict[str, Any] | None:
        length_header = self.headers.get("Content-Length")
        if length_header is None:
            self._json(400, {"error": "The request was not understood."})
            return None
        try:
            length = int(length_header)
        except ValueError:
            self._json(400, {"error": "The request was not understood."})
            return None
        if length < 0 or length > MAX_BODY:
            self._json(413, {"error": "The request is too large."})
            return None
        raw = self.rfile.read(length)
        if not raw:
            return {}
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeError, json.JSONDecodeError):
            self._json(400, {"error": "The request was not valid JSON."})
            return None
        if not isinstance(payload, dict):
            self._json(400, {"error": "The request was not valid JSON."})
            return None
        return payload

    def _serve_static(self, path: str, head_only: bool = False) -> None:
        if path == "/":
            relative = "index.html"
        else:
            relative = path.lstrip("/")
        if relative in APP_SHELL:
            target = (STATIC_DIR / relative).resolve()
        elif relative.startswith("icons/") and ICON_NAME.fullmatch(Path(relative).name):
            target = (STATIC_DIR / relative).resolve()
        else:
            self._json(404, {"error": "That page is not on this list."})
            return
        try:
            target.relative_to(STATIC_DIR.resolve())
        except ValueError:
            self._json(404, {"error": "That page is not on this list."})
            return
        if not target.is_file():
            self._json(404, {"error": "That page is not on this list."})
            return
        content_type = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        if target.name == "manifest.json":
            content_type = "application/manifest+json"
        elif target.name == "sw.js":
            content_type = "application/javascript"
        data = target.read_bytes()
        cache = HTML_CACHE if target.name in {"index.html", "sw.js"} else STATIC_CACHE
        headers = security_headers(f"{content_type}; charset=utf-8" if content_type.startswith("text/") or "json" in content_type or "javascript" in content_type or "manifest" in content_type else content_type, cache)
        if "charset=" not in headers[0][1] and content_type.startswith("image/"):
            headers[0] = ("Content-Type", content_type)
        self._send(200, headers, b"" if head_only else data)

    def _json(self, status: int, payload: dict) -> None:
        body = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
        headers = security_headers("application/json; charset=utf-8")
        self._send(status, headers, body)

    def _send(self, status: int, headers: list[tuple[str, str]], body: bytes) -> None:
        self.send_response(status)
        for key, value in headers:
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD" and body:
            self.wfile.write(body)


def make_server(host: str, port: int, data_path: Path) -> ListHTTPServer:
    store = ListStore(data_path)
    store.ensure_initialized()
    return ListHTTPServer(host, port, store)
