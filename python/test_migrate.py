import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from up4pay_rotate import rotate

from up4pay_migrate import migrate
from up4pay_payments import Payments


class Migration(unittest.TestCase):
    def test_import(self):
        os.environ.setdefault("UP4PAY_STORAGE_KEY", os.urandom(32).hex())
        with tempfile.TemporaryDirectory() as directory:
            old, new = (Path(directory) / name for name in ("old", "new"))
            db = sqlite3.connect(old)
            db.executescript("""
                CREATE TABLE up4pay_charges(scope, idem, merchant_ref, status, provider_ref, amount, phone, channel);
                INSERT INTO up4pay_charges VALUES ('app','a','order','confirmed','remote','1.00','840000001',NULL);
                INSERT INTO up4pay_charges VALUES ('app','b','other','pending',NULL,'1.00','840000001',NULL);
            """)
            db.close()
            before = old.read_bytes()
            api = Mock(storage_identity="test")
            with self.assertRaises(ValueError):
                Payments(api, old, "app")
            self.assertEqual(migrate(old, new, "app", "test"), 2)
            with self.assertRaises(ValueError):
                migrate(old, new, "app", "test")
            self.assertEqual(before, old.read_bytes())
            p = Payments(api, new, "app")
            self.assertEqual(p.find("a")["status"], "confirmed")
            self.assertEqual(p.next_event()["idem"], "b")
            for key in ("a", "new"):
                with self.assertRaises(ValueError):
                    p.create_charge(idempotency_key=key, referencia="order", msisdn="840000001", valor="1")
            api.create_charge.assert_not_called()
            p.close()
            rotated = Path(directory) / "rotated"
            key = os.urandom(32).hex()
            self.assertEqual(rotate(new, rotated, "app", "test", key), 2)
            with self.assertRaises(ValueError):
                Payments(api, rotated, "app")
            with patch.dict(os.environ, UP4PAY_STORAGE_KEY=key):
                p = Payments(api, rotated, "app")
                self.assertEqual(p.next_event()["idem"], "b")
                self.assertEqual(p.history("a")[0]["kind"], "IMPORTED")
                self.assertEqual(p.find("a")["status"], "confirmed")
                p.close()
