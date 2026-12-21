import json
import os
import uuid
from unittest.mock import patch
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from up4pay_client import Up4PayError, ChargeRejected
from up4pay_payments import Payments


class PaymentsTests(unittest.TestCase):
    def test_recovery(self):
        with tempfile.TemporaryDirectory() as directory:
            db = Path(directory) / "db"
            db = os.getenv("SDK_TEST_DB") or db
            scope = uuid.uuid4().hex
            api = Mock(storage_identity="sandbox|test")
            data = dict(msisdn="840000001", valor="1", referencia="order", idempotency_key="k")
            result = dict(referencia="p.1", moeda="MZN", valor="1.00", msisdn=data["msisdn"],
                          referencia_do_cliente="order", estado="PENDENTE")
            api.create_charge.return_value = result
            os.environ.setdefault("UP4PAY_STORAGE_KEY", os.urandom(32).hex())
            payments = Payments(api, db, scope)
            self.assertEqual(payments.create_charge(**data)["status"], "pending")
            payments.close()
            payments = Payments(api, db, scope)
            payments.create_charge(**data)
            for conflict in ({"valor": "2"}, {"idempotency_key": "another"}):
                with self.assertRaises(ValueError):
                    payments.create_charge(**(data | conflict))
            api.create_charge.assert_called_once()
            for change, expected in [
                ({"estado": "CONFIRMADO", "valor": "2"}, "pending"),
                ({"estado": "CONFIRMADO", "referencia": "other"}, "pending"),
                ({"estado": "NEW"}, "pending"), ({"estado": "CONFIRMADO"}, "confirmed")
            ]:
                api.get_charge.return_value = result | change
                self.assertEqual(payments.reconcile(), [])
                with patch("up4pay_payments.time.time", return_value=payments.find("k")["due"]+1):
                    self.assertEqual(payments.reconcile()[0]["status"], expected)
            self.assertEqual(payments.reconcile(), [])
            payments.close()
            payments = Payments(api, db, scope)
            event = payments.next_event()
            self.assertEqual(payments.next_event(), event)
            self.assertEqual(event["status"], "confirmed")
            self.assertFalse(payments.ack("unknown"))
            self.assertTrue(payments.ack(event["id"]))
            self.assertFalse(payments.ack(event["id"]))
            with self.assertRaises(ValueError):
                payments.create_charge(**(data | {"idempotency_key": "again"}))
            self.assertEqual(payments.history("k")[0]["kind"], "RESERVED")
            api.get_charge.return_value = result
            self.assertEqual(payments.refresh("k")["status"], "confirmed")
            api.get_charge.return_value = result | dict(estado="REVERTIDO")
            self.assertEqual(payments.refresh("k")["status"], "reversed")
            self.assertTrue(payments.redact_phone("k", payments.find("k")["created"]+1))
            self.assertIsNone(payments.find("k")["phone"])
            with self.assertRaises(Exception) as err:
                payments.store.query("UPDATE up4pay_events SET kind=kind WHERE scope_id=?", (payments.store.scope,))
            self.assertIn("append only", str(err.exception))
            api.create_charge.side_effect = Up4PayError()
            data.update(idempotency_key="new", referencia="order2")
            payments.create_charge(**data)
            self.assertEqual(payments.find("new")["phase"], "MANUAL_REVIEW")
            self.assertIsNone(payments.create_charge(**data)["provider_ref"])
            self.assertEqual(api.create_charge.call_count, 2)
            api.get_charge.return_value = result | dict(referencia="p2", referencia_do_cliente="order2")
            self.assertEqual(payments.refresh("new", verified_reference="p2")["provider_ref"], "p2")
            api.create_charge.side_effect = ChargeRejected(400)
            data.update(idempotency_key="bad", referencia="order3")
            self.assertEqual(payments.create_charge(**data)["status"], "failed")
            payments.close()

    def test_sqlite_protection_and_late_response(self):
        os.environ.setdefault("UP4PAY_STORAGE_KEY", os.urandom(32).hex())
        with tempfile.TemporaryDirectory() as directory:
            db = Path(directory) / "charges.db"
            api = Mock(storage_identity="sandbox|test")
            p = Payments(api, db, "shop")
            data = dict(msisdn="840000001", valor="1", referencia="order", idempotency_key="key")
            result = dict(referencia="p1", moeda="MZN", valor="1", msisdn=data["msisdn"],
                          referencia_do_cliente="order", estado="PENDENTE")
            api.create_charge.return_value = result
            p.create_charge(**data)
            second = Payments(api, db, "shop")

            def delayed(ref):
                # First lease expires while the provider is responding.
                api.get_charge.side_effect = None
                api.get_charge.return_value = result | {"estado": "CONFIRMADO"}
                with patch("up4pay_payments.time.time", return_value=p.find("key")["due"]+1):
                    self.assertEqual(second.reconcile()[0]["status"], "confirmed")
                return result | {"estado": "FALHADO"}

            api.get_charge.side_effect = delayed
            self.assertEqual(p.refresh("key")["status"], "confirmed")
            self.assertEqual(p.next_event()["status"], "confirmed")
            second.close()
            self.assertNotIn(b"840000001", db.read_bytes())
            with self.assertRaises(ValueError):
                Payments(Mock(storage_identity="production|test"), db, "shop")
            from cryptography.exceptions import InvalidTag
            p.store.query("UPDATE up4pay_records SET payload='AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA'")
            with self.assertRaises(InvalidTag):
                p.find("key")
            p.close()

    @patch.dict(os.environ, UP4PAY_REVERSAL_WINDOW_SECONDS="90")
    @patch("up4pay_payments.time.time", return_value=1700000000)
    def test_contract(self, clock):
        os.environ.setdefault("UP4PAY_STORAGE_KEY", os.urandom(32).hex())
        cases = Path(__file__).resolve().parents[1] / "contracts/payment-cases.json"
        with tempfile.TemporaryDirectory() as folder:
            api = Mock(storage_identity="sandbox|test")
            db = os.getenv("SDK_TEST_DB") or Path(folder) / "db"
            for case in json.loads(cases.read_text(encoding="utf8")):
                clock.return_value = 1700000000
                p = Payments(api, db, uuid.uuid4().hex)
                base = dict(referencia="ref", referencia_do_cliente="o", moeda="MZN", valor="1", msisdn="840000001")
                api.create_charge.return_value = base | case["response"]
                row = p.create_charge(referencia="o", idempotency_key="k", valor="1", msisdn="840000001")
                for field in ("phase", "status", "due"):
                    self.assertEqual(row[field], case[field], case)
                if row["phase"] == "MANUAL_REVIEW":
                    event = p.next_event()
                    self.assertEqual(event["phase"], "MANUAL_REVIEW")
                    p.ack(event["id"])
                    api.get_charge.return_value = api.create_charge.return_value
                    p.refresh("k")
                    self.assertIsNone(p.next_event())
                if row["status"] == "confirmed":
                    self.assertTrue(p.ack(p.next_event()["id"]))
                    api.get_charge.return_value = base | {"estado": "CONFIRMADO", "confirmacao": {"confirmada": False}}
                    self.assertEqual(p.refresh("k")["phase"], "MANUAL_REVIEW")
                    self.assertEqual(p.next_event()["status"], "pending")
                    self.assertTrue(p.ack(p.next_event()["id"]))
                    api.get_charge.return_value = api.create_charge.return_value
                    self.assertEqual(p.refresh("k")["due"], row["due"])
                    clock.return_value = row["due"] - 1
                    self.assertEqual(p.reconcile(), [])
                    clock.return_value += 1
                    api.get_charge.return_value = base | {"estado": "REVERTIDO"}
                    self.assertEqual(p.reconcile()[0]["status"], "reversed")
                    self.assertEqual(p.reconcile(), [])
                p.close()
