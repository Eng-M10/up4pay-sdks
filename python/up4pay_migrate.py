"""Offline import of one 0.2 SQLite scope. No HTTP requests."""
import os
from pathlib import Path
import sqlite3
import time

from up4pay_client import Up4Pay
from up4pay_store import Store


def migrate(source, destination, scope, identity):
    path = Path(source).resolve(strict=True)
    src = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    src.row_factory = sqlite3.Row
    target = None
    count = 0
    try:
        src.execute("BEGIN")
        target = Store(destination, scope, identity)
        with target.atomic():
            if target.seq or target.one("SELECT 1 FROM up4pay_records WHERE scope_id=?", (target.scope,)):
                raise ValueError("O âmbito de destino já contém operações")
            for item in src.execute("SELECT * FROM up4pay_charges WHERE scope=? ORDER BY rowid", (scope,)):
                row = dict(item)
                if row["status"] not in ("confirmed", "failed", "pending", "reversed"):
                    raise ValueError("Estado desconhecido na origem")
                if not row["merchant_ref"].strip():
                    raise ValueError("Referência comercial vazia. Verifique o registo antes de migrar.")
                row.pop("scope")
                # Legacy fingerprints differ by runtime. Never reuse a legacy key for another POST.
                row.update(fingerprint="legacy", lease=None, attempts=0, due=0, phase=row["status"].upper())
                if row["status"] == "pending":
                    if row["provider_ref"]:
                        row["due"] = int(time.time())
                    else:
                        row["phase"] = "MANUAL_REVIEW"
                target.save(row, "IMPORTED", new=True, emit=row["phase"] == "MANUAL_REVIEW")
                count += 1
            if not count:
                raise ValueError("Não existem cobranças no âmbito indicado")
            actual = target.one("SELECT COUNT(*) AS total FROM up4pay_records WHERE scope_id=?", (target.scope,))
            if int(actual["total"]) != count:
                raise RuntimeError("Contagem divergente")
        return count
    finally:
        src.close()
        if target:
            target.conn.close()


if __name__ == "__main__":
    client = Up4Pay(os.environ["UP4PAY_TOKEN"], os.environ["UP4PAY_BASE_URL"])
    n = migrate(os.environ["UP4PAY_LEGACY_DB"], os.environ["UP4PAY_DB"],
                os.environ["UP4PAY_SCOPE"], client.storage_identity)
    print(f"{n} registos importados")
