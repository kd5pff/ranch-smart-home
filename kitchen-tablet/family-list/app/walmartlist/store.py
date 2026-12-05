"""Atomic JSON store for the family shopping list.

Reads and writes are serialized with a lock so concurrent taps cannot
interleave. Writes go to a same-directory temp file, then os.replace.
A .bak sibling is kept from the previous successful write.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
import uuid
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

FORMAT = 1
MAX_NAME = 80
MAX_QTY = 30
MAX_ADDED_BY = 40
MAX_FAVORITES = 48
MAX_ITEMS = 200
MAX_FILE_BYTES = 2_000_000
TZ = ZoneInfo("America/Chicago")

DEFAULT_FAVORITES = [
    "Milk",
    "Eggs",
    "Bread",
    "Butter",
    "Bananas",
    "Apples",
    "Chicken",
    "Ground beef",
    "Cheese",
    "Yogurt",
    "Cereal",
    "Juice",
    "Tortillas",
    "Rice",
    "Pasta",
    "Snacks",
]

FAMILY_NAMES = ["Parent 1", "Parent 2", "Kid 1", "Kid 2"]


class StoreError(Exception):
    def __init__(self, status: int, message: str):
        self.status = status
        self.message = message
        super().__init__(message)


def now_iso() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


def new_id() -> str:
    return str(uuid.uuid4())


def empty_document() -> dict:
    return {
        "format": FORMAT,
        "favorites": [
            {"id": new_id(), "name": name} for name in DEFAULT_FAVORITES
        ],
        "items": [],
    }


class ListStore:
    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.Lock()

    def ensure_initialized(self) -> None:
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            if not self.path.exists():
                self._write_unlocked(empty_document())
            else:
                self._read_unlocked()

    def snapshot(self) -> dict:
        with self._lock:
            return self._read_unlocked()

    def list_items(self) -> list[dict]:
        return list(self.snapshot()["items"])

    def list_favorites(self) -> list[dict]:
        return list(self.snapshot()["favorites"])

    def add_item(self, name: str, qty: str | None, added_by: str | None) -> dict:
        item = {
            "id": new_id(),
            "name": _clean_name(name),
            "qty": _clean_qty(qty),
            "added_by": _clean_added_by(added_by),
            "added_at": now_iso(),
            "status": "pending",
        }
        with self._lock:
            data = self._read_unlocked()
            if len(data["items"]) >= MAX_ITEMS:
                raise StoreError(400, "The list is full. Remove some items first.")
            data["items"].append(item)
            self._write_unlocked(data)
        return dict(item)

    def patch_item(self, item_id: str, fields: dict) -> dict:
        with self._lock:
            data = self._read_unlocked()
            item = _find_item(data, item_id)
            if "name" in fields:
                item["name"] = _clean_name(fields["name"])
            if "qty" in fields:
                item["qty"] = _clean_qty(fields["qty"])
            if "added_by" in fields:
                item["added_by"] = _clean_added_by(fields["added_by"])
            if "status" in fields:
                item["status"] = _clean_status(fields["status"])
            self._write_unlocked(data)
            return dict(item)

    def delete_item(self, item_id: str) -> None:
        with self._lock:
            data = self._read_unlocked()
            _find_item(data, item_id)
            data["items"] = [it for it in data["items"] if it["id"] != item_id]
            self._write_unlocked(data)

    def mark_in_cart(self, item_id: str) -> dict:
        return self.patch_item(item_id, {"status": "in_cart"})

    def clear_in_cart(self) -> int:
        with self._lock:
            data = self._read_unlocked()
            before = len(data["items"])
            data["items"] = [it for it in data["items"] if it["status"] != "in_cart"]
            removed = before - len(data["items"])
            self._write_unlocked(data)
            return removed

    def replace_favorites(self, favorites: list) -> list[dict]:
        cleaned = _clean_favorites(favorites)
        with self._lock:
            data = self._read_unlocked()
            data["favorites"] = cleaned
            self._write_unlocked(data)
            return list(cleaned)

    def _read_unlocked(self) -> dict:
        if not self.path.exists():
            return empty_document()
        size = self.path.stat().st_size
        if size > MAX_FILE_BYTES:
            raise StoreError(500, "The list file is too large to read.")
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise StoreError(500, "The list file could not be read.") from exc
        return _validate_document(payload)

    def _write_unlocked(self, data: dict) -> None:
        payload = (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
        if self.path.exists():
            _atomic_bytes(self.path.with_name(self.path.name + ".bak"), self.path.read_bytes())
        _atomic_bytes(self.path, payload)
        _fsync_dir(self.path.parent)


def _find_item(data: dict, item_id: str) -> dict:
    for item in data["items"]:
        if item["id"] == item_id:
            return item
    raise StoreError(404, "That item is not on the list.")


def _clean_name(value: object) -> str:
    if not isinstance(value, str):
        raise StoreError(400, "Item name must be text.")
    name = " ".join(value.split())
    if not name:
        raise StoreError(400, "Item name cannot be empty.")
    if len(name) > MAX_NAME:
        raise StoreError(400, f"Item name is too long (max {MAX_NAME} characters).")
    if "\x00" in name:
        raise StoreError(400, "Item name is not valid.")
    return name


def _clean_qty(value: object) -> str | None:
    if value is None:
        return None
    if isinstance(value, bool):
        raise StoreError(400, "Quantity must be text or a number.")
    if isinstance(value, int) and not isinstance(value, bool):
        if value < 0 or value > 9999:
            raise StoreError(400, "Quantity is out of range.")
        return str(value)
    if isinstance(value, float):
        raise StoreError(400, "Quantity must be text or a whole number.")
    if not isinstance(value, str):
        raise StoreError(400, "Quantity must be text or a number.")
    qty = " ".join(value.split())
    if not qty:
        return None
    if len(qty) > MAX_QTY:
        raise StoreError(400, f"Quantity is too long (max {MAX_QTY} characters).")
    if "\x00" in qty:
        raise StoreError(400, "Quantity is not valid.")
    return qty


def _clean_added_by(value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise StoreError(400, "Name must be text.")
    who = " ".join(value.split())
    if not who:
        return None
    if len(who) > MAX_ADDED_BY:
        raise StoreError(400, f"Name is too long (max {MAX_ADDED_BY} characters).")
    if "\x00" in who:
        raise StoreError(400, "Name is not valid.")
    return who


def _clean_status(value: object) -> str:
    if value not in {"pending", "in_cart"}:
        raise StoreError(400, "Status must be pending or in_cart.")
    return value


def _clean_favorites(value: object) -> list[dict]:
    if not isinstance(value, list):
        raise StoreError(400, "Favorites must be a list.")
    if len(value) > MAX_FAVORITES:
        raise StoreError(400, f"Too many favorites (max {MAX_FAVORITES}).")
    cleaned: list[dict] = []
    seen: set[str] = set()
    for entry in value:
        if isinstance(entry, str):
            name = _clean_name(entry)
            item_id = new_id()
        elif isinstance(entry, dict):
            name = _clean_name(entry.get("name"))
            raw_id = entry.get("id")
            if isinstance(raw_id, str) and _looks_like_id(raw_id):
                item_id = raw_id
            else:
                item_id = new_id()
        else:
            raise StoreError(400, "Each favorite must be a name.")
        key = name.casefold()
        if key in seen:
            continue
        seen.add(key)
        cleaned.append({"id": item_id, "name": name})
    return cleaned


def _looks_like_id(value: str) -> bool:
    if len(value) > 40 or not value:
        return False
    return all(ch.isalnum() or ch == "-" for ch in value)


def _validate_document(payload: object) -> dict:
    if not isinstance(payload, dict):
        raise StoreError(500, "The list file is not valid.")
    if payload.get("format") != FORMAT:
        raise StoreError(500, "The list file format is not supported.")
    raw_favs = payload.get("favorites")
    raw_items = payload.get("items")
    if not isinstance(raw_favs, list) or not isinstance(raw_items, list):
        raise StoreError(500, "The list file is not valid.")
    if len(raw_favs) > MAX_FAVORITES or len(raw_items) > MAX_ITEMS:
        raise StoreError(500, "The list file is not valid.")
    favorites: list[dict] = []
    for entry in raw_favs:
        if not isinstance(entry, dict):
            raise StoreError(500, "The list file is not valid.")
        item_id = entry.get("id")
        name = entry.get("name")
        if not isinstance(item_id, str) or not _looks_like_id(item_id):
            raise StoreError(500, "The list file is not valid.")
        if not isinstance(name, str) or not name or len(name) > MAX_NAME:
            raise StoreError(500, "The list file is not valid.")
        favorites.append({"id": item_id, "name": name})
    items: list[dict] = []
    for entry in raw_items:
        if not isinstance(entry, dict):
            raise StoreError(500, "The list file is not valid.")
        item_id = entry.get("id")
        name = entry.get("name")
        qty = entry.get("qty")
        added_by = entry.get("added_by")
        added_at = entry.get("added_at")
        status = entry.get("status")
        if not isinstance(item_id, str) or not _looks_like_id(item_id):
            raise StoreError(500, "The list file is not valid.")
        if not isinstance(name, str) or not name or len(name) > MAX_NAME:
            raise StoreError(500, "The list file is not valid.")
        if qty is not None and (not isinstance(qty, str) or len(qty) > MAX_QTY):
            raise StoreError(500, "The list file is not valid.")
        if added_by is not None and (not isinstance(added_by, str) or len(added_by) > MAX_ADDED_BY):
            raise StoreError(500, "The list file is not valid.")
        if not isinstance(added_at, str) or len(added_at) > 40:
            raise StoreError(500, "The list file is not valid.")
        if status not in {"pending", "in_cart"}:
            raise StoreError(500, "The list file is not valid.")
        items.append(
            {
                "id": item_id,
                "name": name,
                "qty": qty,
                "added_by": added_by,
                "added_at": added_at,
                "status": status,
            }
        )
    return {"format": FORMAT, "favorites": favorites, "items": items}


def _atomic_bytes(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix="." + path.name + ".", suffix=".tmp", dir=str(path.parent)
    )
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _fsync_dir(path: Path) -> None:
    try:
        fd = os.open(str(path), os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)
