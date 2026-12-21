"""Offline key rotation into an empty destination. Keep all writers stopped until cutover."""
import os
from pathlib import Path

from up4pay_client import Up4Pay
from up4pay_store import Store


def rotate(database, destination, scope, identity, next_key):
    if "://" not in str(database) and not Path(database).is_file():
        raise ValueError("Origem inexistente")
    if str(database) == str(destination) or bytes.fromhex(next_key) == bytes.fromhex(os.environ["UP4PAY_STORAGE_KEY"]):
        raise ValueError("Use um destino distinto e uma chave nova")
    src = Store(database, scope, identity)
    try:
        target = Store(destination, scope, identity, storage_key=next_key)
        try:
            with src.atomic(), target.atomic():
                if not src.seq or target.seq:
                    raise ValueError("Origem vazia ou destino ocupado")
                ids = {}
                args = (src.scope,)
                for item in src.query("SELECT token_id FROM up4pay_records WHERE scope_id=?", args).fetchall():
                    token = item["token_id"]
                    row = src.load(token)
                    if token != src.tag("key", row["idem"]):
                        raise ValueError("Índice inválido")
                    new_id = target.tag("key", row["idem"])
                    ids[token] = new_id
                    order = target.tag("order", row["merchant_ref"]) if row["status"] in ("pending", "confirmed") else None
                    remote = target.tag("remote", row["provider_ref"]) if row["provider_ref"] else None
                    target.query("INSERT INTO up4pay_records(scope_id,token_id,order_id,remote_id,payload,due) VALUES (?,?,?,?,?,?)",
                                 (target.scope, new_id, order, remote, target.seal(new_id, row), row["due"]))
                count = 0
                for event in src.query("SELECT * FROM up4pay_events WHERE scope_id=? ORDER BY seq", args).fetchall():
                    count += 1
                    if int(event["seq"]) != count:
                        raise ValueError("Histórico incompleto")
                    target.query("INSERT INTO up4pay_events(scope_id,seq,token_id,kind,stamped) VALUES (?,?,?,?,?)",
                                 (target.scope, count, ids[event["token_id"]], event["kind"], event["stamped"]))
                if count != src.seq:
                    raise ValueError("Histórico divergente")
                for entry in src.query("SELECT * FROM up4pay_outbox WHERE scope_id=?", args).fetchall():
                    label = "event:" + str(entry["seq"])
                    event = src.open(label, entry["payload"])
                    target.query("INSERT INTO up4pay_outbox(scope_id,seq,payload) VALUES (?,?,?)",
                                 (target.scope, entry["seq"], target.seal(label, event)))
                target.query("UPDATE up4pay_scopes SET seq=? WHERE scope_id=?", (count, target.scope))
                return len(ids)
        finally:
            target.conn.close()
    finally:
        src.conn.close()


if __name__ == "__main__":
    client = Up4Pay(os.environ["UP4PAY_TOKEN"], os.environ["UP4PAY_BASE_URL"])
    n = rotate(os.environ["UP4PAY_DB"], os.environ["UP4PAY_NEXT_DB"], os.environ["UP4PAY_SCOPE"],
               client.storage_identity, os.environ["UP4PAY_NEXT_STORAGE_KEY"])
    print(f"{n} registos cifrados no destino")
