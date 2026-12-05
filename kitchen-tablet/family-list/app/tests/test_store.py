"""Atomic JSON store behaviour."""

from __future__ import annotations

import json
import tempfile
import threading
import unittest
from pathlib import Path

from walmartlist.store import ListStore, StoreError, empty_document


class StoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "list.json"
        self.store = ListStore(self.path)
        self.store.ensure_initialized()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_initializes_default_favorites(self) -> None:
        favs = self.store.list_favorites()
        names = [f["name"] for f in favs]
        self.assertIn("Milk", names)
        self.assertIn("Eggs", names)
        self.assertTrue(self.path.is_file())

    def test_add_patch_delete(self) -> None:
        item = self.store.add_item(" Milk  ", "2", "Kid 1")
        self.assertEqual(item["name"], "Milk")
        self.assertEqual(item["qty"], "2")
        self.assertEqual(item["added_by"], "Kid 1")
        self.assertEqual(item["status"], "pending")
        self.assertTrue(item["id"])
        self.assertTrue(item["added_at"])

        updated = self.store.patch_item(item["id"], {"qty": "3", "name": "Whole milk"})
        self.assertEqual(updated["qty"], "3")
        self.assertEqual(updated["name"], "Whole milk")

        self.store.delete_item(item["id"])
        self.assertEqual(self.store.list_items(), [])

    def test_in_cart_and_clear(self) -> None:
        a = self.store.add_item("Eggs", None, "Parent 2")
        b = self.store.add_item("Bread", "1", "Parent 1")
        marked = self.store.mark_in_cart(a["id"])
        self.assertEqual(marked["status"], "in_cart")
        self.assertEqual(self.store.list_items()[0]["status"], "in_cart")
        removed = self.store.clear_in_cart()
        self.assertEqual(removed, 1)
        left = self.store.list_items()
        self.assertEqual(len(left), 1)
        self.assertEqual(left[0]["id"], b["id"])

    def test_favorites_replace_and_reorder(self) -> None:
        saved = self.store.replace_favorites(["Bread", "Milk", "Juice"])
        self.assertEqual([f["name"] for f in saved], ["Bread", "Milk", "Juice"])
        again = self.store.replace_favorites(
            [{"name": "Juice"}, {"name": "Milk"}, {"name": "Bread"}]
        )
        self.assertEqual([f["name"] for f in again], ["Juice", "Milk", "Bread"])

    def test_unknown_item_404(self) -> None:
        with self.assertRaises(StoreError) as ctx:
            self.store.delete_item("00000000-0000-0000-0000-000000000000")
        self.assertEqual(ctx.exception.status, 404)

    def test_empty_name_rejected(self) -> None:
        with self.assertRaises(StoreError) as ctx:
            self.store.add_item("   ", None, None)
        self.assertEqual(ctx.exception.status, 400)

    def test_persists_on_disk(self) -> None:
        item = self.store.add_item("Cheese", "1", "Kid 2")
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(raw["items"][0]["id"], item["id"])
        self.assertEqual(raw["format"], 1)

    def test_concurrent_adds(self) -> None:
        errors: list[BaseException] = []

        def add_many(prefix: str) -> None:
            try:
                for i in range(20):
                    self.store.add_item(f"{prefix}-{i}", str(i), prefix)
            except BaseException as exc:  # noqa: BLE001
                errors.append(exc)

        threads = [threading.Thread(target=add_many, args=(f"T{n}",)) for n in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(errors, [])
        self.assertEqual(len(self.store.list_items()), 80)
        # File still valid JSON after concurrent writes.
        json.loads(self.path.read_text(encoding="utf-8"))

    def test_backup_written(self) -> None:
        self.store.add_item("Yogurt", None, "Parent 1")
        bak = self.path.with_name(self.path.name + ".bak")
        self.assertTrue(bak.is_file())
        previous = json.loads(bak.read_text(encoding="utf-8"))
        self.assertEqual(previous["items"], empty_document()["items"])


if __name__ == "__main__":
    unittest.main()
