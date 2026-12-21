"""Durable payments for one application and provider account."""
import hashlib
import json
import math
import os
from datetime import datetime
import re
import time
import uuid
from decimal import Decimal

from up4pay_client import ChargeRejected, Up4PayError, prepare_charge
from up4pay_store import Store


class Payments:
    def __init__(self, client, database, scope):
        window = os.getenv("UP4PAY_REVERSAL_WINDOW_SECONDS", "86400")
        if not re.fullmatch("[0-9]{1,9}", window):
            raise ValueError("Janela de reversão inválida")
        self.window = int(window)
        self.client = client
        self.identity = client.storage_identity
        self.store = Store(database, scope, client.storage_identity)

    def close(self):
        self.store.conn.close()

    def find(self, key):
        return self.store.load(self.store.tag("key", key))

    def history(self, key):
        return self.store.history(key)

    def next_event(self):
        return self.store.next_event()

    def ack(self, event_id):
        return self.store.ack(event_id)

    def redact_phone(self, key, before):
        with self.store.atomic():
            row = self.find(key)
            if not row or not row["phone"] or row["status"] not in ("failed", "reversed") or row["created"] >= before:
                return False
            row["phone"] = None
            self.store.save(row, "PHONE_REDACTED")
            return True

    def create_charge(self, **kwargs):
        if self.identity != self.client.storage_identity:
            raise ValueError("Identidade alterada")
        data = prepare_charge(**kwargs)
        if not data["referencia"].strip():
            raise ValueError("Referência comercial obrigatória")
        key = data["idempotency_key"]
        data["valor"] = format(Decimal(data["valor"]), ".2f")
        encoded = json.dumps(data, sort_keys=True, allow_nan=False)
        data = json.loads(encoded)
        digest = hashlib.sha256(encoded.encode()).hexdigest()
        with self.store.atomic():
            row = self.find(key)
            if row:
                if row["fingerprint"] != digest:
                    raise ValueError("Chave divergente")
                return row
            now = int(time.time())
            row = dict(idem=key, fingerprint=digest, merchant_ref=data["referencia"], amount=data["valor"],
                       phone=data["msisdn"], channel=data.get("canal"), provider_ref=None, created=now,
                       state="AMBIGUO", status="pending", phase="RESERVED", due=now+120, attempts=0,
                       lease=uuid.uuid4().hex)
            self.store.save(row, "RESERVED", new=True)
            row["phase"] = "DISPATCHING"
            self.store.save(row, "DISPATCHING")
        return self._send(row, lambda: self.client.create_charge(**data), True)

    def _send(self, attempt, call, post=False):
        result, rejected = None, False
        try:
            result = call()
        except ChargeRejected:
            rejected = post
        except Up4PayError:
            pass
        with self.store.atomic():
            row = self.find(attempt["idem"])
            if not attempt["lease"] or row["lease"] != attempt["lease"]:
                return row
            row["lease"] = None
            old = row["status"]
            now = int(time.time())
            manual, next_check = False, 0
            if rejected:
                row.update(status="failed", state="FALHADO")
            elif result and self._matches(attempt, result):
                row["provider_ref"] = result["referencia"]
                state = result.get("estado")
                info = result.get("confirmacao", {})
                if not isinstance(info, dict):
                    manual, info = True, {}
                manual = (manual or info.get("verificacao_manual", False) is not False
                          or ("confirmada" in info and info["confirmada"] is not (state == "CONFIRMADO"))
                          or (state == "CONFIRMADO" and result.get("pede_atencao", False) is not False))
                if manual:
                    state = "AMBIGUO"
                value = info.get("proxima_consulta_em")
                if isinstance(value, str):
                    try:
                        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
                        if dt.tzinfo:
                            next_check = math.ceil(dt.timestamp())
                    except (ValueError, OverflowError, OSError):
                        pass
                if state not in ("CRIADO", "PENDENTE", "AMBIGUO", "CONFIRMADO", "FALHADO", "EXPIRADO", "REVERTIDO"):
                    state = "AMBIGUO"
                if old == "pending" or (old == "confirmed" and state == "REVERTIDO"):
                    row["state"] = state
                    row["status"] = {"CONFIRMADO": "confirmed", "FALHADO": "failed",
                                     "EXPIRADO": "failed", "REVERTIDO": "reversed"}.get(state, "pending")
            if manual:
                row.update(phase="MANUAL_REVIEW", due=0)
            elif row["status"] == "confirmed":
                end = row.setdefault("watch_until", now + self.window)
                due = min(now + 3600, end)
                row.update(phase="CONFIRMED", due=max(due, next_check) if now < end and next_check <= end else 0)
            elif row["status"] != "pending":
                row.update(phase=row["status"].upper(), due=0)
            elif not row["provider_ref"] or row["attempts"] >= 20:
                row.update(phase="MANUAL_REVIEW", due=0)
            else:
                row.update(phase="AMBIGUOUS" if row["state"] == "AMBIGUO" else "PENDING",
                           due=next_check if next_check > now else now + min(3600, 30 * 2**row["attempts"]))
            review = row["phase"] == "MANUAL_REVIEW"
            emit = old != row["status"] or (review and not row.get("review_alerted"))
            row["review_alerted"] = review
            self.store.save(row, row["phase"], emit=emit)
            return row

    @staticmethod
    def _matches(row, result):
        ref = result.get("referencia")
        amount = result.get("valor")
        if (not isinstance(ref, str) or not re.fullmatch(r"[a-zA-Z0-9._-]+", ref)
                or ref in (".", "..", "por-esclarecer")
                or (row["provider_ref"] and row["provider_ref"] != ref)
                or result.get("moeda") != "MZN" or not isinstance(amount, str)
                or not re.fullmatch(r"[0-9]{1,10}(\.[0-9]{1,2})?", amount)
                or Decimal(amount) != Decimal(row["amount"])
                or result.get("msisdn") != row["phone"]
                or (row["channel"] and result.get("canal") != row["channel"])
                or (row["merchant_ref"] and result.get("referencia_do_cliente") != row["merchant_ref"])):
            return False
        return True

    def refresh(self, key, *, verified_reference=None):
        return self._claim(self.store.tag("key", key), verified_reference, False)

    def _claim(self, token, reference, automatic):
        if self.identity != self.client.storage_identity:
            raise ValueError("Identidade alterada")
        with self.store.atomic():
            row = self.store.load(token)
            if not row:
                raise KeyError(token)
            now = int(time.time())
            if automatic and not 0 < row["due"] <= now:
                return None
            if row["status"] in ("failed", "reversed") or (row["lease"] and row["due"] > now):
                return row
            ref = row["provider_ref"] or reference
            if not ref:
                if row["phase"] != "MANUAL_REVIEW":
                    row.update(phase="MANUAL_REVIEW", lease=None, due=0, review_alerted=True)
                    self.store.save(row, row["phase"], emit=True)
                return row
            if not re.fullmatch(r"[a-zA-Z0-9._-]+", ref) or ref in (".", "..", "por-esclarecer"):
                raise ValueError("Referência inválida")
            row.update(lease=uuid.uuid4().hex, attempts=row["attempts"]+1, due=now+120, phase="RECONCILING")
            self.store.save(row, row["phase"])
            row["provider_ref"] = ref
        return self._send(row, lambda: self.client.get_charge(ref))

    def reconcile(self, limit=100):
        if not 1 <= limit <= 200:
            raise ValueError("Limite inválido")
        tokens = self.store.due(int(time.time()), limit)
        return [row for token in tokens if (row := self._claim(token, None, True))]

    def run(self, interval=60):
        if interval < 1:
            raise ValueError("Intervalo inválido")
        while True:
            self.reconcile()
            time.sleep(interval)


if __name__ == "__main__":
    from up4pay_client import Up4Pay

    client = Up4Pay(os.environ["UP4PAY_TOKEN"], os.environ["UP4PAY_BASE_URL"])
    Payments(client, os.environ["UP4PAY_DB"], os.environ["UP4PAY_SCOPE"]).run()
